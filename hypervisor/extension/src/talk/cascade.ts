// A live transcription, a language model and a live voice in a row: ElevenLabs hears and speaks, OpenAI's small model
// thinks of what to say between the two. Half-duplex: it answers once he is done, and stops where he speaks over it.
// https://elevenlabs.io/docs/api-reference/speech-to-text/v-1-speech-to-text-realtime

import { mouth } from "./mouth.ts";
import type { Hears, Opening, Sound, Voice, VoiceLine } from "./voice.ts";

const HEARS = 16_000;
const SPEAKS = 24_000;
/** https://elevenlabs.io/pricing/api and https://developers.openai.com/api/docs/pricing */
const USD = { heardSecond: 0.22 / 3600, spokenChar: 0.04 / 1000, tokenIn: 0.1 / 1e6, tokenOut: 0.5 / 1e6 };
/** What the model says where nothing is to be said. */
const SILENT = "-";
/** From how many words he counts as speaking over the voice: one is often the game's. */
const OVER = 2;
/** How long after its last word a sentence that is not finished counts as none. */
const UNSAID_MS = 2500;

export interface CascadeConfig {
	elevenlabs: string;
	openai: string;
	/** ElevenLabs' id of the voice. */
	voice?: string;
	model?: string;
}

type Turn = { role: "user" | "assistant" | "developer"; content: string };

