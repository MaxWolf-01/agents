// The hypervisor's memory end to end: a real pi over RPC with the live extension, against the stand-in for the Anthropic
// endpoint, on a memory of its own.

import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { appendFileSync, chmodSync, cpSync, existsSync, globSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test, type TestContext } from "node:test";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { remembering } from "../src/remembering.ts";
import { bounded, exchange, said } from "../src/transcript.ts";
import { mailboxOf, tell, until } from "./helpers.ts";
import { load } from "./properties/stand-in.ts";
import { isSummary, type Reply, type Request, standInAnthropic, standInModels, textOf } from "./stand-in-anthropic.ts";

const PI = path.resolve(import.meta.dirname, "../node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");
const LIVE = path.resolve(import.meta.dirname, "../src/live.ts");
/** A memory pi-optchat 0.16.1 wrote, of made-up chat: every kind of message, one image, and lines its summaries wrote. */
const FIXTURE = path.resolve(import.meta.dirname, "fixtures/pi-optchat-memory");
const GOLDEN = path.resolve(import.meta.dirname, "golden/turn.txt");
const PERMISSIONS = readFileSync(path.resolve(import.meta.dirname, "../../../base-harness/PERMISSIONS.md"), "utf8").trimEnd();
/** Milliseconds a reply is held back that no test waits to see: longer than any wait of `until`, which would else pass on that reply. */
const HELD = 3_600_000;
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
async function hypervisor(t: TestContext, answer: (request: Request, n: number) => Reply) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-memory-")));
	const [home, store, agent] = ["home", "store", "agent"].map((name) => path.join(dir, name));
	const memory = path.join(store, "optchat", "profiles", "hv");
	for (const d of [home, agent, memory]) mkdirSync(d, { recursive: true });
	const turns: Request[] = [];
	const summaries: Request[] = [];
	const anthropic = await standInAnthropic((request) => {
		if (isSummary(request)) return summaries.push(request), { text: "a line of memory" };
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
			send,
			type: (message: string, extra: object = {}) => send({ type: "prompt", message, ...extra }),
			settled: async (count: number) => assert.ok(await until(() => events.filter(({ type }) => type === "agent_settled").length >= count), `${count} turns never settled: ${JSON.stringify(events.filter(({ method }) => method === "notify"))}`),
			end: () => (child.stdin.end(), closed),
			kill: (signal: NodeJS.Signals) => (child.kill(signal), closed),
		};
	};
	const lines = <T>(sub: string) => readdirSync(path.join(memory, sub)).sort().flatMap((name) => readFileSync(path.join(memory, sub, name), "utf8").trim().split("\n").map((text) => JSON.parse(text) as T));
	/** The files of what waits in its mailbox, by name alone, since pi moves one away while it is read. */
	const inbox = () => globSync("*.json", { cwd: mailboxOf(store, { home }) });
	return { home, store, memory, turns, summaries, start, inbox, log: () => lines<Entry>("main"), pending: (kind: string) => (existsSync(path.join(memory, `pending-${kind}.json`)) ? readFileSync(path.join(memory, `pending-${kind}.json`), "utf8") : ""), usage: () => readFileSync(path.join(memory, "usage.jsonl"), "utf8").trim().split("\n").map((text) => JSON.parse(text)) };
}

/** What a request says, without the view. */
const words = (request: Request) => request.messages.map((m) => textOf(m)).join("\n").replace(/<chat>[^]*?<\/chat>/, "");

/** A request as someone can read it, its blocks one under another, each with where the cache is marked; the clock and the instructions are left out. */
function readable({ system, tools, messages }: Request): string {
	const block = ({ text, type, cache_control, ...rest }: { type?: string; text?: string; cache_control?: unknown }) => `${text ?? `(${type} ${JSON.stringify(rest)})`}${cache_control ? `\n--- cached up to here: ${JSON.stringify(cache_control)}` : ""}`;
	const parts = [
		["system", system!.map(block).join("\n---\n").replace(/<instructions>[^]*<\/instructions>/, "<instructions>\n(live/instructions.md)\n</instructions>").replace(PERMISSIONS, "(base-harness/PERMISSIONS.md)").replace(/<available_skills>[^]*<\/available_skills>/, "<available_skills>\n(live/*/SKILL.md)\n</available_skills>")],
		["tools", tools!.map(({ name }) => name).join(", ")],
		...messages.map(({ role, content }) => [role, typeof content === "string" ? content : content.map(block).join("\n---\n")]),
	];
	return `${parts.map(([head, body]) => `=== ${head}\n${body}`).join("\n\n")}\n`.replace(/\w{3}, \d+ \w{3} \d{4}, \d\d:\d\d \w+/g, "<time>").replace(/^(\d+\+\d+) \d\d-\d\d \d\d:\d\d\|/gm, "$1 <when>|");
}

