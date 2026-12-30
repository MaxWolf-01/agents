// What a talk does next: pure, so every order of events can be tried. `step` takes the talk as it stands and one event,
// and answers with the talk after it and what to do; `due` says when it wants a `tick`. The shell (`run.ts`) does the
// doing: the voice, the reading of what he said, the hub, the page.
//
// Four rules live here. An answer is his own lines, copied: what reads the talk only points at them. It goes to an item
// the talk spoke of, or else only where the mind, given all that waits on him, says that it is for that one. One that sets
// going what a revert does not undo leaves only once the voice has said it back and he has said yes after that. And an
// answer is told as sent only by the hub's word, and as not sent otherwise.

import { formatLocal } from "../time.ts";
import { names } from "./names.ts";

/** One thing that waits on max, as a talk speaks of it. */
export interface Waiting {
	id: string;
	version: string;
	title: string;
	/** What the voice is told of it: who asks, what, what it rests on, the options. */
	material: string;
	/** The page it is judged by, which the talk's page shows while it is spoken of. */
	page?: { href: string; text: string };
	/** Neither urgent nor important: brought up only when he asks for more. */
	minor?: boolean;
	/** What he calls the session that asks by, where it has one. */
	code?: string;
}

/** Whom he speaks to: what he says to it, and what is about no item, goes to its window as an answer goes to a session. */
export const HYPERVISOR: Waiting = { id: "hypervisor", version: "", title: "the hypervisor", material: "" };

/** Whom his words are for where he spoke to himself. */
export const HIMSELF = "himself";

/** One line of the talk. `n` counts them from 1 and is how what reads the talk names one. */
export interface Line {
	n: number;
	who: "max" | "voice";
	text: string;
	/** When its first and its last words came. */
	at: number;
	to: number;
}

/** What his latest words do, as `decide.ts` reads them. It holds none of them, only choices among what it was given. */
export interface Decision {
	/** What they are: an answer to an item, a decision, a comment or a point its session is to have; something said to the hypervisor itself, an idea, a wish, an order or thinking aloud; an aside, which is part of no answer; or none of these. */
	holds: "answer" | "hypervisor" | "aside" | "nothing";
	/** Which item they are about: null for none of them, and the one in hand where that is not known. */
	item?: string | null;
	/** Whether another item is about as likely. */
	unsure?: boolean;
	/** The line his answer starts at; it goes on to his last. */
	from?: number;
	/** Whether acting on them does what a revert does not undo. */
	lasting?: boolean;
	/** While an answer waits for his yes: what he says to it, and whether that is a clear yes to what the voice had said back. Where he was asked whom his words are for, "yes" says whom, and "no" that they are for nobody. */
	word?: "yes" | "no";
	saidBack?: boolean;
	/** What else he wants. */
	wants: "nothing" | "next" | "later" | "show" | "ask" | "end" | "putoff" | "undo" | "unheard";
	/** For "later": how many minutes, where he said. */
	minutes?: number;
	/** Whether his answer says that the thing is done already. */
	done?: boolean;
}

export interface Answer {
	/** Its item's id, or the hypervisor's. */
	item: string;
	/** His lines, as the transcription heard them. */
	words: string;
	/** What the voice last said before them. */
	asked: string;
	/** Where it waited for his yes: what the voice said back, and that yes. */
	confirmed?: { saidBack: string; yes: string };
	/** It sets going what a revert does not undo. */
	lasting?: boolean;
	/** The title of the item it was taken for, or had gone to, where the hypervisor has it instead. */
	instead?: string;
	/** Nobody could tell whom it is for, so the hypervisor has it: the title of the item it may be for. */
	perhaps?: string;
	/** Takes back the answer of these words, which had gone to this item. */
	takesBack?: boolean;
	/** It says that the thing is done: it is his word on it, and takes it off his list. */
	done?: boolean;
	/** It puts the thing off: it goes to the hypervisor, which works out until when. */
	later?: boolean;
}

/** What he said, his lines `from` to `to`, while it is worked out whom it is for. */
export interface Placing {
	/** As it would go out to the item it may be for. */
	answer: Answer;
	from: number;
	to: number;
	/** It puts its item off as well. */
	rests?: boolean;
	/** He was asked already whom it is for. */
	asked?: boolean;
}

/** Whom his words are for, as the mind has it. */
export interface Place {
	/** An item's id, the hypervisor's, or `HIMSELF`; none where it cannot tell. */
	to?: string;
	/** The line at which what is for `to` begins: what he said before it is for the hypervisor. */
	from?: number;
	/** He says that the thing is settled already. */
	done?: boolean;
}

export type Event =
	/** What is on his list; and what is off it for now, by its id, each with how. */
	| { type: "waiting"; items: Waiting[]; away?: Record<string, string> }
	| { type: "opened" }
	| { type: "closed" }
	/** The microphone heard what may be him while no line is open. */
	| { type: "stirred" }
	| { type: "heard" | "said"; text: string }
	/** The voice hands over what it cannot do itself. */
	| { type: "handed"; ask: string }
	| { type: "decided"; heard: number; decision: Decision }
	/** What he said could not be read. */
	| { type: "misread"; heard: number }
	| { type: "sent"; answer: Answer }
	| { type: "refused"; answer: Answer; why: string }
	/** The hypervisor's word on an item he put off, where it did not put it off. */
	| { type: "word"; item: string; text: string }
	/** What the mind has at hand on an item, for his questions. */
	| { type: "briefed"; item: string; version: string; text: string }
	/** The mind's answer to a question. */
	| { type: "replied"; ask: string; text: string }
	/** The mind's word on whom his words are for. */
	| { type: "placed"; placing: Placing; place: Place }
	| { type: "tick" }
	| { type: "stop" };

export type Effect =
	/** Opens the voice's line; `say` is what it starts with. */
	| { type: "open"; say: string }
	| { type: "close" }
	/** Tells the voice what to do now. */
	| { type: "instruct"; text: string }
	/** Gives the voice what it may need, unspoken. */
	| { type: "know"; text: string; ask?: string }
	/** Has the voice say what is in `text`, in its own words. */
	| { type: "tell"; text: string; ask?: string }
	/** Reads what he said; `heard` names how far. */
	| { type: "decide"; heard: number }
	| { type: "deliver"; answer: Answer }
	/** To the foot of his list. */
	| { type: "skip"; item: string }
	| { type: "show"; item: string }
	/** Passes his question, about `item`, to the mind. */
	| { type: "ask"; ask: string; item?: string; words: string }
	/** Asks the mind whom his words are for. */
	| { type: "place"; placing: Placing }
	/** Shows on the page that he hears nothing, and what to do about it. */
	| { type: "unheard" }
	/** The talk is over: at once, or once the voice has said its `farewell`. */
	| { type: "end"; farewell: boolean };

