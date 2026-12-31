// The hypervisor ends once another machine leads.

import assert from "node:assert/strict";
import { mkdtempSync, renameSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { leadOf, whileItLeads } from "../src/leads.ts";

test("the hypervisor ends once this machine hears that another leads, and goes on where it leads by a later number", { timeout: 60_000 }, async () => {
	const dir = mkdtempSync(path.join(tmpdir(), "leads-"));
	const ended = Promise.withResolvers<void>();
	let looked = Promise.withResolvers<void>();
	let [elsewhere, looks, ends] = [false, 0, 0];
	const hears = (name: string) => {
		looked = Promise.withResolvers<void>();
		writeFileSync(path.join(dir, `.${name}.new`), "2 laptop pc\n");
		renameSync(path.join(dir, `.${name}.new`), path.join(dir, name));
	};
	const { stop } = whileItLeads({ dir, elsewhere: async () => (looks++, looked.resolve(), elsewhere), end: () => (ends++, ended.resolve()) }, (error) => assert.fail(String(error)));
	const alive = setInterval(() => {}, 1000); // the watch alone keeps no process up
	try {
		await looked.promise;
		hears("heard");
		await looked.promise;
		assert.deepEqual([looks, ends], [2, 0]);
		elsewhere = true;
		hears("heard");
		await ended.promise;
	} finally {
		clearInterval(alive);
		stop();
	}
});

test("where it cannot be told who leads, that is said and asked again until it can", { timeout: 60_000 }, async () => {
	const dir = mkdtempSync(path.join(tmpdir(), "leads-"));
	const ended = Promise.withResolvers<void>();
	const said: string[] = [];
	const answers = [new Error("leader is broken"), new Error("leader is broken"), true];
	const elsewhere = async () => {
		const answer = answers.shift()!;
		if (answer instanceof Error) throw answer;
		return answer;
	};
	const alive = setInterval(() => {}, 1000);
	const { goesOn, stop } = whileItLeads({ dir, elsewhere, end: ended.resolve }, (error) => said.push(String(error)), 1);
	try {
		assert.equal(await goesOn, true, "what runs goes on meanwhile");
		await ended.promise;
		assert.deepEqual(said, ["Error: leader is broken", "Error: leader is broken"]);
	} finally {
		clearInterval(alive);
		stop();
	}
});

test("only `leader`'s own answers count as told", async () => {
	const dir = mkdtempSync(path.join(tmpdir(), "leads-"));
	const exits = (code: number) => {
		const command = path.join(dir, `leader-${code}`);
		writeFileSync(command, `#!/bin/sh\nexit ${code}\n`, { mode: 0o755 });
		return leadOf(dir, command).elsewhere();
	};
	assert.deepEqual(await Promise.all([exits(0), exits(3), exits(4)]), [false, true, false]);
	await assert.rejects(exits(1));
	await assert.rejects(leadOf(dir, path.join(dir, "none")).elsewhere());
});
