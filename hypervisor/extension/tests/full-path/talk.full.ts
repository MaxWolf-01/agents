// A talk by voice, end to end but for the voice's own service, which is paid (`hypervisor/talk-trial` talks with that one):
// what max says arrives in the session that asked, through the real container hub and tmux, in a real Claude Code whose
// model is a stand-in for the Anthropic endpoint; `hv talk` with its page in a real browser; and the mind's reading of git.

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { EventEmitter, once } from "node:events";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { createInterface } from "node:readline";
import { after, test } from "node:test";
import { WebSocket } from "ws";
import { ask } from "../../src/talk/hub.ts";
import { changesTool } from "../../src/talk/mind.ts";
import { type Screen, startTalk, type View } from "../../src/talk/run.ts";
import { serve } from "../../src/talk/server.ts";
import type { Hears } from "../../src/talk/voice.ts";
import { say } from "../../src/talk/word.ts";
import { resultText, until } from "../helpers.ts";
import { has } from "../needs.ts";
import { standInAnthropic } from "../stand-in-anthropic.ts";
import { standInGemini } from "../stand-in-gemini.ts";
import { standInHub } from "../stand-in-hub.ts";
import { firefox } from "./firefox.ts";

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
	rmSync(scratch, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }); // pi writes until it has ended
});

test("what max says to a question arrives as a prompt in the session that asked it, in his words and marked as spoken", async (t) => {
	if (!has(t, ["claude"])) return;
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
			mind: { see() {}, radar: async () => "", brief: async () => "", answer: async () => "", place: async () => "", close() {} },
			voice: { open: async ({ say }, _, hears) => ((line = hears), bring(say), { instruct: bring, know() {}, tell() {}, close: () => hears.closed("closed") }) },
			decide: async () => ({ holds: "answer", wants: "nothing" }),
			prompt: "",
			pageOf: (href) => href,
		},
		undefined as never,
		{ state: ({ answers }) => answers.forEach((answer) => /sent$/.test(answer.fate) && settled.resolve(answer)), show() {}, unheard() {}, hangup() {}, over() {} },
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
	const prompts = () => anthropic.requests.map(({ messages }) => JSON.stringify(messages.at(-1)));
	const arrived = () => prompts().some((prompt) => /Q1: Looks good, merge it\. But the comment field should stay open\.\\n\\n\(max said this aloud/.test(prompt));
	assert.ok(await until(arrived, DEADLINE_MS), prompts().join("\n").slice(-3000));
});

/** Waits for a line of `stream` that `wanted` matches, and answers with its first group. */
async function lineOf(stream: NodeJS.ReadableStream, wanted: RegExp): Promise<string> {
	const seen: string[] = [];
	const lines = createInterface({ input: stream });
	const late = setTimeout(() => lines.close(), DEADLINE_MS);
	try {
		for await (const line of lines) {
			seen.push(line);
			const found = wanted.exec(line);
			if (found) return found[1]!;
		}
	} finally {
		clearTimeout(late);
	}
	throw new Error(`no line like ${wanted} came:\n${seen.join("\n")}`);
}

