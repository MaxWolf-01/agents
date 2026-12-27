// the-hypervisor-is-talked-to-by-voice at the talk's core: P1, that an answer is what he said; P2, that one a revert does
// not undo waits for his yes to what the voice said back; P5, that he is told what did not arrive, and nothing as
// arrived that did not. A talk is run against a world that hears, decides, delivers, refuses and hangs up in any order.
// Each word said in it is said once, so where a word of an answer comes from can be told from the word.

import assert from "node:assert/strict";
import { test } from "node:test";
import fc from "fast-check";
import { type Answer, type Decision, due, type Effect, type Event, itemOf, start, type State, step, type Waiting } from "../../src/talk/core.ts";

const ITEMS: Waiting[] = ["merge", "release", "colour", "work"].map((id) => ({ id, version: "1", title: `the ${id} question`, material: `about ${id}`, ...(id === "work" ? { withheld: true } : {}), ...(id === "colour" ? { minor: true } : {}) }));

const decision = fc.record({
	answers: fc.boolean(),
	aside: fc.boolean(),
	lasting: fc.boolean(),
	saidBack: fc.boolean(),
	wants: fc.constantFrom("nothing", "nothing", "next", "later", "show", "ask", "end" as const),
	item: fc.constantFrom(undefined, "merge", "release", "colour", "work"),
	word: fc.constantFrom(undefined, "yes", "yes", "no" as const),
	back: fc.nat(6),
}) as fc.Arbitrary<Omit<Decision, "from"> & { back: number }>;
const move = fc.oneof(
	{ weight: 6, arbitrary: fc.record({ do: fc.constant("he speaks" as const) }) },
	{ weight: 4, arbitrary: fc.record({ do: fc.constant("it speaks" as const) }) },
	{ weight: 8, arbitrary: fc.record({ do: fc.constant("time passes" as const), ms: fc.constantFrom(100, 1000, 3000, 25_000) }) },
	{ weight: 6, arbitrary: fc.record({ do: fc.constant("he is read" as const), decision }) },
	{ weight: 3, arbitrary: fc.record({ do: fc.constant("the hub answers" as const), takes: fc.boolean() }) },
	{ weight: 1, arbitrary: fc.record({ do: fc.constantFrom("it hands over" as const, "the line opens" as const, "the line breaks" as const, "it stirs" as const, "the mind answers" as const, "the reading fails" as const) }) },
	{ weight: 1, arbitrary: fc.record({ do: fc.constant("the queue changes" as const), items: fc.subarray(ITEMS) }) },
);
type Move = typeof move extends fc.Arbitrary<infer M> ? M : never;

interface Heard {
	word: string;
	who: "max" | "voice";
	/** How many words were heard before it. */
	at: number;
	/** Whether a reading took it for part of an answer that a revert does not undo. */
	lasting: boolean;
}

