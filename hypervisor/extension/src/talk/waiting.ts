// What waits on max, as a talk speaks of it: the hub's queue, in the order the hub shows it, each item as the text the
// voice is given.

import { byPlace, type Item, type Queue, quadrant, type Session, stands } from "../queue.ts";
import { age, formatLocal } from "../time.ts";
import type { Waiting } from "./core.ts";

/** How much of what an item rests on the voice is given. */
const RECAP = 1500;

/** The queue as a talk takes it at `now`, the most important first and what he skipped last. `pageOf` is where a browser finds a link of an item. */
export function toTell(queue: Queue, pageOf: (href: string, peer?: string) => string, now: number): Waiting[] {
	const sessions = new Map(queue.sessions.map((session) => [session.unit, session]));
	return queue.items.filter(stands).toSorted(byPlace).map((item) => told(item, pageOf, now, item.asked && sessions.get(item.asked.unit)));
}

function told(item: Item, pageOf: (href: string, peer?: string) => string, now: number, session?: Session): Waiting {
	const { id, version } = item;
	const ago = (at: number) => `${age(now - at * 1000)} ago`;
	const minor = quadrant(item) === 3 || (quadrant(item) === 4 && item.kind === "life");
	const link = item.links[0];
	const lines = [
		`Item "${item.title}"`,
		`Kind: ${{ question: "a question to him", todo: "something for him to do", life: "a thing of his own life", ticket: "a ticket of his work that waits on his word", finding: "something the review of his agents' work found, for him to take up or not" }[item.kind]}. From: ${item.from}.${session?.code ? ` The session's code: ${session.code}.` : ""}`,
		item.since && `As it was when it was written, ${ago(item.since)}:`,
		item.detail,
		item.recap && `What it rests on: ${item.recap.length > RECAP ? `${item.recap.slice(0, RECAP)}…` : item.recap}`,
		item.options.length && `Options: ${item.options.join(" ")}`,
		item.unblocks && `His answer sets going: ${item.unblocks}`,
		item.judged && `Why it is where it is in his queue: ${item.judged.why}`,
		item.due !== undefined && `Due ${formatLocal(new Date(item.due * 1000))}.`,
		session?.said && `What its session said last, ${ago(session.last)}: ${session.said}`,
		link && `Its page: "${link.text}"`,
	];
	return { id, version, title: item.title, material: lines.filter(Boolean).join("\n"), ...(minor ? { minor } : {}), ...(session?.code ? { code: session.code } : {}), ...(link ? { page: { href: pageOf(link.href, item.asked?.peer), text: link.text } } : {}) };
}
