// What waits on max, as the hypervisor lists and judges it, beside a stand-in for the container hub; the judgments' file is
// read as that hub reads it.

import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { type TestContext, test } from "node:test";
import fc from "fast-check";
import { index as pageIndex, NET } from "../../../mx/hub/page/fixtures.ts";
import { items as pageItems, waiting as onThePage } from "../../../mx/hub/page/queue.ts";
import { merged } from "../../../mx/hub/page/reading.ts";
import { type After, byPlace, type Item, judge, leftOut, SITTING, stamp, waiting, watchQueue } from "../src/queue.ts";
import { toTell } from "../src/talk/waiting.ts";
import { until } from "./helpers.ts";
import { standInHub } from "./stand-in-hub.ts";

const SESSION = "efefefef-0000-4000-8000-000000000009";
const NOTICE = `${SESSION}/Q1`;
const KEY = `${SESSION}/A1`;
const THESIS = "life/calendar:uni:Thesis due:1798300000";

/** A question as the hub hands it on, its words HTML. */
const question = (handle: string, headline: string, more: object = {}) => ({ handle, kind: "question", written: 1_798_100_000, headline, detail: "", recap: "", unblocks: "", options: [], links: [], ...more });
/** What a hub answers: one session of project `app` with `asks`, and the life items `life`. */
const index = (asks: object[], life: object[] = [], more: object = {}) => ({ units: [{ unit: SESSION, session: SESSION, project: "app", title: "Upload retries", asks }], life: { items: life, failed: [] }, queue: {}, peers: [], ...more });
const ASKS = [
	question("Q1", "Does a <em>third</em> failure tell the user?", { unblocks: "the notice &amp; its test, about 30 minutes", recap: "<p>4 of 210 failed</p>", options: [{ letter: "a", text: "A <code>notice</code>" }, { letter: "b", text: "The log" }] }),
	{ ...question("A1", "Rotate the storage key"), kind: "todo" },
];
const LIFE = [
	{ id: "calendar:uni:Thesis due:1798300000", source: "uni", title: "Thesis due", detail: "uni calendar", due: 1_798_300_000 },
	{ id: "calendar:primary:Dentist:1798200000", source: "primary", title: "Dentist", detail: "", at: 1_798_200_000 },
];

const judgment = (id: string, grades = {}) => ({ id, urgent: 3, important: 2, why: "One yes frees 30 minutes of work.", step: "Read the two options.", ...grades });
/** The ids a listing gives, in its order. */
const ids = (listing: string) => listing.split("\n").filter((line) => [SESSION, "life/", "ticket/", "finding/"].some((start) => line.startsWith(start)));

const NOW = Date.parse("2026-12-24T12:00:00Z");
const HOUR = 3_600_000;
/** A clock the test moves, whose timers fire as it passes them. */
function movedClock() {
	let now = NOW;
	const timers = new Map<object, { at: number; then: () => void }>();
	const after: After = (ms, then) => {
		const timer = {};
		timers.set(timer, { at: now + ms, then });
		return () => void timers.delete(timer);
	};
	const pass = (ms: number) => {
		now += ms;
		for (const [timer, { at, then }] of timers) if (at <= now && timers.delete(timer)) then();
	};
	return { clock: () => now, after, pass, next: () => Math.min(...[...timers.values()].map(({ at }) => at)) - now };
}

test("waiting lists each question, to-do and deadline with what the asking session says it unblocks, no appointment, and what is off max's list apart", async (t) => {
	const settled = question("Q2", "Drop the old log?");
	const tax = { id: "tax", source: "life", title: "File the tax", detail: "", due: 1_798_000_000 };
	const marks = { [`${SESSION}/Q2`]: { act: "done", word: "on the phone" }, "life/tax": { act: "later", until: NOW / 1000 + 3600 }, [KEY]: { act: "skip" } };
	const hub = await standInHub(t, { "/api/hub": index([...ASKS, settled], [...LIFE, tax], { queue: marks }) }, () => NOW);
	await hub.start();
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing), [NOTICE, KEY, THESIS, `${SESSION}/Q2, off his list, done: on the phone: Drop the old log?`, "life/tax, off his list, put off until Thu, 24 Dec 2026, 14:00 CET: File the tax"]);
	assert.match(listing, /Does a third failure tell the user\?\n {2}\(a\) A notice \(b\) The log\n {2}unblocks: the notice & its test, about 30 minutes\n {2}not judged/);
	assert.match(listing, /Rotate the storage key\n {2}unblocks: not said/);
	assert.match(listing, /life · uni · due in \d+[dh]/);
	assert.doesNotMatch(listing, /4 of 210/);
	assert.match(await hub.waiting({ id: NOTICE }), /4 of 210 failed/, "one item comes with what it rests on");

	hub.answers["/api/hub"] = index([settled], [{ ...LIFE[0], due: NOW / 1000 - 7200 }]);
	const later = await hub.waiting();
	assert.deepEqual(ids(later), [`${SESSION}/Q2`, THESIS], "what the hub keeps no mark of is on the list");
	assert.match(later, /overdue 2h/);
});

