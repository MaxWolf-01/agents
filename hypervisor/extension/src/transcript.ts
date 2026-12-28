// What a turn sends and what memory logs of it, as values.
// Adapted from pi-optchat (https://github.com/jonaslsaa/pi-optchat, src/transcript.ts and src/core/messages.ts), under the
// notice in ../LICENSE-pi-optchat.

import type { AgentMessage } from "@earendil-works/pi-agent-core";
import { getCurrentSystemMessage, type ImageContent, type Message, type TextContent, type UserMessage } from "@earendil-works/pi-ai";
import { CAP, cachePayload, cap } from "memtree";
import { type KINDS, STATUS } from "./prompt.ts";
import { by } from "./skills.ts";

export type Kind = keyof typeof KINDS;
type Content = string | (TextContent | ImageContent)[];

/** The details that have memory log a tool's result as `work`, what someone told the hypervisor, and not as its echo. */
export const WORK_RESULT = { memory: "work" } as const;

/** The most bytes of text the previous exchange is sent whole with; a larger one, usually a big paste, is left to the view. */
const PREVIOUS = 16_000;

/** A message's text, each image in it replaced by what `ref` says of it. */
export function textOf(content: Content, ref: (image: ImageContent) => string = () => ""): string {
	if (typeof content === "string") return content;
	return content.map((part) => (part.type === "text" ? part.text : ref(part))).filter(Boolean).join("\n");
}

/** What memory logs of a message, in order. */
export function said(message: AgentMessage, ref?: (image: ImageContent) => string): { kind: Kind; text: string }[] {
	if (message.role === "user") return [{ kind: "user", text: textOf(message.content, ref) }];
	if (message.role === "custom") return [{ kind: "work", text: textOf(message.content, ref) }];
	if (message.role === "toolResult") {
		const work = (message.details as { memory?: unknown } | undefined)?.memory === WORK_RESULT.memory;
		const text = textOf(message.content, ref);
		return [work ? { kind: "work", text } : { kind: "echo", text: cap(`${message.toolName}: ${text}`) }];
	}
	if (message.role !== "assistant") return [];
	const blocks = message.content.flatMap((block): { kind: Kind; text: string }[] => {
		if (block.type === "text" && block.text.trim()) return [{ kind: "talk", text: block.text }];
		if (block.type === "toolCall") return [{ kind: "tool", text: `${block.name} ${JSON.stringify(block.arguments)}` }];
		return [];
	});
	if (message.stopReason !== "error" && message.stopReason !== "aborted") return blocks;
	return [...blocks, { kind: "echo", text: `Agent ${message.stopReason}: ${message.errorMessage ?? "No further details"}` }];
}

/** A tool's result with its text capped as memory caps it, or nothing where it fits. */
export function bounded(message: AgentMessage): AgentMessage | undefined {
	if (message.role !== "toolResult") return undefined;
	const text = textOf(message.content);
	if (text.length <= CAP) return undefined;
	return { ...message, content: [{ type: "text", text: cap(text) }, ...message.content.filter((part) => part.type === "image")] };
}

/** What a finished run leaves the next turn to read word for word: its requests and its final answer. None where it ended without one. */
export function exchange(run: readonly Message[], ref: (image: ImageContent) => string): Message[] | undefined {
	const answer = run.findLast((m) => m.role === "user" || m.role === "assistant");
	if (answer?.role !== "assistant" || answer.stopReason !== "stop" || answer.content.some((block) => block.type === "toolCall")) return undefined;
	const content = answer.content.filter((block) => block.type === "text").map(({ text }) => ({ type: "text" as const, text }));
	if (!content.some(({ text }) => text.trim())) return undefined;
	const requests = run.filter((m) => m.role === "user").map((m): UserMessage => ({ ...m, content: textOf(m.content, ref) }));
	const whole = [...requests, { ...answer, content }];
	return whole.reduce((sum, m) => sum + Buffer.byteLength(textOf(m.content as Content)), 0) <= PREVIOUS ? whole : [];
}

const NAMED = new RegExp(by("([a-z-]+)"), "g");

/**
 * `run` with the text of each of `skills` that its messages name, under the first message that names it. A request alone
 * carries them: in memory, every ping would leave the same text to summarize.
 */
export function carrying(run: readonly Message[], skills: ReadonlyMap<string, string>): Message[] {
	const left = new Map(skills);
	return run.map((message) => {
		if (message.role !== "user") return message;
		const texts = [...textOf(message.content).matchAll(NAMED)].flatMap(([, name]) => {
			const text = left.get(name);
			return left.delete(name) ? [{ type: "text" as const, text: `\n\n<skill name="${name}">\n${text}\n</skill>` }] : [];
		});
		return texts.length ? { ...message, content: [...blocks(message.content), ...texts] } : message;
	});
}

const blocks = (content: Content): (TextContent | ImageContent)[] => (typeof content === "string" ? [{ type: "text", text: content }] : content);

/**
 * The messages of a request: the system prompt, the view in front of the first message's words, the previous exchange, the run
 * so far, and last, where the request takes new input, the status line, which so never moves what is cached before it.
 */
export function context(canonical: readonly AgentMessage[], { view, previous, run, status }: { view: readonly string[]; previous: readonly Message[]; run: readonly Message[]; status?: string }): AgentMessage[] {
	const system = getCurrentSystemMessage(canonical as readonly Message[]);
	const [first, ...rest] = [...previous, ...run];
	if (first?.role !== "user") throw new Error("The turn has no message to answer.");
	const [opening, ...others]: (TextContent | ImageContent)[] = blocks(first.content);
	const words = opening?.type === "text" ? [{ ...opening, text: `\n\n${opening.text}` }, ...others] : [...(opening ? [opening] : []), ...others];
	const viewed: UserMessage = { ...first, content: [...view.map((text) => ({ type: "text" as const, text })), ...words] };
	const newInput = run.at(-1)?.role !== "toolResult";
	const note: UserMessage[] = status && newInput ? [{ role: "user", content: [{ type: "text", text: STATUS + status }], timestamp: 0 }] : [];
	return [...(system ? [system] : []), viewed, ...rest, ...note];
}

/**
 * Marks a turn's request to Anthropic for the cache, up to the message before the status line: the next request has no such
 * line there, and would find nothing cached past the view.
 */
export function cached(payload: unknown): unknown {
	const { messages } = payload as { messages: { role: string; content: string | { type: string; text?: string; cache_control?: unknown }[] }[] };
	const at = messages.findLastIndex(({ role, content }) => role === "user" && textOf(content as Content).startsWith(STATUS));
	const [line] = at < 0 ? [] : messages.splice(at, 1);
	cachePayload(payload);
	if (line) {
		// pi has marked the end of the request, and Anthropic takes four marks at most.
		if (typeof line.content !== "string") for (const block of line.content) delete block.cache_control;
		messages.splice(at, 0, line);
	}
	return payload;
}