export interface State {
	items: Waiting[];
	/** Whether the hub has said what waits, and the voice has said its first word of it. */
	counted: boolean;
	begun: boolean;
	/** The version of each item answered or passed over in this talk. */
	done: Record<string, string>;
	/** The items the voice has the material of, on the line that is open. */
	told: string[];
	/** What is known beyond the queue's text, by the item's id and version. */
	briefs: Record<string, string>;
	/** The item in hand. */
	current?: string;
	lines: Line[];
	line: "closed" | "opening" | "open";
	/** How often he was heard, and how far that is read and is being read. */
	heard: number;
	read: number;
	reading?: number;
	/** The last of his lines that was read: nothing is added to it any more. */
	seen: number;
	/** The first line the next reading is of: the one after `seen`, or that one itself where it is read again. */
	fresh: number;
	/** The last line that has gone into an answer: no later answer takes it again. */
	taken: number;
	/** The lines that are part of none. */
	asides: number[];
	/** The lines that were read as saying what a revert does not undo: an answer with one of them waits for his yes, whichever item it turns out to be about. */
	lasting: number[];
	/** What he answered last, which he may add to. */
	answered: Waiting[];
	/** What arrived of late, which he may take back; and what he takes back before the hub has said whether it arrived. */
	arrived: Answer[];
	recalled: Answer[];
	/** How often the voice was heard; and for each item it was told to bring up, how often by then. */
	voiced: number;
	raised: Record<string, number>;
	/** What is off his list, by its id, each with how, as the hub has it. */
	away: Record<string, string>;
	/** What he put off in this talk, by its id. */
	resting: Record<string, Resting>;
	/** No item is brought up before this; `hushed` where he asked for it, so that not even a new one is. */
	quietUntil: number;
	hushed: boolean;
	/** An answer that waits a moment for the rest of it, made of his lines `from` to `to`; `rests` where it puts its item off as well, `lost` where the mind could not place its first words, so that it goes there whatever the rest is read as. */
	holding?: { answer: Answer; from: number; to: number; due: number; unsure?: boolean; lost?: boolean; rests?: boolean };
	/** An answer that waits for his word, made of his lines from `from` on; `after` is the line it was asked for at. What he adds to it is held, and then waits with it as one. It waits for his yes, since it sets going what a revert does not undo, or, with `asksWhom`, for him to say whom it is for; `rests` where it puts its item off as well. */
	pending?: { answer: Answer; from: number; after: number; asksWhom?: boolean; rests?: boolean };
	/** What is with the mind, which works out whom it is for. */
	placing: Placing[];
	/** Answers with the hub. */
	sending: Answer[];
	/** Answers the hub has not taken, each with why. */
	unsent: { answer: Answer; why: string }[];
	/** What the voice handed over and is not read yet. */
	handed?: string;
	/** What it handed over on the line that is open, and is with the mind. */
	asking: string[];
	/** When the line was last of use. */
	used: number;
	/** He wants the talk to end; `over` once it has. */
	ending: boolean;
	over: boolean;
}

/** An item he put off. He is told of it whenever `away` has it otherwise than he knows. */
interface Resting {
	title: string;
	/** How it was off his list when he was last told; none while it was on it. */
	known?: string;
	/** Until when, in epoch ms, something is to come of what he said; none once it has. */
	due?: number;
	/** Why the hypervisor did not put it off, until he is told. */
	word?: string;
	/** He was told that, and may have another time in mind. */
	refused?: boolean;
}

/** `answered` holds the version of each item he answered in the talks before: it comes up again once it changes. */
export const start = (now: number, answered: Record<string, string> = {}): State => ({ items: [], counted: false, begun: false, done: answered, arrived: [], recalled: [], voiced: 0, raised: {}, away: {}, resting: {}, told: [], briefs: {}, lines: [], line: "closed", heard: 0, read: 0, seen: 0, fresh: 1, taken: 0, asides: [], lasting: [], answered: [], quietUntil: 0, hushed: false, placing: [], sending: [], unsent: [], asking: [], used: now, ending: false, over: false });

/** How long after his last word what he said is read, and how long where the voice has handed it over, which it does once he is done. */
const SETTLE_MS = 900;
const HANDED_MS = 250;
/** How long after his last word an answer waits for more of it. */
const HOLD_MS = 2200;
/** The same for what he says to the hypervisor: he thinks aloud, with pauses. */
const THINKS_MS = 6000;
/** How long nobody has spoken before an item is brought up. */
const LULL_MS = 2500;
/** How long an open line may be of no use before it is closed: it costs as long as it is open. */
const REST_MS = 20_000;
/** How long the hypervisor may take to put an item off. Nothing tells of a window that hangs, or of a model that does not answer. */
export const RESTS_MS = 3 * 60_000;
/** How long he is left alone after "not now" where he named no time, and after he did not answer. */
const LATER_MS = 20 * 60_000;
/** Words of one speaker further apart than this are two lines. */
const PAUSE_MS = 1500;
/** What has a sound, as a full stop has not. */
const SOUNDS = /[\p{L}\p{N}]/u;
/** The items whose material a line opens with. */
const OPENS_WITH = 8;
/** How many of the last answered he may still add to. */
const ADDS_TO = 3;

/** The items still to be spoken of, the most important first. */
export const left = (state: State) => state.items.filter((item) => state.done[item.id] !== item.version);
export const itemOf = (state: State, id?: string) => (id === HYPERVISOR.id ? HYPERVISOR : undefined) ?? state.items.find((item) => item.id === id) ?? state.answered.find((item) => item.id === id);
const versionOf = ({ id, version }: Pick<Waiting, "id" | "version">) => `${id} ${version}`;
/** What the voice is told of an item: what the queue has, and what the mind found out. */
export const materialOf = (state: State, item: Waiting) => [item.material, state.briefs[versionOf(item)] && `What you may need when he asks, and do not tell unasked:\n${state.briefs[versionOf(item)]}`].filter(Boolean).join("\n");
/** The items the mind is to have read before he asks: the one in hand, and the next. */
export const toBrief = (state: State) => [itemOf(state, state.current), left(state).find((item) => !item.minor && item.id !== state.current)].filter((item) => item !== undefined && !(versionOf(item) in state.briefs)) as Waiting[];
const pressing = (state: State) => left(state).find((item) => !item.minor);
/** Whether one of his lines `from` to `to` was read as saying what a revert does not undo. */
const lastingIn = (state: State, from: number, to: number) => state.lasting.some((n) => n >= from && n <= to);
/** Whether an answer of his lines `from` to `to` waits for his yes. One that only puts its item off never does: he hears what became of it, and can take it back. */
const needsYes = (state: State, { later }: Answer, from: number, to: number) => !later && lastingIn(state, from, to);
/** Whether the mind is to say whom an answer is for. What he says is done sets nothing going, so where it was read as both, that is for the mind too. */
const doubtful = (state: State, { answer: { item, done }, from, to, unsure, lost }: NonNullable<State["holding"]>) => unsure || lost || item === HYPERVISOR.id || !spokenOf(state, item) || (done === true && lastingIn(state, from, to));
/** Whether the talk has spoken of `item`: the voice brought it up, or one of them named it. */
function spokenOf(state: State, id: string): boolean {
	const item = itemOf(state, id);
	return state.voiced > (state.raised[id] ?? Infinity) || (item !== undefined && !(state.raised[id] === Infinity) && state.lines.some(({ text }) => names(text, item, [...state.items, ...state.answered])));
}
const lastOf = (state: State, who: Line["who"]) => state.lines.findLast((line) => line.who === who);

