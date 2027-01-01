// What waits for the hypervisor in its mailbox (mx/adapters/pi/inbox.ts), as the hypervisor and its memory read it.

import { randomBytes } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, renameSync, watch } from "node:fs";
import path from "node:path";
import { leave, type Message, senderOf, sentAt } from "../../../mx/adapters/pi/inbox.ts";
import { age, formatLocal } from "./time.ts";

/** How a message names the skill its turn goes by (`skills.ts`). `bin/drain` and `hv` word theirs so too. */
export const by = (skill: string) => `by your skill ${skill}`;

/** The sender of each message that asks for a ranking of what waits on max; `hv rank` names it so too. */
export const ASKS_RANKING = "what waits on max";

/** A message as the hypervisor gets it, and as memory keeps it. */
export const delivered = (message: Message) => `[${senderOf(message) || message.from || "mx"}] (sent ${formatLocal(sentAt(message))}) ${message.body}`;

/** While letters wait: per sender, how many, how many bytes, how old at `now`. Never their text. */
export function statusLine(letters: Message[], now = Date.now()): string | undefined {
	if (!letters.length) return undefined;
	const listed = [...Map.groupBy(letters, (letter) => letter.from)].map(([from, all]) => {
		const bytes = all.reduce((sum, { body }) => sum + Buffer.byteLength(body), 0);
		const ages = [all[0]!, all.at(-1)!].map((letter) => age(now - sentAt(letter).getTime()));
		return `${from} ${all.length} ${all.length === 1 ? "message" : "messages"}, ${bytes < 1000 ? `${bytes} B` : `${(bytes / 1000).toFixed(1)} kB`}, ${ages[0] === ages[1] ? ages[0] : `${ages[0]} to ${ages[1]}`} old`;
	});
	return `Unread in your inbox: ${listed.join("; ")}. \`sessions inbox\` opens them.`;
}

/**
 * Moves what waits in the inbox `store` had of its own, before the hypervisor was a session of mx's, to the mailbox of `session`,
 * now and as more comes, until the function it returns is called. `hv tell` still leaves a message there while mx has no
 * record of the hypervisor: beside one that an older version runs, and until a first start has its record.
 */
export function emptiesOldInbox(store: string, session: string, failed: (error: unknown) => void, left = leave): () => void {
	const old = path.join(store, "inbox");
	mkdirSync(path.join(old, "read"), { recursive: true });
	const look = () => {
		try {
			moves(old, session, left);
		} catch (error) {
			failed(error);
		}
	};
	const watcher = watch(old, { persistent: false }, look);
	look();
	return () => watcher.close();
}

function moves(old: string, session: string, left: typeof leave): void {
	const names = readdirSync(old).filter((name) => name.endsWith(".json") && !name.startsWith(".")).sort();
	for (const [n, name] of names.entries()) {
		const told = parsed(readFileSync(path.join(old, name), "utf8"));
		if (told) {
			const at = Date.parse(told.at) || Date.now();
			// Those of one millisecond keep their order.
			const id = `${BigInt(at) * 1_000_000n + BigInt(n)}-${randomBytes(4).toString("hex")}`;
			left(session, { id, from: told.from, subject: told.text.trim().split("\n")[0]!.slice(0, 80), body: told.text, at: at / 1000, wake: told.ping === true, ...(!told.ping && { letter: true }) });
		}
		renameSync(path.join(old, name), path.join(old, "read", name));
	}
}

/** A message as the store's own inbox kept it. */
export interface Told {
	at: string;
	from: string;
	text: string;
	ping?: boolean;
}

export function parsed(text: string): Told | undefined {
	try {
		const { at, from, text: said, ping } = JSON.parse(text);
		return typeof said === "string" ? { at: String(at), from: String(from), text: said, ping: ping === true } : undefined;
	} catch {
		return undefined;
	}
}
