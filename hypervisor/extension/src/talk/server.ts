// The talk's page and its end of the sound: one page at a time, on a port of this machine. The page holds no key, and
// is told none.

import { readdirSync, readFileSync } from "node:fs";
import http from "node:http";
import { WebSocket, WebSocketServer } from "ws";
import type { Screen, Talk } from "./run.ts";
import type { Past } from "./talks.ts";
import type { Sound } from "./voice.ts";

/** The house style, which every page of max's wears. */
const HOUSE = "../../../../mx/skills/show";
const FONTS = ["newsreader-latin-opsz-normal", "newsreader-latin-opsz-italic", "ibm-plex-mono-latin-400-normal", "ibm-plex-mono-latin-500-normal"];
const FILES: Record<string, [file: string, type: string]> = {
	"/": ["page.html", "text/html; charset=utf-8"],
	"/page.js": ["page.js", "text/javascript; charset=utf-8"],
	"/mic.js": ["mic.js", "text/javascript; charset=utf-8"],
	"/sample.ogg": ["sample.ogg", "audio/ogg"],
	"/keys.js": [`${HOUSE}/house-style/keys.js`, "text/javascript; charset=utf-8"],
	"/tokens.css": [`${HOUSE}/house-style/tokens.css`, "text/css; charset=utf-8"],
	...Object.fromEntries(readdirSync(new URL(`${HOUSE}/house-style/schemes`, import.meta.url)).map((name) => [`/schemes/${name}`, [`${HOUSE}/house-style/schemes/${name}`, "text/css; charset=utf-8"] as [string, string]])),
	"/fonts.css": [`${HOUSE}/fonts/fonts.css`, "text/css; charset=utf-8"],
	...Object.fromEntries(FONTS.map((name) => [`/${name}.woff2`, [`${HOUSE}/fonts/${name}.woff2`, "font/woff2"] as [string, string]])),
};
/** How long the page has to make its WebRTC offer. */
const OFFER_MS = 10_000;

export interface ServerConfig {
	port: number;
	/** The addresses the page may be opened at beside this machine's own, as a browser shows them. */
	at?: string[];
	/** The last talks, and the directory they are kept in. */
	past?: () => { dir: string; talks: Omit<Past, "answered">[] };
	/** Starts a talk on the page that just opened its microphone. */
	begin(sound: Sound, screen: Screen): Talk;
	log?: (line: string) => void;
}

/** Serves the page, and settles once it can be opened, with its address and how to stop. */
export async function serve({ port, at = [], past, begin, log = () => {} }: ServerConfig): Promise<{ url: string; close(): Promise<void> }> {
	let running: Talk | undefined;
	let own: string[] = [];
	const others = at.map((url) => new URL(url).origin);
	// A page of another site has another origin, and one that points its own name here has another host.
	const allowed = (request: http.IncomingMessage) => {
		const origins = [...own, ...others];
		return origins.some((origin) => new URL(origin).host === request.headers.host) && (request.headers.origin === undefined || origins.includes(request.headers.origin));
	};
	const server = http.createServer((request, response) => {
		const { pathname } = new URL(request.url ?? "/", "http://talk");
		if (pathname === "/talks.json" && past && allowed(request)) return void response.writeHead(200, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" }).end(JSON.stringify(past()));
		const file = FILES[pathname];
		if (!allowed(request) || !file) return void response.writeHead(file ? 403 : 404).end();
		response.writeHead(200, { "Content-Type": file[1], "Cache-Control": "no-store" });
		response.end(readFileSync(new URL(file[0], import.meta.url)));
	});
	const sockets = new WebSocketServer({ noServer: true });
	server.on("upgrade", (request, socket, head) => {
		if (!allowed(request) || request.headers.origin === undefined) return void socket.destroy();
		sockets.handleUpgrade(request, socket, head, (page) => take(page));
	});

	const take = (page: WebSocket) => {
		const send = (message: object) => page.readyState === WebSocket.OPEN && page.send(JSON.stringify(message));
		let talk: Talk | undefined;
		let offered: ((sdp: string) => void) | undefined;
		let heard: ((pcm: Buffer) => void) | undefined;
		const sound: Sound = {
			offer: () =>
				new Promise((resolve, reject) => {
					const late = setTimeout(() => reject(new Error("the page made no offer")), OFFER_MS);
					offered = (sdp) => (clearTimeout(late), resolve(sdp));
					send({ type: "offer" });
				}),
			accept: (sdp) => void send({ type: "accept", sdp }),
			stream(rates, to) {
				heard = to;
				send({ type: "stream", ...rates });
				return { play: (pcm) => void (page.readyState === WebSocket.OPEN && page.send(pcm)), hush: () => void send({ type: "hush" }) };
			},
		};
		const screen: Screen = {
			state: (view) => void send({ type: "state", view }),
			show: (shown) => void send({ type: "show", ...shown }),
			unheard: () => void send({ type: "unheard" }),
			hangup() {
				heard = undefined;
				send({ type: "hangup" });
			},
			over: (view) => void send({ type: "over", view }),
		};
		page.on("message", (data, binary) => {
			if (binary) return heard?.(data as Buffer);
			const message = JSON.parse(String(data));
			if (message.type === "ready" && !talk) {
				// One talk at a time: opened somewhere else, it is over here, and the microphone here closes.
				running?.stop();
				const mine = begin(sound, screen);
				talk = running = mine;
				log("The microphone is open.");
				void mine.over.then(({ usd }) => {
					if (running === mine) running = undefined;
					talk = undefined;
					log(`The talk is over, and the microphone closed. The voice cost $${usd.toFixed(2)}.`);
				});
			} else if (message.type === "offered") offered?.(message.sdp);
			else if (message.type === "stirred") talk?.stirred();
			else if (message.type === "stop") talk?.stop();
		});
		page.on("close", () => talk?.stop());
	};

	await new Promise<void>((ready, refused) => server.once("error", refused).listen(port, "127.0.0.1", ready));
	const { port: bound } = server.address() as { port: number };
	own = [`http://127.0.0.1:${bound}`, `http://localhost:${bound}`];
	return {
		url: `http://127.0.0.1:${bound}/`,
		async close() {
			const last = running;
			last?.stop();
			await last?.over;
			for (const page of sockets.clients) page.close();
			server.closeAllConnections();
			await new Promise((closed) => server.close(closed));
		},
	};
}
