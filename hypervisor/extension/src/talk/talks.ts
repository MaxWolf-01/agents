// What lasts from one talk to the next, in the store's `talks/`: a log of each, word for word, and which items he
// answered or put off, each as it stood then.

import { mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { appendFile, mkdir } from "node:fs/promises";
import path from "node:path";
import { type Line, start, step } from "./core.ts";
import { formatLocal } from "../time.ts";

/** A talk that is over, or was cut off. */
export interface Past {
	/** ISO times of its first line and its last. */
	from: string;
	to: string;
	file: string;
	lines: Pick<Line, "who" | "text">[];
}

/** What the talks before leave a new one, and where that one leaves its own. */
export interface Memory {
	recollection: string;
	/** The version of each item he answered or put off, by its id. */
	settled: Record<string, string>;
	settle(settled: Record<string, string>): void;
	/** Its log. */
	file: string;
}

const SETTLED = "settled.json";
/** How many talks a new one remembers, and how much of them, in characters: the voice's instructions hold 16,000 tokens. */
const REMEMBERED = 3;
const RECOLLECTION = 8000;

/** The memory of a talk that starts at `now`, whose talks are kept in `dir`. */
export const memoryOf = (dir: string, now: number): Memory => ({
	recollection: recollect(pastTalks(dir, REMEMBERED), RECOLLECTION),
	settled: settledIn(dir),
	settle: (settled) => settle(dir, settled),
	file: path.join(dir, `${new Date(now).toISOString().replace(/[:.]/g, "-")}.jsonl`),
});

/** A log of one talk, a line of JSON for each thing that happened. */
export function logTo(file: string): (line: object) => void {
	let writing: Promise<unknown> = mkdir(path.dirname(file), { recursive: true, mode: 0o700 });
	return (line) => {
		writing = writing.then(() => appendFile(file, `${JSON.stringify(line)}\n`, { mode: 0o600 })).catch(() => {});
	};
}

/** The last `many` talks in `dir` in which he said something, the latest first. */
export function pastTalks(dir: string, many: number): Past[] {
	const past: Past[] = [];
	for (const name of names(dir)) {
		if (past.length === many) break;
		const file = path.join(dir, name);
		const said = readFileSync(file, "utf8").split("\n").filter((line) => /"type":"(heard|said)"/.test(line)).flatMap(read);
		const { lines } = said.reduce((state, { at, event }) => step(state, event, Date.parse(at))[0], start(0));
		if (lines.some(({ who }) => who === "max")) past.push({ from: said[0]!.at, to: said.at(-1)!.at, file, lines: lines.map(({ who, text }) => ({ who, text: text.trim() })) });
	}
	return past;
}
function names(dir: string): string[] {
	try {
		return readdirSync(dir).filter((name) => name.endsWith(".jsonl")).toSorted().toReversed();
	} catch {
		return [];
	}
}
/** One logged word; none where the line was cut off as it was written. */
function read(line: string): { at: string; event: { type: "heard" | "said"; text: string } }[] {
	try {
		const { at, event } = JSON.parse(line);
		return event?.type === "heard" || event?.type === "said" ? [{ at, event }] : [];
	} catch {
		return [];
	}
}

/** `past` as it is remembered: of each talk its end, in at most `most` characters all together, the latest talk first served. */
export function recollect(past: Past[], most: number): string {
	const texts: string[] = [];
	for (const { from, lines } of past) {
		const kept: string[] = [];
		for (const { who, text } of lines.toReversed()) {
			const line = `${who === "max" ? "max" : "you"}: ${text}`;
			if (most < line.length) break;
			most -= line.length;
			kept.unshift(line);
		}
		if (kept.length) texts.unshift(`On ${formatLocal(new Date(from))}${kept.length < lines.length ? ", its end" : ""}:\n${kept.join("\n")}`);
	}
	return texts.join("\n\n");
}

function settledIn(dir: string): Record<string, string> {
	try {
		return JSON.parse(readFileSync(path.join(dir, SETTLED), "utf8"));
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return {};
		throw error;
	}
}

/** Keeps `settled`, whole, so no reader sees half of it. */
function settle(dir: string, settled: Record<string, string>) {
	mkdirSync(dir, { recursive: true, mode: 0o700 });
	const file = path.join(dir, SETTLED);
	writeFileSync(`${file}.tmp`, `${JSON.stringify(settled, null, 2)}\n`, { mode: 0o600 });
	renameSync(`${file}.tmp`, file);
}
