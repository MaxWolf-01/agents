// The drain's plan, which the hypervisor writes through `bin/drain`.

import { fileURLToPath } from "node:url";
import { run } from "./run.ts";

const DRAIN = fileURLToPath(new URL("../../../bin/drain", import.meta.url));

/** A budget's jobs, best first. */
export interface Jobs {
	budget: string;
	jobs: { job: string; items?: number }[];
}

/** What the drain does, as `drain status` says it. */
export const drainStatus = (home: string, signal?: AbortSignal) => run(DRAIN, ["status"], { env: { ...process.env, HOME: home }, signal });

/** Replaces the drain's plan; `drain` refuses one that names no budget or job of its own. */
export async function writePlan(home: string, plan: Jobs[], why: string, signal?: AbortSignal): Promise<void> {
	const named = plan.map(({ budget }) => budget);
	const twice = named.find((budget, i) => named.indexOf(budget) !== i);
	if (twice !== undefined) throw new Error(`the plan names ${twice} twice`);
	const asked = JSON.stringify(Object.fromEntries(plan.map(({ budget, jobs }) => [budget, jobs])));
	await run(DRAIN, ["plan", asked, "--who=hypervisor", `--why=${why}`], { env: { ...process.env, HOME: home }, signal });
}