/** When the talk next wants a tick, or never. */
export function due(state: State): number {
	if (state.over) return Infinity;
	return Math.min(readAt(state), releaseAt(state), newsAt(state), bringAt(state), state.line === "open" && !state.asking.length && !state.placing.length ? state.used + REST_MS : Infinity);
}
const readAt = (state: State) => (state.read < state.heard && state.reading === undefined ? lastOf(state, "max")!.to + (state.handed ? HANDED_MS : SETTLE_MS) : Infinity);
const releaseAt = (state: State) => (state.holding && state.read === state.heard ? state.holding.due : Infinity);
/** An item in hand holds the next one back only while the line is open: it closed because he did not answer. */
function bringAt(state: State): number {
	if (busy(state) || (state.line === "open" && state.current) || !(pressing(state) || (state.counted && !state.begun))) return Infinity;
	return Math.max(state.quietUntil, lullAt(state));
}
/** Whether something is still to come of what was last said. */
const busy = (state: State) => state.ending || state.line === "opening" || state.holding || state.pending || state.placing.length || state.sending.length || state.handed || state.asking.length || state.read < state.heard;
const lullAt = (state: State) => (state.line === "open" ? Math.max(...state.lines.slice(-2).map((line) => line.to), 0) + LULL_MS : 0);
/** When he is to hear of what he put off. */
function newsAt(state: State): number {
	const at = Math.min(...Object.entries(state.resting).map(([id, one]) => (one.word !== undefined || state.away[id] !== one.known ? 0 : (one.due ?? Infinity))));
	return at === Infinity || busy(state) ? Infinity : Math.max(at, lullAt(state), state.hushed ? state.quietUntil : 0);
}

export function step(state: State, event: Event, now: number): [State, Effect[]] {
	if (state.over && event.type !== "sent" && event.type !== "refused") return [state, []];
	const [next, effects] = after(state, event, now);
	// Once it is over, only what became of his answers still counts, and nobody hears of it.
	if (state.over) return [next, effects.filter(({ type }) => type === "deliver")];
	return [effects.some(({ type }) => type === "open") ? { ...next, line: "opening" } : next, effects];
}

function after(state: State, event: Event, now: number): [State, Effect[]] {
	switch (event.type) {
		case "waiting":
			return waiting(state, event.items, event.away ?? {});
		case "stirred":
			return state.line === "closed" && !state.ending ? [{ ...state, used: now }, [{ type: "open", say: STIRRED }]] : [state, []];
		case "opened":
			return [{ ...state, line: "open", told: opensWith(state).map(({ id }) => id), used: now }, []];
		case "closed":
			return closed(state, now);
		case "heard":
			return [{ ...spoken(state, "max", event.text, now), heard: state.heard + (SOUNDS.test(event.text) ? 1 : 0) }, []];
		case "said":
			return [{ ...spoken(state, "voice", event.text, now), voiced: state.voiced + (SOUNDS.test(event.text) ? 1 : 0) }, []];
		case "handed":
			if (state.read === state.heard && (lastOf(state, "max")?.n ?? 0) <= state.taken) return [state, [{ type: "know", ask: event.ask, text: "That is being taken care of: you are told what became of it." }]];
			// Read again even where his words were, or were read as an aside: now the voice says it cannot do what he asked.
			return [{ ...state, fresh: Math.min(state.fresh, lastOf(state, "max")!.n), asides: state.asides.filter((n) => n !== lastOf(state, "max")!.n), handed: event.ask, read: Math.min(state.read, Math.max(0, state.heard - 1)), used: now }, []];
		case "decided":
			if (event.heard !== state.heard) return [{ ...state, reading: undefined }, []];
			return seen(decided({ ...state, read: state.heard, reading: undefined, used: now }, event.decision, now), event.decision.holds === "aside");
		case "misread":
			return event.heard === state.heard ? [{ ...state, read: state.heard, reading: undefined, handed: undefined, used: now }, voice(state, "What he just said could not be taken in, and nothing was sent. Say so, and ask him to say it again.")] : [{ ...state, reading: undefined }, []];
		case "sent":
			return sent(state, event.answer, now);
		case "refused":
			return refused(state, event.answer, event.why, now);
		case "word": {
			const { due, ...known } = state.resting[event.item] ?? { title: title(state, event.item), known: state.away[event.item] };
			return [{ ...state, resting: { ...state.resting, [event.item]: { ...known, word: event.text } } }, []];
		}
		case "briefed": {
			const next = { ...state, briefs: { ...state.briefs, [versionOf({ id: event.item, version: event.version })]: event.text } };
			const item = itemOf(next, event.item);
			return [next, state.line === "open" && item && state.told.includes(item.id) ? [{ type: "know", text: `On "${item.title}", for when he asks:\n${event.text}` }] : []];
		}
		case "replied":
			if (state.line === "open" && state.asking.includes(event.ask)) return [{ ...state, asking: state.asking.filter((ask) => ask !== event.ask), used: now }, [{ type: "tell", text: event.text, ask: event.ask }]];
			return [{ ...state, asking: state.asking.filter((ask) => ask !== event.ask), used: now }, voice(state, `The hypervisor has this for him; tell him: ${event.text}`)];
		case "tick":
			return tick(state, now);
		case "placed":
			return placed(state, event.placing, event.place, now);
		case "stop":
			return stopped(state);
	}
}

/** The talk is over at once: what he answered still goes out, unless it needs a yes. Nobody waits for the mind any more, so the hypervisor has what that was to place. */
function stopped(state: State): [State, Effect[]] {
	const { holding, pending, placing } = state;
	let next: State = { ...state, holding: undefined, pending: undefined, placing: [], taken: Math.max(state.taken, holding?.to ?? 0), ending: true, over: true };
	const effects: Effect[] = [];
	const waits = [...placing.map((one) => ({ ...one, unclear: true })), ...(holding ? [{ ...holding, unclear: doubtful(state, holding) }] : pending ? [{ ...pending, to: pending.after, unclear: pending.asksWhom }] : [])];
	for (const { answer: held, from, to, unclear, ...more } of waits) {
		const answer = unclear ? unplaced(state, held) : held;
		const [rested, off] = unclear ? [next, []] : rest(next, { answer, ...more });
		const [last, out] = needsYes(state, answer, from, to) ? [kept(rested, answer, "the talk was ended before he said yes to it"), []] : deliver(rested, answer);
		next = last;
		effects.push(...off, ...out);
	}
	return [next, [...effects, { type: "end", farewell: false }]];
}

