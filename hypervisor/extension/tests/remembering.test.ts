// The hypervisor's memory end to end: a real pi over RPC with the live extension, against the stand-in for the Anthropic
// endpoint, on a memory of its own.

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { appendFileSync, chmodSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test, type TestContext } from "node:test";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { inbox } from "../src/inbox.ts";
import { remembering } from "../src/remembering.ts";
import { bounded, exchange, said } from "../src/transcript.ts";
import { until, waitingPings } from "./helpers.ts";
import { load } from "./properties/stand-in.ts";
import { isSummary, type Reply, type Request, standInAnthropic, standInModels, textOf } from "./stand-in-anthropic.ts";

const PI = path.resolve(import.meta.dirname, "../node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");
const LIVE = path.resolve(import.meta.dirname, "../src/live.ts");
const GOLDEN = path.resolve(import.meta.dirname, "golden/turn.txt");
/** A 1x1 PNG. */
const PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";

interface Entry {
	i: number;
	kind: string;
	text: string;
	date: string;
	receipt?: string;
}
type Event = { type: string; method?: string; message?: string; notifyType?: string };

/** A hypervisor of the test's own, whose turns `answer` answers and whose summaries `line` does. */
async function hypervisor(t: TestContext, answer: (request: Request, n: number) => Reply, line: () => Reply = () => ({ text: "a line of memory" })) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-memory-")));
	const [home, store, agent] = ["home", "store", "agent"].map((name) => path.join(dir, name));
	const memory = path.join(store, "optchat", "profiles", "hv");
	for (const d of [home, agent, memory]) mkdirSync(d, { recursive: true });
	const turns: Request[] = [];
	const summaries: Request[] = [];
	const anthropic = await standInAnthropic((request) => {
		if (isSummary(request)) return summaries.push(request), line();
		return answer(request, turns.push(request));
	});
	standInModels(agent, anthropic.url);
	const kills: (() => void)[] = [];
	t.after(async () => {
		for (const kill of kills) kill();
		await anthropic.close();
		rmSync(dir, { recursive: true, force: true });
	});
	/** Starts pi on it, as `hv` does. */
	const start = () => {
		const env = { ...process.env, HOME: home, HV_HOME: home, HV_STORE: store, HV_PROFILE: "hv", PI_CODING_AGENT_DIR: agent, PI_OFFLINE: "1", PI_CACHE_RETENTION: "long" };
		const child = spawn(process.execPath, [PI, "--mode", "rpc", "--no-extensions", "--no-builtin-tools", "--no-skills", "--no-context-files", "--no-prompt-templates", "--no-session", "-e", LIVE, "--model", "stand-in/claude-opus-5-5"], { env, stdio: ["pipe", "pipe", "inherit"] });
		kills.push(() => child.kill("SIGKILL"));
		const events: Event[] = [];
		let rest = "";
		child.stdout.setEncoding("utf8").on("data", (chunk: string) => {
			const lines = (rest + chunk).split("\n");
			rest = lines.pop()!;
			events.push(...lines.map((text) => JSON.parse(text) as Event));
		});
		const closed = new Promise<void>((resolve) => child.on("close", () => resolve()));
		const send = (command: object) => child.stdin.write(`${JSON.stringify(command)}\n`);
		return {
			events,
			type: (message: string, extra: object = {}) => send({ type: "prompt", message, ...extra }),
			settled: async (count: number) => assert.ok(await until(() => events.filter(({ type }) => type === "agent_settled").length >= count, 20_000), `${count} turns never settled: ${JSON.stringify(events.filter(({ method }) => method === "notify"))}`),
			end: () => (child.stdin.end(), closed),
			kill: (signal: NodeJS.Signals) => (child.kill(signal), closed),
		};
	};
	const lines = <T>(sub: string) => readdirSync(path.join(memory, sub)).sort().flatMap((name) => readFileSync(path.join(memory, sub, name), "utf8").trim().split("\n").map((text) => JSON.parse(text) as T));
	return { store, memory, turns, summaries, start, log: () => lines<Entry>("main"), usage: () => readFileSync(path.join(memory, "usage.jsonl"), "utf8").trim().split("\n").map((text) => JSON.parse(text)) };
}

