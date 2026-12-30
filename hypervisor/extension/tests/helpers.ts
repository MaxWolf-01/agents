// What several test files ask of a tool's result and of the inbox.

import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { sessionOf } from "../src/config.ts";

/** A tool result's text. */
export const resultText = (result: { content: { type: string; text?: string }[] }) => result.content.map((c) => c.text ?? "").join("");

/** Where mx keeps the unread messages of the hypervisor of `store`, which it has no record of, on the machine of the user whose home is `home`; or with `read` those it has read. */
export function mailboxOf(store: string, { home = process.env.HOME!, read = false }: { home?: string; read?: boolean } = {}): string {
	return path.join(home, ".local/state/mx", read ? "mail-read" : "mail", sessionOf(store, "hv"));
}

/** Leaves the hypervisor of `store` a message sent at `at`, as `sessions tell` leaves one, with `--wake` unless it is a `letter`. */
export function tell(store: string, { from, text, at = new Date().toISOString(), letter = false }: { from: string; text: string; at?: string; letter?: boolean }, home?: string): string {
	const id = `${Date.parse(at)}000000-${randomBytes(4).toString("hex")}`;
	const dir = mailboxOf(store, { home });
	mkdirSync(dir, { recursive: true });
	const file = path.join(dir, `msg-${id}.json`);
	writeFileSync(`${file}.new`, JSON.stringify({ id, about: "", from, subject: text.slice(0, 80), body: text, at: Date.parse(at) / 1000, wake: !letter, ...(letter && { letter }) }));
	renameSync(`${file}.new`, file);
	return id;
}

/** What waits for the hypervisor of `store`, or with `read` what it has taken, oldest first: who from and what. */
export function waits(store: string, where: { home?: string; read?: boolean } = {}): string[] {
	const dir = mailboxOf(store, where);
	const names = existsSync(dir) ? readdirSync(dir).filter((name) => name.endsWith(".json")) : [];
	return names.map((name) => JSON.parse(readFileSync(path.join(dir, name), "utf8"))).sort((a, b) => (a.id < b.id ? -1 : 1)).map(({ from, body }) => `[${from}] ${body}`);
}

/**
 * Resolves once `check` holds, looking every 10 ms, or after `within` ms with whether it held.
 * The deadline ends a wait that never ends: on a disk busy with others' writes, one fsync can take seconds, and a turn makes several.
 */
export async function until(check: () => boolean | Promise<boolean>, within = 120_000): Promise<boolean> {
	for (const end = Date.now() + within; ; await sleep(10)) {
		if (await check()) return true;
		if (Date.now() > end) return false;
	}
}