/** Where he hears nothing the talk is over at once, since nothing said to him is of use. What had not left is let go of as it stands, and what he said beside it after that. */
function unheard(state: State, read: Decision, now: number): [State, Effect[]] {
	const { holding, pending, fresh } = state;
	const answers = read.holds === "answer" || read.holds === "hypervisor";
	const over = (free: State) => stopped(decided(free, { ...read, wants: "nothing" }, now)[0]);
	// Where he was asked whom his words are for, what he says to that goes with them.
	if (pending?.asksWhom && !holding && (answers || read.word === "yes")) {
		const [last, out] = over(state);
		return [last, [{ type: "unheard" }, ...out]];
	}
	// Lines of his that are read again now go by that reading.
	const to = Math.min(holding?.to ?? 0, answers ? fresh - 1 : Infinity);
	const own = holding && { ...holding, to, answer: { ...holding.answer, ...answerOf(state, itemOf(state, holding.answer.item) ?? HYPERVISOR, holding.from, to) } };
	const [before, first] = stopped({ ...state, holding: own?.answer.words ? own : undefined, ...(own ? { pending: undefined } : {}) });
	const [last, out] = over(before);
	return [last, [...first.filter(({ type }) => type === "deliver"), { type: "unheard" }, ...out]];
}

/** After a reading of his lines from `fresh` on: they are read, and those that were an aside are part of no answer to come. One that is held keeps its own. */
function seen([state, effects]: [State, Effect[]], aside?: boolean): [State, Effect[]] {
	const { n } = lastOf(state, "max")!;
	const passed = state.lines.filter((line) => line.who === "max" && line.n >= state.fresh && line.n > Math.max(state.taken, state.holding?.to ?? 0)).map((line) => line.n);
	return [{ ...state, seen: n, fresh: n + 1, asides: aside ? [...state.asides, ...passed] : state.asides }, effects];
}
const same = (a: Answer, b: Answer) => a.item === b.item && a.words === b.words && a.takesBack === b.takesBack && a.later === b.later;
const title = (state: State, id: string) => itemOf(state, id)?.title ?? state.resting[id]?.title ?? "an earlier question";
/** Has the voice act on `text` now, over a line opened for it where none is. */
const voice = (state: State, text: string): Effect[] => (state.line === "closed" ? [{ type: "open", say: text }] : [{ type: "instruct", text }]);
/** What a line opens with the material of: the item in hand, and the first of those left. */
export const opensWith = (state: State) => [...new Set([...state.items.filter(({ id }) => id === state.current), ...foremost(state)])];
const foremost = (state: State) => left(state).slice(0, OPENS_WITH);

function waiting(state: State, items: Waiting[], away: Record<string, string>): [State, Effect[]] {
	const known = new Map(state.items.map(({ id, version }) => [id, version]));
	const fresh = items.filter((item) => known.get(item.id) !== item.version);
	// One that left the list was answered elsewhere, but for one he has answered here: its answer still needs it.
	/** What the hub refused is tried again, unless it is being tried. */
	const retried = state.unsent.map(({ answer }) => answer).filter((answer) => !state.sending.some((held) => same(held, answer)));
	const answering = [state.holding?.answer, state.pending?.answer, ...state.placing.map(({ answer }) => answer), ...state.sending, ...state.unsent.map(({ answer }) => answer)].map((answer) => answer?.item);
	// Once it is back on his list it is to come up again, whatever he said to it before.
	const next: State = { ...state, counted: true, away, done: without(state.done, ...Object.keys(away)), items: [...items, ...state.items.filter(({ id }) => answering.includes(id) && !items.some((item) => item.id === id))] };
	const gone = state.current !== undefined && !next.items.some(({ id }) => id === state.current);
	const news = state.line === "open" ? foremost(next).filter(({ id }) => fresh.some((item) => item.id === id) || !state.told.includes(id)) : [];
	return [
		{ ...next, told: [...state.told, ...news.map(({ id }) => id)], ...(gone ? { current: undefined } : {}), ...(fresh.length && !state.hushed ? { quietUntil: 0 } : {}), sending: [...state.sending, ...retried] },
		[...news.map((item): Effect => ({ type: "know", text: `This waits on him too now.\n${materialOf(next, item)}` })), ...retried.map((answer): Effect => ({ type: "deliver", answer }))],
	];
}

function spoken(state: State, who: Line["who"], text: string, now: number): State {
	// Both may speak at once, and a full stop may come late: each goes on in a line of their own.
	const own = lastOf(state, who);
	if (!SOUNDS.test(text)) return own ? { ...state, lines: state.lines.map((line) => (line === own ? { ...line, text: line.text + text } : line)) } : state;
	// What was read stays as it was read: what comes after it is a line of its own.
	const lines = own && now - own.to < PAUSE_MS && !(who === "max" && own.n <= state.seen) ? state.lines.map((line) => (line === own ? { ...line, text: line.text + text, to: now } : line)) : [...state.lines, { n: state.lines.length + 1, who, text: text.trimStart(), at: now, to: now }];
	return { ...state, lines, used: now };
}

function closed(state: State, now: number): [State, Effect[]] {
	// He was told that an answer waiting for his yes has not gone out; its item is brought up again.
	const [free, out] = state.pending && !state.holding ? unsaid(state) : [state, []];
	const shut: State = { ...free, line: "closed", told: [], reading: undefined, handed: undefined, asking: [] };
	// Nobody knows an item that would bring this one up again.
	const lost = state.pending?.asksWhom && !state.holding && !out.length ? nothingOf(state.pending.answer) : "";
	// What he said before his goodbye still goes its way, and he is told where it did not arrive.
	if (state.ending) return shut.holding || shut.placing.length || shut.sending.length || shut.read < shut.heard ? [shut, lost ? voice(shut, lost) : out] : goOn(shut, lost, now);
	return [state.current && !state.hushed ? { ...shut, quietUntil: Math.max(state.quietUntil, now + LATER_MS) } : shut, lost ? voice(shut, lost) : out];
}

function tick(state: State, now: number): [State, Effect[]] {
	if (now >= readAt(state)) return [{ ...state, reading: state.heard }, [{ type: "decide", heard: state.heard }]];
	if (now >= releaseAt(state)) return release(state, now);
	if (now >= newsAt(state)) return news(state, now);
	if (now >= bringAt(state)) {
		const next = { ...state, begun: true, hushed: false };
		const item = pressing(state);
		// A talk with nothing to tell says that much, or its silence would look like a fault.
		return item ? bring(next, item, "", now) : [{ ...next, used: now }, voice(state, nothingPresses(state))];
	}
	if (state.line === "open" && !state.asking.length && !state.placing.length && now >= state.used + REST_MS) {
		if (!state.pending) return [{ ...state, used: now }, [{ type: "close" }]];
		const [free, out] = unsaid({ ...state, current: undefined, hushed: true, quietUntil: now + LATER_MS, used: now });
		return out.length ? [free, out] : goOn(free, heldBack(state), now);
	}
	return [state, []];
}