/** What a request says, without the view. */
const words = (request: Request) => request.messages.map((m) => textOf(m)).join("\n").replace(/<chat>[^]*?<\/chat>/, "");

/** A request as someone can read it, its blocks one under another, each with where the cache is marked; the clock and the instructions are left out. */
function readable({ system, tools, messages }: Request): string {
	const block = ({ text, type, cache_control, ...rest }: { type?: string; text?: string; cache_control?: unknown }) => `${text ?? `(${type} ${JSON.stringify(rest)})`}${cache_control ? `\n--- cached up to here: ${JSON.stringify(cache_control)}` : ""}`;
	const parts = [
		["system", system!.map(block).join("\n---\n").replace(/<instructions>[^]*<\/instructions>/, "<instructions>\n(live/instructions.md)\n</instructions>")],
		["tools", tools!.map(({ name }) => name).join(", ")],
		...messages.map(({ role, content }) => [role, typeof content === "string" ? content : content.map(block).join("\n---\n")]),
	];
	return `${parts.map(([head, body]) => `=== ${head}\n${body}`).join("\n\n")}\n`.replace(/\w{3}, \d+ \w{3} \d{4}, \d\d:\d\d \w+/g, "<time>");
}

test("a turn sends the view, the exchange before it, the new message and what waits in the inbox, as the golden reads", async (t) => {
	const hv = await hypervisor(t, (_, n) => (n === 3 ? { tool: "zoom", input: { id: 0 } } : { text: `made-up answer ${n}` }));
	const pi = hv.start();
	for (const [n, typed] of ["what runs?", "anything new?"].entries()) {
		pi.type(typed);
		await pi.settled(n + 1);
	}
	await inbox(hv.store).post({ at: new Date().toISOString(), from: "agents:board-fix", text: "done, see the ticket" });
	pi.type("open the first thing I said");
	await pi.settled(3);
	await pi.end();
	const [, , first, second] = hv.turns;
	assert.equal(readable(first), readFileSync(GOLDEN, "utf8"));
	// Whatever a turn sent before stays word for word in its next request, or the cache is paid for again.
	assert.deepEqual([second.system, second.tools], [first.system, first.tools]);
	const unmarked = (messages: Request["messages"]) => JSON.parse(JSON.stringify(messages, (key, value) => (key === "cache_control" ? undefined : value))) as Request["messages"];
	const sent = unmarked(first.messages).slice(0, -1);
	assert.deepEqual(unmarked(second.messages).slice(0, sent.length), sent);
	assert.match(words(second), /what runs\?/, "zoom opens the first message");
});

test("what is said is logged in order with its kind and committed, and every call's cost is logged", async (t) => {
	const long = "The drain is still going. ".repeat(40);
	const hv = await hypervisor(t, (_, n) => (n === 1 ? { tool: "inbox", input: { from: "agents:board-fix" } } : n === 2 ? { tool: "ls", input: { path: "~/nowhere" } } : { text: long }));
	await inbox(hv.store).post({ at: new Date().toISOString(), from: "agents:board-fix", text: "done, see the ticket" });
	const pi = hv.start();
	pi.type("what runs?", { images: [{ type: "image", data: PIXEL, mimeType: "image/png" }] });
	await pi.settled(1);
	assert.ok(await until(() => hv.usage().some(({ role }) => role === "compactor")));
	await pi.end();
	assert.deepEqual(hv.log().map(({ kind }) => kind), ["user", "tool", "work", "tool", "echo", "talk"]);
	const [typed, call, read, , , talk] = hv.log();
	assert.match(typed.text, /what runs\?[^]*\n\[image [0-9a-f]{16}\]$/);
	assert.equal(readdirSync(path.join(hv.memory, "images")).length, 1);
	assert.equal(call.text, 'inbox {"from":"agents:board-fix"}');
	assert.match(read.text, /^\[agents:board-fix\] \(sent [^)]*\) done, see the ticket/);
	assert.equal(talk.text, long);
	assert.deepEqual(hv.usage().filter(({ role }) => role === "main").map(({ usage }) => Math.round(usage.cost.total * 1e6)), [4000, 4000, 4000]);
	const git = (...args: string[]) => execFileSync("git", ["-C", hv.memory, ...args], { encoding: "utf8" });
	assert.deepEqual(git("show", `HEAD:main/${readdirSync(path.join(hv.memory, "main"))[0]}`), readFileSync(path.join(hv.memory, "main", readdirSync(path.join(hv.memory, "main"))[0]), "utf8"));
	// A line of memory reads what the turns cached, and pays for no mark on a task nobody sends again.
	const [summary] = hv.summaries, [turn] = hv.turns;
	assert.deepEqual([summary.system, summary.tools], [turn.system, turn.tools]);
	assert.equal(JSON.stringify(summary.messages).includes("cache_control"), false);
});

