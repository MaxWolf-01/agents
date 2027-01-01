// The hypervisor's memory, through memtree: every turn is a fresh call over the view, the exchange before it and what it has
// said so far, and never over pi's own transcript. What is said is logged as it is said. What reaches the hypervisor is
// saved first, and is sent again after a start that finds it unanswered.
// The wiring is adapted from pi-optchat (https://github.com/jonaslsaa/pi-optchat, src/index.ts), under the notice in
// ../LICENSE-pi-optchat.

import path from "node:path";
import type { ImageContent, Message } from "@earendil-works/pi-ai";
import { type ExtensionAPI, type ExtensionContext, defineTool, resizeImage, type ToolDefinition } from "@earendil-works/pi-coding-agent";
import { files, lock, Memory, PAGE } from "memtree";
import { Type } from "typebox";
import { checkpoint } from "./checkpoint.ts";
import { type Pending, pending } from "./pending.ts";
import { KINDS, NAME, RULES, systemPrompt } from "./prompt.ts";
import { texts } from "./skills.ts";
import { summaries } from "./summaries.ts";
import { formatLocal, formatSpan } from "./time.ts";
import { bounded, cached, carrying, context, exchange, type Kind, said, textOf } from "./transcript.ts";
import { usageLog } from "./usage.ts";

export interface Remembering {
	/** Saves what max typed before pi takes it, `queued` where a turn runs. Says why where it could not, and the hypervisor must not see the message. */
	typed(text: string, images: ImageContent[], queued: boolean): Promise<string | undefined>;
	/** `zoom` and `date`, by which the hypervisor reads its memory. */
	tools: ToolDefinition[];
	/** Saves a report and starts a turn on it, or hands it to the turn that runs. `false` where it was not saved. */
	report(text: string): boolean;
	/** Whether a report is saved that no turn has read yet, of which pi may not know. */
	owes(): boolean;
}

/** How a report of `Remembering.report` shows in pi. */
const REPORT = "report";
/** Memory's images fit this, some 1.5 MB each. */
const IMAGE = { maxWidth: 2048, maxHeight: 2048, maxBytes: 2 * 1024 * 1024, jpegQuality: 85 };
/** The signals a shutdown of the machine or its tmux ends pi with. pi then aborts the turn, as Escape does. */
const KILLS = ["SIGTERM", "SIGHUP"] as const;

/** A memory held open, from one session's start to its end. */
interface Open {
	memory: Memory<Kind>;
	inputs: ReturnType<typeof pending>;
	reports: ReturnType<typeof pending>;
	log: ReturnType<typeof usageLog>;
	/** What the start found unanswered. */
	unanswered: (Pending & { kind: Kind; receipt: string })[];
	/** The message it went out again in. */
	again?: string;
	/** The run's messages, and the ids of those logged before its view was taken. */
	run: Message[];
	carried: number[];
	/** How memory names the images in them. */
	refs: Map<ImageContent, string>;
	view?: string[];
	previous: Message[];
	/** Memory could not be written: no turn runs until the next start. */
	fault?: string;
	killed: boolean;
	close(): Promise<void>;
}

const reportReceipt = ({ id }: Pending) => `report:id:${id}`;
/** Whether `content` is the message `text`, under which pi puts notes on the images it resized or left out. */
const typedIn = (content: Parameters<typeof textOf>[0], text: string) => textOf(content) === text || textOf(content).startsWith(`${text}\n\n[Image`);
const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

/**
 * Keeps the hypervisor's memory in the directory `dir`, in the files memtree and pi-optchat share.
 * `opening` gives the lines a turn opens with, which it then shows, and `status` what the harness has to add to one.
 */
