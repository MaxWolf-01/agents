// max's sessions as a talk speaks of them: from what the hub answers to the lines the voice opens with, and the one he
// means by a code, an id or a name.

import assert from "node:assert/strict";
import { test } from "node:test";
import { waiting } from "../src/queue.ts";
import { named, overview, whole } from "../src/talk/sessions.ts";
import { toTell } from "../src/talk/waiting.ts";
import { standInHub } from "./stand-in-hub.ts";

const NOW = Date.parse("2026-12-27T12:00:00Z");
const ask = (handle: string, headline: string) => ({ handle, kind: "question", written: NOW / 1000 - 7200, headline, detail: "", recap: "", unblocks: "", options: [], links: [] });
const unit = (id: string, title: string, more: object = {}) => ({ unit: `${id}-0000-4000-8000-000000000000`, session: id, project: "app", title, state: "idle", called: "", last: NOW / 1000 - 600, asks: [], ...more });
const UNITS = [
	unit("aaaa1111", "Upload retries", { called: "k7m4", status_line: "The retries are in", asks: [ask("Q1", "Does a third failure tell the user?")] }),
	unit("bbbb2222", "Search page", { called: "p2x9", asks: [ask("Q1", "Which index first?")] }),
	unit("cccc3333", "Login by key", { state: "busy", runs: [{}], status_line: "Tests run", asks: [ask("Q1", "Which key?"), ask("Q2", "Which browser?")] }),
	unit("dddd4444", "Move the photos", { tty_job: { pid: 1 } }),
	unit("eeee5555", "Old colours"),
	unit("ffff6666", "Triage form", { called: "z3z3", project: "helferline", asks: [ask("Q1", "Merge the intake form?")] }),
	unit("fafa6666", "Phone form", { status_line: "Helferline has its form", asks: [ask("Q1", "Which field first?")] }),
	unit("abab7777", "Put aside", { dismissed: true }),
	unit("cdcd8888", "Over", { state: "ended" }),
];

async function queue(t: Parameters<typeof standInHub>[0]) {
	const index = { units: UNITS, life: { items: [], failed: [] }, queue: {}, peers: ["pc", "gone"] };
	const hub = await standInHub(t, {
		"/api/hub": index,
		"/h/pc/api/hub": { ...index, peers: [], units: [unit("abcd9999", "Old photos", { last: 0 })] },
		"/h/gone/api/hub": { ...index, peers: [], units: [unit("dcba9999", "Last seen", { state: "busy" })], unreachable: { at: 1 } },
	});
	await hub.start();
	return await waiting(hub.config, hub.store);
}
const sessions = async (t: Parameters<typeof queue>[0]) => (await queue(t)).sessions;

test("each open session is told once, under what it waits for, its question first in the queue's order", async (t) => {
	const told = overview(await sessions(t), ["bbbb2222-0000-4000-8000-000000000000/Q1", "aaaa1111-0000-4000-8000-000000000000/Q1"]).split("\n");
	const after = (heading: RegExp) => told.slice(told.findIndex((line) => heading.test(line)) + 1).slice(0, 2);
	assert.match(after(/^Held up in their own window.*: 1\.$/)[0]!, /id dddd: Move the photos/);
	assert.deepEqual(after(/^Standing still until he answers.*: 2\.$/), ["- p2x9: Search page. asks: Which index first?", "- k7m4: Upload retries. asks: Does a third failure tell the user?"]);
	assert.match(after(/^At work now: 1\.$/)[0]!, /id cccc: Login by key\. asks: Which key\? \(and 1 more\); Tests run/);
	assert.deepEqual(after(/wanting nothing of him.*: 2\.$/), ["- id eeee: Old colours", "- id abcd: Old photos, on pc"]);
	assert.ok(!told.some((line) => /Put aside|: Over|Last seen/.test(line)), "nor what was last read of a host that is gone");
	for (const { title } of UNITS.slice(0, 5)) assert.equal(told.filter((line) => line.includes(title)).length, 1, title);
});

test("the-hypervisor-is-talked-to-by-voice#P3: a session at his work is counted, and neither listed nor found", async (t) => {
	const all = await sessions(t);
	assert.match(overview(all, []), /and 2 at his work/);
	assert.doesNotMatch(overview(all, []), /triage|intake|z3z3|helfer/i);
	for (const said of ["z3z3", "the triage form", "ffff"]) assert.ok(!named(all, said).some(({ title }) => title === "Triage form"), said);
	const told = toTell(await queue(t), (href) => href, NOW);
	assert.deepEqual(told.filter(({ id }) => /^f[fa]/.test(id)).map(({ withheld, material }) => [withheld, material]), [[true, ""], [true, ""]], "nor is what it asks");
});

test("what he put off comes up again a day before it is due", async (t) => {
	const hub = await standInHub(t, { "/api/hub": { units: [], life: { items: [{ id: "tax", source: "reminders", title: "Send the form", due: NOW / 1000 + 48 * 3600 }], failed: [] }, queue: {}, peers: [] } });
	await hub.start();
	const all = await waiting(hub.config, hub.store);
	const at = (hours: number) => toTell(all, (href) => href, NOW + hours * 3_600_000)[0]!.version;
	assert.equal(at(0), at(23));
	assert.notEqual(at(0), at(25));
});

test("a session is found by its code however he spells it, by the start of its id, by its name, and by a code misheard in one sign", async (t) => {
	const all = await sessions(t);
	const found = (said: string) => named(all, said).map(({ title }) => title);
	for (const said of ["k7m4", "K seven, M four", "K 7 M 4", "aaaa", "the upload retries one", "k7n4"]) assert.deepEqual(found(said), ["Upload retries"], said);
	assert.deepEqual(found("the thing about lamps"), []);
	assert.match(whole(named(all, "k7m4")[0]!, NOW), /^k7m4: Upload retries\n.*Last used 10m ago.*What it said last: The retries are in\nAsks him: Does a third failure/s);
});
