// What the hypervisor is told of time passing between its turns, as Jarvis's harness tells its agent (Jarvis's
// src/downtime.ts): each turn opens with the time now and when its last turn was, and the first after a start with when
// the hypervisor was last seen running.

import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { age, formatLocal } from "./time.ts";

/** How often a running hypervisor notes that it runs; a stop is known to within this much. */
export const ALIVE_MS = 5 * 60_000;
/** The store's files: when it was last seen running, when it was last in a turn, and the notice no turn has shown yet. */
const ALIVE = "alive";
const LAST_TURN = "last-turn";
const PENDING = "downtime-notice.txt";

/** The notice of a start: when the hypervisor was last seen running, and when it started again. */
export function downtimeNotice(lastAlive: Date | undefined, started: Date): string {
	const startedLine = `it started at ${formatLocal(started)}`;
	if (!lastAlive) return `The hypervisor has no record of when it last ran; ${startedLine}.`;
	const stoppedBy = new Date(lastAlive.getTime() + ALIVE_MS);
	return `The hypervisor was not running. It was last seen running at ${formatLocal(lastAlive)} (it notes that every ${ALIVE_MS / 60_000} minutes, so it stopped by ${formatLocal(stoppedBy)}); ${startedLine}.`;
}

/** The time in the store: when the hypervisor last ran and was last in a turn, and the downtime notice waiting for a turn. */
export function turns(store: string, clock: () => number) {
	const file = (name: string) => path.join(store, name);
	const write = (name: string, text: string) => {
		mkdirSync(store, { recursive: true });
		writeFileSync(file(name), text);
	};
	const readTime = (name: string) => {
		const at = new Date(read(file(name)).trim());
		return Number.isNaN(at.getTime()) ? undefined : at;
	};
	let noting: ReturnType<typeof setInterval> | undefined;
	return {
		/**
		 * Starts the hypervisor's run: the notice of the downtime since it last ran joins any an earlier start left unshown,
		 * and from now on, every `ALIVE_MS`, it notes that it runs. Once a process.
		 */
		started() {
			if (noting) return;
			const notice = [read(file(PENDING)).trimEnd(), downtimeNotice(readTime(ALIVE), new Date(clock()))].filter(Boolean).join("\n");
			write(PENDING, `${notice}\n`);
			const note = () => write(ALIVE, new Date(clock()).toISOString());
			note();
			noting = setInterval(note, ALIVE_MS);
			noting.unref();
		},
		/** The hypervisor is in a turn. */
		turned() {
			write(LAST_TURN, new Date(clock()).toISOString());
		},
		/** The lines a turn opens with: any downtime notice no turn has shown, then the time now and when the last turn was. */
		opening(): string {
			const now = clock();
			const last = readTime(LAST_TURN);
			const since = last ? `Your last turn was ${age(now - last.getTime())} ago, ${formatLocal(last)}.` : "No earlier turn of yours on record.";
			return [read(file(PENDING)).trimEnd(), `Now: ${formatLocal(new Date(now))}. ${since}`].filter(Boolean).join("\n");
		},
		/** A turn showed the opening: the next start no longer repeats its downtime notice. */
		shown() {
			rmSync(file(PENDING), { force: true });
		},
	};
}

/** A file's text, or nothing when it is not there. */
function read(file: string): string {
	try {
		return readFileSync(file, "utf8");
	} catch {
		return "";
	}
}

/** How long a tool runs before its result says when it finished and how long it took; a quicker one says nothing. */
export const LONG_TOOL_MS = 60_000;

/** The line a tool's result ends with when it ran from `started` to `finished` for longer than `LONG_TOOL_MS`. */
export function took(started: number, finished: number): string | undefined {
	return finished - started > LONG_TOOL_MS ? `(finished ${formatLocal(new Date(finished))}, took ${age(finished - started)})` : undefined;
}