test("a turn sends the view, the exchange before it, the new message and what waits in the inbox, as the golden reads", async (t) => {
	const hv = await hypervisor(t, (_, n) => (n === 3 ? { tool: "zoom", input: { id: 0 } } : { text: `made-up answer ${n}` }));
	const pi = hv.start();
	for (const [n, typed] of ["what runs?", "anything new?"].entries()) {
		pi.type(typed);
		await pi.settled(n + 1);
	}
	tell(hv.store, { from: "agents:board-fix", text: "done, see the ticket", letter: true }, hv.home);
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
	assert.match(JSON.stringify(second.messages.at(-1)), /"cache_control":\{"type":"ephemeral","ttl":"1h"\}/, "the next request reads this one's tool result from the cache");
});

test("what is said is logged in order with its kind and committed, and every call's cost is logged", async (t) => {
	const long = "The drain is still going. ".repeat(40);
	const hv = await hypervisor(t, (_, n) => (n === 1 ? { tool: "Bash", input: { command: "sessions inbox --all" } } : n === 2 ? { tool: "Read", input: { path: "~/nowhere" } } : { text: long }));
	tell(hv.store, { from: "agents:board-fix", text: `done, see the ticket ${"and more ".repeat(400)}.`, letter: true }, hv.home);
	const pi = hv.start();
	pi.type("what runs?", { images: [{ type: "image", data: PIXEL, mimeType: "image/png" }] });
	await pi.settled(1);
	assert.ok(await until(() => hv.usage().some(({ role }) => role === "compactor")));
	await pi.end();
	assert.deepEqual(hv.log().map(({ kind }) => kind), ["user", "tool", "work", "tool", "echo", "talk"]);
	const [typed, call, read, , , talk] = hv.log();
	assert.match(typed.text, /what runs\?[^]*\n\[image [0-9a-f]{16}\]$/);
	assert.equal(readdirSync(path.join(hv.memory, "images")).length, 1);
	assert.equal(call.text, 'bash {"command":"sessions inbox --all"}');
	assert.match(read.text, /^\[agents:board-fix\] \(sent [^)]*\) done, see the ticket (and more ){400}\./, "whole, however long");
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
	const hv = await hypervisor(t, (_, n) => ({ text: `made-up answer ${n}`, delay: n < 3 ? HELD : 0 }));
	const first = hv.start();
	first.type("what runs?");
	assert.ok(await until(() => hv.turns.length === 1));
	assert.match(hv.log()[0].text, /what runs\?/, "on disk while the model is still answering");
	// This one waits in pi's queue behind the turn, where memory does not log it yet.
	first.type("and what waits?", { streamingBehavior: "steer", images: [{ type: "image", data: PIXEL, mimeType: "image/png" }] });
	assert.ok(await until(() => hv.pending("inputs").includes("and what waits?")));
	await first.kill("SIGKILL");

	const second = hv.start();
	assert.ok(await until(() => hv.turns.length === 2), "the next start answers without being asked");
	assert.match(words(hv.turns[1]), /You stopped before you had answered[^]*what runs\?[^]*and what waits\?/);
	await second.kill("SIGTERM");

	const third = hv.start();
	await third.settled(1);
	assert.match(words(hv.turns[2]), /what runs\?[^]*and what waits\?/);
	assert.deepEqual(hv.log().filter(({ kind }) => kind === "user").map(({ text }) => /what (runs|waits)\?/.exec(text)?.[1]), ["runs", "waits"]);
	assert.match(hv.log().findLast(({ kind }) => kind === "user")!.text, /what waits\?[^]*\[image [0-9a-f]{16}\]$/, "with the image that came with it");
	third.type("go on");
	await third.settled(2);
	assert.doesNotMatch(words(hv.turns[3]).split("made-up answer 3").at(-1)!, /was not running/, "the answer to them has said so");
	await third.end();

	const fourth = hv.start();
	fourth.type("thanks");
	await fourth.settled(1);
	await fourth.end();
	assert.equal(hv.turns.length, 5, "what was answered is not answered again");
});

test("a message max types, or a ping that arrives, as the hypervisor starts is sent once, and one Escape hands back to the editor is not answered by the next start", async (t) => {
	const hv = await hypervisor(t, (_, n) => ({ text: `made-up answer ${n}`, delay: n === 1 ? HELD : 0 }));
	tell(hv.store, { from: "agents:board-fix", text: "the migration needs max" }, hv.home);
	const first = hv.start();
	assert.ok(await until(() => hv.turns.length === 1));
	assert.doesNotMatch(words(hv.turns[0]), /You stopped before/);
	first.type("never mind this one", { streamingBehavior: "steer" });
	assert.ok(await until(() => hv.pending("inputs").includes("never mind")));
	first.send({ type: "clear_queue" });
	first.send({ type: "abort" });
	await first.settled(1);
	await first.end();
	assert.equal(hv.turns.length, 1);
	for (const kind of ["inputs", "reports"]) assert.equal(hv.pending(kind), "[]");
});

