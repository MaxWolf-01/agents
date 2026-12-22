// Where a piece of work goes: mx's `pick-model` decides it, by what each model is good at and what each subscription
// has left, and this tells the hypervisor what it decided and why.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { run } from "./run.ts";
import { formatLocalFromISO } from "./time.ts";

const PICK_MODEL = fileURLToPath(new URL("../../../mx/bin/pick-model", import.meta.url));
const DATA = readFileSync(new URL("../../../mx/skills/pick-model/kinds.toml", import.meta.url), "utf8");

/** The kinds of work, in the order to try them, with what each says. */
export const KINDS = [...DATA.matchAll(/^\[kinds\.(\w+)\]\nsays = "(.*)"$/gm)].map(([, name, says]) => ({ name, says }));
/** The models the kinds name. */
export const MODELS = [...new Set([...DATA.matchAll(/ model = "([^"]+)"/g)].map(([, model]) => model))];

/** The families of models the kinds choose between. */
export const FAMILIES = [...new Set([...DATA.matchAll(/^(\w+) = \{ model/gm)].map(([, family]) => family))];

/** A piece of work, by what decides where it goes. */
export interface Work {
	kind: string;
	/** The account it is on; `pick-model`'s own default if not given. */
	account?: string;
	/** The model max named for it. */
	model?: string;
	/** The family of models that wrote what a review judges. */
	wrote?: string;
	/** The subscription of the usage drain it is part of. */
	drain?: string;
}

/** Where a piece of work goes: the arguments that have mx's `sessions` start it there, and where that is and why. */
export interface Place {
	args: string[];
	says: string;
}

/** What `pick-model --json` answers, as far as this reads it. */
interface Pick {
	kind: string;
	rule: string;
	says: string;
	model: string | null;
	effort: string;
	subscription: string;
	account: string | null;
	held: string;
	instead: string | null;
	wait: { hours: number; until: string } | null;
	refused: string | null;
	readings: Record<string, { standing: string; why: string | null }>;
}

/** A name that `pick-model` cannot read as a flag. */
const NAME = /^[A-Za-z0-9][\w./-]*$/;

/**
 * Where `work` goes. `runs` is how it runs: in a `window`, where max can be asked, or as a `task`, where nobody can.
 * Throws where nothing can start, with why and, for work that waits, when its subscription resets.
 */
export async function place(home: string, { kind, account, model, wrote, drain }: Work, runs: "window" | "task", signal?: AbortSignal): Promise<Place> {
	const given = Object.entries({ account, model, wrote, drain }).flatMap(([flag, name]) => (name === undefined ? [] : [`--${flag}`, name]));
	for (const name of [kind, account, model, wrote, drain]) if (name !== undefined && !NAME.test(name)) throw new Error(`"${name}" is no name pick-model takes`);
	// It exits non-zero where nothing can start, its answer still on stdout.
	const pick = parsed(await run(PICK_MODEL, [kind, "--runs", runs, ...given, "--json"], { env: { ...process.env, HOME: home }, signal, anyExit: true }));
	const standing = (which: string) => Object.entries(pick.readings).filter(([, one]) => one.standing === which);
	const rule = `Rule ${pick.rule}: ${pick.says}`;
	if (pick.wait) throw new Error(`nothing started: ${standing("full").map(([name]) => name).join(" and ")} is full, and the work waits until ${formatLocalFromISO(pick.wait.until)}, in ${pick.wait.hours} h. ${rule} Tell max.`);
	if (!pick.model) throw new Error(`nothing started: ${pick.refused}. ${rule} Tell max.`);
	const says = [
		`${pick.model} at ${pick.effort} effort on ${pick.subscription}, held by: ${pick.held}. ${rule}`,
		...(pick.instead ? [`It stands in for ${pick.instead}, the better one at ${pick.kind}: tell max.`] : []),
		...standing("unread").map(([name, { why }]) => `What ${name} has left could not be read: ${why}.`),
	].join("\n");
	return { args: ["--model", pick.model, "--effort", pick.effort, ...(pick.account ? ["--account", pick.account] : [])], says };
}

/** What each subscription has left, a line each, or why it could not be read. */
export async function left(home: string): Promise<string> {
	return (await run(PICK_MODEL, ["--plain"], { env: { ...process.env, HOME: home } })).trimEnd();
}

function parsed(said: string): Pick {
	try {
		return JSON.parse(said) as Pick;
	} catch {
		throw new Error(`pick-model: ${said.trim() || "it answered nothing"}`);
	}
}
