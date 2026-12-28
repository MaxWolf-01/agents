// What waits on max, as a talk speaks of it: the hub's queue, in the order the hub shows it, each item as the text the
// voice is given.

import type { Item, Queue, Session } from "../queue.ts";
import { age, formatLocal } from "../time.ts";
import type { Waiting } from "./core.ts";
import { namesWork } from "./outward.ts";

/** How much of what an item rests on the voice is given. */
const RECAP = 1500;

/** An item that is due sooner than this has a reason to come up, though he put it off. */
const DUE_MS = 24 * 3_600_000;

/** The queue as a talk takes it at `now`, the most important first. `pageOf` is where a browser finds a link of an item. */
export function toTell(queue: Queue, pageOf: (href: string, peer?: string) => string, now: number): Waiting[] {
	const sessions = new Map(queue.sessions.map((session) => [session.unit, session]));
	return queue.items.toSorted((a, b) => rank(a) - rank(b) || score(b) - score(a) || (a.since ?? 0) - (b.since ?? 0)).map((item) => told(item, pageOf, now, item.asked && sessions.get(item.asked.unit)));
}

/** The hub's quadrants in its reading order, by his own placing before the judgment; what nothing placed comes last. */
function rank(item: Item): number {
	const place = item.placed ?? (item.judged && [+(item.judged.urgent >= 2), +(item.judged.important >= 2)]);
	if (!place) return 4;
	const [urgent, important] = place;
	return important ? (urgent ? 0 : 1) : urgent ? 2 : 3;
}
const score = (item: Item) => (item.judged ? item.judged.urgent + item.judged.important : 0);

function told(item: Item, pageOf: (href: string, peer?: string) => string, now: number, session?: Session): Waiting {
	const { id } = item;
	const version = `${item.version}${item.due !== undefined && item.due * 1000 < now + DUE_MS ? " due" : ""}`;
	const ago = (at: number) => `${age(now - at * 1000)} ago`;
	const minor = rank(item) === 3 || (rank(item) === 4 && item.kind === "life");
	if (namesWork(item) || namesWork(session)) return { id, version, ...(minor ? { minor } : {}), withheld: true, title: "something at work", material: "" };
	const link = item.links[0];
	const lines = [
		`Item "${item.title}"`,
		`Kind: ${{ question: "a question to him", todo: "something for him to do", life: "a thing of his own life" }[item.kind]}. From: ${item.from}.${session?.code ? ` The session's code: ${session.code}.` : ""}`,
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
