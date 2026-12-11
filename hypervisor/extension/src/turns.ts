import { mkdir, writeFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import path from "node:path";
import { age, stamp } from "./when.ts";

/** The store's file holding when the hypervisor was last in a turn, as an ISO time. */
const LAST_TURN = "last-turn";

/** Records `at` as the time the hypervisor was last in a turn. */
export async function markTurn(store: string, at: number): Promise<void> {
	await mkdir(store, { recursive: true });
	await writeFile(path.join(store, LAST_TURN), new Date(at).toISOString());
}

/** The line that opens a turn the harness starts: the time `now`, and how long ago the hypervisor was last in a turn. */
export function opening(store: string, now: number): string {
	let last = Number.NaN;
	try {
		last = Date.parse(readFileSync(path.join(store, LAST_TURN), "utf8"));
	} catch {}
	return `Now ${stamp(now)}; ${Number.isNaN(last) ? "no earlier turn of yours on record" : `your last turn was ${age(now - last)} ago, ${stamp(last)}`}.`;
}
