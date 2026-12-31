// the-hypervisor-is-talked-to-by-voice at the talk's core: P1, that an answer is what he said, to something the talk spoke
// of or the mind named; P2, that one a revert does not undo waits for his yes to what the voice said back; P5, that he is told what did not
// arrive, and nothing as arrived that did not. the-acts-on-what-waits-on-him: what becomes of what he puts off, by his list and
// the hypervisor's word alone. A talk is run against a world that hears, decides, delivers, refuses and hangs up in any order.
// Each word said in it is said once, so where a word of an answer comes from can be told from the word.

import assert from "node:assert/strict";
import { test } from "node:test";
import fc from "fast-check";
import { type Answer, type Decision, due, type Effect, type Event, HIMSELF, HYPERVISOR, itemOf, RESTS_MS, type Placing, start, type State, step, type Waiting } from "../../src/talk/core.ts";

const ITEMS: Waiting[] = ["merge", "release", "colour"].map((id) => ({ id, version: "1", title: `the ${id} question`, material: `about ${id}`, ...(id === "colour" ? { minor: true } : {}) }));

const decision = fc.record({
	holds: fc.constantFrom("answer", "answer", "answer", "hypervisor", "aside", "nothing" as const),
	unsure: fc.constantFrom(false, false, false, true),
	lasting: fc.boolean(),
	saidBack: fc.boolean(),
	wants: fc.constantFrom("nothing", "nothing", "next", "later", "show", "ask", "end", "undo", "putoff", "unheard" as const),
	item: fc.constantFrom(undefined, null, "merge", "release", "colour"),
	word: fc.constantFrom(undefined, "yes", "yes", "no" as const),
	done: fc.boolean(),
	back: fc.nat(6),
}) as fc.Arbitrary<Omit<Decision, "from"> & { back: number }>;
/** The item a word names, by the word of its title that no other has. */
const names = fc.constantFrom(...Array<undefined>(12).fill(undefined), "merge", "release", "colour");
const move = fc.oneof(
	{ weight: 6, arbitrary: fc.record({ do: fc.constant("he speaks" as const), names }) },
	{ weight: 4, arbitrary: fc.record({ do: fc.constant("it speaks" as const), names }) },
	{ weight: 8, arbitrary: fc.record({ do: fc.constant("time passes" as const), ms: fc.constantFrom(100, 1000, 3000, 25_000, 25_000, RESTS_MS) }) },
	{ weight: 6, arbitrary: fc.record({ do: fc.constant("he is read" as const), decision }) },
	{ weight: 3, arbitrary: fc.record({ do: fc.constant("the hub answers" as const), takes: fc.boolean() }) },
	{ weight: 2, arbitrary: fc.record({ do: fc.constant("the hypervisor answers" as const), puts: fc.boolean() }) },
	{ weight: 3, arbitrary: fc.record({ do: fc.constant("the mind places" as const), to: fc.constantFrom(undefined, HIMSELF, HYPERVISOR.id, "merge", "release", "colour"), back: fc.nat(2), done: fc.boolean() }) },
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
	const did: { effect: Effect; heard: number; event: Event; now: number; away: Record<string, string> }[] = [];
	/** `recalled` where he had taken it back while the hub had it. */
	const refusals: { answer: Answer; at: number; over: boolean; recalled: boolean }[] = [];
	const arrivals: { answer: Answer; at: number }[] = [];
	const hub: Answer[] = [];
	/** What he put off that is with the hypervisor, and each time it was, with how much was done by then. */
	const asked: string[] = [];
	const words: { item: string; text: string; at: number }[] = [];
	const rested: { item: string; at: number; since: number }[] = [];
	/** What is off his list, and how. */
	let away: Record<string, string> = {};
	let listed = ITEMS;
	let day = 1;
	const asks: string[] = [];
	const placings: Placing[] = [];
	/** What the mind was asked to place, and to whom it did: none where it could not tell. `words` are those from the line on at which it said that this begins, `all` those it was asked about. */
	const placements: { at: number; to?: string; done: boolean; words: string[]; all: string[] }[] = [];
	const answered = new Map<string, { item: string; word: string; at: number }>();
	/** The answers that waited for his yes when a line broke: he had heard that they had not gone out, and they are brought up again. */
	const broken: Answer[] = [];
	/** The item each reading took his last word for an answer to, and the words before it that it took along. */
	const readings: { word: string; along: string[]; item: string; at: number; lasting: boolean; unsure: boolean; done: boolean; rests?: string }[] = [];
	/** The words that were read as setting going what a revert does not undo. */
	const lasts: { word: string; at: number }[] = [];
	let reading: number | undefined;
	/** The first of his lines the next reading is of. */
	let unread = 1;
	let handed = 0;
	const give = (event: Event) => {
		let effects: Effect[];
		[state, effects] = step(state, event, now);
		for (const effect of effects) {
			did.push({ effect, heard: heard.length, event, now, away });
			if (effect.type === "deliver") hub.push(effect.answer);
			if (effect.type === "decide") reading = effect.heard;
			if (effect.type === "place") placings.push(effect.placing);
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
		if (takes) arrivals.push({ answer, at: did.length });
		else refusals.push({ answer, at: did.length, over: state.over, recalled: state.recalled.includes(answer) });
		if (takes && answer.later) {
			if (answer.takesBack) away = Object.fromEntries(Object.entries(away).filter(([id]) => id !== answer.item));
			else {
				asked.push(answer.item);
				rested.push({ item: answer.item, at: did.length, since: now });
			}
		}
		give(takes ? { type: "sent", answer } : { type: "refused", answer, why: "its session is gone" });
		list();
	};
	const place = ({ to, back = 0, done = false }: { to?: string; back?: number; done?: boolean }) => {
		const placing = placings.shift();
		if (!placing) return;
		const his = state.lines.filter((line) => line.who === "max" && line.n >= placing.from && line.n <= placing.to);
		const from = his.at(-1 - back)?.n;
		const wordsFrom = (n: number) => his.filter((line) => line.n >= n).flatMap(({ text }) => wordsOf(text));
		// One he took back meanwhile is placed nowhere.
		if (state.placing.some((one) => one.to === placing.to)) placements.push({ at: did.length, to: to !== HYPERVISOR.id && to !== HIMSELF && !itemOf(state, to) ? undefined : to, done, words: wordsFrom(to === HYPERVISOR.id ? 0 : (from ?? 0)), all: wordsFrom(0) });
		give({ type: "placed", placing, place: { ...(to === undefined ? {} : { to }), ...(from === undefined ? {} : { from }), done } });
	};
	/** When each item was neither on his list nor off it: answered elsewhere. */
	const gone: { item: string; at: number }[] = [];
	const list = () => {
		gone.push(...ITEMS.filter((item) => !listed.includes(item) && !(item.id in away)).map(({ id }) => ({ item: id, at: did.length })));
		give({ type: "waiting", items: listed.filter(({ id }) => !(id in away)), away });
	};
	list();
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
				const fresh = reading === state.heard && lastLine(state) > state.taken;
				// To an answer that waits for his yes a yes is one, and what he puts off is that one's item where he names none.
				const waits = state.pending && !state.holding && !["answer", "hypervisor"].includes(read.holds) ? state.pending.answer.item : undefined;
				const rests = read.wants === "putoff" && fresh && !(waits && read.word === "yes") ? (item?.id ?? (waits === HYPERVISOR.id ? undefined : waits)) : undefined;
				const about = (read.holds !== "answer" && rests) || (read.holds !== "hypervisor" && item?.id) || HYPERVISOR.id;
				const before = did.length;
				const { taken } = state;
				const awaits = state.pending !== undefined;
				// What he adds to an answer that is held makes one answer with it, and with all he said between.
				const says = state.pending?.asksWhom && !state.holding;
				const whomAsked = says && reading === state.heard;
				const held = Math.min(...[state.holding, state.pending].map((one) => (one && (one.answer.item === about || says) ? one.from : Infinity)));
				give({ type: "decided", heard: reading, decision: { ...read, ...(from === undefined ? {} : { from }) } });
				if (fresh && (read.holds === "answer" || read.holds === "hypervisor" || rests || (says && read.word === "yes" && read.wants !== "undo"))) {
					last.lasting ||= (read.holds === "answer" || says || (read.holds === "hypervisor" && !rests)) && (read.lasting ?? false);
					readings.push({ word: last.word, along: his.filter((line) => line.n >= held || (line.n > taken && line.n >= Math.min(from ?? Infinity, unread))).flatMap((line) => wordsOf(line.text)), item: about, at: before, lasting: read.lasting ?? false, unsure: read.unsure ?? false, done: read.done ?? false, ...(rests && read.item && !awaits && !(read.holds === "answer" && read.done) ? { rests } : {}) });
					// Read again, the same words may turn out to be about another item.
					answered.set(last.word, { item: about, word: last.word, at: did.length });
				}
				// Asked whom his words are for, he says for nobody, and what he says with that may still turn out to be an answer.
				if (whomAsked && !rests && !["answer", "hypervisor"].includes(read.holds) && read.word !== "yes" && (read.word === "no" || ["next", "later", "end", "undo", "putoff"].includes(read.wants))) last.lasting ||= read.lasting ?? false;
				if (last.lasting) lasts.push({ word: last.word, at: before });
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
			case "the mind places":
				place(one);
				break;
			case "the mind answers":
				if (asks.length) give({ type: "replied", ask: asks.shift()!, text: "it is green" });
				break;
			case "the line opens":
				if (state.line === "opening") give({ type: "opened" });
				break;
			case "the line breaks":
				if (state.line === "closed") break;
				if (state.pending) broken.push(state.pending.answer);
				give({ type: "closed" });
				reading = undefined;
				break;
			case "it stirs":
				give({ type: "stirred" });
				break;
			case "the hypervisor answers": {
				const item = asked.shift();
				if (!item) break;
				if (one.puts) {
					away = { ...away, [item]: `put off until day ${day++}` };
					list();
				} else {
					words.push({ item, text: `day ${day++} is past its deadline.`, at: did.length });
					give({ type: "word", ...words.at(-1)! });
				}
				break;
			}
			case "the queue changes":
				listed = one.items;
				list();
		}
	}
	/** Goes on with nobody speaking, until nothing is under way any more. */
	const quiet = () => {
		for (let i = 0; i < 12; i++) {
			if (reading !== undefined) give({ type: "misread", heard: reading });
			reading = undefined;
			while (placings.length) place({ to: HYPERVISOR.id });
			while (hub.length) settle(true);
			while (asks.length) give({ type: "replied", ask: asks.shift()!, text: "it is green" });
			if (state.line === "opening") give({ type: "opened" });
			if (state.line === "open") give({ type: "closed" });
			pass(RESTS_MS);
		}
	};
	return { state, quiet, gone, heard, did, rested, words, refusals, arrivals, broken, readings, lasts, placements, answered: [...answered.values()] };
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
/** He puts an item off, the hypervisor answers, and he speaks of it again. */
const rests: fc.Arbitrary<Move[]> = fc.tuple(decision, decision, fc.boolean()).map(([first, second, puts]) =>
	[first, second].flatMap((decision): Move[] => [
		{ do: "he speaks", names: undefined },
		{ do: "time passes", ms: 1000 },
		{ do: "he is read", decision: { ...decision, holds: "aside", wants: "putoff", item: undefined } },
		{ do: "time passes", ms: 3000 },
		{ do: "the hub answers", takes: true },
		{ do: "the hypervisor answers", puts },
		{ do: "time passes", ms: 3000 },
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
const read = (decision: Partial<Decision>): Move[] => [
	{ do: "he speaks", names: undefined },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: { holds: "answer", unsure: false, lasting: false, saidBack: false, wants: "nothing", item: undefined, word: undefined, done: false, back: 0, ...decision } as Extract<Move, { do: "he is read" }>["decision"] },
];
/** Asked whom his words are for, with nothing in hand, he says what a revert does not undo. It is read as putting that off, and the mind has it for the hypervisor. */
const orderReadAsRest: Move[] = [
	...read({ lasting: true, item: "colour" }),
	{ do: "time passes", ms: 3000 },
	...read({ holds: "aside", wants: "later" }),
	{ do: "the mind places", to: undefined, back: 0, done: false },
	...read({ holds: "aside", wants: "putoff", lasting: true }),
	{ do: "time passes", ms: 3000 },
	{ do: "the mind places", to: HYPERVISOR.id, back: 0, done: false },
];
/** He takes back what the hub refused while it is tried again, and the hub refuses it once more after the talk is over. */
const takenBackThenOver: Move[] = [
	{ do: "he speaks", names: "colour" },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: { holds: "aside", unsure: false, lasting: false, saidBack: false, wants: "putoff", item: "colour", word: undefined, done: false, back: 0 } },
	{ do: "time passes", ms: 3000 },
	{ do: "the hub answers", takes: false },
	...read({ holds: "aside", wants: "undo", item: null }),
	...read({ holds: "nothing", wants: "unheard" }),
	{ do: "the hub answers", takes: false },
];
/** Asked whom his words are for, he says for nobody, and with it what a revert does not undo; handed over, that is read again as an answer. */
const noReadAsLasting: Move[] = [
	...read({ item: "colour" }),
	{ do: "time passes", ms: 3000 },
	{ do: "the mind places", to: undefined, back: 0, done: false },
	...read({ holds: "nothing", word: "no", lasting: true }),
	{ do: "it hands over" },
	{ do: "time passes", ms: 1000 },
	{ do: "he is read", decision: { holds: "answer", unsure: false, lasting: false, saidBack: false, wants: "nothing", item: "merge", word: undefined, done: false, back: 0 } },
	{ do: "it speaks", names: "merge" },
	{ do: "time passes", ms: 3000 },
];
const moves = fc.array(fc.oneof({ weight: 15, arbitrary: move.map((one) => [one]) }, { weight: 1, arbitrary: lasting }, { weight: 1, arbitrary: rests }, { weight: 3, arbitrary: readAgain }), { minLength: 10, maxLength: 80, size: "max" }).map((all) => all.flat());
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

test("the-hypervisor-is-talked-to-by-voice#P1: an answer is words he said, in the order he said them, none in two answers and none in one to an item it was not read for, and again only once the hub refused it; what he took back is taken back once, where it had arrived, and that, and what nobody can tell whom it is for, goes to the hypervisor", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard, refusals, arrivals, readings, placements } = talk(moves);
			const his = new Map(heard.filter(({ who }) => who === "max").map(({ word, at }) => [word, at]));
			const gone = new Map<string, Answer>();
			const last = new Map<string, number>();
			for (const [i, { effect, heard: by, event }] of did.entries()) {
				if (effect.type !== "deliver") continue;
				const { item: to, words, takesBack, instead, later } = effect.answer;
				const alike = (one: Answer) => one.item === to && one.words === words && one.takesBack && one.later === later;
				if (takesBack) {
					assert.ok(arrivals.some(({ answer, at }) => at <= i && answer.item === to && answer.words === words && !answer.takesBack), `"${words}" is taken back from ${to}, which never had it`);
					assert.equal(did.slice(0, i).filter(({ effect: one }) => one.type === "deliver" && alike(one.answer)).length, refusals.filter(({ answer, at }) => at <= i && alike(answer)).length, "taken back twice");
					assert.ok(did.slice(0, i + 1).some(({ event }) => event.type === "decided" && event.decision.wants === "undo"), "taken back unasked");
					continue;
				}
				const places = wordsOf(effect.answer.words).map((word) => his.get(word));
				assert.ok(places.length && places.every((at, i) => at !== undefined && at < by && (i === 0 || at > places[i - 1]!)), `sent "${effect.answer.words}"`);
				// What puts an item off goes to the hypervisor, beside an answer to it where he gives one in the same breath.
				if (later) continue;
				const back = effect.answer.item === HYPERVISOR.id && effect.answer.instead !== undefined;
				if (back && gone.has(wordsOf(effect.answer.words)[0]!)) {
					assert.ok(refusals.some(({ answer }) => answer.words === effect.answer.words) || did.slice(0, i + 1).some(({ effect: one }) => one.type === "deliver" && one.answer.takesBack && one.answer.words === effect.answer.words), "what went to a session goes to the hypervisor only where he took it back");
					continue;
				}
				if (back) assert.ok(did.slice(0, i + 1).some(({ event }) => event.type === "decided" && event.decision.wants === "undo"), `"${words}" went to the hypervisor, though it was meant for "${instead}"`);
				for (const word of wordsOf(effect.answer.words)) {
					assert.equal((gone.get(word) ?? effect.answer).words, effect.answer.words, `${word} went out twice`);
					gone.set(word, effect.answer);
					const placed = placements.findLast(({ at, all }) => at <= i && all.includes(word));
					assert.notEqual(placed?.to, HIMSELF, `${word} was for nobody`);
					const items = readFor(readings, word, i);
					// What went to nobody he meant, or was said before what the mind placed, is for the hypervisor.
					// Where he hears nothing, nobody waits for the mind.
					const unasked = event.type === "decided" && event.decision.wants === "unheard" && to === HYPERVISOR.id;
					assert.ok(!items.length || back || unasked || (placed ? to === placed.to || to === HYPERVISOR.id : items.includes(to)), `${word} was for another item`);
					if (!unasked && placed && placed.words.includes(word) && placed.to !== undefined && !did.slice(0, i).some(({ event }) => event.type === "waiting")) assert.equal(to, placed.to);
				}
				const before = last.get(effect.answer.words);
				assert.ok(before === undefined || refusals.some(({ answer, at }) => answer.words === effect.answer.words && at > before && at <= i), `"${effect.answer.words}" was typed again with the first still under way`);
				last.set(effect.answer.words, i);
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-hypervisor-is-talked-to-by-voice#P1: an answer goes only to an item the voice brought up or either of them named in this talk, or where the mind says that it is for that one", () => {
	let placed = 0;
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard, placements } = talk(moves);
			for (const [i, { effect, event }] of did.entries()) {
				if (effect.type !== "deliver" || effect.answer.takesBack || effect.answer.later || effect.answer.item === HYPERVISOR.id || event.type === "waiting") continue;
				const { item, words } = effect.answer;
				if (spokenOf({ did, heard }, item, i)) continue;
				assert.ok(placements.some(({ at, to, all }) => at <= i && to === item && wordsOf(words).every((word) => all.includes(word))), `"${words}" went to ${item}, which nobody had spoken of`);
				placed++;
			}
		}),
		{ numRuns: 1500 },
	);
	assert.ok(placed > 5, `the talks held ${placed} such answers`);
});

