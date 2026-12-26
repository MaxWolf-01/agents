// Runs one talk: takes the core's effects to the voice, the hub, the hypervisor and the page, and what comes of them back.

import { appendFile, mkdir } from "node:fs/promises";
import path from "node:path";
import type { Inbox } from "../inbox.ts";
import type { HubConfig, Item, Queue } from "../queue.ts";
import { type Decision, due, type Effect, type Event, itemOf, left, opensWith, start, type State, step } from "./core.ts";
import { deliver, follow } from "./hub.ts";
import { type Sound, type Voice, type VoiceLine } from "./voice.ts";
import { toTell } from "./waiting.ts";

/** What the page is told, beside the sound. */
export interface Screen {
	/** The talk as it stands, at every change. */
	state(view: View): void;
	show(page: { href: string; text: string }): void;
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
	/** What he said that is on its way, waits for his yes, went out, or did not. */
	answers: { item: string; words: string; fate: "held" | "asks" | "sending" | "sent" | "unsent"; why?: string }[];
	usd: number;
	/** What is broken, in a sentence. */
	trouble?: string;
}

export interface TalkConfig {
	hub: HubConfig;
	/** The hypervisor's store, whose judgments order what waits. */
	store: string;
	inbox: Inbox;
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
/** The lines of the talk a new line is told. */
const HISTORY = 24;

export interface Talk {
	stirred(): void;
	/** The hypervisor's answer to a question asked in this talk. */
	replied(ask: string, text: string): void;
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
	let state = start(clock());
	let items = new Map<string, Item>();
	let line: VoiceLine | undefined;
	let queued: Effect[] = [];
	let timer: NodeJS.Timeout | undefined;
	/** What the lines closed before this one cost, and this one. */
	let spent = 0;
	let cost = 0;
	let trouble: string | undefined;
	const gone: View["answers"] = [];
	/** What is with the hub now: a talk ends once it knows what became of it. */
	const underWay = new Set<Promise<void>>();
	let lastSaid = 0;
	let running = true;

	const view = (): View => {
		const current = itemOf(state, state.current);
		const named = (item: string) => items.get(item)?.title ?? "an earlier question";
		return {
			line: state.line,
			lines: state.lines.slice(-HISTORY).map(({ who, text, at }) => ({ who, text, at })),
			...(current ? { current: { title: current.title, ...(current.page ? { page: current.page } : {}) } } : {}),
			left: left(state).length,
			quietUntil: state.quietUntil,
			answers: [
				...gone,
				...state.unsent.map(({ answer, why }) => ({ item: named(answer.item), words: answer.words, fate: "unsent" as const, why })),
				...state.sending.map((answer) => ({ item: named(answer.item), words: answer.words, fate: "sending" as const })),
				...(state.pending ? [{ item: named(state.pending.answer.item), words: state.pending.answer.words, fate: "asks" as const }] : []),
				...(state.holding ? [{ item: named(state.holding.answer.item), words: state.holding.answer.words, fate: "held" as const }] : []),
			],
			usd: spent + cost,
			...(trouble ? { trouble } : {}),
		};
	};

	let logged = "";
	/** The hub sends the whole queue at every change on its hosts. */
	const isNews = (waiting: unknown) => logged !== (logged = JSON.stringify(waiting));
	const dispatch = (event: Event) => {
		if (event.type === "waiting" ? isNews(event.items) : event.type !== "tick") log({ event });
		if (!running) return;
		let effects: Effect[];
		[state, effects] = step(state, event, clock());
		for (const effect of effects) {
			log({ effect });
			run(effect, event);
		}
		clearTimeout(timer);
		const at = due(state);
		if (running && Number.isFinite(at)) timer = setTimeout(() => dispatch({ type: "tick" }), Math.min(Math.max(at - clock(), 0) + 1, 2 ** 31 - 1));
		screen.state(view());
	};

