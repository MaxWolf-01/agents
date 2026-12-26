// OpenAI's GPT-Live: the page talks to it over WebRTC, and this process follows and steers the session on its sideband,
// so the key stays here. https://developers.openai.com/api/docs/guides/voice-server-controls?api=live

import type { Hears, Opening, Sound, Voice, VoiceLine } from "./voice.ts";

const MODEL = "gpt-live-1.2";
/** Billed for each second a session is open: https://developers.openai.com/api/docs/pricing#live-session-duration */
const USD_PER_SECOND = 0.05 / 60;
/** An append takes 500 tokens; https://developers.openai.com/api/docs/guides/live-delegation#send-the-right-kind-of-update */
const APPEND = 1600;
/** How long a closed session has to send its last usage. */
const CLOSE_MS = 5000;

export interface GptLiveConfig {
	key: string;
	/** OpenAI's API, or a stand-in's. */
	base?: string;
	voice?: string;
}

export function gptLive({ key, base = "https://api.openai.com/v1", voice = "cedar" }: GptLiveConfig): Voice {
	const headers = { Authorization: `Bearer ${key}` };
	return {
		async open(opening: Opening, sound: Sound, hears: Hears): Promise<VoiceLine> {
			const sdp = await sound.offer();
			const answer = await fetch(`${base}/live/sessions`, {
				method: "POST",
				headers: { ...headers, "Content-Type": "application/json" },
				body: JSON.stringify({ session: session(opening, voice), transport: { type: "webrtc", sdp } }),
				signal: AbortSignal.timeout(15_000),
			});
			if (!answer.ok) throw new Error(`OpenAI refused the talk: ${answer.status} ${(await answer.text()).slice(0, 300)}`);
			const made = (await answer.json()) as { session: { id: string }; transport: { sdp: string } };
			sound.accept(made.transport.sdp);
			return follow(new WebSocket(`${base.replace(/^http/, "ws")}/live/sessions/${made.session.id}/attach`, { headers } as unknown as string[]), hears);
		},
	};
}

function session({ instructions, history, say }: Opening, voice: string) {
	const before = history.map(({ who, text }) => (who === "max" ? { type: "message", role: "user", content: [{ type: "input_text", text }] } : { type: "message", role: "assistant", content: [{ type: "output_text", text }] }));
	return {
		model: MODEL,
		instructions,
		input: [...before, { type: "message", role: "developer", content: [{ type: "input_text", text: say }] }],
		audio: { output: { voice } },
		delegation: { type: "client", acknowledgement_delay_ms: 800 },
	};
}

/** Follows the session on its sideband, once that is open. */
async function follow(sideband: WebSocket, hears: Hears): Promise<VoiceLine> {
	// The sideband replays the 3 s before it attached, each event under its own id.
	const seen = new Set<string>();
	let over = false;
	const end = (why: string) => {
		if (over) return;
		over = true;
		hears.closed(why);
		sideband.close();
	};
	sideband.addEventListener("message", ({ data }) => {
		const event = JSON.parse(String(data));
		if (event.event_id && (seen.has(event.event_id) || !seen.add(event.event_id))) return;
		if (event.usage?.seconds !== undefined) hears.cost(event.usage.seconds * USD_PER_SECOND);
		if (event.type === "session.input_transcript.delta") hears.heard(event.delta);
		else if (event.type === "session.output_transcript.delta") hears.said(event.delta);
		else if (event.type === "session.delegation.created") hears.handed(event.delegation.id);
		else if (event.type === "session.closed") end(event.reason);
		else if (event.type === "error") console.error(`GPT-Live refused a command: ${JSON.stringify(event.error)}`);
	});
	sideband.addEventListener("close", ({ code }) => end(`the line broke (${code})`));
	await new Promise<void>((open, refused) => {
		sideband.addEventListener("open", () => open());
		sideband.addEventListener("error", (event) => refused(new Error(`GPT-Live's sideband did not open: ${(event as ErrorEvent).message}`)));
	});
	const send = (message: object) => sideband.readyState === WebSocket.OPEN && sideband.send(JSON.stringify(message));
	const append = (type: string, text: string, ask?: string) => {
		for (const content of pieces(text)) send({ type: `session.${type}.append`, delegation_id: ask ?? null, content });
	};
	return {
		instruct: (text) => append("instructions", text),
		know: (text, ask) => append("thinking", text, ask),
		tell: (text, ask) => append("commentary", text, ask),
		close() {
			send({ type: "session.close" });
			setTimeout(() => end("the session did not say that it closed"), CLOSE_MS).unref();
		},
	};
}

/** `text` in pieces an append takes, cut at a line's end where there is one. */
export function pieces(text: string): string[] {
	if (text.length <= APPEND) return [text];
	const line = text.lastIndexOf("\n", APPEND);
	const at = line > 0 ? line : text.lastIndexOf(" ", APPEND) > 0 ? text.lastIndexOf(" ", APPEND) : APPEND;
	return [text.slice(0, at), ...pieces(text.slice(at).trimStart())];
}
