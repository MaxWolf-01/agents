// Whom his words are for, where the quick reading is not sure of it (`decide.ts`): put to the mind with all that waits
// on him. It points at one of what waits and at a line of his by their numbers, so what goes out is what he said.

import { HIMSELF, HYPERVISOR, itemOf, left, type Place, type Placing, type State } from "./core.ts";

/** How many of the talk's last lines the mind is given beside those it is asked about. */
const LINES = 16;
/** How much of each item it is given. */
const GLIMPSE = 700;

/** What to ask the mind about `placing`, and what its answer says. */
export function questionOf(state: State, { answer, from, to, asked }: Placing): { question: string; read(said: string): Place } {
	const waits = left(state);
	const items = [...waits, ...[...state.answered, ...state.items].filter(({ id }, i, all) => !waits.some((item) => item.id === id) && all.findIndex((item) => item.id === id) === i)];
	const guess = answer.item === HYPERVISOR.id ? undefined : itemOf(state, answer.item);
	const his = state.lines.filter((line) => line.who === "max" && line.n >= from && line.n <= to && !state.asides.includes(line.n));
	const said = state.lines.filter(({ n }) => n >= from || n > state.lines.length - LINES);
	const question = [
		`What max may speak of, by number:\n${items.map((item, i) => `${i + 1}. ${item.title}${item.id === state.current ? " (brought up last)" : waits.includes(item) ? "" : " (answered already; he may add to it)"}\n${item.material.slice(0, GLIMPSE)}`).join("\n\n") || "Nothing waits on him."}`,
		`The talk, its lines numbered; a transcription wrote them, so some words are misheard:\n${said.map(({ n, who, text }) => `${n} ${who === "max" ? "max" : "the voice"}: ${text.trim()}`).join("\n")}`,
		`Whom are max's lines ${his.map(({ n }) => n).join(", ")} for? They go there word for word.${guess ? ` A quick reading took them for "${guess.title}", and is not sure.` : ""}${asked ? " He was asked, and his last lines say it." : ""}`,
		`Answer with one line of JSON and nothing else: {"to": …, "from": …, "settled": …}
- "to": the number of the thing that his words answer, decide, or say something about, where they fit that one and no other. What the voice brought up last is not what he means unless his words fit it. "hypervisor" where they are for you: an idea, a plan, an order, thinking aloud, what he thinks of the voice or of how you two talk, or word on something that is not on the list. "himself" where they are for nobody: he speaks to somebody else in the room, or mutters what he chooses or presses at his computer, such as a window, a setting or a device, which nothing on the list and nothing the voice said is about; a "no" or "yes" in it answers nobody. "unknown" where two of the list fit about as well, or his words name something only by "that" or "those" and nothing says what: he is then asked.
- "from": the number of his line at which what he says to that one begins. What he said before it, about something else, goes to you.
- "settled": true where he says that it is done, shipped, merged or under way already, so that nothing more is wanted of anybody; false where he wants anything done.
Look something up only where one call settles whom he means: he waits.`,
	].join("\n\n");
	return {
		question,
		read(said) {
			const { to, from, settled } = JSON.parse(/\{[^{}]*\}/.exec(said)?.[0] ?? "{}") as { to?: unknown; from?: unknown; settled?: unknown };
			const id = to === "hypervisor" ? HYPERVISOR.id : to === "himself" ? HIMSELF : items[Number(to) - 1]?.id;
			return { ...(id === undefined ? {} : { to: id }), ...(his.some(({ n }) => n === Number(from)) ? { from: Number(from) } : {}), ...(settled === true ? { done: true } : {}) };
		},
	};
}
