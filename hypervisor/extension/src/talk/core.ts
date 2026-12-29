// What a talk does next: pure, so every order of events can be tried. `step` takes the talk as it stands and one event,
// and answers with the talk after it and what to do; `due` says when it wants a `tick`. The shell (`run.ts`) does the
// doing: the voice, the reading of what he said, the hub, the page.
//
// Four rules live here. An answer is his own lines, copied: what reads the talk only points at them. It goes to an item
// the talk spoke of, or else only once he has said yes to the question whether it is meant for that one. One that sets
// going what a revert does not undo leaves only once the voice has said it back and he has said yes after that. And an
// answer is told as sent only by the hub's word, and as not sent otherwise.

import type { Act } from "../acts.ts";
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
	/** While an answer waits for his yes: what he says to it, and whether that is a clear yes to what the voice had said back. */
	word?: "yes" | "no";
	saidBack?: boolean;
	/** What else he wants. */
	wants: "nothing" | "next" | "later" | "show" | "ask" | "end" | "putoff" | "undo";
	/** For "later": how many minutes, where he said. */
	minutes?: number;
	/** For "putoff": the time he said, one the hub has a name for or "other"; none where he said none. */
	until?: Until | "other";
	/** Whether his answer says that the thing is done already. */
	done?: boolean;
}

/** The times an item is put off to by name, each as the hub has it. */
export const UNTIL = ["an hour", "tonight", "tomorrow", "three days", "a week"] as const;
export type Until = (typeof UNTIL)[number];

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
	/** Takes back the answer of these words, which had gone to this item. */
	takesBack?: boolean;
	/** It says that the thing is done: it is his word on it, and takes it off his list. */
	done?: boolean;
}

export type Event =
	/** What is on his list, and the ids of what is off it for now. */
	| { type: "waiting"; items: Waiting[]; away?: string[] }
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
	/** The hub took an act, which holds until then, in epoch seconds; or it did not, `late` where the time is past the deadline. */
	| { type: "acted"; asked: Act; until?: number }
	| { type: "unacted"; asked: Act; why: string; late?: boolean }
	/** What the mind has at hand on an item, for his questions. */
	| { type: "briefed"; item: string; version: string; text: string }
	/** The mind's answer to a question. */
	| { type: "replied"; ask: string; text: string }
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
	/** Does on his list what he said is to become of an item. */
	| { type: "act"; asked: Act }
	| { type: "show"; item: string }
	/** Passes his question, about `item`, to the mind. */
	| { type: "ask"; ask: string; item?: string; words: string }
	/** The talk is over, once the voice has said what it was just told. */
	| { type: "end" };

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
	/** What he puts off, or back on his list, and the hub has not said yet whether it did; and what he put off last, which he may take back. */
	acting: Rest[];
	rested?: Rest;
	/** The time the hub refused last as past the deadline, which he has been told. */
	late?: Act;
	/** No item is brought up before this; `hushed` where he asked for it, so that not even a new one is. */
	quietUntil: number;
	hushed: boolean;
	/** An answer that waits a moment for the rest of it, made of his lines `from` to `to`. */
	holding?: { answer: Answer; from: number; to: number; due: number; unsure?: boolean };
	/** An answer that waits for his yes, made of his lines from `from` on; `after` is the line it was asked for at. What he adds to it is held, and then waits with it as one. */
	pending?: { answer: Answer; from: number; after: number } & Doubts;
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

interface Rest {
	item: Waiting;
	asked: Act;
}

/** Why an answer needs his yes: it sets going what a revert does not undo; and it may not be meant for its item. */
interface Doubts {
	lasting: boolean;
	unmeant: boolean;
}

