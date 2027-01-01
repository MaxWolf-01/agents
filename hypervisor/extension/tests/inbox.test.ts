// What waits for the hypervisor, as it is told of it, and what waited in the inbox its store had before it was a session of mx's.

import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import fc from "fast-check";
import { handsOver, type Message } from "../../../mx/adapters/pi/inbox.ts";
import { keepsFiles } from "../../../mx/adapters/pi/keeps_files.ts";
import { delivered, emptiesOldInbox, statusLine } from "../src/inbox.ts";
import { sessionOf } from "../src/config.ts";
import { hypervisorInbox } from "../src/mail.ts";
import { mailboxOf, tell } from "./helpers.ts";

const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "hv-inbox-")));
after(() => rmSync(dir, { recursive: true, force: true }));
/** When the messages that are handed over were sent, not so long ago that they had run out. */
const START = Date.now() - 86_400_000;
const NOW = Date.parse("2026-12-20T10:00:00Z");
const keeper = keepsFiles(() => path.join(process.env.HOME!, ".local/state/mx"));
const letter = (from: string, body: string, minutes: number): Message => ({ id: "ab12", from, body, at: NOW / 1000 - minutes * 60, letter: true });

test("a message names its sender and when it was sent, in max's zone", () => {
	assert.equal(delivered(letter("k7m4 (board)", "merged", 60)), "[k7m4 (board)] (sent Sun, 20 Dec 2026, 10:00 CET) merged");
	assert.equal(delivered({ ...letter("k7m4 (board)", "merged", 60), to: ["hypervisor", "wf99"] }), "[k7m4 (board) to hypervisor, wf99] (sent Sun, 20 Dec 2026, 10:00 CET) merged");
});

test("the status line counts what waits by sender, with its size and its age, and holds none of it", () => {
	assert.equal(statusLine([]), undefined);
	const waiting = [letter("jarvis", "x".repeat(1500), 180), letter("k7m4 (board)", "merged", 90), letter("jarvis", "ü", 5)];
	assert.equal(statusLine(waiting, NOW), "Unread in your inbox: jarvis 2 messages, 1.5 kB, 3h to 5m old; k7m4 (board) 1 message, 6 B, 1h old. `sessions inbox` opens them.");
});

test("what waited in the store's own inbox reaches the hypervisor once, a ping to wake it and the others as letters, each when and from whom it came", () => {
	const store = path.join(dir, "store");
	const old = path.join(store, "inbox");
	mkdirSync(old, { recursive: true });
	const at = "2026-12-20T09:00:00.002Z";
	const left = { "1-1.json": { at, from: "agents:board", text: "done, see the ticket\nall of it", via: "hv tell" }, "1-2.json": { at, from: "/home/max", text: "drain open", ping: true }, "1-3.json": { at: "", from: "x", text: "undated" } };
	for (const [name, told] of Object.entries(left)) writeFileSync(path.join(old, name), JSON.stringify(told));
	writeFileSync(path.join(old, "1-4.json"), "{torn");
	const thrown = (error: unknown) => {
		throw error;
	};
	for (const _ of [1, 2]) emptiesOldInbox(store, "hypervisor-1", thrown, keeper.leave)();
	assert.deepEqual(hypervisorInbox(store, "hypervisor-1").filter(({ from }) => from === "agents:board").map(({ at }) => at), [at], "hv mail shows it once");
	assert.deepEqual(readdirSync(old), ["read"]);
	assert.equal(readdirSync(path.join(old, "read")).length, 4);
	const taken: Message[] = [];
	const { letters, stop } = handsOver("hypervisor-1", (messages) => taken.push(...messages) > 0, thrown, keeper);
	stop();
	assert.deepEqual(taken.map(delivered), ["[/home/max] (sent Sun, 20 Dec 2026, 10:00 CET) drain open"]);
	assert.deepEqual(letters().map(({ from, subject }) => [from, subject]), [["agents:board", "done, see the ticket"], ["x", "undated"]]);
	assert.equal(letters()[0]!.body, "done, see the ticket\nall of it");
	assert.ok(readFileSync(path.join(old, "read", "1-1.json"), "utf8"));
});

test("every message that is to wake the hypervisor is handed over exactly once, oldest first, however often it was refused, and a letter never", () => {
	let runs = 0;
	const step = fc.oneof(fc.record({ minute: fc.nat(999), letter: fc.boolean() }), fc.constantFrom("takes" as const, "refuses" as const, "fails" as const));
	fc.assert(
		fc.property(fc.array(step, { maxLength: 20 }), (steps) => {
			const store = path.join(dir, `any-${runs++}`);
			/** What waits, by its id, which begins with when it was sent. */
			let [wakes, letters]: [string[], string[]] = [[], []];
			const taken: string[] = [];
			let [offered, answer]: [string[], "takes" | "refuses" | "fails"] = [[], "refuses"];
			const box = handsOver(sessionOf(store, "hv"), (messages) => {
				offered = messages.map(({ id }) => id);
				if (answer === "fails") throw new Error("not now");
				if (answer === "takes") taken.push(...offered);
				return answer === "takes";
			}, () => {}, keeper);
			for (const one of steps) {
				if (typeof one === "object") {
					const id = tell(store, { from: "k7m4", text: "x", at: new Date(START + one.minute * 60_000).toISOString(), letter: one.letter });
					if (one.letter) letters = [...letters, id].sort();
					else wakes = [...wakes, id].sort();
					continue;
				}
				[offered, answer] = [[], one];
				box.look();
				assert.deepEqual(offered, wakes);
				if (one === "takes") wakes = [];
				assert.deepEqual(box.letters().map(({ id }) => id), letters);
			}
			box.stop();
			assert.equal(new Set(taken).size, taken.length);
			const kept = mailboxOf(store, { read: true });
			assert.deepEqual(existsSync(kept) ? readdirSync(kept).sort() : [], taken.map((id) => `msg-${id}.json`).sort());
		}),
		{ numRuns: 100 },
	);
});
