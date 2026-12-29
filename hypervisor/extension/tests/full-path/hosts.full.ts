// The hosts tool through the real `hosts`, which asks each machine over ssh: here one that does not exist.

import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { hostsTool } from "../../src/tools.ts";
import { resultText } from "../helpers.ts";

test("hosts tells what each of max's machines is for, and names one that does not answer as unreachable", async (t) => {
	const home = mkdtempSync(path.join(tmpdir(), "hosts-"));
	t.after(() => rmSync(home, { recursive: true, force: true }));
	process.env.MACHINES_FILE = path.join(home, "machines.json");
	writeFileSync(process.env.MACHINES_FILE, JSON.stringify([{ name: "box", workers: [{ user: "worker", account: null, record: "# box\n\nA made-up box for long jobs.\n" }] }]));
	const said = resultText(await hostsTool(home).execute("1", {} as never, undefined, undefined, {} as never));
	assert.match(said, /^worker@box — unreachable/m);
	assert.match(said, /A made-up box for long jobs\./);
});
