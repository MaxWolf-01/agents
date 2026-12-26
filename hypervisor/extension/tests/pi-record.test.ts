// What mx's extension for pi (mx/adapters/pi/session.ts) does at pi's events, by a stand-in for pi and mx's own hook: the
// parts of it that the checks in the real pi (mx/adapters/test_record_full_path.py) cannot tell from pi's own doing.

import assert from "node:assert/strict";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { beforeEach, test } from "node:test";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import extension from "../../../mx/adapters/pi/session.ts";

const RECORDS = path.join(homedir(), ".local", "state", "mx", "sessions");
process.env.TMPDIR = homedir(); // where the hook notes whom it has told
const MESSAGE = { type: "message" };
beforeEach(() => rmSync(RECORDS, { recursive: true, force: true }));

/** A pi with the extension loaded, a session open whose file holds `entries`, and what its user sees. */
function pi(session: string, { entries = [], parentSession }: { entries?: object[]; parentSession?: string } = {}) {
	const handlers: Record<string, (event: object, ctx: object) => unknown> = {};
	extension({ on: (event: string, does: (event: object, ctx: object) => unknown) => (handlers[event] = does) } as unknown as ExtensionAPI);
	const seen = { shown: [] as string[], box: "", footer: undefined as string | undefined };
	const ctx = {
		mode: "tui", hasUI: true, cwd: homedir(), model: { id: "a-model" }, thinkingLevel: "low", isIdle: () => true, getContextUsage: () => undefined,
		sessionManager: { getSessionId: () => session, getSessionFile: () => "", getSessionName: () => "", getEntries: () => entries, getHeader: () => ({ parentSession }) },
		ui: { notify: (text: string) => seen.shown.push(text), setStatus: (_: string, text?: string) => (seen.footer = text), setEditorText: (text: string) => (seen.box = text), getEditorText: () => seen.box },
	};
	return { seen, on: (event: string, fields: object = {}) => handlers[event]({ type: event, ...fields }, ctx) };
}

const startsProgram = () => process.getActiveResourcesInfo().includes("ProcessWrap");

test("a session that begins as a clone, a fork or anew starts no program, for which pi would wait and then empty the input box", async () => {
	const from = "2026-12-26T00-00-00_s-0.jsonl";
	const begun: [object, Parameters<typeof pi>[1]][] = [
		[{ reason: "fork", previousSessionFile: from }, { entries: [MESSAGE] }],
		[{ reason: "new", previousSessionFile: from }, {}],
		[{ reason: "startup" }, {}],
		[{ reason: "startup" }, { entries: [MESSAGE], parentSession: from }],
	];
	for (const [event, opened] of begun) {
		const started = pi("s-1", opened).on("session_start", event);
		assert.equal(startsProgram(), false, JSON.stringify([event, opened]));
		await started;
	}
	const resumed = pi("s-1", { entries: [MESSAGE] }).on("session_start", { reason: "resume" });
	assert.equal(startsProgram(), true, "a program started is seen here");
	await resumed;
});

test("a refused prompt comes back above what was typed since, and its images go along with the next one", async () => {
	const window = pi("s-2");
	await window.on("session_start", { reason: "startup" });
	assert.equal(await window.on("input", { text: "first" }), undefined);
	const id = readFileSync(path.join(RECORDS, "ids", "s-2"), "utf8");
	const file = path.join(RECORDS, `${id}.json`);
	const record = JSON.parse(readFileSync(file, "utf8"));
	assert.equal(window.seen.footer, id.slice(0, 4));
	const began = readFileSync(`/proc/${process.ppid}/stat`, "utf8").split(") ").at(-1)!.split(" ")[19];
	writeFileSync(file, JSON.stringify({ ...record, held: { ...record.held, pid: process.ppid, began } }));
	window.seen.box = "typed since";
	assert.deepEqual(await window.on("input", { text: "look at it", images: ["one"] }), { action: "handled" });
	assert.equal(window.seen.box, "look at it\ntyped since");
	assert.match(window.seen.shown.join(), /^Not answered: session .* is open in another window.* Its images go along with your next message\.$/);
	writeFileSync(file, JSON.stringify(record));
	assert.deepEqual(await window.on("input", { text: "look at them", images: ["two"] }), { action: "transform", text: "look at them", images: ["one", "two"] });
	assert.equal(await window.on("input", { text: "again" }), undefined);
});

test("that no record can be kept is told once, whichever event met it first", async () => {
	mkdirSync(path.dirname(RECORDS), { recursive: true });
	writeFileSync(RECORDS, "no directory");
	const window = pi("s-3", { entries: [MESSAGE] });
	await window.on("session_start", { reason: "startup" });
	await window.on("input", { text: "first" });
	await window.on("agent_settled");
	assert.equal(window.seen.shown.length, 1);
	assert.match(window.seen.shown[0], /^mx keeps no record of this session for now/);
});