test("the-hypervisor-is-talked-to-by-voice#P4, #P6: hv talk opens the microphone with its page and closes it with the talk, says which on the page, and lets no key out", async (t) => {
	const browser = ["chromium", "chromium-browser", "google-chrome"].find((name) => {
		try {
			return execFileSync("which", [name], { stdio: "pipe" });
		} catch {}
	});
	assert.ok(browser, "no Chromium on PATH");
	const hub = await standInHub(t, { "/.health": { url: "http://127.0.0.1:1" }, "/api/hub": { units: [], life: { items: [] }, queue: {}, peers: [] } });
	await hub.start();
	const KEYS = { OPENAI_API_KEY: "sk-made-up-openai", GEMINI_API_KEY: "made-up-gemini" };
	const google = await standInGemini(t, { key: KEYS.GEMINI_API_KEY, says: "Nothing waits on you.", refuses: 1 });
	const store = path.join(scratch, "hv");
	const talk = spawn(path.join(REPO, "hypervisor/hv"), ["talk", "--voice", "gemini", "--no-open", "--port", "0", "--hub", hub.config.socket], { env: { ...env, ...KEYS, HV_STORE: store, GOOGLE_GEMINI_BASE_URL: google.url }, stdio: ["ignore", "pipe", "pipe"] });
	const out: Buffer[] = [];
	for (const stream of [talk.stdout, talk.stderr]) stream.on("data", (chunk: Buffer) => out.push(chunk));
	const chrome = spawn(browser, ["--headless", "--mute-audio", "--no-first-run", "--remote-debugging-port=0", `--user-data-dir=${path.join(scratch, "chrome")}`, `--mx-run=${process.env.MX_RUN ?? process.cwd()}`, "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", "about:blank"], { env, stdio: ["ignore", "ignore", "pipe"] });
	t.after(async () => {
		for (const one of [chrome, talk]) {
			if (one.exitCode !== null) continue;
			const ended = once(one, "exit");
			one.kill();
			await ended;
		}
	});
	const [url, devtools] = await Promise.all([lineOf(talk.stdout, /The talk is at (\S+);/), lineOf(chrome.stderr, /DevTools listening on (\S+)/)]);
	const line = new WebSocket(devtools);
	await once(line, "open");
	const asked = new Map<number, (result: any) => void>();
	line.on("message", (data) => {
		const { id, result } = JSON.parse(String(data));
		asked.get(id)?.(result);
	});
	const call = (method: string, params: object, sessionId?: string) => new Promise<any>((resolve) => line.send(JSON.stringify({ id: asked.set(asked.size + 1, resolve).size, method, params, sessionId })));
	const { targetId } = await call("Target.createTarget", { url: "about:blank" });
	const { sessionId } = await call("Target.attachToTarget", { targetId, flatten: true });
	const on = (expression: string) => call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sessionId).then(({ result }) => result.value);
	const shows = (id: string, text: RegExp) => on(`new Promise((done) => { const look = () => ${text}.test(document.getElementById("${id}")?.textContent) && done(true); new MutationObserver(look).observe(document, { subtree: true, childList: true, characterData: true }); setTimeout(() => done(document.body.innerText), 20000); look(); })`);
	await call("Page.addScriptToEvaluateOnNewDocument", { source: "const get = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices); navigator.mediaDevices.getUserMedia = async (what) => (window.microphone = await get(what));" }, sessionId);
	await call("Page.enable", {}, sessionId);
	await call("Page.navigate", { url }, sessionId);
	assert.equal(await shows("why", /silent until you do/), true);
	for (const type of ["mousePressed", "mouseReleased"]) await call("Input.dispatchMouseEvent", { type, x: 200, y: 200, button: "left", clickCount: 1 }, sessionId);
	assert.equal(await shows("state", /voice/), true);
	assert.equal(await shows("trouble", /The voice did not start: .*exceeded your current quota/), true);
	assert.equal(await shows("lines", /Nothing waits on you/), true);
	await say(store, { item: "life/landlord", text: "It is due on Thursday." });
	const track = `microphone.getAudioTracks()[0].readyState + ", " + document.title`;
	assert.equal(await on(track), "live, ● Talk");
	await on(`document.getElementById("end").click()`);
	assert.equal(await shows("state", /is closed/), true);
	assert.equal(await on(track), "ended, Talk");
	line.close();
	const ended = once(talk, "exit");
	talk.kill("SIGINT");
	await ended;
	const talks = readdirSync(path.join(store, "talks")).map((name) => readFileSync(path.join(store, "talks", name), "utf8"));
	assert.ok(talks.join("").includes('"trouble"'), "the talk was logged");
	assert.ok(talks.join("").includes("It is due on Thursday."), "and heard the hypervisor's window");
	for (const key of Object.values(KEYS)) assert.ok(![...talks, Buffer.concat(out).toString()].join("\n").includes(key), `${key} is in the talk's log or its output`);
});

test("hv talk speaks with Gemini once his secrets hold the key his Cloud credit pays for, with GPT-Live until then, and with the voice he names", () => {
	const [bin, secrets] = [path.join(scratch, "bin"), path.join(home, ".dotfiles/secrets/creds/env")];
	for (const dir of [bin, secrets]) mkdirSync(dir, { recursive: true });
	// Each prints what it is asked for, and what it runs prints the rest.
	writeFileSync(path.join(bin, "with-secrets"), '#!/bin/sh\necho "secret $1"\nshift\nexec "$@"\n', { mode: 0o755 });
	writeFileSync(path.join(bin, "node"), '#!/bin/sh\nshift\necho "talk $*"\n', { mode: 0o755 });
	const bare = Object.fromEntries(Object.entries(env).filter(([name]) => !/_API_KEY$/.test(name)));
	const hv = (args: string[], more = {}) => execFileSync(path.join(REPO, "hypervisor/hv"), ["talk", ...args], { env: { ...bare, ...more, HV_STORE: path.join(scratch, "voices"), PATH: `${bin}:${process.env.PATH}` }, encoding: "utf8" }).trim().split("\n");
	assert.deepEqual(hv(["--no-open"]), ["secret openai-jarvis-voice", "talk --no-open"]);
	writeFileSync(path.join(secrets, "gemini-cloud-credit.env"), "");
	for (const set of [{}, { GEMINI_API_KEY: "the-free-tiers" }]) assert.deepEqual(hv(["--no-open"], set), ["secret openai-jarvis-voice", "secret gemini-cloud-credit", "talk --no-open --voice gemini"]);
	assert.deepEqual(hv(["--voice", "gpt-live"]), ["secret openai-jarvis-voice", "talk --voice gpt-live"]);
});

const onPath = (program: string) => process.env.PATH!.split(path.delimiter).some((dir) => existsSync(path.join(dir, program)));

