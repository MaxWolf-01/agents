// `hv waiting`: what waits on max, as the hypervisor reads it before it judges it (`hv judge`).

import { homedir } from "node:os";
import { matters, worded } from "./hv-matters.ts";
import { byPlace, type HubConfig, hubOf, type Item, open, SITTING, shownItem, stamp, stands, waiting } from "./queue.ts";
import { command } from "./said.ts";
import { formatLocal } from "./time.ts";

/** How much a listing shows of what is to judge: with the queue, less than the 50 KB that pi hands on of a command's output. */
const AT_ONCE = 30;

const USAGE = `usage: hv waiting [id | --left-out]

What waits on max, in his hub's queue: the open questions and to-dos of his sessions, the things of his life with a deadline,
the tickets that are proposed or have a question no session asks, and the findings of the retros that nothing has taken up.

Without an argument, in this order:
  what he said matters to him now (hv matters)
  what is to judge, at most ${AT_ONCE} at a time
  what stands in the queue, the highest first and what he skipped last
  in a line each, what he put off, let go, or is done with, and his word on that
An item comes with its id, what an answer unblocks as the session that asks says it, and its judgment. With an id, that item
whole, with what it rests on. \`of\` is the item as it stands, which hv judge takes back.

--left-out lists what is judged and the queue leaves out, the highest first, in a line each: a ticket or a finding that is not
worth more than the middle of what else waits, and whatever comes after the first ${SITTING}. What is graded important 3 is never left out.`;

/** The list, or the item `id` whole. */
export async function listed(hub: HubConfig, store: string, id: string | undefined, now: number): Promise<string> {
	const { items, away, silent, unread } = await waiting(hub, store);
	const notes = [
		...(silent.length ? [`No answer from ${silent.join(", ")}: what waits there is missing here.`] : []),
		...unread.map(({ source, read, of }) => of ? `The unfinished work set aside by ${of} cannot be read now, and is missing here.` : `lifelog's ${source} cannot be read now: ${read ? `its items here are from ${formatLocal(new Date(read * 1000))}` : "its items are missing here"}.`),
	];
	const whole = (item: Item) => `${shownItem(item, now, id !== undefined)}\n  of: ${stamp(item)}`;
	const left = items.filter((item) => !stands(item) && !open(item, now)).toSorted(byPlace);
	if (id === "--left-out") return [left.map((item) => `${item.id}, urgent ${item.judged!.urgent}, important ${item.judged!.important}: ${item.title}. ${item.judged!.why}`).join("\n") || "The queue leaves nothing out.", ...notes].join("\n\n");
	if (id !== undefined) return [[...items, ...away].filter((item) => item.id === id).map(whole)[0] ?? `Nothing with the id ${id} waits on max; hv waiting lists what does.`, ...notes].join("\n\n");

	const toJudge = items.filter((item) => open(item, now));
	const standing = items.filter((item) => stands(item) && !open(item, now)).toSorted(byPlace);
	const words = matters(store).map(worded);
	return [
		...(words.length ? [`What max said matters to him now, the latest first:\n${words.join("\n")}`] : []),
		...toJudge.slice(0, AT_ONCE).map(whole),
		...(toJudge.length > AT_ONCE ? [`${toJudge.length - AT_ONCE} more are to judge. Once these are judged, hv waiting shows the next.`] : []),
		...standing.map(whole),
		...(items.length ? [] : ["Nothing waits on max."]),
		...(away.length ? [away.map((item) => `${item.id}, off his list, ${item.away}: ${item.title}`).join("\n")] : []),
		...(left.length ? [`The queue leaves out ${left.length}; hv waiting --left-out lists them.`] : []),
		...notes,
	].join("\n\n");
}

if (import.meta.main) await command(USAGE, (args) => args.length <= 1, ([id], store) => listed(hubOf(homedir()), store, id, Date.now()));