/** `answered` holds the version of each item he answered in the talks before: it comes up again once it changes. */
export const start = (now: number, answered: Record<string, string> = {}): State => ({ items: [], counted: false, begun: false, done: answered, arrived: [], recalled: [], voiced: 0, raised: {}, acting: [], told: [], briefs: {}, lines: [], line: "closed", heard: 0, read: 0, seen: 0, fresh: 1, taken: 0, asides: [], lasting: [], answered: [], quietUntil: 0, hushed: false, sending: [], unsent: [], asking: [], used: now, ending: false, over: false });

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
/** Whether an answer to `item` made of his lines `from` to `to` needs his yes, and why. What adds to one that waits for it needs it too. */
function doubts(state: State, item: string, { from, to, unsure }: { from: number; to: number; unsure?: boolean }): Doubts | undefined {
	const { pending } = state;
	const lasting = pending?.lasting || state.lasting.some((n) => n >= from && n <= to);
	const unmeant = item !== HYPERVISOR.id && (pending?.unmeant || unsure || !spokenOf(state, item));
	return lasting || unmeant || pending ? { lasting, unmeant } : undefined;
}
/** Whether the talk has spoken of `item`: the voice brought it up, or one of them named it. */
function spokenOf(state: State, id: string): boolean {
	const item = itemOf(state, id);
	return state.voiced > (state.raised[id] ?? Infinity) || (item !== undefined && !(state.raised[id] === Infinity) && state.lines.some(({ text }) => names(text, item, [...state.items, ...state.answered])));
}
/** Whether the hub has yet to say what became of something he said. */
const withHub = (state: State) => state.sending.length + state.acting.length > 0;
const lastOf = (state: State, who: Line["who"]) => state.lines.findLast((line) => line.who === who);

/** When the talk next wants a tick, or never. */
export function due(state: State): number {
	if (state.over) return Infinity;
	return Math.min(readAt(state), releaseAt(state), bringAt(state), state.line === "open" && !state.asking.length ? state.used + REST_MS : Infinity);
}
const readAt = (state: State) => (state.read < state.heard && state.reading === undefined ? lastOf(state, "max")!.to + (state.handed ? HANDED_MS : SETTLE_MS) : Infinity);
const releaseAt = (state: State) => (state.holding && state.read === state.heard ? state.holding.due : Infinity);
/** An item in hand holds the next one back only while the line is open: it closed because he did not answer. */
function bringAt(state: State): number {
	const busy = state.ending || state.line === "opening" || (state.line === "open" && state.current) || state.holding || state.pending || withHub(state) || state.handed || state.asking.length || state.read < state.heard;
	if (busy || !(pressing(state) || (state.counted && !state.begun))) return Infinity;
	return Math.max(state.quietUntil, state.line === "open" ? Math.max(...state.lines.slice(-2).map((line) => line.to), 0) + LULL_MS : 0);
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
			return waiting(state, event.items, event.away ?? []);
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
		case "acted":
			return acted(state, event.asked, event.until, now);
		case "unacted":
			return unacted(state, event.asked, event.why, event.late ?? false, now);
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
		case "stop": {
			// The page is gone: what he answered still goes out, unless it needs a yes.
			const over: State = { ...state, holding: undefined, pending: undefined, ending: true, over: true };
			const waits = unsent(state);
			if (!waits) return [over, [{ type: "end" }]];
			if (waits.lasting) return [kept(over, waits.answer, "the talk was ended before he said yes to it"), [{ type: "end" }]];
			const [next, out] = deliver(over, waits.unmeant ? instead(state, waits.answer) : waits.answer);
			return [next, [...out, { type: "end" }]];
		}
	}
}

/** After a reading of his lines from `fresh` on: they are read, and those that were an aside are part of no answer to come. One that is held keeps its own. */
function seen([state, effects]: [State, Effect[]], aside?: boolean): [State, Effect[]] {
	const { n } = lastOf(state, "max")!;
	const passed = state.lines.filter((line) => line.who === "max" && line.n >= state.fresh && line.n > Math.max(state.taken, state.holding?.to ?? 0)).map((line) => line.n);
	return [{ ...state, seen: n, fresh: n + 1, asides: aside ? [...state.asides, ...passed] : state.asides }, effects];
}
const same = (a: Answer, b: Answer) => a.item === b.item && a.words === b.words && a.takesBack === b.takesBack;
const title = (state: State, id: string) => itemOf(state, id)?.title ?? "an earlier question";
/** Has the voice act on `text` now, over a line opened for it where none is. */
const voice = (state: State, text: string): Effect[] => (state.line === "closed" ? [{ type: "open", say: text }] : [{ type: "instruct", text }]);
/** What a line opens with the material of: the item in hand, and the first of those left. */
export const opensWith = (state: State) => [...new Set([...state.items.filter(({ id }) => id === state.current), ...foremost(state)])];
const foremost = (state: State) => left(state).slice(0, OPENS_WITH);