export function cascade({ elevenlabs, openai, voice = "JBFqnCBsd6RMkjVDRZzb", model = "eleven_v4_turbo" }: CascadeConfig): Voice {
	const think = async function* (instructions: string, turns: Turn[], his: boolean, used: (usd: number) => void, signal: AbortSignal): AsyncGenerator<{ text?: string; ask?: string }> {
		const answer = await fetch("https://api.openai.com/v1/responses", {
			method: "POST",
			headers: { Authorization: `Bearer ${openai}`, "Content-Type": "application/json" },
			body: JSON.stringify({
				model: "gpt-6-luna",
				instructions,
				input: turns,
				stream: true,
				store: false,
				reasoning: { effort: "none" },
				max_output_tokens: 400,
				// Only his own words are for the backend, not what it told itself.
				...(his ? { tools: [{ type: "function", name: "backend", description: "Delegates to the backend, as the delegation policy says. Never for a question that what you were given answers: answer that yourself.", parameters: { type: "object", properties: {}, additionalProperties: false }, strict: true }] } : {}),
			}),
			signal,
		});
		if (!answer.ok) throw new Error(`OpenAI answered ${answer.status}: ${(await answer.text()).slice(0, 300)}`);
		let rest = "";
		for await (const piece of answer.body!.pipeThrough(new TextDecoderStream())) {
			const lines = (rest + piece).split("\n");
			rest = lines.pop()!;
			for (const line of lines) {
				if (!line.startsWith("data: {")) continue;
				const event = JSON.parse(line.slice(6));
				if (event.type === "response.output_text.delta") yield { text: event.delta };
				if (event.type === "response.output_item.done" && event.item.type === "function_call") yield { ask: event.item.call_id };
				if (event.type === "response.completed") used(event.response.usage.input_tokens * USD.tokenIn + event.response.usage.output_tokens * USD.tokenOut);
			}
		}
	};
	const speak = async (text: string, signal: AbortSignal) => {
		const answer = await fetch(`https://api.elevenlabs.io/v1/text-to-speech/${voice}/stream?output_format=pcm_${SPEAKS}`, {
			method: "POST",
			headers: { "xi-api-key": elevenlabs, "Content-Type": "application/json" },
			body: JSON.stringify({ text, model_id: model }),
			signal,
		});
		if (!answer.ok) throw new Error(`ElevenLabs did not speak: ${answer.status} ${(await answer.text()).slice(0, 300)}`);
		return answer.body!;
	};

	return {
		async open(opening: Opening, sound: Sound, hears: Hears): Promise<VoiceLine> {
			const asks = new URLSearchParams([["model_id", "scribe_v3_live"], ["audio_format", `pcm_${HEARS}`], ["commit_strategy", "turn_prediction"], ["end_of_turn_silence_ms", "400"], ["filter_background_audio", "true"], ...opening.terms.slice(0, 50).map((term) => ["keyterms", term.slice(0, 50)] as [string, string])]);
			const ears = new WebSocket(`wss://api.elevenlabs.io/v1/speech-to-text/realtime?${asks}`, { headers: { "xi-api-key": elevenlabs } } as unknown as string[]);
			const instructions = `${opening.instructions}\n\nWhat you write is spoken as it stands. What you are told comes as developer messages: act on the last. The backend is the tool of that name. When you delegate, write "okay" beside it. Where nothing is to be said, write only "${SILENT}".`;
			const turns: Turn[] = [...opening.history.map(({ who, text }): Turn => ({ role: who === "max" ? "user" : "assistant", content: text })), { role: "developer", content: opening.say }];
			let usd = 0;
			const spend = (more: number) => hears.cost((usd += more));
			let over = false;
			/** He is in the middle of a sentence. */
			let his = false;
			let owed = false;
			let quiet: NodeJS.Timeout | undefined;
			let answering: AbortController | undefined;

			const out = sound.stream({ hears: HEARS, speaks: SPEAKS }, (pcm) => {
				if (ears.readyState !== WebSocket.OPEN) return;
				spend((pcm.length / 2 / HEARS) * USD.heardSecond);
				ears.send(JSON.stringify({ message_type: "input_audio_chunk", audio_base_64: pcm.toString("base64"), sample_rate: HEARS, commit: false }));
			});
			const speaks = mouth(out, SPEAKS, (text) => {
				hears.said(text);
				const last = turns.at(-1);
				if (last?.role === "assistant") last.content += text;
				else turns.push({ role: "assistant", content: text.trimStart() });
			});
			const speaking = () => speaks.until() > performance.now();
			const end = (why: string) => {
				if (over) return;
				over = true;
				clearTimeout(quiet);
				stop();
				ears.close();
				hears.closed(why);
			};
			/** Stops what is being said, and what is being thought of. */
			const stop = () => {
				answering?.abort();
				answering = undefined;
				speaks.hush();
			};
			/** Says `text`, and tells of each word as it is heard. */
			const say = async (text: string, signal: AbortSignal) => {
				spend(text.length * USD.spokenChar);
				const from = Math.max(speaks.until(), performance.now());
				let odd = Buffer.alloc(0);
				for await (const piece of await speak(text, signal)) {
					const pcm = Buffer.concat([odd, piece]);
					const whole = pcm.length - (pcm.length % 2);
					odd = pcm.subarray(whole);
					if (whole) speaks.play(pcm.subarray(0, whole));
				}
				const parts = text.split(/\s+/);
				parts.forEach((part, i) => speaks.say(` ${part}`, from + ((speaks.until() - from) * i) / parts.length));
			};
			const answer = async () => {
				if (his) return void (owed = true);
				owed = false;
				answering?.abort();
				const mine = (answering = new AbortController());
				try {
					let text = "";
					for await (const { text: more, ask } of think(instructions, [...turns], turns.at(-1)?.role === "user", spend, mine.signal)) {
						if (ask) hears.handed(ask);
						text += more ?? "";
						const sentence = /^[\s\S]*?[.!?](?=\s+\S)/.exec(text)?.[0];
						if (sentence && text.trim() !== SILENT) {
							text = text.slice(sentence.length);
							await say(sentence.trim(), mine.signal);
						}
					}
					if (text.trim() && text.trim() !== SILENT) {
						await say(text.trim(), mine.signal);
					}
				} catch (error) {
					if (!mine.signal.aborted) end(`the voice failed: ${(error as Error).message}`);
				}
			};
			const told = (text: string, now: boolean) => {
				turns.push({ role: "developer", content: text });
				if (now) void answer();
			};

			ears.addEventListener("message", ({ data }) => {
				const event = JSON.parse(String(data));
				const text = event.text?.trim() ?? "";
				if (event.message_type === "partial_transcript" && text) {
					his = true;
					// A click can start a sentence that never comes, and no event says so.
					clearTimeout(quiet);
					quiet = setTimeout(() => ((his = false), owed && void answer()), UNSAID_MS);
					if (speaking() && text.split(/\s+/).length >= OVER) stop();
				} else if (event.message_type === "committed_transcript") {
					clearTimeout(quiet);
					his = false;
					if (text) {
						hears.heard(` ${text}`);
						turns.push({ role: "user", content: text });
						if (speaking()) stop();
						void answer();
					} else if (owed) void answer();
				} else if (/error|exceeded|rejected|limit/.test(event.message_type)) end(`ElevenLabs stopped hearing: ${event.error ?? event.message_type}`);
			});
			ears.addEventListener("close", ({ code, reason }) => end(`the line broke (${code} ${reason})`));
			await new Promise<void>((open, refused) => {
				ears.addEventListener("open", () => open());
				ears.addEventListener("error", (event) => refused(new Error(`ElevenLabs does not hear: ${(event as ErrorEvent).message}`)));
			});
			void answer();
			return { instruct: (text) => told(text, true), tell: (text) => told(`Say this to him, in your own words: ${text}`, true), know: (text, ask) => told(text, ask !== undefined && turns.at(-1)?.role === "user"), close: () => end("closed") };
		},
	};
}
