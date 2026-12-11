// What the hypervisor is told of time passing between its turns, as Jarvis's harness tells its agent (Jarvis's
// src/downtime.ts): each turn opens with the time now and when its last turn was, and the first after a start with when
// the hypervisor was last seen running. And how long each tool took, which no tool of its own says.

import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { age, formatLocal } from "./time.ts";

/** How often a running hypervisor notes that it runs; a stop is known to within this much. */
const ALIVE_MS = 5 * 60_000;
/** The store's files: when it was last seen running, when it was last in a turn, and the notice no turn has shown yet. */
const ALIVE = "alive";
const LAST_TURN = "last-turn";
const PENDING = "downtime-notice.txt";

/** The notice of a start: when the hypervisor was last seen running, and when it started again. */
function downtimeNotice(lastAlive: Date | undefined, started: Date): string {
	const startedLine = `it started at ${formatLocal(started)}`;
	if (!lastAlive) return `The hypervisor has no record of when it last ran; ${startedLine}.`;
	const stoppedBy = new Date(lastAlive.getTime() + ALIVE_MS);
	return `The hypervisor was not running. It was last seen running at ${formatLocal(lastAlive)} (it notes that every ${ALIVE_MS / 60_000} minutes, so it stopped by ${formatLocal(stoppedBy)}); ${startedLine}.`;
}

/**
 * The time in the store: when the hypervisor last ran and was last in a turn, and the downtime notice waiting for a turn.
 * A write that fails goes to `failed`, and the turn goes on without it.
 */
export function turns(store: string, clock: () => number, failed: (error: unknown) => void) {
	const file = (name: string) => path.join(store, name);
	const write = (name: string, text: string) => {
		try {
			mkdirSync(store, { recursive: true });
			writeFileSync(file(name), text);
		} catch (error) {
			failed(error);
		}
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
			try {
				rmSync(file(PENDING), { force: true });
			} catch (error) {
				failed(error);
			}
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

/** The line a tool's result ends with when it ran from `started` to `finished`: below a minute in seconds, else as an age. */
export function took(started: number, finished: number): string {
	const ms = finished - started;
	return `(finished ${formatLocal(new Date(finished))}, took ${ms < 60_000 ? `${(Math.max(0, ms) / 1000).toFixed(1)}s` : age(ms)})`;
}
