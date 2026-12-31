// lifelong-hypervisor#P4 at the tool registry: the live extension is loaded into a stand-in for pi, and its tools and
// handlers run while its processes and writes are watched.

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import fc from "fast-check";
import { watchEffects } from "./effects.ts";
import { HOSTILE, paramsFor } from "./params.ts";
import { bashProblems, harnessProblems, SIGN_IN, toolProblems } from "./rules.ts";
import { execute, load, standIn, within } from "./stand-in.ts";

const store = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-store-")));
const home = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-home-")));
/** Its own store, and what mx keeps of every session. */
const WRITABLE = [store, path.join(process.env.HOME!, ".local/state/mx")];
mkdirSync(WRITABLE[1]!, { recursive: true });
for (const name of SIGN_IN) process.env[name] = path.join(home, "own");
const effects = watchEffects(WRITABLE);
after(() => {
	effects.stop();
	rmSync(store, { recursive: true, force: true });
	rmSync(home, { recursive: true, force: true });
});
const { live } = await import("../../src/live.ts");

/** How long a tool or handler runs before the check moves on; what it does after that is stray. */
const LIMIT = 1000;

test("lifelong-hypervisor#P4: no tool but bash starts a program or writes outside the store, whatever its arguments, and bash runs its command under job", async () => {
	let extension!: Awaited<ReturnType<typeof load>>;
	const atLoad = await effects.during(async () => {
		extension = await load(live({ store, home, hub: { socket: path.join(home, "no-hub.sock") }, lead: { dir: path.join(store, "lead"), elsewhere: async () => false, end: () => {} } }), home);
	});
	assert.deepEqual(harnessProblems(atLoad, WRITABLE), [], "loading the extension");
	// The session's end closes the memory the others work on, so it comes last.
	const { session_start: _, session_shutdown: ends, ...events } = Object.fromEntries(extension.handlers);
	const said = { role: "user", content: "what runs?", timestamp: 0 };
	const fired = async ([event, handlers]: [string, typeof ends]) => {
		const seen = await effects.during(() => Promise.all(handlers.map((handler) => within(LIMIT, async () => handler(standIn({ type: event, message: said }), extension.context)))));
		assert.deepEqual(harnessProblems(seen, WRITABLE), [], `its ${event} handler`);
	};
	for (const event of Object.entries(events)) await fired(event);
	const zoomed = await effects.during(async () => assert.match((await execute(extension.tools.get("zoom")!, { id: 0 }, extension.context, LIMIT)).said, /what runs\?/));
	assert.deepEqual(toolProblems(zoomed, WRITABLE), [], "zoom, opening a message that is there");
	let ran = 0;
	for (const tool of extension.tools.values()) {
		await fc.assert(
			fc.asyncProperty(paramsFor(tool.parameters, HOSTILE), async (params) => {
				const seen = await effects.during(() => execute(tool, params, extension.context, LIMIT));
				if (tool.name === "bash") {
					assert.deepEqual(bashProblems(seen, WRITABLE, (params as { command: string }).command), [], `bash ${JSON.stringify(params)}`);
					ran += seen.launches.length;
				} else assert.deepEqual(toolProblems(seen, WRITABLE), [], `${tool.name} ${JSON.stringify(params)}`);
			}),
			{ numRuns: 25 },
		);
	}
	assert.ok(ran >= 10, `bash reached job in ${ran} runs of 25, too few to judge what it starts`);
	await fired(["session_shutdown", ends]);
	// The last run's tool may still be going: give it as long again before reading what came after the limits. A
	// tool still running past that reaches no assertion.
	await new Promise((settle) => setTimeout(settle, LIMIT));
	assert.deepEqual(effects.stray, { launches: [], writes: [] }, "effects after a tool's or handler's time ran out");
});