function waiting(state: State, items: Waiting[], away: string[]): [State, Effect[]] {
	const known = new Map(state.items.map(({ id, version }) => [id, version]));
	const fresh = items.filter((item) => known.get(item.id) !== item.version);
	// One that left the list was answered elsewhere, but for one he has answered here: its answer still needs it.
	/** What the hub refused is tried again, unless it is being tried. */
	const retried = state.unsent.map(({ answer }) => answer).filter((answer) => !state.sending.some((held) => same(held, answer)));
	const answering = [state.holding?.answer, state.pending?.answer, ...state.sending, ...state.unsent.map(({ answer }) => answer)].map((answer) => answer?.item);
	// Once it is back on his list it is to come up again, whatever he said to it before.
	const next: State = { ...state, counted: true, done: without(state.done, ...away), items: [...items, ...state.items.filter(({ id }) => answering.includes(id) && !items.some((item) => item.id === id))] };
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
	// What he said before his goodbye still goes its way, and he is told where it did not arrive.
	if (state.ending) return shut.holding || withHub(shut) || shut.read < shut.heard ? [shut, out] : [{ ...shut, over: true }, [{ type: "end" }]];
	return [state.current && !state.hushed ? { ...shut, quietUntil: Math.max(state.quietUntil, now + LATER_MS) } : shut, out];
}

function tick(state: State, now: number): [State, Effect[]] {
	if (now >= readAt(state)) return [{ ...state, reading: state.heard }, [{ type: "decide", heard: state.heard }]];
	if (now >= releaseAt(state)) return release(state, now);
	if (now >= bringAt(state)) {
		const next = { ...state, begun: true, hushed: false };
		const item = pressing(state);
		// A talk with nothing to tell says that much, or its silence would look like a fault.
		return item ? bring(next, item, "", now) : [{ ...next, used: now }, voice(state, nothingPresses(state))];
	}
	if (state.line === "open" && !state.asking.length && now >= state.used + REST_MS) {
		if (!state.pending) return [{ ...state, used: now }, [{ type: "close" }]];
		const [free, out] = unsaid({ ...state, current: undefined, hushed: true, quietUntil: now + LATER_MS, used: now });
		return out.length ? [free, out] : goOn(free, nothingSent(state, state.pending.answer), now);
	}
	return [state, []];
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
	if (state.holding || state.pending || withHub(state) || (state.ending && state.read < state.heard)) return [state, first ? voice(state, first) : []];
	if (state.ending && state.line === "closed" && !first) return [{ ...state, over: true }, [{ type: "end" }]];
	if (state.ending) return [{ ...state, over: true }, [...voice(state, `${first}He is ending the talk: say goodbye in two or three words.`), { type: "end" }]];
	const next = pressing(state) ?? (more ? left(state)[0] : undefined);
	if (state.line !== "open") return [state, first ? voice(state, first) : []];
	if (next && now >= state.quietUntil) return bring(state, next, first, now);
	const rest = state.hushed ? "He does not want more now: say one word of understanding, then nothing until you are told to." : next ? "" : nothingPresses(state);
	return [state, first || rest ? [{ type: "instruct", text: `${first}${rest}` }] : []];
}

