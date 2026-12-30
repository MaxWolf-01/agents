// The hypervisor takes on its own code once that changed on disk. `full-path/newcode.full.ts` has a real pi do it.

import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { type TestContext, test } from "node:test";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { lock } from "memtree";
import { live } from "../src/live.ts";
import { digest, followCode, ownCode } from "../src/newcode.ts";
import { tell, until, waits } from "./helpers.ts";
import { load } from "./properties/stand-in.ts";

/** Code in a directory of the test's own, whose tries the test answers; `tries` counts them, and `calls` names what came of them. */
function code(t: TestContext) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-code-")));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	const file = path.join(dir, "live.ts");
	const calls: string[] = [];
	const made = { dir, calls, tries: 0, answer: async (): Promise<string | undefined> => "", change: (text: string) => writeFileSync(file, text) };
	made.change("one");
	return { ...made, state: made, code: { files: () => [file], runs: digest([file]), fails: () => (made.tries++, made.answer()), again: () => void calls.push("again") } };
}

/** The hypervisor on that code, in a stand-in for pi whose state `pi` the test sets. `held` holds its memory first, as another process would. */
async function running(t: TestContext, { held = false } = {}) {
	const made = code(t);
	const [home, store] = ["home", "store"].map((name) => path.join(made.dir, name)) as [string, string];
	mkdirSync(home);
	if (held) t.after(await lock(path.join(store, "optchat", "profiles", "hv"), "the test"));
	const pi = { idle: true, draft: "" };
	const commands = new Map<string, (args: string, ctx: object) => void>();
	const sent: string[] = [];
	const given: Record<PropertyKey, unknown> = {
		registerCommand: (name: string, { handler }: { handler: (args: string, ctx: object) => void }) => commands.set(name, handler),
		sendUserMessage: (text: string) => sent.push(text),
	};
	let typed = () => {};
	const extension = await load((api) => live({ store, home, code: made.code, lead: { dir: path.join(made.dir, "lead"), elsewhere: async () => false, end: () => assert.fail("it leads") } })(new Proxy(api, { get: (target, key) => given[key] ?? target[key as keyof ExtensionAPI] })), home, {
		isIdle: () => pi.idle,
		hasPendingMessages: () => false,
		shutdown: () => made.calls.push("shutdown"),
		ui: { getEditorText: () => pi.draft, setEditorText: (text: string) => (pi.draft = text), notify() {}, setStatus() {}, onTerminalInput: (handler: () => void) => ((typed = handler), () => {}) },
	});
	t.after(async () => {
		for (const handler of extension.handlers.get("session_shutdown") ?? []) await handler({ type: "session_shutdown" }, extension.context);
	});
	const fire = async (type: string, more: object = {}) => {
		for (const handler of extension.handlers.get(type) ?? []) await handler({ type, ...more }, extension.context);
	};
	/** A change on disk, until it was tried and found something under way. */
	const changed = async (text: string) => {
		const before = made.state.tries;
		made.change(text);
		assert.ok(await until(() => made.state.tries > before));
	};
	/** max changes what stands in the input box. */
	const types = (draft: string) => ((pi.draft = draft), typed());
	return { ...made, store, pi, fire, changed, types, extension, commands, sent };
}

test("new code runs at once where nothing is under way, and what comes as pi ends waits for the next start", async (t) => {
	const { calls, change, store } = await running(t);
	change("two");
	assert.ok(await until(() => calls.length === 2));
	assert.deepEqual(calls, ["again", "shutdown"]);
	tell(store, { from: "agents:board-fix", text: "needs max" });
	await new Promise(setImmediate);
	assert.deepEqual(waits(store), ["[agents:board-fix] needs max"]);
});

test("new code waits for the end of a turn, of one that a message is about to start, and for what max is typing", async (t) => {
	const { calls, pi, fire, changed } = await running(t);
	pi.idle = false;
	await changed("two");
	await fire("agent_end", { messages: [] });
	assert.deepEqual(calls, []);

	pi.idle = true;
	pi.draft = "wait, first";
	await fire("agent_settled");
	pi.draft = "";
	await fire("input", { text: "wait, first", source: "interactive" });
	await changed("three");
	await new Promise(setImmediate);
	assert.deepEqual(calls, []);
	await fire("agent_settled");
	assert.ok(await until(() => calls.length === 2));
});

test("a message that comes while a turn settles has its own turn before new code runs", async (t) => {
	const { calls, pi, fire, changed, store, extension } = await running(t);
	pi.idle = false;
	await changed("two");
	pi.idle = true;
	const settling = extension.handlers.get("agent_settled")!;
	settling.splice(1, 0, async () => {
		tell(store, { from: "agents:board-fix", text: "needs max" });
		assert.ok(await until(() => waits(store).length === 0));
	});
	await fire("agent_settled");
	await new Promise(setImmediate);
	assert.deepEqual(calls, []);
});