/** Tells him what became of what he put off, by what his list shows, or the hypervisor's word where it put nothing off, or that nothing came. */
function news(state: State, now: number): [State, Effect[]] {
	const said: string[] = [];
	const resting: State["resting"] = {};
	/** The first of those not put off, which he now has to say something to. */
	let open: string | undefined;
	for (const [id, one] of Object.entries(state.resting)) {
		const { title, word } = one;
		const how = state.away[id];
		const onList = state.items.some((item) => item.id === id);
		const changed = how !== one.known;
		const lapsed = !changed && word === undefined && now >= (one.due ?? Infinity);
		if (!changed && word === undefined && !lapsed) {
			resting[id] = one;
			continue;
		}
		if (changed && how) said.push(`"${title}" is off his list now, ${how}: tell him in a few words, a day as one says it aloud.`);
		if (changed && !how && onList) said.push(`"${title}" is on his list again: say so in a few words.`);
		if (word !== undefined) said.push(`You did NOT put "${title}" off as he wanted, for this: ${word}\nTell him so plainly, and what you need of him.`);
		if (lapsed) said.push(how ? `"${title}" is off his list as it was before, ${how}: tell him in a few words, a day as one says it aloud.` : `Nothing has come of his putting "${title}" off, and it is ${onList ? "still on his list" : "gone from his list"}. Tell him so plainly, and that your window has his words.`);
		if (word !== undefined && onList) open ??= id;
		// One that is back on his list, or was answered elsewhere, is settled.
		if (how || word !== undefined || lapsed) resting[id] = { title, ...(how ? { known: how } : {}), ...(word === undefined ? {} : { refused: true }) };
	}
	const next: State = { ...state, resting, hushed: false, used: now, ...(open === undefined ? {} : { current: state.current ?? open, done: without(state.done, open) }) };
	if (!said.length) return [next, []];
	const all = `${said.join("\n")} `;
	return next.current ? [next, voice(next, all)] : goOn(next, all, now);
}

/** Brings `item` up, after `first` where there is something to say before it. */
function bring(state: State, item: Waiting, first: string, now: number): [State, Effect[]] {
	const say = `${first}Bring this up now, in two or three short spoken sentences: what it is about, then what it needs of him.${item.page ? " Its page is on his screen now." : ""}\n${materialOf(state, item)}`;
	const shown: Effect[] = item.page ? [{ type: "show", item: item.id }] : [];
	return [{ ...state, current: item.id, raised: { ...state.raised, [item.id]: Math.min(state.voiced, state.raised[item.id] ?? Infinity) }, used: now, quietUntil: 0 }, [...shown, ...voice(state, say)]];
}
const nothingPresses = (state: State) => `${left(state).length ? `Nothing that presses is left, only ${left(state).length} smaller things he can ask for` : "Nothing else waits on him"}: say so in a few words, then stay silent unless he speaks.`;

/** Goes on after `first`: to the next item, one that presses unless he asked for more, or to the end of the talk. */
function goOn(state: State, first: string, now: number, more = false): [State, Effect[]] {
	if (state.holding || state.pending || state.placing.length || state.sending.length || (state.ending && state.read < state.heard)) return [state, first ? voice(state, first) : []];
	if (state.ending && state.line === "closed" && !first) return [{ ...state, over: true }, [{ type: "end", farewell: true }]];
	if (state.ending) return [{ ...state, over: true }, [...voice(state, `${first}He is ending the talk: say goodbye in two or three words.`), { type: "end", farewell: true }]];
	const next = pressing(state) ?? (more ? left(state)[0] : undefined);
	if (state.line !== "open") return [state, first ? voice(state, first) : []];
	if (next && now >= state.quietUntil) return bring(state, next, first, now);
	const rest = state.hushed ? "He does not want more now: say one word of understanding, then nothing until you are told to." : next ? "" : nothingPresses(state);
	return [state, first || rest ? [{ type: "instruct", text: `${first}${rest}` }] : []];
}

const pass = (state: State, id?: string): State => {
	const item = itemOf(state, id);
	return { ...state, current: state.current === id ? undefined : state.current, done: item ? { ...state.done, [item.id]: item.version } : state.done };
};
const without = <T>(all: Record<string, T>, ...ids: string[]): Record<string, T> => Object.fromEntries(Object.entries(all).filter(([id]) => !ids.includes(id)));
const hush = (state: State, minutes: number | undefined, now: number): State => ({ ...state, current: undefined, hushed: true, quietUntil: now + (minutes ? minutes * 60_000 : LATER_MS) });