test("what max put off keeps its judgment, and is not to judge while it is away", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index(ASKS) });
	await hub.start();
	await hub.waiting();
	await hub.judge(judgment(NOTICE));
	hub.answers["/api/hub"] = index(ASKS, [], { queue: { [NOTICE]: { act: "later", until: NOW / 1000 }, [KEY]: { act: "let-go" } } });
	assert.match(await hub.judge(judgment("life/none")), /Everything that waits is judged/);
	hub.answers["/api/hub"] = index(ASKS);
	assert.match(await hub.waiting({ id: NOTICE }), /judged 0m ago/);
});

test("act hands the hub max's act, answers with what became of it, and passes on why the hub refuses", async (t) => {
	const hub = await standInHub(t, { "/api/token": { token: "t0ken" }, "/api/queue": { error: "Thu is after its deadline, Wed" } }, () => NOW);
	await hub.start();
	const later = { id: THESIS, act: "later" as const, until: "three days" };
	await assert.rejects(hub.act(later), /Thu is after its deadline, Wed/);
	hub.answers["/api/queue"] = { ok: true, mark: { act: "later", until: NOW / 1000 + 3600 } };
	assert.equal((await hub.act({ ...later, past_deadline: true }))?.until, NOW / 1000 + 3600);
	assert.deepEqual(hub.posted, [later, { ...later, past_deadline: true }].map((sent) => ({ path: "/api/queue", ...sent })));
});

test("judge places what waits in the file the hub reads, and a changed item is not judged until it is judged again", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index(ASKS, LIFE) });
	await hub.start();
	await hub.waiting();
	const said = await hub.judge(judgment(NOTICE, { why: "One yes frees\n30 minutes of work." }), judgment(THESIS, { urgent: 1 }), judgment(`${SESSION}/Q9`));
	assert.match(said, /^Judged 2\./);
	assert.ok(said.includes(`These wait no longer: ${SESSION}/Q9.`) && said.includes(`Still to judge: ${KEY}.`), said);
	const { urgent, important, why, step } = hub.file()[NOTICE];
	assert.deepEqual({ urgent, important, why, step }, { urgent: 3, important: 2, why: "One yes frees 30 minutes of work.", step: "Read the two options." });
	assert.deepEqual(Object.keys(hub.file()), [NOTICE, THESIS]);
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing), [KEY, NOTICE, THESIS], "what is to judge comes first");
	assert.match(listing, /judged 0m ago: urgent 1, important 2\. One yes frees 30 minutes of work\. First step: Read the two options\./);

	hub.answers["/api/hub"] = index(ASKS, [{ ...LIFE[0], due: 1_798_200_000 }]);
	assert.match(await hub.waiting({ id: THESIS }), /not judged\n {2}of: \w{8}$/, "its deadline moved");
	hub.answers["/api/hub"] = index([{ ...ASKS[0], written: 1_798_100_009 }]);
	assert.match(await hub.waiting(), /judged 0m ago/, "its record written again with the same words is the same item");
});

test("a judgment of an item that changed after waiting showed it, or that waiting never showed, is not kept", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index([ASKS[0]]) });
	await hub.start();
	assert.match(await hub.judge(judgment(NOTICE)), /^Judged 0\. These are not as you read them.*Still to judge/, "never read");
	await hub.waiting();
	hub.answers["/api/hub"] = index([{ ...ASKS[0], headline: "Does the key go to the new host?" }]);
	assert.ok((await hub.judge(judgment(NOTICE))).includes(`read them with hv waiting first: ${NOTICE}. Still to judge: ${NOTICE}.`));
	assert.deepEqual(hub.file(), {});
	await hub.waiting({ id: NOTICE });
	assert.equal(await hub.judge(judgment(NOTICE)), "Judged 1. Everything that waits is judged.");
});

test("an item judged a day or more before its deadline is to judge again once half that time is gone", async (t) => {
	const time = movedClock();
	const far = { ...LIFE[0], due: (NOW + 48 * HOUR) / 1000 };
	const near = { ...LIFE[0], id: "near", due: (NOW + 12 * HOUR) / 1000 };
	const hub = await standInHub(t, { "/api/hub": index([], [near, far]) }, time.clock);
	await hub.start();
	await hub.waiting();
	await hub.judge(judgment("life/near"), judgment(THESIS));
	time.pass(23 * HOUR);
	assert.doesNotMatch(await hub.waiting(), /judge it again/);
	time.pass(HOUR);
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing), [THESIS, "life/near"]);
	assert.equal(listing.match(/judge it again/g)?.length, 1);
	assert.match(await hub.judge(judgment(THESIS)), /Everything that waits is judged/);
});

test("two judge calls of one turn keep each other's judgments, and a judgment goes with its item, unless its host is silent", async (t) => {
	const theirs = `${SESSION.replace("9", "8")}/Q1`;
	const pc = index([ASKS[0]]);
	pc.units[0].unit = theirs.split("/")[0];
	const hub = await standInHub(t, { "/api/hub": index(ASKS, [], { peers: ["pc"] }), "/h/pc/api/hub": pc });
	await hub.start();
	await hub.waiting();
	await Promise.all([hub.judge(judgment(NOTICE)), hub.judge(judgment(KEY)), hub.judge(judgment(theirs))]);
	assert.deepEqual(Object.keys(hub.file()).sort(), [NOTICE, KEY, theirs].sort());

	delete hub.answers["/h/pc/api/hub"];
	assert.match(await hub.waiting(), /No answer from pc/);
	await hub.judge(judgment(NOTICE));
	assert.ok(theirs in hub.file(), "a silent host's item may still wait");

	hub.answers["/h/pc/api/hub"] = { ...pc, unreachable: { at: 1 } };
	assert.deepEqual(ids(await hub.waiting()), [NOTICE, KEY], "what the hub last read of a host that is gone is no item");
	hub.answers["/h/pc/api/hub"] = index([]);
	hub.answers["/api/hub"] = index([ASKS[0]], [], { peers: ["pc"] });
	await hub.judge(judgment(NOTICE));
	assert.deepEqual(Object.keys(hub.file()), [NOTICE]);
});

