// A talk by voice around its core (tests/properties/talk.test.ts): what a voice is given of what waits on max, where his
// answer goes, who may open the talk's page, and what its microphone lets out. The voice's service is a stand-in, and
// so is the hub.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { once } from "node:events";
import { tmpdir } from "node:os";
import path from "node:path";
import { test, type TestContext } from "node:test";
import vm from "node:vm";
import { WebSocket } from "ws";
import type { Decision, State } from "../src/talk/core.ts";
import { asked } from "../src/talk/decide.ts";
import { changesTool } from "../src/talk/mind.ts";
import { startTalk, type View } from "../src/talk/run.ts";
import { serve } from "../src/talk/server.ts";
import { guarded, type Hears } from "../src/talk/voice.ts";
import { resultText } from "./helpers.ts";
import { standInHub } from "./stand-in-hub.ts";

const [APP, WORK, SMALL] = ["efefefef-0000-4000-8000-000000000001", "efefefef-0000-4000-8000-000000000002", "efefefef-0000-4000-8000-000000000003"];
const question = (headline: string, more: object = {}) => ({ handle: "Q1", kind: "question", written: 1_798_100_000, headline, detail: "", recap: "", unblocks: "", options: [], links: [], ...more });
const unit = (id: string, project: string, title: string, ask: object) => ({ unit: id, session: id, project, title, asks: [ask] });
const INDEX = {
	units: [
		unit(SMALL, "app", "Colours", question("Which grey?")),
		unit(WORK, "intake", "Helferline intake", question("Merge the triage form?", { detail: "For the Helfer Line's nurses." })),
		unit(APP, "app", "Upload retries", question("Does a third failure tell the user?", { recap: "<p>4 of 210 failed</p>", links: [{ text: "The notice", href: "file:///tmp/notice.html" }] })),
	],
	life: { items: [], failed: [] },
	queue: {},
	peers: [],
};

/** A talk with a stand-in voice, on a clock run forward. `reads` is what each reading of his words answers, in turn. */
async function talking(t: TestContext, answers: object, reads: Partial<Decision>[]) {
	const hub = await standInHub(t, { "/api/hub": INDEX, "/api/token": { token: "t" }, "/api/type": { ok: true }, ...answers });
	await hub.start();
	await hub.waiting();
	const judged = (unit: string, urgent: number, important: number) => ({ id: `${unit}/Q1`, urgent, important, why: "It is so.", step: "Say so." });
	await hub.judge(judged(APP, 3, 3), judged(WORK, 1, 3), judged(SMALL, 1, 1));
	t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: Date.parse("2026-12-27T12:00:00Z") });
	/** All a voice was given, and all that was sent to be read. */
	const given: string[] = [];
	const views: View[] = [];
	const shown: string[] = [];
	let line: Hears;
	/** How long each line the talk closed was open. */
	const lines: number[] = [];
	const take = (what: string) => (text: unknown) => void given.push(`${what}: ${typeof text === "string" ? text : JSON.stringify(text)}`);
	const voice = guarded({
		async open(opening, _, hears) {
			take("open")(opening);
			const began = Date.now();
			line = hears;
			return { instruct: take("instruct"), know: take("know"), tell: take("tell"), close: () => (lines.push(Date.now() - began), hears.closed("closed")) };
		},
	});
	const told: string[] = [];
	const talk = startTalk(
		{
			hub: hub.config,
			store: hub.store,
			tell: async (text) => void told.push(text),
			mind: { brief: async () => "It says helferline too.\nIt says too, on a line of its own.", answer: async () => "It is green.", close() {} },
			voice,
			decide: async (state: State) => (take("read")(asked(state)), { answers: false, wants: "nothing", ...reads.shift() }),
			prompt: "Be short.",
			pageOf: (href) => `https://hub/f${new URL(href).pathname}`,
		},
		undefined as never,
		{ state: (view) => views.push(view), show: ({ href }) => shown.push(href), hangup() {}, over: (view) => views.push(view) },
	);
	/** Runs the clock forward until `done`. */
	const pass = async (what: string, done: () => unknown) => {
		for (let steps = 0; !done(); steps++) {
			assert.ok(steps < 4000, `${what}, which did not come; the voice was given\n${given.join("\n")}`);
			t.mock.timers.tick(20);
			await new Promise(setImmediate);
		}
	};
	const has = (words: string | RegExp) => () => given.some((text) => (typeof words === "string" ? text.includes(words) : words.test(text)));
	t.after(() => talk.stop());
	return { hub, given, views, shown, told, talk, lines, pass, has, hears: () => line };
}

