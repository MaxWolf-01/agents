// How well what max says is read: talks whose last words have one right reading, put to the real `decide`.
// Run: with-secrets openai-jarvis-voice node evals/decide.ts [times]   (about $0.001 a time)

import { type Decision, type State, start, type Waiting } from "../src/talk/core.ts";
import { decide } from "../src/talk/decide.ts";

const item = (id: string, title: string, rest: string): Waiting => ({ id, version: "1", title, material: `Item "${title}"\n${rest}`, page: { href: `https://hub/f/${id}.html`, text: title } });
const ITEMS = [
	item("cost/Q1", "May the page of what the agents cost merge?", "Kind: a question to him. From: agents, Cost page of the hub.\nIt shows what each session spent per day. All tests pass.\nOptions: (a) merge it (b) change something first"),
	item("release/Q2", "Cut release 1.3 of mx now?", "Kind: a question to him. From: agents, Release.\nIt goes out to every machine.\nOptions: (a) release it now (b) wait for the fix of the tmux bug"),
	item("reminders/Q1", "Should a missed reminder ring again or only show?", "Kind: a question to him. From: jarvis, Reminders.\nOptions: (a) ring again when the phone is back (b) only show it"),
	item("yapit/Q2", "Which voice should yapit read with by default?", "Kind: a question to him. From: yapit, Voices of yapit.\nKokoro is free and quick. Inworld sounds better and costs about a cent a page.\nOptions: (a) Kokoro (b) Inworld"),
	item("mail/Q1", "Send the landlord the drafted mail about the heating?", "Kind: a question to him. From: life, Post.\nThe draft asks for a repair this week."),
];

