// Google's Gemini Live 1, over its WebSocket: it hears, thinks and speaks in one, by turns that he can break into.
// https://ai.google.dev/api/live

import { mouth } from "./mouth.ts";
import type { Hears, Opening, Sound, Voice, VoiceLine } from "./voice.ts";

const MODEL = "gemini-live-1";
const VOICE = "Charon";
const HEARS = 16_000;
const SPEAKS = 24_000;
/** For a token: https://ai.google.dev/gemini-api/docs/pricing#gemini-live-1 */
const USD = { in: { TEXT: 0.75e-6, AUDIO: 3e-6 }, cached: { TEXT: 0.0375e-6, AUDIO: 0.15e-6 }, out: { TEXT: 4.5e-6, AUDIO: 12e-6 } } as const;

/** What he can do about a line that Google does not open, as once a month's spend cap is reached. */
const INSTEAD = "`hv talk --voice gpt-live` talks with OpenAI's voice instead, which the Cloud credit does not pay for";

type Counted = { modality: string; tokenCount: number }[];
type Kind = keyof typeof USD.in;

/** `at` is where Google's API answers. */
export function gemini({ key, at = "https://generativelanguage.googleapis.com" }: { key: string; at?: string }): Voice {
	return {
		async open(opening: Opening, sound: Sound, hears: Hears): Promise<VoiceLine> {
			// The key goes in a header, not the address, which logs keep.
			const line = new WebSocket(`${at.replace(/^http/, "ws")}/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent`, { headers: { "x-goog-api-key": key } } as unknown as string[]);
			const send = (message: object) => line.readyState === WebSocket.OPEN && line.send(JSON.stringify(message));
			const ready = Promise.withResolvers<void>();
			let usd = 0;
			let over = false;
			const out = sound.stream({ hears: HEARS, speaks: SPEAKS }, (pcm) => send({ realtimeInput: { audio: { data: pcm.toString("base64"), mimeType: `audio/pcm;rate=${HEARS}` } } }));
			const speaks = mouth(out, SPEAKS, hears.said);
			const end = (why: string) => {
				ready.reject(new Error(`Gemini Live: ${why}; ${INSTEAD}`));
				if (over) return;
				over = true;
				speaks.hush();
				line.close();
				hears.closed(why);
			};
			line.addEventListener("open", () => send({ setup: setup(opening) }));
			line.addEventListener("error", (event) => ready.reject(new Error(`Gemini Live did not open: ${(event as ErrorEvent).message}; ${INSTEAD}`)));
			line.addEventListener("close", ({ code, reason }) => end(`the line broke (${code} ${reason})`));
			line.addEventListener("message", async ({ data }) => {
				const event = JSON.parse(typeof data === "string" ? data : await (data as Blob).text());
				if (event.setupComplete) ready.resolve();
				const said = event.serverContent;
				if (said?.interrupted) speaks.hush();
				if (said?.inputTranscription?.text) hears.heard(said.inputTranscription.text);
				if (said?.outputTranscription?.text) speaks.say(said.outputTranscription.text);
				for (const part of said?.modelTurn?.parts ?? []) if (part.inlineData) speaks.play(Buffer.from(part.inlineData.data, "base64"));
				for (const call of event.toolCall?.functionCalls ?? []) hears.handed(call.id);
				if (event.usageMetadata) hears.cost((usd += cost(event.usageMetadata)));
			});
			await ready.promise;
			const told = (text: string, now: boolean) => send({ clientContent: { turns: [{ role: "user", parts: [{ text: `[from the backend, not max] ${text}` }] }], turnComplete: now } });
			const answered = (id: string, result: string, scheduling: "SILENT" | "INTERRUPT") => send({ toolResponse: { functionResponses: [{ id, name: "backend", response: { result }, scheduling }] } });
			told(opening.say, true);
			return {
				instruct: (text) => told(text, true),
				know: (text, ask) => (ask ? answered(ask, text, "SILENT") : told(text, false)),
				tell: (text, ask) => (ask ? answered(ask, `Say this to him, in your own words: ${text}`, "INTERRUPT") : told(`Say this to him, in your own words: ${text}`, true)),
				close: () => end("closed"),
			};
		},
	};
}

function setup({ instructions, history, terms }: Opening) {
	const before = history.map(({ who, text }) => `${who === "max" ? "max" : "you"}: ${text}`).join("\n");
	const told = "What the backend tells you comes as text that starts with [from the backend]: act on it at once, and never mention it.";
	return {
		model: `models/${MODEL}`,
		systemInstruction: { parts: [{ text: [instructions, told, before && `The talk so far:\n${before}`].filter(Boolean).join("\n\n") }] },
		generationConfig: { responseModalities: ["AUDIO"], speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: VOICE } } } },
		tools: [{ functionDeclarations: [{ name: "backend", description: "Delegates to the backend, as the delegation policy says. It also looks up what you do not know, such as who reviewed something or how it works on a phone: call it in place of saying that you do not know.", behavior: "NON_BLOCKING" }] }],
		inputAudioTranscription: { ...(terms.length ? { customVocabulary: terms } : {}) },
		outputAudioTranscription: {},
		// Without it Google ends a line after 15 minutes: https://ai.google.dev/gemini-api/docs/live-api/session-management
		contextWindowCompression: { slidingWindow: {} },
	};
}

/** What one answer cost, by the tokens of each kind that went in and came out. */
function cost(usage: { promptTokensDetails?: Counted; cacheTokensDetails?: Counted; responseTokensDetails?: Counted; thoughtsTokenCount?: number }): number {
	const sum = (counted: Counted | undefined, usd: Record<Kind, number>) => (counted ?? []).reduce((all, { modality, tokenCount }) => all + (tokenCount ?? 0) * usd[modality === "AUDIO" ? "AUDIO" : "TEXT"], 0);
	const saved = { TEXT: USD.in.TEXT - USD.cached.TEXT, AUDIO: USD.in.AUDIO - USD.cached.AUDIO };
	return sum(usage.promptTokensDetails, USD.in) - sum(usage.cacheTokensDetails, saved) + sum(usage.responseTokensDetails, USD.out) + (usage.thoughtsTokenCount ?? 0) * USD.out.TEXT;
}
