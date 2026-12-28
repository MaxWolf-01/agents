// the-hypervisor-is-talked-to-by-voice at the talk's core: P1, that an answer is what he said, to something the talk spoke
// of; P2, that one a revert does not undo waits for his yes to what the voice said back; P5, that he is told what did not
// arrive, and nothing as arrived that did not. the-acts-on-what-waits-on-him: what he puts off, by the hub's word alone. A talk is run against a world that hears, decides, delivers, refuses and hangs up in any order.
// Each word said in it is said once, so where a word of an answer comes from can be told from the word.

import assert from "node:assert/strict";
import { test } from "node:test";
import fc from "fast-check";
import type { Act } from "../../src/acts.ts";
import { type Answer, type Decision, due, type Effect, type Event, HYPERVISOR, itemOf, start, type State, step, UNTIL, type Waiting } from "../../src/talk/core.ts";

const ITEMS: Waiting[] = ["merge", "release", "colour"].map((id) => ({ id, version: "1", title: `the ${id} question`, material: `about ${id}`, ...(id === "colour" ? { minor: true } : {}) }));

const decision = fc.record({
	holds: fc.constantFrom("answer", "answer", "answer", "hypervisor", "aside", "nothing" as const),
	unsure: fc.constantFrom(false, false, false, true),
	lasting: fc.boolean(),
	saidBack: fc.boolean(),
	wants: fc.constantFrom("nothing", "nothing", "next", "later", "show", "ask", "end", "undo", "putoff" as const),
	item: fc.constantFrom(undefined, null, "merge", "release", "colour"),
	word: fc.constantFrom(undefined, "yes", "yes", "no" as const),
	until: fc.constantFrom(undefined, "other" as const, ...UNTIL),
	done: fc.boolean(),
	back: fc.nat(6),
}) as fc.Arbitrary<Omit<Decision, "from"> & { back: number }>;
/** The item a word names, by the word of its title that no other has. */
const names = fc.constantFrom(...Array<undefined>(12).fill(undefined), "merge", "release", "colour");
const move = fc.oneof(
	{ weight: 6, arbitrary: fc.record({ do: fc.constant("he speaks" as const), names }) },
	{ weight: 4, arbitrary: fc.record({ do: fc.constant("it speaks" as const), names }) },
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
	const hub: (Answer | Act)[] = [];
	/** What the hub said to each act, each with how much was done by then. */
	const ruled: { asked: Act; at: number; takes: boolean; late: boolean }[] = [];
	const asks: string[] = [];
	const answered = new Map<string, { item: string; word: string; at: number }>();
	/** The answers that waited for his yes when a line broke: he had heard that they had not gone out, and they are brought up again. */
	const broken: Answer[] = [];
	/** The item each reading took his last word for an answer to, and the words before it that it took along. */
	const readings: { word: string; along: string[]; item: string; at: number; lasting: boolean; unsure: boolean; done: boolean }[] = [];
	let reading: number | undefined;
	/** The first of his lines the next reading is of. */
	let unread = 1;
	let handed = 0;
	const give = (event: Event) => {
		let effects: Effect[];
		[state, effects] = step(state, event, now);
		for (const effect of effects) {
			did.push({ effect, heard: heard.length, event });
			if (effect.type === "deliver") hub.push(effect.answer);
			if (effect.type === "act") hub.push(effect.asked);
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
		if ("act" in answer) {
			const late = !answer.past_deadline && answer.until === "a week";
			ruled.push({ asked: answer, at: did.length, takes, late });
			return give(takes && !late ? { type: "acted", asked: answer, until: 1_800_000_000 } : { type: "unacted", asked: answer, why: "the hub will not", late });
		}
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
				const word = `${one.names ?? who}${heard.length}`;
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
				// What is about no item is for the hypervisor.
				const item = read.item === null ? undefined : itemOf(state, read.item ?? state.current);
				const about = read.holds === "hypervisor" || !item ? HYPERVISOR.id : item.id;
				const fresh = reading === state.heard && lastLine(state) > state.taken;
				const before = did.length;
				// What he adds to an answer that is held makes one answer with it, and with all he said between.
				const held = Math.min(...[state.holding, state.pending].map((one) => (one?.answer.item === about ? one.from : Infinity)));
				give({ type: "decided", heard: reading, decision: { ...read, ...(from === undefined ? {} : { from }) } });
				if (fresh && (read.holds === "answer" || read.holds === "hypervisor")) {
					last.lasting ||= read.lasting ?? false;
					readings.push({ word: last.word, along: his.filter((line) => line.n >= held || (line.n > state.taken && line.n >= Math.min(from ?? Infinity, unread))).flatMap((line) => wordsOf(line.text)), item: about, at: before, lasting: read.lasting ?? false, unsure: read.unsure ?? false, done: read.done ?? false });
					// Read again, the same words may turn out to be about another item.
					answered.set(last.word, { item: about, word: last.word, at: did.length });
				}
				if (reading === state.heard) unread = lastLine(state) + 1;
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
				if (state.line !== "open" || !state.heard) break;
				give({ type: "handed", ask: `ask${handed++}` });
				unread = Math.min(unread, lastLine(state));
				break;
			case "the mind answers":
				if (asks.length) give({ type: "replied", ask: asks.shift()!, text: "it is green" });
				break;
			case "the line opens":
				if (state.line === "opening") give({ type: "opened" });
				break;
			case "the line breaks":
				if (state.pending) broken.push(state.pending.answer);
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
	return { state, heard, did, ruled, refusals, arrivals, broken, readings, answered: [...answered.values()] };
}

/** He answers what a revert does not undo, and says something to what the voice says back: rarely met by chance. */
const lasting: fc.Arbitrary<Move[]> = fc.tuple(decision, decision, fc.boolean()).map(([first, second, clear]) => [
	{ do: "he speaks", names: undefined },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: { ...first, holds: "answer", lasting: true } },
	{ do: "time passes", ms: 3000 },
	{ do: "it speaks", names: undefined },
	{ do: "he speaks", names: undefined },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: clear ? { ...second, holds: "nothing", word: "yes", saidBack: true, wants: "nothing" } : second },
]);
/** He puts an item off for a week, which its deadline forbids, and speaks of it again. */
const late: fc.Arbitrary<Move[]> = fc.tuple(decision, decision).map(([first, second]) =>
	[{ ...first, until: "a week" as const }, second].flatMap((decision): Move[] => [
		{ do: "he speaks", names: undefined },
		{ do: "time passes", ms: 1000 },
		{ do: "he is read", decision: { ...decision, holds: "aside", wants: "putoff", item: undefined } },
		{ do: "the hub answers", takes: true },
	]),
);
/** What he says is read one way, the voice hands it over, and it is read again. */
const readAgain: fc.Arbitrary<Move[]> = fc.tuple(decision, decision).map(([first, second]) => [
	{ do: "he speaks", names: undefined },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: first },
	{ do: "it hands over" },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: second },
]);
const moves = fc.array(fc.oneof({ weight: 15, arbitrary: move.map((one) => [one]) }, { weight: 1, arbitrary: lasting }, { weight: 1, arbitrary: late }, { weight: 3, arbitrary: readAgain }), { minLength: 10, maxLength: 80, size: "max" }).map((all) => all.flat());
/** The items `word` was read as an answer to by then: where it was last read for itself, and wherever a later reading took it along. */
const readFor = (readings: ReturnType<typeof talk>["readings"], word: string, at = Infinity) => {
	const by = readings.filter((one) => one.at <= at);
	return by.slice(Math.max(0, by.findLastIndex((one) => one.word === word))).filter((one) => one.word === word || one.along.includes(word)).map(({ item }) => item);
};
/** Whether by the `i`th thing done the voice had brought `item` up, or either of them had named it. */
const spokenOf = ({ did, heard }: Pick<ReturnType<typeof talk>, "did" | "heard">, item: string, i: number) => {
	const by = did[i]?.heard ?? heard.length;
	return heard.slice(0, by).some(({ word }) => word.startsWith(item)) || did.slice(0, i).some((one) => spokenBy(one.effect).includes(`about ${item}`) && spokenBy(one.effect).includes("Bring this up now") && heard.slice(one.heard, by).some(({ who }) => who === "voice"));
};
const lastLine = (state: State) => state.lines.findLast((line) => line.who === "max")!.n;
const wordsOf = (text: string) => text.split(/\s+/).filter(Boolean);
const spokenBy = (effect: Effect) => (effect.type === "instruct" ? effect.text : effect.type === "open" ? effect.say : "");