test("a judgment of set-aside work outlasts a time it cannot be read, which is said by whose it is", async (t) => {
	const aside = (of: string) => ({ id: `unfinished:${of}/job:build`, source: "unfinished", title: "job:build", detail: "", due: null });
	const [OURS, THEIRS] = ["max@pc", "agent@lamp"].map((of) => `life/${aside(of).id}`);
	const life = (items: object[], failed: object[] = []) => ({ ...index([ASKS[0]]), life: { items, failed } });
	const hub = await standInHub(t, { "/api/hub": life([aside("max@pc"), aside("agent@lamp")]) });
	await hub.start();
	assert.match(await hub.waiting(), /life · unfinished work/);
	await hub.judge(judgment(OURS), judgment(THEIRS));

	hub.answers["/api/hub"] = life([], [{ source: "unfinished", of: "agent@lamp", why: "file is not a database" }]);
	assert.match(await hub.waiting(), /the unfinished work set aside by agent@lamp cannot be read now, no items of it here\.$/);
	await hub.judge(judgment(NOTICE));
	assert.deepEqual(Object.keys(hub.file()).toSorted(), [NOTICE, THEIRS].toSorted(), "max's own was read, and is gone");
});

test("a judgment outlasts a time its item's source cannot be read, whether the hub lists the item meanwhile or not, and goes with an item gone from a source that was read", async (t) => {
	const rent = { id: "followup:Pay the rent", source: "followup", title: "Pay the rent", detail: "", due: 1_798_400_000 };
	const RENT = `life/${rent.id}`;
	const life = (items: object[], failed: object[] = []) => ({ ...index([ASKS[0]]), life: { items, failed } });
	const hub = await standInHub(t, { "/api/hub": life([LIFE[0], rent]) });
	await hub.start();
	await hub.waiting();
	await hub.judge(judgment(NOTICE), judgment(THESIS), judgment(RENT));

	const failure = { source: "followup", why: "timed out" };
	hub.answers["/api/hub"] = life([LIFE[0], rent], [{ ...failure, read: NOW / 1000 }]);
	assert.match(await hub.waiting(), /lifelog's followup cannot be read now, items here as of Thu, 24 Dec 2026, 13:00 CET\.$/);
	hub.answers["/api/hub"] = life([LIFE[0]], [failure]);
	assert.match(await hub.waiting(), /lifelog's followup cannot be read now, no items of it here\.$/, "a hub from before it kept them");
	hub.answers["/api/hub"] = life([], [failure]);
	await hub.judge(judgment(NOTICE));
	assert.deepEqual(Object.keys(hub.file()), [NOTICE, RENT], "the calendar was read");
	hub.answers["/api/hub"] = { ...life([]), peers: ["pc"] };
	hub.answers["/h/pc/api/hub"] = { ...index([]), life: { items: [], failed: [failure] } };
	await hub.judge(judgment(NOTICE));
	assert.deepEqual(Object.keys(hub.file()), [NOTICE, RENT], "a peer's source");
	const unasked = { items: [], failed: [], at: null };
	for (const said of [null, unasked]) {
		hub.answers["/api/hub"] = { ...life([]), life: said };
		await hub.judge(judgment(NOTICE));
		assert.deepEqual(Object.keys(hub.file()), [NOTICE, RENT], "a hub, or one from before null, that has not asked lifelog yet");
	}

	hub.answers["/api/hub"] = life([rent]);
	assert.match(await hub.waiting({ id: RENT }), /judged 0m ago/);
	hub.answers["/api/hub"] = { ...life([]), life: { ...unasked, at: 1 }, peers: ["pc"] };
	hub.answers["/h/pc/api/hub"] = { ...index([]), life: unasked };
	await hub.judge(judgment(NOTICE));
	assert.deepEqual(Object.keys(hub.file()), [NOTICE], "a host given no lifelog keeps nothing");
});

test("a judgment of a kind this process does not know, or that a hub does not list, stays in the file as it was, whatever else is judged or gone", async (t) => {
	const hub = await standInHub(t, { "/api/hub": withTracked([]) });
	await hub.start();
	await hub.waiting();
	await hub.judge(judgment(NOTICE), judgment(KEY));
	assert.deepEqual([hub.file()[NOTICE]!.kind, hub.file()[KEY]!.kind], ["question", "todo"], "by which an older process will leave a new kind's");
	const newer = { [`letter/${SESSION}`]: { urgent: 1, important: 2, why: "It is new.", step: "Read it.", at: "2026-12-30T13:53:00Z", of: "0123456789abcdef", kind: "letter", left: true, shade: "blue" } };
	const older = { [TICKET]: { urgent: 1, important: 1, why: "Small.", step: "Read it.", at: "2026-12-30T13:53:00Z", of: "0123456789abcdef" } };
	writeFileSync(path.join(hub.store, "judgments.json"), JSON.stringify({ ...hub.file(), ...newer, ...older }));

	hub.answers["/api/hub"] = index([ASKS[0]]);
	await hub.judge(judgment(NOTICE));
	assert.deepEqual(Object.keys(hub.file()).sort(), [NOTICE, ...Object.keys({ ...newer, ...older })].sort(), "a hub from before the tickets says nothing of them");
	hub.answers["/api/hub"] = withTracked([]);
	const watch = watchQueue(hub.config, hub.store, () => true, assert.ifError);
	t.after(() => watch.stop());
	assert.ok(await until(() => !(TICKET in hub.file())), "one that lists them says that this one is gone");
	assert.deepEqual(Object.fromEntries(Object.entries(hub.file()).filter(([id]) => id !== NOTICE)), newer);
});

test("a judgment of a ticket or a finding falls only where its tracker was read and lacks it, or is no one's any more", async (t) => {
	const items = [tracked(TICKET), tracked(FINDING)];
	const hub = await standInHub(t, { "/api/hub": withTracked(items) });
	await hub.start();
	const all = [NOTICE, TICKET, FINDING];
	/** A question gone from every hub, so that a look goes through what failed. */
	const gone = { [`${SESSION}/Q9`]: { urgent: 1, important: 1, why: "Small.", step: "Read it.", at: "2026-12-30T13:53:00Z", of: "0123456789abcdef", kind: "question" } };
	const judged = async () => {
		await hub.waiting();
		await hub.judge(...all.map((id) => judgment(id)));
	};
	/** The judgments left once `hv judge` saw the hubs say this of the trackers. */
	const left = async (own: object | null | undefined, peer?: object | null) => {
		hub.answers["/api/hub"] = index(ASKS, [], { tracked: own, peers: peer === undefined ? [] : ["pc"] });
		hub.answers["/h/pc/api/hub"] = { ...index([]), tracked: peer };
		writeFileSync(path.join(hub.store, "judgments.json"), JSON.stringify({ ...hub.file(), ...gone }));
		await hub.judge(judgment(NOTICE));
		return Object.keys(hub.file());
	};
	const failure = (...ids: string[]) => ({ source: "the tracker of app", why: "timed out", ids, read: NOW / 1000 });
	const none = { items: [], read: [], failed: [] };
	await judged();

	assert.deepEqual(await left(null), all, "a hub no other was before, its trackers not read yet");
	for (const failed of [[], [{ source: "the tickets of app", why: "timed out" }]]) {
		assert.deepEqual(await left({ items: [], failed }), all, "an older hub that could not read them, whether it says so or not");
	}
	assert.deepEqual(await left({ ...none, failed: [failure("ticket/app:", "finding/app:")] }), all);
	assert.deepEqual(await left({ ...none, failed: [failure("ticket/", "finding/")] }), all, "none of the trackers");
	const longer = `${TICKET}-twice`;
	hub.answers["/api/hub"] = withTracked([...items, tracked(longer)]);
	await hub.waiting();
	await hub.judge(...[...all, longer].map((id) => judgment(id)));
	assert.deepEqual(await left({ ...none, items: [tracked(FINDING)], read: ["app"], failed: [failure(TICKET)] }), all, "one ticket that does not read, beside a gone one whose id begins with its own");
	assert.deepEqual(await left({ ...none, read: ["app"] }, { ...none, failed: [failure("ticket/app:", "finding/app:")] }), all, "a peer that holds the tracker too");
	hub.answers["/api/hub"] = withTracked([], { tracked: { ...none, items, failed: [failure("ticket/app:", "finding/app:")] } });
	assert.match(await hub.waiting(), /the tracker of app cannot be read now, items here as of Thu, 24 Dec 2026, 13:00 CET\.$/);

	assert.deepEqual(await left({ ...none, failed: [failure("ticket/app:")] }), [NOTICE, TICKET], "the retro's report was read");
	hub.answers["/api/hub"] = withTracked(items);
	await judged();
	assert.deepEqual(await left({ ...none, read: ["app"], failed: [failure("ticket/apple:", "finding/apple:")] }), [NOTICE], "read, and gone from it");
	hub.answers["/api/hub"] = withTracked(items);
	await judged();
	assert.deepEqual(await left(none), [NOTICE], "a tracker no unit shows any more");
});

/**
 * The watch beside a hub whose answers the test sets, on a clock the test moves. `took` gives what it asked since the last
 * call, each the start of a turn unless `opened.memory` is false; `state` is how the ranking stands, as the hub reads it.
 */
async function ranked(t: TestContext, answers: Record<string, object>, { store: given, time = movedClock() }: { store?: string; time?: ReturnType<typeof movedClock> } = {}) {
	const hub = await standInHub(t, answers, time.clock);
	const store = given ?? hub.store;
	const failures: unknown[] = [];
	const asked: string[] = [];
	const opened = { memory: true };
	const ranker = watchQueue(hub.config, store, (text) => opened.memory && asked.push(text) > 0, (error) => failures.push(error), { ...time, retry: 10 });
	t.after(() => ranker.stop());
	const took = () => asked.splice(0);
	const state = () => JSON.parse(readFileSync(path.join(store, "ranking.json"), "utf8"));
	/** Events that bring nothing new, until a look they brought is done: the hub's items are read twice, and a look starts once the one before it is done. */
	const looked = async () => {
		for (const _ of [1, 2]) {
			const before = hub.reads("/api/hub");
			hub.tell("disk");
			assert.ok(await until(() => hub.reads("/api/hub") > before));
		}
	};
	const next = (minutes: number | null) => until(() => state().next === (minutes === null ? null : (time.clock() + minutes * MINUTE) / 1000));
	return { ...hub, store, time, ranker, failures, opened, took, state, looked, next, pinged: () => until(() => asked.length > 0) };
}
const MINUTE = 60_000;
const toJudge = (count: string) => [`${count} to judge, by your skill ranking.`];

test("what comes after a ranking is gathered and ranked 50 minutes after it, or at once where that long has passed, and nothing is where nothing changed", async (t) => {
	const hub = await ranked(t, { "/api/hub": index([ASKS[0]], [], { peers: ["pc"] }), "/h/pc/api/hub": index([]) });
	const { time } = hub;
	assert.deepEqual([hub.state().pid, hub.state().last, hub.state().next, hub.state().running, hub.state().every], [process.pid, null, null, false, 3000]);
	await hub.start();
	assert.ok(await hub.pinged(), "a hub that starts later is followed once it answers");
	assert.deepEqual(hub.took(), toJudge("1 of 1"));
	assert.deepEqual([hub.state().last, hub.state().running], [NOW / 1000, true]);
	await hub.waiting();
	await hub.judge(judgment(NOTICE));
	hub.ranker.settled(false);
	assert.equal(hub.state().running, false);

	// Two things come, 5 minutes apart: one ranking for both.
	time.pass(5 * MINUTE);
	hub.answers["/api/hub"] = index(ASKS, [], { peers: ["pc"] });
	hub.tell("disk");
	assert.ok(await hub.next(45));
	time.pass(5 * MINUTE);
	const far = { ...LIFE[0], due: (time.clock() + 48 * HOUR) / 1000 };
	hub.answers["/h/pc/api/hub"] = index([], [far]);
	hub.tell("life", "/h/pc/events");
	time.pass(39 * MINUTE);
	await hub.looked();
	assert.deepEqual(hub.took(), []);
	time.pass(MINUTE);
	assert.ok(await hub.pinged());
	assert.deepEqual(hub.took(), toJudge("2 of 3"));
	await hub.waiting();
	await hub.judge(judgment(KEY), judgment(THESIS));
	hub.ranker.settled(false);
	assert.ok(await hub.next(null));

	// Hours in which nothing changes, then a change: its judgment leaves the file, and it is ranked at once.
	time.pass(3 * HOUR);
	hub.hangUp();
	assert.ok(await until(() => hub.streams("/events") === 0) && (await until(() => hub.streams("/events") === 1)), "a stream that ended is followed again");
	await hub.looked();
	assert.deepEqual([hub.took(), hub.state().next], [[], null]);
	hub.answers["/api/hub"] = index([ASKS[0], { ...ASKS[1], headline: "Rotate both keys" }], [], { peers: ["pc"] });
	hub.tell("disk");
	assert.ok(await hub.pinged());
	assert.deepEqual(Object.keys(hub.file()), [NOTICE, THESIS]);
	assert.deepEqual(hub.took(), toJudge("1 of 3"));
	await hub.waiting();
	await hub.judge(judgment(KEY));
	hub.ranker.settled(false);

	// Nothing but time passes: half of what was left to the deadline.
	assert.ok(await until(() => Number.isFinite(time.next())));
	time.pass(time.next());
	assert.ok(await hub.pinged());
	assert.deepEqual(hub.took(), toJudge("1 of 3"));
	assert.deepEqual(hub.failures, []);
});

test("what max skips, puts off, calls done or lets go brings no ranking, and what comes back unranked does", async (t) => {
	const marked = (mark?: object) => index(ASKS, [], { queue: mark ? { [KEY]: mark } : {} });
	const hub = await ranked(t, { "/api/hub": marked({ act: "skip", until: NOW / 1000 + 12 * 3600 }) });
	await hub.start();
	await hub.pinged();
	assert.deepEqual(hub.took(), toJudge("1 of 2"), "the skipped one is on the list and asks for none");
	await hub.waiting();
	await hub.judge(judgment(NOTICE));
	hub.ranker.settled(false);
	hub.time.pass(HOUR);
	for (const act of ["skip", "later", "done", "let-go"]) {
		hub.answers["/api/hub"] = marked({ act, until: NOW / 1000 + 12 * 3600 });
		hub.tell("queue");
		await hub.looked();
		assert.deepEqual([hub.took(), hub.state().next], [[], null], act);
	}
	// What was ranked and put off comes back at the place it had; what was never ranked is ranked.
	hub.answers["/api/hub"] = index(ASKS, [], { queue: { [NOTICE]: { act: "later", until: NOW / 1000 + 2 * 3600 }, [KEY]: { act: "done" } } });
	await hub.looked();
	hub.answers["/api/hub"] = marked({ act: "done" });
	hub.tell("queue");
	await hub.looked();
	assert.deepEqual([hub.took(), Object.keys(hub.file())], [[], [NOTICE]]);
	hub.answers["/api/hub"] = marked();
	hub.tell("queue");
	assert.ok(await hub.pinged());
	assert.deepEqual(hub.took(), toJudge("1 of 2"));
});

test("a ranking that could start no turn is asked for again by the next look, due since the same moment", async (t) => {
	const hub = await ranked(t, { "/api/hub": index([ASKS[0]]) });
	hub.opened.memory = false;
	await hub.start();
	assert.ok(await hub.next(0));
	hub.time.pass(MINUTE);
	await hub.looked();
	assert.deepEqual([hub.state().next, hub.state().running], [NOW / 1000, false]);
	hub.opened.memory = true;
	hub.tell("disk");
	assert.ok(await hub.pinged());
	assert.deepEqual(hub.took(), toJudge("1 of 1"));
});

test("a ranking max asks for counts as one: what comes after it waits its 50 minutes, across a new start of the hypervisor too", async (t) => {
	const hub = await ranked(t, { "/api/hub": index([ASKS[0]]) });
	const { time, store } = hub;
	await hub.start();
	await hub.pinged();
	hub.took();
	await hub.waiting();
	await hub.judge(judgment(NOTICE));
	hub.ranker.settled(false);
	assert.ok(await hub.next(null));

	time.pass(30 * MINUTE);
	hub.ranker.taken();
	assert.deepEqual([hub.state().last, hub.state().running], [time.clock() / 1000, true]);
	hub.ranker.settled(false);
	hub.ranker.stop();

	time.pass(10 * MINUTE);
	const again = await ranked(t, { "/api/hub": index(ASKS) }, { store, time });
	await again.start();
	assert.ok(await again.next(40));
	assert.deepEqual(again.took(), []);
});

test("what a ranking left to judge brings no other until it changes, unless its turn broke off", async (t) => {
	const hub = await ranked(t, { "/api/hub": index([ASKS[0]]) });
	await hub.start();
	await hub.pinged();
	hub.took();
	hub.ranker.settled(true);
	assert.ok(await hub.next(50), "a turn that broke off, however soon, is made up for by the next ranking");
	hub.time.pass(50 * MINUTE);
	await hub.pinged();
	hub.took();
	hub.ranker.settled(false);
	hub.time.pass(50 * MINUTE);
	await hub.looked();
	assert.deepEqual([hub.took(), hub.state().next], [[], null]);
	hub.answers["/api/hub"] = index([{ ...ASKS[0], headline: "Does the fourth failure tell the user?" }]);
	hub.tell("disk");
	assert.ok(await hub.pinged());
});

test("what comes after a ranking the hub was silent through is ranked", async (t) => {
	const hub = await ranked(t, { "/api/hub": index([ASKS[0]]) });
	hub.ranker.taken();
	hub.ranker.settled(false);
	await hub.start();
	assert.ok(await hub.next(50));
});

test("a state of the ranking that cannot be read or written is reported and stops nothing", async (t) => {
	const store = mkdtempSync(path.join(tmpdir(), "hv-torn-"));
	t.after(() => rmSync(store, { recursive: true, force: true }));
	writeFileSync(path.join(store, "ranking.json"), "{torn");
	const hub = await ranked(t, { "/api/hub": index([ASKS[0]]) }, { store });
	assert.equal(hub.failures.length, 1);
	assert.equal(hub.state().last, null);
	await hub.start();
	await hub.pinged();
	mkdirSync(path.join(store, "ranking.json.tmp"));
	assert.deepEqual(hub.took(), toJudge("1 of 1"));
	hub.ranker.settled(false);
	assert.equal(hub.failures.length, 2);
});

test("a judgment waits for another process that writes one and keeps it, and for no writer that was killed", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index(ASKS) });
	await hub.start();
	await hub.waiting();
	await hub.judge(judgment(NOTICE));
	const [file, writing] = ["judgments.json", "judgments.json.writing"].map((name) => path.join(hub.store, name));
	const queue = await waiting(hub.config, hub.store);
	const key = queue.items.find(({ id }) => id === KEY)!;
	const [mine, theirs] = [hub.file()[NOTICE], { ...hub.file()[NOTICE], of: key.version }];
	writeFileSync(file!, "{}");
	writeFileSync(writing!, "");
	const given = { ...judgment(NOTICE), of: stamp(queue.items.find(({ id }) => id === NOTICE)!) };
	judge(hub.store, queue, [given], NOW, () => {
		writeFileSync(file!, JSON.stringify({ [KEY]: theirs }));
		rmSync(writing!);
	});
	assert.deepEqual([Object.keys(hub.file()).sort(), hub.file()[NOTICE]!.why], [[NOTICE, KEY].sort(), mine!.why]);
	writeFileSync(writing!, "");
	let waited = 0;
	judge(hub.store, queue, [given], NOW, () => void waited++);
	assert.ok(waited > 100);
	assert.equal(existsSync(writing!), false);
});

