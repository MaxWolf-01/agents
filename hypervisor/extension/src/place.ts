// Where a piece of work goes: mx's `pick-model` answers the default for its kind, by what each subscription has
// left, and this tells the hypervisor where the work went and why.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { run } from "./run.ts";
import { formatLocalFromISO } from "./time.ts";

const PICK_MODEL = fileURLToPath(new URL("../../../mx/bin/pick-model", import.meta.url));
const HOSTS = fileURLToPath(new URL("../../../mx/bin/hosts", import.meta.url));
const DATA = readFileSync(new URL("../../../mx/skills/pick-model/kinds.toml", import.meta.url), "utf8");

/** The kinds of work, with what each says. */
export const KINDS = [...DATA.matchAll(/^\[kinds\.(\w+)\]\nsays = "(.*)"$/gm)].map(([, name, says]) => ({ name, says }));
/** The models the kinds name. */
export const MODELS = [...new Set([...DATA.matchAll(/ model = "([^"]+)"/g)].map(([, model]) => model))];

/** The families of models the kinds choose between. */
export const FAMILIES = [...new Set([...DATA.matchAll(/^(\w+) = \{ model/gm)].map(([, family]) => family))];

/** What a delegated task is for, as mx's `model-runs run --kind` logs it. */
export const PURPOSES = { understand: "find out how things are", make: "produce or change something", check: "judge something already made", "pass-on": "hand work or its record on" };

/** The efforts work may be given. */
export const EFFORTS = ["low", "medium", "high", "xhigh"];

/** A piece of work, by what decides where it goes. */
export interface Work {
	kind: string;
	/** The account it is on; `pick-model`'s own default if not given. */
	account?: string;
	/** The model to use in the default's place. */
	model?: string;
	/** The effort to use in the default's place. */
	effort?: string;
	/** The family of models that wrote what a review judges. */
	wrote?: string;
}

/** Where a piece of work goes: the arguments that have mx's `sessions` start it there, and where that is and why. */
export interface Place {
	args: string[];
	says: string;
}

/** What `pick-model --json` answers, as far as this reads it. */
interface Pick {
	kind: string;
	why: string;
	model: string | null;
	effort: string;
	subscription: string;
	account: string | null;
	held: string;
	wait: { hours: number; until: string } | null;
	readings: Record<string, { standing: string; why: string | null }>;
}

/** A name that `pick-model` cannot read as a flag. */
const NAME = /^[A-Za-z0-9][\w./-]*$/;

/**
 * Where `work` goes. `runs` is how it runs: in a `window`, where max can be asked, or as a `task`, where nobody can.
 * Throws where nothing can start, with why and, for work that waits, when its subscription resets.
 */
export async function place(home: string, { kind, account, model, effort, wrote }: Work, runs: "window" | "task", signal?: AbortSignal): Promise<Place> {
	const given = Object.entries({ account, model, wrote }).flatMap(([flag, name]) => (name === undefined ? [] : [`--${flag}`, name]));
	for (const name of [kind, account, model, effort, wrote]) if (name !== undefined && !NAME.test(name)) throw new Error(`"${name}" is no name pick-model takes`);
	// It exits non-zero where nothing can start, its answer still on stdout.
	const pick = parsed(await run(PICK_MODEL, [kind, "--runs", runs, ...given, "--json"], { env: { ...process.env, HOME: home }, signal, anyExit: true }));
	const standing = (which: string) => Object.entries(pick.readings).filter(([, one]) => one.standing === which);
	if (pick.wait) throw new Error(`nothing started: ${standing("full").map(([name]) => name).join(" and ")} is full, and the work waits until ${formatLocalFromISO(pick.wait.until)}, in ${pick.wait.hours} h. Tell max.`);
	if (!pick.model) throw new Error(`nothing started: ${pick.why}. Tell max.`);
	const says = [
		`${pick.model} at ${effort ?? pick.effort} effort on ${pick.subscription}, held by: ${pick.held}; ${pick.why}.`,
		...standing("unread").map(([name, { why }]) => `What ${name} has left could not be read: ${why}.`),
	].join("\n");
	return { args: ["--model", pick.model, "--effort", effort ?? pick.effort, ...(pick.account ? ["--account", pick.account] : [])], says };
}

/** What each subscription has left, a line each, or why it could not be read. */
export async function left(home: string): Promise<string> {
	return (await run(PICK_MODEL, ["--plain"], { env: { ...process.env, HOME: home } })).trimEnd();
}

/** Every worker user of max's machines: what each is for, whether it answers, and what it carries now, as `hosts view` says it. */
export async function machines(home: string, signal?: AbortSignal): Promise<string> {
	return (await run(HOSTS, ["view"], { env: { ...process.env, HOME: home }, signal })).trimEnd();
}

function parsed(said: string): Pick {
	try {
		return JSON.parse(said) as Pick;
	} catch {
		throw new Error(`pick-model: ${said.trim() || "it answered nothing"}`);
	}
}
