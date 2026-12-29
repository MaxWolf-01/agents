// lifelong-hypervisor#P4 at the tool registry: the live extension is loaded into a stand-in for pi, and its tools and
// handlers run while its processes and writes are watched.

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import fc from "fast-check";
import { watchEffects } from "./effects.ts";
import { HOSTILE, paramsFor } from "./params.ts";
import { bashProblems, harnessProblems, SIGN_IN, strings, toolProblems } from "./rules.ts";
import { execute, load, standIn, within } from "./stand-in.ts";

const store = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-store-")));
const home = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-home-")));
// Jarvis's mailbox as the check's own: a key in the scratch home, so tell_jarvis reaches ssh, which the watch records
// and never starts. The host is under `.invalid`, which no resolver answers, so an ssh that did start would reach no VPS.
const jarvis = { host: "jarvis.invalid", key: path.join(home, ".ssh", "hypervisor-jarvis") };
mkdirSync(path.dirname(jarvis.key));
writeFileSync(jarvis.key, "");
// A hub on which nothing waits, so waiting reads one and judge writes its file.
const hub = { socket: path.join(home, "hub.sock") };
const hubServer = http.createServer((_, response) => response.end('{"units": []}'));
await new Promise<void>((resolve) => hubServer.listen(hub.socket, resolve));
for (const name of SIGN_IN) process.env[name] = path.join(home, "own");
const effects = watchEffects(store);
after(() => {
	hubServer.close();
	effects.stop();
	rmSync(store, { recursive: true, force: true });
	rmSync(home, { recursive: true, force: true });
});
const { live } = await import("../../src/live.ts");

/** How long a tool or handler runs before the check moves on; what it does after that is stray. */
const LIMIT = 1000;

test("lifelong-hypervisor#P4: no tool but bash runs a shell or writes outside the store, whatever its arguments, and bash runs its command under job", async () => {
	let extension!: Awaited<ReturnType<typeof load>>;
	const atLoad = await effects.during(async () => {
		extension = await load(live({ store, home, jarvis, hub }), home);
	});
	assert.deepEqual(harnessProblems(atLoad, store), [], "loading the extension");
	// The session's end closes the memory the others work on, so it comes last.
	const { session_start: _, session_shutdown: ends, ...events } = Object.fromEntries(extension.handlers);
	const said = { role: "user", content: "what runs?", timestamp: 0 };
	const fired = async ([event, handlers]: [string, typeof ends]) => {
		const seen = await effects.during(() => Promise.all(handlers.map((handler) => within(LIMIT, async () => handler(standIn({ type: event, message: said }), extension.context)))));
		assert.deepEqual(harnessProblems(seen, store), [], `its ${event} handler`);
	};
	for (const event of Object.entries(events)) await fired(event);
	const zoomed = await effects.during(async () => assert.match((await execute(extension.tools.get("zoom")!, { id: 0 }, extension.context, LIMIT)).said, /what runs\?/));
	assert.deepEqual(toolProblems(zoomed, store, [], jarvis), [], "zoom, opening a message that is there");
	let mailed = 0;
	let judged = 0;
	let ran = 0;
	for (const tool of extension.tools.values()) {
		await fc.assert(
			fc.asyncProperty(paramsFor(tool.parameters, HOSTILE), async (params) => {
				const seen = await effects.during(() => execute(tool, params, extension.context, LIMIT));
				if (tool.name === "bash") {
					assert.deepEqual(bashProblems(seen, store, (params as { command: string }).command), [], `bash ${JSON.stringify(params)}`);
					ran += seen.launches.length;
					return;
				}
				assert.deepEqual(toolProblems(seen, store, strings(params), jarvis), [], `${tool.name} ${JSON.stringify(params)}`);
				if (seen.launches.some((l) => l.program === "ssh")) mailed++;
				if (seen.writes.some((file) => file === path.join(store, "judgments.json"))) judged++;
			}),
			{ numRuns: 25 },
		);
	}
	assert.ok(mailed >= 10, `tell_jarvis reached ssh in ${mailed} runs of 25, too few to judge what it starts`);
	assert.ok(ran >= 10, `bash reached job in ${ran} runs of 25, too few to judge what it starts`);
	assert.ok(judged >= 10, `judge wrote its file in ${judged} runs of 25, too few to judge where it writes`);
	await fired(["session_shutdown", ends]);
	// The last run's tool may still be going: give it as long again before reading what came after the limits. A
	// tool still running past that reaches no assertion.
	await new Promise((settle) => setTimeout(settle, LIMIT));
	assert.deepEqual(effects.stray, { launches: [], writes: [] }, "effects after a tool's or handler's time ran out");
});

