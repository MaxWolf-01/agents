// How a test of node's says what it needs of its machine: a command on PATH, or another word of `hosts place`'s. It takes
// part in a `run-checks` run by the lines and variables that mx/skills/run-checks/check_needs.py describes, so a test its
// machine lacks something for runs on one that has it. The tests beside it in its file, which ask for nothing, run there again.

import { accessSync, appendFileSync, constants, readFileSync } from "node:fs";
import path from "node:path";
import type { TestContext } from "node:test";

type Env = Record<string, string | undefined>;
const REPO = path.resolve(import.meta.dirname, "../../..");

/** Whether the test may go on, as its first line asks; where it may not, it is skipped, the reason naming what is lacking. */
export function has(t: Pick<TestContext, "name" | "filePath" | "skip" | "after">, needs: string[], env: Env = process.env): boolean {
	const tell = (said: object) => void (env.CHECK_REPORT && appendFileSync(env.CHECK_REPORT, `${JSON.stringify({ test: id, ...said })}\n`));
	const id = `${path.relative(REPO, t.filePath!)}::${t.name}`;
	const only = env.CHECK_ONLY && readFileSync(env.CHECK_ONLY, "utf8").split("\n");
	if (only && !only.includes(id)) {
		t.skip("not among the tests this run is for");
		return false;
	}
	const offers = (env.CHECK_OFFERS ?? "").split(" ");
	const lacking = needs.filter((need) => !offers.includes(need) && !onPath(need, env));
	tell({ needs, here: !lacking.length });
	if (lacking.length) t.skip(`this machine does not offer ${lacking.join(", ")}`);
	else if (only) t.after(() => tell({ ran: true }));
	return !lacking.length;
}

function onPath(command: string, env: Env): boolean {
	return (env.PATH ?? "").split(path.delimiter).some((dir) => {
		try {
			accessSync(path.join(dir, command), constants.X_OK);
			return true;
		} catch {
			return false;
		}
	});
}