test("the-hypervisor-is-talked-to-by-voice#P2: an answer a revert does not undo goes out only where it has happened already, or after the voice was told to say it back, spoke, and he spoke after that, and no other answer is held for that", () => {
	let confirmed = 0;
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, heard, lasts, placements } = talk(moves);
			for (const [i, { effect, event }] of did.entries()) {
				const [, words, item] = /cannot be taken back.*He said "(.*)" to "the (\w+) question"/s.exec(spokenBy(effect)) ?? [];
				// He may also have added to an answer that waited for his yes.
				const adds = did.slice(0, i).some(({ effect: earlier }) => spokenBy(earlier).includes(`" to "the ${item} question"`));
				if (item) assert.ok(adds || lasts.some(({ word, at }) => at <= i && wordsOf(words!).includes(word)), `a yes was asked for to "${words}" on ${item}, which nobody took for lasting`);
				// One the hub refused was confirmed when it first went out.
				if (effect.type !== "deliver" || event.type === "waiting" || effect.answer.takesBack || effect.answer.later || (effect.answer.instead !== undefined && did.slice(0, i).some(({ effect: one }) => one.type === "deliver" && one.answer.words === effect.answer.words))) continue;
				const said = wordsOf(effect.answer.words).map((word) => heard.find((one) => one.word === word)!);
				// What the mind says has happened already sets nothing going.
				if (!said.some(({ lasting, word }) => lasting && !placements.some(({ at, done, words }) => at <= i && done && words.includes(word)))) continue;
				const told = did.slice(0, i).findLast(({ effect: earlier }) => spokenBy(earlier).includes(`He said "${effect.answer.words}"`));
				assert.ok(told, `"${effect.answer.words}" went out without being said back`);
				const [saidBack, yes] = [wordsOf(effect.answer.confirmed!.saidBack), wordsOf(effect.answer.confirmed!.yes)].map((words) => words.map((word) => heard.find((one) => one.word === word)!.at));
				assert.ok(saidBack!.length && yes!.length && Math.min(...yes!) > Math.min(...saidBack!), "his yes comes after the voice began to say it back");
				assert.ok(Math.min(...yes!) > Math.max(...said.map(({ at }) => at)), "and is not the answer itself");
				assert.ok(event.type === "decided" && event.decision.word === "yes" && event.decision.saidBack, "it was a yes to what the voice had said back");
				confirmed++;
			}
		}),
		{ numRuns: 1500, examples: [[orderReadAsRest], [noReadAsLasting]] },
	);
	assert.ok(confirmed > 20, `the talks held ${confirmed} such answers`);
});

