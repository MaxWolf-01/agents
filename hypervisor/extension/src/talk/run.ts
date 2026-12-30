// Runs one talk: takes the core's effects to the voice, the hub, the hypervisor and the page, and what comes of them back.

import { followQueue, type HubConfig, type Item, type Queue } from "../queue.ts";
import { act } from "../acts.ts";
import { overview } from "./sessions.ts";
import { type Answer, type Decision, due, type Effect, type Event, HYPERVISOR, itemOf, left, materialOf, opensWith, start, type State, step, toBrief, type Waiting } from "./core.ts";
import { deliver } from "./hub.ts";
import type { Mind } from "./mind.ts";
import { questionOf } from "./place.ts";
import type { Sound, Voice, VoiceLine } from "./voice.ts";
import { type Memory, recollect } from "./talks.ts";
import { toTell } from "./waiting.ts";
import type { Word, Words } from "./word.ts";

/** What the page is told, beside the sound. */
export interface Screen {
	/** The talk as it stands, at every change. */
	state(view: View): void;
	show(page: { href: string; text: string }): void;
	/** He hears nothing: the page says what to press. */
	unheard(): void;
	/** The line is gone: whatever carried its sound is let go. */
	hangup(): void;
	/** The talk is over, and the microphone closes. */
	over(view: View): void;
}

export interface View {
	line: State["line"];
	lines: { who: "max" | "voice"; text: string; at: number }[];
	current?: { title: string; page?: { href: string; text: string } };
	left: number;
	quietUntil: number;
	/** What he said that is on its way, is being placed, waits for him to say whom it is for or for his yes, went out, was taken back, or did not go. */
	answers: { item: string; words: string; fate: "held" | "placing" | "whom" | "asks" | "sending" | "sent" | "back" | "unsent"; why?: string }[];
	usd: number;
	/** What is broken, in a sentence. */
	trouble?: string;
}

export interface TalkConfig {
	hub: HubConfig;
	/** The hypervisor's store, whose judgments order what waits. */
	store: string;
	/** Gives the hypervisor's window what is for it: what he says to it, a word on his life, or an answer that did not arrive. What `waits` it reads when it next looks. */
	tell(text: string, waits?: boolean): Promise<void>;
	/** What the hypervisor's window says in the talk. */
	words?: Words;
	past?: Memory;
	mind: Mind;
	voice: Voice;
	decide(state: State): Promise<Decision>;
	/** How to talk. */
	prompt: string;
	/** Where a browser finds a link of an item. */
	pageOf(href: string, peer?: string): string;
	clock?: () => number;
	log?: (line: object) => void;
}

/** How long the farewell may take, and how long after the voice's last word it counts as said. */
const FAREWELL_MS = 15_000;
const SAID_MS = 2500;
/** How often a line that does not open is tried, and what is left between two tries. */
const OPENS = 3;
const REOPEN_MS = 2000;
/** A line that broke sooner than this never worked: the next one waits, twice as long each time, at most this long. */
const WORKED_MS = 20_000;
const REOPEN_MOST_MS = 60_000;
/** The lines of the talk a new line is told. */
const HISTORY = 24;
/** How much of a talk the hypervisor's window is told, in characters. */
const TOLD = 4000;
/** How old what the mind wrote of it all may be when a line opens. */
const RADAR_MS = 10 * 60_000;

export interface Talk {
	stirred(): void;
	/** Ends the talk at once. */
	stop(): void;
	/** Settles once the talk is over. */
	over: Promise<View>;
}