test("P2: a message max typed is saved before the model answers it, and one a crash or a shutdown cut off is answered after the next start, logged once", async (t) => {
	const hv = await hypervisor(t, (_, n) => ({ text: `made-up answer ${n}`, delay: n < 3 ? 60_000 : 0 }));
	const first = hv.start();
	first.type("what runs?");
	assert.ok(await until(() => hv.turns.length === 1, 20_000));
	assert.match(hv.log()[0].text, /what runs\?/, "on disk while the model is still answering");
	// This one waits in pi's queue behind the turn, where memory does not log it yet.
	first.type("and what waits?", { streamingBehavior: "steer" });
	assert.ok(await until(() => readFileSync(path.join(hv.memory, "pending-inputs.json"), "utf8").includes("and what waits?")));
	await first.kill("SIGKILL");

	const second = hv.start();
	assert.ok(await until(() => hv.turns.length === 2, 20_000), "the next start answers without being asked");
	assert.match(words(hv.turns[1]), /You stopped before you had answered[^]*what runs\?[^]*and what waits\?/);
	await second.kill("SIGTERM");

	const third = hv.start();
	await third.settled(1);
	assert.match(words(hv.turns[2]), /what runs\?[^]*and what waits\?/);
	assert.deepEqual(hv.log().filter(({ kind }) => kind === "user").map(({ text }) => /what (runs|waits)\?/.exec(text)?.[1]), ["runs", "waits"]);
	await third.end();

	const fourth = hv.start();
	fourth.type("thanks");
	await fourth.settled(1);
	await fourth.end();
	assert.equal(hv.turns.length, 4, "what was answered is not answered again");
});

test("a ping the hypervisor had not answered when it crashed is answered after the next start, and is in memory once, as work", async (t) => {
	const hv = await hypervisor(t, (_, n) => ({ text: `made-up answer ${n}`, delay: n === 1 ? 60_000 : 0 }));
	await inbox(hv.store).post({ at: new Date().toISOString(), from: "agents:board-fix", text: "the migration needs max", ping: true });
	const first = hv.start();
	assert.ok(await until(() => hv.turns.length === 1, 20_000));
	assert.ok(await until(async () => (await waitingPings(hv.store)).length === 0), "the inbox is done with it");
	assert.match(words(hv.turns[0]), /Now: [^\n]*\n\[agents:board-fix\] \(sent [^)]*\) the migration needs max/);
	await first.kill("SIGKILL");
	const second = hv.start();
	await second.settled(1);
	await second.end();
	assert.match(words(hv.turns[1]), /the migration needs max/);
	assert.equal(hv.log().filter(({ kind }) => kind === "work").length, 1);
});

test("a memory that cannot be written ends the turn, and the message is answered once it can", async (t) => {
	const hv = await hypervisor(t, (_, n) => ({ text: `made-up answer ${n}` }));
	const first = hv.start();
	first.type("what runs?");
	await first.settled(1);
	for (const day of readdirSync(path.join(hv.memory, "main"))) appendFileSync(path.join(hv.memory, "main", day), `${JSON.stringify({ ...hv.log().at(-1)!, i: 2 })}\n`);
	first.type("and now?");
	await first.settled(2);
	assert.equal(hv.turns.length, 1, "no turn runs on a memory that would miss it");
	assert.ok(first.events.some(({ notifyType, message }) => notifyType === "error" && /could not be written/.test(message ?? "")));
	first.type("hello?");
	assert.ok(await until(() => first.events.filter(({ message }) => /could not be written/.test(message ?? "")).length === 2));
	await first.end();
	const second = hv.start();
	await second.settled(1);
	await second.end();
	assert.match(words(hv.turns[1]), /and now\?/);
});

