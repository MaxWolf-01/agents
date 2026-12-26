// What waits on max, as a talk speaks of it: the hub's queue, in the order the hub shows it, each item as the text the
// voice is given.

import type { Item, Queue } from "../queue.ts";
import type { Waiting } from "./core.ts";
import { namesWork } from "./outward.ts";

/** How much of what an item rests on the voice is given. */
const RECAP = 1500;

/** The queue as a talk takes it, the most important first. `pageOf` is where a browser finds a link of an item. */
export function toTell(queue: Queue, pageOf: (href: string, peer?: string) => string): Waiting[] {
	return queue.items.toSorted((a, b) => rank(a) - rank(b) || score(b) - score(a) || (a.since ?? 0) - (b.since ?? 0)).map((item) => told(item, pageOf));
}

/** The hub's quadrants in its reading order, by his own placing before the judgment; what nothing placed comes last. */
function rank(item: Item): number {
	const place = item.placed ?? (item.judged && [+(item.judged.urgent >= 2), +(item.judged.important >= 2)]);
	if (!place) return 4;
	const [urgent, important] = place;
	return important ? (urgent ? 0 : 1) : urgent ? 2 : 3;
}
const score = (item: Item) => (item.judged ? item.judged.urgent + item.judged.important : 0);

function told(item: Item, pageOf: (href: string, peer?: string) => string): Waiting {
	const { id, version } = item;
	const minor = rank(item) === 3 || (rank(item) === 4 && item.kind === "life");
	if (namesWork(item)) return { id, version, ...(minor ? { minor } : {}), withheld: true, title: "something at work", material: "Something at work waits on him. That is all there is to tell: it is not for this talk, and he finds it in his hub." };
	const link = item.links[0];
	const lines = [
		`Item "${item.title}"`,
		`Kind: ${{ question: "a question to him", todo: "something for him to do", life: "a thing of his own life" }[item.kind]}. From: ${item.from}.`,
		item.detail,
		item.recap && `What it rests on: ${item.recap.length > RECAP ? `${item.recap.slice(0, RECAP)}…` : item.recap}`,
		item.options.length && `Options: ${item.options.join(" ")}`,
		item.unblocks && `His answer sets going: ${item.unblocks}`,
		item.judged && `Why it is where it is in his queue: ${item.judged.why}`,
		link && `Its page: "${link.text}"`,
	];
	return { id, version, title: item.title, material: lines.filter(Boolean).join("\n"), ...(minor ? { minor } : {}), ...(link ? { page: { href: pageOf(link.href, item.asked?.peer), text: link.text } } : {}) };
}
