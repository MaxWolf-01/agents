// A talk by voice around its core (tests/properties/talk.test.ts): what a voice is given of what waits on max, where his
// answer goes, who may open the talk's page, and what its microphone lets out. The voice's service is a stand-in, and
// so is the hub.

import assert from "node:assert/strict";
import { cpSync, appendFileSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import http from "node:http";
import path from "node:path";
import { EventEmitter, once } from "node:events";
import { test, type TestContext } from "node:test";
import vm from "node:vm";
import { WebSocket } from "ws";
import { type Answer, type Decision, due, type Effect, type Event, HIMSELF, HYPERVISOR, RESTS_MS, start, type Place, type Placing, type State, step } from "../src/talk/core.ts";
import { asked, decide } from "../src/talk/decide.ts";
import { mind } from "../src/talk/mind.ts";
import { names } from "../src/talk/names.ts";
import { startTalk, type View } from "../src/talk/run.ts";
import { serve } from "../src/talk/server.ts";
import { logTo, memoryOf } from "../src/talk/talks.ts";
import type { Hears, Voice } from "../src/talk/voice.ts";
import { hearWords, say, type Words } from "../src/talk/word.ts";
import { standInAnthropic } from "./stand-in-anthropic.ts";
import { standInHub } from "./stand-in-hub.ts";

const [APP, WORK, SMALL] = ["efefefef-0000-4000-8000-000000000001", "efefefef-0000-4000-8000-000000000002", "efefefef-0000-4000-8000-000000000003"];
const question = (headline: string, more: object = {}) => ({ handle: "Q1", kind: "question", written: 1_798_100_000, headline, detail: "", recap: "", unblocks: "", options: [], links: [], ...more });
const unit = (id: string, project: string, title: string, ask: object) => ({ unit: id, session: id, state: "idle", project, title, asks: [ask] });
const INDEX = {
	units: [
		unit(SMALL, "app", "Colours", question("Which grey?")),
		unit(WORK, "intake", "Forms", question("Merge the triage form?", { detail: "For the Helfer\nLine's nurses." })),
		unit(APP, "app", "Upload retries", question("Does a third failure tell the user?", { recap: "<p>4 of 210 failed</p>", links: [{ text: "The notice", href: "file:///tmp/notice.html" }] })),
	],
	life: { items: [], failed: [] },
	queue: {},
	peers: [],
};

/** A talk with a stand-in voice, on a clock run forward. `reads` is what each reading of his words answers, and `places` what the mind says of whom they are for, in turn; the first `refused` lines do not open, and what is for the hypervisor gets there once it `arrives`. */
async function talking(t: TestContext, answers: object, reads: Partial<Decision>[], { refused = 0, dir = "", radar = "", arrives = Promise.resolve(), places = [] as (string | Promise<string>)[] } = {}) {
	const hub = await standInHub(t, { "/api/hub": INDEX, "/api/token": { token: "t" }, "/api/type": { ok: true }, "/api/queue": { ok: true, mark: null }, ...answers });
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
	const voice: Voice = {
		async open(opening, _, hears) {
			take("open")(opening);
			if (refused-- > 0) {
				hears.closed("the handshake failed");
				throw new Error("the handshake failed");
			}
			const began = Date.now();
			line = hears;
			return { instruct: take("instruct"), know: take("know"), tell: take("tell"), close: () => (lines.push(Date.now() - began), hears.closed("closed")) };
		},
	};
	const told: string[] = [];
	/** What of it waits in its inbox, and starts no turn. */
	const waits: string[] = [];
	const past = dir ? memoryOf(dir, Date.now()) : undefined;
	const words: Words = new EventEmitter();
	const hearing = await hearWords(hub.store, words);
	t.after(() => hearing.close());
	const written: string[] = [];
	const talk = startTalk(
		{
			hub: hub.config,
			store: hub.store,
			tell: (text, wait) => arrives.then(() => void (told.push(text), wait && waits.push(text))),
			mind: { see() {}, radar: async () => radar, brief: async ({ title }) => `Read ahead on "${title}".`, answer: async (_, about) => `Looked up on "${about?.title}".`, place: async (question) => (take("place")(question), places.length ? places.shift()! : '{"to": "hypervisor"}'), close() {} },
			voice,
			words,
			decide: async (state: State) => (take("read")(asked(state)), { holds: "nothing", wants: "nothing", ...reads.shift() }),
			prompt: "Be short.",
			...(past ? { past, log: (line: object) => void written.push(JSON.stringify(line)) } : {}),
			pageOf: (href) => `https://hub/f${new URL(href).pathname}`,
		},
		undefined as never,
		{ state: (view) => views.push(view), show: ({ href }) => shown.push(href), unheard: () => void shown.push("he hears nothing"), hangup() {}, over: (view) => views.push(view) },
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
	const { over } = talk;
	if (past) talk.over = over.then((last) => (appendFileSync(past.file, written.map((line) => `${line}\n`).join("")), last));
	return { hub, given, views, shown, told, waits, talk, lines, pass, has, hears: () => line };
}

test("what names Helferline is brought up whole, and his answer to it reaches the session that asked", async (t) => {
	const { hub, given, pass, has, hears, talk } = await talking(t, {}, [{ wants: "next" }, { wants: "ask" }, { holds: "answer", wants: "nothing" }], { radar: "The Helferline form is late." });
	await pass("the first item", has("Does a third failure tell the user?"));
	assert.ok(given[0]!.startsWith("open") && given[0]!.includes("4 of 210 failed"), "the line opens on the most important, with what it rests on");
	assert.match(given[0]!, /His open sessions, 3\..*Forms\. asks: Merge the triage form\?/s);
	await pass("the radar", has("The Helferline form is late."));
	hears().heard("What was that about Helferline? Next.");
	await pass("the item of Helferline", has(/^instruct.*Bring this up now.*Merge the triage form\?.*For the Helfer\nLine's nurses\./s));
	assert.ok(has(/^read.*What was that about Helferline\? Next\./s)(), "what reads the talk is given his words as he said them");
	await pass("what the mind read ahead of it", has('Read ahead on "Merge the triage form?".'));
	hears().heard("Is it green?");
	hears().handed("ask1");
	await pass("the answer to his question", has('Looked up on "Merge the triage form?".'));
	hears().said("Should the triage form be merged?");
	hears().heard("Yes, merge it.");
	await pass("the answer", () => hub.posted.length === 2);
	const [skipped, { unit: to, text }] = hub.posted as [object, { unit: string; text: string }];
	assert.deepEqual(skipped, { path: "/api/queue", id: `${APP}/Q1`, act: "skip" }, "what he passes over goes to the foot of his list");
	assert.equal(to, WORK);
	assert.match(text, /^Q1: Yes, merge it\./);
	talk.stop();
	await talk.over;
});

test("an answer is typed into the session that asked, in his words, marked as spoken; the page of what is spoken of is shown, and the least of it is brought up once he asks", async (t) => {
	const { hub, given, shown, pass, has, hears, talk } = await talking(t, {}, [{ holds: "answer", wants: "nothing" }, { holds: "answer", wants: "nothing" }, { wants: "next" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	assert.deepEqual(shown, ["https://hub/f/tmp/notice.html"]);
	hears().said("Should a third failure tell the user?");
	hears().heard("Yes, but only once a day.");
	await pass("the answer", () => hub.posted.length);
	const [{ path: at, unit: to, text }] = hub.posted as [{ path: string; unit: string; text: string }];
	assert.deepEqual([at, to], ["/api/type", APP]);
	assert.match(text, /^Q1: Yes, but only once a day\.\n\n\(max said this aloud, .*"Should a third failure tell the user\?"/s);
	await pass("word that it arrived", has("reached the session that asked"));
	await pass("the last of what presses", has(/^(instruct|tell).*Bring this up now.*Merge the triage form/s));
	hears().heard("Merge it.");
	await pass("the end of what presses", has(/only 1 smaller things/));
	const grey = has(/^(instruct|tell).*Bring this up now.*Which grey/s);
	assert.ok(!grey());
	hears().heard("What else is there?");
	await pass("the smaller one", grey);
	talk.stop();
	await talk.over;
});

test("the-hypervisor-is-talked-to-by-voice#P5: an answer that did not arrive is said to him even where he had said goodbye and the line was gone, and the hypervisor is told of it", async (t) => {
	const { given, pass, has, hears, talk, told, views, lines } = await talking(t, { "/api/type": { error: "its window is gone" } }, [{ holds: "answer", wants: "end" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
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

test("the-hypervisor-is-talked-to-by-voice#P5: where the talk is stopped from outside, the hypervisor is told of an answer the hub then refuses, and of one that still waited for his yes", async (t) => {
	for (const [lasting, why] of [[false, "its window is gone"], [true, "the talk was ended before he said yes to it"]] as const)
		await t.test(why, async (t) => {
			const { pass, has, hears, talk, told, views } = await talking(t, { "/api/type": { error: "its window is gone" } }, [{ holds: "answer", lasting, wants: "nothing" }]);
			await pass("the first item", has("Does a third failure tell the user?"));
			hears().said("Should a third failure tell the user?");
			hears().heard("Yes, merge it.");
			await pass("the answer", () => views.at(-1)!.answers.some(({ fate }) => fate === (lasting ? "asks" : "held")));
			talk.stop();
			assert.deepEqual((await talk.over).answers.map(({ fate, why }) => [fate, why]), [["unsent", why]]);
			assert.equal(told.length, 1);
			assert.match(told[0]!, new RegExp(`Does a third failure.*${why}.*Yes, merge it`, "s"));
		});
});

test("an answer to a question of another host goes there, one on his own life to the hypervisor, and what he placed himself outranks how it was judged", async (t) => {
	const [notice] = INDEX.units.filter(({ unit }) => unit === APP);
	const { hub, told, pass, has, hears, talk } = await talking(
		t,
		{
			"/api/hub": { ...INDEX, units: [], life: { items: [{ id: "run", source: "reminders", title: "Go for a run" }] }, queue: { "life/run": { sig: '["Go for a run",null]', place: [1, 1] } }, peers: ["server"] },
			"/h/server/api/hub": { ...INDEX, units: [notice], queue: { [`${APP}/Q1`]: { sig: '["Does a third failure tell the user?",[],1798100000]', place: [1, 0] } } },
			"/h/server/api/type": { ok: true },
		},
		[{ holds: "answer", wants: "nothing" }, { holds: "answer", wants: "nothing" }],
	);
	await pass("what he placed first", has(/"say":"Bring this up now.{0,200}Go for a run/));
	hears().said("You wanted to go for a run.");
	hears().heard("I went this morning.");
	await pass("word to the hypervisor", () => told.length);
	assert.match(told[0]!, /Go for a run.*I went this morning\./s);
	await pass("the other host's question", has(/^instruct.*Bring this up now.*Does a third failure/s));
	hears().said("Does a third failure tell the user?");
	hears().heard("Yes, it does.");
	await pass("the answer", () => hub.posted.length);
	assert.deepEqual(hub.posted.map(({ path, unit }) => [path, unit]), [["/h/server/api/type", APP]]);
	talk.stop();
	await talk.over;
});

test("he hears what his answer was passed on to, and takes it back: its session is told, the hypervisor has his words, and the item is open again", async (t) => {
	const { hub, told, given, pass, has, hears, talk, views } = await talking(t, {}, [{ holds: "answer", wants: "nothing" }, { holds: "aside", wants: "undo" }, { wants: "next" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
	hears().heard("We could plan the week like that.");
	await pass("word of where it went", has(/^instruct.*passed on and to what, naming "Does a third failure tell the user\?"/s));
	hears().heard("No, that was not for them.");
	await pass("word to both", () => told.length && hub.posted.length === 2);
	assert.match(told[0]!, /max said to you: We could plan the week like that\..*first taken for an answer to "Does a third failure tell the user\?"/s);
	const [, back] = hub.posted as { unit: string; text: string }[];
	assert.equal(back!.unit, APP);
	assert.match(back!.text, /takes this back.*"We could plan the week like that\."/s);
	hears().heard("Next.");
	await pass("the item again", () => given.filter((text) => /Bring this up now.*Does a third failure/s.test(text)).length === 2);
	assert.deepEqual(views.at(-1)!.answers.map(({ fate }) => fate).slice(0, 1), ["back"]);
	talk.stop();
	await talk.over;
});

test("what he adds to an answer that waits for his yes joins it whole, also where a reading in between failed and he said an aside", () => {
	const reads = (holds: Decision["holds"], more: object = {}): Event => ({ type: "decided", heard: 0, decision: { holds, wants: "nothing", ...more } });
	const events: [Event, number][] = [
		[{ type: "heard", text: "Release it." }, 0], [reads("answer", { lasting: true }), 1000],
		[{ type: "handed", ask: "ask1" }, 1100], [{ type: "misread", heard: 0 }, 1200], [{ type: "tick" }, 9000],
		[{ type: "said", text: "It goes to every machine. Go ahead?" }, 10_000],
		[{ type: "heard", text: "Watch the road!" }, 12_000], [reads("aside"), 13_000],
		[{ type: "heard", text: "And have them write the notes." }, 15_000], [reads("answer"), 16_000],
	];
	const state = events.reduce((state, [event, at]) => step(state, "heard" in event ? { ...event, heard: state.heard } : event, at)[0], heard([], { line: "open", current: "b" }));
	assert.equal(state.holding?.answer.words, "Release it. And have them write the notes.");
});

test("what is let go unanswered, with what he had added to it, is part of no later answer", () => {
	const answer = { item: "a", words: "Do it.", asked: "" };
	const open = heard(["Do it.", "Every week.", "Hm."], { line: "open", heard: 3, read: 2, reading: 3, seen: 2, fresh: 3, taken: 1, pending: { answer, from: 1, after: 1, asksWhom: true }, holding: { answer: { ...answer, words: "Do it. Every week." }, from: 1, to: 2, due: 0 } });
	const [rested, [gone]] = step(open, { type: "tick" }, 60_000);
	assert.ok(gone?.type === "deliver" && gone.answer.item === HYPERVISOR.id && gone.answer.words === "Do it. Every week.", JSON.stringify(gone));
	const [next] = step(rested, { type: "decided", heard: 3, decision: { holds: "hypervisor", from: 2, wants: "nothing" } }, 60_001);
	assert.equal(next.holding?.answer.words, "Hm.");
});

test("what he takes back while the hub still has it is taken back once it has arrived, and goes nowhere where it does not", () => {
	const answer = { item: "a", words: "Merge it.", asked: "" };
	const [undone, first] = step(heard(["Merge it.", "No, not for them."], { line: "open", heard: 2, reading: 2, taken: 1, sending: [answer] }), { type: "decided", heard: 2, decision: { holds: "aside", wants: "undo" } }, 10);
	assert.ok(first.every(({ type }) => type === "know"));
	const sentTo = (event: Event) => step(undone, event, 20)[1].flatMap((effect) => (effect.type === "deliver" ? [[effect.answer.item, effect.answer.takesBack ?? false]] : []));
	assert.deepEqual(sentTo({ type: "sent", answer }), [["a", true], [HYPERVISOR.id, false]]);
	assert.deepEqual(sentTo({ type: "refused", answer, why: "gone" }), [[HYPERVISOR.id, false]]);
});

test("an item is named by words of its title that no other item has, close together, however they are bent, or by its session's code; not by a word that falls in long talk", () => {
	const gate = { id: "a", title: "Let the search gate into the main branch?", material: "", code: "k7m4" };
	const all = [gate, { id: "b", title: "Which branch is cut first?", material: "The main one, or the other." }];
	const named = (text: string) => names(text, gate, all);
	assert.ok(named("Before that, the search gates: that is fine."));
	assert.ok(named("Tell K seven, M four that it's fine."));
	assert.ok(!named("The main branch is fine."), "words that another item has too");
	assert.ok(!named("And then I would like to search through all of these days with you and see what I could do in the next two hours or so"));
});

/** What the hub answers once `mark` is on the upload's notice. */
const marked = (mark: object) => ({ ...INDEX, queue: { [`${APP}/Q1`]: mark } });
const MARCH = Date.parse("2027-03-01T08:00:00Z") / 1000;

test("what he puts off goes to the hypervisor's window in his words, and the talk goes on; he hears why it was not put off, and until when once his list has it", async (t) => {
	const { hub, given, told, waits, pass, has, hears, talk } = await talking(t, {}, [{ holds: "aside", wants: "putoff" }, { holds: "aside", wants: "putoff", item: `${APP}/Q1` }, { holds: "answer", done: true }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
	hears().heard("Not before the first of March.");
	await pass("the next item", has(/Bring this up now.*Merge the triage form/s));
	assert.match(told.join("\n"), new RegExp(`puts this off.*"Does a third failure tell the user\\?" \\(${APP}/Q1\\)\\. Not before the first of March\\.`, "s"));
	assert.deepEqual([waits, hub.posted], [[], []], "which starts a turn there, and only there it is put off");
	assert.ok(!given.some((text) => /off his list|first of March/.test(text) && !text.startsWith("read")), "nobody claims that it is done");
	await say(hub.store, { item: `${APP}/Q1`, text: "It is due on Thursday." });
	await pass("why not", has(/did NOT put "Does a third failure tell the user\?" off as he wanted, for this: It is due on Thursday\./));
	hears().heard("All the same.");
	await pass("the reading, told of the refusal with the form in hand", has(/^read.*Merge the triage form\? \(the one in hand\).*He put \\"Does a third failure tell the user\?\\" off, and was told why that was not done.*All the same/s));
	await pass("his word on it", () => told.length === 2);
	assert.match(told[1]!, new RegExp(`puts this off.*\\(${APP}/Q1\\)\\. All the same\\.`, "s"));
	hub.answers["/api/hub"] = marked({ act: "later", until: MARCH });
	hub.tell("queue");
	await pass("until when", has(/"Does a third failure tell the user\?" is off his list now, put off until Mon, 1 Mar 2027, 09:00/));
	hears().said("Merge the triage form?");
	hears().heard("I merged it this morning.");
	await pass("word that it is done", has(/Merge the triage form\?" is marked done/));
	assert.deepEqual(hub.posted, [{ path: "/api/queue", id: `${WORK}/Q1`, act: "done", word: "I merged it this morning." }]);
	talk.stop();
	await talk.over;
	await assert.rejects(say(hub.store, { item: `${APP}/Q1`, text: "It is due on Thursday." }), /no talk runs now/);
});

test("what he put off he has back: from his list once it is off it, and from the hypervisor's window before", async (t) => {
	const { hub, told, pass, has, hears, talk } = await talking(t, {}, [{ holds: "aside", wants: "putoff" }, { holds: "aside", wants: "undo" }, { holds: "aside", wants: "putoff" }, { holds: "aside", wants: "undo" }]);
	const next = has(/Bring this up now.*Merge the triage form/s);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
	hears().heard("Next week.");
	await pass("the next item", next);
	hub.answers["/api/hub"] = marked({ act: "later", until: MARCH });
	hub.tell("queue");
	await pass("until when", has(/off his list now/));
	hears().heard("No, put it back.");
	await pass("the act", () => hub.posted.length);
	assert.deepEqual(hub.posted, [{ path: "/api/queue", id: `${APP}/Q1`, act: "take-back" }]);
	assert.ok(!has(/on his list again/)(), "nobody claims it before his list has it");
	hub.answers["/api/hub"] = INDEX;
	hub.tell("queue");
	await pass("word that it is back", has(/Does a third failure tell the user\?" is on his list again/));
	hears().heard("That form, next week.");
	await pass("the form in the window", () => told.length === 2);
	hears().heard("No, leave it.");
	await pass("word of that in the window", () => told.length === 3);
	assert.match(told[2]!, /wants back on his list what he put off.*"Merge the triage form\?"/);
	await pass("word of it", has(/"Merge the triage form\?" is on his list, and stays there/));
	assert.equal(hub.posted.length, 1);
	talk.stop();
	await talk.over;
});

test("a new talk remembers the last: what he answered then is not brought up until it changes, what is off his list not at all, and the hypervisor finds each talk in its inbox", async (t) => {
	const dir = mkdtempSync(path.join(tmpdir(), "talks-"));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	const [, form, notice] = INDEX.units;
	const off = { [`${WORK}/Q1`]: { act: "done" } };
	const hub = (headline: string, queue: object = off) => ({ "/api/hub": { ...INDEX, units: [form, { ...notice, asks: [{ ...notice!.asks[0], headline }] }], queue } });
	await t.test("he answers it", async (t) => {
		const { pass, has, hears, talk, told, waits } = await talking(t, {}, [{ holds: "answer" }, { holds: "answer", done: true }], { dir });
		await pass("the first item", has("Does a third failure tell the user?"));
		hears().said("Does a third failure tell the user?");
		hears().heard("Yes, with a notice.");
		await pass("the next item", has(/reached the session that asked.*Bring this up now.*Merge the triage form/s));
		hears().said("Merge the triage form?");
		hears().heard("That's merged.");
		await pass("word that it is done", has(/is marked done/));
		talk.stop();
		await talk.over;
		assert.match(told.at(-1)!, /talk by voice.*max: Yes, with a notice\./s);
		assert.deepEqual(waits, told, "and starts no turn there");
	});
	await t.test("he puts one off", async (t) => {
		const dir = mkdtempSync(path.join(tmpdir(), "talks-"));
		t.after(() => rmSync(dir, { recursive: true, force: true }));
		const { pass, has, hears, talk } = await talking(t, {}, [{ holds: "aside", wants: "putoff" }], { dir });
		await pass("the first item", has("Does a third failure tell the user?"));
		hears().said("Should a third failure tell the user?");
		hears().heard("Tomorrow.");
		await pass("word that the hypervisor has it", has(/are with you in your window now/));
		talk.stop();
		await talk.over;
		assert.deepEqual(memoryOf(dir, Date.now()).answered, {}, "which is no answer: it comes up as long as it is on his list");
	});
	await t.test("the next talk", async (t) => {
		const { given, pass, talk } = await talking(t, hub("Does a third failure tell the user?"), [], { dir });
		await pass("the first word", () => given.length);
		assert.match(given[0]!, /talks you two had before.*max: Yes, with a notice\./s);
		assert.match(given[0]!, /"say":"Nothing else waits on him/);
		talk.stop();
		await talk.over;
	});
	await t.test("one after he put back on his list what he had called done", async (t) => {
		const { pass, has, talk } = await talking(t, hub("Does a third failure tell the user?", {}), [], { dir });
		await pass("that item", has(/"say":"Bring this up now.*Merge the triage form/s));
		talk.stop();
		await talk.over;
	});
	await t.test("the one after it changed", async (t) => {
		const { pass, has, talk } = await talking(t, hub("Does a fourth failure tell the user?"), [], { dir });
		await pass("the item", has(/"say":"Bring this up now.*fourth failure/s));
		talk.stop();
		await talk.over;
	});
});

test("a new talk remembers the end of the last three in which he said something, the latest whole, though a log was cut off in the middle of a line", (t) => {
	const dir = mkdtempSync(path.join(tmpdir(), "talks-"));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	const day = (n: number) => Date.parse(`2026-12-0${n}T12:00:00Z`);
	const answer = { item: "a", words: "The first.", asked: "" };
	const said = [["The first."], ["The second, its start.", ..."abcdefgh".split("").map((letter) => letter.repeat(1000)), "The second, its end."], ["The third."], [], ["The fifth."]];
	for (const [i, lines] of said.entries()) {
		const { file } = memoryOf(dir, day(i + 1));
		const log = logTo(file);
		for (const [j, text] of ["Hello.", ...lines].entries()) log({ at: new Date(day(i + 1) + j * 60_000).toISOString(), event: { type: j ? "heard" : "said", text } });
		if (i === 0) for (const event of [{ type: "waiting", items: [{ id: "a", version: "1" }] }, { type: "sent", answer }]) log({ at: new Date(day(1) + 60_000).toISOString(), event });
		if (i === 4) appendFileSync(file, '{"at":"2026-12-05T12:09');
	}
	const { recollection, answered } = memoryOf(dir, day(6));
	assert.deepEqual(answered, { a: "1" }, "what he answered in a talk before those stays answered");
	assert.deepEqual(recollection.match(/The \w+(, its \w+)?\./g), ["The second, its end.", "The third.", "The fifth."]);
	assert.ok(recollection.length < 9000);
});

test("what he says to the hypervisor waits while he pauses to think, and goes to its window as one, in his words", async (t) => {
	const { hub, told, waits, pass, has, hears, talk } = await talking(t, {}, [{ holds: "hypervisor" }, { holds: "hypervisor" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().heard("I would like a day without any of this.");
	const from = Date.now();
	await pass("four seconds", () => Date.now() > from + 4000);
	hears().heard("Sunday, say.");
	await pass("his thought", () => told.length);
	await pass("word of it", has(/is with you in your window now/));
	assert.match(told.join("\n"), /^In a talk by voice, max said to you: I would like a day without any of this\. Sunday, say\.\n\n\(max said this aloud/);
	assert.deepEqual([told.length, waits, hub.posted], [1, [], []]);
	talk.stop();
	await talk.over;
});

test("what he takes back is taken back though the talk is stopped before it has arrived", async (t) => {
	const arrival = Promise.withResolvers<void>();
	const life = { ...INDEX, units: [], life: { items: [{ id: "run", source: "reminders", title: "Go for a run" }] }, queue: { "life/run": { sig: '["Go for a run",null]', place: [1, 1] } } };
	const { told, pass, has, hears, talk } = await talking(t, { "/api/hub": life }, [{ holds: "answer" }, { holds: "aside", wants: "undo" }], { arrives: arrival.promise });
	await pass("the item", has(/Bring this up now.*Go for a run/s));
	hears().said("You wanted to go for a run.");
	hears().heard("Plan the week like that.");
	await pass("the reading", has(/^read/));
	const from = Date.now();
	await pass("the answer on its way", () => Date.now() > from + 5000);
	hears().heard("No, that was not for them.");
	await pass("word that it waits", has(/taken back as soon as it has arrived/));
	talk.stop();
	arrival.resolve();
	await talk.over;
	assert.match(told[0]!, /^On "Go for a run".*: Plan the week like that\./);
	for (const word of [/^On "Go for a run".*: max takes this back/, /^In a talk by voice, max said to you: Plan the week like that\./]) assert.ok(told.slice(1).some((text) => word.test(text)), String(word));
});

test("a voice that breaks off again and again is tried ever less often, and the page says why", async (t) => {
	const { given, pass, hears, talk, views } = await talking(t, {}, []);
	const opened = () => given.filter((text) => text.startsWith("open")).length;
	const tries: number[] = [];
	await pass("the sixth try", () => {
		if (opened() > tries.length) {
			tries.push(Date.now());
			hears().closed("the quota is used up");
		}
		talk.stirred();
		return tries.length === 6;
	});
	const waits = tries.slice(1).map((at, i) => at - tries[i]!);
	assert.ok(waits.every((wait, i) => i === 0 || wait > waits[i - 1]!), `it waited ${waits.join(", ")} ms`);
	assert.equal(views.at(-1)!.trouble, "The voice broke off: the quota is used up");
	talk.stop();
	await talk.over;
});

test("a line that does not open is tried again, and what he says meanwhile opens none beside it", async (t) => {
	const { given, pass, has, hears, talk } = await talking(t, {}, [], { refused: 2 });
	const opened = () => given.filter((text) => text.startsWith("open")).length;
	await pass("the line", () => (talk.stirred(), hears()));
	hears().said("Does a third failure tell the user?");
	const from = Date.now();
	await pass("ten seconds", () => Date.now() > from + 10_000);
	assert.equal(opened(), 3);
	assert.ok(has("Does a third failure tell the user?")());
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
	const stops = new EventEmitter();
	const served = await serve({
		port: 0,
		at: ["https://laptop.tailnet:8378/"],
		past: () => ({ dir: "talks", talks: [{ from: "", to: "", lines: [{ who: "max", text: "Merge it." }] }] }),
		begin: (_, screen) => {
			const ended = Promise.withResolvers<View>();
			const name = `talk ${over.length + 1}`;
			return { stirred() {}, over: ended.promise, stop: () => (over.push(name), stops.emit("stop"), screen.over({ usd: 0 } as View), ended.resolve({ usd: 0 } as View)) };
		},
	});
	t.after(() => served.close());
	const own = served.url.slice(0, -1);
	const get = (file: string, headers: Record<string, string>) =>
		new Promise<{ status?: number; text: string }>((done, failed) => http.get(new URL(file, served.url), { headers, agent: false }, (got) => {
			let text = "";
			got.on("data", (chunk) => (text += chunk)).on("end", () => done({ status: got.statusCode, text }));
		}).on("error", failed));
	for (const [file, holds] of [["/", "<title>"], ["/talks.json", "Merge it."]] as const) {
		const own = await get(file, {});
		assert.ok(own.status === 200 && own.text.includes(holds), file);
		for (const headers of [{ Origin: "https://elsewhere.example" }, { Host: "elsewhere.example" }] as Record<string, string>[]) assert.ok(!(await get(file, headers)).text.includes(holds), `${file} for ${JSON.stringify(headers)}`);
	}
	const sheets = [...(await get("/tokens.css", {})).text.matchAll(/@import "([^"]+)"/g)].map(([, file]) => file!);
	assert.ok(sheets.length, "the house style is in several files");
	for (const file of sheets) assert.equal((await get(file, {})).status, 200, `${file}, which the page's colours are in`);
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
	const gone = once(stops, "stop", { signal: AbortSignal.timeout(5000) });
	second.close();
	await gone;
	assert.deepEqual(over, ["talk 1", "talk 2"], "with its page gone the second is over too");
});

/** A talk on two items in which he said `lines`, the last of them not read yet. */
const heard = (lines: string[], more: Partial<State> = {}): State => ({
	...start(0),
	items: [{ id: "a", version: "1", title: "Merge the form?", material: "about the form" }, { id: "b", version: "1", title: "Release it?", material: "about the release" }],
	current: "a",
	voiced: 1,
	raised: { a: 0 },
	lines: lines.map((text, i) => ({ n: i + 1, who: "max", text, at: i, to: i })),
	...more,
});

/** `state` after `events`, each at its time, and all that was done; each reading is of all he said by then. */
const run = (state: State, ...events: [Event, number][]) =>
	events.reduce<[State, Effect[]]>(([state, all], [event, at]) => {
		const [next, effects] = step(state, event.type === "decided" ? { ...event, heard: state.heard } : event, at);
		return [next, [...all, ...effects]];
	}, [state, []]);
const reads = (holds: Decision["holds"], more: Partial<Decision> = {}): Event => ({ type: "decided", heard: 0, decision: { holds, wants: "nothing", ...more } });
const says = (text: string): Event => ({ type: "heard", text });
const delivered = (effects: Effect[]) => effects.flatMap((effect) => (effect.type === "deliver" ? [effect.answer] : []));
const wentTo = (effects: Effect[]) => delivered(effects).map(({ item, words, takesBack }) => [item, words, takesBack ?? false]);

test("what he takes back while an answer waits for his yes is that answer, and nothing that arrived before it", () => {
	const merged = { item: "a", words: "Merge it.", asked: "" };
	const [asks] = run(heard([], { line: "open", current: "b", arrived: [merged] }), [says("Release it."), 0], [reads("answer", { lasting: true }), 1000], [{ type: "tick" }, 9000]);
	assert.equal(asks.pending?.answer.words, "Release it.");
	for (const holds of ["hypervisor", "answer"] as const) {
		const [undone, out] = run(asks, [says("No, not that. Plan the week instead."), 12_000], [reads(holds, { wants: "undo" }), 13_000]);
		assert.deepEqual(wentTo(out), [], holds);
		assert.match(JSON.stringify(out), /Nothing was sent on .{0,3}Release it\?/);
		assert.deepEqual([undone.pending, undone.holding?.answer.words], [undefined, "No, not that. Plan the week instead."]);
	}
});

test("what went to an item and he then takes back goes to the hypervisor, but for what a revert does not undo", () => {
	for (const lasting of [false, true]) {
		const [first, sent] = run(heard([], { line: "open" }), [says("Plan the week like that."), 0], [reads("answer", { lasting }), 1000], [{ type: "tick" }, 9000]);
		const [yes, out] = lasting ? run(first, [{ type: "said", text: "I plan the week like that. Go ahead?" }, 10_000], [says("Yes."), 12_000], [reads("nothing", { word: "yes", saidBack: true }), 13_000]) : [first, sent];
		const [answer]: Answer[] = delivered(out);
		const [, back] = run(yes, [{ type: "sent", answer: answer! }, 14_000], [says("No, that was not for them."), 16_000], [reads("aside", { wants: "undo" }), 17_000]);
		const words = "Plan the week like that.";
		assert.deepEqual(wentTo(back), [["a", words, true], ...(lasting ? [] : [[HYPERVISOR.id, words, false]])]);
	}
});

/** The talk after `lines`, each read as `read`, once the mind was asked whom they are for; and what it was asked. */
const asking = (lines: string[], read: Partial<Decision>, state = heard([], { line: "open" })): [State, Placing] => {
	const [asks, out] = run(state, ...lines.flatMap((text, i): [Event, number][] => [[says(text), i * 3000], [reads("answer", read), i * 3000 + 1000]]), [{ type: "tick" }, 60_000]);
	assert.deepEqual(wentTo(out), [], "nothing goes out before the mind has said whom it is for");
	assert.match(JSON.stringify(out), /whom it is for is being looked at/, "and he hears at once that it is looked at");
	return [asks, out.find((effect) => effect.type === "place")!.placing];
};
const place = (placing: Placing, place: Place): [Event, number] => [{ type: "placed", placing, place }, 65_000];

test("whom his words are for is asked of the mind where the reading is not sure, names what was not spoken of, or finds no item; and not where he answers what was brought up", () => {
	asking(["Yes, do that."], { unsure: true });
	asking(["Yes, do that."], { item: "b" });
	asking(["Yes, do that."], { item: null });
	const [, sure] = run(heard([], { line: "open" }), [says("Yes, do that."), 0], [reads("answer"), 1000], [{ type: "tick" }, 9000]);
	assert.deepEqual(wentTo(sure), [["a", "Yes, do that.", false]]);
});

test("what he says has shipped already needs no yes, and is marked done where it was for an item; what is still to be done waits for his yes", () => {
	for (const [to, went] of [["b", "b"], [HYPERVISOR.id, HYPERVISOR.id]] as const) {
		const [asks, placing] = asking(["That's shipping already."], { item: "b", lasting: true, unsure: true });
		assert.deepEqual(delivered(run(asks, place(placing, { to, done: true }))[1]).map(({ item, words, done }) => [item, words, done ?? false]), [[went, "That's shipping already.", to === "b"]]);
	}
	const [asks, placing] = asking(["Ship that."], { item: "b", lasting: true });
	const [waits, back] = run(asks, place(placing, { to: "b" }));
	assert.deepEqual([wentTo(back), waits.pending?.answer.item], [[], "b"]);
	assert.match(JSON.stringify(back), /cannot be taken back.*Release it\?/);
	const [, sent] = run(waits, [{ type: "said", text: "It goes to every machine. Go ahead?" }, 66_000], [says("Yes."), 68_000], [reads("nothing", { word: "yes", saidBack: true }), 69_000]);
	assert.deepEqual(wentTo(sent), [["b", "Ship that.", false]]);
});

test("an answer read as done and as what a revert does not undo is the mind's to settle, though its item was spoken of", () => {
	const [asks, placing] = asking(["I've released that, and now tell everybody."], { done: true, lasting: true });
	assert.deepEqual(wentTo(run(asks, place(placing, { to: "a" }))[1]), []);
});

test("what he thought aloud before an answer goes to the hypervisor, and the answer alone to its item, but for what waits for his yes", () => {
	const lines = ["We could plan the week.", "And those are merged already."];
	const [asks, placing] = asking(lines, { item: null });
	assert.deepEqual(wentTo(run(asks, place(placing, { to: "a", from: 2, done: true }))[1]), [[HYPERVISOR.id, lines[0], false], ["a", lines[1], false]]);
	const [lasting, all] = asking(lines, { item: null, lasting: true });
	const [waits, out] = run(lasting, place(all, { to: "a", from: 2, done: true }));
	assert.deepEqual([wentTo(out), waits.pending?.answer.words], [[], lines.join(" ")]);
});

test("what he said to himself goes to nobody, and a talk he was ending then ends", () => {
	const [asks, placing] = asking(["No, the left window."], { item: null });
	const [after, out] = run(asks, place(placing, { to: HIMSELF }));
	assert.deepEqual([out.map(({ type }) => type), after.placing], [["instruct"], []]);
	assert.equal(run({ ...asks, ending: true }, place(placing, { to: HIMSELF }))[0].over, true);
});

test("where the mind cannot tell he is asked once, his word goes along to it, and what nobody can tell the hypervisor has, with what it may be about", () => {
	const [asks, first] = asking(["Take the first one."], { item: "b" });
	const [asked, question] = run(asks, place(first, {}));
	assert.match(JSON.stringify(question), /Ask him in one short sentence whom or what that is for/);
	const [again, out] = run(asked, [says("The form."), 70_000], [reads("nothing", { word: "yes" }), 71_000], [{ type: "tick" }, 75_000]);
	const { placing } = out.find((effect) => effect.type === "place")!;
	assert.deepEqual([placing.answer.words, placing.asked], ["Take the first one. The form.", true]);
	assert.deepEqual(wentTo(run(again, place(placing, { to: "a" }))[1]), [["a", "Take the first one. The form.", false]]);
	const [, given] = run(again, place(placing, {}));
	assert.deepEqual(wentTo(given), [[HYPERVISOR.id, "Take the first one. The form.", false]]);
	const [, none] = run(asked, [says("Nobody, never mind."), 70_000], [reads("nothing", { word: "no" }), 71_000]);
	assert.deepEqual(wentTo(none), []);
	assert.deepEqual(wentTo(run(asked, [says("No, do not send that."), 70_000], [reads("aside", { wants: "undo" }), 71_000])[1]), []);
	assert.match(JSON.stringify(none), /Nothing was sent of/);
	const [, left] = run(asked, [{ type: "closed" }, 70_000]);
	assert.deepEqual(delivered(left).map(({ item, words, perhaps }) => [item, words, perhaps]), [[HYPERVISOR.id, "Take the first one.", "Release it?"]]);
	const [, lasting] = run({ ...asked, lasting: [1] }, [{ type: "closed" }, 70_000]);
	assert.deepEqual(wentTo(lasting), [], "but what a revert does not undo goes nowhere");
	assert.match(JSON.stringify(lasting), /open.*Nothing was sent of/, "and he is told, since nothing brings it up again");
});

test("what he says while the mind looks goes with it where that could not tell; he takes back what it looks at, and a talk that stops leaves it with the hypervisor", () => {
	const [asks, placing] = asking(["Those are fine."], { unsure: true });
	const more: [Event, number][] = [[says("The form, I mean."), 61_000], [reads("answer"), 62_000]];
	const [joined, out] = run(run(asks, ...more)[0], [{ type: "placed", placing, place: {} }, 62_500], [{ type: "tick" }, 70_000]);
	assert.deepEqual([joined.placing[0]?.answer.words, wentTo(out)], ["Those are fine. The form, I mean.", []]);
	const [longer] = run(asks, ...more, [{ type: "placed", placing, place: {} }, 62_500], [says("Merge them."), 63_000], [reads("answer"), 64_000], [{ type: "tick" }, 70_000]);
	assert.equal(longer.placing[0]?.answer.words, "Those are fine. The form, I mean. Merge them.");
	const [undone, said] = run(asks, [says("No, forget that."), 61_000], [reads("aside", { wants: "undo" }), 62_000]);
	assert.match(JSON.stringify(said), /Nothing was sent of/);
	assert.deepEqual(run(undone, place(placing, { to: "a" }))[1], []);
	assert.deepEqual(wentTo(run(asks, [{ type: "stop" }, 61_000])[1]), [[HYPERVISOR.id, "Those are fine.", false]]);
	const [passed] = run({ ...asks, taken: 1, arrived: [{ item: "b", words: "Release it.", asked: "" }] }, [says("No, not for the release."), 61_000], [reads("aside", { wants: "undo", item: "b" }), 62_000]);
	assert.deepEqual([passed.placing.length, passed.sending.map(({ item, takesBack }) => [item, takesBack])[0]], [1, ["b", true]], "but where he names one that arrived, it is that");
});

test("a talk that stops while the mind looks at what cannot be undone leaves it with the hypervisor's window, with what it may be about", async (t) => {
	const { pass, has, hears, talk, told } = await talking(t, {}, [{ holds: "answer", item: `${WORK}/Q1`, lasting: true }], { places: [new Promise(() => {})] });
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().heard("Ship that.");
	await pass("the question to the mind", has(/^place/));
	talk.stop();
	await talk.over;
	assert.match(told[0]!, /^max said something to you aloud, or about "Merge the triage form\?".*did not reach you: the talk was ended before he said yes.*Ship that\./);
});

test("what a revert does not undo is let go, and he is told, where he has gone on to something else by the time its item is known", () => {
	const [asks, placing] = asking(["Ship that."], { item: "b", lasting: true });
	const [held] = run(asks, [says("The form is fine."), 61_000], [reads("answer"), 62_000]);
	const [, out] = run(held, [{ type: "placed", placing, place: { to: "b" } }, 62_500]);
	assert.deepEqual(wentTo(out), []);
	assert.match(JSON.stringify(out), /Nothing was sent of .{0,3}Ship that/);
});

test("what he puts off goes by the item the mind names, and to the hypervisor as his words where that is none", () => {
	const [asks, placing] = asking(["That one next week."], { holds: "aside", wants: "putoff", item: "b", unsure: true });
	assert.deepEqual(putoffs(run(asks, place(placing, { to: "a" }))[1]), [["a", "That one next week.", "off"]]);
	assert.deepEqual(putoffs(run(asks, place(placing, { to: HYPERVISOR.id }))[1]), [[HYPERVISOR.id, "That one next week.", "answer"]]);
	const [asked] = run(asks, place(placing, {}));
	const [again, out] = run(asked, [says("The form."), 70_000], [reads("nothing", { word: "yes" }), 71_000], [{ type: "tick" }, 75_000]);
	assert.deepEqual(putoffs(run(again, place(out.find((effect) => effect.type === "place")!.placing, { to: "a" }))[1]), [["a", "That one next week. The form.", "off"]], "also once he has said whom he meant");
	const [both, beside] = asking(["Blue, and the rest next week."], { wants: "putoff", item: "b" });
	assert.deepEqual(putoffs(run(both, place(beside, { to: "a" }))[1]), [["a", "Blue, and the rest next week.", "off"], ["a", "Blue, and the rest next week.", "answer"]]);
	const [ships, lasting] = asking(["Ship it, and the notes next week."], { wants: "putoff", item: "b", lasting: true });
	const [waits, off] = run(ships, place(lasting, { to: "a" }));
	assert.deepEqual([putoffs(off), waits.pending?.answer.item], [[["a", "Ship it, and the notes next week.", "off"]], "a"], "also where the answer waits for his yes");
});

test("where he hears nothing the voice falls silent at once and the page says so, and what he had answered still goes its way", async (t) => {
	const { hub, shown, pass, has, hears, talk, lines, given } = await talking(t, {}, [{ holds: "answer" }, { holds: "aside", wants: "unheard" }]);
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
	hears().heard("Yes.");
	await pass("the reading", has(/^read/));
	const told = given.length;
	hears().heard("I don't hear a word you're saying.");
	await pass("the end", () => shown.includes("he hears nothing"));
	await talk.over;
	assert.equal(lines.length, 1, "the line is closed");
	assert.ok(!given.slice(told).some((text) => /^(instruct|tell|open)/.test(text)), "nothing more is said to him");
	assert.deepEqual(hub.posted.map(({ text }) => String(text).split("\n")[0]), ["Q1: Yes."]);
});

test("where he hears nothing, what waited for his yes is kept, whatever he says beside it", () => {
	const waits: [Event, number][] = [[{ type: "tick" }, 9000], [{ type: "said", text: "Go ahead?" }, 10_000]];
	for (const before of [[], waits]) {
		const [over, out] = run(heard([], { line: "open" }), [says("Release it."), 0], [reads("answer", { lasting: true }), 1000], ...before, [says("Plan the week. I hear nothing."), 20_000], [reads("hypervisor", { wants: "unheard" }), 21_000]);
		assert.deepEqual([over.over, over.unsent.map(({ answer }) => answer.words), wentTo(out)], [true, ["Release it."], [[HYPERVISOR.id, "Plan the week. I hear nothing.", false]]]);
	}
});

test("the mind is given his words with all that waits, and points at what they are for by numbers; he hears that by its name", async (t) => {
	const { hub, given, told, pass, has, hears, talk } = await talking(t, {}, [{ holds: "hypervisor" }, { holds: "hypervisor" }, { holds: "hypervisor" }], { places: ['Here: {"to": 2, "from": 3, "settled": true}', '{"to": "himself"}'] });
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
	hears().heard("A map of all this would be nice.");
	await pass("the first reading", has(/^read/));
	hears().heard("And the form, that's being merged already.");
	await pass("the question to the mind", has(/^place/));
	const question = given.find((text) => text.startsWith("place"))!;
	for (const text of ["1. Does a third failure tell the user? (brought up last)", "2. Merge the triage form?", "3. Which grey?", "1 the voice: Should a third", "2 max: A map of all this", "lines 2, 3 for"]) assert.ok(question.includes(text), `${text} is not in ${question}`);
	await pass("both words", () => told.length && hub.posted.length);
	assert.match(told[0]!, /max said to you: A map of all this would be nice\.\n/);
	assert.deepEqual(hub.posted, [{ path: "/api/queue", id: `${WORK}/Q1`, act: "done", word: "And the form, that's being merged already." }]);
	await pass("its name", has(/"Merge the triage form\?" is marked done/));
	hears().heard("No, the left window.");
	await pass("word that it is for nobody", has(/^instruct.*to himself, as it seems/s));
	assert.deepEqual([told.length, hub.posted.length], [1, 1]);
	talk.stop();
	await talk.over;
});

test("the mind that says whom his words are for has his sessions and his memory at hand, and no way to pass anything on itself", async (t) => {
	const dir = mkdtempSync(path.join(tmpdir(), "mind-"));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	writeFileSync(path.join(dir, "auth.json"), JSON.stringify({ anthropic: { type: "api_key", key: "made-up" } }));
	const model = await standInAnthropic(() => ({ text: '{"to": 1}' }));
	t.after(() => model.close());
	const real = globalThis.fetch;
	t.mock.method(globalThis, "fetch", (url: string | URL | Request, init?: RequestInit) => {
		const { pathname, search } = new URL(url instanceof Request ? url.url : url);
		return real(`${model.url}${pathname}${search}`, init);
	});
	cpSync(path.resolve(import.meta.dirname, "fixtures/pi-optchat-memory"), path.join(dir, "optchat/profiles/hv"), { recursive: true });
	const thinks = await mind({ home: dir, store: dir, hub: { socket: path.join(dir, "none") }, agentDir: dir, tell: async () => assert.fail("it passed something on") });
	t.after(() => thinks.close());
	thinks.see([], [], "max: Yesterday it was the form.");
	assert.deepEqual(await Promise.all([thinks.place("Whom is line 1 for?"), thinks.place("Whom is line 2 for?")]), ['{"to": 1}', '{"to": 1}']);
	assert.equal(model.requests.length, 2);
	for (const { system, tools, messages } of model.requests) {
		assert.ok(tools!.some(({ name }) => name === "sessions") && !tools!.some(({ name }) => name === "tell_hypervisor"), "it can look, and hand nothing on");
		assert.equal(JSON.stringify(messages).match(/Whom is line/g)?.length, 1, "each question stands alone");
		assert.match(JSON.stringify(messages), /His open sessions, 0.*Whom is line \d for/s);
		assert.match(JSON.stringify(messages), /Yesterday it was the form/);
		assert.match(JSON.stringify(system), /0\+1 12-25 13:44\|user: /, "its memory, each line with its time");
		assert.match(JSON.stringify(messages), /Now: \w{3}, \d+ \w{3} \d{4}, /, "and the date by which to tell how old one is");
	}
});

test("where the mind fails, he is asked whom his words are for", async (t) => {
	const fails = Promise.reject(new Error("it took too long"));
	fails.catch(() => {});
	const { pass, has, hears, talk, told, views } = await talking(t, {}, [{ holds: "answer", item: `${WORK}/Q1` }], { places: [fails] });
	await pass("the first item", has("Does a third failure tell the user?"));
	hears().said("Should a third failure tell the user?");
	hears().heard("Yes, do that.");
	await pass("the question", has(/^instruct.*Ask him in one short sentence whom or what that is for/s));
	assert.equal(views.at(-1)!.answers.at(-1)!.fate, "whom");
	talk.stop();
	await talk.over;
	assert.match(told[0]!, /Yes, do that\..*Nobody could tell whom he said it to; it may be about "Merge the triage form\?"/s);
});

test("a word that takes an answer back and is refused leaves its item open", () => {
	const answer = { item: "a", words: "Merge it.", asked: "" };
	const [undone, out] = run(heard(["Merge it."], { line: "open", taken: 1, arrived: [answer], done: { a: "1" } }), [says("No, not for them."), 10_000], [reads("aside", { wants: "undo" }), 11_000]);
	const [after] = run(undone, [{ type: "refused", answer: delivered(out)[0]!, why: "busy" }, 12_000]);
	assert.equal(after.done.a, undefined);
});

test("an item that is brought up again was spoken of before: his answer needs no question whether it is meant for it", () => {
	const again = heard([], { line: "open", current: "b", voiced: 5, raised: { a: 0, b: 4 } });
	const [, out] = run(again, [says("Next."), 0], [reads("aside", { wants: "next" }), 1000], [says("Yes, do that."), 3000], [reads("answer"), 4000], [{ type: "tick" }, 9000]);
	assert.deepEqual(wentTo(out), [["a", "Yes, do that.", false]]);
});

const putoffs = (effects: Effect[]) => delivered(effects).map(({ item, words, later, takesBack }) => [item, words, takesBack ? "back" : later ? "off" : "answer"]);
const putoff = (holds: Decision["holds"] = "aside", more: Partial<Decision> = {}) => reads(holds, { wants: "putoff", ...more });

test("an item he puts off while his answer to it waits for his yes stays away, and that answer is not sent", () => {
	const [waits] = run(heard([], { line: "open" }), [says("Release it."), 0], [reads("answer", { lasting: true }), 1000], [{ type: "tick" }, 9000]);
	for (const holds of ["aside", "hypervisor"] as const) {
		const [off, out] = run(waits, [{ type: "said", text: "It goes to every machine. Go ahead?" }, 10_000], [says("I'll do that myself tonight."), 12_000], [putoff(holds), 13_000], [{ type: "tick" }, 16_000]);
		assert.deepEqual([putoffs(out), off.pending], [[["a", "I'll do that myself tonight.", "off"]], undefined]);
		assert.match(JSON.stringify(out), /Nothing was sent on/);
		const [sent] = run(off, [{ type: "sent", answer: delivered(out)[0]! }, 17_000]);
		assert.notEqual(sent.current, "a");
	}
});

test("the time he says a breath later goes along with what he puts off, and where he answers it too, all he said goes to its session as well", () => {
	const [off] = run(heard([], { line: "open" }), [says("Not now."), 0], [putoff(), 1000]);
	const [, joined] = run(off, [says("On the first of March."), 2000], [putoff(), 3000], [{ type: "tick" }, 9000]);
	assert.deepEqual(putoffs(joined), [["a", "Not now. On the first of March.", "off"]]);
	const [, after] = run(off, [says("But blue is right."), 2000], [reads("answer"), 3000], [{ type: "tick" }, 9000]);
	const goesToBoth = (words: string) => [["a", words, "off"], ["a", words, "answer"]];
	assert.deepEqual(putoffs(after), goesToBoth("Not now. But blue is right."));
	const [both, none] = run(heard([], { line: "open" }), [says("Blue, and the rest next week."), 0], [putoff("answer"), 1000]);
	assert.deepEqual(putoffs(none), []);
	assert.deepEqual(putoffs(run(both, [{ type: "tick" }, 9000])[1]), goesToBoth("Blue, and the rest next week."));
	const [, corrected] = run(both, [says("Thursday, I mean."), 2000], [putoff(), 3000], [{ type: "tick" }, 9000]);
	assert.deepEqual(putoffs(corrected), goesToBoth("Blue, and the rest next week. Thursday, I mean."));
	const [, undone] = run(both, [says("No, forget that."), 2000], [reads("aside", { wants: "undo" }), 3000], [{ type: "tick" }, 9000]);
	assert.deepEqual(putoffs(undone), [], "nothing of it goes out where he takes it back before");
});

test("the voice does not answer for the hypervisor when he puts a thing off, and he hears once that a thing is done which he had put off", () => {
	const [, handed] = run(heard([], { line: "open" }), [says("Next week."), 0], [{ type: "handed", ask: "ask1" }, 100], [putoff(), 1000]);
	assert.match(JSON.stringify(handed), /being passed on.*until when/);
	const [off, out] = run(heard([], { line: "open" }), [says("Next week."), 0], [putoff(), 1000], [{ type: "tick" }, 9000]);
	const [held] = run(off, [{ type: "sent", answer: delivered(out)[0]! }, 10_000], [says("The form, that's done already."), 20_000], [reads("answer", { item: "a", done: true }), 21_000]);
	const [sending, more] = run(held, [{ type: "tick" }, 29_000]);
	const [, told] = run(sending, [{ type: "sent", answer: delivered(more)[0]! }, 30_000], [{ type: "waiting", items: off.items.slice(1), away: { a: "done: That's done already." } }, 30_100], [{ type: "tick" }, 40_000]);
	assert.match(JSON.stringify(told), /is marked done/);
	assert.doesNotMatch(JSON.stringify(told), /is off his list now/);
});

test("what he puts off to the time it has already is told as that once the hypervisor had its time", () => {
	const away = { a: "put off until Monday" };
	const [off, out] = run(heard([], { line: "open", away }), [says("Monday."), 0], [putoff(), 1000], [{ type: "tick" }, 9000]);
	const [, told] = run(off, [{ type: "sent", answer: delivered(out)[0]! }, 10_000], [{ type: "tick" }, 10_000 + RESTS_MS]);
	assert.match(JSON.stringify(told), /is off his list as it was before, put off until Monday/);
});

test("while he wants to be left alone he hears nothing of what he put off, and all of it after", () => {
	const [off, out] = run(heard([], { line: "open" }), [says("Next week."), 0], [putoff(), 1000], [{ type: "tick" }, 9000]);
	const [alone] = run(off, [{ type: "sent", answer: delivered(out)[0]! }, 10_000], [says("Leave me alone."), 20_000], [reads("aside", { wants: "later" }), 21_000], [{ type: "waiting", items: off.items.slice(1), away: { a: "put off until Monday" } }, 22_000]);
	assert.equal(due({ ...alone, line: "closed" }), alone.quietUntil);
	assert.match(JSON.stringify(run(alone, [{ type: "closed" }, 23_000], [{ type: "tick" }, alone.quietUntil])[1]), /is off his list now, put off until Monday/);
});

test("he takes back what he put off once, and next what he answered before it", () => {
	const merged = { item: "c", words: "Paint it.", asked: "" };
	const [waits, out] = run(heard([], { line: "open", arrived: [merged] }), [says("Later."), 0], [putoff(), 1000], [{ type: "tick" }, 5000]);
	const [undone, back] = run(waits, [says("No, put it back."), 10_000], [reads("aside", { wants: "undo" }), 11_000], [{ type: "sent", answer: delivered(out)[0]! }, 12_000]);
	assert.deepEqual(putoffs(back), [["a", "Later.", "back"]], "though it was still on its way");
	const [, more] = run(undone, [{ type: "sent", answer: delivered(back)[0]! }, 13_000], [says("No, that was not for them."), 20_000], [reads("aside", { wants: "undo" }), 21_000]);
	assert.deepEqual(putoffs(more)[0], ["c", "Paint it.", "back"]);
});

test("what comes back on his list in the middle of a talk comes up again, though he had answered it or put it off before", () => {
	const [form, release] = heard([]).items;
	const [away] = run(heard([], { line: "open", done: { a: "1", b: "1" }, current: undefined }), [{ type: "waiting", items: [release!], away: { a: "done" } }, 0], [{ type: "waiting", items: [form!, release!], away: {} }, 1000]);
	assert.match(JSON.stringify(run(away, [{ type: "tick" }, 60_000])[1]), /Bring this up now.*about the form/);
});

test("his word that a thing is done goes to the hub as that, with what he adds to it, and is taken back there", () => {
	const [held] = run(heard([], { line: "open" }), [says("I did that already."), 0], [reads("answer", { done: true }), 1000], [says("Only the logo is missing."), 2000], [reads("answer", { done: true }), 3000]);
	const [sent, out] = run(held, [{ type: "tick" }, 9000]);
	const [answer] = delivered(out);
	assert.deepEqual([answer!.done, answer!.words], [true, "I did that already. Only the logo is missing."]);
	const [told, words] = run(sent, [{ type: "sent", answer: answer! }, 10_000]);
	assert.match(JSON.stringify(words), /Merge the form\?.{0,3} is marked done and off his list/);
	const [, back] = run(told, [says("No, that's not done."), 20_000], [reads("aside", { wants: "undo" }), 21_000]);
	assert.deepEqual(delivered(back)[0], { ...answer, takesBack: true });
	const [, corrected] = run(held, [says("No wait, it isn't. Merge it."), 4000], [reads("answer"), 5000], [{ type: "tick" }, 12_000]);
	assert.equal(delivered(corrected)[0]!.done, undefined, "and what he corrects before it went out is an answer like any other");
});

test("an answer that arrives after the talk was stopped counts as given, and is still taken back where he had said so", () => {
	const [held] = run(heard([], { line: "open" }), [says("Yes, do it."), 0], [reads("answer"), 1000]);
	const [over, out] = run(held, [{ type: "stop" }, 1100]);
	const [answer] = delivered(out);
	assert.deepEqual(run(over, [{ type: "sent", answer: answer! }, 1200])[0].done, { a: "1" });
	const [undone] = run({ ...held, holding: undefined, taken: 1, sending: [answer!] }, [says("No, not for them."), 3000], [reads("aside", { wants: "undo" }), 4000]);
	const [, late] = run(undone, [{ type: "stop" }, 5000], [{ type: "sent", answer: answer! }, 6000]);
	assert.deepEqual(wentTo(late), [["a", "Yes, do it.", true], [HYPERVISOR.id, "Yes, do it.", false]]);
});

test("words the voice hands over are read again even where they were read as an aside", () => {
	let state = heard(["Hm.", "Only show it."], { line: "open", heard: 2, read: 1, reading: 2, seen: 1, fresh: 2 });
	[state] = step(state, { type: "decided", heard: 2, decision: { holds: "aside", wants: "nothing" } }, 10);
	[state] = step(state, { type: "handed", ask: "ask1" }, 20);
	assert.match(JSON.stringify(asked(state).input), /latest words, which the questions are about: 2 .{0,3}Only show it\./);
});

test("words read as an aside and handed over turn out to answer the second item: the first one's answer goes its own way, and nothing of it reaches the second", () => {
	const reads = (state: State, ...events: Event[]) => events.reduce<[State, Effect[]]>(([state, all], event) => { const [next, effects] = step(state, event, 10); return [next, [...all, ...effects]]; }, [state, []]);
	const answer = { item: "a", words: "Release it.", asked: "" };
	const lines = ["Release it.", "And show the date."];
	const open = { line: "open", heard: 2, read: 1, reading: 2, seen: 1, fresh: 2 } as const;
	const events: Event[] = [
		{ type: "decided", heard: 2, decision: { holds: "aside", wants: "nothing" } },
		{ type: "handed", ask: "ask1" },
		{ type: "decided", heard: 2, decision: { holds: "answer", item: "b", from: 1, wants: "nothing" } },
	];
	const [waited, told] = reads(heard(lines, { ...open, taken: 1, lasting: [1], pending: { answer, from: 1, after: 1 } }), ...events);
	assert.ok(told.some((effect) => effect.type === "instruct" && effect.text.includes('Nothing was sent on "Merge the form?"')), "what waited for his yes is told as not sent");
	const [held, sent] = reads(heard(lines, { ...open, holding: { answer, from: 1, to: 1, due: 9000 } }), ...events);
	assert.deepEqual(sent.flatMap((effect) => (effect.type === "deliver" ? [[effect.answer.item, effect.answer.words]] : [])), [["a", "Release it."]]);
	for (const state of [waited, held]) assert.deepEqual([state.holding?.answer.item, state.holding?.answer.words], ["b", "And show the date."]);
	const [, gone] = step({ ...waited, read: 2 }, { type: "tick" }, 9000);
	assert.deepEqual(gone.map(({ type }) => type), ["deliver"], "and the second, which a revert undoes, waits for no yes");
});

test("a question goes to the mind with the item it is about, and its answer over a later line names no ask of the one it was asked on", () => {
	const wondering = heard(["What does the release change?"], { line: "open", heard: 1, reading: 1, handed: "ask1" });
	const [asking, [asks]] = step(wondering, { type: "decided", heard: 1, decision: { holds: "aside", wants: "ask", item: "b" } }, 10);
	assert.deepEqual(asks, { type: "ask", ask: "ask1", item: "b", words: "What does the release change?" });
	const again = [{ type: "closed" }, { type: "stirred" }, { type: "opened" }].reduce((state, event) => step(state, event as Event, 20)[0], asking);
	const [, [told]] = step(again, { type: "replied", ask: "ask1", text: "It is green." }, 30);
	assert.ok(told?.type === "instruct" && told.text.includes("It is green."), JSON.stringify(told));
});

test("the-hypervisor-is-talked-to-by-voice#P2: what the reading model answers holds an answer back where a revert may not undo it, and lets it go only on a clear yes to what was said back", async (t) => {
	/** What `decide` makes of the model's likelihoods: of an answer, of the second item, of its lasting, of a yes, and of its having been said back. */
	const reads = async (state: State, { answer = 0, holds = answer > 0.5 ? "answer" : "sound", wants = "nothing", item = "1", lasting = 0, word = "neither", yes = 0, back = 0, sure = 1 }: { answer?: number; holds?: string; wants?: string; item?: string; lasting?: number; word?: string; yes?: number; back?: number; sure?: number }) => {
		const choice = (name: string, choice: string, value: string, probability: number) => ({ name, choice, probabilities: [{ value, probability }] });
		const answers = [choice("holds", holds, holds, answer), choice("wants", wants, wants, sure), choice("item", item, item, 1), { name: "lasting", probability: lasting }, choice("word", word, "yes", yes), { name: "said_back", probability: back }];
		const names = new Set(asked(state).questions.map(({ name }) => name));
		t.mock.method(globalThis, "fetch", async () => Response.json({ answers: answers.filter(({ name }) => names.has(name)) }));
		return decide(state, { key: "none" });
	};
	const fresh = heard(["Yes, do it."]);
	const read = await reads(fresh, { answer: 0.9, item: "2", lasting: 0.4 });
	assert.deepEqual([read.holds, read.item, read.lasting], ["answer", "b", true]);
	assert.equal((await reads(fresh, { answer: 0.9, lasting: 0.1 })).lasting, false);
	const kind = async (text: string, given: object, more: Partial<State> = {}) => (await reads(heard([text], more), { answer: 0.9, ...given })).holds;
	const [thought, question] = ["I would like a day without any of this, Sunday say.", "What would a day without any of this look like?"];
	assert.equal(await kind(thought, { holds: "hypervisor" }), "hypervisor");
	assert.equal(await kind(question, { holds: "hypervisor", wants: "ask" }), "nothing", "a question is answered in the talk");
	assert.equal(await kind("Sunday.", { holds: "hypervisor" }), "nothing", "nor is a fragment passed on");
	assert.equal(await kind("Sunday.", { holds: "hypervisor" }, { handed: "ask1" }), "hypervisor", "but where the voice took it for something to pass on");
	assert.equal(await kind(thought, { holds: "answer", answer: 0.01 }, { handed: "ask1" }), "hypervisor", "nor is what is hardly an answer lost");
	assert.equal(await kind("Can you close the door, please?", { holds: "aside" }), "aside", "what he says to somebody else is an aside");
	const held = heard(["Release it.", "Yes."], { taken: 1, pending: { answer: { item: "a", words: "Release it.", asked: "" }, from: 1, after: 1 } });
	const said = async (given: object) => {
		const { holds, word, saidBack } = await reads(held, { answer: 0.9, ...given });
		return { answers: holds === "answer", word, saidBack };
	};
	assert.deepEqual(await said({ word: "yes", yes: 0.9, back: 0.9 }), { answers: false, word: "yes", saidBack: true });
	assert.deepEqual(await said({ word: "yes", yes: 0.9, back: 0.1 }), { answers: false, word: "yes", saidBack: false });
	assert.deepEqual(await said({ word: "yes", yes: 0.55, back: 0.9 }), { answers: false, word: "yes", saidBack: false });
	assert.deepEqual(await said({ word: "changed" }), { answers: true, word: undefined, saidBack: false });
	assert.deepEqual([await reads(fresh, { answer: 0.55 }), await reads(fresh, { answer: 0.9 })].map(({ unsure }) => unsure), [true, false], "what is hardly an answer may be for somebody else");
	assert.deepEqual([(await reads(fresh, { wants: "unheard" })).wants, (await reads(fresh, { wants: "unheard", sure: 0.5 })).wants], ["unheard", "nothing"], "a talk is not stopped on a guess");
	const whom = { ...held, pending: { ...held.pending!, asksWhom: true } };
	const names = await reads(whom, { answer: 0.9, item: "2", word: "yes" });
	assert.deepEqual([names.holds, names.item, names.word], ["answer", "b", "yes"], "he was asked whom he meant, and names another");
	assert.match(JSON.stringify(asked({ ...fresh, placing: [{ answer: { item: "a", words: "Those are fine.", asked: "" }, from: 1, to: 1 }] }).input), /Whom he said .{0,3}Those are fine/);
});

test("he is left alone for as many minutes as he says, whatever the number, and for twenty where he says none", async (t) => {
	const alone = async (said: string, minutes: number | null, status = 200) => {
		const wants = { name: "wants", choice: "later", probabilities: [{ value: "later", probability: 1 }] };
		t.mock.method(globalThis, "fetch", async (url: string, { body }: { body: string }) => {
			if (url.endsWith("/decisions")) return Response.json({ answers: [wants] });
			assert.ok(body.includes(said), "the number is read from his words");
			return Response.json({ output: [{ type: "reasoning" }, { type: "message", content: [{ type: "output_text", text: JSON.stringify({ minutes }) }] }] }, { status });
		});
		const state = heard([said], { line: "open", heard: 1, reading: 1 });
		const [quiet] = step(state, { type: "decided", heard: 1, decision: await decide(state, { key: "none" }) }, 0);
		return quiet.quietUntil / 60_000;
	};
	assert.equal(await alone("Give me seven minutes.", 7), 7);
	assert.equal(await alone("Not now.", null), 20);
	assert.equal(await alone("Give me seven minutes.", 7, 500), 20, "and what else he said is not lost where the number could not be read");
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

test("a machine that hums on is the room, and he is heard over it", () => {
	const mic = microphone();
	mic.hear(20, -35);
	const before = mic.stirs();
	mic.open(false);
	mic.hear(20, -35);
	assert.equal(mic.stirs(), before);
	mic.hear(1, -15);
	assert.equal(mic.stirs(), before + 1);
});