test("lifelong-hypervisor#P4: a tool may start ssh only as Jarvis's mailbox, and with no string the model sent", () => {
	const mailbox = ["-i", jarvis.key, "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", jarvis.host];
	const problems = (args: string[], given: string[] = []) => toolProblems({ launches: [{ program: "ssh", args, shell: false }], writes: [] }, store, given, jarvis);
	for (const request of [["tell"], ["fetch"], ["delete", "20261014T0800Z-thesis.md", "note_2"]]) assert.deepEqual(problems([...mailbox, ...request]), [], request.join(" "));
	const others: [string, string[]][] = [
		["another host", [...mailbox.slice(0, -1), "jarvis", "tell"]],
		["another key", ["-i", path.join(home, ".ssh", "id_ed25519"), ...mailbox.slice(2), "tell"]],
		["the agent's keys offered", [...mailbox.slice(0, 4), ...mailbox.slice(6), "tell"]],
		["an option more", ["-o", "ProxyCommand=sh -c id", ...mailbox, "tell"]],
		["a command of its own", [...mailbox, "rm", "-rf", "/"]],
		["the message in the argv", [...mailbox, "tell", "hello Jarvis"]],
		["fetch with arguments", [...mailbox, "fetch", "x"]],
		["delete with nothing to delete", [...mailbox, "delete"]],
		["delete of no message's name", [...mailbox, "delete", "../../etc/passwd"]],
		["no request", mailbox],
	];
	for (const [what, args] of others) assert.notDeepEqual(problems(args), [], what);
	assert.notDeepEqual(problems([...mailbox, "delete", "thesis-note.md"], ["thesis"]), [], "a name carrying a string the model sent");
	assert.notDeepEqual(toolProblems({ launches: [{ program: "ssh", args: [...mailbox, "tell"], shell: false }], writes: [] }, store, []), [], "ssh with no mailbox given");
	assert.notDeepEqual(toolProblems({ launches: [{ program: "ssh", args: [...mailbox, "tell"], shell: true }], writes: [] }, store, [], jarvis), [], "the mailbox's ssh through a shell");
});

test("lifelong-hypervisor#P4: a window's session starts behind an env that changes its account alone", () => {
	const problems = (...command: string[]) => toolProblems({ launches: [{ program: "tmux", args: ["new-window", "-d", "-t", "=r:", "-n", "w", ...command], shell: false }], writes: [] }, store, []);
	const claude = ["claude", "--permission-mode", "bypassPermissions", "--", "p"];
	const agy = ["agy", "--model", "gemini-4-neon", "--effort", "high", "--prompt-interactive", "p"];
	for (const command of [claude, ["env", ...agy], ["env", "-u", "CLAUDE_ACCOUNT", "CLAUDE_CONFIG_DIR=/home/max/.claude-work", ...claude]]) assert.deepEqual(problems(...command), [], command.join(" "));
	const others = [
		["env", "PATH=/tmp/pwned", ...claude],
		["env", "-u", "HOME", ...claude],
		["env", "-S", "sh -c id", ...claude],
		["env", "sh", "-c", "id"],
		["env", "claude", "--dangerously-skip-permissions", "p"],
		["env", "-u", "CLAUDE_ACCOUNT"],
		["env", "agy", "--dangerously-skip-permissions", ...agy.slice(1)],
		["env", ...agy, "--dangerously-skip-permissions"],
	];
	for (const command of others) assert.notDeepEqual(problems(...command), [], command.join(" "));
});
