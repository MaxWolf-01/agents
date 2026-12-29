// What lasts from one talk to the next, in the store's `talks/`: a log of each, word for word. What he put off is the
// hub's to keep.

import { appendFileSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { type Event, type Line, start, step } from "./core.ts";
import { formatLocal } from "../time.ts";

/** A talk that is over, or was cut off. */
export interface Past {
	/** ISO times of its first line and its last. */
	from: string;
	to: string;
	lines: Pick<Line, "who" | "text">[];
	/** The version of each item he answered in it, by its id: its session may have it still open. */
	answered: Record<string, string>;
}

/** What the talks before leave a new one, and where that one leaves its own. */
export interface Memory {
	recollection: string;
	/** What he answered in the talks of the last two weeks, as `Past` has it. */
	answered: Record<string, string>;
	/** Its log. */
	file: string;
}

/** How many talks a new one remembers, and how much of them, in characters: the voice's instructions hold 16,000 tokens. */
const REMEMBERED = 3;
const RECOLLECTION = 8000;
/** How long what he answered is remembered, whose session may be at work on it still. */
const ANSWERED_MS = 14 * 24 * 3_600_000;

/** The memory of a talk that starts at `now`, whose talks are kept in `dir`. */
export function memoryOf(dir: string, now: number): Memory {
	const past = pastTalks(dir, REMEMBERED, now - ANSWERED_MS);
	return {
		recollection: recollect(past.slice(0, REMEMBERED), RECOLLECTION),
		answered: Object.assign({}, ...past.map(({ answered }) => answered).toReversed()),
		file: path.join(dir, nameOf(now)),
	};
}

/** A log of one talk, a line of JSON for each thing that happened, on disk by the time the call returns. A disk that takes none ends no talk. */
export const logTo = (file: string) => (line: object) => {
	try {
		mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
		appendFileSync(file, `${JSON.stringify(line)}\n`, { mode: 0o600 });
	} catch {}
};

const nameOf = (at: number) => `${new Date(at).toISOString().replace(/[:.]/g, "-")}.jsonl`;

/** The last `many` talks in `dir` in which he said something, and all others since `since`, the latest first. */
export function pastTalks(dir: string, many: number, since?: number): Past[] {
	const past: Past[] = [];
	for (const name of names(dir)) {
		if (past.length >= many && (since === undefined || name < nameOf(since))) break;
		const events = readFileSync(path.join(dir, name), "utf8").split("\n").flatMap(read);
		const said = events.filter(({ event }) => event.type === "heard" || event.type === "said");
		const { lines } = said.reduce((state, { at, event }) => step(state, event, Date.parse(at))[0], start(0));
		if (lines.some(({ who }) => who === "max")) past.push({ from: said[0]!.at, to: said.at(-1)!.at, lines: lines.map(({ who, text }) => ({ who, text: text.trim() })), answered: answeredIn(events.map(({ event }) => event)) });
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
/** One logged event of those a talk is remembered by; none where the line was cut off as it was written. */
function read(line: string): { at: string; event: Event }[] {
	if (!/"type":"(heard|said|waiting|sent)"/.test(line)) return [];
	try {
		const { at, event } = JSON.parse(line);
		return event ? [{ at, event }] : [];
	} catch {
		return [];
	}
}
/** What took an answer of his by the end of `events`. What he said is done, or put off, is off his list, and comes up once it is back there. */
function answeredIn(events: Event[]): Record<string, string> {
	const versions = new Map<string, string>();
	const answered = new Map<string, string>();
	for (const event of events) {
		if (event.type === "waiting") for (const { id, version } of event.items) versions.set(id, version);
		if (event.type !== "sent" || event.answer.done || event.answer.later) continue;
		const { item, takesBack } = event.answer;
		const version = versions.get(item);
		if (takesBack) answered.delete(item);
		else if (version !== undefined) answered.set(item, version);
	}
	return Object.fromEntries(answered);
}

/** `past` as it is remembered: of each talk its end, in at most `most` characters all together, the latest talk first served. */
export function recollect(past: Pick<Past, "from" | "lines">[], most: number): string {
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
