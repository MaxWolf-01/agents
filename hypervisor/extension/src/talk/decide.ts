// What max's latest words do, read by OpenAI's Decisions API, which answers with choices and probabilities alone: so it
// can point at his words, and has no way to say them again its own way. https://developers.openai.com/api/docs/guides/decisions
// It has no way to name a number either, so for how long he wants to be left alone the same model is asked for one.
//
// A list is right for what he waits for, or what guards what a revert does not undo: falling silent, going on, ending,
// opening a page, taking back, that he hears nothing; a yes to what was said back, and whether one is needed; and
// whether he spoke to anybody at all. Whom his words are for may stand on no list: where this reading is not sure of it,
// the mind works it out (`place.ts`).

import { formatLocal } from "../time.ts";
import type { Decision, State } from "./core.ts";
import { HYPERVISOR, itemOf, left, opensWith } from "./core.ts";

/** How many of the talk's last lines are read. */
const LINES = 16;
/** How much of each item not in hand is read: he may answer one by an option of it alone. */
const GLIMPSE = 500;
/** How many of his last lines may say for how long he wants to be left alone. */
const SAYS_LONG = 3;
const MODEL = "gpt-6-luna";
/** From how likely on an answer says that the thing is done, which takes it off his list. */
const DONE = 0.6;
/** From how likely on words count as setting going what a revert does not undo. It errs on asking him. */
const LASTING = 0.35;
const SAID_BACK = 0.5;
/** A yes less likely than this is asked for again. */
const YES = 0.7;
/** From how likely on words are an answer: more is asked where the voice, which heard their tone, did not take them for one. */
const HANDED = 0.4;
const UNHANDED = 0.5;
/** An item less likely than this may as well be another, an answer to one be for somebody else, and word that he hears nothing be about something else. */
const SURE = 0.6;
/** From how likely on he is left alone, or the talk ends: a lone "wait" is neither. */
const QUIET = 0.4;
/** Fewer words than this are the start of something, and up to so many a question or a "later" and nothing beside it. */
const FRAGMENT = 4;
const SHORT = 20;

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
	const { answers } = (await openai("decisions", key, { model: MODEL, input, questions })) as { answers: Read[] };
	const decision = read(answers, items, state);
	if (decision.wants !== "later") return decision;
	// Where the number is not to be had, he is left alone as if he had said none, and what else he said still goes its way.
	return { ...decision, ...(await minutesOf(state, key).catch((error) => (console.error(`for how long he wants to be left alone: ${error}`), {}))) };
}

/** For how many minutes he wants to be left alone, by his last words; none where he does not say. */
async function minutesOf({ lines }: State, key: string): Promise<{ minutes?: number }> {
	const his = lines.filter(({ who }) => who === "max").slice(-SAYS_LONG);
	const { output } = (await openai("responses", key, {
		model: MODEL,
		reasoning: { effort: "none" },
		store: false,
		instructions: `max wants to be left alone by a voice assistant for a while. From what he said, his latest words last, give for how many minutes. It is ${formatLocal(new Date(his.at(-1)!.to))}, for where he names a time of day. Null where his latest words name neither a length nor a time.`,
		input: his.map(({ text }) => text.trim()).join("\n"),
		text: { format: { type: "json_schema", name: "alone", strict: true, schema: { type: "object", properties: { minutes: { type: ["number", "null"] } }, required: ["minutes"], additionalProperties: false } } },
	})) as { output: { content?: { text?: string }[] }[] };
	const { minutes } = JSON.parse(output.flatMap(({ content = [] }) => content).map(({ text = "" }) => text).join("")) as { minutes: number | null };
	return minutes && minutes > 0 ? { minutes } : {};
}

async function openai(endpoint: string, key: string, body: object): Promise<unknown> {
	const answer = await fetch(`https://api.openai.com/v1/${endpoint}`, {
		method: "POST",
		headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
		body: JSON.stringify(body),
		signal: AbortSignal.timeout(6000),
	});
	if (!answer.ok) throw new Error(`OpenAI's ${endpoint} answered ${answer.status}: ${(await answer.text()).slice(0, 300)}`);
	return answer.json();
}