test("the-hypervisor-is-talked-to-by-voice#P3: nothing a voice, or what reads the talk, is given names helferline; the item is something at work", async (t) => {
	const { given, pass, has, hears, talk } = await talking(t, {}, [{ wants: "next" }, { wants: "ask" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	assert.ok(given[0]!.startsWith("open") && given[0]!.includes("4 of 210 failed"), "the line opens on the most important, with what it rests on");
	hears().heard("What was that about Helferline? Next.");
	await pass("the item at work", has(/^instruct.*Something at work waits on him/s));
	hears().heard("And helfer-line?");
	hears().handed("ask1");
	await pass("the reading of his question", () => given.filter((text) => text.startsWith("read")).length === 2);
	talk.stop();
	await talk.over;
	assert.ok(has("It says too, on a line of its own")(), "what else is known of an item is given");
	assert.doesNotMatch(given.join("\n"), /helfer[\W_]*line|triage|nurses|intake/i);
});

test("an answer is typed into the session that asked, in his words, marked as spoken; the page of what is spoken of is shown, and the least of it is left for when he asks", async (t) => {
	const { hub, given, shown, pass, has, hears, talk } = await talking(t, {}, [{ answers: true, wants: "nothing" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	assert.deepEqual(shown, ["https://hub/f/tmp/notice.html"]);
	hears().said("Should a third failure tell the user?");
	hears().heard("Yes, but only once a day.");
	await pass("the answer", () => hub.posted.length);
	const [{ path: at, unit: to, text }] = hub.posted as [{ path: string; unit: string; text: string }];
	assert.deepEqual([at, to], ["/api/type", APP]);
	assert.match(text, /^Q1: Yes, but only once a day\.\n\n\(max said this aloud, .*"Should a third failure tell the user\?"/s);
	await pass("word that it arrived", has("reached the session that asked"));
	await pass("the end of what presses", has(/only 1 smaller things/));
	assert.ok(!given.some((text) => /^(instruct|tell).*Bring this up now.*Which grey/s.test(text)));
	talk.stop();
	await talk.over;
});

test("the-hypervisor-is-talked-to-by-voice#P5: an answer that did not arrive is said to him even where he had said goodbye and the line was gone, and the hypervisor is told of it", async (t) => {
	const { given, pass, has, hears, talk, told, views, lines } = await talking(t, { "/api/type": { error: "its window is gone" } }, [{ answers: true, wants: "end" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().heard("Yes. And that's all, bye.");
	await pass("the reading", has(/^read/));
	hears().closed("the network went");
	await pass("a line of its own for it", () => given.filter((text) => text.startsWith("open")).length === 2);
	assert.match(given.at(-1)!, /did NOT reach its session: its window is gone/);
	await pass("the end", () => told.length);
	await talk.over;
	assert.match(told[0]!, /Does a third failure.*its window is gone.*Yes\. And that's all, bye\./s);
	assert.equal(views.at(-1)!.answers.at(-1)!.fate, "unsent");
	assert.ok(lines[0]! >= 2000, `the line it is said over was closed after ${lines[0]} ms`);
});

test("a voice that breaks off again and again is tried ever less often, and the page says why", async (t) => {
	const { given, pass, hears, talk, views } = await talking(t, {}, []);
	const opened = () => given.filter((text) => text.startsWith("open")).length;
	const from = Date.now();
	let broke = 0;
	await pass("two minutes", () => {
		if (opened() > broke) {
			broke = opened();
			hears().closed("the quota is used up");
		}
		talk.stirred();
		return Date.now() > from + 60_000;
	});
	assert.ok(broke > 2 && broke < 8, `it was opened ${broke} times in a minute`);
	assert.equal(views.at(-1)!.trouble, "The voice broke off: the quota is used up");
	talk.stop();
	await talk.over;
});

test("where nothing waits, the voice says that much first", async (t) => {
	const { given, pass, talk } = await talking(t, { "/api/hub": { ...INDEX, units: [] } }, []);
	await pass("its first word", () => given.length);
	assert.match(given[0]!, /"say":"Nothing else waits on him/);
	talk.stop();
	await talk.over;
});

test("the-hypervisor-is-talked-to-by-voice#P4: the talk's page opens for this machine alone, and a second one ends the talk of the first", async (t) => {
	const over: string[] = [];
	const served = await serve({
		port: 0,
		at: ["https://laptop.tailnet:8378"],
		begin: (_, screen) => {
			const ended = Promise.withResolvers<View>();
			const name = `talk ${over.length + 1}`;
			return { stirred() {}, replied() {}, over: ended.promise, stop: () => (over.push(name), screen.over({ usd: 0 } as View), ended.resolve({ usd: 0 } as View)) };
		},
	});
	t.after(() => served.close());
	const own = served.url.slice(0, -1);
	const get = (headers: Record<string, string>) => fetch(served.url, { headers }).then(({ status }) => status);
	assert.deepEqual([await get({}), await get({ Origin: "https://elsewhere.example" })], [200, 403]);
	const page = (origin: string, host?: string) => new WebSocket(own.replace("http", "ws"), { origin, ...(host ? { headers: { Host: host } } : {}) });
	for (const [origin, host] of [["https://elsewhere.example"], [own, "elsewhere.example"]] as const) await assert.rejects(once(page(origin, host), "open"), `${origin} by ${host}`);
	const first = page(own);
	await once(first, "open");
	first.send('{"type":"ready"}');
	const second = page("https://laptop.tailnet:8378", "laptop.tailnet:8378");
	await once(second, "open");
	const closed = once(first, "message", { signal: AbortSignal.timeout(5000) });
	second.send('{"type":"ready"}');
	assert.equal(JSON.parse(String((await closed)[0])).type, "over", "the first page is told to close its microphone");
	assert.deepEqual(over, ["talk 1"]);
});

/** The page's microphone, off the audio thread: each second given it is a level in dB, and it answers with what it let out. */
function microphone() {
	const RATE = 48_000;
	const made: Record<string, new () => { port: { postMessage(said: object): void; onmessage(told: object): void }; process(input: Float32Array[][], output: Float32Array[][]): boolean }> = {};
	const said: { stirred?: true }[] = [];
	class AudioWorkletProcessor {
		port = { postMessage: (message: object) => void said.push(message), onmessage: (_: object) => {} };
	}
	vm.runInNewContext(readFileSync(new URL("../src/talk/mic.js", import.meta.url), "utf8"), { sampleRate: RATE, AudioWorkletProcessor, registerProcessor: (name: string, made_: never) => (made[name] = made_), Float32Array, Int16Array, Math });
	const mic = new made.mic!();
	return {
		stirs: () => said.filter(({ stirred }) => stirred).length,
		open: (open: boolean) => mic.port.onmessage({ data: { open } }),
		/** What was let out of `seconds` at `db`: how many blocks had a sound, and how many of those as loud as he speaks. */
		hear(seconds: number, db: number) {
			let [sound, his] = [0, 0];
			for (let i = 0; i < (seconds * RATE) / 128; i++) {
				const block = new Float32Array(128).map((_, j) => Math.sqrt(2) * 10 ** (db / 20) * Math.sin(j));
				const out = new Float32Array(128);
				mic.process([[block]], [[out]]);
				const loudest = Math.max(...out);
				sound += +(loudest > 0);
				his += +(loudest > 0.05);
			}
			return { sound, his };
		},
	};
}

test("the-hypervisor-is-talked-to-by-voice#P4: while no line is open the microphone lets nothing out, and says that he may have spoken; his first words then come first", () => {
	const mic = microphone();
	assert.equal(mic.hear(5, -55).sound, 0);
	assert.equal(mic.stirs(), 0, "a quiet room is not him");
	assert.equal(mic.hear(1, -20).sound, 0);
	assert.equal(mic.stirs(), 1);
	mic.hear(3, -55);
	mic.open(true);
	const { his } = mic.hear(5, -55);
	assert.ok(his > 350, `of the 375 blocks he spoke before the line was open, ${his} were let out`);
	mic.open(false);
	assert.equal(mic.hear(1, -20).sound, 0);
});

test("a game that hums on is the room, and he is heard over it", () => {
	const mic = microphone();
	mic.hear(20, -35);
	const before = mic.stirs();
	mic.open(false);
	mic.hear(20, -35);
	assert.equal(mic.stirs(), before);
	mic.hear(1, -15);
	assert.equal(mic.stirs(), before + 1);
});

test("the mind reads what a branch changes against the main one, one file's diff of it, and that a merged one is on main", async (t) => {
	const dir = mkdtempSync(path.join(tmpdir(), "hv-changes-"));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	const git = (...args: string[]) => execFileSync("git", ["-C", dir, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", ...args], { stdio: "pipe" });
	const commit = (file: string, text: string, subject: string) => (writeFileSync(path.join(dir, file), text), git("add", file), git("commit", "-m", subject));
	git("init", "-b", "master");
	commit("a.txt", "one\n", "The start");
	git("switch", "-c", "ticket/notice");
	commit("a.txt", "two\n", "The notice says two");
	git("switch", "master");
	commit("b.txt", "beside\n", "Beside it");
	const changes = async (params: object) => resultText((await changesTool(dir).execute("call", { dir, ...params } as never, undefined, undefined, undefined as never)) as never);
	const all = await changes({ branch: "ticket/notice" });
	assert.match(all, /The notice says two[\s\S]*a\.txt/);
	assert.doesNotMatch(all, /Beside it|b\.txt/);
	assert.match(await changes({ branch: "ticket/notice", file: "a.txt" }), /-one\n\+two/);
	git("merge", "--no-ff", "-m", "merge", "ticket/notice");
	assert.match(await changes({ branch: "ticket/notice" }), /is on the main branch already/);
});
