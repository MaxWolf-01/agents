// The talk's line to Gemini Live, against a stand-in for Google's API.

import assert from "node:assert/strict";
import { EventEmitter, once } from "node:events";
import { test, type TestContext } from "node:test";
import { gemini } from "../src/talk/gemini.ts";
import type { Opening, Sound } from "../src/talk/voice.ts";
import { standInGemini } from "./stand-in-gemini.ts";

const KEY = "made-up-key";
const OPENING: Opening = { instructions: "Be short.", history: [], say: "Say hello.", terms: ["yapit"] };

/** A line to the stand-in; `told` emits what it tells the talk, by name, and `hear` is the microphone. */
async function talking(t: TestContext, refuses = 0) {
	const google = await standInGemini(t, { key: KEY, says: "Hello.", refuses });
	const told = new EventEmitter();
	let hear: (pcm: Buffer) => void;
	const sound = { stream: (_: object, heard: typeof hear) => ((hear = heard), { play: (pcm: Buffer) => told.emit("played", pcm.length), hush() {} }) } as unknown as Sound;
	const tell = (name: string) => (what: unknown) => void told.emit(name, what);
	const open = () => gemini({ key: KEY, at: google.url }).open(OPENING, sound, { heard: tell("heard"), said: tell("said"), handed: tell("handed"), cost: tell("cost"), closed: tell("closed") });
	return { google, told, open, hear: (pcm: Buffer) => hear(pcm) };
}
/** The first `name` that `told` emits, within ten seconds. */
const next = async (told: EventEmitter, name: string) => (await once(told, name, { signal: AbortSignal.timeout(10_000) }))[0];

test("Gemini speaks first, hears him, hands over, and says what it cost by Google's prices", async (t) => {
	const { google, told, open } = await talking(t);
	const first = Promise.all(["played", "said", "cost"].map((name) => next(told, name)));
	const line = await open();
	// A million tokens each: text in at $0.75, sound in at $3, sound out at $12.
	assert.deepEqual(await first, [480, "Hello.", 15.75]);
	const [heard, handed] = [next(told, "heard"), next(told, "handed")];
	google.send({ serverContent: { inputTranscription: { text: "Merge it." } } });
	google.send({ toolCall: { functionCalls: [{ id: "call-1", name: "backend", args: {} }] } });
	assert.deepEqual([await heard, await handed], ["Merge it.", "call-1"]);
	line.close();
});

test("a line to Gemini on which he talks on for longer than 15 minutes stays open", async (t) => {
	const { google, told, open, hear } = await talking(t);
	const line = await open();
	await next(told, "said");
	const ended: unknown[] = [];
	told.on("closed", (why) => ended.push(why));
	const minute = Buffer.alloc(60 * 16_000 * 2);
	for (let n = 0; n < 16; n++) hear(minute);
	const answered = Promise.race([next(told, "said"), next(told, "closed")]);
	line.instruct("Say hello again.");
	assert.deepEqual([await answered, ended], ["Hello.", []]);
	const sound = google.got.flatMap(({ realtimeInput }) => (realtimeInput?.audio?.mimeType === "audio/pcm;rate=16000" ? [Buffer.byteLength(realtimeInput.audio.data, "base64")] : []));
	assert.equal(sound.reduce((all, bytes) => all + bytes, 0), 16 * minute.length, "all 16 minutes reached Google");
	line.close();
});

test("where Google refuses for the month's spend, or is not reached, he is told why and which voice there is instead", async (t) => {
	const { open } = await talking(t, 1);
	await assert.rejects(open(), /exceeded your current quota.*hv talk --voice gpt-live/);
	await assert.rejects(gemini({ key: KEY, at: "http://127.0.0.1:1" }).open(OPENING, { stream: () => ({ play() {}, hush() {} }) } as unknown as Sound, { closed() {} } as never), /did not open.*hv talk --voice gpt-live/);
});
