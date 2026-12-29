// The session layer over mx's own `sessions` and `pick-model`: how a session is found and told something, where spawn and
// delegate start work and what they say of it, what look shows, and what `hv tell` leaves in the hypervisor's inbox. tmux,
// claude, agy and clawd are stand-ins on PATH that record how they were called and answer as this file says.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { homedir, tmpdir, userInfo } from "node:os";
import path from "node:path";
import { after, beforeEach, test } from "node:test";
import fc from "fast-check";
import { inbox } from "../src/inbox.ts";
import { FAMILIES, KINDS, MODELS, PURPOSES } from "../src/place.ts";
import { delegation, find, look, reportBack, type Session, slug, spawn, spawnedWindows, tell } from "../src/sessions.ts";
import { unsent } from "./helpers.ts";

const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-sessions-")));
after(() => rmSync(dir, { recursive: true, force: true }));

const bin = path.join(dir, "bin");
const calls = path.join(dir, "calls.jsonl");
const answers = path.join(dir, "answers.json");
mkdirSync(bin);
for (const program of ["tmux", "claude", "agy", "clawd"]) {
	const file = path.join(bin, program);
	writeFileSync(
		file,
		`#!${process.execPath}
const fs = require("node:fs");
const argv = process.argv.slice(2);
fs.appendFileSync(${JSON.stringify(calls)}, JSON.stringify({ program: ${JSON.stringify(program)}, argv, cwd: process.cwd(), spawned: process.env.MX_SPAWNED, token: process.env.CLAUDE_CODE_OAUTH_TOKEN, profile: process.env.CLAUDE_CONFIG_DIR, input: argv[0] === "-p" ? fs.readFileSync(0, "utf8") : undefined }) + "\\n");
const said = JSON.parse(fs.readFileSync(${JSON.stringify(answers)}, "utf8"))[${JSON.stringify(program)} + " " + argv[0]] ?? { out: "" };
process.stdout.write(said.out ?? "");
process.exit(said.code ?? 0);
`,
	);
	chmodSync(file, 0o755);
}
process.env.PATH = `${bin}:${process.env.PATH}`;

/** Sets what the stand-ins answer, by program and first argument, and forgets earlier calls. */
function answering(said: Record<string, { out?: string; code?: number }>) {
	writeFileSync(answers, JSON.stringify(said));
	rmSync(calls, { force: true });
}
const called = (): { program: string; argv: string[]; cwd: string; spawned?: string; token?: string; profile?: string; input?: string }[] =>
	readFileSync(calls, "utf8")
		.trim()
		.split("\n")
		.map((line) => JSON.parse(line));
beforeEach(() => answering({}));

/** `clawd quota --json`'s answer with this much of each subscription's week used, which resets on 2 January 2099. */
const quota = (used: Record<string, number>) => ({
	"clawd quota": { out: JSON.stringify({ subscriptions: Object.entries(used).map(([subscription, week]) => ({ subscription, read: "2099-01-01T00:00:00Z", error: null, windows: { week: { used: week, resets: "2099-01-02T00:00:00Z" } } })) }) },
});
const OPEN = quota({ "claude/personal": 40, "agy/gemini": 20 });
/** What the window a call opened runs: tmux's arguments after the format it prints. */
const windowRuns = () => {
	const { argv } = called().find((c) => /^new-(session|window)$/.test(c.argv[0]))!;
	return argv.slice(argv.indexOf("#{pane_id} #{pane_pid}") + 1);
};

/** A home of its own, with a repo directory in it, an empty store, and Claude Code trusted in the whole home. */
function home() {
	const at = mkdtempSync(path.join(dir, "home-"));
	mkdirSync(path.join(at, "my.repo"));
	writeFileSync(path.join(at, ".claude.json"), JSON.stringify({ projects: { [at]: { hasTrustDialogAccepted: true } } }));
	return { home: at, store: path.join(at, "store"), repo: path.join(at, "my.repo") };
}

