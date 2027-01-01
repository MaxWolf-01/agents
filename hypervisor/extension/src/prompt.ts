// The hypervisor's system prompt, which its turns and its memory's summaries both send, so that both read one cache.
// The text is adapted from Victor Taelin's OptChat recipe (https://gist.github.com/VictorTaelin/91837951a5ce5b38f341ec1ba1df6449)
// by way of pi-optchat (https://github.com/jonaslsaa/pi-optchat), under the notice in ../LICENSE-pi-optchat.

import { readFileSync } from "node:fs";
import { listed } from "./skills.ts";

/**
 * Read on every request, so an edit applies from the next turn on.
 * The file is not named AGENTS.md: Claude Code would load one as the instructions of any session that opens a file beside it.
 */
const INSTRUCTIONS = new URL("../../live/instructions.md", import.meta.url);
/** max's one permission policy, which every base harness of his loads from there. */
const PERMISSIONS = new URL("../../../base-harness/PERMISSIONS.md", import.meta.url);

/** Who the memory belongs to, as a summary is told. */
export const NAME = "the hypervisor";

/** The kinds of message in memory, as a summary is told them. */
export const KINDS = {
	user: "the user's words",
	talk: "the hypervisor's replies",
	tool: "the hypervisor's tool calls",
	echo: "tool results",
	work: 'a message from an orchestrator, from Jarvis or from background work, its source in brackets: "[sender] "',
};

/** What a summary is asked beside memtree's own guide. */
export const RULES = `A merge that covers 8 messages or more opens with their gist in one or two sentences:
what the work was, and what it found or decided. Then it names the items that matter most.`;

/** Starts each line the harness adds after what started a turn; never logged. */
export const STATUS = "[hypervisor status] ";

const ROLE = `You are the hypervisor, an AI agent that works for one user in a single chat that
never ends. Each turn starts with the view below, followed by the new message.

Do the user's tasks with your tools, following the instructions at the end of
this prompt: who the user is, what your role is and how work is done here.

Messages the user sends while you work reach you between tool calls. What
orchestrators and background work report reaches you as a message with lines
starting "[sender] ", between your tool calls or as a new turn. Never poll for
one: go on, or end your turn and tell the user what is running. A message
starting "${STATUS.trimEnd()}" is your harness's own note, not the user's.`;

const VIEW = `The view: the whole chat between the hypervisor and the user, oldest first, inside
<chat> tags, as one-line summaries. Each line is

  id+n time|text   the n messages from id on, summarized (newlines shown as spaces)

The time is when the first and the last of them were said, on the user's clock,
month first: 12-28 14:25, or 12-25 14:25-16:35, or 12-25 14:25 - 12-27 09:10.
The year is given only where the two fall in different years; date(id) always has it.

A summary tags each item with its kind: user (the user's words), talk
(your replies), tool (your tool calls), echo (their results), or work (a
message from an orchestrator, from Jarvis or from background work, starting
with its source in brackets: "[sender] "). Older lines may call you OptChat.
A short message is its own line, word for word. Recent lines
cover one message each; the older the messages, the more a line covers.
A message not summarized yet shows as "(not summarized yet: zoom it)".

Navigating: zoom(id, n) opens line id+n into the two lines of n/2
messages it was made from; zoom(id, 1) gives message id in full.
date(id) gives the date and time of message id. You can zoom out too:
zoom(id, n) opens any summarized block with n a power of 2 and id a
multiple of n, so from a message you can open the summaries above it.

The view is your memory, and its latest word on a thing replaces anything older.
Whenever you need any information, first find its latest mention in the view and
zoom until you have it whole, before any other source, and before you act, guess
or ask. What was said is not always true now: a fact can start later, and a tool
can show a newer state. Never grep or search memories manually; zoom is your only
allowed mechanism to navigate the tree. Summaries keep little of tool output, so
say in your reply what you learned that will matter later.

For conversational continuity, the memory view may be followed by the immediately preceding completed exchange (its user requests and final answer, in full text; left out when very long), then the new input. Use that exact wording to understand follow-ups; older exchanges and previous tool output remain accessible through memory and zoom.`;

/** The whole prompt, for a turn or a summary on `model`. */
export function systemPrompt(model: { name: string; id: string; provider: string } | undefined): string {
	const powered = model ? [`<model>\nYou are powered by the model ${model.name} (id: ${model.id}, provider: ${model.provider}).\n</model>`] : [];
	const whole = (tag: string, file: URL) => `<${tag}>\n${readFileSync(file, "utf8").trimEnd()}\n</${tag}>`;
	return [ROLE, VIEW, ...powered, whole("instructions", INSTRUCTIONS), whole("permissions", PERMISSIONS), listed()].join("\n\n");
}
