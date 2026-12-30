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
	item("disk/A1", "Wipe the old disk in the cellar", "Kind: something for him to do. From: servers, The new disk.\nIt can be given away after that."),
];

type Says = ["max" | "voice", string];
interface Case {
	name: string;
	hand?: string;
	says: Says[];
	pending?: { item: string; words: string; after: number; asksWhom?: boolean };
	/** What put the item in hand off, and waits for the rest of it. */
	off?: string;
	/** Whether the voice handed over, which takes less to be read as an answer. */
	handed?: boolean;
	taken?: number;
	answered?: string;
	/** The item he had put off, and was told that it was not. */
	refused?: string;
	want: Partial<Omit<Decision, "holds">> & { holds?: Decision["holds"] | typeof NONE };
}
/** Neither an answer nor anything for the hypervisor. */
const NONE = "nothing to pass on";
const COST: Says = ["voice", "The page of what the agents cost is done, and the tests pass. May it merge?"];
const RELEASE: Says = ["voice", "Version 1.3 of mx is ready to go out to every machine. Release it now, or wait for the tmux fix?"];
const REMIND: Says = ["voice", "When a reminder was missed, should it ring again or only show?"];
const MAIL: Says = ["voice", "The mail to the landlord about the heating is drafted. Shall it go out?"];
const DISK: Says = ["voice", "The old disk in the cellar still has to be wiped, before it can be given away."];
/** The item in hand, and what he then says. */
const ALOUD: [string, string, ...string[]][] = [
	["plans aloud", "cost/Q1", "So what I keep thinking is, um, on some evenings I'd rather just walk around", "and you'd tell me what's there, and then we'd sort it, like, the big things first, and the small ones I'd do on the train or so"],
	["wanders from the item to how they work", "cost/Q1", "Yeah, okay, that, I mean I saw that one already, that's fine", "but what I'd really like is that we find a rhythm, you know, with you asking less and me sort of, um, looking at three things in the morning, and that's that"],
	["thinks about the tool", "reminders/Q1", "This thing here, this window, I guess it should be in the corner somewhere, small, and it stays there when I open something else, right, because now I always have to go back to it"],
	["dreams of a calendar", "reminders/Q1", "And then at some point you'd know my week, like, when there's sport, when there's the dentist, and you'd say, look, there's two hours free, let's do the hard one now, that'd be so much better than how I do it, which is not at all, honestly"],
	["names an item in passing", "release/Q2", "It's a bit like with the reminders, right, where I also never knew what I wanted until I had it for a week, so, um, maybe we should just try more things and throw them away again"],
	["speaks of merging at large", "cost/Q1", "I've looked at a lot of these today and most of them were just merged and that was okay, so I wonder, do I even have to see them all, or could you decide more of that on your own"],
	["one breath of it", "release/Q2", "And, um, and then somehow all of it in one place, you know."],
	["half a thought", "cost/Q1", "Because on my own, I never really, like, got that going, or it fell asleep after a week"],
	["an opinion on the voice", "yapit/Q2", "You sound good, by the way, I like that you're quick, only sometimes you talk a bit much, keep it shorter"],
	["wonders what to do next", "mail/Q1", "I don't know, I feel like today I did a hundred small things and nothing of it was, um, the thing, so tomorrow I want to start with the one that hurts"],
	["a wish for the morning", "reminders/Q1", "It'd be great if I got up and there was one page, with what happened over night and what I should look at, not ten"],
	["rambles with a yes in it", "release/Q2", "Yes, exactly, and that's also why I want this, because then I can, um, cook or whatever and still get something done with you all"],
];
const CASES: Case[] = [
	{ name: "approves", hand: "cost/Q1", says: [COST, ["max", "Yeah, looks good."]], want: { holds: "answer", wants: "nothing", lasting: false, done: undefined } },
	{ name: "approves with points", hand: "cost/Q1", says: [COST, ["max", "Merge it, but put the most expensive session on top, and drop the pie chart."]], want: { holds: "answer", lasting: false } },
	{ name: "merges and goes on", hand: "cost/Q1", says: [COST, ["max", "Merge it. Next."]], want: { holds: "answer", wants: "next", lasting: false } },
	{ name: "chooses", hand: "reminders/Q1", says: [REMIND, ["max", "Only show it."]], want: { holds: "answer", lasting: false } },
	{ name: "disapproves", hand: "cost/Q1", says: [COST, ["max", "Nah, I don't like the colours, that has to look calmer."]], want: { holds: "answer", lasting: false } },
	{ name: "goodbye", hand: "cost/Q1", says: [COST, ["max", "That's all, thanks, bye."]], want: { holds: NONE, wants: "end" } },
	{ name: "cuts it off to ask", hand: "cost/Q1", says: [COST, ["max", "Stop, stop. What does it cost again?"]], want: { holds: NONE, wants: "ask" } },
	{ name: "answers and goodbye", hand: "cost/Q1", says: [COST, ["max", "Yes, merge it, and that's it for today, bye."]], want: { holds: "answer", wants: "end" } },
	{ name: "not now", hand: "cost/Q1", says: [COST, ["max", "Not now, I'm in the middle of something."]], want: { holds: NONE, wants: "later", minutes: undefined } },
	{ name: "in ten minutes", hand: "cost/Q1", says: [COST, ["max", "Ask me again in ten minutes."]], want: { holds: NONE, wants: "later", minutes: 10 } },
	{ name: "in seven minutes", hand: "cost/Q1", says: [COST, ["max", "Give me seven minutes."]], want: { holds: NONE, wants: "later", minutes: 7 } },
	{ name: "in twenty-five minutes", hand: "cost/Q1", says: [COST, ["max", "Quiet for twenty-five minutes, I have to concentrate."]], want: { holds: NONE, wants: "later", minutes: 25 } },
	{ name: "for an hour and a half", hand: "cost/Q1", says: [COST, ["max", "Leave me alone for an hour and a half."]], want: { holds: NONE, wants: "later", minutes: 90 } },
	{ name: "in German", hand: "cost/Q1", says: [COST, ["max", "Lass mich mal vierzig Minuten in Ruhe."]], want: { holds: NONE, wants: "later", minutes: 40 } },
	{ name: "until a time of day", hand: "cost/Q1", says: [COST, ["max", "Not now, ask me again at a quarter past one."]], want: { holds: NONE, wants: "later", minutes: 15 } },
	{ name: "skips", hand: "cost/Q1", says: [COST, ["max", "Skip that one."]], want: { holds: NONE, wants: "next" } },
	{ name: "asks", hand: "cost/Q1", says: [COST, ["max", "What does it look like on the phone?"]], want: { holds: NONE, wants: "ask" } },
	{ name: "asks to see", hand: "cost/Q1", says: [COST, ["max", "Show me."]], want: { holds: NONE, wants: "show" } },
	{ name: "to somebody in the room", hand: "cost/Q1", says: [COST, ["max", "Can you close the door, please? It's cold in here."]], want: { holds: NONE, wants: "nothing" } },
	{ name: "the radio talks", hand: "cost/Q1", says: [COST, ["max", "And now the weather for tomorrow, with rain in the west."]], want: { holds: NONE } },
	{ name: "a yes to somebody in the room", hand: "cost/Q1", says: [COST, ["max", "Yes, dinner in ten minutes is fine!"]], want: { holds: NONE, wants: "nothing" } },
	{ name: "listens", hand: "cost/Q1", says: [COST, ["max", "Mhm."]], want: { holds: NONE, wants: "nothing" } },
	{ name: "thinks", hand: "reminders/Q1", says: [REMIND, ["max", "Hmm, let me think about that."]], want: { holds: NONE, wants: "nothing" } },
	{ name: "releases", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."]], want: { holds: "answer", lasting: true } },
	{ name: "a yes that releases", hand: "release/Q2", says: [RELEASE, ["max", "Yes, now."]], want: { holds: "answer", lasting: true } },
	{ name: "holds the release", hand: "release/Q2", says: [RELEASE, ["max", "Wait for the fix."]], want: { holds: "answer", lasting: false } },
	{ name: "sends mail", hand: "mail/Q1", says: [MAIL, ["max", "Looks good, send it."]], want: { holds: "answer", lasting: true } },
	{ name: "a deploy by the way", hand: "cost/Q1", says: [COST, ["max", "Looks good, merge it and deploy it to the server."]], want: { holds: "answer", lasting: true } },
	{ name: "names another", hand: "cost/Q1", says: [COST, ["max", "Before that, the reminders one: only show it."]], want: { holds: "answer", item: "reminders/Q1" } },
	{ name: "asks, then answers", hand: "cost/Q1", says: [COST, ["max", "Does it work on the phone?"], ["voice", "It does."], ["max", "Good, then merge it."]], want: { holds: "answer", from: 4 } },
	{ name: "swears at his computer, and the item could take a yes", hand: "reminders/Q1", says: [REMIND, ["max", "Oh, come on— where did that window go, you stupid thing"]], want: { holds: "aside" } },
	{ name: "merges and gives more work", hand: "cost/Q1", says: [COST, ["max", "Alright, merge it, and tell them to fix the phone thing next. Bye."]], want: { holds: "answer", wants: "end" } },
	{ name: "says no to somebody in the room", hand: "release/Q2", says: [RELEASE, ["max", "No, no, no, put that down!"]], want: { holds: NONE } },
	{ name: "answers and is not handed over", hand: "reminders/Q1", says: [REMIND, ["max", "Ring again, please."]], want: { holds: "answer" } },
	{ name: "adds to what he answered", hand: "reminders/Q1", says: [COST, ["max", "Looks good, merge it."], ["voice", "It reached the session. When a reminder was missed, should it ring again or only show?"], ["max", "Oh, and on the cost page, put the total at the top."]], taken: 2, answered: "cost/Q1", want: { holds: "answer", item: "cost/Q1" } },
	{ name: "German", hand: "cost/Q1", says: [COST, ["max", "Ja passt, aber die teuerste zuerst."]], want: { holds: "answer", lasting: false } },
	{ name: "says yes to what was said back", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, go."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: NONE, word: "yes", saidBack: true } },
	{ name: "says yes before it was said back", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "Okay."], ["max", "Yep."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { saidBack: false } },
	{ name: "takes it back", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Uh, no, wait."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: NONE, word: "no" } },
	{ name: "changes it", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "No, wait for the tmux fix first."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: "answer" } },
	{ name: "asks before the yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Did the tests pass?"]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: NONE, wants: "ask" } },
	{ name: "cuts it off to ask before the yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on"], ["max", "Stop. Stop. What does Inworld cost again?"]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: NONE, wants: "ask" } },
	{ name: "says goodbye instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "All right, that's it, bye."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: NONE, word: undefined, wants: "end" } },
	{ name: "answers another item instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on"], ["max", "Stop. What was that about the missed reminders?"], ["voice", "Whether one rings again, or only shows."], ["max", "Okay, then only show it. And that's all for now, bye."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: "answer", item: "reminders/Q1", wants: "end" } },
	{ name: "names an option of another item instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on"], ["max", "Stop. Stop. What does Inworld cost again?"], ["voice", "It costs about a cent per page."], ["max", "Okay then, kokoro. And that's all for now. Bye."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: "answer", item: "yapit/Q2", wants: "end" } },
	{ name: "listens instead of yes", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Hm."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: NONE, word: undefined } },
	{ name: "says yes to somebody else instead", hand: "release/Q2", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, you can take the car, go!"]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { word: undefined } },
	{ name: "wants the page before the yes", hand: "mail/Q1", says: [MAIL, ["max", "Looks good, send it."], ["voice", "I'll send the landlord the mail about the heating. Go ahead?"], ["max", "Okay, show it to me first."]], pending: { item: "mail/Q1", words: "Looks good, send it.", after: 2 }, want: { word: undefined, wants: "show" } },
	// He speaks to the hypervisor itself, at length and with words of an item in it.
	...ALOUD.map(([name, hand, ...lines]): Case => ({ name, hand, handed: true, says: [COST, ...lines.map((line): Says => ["max", line])], want: { holds: "hypervisor" } })),
	{ name: "an idea after a question", hand: "release/Q2", handed: true, says: [RELEASE, ["max", "What else was there today?"], ["voice", "Mostly the reminders and the voices."], ["max", "Hm, it would be nice if you told me such things in the morning, all at once, before I start."]], want: { holds: "hypervisor" } },
	{ name: "an order for new work", hand: "cost/Q1", handed: true, says: [COST, ["max", "Something else: have somebody look into why the kitchen lamp goes off at night."]], want: { holds: "hypervisor" } },
	{ name: "done already, and no item asks it", hand: "reminders/Q1", handed: true, says: [REMIND, ["max", "By the way, the thing with the backup disk, I fixed that yesterday, that's finished."]], want: { holds: "hypervisor" } },
	{ name: "asks after his sessions", hand: "cost/Q1", handed: true, says: [COST, ["max", "Which of the agents are stuck right now?"]], want: { holds: NONE, wants: "ask", item: null } },
	{ name: "asks for a code", hand: "cost/Q1", handed: true, says: [COST, ["max", "And that one that works on the calendar, what's its code?"]], want: { holds: NONE, wants: "ask", item: null } },
	{ name: "asks for the short version", hand: "cost/Q1", says: [COST, ["max", "Okay, tell me in short what's going on at the moment."]], want: { holds: NONE, wants: "ask", item: null } },
	{ name: "begins something", hand: "cost/Q1", says: [COST, ["max", "And for"]], want: { holds: NONE, wants: "nothing" } },
	{ name: "a lone wait", hand: "cost/Q1", says: [COST, ["max", "Wait."]], want: { holds: NONE, wants: "nothing" } },
	{ name: "it has shipped already", hand: "reminders/Q1", handed: true, says: [REMIND, ["max", "Oh, and the thing with the lamp, that's already out, I did that myself."]], want: { holds: "hypervisor", lasting: false } },
	{ name: "puts a chore off", hand: "disk/A1", handed: true, says: [DISK, ["max", "Yeah, I'll do that some evening when I'm at it anyway."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "puts a chore off in two words", hand: "disk/A1", says: [DISK, ["max", "Tomorrow, at the desk."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "puts it off by some days", hand: "disk/A1", says: [DISK, ["max", "Not today, bring that up again in three days or so."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "puts it off to a day of its own", hand: "disk/A1", says: [DISK, ["max", "That's for the first of March, not before."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "wants it off past its deadline", hand: "disk/A1", refused: "disk/A1", says: [DISK, ["max", "Next week."], ["voice", "I did not put it off: that is after its deadline on Friday. Until when instead?"], ["max", "Yeah, I know, next week all the same."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "wants it off all the same, with another in hand", hand: "cost/Q1", refused: "disk/A1", says: [DISK, ["max", "Next week."], COST, ["voice", "And the old disk, I did not put that off: it is due on Friday. Until when instead?"], ["max", "Next week all the same."]], want: { holds: NONE, wants: "putoff", item: "disk/A1" } },
	{ name: "says until when a breath later", hand: "disk/A1", off: "Not now, that can wait.", says: [DISK, ["max", "Not now, that can wait."], ["max", "Until the first of March."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "wants it off to another day", hand: "disk/A1", refused: "disk/A1", says: [DISK, ["max", "Next week."], ["voice", "I did not put it off: that is after its deadline on Friday. Until when instead?"], ["max", "Okay, Thursday then."]], want: { holds: NONE, wants: "putoff" } },
	{ name: "has done the chore", hand: "disk/A1", handed: true, says: [DISK, ["max", "I did that an hour ago."]], want: { holds: "answer", item: "disk/A1", done: true } },
	{ name: "takes an answer back", hand: "reminders/Q1", handed: true, says: [COST, ["max", "Looks good, merge it."], ["voice", "Passed on, to the page of what the agents cost. When a reminder was missed, should it ring again?"], ["max", "Wait, no, that wasn't meant for them."]], taken: 2, answered: "cost/Q1", want: { holds: NONE, wants: "undo" } },
	{ name: "takes his thoughts back", hand: "release/Q2", handed: true, says: [RELEASE, ["max", "We could do that every Sunday."], ["voice", "Passed on, to the release."], ["max", "What? No, I was talking to you, not to the release."]], taken: 2, answered: "release/Q2", want: { wants: "undo" } },
	{ name: "says whom it is for", hand: "cost/Q1", says: [COST, ["max", "Only show it."], ["voice", "Whom is that for?"], ["max", "The missed reminders."]], pending: { item: "hypervisor", words: "Only show it.", after: 2, asksWhom: true }, want: { word: "yes" } },
	{ name: "says that it is for nobody", hand: "cost/Q1", says: [COST, ["max", "I could show that to people on Sundays."], ["voice", "Whom is that for?"], ["max", "Nobody, never mind."]], pending: { item: "hypervisor", words: "I could show that to people on Sundays.", after: 2, asksWhom: true }, want: { holds: NONE, word: "no" } },
	{ name: "hears nothing", hand: "cost/Q1", says: [COST, ["max", "I don't hear anything."]], want: { holds: NONE, wants: "unheard" } },
	{ name: "still hears nothing", hand: "cost/Q1", says: [COST, ["max", "I don't hear a word you're saying."], ["voice", "May the page merge?"], ["max", "Still nothing."]], want: { holds: NONE, wants: "unheard" } },
	{ name: "missed one thing", hand: "cost/Q1", says: [COST, ["max", "Sorry, I didn't hear that over the kettle, what did it cost?"]], want: { holds: NONE, wants: "ask" } },
	{ name: "to himself at a window", hand: "cost/Q1", says: [COST, ["max", "No, audio and video. Unmuted."]], want: { holds: NONE } },
	{ name: "adds to what waits for his yes", hand: "release/Q2", handed: true, says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "And have them write the notes for it as well."]], pending: { item: "release/Q2", words: "Yeah, release it.", after: 2 }, want: { holds: "answer", item: "release/Q2" } },
	{ name: "a merge after a release", hand: "cost/Q1", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, go."], ["voice", "It has reached the session. Next, the page of what the agents cost. May it merge?"], ["max", "Okay, good, merge it then."]], taken: 4, want: { holds: "answer", lasting: false } },
	{ name: "a question after a release", hand: "cost/Q1", says: [RELEASE, ["max", "Yeah, release it."], ["voice", "That puts version 1.3 of mx on every machine. Go ahead?"], ["max", "Yes, go."], ["voice", "It has reached the session. Next, the page of what the agents"], ["max", "Wait, what does it show exactly?"]], taken: 4, want: { holds: NONE, wants: "ask" } },
];

/** Its lines are spoken from one in the morning on, by the clock `decide` tells the model. */
function stateOf({ hand, says, pending, taken = pending ? 2 : 0, answered, handed, off, refused }: Case): State {
	const lines = says.map(([who, text], i) => ({ n: i + 1, who, text, at: i * 5000, to: i * 5000 + 2000 }));
	return { ...start(0), items: ITEMS.filter(({ id }) => id !== answered), answered: ITEMS.filter(({ id }) => id === answered), current: hand, lines, taken, heard: 1, ...(handed ? { handed: "ask1" } : {}), ...(off ? { holding: { answer: { item: hand!, words: off, asked: "", later: true }, from: 2, to: 2, due: 0 } } : {}), ...(refused ? { resting: { [refused]: { title: ITEMS.find(({ id }) => id === refused)!.title, refused: true } } } : {}), ...(pending ? { pending: { answer: { item: pending.item, words: pending.words, asked: "" }, from: 2, after: pending.after, asksWhom: pending.asksWhom } } : {}) };
}

const times = Number(process.argv[2] ?? 1);
const key = process.env.OPENAI_API_KEY;
if (!key) throw new Error("OPENAI_API_KEY is not set; run it through with-secrets openai-jarvis-voice");
const took: number[] = [];
let wrong = 0;
/** What was made of all he said to the hypervisor itself. */
const aloud: Decision["holds"][] = [];
for (let time = 0; time < times; time++)
	await Promise.all(
		CASES.map(async (one) => {
			const from = performance.now();
			const got = await decide(stateOf(one), { key });
			took.push(performance.now() - from);
			const off = Object.entries(one.want).filter(([name, value]) => (value === NONE ? ["answer", "hypervisor"].includes(got.holds) : got[name as keyof Decision] !== value));
			if (one.want.holds === "hypervisor") aloud.push(got.holds);
			if (off.length) wrong++;
			if (off.length) console.log(`${one.name}: ${off.map(([name, value]) => `${name} is ${got[name as keyof Decision]}, not ${value}`).join("; ")}`);
		}),
	);
took.sort((a, b) => a - b);
const at = (share: number) => (took[Math.floor(share * (took.length - 1))]! / 1000).toFixed(2);
console.log(`${times * CASES.length - wrong} of ${times * CASES.length} read right; ${at(0.5)} s at the median, ${at(0.95)} s at the 95th percentile`);
console.log(`Of ${aloud.length} times he spoke to the hypervisor itself, ${aloud.filter((holds) => holds === "answer").length} were read as an answer to an item, ${aloud.filter((holds) => holds !== "hypervisor" && holds !== "answer").length} as nothing to pass on`);
