// What waits on max, as the hypervisor lists and judges it: a stand-in for the container hub answers on a unix socket as
// the real one does (dotfiles, bin/container-hub), and the judgments' file is read as that hub reads it.

import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, realpathSync, rmSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { type TestContext, test } from "node:test";
import { inbox } from "../src/inbox.ts";
import { watchQueue } from "../src/queue.ts";
import { queueTools } from "../src/tools.ts";
import { resultText, until, waitingPings } from "./helpers.ts";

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

/** A hub of the test's own whose answers, by path, the test sets, and which tells its streams what the test says. */
async function standInHub(t: TestContext, answers: Record<string, object>) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-hub-")));
	const socket = path.join(dir, "hub.sock");
	const store = path.join(dir, "store");
	const streams = new Set<http.ServerResponse>();
	const server = http.createServer((request, response) => {
		if (request.url!.endsWith("/events")) {
			response.writeHead(200, { "Content-Type": "text/event-stream" });
			response.write('retry: 1000\n: connected\n\ndata: {"type": "code"}\n\n');
			streams.add(response);
			return;
		}
		const said = answers[request.url!];
		response.writeHead(said ? 200 : 502, { "Content-Type": "application/json" });
		response.end(JSON.stringify(said ?? { error: "silent" }));
	});
	const start = () => new Promise<void>((resolve) => server.listen(socket, resolve));
	t.after(() => {
		server.closeAllConnections();
		server.close();
		rmSync(dir, { recursive: true, force: true });
	});
	const [waiting, judge] = queueTools({ socket }, store);
	const call = (tool: typeof waiting, params: object) => tool.execute("call", params as never, undefined, undefined, undefined as never).then(resultText);
	return {
		config: { socket },
		store,
		answers,
		start,
		tell: (type: string) => streams.forEach((stream) => stream.write(`data: ${JSON.stringify({ type })}\n\n`)),
		waiting: (params = {}) => call(waiting, params),
		judge: (...judgments: object[]) => call(judge, { judgments }),
		file: () => JSON.parse(readFileSync(path.join(store, "judgments.json"), "utf8")) as Record<string, Record<string, unknown>>,
	};
}
const judgment = (id: string, grades = {}) => ({ id, urgent: 3, important: 2, why: "One yes frees 30 minutes of work.", step: "Read the two options.", ...grades });
/** The ids a listing gives, in its order. */
const ids = (listing: string) => listing.split("\n").filter((line) => line.startsWith(SESSION) || line.startsWith("life/"));

test("waiting lists each question, to-do and deadline with what the asking session says it unblocks, and neither an appointment nor what max dismissed", async (t) => {
	const dismissed = question("Q2", "Drop the old log?");
	const mark = (sig: string) => ({ [`${SESSION}/Q2`]: { sig, dismissed: true } });
	const hub = await standInHub(t, { "/api/hub": index([...ASKS, dismissed], LIFE, { queue: mark('["Drop the old log?",[],1798100000]') }) });
	await hub.start();
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing), [NOTICE, KEY, THESIS]);
	assert.match(listing, /Does a third failure tell the user\?\n {2}\(a\) A notice \(b\) The log\n {2}unblocks: the notice & its test, about 30 minutes\n {2}not judged/);
	assert.match(listing, /Rotate the storage key\n {2}unblocks: not said/);
	assert.doesNotMatch(listing, /4 of 210/);
	assert.match(await hub.waiting({ id: NOTICE }), /4 of 210 failed/, "one item comes with what it rests on");

	hub.answers["/api/hub"] = index([dismissed], [], { queue: mark("as it stood before") });
	assert.deepEqual(ids(await hub.waiting()), [`${SESSION}/Q2`], "a dismissal lapses once the item changes");
});

test("judge places what waits in the file the hub reads, and a changed item is not judged until it is judged again", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index(ASKS, LIFE) });
	await hub.start();
	const said = await hub.judge(judgment(NOTICE, { why: "One yes frees\n30 minutes of work." }), judgment(THESIS, { urgent: 1 }), judgment(`${SESSION}/Q9`));
	assert.match(said, /^Judged 2\./);
	assert.ok(said.includes(`These wait no longer: ${SESSION}/Q9.`) && said.includes(`Still not judged: ${KEY}.`), said);
	const { urgent, important, why, step } = hub.file()[NOTICE];
	assert.deepEqual({ urgent, important, why, step }, { urgent: 3, important: 2, why: "One yes frees 30 minutes of work.", step: "Read the two options." });
	assert.deepEqual(Object.keys(hub.file()), [NOTICE, THESIS]);
	const listing = await hub.waiting();
	assert.deepEqual(ids(listing), [KEY, NOTICE, THESIS], "what is not judged comes first");
	assert.match(listing, /judged 0m ago: urgent 1, important 2\. One yes frees 30 minutes of work\. First step: Read the two options\./);

	hub.answers["/api/hub"] = index(ASKS, [{ ...LIFE[0], due: 1_798_200_000 }]);
	assert.match(await hub.waiting({ id: THESIS }), /not judged$/, "its deadline moved");
	hub.answers["/api/hub"] = index([{ ...ASKS[0], written: 1_798_100_009 }]);
	assert.match(await hub.waiting(), /judged 0m ago/, "its record written again with the same words is the same item");
});

test("two judge calls of one turn keep each other's judgments, and a judgment goes with its item, unless its host is silent", async (t) => {
	const theirs = `${SESSION.replace("9", "8")}/Q1`;
	const pc = index([ASKS[0]]);
	pc.units[0].unit = theirs.split("/")[0];
	const hub = await standInHub(t, { "/api/hub": index(ASKS, [], { peers: ["pc"] }), "/h/pc/api/hub": pc });
	await hub.start();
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

test("a ping says when something waits that is not judged, once an item, and what comes within the gap waits for its end", async (t) => {
	const hub = await standInHub(t, { "/api/hub": index([ASKS[0]]) });
	const failures: unknown[] = [];
	const store = hub.store;
	const from = "[what waits on max] ";
	const read = () => inbox(store).takePings(() => true);
	const stop = watchQueue(hub.config, store, inbox(store), (error) => failures.push(error), { gap: 300, retry: 10 });
	t.after(stop);
	await hub.start();
	assert.ok(await until(async () => (await waitingPings(store)).length > 0), "a hub that starts later is followed once it answers");
	assert.deepEqual(await waitingPings(store), [`${from}1 of 1 not judged.`]);
	await read();
	const first = performance.now();

	hub.answers["/api/hub"] = index(ASKS);
	hub.tell("disk");
	assert.ok(await until(async () => (await waitingPings(store)).length > 0));
	assert.ok(performance.now() - first > 200, "the second ping waited for the gap");
	assert.deepEqual(await waitingPings(store), [`${from}2 of 2 not judged.`]);
	await read();

	await hub.judge(judgment(NOTICE), judgment(KEY));
	hub.answers["/api/hub"] = index(ASKS, LIFE);
	hub.tell("life");
	assert.ok(await until(async () => (await waitingPings(store)).length > 0));
	assert.deepEqual(await waitingPings(store), [`${from}1 of 3 not judged.`], "the two judged and the one new");
	assert.deepEqual(failures, []);
});