test("the-hypervisor-is-talked-to-by-voice#P1: an answer is words he said, in the order he said them, none in two answers and none in one to an item it was not read for, and again only once the hub refused it; what he took back is taken back once, where it had arrived, and that or what may not have been meant for its item goes to the hypervisor", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard, refusals, arrivals, readings } = talk(moves);
			const his = new Map(heard.filter(({ who }) => who === "max").map(({ word, at }) => [word, at]));
			const gone = new Map<string, Answer>();
			const last = new Map<string, number>();
			for (const [i, { effect, heard: by }] of did.entries()) {
				if (effect.type !== "deliver") continue;
				const { item: to, words, takesBack, instead } = effect.answer;
				const alike = (one: Answer) => one.item === to && one.words === words && one.takesBack;
				if (takesBack) {
					assert.ok(arrivals.some(({ answer, at }) => at <= i && answer.item === to && answer.words === words && !answer.takesBack), `"${words}" is taken back from ${to}, which never had it`);
					assert.equal(did.slice(0, i).filter(({ effect: one }) => one.type === "deliver" && alike(one.answer)).length, refusals.filter(({ answer, at }) => at <= i && alike(answer)).length, "taken back twice");
					assert.ok(did.slice(0, i + 1).some(({ event }) => event.type === "decided" && event.decision.wants === "undo"), "taken back unasked");
					continue;
				}
				const places = wordsOf(effect.answer.words).map((word) => his.get(word));
				assert.ok(places.length && places.every((at, i) => at !== undefined && at < by && (i === 0 || at > places[i - 1]!)), `sent "${effect.answer.words}"`);
				const back = effect.answer.item === HYPERVISOR.id && effect.answer.instead !== undefined;
				if (back && gone.has(wordsOf(effect.answer.words)[0]!)) {
					assert.ok(refusals.some(({ answer }) => answer.words === effect.answer.words) || did.slice(0, i + 1).some(({ effect: one }) => one.type === "deliver" && one.answer.takesBack && one.answer.words === effect.answer.words), "what went to a session goes to the hypervisor only where he took it back");
					continue;
				}
				if (back) {
					const its = readings.filter(({ word, along, at }) => at <= i && wordsOf(words).some((one) => one === word || along.includes(one)));
					const doubted = its.some(({ item, at, unsure }) => unsure || !spokenOf({ did, heard }, item, at)) || did.slice(0, i).some(({ effect: one }) => spokenBy(one).includes(`Nothing was sent on "${instead}"`) || /is not sent any more/.test(spokenBy(one)) || (one.type === "deliver" && (one.answer.instead === instead || (one.answer.takesBack && instead === `the ${one.answer.item} question`))));
					const undone = did.slice(0, i + 1).some(({ event }) => event.type === "decided" && event.decision.wants === "undo") && refusals.some(({ answer }) => answer.words === words);
					assert.ok(doubted || undone, `"${words}" went to the hypervisor, though it was meant for "${instead}"`);
				}
				for (const word of wordsOf(effect.answer.words)) {
					assert.equal((gone.get(word) ?? effect.answer).words, effect.answer.words, `${word} went out twice`);
					gone.set(word, effect.answer);
					const items = readFor(readings, word, i);
					assert.ok(!items.length || back || items.includes(effect.answer.item), `${word} was read for another item`);
				}
				const before = last.get(effect.answer.words);
				assert.ok(before === undefined || refusals.some(({ answer, at }) => answer.words === effect.answer.words && at > before && at <= i), `"${effect.answer.words}" was typed again with the first still under way`);
				last.set(effect.answer.words, i);
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-hypervisor-is-talked-to-by-voice#P1: an answer goes only to an item the voice brought up or either of them named in this talk, or after his yes to the voice's question whether it is meant for that one", () => {
	let asked = 0;
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard } = talk(moves);
			for (const [i, { effect, heard: by, event }] of did.entries()) {
				if (effect.type !== "deliver" || effect.answer.takesBack || effect.answer.item === HYPERVISOR.id || event.type === "waiting") continue;
				const { item, words } = effect.answer;
				const spoke = (from: number) => heard.slice(from, by).some(({ who }) => who === "voice");
				if (spokenOf({ did, heard }, item, i)) continue;
				const question = did.slice(0, i).find((one) => /meant for/.test(spokenBy(one.effect)) && spokenBy(one.effect).includes(`"${words}" to "the ${item} question"`));
				assert.ok(question && spoke(question.heard), `"${words}" went to ${item}, which nobody had spoken of`);
				assert.ok(event.type === "decided" && event.decision.word === "yes" && event.decision.saidBack && heard.slice(question.heard, by).some(({ who }) => who === "max"), "and without his yes");
				asked++;
			}
		}),
		{ numRuns: 1500 },
	);
	assert.ok(asked > 5, `the talks held ${asked} such answers`);
});

