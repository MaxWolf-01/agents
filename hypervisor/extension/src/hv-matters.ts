// `hv matters`: what max said matters to him now, in his words, which every ranking reads (`hv waiting` opens with them).

import { homedir } from "node:os";
import path from "node:path";
import { typed } from "./inputs.ts";
import { shown } from "./paths.ts";
import { kept, replace } from "./queue.ts";
import { command, said } from "./said.ts";
import { pastTalks } from "./talk/talks.ts";
import { formatLocal } from "./time.ts";

const USAGE = `usage: hv matters
       hv matters keep [--told-by WHO] < words
       hv matters drop <n>

What max said matters to him now, dated and in his own words. hv waiting opens with it. Without a command, all that is kept,
the latest first, each with its number.

keep   keeps the words on stdin, dated by when he said them. They are refused unless one of his messages to the hypervisor or
       a talk by voice holds them, word for word; signs and capitals may differ.
       --told-by WHO  he said them elsewhere, and WHO passed them on: they are kept as WHO has them, dated now
drop   lets go of the words with that number

Example:

    hv matters keep <<'EOF'
    this week it's all about the thesis, everything else can wait
    EOF`;

/** Words of max's that say what matters now. */
export interface Words {
	n: number;
	/** When he said them, or they were passed on. */
	at: string;
	words: string;
	/** The file that holds them, or who passed them on. */
	from: string;
}

const FILE = "matters.json";
/** How many of his latest messages and talks are searched for what he is to have said. */
const SEARCHED = 500;

/** What is kept, the latest first. */
export const matters = (store: string): Words[] => (kept<{ words?: Words[] }>(store, FILE).words ?? []).toSorted((a, b) => Date.parse(b.at) - Date.parse(a.at) || b.n - a.n);

export const worded = ({ n, at, words, from }: Words) => `${n}. ${formatLocal(new Date(at))} (${from}): "${words}"`;

/** Keeps `words`, which `home`'s messages or the store's talks hold, or `toldBy` passed on. */
export function keep(home: string, store: string, words: string, toldBy: string | undefined, now: number): Words {
	const bare = words.replace(/\s+/g, " ").trim();
	if (!plain(bare)) throw new Error("no words on stdin; hv matters --help");
	const found = toldBy ? { at: new Date(now).toISOString(), from: `passed on by ${toldBy}` } : whereSaid(home, store, bare);
	if (!found) throw new Error("max said that in none of his latest messages and talks. Give his own words; with --told-by, those another passed on");
	const all = matters(store);
	const one = { n: Math.max(0, ...all.map(({ n }) => n)) + 1, words: bare, ...found };
	replace(store, FILE, { words: [one, ...all] });
	return one;
}

export function drop(store: string, n: number): Words {
	const all = matters(store);
	const one = all.find((words) => words.n === n);
	if (!one) throw new Error(`nothing is kept as ${n}; hv matters lists what is`);
	replace(store, FILE, { words: all.filter((words) => words !== one) });
	return one;
}

/** His words without what a transcription or a quotation may write another way. */
const plain = (text: string) => ` ${text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim()} `.replace(/^ {2}$/, "");

/** When and where he last said `words`, typed or in a talk. */
function whereSaid(home: string, store: string, words: string): Pick<Words, "at" | "from"> | undefined {
	const talks = pastTalks(path.join(store, "talks"), SEARCHED).map(({ from, lines }) => ({ at: from, from: "in a talk by voice", text: lines.filter(({ who }) => who === "max").map(({ text }) => text).join(" ") }));
	const messages = typed(home, SEARCHED).map(({ at, file, text }) => ({ at, from: shown(home, file), text }));
	const said = [...talks, ...messages].filter(({ text }) => plain(text).includes(plain(words))).toSorted((a, b) => Date.parse(b.at) - Date.parse(a.at))[0];
	return said && { at: said.at, from: said.from };
}

/** What the command given does, and says. */
export async function ran(args: string[], home: string, store: string, words: () => Promise<string>, now: number): Promise<string> {
	const [does, ...rest] = args;
	if (does === "keep") return `Kept: ${worded(keep(home, store, await words(), rest[1], now))}\nJudge again what it moves: \`hv waiting\` lists the queue, \`hv waiting --left-out\` what the queue leaves out.`;
	if (does === "drop") return `Let go of: ${worded(drop(store, Number(rest[0])))}\nJudge again what quotes it: \`hv waiting\` and \`hv waiting --left-out\` show each why.`;
	return matters(store).map(worded).join("\n") || "Nothing is kept of what max said matters now.";
}

/** Whether these are arguments `ran` takes. */
export const takes = ([does, ...rest]: string[]) => (does === undefined ? true : does === "keep" ? !rest.length || (rest.length === 2 && rest[0] === "--told-by" && rest[1]!.trim() !== "") : does === "drop" && rest.length === 1 && /^\d+$/.test(rest[0]!));

if (import.meta.main) await command(USAGE, takes, (args, store) => ran(args, process.env.HV_HOME ?? homedir(), store, () => said([]), Date.now()));