const TICKET = "ticket/app:retry-notice";
const FINDING = "finding/app:F9";
const tracked = (id: string, more: object = {}) => ({ id, kind: id.split("/")[0], of: "app", title: id, detail: "What it is about.", says: "proposed", options: [], asks: [], unblocks: "", links: [], ...more });
const withTracked = (items: object[], more: object = {}) => index(ASKS, [], { tracked: { items, read: ["app"], failed: [] }, ...more });

test("a ticket and a finding wait beside the sessions' items, each once over the hosts, and no ticket whose every question a session asks", async (t) => {
	const theirs = { ...index([]), tracked: { items: [tracked(TICKET), tracked(FINDING)], failed: [] }, queue: { [FINDING]: { act: "later", until: NOW / 1000 + 3600 } } };
	const own = [tracked("ticket/app:asked", { asks: ["Q1"] }), tracked("ticket/app:half", { asks: ["Q1", "Q7"] }), tracked(TICKET), tracked(FINDING)];
	const hub = await standInHub(t, { "/api/hub": withTracked(own, { peers: ["pc"] }), "/h/pc/api/hub": theirs }, () => NOW);
	await hub.start();
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing).map((line) => line.split(",")[0]), [NOTICE, KEY, "ticket/app:half", TICKET, FINDING]);
	assert.match(listing, new RegExp(`${FINDING}, off his list, put off`), "as the host has it that keeps his mark");
});