function decided(state: State, read: Decision, now: number): [State, Effect[]] {
	if (read.wants === "unheard") return unheard(state, read, now);
	// What was passed on is passed on, however it is read again.
	const decision: Decision = lastOf(state, "max")!.n > state.taken || read.holds === "aside" ? read : { ...read, holds: "nothing" };
	const about = decision.item ?? state.current;
	const item = decision.item === null ? undefined : itemOf(state, about);
	// Where what he said begins: not after the lines this reading is of.
	const first = Math.min(decision.from ?? Infinity, state.fresh);
	const { n: last } = lastOf(state, "max")!;
	const rests = decision.wants === "putoff" && last > state.taken ? item : undefined;
	// What answers no item has no session to go to. What he says to the hypervisor beside putting an item off goes to it with that.
	const to = decision.holds === "answer" ? (item ?? HYPERVISOR) : decision.holds === "hypervisor" && !rests ? HYPERVISOR : undefined;
	/** He was asked whom his words are for, and says it, or says more. */
	const says = state.pending?.asksWhom && !state.holding && (to || rests || decision.word === "yes");
	const { handed: ask } = state;
	const asks = ask !== undefined && decision.wants === "ask";
	const wants = asks ? "nothing" : decision.wants;
	const settled: Effect[] = asks
		? [{ type: "ask", ask, ...(item ? { item: item.id } : {}), words: textOf(state.lines.filter((line) => line.who === "max" && line.n >= Math.min(first, breath(state)))) }]
		: // Whatever else he wants, the voice need not wait for the hypervisor.
			ask
			? [{ type: "know", ask, text: to ? "That is being passed on, and you are told where to: talk it over with him meanwhile if he expects a word on it." : rests ? `His putting "${rests.title}" off is being passed on, and is not done yet: say at most "okay", and you are told until when.` : "Nothing had to be looked up. Answer him yourself if he expects an answer." }]
			: [];
	// One further down his queue: the voice has read no more of it than its name.
	if (item && state.line === "open" && !state.told.includes(item.id)) settled.push({ type: "know", text: `He speaks of this one.\n${materialOf(state, item)}` });
	let next: State = { ...state, told: item ? [...new Set([...state.told, item.id])] : state.told, handed: undefined, asking: asks ? [...state.asking, ask] : state.asking, ending: wants === "end" || (state.ending && (wants === "nothing" || wants === "later")) };
	const and = ([after, effects]: [State, Effect[]]): [State, Effect[]] => [after, [...settled, ...effects]];

	if (state.pending && !says && !state.holding && !to && decision.holds !== "hypervisor") {
		const { answer, after } = state.pending;
		if (decision.word === "yes" && (decision.saidBack || wants !== "end")) {
			const saidBack = state.lines.filter((line) => line.who === "voice" && line.n > after);
			const yes = state.lines.filter((line) => line.who === "max" && line.n > (saidBack[0]?.n ?? Infinity));
			if (!decision.saidBack || !yes.length) return and([next, voice(next, readBack(next, answer))]);
			const heard = saidBack.filter((line) => line.n < yes.at(-1)!.n);
			return and(deliver({ ...next, pending: undefined, taken: yes.at(-1)!.n }, { ...answer, lasting: true, confirmed: { saidBack: textOf(heard), yes: textOf(yes) } }));
		}
		if (decision.word === "no" || ["next", "later", "end", "undo", "putoff"].includes(wants)) {
			const [free, out] = unsaid(next, decision.word !== "no" && wants !== "undo");
			const off = wants === "putoff" && last > state.taken ? (item ?? itemOf(state, answer.item)) : undefined;
			next = out.length || state.pending.asksWhom || off?.id === answer.item ? free : pass(free, answer.item);
			// Where he was asked whom his words are for, these may turn out to be an answer to somebody, and then wait for his yes.
			if (state.pending.asksWhom && decision.lasting) next = { ...next, lasting: [...next.lasting, last] };
			if (off && off !== HYPERVISOR) return and([hold(next, off, first, { rests: true }), out.length ? out : voice(next, heldBack(state))]);
			if (wants === "later") next = hush(next, decision.minutes, now);
			// It goes on once the hub has said that the hypervisor has it.
			return and(out.length ? [next, out] : goOn(next, heldBack(state), now));
		}
	}
	if (wants === "undo") {
		// What he says instead in the same breath is an answer of its own.
		const [free, out] = undo(next, item, to ? Math.max(Math.min(decision.from ?? Infinity, lastOf(state, "max")!.n), state.fresh) - 1 : Infinity, now);
		if (!to) return and([free, out.length ? out : [{ type: "know", text: "Nothing of his is on its way or was passed on: there is nothing to take back." }]]);
		next = free;
		settled.push(...out);
	}
	const whom = to ?? rests ?? (says ? HYPERVISOR : undefined);
	if (whom) {
		const [free, out]: [State, Effect[]] = says ? [next, []] : besides(next, whom, Math.min(decision.from ?? Infinity, last), !to);
		// What he said since the last reading is one answer, whatever the voice put in between.
		next = hold(free, whom, first, { answers: to !== undefined && !(says && decision.word === "yes"), rests: rests !== undefined, done: to !== undefined && to !== HYPERVISOR && decision.done, unsure: decision.unsure });
		if ((to || says) && decision.lasting) next = { ...next, lasting: [...next.lasting, last] };
		if (wants === "later") next = { ...hush(next, decision.minutes, now), current: next.current };
		return and([next, [...out, ...(wants === "show" ? show(item) : [])]]);
	}
	if (wants === "show") return and([next, show(item)]);
	if (wants === "next") {
		if (left(next).some(({ id }) => id === about)) settled.push({ type: "skip", item: about! });
		return and(goOn(pass(next, about), "", now, true));
	}
	if (wants === "later") return and(goOn(hush(next, decision.minutes, now), "", now));
	if (wants === "end") return and(goOn(next, "", now));
	return and(next.ending ? goOn(next, "", now) : [next, []]);
}

/** Holds what he said, from line `first` on where it is not in an answer yet, as one for `item` for the rest of it to come: it `answers` the item, puts it off (`rests`), or both, as what is held for it already does. */
function hold(state: State, item: Waiting, first: number, { answers = false, rests = false, done = false, unsure = false }): State {
	const { n, to } = lastOf(state, "max")!;
	const held = state.holding ?? (state.pending?.asksWhom ? state.pending : undefined);
	const from = Math.min(state.pending?.from ?? Infinity, Math.max(Math.min(first, held?.from ?? Infinity), state.taken + 1));
	const answered = answers || (held !== undefined && !held.answer.later);
	// What is done is not put off any more.
	const off = !done && (rests || held?.rests || held?.answer.later);
	const answer: Answer = { ...answerOf(state, item, from, n), ...(done ? { done } : {}), ...(answered ? {} : { later: true }) };
	return { ...state, holding: { answer, from, to: n, due: to + (item === HYPERVISOR && !state.pending?.asksWhom ? THINKS_MS : HOLD_MS), unsure: unsure || (!answers && state.holding?.unsure), ...(state.holding?.lost || state.pending?.asksWhom ? { lost: true } : {}), ...(answered && off ? { rests: true } : {}) } };
}

/** The first of the lines he said since the voice last spoke, and since his last answer: a question takes him several breaths. */
function breath(state: State): number {
	const last = lastOf(state, "max")!.n;
	const before = state.lines.findLast((line) => line.who === "voice" && line.n < last)?.n ?? 0;
	return state.lines.find((line) => line.who === "max" && line.n > Math.max(before, state.taken))?.n ?? last;
}

/** Lets go of what has not left where he now speaks of another `item`, from line `from` on, or puts off (`later`) the one whose answer waits for his yes: it goes out with the lines before, or he is told that it did not. */
function besides(state: State, item: Waiting, from: number, later: boolean): [State, Effect[]] {
	const { holding, pending } = state;
	const other = itemOf(state, holding?.answer.item ?? pending?.answer.item);
	if (!other || (other.id === item.id && !(later && pending))) return [state, []];
	const again = other.id === item.id || other === HYPERVISOR ? "" : "It comes up again.";
	if (!holding) {
		const [free, out] = unsaid(state);
		return [free, out.length ? out : voice(free, nothingSent(state, pending!.answer) + again)];
	}
	// A line that was read for the other stays with it, unless it was read again now.
	const own = { ...holding, to: Math.min(holding.to, Math.max(from, state.fresh) - 1) };
	const taken = { ...state, taken: Math.max(state.taken, own.to), holding: { ...own, answer: { ...holding.answer, ...answerOf(state, other, own.from, own.to) } } };
	if (!taken.holding.answer.words) return [{ ...taken, holding: undefined }, []];
	const gone: State = { ...taken, holding: undefined, pending: undefined };
	if (doubtful(state, taken.holding)) return place(gone, { ...taken.holding, asked: pending?.asksWhom });
	const [free, off] = rest(gone, taken.holding);
	const [last, out] = needsYes(state, holding.answer, own.from, own.to) ? [free, voice(free, nothingSent(state, taken.holding.answer) + again)] : deliver(free, taken.holding.answer);
	return [last, [...off, ...out]];
}