const pass = (state: State, id?: string): State => {
	const item = itemOf(state, id);
	return { ...state, current: state.current === id ? undefined : state.current, late: state.late?.id === id ? undefined : state.late, done: item ? { ...state.done, [item.id]: item.version } : state.done };
};
const without = (versions: Record<string, string>, ...ids: string[]) => Object.fromEntries(Object.entries(versions).filter(([id]) => !ids.includes(id)));
/** Puts `item` off until the time he said, or else until tomorrow. A time past its deadline is taken once he says it again. One his list has no name for leaves it in hand, and he is asked for another, after `first`. */
function putOff(state: State, item: Waiting, said: Decision["until"], first = ""): [State, Effect[]] {
	const late = state.late?.id === item.id ? state.late.until : undefined;
	const until = said ?? late ?? "tomorrow";
	if (until === "other") return [{ ...state, current: item.id }, voice(state, `${first}"${item.title}" is not put off yet: his list takes one of these times from a talk: ${UNTIL.join(", ")}. Ask him which.`)];
	const asked: Act = { id: item.id, act: "later", until, ...(until === late ? { past_deadline: true } : {}) };
	return [{ ...pass(state, item.id), acting: [...state.acting, { item, asked }] }, [{ type: "act", asked }]];
}
/** What the hub made of an act: told him, and gone on from. One that he need not hear of is not in `acting`. */
function acted(state: State, asked: Act, until: number | undefined, now: number): [State, Effect[]] {
	const rest = state.acting.find((one) => one.asked === asked);
	if (!rest) return [state, []];
	const free: State = { ...state, acting: state.acting.filter((one) => one !== rest), used: now };
	const { title } = rest.item;
	/** He has said meanwhile that he wants it back. */
	const undone = free.acting.some((one) => one.asked.act === "take-back" && one.asked.id === asked.id);
	const [next, said]: [State, string] =
		asked.act === "take-back"
			? [{ ...free, done: without(free.done, asked.id) }, `"${title}" is on his list again: say so in a few words. `]
			: [undone ? free : { ...free, rested: rest }, `"${title}" is put off, until ${until === undefined ? asked.until : formatLocal(new Date(until * 1000))}: say so in a few words. `];
	return next.current && !next.ending ? [next, voice(next, said)] : goOn(next, said, now);
}
function unacted(state: State, asked: Act, why: string, late: boolean, now: number): [State, Effect[]] {
	const rest = state.acting.find((one) => one.asked === asked);
	if (!rest) return [state, []];
	const free: State = { ...state, acting: state.acting.filter((one) => one !== rest), used: now };
	const { id, title } = rest.item;
	if (asked.act === "take-back") return goOn(free, `"${title}" could NOT be put back on his list: ${why}. Tell him so plainly. `, now);
	const next: State = { ...free, done: without(free.done, id), current: free.current ?? id, ...(late ? { late: asked } : {}) };
	const said = `"${title}" is NOT put off: ${why}. Tell him so plainly`;
	return next.ending ? goOn(next, `${said}. `, now) : [next, voice(next, `${said}, and ask him until when instead${late ? ", or whether he wants that time all the same" : ""}.`)];
}
const hush = (state: State, minutes: number | undefined, now: number): State => ({ ...state, current: undefined, hushed: true, quietUntil: now + (minutes ? minutes * 60_000 : LATER_MS) });