test("the-hypervisor-is-talked-to-by-voice#P5: what the hub refused is told him as not arrived, and nothing is told as arrived before the hub took it", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, refusals, arrivals, state } = talk(moves);
			const first = refusals.filter(({ answer }, i) => refusals.findIndex((one) => one.answer.item === answer.item && one.answer.words === answer.words) === i);
			for (const { answer, at, over } of first) {
					// Nobody hears of it once the talk is over.
					if (over) continue;
				const next = did.slice(at).find(({ effect }) => spokenBy(effect));
				// He took it back while the hub still had it: it is told of as that.
				if (did.slice(at).some(({ effect }) => effect.type === "deliver" && effect.answer.instead !== undefined && effect.answer.words === answer.words) || /is not sent any more/.test(next ? spokenBy(next.effect) : "")) continue;
				assert.match(next ? spokenBy(next.effect) : "", new RegExp(`${answer.takesBack ? (answer.later ? "to stay on his list" : "was not meant for it") : answer.item === HYPERVISOR.id ? "What he said to you" : `the ${answer.item} question`}.*did NOT reach`, "s"));
			}
			for (const [i, { effect }] of did.entries()) if (/reached (the|its) session/.test(spokenBy(effect))) assert.ok(arrivals.some(({ at }) => at <= i), "told as arrived before it had");
			for (const { answer } of refusals) {
				// Nobody hears of what he took back once the talk is over, however often the hub had refused it before.
				if (refusals.some((one) => one.over && one.recalled && (["item", "words", "takesBack", "later"] as const).every((key) => one.answer[key] === answer[key]))) continue;
				const back = did.some(({ effect }) => (effect.type === "deliver" && (effect.answer.takesBack || effect.answer.instead !== undefined) && effect.answer.words === answer.words) || ((answer.lasting || answer.later || answer.item === HYPERVISOR.id) && /is not sent any more/.test(spokenBy(effect))));
				if (back && !answer.takesBack) continue;
				const arrived = arrivals.some((one) => one.answer.words === answer.words);
				const kept = [...state.unsent.map((held) => held.answer), ...state.sending].some((held) => held.words === answer.words);
				assert.ok(arrived || kept, "a refused answer is kept to be tried again");
			}
		}),
		{ numRuns: 1000, examples: [[takenBackThenOver]] },
	);
});

