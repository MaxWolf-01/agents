// What several test files ask of a tool's result and of the inbox.

import { randomBytes } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { sessionOf } from "../src/config.ts";

/** A tool result's text. */
export const resultText = (result: { content: { type: string; text?: string }[] }) => result.content.map((c) => c.text ?? "").join("");

/** Where mx keeps the messages of the sessions of the user whose home is `home`. */
export function inboxOf(home = process.env.HOME!): string {
	const dir = path.join(home, ".local/state/mx/pi-inbox");
	mkdirSync(path.join(dir, "read"), { recursive: true });
	return dir;
}

/** Leaves the hypervisor of `store` a message sent at `at`, as `sessions tell` leaves one, with `--wake` unless it is a `letter`. */
export function tell(store: string, { from, text, at = new Date().toISOString(), letter = false }: { from: string; text: string; at?: string; letter?: boolean }, home?: string): string {
	const id = `${Date.parse(at)}000000-${randomBytes(4).toString("hex")}`;
	const file = path.join(inboxOf(home), `${sessionOf(store, "hv")}@0@0@${id}.json`);
	writeFileSync(`${file}.new`, JSON.stringify({ id, from, subject: text.slice(0, 80), body: text, ...(letter && { wake: false }) }));
	renameSync(`${file}.new`, file);
	return id;
}

/** What waits for the hypervisor of `store`, or with `read` what it has taken, oldest first: who from and what. */
export function waits(store: string, { home, read = false }: { home?: string; read?: boolean } = {}): string[] {
	const dir = path.join(inboxOf(home), read ? "read" : "");
	const mine = readdirSync(dir).filter((name) => name.startsWith(`${sessionOf(store, "hv")}@`) && name.endsWith(".json"));
	return mine.map((name) => JSON.parse(readFileSync(path.join(dir, name), "utf8"))).sort((a, b) => (a.id < b.id ? -1 : 1)).map(({ from, body }) => `[${from}] ${body}`);
}

/** Resolves once `check` holds, looking every 10 ms, or after `within` ms with whether it held. */
export async function until(check: () => boolean | Promise<boolean>, within = 5000): Promise<boolean> {
	for (const end = Date.now() + within; ; await sleep(10)) {
		if (await check()) return true;
		if (Date.now() > end) return false;
	}
}