/** Runs a talk through `moves`, and gives all it did, each with what was heard by then. */
function talk(moves: Move[]) {
	let now = 1_800_000_000_000;
	let state: State = start(now);
	const heard: Heard[] = [];
	const did: { effect: Effect; heard: number; event: Event }[] = [];
	const refusals: { answer: Answer; at: number }[] = [];
	const arrivals: { answer: Answer; at: number }[] = [];
	const hub: Answer[] = [];
	const asks: string[] = [];
	const answered = new Map<string, { item: string; word: string; at: number }>();
	let reading: number | undefined;
	let handed = 0;
	const give = (event: Event) => {
		let effects: Effect[];
		[state, effects] = step(state, event, now);
		for (const effect of effects) {
			did.push({ effect, heard: heard.length, event });
			if (effect.type === "deliver") hub.push(effect.answer);
			if (effect.type === "decide") reading = effect.heard;
			if (effect.type === "ask") asks.push(effect.ask);
		}
	};
	const pass = (ms: number) => {
		for (const until = now + ms; now < until; ) {
			const next = Math.max(due(state), now);
			if (next > until) now = until;
			else {
				now = next;
				const before = state;
				give({ type: "tick" });
				assert.notEqual(state, before, "a tick that is due does something, or it would be due for ever");
			}
		}
	};
	const settle = (takes: boolean) => {
		const answer = hub.shift();
		if (!answer) return;
		(takes ? arrivals : refusals).push({ answer, at: did.length });
		give(takes ? { type: "sent", answer } : { type: "refused", answer, why: "its session is gone" });
	};
	give({ type: "waiting", items: ITEMS });
	give({ type: "tick" });
	give({ type: "opened" });
	for (const one of moves) {
		switch (one.do) {
			case "he speaks":
			case "it speaks": {
				if (state.line !== "open") break;
				const who = one.do === "he speaks" ? "max" : "voice";
				const word = `${who}${heard.length}`;
				heard.push({ word, who, at: heard.length, lasting: false });
				give({ type: who === "max" ? "heard" : "said", text: ` ${word}` });
				break;
			}
			case "time passes":
				pass(one.ms);
				break;
			case "he is read": {
				if (reading === undefined) break;
				const { back, ...read } = one.decision;
				const his = state.lines.filter((line) => line.who === "max");
				const from = his.at(-1 - back)?.n;
				const last = heard.findLast(({ who }) => who === "max")!;
				const about = read.item ?? state.current;
				const fresh = reading === state.heard && lastLine(state) > state.taken;
				give({ type: "decided", heard: reading, decision: { ...read, ...(from === undefined ? {} : { from }) } });
				if (fresh && read.answers && about && about !== "work" && itemOf(state, about)) {
					last.lasting ||= read.lasting ?? false;
					// Read again, the same words may turn out to be about another item.
					answered.set(last.word, { item: about, word: last.word, at: did.length });
				}
				reading = undefined;
				break;
			}
			case "the reading fails":
				if (reading !== undefined) give({ type: "misread", heard: reading });
				reading = undefined;
				break;
			case "the hub answers":
				settle(one.takes);
				break;
			case "it hands over":
				if (state.line === "open" && state.heard) give({ type: "handed", ask: `ask${handed++}` });
				break;
			case "the mind answers":
				if (asks.length) give({ type: "replied", ask: asks.shift()!, text: "it is green" });
				break;
			case "the line opens":
				if (state.line === "opening") give({ type: "opened" });
				break;
			case "the line breaks":
				if (state.line !== "closed") give({ type: "closed" });
				reading = undefined;
				break;
			case "it stirs":
				give({ type: "stirred" });
				break;
			case "the queue changes":
				give({ type: "waiting", items: one.items });
		}
	}
	return { state, heard, did, refusals, arrivals, answered: [...answered.values()] };
}

/** He answers what a revert does not undo, and says something to what the voice says back: rarely met by chance. */
const lasting: fc.Arbitrary<Move[]> = fc.tuple(decision, decision, fc.boolean()).map(([first, second, clear]) => [
	{ do: "he speaks" },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: { ...first, answers: true, lasting: true } },
	{ do: "time passes", ms: 3000 },
	{ do: "it speaks" },
	{ do: "he speaks" },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: clear ? { ...second, answers: false, word: "yes", saidBack: true, wants: "nothing" } : second },
]);
const moves = fc.array(fc.oneof({ weight: 15, arbitrary: move.map((one) => [one]) }, { weight: 1, arbitrary: lasting }), { minLength: 10, maxLength: 80, size: "max" }).map((all) => all.flat());
const lastLine = (state: State) => state.lines.findLast((line) => line.who === "max")!.n;
const wordsOf = (text: string) => text.split(/\s+/).filter(Boolean);
const spokenBy = (effect: Effect) => (effect.type === "instruct" ? effect.text : effect.type === "open" ? effect.say : "");

