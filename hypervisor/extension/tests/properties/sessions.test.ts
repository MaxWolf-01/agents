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
// What mx's `sessions` answers: two live sessions, one named as a model would and one as a hostile string, each in a
// pane of its own, and command lines as mx/adapters writes them (its own checks hold those).
const live = [["orch", 4242, "%5"], ["#(touch pwned)", 4243, "%6"]].map(([name, pid, pane]) => ({ harness: "claude", id: `id-${pid}`, name, state: "idle", cwd: home, pid, pane, background: false }));
const answers: Record<string, (prompt: string) => unknown> = {
	list: () => live,
	open: (prompt) => ({ argv: ["claude", "--permission-mode", "auto", "--", prompt], warning: "" }),
	"one-shot": () => ({ argv: ["/mx/model-runs", "run", "--site", "one-shot", "--model", "opus", "--inherit", "user", "--permissions", "auto"], held: "classifier", env: {}, warning: "" }),
};
const effects = watchEffects(store, ({ program, args }, input) => (path.basename(program) === "sessions" && answers[args[0]] ? JSON.stringify(answers[args[0]](input)) : ""));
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
const JOBS = fc.oneof(HOSTILE, fc.constantFrom("api-build", "docs.build_2"));

test("lifelong-hypervisor#P4: the session tools and wait run no shell, start nothing but tmux, job, mx's sessions, and the command line it answers unaltered, and write only the store", async () => {
	const context = standIn({ cwd: home, hasUI: false });
	let opened = 0;
	let captured = 0;
	let waited = 0;
	let told = 0;
	let delegated = 0;
	for (const tool of [...sessionTools({ home, store }, work), waitTool(work)]) {
		await fc.assert(
			fc.asyncProperty(paramsFor(tool.parameters, HOSTILE, { dir: DIRS, session: SESSIONS, job: JOBS }), async (params) => {
				const seen = await effects.during(async () => {
					await execute(tool, params, context, 1000);
					await work.stop();
				});
				assert.deepEqual(toolProblems(seen, store, strings(params)), [], `${tool.name} ${JSON.stringify(params)}`);
				if (tool.name === "start_session" && seen.launches.some((l) => l.args[0] === "new-session" || l.args[0] === "new-window")) {
					opened++;
					assert.ok(seen.launches.some((l) => l.program === "tmux" && l.args.includes("claude")), "a window spawn opens runs claude");
				}
				if (seen.launches.some((l) => l.args[0] === "capture-pane")) captured++;
				if (seen.launches.some((l) => l.args[0] === "tell")) told++;
				if (seen.launches.some((l) => path.basename(l.program) === "model-runs")) delegated++;
				if (seen.launches.some((l) => l.program === "job" && l.args[0] === "wait")) waited++;
			}),
			{ numRuns: 200 },
		);
	}
	assert.ok(opened >= 20, `spawn opened a window in ${opened} runs of 200, too few to judge what it starts`);
	assert.ok(captured >= 20, `look read a pane in ${captured} runs of 200, too few to judge what it runs`);
	assert.ok(waited >= 20, `wait ran job wait in ${waited} runs of 200, too few to judge what it runs`);
	assert.ok(told >= 20, `tell sent a message in ${told} runs of 200, too few to judge how it sends one`);
	assert.ok(delegated >= 20, `delegate ran a session in ${delegated} runs of 200, too few to judge what it runs`);
	assert.deepEqual(effects.stray, { launches: [], writes: [] });
});