test("the-hypervisor-is-talked-to-by-voice#P5: whatever was read as an answer goes to the item it was read for with his word in it, or still waits, or he is told that nothing was sent; what nobody can tell whom it is for goes to the hypervisor", () => {
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, answered, broken, readings, placements, state } = talk(moves);
			for (const { item, word, at } of answered) {
				const items = readFor(readings, word);
				const to = placements.findLast(({ all }) => all.includes(word))?.to;
				if (to === HIMSELF) continue;
				const holds = (answer?: Answer) => answer !== undefined && (items.includes(answer.item) || answer.item === to || (answer.item === HYPERVISOR.id && (answer.perhaps !== undefined || placements.some(({ to, all }) => all.includes(word) || (to === undefined && all.some((one) => wordsOf(answer.words).includes(one)))))) || answer.instead !== undefined) && wordsOf(answer.words).includes(word);
				const out = did.some(({ effect }) => effect.type === "deliver" && holds(effect.answer));
				const told = did.slice(Math.max(0, at - 3)).some(({ effect }) => [...items, to].some((id) => spokenBy(effect).includes(`Nothing was sent on "the ${id} question"`)) || wordsOf(/Nothing was sent of "(.*?)"/.exec(spokenBy(effect))?.[1] ?? "").includes(word));
				// What goes to the mind, again where it could not tell, is for nobody yet, nor is what he is asked about.
				const waits = [state.holding, state.pending?.asksWhom ? state.pending : undefined, ...state.placing].some((one) => one && wordsOf(one.answer.words).includes(word)) || [state.pending?.answer, ...state.unsent.map(({ answer }) => answer), ...broken].some(holds);
				assert.ok(out || told || waits, `"${word}" on ${item} went nowhere`);
			}
		}),
		{ numRuns: 1000 },
	);
});

