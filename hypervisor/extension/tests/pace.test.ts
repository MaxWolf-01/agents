// How the hypervisor paces itself: wait and a background delegate return at once, and what they wait on reaches the
// inbox later as a ping, which the watch delivers at once (live.test.ts). job and claude are stand-ins on PATH that
// record how they were called and answer once the test releases them.

import assert from "node:assert/strict";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import type { ToolDefinition } from "@earendil-works/pi-coding-agent";
import { inbox } from "../src/inbox.ts";
import { background, STOPPED, waitTool } from "../src/pace.ts";
import { sessionTools } from "../src/tools.ts";
import { pinged, resultText, waitingPings } from "./helpers.ts";

const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-pace-")));
after(() => rmSync(dir, { recursive: true, force: true }));
const home = path.join(dir, "home");
const bin = path.join(dir, "bin");
mkdirSync(home);
mkdirSync(bin);
// Each stand-in records its arguments in `<program>.calls`, then waits for `<program>.release`, whose first line is
// the exit code and whose rest it prints.
for (const program of ["job", "claude"]) {
	writeFileSync(
		path.join(bin, program),
		`#!${process.execPath}
const fs = require("node:fs");
const at = ${JSON.stringify(dir)} + "/" + ${JSON.stringify(program)};
fs.appendFileSync(at + ".calls", JSON.stringify(process.argv.slice(2)) + "\\n");
const answer = () => {
	if (!fs.existsSync(at + ".release")) return setTimeout(answer, 20);
	const [code, ...said] = fs.readFileSync(at + ".release", "utf8").split("\\n");
	process.stdout.write(said.join("\\n"));
	process.exit(Number(code));
};
answer();
`,
	);
	chmodSync(path.join(bin, program), 0o755);
}
// No quota is read, whatever this host has: where the work goes does not hang on it.
writeFileSync(path.join(bin, "clawd"), "#!/bin/sh\nexit 1\n", { mode: 0o755 });
process.env.PATH = `${bin}:${process.env.PATH}`;
process.env.MODEL_RUNS_LOG = path.join(dir, "runs.jsonl");

/** A store of the test's own, background work posting to its inbox, and the tools that start that work. */
function setUp() {
	const store = realpathSync(mkdtempSync(path.join(dir, "store-")));
	for (const program of ["job", "claude"]) rmSync(path.join(dir, `${program}.release`), { force: true });
	for (const program of ["job", "claude"]) rmSync(path.join(dir, `${program}.calls`), { force: true });
	const work = background(inbox(store));
	const call = (tool: ToolDefinition, params: object) => tool.execute("call", params as never, undefined, undefined, undefined as never).then(resultText);
	const wait = (params: object) => call(waitTool(work), params);
	const delegate = (params: object) => call(sessionTools({ home, store }, work).find((t) => t.name === "delegate")!, { kind: "code", purpose: "make", ...params });
	return { store, work, wait, delegate };
}

/** Renamed into place, since a stand-in may look between a file's creation and its content. */
const release = (program: string, code: number, said: string) => {
	const file = path.join(dir, `${program}.release`);
	writeFileSync(`${file}.tmp`, `${code}\n${said}`);
	renameSync(`${file}.tmp`, file);
};
/** Claude Code ends its run with `said` as the answer. */
const answers = (said: string) => release("claude", 0, `${JSON.stringify({ type: "result", subtype: "success", result: said })}\n`);
const calls = (program: string) => readFileSync(path.join(dir, `${program}.calls`), "utf8").trim().split("\n").map((line) => JSON.parse(line) as string[]);

test("wait on a job returns at once, and the job's end reaches the inbox as a ping [wait <job>] with job's status line", async () => {
	const { store, wait } = setUp();
	const said = await wait({ job: "api-build", minutes: 20, stall: 1.5, note: "check the migration" });
	assert.match(said, /api-build/);
	await pinged(store, { within: 300 });
	assert.deepEqual(await waitingPings(store), [], "nothing arrives while the job runs");
	release("job", 0, "done  exit=0 ended=2026-10-13T12:00:00+00:00 secs=4\n-- log tail\nok");
	assert.deepEqual(await pinged(store), ["[wait api-build] done  exit=0 ended=2026-10-13T12:00:00+00:00 secs=4\n-- log tail\nok\nYour note: check the migration"]);
	assert.deepEqual(calls("job"), [["wait", "api-build", "--deadline", "1200", "--stall", "90"]]);
});

