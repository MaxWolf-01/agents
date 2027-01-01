// What `hv keep` does as the hypervisor ends, cannot start, or has to wait.

import assert from "node:assert/strict";
import { test } from "node:test";
import { keep } from "../src/hv-keep.ts";

const AGAIN_MS = 60_000;

/** A hypervisor on a clock of the test's own: what each start answers is given, one after another, and waited for past them. */
function kept(t: { mock: typeof import("node:test").mock }, ...answers: (number | undefined | Error)[]) {
	t.mock.timers.enable({ apis: ["setTimeout"] });
	let now = 0;
	t.mock.method(performance, "now", () => now);
	const seen = { starts: 0, failed: [] as string[] };
	let end = Promise.withResolvers<void>();
	let look = () => {};
	const stop = keep(
		{
			start: async () => {
				seen.starts++;
				const answer = answers.shift();
				if (answer instanceof Error) throw answer;
				return answer;
			},
			ended: () => (end = Promise.withResolvers<void>()).promise,
			changed: (looks) => ((look = looks), () => {}),
		},
		(error) => void seen.failed.push((error as Error).message),
		AGAIN_MS,
	);
	const settled = () => new Promise((resolve) => setImmediate(resolve));
	return {
		seen,
		stop,
		settled,
		changes: async () => (look(), settled()),
		ends: async () => (end.resolve(), settled()),
		passes: async (ms: number) => ((now += ms), t.mock.timers.tick(ms), settled()),
	};
}

test("a hypervisor that ends after it ran for long starts again at once, and one that ended at once only after a while or a change", async (t) => {
	const { seen, settled, ends, passes, changes } = kept(t, 11, 12, 13, 14);
	await settled();
	await changes();
	assert.equal(seen.starts, 1, "while it runs nothing is started");
	await passes(AGAIN_MS);
	await ends();
	assert.equal(seen.starts, 2);
	await ends();
	await passes(AGAIN_MS - 1);
	assert.equal(seen.starts, 2);
	await passes(1);
	assert.equal(seen.starts, 3);
	await ends();
	await changes();
	assert.equal(seen.starts, 4, "a change may be what it needed");
});

test("a start that failed is said and tried again, and one that has to wait comes with the next change alone", async (t) => {
	const { seen, settled, passes, changes, stop } = kept(t, new Error("the secrets are locked"), undefined, undefined, undefined);
	await settled();
	assert.deepEqual(seen, { starts: 1, failed: ["the secrets are locked"] });
	await passes(AGAIN_MS);
	assert.equal(seen.starts, 2);
	await passes(10 * AGAIN_MS);
	assert.equal(seen.starts, 2, "nothing is asked while nothing changes");
	await changes();
	assert.equal(seen.starts, 3);
	stop();
	await changes();
	assert.equal(seen.starts, 3);
});