/** The request: what the talk is about, its last lines, and what is asked of them. Exported for its checks. */
export function asked(state: State) {
	const open = opensWith(state);
	const told = [...open, ...state.answered.filter(({ id }) => !open.some((item) => item.id === id))];
	const items = [...told, ...left(state).filter((item) => !told.some(({ id }) => id === item.id))];
	const hand = itemOf(state, state.current ?? state.pending?.answer.item);
	const lines = state.lines.slice(-LINES);
	const his = lines.filter((line) => line.who === "max" && line.n > state.taken && !state.asides.includes(line.n));
	const unsent = (state.holding ?? state.pending)?.answer;
	const off = state.holding && (state.holding.rests || state.holding.answer.later) ? state.holding.answer : undefined;
	const context = [
		"max is playing a driving game while a voice assistant tells him what waits on him and takes his answers, each of which goes to the agent session that asked. He also speaks to the assistant about his work at large, and thinks aloud. The transcript numbers the lines; a transcription wrote them, so some words are misheard.",
		"The items:",
		...told.map((item, i) => `${i + 1}. ${item.title}${item === hand ? " (the one in hand)" : open.includes(item) ? "" : " (answered already; he may add to it)"}${item === hand ? "" : `\n${item.material.slice(0, GLIMPSE)}`}`),
		items.length > told.length && `More of them, by name alone:\n${items.slice(told.length).map((item, i) => `${told.length + i + 1}. ${item.title}`).join("\n")}`,
		hand && `The one in hand, whole:\n${hand.material}`,
		state.pending && (state.pending.whom ? `He said "${state.pending.answer.words}", and the assistant was told after line ${state.pending.after} to ask him whom or what that is for.` : `His answer "${state.pending.answer.words}" is held back until he says yes to it. The assistant was told after line ${state.pending.after} to say back what will be done.`),
		...state.placing.map(({ answer }) => `Whom he said "${answer.words}" to is being worked out. Words of his that say which item it was for are an answer to that item.`),
		off && `He just put "${itemOf(state, off.item)?.title}" off, in "${off.words}", which has not gone out yet. Words that say until when belong to it, and put it off.`,
		...left(state).filter(({ id }) => state.resting[id]?.refused).map(({ title }) => `He put "${title}" off, and was told why that was not done. A word to that, such as another time or that he wants it all the same, is about that item, is for the assistant, and puts it off.`),
	];
	const transcript = lines.map((line) => `${line.n} ${line.who === "max" ? `max${line.n > state.taken ? "" : " (passed on already)"}` : "assistant"}: ${line.text.trim()}`);
	const latest = his.at(-1);
	const questions: Question[] = [
		{
			type: "choice",
			name: "holds",
			instructions: "What are max's latest words, together with what he said right before them?",
			choices: [
				{ value: "answer", description: "An answer to what one of the items asks: approval such as \"looks good\" or \"merge it\", a refusal, a choice between the options, word that it is done already, or a point or wish about that item's work; also where more comes with it, such as \"next\" or a goodbye. A yes at the start of talk about something else answers nothing." },
				{ value: "hypervisor", description: "Something for the assistant to take along that answers no item: an idea, a wish, a plan or an order of his own, that something no item asks about is done or has changed, or thinking aloud about his work, his day, his tools, or how he and the assistant work together. Long and wandering talk is this, whatever words of an item stand in it. A question, or that he does an item himself later, is none of it." },
				{ value: "sound", description: "Only a sign that he listens or thinks: mhm, okay, hm, let me think." },
				{ value: "assistant", description: "Only something for the assistant: any question, such as what it looks like or whether it works, or not now, in ten minutes, skip it, next, show me, that is all, bye; that he does it himself later; or that what was passed on was not meant for them." },
				{ value: "game", description: "Only something said at the game or to somebody else in the room, such as a shout or an insult at another driver: get out of the way, come on, you idiot; or to himself about what he does at his computer just then, such as what he clicks or allows in a window, or which microphone he picks: no, not that window, the left one, allow." },
			],
		},
		{
			type: "choice",
			name: "wants",
			instructions: "What do max's latest words ask of the assistant itself, beside any answer to an item?",
			choices: [
				{ value: "nothing", description: "Nothing: he only answers, reacts, makes a sound, or speaks to the game." },
				{ value: "next", description: "To skip or leave this one, or to be told of the next. Work that is to be done next is none of it." },
				{ value: "later", description: "To be left alone by the assistant for now, for minutes at the most: not now, later, ask me again in ten minutes, he has to concentrate on the game. That one item can wait is none of it, and thinking the question over is nothing." },
				{ value: "putoff", description: "To have this one item rest and come back another time: in three days, next week, not before a date he names, tonight, at his desk, when it is convenient, or because he does it himself later. Minutes are none of it." },
				{ value: "undo", description: "To take back what was passed on: no, that was not for them; I did not mean that one; do not send that; you got that wrong, that was meant for you; or to have what he put off back on the list." },
				{ value: "show", description: "To have the page opened: show me, open it, let me see it." },
				{ value: "unheard", description: "Word that he hears nothing of the assistant at all: I don't hear anything, I can't hear a word you're saying, still nothing. That he missed one thing and wants it said again is asking." },
				{ value: "ask", description: "To be told something: any question, how it looks or works and what his agents do or which of them are stuck included, or something to look up; also where he first cut the assistant off with a stop or a wait." },
				{ value: "end", description: "To end the talk: that is all, goodbye, bye, stop listening, also as the last word after an answer or an order. A stop before a question only cuts the assistant off." },
			],
		},
		{ type: "choice", name: "item", instructions: "Which item are max's latest words about? The one in hand, unless he names another, names an option of another, or answers on another that he and the assistant just spoke of.", choices: [...items.map((item, i) => ({ value: String(i + 1), description: item.title })), { value: "none", description: "None of these: his sessions or his work as a whole, or something that no item asks about." }] },
		...(his.length > 1 ? [{ type: "choice" as const, name: "from", instructions: "If max's latest words answer an item, at which of his lines does that answer begin? An answer said in several breaths begins at the first of them, which may be before his latest words: \"looks good\", the assistant's \"okay\", then \"but sort it\" begins at \"looks good\". A question he asked is no part of the answer that follows it: that begins at a line after the question.", choices: his.slice(-6).map((line) => ({ value: String(line.n) })) }] : []),
		{ type: "predicate", name: "lasting", instructions: "If the session acts on max's latest words, does something happen that reverting a commit does not undo: a deploy, a release or a publish, money spent, a message, mail or post sent in his name to another person or to the public, data deleted, a key or an account changed? A merge, a design choice or more work on a branch does not count, nor does waiting or holding back, nor work he gives: \"tell them to fix that next\" is for the agents that asked. What has happened already is none of it either, whoever did it: \"that is shipping already\", \"I've just patched that\" and \"I deployed it myself\" set nothing going." },
		{ type: "predicate", name: "done", instructions: `Does max say that he has already done himself what the item asks, or that it has been settled, so that nothing of it waits on him any more? That he agrees to it, wants it done, or will do it is not that.${unsent?.done ? ` He said so in "${unsent.words}", which has not gone out yet: that holds, unless his latest words correct it.` : ""}` },
		...(state.pending?.whom
			? [{ type: "choice" as const, name: "word", instructions: `He was asked whom or what "${state.pending.answer.words}" is for. What do max's latest words say to that?`, choices: [{ value: "yes", description: "Whom or what it is for, or more about it: the one with the page, for you, the second one, I meant the reminders." }, { value: "no", description: "That it is for nobody, or that it is to be forgotten: nobody, never mind, I was talking to myself." }, { value: "neither", description: "Anything else, such as a question, a sound, something said at the game, or a goodbye." }] }]
			: state.pending
				? [
						{ type: "choice" as const, name: "word", instructions: "What do max's latest words say to going ahead with the held answer?", choices: [{ value: "yes", description: "A yes to it: yes, go ahead, do it, okay." }, { value: "no", description: "Only no, wait, or stop, without what is to be done instead." }, { value: "changed", description: "Another answer in its place, such as no, do this first, or more to it." }, { value: "goodbye", description: "That is it, that is all, or bye, with no yes to it." }, { value: "game", description: "A shout or a cheer at what happens in the game, even one with a yes or a go in it." }, { value: "neither", description: "Anything else, such as a question or a sound." }] },
						{ type: "predicate" as const, name: "said_back", instructions: `Did the assistant, after line ${state.pending.after} and before max's latest words, say back what will be done, naming it in its own words, so that a yes from him is a yes to that?` },
					]
				: []),
	];
	const text = (role: string, parts: (string | false | undefined)[]) => ({ role, content: [{ type: "input_text", text: parts.filter(Boolean).join("\n") }] });
	return { items: items.map(({ id }) => id), input: [text("developer", context), text("user", [...transcript, latest && `\nmax's latest words, which the questions are about: ${latest.n} "${latest.text.trim()}"`])], questions };
}