test("a deadline that passes first reaches the inbox as job says it, whatever its exit code", async () => {
	const { store, wait } = setUp();
	await wait({ job: "api-build", minutes: 1 });
	release("job", 5, "deadline  not finished 60s into this wait");
	assert.deepEqual(await pinged(store), ["[wait api-build] deadline  not finished 60s into this wait"]);
});

test("a job two machines hold is waited for by its whole name", async () => {
	const { store, wait } = setUp();
	await wait({ job: "api-build@agent@pc", minutes: 1 });
	release("job", 0, "done api-build on agent@pc  exit=0");
	await pinged(store);
	assert.deepEqual(calls("job"), [["wait", "api-build@agent@pc", "--deadline", "60"]]);
});

test("the model's arguments reach job as its arguments, and never a shell", async () => {
	const { store, wait } = setUp();
	const pattern = "$(touch pwned); `touch pwned` | rm -rf ~";
	await wait({ job: "build", minutes: 1, watch: pattern });
	release("job", 3, "watch  pattern matched");
	await pinged(store);
	assert.deepEqual(calls("job"), [["wait", "build", "--deadline", "60", "--watch", pattern]]);
	assert.ok(!existsSync(path.join(process.cwd(), "pwned")) && !existsSync(path.join(bin, "pwned")));
});

test("wait refuses what job would misread, a wait with no deadline, and a timer longer than a week", async () => {
	const { wait } = setUp();
	for (const params of [{ job: "build" }, { job: "build", minutes: 0 }, { job: "--status", minutes: 1 }, { job: "a b", minutes: 1 }, { job: "build@", minutes: 1 }, { job: "build@-x", minutes: 1 }, { job: "build", minutes: 1, watch: "-f/etc/passwd" }, { minutes: 1, stall: 2 }, { minutes: 7 * 24 * 60 + 1 }])
		await assert.rejects(wait(params), Error, JSON.stringify(params));
	assert.ok(!existsSync(path.join(dir, "job.calls")), "job never ran");
});

test("wait with no job is a timer: a ping [wait] once the minutes are up", async () => {
	const { store, wait } = setUp();
	await wait({ minutes: 0.002, note: "look at agents:board" });
	assert.deepEqual(await pinged(store), ["[wait] 0.002 minutes are up.\nYour note: look at agents:board"]);
});

test("wait with probe lists the jobs", async () => {
	const { wait } = setUp();
	release("job", 0, "api-build running  since 2026-10-13T12:00:00+00:00");
	assert.equal(await wait({ probe: true }), "api-build running  since 2026-10-13T12:00:00+00:00");
	assert.deepEqual(calls("job"), [["probe"]]);
});

test("a background delegate returns an id at once, and its answer reaches the inbox as a ping [delegate <id>]", async () => {
	const { store, delegate } = setUp();
	const said = await delegate({ task: "summarise the board", background: true });
	const id = /Delegated as (\w+)/.exec(said)?.[1];
	assert.ok(id, said);
	assert.match(said, /\nclaude-opus-5-6 at low effort on claude\/personal, held by: classifier; the default for code\./);
	assert.deepEqual(await waitingPings(store), []);
	answers("three tickets wait on max");
	assert.deepEqual(await pinged(store), [`[delegate ${id}] three tickets wait on max`]);
	assert.equal(calls("claude").length, 1);
});

test("a background delegate that fails says so in its ping; one with no task is refused before it starts", async () => {
	const { store, delegate } = setUp();
	await assert.rejects(delegate({ task: " ", background: true }), /empty/);
	await delegate({ task: "x", background: true });
	release("claude", 1, "");
	const [ping] = await pinged(store);
	assert.match(ping, /^\[delegate \w+\] failed: model-runs run/);
});

test("without background, delegate answers in the turn and posts no ping", async () => {
	const { store, delegate } = setUp();
	answers("the answer");
	assert.match(await delegate({ task: "x" }), /^claude-opus-5-6 at low effort on claude\/personal, held by: classifier; the default for code\.[^]*\n\nthe answer$/);
	assert.deepEqual(await waitingPings(store), []);
});

test("what still runs when the session ends posts that it stopped, with its note, and work started after runs again", async () => {
	const { store, work, wait } = setUp();
	await wait({ job: "api-build", minutes: 20, note: "merge if green" });
	await wait({ minutes: 20 });
	await work.stop();
	assert.deepEqual((await waitingPings(store)).sort(), [`[wait api-build] ${STOPPED}\nYour note: merge if green`, `[wait] ${STOPPED}`]);
	await wait({ minutes: 0.001 });
	assert.match((await pinged(store, { count: 3 })).at(-1)!, /minutes are up/);
});