/** Lets go of the answer that waits for his word, with what he added to it. Where it waited for whom it is for, the hypervisor has it, unless he said that it is for nobody (`meant` is false); what a revert does not undo goes nowhere. */
function unsaid(state: State, meant = true): [State, Effect[]] {
	const { holding } = state;
	const { answer, from, after, asksWhom } = state.pending!;
	const free: State = { ...state, pending: undefined, holding: undefined, taken: Math.max(state.taken, holding?.to ?? 0) };
	return asksWhom && meant && !lastingIn(state, from, holding?.to ?? after) ? deliver(free, unplaced(state, holding?.answer ?? answer)) : [free, []];
}
const instead = (state: State, { words, asked, item }: Answer): Answer => ({ item: HYPERVISOR.id, words, asked, instead: title(state, item) });
const unplaced = (state: State, { words, asked, item }: Answer): Answer => ({ item: HYPERVISOR.id, words, asked, ...(item === HYPERVISOR.id ? {} : { perhaps: title(state, item) }) });
const nothingSent = (state: State, answer: Answer) => (answer.item === HYPERVISOR.id ? nothingOf(answer) : `Nothing was sent on "${title(state, answer.item)}", since he did not say yes to it: say so. `);
/** That what waited for his word, with what he added to it, was not sent. */
const heldBack = (state: State) => {
	const { answer, asksWhom } = { ...state.pending!, ...(state.holding ? { answer: state.holding.answer } : {}) };
	return asksWhom ? nothingOf(answer) : nothingSent(state, answer);
};
const nothingOf = ({ words }: Answer) => `Nothing was sent of "${words}": say so in a few words. `;

/** Asks the mind whom what he said is for, and has him hear at once that it is being looked at: the mind takes seconds. */
const place = (state: State, { answer, from, to, rests, asked }: Placing): [State, Effect[]] => {
	const placing = { answer, from, to, ...(rests ? { rests } : {}), ...(asked ? { asked } : {}) };
	return [{ ...state, placing: [...state.placing, placing] }, [{ type: "place", placing }, ...(state.line === "open" ? [{ type: "instruct", text: `Nothing has gone out of "${answer.words}" yet: whom it is for is being looked at, which takes some seconds. Say that much at once, in a few words such as "one moment, I'll see who that is for", and nothing else until you are told.` } as const] : [])]];
};

/** What he said goes to whom the mind says it is for. */
function placed(state: State, { to: last }: Placing, { to: whom, from: begins, done: settled }: Place, now: number): [State, Effect[]] {
	const placing = state.placing.find(({ to }) => to === last);
	// He took it back meanwhile.
	if (!placing) return [state, []];
	const next: State = { ...state, placing: state.placing.filter((one) => one !== placing), used: now };
	const { from, answer: guess, rests } = placing;
	if (whom === HIMSELF) return next.ending ? goOn(next, "", now) : [next, next.line === "open" ? [{ type: "instruct", text: `He said "${guess.words}" to himself, as it seems, and it was passed on to nobody: say so in a few words, so that he can say it again if he meant somebody.` }] : []];
	const item = whom === undefined ? undefined : itemOf(state, whom);
	if (!item) return unknown(next, placing, now);
	const own = item !== HYPERVISOR;
	const start = own && begins !== undefined && begins > from && begins <= last ? begins : from;
	// What he said before it is for the hypervisor, but for what a revert does not undo: that keeps to the rest, and waits for his yes with it.
	const before = answerOf(state, HYPERVISOR, from, start - 1);
	const lasts = lastingIn(state, from, start - 1);
	const splits = before.words && !lasts && answerOf(state, item, start, last).words;
	const cut = splits ? start : from;
	const done = settled && !lasts;
	const answer: Answer = { ...answerOf(state, item, cut, last), ...(done && own ? { done } : {}), ...(guess.later && own && !done ? { later: true } : {}) };
	const [led, first] = splits ? deliver(next, before) : [next, []];
	const [rested, off] = own && !done ? rest(led, { answer, rests }) : [led, []];
	const and = ([after, effects]: [State, Effect[]]): [State, Effect[]] => [after, [...first, ...off, ...effects]];
	// What has happened already sets nothing going.
	if (done || !needsYes(state, answer, cut, last)) return and(deliver(rested, answer));
	return and(waitsFor(state, last) ? [{ ...rested, pending: { answer, from: cut, after: state.lines.at(-1)!.n } }, voice(state, readBack(state, answer))] : [rested, voice(state, nothingOf(answer))]);
}
/** Whether what he said up to line `last` can still wait for a word of his: nothing he said since is held or has gone its way. */
const waitsFor = (state: State, last: number) => !state.pending && !state.holding && state.taken === last;

/** The mind cannot tell whom `placing` is for: he is asked, once, unless he has said more meanwhile, which goes to the mind with it. Then the hypervisor has it, but for what a revert does not undo. */
function unknown(state: State, { answer, from, to, rests, asked }: Placing, now: number): [State, Effect[]] {
	const { holding } = state;
	if (holding && state.taken === to) {
		const { later, ...both } = { ...holding.answer, ...answerOf(state, itemOf(state, holding.answer.item) ?? HYPERVISOR, from, holding.to) };
		const only = later && answer.later;
		const off = later || holding.rests || answer.later || rests;
		return [{ ...state, taken: from - 1, holding: { ...holding, from, lost: true, answer: { ...both, ...(only ? { later } : {}) }, ...(off && !only ? { rests: true } : {}) } }, []];
	}
	if (waitsFor(state, to) && !asked && !state.ending) return [{ ...state, pending: { answer, from, after: state.lines.at(-1)!.n, asksWhom: true, ...(rests ? { rests } : {}) } }, voice(state, `Nothing has gone out yet, since it is not clear whom he meant with "${answer.words}". Ask him in one short sentence whom or what that is for.`)];
	if (!lastingIn(state, from, to)) return deliver(state, unplaced(state, answer));
	return state.current && !state.ending ? [state, voice(state, nothingOf(answer))] : goOn(state, nothingOf(answer), now);
}

/** Takes back the answer that has not left, or else what he answered last, or last to `item`, of his lines up to `until`: its session is told, and the hypervisor has the words. Does nothing where there is nothing to take back. */
function undo(state: State, item: Waiting | undefined, until: number, now: number): [State, Effect[]] {
	const { holding, pending, placing } = state;
	if (pending && !holding) return [unsaid(state, false)[0], voice(state, heldBack(state))];
	if (holding) return [{ ...state, holding: undefined, pending: undefined, taken: Math.max(state.taken, Math.min(holding.to, until)) }, voice(state, holding.lost || holding.answer.item === HYPERVISOR.id ? nothingOf(holding.answer) : `Nothing was sent on "${title(state, holding.answer.item)}": say so in a few words.`)];
	const out = [...state.arrived, ...state.unsent.map(({ answer }) => answer), ...state.sending].filter((answer) => !answer.takesBack);
	const named = out.findLast((one) => one.item === item?.id);
	const looked = placing.at(-1);
	if (looked && (!named || looked.answer.item === named.item)) return [{ ...state, placing: placing.slice(0, -1) }, voice(state, nothingOf(looked.answer))];
	const answer = named ?? out.at(-1);
	if (!answer) return [state, []];
	if (state.sending.includes(answer)) return [{ ...state, recalled: [...state.recalled, answer] }, [{ type: "know", text: "It is taken back as soon as it has arrived: you are told." }]];
	return takeBack(state, answer, now);
}
function takeBack(state: State, answer: Answer, now: number): [State, Effect[]] {
	const { item: id, later } = answer;
	const next: State = { ...state, done: without(state.done, id), ...(later ? {} : { raised: { ...state.raised, [id]: Infinity } }), recalled: state.recalled.filter((one) => !same(one, answer)), arrived: state.arrived.filter((one) => !same(one, answer)), unsent: state.unsent.filter((held) => !same(held.answer, answer)), quietUntil: Math.max(state.quietUntil, now + LULL_MS) };
	const others = id === HYPERVISOR.id || later ? [] : [instead(state, answer)];
	// One that did not arrive needs no word that it was not meant.
	const word = state.unsent.some((held) => same(held.answer, answer)) ? [] : [{ ...answer, takesBack: true }];
	const all = [...word, ...(answer.lasting ? [] : others)];
	return [{ ...next, sending: [...next.sending, ...all] }, [...all.map((answer): Effect => ({ type: "deliver", answer })), ...(all.length ? [] : voice(state, "It had not arrived, and is not sent any more: say so in a few words."))]];
}