test("the-acts-on-what-waits-on-him: of what he puts off he hears that it is off his list, until when, only as the list has it, that it is not only by the hypervisor's word or once none came in time, and always one of these", () => {
	const seen = { off: 0, not: 0, none: 0 };
	fc.assert(
		fc.property(moves, (moves) => {
			const { did, rested, words, readings, placements, quiet, gone, state } = talk(moves);
			if (!state.over && !state.ending) quiet();
			for (const [i, { effect, now: at, away }] of did.entries()) {
				for (const [, id, how] of spokenBy(effect).matchAll(/"the (\w+) question" is off his list now, (.*?):/g)) {
					assert.equal(away[id!], how, "he hears what his list does not have");
					seen.off++;
				}
				for (const [, id] of spokenBy(effect).matchAll(/"the (\w+) question" is on his list/g)) assert.ok(!(id! in away), "nor is it back before his list has it");
				for (const [, id, why] of spokenBy(effect).matchAll(/did NOT put "the (\w+) question" off as he wanted, for this: (.*)/g)) {
					assert.ok(words.some(({ item, text, at }) => item === id && text === why && at <= i), "the hypervisor said no such thing");
					seen.not++;
				}
				for (const [, id] of spokenBy(effect).matchAll(/"the (\w+) question" (?:off, and it is|is off his list as it was before)/g)) {
					assert.ok(rested.some(({ item, since }) => item === id && since + RESTS_MS <= at), "the wait was cut short");
					seen.none++;
				}
			}
			for (const { word, rests, at } of readings) {
				// Read again, it may have been something else; and he may have taken it back.
				if (!rests || readings.some((one) => one.at > at && (one.word === word || one.along.includes(word))) || did.slice(at).some(({ event }) => event.type === "decided" && event.decision.wants === "undo")) continue;
				const looked = did.some(({ effect }) => effect.type === "place" && wordsOf(effect.placing.answer.words).includes(word));
				const by = placements.findLast(({ all }) => all.includes(word));
				// One that went to the mind is off where that says, if it is an item, and that not done.
				if (looked && (!by?.to || by.to === HIMSELF || by.to === HYPERVISOR.id || by.done || !by.words.includes(word))) continue;
				const item = looked ? by!.to : rests;
				const has = (answer?: Answer) => answer !== undefined && (answer.item === item || (state.over && answer.item === HYPERVISOR.id)) && wordsOf(answer.words).includes(word);
				assert.ok(did.some(({ effect }) => effect.type === "deliver" && (effect.answer.later || effect.answer.item === HYPERVISOR.id) && has(effect.answer)) || (state.over && state.unsent.some(({ answer }) => has(answer))) || (state.holding && (state.holding.rests || state.holding.answer.later) && has(state.holding.answer)), `the hypervisor never had "${word}", which put ${item} off`);
			}
			if (state.over || state.ending) return;
			// One that was answered elsewhere meanwhile needs no word.
			for (const { item, at } of rested) if (!gone.some((one) => one.item === item && one.at >= at)) assert.ok(did.slice(at).some(({ effect }) => new RegExp(`"the ${item} question" (is off his list|is on his list|off as he wanted|off, and it is|is marked done)`).test(spokenBy(effect))), `he never heard what became of ${item}`);
		}),
		{ numRuns: 1500 },
	);
	assert.ok(seen.off > 20 && seen.not > 20 && seen.none > 20, JSON.stringify(seen));
});