export function remembering(pi: ExtensionAPI, { dir, opening, status }: { dir: string; opening: () => string; status: () => string | undefined }): Remembering {
	let open: Open | undefined;
	let closed = "The hypervisor's memory is not open.";
	const held = () => {
		if (!open) throw new Error(closed);
		return open;
	};
	const tools = () => {
		const all = new Map(pi.getAllTools().map((tool) => [tool.name, tool]));
		// In the turns' order, which the cache holds them in.
		return pi.getActiveTools().flatMap((name) => all.get(name) ?? []);
	};

	const start = async (ctx: ExtensionContext): Promise<Open> => {
		const release = await lock(dir, `the hypervisor, process ${process.pid}`);
		try {
			const warn = (problem: string) => ctx.ui.notify(`memory: ${problem}`, "warning");
			const log = usageLog(path.join(dir, "usage.jsonl"), ctx.sessionManager.getSessionId());
			const inputs = pending(path.join(dir, "pending-inputs.json"));
			const reports = pending(path.join(dir, "pending-reports.json"));
			const unanswered = [
				...inputs.unread().map((item) => ({ ...item, kind: "user" as const, receipt: item.id })),
				...reports.unread().map((item) => ({ ...item, kind: "work" as const, receipt: reportReceipt(item) })),
			].sort((a, b) => a.date.localeCompare(b.date));
			const shown = () => {
				const { messages, done, total, failing, error } = memory.status;
				const lines = done < total ? `, ${done} of ${total} lines written` : "";
				ctx.ui.setStatus("memory", `memory: ${messages} messages${lines}${failing ? `, ${failing} failing: ${error}` : ""}`);
			};
			const memory = new Memory<Kind>({
				name: NAME,
				store: files(dir, { warn }),
				kinds: KINDS,
				when: formatSpan,
				model: summaries(ctx, tools, log),
				prompt: () => ({ system: systemPrompt(ctx.model), rules: RULES }),
				shrink: async (image) => {
					const small = await resizeImage(Buffer.from(image.data, "base64"), image.mimeType, IMAGE);
					return small ? { ...image, data: small.data, mimeType: small.mimeType } : undefined;
				},
				onChange: () => shown(),
				warn,
			});
			shown();
			const opened: Open = {
				memory, inputs, reports, log, unanswered, run: [], carried: [], refs: new Map(), previous: [], killed: false,
				async close() {
					for (const signal of KILLS) process.off(signal, kill);
					await memory.close();
					await release();
				},
			};
			const kill = () => void (opened.killed = true);
			for (const signal of KILLS) process.on(signal, kill);
			return opened;
		} catch (error) {
			await release();
			throw error;
		}
	};

	const send = (report: Pending) => pi.sendMessage({ customType: REPORT, content: report.text, display: true, details: { id: report.id } }, { triggerTurn: true, deliverAs: "steer" });

	/** Sends what the last process left unanswered, as one message. */
	const sendAgain = (o: Open) => {
		if (!o.unanswered.length) return;
		const note = "You stopped before you had answered what follows. Your view shows what you had done about it by then.";
		o.again = [opening(), note, ...o.unanswered.map(({ text }) => text)].join("\n\n");
		const images = o.unanswered.flatMap((item) => o.memory.images((item.images ?? []).join("\n")));
		pi.sendUserMessage([{ type: "text", text: o.again }, ...images], { deliverAs: "followUp" });
	};

	/** Logs a message, one that a start sent again only where the log lacks it, and returns the ids of what it says. */
	const remember = (o: Open, said: { kind: Kind; text: string }[], date: string, receipt?: string): number[] => {
		const logged = receipt === undefined ? undefined : o.memory.entries.findLast((entry) => entry.receipt === receipt);
		if (logged) return [logged.i];
		return said.map(({ kind, text }) => o.memory.append({ kind, text, date, ...(receipt === undefined ? {} : { receipt }) }));
	};

	/** Logs what `from`, a message pi finished, says. */
	const logged = async (o: Open, from: Parameters<typeof said>[0]): Promise<number[]> => {
		if (from.role === "user" && o.again !== undefined && typedIn(from.content, o.again)) {
			const { unanswered } = o;
			for (const { id } of unanswered) (o.inputs.take((item) => item.id === id), o.reports.take((item) => item.id === id));
			return unanswered.flatMap(({ kind, text, images = [], date, receipt }) => remember(o, [{ kind, text: [text, ...images].join("\n") }], date, receipt));
		}
		const date = new Date("timestamp" in from ? from.timestamp : Date.now()).toISOString();
		// A page of zoom names the images that come with it, which memory keeps already.
		if ((from.role === "user" || from.role === "toolResult") && typeof from.content !== "string" && !(from.role === "toolResult" && from.toolName === "zoom"))
			for (const part of from.content) if (part.type === "image") o.refs.set(part, await o.memory.keep(part));
		const lines = said(from, (image) => o.refs.get(image) ?? "");
		if (from.role === "custom") {
			const id = (from.details as { id?: string } | undefined)?.id;
			const report = o.reports.take((item) => item.id === id);
			return remember(o, lines, date, report && reportReceipt(report));
		}
		if (from.role !== "user") return remember(o, lines, date);
		const input = o.inputs.take((item) => typedIn(from.content, item.text));
		return remember(o, lines, date, input?.id);
	};

	/** Ends the turn, and every one until the next start: going on would lose what is said. */
	const fail = (o: Open, ctx: ExtensionContext, error: unknown) => {
		o.fault = `The hypervisor's memory could not be written, so it answers nothing until it is started again: ${message(error)}`;
		ctx.abort();
		ctx.ui.notify(o.fault, "error");
	};

	pi.on("session_start", async (_event, ctx) => {
		try {
			open = await start(ctx);
		} catch (error) {
			closed = `The hypervisor's memory did not open: ${message(error)}`;
			ctx.ui.notify(closed, "error");
			return;
		}
		// pi takes a message only once every handler of the start is done.
		const o = open;
		setImmediate(() => {
			if (open === o) sendAgain(o);
		});
	});
	pi.on("session_shutdown", async () => {
		const o = open;
		open = undefined;
		await o?.close();
	});

	pi.on("before_agent_start", (_event, ctx) => {
		if (open) Object.assign(open, { run: [], carried: [], refs: new Map(), view: undefined });
		return { systemPrompt: systemPrompt(ctx.model) };
	});
	pi.on("message_end", async (event, ctx) => {
		const o = open;
		if (!o) return undefined;
		const capped = bounded(event.message);
		const said = capped ?? event.message;
		try {
			o.carried.push(...(await logged(o, said)));
			if (said.role === "assistant") o.log("main", said);
		} catch (error) {
			fail(o, ctx, error);
		}
		if (said.role === "custom") o.run.push({ role: "user", content: said.content, timestamp: said.timestamp });
		else if (said.role === "user" || said.role === "assistant" || said.role === "toolResult") o.run.push(said);
		return capped && { message: capped };
	});
	pi.on("context_with_system", async (event, ctx) => {
		try {
			const o = held();
			if (o.fault) throw new Error(o.fault);
			o.view ??= (await o.memory.turn({ carries: o.carried, signal: ctx.signal })).view;
			return { messages: context(event.messages, { view: o.view, previous: o.previous, run: carrying(o.run, texts()), status: status() }) };
		} catch (error) {
			// pi goes on with its own transcript where a handler throws, so the turn is ended here.
			const stopped = ctx.signal?.aborted;
			ctx.abort();
			if (!stopped) ctx.ui.notify(message(error), "error");
			return { messages: [{ role: "system" as const, content: "The hypervisor's memory is not available. Stop.", timestamp: 0 }] };
		}
	});
	pi.on("before_provider_request", (event, ctx) => (ctx.model?.api === "anthropic-messages" ? cached(event.payload) : event.payload));
	pi.on("agent_settled", async (_event, ctx) => {
		const o = open;
		if (!o) return;
		o.previous = exchange(o.run, (image) => o.refs.get(image) ?? "") ?? o.previous;
		try {
			// What a kill or a fault cut off stays saved, for the next start to send again.
			if (!o.killed && !o.fault) {
				o.inputs.settle();
				o.reports.settle();
				// Escape empties pi's queue, and with it a report the run had not read.
				for (const report of o.reports.unread()) send(report);
			}
		} catch (error) {
			fail(o, ctx, error);
		}
		await checkpoint(dir).catch((error) => ctx.ui.notify(`The hypervisor's memory was not committed: ${message(error)}`, "error"));
	});
	// Each turn's request is its own, and memory folds what pi would compact.
	pi.on("cache_warming_decision", () => ({ action: "stop" }));
	pi.on("session_before_compact", (_event, ctx) => {
		ctx.ui.notify("The hypervisor's memory summarizes its conversation, so pi has nothing to compact.", "info");
		return { cancel: true };
	});
	return {
		// With a fault no turn reads any until the next start.
		owes: () => open !== undefined && !open.fault && open.reports.unread().length > 0,
		tools: memoryTools(() => held().memory),
		async typed(text, images, queued) {
			const o = open;
			if (!o) return closed;
			if (o.fault) return o.fault;
			try {
				const refs: string[] = [];
				for (const image of images) refs.push(await o.memory.keep(image));
				o.inputs.add(text, queued, refs);
				return undefined;
			} catch (error) {
				return `The message could not be saved: ${message(error)}`;
			}
		},
		report(text) {
			if (!open || open.fault) return false;
			try {
				send(open.reports.add(text, false));
				return true;
			} catch {
				return false;
			}
		},
	};
}