function decided(state: State, read: Decision, now: number): [State, Effect[]] {
	// What was passed on is passed on, however it is read again.
	const decision: Decision = lastOf(state, "max")!.n > state.taken || read.holds === "aside" ? read : { ...read, holds: "nothing" };
	const about = decision.item ?? state.current;
	const item = decision.item === null ? undefined : itemOf(state, about);
	// Where what he said begins: not after the lines this reading is of.
	const first = Math.min(decision.from ?? Infinity, state.fresh);
	// What answers no item has no session to go to.
	const to = decision.holds === "hypervisor" ? HYPERVISOR : decision.holds === "answer" ? (item ?? HYPERVISOR) : undefined;
	const { handed: ask } = state;
	const asks = ask !== undefined && decision.wants === "ask";
	const wants = asks ? "nothing" : decision.wants;
	const settled: Effect[] = asks
		? [{ type: "ask", ask, ...(item ? { item: item.id } : {}), words: textOf(state.lines.filter((line) => line.who === "max" && line.n >= Math.min(first, breath(state)))) }]
		: // Whatever else he wants, the voice need not wait for the hypervisor.
			ask
			? [{ type: "know", ask, text: to ? "That is being passed on, and you are told where to: talk it over with him meanwhile if he expects a word on it." : "Nothing had to be looked up. Answer him yourself if he expects an answer." }]
			: [];
	// One further down his queue: the voice has read no more of it than its name.
	if (item && state.line === "open" && !state.told.includes(item.id)) settled.push({ type: "know", text: `He speaks of this one.\n${materialOf(state, item)}` });
	let next: State = { ...state, told: item ? [...new Set([...state.told, item.id])] : state.told, handed: undefined, asking: asks ? [...state.asking, ask] : state.asking, ending: wants === "end" || (state.ending && (wants === "nothing" || wants === "later")) };
	const and = ([after, effects]: [State, Effect[]]): [State, Effect[]] => [after, [...settled, ...effects]];

	if (state.pending && !state.holding && !to) {
		const { answer, after } = state.pending;
		if (decision.word === "yes" && (decision.saidBack || wants !== "end")) {
			const saidBack = state.lines.filter((line) => line.who === "voice" && line.n > after);
			const yes = state.lines.filter((line) => line.who === "max" && line.n > (saidBack[0]?.n ?? Infinity));
			if (!decision.saidBack || !yes.length) return and([next, voice(next, readBack(next, answer, state.pending))]);
			const heard = saidBack.filter((line) => line.n < yes.at(-1)!.n);
			return and(deliver({ ...next, pending: undefined, taken: yes.at(-1)!.n }, { ...answer, lasting: state.pending.lasting, confirmed: { saidBack: textOf(heard), yes: textOf(yes) } }));
		}
		if (decision.word === "no" || ["next", "later", "end", "undo", "putoff"].includes(wants)) {
			const [free, out] = unsaid(next);
			const rests = wants === "putoff" ? (item ?? itemOf(state, answer.item)!) : HYPERVISOR;
			const [off, acts] = rests === HYPERVISOR ? [free, []] : putOff(free, rests, decision.until, out.length ? "" : nothingSent(state, answer));
			if (off.current === rests.id) return and([off, [...out, ...acts]]);
			settled.push(...acts);
			next = out.length ? off : pass(off, answer.item);
			if (wants === "later") next = hush(next, decision.minutes, now);
			// It goes on once the hub has said that the hypervisor has it.
			return and(out.length ? [next, out] : goOn(next, nothingSent(state, answer), now));
		}
	}
	if (wants === "undo") {
		// What he says instead in the same breath is an answer of its own.
		const [free, out] = undo(next, item, to ? Math.max(Math.min(decision.from ?? Infinity, lastOf(state, "max")!.n), state.fresh) - 1 : Infinity, now);
		if (!to) return and([free, out.length ? out : [{ type: "know", text: "Nothing of his is on its way or was passed on: there is nothing to take back." }]]);
		next = free;
		settled.push(...out);
	}
	if (wants === "putoff" && item) {
		const [off, acts] = putOff(next, item, decision.until);
		if (!to) return and([off, acts]);
		next = off;
		settled.push(...acts);
	}
	if (to) {
		const { n: last } = lastOf(state, "max")!;
		const [free, out] = besides(next, to, Math.min(decision.from ?? Infinity, last));
		// What he said since the last reading is one answer, whatever the voice put in between.
		const from = Math.min(free.pending?.from ?? Infinity, Math.max(Math.min(first, free.holding?.from ?? Infinity), free.taken + 1));
		const lasting = decision.lasting ? [...free.lasting, last] : free.lasting;
		next = wants === "later" ? { ...hush(free, decision.minutes, now), current: free.current } : free;
		const done = to !== HYPERVISOR && decision.done;
		next = { ...next, lasting, holding: { answer: { ...answerOf(state, to, from, last), ...(done ? { done } : {}) }, from, to: last, due: lastOf(state, "max")!.to + (to === HYPERVISOR ? THINKS_MS : HOLD_MS), unsure: decision.unsure && to !== HYPERVISOR } };
		return and([next, [...out, ...(wants === "show" ? show(item) : [])]]);
	}
	if (wants === "show") return and([next, show(item)]);
	if (wants === "next") {
		if (left(next).some(({ id }) => id === about)) settled.push({ type: "act", asked: { id: about!, act: "skip" } });
		return and(goOn(pass(next, about), "", now, true));
	}
	if (wants === "later") return and(goOn(hush(next, decision.minutes, now), "", now));
	if (wants === "end") return and(goOn(next, "", now));
	return and(next.ending ? goOn(next, "", now) : [next, []]);
}