test("a window name is letters, digits, - and _, starting with neither - nor _", () => {
	assert.equal(slug("hypervisor-orchestrators"), "hypervisor-orchestrators");
	assert.equal(slug(".dotfiles"), "dotfiles");
	assert.equal(slug("fix the #(rm) bug!"), "fix-the-rm-bug");
	assert.equal(slug("--settings"), "settings");
	fc.assert(fc.property(fc.string(), (text) => assert.match(slug(text), /^([A-Za-z0-9][A-Za-z0-9_-]*)?$/)));
});

test("spawn starts the repo's tmux session with the window, runs claude with the prompt, says where the work went and why, and records the window", async () => {
	const { home: at, store, repo } = home();
	answering({ ...OPEN, "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
	assert.equal(
		await spawn({ home: at, store }, { dir: "my.repo", name: "board fix", prompt: " fix the board ", kind: "code" }),
		`Started my-repo:board-fix in ${repo}. max steps in with: tmux switch-client -t %5\nclaude-opus-5-6 at low effort on claude/personal, held by: instructions, and the user can be asked; the default for code.`,
	);
	const opened = called().find((c) => c.argv[0] === "new-session")!;
	assert.deepEqual(opened.argv.slice(0, 11), ["new-session", "-d", "-s", "my-repo", "-n", "board-fix", "-c", repo, "-P", "-F", "#{pane_id} #{pane_pid}"]);
	assert.deepEqual(windowRuns(), [
		...["env", "-u", "CLAUDE_ACCOUNT", "-u", "CLAUDE_CODE_OAUTH_TOKEN", "-u", "CLAUDE_CONFIG_DIR"],
		...["claude", "--permission-mode", "bypassPermissions", "--name", "board-fix", "--model", "claude-opus-5-6", "--effort", "low", "--", `fix the board\n\n${reportBack(store)}`],
	]);
	assert.deepEqual(
		(await spawnedWindows(store)).map(({ at: _, ...w }) => w),
		[{ pane: "%5", pid: 4242, window: "my-repo:board-fix", dir: repo }],
	);
});

test("light work opens on agy, with the prompt as its first message, and the answer says why and what holds it", async () => {
	const { home: at, store, repo } = home();
	answering({ ...OPEN, "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
	const said = await spawn({ home: at, store }, { dir: repo, name: "readme", prompt: "rewrite it", kind: "light" });
	assert.ok(said.includes(`\ngemini-4-neon at medium effort on agy/gemini, held by: instructions, and the user can be asked; the default for light.\n`), said);
	assert.match(said, /its trust dialog may hold the prompt/);
	assert.deepEqual(windowRuns(), ["env", "agy", "--model", "gemini-4-neon", "--effort", "medium", "--prompt-interactive", `rewrite it\n\n${reportBack(store)}`]);
});

test("work on another account runs in that account's profile, whatever account the environment is on", async () => {
	const { home: at, store, repo } = home();
	mkdirSync(path.join(at, ".claude-work"));
	answering({ ...quota({ "claude/work": 10 }), "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" }, "claude -p": { out: `${JSON.stringify({ type: "result", subtype: "success", result: "4" })}\n` } });
	await spawn({ home: at, store }, { dir: repo, name: "w", prompt: "b", kind: "light", account: "work" });
	assert.deepEqual(windowRuns().slice(0, 7), ["env", "-u", "CLAUDE_ACCOUNT", "-u", "CLAUDE_CODE_OAUTH_TOKEN", `CLAUDE_CONFIG_DIR=${at}/.claude-work`, "claude"]);
	process.env.CLAUDE_CODE_OAUTH_TOKEN = "the hypervisor's own";
	try {
		await (await delegation({ home: at, store }, { task: "2 + 2?", purpose: "understand", kind: "light", account: "work" })).run();
	} finally {
		delete process.env.CLAUDE_CODE_OAUTH_TOKEN;
	}
	const { token, profile } = called().find((c) => c.program === "claude")!;
	assert.deepEqual([token, profile], [undefined, path.join(at, ".claude-work")]);
});

test("with Claude full, code starts nothing and the answer says when it resets, while light work stands on its own subscription", async () => {
	const { home: at, store, repo } = home();
	answering({ ...quota({ "claude/personal": 97, "agy/gemini": 20 }), "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
	const work = { dir: repo, name: "w", prompt: "b" };
	const waits = /^Error: nothing started: claude\/personal is full, and the work waits until Fri, 2 Jan 2099, 01:00 CET, in [\d.]+ h\. Tell max\.$/;
	await assert.rejects(spawn({ home: at, store }, { ...work, kind: "code" }), waits);
	await assert.rejects(delegation({ home: at, store }, { task: "fix it", purpose: "understand", kind: "code" }), waits);
	assert.ok(!called().some((c) => c.argv[0] === "new-session" || c.program === "claude"), "nothing started");
	await spawn({ home: at, store }, { ...work, kind: "light" });
	assert.equal(windowRuns()[1], "agy");
});

test("the model max named is the one started, or nothing is and the answer says when its subscription resets", async () => {
	const { home: at, store, repo } = home();
	const work = { dir: repo, name: "w", prompt: "b", kind: "code", model: "gemini-4-neon" };
	const tmux = { "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } };
	answering({ ...OPEN, ...tmux });
	assert.match(await spawn({ home: at, store }, work), /\ngemini-4-neon at high effort on agy\/gemini, .*; asked for by name\./);
	assert.deepEqual(windowRuns().slice(0, 4), ["env", "agy", "--model", "gemini-4-neon"]);
	answering({ ...quota({ "claude/personal": 40, "agy/gemini": 99 }), ...tmux });
	await assert.rejects(spawn({ home: at, store }, work), /nothing started: agy\/gemini is full, and the work waits until Fri, 2 Jan 2099/);
	assert.ok(!called().some((c) => c.argv[0] === "new-session"));
	await assert.rejects(delegation({ home: at, store }, { task: "x", purpose: "understand", kind: "light", model: "gemini-4-neon" }), /nothing started: nothing but its instructions would hold gemini-4-neon here\. Tell max\.$/);
	await assert.rejects(spawn({ home: at, store }, { ...work, model: "--json" }), /"--json" is no name pick-model takes/);
});

test("an effort given with the work is the one it runs at, in the default's place", async () => {
	const { home: at, store, repo } = home();
	answering({ ...OPEN, "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
	const said = await spawn({ home: at, store }, { dir: repo, name: "w", prompt: "b", kind: "code", effort: "medium" });
	assert.match(said, /\nclaude-opus-5-6 at medium effort on /);
	assert.equal(windowRuns()[windowRuns().indexOf("--effort") + 1], "medium");
});

test("a review goes to the family that did not write it", async () => {
	const { home: at, store } = home();
	const says = async (work: Omit<Parameters<typeof spawn>[1], "dir" | "name" | "prompt">) => {
		answering({ ...OPEN, "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
		return (await spawn({ home: at, store }, { dir: "my.repo", name: "w", prompt: "b", ...work })).split("\n")[1];
	};
	assert.match(await says({ kind: "review" }), /^gemini-4-neon at high effort/);
	assert.match(await says({ kind: "review", wrote: "gemini" }), /^claude-opus-5-6 at high effort/);
});

test("where another model stands in the answer names the default, and a subscription that cannot be read is named", async () => {
	const { home: at, store } = home();
	answering(quota({ "claude/personal": 40, "agy/gemini": 99 }));
	const { says } = await delegation({ home: at, store }, { task: "x", purpose: "understand", kind: "ml" });
	assert.match(says, /^claude-opus-5-6 at high effort .*; stands in for gemini-4-neon: nothing but its instructions would hold gemini-4-neon here\.$/);
	answering({ "clawd quota": { code: 4 } });
	assert.match((await delegation({ home: at, store }, { task: "x", purpose: "understand", kind: "code" })).says, /\nWhat claude\/personal has left could not be read: .*exit 4/);
});

test("the kinds of work the tools offer are pick-model's, in its order", () => {
	const help = spawnSync(path.resolve(import.meta.dirname, "../../../mx/bin/pick-model"), ["--help"], { encoding: "utf8", env: { ...process.env, COLUMNS: "1000" } }).stdout;
	const listed = [...help.matchAll(/^- (\w+): (.*?)\s*$/gm)].map(([, name, says]) => ({ name, says }));
	assert.deepEqual(KINDS, listed);
	assert.deepEqual(MODELS, ["gemini-4-neon", "claude-opus-5-6"]);
	assert.deepEqual(FAMILIES, ["gemini", "claude"]);
});

test("what a delegated task may be for is what model-runs takes, in its order", () => {
	const refused = spawnSync(path.resolve(import.meta.dirname, "../../../mx/skills/model-runs/model-runs"), ["run", "--kind", "x"], { encoding: "utf8" }).stderr;
	assert.deepEqual(Object.keys(PURPOSES), refused.match(/--kind takes (.*), not x/)![1].split(/, | or /));
	const sessions = path.resolve(import.meta.dirname, "../../../mx/adapters/sessions");
	for (const purpose of Object.keys(PURPOSES)) assert.equal(spawnSync(sessions, ["one-shot", "--model", "opus", "--kind", purpose], { encoding: "utf8" }).status, 0, purpose);
});

test("spawn opens a window in a repo session that runs, and refuses a window name it already has", async () => {
	const { home: at, store, repo } = home();
	answering({ "tmux list-windows": { out: "zsh\nother\n" }, "tmux new-window": { out: "%9 77\n" } });
	await spawn({ home: at, store }, { dir: repo, name: "board-fix", prompt: "b", kind: "code" });
	assert.deepEqual(called().find((c) => c.argv[0] === "new-window")!.argv.slice(0, 5), ["new-window", "-d", "-t", "=my-repo:", "-n"]);
	answering({ "tmux list-windows": { out: "zsh\nboard-fix\n" } });
	await assert.rejects(spawn({ home: at, store }, { dir: repo, name: "board-fix", prompt: "b", kind: "code" }), /my-repo:board-fix exists already/);
	assert.ok(!called().some((c) => c.argv[0] === "new-window"));
	await assert.rejects(spawn({ home: at, store }, { dir: "nowhere", name: "x", prompt: "b", kind: "code" }), /nowhere is not a directory/);
});

test("spawn names the tmux session for the repo the directory lies in, a linked worktree's for its main one", async () => {
	const { home: at, store, repo } = home();
	mkdirSync(path.join(repo, ".git", "worktrees", "wt"), { recursive: true });
	mkdirSync(path.join(repo, "sub", "deeper"), { recursive: true });
	const worktree = path.join(at, "my.repo-ticket");
	mkdirSync(worktree);
	writeFileSync(path.join(worktree, ".git"), `gitdir: ${repo}/.git/worktrees/wt\n`);
	const plain = path.join(at, "notes");
	mkdirSync(plain);
	for (const [where, session] of [[path.join(repo, "sub", "deeper"), "my-repo"], [worktree, "my-repo"], [plain, "notes"]]) {
		answering({ "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
		await spawn({ home: at, store }, { dir: where, name: "w", prompt: "b", kind: "code" });
		const opened = called().find((c) => c.argv[0] === "new-session")!.argv;
		assert.equal(opened[opened.indexOf("-s") + 1], session, where);
		assert.equal(opened[opened.indexOf("-c") + 1], where, "claude runs where it was asked to");
	}
});

test("spawn passes on what may hold the prompt, such as a trust dialog in a directory Claude Code was never trusted in", async () => {
	const { home: at, store, repo } = home();
	rmSync(path.join(at, ".claude.json"));
	answering({ "tmux has-session": { code: 1 }, "tmux new-session": { out: "%5 4242\n" } });
	assert.match(await spawn({ home: at, store }, { dir: repo, name: "w", prompt: "b", kind: "code" }), /^Started [^]*\/my\.repo, so its trust dialog may hold the prompt/);
});

/** A registry entry for `pid` in `home`'s Claude Code config directory `config`. */
function registered(at: string, pid: number, fields: object, config = ".claude") {
	mkdirSync(path.join(at, config, "sessions"), { recursive: true });
	writeFileSync(path.join(at, config, "sessions", `${pid}.json`), JSON.stringify({ pid, sessionId: `id-${pid}`, cwd: at, status: "idle", ...fields }));
}

/** An agy session of `home`'s, `0ca5144a`, run by this process's parent: as mx/adapters/agy/agy_registry.py writes it. */
function runningAgy(at: string) {
	const running = path.join(at, ".local", "state", "mx", "agy-running");
	mkdirSync(running, { recursive: true });
	const began = readFileSync(`/proc/${process.ppid}/stat`, "utf8").split(") ").at(-1)!.split(" ")[19];
	writeFileSync(path.join(running, `${process.ppid}.json`), JSON.stringify({ session: "0ca5144a", began, state: "busy", interactive: true, changed: 1, updated: 1 }));
}

test("look lists an agy session beside a Claude Code one, those in the background last, marks the ones spawn opened, and lists what each subscription has left", async () => {
	const { home: at, store, repo } = home();
	registered(at, process.pid, { name: "orch-1", cwd: repo, tmux: "my-repo:@1.%5" });
	runningAgy(at);
	mkdirSync(store);
	writeFileSync(path.join(store, "spawned.jsonl"), `${JSON.stringify({ at: "t", pane: "%5", pid: process.pid, window: "my-repo:board-fix", dir: repo })}\n`);
	const agents = [
		{ pid: process.pid, cwd: repo, kind: "interactive", name: "orch-1", status: "idle" },
		{ id: "38c26b54", cwd: "/elsewhere", kind: "background", name: "fix tikz", state: "blocked" },
	];
	answering({ ...OPEN, "claude agents": { out: JSON.stringify(agents) }, "tmux list-panes": { out: "%5\tmy-repo:board-fix\n" } });
	assert.equal(
		(await look({ home: at, store }, {})).replaceAll(/resets in [\d.]+ h/g, "resets in N h"),
		["orch-1 · claude · idle · ~/my.repo · my-repo:board-fix · spawned by you", `0ca5144a · agy · busy · ${process.cwd()} · no tmux`, "fix tikz · claude · blocked · /elsewhere · background", "", "Left on each subscription:", "claude/personal open: week 40% used, resets in N h", "agy/gemini open: week 20% used, resets in N h"].join("\n"),
	);
	answering({ "tmux list-panes": { out: "%5\tmy-repo:board-fix\n" }, "tmux capture-pane": { out: "● READY\n\n\n\n❯\n\n" } });
	assert.equal(await look({ home: at, store }, { session: "board-fix" }), "my-repo:board-fix (orch-1) · claude · idle · ~/my.repo\n● READY\n\n❯");
	assert.deepEqual(called().find((c) => c.argv[0] === "capture-pane")!.argv, ["capture-pane", "-p", "-J", "-t", "%5", "-S", "-50"]);
});

test("tell gives the session the message with the report-back line under it, and says why where it cannot", async () => {
	const { home: at, store } = home();
	const socket = path.join(at, "inbox.sock");
	const received: string[] = [];
	const server = createServer((c) => c.on("data", (d) => received.push(d.toString())));
	await new Promise<void>((resolve) => server.listen(socket, resolve));
	registered(at, process.pid, { name: "orch-1", messagingSocketPath: socket });
	runningAgy(at);
	try {
		assert.equal(await tell({ home: at, store }, { session: "orch-1", message: "max says: ship it" }), "Sent to orch-1.");
		const said = JSON.parse(received.join("")).message.content;
		assert.match(said, /^<cross-session-message from-name="hypervisor" /);
		assert.ok(said.includes(`\nmax says: ship it\n\n${reportBack(store)}\n`), said);
		await assert.rejects(tell({ home: at, store }, { session: "0ca5144a", message: "x" }), /0ca5144a cannot be messaged: agy tells the way in to the session's own commands alone/);
	} finally {
		server.close();
	}
});

test("delegate has a model run answer the task in auto mode, marked as spawned, in the directory given or home", async () => {
	const { home: at, store, repo } = home();
	process.env.MODEL_RUNS_LOG = path.join(at, "runs.jsonl");
	answering({ "claude -p": { out: `${JSON.stringify({ type: "result", subtype: "success", session_id: "s", result: "4" })}\n` } });
	assert.equal(await (await delegation({ home: at, store }, { task: "2 + 2?", purpose: "understand", dir: "~/my.repo", kind: "light" })).run(), "4\n");
	await (await delegation({ home: at, store }, { task: "2 + 2?", purpose: "check", kind: "light" })).run();
	const logged = readFileSync(process.env.MODEL_RUNS_LOG, "utf8").trim().split("\n").map((line) => JSON.parse(line));
	assert.deepEqual(logged.map((run) => [run.kind, run.because]), [["understand", "first"], ["check", "first"]]);
	const [inRepo, inHome] = called().filter((c) => c.program === "claude");
	assert.deepEqual(inRepo.argv.slice(0, 9), ["-p", "--model", "claude-opus-5-6", "--effort", "low", "--setting-sources", "user,project,local", "--permission-mode", "auto"]);
	assert.match(inRepo.input!, /^2 \+ 2\?\n\nYour answer goes back to the hypervisor/);
	assert.deepEqual([inRepo.cwd, inHome.cwd], [repo, at]);
	assert.equal(inRepo.spawned, "1", "its long shell calls block, since nothing wakes a -p session once its turn ends");
	answering({ "claude -p": { code: 3 } });
	await assert.rejects((await delegation({ home: at, store }, { task: "2 + 2?", purpose: "understand", kind: "light" })).run(), /model-runs run: /);
});

const session = (pid: number, name: string, window?: string): Session => ({ session: null, code: null, names: [], ids: [], harness: "claude", id: `id-${pid}`, pid, name, cwd: "/r", state: "idle", pane: null, background: false, ...(window ? { window } : {}) });
const live = [session(11, "agents-31", "agents:hypervisor-orchestrators"), session(12, "agents-46", "agents:board"), session(13, "dotfiles-c1", "dotfiles:board"), session(14, "bg-run"), { ...session(15, ""), harness: "agy" }];

test("a session is found by its window, the window alone, its name, its id, or its pid; an ambiguous or unknown name is refused", () => {
	assert.equal(find(live, "agents:hypervisor-orchestrators").pid, 11);
	assert.equal(find(live, "hypervisor-orchestrators").pid, 11);
	assert.equal(find(live, "agents-46").pid, 12);
	assert.equal(find(live, "dotfiles:board").pid, 13);
	assert.equal(find(live, "14").pid, 14);
	assert.equal(find(live, "id-15").pid, 15);
	assert.throws(() => find(live, ""), /live: .*, bg-run, id-15$/, "a session with no name is not called by an empty one");
	assert.throws(() => find(live, "board"), /names several sessions: agents:board \(agents-46\), dotfiles:board \(dotfiles-c1\)/);
	assert.throws(() => find(live, "nope"), /no live session is called "nope"/);
});

test("a session is found by its code, though a longer one begins the same, by its id and every name its work has had, the one it has now before one another had", () => {
	const known = [{ ...session(1, "agents-31"), session: "k7m4xffffffffff2", code: "k7m4", names: ["Two banks", "Ledger import"], ids: ["k7m4xffffffffff2", "k7m4", "w2f9mffffffffff2", "0f2c-An-Earlier-Context"] }, session(12, "agents-46")];
	for (const wanted of ["K7M4", "k7m4x", "K7M4XF", "k7m4xffffffffff2", "w2f9m", "0f2c-an-earlier-context", "Two banks", "ledger import"]) assert.equal(find(known, wanted).pid, 1);
	const other = { ...session(13, ""), session: "k7m4xttttttttttt", code: "k7m4x", names: ["Ledger import"], ids: ["k7m4xttttttttttt", "k7m4x"] };
	assert.equal(find([...known, other], "Ledger import").pid, 13);
	assert.equal(find([...known, other], "k7m4").pid, 1);
	assert.equal(find([...known, other], "k7m4x").pid, 13);
	assert.throws(() => find([...known, other], "k7m"), /names several sessions: k7m4 agents-31, k7m4x$/);
	assert.throws(() => find([...known, other], "null"), /live: k7m4 agents-31, agents-46, k7m4x$/);
});

test("the report-back line runs hv tell on the store this hypervisor watches, quoted for a shell, and --ping when the orchestrator needs max", () => {
	assert.match(reportBack("/home/max/.local/share/hypervisor"), /run `HV_STORE=\/home\/max\/\.local\/share\/hypervisor \S+\/hypervisor\/hv tell "<what happened/);
	assert.match(reportBack("/tmp/it's here"), /HV_STORE='\/tmp\/it'\\''s here' /);
	assert.match(reportBack("/tmp/hv"), /When you need max, run `HV_STORE=\/tmp\/hv \S+ tell --ping "/);
});

test("hv tell leaves its words in the store's inbox, a ping with --ping, from the directory it ran in outside tmux; without a store it refuses", async () => {
	const { store, repo } = home();
	const script = path.resolve(import.meta.dirname, "../src/hv-tell.ts");
	const { TMUX_PANE: _, HV_STORE: __, ...env } = process.env;
	for (const args of [["done,", "see", "the ticket"], ["--ping", "the migration needs max"]]) {
		const ran = spawnSync(process.execPath, [script, ...args], { cwd: repo, env: { ...env, HV_STORE: store }, encoding: "utf8" });
		assert.equal(ran.status, 0, ran.stderr);
	}
	const pings: string[][] = [];
	await inbox(store).takePings((taken) => void pings.push(taken.map(unsent)));
	assert.deepEqual(pings, [[`[${repo}] hv tell: the migration needs max`]]);
	assert.deepEqual(
		(await inbox(store).read({ from: repo })).map(unsent),
		[`[${repo}] hv tell: done, see the ticket`],
	);
	const unset = spawnSync(process.execPath, [script, "hello"], { cwd: repo, env, encoding: "utf8" });
	assert.equal(unset.status, 2);
	assert.match(unset.stderr, /HV_STORE is not set/);
});

test("no test posts into the live store: hv tell, left to find its store as it would in max's shell, posts into the test file's scratch one", () => {
	const live = path.join(userInfo().homedir, ".local", "share", "hypervisor");
	// Checked before anything posts, so a file run without tests/scratch-home.ts fails here instead of reaching max's inbox.
	assert.notEqual(homedir(), userInfo().homedir, "the test file runs in a home of its own");
	assert.ok(process.env.HV_STORE && !process.env.HV_STORE.startsWith(live), "HV_STORE is not the live store");
	const { TMUX_PANE: _, ...env } = process.env;
	const ran = spawnSync(path.resolve(import.meta.dirname, "../../hv"), ["tell", "from a test"], { cwd: dir, env, encoding: "utf8" });
	assert.equal(ran.status, 0, ran.stderr);
	assert.deepEqual(inbox(process.env.HV_STORE).list().map((line) => line.split("  ")[1]), [dir]);
});