	const run = (effect: Effect, event: Event) => {
		switch (effect.type) {
			case "open":
				return void open(effect.say);
			case "instruct":
			case "know":
			case "tell":
				if (!line) return void queued.push(effect);
				return effect.type === "instruct" ? line.instruct(effect.text) : line[effect.type](effect.text, effect.ask);
			case "close":
				return line?.close();
			case "show": {
				const page = itemOf(state, effect.item)?.page;
				return page && screen.show(page);
			}
			case "decide":
				return void read(effect.heard);
			case "deliver": {
				const item = items.get(effect.answer.item);
				if (!item) return dispatch({ type: "refused", answer: effect.answer, why: "nothing waits on it any more" });
				const { words } = effect.answer;
				const sending = deliver(config.hub, config.inbox, item, effect.answer).then(
					() => {
						gone.push({ item: item.title, words, fate: "sent" });
						log({ sent: item.id });
						dispatch({ type: "sent", answer: effect.answer });
					},
					(error: Error) => {
						log({ refused: item.id, why: error.message });
						if (!running) gone.push({ item: item.title, words, fate: "unsent", why: error.message });
						dispatch({ type: "refused", answer: effect.answer, why: error.message });
					},
				);
				underWay.add(sending);
				return void sending.finally(() => underWay.delete(sending));
			}
			case "ask": {
				const about = itemOf(state, state.current);
				const text = [`max asks, in a talk by voice that is on now: "${effect.words}"`, about && !about.withheld && `They were speaking of "${about.title}" (${about.id}).`, `Answer with the tool answer_aloud, ask ${effect.ask}, within a few seconds where you can: one to three short sentences a voice says to him. Where it takes longer, say with the same tool what you are looking up, then answer once you know.`];
				return void config.inbox.post({ at: new Date(clock()).toISOString(), from: "max, by voice", text: text.filter(Boolean).join(" "), ping: true }).catch((error) => dispatch({ type: "replied", ask: effect.ask, text: `The hypervisor could not be asked: ${error.message}` }));
			}
			case "end":
				return void end(event.type !== "stop");
		}
	};

	const open = async (say: string) => {
		const material = opensWith(state).map((item) => item.material);
		const more = left(state).length - material.length;
		const opening = {
			instructions: [config.prompt.trim(), `It is ${new Date(clock()).toString()}.`, material.length ? `What waits on him, the most important first${more > 0 ? `, and ${more} more after these` : ""}:\n\n${material.join("\n\n")}` : "Nothing waits on him now."].join("\n\n"),
			history: state.lines.slice(-HISTORY).map(({ who, text }) => ({ who, text })),
			say,
			terms: [...new Set([...items.values()].flatMap((item) => item.from.split(", ")[0] ?? []))],
		};
		for (let tries = 1; running; tries++) {
			try {
				const opened = await config.voice.open(opening, sound, {
					heard: (text) => dispatch({ type: "heard", text }),
					said: (text) => {
						lastSaid = clock();
						dispatch({ type: "said", text });
					},
					handed: (ask) => dispatch({ type: "handed", ask }),
					cost: (usd) => (cost = usd),
					closed: (why) => {
						log({ closed: why });
						line = undefined;
						spent += cost;
						cost = 0;
						screen.hangup();
						dispatch({ type: "closed" });
					},
				});
				if (!running) return opened.close();
				line = opened;
				trouble = undefined;
				dispatch({ type: "opened" });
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
		running = false;
		clearTimeout(timer);
		following.abort();
		const from = clock();
		// Nothing tells when a voice has finished: its last word is a while ago.
		while (farewell && line && clock() < from + FAREWELL_MS && clock() < Math.max(from, lastSaid) + SAID_MS) await new Promise((next) => setTimeout(next, 200));
		line?.close();
		screen.hangup();
		await Promise.all(underWay);
		for (const { answer, why } of state.unsent) {
			const item = items.get(answer.item);
			await config.inbox.post({ at: new Date(clock()).toISOString(), from: "max, by voice", text: `max answered "${item?.title ?? answer.item}" (${answer.item}) aloud, and it did not reach its session: ${why}. His words: "${answer.words}"` }).catch(() => {});
		}
		const last = view();
		log({ over: last });
		screen.over(last);
		ended.resolve(last);
	};

	follow(
		config.hub,
		config.store,
		(queue: Queue) => {
			items = new Map([...items, ...queue.items.map((item) => [item.id, item] as const)]);
			trouble = undefined;
			dispatch({ type: "waiting", items: toTell(queue, config.pageOf) });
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
		replied: (ask, text) => dispatch({ type: "replied", ask, text }),
		stop: () => dispatch({ type: "stop" }),
		over: ended.promise,
	};
}

/** A log of one talk, a line of JSON for each thing that happened, under `dir`. */
export function logTo(dir: string, name: string): (line: object) => void {
	let writing: Promise<unknown> = mkdir(dir, { recursive: true, mode: 0o700 });
	return (line) => {
		writing = writing.then(() => appendFile(path.join(dir, `${name}.jsonl`), `${JSON.stringify(line)}\n`, { mode: 0o600 })).catch(() => {});
	};
}