test("a ticket stands in the queue once it is judged worth more than the middle of what else waits, and what is left out is listed on asking", async (t) => {
	const hub = await standInHub(t, { "/api/hub": withTracked([tracked(TICKET), tracked(FINDING)]) }, () => NOW);
	await hub.start();
	await hub.waiting();
	await hub.judge(judgment(NOTICE, { urgent: 3, important: 3 }), judgment(KEY, { urgent: 0, important: 2 }), judgment(TICKET, { urgent: 1, important: 3 }), judgment(FINDING, { urgent: 0, important: 1, why: "Nothing waits on it." }));
	assert.deepEqual(Object.entries(hub.file()).map(([id, { left }]) => [id, left]), [[NOTICE, undefined], [KEY, undefined], [TICKET, undefined], [FINDING, true]]);
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing), [NOTICE, TICKET, KEY]);
	assert.match(listing, /leaves out 1; hv waiting --left-out/);
	assert.match(await hub.waiting({ id: "--left-out" }), new RegExp(`^${FINDING}, urgent 0, important 1: .*Nothing waits on it\\.$`));

	const told = async () => toTell(await waiting(hub.config, hub.store), (href) => href, NOW).map(({ id }) => id);
	assert.deepEqual(await told(), [NOTICE, TICKET, KEY], "a talk takes the queue as it stands");
	hub.answers["/api/hub"] = withTracked([tracked(TICKET), tracked(FINDING)], { queue: { [FINDING]: { place: [1, 1] } } });
	assert.deepEqual((await told())[1], FINDING, "what he placed himself stands where he placed it");
});