/** Starts a talk on the page that `sound` and `screen` are. */
export function startTalk(config: TalkConfig, sound: Sound, screen: Screen): Talk {
	const clock = config.clock ?? Date.now;
	const log = (what: object) => config.log?.({ at: new Date(clock()).toISOString(), ...what });
	const ended = Promise.withResolvers<View>();
	const following = new AbortController();
	const { past, voice } = config;
	let state = start(clock(), past?.answered);
	let items = new Map<string, Item>();
	let line: VoiceLine | undefined;
	let opening: Promise<void> | undefined;
	/** The line this side closed. */
	let hungUp: VoiceLine | undefined;
	let queued: Effect[] = [];
	let timer: NodeJS.Timeout | undefined;
	/** What the lines closed before this one cost, and this one. */
	let spent = 0;
	let cost = 0;
	let trouble: string | undefined;
	/** How many lines in a row broke. */
	let broke = 0;
	const gone: View["answers"] = [];
	/** What is with the hub now: a talk ends once it knows what became of it. */
	const underWay = new Map<string, Promise<void>>();
	let lastSaid = 0;
	let running = true;

	/** What the window is told of an answer that did not arrive. */
	const undelivered = ({ item, takesBack, later, perhaps }: Answer) =>
		item === HYPERVISOR.id ? `max said something to you aloud${perhaps ? `, or about "${perhaps}", for nobody could tell,` : ""} and it did not reach you` : `max ${takesBack ? "took back what he had answered to" : later ? "put off" : "answered"} "${nameOf(item)}" (${item}) aloud, and ${takesBack ? "that " : "it "}did not reach ${later ? "you" : "its session"}`;
	const nameOf = (item: string) => (item === HYPERVISOR.id ? "To the hypervisor" : (items.get(item)?.title ?? "an earlier question"));
	const view = (): View => {
		const current = itemOf(state, state.current);
		return {
			line: state.line,
			lines: state.lines.map(({ who, text, at }) => ({ who, text, at })),
			...(current ? { current: { title: current.title, ...(current.page ? { page: current.page } : {}) } } : {}),
			left: left(state).length,
			quietUntil: state.quietUntil,
			answers: [
				...gone,
				...state.unsent.map(({ answer, why }) => ({ item: nameOf(answer.item), words: answer.words, fate: "unsent" as const, why })),
				...state.sending.map((answer) => ({ item: nameOf(answer.item), words: answer.words, fate: "sending" as const })),
				...state.placing.map(({ answer }) => ({ item: "", words: answer.words, fate: "placing" as const })),
				...(state.pending ? [{ item: state.pending.asksWhom ? "" : nameOf(state.pending.answer.item), words: state.pending.answer.words, fate: state.pending.asksWhom ? ("whom" as const) : ("asks" as const) }] : []),
				...(state.holding ? [{ item: nameOf(state.holding.answer.item), words: state.holding.answer.words, fate: "held" as const }] : []),
			],
			usd: spent + cost,
			...(trouble ? { trouble } : {}),
		};
	};

	let logged = "";
	/** The hub sends the whole queue at every change on its hosts, and the ages in it always differ. */
	const isNews = (waiting: Waiting[], away: Record<string, string> = {}) => logged !== (logged = [...waiting.map(({ id, version }) => `${id} ${version}`), "off", ...Object.entries(away).flat()].join());
	const dispatch = (event: Event) => {
		if (event.type === "waiting" ? isNews(event.items, event.away) : event.type !== "tick") log({ event });
		let effects: Effect[];
		[state, effects] = step(state, event, clock());
		// The talk is over: all there is to do is take back what has arrived since.
		if (!running) return effects.forEach((effect) => run(effect, event));
		for (const effect of effects) {
			log({ effect });
			run(effect, event);
		}
		clearTimeout(timer);
		const at = due(state);
		if (running && Number.isFinite(at)) timer = setTimeout(() => dispatch({ type: "tick" }), Math.min(Math.max(at - clock(), 0) + 1, 2 ** 31 - 1));
		screen.state(view());
		prepare();
	};

	let sessions = "";
	/** What the mind wrote of it all, and when that was asked of it; and when it was last asked. */
	let radar = { text: "", at: 0 };
	let surveyed = -Infinity;
	const onRadar = () => `What you have on your radar, for when he asks what goes on or what matters: the short version, then more. Written at ${timeOf(radar.at)}.\n${radar.text}`;
	const survey = () => {
		if (clock() < surveyed + RADAR_MS) return;
		const at = (surveyed = clock());
		config.mind.radar().then(
			(text) => {
				radar = { text, at };
				log({ radar: text });
				line?.know(onRadar());
			},
			(error: Error) => {
				surveyed = -Infinity;
				log({ unread: "radar", why: error.message });
			},
		);
	};

	const briefing = new Set<string>();
	/** Has the mind read ahead. */
	const prepare = () => {
		for (const { id, version } of toBrief(state)) {
			const item = items.get(id);
			if (!item?.asked || briefing.has(`${id} ${version}`)) continue;
			briefing.add(`${id} ${version}`);
			config.mind.brief(item).then((text) => dispatch({ type: "briefed", item: id, version, text: `(as it was at ${timeOf(clock())})\n${text}` }), (error: Error) => log({ unread: id, why: error.message }));
		}
	};

	/** Asks the hub about `item` once what was asked before of it is settled: what takes an answer back must not overtake it. */
	const inTurn = (item: string, asks: () => Promise<void>) => {
		const asking = (underWay.get(item) ?? Promise.resolve()).then(asks);
		underWay.set(item, asking);
		void asking.finally(() => underWay.get(item) === asking && underWay.delete(item));
	};

	const run = (effect: Effect, event: Event) => {
		switch (effect.type) {
			case "open":
				opening = open(effect.say);
				return;
			case "instruct":
			case "know":
			case "tell":
				if (!line) return void queued.push(effect);
				return effect.type === "instruct" ? line.instruct(effect.text) : line[effect.type](effect.text, effect.ask);
			case "close":
				hungUp = line;
				return line?.close();
			case "show": {
				const page = itemOf(state, effect.item)?.page;
				return page && screen.show(page);
			}
			case "decide":
				return void read(effect.heard);
			case "deliver": {
				const { answer } = effect;
				const id = answer.item;
				const send = async () => {
					if (answer.takesBack && (answer.done || (answer.later && state.away[id]))) return void (await act(config.hub, { id, act: "take-back" }));
					if (answer.done) return void (await act(config.hub, { id, act: "done", word: answer.words }));
					return deliver(config.hub, config.tell, items.get(id), answer);
				};
				return inTurn(id, () =>
					send().then(
						() => {
							const sent = gone.findLast((one) => one.item === nameOf(id) && one.words === answer.words && one.fate === "sent");
							if (answer.takesBack && sent) sent.fate = "back";
							else gone.push({ item: nameOf(id), words: answer.words, fate: "sent" });
							log({ sent: id });
							dispatch({ type: "sent", answer });
						},
						(error: Error) => {
							log({ refused: id, why: error.message });
							dispatch({ type: "refused", answer, why: error.message });
						},
					),
				);
			}
			case "skip":
				return inTurn(effect.item, () =>
					act(config.hub, { id: effect.item, act: "skip" }).then(
						() => {},
						(error: Error) => log({ refused: effect.item, why: error.message }),
					),
				);
			case "ask": {
				const about = itemOf(state, effect.item);
				const said = state.lines.slice(-HISTORY).map(({ who, text }) => ({ who, text }));
				return void config.mind.answer(effect.words, about ? items.get(about.id) : undefined, said).then(
					(text) => dispatch({ type: "replied", ask: effect.ask, text }),
					(error: Error) => dispatch({ type: "replied", ask: effect.ask, text: `That could not be found out: ${error.message}` }),
				);
			}
			case "place": {
				const { placing } = effect;
				const { question, read } = questionOf(state, placing);
				// Where the mind does not say, he is asked.
				return void config.mind.place(question).then(read).catch((error: Error) => (log({ unplaced: error.message }), {})).then((place) => dispatch({ type: "placed", placing, place }));
			}
			case "unheard":
				return screen.unheard();
			case "end":
				return void end(effect.farewell);
		}
	};

	const open = async (say: string) => {
		survey();
		const known = radar;
		const material = opensWith(state).map((item) => materialOf(state, item));
		const more = left(state).length - material.length;
		const opening = {
			instructions: [config.prompt.trim(), `It is ${new Date(clock()).toString()}.`, material.length ? `What waits on him, the most important first${more > 0 ? `, and ${more} more after these` : ""}:\n\n${material.join("\n\n")}` : "Nothing waits on him now.", sessions, radar.text && onRadar(), past?.recollection && `The talks you two had before, which you remember:\n\n${past.recollection}`].filter(Boolean).join("\n\n"),
			history: state.lines.slice(-HISTORY).map(({ who, text }) => ({ who, text })),
			say,
			terms: termsOf([...items.values()], [...material, sessions]),
		};
		if (broke) await new Promise((next) => setTimeout(next, Math.min(REOPEN_MS * 2 ** (broke - 1), REOPEN_MOST_MS)));
		for (let tries = 1; running; tries++) {
			try {
				let mine: VoiceLine | undefined;
				const from = clock();
				const opened = await voice.open(opening, sound, {
					heard: (text) => dispatch({ type: "heard", text }),
					said: (text) => {
						lastSaid = clock();
						trouble = undefined;
						dispatch({ type: "said", text });
					},
					handed: (ask) => dispatch({ type: "handed", ask }),
					cost: (usd) => (cost = usd),
					closed: (why) => {
						log({ closed: why });
						// One that never opened is tried again below.
						if (!mine) return;
						if (hungUp === mine) broke = 0;
						else {
							broke = clock() < from + WORKED_MS ? broke + 1 : 1;
							trouble = `The voice broke off: ${why}`;
						}
						line = undefined;
						spent += cost;
						cost = 0;
						screen.hangup();
						dispatch({ type: "closed" });
					},
				});
				if (!running) return opened.close();
				line = mine = opened;
				// One that broke before may break again at once, and he is to see why.
				if (!broke) trouble = undefined;
				dispatch({ type: "opened" });
				if (radar !== known) line?.know(onRadar());
				for (const effect of queued.splice(0)) run(effect, { type: "opened" });
				return;
			} catch (error) {
				trouble = `The voice did not start: ${(error as Error).message}`;
				log({ trouble });
				screen.hangup();
				screen.state(view());
				if (tries === OPENS) break;
				await new Promise((next) => setTimeout(next, REOPEN_MS * tries));
			}
		}
		queued = [];
		broke++;
		dispatch({ type: "closed" });
	};

	const read = async (heard: number) => {
		const at = state;
		for (const last of [false, true]) {
			try {
				const decision = await config.decide(at);
				log({ decision });
				return dispatch({ type: "decided", heard, decision });
			} catch (error) {
				log({ misread: String(error) });
				if (last) dispatch({ type: "misread", heard });
			}
		}
	};

	/** Ends, once the voice has said its `farewell` and every answer under way has arrived or not. */
	const end = async (farewell: boolean) => {
		clearTimeout(timer);
		following.abort();
		config.words?.off("word", onWord);
		// The last word may need a line of its own: an answer that did not arrive after he hung up.
		if (farewell) await Promise.race([opening, new Promise((late) => setTimeout(late, FAREWELL_MS))]);
		running = false;
		const from = clock();
		// Nothing tells when a voice has finished: its last word is a while ago.
		while (farewell && line && clock() < from + FAREWELL_MS && clock() < Math.max(from, lastSaid) + SAID_MS) await new Promise((next) => setTimeout(next, 200));
		hungUp = line;
		line?.close();
		screen.hangup();
		while (underWay.size) await Promise.all(underWay.values());
		for (const { answer, why } of state.unsent) {
			await config.tell(`${undelivered(answer)}: ${why}. His words: "${answer.words}"`).catch(() => {});
		}
		const last = view();
		log({ over: last });
		const his = state.lines.filter(({ who }) => who === "max");
		if (his.length && past) await config.tell(`A talk by voice between you and max is over; it ran from ${timeOf(his[0]!.at)} to ${timeOf(his.at(-1)!.to)}. All of it is in ${past.file}. How it ended:\n\n${recollect([{ from: new Date(his[0]!.at).toISOString(), lines: state.lines }], TOLD)}`, true).catch(() => {});
		screen.over(last);
		ended.resolve(last);
	};

	const onWord = ({ item, text }: Word) => dispatch({ type: "word", item, text });
	config.words?.on("word", onWord);
	followQueue(
		config.hub,
		config.store,
		(queue: Queue) => {
			items = new Map([...items, ...queue.items.map((item) => [item.id, item] as const)]);
			trouble = undefined;
			const waits = toTell(queue, config.pageOf, clock());
			const order = waits.map(({ id }) => id);
			sessions = overview(queue.sessions, order);
			config.mind.see(queue.sessions, order, past?.recollection ?? "");
			dispatch({ type: "waiting", items: waits, away: Object.fromEntries(queue.away.map(({ id, away }) => [id, away!])) });
		},
		(error) => {
			trouble = `What waits on you could not be read: ${(error as Error).message}`;
			log({ trouble });
			screen.state(view());
		},
		following.signal,
	);

	return {
		stirred: () => dispatch({ type: "stirred" }),
		stop: () => dispatch({ type: "stop" }),
		over: ended.promise,
	};
}

const timeOf = (at: number) => new Date(at).toTimeString().slice(0, 5);

/** Names a transcription would not know: the projects, and in what the voice is given each word written as no plain word is. */
const termsOf = (items: Item[], material: string[]): string[] => [...new Set([...items.map((item) => item.from.split(", ")[0]!), ...material.join("\n").match(/\b(?=\w*[a-z])\w*(?:[a-z][A-Z]|[A-Z]{2})\w*\b/g) ?? []])];
