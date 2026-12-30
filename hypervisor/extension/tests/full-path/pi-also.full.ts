// The files `install pi --also` names, in a real pi with a stand-in for the Anthropic endpoint: in its TUI, on a tmux
// server of the check's own, and in the mode a subagent of pi's runs in.

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { type Request, standInAnthropic, standInModels } from "../stand-in-anthropic.ts";

const EXTENSION = path.resolve(import.meta.dirname, "../..");
const REPO = path.resolve(EXTENSION, "../..");
const PI = path.join(EXTENSION, "node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");

const home = realpathSync(mkdtempSync(path.join(tmpdir(), "pi-also-")));
mkdirSync(path.join(home, "repos/github/MaxWolf-01"), { recursive: true });
symlinkSync(REPO, path.join(home, "repos/github/MaxWolf-01/agents"));
const files = ["one", "gone", "two"].map((name) => path.join(home, `${name}.md`));
for (const file of files) writeFileSync(file, `private: ${path.basename(file)}\n`);

let asked = (_: Request) => {};
const anthropic = await standInAnthropic((request) => (asked(request), { text: "ok" }));
const env = { ...process.env, HOME: home, PI_CODING_AGENT_DIR: path.join(home, ".pi/agent"), PI_OFFLINE: "1" };
const pi = [PI, "--no-session", "--model", "stand-in/claude-opus-5-5"];
const tmux = (...args: string[]) => execFileSync("tmux", ["-L", path.basename(home), ...args], { env, encoding: "utf8", stdio: "pipe" });

after(async () => {
	try {
		tmux("kill-server");
	} catch {}
	await anthropic.close();
	rmSync(home, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); // pi writes until it has ended
});

/** The first request pi makes once `start` has started it, whole. */
async function promptOf(start: () => void): Promise<string> {
	const request = new Promise<Request>((resolve, reject) => {
		const late = setTimeout(() => reject(new Error("pi sent the model nothing in 120 s")), 120_000);
		asked = (request) => (clearTimeout(late), resolve(request));
	});
	start();
	return JSON.stringify(await request);
}

test("a session in pi's TUI loads every file --also named that is still there, after max's own instructions, and a subagent's loads none", async () => {
	for (const file of files) execFileSync(path.join(REPO, "mx/adapters/install"), ["pi", "--also", file], { env, stdio: "pipe" });
	rmSync(path.join(home, "gone.md"));
	standInModels(env.PI_CODING_AGENT_DIR, anthropic.url);

	const tui = await promptOf(() => tmux("new-session", "-d", "-c", home, "-e", `HOME=${home}`, "-e", `PI_CODING_AGENT_DIR=${env.PI_CODING_AGENT_DIR}`, "-e", "PI_OFFLINE=1", process.execPath, ...pi, "hello"));
	const [core, one, two] = ["<workflow>", "private: one.md", "private: two.md"].map((text) => tui.indexOf(text));
	assert.ok(core >= 0 && core < one && one < two, `where each stands in the prompt: ${[core, one, two]}`);

	let ended: Promise<unknown> | undefined;
	const subagent = await promptOf(() => {
		ended = once(spawn(process.execPath, [...pi, "--mode", "json", "-p", "hello"], { env, cwd: home, stdio: "ignore" }), "exit");
	});
	await ended;
	assert.match(subagent, /<workflow>/);
	assert.doesNotMatch(subagent, /private: /);
});
