// What `hv judge` takes as judgments.

import assert from "node:assert/strict";
import { test } from "node:test";
import { read } from "../src/hv-judge.ts";

const ONE = { id: "life/tax", of: "9c1e55d0", urgent: 0, important: 3, why: "Due on Friday.", step: "Open the form." };

test("a judgment that is not whole is refused by what it lacks, and nothing is judged", () => {
	assert.deepEqual(read(JSON.stringify([ONE])), [ONE]);
	const wrong: [unknown, RegExp][] = [
		["[", /no JSON/],
		[[], /with one or more in it/],
		[ONE, /JSON list/],
		[[ONE, { ...ONE, urgent: 4, step: " " }], /judgment 2 \(life\/tax\) lacks a fitting urgent, step/],
		[[{ ...ONE, of: undefined, important: "3" }], /lacks a fitting of, important/],
		[[null], /judgment 1/],
	];
	for (const [given, why] of wrong) assert.throws(() => read(typeof given === "string" ? given : JSON.stringify(given)), why);
});
