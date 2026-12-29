import { randomBytes } from "node:crypto";
import { Type } from "typebox";
import { defineTool, type ToolDefinition } from "@earendil-works/pi-coding-agent";
import { act, type Act } from "./acts.ts";
import { drainStatus, writePlan } from "./drain.ts";
import type { Inbox } from "./inbox.ts";
import { type JarvisConfig, tellJarvis } from "./jarvis.ts";
import { say } from "./talk/word.ts";
import { formatLocal } from "./time.ts";
import { type HubConfig, judge, open, shownItem, waiting } from "./queue.ts";
import { DELEGATE_MINUTES, delegation, look, type SessionConfig, spawn, tell } from "./sessions.ts";
import type { Background } from "./pace.ts";
import { EFFORTS, FAMILIES, KINDS, machines, MODELS, PURPOSES } from "./place.ts";
import { WORK_RESULT } from "./transcript.ts";

/** A tool's answer: the text it printed, or `(nothing)`. */
export const answer = (text: string) => ({ content: [{ type: "text" as const, text: text.trimEnd() || "(nothing)" }], details: undefined });

/** The inbox tool: the plain messages that wait in `inbox`, listed without their text, or read and so out of it. */
export function inboxTool(inbox: Inbox): ToolDefinition {
	return defineTool({
		name: "inbox",
		label: "Inbox",
		description:
			"Your inbox: the messages orchestrators left you with hv tell, and Jarvis's, which wait for you. Without arguments, list them: id, sender, size and age. With an id, read that message; with a sender, read every message from it. A message you read leaves the inbox and stays in your memory.",
		parameters: Type.Object({
			id: Type.Optional(Type.String({ description: "A message's id, as the listing gives it." })),
			from: Type.Optional(Type.String({ description: "A sender, as the listing or the status line names it." })),
		}),
		execute: async (_id, { id, from }) => {
			if (id === undefined && from === undefined) return answer(inbox.list().join("\n") || "The inbox is empty.");
			const read = await inbox.read({ id, from });
			if (!read.length) return answer(`No unread message ${[id && `with id ${id}`, from && `from ${from}`].filter(Boolean).join(" ")}; inbox lists what waits.`);
			return { ...answer(read.join("\n\n")), details: WORK_RESULT };
		},
	}) as ToolDefinition;
}

/** The tell_jarvis tool: leaves Jarvis a message in its inbox, through the mailbox key `config` names. */
export function jarvisTool(config: JarvisConfig): ToolDefinition {
	return defineTool({
		name: "tell_jarvis",
		label: "Tell Jarvis",
		description:
			"Leave Jarvis, max's life assistant on his VPS, a message. It waits in Jarvis's inbox until Jarvis's next wake. What Jarvis sends you waits in your inbox, from jarvis.",
		parameters: Type.Object({ message: Type.String({ description: "The message, as Jarvis reads it." }) }),
		execute: async (_id, { message }) => answer(await tellJarvis(config, message)),
	}) as ToolDefinition;
}

/** The hosts tool: max's machines as they stand now, for the user whose home is `home`. */
export function hostsTool(home: string): ToolDefinition {
	return defineTool({
		name: "hosts",
		label: "Hosts",
		description:
			"max's machines, asked now: each account that work can run on there, what the machine is for, whether it can be reached, how busy it is, its free memory and disk, and the workers on it. It only looks.",
		parameters: Type.Object({}),
		execute: async (_id, _params, signal) => answer(await machines(home, signal)),
	}) as ToolDefinition;
}

/** The plan_drain tool: what the drain does, and the plan it works by. */
export function drainTool(home: string): ToolDefinition {
	return defineTool({
		name: "plan_drain",
		label: "Plan the drain",
		description:
			"The drain, which runs background jobs out of what each subscription's week has left. Without a plan: max's prompt, his limits, what each budget does and why, each job with what it has left and an item costs, and the plan as it stands. With one: replace the whole plan, and answer with the same.",
		parameters: Type.Object({
			plan: Type.Optional(
				Type.Array(
					Type.Object({
						budget: Type.String({ description: "A budget, as the drain names it." }),
						jobs: Type.Array(
							Type.Object({
								job: Type.String({ description: "A job that may run on the budget." }),
								items: Type.Optional(Type.Integer({ minimum: 1, description: "How many items of it at most; until nothing is left if not given." })),
							}),
							{ description: "Best first: the first that has something left runs." },
						),
					}),
					{ description: "Every budget that is to do something. One left out runs nothing." },
				),
			),
			why: Type.Optional(Type.String({ description: "One line for the drain's log: what in max's words or the limits made you plan it so." })),
		}),
		execute: async (_id, { plan, why }, signal) => {
			if (plan) await writePlan(home, plan, why ?? "", signal);
			return answer(await drainStatus(home, signal));
		},
	}) as ToolDefinition;
}

