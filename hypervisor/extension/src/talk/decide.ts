// What max's latest words do, read by OpenAI's Decisions API, which answers with choices and probabilities alone: so it
// can point at his words, and has no way to say them again its own way. https://developers.openai.com/api/docs/guides/decisions

import type { Decision, State } from "./core.ts";
import { itemOf, left, opensWith } from "./core.ts";
import { outwardLines } from "./outward.ts";

/** How many of the talk's last lines are read. */
const LINES = 16;
/** How much of each item not in hand is read: he may answer one by an option of it alone. */
const GLIMPSE = 500;
const MINUTES = [5, 10, 15, 30, 60, 120];
/** From how likely on words count as setting going what a revert does not undo. It errs on asking him. */
const LASTING = 0.35;
const SAID_BACK = 0.5;
/** A yes less likely than this is asked for again. */
const YES = 0.7;
/** From how likely on words are an answer: more is asked where the voice, which heard their tone, did not take them for one. */
const HANDED = 0.4;
const UNHANDED = 0.75;

interface Question {
	type: "choice" | "predicate";
	name: string;
	instructions: string;
	choices?: { value: string; description?: string }[];
}
interface Read {
	name: string;
	choice?: string;
	probabilities?: { value: string; probability: number }[];
	probability?: number;
}

/** Reads the latest words of the talk as it stands in `state`, whose `lines` are not empty. */
export async function decide(state: State, { key }: { key: string }): Promise<Decision> {
	const { input, questions, items } = asked(state);
	const answer = await fetch("https://api.openai.com/v1/decisions", {
		method: "POST",
		headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
		body: JSON.stringify({ model: "gpt-6-luna", input, questions }),
		signal: AbortSignal.timeout(6000),
	});
	if (!answer.ok) throw new Error(`Decisions answered ${answer.status}: ${(await answer.text()).slice(0, 300)}`);
	return read(((await answer.json()) as { answers: Read[] }).answers, items, state);
}

