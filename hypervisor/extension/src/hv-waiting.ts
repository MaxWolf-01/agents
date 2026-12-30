// `hv waiting`: what waits on max, as the hypervisor reads it before it judges it (`hv judge`).

import { homedir } from "node:os";
import { type HubConfig, hubOf, open, shownItem, stamp, waiting } from "./queue.ts";
import { command } from "./said.ts";

export const USAGE = `usage: hv waiting [id]

What waits on max, in his hub's queue: the open questions and to-dos of his sessions and the things of his life with a
deadline. Without an id, everything, what is to judge first, each with its id, what an answer unblocks as the session that asks
says it, and the judgment of it, then in a line each what he put off, is done with or let go. With an id, that item whole, with
what it rests on. \`of\` is the item as it stands, which hv judge takes back.`;

/** The list, or the item `id` whole. */
export async function listed(hub: HubConfig, store: string, id: string | undefined, now: number): Promise<string> {
	const { items, away, silent } = await waiting(hub, store);
	const missing = silent.length ? [`No answer from ${silent.join(", ")}: what waits there is missing here.`] : [];
	const chosen = id === undefined ? [...items.filter((item) => open(item, now)), ...items.filter((item) => !open(item, now))] : [...items, ...away].filter((item) => item.id === id);
	const none = id === undefined ? "Nothing waits on max." : `Nothing with the id ${id} waits on max; hv waiting lists what does.`;
	const off = id === undefined ? away.map((item) => `${item.id}, off his list, ${item.away}: ${item.title}`) : [];
	return [...(chosen.length ? chosen.map((item) => `${shownItem(item, now, id !== undefined)}\n  of: ${stamp(item)}`) : [none]), ...(off.length ? [off.join("\n")] : []), ...missing].join("\n\n");
}

if (import.meta.main) await command(USAGE, (args) => args.length <= 1, ([id], store) => listed(hubOf(homedir()), store, id, Date.now()));