test("the-hypervisor-is-talked-to-by-voice#P1: an answer is words he said, in the order he said them, none in two answers, and again only once the hub refused it", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard, refusals } = talk(moves);
			const his = new Map(heard.filter(({ who }) => who === "max").map(({ word, at }) => [word, at]));
			const gone = new Map<string, Answer>();
			const last = new Map<string, number>();
			for (const [i, { effect, heard: by }] of did.entries()) {
				if (effect.type !== "deliver") continue;
				const places = wordsOf(effect.answer.words).map((word) => his.get(word));
				assert.ok(places.length && places.every((at, i) => at !== undefined && at < by && (i === 0 || at > places[i - 1]!)), `sent "${effect.answer.words}"`);
				for (const word of wordsOf(effect.answer.words)) {
					assert.equal((gone.get(word) ?? effect.answer).words, effect.answer.words, `${word} went out twice`);
					gone.set(word, effect.answer);
				}
				const before = last.get(effect.answer.words);
				assert.ok(before === undefined || refusals.some(({ answer, at }) => answer.words === effect.answer.words && at > before && at <= i), `"${effect.answer.words}" was typed again with the first still under way`);
				last.set(effect.answer.words, i);
				assert.notEqual(effect.answer.item, "work", "nothing is answered on what the voice may not speak of");
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-hypervisor-is-talked-to-by-voice#P2: an answer a revert does not undo goes out only after the voice was told to say it back, spoke, and he spoke after that", () => {
	let confirmed = 0;
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard } = talk(moves);
			for (const [i, { effect, event }] of did.entries()) {
				// One the hub refused was confirmed when it first went out.
				if (effect.type !== "deliver" || event.type === "waiting") continue;
				const said = wordsOf(effect.answer.words).map((word) => heard.find((one) => one.word === word)!);
				if (!said.some(({ lasting }) => lasting)) continue;
				const told = did.slice(0, i).findLast(({ effect: earlier }) => spokenBy(earlier).includes(`He said "${effect.answer.words}"`));
				assert.ok(told, `"${effect.answer.words}" went out without being said back`);
				const [saidBack, yes] = [wordsOf(effect.answer.confirmed!.saidBack), wordsOf(effect.answer.confirmed!.yes)].map((words) => words.map((word) => heard.find((one) => one.word === word)!.at));
				assert.ok(saidBack!.length && yes!.length && Math.min(...yes!) > Math.min(...saidBack!), "his yes comes after the voice began to say it back");
				assert.ok(Math.min(...yes!) > Math.max(...said.map(({ at }) => at)), "and is not the answer itself");
				assert.ok(event.type === "decided" && event.decision.word === "yes" && event.decision.saidBack, "it was a yes to what the voice had said back");
				confirmed++;
			}
		}),
		{ numRuns: 1500 },
	);
	assert.ok(confirmed > 20, `the talks held ${confirmed} such answers`);
});

test("the-hypervisor-is-talked-to-by-voice#P5: what the hub refused is told him as not arrived, and nothing is told as arrived before the hub took it", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, refusals, arrivals, state } = talk(moves);
			const first = refusals.filter(({ answer }, i) => refusals.findIndex((one) => one.answer.item === answer.item && one.answer.words === answer.words) === i);
			for (const { answer, at } of first) {
				const next = did.slice(at).find(({ effect }) => spokenBy(effect));
				assert.match(next ? spokenBy(next.effect) : "", new RegExp(`the ${answer.item} question.*did NOT reach`, "s"));
			}
			for (const [i, { effect }] of did.entries()) if (/reached (the|its) session/.test(spokenBy(effect))) assert.ok(arrivals.some(({ at }) => at <= i), "told as arrived before it had");
			for (const { answer } of refusals) {
				const arrived = arrivals.some((one) => one.answer.words === answer.words);
				const kept = [...state.unsent.map((held) => held.answer), ...state.sending].some((held) => held.words === answer.words);
				assert.ok(arrived || kept, "a refused answer is kept to be tried again");
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-hypervisor-is-talked-to-by-voice#P5: whatever was read as an answer goes out with his word in it, or still waits, or he is told that nothing was sent", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, answered, state } = talk(moves);
			for (const { item, word, at } of answered) {
				const holds = (answer?: Answer) => answer?.item === item && wordsOf(answer.words).includes(word);
				const out = did.some(({ effect }) => effect.type === "deliver" && holds(effect.answer));
				const told = did.slice(Math.max(0, at - 3)).some(({ effect }) => /Nothing was sent|nothing has gone out/.test(spokenBy(effect)) && spokenBy(effect).includes(`${item} question`));
				assert.ok(out || told || holds(state.holding?.answer), `"${word}" on ${item} went nowhere`);
			}
		}),
		{ numRuns: 1000 },
	);
});
