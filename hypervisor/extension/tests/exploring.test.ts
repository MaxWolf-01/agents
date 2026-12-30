// Explore runs on the live hypervisor, end to end: `/explore` sent to a real pi over RPC with the live extension,
// against a stand-in for the Anthropic endpoint, runs until the first of its budgets stops it. Each call costs
// 1000 tokens at the price of an uncached Opus input token.

import assert from "node:assert/strict";
import { execFile, spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { exploring, type JournalLine, parse, stepMessage, stopBefore } from "../src/exploring.ts";
import { found } from "../src/hv-explore.ts";
import { lines } from "../src/journal.ts";
import { weekFromHeaders } from "../src/quota.ts";
import { isSummary, type Request, standInAnthropic, standInModels, textOf } from "./stand-in-anthropic.ts";

const PI = path.resolve(import.meta.dirname, "../node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");

const HV_EXPLORE = path.resolve(import.meta.dirname, "../src/hv-explore.ts");
const LIVE = path.resolve(import.meta.dirname, "../src/live.ts");

const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-exploring-")));
const agent = path.join(dir, "agent");
const bin = path.join(dir, "bin");
mkdirSync(agent);
mkdirSync(bin);
// No hypervisor TUI runs, whatever this host's tmux holds.
writeFileSync(path.join(bin, "tmux"), "#!/bin/sh\nexit 1\n", { mode: 0o755 });
// Nor is any quota read.
writeFileSync(path.join(bin, "clawd"), "#!/bin/sh\nexit 1\n", { mode: 0o755 });
/** A stand-in for the command that starts the TUI: it writes the arguments after its first, one a line, to the file its first names. */
const recorder = path.join(bin, "record");
writeFileSync(recorder, `#!/bin/sh\nout=$1; shift; printf '%s\\n' "$@" >> "$out"\n`, { mode: 0o755 });

/** One run's directories, and what the stand-in sees of it. */
interface Fixture {
	name: string;
	store: string;
	home: string;
	requests: Request[];
	/** How the model answers: a finding each request, or first a tool call. */
	tool?: string;
	headers?: Record<string, string>;
}
const fixtures = new Map<string, Fixture>();
let current: Fixture | undefined;

function fixture(name: string, options: Partial<Fixture> = {}): Fixture {
	const at = path.join(dir, name);
	const f = { name, store: path.join(at, "store"), home: path.join(at, "home"), requests: [], ...options };
	for (const d of [f.store, f.home]) mkdirSync(d, { recursive: true });
	fixtures.set(name, f);
	return f;
}

/** The user messages of a request as the model reads them, without the view before the first. */
const said = (request: Request) => request.messages.filter((m) => m.role === "user").map((m) => textOf(m, false).replace(/^<chat>[^]*<\/chat>\n+/, ""));
/** The step's own words in the last message of `request`, between the opening every turn starts with and its skill's text. */
const stepSaid = (request: Request) => said(request).at(-1)!.replace(/\s*<skill name="exploring">[^]*<\/skill>$/, "").split("\n\n").at(-1);

function answer(request: Request) {
	const f = current!;
	// In `busy` the lines of max's turn are slow to come, so that some are written while the run's step is in flight.
	if (isSummary(request)) return { text: "a line of memory", delay: f.name === "busy" ? 1500 : 0 };
	f.requests.push(request);
	const last = request.messages.at(-1)!;
	const result = Array.isArray(last.content) && last.content.find((b) => b.type === "tool_result");
	if (f.name === "failing") return { status: 400, error: "the stand-in refuses" };
	// max's turn, in flight when /explore arrives: in one he writes again, in the other it calls a tool.
	if (f.name === "called-off" && f.requests.length === 1) return { text: "noted", delay: 400 };
	if (f.name === "busy" && f.requests.length === 1) return { tool: "date", input: { id: 0 }, delay: 400 };
	return { text: `finding ${f.requests.length}: ${result ? JSON.stringify(result.content) : "max reads papers on ALife"}`, delay: f.name === "interrupted" ? 400 : 0 };
}

const env = (f: Fixture) => ({
	...process.env,
	PATH: `${bin}:${process.env.PATH}`,
	HOME: f.home,
	HV_HOME: f.home,
	HV_STORE: f.store,
	HV_PROFILE: "hv",
	PI_CODING_AGENT_DIR: agent,
	PI_OFFLINE: "1",
});
const pi = [process.execPath, PI, "--no-extensions", "--no-builtin-tools", "--no-skills", "--no-context-files", "--no-prompt-templates", "--no-session", "-e", LIVE, "--model", "stand-in/claude-opus-5-5"];

/**
 * `/explore args` sent to pi over RPC, as max types it in the TUI; resolves with the run's notifications once its end is
 * notified. With `interrupt`, max writes while the first step is in flight; with `busy`, max's message `busy` is in
 * flight when the command arrives, and with `andThen` max writes that too, into his own turn.
 */
function notified(f: Fixture, args: string[], { interrupt = false, busy, andThen }: { interrupt?: boolean; busy?: string; andThen?: string } = {}): Promise<string[]> {
	current = f;
	return new Promise((resolve, reject) => {
		const child = spawn(pi[0]!, [...pi.slice(1), "--mode", "rpc"], { env: env(f), stdio: ["pipe", "pipe", "inherit"] });
		const notes: string[] = [];
		let buffer = "";
		const timer = setTimeout(() => (child.kill(), reject(new Error(`no end of the run: ${notes.join("\n")}`))), 60_000);
		child.stdout.setEncoding("utf8");
		child.stdout.on("data", (chunk: string) => {
			buffer += chunk;
			for (let at = buffer.indexOf("\n"); at >= 0; at = buffer.indexOf("\n")) {
				const record = JSON.parse(buffer.slice(0, at));
				buffer = buffer.slice(at + 1);
				if (busy && record.type === "agent_start" && !sentCommand) {
					command();
					if (andThen) child.stdin.write(`${JSON.stringify({ type: "prompt", message: andThen, streamingBehavior: "steer" })}\n`);
				}
				if (interrupt && record.type === "agent_start" && f.requests.length === 0) child.stdin.write(`${JSON.stringify({ type: "prompt", message: "max here, what did you find?", streamingBehavior: "steer" })}\n`);
				if (record.type === "extension_ui_request" && record.method === "notify") {
					notes.push(record.message);
					if (record.message.startsWith("explore run ended")) {
						clearTimeout(timer);
						child.stdin.end();
						child.on("close", () => resolve(notes));
					}
				}
			}
		});
		let sentCommand = false;
		const command = () => {
			sentCommand = true;
			child.stdin.write(`${JSON.stringify({ type: "prompt", message: `/explore ${args.join(" ")}` })}\n`);
		};
		if (busy) child.stdin.write(`${JSON.stringify({ type: "prompt", message: busy })}\n`);
		else command();
	});
}

/** `/explore args`, run as `notified` runs it: its notifications, a line each. */
const explore = (f: Fixture, ...args: string[]) => notified(f, args).then((notes) => notes.join("\n"));

/** `hv explore args` as `hv` runs it, with `start` as the command that starts the TUI; resolves with what it printed and its exit code. */
function hvExplore(args: string[], start: string[], tmux = bin): Promise<{ out: string; code: number }> {
	return new Promise((resolve) =>
		execFile(process.execPath, [HV_EXPLORE, ...args, "--", ...start], { env: { ...process.env, PATH: `${tmux}:${process.env.PATH}`, HV_STORE: dir }, timeout: 30_000 }, (error, stdout, stderr) =>
			resolve({ out: `${stdout}${stderr}`, code: error ? Number(error.code ?? 1) : 0 }),
		),
	);
}

let anthropic: Awaited<ReturnType<typeof standInAnthropic>>;
const runs = new Map<string, string>();
let notes: string[] = [];
const now = Date.now();
before(async () => {
	anthropic = await standInAnthropic(answer, () => current?.headers ?? {});
	standInModels(agent, anthropic.url);
	runs.set("steps", await explore(fixture("steps"), "3", "papers", "on", "open-ended", "ALife"));
	runs.set("tokens", await explore(fixture("tokens"), "5", "--tokens", "1500"));
	runs.set("headers", await explore(fixture("headers", { headers: { "anthropic-ratelimit-unified-7d-utilization": "0.96", "anthropic-ratelimit-unified-7d-reset": String(Math.round(now / 1000) + 86400) } }), "5", "--until-week", "95"));
	runs.set("unread", await explore(fixture("unread"), "1", "--until-week", "95"));
	notes = await notified(fixture("interrupted"), ["5"], { interrupt: true });
	runs.set("busy", (await notified(fixture("busy"), ["1"], { busy: "max here, what is in flight?" })).join("\n"));
	runs.set("failing", await explore(fixture("failing"), "3"));
	runs.set("called-off", (await notified(fixture("called-off"), ["5"], { busy: "max here, explore later", andThen: "no, hold off" })).join("\n"));
});
after(async () => {
	await anthropic?.close();
	rmSync(dir, { recursive: true, force: true });
});

const journal = (name: string) => lines<JournalLine>(fixtures.get(name)!.store, "explore.jsonl");

test("/explore N with a direction runs N steps on the live profile, each step's message saying it is one, of how many at most, toward the direction", async () => {
	const run = runs.get("steps")!;
	const firsts = fixtures.get("steps")!.requests.map(stepSaid);
	assert.deepEqual(firsts, [1, 2, 3].map((n) => `Explore step ${n} of at most 3, toward papers on open-ended ALife, by your skill exploring.`));
	const skill = readFileSync(path.resolve(import.meta.dirname, "../../live/exploring/SKILL.md"), "utf8").replace(/^---\n[^]*?\n---\n/, "").trim();
	for (const request of fixtures.get("steps")!.requests) {
		assert.match(said(request).at(-1)!, /^(.*\n)?Now: .*\n\nExplore step/, "each step's message opens with the time now");
		assert.ok(said(request).at(-1)!.includes(skill), "each step's message carries the skill's text");
	}
	for (let n = 1; n <= 3; n++) assert.match(run, new RegExp(`^explore step ${n} of 3, 1000 tokens: finding ${n}: max reads papers`, "m"));
	assert.match(run, /^explore run ended after 3 steps, 3000 tokens: stopped by 3 steps\./m);
	const lines = await journal("steps");
	assert.deepEqual(lines.map((l) => ("step" in l ? l.step : "ended" in l ? l.ended : undefined)), [1, 2, 3, "3 steps"]);
});

test("what a run found reads back from the store, step by step, with how it ended", async () => {
	const text = await found(fixtures.get("steps")!.store);
	assert.match(text, /toward papers on open-ended ALife:\n\nstep 1, 1000 tokens:\nfinding 1: max reads papers[\s\S]*step 3[\s\S]*Ended after 3 steps, 3000 tokens: stopped by 3 steps\./);
	assert.equal(await found(fixtures.get("tokens")!.store).then((t) => t.includes("finding 1") && !t.includes("finding 3")), true);
	assert.equal(await found(path.join(dir, "nowhere")), "No explore run yet.");
});

test("a run stops at its token cap, counted from the profile's usage log, before N steps", () => {
	const run = runs.get("tokens")!;
	assert.match(run, /^explore run ended after 2 steps, 2000 tokens: stopped by the cap of 1500 tokens\./m);
	assert.equal(fixtures.get("tokens")!.requests.length, 2);
	assert.deepEqual(
		fixtures.get("tokens")!.requests.map(stepSaid),
		["Explore step 1 of at most 5, toward the default goal, by your skill exploring. 0 of 1500 tokens spent.", "Explore step 2 of at most 5, toward the default goal, by your skill exploring. 1000 of 1500 tokens spent."],
		"each step says what the run has spent against its cap",
	);
});

test("a run stops once the week's quota reaches its share, read from the reply's rate-limit headers", () => {
	const run = runs.get("headers")!;
	assert.match(run, /^explore run ended after 1 step, 1000 tokens: stopped by the week at 96% used\. The week is at 96%\./m);
	assert.equal(stepSaid(fixtures.get("headers")!.requests[0]!), "Explore step 1 of at most 5, toward the default goal, by your skill exploring. The week not read yet, the run stops at 95%.");
});

test("a step's message says where the run stands against every budget asked for, and a week past its reset as not read", () => {
	const request = { steps: 20, direction: "the news", tokens: 300000, untilWeek: 90 };
	assert.equal(stepMessage(request, 4, 41000, { used: 61.6, resets: now + 1 }, now), "Explore step 4 of at most 20, toward the news, by your skill exploring. 41000 of 300000 tokens spent; the week at 62%, the run stops at 90%.");
	assert.match(stepMessage(request, 4, 41000, { used: 99, resets: now - 1 }, now), /the week not read yet, the run stops at 90%\.$/);
});

test("a message from max ends the run after the step in flight", async () => {
	assert.match(notes.at(-1)!, /^explore run ended after 1 step, .*: stopped by a message from max\./);
	const requests = fixtures.get("interrupted")!.requests;
	assert.ok(requests.some((r) => said(r).some((text) => /^(.*\n)?Now: [^\n]*\n\nmax here, what did you find\?/.test(text))), "his message reaches the hypervisor");
	assert.ok(!requests.some((r) => said(r).some((text) => text.includes("Explore step 2"))), "no second step");
	const [step] = await journal("interrupted");
	assert.ok(step && "finding" in step);
	assert.match(step.finding, /^finding 1: max reads papers/, "the step's finding, not the reply to max that joined its turn");
});

test("a run asked for while max's turn is in flight begins once that turn ends, and journals its own step's finding", async () => {
	const requests = fixtures.get("busy")!.requests;
	assert.equal(requests.length, 3, runs.get("busy") ?? "");
	assert.match(said(requests[0]!).at(-1)!, /^(.*\n)?Now: [^\n]*\n\nmax here, what is in flight\?/);
	assert.equal(stepSaid(requests[2]!), "Explore step 1 of at most 1, toward the default goal, by your skill exploring.", "the step is a turn of its own");
	const [step] = await journal("busy");
	assert.ok(step && "finding" in step);
	assert.match(step.finding, /^finding 3: /, "the step's reply, not the reply that ended max's turn");
	assert.equal(step.tokens, 1000, "only the step's own call");
});

test("a message from max while the run waits for his turn ends it before its first step", () => {
	assert.match(runs.get("called-off")!, /^explore run ended after 0 steps, .*: stopped by a message from max\./m);
	const requests = fixtures.get("called-off")!.requests;
	assert.ok(!requests.some((r) => said(r).some((text) => /^Explore/.test(text))), "no step was sent");
});

test("a turn that a message of max's begins before pi has settled the step's is not the step's, and the run is under way until its end", async () => {
	const store = fixture("overtaken").store;
	type Handler = (event: object) => unknown;
	const handlers = new Map<string, Handler[]>();
	const fire = (type: string, event: object = {}) => handlers.get(type)?.forEach((handler) => handler({ type, ...event }));
	const says = (role: string, text: string) => ({ role, content: [{ type: "text", text }] });
	const pi = {
		on: (type: string, handler: Handler) => handlers.set(type, [...(handlers.get(type) ?? []), handler]),
		async sendUserMessage(text: string) {
			fire("agent_start");
			await new Promise(setImmediate);
			under.push(runs());
			fire("agent_end", { messages: [says("user", text), says("assistant", "the step's finding")] });
			fire("input", { source: "interactive", text: "max here" });
			fire("agent_end", { messages: [says("user", "max here"), says("assistant", "the reply to max")] });
			fire("agent_settled");
		},
		registerCommand: (_name: string, { handler }: { handler: (args: string, ctx: object) => void }) => (explores = handler),
	};
	let explores!: (args: string, ctx: object) => void;
	const under: boolean[] = [];
	const runs = exploring(pi as never, { store, usage: path.join(store, "usage.jsonl") }, () => under.push(runs()));
	await new Promise<void>((ended) => explores("3", { isIdle: () => true, ui: { notify: (note: string) => note.startsWith("explore run ended") && ended() } }));
	const [step, end] = await journal("overtaken");
	assert.deepEqual([(step as { finding: string }).finding, (end as { ended: string }).ended], ["the step's finding", "a message from max"]);
	assert.deepEqual(under, [true, false], "a run is under way until it has ended");
});

test("a step that fails stops the run, and says so", async () => {
	assert.match(runs.get("failing")!, /^explore run ended after 1 step, .*: stopped by step 1 failing./m);
	assert.equal(fixtures.get("failing")!.requests.length, 1);
});

test("hv explore refuses what /explore cannot run, before it starts the TUI", async () => {
	const started = path.join(dir, "refused.calls");
	for (const args of [[], ["0"], ["three", "steps"], ["3", "--tokens", "1.5"], ["3", "--until-week", "120"]]) {
		const run = await hvExplore(args, [recorder, started]);
		assert.equal(run.code, 2, `${args}: ${run.out}`);
	}
	assert.equal(existsSync(started), false);
});

test("/explore's arguments: N, then a direction of any words, with its caps anywhere among them", () => {
	assert.deepEqual(parse("40"), { steps: 40 });
	assert.deepEqual(parse("12 the news --until-week 90 in ML --tokens 300000"), { steps: 12, direction: "the news in ML", untilWeek: 90, tokens: 300000 });
});

test("a week whose reset has passed stops no run, since its quota has started over", () => {
	const run = { request: { steps: 9, untilWeek: 95 }, started: "", begun: true, taken: 1, interrupted: false };
	assert.equal(stopBefore(run, 0, { used: 99, resets: now - 1 }, now), undefined);
	assert.equal(stopBefore(run, 0, { used: 95, resets: now + 1 }, now), "the week at 95% used");
});

test("the rate-limit headers read as a share in percent and a reset in ms; an API key's reply carries none", () => {
	assert.deepEqual(weekFromHeaders({ "anthropic-ratelimit-unified-7d-utilization": "0.7370692663445869", "anthropic-ratelimit-unified-7d-reset": "1764615600" }), { used: 73.70692663445869, resets: 1764615600000 });
	assert.equal(weekFromHeaders({ "anthropic-ratelimit-input-tokens-remaining": "1000" }), undefined);
});

test("with the hypervisor's TUI open, hv explore types the command into its pane and starts nothing", async () => {
	const open = path.join(dir, "bin-open");
	const calls = path.join(dir, "tmux.calls");
	const started = path.join(dir, "open.calls");
	mkdirSync(open);
	writeFileSync(path.join(open, "tmux"), `#!/bin/sh\n[ "$1" = list-panes ] && { echo "%4 exec zsh"; echo "%7 node pi-coding-agent/cli.js"; exit 0; }\nprintf '%s\\n' "$*" >> "${calls}"\n`, { mode: 0o755 });
	const run = await hvExplore(["20", "the", "news"], [recorder, started], open);
	assert.equal(run.code, 0, run.out);
	assert.deepEqual(readFileSync(calls, "utf8").trimEnd().split("\n"), ["send-keys -t %7 -l /explore 20 the news", "send-keys -t %7 Enter"]);
	assert.equal(existsSync(started), false);
});

test("with the hypervisor's TUI closed, hv explore starts it with the command as pi's first message", async () => {
	const started = path.join(dir, "closed.calls");
	const run = await hvExplore(["20", "the", "news", "--until-week", "90"], [recorder, started, "new-session", "pi"]);
	assert.equal(run.code, 0, run.out);
	assert.deepEqual(readFileSync(started, "utf8").trimEnd().split("\n"), ["new-session", "pi", "/explore 20 the news --until-week 90"]);
});

test("a share of the week asked for and never read stopped nothing, and the run's end says so", async () => {
	assert.match(runs.get("unread")!, /stopped by 1 step\. The week's quota was never read, so --until-week stopped nothing\./);
	assert.match(await found(fixtures.get("unread")!.store), /Ended after 1 step, 1000 tokens: stopped by 1 step\. The week's quota was never read\./);
});