test("of things graded alike the hub's page and the hypervisor put the same one first, dated by when it was asked or is due, and what nothing dates last", async (t) => {
	const now = NOW / 1000;
	const life = (id: string, due?: number) => ({ id, source: "followup", title: id, detail: "", sig: id, ...(due && { due }) });
	const own = index(
		[question("Q1", "Asked yesterday", { written: now - 86_400 }), question("Q2", "Asked last week", { written: now - 7 * 86_400 })],
		[life("undated"), life("due-tomorrow", now + 86_400), life("overdue-3-days", now - 3 * 86_400)],
		{ tracked: { items: [tracked(TICKET), tracked(FINDING)], failed: [] } },
	);
	own.units = own.units.map((unit) => ({ ...unit, state: "idle" }));
	const hub = await standInHub(t, { "/api/hub": own }, () => NOW);
	await hub.start();
	await hub.waiting();
	const order = [`${SESSION}/Q2`, "life/overdue-3-days", NOTICE, "life/due-tomorrow", "life/undated", TICKET, FINDING];
	await hub.judge(...order.map((id) => judgment(id, { urgent: 3, important: 3 })));
	assert.deepEqual((await waiting(hub.config, hub.store)).items.toSorted(byPlace).map(({ id }) => id), order);

	const read = merged(NET, { ...pageIndex([]), ...own, judged: { items: hub.file() } } as unknown as Parameters<typeof merged>[1], []);
	assert.deepEqual(onThePage(pageItems(read.units, read, new Map(), now), "").map(({ local }) => local), order);
});

