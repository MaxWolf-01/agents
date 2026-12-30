// The hypervisor in a real pi and a real tmux, on a copy of its code that changes under it. It needs tmux, so it runs from
// `make test-full-path`, not the fast suite.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { appendFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { until } from "../helpers.ts";
import { standInAnthropic } from "../stand-in-anthropic.ts";

const REPO = path.resolve(import.meta.dirname, "../../../..");
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-newcode-")));
const [bin, home, store, repo] = ["bin", "home", "store", "repo"].map((d) => path.join(dir, d)) as [string, string, string, string];
for (const d of [bin, home, path.join(store, "optchat-pi"), path.join(repo, "hypervisor/extension")]) mkdirSync(d, { recursive: true });
for (const part of ["mx", "bin", "base-harness", "hypervisor/hv", "hypervisor/live", "hypervisor/extension/src", "hypervisor/extension/package.json"]) cpSync(path.join(REPO, part), path.join(repo, part), { recursive: true, verbatimSymlinks: true });
symlinkSync(path.join(REPO, "hypervisor/extension/node_modules"), path.join(repo, "hypervisor/extension/node_modules"));
const realTmux = execFileSync("sh", ["-c", "command -v tmux"], { encoding: "utf8" }).trim();
writeFileSync(path.join(bin, "tmux"), `#!/bin/sh\nexec "${realTmux}" -L "${path.basename(dir)}" -f /dev/null "$@"\n`, { mode: 0o755 });

const asked = Promise.withResolvers<void>();
const answer = Promise.withResolvers<void>();
const anthropic = await standInAnthropic(async () => {
	asked.resolve();
	await answer.promise;
	return { text: "answered whole" };
});
writeFileSync(path.join(store, "optchat-pi/models.json"), JSON.stringify({ providers: { anthropic: { baseUrl: anthropic.url } } }));
writeFileSync(path.join(store, "optchat-pi/auth.json"), JSON.stringify({ anthropic: { type: "oauth", access: "stand-in", refresh: "", expires: Date.parse("2099-01-01") } }));

const env: NodeJS.ProcessEnv = { ...process.env, PATH: `${bin}:${process.env.PATH}`, HOME: home, HV_HOME: home, HV_STORE: store, PI_OFFLINE: "1" };
delete env.TMUX;
const run = (command: string, ...args: string[]) => execFileSync(command, args, { env, encoding: "utf8", timeout: 60_000 }).trimEnd();
const pane = () => run("tmux", "list-panes", "-t", "=hypervisor:=hv", "-F", "#{pane_id} #{pane_pid}");
const screen = () => run("tmux", "capture-pane", "-p", "-J", "-t", pane().split(" ")[0]!);
const live = path.join(repo, "hypervisor/extension/src/live.ts");
/** Adds to live.ts a line that writes the process's pid to the file `mark` once a start runs it, and to `mark`.tried as a try of it ends. */
const change = (mark: string) =>
	appendFileSync(live, `\nconst mark = (await import("node:fs")).writeFileSync;\nif (process.argv.includes("--help")) process.on("exit", () => mark(${JSON.stringify(path.join(dir, `${mark}.tried`))}, ""));\nelse mark(${JSON.stringify(path.join(dir, mark))}, String(process.pid));\n`);
const log = () => execFileSync("sh", ["-c", `cat "${store}"/optchat/profiles/hv/main/* 2>/dev/null || true`], { encoding: "utf8" });

after(async () => {
	try {
		run("tmux", "kill-server");
	} catch {}
	await anthropic.close();
	rmSync(dir, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); // pi writes until it has ended
});

test("code changed in the middle of a turn runs once the turn has its answer, in the same window and process, with its memory open; code that does not load leaves it running, and a draft holds new code back until it is gone", { timeout: 180_000 }, async () => {
	run(path.join(repo, "hypervisor/hv"), "tell", "--ping", "hello");
	await asked.promise;
	const before = pane();
	change("second");
	assert.ok(await until(() => existsSync(path.join(dir, "second.tried")), 60_000), screen());
	answer.resolve();
	assert.ok(await until(() => existsSync(path.join(dir, "second")), 60_000), screen());
	assert.equal(pane(), before);
	assert.equal(readFileSync(path.join(dir, "second"), "utf8"), before.split(" ")[1]);
	assert.ok(await until(() => /memory: \d+ messages/.test(screen()), 60_000), screen());
	assert.doesNotMatch(screen(), /memory did not open/);
	assert.match(log(), /answered whole/);
	assert.doesNotMatch(log(), /You stopped before you had answered/);

	const whole = readFileSync(live, "utf8");
	appendFileSync(live, "\nthis is no TypeScript(\n");
	assert.ok(await until(() => existsSync(path.join(store, "code.jsonl")), 60_000), screen());
	assert.equal(pane(), before);
	const keys = (...given: string[]) => run("tmux", "send-keys", "-t", before.split(" ")[0]!, ...given);
	keys("wait");
	assert.ok(await until(() => /^wait/m.test(screen()), 60_000), screen());
	writeFileSync(live, whole.replace("second.tried", "third.tried").replace(JSON.stringify(path.join(dir, "second")), JSON.stringify(path.join(dir, "third"))));
	assert.ok(await until(() => existsSync(path.join(dir, "third.tried")), 60_000), screen());
	assert.equal(existsSync(path.join(dir, "third")), false, "what max is typing holds it back");
	keys("BSpace", "BSpace", "BSpace", "BSpace");
	assert.ok(await until(() => existsSync(path.join(dir, "third")), 60_000), screen());
	assert.equal(pane(), before);
});
