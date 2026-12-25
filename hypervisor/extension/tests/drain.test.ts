// The hypervisor's plan for the drain, written through the real bin/drain on a log of its own.

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { drainTool } from "../src/tools.ts";
import { resultText } from "./helpers.ts";

test("a plan the hypervisor writes stands in the drain's log as its own, and one for a budget its job does not take is refused", async (t) => {
	const at = mkdtempSync(path.join(tmpdir(), "drain-"));
	t.after(() => rmSync(at, { recursive: true, force: true }));
	mkdirSync(path.join(at, "jobs"));
	writeFileSync(path.join(at, "jobs", "videos.toml"), 'command = "true"\nbudgets = ["agy/gemini"]\n');
	Object.assign(process.env, { DRAIN_DIR: path.join(at, "state"), DRAIN_JOBS: path.join(at, "jobs") });
	const tool = drainTool(homedir());
	const call = async (params: object) => resultText(await tool.execute("1", params as never, undefined, undefined, {} as never));
	const plan = (budget: string) => [{ budget, jobs: [{ job: "videos", items: 3 }, { job: "videos" }] }];

	assert.match(await call({}), /plan: none/);
	assert.match(await call({ plan: plan("agy/gemini"), why: "--he said: videos" }), /plan: \{"agy\/gemini": \[\{"job": "videos", "items": 3\}, \{"job": "videos", "items": null\}\]\}/);
	await assert.rejects(call({ plan: plan("claude/personal") }), /videos may not run on claude\/personal, only on agy\/gemini/);
	const lines = readFileSync(path.join(at, "state", "log.jsonl"), "utf8").trimEnd().split("\n").map((line) => JSON.parse(line));
	assert.deepEqual(lines.map(({ type, who, why }) => [type, who, why]), [["plan", "hypervisor", "--he said: videos"]]);
});