/** The tools for what waits on max: `waiting` lists it as the hub `config` names has it, `judge` ranks it, in `store`'s judgments, `act` does what max says is to become of it, and `tell_talk` says in his talk why it was not done. `clock` tells the time. */
export function queueTools(config: HubConfig, store: string, clock = Date.now): ToolDefinition[] {
	/** The version of each item as waiting last showed it, which is what a judgment judges. */
	const read = new Map<string, string>();
	const grade = (what: string) => Type.Integer({ minimum: 0, maximum: 3, description: `${what}: 0 not at all, 1 a little, 2 much, 3 most.` });
	return [
		defineTool({
			name: "waiting",
			label: "Waiting on max",
			description:
				"What waits on max, in his hub's queue: the open questions and to-dos of his sessions and the things of his life with a deadline. Without an id, list everything, what is to judge first, each with its id, what an answer unblocks as the session that asks says it, and your judgment of it, then in a line each what he put off, is done with or let go. With an id, that item whole, with what it rests on.",
			parameters: Type.Object({ id: Type.Optional(Type.String({ description: "An item's id, as the list gives it." })) }),
			execute: async (_id, { id }) => {
				const { items, away, silent } = await waiting(config, store);
				const missing = silent.length ? [`No answer from ${silent.join(", ")}: what waits there is missing here.`] : [];
				const now = clock();
				const chosen = id === undefined ? [...items.filter((item) => open(item, now)), ...items.filter((item) => !open(item, now))] : [...items, ...away].filter((item) => item.id === id);
				for (const item of chosen) read.set(item.id, item.version);
				const none = id === undefined ? "Nothing waits on max." : `Nothing with the id ${id} waits on max; waiting lists what does.`;
				const off = id === undefined ? away.map((item) => `${item.id}, off his list, ${item.away}: ${item.title}`) : [];
				return answer([...(chosen.length ? chosen.map((item) => shownItem(item, now, id !== undefined)) : [none]), ...(off.length ? [off.join("\n")] : []), ...missing].join("\n\n"));
			},
		}),
		defineTool({
			name: "judge",
			label: "Judge",
			description: "Place things that wait on max in his hub's queue, which shows them in the order your grades give, each with its why and its step. A judgment replaces the item's earlier one. Answers with what is still to judge.",
			parameters: Type.Object({
				judgments: Type.Array(
					Type.Object({
						id: Type.String({ description: "The item's id, as waiting gives it." }),
						urgent: grade("How much is lost by his answering later"),
						important: grade("How much his answer is worth"),
						why: Type.String({ minLength: 1, description: "One line max reads: why it sits where it does, from facts he can check." }),
						step: Type.String({ minLength: 1, description: "One line max reads: the first thing he does for it, done in a few minutes." }),
					}),
					{ minItems: 1 },
				),
			}),
			execute: async (_id, { judgments }) => {
				const queue = await waiting(config, store);
				const now = clock();
				const { gone, changed } = judge(store, queue, judgments, read, now);
				const judged = new Set(judgments.map(({ id }) => id).filter((id) => !gone.includes(id) && !changed.includes(id)));
				const left = queue.items.filter((item) => open(item, now) && !judged.has(item.id)).map((item) => item.id);
				return answer(
					[
						`Judged ${judged.size}.`,
						...(gone.length ? [`These wait no longer: ${gone.join(", ")}.`] : []),
						...(changed.length ? [`These are not as you last read them, so read them with waiting first: ${changed.join(", ")}.`] : []),
						left.length ? `Still to judge: ${left.join(", ")}.` : "Everything that waits is judged.",
					].join(" "),
				);
			},
		}),
		defineTool({
			name: "act",
			label: "Act on what waits",
			description:
				"Do on max's list what he said is to become of a thing that waits on him, as a press of his there would. skip: to the foot of the list for this sitting. later: off the list until a time. done: off the list, and the session that asked is told, with his word on it. let-go: off the list until it changes, its session not told. take-back: undoes the last of these on it, and a session told it is done is told it is not. Refused where a time is past the deadline or the session cannot be told, with why.",
			parameters: Type.Object({
				id: Type.String({ description: "The item's id, as waiting gives it." }),
				act: Type.Unsafe<Act["act"]>({ type: "string", enum: ["skip", "later", "done", "let-go", "take-back"] }),
				until: Type.Optional(Type.String({ description: 'For later: "an hour", "tonight", "tomorrow", "three days", "a week", or an ISO 8601 time.' })),
				past_deadline: Type.Optional(Type.Boolean({ description: "For later: true once max, told that the time is past the deadline, wants it all the same." })),
				word: Type.Optional(Type.String({ description: "For done: what he said of it, in his words." })),
			}),
			execute: async (_id, asked) => {
				const mark = await act(config, asked);
				return answer(mark?.until && mark.act === "later" ? `Off his list until ${formatLocal(new Date(mark.until * 1000))}.` : asked.act === "take-back" ? "On his list again." : `Taken: ${asked.act}.`);
			},
		}),
		defineTool({
			name: "tell_talk",
			label: "Tell the talk",
			description: "Say something to max in the talk by voice that runs now, on a thing he put off there and you did not: why, and what you need of him. What you do put off he hears from the talk by itself. Fails where no talk runs.",
			parameters: Type.Object({
				id: Type.String({ description: "The item's id." }),
				text: Type.String({ minLength: 1, description: "One or two sentences to be said to him aloud." }),
			}),
			execute: async (_id, { id, text }) => {
				await say(store, { item: id, text });
				return answer("The talk has it, and says it to him.");
			},
		}),
	] as ToolDefinition[];
}

