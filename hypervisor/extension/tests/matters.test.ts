// What max said matters to him now, as `hv matters` keeps it and `hv waiting` hands it to a ranking.

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { type TestContext, test } from "node:test";
import { ran, takes } from "../src/hv-matters.ts";
import { listed as waiting } from "../src/hv-waiting.ts";
import { standInHub } from "./stand-in-hub.ts";

const NOW = Date.parse("2026-12-24T12:00:00Z");

/** A home with what he typed, by file number and hour of the 23rd, and a store with what was said in one talk on the 22nd. */
function homeOf(t: TestContext, typed: Record<number, [hour: number, text: string]>, talk: ["max" | "voice", string][] = []) {
	const home = mkdtempSync(path.join(tmpdir(), "hv-matters-"));
	t.after(() => rmSync(home, { recursive: true, force: true }));
	const [inputs, store] = [path.join(home, ".local/share/hypervisor-inputs"), path.join(home, "store")];
	mkdirSync(inputs, { recursive: true });
	mkdirSync(path.join(store, "talks"), { recursive: true });
	for (const [n, [hour, text]] of Object.entries(typed)) {
		writeFileSync(path.join(inputs, `${n}.txt`), text);
		const at = Date.parse(`2026-12-23T${String(hour).padStart(2, "0")}:00:00Z`) / 1000;
		utimesSync(path.join(inputs, `${n}.txt`), at, at);
	}
	const lines = talk.map(([who, text], n) => ({ at: `2026-12-22T09:00:0${n}.000Z`, event: who === "max" ? { type: "heard", id: `${n}`, text } : { type: "said", id: `${n}`, text } }));
	writeFileSync(path.join(store, "talks", "2026-12-22T09-00-00-000Z.jsonl"), lines.map((line) => JSON.stringify(line)).join("\n"));
	const hv = (args: string[], words = "") => ran(args, home, store, async () => words, NOW);
	return { home, store, hv };
}

test("his words are kept as he typed or spoke them, dated by when, and every ranking opens with them, the latest first", async (t) => {
	const { hv, store } = homeOf(t, { 8: [9, "Morning. This week it's all about the thesis,\neverything else can wait. Also: is the build green?"] }, [["max", "The hub is what I look at least right now."], ["voice", "So the hub can wait?"]]);
	assert.match(await hv([]), /Nothing is kept/);
	assert.match(await hv(["keep"], "This week it's all about the thesis, everything else can wait."), /hv waiting --left-out/);
	await hv(["keep"], "the hub is what I look at least right now");
	const hub = await standInHub(t, { "/api/hub": { units: [], peers: [] } }, () => NOW);
	await hub.start();
	const listed = await hv([]);
	assert.deepEqual(listed.split("\n"), [
		`1. Wed, 23 Dec 2026, 10:00 CET (~/.local/share/hypervisor-inputs/8.txt): "This week it's all about the thesis, everything else can wait."`,
		'2. Tue, 22 Dec 2026, 10:00 CET (in a talk by voice): "the hub is what I look at least right now"',
	]);
	assert.ok((await waiting(hub.config, store, undefined, NOW)).startsWith(`What max said matters to him now, the latest first:\n${listed}`));
});

test("words he did not say are refused, unless another passed them on, who is named", async (t) => {
	const { hv } = homeOf(t, { 8: [9, "Is the build green?"] }, [["max", "Yes."], ["voice", "So the thesis comes first?"]]);
	await assert.rejects(hv(["keep"], "The thesis comes first"), /in none of his latest messages and talks/);
	await assert.rejects(hv(["keep"], " \n"), /no words on stdin/);
	assert.match(await hv(["keep", "--told-by", "Jarvis"], "The thesis comes first"), /24 Dec 2026.*passed on by Jarvis.*The thesis comes first/);
});

test("words let go of leave, and the others keep their numbers", async (t) => {
	const { hv } = homeOf(t, { 8: [9, "The thesis first. The hub last."] });
	await hv(["keep"], "The thesis first.");
	await hv(["keep"], "The hub last.");
	assert.match(await hv(["drop", "1"]), /^Let go of: 1\. .*The thesis first/);
	assert.match(await hv([]), /^2\. [^\n]*The hub last\."$/);
	await assert.rejects(hv(["drop", "1"]), /nothing is kept as 1/);
	assert.match(await hv(["keep"], "The thesis first."), /^Kept: 3\. /, "a number names one thing");
});

test("matters takes its two commands and nothing else", () => {
	for (const args of [[], ["keep"], ["keep", "--told-by", "Jarvis"], ["drop", "3"]]) assert.ok(takes(args), args.join(" "));
	for (const args of [["keep", "the thesis"], ["keep", "--told-by"], ["keep", "--told-by", " "], ["drop"], ["drop", "all"], ["list"]]) assert.ok(!takes(args), args.join(" "));
});
