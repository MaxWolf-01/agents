// The hypervisor takes on the code on disk by itself: once a file it runs changed, the new code loads and nothing is under
// way, pi ends as at a quit, and `hv` starts it anew in the same process, and so in the same window.

import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync, watch } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HV = fileURLToPath(new URL("../../hv", import.meta.url));
const ENTRY = fileURLToPath(new URL("live.ts", import.meta.url));
/** What npm writes as it ends: pi and memtree as they are installed. */
const INSTALLED = fileURLToPath(new URL("../node_modules/.package-lock.json", import.meta.url));
/** How long a start of the new code may take before it counts as failed. */
const TRIES_MS = 60_000;

/** The code a process runs, as it follows it. */
export interface Code {
	/** The files it is in, as they are on disk now. */
	files(): string[];
	/** Their digest as this process loaded them. */
	runs: string;
	/** Why the code on disk would not start; "" where it would. */
	fails(): Promise<string>;
	/** Has the code on disk run in this process's place once this process exits. */
	again(): void;
}

/** `entry` and every file it imports by a relative path, and those import, in turn. */
export function importedFrom(entry: string): string[] {
	const found = new Set([entry]);
	for (const file of found) for (const [, name] of read(file).matchAll(/^(?:import|export|\}).*?["'](\.{1,2}\/[^"']+)["'];?$/gm)) found.add(path.resolve(path.dirname(file), name!));
	return [...found];
}

/** What the files hold, in a few signs. */
export const digest = (files: string[]) => createHash("sha256").update(JSON.stringify(files.map((file) => [file, read(file)]))).digest("hex");

const own = () => [HV, INSTALLED, ...importedFrom(ENTRY)];
/** Taken as this module loads. pi loads an extension's imports one after another, so with this one the first (`live.ts`), a file that changes later in the start counts as changed. */
const LOADED = digest(own());

/** The hypervisor's own code. `env` is the environment it was started in, which the new code starts in too. */
export const ownCode = (env: NodeJS.ProcessEnv): Code => ({
	files: own,
	runs: LOADED,
	fails: () =>
		new Promise((resolve) => {
			// pi names an extension that does not load on stderr, and exits with 0 all the same.
			execFile(HV, ["start", "--here", "--help"], { env, timeout: TRIES_MS }, (error, _, said) => resolve(error || said.includes("Failed to load extension") ? said.trim() || String(error) : ""));
		}),
	// pi gives the terminal back before it exits.
	again: () => void process.on("exit", () => process.execve!(HV, [HV, "start", "--here"], env)),
});

/**
 * Follows `code` from now on. Once it differs on disk from what runs, holds still while it is tried, and starts, `leave`
 * is called at the first look that finds nothing under way (`free`), after `code.again`. Code that does not start goes to
 * `failed`, once, and what runs goes on. A look comes at once, with each change on disk and with each call of `look`.
 */
export function followCode(code: Code, free: () => boolean, leave: () => void, failed: (error: unknown) => void): { look(): void; stop(): void } {
	const now = () => digest(code.files());
	const { runs } = code;
	let [starts, refused] = [runs, runs];
	let [looking, again, over] = [false, false, false];
	const looks = async () => {
		const found = now();
		if (found === runs || found === refused) return;
		if (found !== starts) {
			const why = await code.fails();
			if (now() !== found) return void (again = true);
			if (why) {
				refused = found;
				return failed(new Error(`staying on the code that runs, since the one on disk does not start: ${why}`));
			}
			starts = found;
		}
		if (over || !free()) return;
		stop();
		code.again();
		leave();
	};
	const look = async () => {
		again = true;
		if (looking) return;
		looking = true;
		while (again && !over) {
			again = false;
			await looks().catch(failed);
		}
		looking = false;
	};
	const watchers = [...new Set(code.files().map((file) => path.dirname(file)))].flatMap((dir) => {
		try {
			return [watch(dir, { persistent: false }, () => void look()).on("error", failed)];
		} catch (error) {
			failed(error);
			return [];
		}
	});
	const stop = () => {
		over = true;
		for (const watcher of watchers) watcher.close();
	};
	void look();
	return { look: () => void look(), stop };
}

/** A file's text; "" where it is not there. */
function read(file: string): string {
	try {
		return readFileSync(file, "utf8");
	} catch {
		return "";
	}
}
