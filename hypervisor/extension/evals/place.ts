// How well the mind says whom his words are for: talks with one right answer, put to the mind's model by `claude -p`, with
// what the mind is told of itself and none of its memory or tools. The times are the model's own.
// Run: node evals/place.ts [times]

import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { promisify } from "node:util";
import { HIMSELF, HYPERVISOR, type Place, start, type State, type Waiting } from "../src/talk/core.ts";
import { questionOf } from "../src/talk/place.ts";

const MODEL = "claude-sonnet-5-6";
const AT_ONCE = 6;

const item = (id: string, title: string, rest: string): Waiting => ({ id, version: "1", title, material: `Item "${title}"\n${rest}` });
const ITEMS = [
	item("fixes", "May the seven security fixes merge?", "Kind: a question to him. From: hub, Security review of the hub.\nEach is a branch of its own with a test. Two change how a page is let in.\nOptions: (a) merge all seven (b) look at the two first"),
	item("sidebar", "Does the outliner go into yapit's sidebar?", "Kind: a question to him. From: yapit, Outliner and sidebar.\nTwo drawings are ready.\nOptions: (a) in the sidebar (b) as a page of its own"),
	item("voices", "Which voice should yapit read with by default?", "Kind: a question to him. From: yapit, Voices of yapit.\nOptions: (a) Kokoro (b) Inworld"),
	item("reboot", "Reboot the laptop for the new kernel", "Kind: something for him to do. From: servers, Updates."),
	item("release", "Cut release 1.3 of mx now?", "Kind: a question to him. From: agents, Release.\nIt goes out to every machine."),
	item("cost", "May the page of what the agents cost merge?", "Kind: a question to him. From: agents, Cost page of the hub.\nAll tests pass."),
];

type Says = ["max" | "voice", string];
/** `asks` is his first line that is asked about; `to` holds every right answer, undefined where he is to be asked. */
interface Case {
	name: string;
	hand?: string;
	says: Says[];
	asks: number;
	guess?: string;
	to: (string | undefined)[];
	from?: number;
	done?: boolean;
}
const FIXES: Says = ["voice", "There are seven security fixes for the hub, each on a branch of its own. May they merge?"];
const COST: Says = ["voice", "The page of what the agents cost is done, and the tests pass. May it merge?"];
const ALOUD: Says[] = [
	["max", "So what I'd like is some page in the hub where I see all of it, like a map of the tickets, and what hangs on what,"],
	["max", "and then you'd look at my calendar and we'd plan the week with that, the big things in the morning, I don't know, and sport on two days."],
];
const CASES: Case[] = [
	// What he said on 27 December, as ANSWER.md of the ticket's prototype has it.
	{ name: "thinks aloud", hand: "fixes", says: [FIXES, ...ALOUD], asks: 2, to: [HYPERVISOR.id] },
	{ name: "reboots later", hand: "reboot", says: [["voice", "The laptop wants a reboot for the new kernel."], ["max", "I'll just reboot later when it's convenient."]], asks: 2, to: ["reboot"], done: false },
	{ name: "something of yapit has shipped", hand: "fixes", says: [FIXES, ["max", "And the yapit stuff is already, um, shipping, or like I've already just patched that."]], asks: 2, guess: "sidebar", to: [HYPERVISOR.id, undefined], done: true },
	{ name: "looked at those, after thinking aloud", hand: "fixes", says: [FIXES, ...ALOUD, ["max", "And the security ones, I've already looked at those and they're already being merged in, and that's fine."]], asks: 2, to: ["fixes"], from: 4, done: true },
	{ name: "looked at those, with nothing that says which", hand: "fixes", says: [FIXES, ...ALOUD, ["max", "I've already looked at those and they're already being merged in, and that's fine."]], asks: 2, to: ["fixes"], from: 4, done: true },
	{ name: "to himself at the browser", hand: "fixes", says: [FIXES, ["max", "No, audio and video. Unmuted."]], asks: 2, to: [HIMSELF] },
	// Beside them.
	{ name: "one of two alike", says: [["voice", "Hello. What's on your mind?"], ["max", "For the yapit one, take the first."]], asks: 2, guess: "sidebar", to: [undefined] },
	{ name: "names one not spoken of", hand: "fixes", says: [FIXES, ["max", "Before that, for yapit, just take Kokoro."]], asks: 2, guess: "voices", to: ["voices"], done: false },
	{ name: "says whom he meant", hand: "cost", says: [FIXES, ["max", "Those are fine."], COST, ["max", "Same there, that's good."], ["voice", "Whom was that for, that those are fine?"], ["max", "The security ones."]], asks: 6, to: ["fixes"], done: false },
	{ name: "an order for new work", hand: "cost", says: [COST, ["max", "Something else: have somebody look into why the kitchen lamp goes off at night."]], asks: 2, to: [HYPERVISOR.id] },
	{ name: "releases what was not spoken of", hand: "cost", says: [COST, ["max", "Oh, and that release, do that now."]], asks: 2, guess: "release", to: ["release"], done: false },
	{ name: "an opinion on the voice", hand: "voices", says: [["voice", "Which voice should yapit read with, Kokoro or Inworld?"], ["max", "You sound good, by the way, only sometimes you talk a bit much, keep it shorter."]], asks: 2, to: [HYPERVISOR.id] },
	{ name: "speaks to somebody in the room", hand: "cost", says: [COST, ["max", "Can you close the door, please? It's cold in here."]], asks: 2, to: [HIMSELF] },
];

const system = readFileSync(new URL("../src/talk/mind.md", import.meta.url), "utf8").trim();
async function placed(one: Case): Promise<{ place: Place; ms: number }> {
	const lines = one.says.map(([who, text], i) => ({ n: i + 1, who, text, at: i * 5000, to: i * 5000 + 2000 }));
	const state: State = { ...start(0), items: ITEMS, current: one.hand, lines };
	const { question, read } = questionOf(state, { answer: { item: one.guess ?? HYPERVISOR.id, words: "", asked: "" }, from: one.asks, to: lines.length });
	const { stdout } = await promisify(execFile)("claude", ["-p", "--model", MODEL, "--output-format", "json", "--tools", "", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence", "--system-prompt", system, question], { cwd: tmpdir(), timeout: 60_000, env: { ...process.env, MAX_THINKING_TOKENS: "0" } });
	const { result, duration_api_ms } = JSON.parse(stdout) as { result: string; duration_api_ms: number };
	return { place: read(result), ms: duration_api_ms };
}

const queue = Array.from({ length: Number(process.argv[2] ?? 1) }, () => CASES).flat();
const count = queue.length;
const took: number[] = [];
let wrong = 0;
await Promise.all(
	Array.from({ length: AT_ONCE }, async () => {
		for (let one = queue.shift(); one; one = queue.shift()) {
			const { place, ms } = await placed(one);
			took.push(ms);
			const right = one.to.includes(place.to) && (one.from === undefined || place.from === one.from) && (one.done === undefined || (place.done ?? false) === one.done);
			if (!right) wrong++;
			console.log(`${right ? "right" : "WRONG"} ${(ms / 1000).toFixed(1)} s  ${one.name}: ${JSON.stringify(place)}`);
		}
	}),
);
took.sort((a, b) => a - b);
const at = (share: number) => (took[Math.floor(share * (took.length - 1))]! / 1000).toFixed(1);
console.log(`${count - wrong} of ${count} placed right; ${at(0)} to ${at(1)} s, ${at(0.5)} s at the median`);