test("the queue's middle moves with what waits, without a judgment", async (t) => {
	const items = [tracked(TICKET), tracked(FINDING)];
	const hub = await ranked(t, { "/api/hub": withTracked(items) });
	await hub.start();
	await hub.pinged();
	await hub.waiting();
	await hub.judge(judgment(NOTICE, { urgent: 3, important: 3 }), judgment(KEY, { urgent: 3, important: 3 }), judgment(TICKET, { urgent: 0, important: 2 }), judgment(FINDING, { urgent: 1, important: 1 }));
	assert.equal(hub.file()[TICKET]!.left, true);
	hub.answers["/api/hub"] = { ...withTracked(items), units: [] };
	hub.tell("disk");
	assert.ok(await until(() => hub.file()[TICKET]!.left === undefined));
	assert.equal(hub.file()[FINDING]!.left, true, "with nothing else to measure by, what is worth starting on no ground stays out");
});

test("his word on a ticket, which no session hears, brings a ranking that carries it out, once", async (t) => {
	const hub = await ranked(t, { "/api/hub": index([], [], { tracked: { items: [tracked(TICKET), tracked(FINDING)], failed: [] }, queue: { [TICKET]: { act: "done", word: "yes, do it" }, [FINDING]: { act: "let-go" } } }) });
	await hub.start();
	assert.ok(await hub.pinged());
	assert.deepEqual(hub.took(), ["0 of 0 to judge, and max's word on 1 to carry out, by your skill ranking."]);
	assert.match(await hub.waiting(), /retry-notice, off his list, done: yes, do it/);
	hub.ranker.settled(false);
	hub.time.pass(HOUR);
	await hub.looked();
	assert.deepEqual(hub.took(), []);
});

