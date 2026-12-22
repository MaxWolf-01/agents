// lifelong-hypervisor#P4 at the session tools and wait, past the checks the registry's check rarely gets by: every directory a
// tool is given exists and a session it names is often live, so each run reaches the programs it starts, which are
// watched and never run.

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import fc from "fast-check";
import { watchEffects } from "./effects.ts";
import { HOSTILE, paramsFor } from "./params.ts";
import { strings, toolProblems } from "./rules.ts";
import { execute, standIn } from "./stand-in.ts";

const store = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-store-")));
const home = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-home-")));
/** Directories a model could name, those tmux would read a format in among them. */
const NAMED = ["repo with spaces; and $(x)", "x#(touch pwned)", "x##(y)", "a#{pane_id}"];
for (const name of NAMED) mkdirSync(path.join(home, name));
// What mx's commands answer. `pick-model`: prose in a window goes to agy, a review waits, and the rest goes to Claude Code
// on the account and the model asked for. `sessions`: two live sessions, one named as a model would and one as a hostile
// string, each in a pane of its own, and command lines as mx/adapters writes them (its own checks hold those).
const live = [["orch", 4242, "%5"], ["#(touch pwned)", 4243, "%6"]].map(([name, pid, pane]) => ({ harness: "claude", id: `id-${pid}`, name, state: "idle", cwd: home, pid, pane, background: false }));
const valueOf = (args: string[], flag: string) => (args.includes(flag) ? args[args.indexOf(flag) + 1] : undefined);
const env = (args: string[]) => (valueOf(args, "--account") ? { CLAUDE_ACCOUNT: null, CLAUDE_CODE_OAUTH_TOKEN: null, CLAUDE_CONFIG_DIR: `/home/max/.claude-${valueOf(args, "--account")}` } : {});
const sessions: Record<string, (args: string[], prompt: string) => unknown> = {
	list: () => live,
	open: (args, prompt) => {
		const [model, effort] = [valueOf(args, "--model")!, valueOf(args, "--effort")!];
		const argv = model.startsWith("gemini-") ? ["agy", "--model", model, "--effort", effort, "--prompt-interactive", prompt] : ["claude", "--permission-mode", "bypassPermissions", "--model", model, "--effort", effort, "--", prompt];
		return { argv, held: "instructions", env: env(args), warning: "" };
	},
	"one-shot": (args) => ({ argv: ["/mx/model-runs", "run", "--site", "one-shot", "--model", valueOf(args, "--model"), "--effort", valueOf(args, "--effort"), "--inherit", "user", "--permissions", "auto"], held: "classifier", env: env(args), warning: "" }),
};
const pickModel = ([kind, ...args]: string[]) => {
	const agy = kind === "prose" && args.includes("window");
	const run = agy ? { model: "gemini-4-neon", account: null } : { model: valueOf(args, "--model") ?? "claude-opus-5-6", account: valueOf(args, "--account") ?? null };
	const waits = { model: null, wait: { hours: 3, until: "2099-01-01T03:00:00Z" } };
	return { kind, rule: "Fit", says: "It fits.", effort: "medium", subscription: "claude/personal", held: "classifier", instead: null, wait: null, refused: null, readings: {}, ...(kind === "review" ? waits : run) };
};
const effects = watchEffects(store, ({ program, args }, input) => {
	if (path.basename(program) === "pick-model") return args[0] === "--plain" ? "claude/personal open: week 40% used" : JSON.stringify(pickModel(args));
	return path.basename(program) === "sessions" && sessions[args[0]] ? JSON.stringify(sessions[args[0]](args, input)) : "";
});
after(() => {
	effects.stop();
	rmSync(store, { recursive: true, force: true });
	rmSync(home, { recursive: true, force: true });
});
const { sessionTools } = await import("../../src/tools.ts");
const { background, waitTool } = await import("../../src/pace.ts");
const { inbox: inboxOf } = await import("../../src/inbox.ts");
/** Where wait and a background delegate run; each check stops it, so what they post lands within the check. */
const work = background(inboxOf(store));