/** The request: what the talk is about, its last lines, and what is asked of them. Exported for its checks. */
export function asked(state: State) {
	const open = opensWith(state).filter((item) => !item.withheld);
	const told = [...open, ...state.answered.filter(({ id }) => !open.some((item) => item.id === id))];
	const items = [...told, ...left(state).filter((item) => !item.withheld && !told.some(({ id }) => id === item.id))];
	const hand = itemOf(state, state.current ?? state.pending?.answer.item);
	const lines = state.lines.slice(-LINES);
	const his = lines.filter((line) => line.who === "max" && line.n > state.taken && !state.asides.includes(line.n));
	const context = [
		"max is playing a driving game while a voice assistant tells him what waits on him and takes his answers, each of which goes to the agent session that asked. The transcript numbers the lines; a transcription wrote them, so some words are misheard.",
		"The items:",
		...told.map((item, i) => `${i + 1}. ${item.title}${item === hand ? " (the one in hand)" : open.includes(item) ? "" : " (answered already; he may add to it)"}${item === hand ? "" : `\n${item.material.slice(0, GLIMPSE)}`}`),
		items.length > told.length && `More of them, by name alone:\n${items.slice(told.length).map((item, i) => `${told.length + i + 1}. ${item.title}`).join("\n")}`,
		hand && `The one in hand, whole:\n${hand.material}`,
		state.pending && `His answer "${state.pending.answer.words}" is held back until he says yes to it. The assistant was told after line ${state.pending.after} to say back what will be done.`,
	];
	const transcript = lines.map((line) => `${line.n} ${line.who === "max" ? `max${line.n > state.taken ? "" : " (passed on already)"}` : "assistant"}: ${line.text.trim()}`);
	const latest = his.at(-1);
	const questions: Question[] = [
		{
			type: "choice",
			name: "holds",
			instructions: "What do max's latest words hold for a session that asked, be it of the item in hand or of another he names?",
			choices: [
				{ value: "answer", description: "An answer: approval such as \"looks good\" or \"merge it\", a refusal, a choice between the options, word that it is done already or when he will do it, or a point or wish about the work itself; also where more comes with it, such as \"next\" or a goodbye." },
				{ value: "sound", description: "Only a sign that he listens or thinks: mhm, okay, hm, let me think." },
				{ value: "assistant", description: "Only something for the assistant: any question, such as what it looks like or whether it works, or not now, in ten minutes, skip it, next, show me, that is all, bye." },
				{ value: "game", description: "Only something said at the game or to somebody else in the room, such as a shout or an insult at another driver: get out of the way, come on, you idiot." },
			],
		},
		{
			type: "choice",
			name: "wants",
			instructions: "What do max's latest words ask of the assistant itself, beside any answer to an item?",
			choices: [
				{ value: "nothing", description: "Nothing: he only answers, reacts, makes a sound, or speaks to the game." },
				{ value: "next", description: "To skip or leave this one, or to be told of the next. Work that is to be done next is none of it." },
				{ value: "later", description: "To be left alone by the assistant for now: not now, later, he has to concentrate on the game. That he does the work itself later, such as \"I'll reboot later\", is an answer and none of it, and thinking the question over is nothing." },
				{ value: "show", description: "To have the page opened: show me, open it, let me see it." },
				{ value: "ask", description: "To be told something: any question, how it looks or works included, or something to look up; also where he first cut the assistant off with a stop or a wait." },
				{ value: "end", description: "To end the talk: that is all, goodbye, bye, stop listening, also after an answer. A stop before a question only cuts the assistant off." },
			],
		},
		{ type: "choice", name: "item", instructions: "Which item are max's latest words about? The one in hand, unless he names another, names an option of another, or answers on another that he and the assistant just spoke of.", choices: [...items.map((item, i) => ({ value: String(i + 1), description: item.title })), { value: "none", description: "None of these: his sessions or his work as a whole, or something that no item asks about." }] },
		...(his.length > 1 ? [{ type: "choice" as const, name: "from", instructions: "If max's latest words answer an item, at which of his lines does that answer begin? An answer said in several breaths begins at the first of them, which may be before his latest words: \"looks good\", the assistant's \"okay\", then \"but sort it\" begins at \"looks good\". A question he asked is no part of the answer that follows it: that begins at a line after the question.", choices: his.slice(-6).map((line) => ({ value: String(line.n) })) }] : []),
		{ type: "predicate", name: "lasting", instructions: "If the session acts on max's latest words, does something happen that reverting a commit does not undo: a deploy, a release or a publish, money spent, a message, mail or post sent in his name to another person or to the public, data deleted, a key or an account changed? A merge, a design choice or more work on a branch does not count, nor does waiting or holding back, nor work he gives: \"tell them to fix that next\" is for the agents that asked." },
		{ type: "choice", name: "minutes", instructions: "If he wants to be left alone, for how many minutes does he say?", choices: [{ value: "unsaid", description: "He names no time." }, ...MINUTES.map((minutes) => ({ value: String(minutes) }))] },
		...(state.pending
			? [
					{ type: "choice" as const, name: "word", instructions: "What do max's latest words say to going ahead with the held answer?", choices: [{ value: "yes", description: "A yes to it: yes, go ahead, do it, okay." }, { value: "no", description: "Only no, wait, or stop, without what is to be done instead." }, { value: "changed", description: "Another answer in its place, such as no, do this first, or more to it." }, { value: "goodbye", description: "That is it, that is all, or bye, with no yes to it." }, { value: "game", description: "A shout or a cheer at what happens in the game, even one with a yes or a go in it." }, { value: "neither", description: "Anything else, such as a question or a sound." }] },
					{ type: "predicate" as const, name: "said_back", instructions: `Did the assistant, after line ${state.pending.after} and before max's latest words, say in its own words what will be done, naming it, so that a yes from him is a yes to that?` },
				]
			: []),
	];
	const text = (role: string, parts: (string | false | undefined)[]) => ({ role, content: [{ type: "input_text", text: outwardLines(parts.filter(Boolean).join("\n"), "(something about his work)") }] });
	return { items: items.map(({ id }) => id), input: [text("developer", context), text("user", [...transcript, latest && `\nmax's latest words, which the questions are about: ${latest.n} "${latest.text.trim()}"`])], questions };
}

function read(answers: Read[], items: string[], { handed, pending }: State): Decision {
	const of = (name: string) => answers.find((answer) => answer.name === name);
	const named = of("item")?.choice;
	const item = named === "none" ? null : named && items[Number(named) - 1];
	const from = of("from")?.choice;
	const minutes = Number(of("minutes")?.choice);
	const word = of("word")?.choice;
	const holds = of("holds");
	const answer = holds?.probabilities?.find(({ value }) => value === "answer")?.probability ?? 0;
	const yes = of("word")?.probabilities?.find(({ value }) => value === "yes")?.probability ?? 0;
	return {
		// While one is held for his yes, words are a new answer only where they change it, or answer another item. The voice,
		// which heard them, hands over what it took for something to pass on.
		answers: word && (!item || item === pending?.answer.item) ? word === "changed" : holds?.choice === "answer" && answer >= (handed === undefined ? UNHANDED : HANDED),
		aside: holds?.choice === "assistant" || holds?.choice === "game",
		wants: (of("wants")?.choice ?? "nothing") as Decision["wants"],
		lasting: (of("lasting")?.probability ?? 0) >= LASTING,
		saidBack: (of("said_back")?.probability ?? 0) >= SAID_BACK && yes >= YES,
		...(item || item === null ? { item } : {}),
		...(from ? { from: Number(from) } : {}),
		...(minutes ? { minutes } : {}),
		...(word === "yes" || word === "no" ? { word } : {}),
	};
}