test("the-hypervisor-is-talked-to-by-voice#P2: an answer a revert does not undo goes out only after the voice was told to say it back, spoke, and he spoke after that, and no other answer is held for that", () => {
	let confirmed = 0;
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard, readings } = talk(moves);
			for (const [i, { effect, event }] of did.entries()) {
				const [, words, item] = /cannot be taken back.*He said "(.*)" to "the (\w+) question"/s.exec(spokenBy(effect)) ?? [];
				// He may also have added to an answer that waited for his yes.
				const adds = did.slice(0, i).some(({ effect: earlier }) => spokenBy(earlier).includes(`" to "the ${item} question"`));
				if (item) assert.ok(adds || readings.some((one) => one.lasting && one.at <= i && wordsOf(words!).includes(one.word)), `a yes was asked for to "${words}" on ${item}, which nobody took for lasting`);
				// One the hub refused was confirmed when it first went out.
				if (effect.type !== "deliver" || event.type === "waiting" || effect.answer.takesBack || (effect.answer.instead !== undefined && did.slice(0, i).some(({ effect: one }) => one.type === "deliver" && one.answer.words === effect.answer.words))) continue;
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
				// He took it back while the hub still had it: it is told of as that.
				if (did.slice(at).some(({ effect }) => effect.type === "deliver" && effect.answer.instead !== undefined && effect.answer.words === answer.words) || /is not sent any more/.test(next ? spokenBy(next.effect) : "")) continue;
				assert.match(next ? spokenBy(next.effect) : "", new RegExp(`${answer.takesBack ? "was not meant for it" : answer.item === HYPERVISOR.id ? "What he said to you" : `the ${answer.item} question`}.*did NOT reach`, "s"));
			}
			for (const [i, { effect }] of did.entries()) if (/reached (the|its) session/.test(spokenBy(effect))) assert.ok(arrivals.some(({ at }) => at <= i), "told as arrived before it had");
			for (const { answer } of refusals) {
				const back = did.some(({ effect }) => (effect.type === "deliver" && (effect.answer.takesBack || effect.answer.instead !== undefined) && effect.answer.words === answer.words) || ((answer.lasting || answer.item === HYPERVISOR.id) && /is not sent any more/.test(spokenBy(effect))));
				if (back && !answer.takesBack) continue;
				const arrived = arrivals.some((one) => one.answer.words === answer.words);
				const kept = [...state.unsent.map((held) => held.answer), ...state.sending].some((held) => held.words === answer.words);
				assert.ok(arrived || kept, "a refused answer is kept to be tried again");
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-hypervisor-is-talked-to-by-voice#P5: whatever was read as an answer goes to the item it was read for with his word in it, or still waits, or he is told that nothing was sent; what he did not say yes to as meant for it goes to the hypervisor", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, answered, broken, readings, state } = talk(moves);
			for (const { item, word, at } of answered) {
				const items = readFor(readings, word);
				const holds = (answer?: Answer) => answer !== undefined && (items.includes(answer.item) || answer.instead !== undefined) && wordsOf(answer.words).includes(word);
				const out = did.some(({ effect }) => effect.type === "deliver" && holds(effect.answer));
				const told = did.slice(Math.max(0, at - 3)).some(({ effect }) => items.some((id) => spokenBy(effect).includes(`Nothing was sent on "the ${id === HYPERVISOR.id ? id : `${id} question`}"`)));
				const waits = [state.holding?.answer, state.pending?.answer, ...state.unsent.map(({ answer }) => answer), ...broken].some(holds);
				assert.ok(out || told || waits, `"${word}" on ${item} went nowhere`);
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-acts-on-what-waits-on-him: he is told of an item as put off or back on his list only once the hub has it so, of each refusal why, and a time past the deadline goes to the hub again only after he was told", () => {
	let [put, late] = [0, 0];
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, ruled, readings, state } = talk(moves);
			const told = (at: number, words: RegExp) => did.slice(at).some(({ effect }) => words.test(spokenBy(effect)));
			for (const [i, { effect }] of did.entries()) {
				for (const [, title, , is] of spokenBy(effect).matchAll(/"the (\w+) question" is (put off, until|(on his list again))/g)) {
					assert.ok(ruled.some(({ asked, at, takes, late }) => at <= i && takes && !late && asked.id === title && asked.act === (is ? "take-back" : "later")), `${title} was told of as moved before it had`);
					put++;
				}
				if (effect.type === "deliver" && effect.answer.done) assert.ok(readings.some(({ item, done, at }) => at <= i && done && item === effect.answer.item), "what he called done is not what is marked done");
				if (effect.type !== "act" || !effect.asked.past_deadline) continue;
				const title = `"the ${effect.asked.id} question"`;
				const why = ruled.filter((one) => one.late && one.asked.id === effect.asked.id && one.asked.until === effect.asked.until);
				assert.ok(why.some(({ at }) => did.slice(at, i).some(({ effect }) => spokenBy(effect).includes(`${title} is NOT put off: the hub will not`))), "a deadline was passed over that he had not heard of");
				late++;
			}
			for (const { asked, at, takes, late } of ruled) if (asked.act === "later" && (!takes || late) && !state.over) assert.ok(told(at, new RegExp(`the ${asked.id} question" is NOT put off`)), "a refusal he never heard of");
		}),
		{ numRuns: 1500 },
	);
	assert.ok(put > 20 && late > 5, `the talks held ${put} and ${late} of them`);
});