test("new code runs once the box is empty again, whether max deletes a draft or a message he sent was refused", async (t) => {
	const { calls, changed, types, fire } = await running(t, { held: true });
	types("wait");
	await changed("two");
	assert.deepEqual(calls, []);
	// Memory takes none, held as it is by another process.
	await fire("input", { text: "wait", source: "interactive" });
	await new Promise(setImmediate);
	assert.deepEqual(calls, []);
	types("");
	assert.ok(await until(() => calls.length === 2));
});

test("new code waits for a command max runs with !, and for the end of an explore run, not of its step", async (t) => {
	const { dir, calls, changed, fire, extension, commands, sent, pi } = await running(t);
	const { operations } = (await extension.handlers.get("user_bash")![0]!({ type: "user_bash" }, extension.context)) as { operations: { exec(command: string, cwd: string, options: object): Promise<unknown> } };
	const release = Promise.withResolvers<void>();
	const command = operations.exec("mkfifo ends && echo begun && cat ends", dir, { onData: () => release.resolve(), timeout: 60 });
	await release.promise;
	await changed("two");
	await new Promise(setImmediate);
	assert.deepEqual(calls, []);

	commands.get("explore")!("2", extension.context);
	writeFileSync(path.join(dir, "ends"), "");
	await command;
	for (const step of [1, 2]) {
		assert.ok(await until(() => sent.length === step));
		assert.deepEqual(calls, []);
		pi.idle = false;
		await fire("agent_start");
		await fire("agent_end", { messages: [{ role: "user", content: sent.at(-1) }, { role: "assistant", content: [{ type: "text", text: "found" }] }] });
		pi.idle = true;
		await fire("agent_settled");
	}
	assert.ok(await until(() => calls.length === 2));
});

test("code that does not start is said once and left, and what mends it runs", async (t) => {
	const { code: made, state, change, calls } = code(t);
	const said: string[] = [];
	state.answer = async () => "SyntaxError in live.ts";
	const following = followCode(made, () => true, () => calls.push("left"), (error) => said.push(String(error)));
	t.after(() => following.stop());
	change("broken");
	assert.ok(await until(() => said.length === 1));
	following.look();
	assert.match(said.join(), /does not start: SyntaxError in live\.ts$/);
	assert.equal(state.tries, 1);
	state.answer = async () => "";
	change("mended");
	assert.ok(await until(() => calls.length === 2));
	assert.equal(said.length, 1);
});

test("new code that may not start now, as in the middle of a move of the lead, is tried at a later look and not taken for broken", async (t) => {
	const { code: made, state, change, calls } = code(t);
	const following = followCode(made, () => true, () => calls.push("left"), (error) => assert.fail(String(error)));
	t.after(() => following.stop());
	const tried = Promise.withResolvers<void>();
	state.answer = async () => (tried.resolve(), undefined);
	change("two");
	await tried.promise;
	await new Promise(setImmediate);
	assert.deepEqual(calls, []);
	state.answer = async () => "";
	following.look();
	assert.ok(await until(() => calls.length === 2));
});

test("code that changes while it is tried is tried again as it then is, and code put back as it runs brings no new start", async (t) => {
	const { code: made, state, change, calls } = code(t);
	const said: string[] = [];
	const following = followCode(made, () => true, () => calls.push("left"), (error) => said.push(String(error)));
	t.after(() => following.stop());
	const tried = Promise.withResolvers<void>();
	const answered = Promise.withResolvers<string>();
	state.answer = () => (tried.resolve(), answered.promise);
	change("two");
	await tried.promise;
	change("one");
	answered.resolve("half a checkout");
	await new Promise(setImmediate);
	following.look();
	assert.deepEqual([calls, said, state.tries], [[], [], 1]);
	// Now whole as it was tried, and another by the end of the try.
	const second = Promise.withResolvers<void>();
	const whole = Promise.withResolvers<string>();
	state.answer = () => (second.resolve(), whole.promise);
	change("three");
	await second.promise;
	state.answer = async () => "SyntaxError";
	change("four");
	whole.resolve("");
	assert.ok(await until(() => said.length === 1));
	assert.deepEqual([calls, state.tries], [[], 3]);
});

test("the hypervisor's code is live.ts, hv, what npm installed and each file imported in turn, but no command's or talk's", () => {
	const src = path.resolve(import.meta.dirname, "../src");
	const files = ownCode({}).files();
	for (const file of ["live.ts", "queue.ts", "time.ts", "../../hv", "../../../mx/adapters/pi/job.ts"]) assert.ok(files.includes(path.resolve(src, file)), file);
	assert.deepEqual(files.filter((file) => !existsSync(file)), []);
	assert.deepEqual(files.filter((file) => /\/(hv-\w+|talk\/.*)\.ts$/.test(file)), []);
	const relative = files.filter((file) => file.endsWith(".ts")).flatMap((file) => [...readFileSync(file, "utf8").matchAll(/from "(\..*?)"/g)].map(([, name]) => path.resolve(path.dirname(file), name!)));
	assert.deepEqual(relative.filter((file) => !files.includes(file)), []);
});
