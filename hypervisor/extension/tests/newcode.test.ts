// The hypervisor takes on its own code once that changed on disk. `full-path/newcode.full.ts` has a real pi do it.

import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { type TestContext, test } from "node:test";
import { live } from "../src/live.ts";
import { digest, followCode, importedFrom, ownCode } from "../src/newcode.ts";
import { tell, until, waits } from "./helpers.ts";
import { load } from "./properties/stand-in.ts";

/** Code in a directory of the test's own, whose tries the test answers; `tries` counts them, and `calls` names what came of them. */
function code(t: TestContext) {
	const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-code-")));
	t.after(() => rmSync(dir, { recursive: true, force: true }));
	const file = path.join(dir, "live.ts");
	const calls: string[] = [];
	const made = { dir, calls, tries: 0, answer: async () => "", change: (text: string) => writeFileSync(file, text) };
	made.change("one");
	return { ...made, state: made, code: { files: () => [file], runs: digest([file]), fails: () => (made.tries++, made.answer()), again: () => void calls.push("again") } };
}

/** The hypervisor on that code, in a stand-in for pi whose state `pi` the test sets. */
async function running(t: TestContext) {
	const made = code(t);
	const [home, store] = ["home", "store"].map((name) => path.join(made.dir, name)) as [string, string];
	mkdirSync(home);
	const pi = { idle: true, draft: "" };
	const extension = await load((api) => live({ store, home, code: made.code })(api), home);
	t.after(async () => {
		for (const handler of extension.handlers.get("session_shutdown") ?? []) await handler({ type: "session_shutdown" }, extension.context);
	});
	Object.assign(extension.context, { isIdle: () => pi.idle, hasPendingMessages: () => false, shutdown: () => made.calls.push("shutdown") });
	extension.context.ui = { getEditorText: () => pi.draft, notify() {}, setStatus() {} };
	const fire = async (type: string, more: object = {}) => {
		for (const handler of extension.handlers.get(type) ?? []) await handler({ type, ...more }, extension.context);
	};
	/** A change on disk, until it was tried and found something under way. */
	const changed = async (text: string) => {
		const before = made.state.tries;
		made.change(text);
		assert.ok(await until(() => made.state.tries > before));
	};
	return { ...made, store, pi, fire, changed };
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

test("code that changes while it is tried is tried again as it then is, and code put back as it runs brings no new start", async (t) => {
	const { code: made, state, change, calls } = code(t);
	const following = followCode(made, () => true, () => calls.push("left"), assert.ifError);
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
	assert.deepEqual([calls, state.tries], [[], 1]);
	state.answer = async () => "";
	change("three");
	assert.ok(await until(() => calls.length === 2));
});

test("the hypervisor's code is live.ts, hv, what npm installed and each file imported in turn, but no command's or talk's", () => {
	const src = path.resolve(import.meta.dirname, "../src");
	const files = ownCode({}).files();
	for (const file of ["live.ts", "queue.ts", "time.ts", "../../hv", "../../../mx/adapters/pi/job.ts"]) assert.ok(files.includes(path.resolve(src, file)), file);
	assert.deepEqual(files.filter((file) => !existsSync(file)), []);
	assert.deepEqual(files.filter((file) => /\/(hv-\w+|talk\/.*)\.ts$/.test(file)), []);
	const relative = files.filter((file) => file.endsWith(".ts")).flatMap((file) => [...readFileSync(file, "utf8").matchAll(/from "(\..*?)"/g)].map(([, name]) => path.resolve(path.dirname(file), name!)));
	assert.deepEqual(relative.filter((file) => !files.includes(file)), []);
	assert.deepEqual(importedFrom("/nowhere.ts"), ["/nowhere.ts"]);
});