/** The first of the lines he said since the voice last spoke, and since his last answer: a question takes him several breaths. */
function breath(state: State): number {
	const last = lastOf(state, "max")!.n;
	const before = state.lines.findLast((line) => line.who === "voice" && line.n < last)?.n ?? 0;
	return state.lines.find((line) => line.who === "max" && line.n > Math.max(before, state.taken))?.n ?? last;
}

/** Where what he says from line `from` on is for `item`, and his answer to another has not left: that one goes out with the lines before, or he is told that it did not. */
function besides(state: State, item: Waiting, from: number): [State, Effect[]] {
	const { holding, pending } = state;
	const other = itemOf(state, holding?.answer.item ?? pending?.answer.item);
	if (!other || other.id === item.id) return [state, []];
	if (!holding) {
		const [free, out] = unsaid(state);
		return [free, out.length ? out : voice(free, `${nothingSent(state, pending!.answer)}It comes up again.`)];
	}
	// A line that was read for the other stays with it, unless it was read again now.
	const own = { ...holding, to: Math.min(holding.to, Math.max(from, state.fresh) - 1) };
	const taken = { ...state, taken: Math.max(state.taken, own.to), holding: { ...own, answer: { ...holding.answer, ...answerOf(state, other, own.from, own.to) } } };
	if (!taken.holding.answer.words) return [{ ...taken, holding: undefined }, []];
	const why = doubts(taken, other.id, own);
	if (!why) return deliver({ ...taken, holding: undefined }, taken.holding.answer);
	const [free, out] = unsaid(taken);
	return [free, out.length ? out : voice(free, `${nothingSent(state, taken.holding.answer)}It comes up again.`)];
}

/** The answer that has not left, held or waiting for his yes, and why it needs one. */
function unsent(state: State): ({ answer: Answer } & Doubts) | undefined {
	const { holding, pending } = state;
	return holding ? { answer: holding.answer, lasting: false, unmeant: false, ...doubts(state, holding.answer.item, holding) } : pending;
}
/** Lets go of an answer he did not say yes to. One that may not have been meant for its item is for the hypervisor, but for what a revert does not undo: that goes nowhere. */
function unsaid(state: State): [State, Effect[]] {
	const { answer, lasting, unmeant } = unsent(state)!;
	const free: State = { ...state, holding: undefined, pending: undefined, taken: Math.max(state.taken, state.holding?.to ?? 0), ...(unmeant ? { raised: { ...state.raised, [answer.item]: Infinity } } : {}) };
	return unmeant && !lasting ? deliver(free, instead(state, answer)) : [free, []];
}
const instead = (state: State, { words, asked, item }: Answer): Answer => ({ item: HYPERVISOR.id, words, asked, instead: title(state, item) });
const nothingSent = (state: State, answer: Answer) => `Nothing was sent on "${title(state, answer.item)}", since he did not say yes to it: say so. `;

/** Takes back the answer that has not left, or else what he answered last, or last to `item`, of his lines up to `until`: its session is told, and the hypervisor has the words. Does nothing where there is nothing to take back. */
function undo(state: State, item: Waiting | undefined, until: number, now: number): [State, Effect[]] {
	const { holding, pending } = state;
	if (pending && !holding) {
		const [free, out] = unsaid(state);
		return [free, out.length ? out : voice(state, nothingSent(state, pending.answer))];
	}
	if (holding) return [{ ...state, holding: undefined, pending: undefined, taken: Math.max(state.taken, Math.min(holding.to, until)) }, voice(state, `Nothing was sent on "${title(state, holding.answer.item)}": say so in a few words.`)];
	const rest = [state.rested, ...state.acting].findLast((one) => one?.asked.act === "later");
	const out = [...state.arrived, ...state.unsent.map(({ answer }) => answer), ...state.sending].filter((answer) => !answer.takesBack);
	const named = out.findLast((one) => one.item === item?.id);
	if (rest && (rest.item.id === item?.id || !named)) {
		const asked: Act = { id: rest.item.id, act: "take-back" };
		return [{ ...state, rested: undefined, acting: [...state.acting, { item: rest.item, asked }] }, [{ type: "act", asked }]];
	}
	const answer = named ?? out.at(-1);
	if (!answer) return [state, []];
	if (state.sending.includes(answer)) return [{ ...state, recalled: [...state.recalled, answer] }, [{ type: "know", text: "It is taken back as soon as it has arrived: you are told." }]];
	return takeBack(state, answer, now);
}
function takeBack(state: State, answer: Answer, now: number): [State, Effect[]] {
	const next: State = { ...state, done: without(state.done, answer.item), raised: { ...state.raised, [answer.item]: Infinity }, recalled: state.recalled.filter((one) => !same(one, answer)), arrived: state.arrived.filter((one) => !same(one, answer)), unsent: state.unsent.filter((held) => !same(held.answer, answer)), quietUntil: Math.max(state.quietUntil, now + LULL_MS) };
	const others = answer.item === HYPERVISOR.id ? [] : [instead(state, answer)];
	// One that did not arrive needs no word that it was not meant.
	const word = state.unsent.some((held) => same(held.answer, answer)) ? [] : [{ ...answer, takesBack: true }];
	const all = [...word, ...(answer.lasting ? [] : others)];
	return [{ ...next, sending: [...next.sending, ...all] }, [...all.map((answer): Effect => ({ type: "deliver", answer })), ...(all.length ? [] : voice(state, "It had not arrived, and is not sent any more: say so in a few words."))]];
}