function read(answered: Read[], items: string[], { handed, pending, holding, lines, resting }: State): Decision {
	const of = (name: string) => answered.find((answer) => answer.name === name);
	const named = of("item")?.choice;
	const item = named === "none" ? null : named && items[Number(named) - 1];
	const from = of("from")?.choice;
	const wants = of("wants")?.choice ?? "nothing";
	const word = of("word")?.choice;
	const holds = of("holds")?.choice;
	const likely = (name: string, value = of(name)?.choice) => of(name)?.probabilities?.find((one) => one.value === value)?.probability ?? 0;
	// While one is held for his yes, words are a new answer only where they change it, or are for another. The voice, which
	// heard them, hands over what it took for something to pass on.
	const own = word !== undefined && !pending?.whom && holds !== "hypervisor" && (!item || item === pending?.answer.item);
	// Told why it was not put off, he says until when once more: a word to the assistant, whatever it sounds like.
	const insists = wants === "putoff" && !!item && !!resting[item]?.refused;
	const answers = own ? word === "changed" : !insists && holds === "answer" && likely("holds") >= (handed === undefined ? UNHANDED : HANDED);
	const long = lines.findLast(({ who }) => who === "max")!.text.trim().split(/\s+/).length;
	// What he says to the hypervisor may end in a question; a question alone is answered in the talk.
	const told = holding?.answer.item === HYPERVISOR.id || !((long < FRAGMENT && handed === undefined) || (long <= SHORT && (wants === "putoff" || wants === "later" || (wants === "ask" && likely("wants") > QUIET))));
	const kind = holds === "answer" && !own && !insists && handed !== undefined ? "hypervisor" : holds;
	return {
		// An answer that is hardly one, though the voice took it for something to pass on, is lost to nobody at the hypervisor.
		holds: answers ? "answer" : kind === "hypervisor" ? (told ? "hypervisor" : "nothing") : holds === "assistant" || holds === "game" ? "aside" : "nothing",
		wants: (((wants === "later" || wants === "end") && likely("wants") < QUIET) || (wants === "unheard" && likely("wants") < SURE) ? "nothing" : wants) as Decision["wants"],
		lasting: (of("lasting")?.probability ?? 0) >= LASTING,
		saidBack: (of("said_back")?.probability ?? 0) >= SAID_BACK && likely("word", "yes") >= YES,
		...(item || item === null ? { item, unsure: likely("item") < SURE || (answers && !own && likely("holds") < SURE) } : {}),
		...(from ? { from: Number(from) } : {}),
		...((of("done")?.probability ?? 0) >= DONE ? { done: true } : {}),
		...(word === "yes" || word === "no" ? { word } : {}),
	};
}
