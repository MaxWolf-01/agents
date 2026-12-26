// The hub, as a talk uses it: what waits, told anew when it changes, and max's answer typed into the session that asked,
// as the hub's own page types one.

import http from "node:http";
import { setTimeout as sleep } from "node:timers/promises";
import { CHANGES, type HubConfig, type Item, listen, plain, type Queue, relayed, RETRY_MS, waiting } from "../queue.ts";
import type { Answer } from "./core.ts";

/** The hub waits on the session's screen to take the text, twice, before it answers. */
const TYPE_MS = 60_000;

/** An answer as its session reads it: his words, that they were spoken, and what they were said to. */
export function spokenAnswer(handle: string | undefined, { words, asked, confirmed }: Answer): string {
	const note = [
		"max said this aloud, in a talk; the wording is the transcription's, so a name or a term in it may be misheard.",
		asked && `What he heard just before: "${asked}"`,
		confirmed && `Before it was sent he was told: "${confirmed.saidBack}" He said: "${confirmed.yes}"`,
	];
	return `${handle === undefined ? "" : `${handle}: `}${words}\n\n(${note.filter(Boolean).join(" ")})`;
}

/** Gives `answer` to the session that asked, or for an item no session asked to the hypervisor's window; throws with why it did not get there. */
export async function deliver(config: HubConfig, tell: (text: string) => Promise<void>, item: Item, answer: Answer): Promise<void> {
	if (!item.asked) return tell(`On "${item.title}" (${item.id}): ${spokenAnswer(undefined, answer)}`);
	const { unit, handle, peer } = item.asked;
	const { token } = (await ask(config, "GET", "/api/token")) as { token: string };
	await ask(config, "POST", `${peer === undefined ? "" : relayed(peer)}/api/type`, { unit, text: spokenAnswer(handle, answer) }, token);
}

/** Follows what waits: calls `now` with it at once, and again whenever the hub says that it may have changed. */
export function follow(config: HubConfig, store: string, now: (queue: Queue) => void, failed: (error: unknown) => void, signal: AbortSignal, retry = RETRY_MS) {
	const followed = new Set<string>();
	let looking = false;
	let again = false;
	const look = async () => {
		again = true;
		if (looking) return;
		looking = true;
		while (again && !signal.aborted) {
			again = false;
			try {
				const queue = await waiting(config, store);
				for (const peer of queue.peers) stream(`${relayed(peer)}/events`);
				if (!signal.aborted) now(queue);
			} catch (error) {
				if (!signal.aborted) failed(error);
			}
		}
		looking = false;
	};
	const stream = (address: string) => {
		if (followed.has(address)) return;
		followed.add(address);
		void (async () => {
			while (!signal.aborted) {
				await listen(config, address, (type) => CHANGES.has(type) && void look(), signal).catch((error) => signal.aborted || failed(error));
				await sleep(retry, undefined, { signal, ref: false }).catch(() => {});
			}
		})();
	};
	stream("/events");
	void look();
}

/** The text of a page the hub serves, by the file:// address a session links it by, on `peer` where it is not this host's. */
export async function pageText(config: HubConfig, href: string, peer?: string): Promise<string> {
	if (!href.startsWith("file://")) throw new Error(`${href} is no file of ours, and nothing else is opened`);
	const page = await fetched(config, "GET", `${peer === undefined ? "" : relayed(peer)}/f${new URL(href).pathname}`);
	if (page.status !== 200) throw new Error(`the hub answered ${page.status} for it`);
	return /^\s*</.test(page.text) ? plain(page.text.replace(/<(script|style|svg|head)\b[\s\S]*?<\/\1>/gi, " ")) : page.text;
}

/** Asks the hub, and answers with its JSON; throws with what it said where it refused. */
export async function ask(config: HubConfig, method: string, path: string, body?: object, token?: string): Promise<unknown> {
	const { status, text } = await fetched(config, method, path, body, token);
	const said = parse(text);
	if (status === 200) return said;
	throw new Error(typeof said?.error === "string" ? said.error : `the hub answered ${status}`);
}

function fetched(config: HubConfig, method: string, path: string, body?: object, token?: string): Promise<{ status?: number; text: string }> {
	return new Promise((resolve, reject) => {
		const headers = { ...(body ? { "Content-Type": "application/json" } : {}), ...(token ? { "X-Hub-Token": token } : {}) };
		const asked = http.request({ socketPath: config.socket, method, path, headers, agent: false, signal: AbortSignal.timeout(TYPE_MS) }, (answer) => {
			const chunks: Buffer[] = [];
			answer.on("data", (chunk: Buffer) => chunks.push(chunk));
			answer.on("error", reject);
			answer.on("end", () => resolve({ status: answer.statusCode, text: Buffer.concat(chunks).toString() }));
		});
		asked.on("error", (error) => reject(new Error(`the hub does not answer (${error.message})`)));
		asked.end(body && JSON.stringify(body));
	});
}

function parse(text: string): any {
	try {
		return JSON.parse(text);
	} catch {
		return undefined;
	}
}