const DIRS = fc.constantFrom("", "~", home, ...NAMED, ...NAMED.map((name) => `~/${name}`), ...NAMED.map((name) => path.join(home, name)));
const SESSIONS = fc.oneof(HOSTILE, fc.constantFrom("orch", "4242", "#(touch pwned)"));
const ACCOUNTS = fc.oneof(HOSTILE, { weight: 3, arbitrary: fc.constantFrom(undefined, "work") });
const MODELS = fc.oneof(HOSTILE, { weight: 3, arbitrary: fc.constantFrom(undefined, "claude-opus-5-6") });
/** How often each tool is run, so that enough of its runs get past its checks. */
const RUNS = 600;
const DRAINS = fc.oneof(HOSTILE, { weight: 3, arbitrary: fc.constantFrom(undefined, "claude/personal") });
const JOBS = fc.oneof(HOSTILE, fc.constantFrom("api-build", "docs.build_2"));

test("lifelong-hypervisor#P4: the session tools and wait run no shell, start nothing but tmux, job, mx's pick-model and sessions with fixed arguments, and the command line sessions answers unaltered, and write only the store", async () => {
	const context = standIn({ cwd: home, hasUI: false });
	const opened = { claude: 0, agy: 0 };
	let waiting = 0;
	let captured = 0;
	let waited = 0;
	let told = 0;
	let delegated = 0;
	for (const tool of [...sessionTools({ home, store }, work), waitTool(work)]) {
		await fc.assert(
			fc.asyncProperty(paramsFor(tool.parameters, HOSTILE, { dir: DIRS, session: SESSIONS, job: JOBS, account: ACCOUNTS, model: MODELS, drain: DRAINS }), async (params) => {
				const seen = await effects.during(async () => {
					await execute(tool, params, context, 1000);
					await work.stop();
				});
				assert.deepEqual(toolProblems(seen, store, strings(params)), [], `${tool.name} ${JSON.stringify(params)}`);
				if (tool.name === "start_session") {
					const window = seen.launches.find((l) => l.args[0] === "new-session" || l.args[0] === "new-window");
					const kind = seen.launches.find((l) => path.basename(l.program) === "pick-model")?.args[0];
					if (window) opened[kind === "prose" ? "agy" : "claude"]++;
					if (window) assert.ok(window.args.includes(kind === "prose" ? "agy" : "claude"), "a window spawn opens runs the session its model runs on");
					if (kind === "review") waiting++;
					assert.ok(!window || kind !== "review", "work that waits opens no window");
				}
				if (seen.launches.some((l) => l.args[0] === "capture-pane")) captured++;
				if (seen.launches.some((l) => l.args[0] === "tell")) told++;
				if (seen.launches.some((l) => path.basename(l.program) === "model-runs")) delegated++;
				if (seen.launches.some((l) => l.program === "job" && l.args[0] === "wait")) waited++;
			}),
			{ numRuns: RUNS },
		);
	}
	assert.ok(opened.claude >= 20 && opened.agy >= 3 && waiting >= 3, `spawn opened ${opened.claude} windows on claude and ${opened.agy} on agy and waited ${waiting} times in ${RUNS} runs, too few to judge what it starts`);
	assert.ok(captured >= 60, `look read a pane in ${captured} runs of ${RUNS}, too few to judge what it runs`);
	assert.ok(waited >= 60, `wait ran job wait in ${waited} runs of ${RUNS}, too few to judge what it runs`);
	assert.ok(told >= 60, `tell sent a message in ${told} runs of ${RUNS}, too few to judge how it sends one`);
	assert.ok(delegated >= 40, `delegate ran a session in ${delegated} runs of ${RUNS}, too few to judge what it runs`);
	assert.deepEqual(effects.stray, { launches: [], writes: [] });
});
