// The hypervisor ends once another machine leads, and not for what else is written beside that.

import assert from "node:assert/strict";
import { mkdtempSync, renameSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { whileItLeads } from "../src/leads.ts";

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
	const stop = whileItLeads({ dir, elsewhere: async () => (looks++, looked.resolve(), elsewhere), end: () => (ends++, ended.resolve()) }, (error) => assert.fail(String(error)));
	const alive = setInterval(() => {}, 1000); // the watch alone keeps no process up
	try {
		await looked.promise;
		hears("said");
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