test("more to judge than one listing holds comes a part at a time, the sessions' first", async (t) => {
	const many = Array.from({ length: 40 }, (_, n) => tracked(`ticket/app:t${n}`, { detail: "x".repeat(600) }));
	const hub = await standInHub(t, { "/api/hub": withTracked(many) }, () => NOW);
	await hub.start();
	const listing = await hub.waiting();
	assert.deepEqual([ids(listing).length, ...ids(listing).slice(0, 2)], [30, NOTICE, KEY]);
	assert.match(listing, /12 more are to judge/);
	assert.ok(Buffer.byteLength(listing) < 40_000);
});

test("over any queue: at most a sitting stands and what is graded most important on top, what he placed always, and nothing left out is worth more than its like that stands", () => {
	const grade = fc.integer({ min: 0, max: 3 });
	const drawn = fc.record({
		kind: fc.constantFrom("question", "life", "ticket", "finding"),
		judged: fc.option(fc.record({ urgent: grade, important: grade }), { nil: undefined, freq: 5 }),
		placed: fc.option(fc.tuple(fc.integer({ min: 0, max: 1 }), fc.integer({ min: 0, max: 1 })), { nil: undefined, freq: 1 }),
		skipped: fc.option(fc.integer({ min: 1, max: 9 }), { nil: undefined, freq: 1 }),
	});
	const own = ({ kind }: Item) => kind === "question" || kind === "life";
	const both = ({ judged }: Item) => [+(judged!.important >= 2) * 2 + +(judged!.urgent >= 2), judged!.urgent + judged!.important] as const;
	const above = (a: Item, b: Item) => both(a)[0] > both(b)[0] || (both(a)[0] === both(b)[0] && both(a)[1] > both(b)[1]);
	fc.assert(fc.property(fc.array(drawn, { maxLength: 40 }), (list) => {
		const items = list.map((one, n) => ({ id: `${one.kind}/${n}`, ...one }) as unknown as Item);
		const left = leftOut(items);
		const placed = items.filter((item) => item.placed);
		const ranked = items.filter((item) => item.judged && !item.placed);
		const [out, stand] = [ranked.filter(({ id }) => left.has(id)), ranked.filter(({ id }) => !left.has(id))];
		assert.equal(out.length, left.size, "what nothing judged, or he placed, is not left out");
		assert.ok(!out.some(({ judged }) => judged!.important === 3), "what is graded most important always stands");
		const lesser = stand.filter(({ judged }) => judged!.important < 3);
		for (const item of lesser) assert.ok(stand.filter((other) => above(other, item)).length < SITTING - placed.length, `${item.id} is among the first of a sitting, what he placed among it`);
		assert.ok(lesser.length <= Math.max(0, SITTING - placed.length));
		for (const kept of lesser) assert.ok(!out.some((item) => own(item) === own(kept) && above(item, kept)), kept.id);
		if (stand.length + placed.length < SITTING) assert.ok(!out.some(own), "a session's item goes only for want of room");
		const unskipped = leftOut(items.map((item) => (own(item) ? item : { ...item, skipped: undefined })));
		assert.deepEqual(left, unskipped, "a skip of a ticket orders, and leaves nothing out");
		if (placed.length) return;
		const mine = ranked.filter((item) => own(item) && item.skipped === undefined);
		for (const item of lesser.filter((item) => !own(item) && mine.length)) assert.ok(mine.filter((other) => above(item, other)).length >= mine.length / 2, `${item.id} is worth more than half of what else waits`);
	}), { numRuns: 1000 });
});

test("what he skips in a full queue goes to its foot, not out of it", async (t) => {
	const asks = Array.from({ length: SITTING + 1 }, (_, n) => ({ ...ASKS[0], handle: `Q${n + 1}` }));
	const at = (n: number) => `${SESSION}/Q${n}`;
	const hub = await standInHub(t, { "/api/hub": index(asks, [], { queue: { [at(1)]: { act: "skip", until: NOW / 1000 + HOUR } } }) }, () => NOW);
	await hub.start();
	await hub.waiting();
	await hub.judge(...asks.map((_, n) => judgment(at(n + 1), { urgent: 3, important: 2 })));
	assert.deepEqual(ids(await hub.waiting()).map((line) => line.split(",")[0]).at(-1), at(1));
	assert.equal(hub.file()[at(SITTING + 1)]!.left, true);
});

test("an exam still weeks away stands on top of a full queue, and a thing worth less makes no room for itself", async (t) => {
	const asks = Array.from({ length: SITTING + 1 }, (_, n) => ({ ...ASKS[0], handle: `Q${n + 1}`, written: 1_798_100_000 + n }));
	const at = (n: number) => `${SESSION}/Q${n}`;
	const hub = await standInHub(t, { "/api/hub": index(asks, LIFE) }, () => NOW);
	await hub.start();
	await hub.waiting();
	await hub.judge(...asks.map((_, n) => judgment(at(n + 1), { urgent: 3, important: 2 })), judgment(THESIS, { urgent: 1, important: 3 }));
	const standing = ids(await hub.waiting()).map((line) => line.split(",")[0]);
	assert.deepEqual(standing, [...asks.slice(0, SITTING).map((_, n) => at(n + 1)), THESIS]);
	assert.deepEqual(Object.entries(hub.file()).filter(([, { left }]) => left).map(([id]) => id), [at(SITTING + 1)]);
});