test("a report Escape cleared from pi's queue before a turn read it is sent again", async () => {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-memory-")));
	const sent: { content: string; details: { id: string } }[] = [];
	let memory!: ReturnType<typeof remembering>;
	const extension = await load((pi) => {
		memory = remembering(new Proxy(pi, { get: (target, key) => (key === "sendMessage" ? (message: (typeof sent)[number]) => sent.push(message) : target[key as keyof ExtensionAPI]) }), { dir, opening: () => "", status: () => undefined });
	}, dir);
	const fire = async (event: { type: string; message?: object }) => {
		for (const handler of extension.handlers.get(event.type) ?? []) await handler(event, extension.context);
	};
	try {
		assert.equal(memory.report("[wait] 20 minutes are up."), true);
		await fire({ type: "agent_settled" });
		assert.equal(sent.length, 2);
		await fire({ type: "message_end", message: { role: "custom", customType: "report", timestamp: Date.now(), ...sent[1] } });
		await fire({ type: "agent_settled" });
		assert.equal(sent.length, 2, "one a turn read is done with");
		chmodSync(dir, 0o500);
		assert.equal(memory.report("[wait] and 20 more."), false, "one that cannot be saved stays with its sender");
		assert.match(memory.typed("what runs?", false)!, /could not be saved/);
	} finally {
		chmodSync(dir, 0o700);
		await fire({ type: "session_shutdown" });
		rmSync(dir, { recursive: true, force: true });
	}
});

test("what pi-optchat left unanswered is answered too", async (t) => {
	const hv = await hypervisor(t, () => ({ text: "made-up answer" }));
	writeFileSync(path.join(hv.memory, "pending-reports.json"), JSON.stringify(["[a1] a report from before", { text: "[a2] a later one", id: "x" }]));
	const pi = hv.start();
	await pi.settled(1);
	await pi.end();
	assert.deepEqual(hv.log().filter(({ kind }) => kind === "work").map(({ text }) => text), ["[a1] a report from before", "[a2] a later one"]);
});

test("the next turn reads the last exchange that ended in an answer, unless it is too long to send whole", () => {
	const user = (content: string) => ({ role: "user" as const, content, timestamp: 0 });
	const reply = (text: string, stopReason = "stop") => ({ role: "assistant", content: [{ type: "thinking", thinking: "hm" }, { type: "text", text }], stopReason, timestamp: 0 }) as unknown as Parameters<typeof exchange>[0][number];
	const texts = (run: Parameters<typeof exchange>[0]) => exchange(run, () => "")?.map((m) => (typeof m.content === "string" ? m.content : m.content.map((block) => ("text" in block ? block.text : block.type)).join()));
	assert.deepEqual(texts([user("a"), reply("on it", "toolUse"), user("b"), reply("done")]), ["a", "b", "done"]);
	assert.equal(texts([user("a"), reply("", "error")]), undefined);
	assert.equal(texts([user("a"), reply(" ")]), undefined);
	assert.deepEqual(texts([user("a".repeat(16_000)), reply("done")]), []);
});

test("a tool's result over memtree's cap is cut for the model as memory logs it, and a reply that failed is logged with why", () => {
	const result = { role: "toolResult" as const, toolCallId: "1", toolName: "Read", content: [{ type: "text" as const, text: "x".repeat(40_000) }], isError: false, timestamp: 0 };
	const cut = bounded(result) as typeof result;
	assert.ok(cut.content[0].text.length < 31_000 && cut.content[0].text.endsWith("x"));
	assert.equal(bounded(cut), undefined);
	const failed = { role: "assistant", content: [{ type: "text", text: "I was" }], stopReason: "error", errorMessage: "overloaded", timestamp: 0 } as unknown as Parameters<typeof said>[0];
	assert.deepEqual(said(failed), [{ kind: "talk", text: "I was" }, { kind: "echo", text: "Agent error: overloaded" }]);
});
