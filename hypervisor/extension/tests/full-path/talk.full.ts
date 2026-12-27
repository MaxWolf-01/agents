// the-hypervisor-is-talked-to-by-voice's way back: what max says in a talk arrives in the session that asked, through the
// real container hub and tmux, in a real Claude Code whose model is a stand-in for the Anthropic endpoint. The voice is a
// stand-in too; `hypervisor/talk-trial --hub` holds the same talk with a real one, which is paid.

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { after, test } from "node:test";
import { ask } from "../../src/talk/hub.ts";
import { startTalk, type View } from "../../src/talk/run.ts";
import type { Hears } from "../../src/talk/voice.ts";
import { until } from "../helpers.ts";
import { standInAnthropic } from "../stand-in-anthropic.ts";

const REPO = path.resolve(import.meta.dirname, "../../../..");
const SESSION = "efefefef-0000-4000-8000-0000000000aa";
const DEADLINE_MS = 60_000;
/** Claude Code takes a key it has seen approved, by its last 20 characters, without asking. */
const KEY = "sk-ant-api03-stand-in-0000000000000000000000";

// Not under a long $TMPDIR: a socket's path has 107 bytes.
const scratch = realpathSync(mkdtempSync("/tmp/hv-talk-"));
const home = path.join(scratch, "home");
const code = path.join(home, "repos/alpha");
const asks = path.join(home, ".claude/session-pages", SESSION);
for (const dir of [path.join(code, "agent/tickets"), path.join(asks, "turns")]) mkdirSync(dir, { recursive: true });
writeFileSync(path.join(home, ".claude.json"), JSON.stringify({ hasCompletedOnboarding: true, theme: "dark", customApiKeyResponses: { approved: [KEY.slice(-20)], rejected: [] }, projects: { [code]: { hasTrustDialogAccepted: true, hasCompletedProjectOnboarding: true } } }));
writeFileSync(path.join(asks, "agent-repo"), `${code}/agent\n`);
writeFileSync(path.join(asks, "index.html"), "<!doctype html><p>a page</p>");
writeFileSync(path.join(asks, "turns/01.md"), "---\ndate: 2026-12-27\n---\n\n# The new diffview\n\n## Questions\n\n- [Q1] **Does the new diffview merge as it is?**\n  - (a) Merge it\n  - (b) Change something first\n  - Recap: All 212 tests pass.\n");

const uv = (of: string) => execFileSync("uv", [of, "dir"], { encoding: "utf8" }).trim();
const anthropic = await standInAnthropic(() => ({ text: "Taken in." }));
const outside = Object.fromEntries(Object.entries(process.env).filter(([name]) => !/^(CLAUDE|ANTHROPIC|MX_|DISPATCH_|TMUX|GIT_|XDG_|JOB_|OPENAI)/.test(name)));
const env = { ...outside, HOME: home, ANTHROPIC_BASE_URL: anthropic.url, ANTHROPIC_API_KEY: KEY, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1", DISABLE_AUTOUPDATER: "1", UV_CACHE_DIR: uv("cache"), UV_PYTHON_INSTALL_DIR: uv("python") };
const [socket, server] = [path.join(scratch, "hub.sock"), path.join(scratch, "tmux.sock")];
const tmux = (...args: string[]) => execFileSync("tmux", ["-S", server, "-f", "/dev/null", ...args], { env, encoding: "utf8", stdio: "pipe" });
let hub: ReturnType<typeof spawn> | undefined;

after(async () => {
	try {
		tmux("kill-server");
	} catch {}
	if (hub?.pid !== undefined && hub.exitCode === null) {
		const ended = once(hub, "exit");
		process.kill(-hub.pid);
		await ended;
	}
	await anthropic.close();
	rmSync(scratch, { recursive: true, force: true });
});

test("what max says to a question arrives as a prompt in the session that asked it, in his words and marked as spoken", async () => {
	execFileSync("git", ["init", "-q", code], { env });
	tmux("new-session", "-d", "-s", "made", "-x", "120", "-y", "40", "-c", code, "claude", "--session-id", SESSION, "hello");
	hub = spawn(path.join(REPO, "mx/bin/container-hub"), ["--socket", socket, "--state", path.join(scratch, "state"), "--tmux-socket", server, "--host", "made", "--url", "http://127.0.0.1:1"], { env, stdio: "ignore", detached: true });
	assert.ok(await until(() => ask({ socket }, "GET", "/.health").then(() => true, () => false), DEADLINE_MS), "the hub took no connection");

	let line: Hears | undefined;
	const brought = Promise.withResolvers<void>();
	const settled = Promise.withResolvers<View["answers"][0]>();
	const bring = (text: string) => void (text.includes("Does the new diffview merge as it is?") && brought.resolve());
	const talk = startTalk(
		{
			hub: { socket },
			store: path.join(scratch, "store"),
			tell: async () => {},
			mind: { brief: async () => "", answer: async () => "", close() {} },
			voice: { open: async ({ say }, _, hears) => ((line = hears), bring(say), { instruct: bring, know() {}, tell() {}, close: () => hears.closed("closed") }) },
			decide: async () => ({ answers: true, wants: "nothing" }),
			prompt: "",
			pageOf: (href) => href,
		},
		undefined as never,
		{ state: ({ answers }) => answers.forEach((answer) => /sent$/.test(answer.fate) && settled.resolve(answer)), show() {}, hangup() {}, over() {} },
	);
	const late = setTimeout(() => {
		const why = new Error(`the hub handed the talk no question, or no answer's fate, in ${DEADLINE_MS / 1000} s; the session shows\n${tmux("capture-pane", "-p", "-t", "made")}`);
		brought.reject(why);
		settled.reject(why);
	}, DEADLINE_MS);
	try {
		await brought.promise;
		line!.said("Should the new diffview merge as it is?");
		line!.heard("Looks good, merge it. But the comment field should stay open.");
		assert.equal((await settled.promise).fate, "sent");
	} finally {
		clearTimeout(late);
		talk.stop();
		await talk.over;
	}
	const prompts = anthropic.requests.flatMap(({ messages }) => JSON.stringify(messages.at(-1)));
	assert.ok(prompts.some((prompt) => /Q1: Looks good, merge it\. But the comment field should stay open\.\\n\\n\(max said this aloud/.test(prompt)), prompts.join("\n").slice(-3000));
});