test("the first talk on a new Firefox is heard: none begins while the page is kept silent, and one begins with a click, or once he allows the sound; where he says that he hears nothing, the page goes back to that button and says why", { skip: onPath("firefox") ? false : "no firefox on PATH" }, async (t) => {
	const begun = new EventEmitter();
	const [talks, overs]: [number[], number[]] = [[], []];
	const tone = Buffer.from(Int16Array.from({ length: 60 * 24_000 }, (_, i) => 8000 * Math.sin((i / 24_000) * 2 * Math.PI * 300)).buffer);
	let screen: Screen | undefined;
	const served = await serve({
		port: 0,
		begin(sound, on) {
			screen = on;
			const n = talks.push(talks.length);
			const over = Promise.withResolvers<View>();
			sound.stream({ hears: 24_000, speaks: 24_000 }, () => {}).play(tone);
			begun.emit("talk");
			return { stirred() {}, stop: () => (overs.push(n), over.resolve({ usd: 0 } as View)), over: over.promise };
		},
	});
	t.after(() => served.close());
	const fox = await firefox(path.join(scratch, "firefox"), env);
	t.after(() => fox.close());
	/** What he sees of the page once `selector` is there, and how large its words are. */
	const shows = (selector: string) => fox.page<{ seen: string; size: number }>(`await new Promise((done) => { const look = () => document.querySelector(given[0]) && done(); new MutationObserver(look).observe(document, { subtree: true, attributes: true }); look(); }); return { seen: document.body.innerText.trim(), size: parseFloat(getComputedStyle(document.querySelector(".unheard strong")).fontSize) }`, selector);
	/** How loud the voice is as the page plays it, once it plays. */
	const heard = () => fox.page<number>(`const voice = document.getElementById("voice"); if (voice.paused) await new Promise((done) => voice.addEventListener("playing", done, { once: true })); const ears = new AudioContext(); const meter = new AnalyserNode(ears); ears.createMediaStreamSource(voice.srcObject).connect(meter); await ears.resume(); const wave = new Float32Array(meter.fftSize); while (!wave.some((x) => Math.abs(x) > 0.05)) { await new Promise(requestAnimationFrame); meter.getFloatTimeDomainData(wave); } return Math.max(...wave)`);
	const SOUND = `(given[0] ? Services.perms.addFromPrincipal(gBrowser.contentPrincipal, "autoplay-media", Services.perms.ALLOW_ACTION) : Services.perms.removeFromPrincipal(gBrowser.contentPrincipal, "autoplay-media"))`;
	const silent = "Click to start the talk\nThe browser keeps this page silent until you do.";

	await fox.go(served.url);
	assert.equal(await fox.page(`return navigator.getAutoplayPolicy("mediaelement")`), "allowed-muted", "this Firefox blocks sound, as one does by default");
	const { seen, size } = await shows("[data-silent]");
	assert.deepEqual([seen, talks.length], [silent, 0], "the button is all there is, and no talk has begun");
	assert.ok(size >= 40, `its words are ${size}px`);

	const first = once(begun, "talk", { signal: AbortSignal.timeout(DEADLINE_MS) });
	await fox.browser(SOUND, true);
	await first;
	assert.ok((await heard()) > 0.05, "allowed beside the address, the sound plays with no reload");

	await fox.browser(SOUND, false);
	await fox.page(`document.getElementById("voice").pause()`);
	assert.equal((await shows("[data-silent]")).seen, silent);
	assert.ok(await until(() => overs.length === 1, DEADLINE_MS), "a talk he can no longer hear is over");

	const second = once(begun, "talk", { signal: AbortSignal.timeout(DEADLINE_MS) });
	await fox.click("#start");
	await second;
	assert.ok((await heard()) > 0.05, "a click lets the sound out and begins the talk");
	assert.equal(talks.length, 2);

	screen!.unheard();
	assert.match((await shows("[data-silent]")).seen, /^Click to start the talk\nYou said that you hear nothing\./);
	assert.ok(await until(() => overs.length === 2, DEADLINE_MS), "the voice he does not hear is over");
});

test("the mind reads what a branch changes against the main one, one file's diff of it, and that a merged one is on main", async () => {
	const dir = mkdtempSync(path.join(scratch, "changes-"));
	const git = (...args: string[]) => execFileSync("git", ["-C", dir, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", ...args], { stdio: "pipe" });
	const commit = (file: string, text: string, subject: string) => (writeFileSync(path.join(dir, file), text), git("add", file), git("commit", "-m", subject));
	git("init", "-b", "master");
	commit("a.txt", "one\n", "The start");
	git("switch", "-c", "ticket/notice");
	commit("a.txt", "two\n", "The notice says two");
	git("switch", "master");
	commit("b.txt", "beside\n", "Beside it");
	const changes = async (params: object) => resultText((await changesTool(dir).execute("call", { dir, ...params } as never, undefined, undefined, undefined as never)) as never);
	const all = await changes({ branch: "ticket/notice" });
	assert.match(all, /The notice says two[\s\S]*a\.txt/);
	assert.doesNotMatch(all, /Beside it|b\.txt/);
	assert.match(await changes({ branch: "ticket/notice", file: "a.txt" }), /-one\n\+two/);
	git("merge", "--no-ff", "-m", "merge", "ticket/notice");
	assert.match(await changes({ branch: "ticket/notice" }), /is on the main branch already/);
});
