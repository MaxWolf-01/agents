import assert from "node:assert/strict";
import { chmodSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { has } from "./needs.ts";

test("a test runs where its machine offers what it needs, and a run on another machine is for the tests the first one left", (t) => {
	const dir = mkdtempSync(path.join(tmpdir(), "needs-"));
	t.after(() => rmSync(dir, { recursive: true }));
	const [report, only, claude] = [path.join(dir, "report"), path.join(dir, "only"), path.join(dir, "claude")];
	const [skipped, ends]: [unknown[], (() => void)[]] = [[], []];
	const named = (name: string) => ({ name, filePath: import.meta.filename, skip: (why?: string) => void skipped.push(why), after: (fn: unknown) => void ends.push(fn as () => void) }) as never;
	const id = (name: string) => `hypervisor/extension/tests/needs.test.ts::${name}`;
	const said = () => readFileSync(report, "utf8").trim().split("\n").map((line) => JSON.parse(line) as object);

	const env = { CHECK_REPORT: report, CHECK_OFFERS: "nix gpu", PATH: `/nonexistent:${dir}` };
	writeFileSync(claude, "");
	assert.equal(has(named("talks"), ["claude"], env), false, "a file nobody may run is no command");
	assert.equal(has(named("draws"), ["gpu"], env), true);
	assert.deepEqual(said(), [{ test: id("talks"), needs: ["claude"], here: false }, { test: id("draws"), needs: ["gpu"], here: true }]);

	chmodSync(claude, 0o700);
	writeFileSync(only, `${id("talks")}\n`);
	const there = { ...env, CHECK_ONLY: only };
	assert.equal(has(named("talks"), ["claude"], there), true);
	assert.equal(has(named("draws"), ["gpu"], there), false);
	ends.forEach((end) => end());
	assert.deepEqual(said().slice(2), [{ test: id("talks"), needs: ["claude"], here: true }, { test: id("talks"), ran: true }]);
	assert.deepEqual(skipped, ["this machine does not offer claude", "not among the tests this run is for"]);
});
