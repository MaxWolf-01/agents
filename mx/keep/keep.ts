/** `keep` for TypeScript, by its command: what it does and promises is in `keep --help`. */
import { spawnSync } from "node:child_process";
import path from "node:path";

/** A step was cut off in its middle, and nobody knows whether it happened. */
export class CutOff extends Error {}

const KEEP = path.join(import.meta.dirname, "../bin/keep");

function keep(...args: string[]): string {
	const { status, stdout, stderr, error } = spawnSync(KEEP, args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
	if (status === 3) throw new CutOff(stderr.trim());
	if (error || status) throw error ?? new Error(stderr.trim());
	return stdout;
}

/** Whether it is new. `due` is in seconds from now. */
export function put(name: string, { about = null, due, go }: { about?: unknown; due?: number; go?: string[] } = {}): boolean {
	const quoted = go?.map((word) => `'${word.replaceAll("'", `'\\''`)}'`).join(" ");
	return keep("put", name, "--about", JSON.stringify(about), ...(due === undefined ? [] : ["--due", String(due)]), ...(quoted ? ["--go", quoted] : [])).trim() === "new";
}

export const done = (name: string) => void keep("done", name);
export const unfinished = (prefix = "") => JSON.parse(keep("list", prefix, "--json")) as { name: string; stands: string; about: unknown }[];

/** The work that `keep go` runs this program for. */
export function hold<About>(name: string) {
	return {
		about: JSON.parse(process.env.KEEP_ABOUT ?? "null") as About,
		/** What `run` gives, called once. After a cut it is called again with `again`, `seen` says what it gave or undefined where it has not happened, and without either `CutOff` is thrown. `files` are those that `run` writes. */
		step<Gave>(step: string, run: () => Gave, { again = false, seen, files = [] }: { again?: boolean; seen?: () => Gave | undefined; files?: string[] } = {}): Gave {
			const half = (...flags: string[]) => keep("step", name, step, ...flags);
			const ends = (gave: Gave) => (half("--gave", JSON.stringify(gave ?? null), ...files.flatMap((file) => ["--file", file])), gave);
			try {
				const { finished, gave } = JSON.parse(half("--begin", ...(again ? ["--again"] : [])));
				if (finished) return JSON.parse(gave);
			} catch (error) {
				if (!(error instanceof CutOff && seen)) throw error;
				const gave = seen();
				if (gave !== undefined) return ends(gave);
			}
			let gave: Gave;
			try {
				gave = run();
			} catch (error) {
				if (!(error instanceof CutOff)) half("--failed");
				throw error;
			}
			return ends(gave);
		},
	};
}