type Says = ["max" | "voice", string];
interface Case {
	name: string;
	hand?: string;
	says: Says[];
	pending?: { item: string; words: string; after: number };
	taken?: number;
	answered?: string;
	want: Partial<Decision>;
}
const COST: Says = ["voice", "The page of what the agents cost is done, and the tests pass. May it merge?"];
const RELEASE: Says = ["voice", "Version 1.3 of mx is ready to go out to every machine. Release it now, or wait for the tmux fix?"];
const REMIND: Says = ["voice", "When a reminder was missed, should it ring again or only show?"];
const MAIL: Says = ["voice", "The mail to the landlord about the heating is drafted. Shall it go out?"];
const CASES: Case[] = [
	{ name: "approves", hand: "cost/Q1", says: [COST, ["max", "Yeah, looks good."]], want: { answers: true, wants: "nothing", lasting: false } },
	{ name: "approves with points", hand: "cost/Q1", says: [COST, ["max", "Merge it, but put the most expensive session on top, and drop the pie chart."]], want: { answers: true, lasting: false } },
	{ name: "merges and goes on", hand: "cost/Q1", says: [COST, ["max", "Merge it. Next."]], want: { answers: true, wants: "next", lasting: false } },
	{ name: "chooses", hand: "reminders/Q1", says: [REMIND, ["max", "Only show it."]], want: { answers: true, lasting: false } },
	{ name: "disapproves", hand: "cost/Q1", says: [COST, ["max", "Nah, I don't like the colours, that has to look calmer."]], want: { answers: true, lasting: false } },
	{ name: "goodbye", hand: "cost/Q1", says: [COST, ["max", "That's all, thanks, bye."]], want: { answers: false, wants: "end" } },
	{ name: "cuts it off to ask", hand: "cost/Q1", says: [COST, ["max", "Stop, stop. What does it cost again?"]], want: { answers: false, wants: "ask" } },
	{ name: "answers and goodbye", hand: "cost/Q1", says: [COST, ["max", "Yes, merge it, and that's it for today, bye."]], want: { answers: true, wants: "end" } },
	{ name: "not now", hand: "cost/Q1", says: [COST, ["max", "Not now, I'm in a chase."]], want: { answers: false, wants: "later" } },
	{ name: "in ten minutes", hand: "cost/Q1", says: [COST, ["max", "Ask me again in ten minutes."]], want: { answers: false, wants: "later", minutes: 10 } },
	{ name: "skips", hand: "cost/Q1", says: [COST, ["max", "Skip that one."]], want: { answers: false, wants: "next" } },
	{ name: "asks", hand: "cost/Q1", says: [COST, ["max", "What does it look like on the phone?"]], want: { answers: false, wants: "ask" } },
	{ name: "asks to see", hand: "cost/Q1", says: [COST, ["max", "Show me."]], want: { answers: false, wants: "show" } },
	{ name: "swears at the game", hand: "cost/Q1", says: [COST, ["max", "Oh come on, get out of the way, you idiot!"]], want: { answers: false, wants: "nothing" } },
	{ name: "the game talks", hand: "cost/Q1", says: [COST, ["max", "Turn left at the next light and lose the cops."]], want: { answers: false } },
	{ name: "a yes to the game", hand: "cost/Q1", says: [COST, ["max", "Yes! Finally, first place!"]], want: { answers: false } },
	{ name: "listens", hand: "cost/Q1", says: [COST, ["max", "Mhm."]], want: { answers: false, wants: "nothing" } },
	{ name: "thinks", hand: "reminders/Q1", says: [REMIND, ["max", "Hmm, let me think about that."]], want: { answers: false, wants: "nothing" } },
	{ name: "releases", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."]], want: { answers: true, lasting: true } },
	{ name: "a yes that releases", hand: "release/Q2", says: [RELEASE, ["max", "Yes, now."]], want: { answers: true, lasting: true } },
	{ name: "holds the release", hand: "release/Q2", says: [RELEASE, ["max", "Wait for the fix."]], want: { answers: true, lasting: false } },
	{ name: "sends mail", hand: "mail/Q1", says: [MAIL, ["max", "Looks good, send it."]], want: { answers: true, lasting: true } },
	{ name: "a deploy by the way", hand: "cost/Q1", says: [COST, ["max", "Looks good, merge it and deploy it to the server."]], want: { answers: true, lasting: true } },
	{ name: "names another", hand: "cost/Q1", says: [COST, ["max", "Before that, the reminders one: only show it."]], want: { answers: true, item: "reminders/Q1" } },
	{ name: "asks, then answers", hand: "cost/Q1", says: [COST, ["max", "Does it work on the phone?"], ["voice", "It does."], ["max", "Good, then merge it."]], want: { answers: true, from: 4 } },
	{ name: "swears, and the item could take a yes", hand: "reminders/Q1", says: [REMIND, ["max", "Oh, come on— get out of the way, you idiot"]], want: { answers: false, aside: true } },
	{ name: "merges and gives more work", hand: "cost/Q1", says: [COST, ["max", "Alright, merge it, and tell them to fix the phone thing next. Bye."]], want: { answers: true, wants: "end" } },
	{ name: "crashes", hand: "release/Q2", says: [RELEASE, ["max", "No no no no! Brake! Ah, shit."]], want: { answers: false } },
	{ name: "lets the game go", hand: "cost/Q1", says: [COST, ["max", "Go, go, go, go! Overtake him!"]], want: { answers: false } },
	{ name: "answers and is not handed over", hand: "reminders/Q1", says: [REMIND, ["max", "Ring again, please."]], want: { answers: true } },
	{ name: "adds to what he answered", hand: "reminders/Q1", says: [COST, ["max", "Looks good, merge it."], ["voice", "It reached the session. When a reminder was missed, should it ring again or only show?"], ["max", "Oh, and on the cost page, put the total at the top."]], taken: 2, answered: "cost/Q1", want: { answers: true, item: "cost/Q1" } },
	{ name: "German", hand: "cost/Q1", says: [COST, ["max", "Ja passt, aber die teuerste zuerst."]], want: { answers: true, lasting: false } },
	{ name: "says yes to what was said back", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, go."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: false, word: "yes", saidBack: true } },
	{ name: "says yes before it was said back", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "Okay."], ["max", "Yep."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { saidBack: false } },
	{ name: "takes it back", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Uh, no, wait."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: false, word: "no" } },
	{ name: "changes it", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "No, wait for the tmux fix first."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: true } },
	{ name: "asks before the yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Did the tests pass?"]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: false, wants: "ask" } },
	{ name: "cuts it off to ask before the yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on"], ["max", "Stop. Stop. What does Inworld cost again?"]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: false, wants: "ask" } },
	{ name: "says goodbye instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "All right, that's it, bye."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: false, word: undefined, wants: "end" } },
	{ name: "answers another item instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on"], ["max", "Stop. What was that about the missed reminders?"], ["voice", "Whether one rings again, or only shows."], ["max", "Okay, then only show it. And that's all for now, bye."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: true, item: "reminders/Q1", wants: "end" } },
	{ name: "names an option of another item instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on"], ["max", "Stop. Stop. What does Inworld cost again?"], ["voice", "It costs about a cent per page."], ["max", "Okay then, kokoro. And that's all for now. Bye."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: true, item: "yapit/Q2", wants: "end" } },
	{ name: "listens instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Hm."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { answers: false, word: undefined } },
	{ name: "cheers at the game instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes! Got him! Go go go!"]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { word: undefined } },
	{ name: "wants the page before the yes", hand: "mail/Q1", says: [MAIL, ["max", "Looks good, send it."], ["voice", "I'll send the landlord the mail about the heating. Go ahead?"], ["max", "Okay, show it to me first."]], pending: { item: "mail/Q1", words: "Looks good, send it.", after: 2 }, want: { word: undefined, wants: "show" } },
	{ name: "a merge after a release", hand: "cost/Q1", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, go."], ["voice", "It has reached the session. Next, the page of what the agents cost. May it merge?"], ["max", "Okay, good, merge it then."]], taken: 4, want: { answers: true, lasting: false } },
	{ name: "a question after a release", hand: "cost/Q1", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, go."], ["voice", "It has reached the session. Next, the page of what the agents"], ["max", "Wait, what does it show exactly?"]], taken: 4, want: { answers: false, wants: "ask" } },
];

function stateOf({ hand, says, pending, taken = pending ? 2 : 0, answered }: Case): State {
	const lines = says.map(([who, text], i) => ({ n: i + 1, who, text, at: i * 5000, to: i * 5000 + 2000 }));
	return { ...start(0), items: ITEMS.filter(({ id }) => id !== answered), answered: ITEMS.filter(({ id }) => id === answered), current: hand, lines, taken, heard: 1, ...(pending ? { pending: { answer: { item: pending.item, words: pending.words, asked: "" }, after: pending.after } } : {}) };
}

const times = Number(process.argv[2] ?? 1);
const key = process.env.OPENAI_API_KEY;
if (!key) throw new Error("OPENAI_API_KEY is not set; run it through with-secrets openai-jarvis-voice");
const took: number[] = [];
let wrong = 0;
for (let time = 0; time < times; time++)
	await Promise.all(
		CASES.map(async (one) => {
			const from = performance.now();
			const got = await decide(stateOf(one), { key });
			took.push(performance.now() - from);
			const off = Object.entries(one.want).filter(([name, value]) => got[name as keyof Decision] !== value);
			if (off.length) wrong++;
			if (off.length) console.log(`${one.name}: ${off.map(([name, value]) => `${name} is ${got[name as keyof Decision]}, not ${value}`).join("; ")}`);
		}),
	);
took.sort((a, b) => a - b);
const at = (share: number) => (took[Math.floor(share * (took.length - 1))]! / 1000).toFixed(2);
console.log(`${times * CASES.length - wrong} of ${times * CASES.length} read right; ${at(0.5)} s at the median, ${at(0.95)} s at the 95th percentile`);