const show = (item?: Waiting): Effect[] => (item?.page ? [{ type: "show", item: item.id }, { type: "know", text: "Its page is on his screen now." }] : [{ type: "know", text: "It has no page to show." }]);

/** Lets the held answer go: to the hub, or first to the mind, which says whom it is for, or to his yes. */
function release(state: State, now: number): [State, Effect[]] {
	const held = state.holding!;
	const { answer, from, to } = held;
	const free: State = { ...state, holding: undefined, pending: undefined, used: now };
	if (doubtful(state, held)) return place({ ...free, taken: to }, { ...held, asked: state.pending?.asksWhom });
	const next: State = { ...free, taken: lastOf(state, "max")!.n };
	const [rested, off] = rest(next, held);
	const [last, out] = needsYes(state, answer, from, to) ? [{ ...rested, pending: { answer, from, after: state.lines.at(-1)!.n } }, voice(state, readBack(state, answer))] : deliver(rested, answer);
	return [last, [...off, ...out]];
}

/** Gives the hypervisor what was `held` and puts its item off beside answering it. */
const rest = (state: State, held: { answer: Answer; rests?: boolean }): [State, Effect[]] => (held.rests ? deliver(state, { ...held.answer, later: true }) : [state, []]);

const deliver = (state: State, answer: Answer): [State, Effect[]] => [{ ...state, sending: [...state.sending, answer] }, [{ type: "deliver", answer }]];

/** Has the voice ask for his yes. */
const readBack = (state: State, answer: Answer) => `This cannot be taken back once it is done, so nothing has gone out yet. Say back to him in one sentence what exactly will be done, naming it, and ask whether to go ahead. He said "${answer.words}" to "${title(state, answer.item)}".`;

const arrived = (state: State, answer: Answer): State => ({ ...state, sending: state.sending.filter((held) => !same(held, answer)), unsent: state.unsent.filter((held) => !same(held.answer, answer)) });
const kept = (state: State, answer: Answer, why: string): State => ({ ...arrived(state, answer), unsent: [...arrived(state, answer).unsent, { answer, why }] });

function sent(state: State, answer: Answer, now: number): [State, Effect[]] {
	if (state.recalled.some((one) => same(one, answer))) return takeBack(arrived(state, answer), answer, now);
	const late = state.unsent.some((held) => same(held.answer, answer));
	const item = itemOf(state, answer.item);
	const own = item === HYPERVISOR || answer.takesBack;
	const answered = item && !own ? [...state.answered.filter(({ id }) => id !== answer.item), item].slice(-ADDS_TO) : state.answered;
	const name = title(state, answer.item);
	const known = state.away[answer.item];
	// What he put off and took back is told once his list has it: now, or when it has it back. One that is done is told as that alone.
	const resting = !answer.later ? (answer.done && !answer.takesBack ? without(state.resting, answer.item) : state.resting) : answer.takesBack && !known ? without(state.resting, answer.item) : { ...state.resting, [answer.item]: { title: name, known, ...(answer.takesBack ? {} : { due: now + RESTS_MS }) } };
	const next: State = { ...(own ? arrived(state, answer) : pass(arrived(state, answer), answer.item)), answered, resting, ...(answer.takesBack ? {} : { arrived: [...state.arrived, answer].slice(-ADDS_TO) }), used: now };
	if (answer.later && answer.takesBack && known) return [next, []];
	const said = answer.later
		? answer.takesBack
			? `"${name}" is on his list, and stays there: say so in a few words. `
			: `His words on "${name}" are with you in your window now, where you put it off by them, and you are told until when. Say at most "okay", never that it is put off or until when. `
		: answer.takesBack
		? `The one that had his words on "${name}" now knows that they were not meant for it: say so in a few words, naming it. `
		: item === HYPERVISOR
			? `What he said is with you in your window now, in his words, and you take it up there: say so in a few words${answer.instead ? `, and that nothing of it stands with "${answer.instead}"` : ""}, and never that it is done. `
			: answer.done
				? `"${name}" is marked done and off his list: say so in a few words, naming it. `
			: late
				? `His earlier answer to "${name}" has reached its session after all: say so. `
				: `His answer reached the session that asked, which starts on it now: say in a few words that it is passed on and to what, naming "${name}" so that he would hear a mistake, and never that it is done. `;
	if (next.current && !next.ending) return [next, voice(next, said)];
	return goOn(next, next.ending && next.line === "closed" ? "" : said, now);
}

function refused(state: State, answer: Answer, why: string, now: number): [State, Effect[]] {
	const known = state.unsent.some((held) => same(held.answer, answer));
	if (state.recalled.some((one) => same(one, answer))) return takeBack({ ...kept(state, answer, why) }, answer, now);
	const still = kept(state, answer, why);
	const next = { ...(answer.takesBack ? still : pass(still, answer.item)), used: now };
	const name = title(state, answer.item);
	const [what, where] = answer.item === HYPERVISOR.id ? ["What he said to you", "its window"] : answer.done ? [`His word that "${name}" is done`, "his list"] : answer.later ? [`His putting "${name}" off`, "your window"] : [`His answer to "${name}"`, "its session"];
	const said = `${answer.takesBack ? `The word that ${answer.later ? `"${name}" is to stay on his list` : `his answer to "${name}" was not meant for it`}` : what} did NOT reach ${where}: ${why}. Tell him so plainly. It is kept on the page, and tried again when something changes there. `;
	return known && !state.ending ? [next, []] : goOn(next, known ? "" : said, now);
}

/** His lines `from` to `to`, and what the voice said before them. */
function answerOf(state: State, item: Waiting, from: number, to: number): Answer {
	const his = state.lines.filter((line) => line.who === "max" && line.n >= from && line.n <= to && !state.asides.includes(line.n));
	const asked = state.lines.findLast((line) => line.who === "voice" && line.n < (his[0]?.n ?? from));
	return { item: item.id, words: textOf(his), asked: asked?.text.trim() ?? item.title };
}
/** The lines as one, each word as it came: only the blanks a transcription puts before a stop go. */
const textOf = (lines: Line[]) => lines.map((line) => line.text.trim()).join(" ").replace(/\s+(?=[,.?!;:])/g, "");

const STIRRED = "max may have just spoken: listen. If he said something to you, answer it. If it was only noise or somebody else, stay silent.";