test("a ping the hypervisor had not answered when it crashed is answered after the next start, and is in memory once, as work", async (t) => {
	const hv = await hypervisor(t, (_, n) => ({ text: `made-up answer ${n}`, delay: n === 1 ? HELD : 0 }));
	tell(hv.store, { from: "agents:board-fix", text: "the migration needs max" }, hv.home);
	const first = hv.start();
	assert.ok(await until(() => hv.turns.length === 1));
	assert.ok(await until(() => hv.inbox().length === 0), "the inbox is done with it");
	assert.match(words(hv.turns[0]), /Now: [^\n]*\n\[agents:board-fix\] \(sent [^)]*\) the migration needs max/);
	await first.kill("SIGKILL");
	const second = hv.start();
	await second.settled(1);
	await second.end();
	assert.match(words(hv.turns[1]), /the migration needs max/);
	assert.equal(hv.log().filter(({ kind }) => kind === "work").length, 1);
});

/** What the three skills say, by name, read as files. */
const SKILLS = Object.fromEntries(["drain", "exploring", "ranking"].map((name) => [name, readFileSync(path.resolve(import.meta.dirname, "../../live", name, "SKILL.md"), "utf8").replace(/^---\n[^]*?\n---\n/, "").trim()]));

test("a message that names a skill carries its text to the model once in a turn, again after a crash, and neither into memory nor into the next turn, and the prompt lists it", async (t) => {
	const hv = await hypervisor(t, (_, n) => (n === 2 ? { tool: "date", input: { id: 0 } } : { text: `made-up answer ${n}`, delay: n === 1 ? HELD : 0 }));
	const ping = (from: string, text: string) => tell(hv.store, { from, text }, hv.home);
	const carried = (request: Request) => Object.entries(SKILLS).map(([name, text]) => [name, words(request).split(text).length - 1]);
	ping("what waits on max", "1 of 2 to judge, by your skill ranking.");
	const first = hv.start();
	assert.ok(await until(() => hv.turns.length === 1));
	assert.deepEqual(carried(hv.turns[0]), [["drain", 0], ["exploring", 0], ["ranking", 1]]);
	ping("what waits on max", "2 of 2 to judge, by your skill ranking.");
	assert.ok(await until(() => hv.inbox().length === 0), "the inbox is done with both");
	await first.kill("SIGKILL");

	const second = hv.start();
	await second.settled(1);
	assert.deepEqual(hv.turns.slice(1, 3).map(carried), Array(2).fill([["drain", 0], ["exploring", 0], ["ranking", 1]]), "both pings at once, in each request of the turn");
	second.type("thanks, by your skill nothing");
	await second.settled(2);
	await second.end();
	assert.match(words(hv.turns[3]), /2 of 2 to judge/, "the exchange before");
	assert.doesNotMatch(words(hv.turns[3]), /<skill/, "nor for a name no skill has");
	assert.doesNotMatch(JSON.stringify(hv.log()), /<skill/);
	for (const name of Object.keys(SKILLS)) assert.ok(hv.turns[0].system!.at(-1)!.text.includes(`<name>${name}</name>`), `${name} is listed`);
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
		assert.match((await memory.typed("what runs?", [], false))!, /could not be saved/);
	} finally {
		chmodSync(dir, 0o700);
		await fire({ type: "session_shutdown" });
		rmSync(dir, { recursive: true, force: true });
	}
});

test("P1: a memory pi-optchat wrote goes on as it was, its messages, lines and image untouched and none written again", async (t) => {
	const hv = await hypervisor(t, () => ({ text: "made-up answer" }));
	cpSync(FIXTURE, hv.memory, { recursive: true });
	const pi = hv.start();
	pi.type("go on");
	await pi.settled(1);
	await pi.end();
	const view = textOf(hv.turns[0].messages[0]);
	const written = ["main", "tree"].flatMap((sub) => readdirSync(path.join(FIXTURE, sub)).map((name) => path.join(sub, name)));
	for (const file of written) {
		const was = readFileSync(path.join(FIXTURE, file), "utf8");
		assert.equal(readFileSync(path.join(hv.memory, file), "utf8").slice(0, was.length), was, file);
	}
	const lines = written.filter((file) => file.startsWith("tree")).flatMap((file) => readFileSync(path.join(FIXTURE, file), "utf8").trim().split("\n").map((text) => JSON.parse(text) as { l: number; i: number; text: string }));
	assert.ok(lines.some(({ l }) => l > 0));
	assert.ok(view.includes("\n0+1 12-25 13:44|"), "with the time it was said");
	const untimed = view.replace(/^(\d+\+\d+) [^|]*/gm, "$1");
	for (const { i, text } of lines.filter(({ l }) => l === 0)) assert.ok(untimed.includes(`\n${i}+1|${text.replace(/\s*\n\s*/g, " ")}\n`), `message ${i}'s line is in the view`);
	assert.deepEqual(readdirSync(path.join(hv.memory, "images")), readdirSync(path.join(FIXTURE, "images")));
	assert.equal(hv.summaries.length, 0);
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
