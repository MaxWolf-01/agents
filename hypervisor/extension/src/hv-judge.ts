// `hv judge`: the hypervisor places what waits on max in his hub's queue.

import { homedir } from "node:os";
import { type Given, type HubConfig, hubOf, judge, open, waiting } from "./queue.ts";
import { command, said } from "./said.ts";

export const USAGE = `usage: hv judge < judgments.json

Places things that wait on max in his hub's queue, which shows them in the order the grades give, each with its why and its
step. A judgment replaces the item's earlier one. Prints what is still to judge, and what was not taken since it changed after
hv waiting showed it. The judgments, on stdin:

    [{"id": "str", "of": "str", "urgent": 0-3, "important": 0-3, "why": "str", "step": "str"}]

  id, of      as hv waiting gives them
  urgent      how much is lost by his answering later: 0 not at all, 1 a little, 2 much, 3 most
  important   how much his answer is worth, likewise
  why         one line max reads: why it sits where it does, from facts he can check
  step        one line max reads: the first thing he does for it, done in a few minutes

Example:

    hv judge <<'EOF'
    [{"id": "3f2a…/Q1", "of": "9c1e55d0", "urgent": 2, "important": 3, "why": "Frees the notice, 30 minutes.", "step": "Read the two options."}]
    EOF`;

/** The judgments a text holds; throws with what is wrong with it. */
export function read(text: string): Given[] {
	let given: unknown;
	try {
		given = JSON.parse(text);
	} catch (error) {
		throw new Error(`the judgments are no JSON: ${(error as Error).message}`);
	}
	if (!Array.isArray(given) || !given.length) throw new Error("the judgments are a JSON list, with one or more in it");
	const line = (value: unknown) => typeof value === "string" && value.trim() !== "";
	const grade = (value: unknown) => [0, 1, 2, 3].includes(value as number);
	for (const [n, one] of given.entries()) {
		const wrong = Object.entries({ id: line, of: line, urgent: grade, important: grade, why: line, step: line }).filter(([field, fits]) => !fits(one?.[field])).map(([field]) => field);
		if (wrong.length) throw new Error(`nothing is judged: judgment ${n + 1} (${one?.id}) lacks a fitting ${wrong.join(", ")}; hv judge --help says what each is`);
	}
	return given;
}

/** Judges, and says what became of it. */
export async function judged(hub: HubConfig, store: string, given: Given[], now: number): Promise<string> {
	const queue = await waiting(hub, store);
	const { gone, changed } = judge(store, queue, given, now);
	const taken = new Set(given.map(({ id }) => id).filter((id) => !gone.includes(id) && !changed.includes(id)));
	const left = queue.items.filter((item) => open(item, now) && !taken.has(item.id)).map((item) => item.id);
	return [
		`Judged ${taken.size}.`,
		...(gone.length ? [`These wait no longer: ${gone.join(", ")}.`] : []),
		...(changed.length ? [`These are not as you read them, so read them with hv waiting first: ${changed.join(", ")}.`] : []),
		left.length ? `Still to judge: ${left.join(", ")}.` : "Everything that waits is judged.",
	].join(" ");
}

if (import.meta.main) await command(USAGE, (args) => !args.length, async (_, store) => judged(hubOf(homedir()), store, read(await said([])), Date.now()));