/**
 * The session tools: each starts, messages, reads or delegates to a session, never acting itself. delegate can
 * also run in the background on `running`, its answer arriving as a ping.
 */
export function sessionTools(config: SessionConfig, running: Background): ToolDefinition[] {
	const session = Type.String({ description: "A session as look lists it: its tmux window (repo:window, or the window alone), its code (k7m4), its name, or its pid." });
	const dir = (what: string) => Type.String({ description: `${what}, absolute, under ~/, or relative to max's home.` });
	/** What decides where the work goes, the same for a session and a delegated task. */
	const work = {
		kind: Type.Unsafe<string>({ type: "string", enum: KINDS.map((kind) => kind.name), description: `The kind of work, the one of these that describes it best. ${KINDS.map((kind) => `${kind.name}: ${kind.says}.`).join(" ")}` }),
		account: Type.Optional(Type.String({ description: "The account the project's work is on, where it is not max's personal one." })),
		model: Type.Optional(Type.String({ description: `A model to use in the default's place, by its full name, such as ${MODELS.join(" or ")}: the one max named, or one you have a reason for.` })),
		effort: Type.Optional(Type.Unsafe<string>({ type: "string", enum: EFFORTS, description: "Another effort than the kind's default, where you have a reason: medium for more sophisticated code, say." })),
		wrote: Type.Optional(Type.Unsafe<string>({ type: "string", enum: FAMILIES, description: "For a review: the family of models that wrote what it judges, claude if not given. The other family reviews it." })),
	};
	return [
		defineTool({
			name: "start_session",
			label: "Start session",
			description:
				"Start an orchestrator: an interactive session on the model that is good at the work, in a new tmux window of the repo's tmux session, with the prompt as its first message. Its reports wait in your inbox; it pings you when it needs max. look shows what it is doing.",
			parameters: Type.Object({
				dir: dir("The repo's directory"),
				name: Type.String({ description: "The window's name: the ticket's slug, or a few words for the activity." }),
				prompt: Type.String({ description: "The orchestrator's first prompt: what max wants done, in his words where you have them." }),
				...work,
			}),
			execute: async (_id, params, signal) => answer(await spawn(config, params, signal)),
		}),
		defineTool({
			name: "tell_session",
			label: "Tell session",
			description:
				"Send a running session a message: an orchestrator you started, or any session look lists. It arrives as a cross-session message from the hypervisor, with a line telling it how to report back to you with hv tell. Returns once the message is delivered, not when the session answers: its report waits in your inbox, and a ping from it starts a turn. Fails when the session takes no messages, as one whose base harness has no inbox does not. To start work that has no session yet, use start_session or delegate.",
			parameters: Type.Object({ session, message: Type.String({ description: "The message, as the session should read it." }) }),
			execute: async (_id, params) => answer(await tell(config, params)),
		}),
		defineTool({
			name: "look",
			label: "Look",
			description: "Without a session: every agent session on this machine, with the base harness that runs it, its state and tmux window, and what each subscription has left, which can take a minute to read. With one: its state and the end of its pane.",
			parameters: Type.Object({ session: Type.Optional(session) }),
			execute: async (_id, params) => answer(await look(config, params)),
		}),
		defineTool({
			name: "delegate",
			label: "Delegate",
			description:
				`Have a one-shot session do a task and answer: reading a ticket, a board or a session page, or any change to code, tickets or docs. It starts only where something holds what it does. Returns where it went and why, then its answer, within ${DELEGATE_MINUTES} minutes.`,
			parameters: Type.Object({
				task: Type.String({ description: "What to do or find out, and what to answer with." }),
				dir: Type.Optional(dir("Where it runs, max's home if not given")),
				purpose: Type.Unsafe<string>({ type: "string", enum: Object.keys(PURPOSES), description: `What the task is for. ${Object.entries(PURPOSES).map(([name, says]) => `${name}: ${says}.`).join(" ")}` }),
				...work,
				background: Type.Optional(Type.Boolean({ description: "Return with an id once it has started, and end your turn: the answer arrives as a report starting [delegate <id>]." })),
			}),
			execute: async (_id, { background, ...params }, signal) => {
				const { says, run } = await delegation(config, params, signal);
				if (background !== true) return answer(`${says}\n\n${await run(signal)}`);
				const id = randomBytes(2).toString("hex");
				running.start(`delegate ${id}`, run);
				return answer(`Delegated as ${id}; its answer arrives as a report starting [delegate ${id}]. End your turn.\n${says}`);
			},
		}),
	] as ToolDefinition[];
}