function memoryTools(memory: () => Memory<Kind>): ToolDefinition[] {
	return [
		defineTool({
			name: "zoom",
			label: "Zoom memory",
			description: `Open the line id+n of the view into the two lines of n/2 under it; n = 1 (the default) gives the message whole. A message over ${PAGE.toLocaleString("en-US")} characters comes in pages; offset and limit (characters) read any part of it, and are not needed for a shorter one. A message's images come back with it.`,
			parameters: Type.Object({
				id: Type.Integer({ minimum: 0 }),
				n: Type.Optional(Type.Integer({ minimum: 1 })),
				offset: Type.Optional(Type.Integer({ minimum: 0 })),
				limit: Type.Optional(Type.Integer({ minimum: 1, maximum: PAGE })),
			}),
			execute: async (_id, { id, n = 1, offset, limit }) => {
				const text = memory().zoom(id, n, offset, limit);
				return { content: [{ type: "text", text }, ...(n === 1 ? memory().images(text) : [])], details: undefined };
			},
		}),
		defineTool({
			name: "date",
			label: "Memory date",
			description: "The date and time of message id.",
			parameters: Type.Object({ id: Type.Integer({ minimum: 0 }) }),
			execute: async (_id, { id }) => ({ content: [{ type: "text", text: formatLocal(new Date(memory().date(id))) }], details: undefined }),
		}),
	] as ToolDefinition[];
}