const show = (item?: Waiting): Effect[] => (item?.page ? [{ type: "show", item: item.id }, { type: "know", text: "Its page is on his screen now." }] : [{ type: "know", text: "It has no page to show." }]);

/** Lets the held answer go: to the hub, or first to his yes. */
function release(state: State, now: number): [State, Effect[]] {
	const { answer, from } = state.holding!;
	const next = { ...state, holding: undefined, pending: undefined, taken: lastOf(state, "max")!.n, used: now };
	const why = doubts(state, answer.item, state.holding!);
	return why ? [{ ...next, pending: { answer, from, after: state.lines.at(-1)!.n, ...why } }, voice(state, readBack(state, answer, why))] : deliver(next, answer);
}

const deliver = (state: State, answer: Answer): [State, Effect[]] => [{ ...state, sending: [...state.sending, answer] }, [{ type: "deliver", answer }]];

/** Has the voice ask for his yes. */
const readBack = (state: State, answer: Answer, { lasting, unmeant }: Doubts) =>
	[
		lasting ? "This cannot be taken back once it is done, so nothing has gone out yet. Say back to him in one sentence what exactly will be done, naming it, and ask whether to go ahead." : "Nothing has gone out yet.",
		unmeant && `Ask him in one short sentence whether what he said is meant for "${title(state, answer.item)}", by that name: it is not clear that it is.`,
		`He said "${answer.words}" to "${title(state, answer.item)}".`,
	].filter(Boolean).join(" ");

const arrived = (state: State, answer: Answer): State => ({ ...state, sending: state.sending.filter((held) => !same(held, answer)), unsent: state.unsent.filter((held) => !same(held.answer, answer)) });
const kept = (state: State, answer: Answer, why: string): State => ({ ...arrived(state, answer), unsent: [...arrived(state, answer).unsent, { answer, why }] });

function sent(state: State, answer: Answer, now: number): [State, Effect[]] {
	if (state.recalled.some((one) => same(one, answer))) return takeBack(arrived(state, answer), answer, now);
	const late = state.unsent.some((held) => same(held.answer, answer));
	const item = itemOf(state, answer.item);
	const own = item === HYPERVISOR || answer.takesBack;
	const answered = item && !own ? [...state.answered.filter(({ id }) => id !== answer.item), item].slice(-ADDS_TO) : state.answered;
	const next: State = { ...(own ? arrived(state, answer) : pass(arrived(state, answer), answer.item)), answered, ...(answer.takesBack ? {} : { arrived: [...state.arrived, answer].slice(-ADDS_TO), rested: undefined }), used: now };
	const name = title(state, answer.item);
	const said = answer.takesBack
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
	const [what, where] = answer.item === HYPERVISOR.id ? ["What he said to you", "its window"] : answer.done ? [`His word that "${name}" is done`, "his list"] : [`His answer to "${name}"`, "its session"];
	const said = `${answer.takesBack ? `The word that his answer to "${name}" was not meant for it` : what} did NOT reach ${where}: ${why}. Tell him so plainly. It is kept on the page, and tried again when something changes there. `;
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
