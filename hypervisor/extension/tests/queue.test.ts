// What waits on max, as the hypervisor lists and judges it, beside a stand-in for the container hub; the judgments' file is
// read as that hub reads it.

import assert from "node:assert/strict";
import { test } from "node:test";
import { inbox } from "../src/inbox.ts";
import { type After, watchQueue } from "../src/queue.ts";
import { until, waitingPings } from "./helpers.ts";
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
const ids = (listing: string) => listing.split("\n").filter((line) => line.startsWith(SESSION) || line.startsWith("life/"));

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

test("act hands the hub max's act, says until when, and passes on why the hub refuses", async (t) => {
	const hub = await standInHub(t, { "/api/token": { token: "t0ken" }, "/api/queue": { error: "Thu is after its deadline, Wed" } }, () => NOW);
	await hub.start();
	const later = { id: THESIS, act: "later", until: "three days" };
	await assert.rejects(hub.act(later), /Thu is after its deadline, Wed/);
	hub.answers["/api/queue"] = { ok: true, mark: { act: "later", until: NOW / 1000 + 3600 } };
	assert.equal(await hub.act({ ...later, past_deadline: true }), "Off his list until Thu, 24 Dec 2026, 14:00 CET.");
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
	assert.match(await hub.waiting({ id: THESIS }), /not judged$/, "its deadline moved");
	hub.answers["/api/hub"] = index([{ ...ASKS[0], written: 1_798_100_009 }]);
	assert.match(await hub.waiting(), /judged 0m ago/, "its record written again with the same words is the same item");
});

test("a judgment of an item that changed after waiting showed it, or that waiting never showed, is not kept", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index([ASKS[0]]) });
	await hub.start();
	assert.match(await hub.judge(judgment(NOTICE)), /^Judged 0\. These are not as you last read them.*Still to judge/, "never read");
	await hub.waiting();
	hub.answers["/api/hub"] = index([{ ...ASKS[0], headline: "Does the key go to the new host?" }]);
	assert.ok((await hub.judge(judgment(NOTICE))).includes(`read them with waiting first: ${NOTICE}. Still to judge: ${NOTICE}.`));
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

test("the watch pings when something is to judge, once an item and at most every 10 minutes, and takes a changed item's judgment out of the file", async (t) => {
	const time = movedClock();
	const putOff = { [KEY]: { act: "later", until: time.clock() / 1000 + 3600 } };
	const hub = await standInHub(t, { "/api/hub": index(ASKS, [], { peers: ["pc"], queue: putOff }), "/h/pc/api/hub": index([]) }, time.clock);
	const failures: unknown[] = [];
	const store = hub.store;
	const pinged = () => until(async () => (await waitingPings(store)).length > 0);
	/** The pings since the last call. */
	const read = async () => {
		const pings = await waitingPings(store);
		await inbox(store).takePings(() => true);
		return pings.map((ping) => ping.replace("[what waits on max] ", ""));
	};
	t.after(watchQueue(hub.config, store, inbox(store), (error) => failures.push(error), { ...time, retry: 10 }));
	await hub.start();
	assert.ok(await pinged(), "a hub that starts later is followed once it answers");
	assert.deepEqual(await read(), ["1 of 1 to judge, by your skill ranking."]);

	// What max put off is back within the gap: a timer is set for its end, and nothing comes before.
	hub.answers["/api/hub"] = index(ASKS, [], { peers: ["pc"] });
	hub.tell("queue");
	assert.ok(await until(() => time.next() === 10 * 60_000));
	assert.deepEqual(await read(), []);
	time.pass(10 * 60_000);
	assert.ok(await pinged());
	assert.deepEqual(await read(), ["2 of 2 to judge, by your skill ranking."]);

	// Judged, then a deadline of a relayed host's, told by that host's stream alone, a gap later.
	await hub.waiting();
	await hub.judge(judgment(NOTICE), judgment(KEY));
	time.pass(10 * 60_000);
	const far = { ...LIFE[0], due: (time.clock() + 48 * HOUR) / 1000 };
	hub.answers["/h/pc/api/hub"] = index([], [far]);
	hub.tell("life", "/h/pc/events");
	assert.ok(await pinged());
	assert.deepEqual(await read(), ["1 of 3 to judge, by your skill ranking."], "the two judged and the one new");

	// The look a changed item brings takes its judgment out; its ping is the same look's.
	time.pass(10 * 60_000);
	hub.hangUp();
	assert.ok(await until(() => hub.streams("/events") === 0) && (await until(() => hub.streams("/events") === 1)), "a stream that ended is followed again");
	hub.answers["/api/hub"] = index([ASKS[0], { ...ASKS[1], headline: "Rotate both keys" }], [], { peers: ["pc"] });
	hub.tell("disk");
	assert.ok(await pinged());
	assert.deepEqual(await read(), ["2 of 3 to judge, by your skill ranking."]);
	assert.deepEqual(Object.keys(hub.file()), [NOTICE]);

	// Events that bring nothing new bring no ping; the last one is known to be looked at since it empties the file.
	time.pass(10 * 60_000);
	hub.tell("disk");
	hub.answers["/api/hub"] = index([ASKS[1]], [], { peers: ["pc"] });
	hub.answers["/h/pc/api/hub"] = index([], [far]);
	await hub.waiting();
	await hub.judge(judgment(KEY), judgment(THESIS));
	hub.answers["/api/hub"] = index([], [], { peers: ["pc"] });
	hub.tell("disk");
	assert.ok(await until(() => Object.keys(hub.file()).join() === THESIS));
	assert.deepEqual(await read(), []);

	// Nothing but time passes: half of what was left to the deadline.
	assert.ok(await until(() => Number.isFinite(time.next())));
	time.pass(time.next());
	assert.ok(await pinged());
	assert.deepEqual(await read(), ["1 of 1 to judge, by your skill ranking."]);
	assert.deepEqual(failures, []);
});
