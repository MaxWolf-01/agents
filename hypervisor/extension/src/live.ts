// The live hypervisor: this extension in pi (`hv` starts it). To mx it is a session as any other, the same one at each start:
// it has a record, messages reach it by its mailbox, and what it does beside reading its memory it does by commands.
// Its tools are bash, `read` for what only a tool can show, an image, and memory's `zoom` and `date`.
// A message that is to wake it reaches it as a report and starts a turn, as a job's end does; any other is a letter, listed on
// the status line until it opens it with `sessions inbox`.
// Between turns it takes on its own code once that changed on disk (`newcode.ts`).
// While it runs it follows the hub's queue of what waits on max, and starts a ranking when one is due.
// Every turn, max's, a report's or an explore step's, opens with what `turns.ts` tells of the time, and
// every tool result ends with when it finished and how long it took.
// Each message max types is saved as a numbered file and reaches the hypervisor with that file's path under it, so it passes a
// message on by path. `/explore` runs explore steps on the same memory (`exploring.ts`).

// Imported first, so that a file which changes later in the start counts as changed.
import { type Code, followCode, ownCode } from "./newcode.ts";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createLocalBashOperations, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { handsOver, type Message } from "../../../mx/adapters/pi/inbox.ts";
import { keepsRecord } from "../../../mx/adapters/pi/session.ts";
import { type Config, fromEnvironment, memoryOf, sessionOf } from "./config.ts";
import { exploreTools } from "./explore.ts";
import { exploring } from "./exploring.ts";
import { ASKS_RANKING, delivered, emptiesOldInbox, statusLine } from "./inbox.ts";
import { append } from "./journal.ts";
import { save } from "./inputs.ts";
import { type LeadConfig, leadOf, whileItLeads } from "./leads.ts";
import { type HubConfig, hubOf, watchQueue } from "./queue.ts";
import { remembering } from "./remembering.ts";
import { shell } from "./shell.ts";
import { took, turns } from "./turns.ts";
import { WORK_RESULT } from "./transcript.ts";

const HV = fileURLToPath(new URL("../../hv", import.meta.url));
/** A command whose output is what others told the hypervisor, which memory keeps whole. */
const OPENS_INBOX = /\bsessions inbox\b/;

/** Under `config.home`'s `.local/share/hypervisor-inputs/`: max's messages. Under `config.store`: `inbox.jsonl`, a line for each take of its messages that failed; `explore.jsonl`, what explore runs found; `alive`, `last-turn` and `downtime-notice.txt`, what each turn's opening is told from (`turns.ts`), and `time.jsonl`, a line for each write of theirs that failed; `judgments.json`, the place of each thing that waits on max, and `ranking.json`, how the ranking of them stands (`queue.ts`), `queue.jsonl`, a line for each failure to follow the hub, `lead.jsonl`, one for each to follow who leads, and `code.jsonl`, one for each time its code on disk could not be followed or did not start. `config.clock` tells the time. `optchat/profiles/<config.profile>/`, by default `hv`'s, is the hypervisor's memory, its usage log among it, and lies where pi-optchat kept it. `config.lead` says where it is told which machine leads (`leads.ts`). `config.hub` is where the container hub listens, by default its socket in `config.home`. `config.code` is the code it runs, by default none that it follows. */
export function live(config: Config & { profile?: string; hub?: HubConfig; lead?: LeadConfig; clock?: () => number; code?: Code }): (pi: ExtensionAPI) => void {
	const clock = config.clock ?? Date.now;
	const hub = config.hub ?? hubOf(config.home);
	const lead = config.lead ?? leadOf(config.home);
	const name = config.profile ?? "hv";
	const profile = memoryOf(config.store, name);
	const session = sessionOf(config.store, name);
	const itself = config.store === path.join(config.home, ".local/share/hypervisor") && name === "hv";
	return (pi) => {
		/** From when max sends a message until the turn it starts has settled: pi counts as idle until that turn runs. */
		let coming = false;
		/** How many of the commands max runs with `!` have not ended, which pi counts as idle and ends with itself. */
		let commands = 0;
		let following: ReturnType<typeof followCode> | undefined;
		let unheard: (() => void) | undefined;
		/** pi is about to end for the code on disk: what comes waits for the next start. */
		let leaving = false;
		pi.on("input", ({ source }) => {
			coming ||= source !== "extension";
		});
		/** No turn comes of the message. */
		const refused = () => {
			coming = false;
			following?.look();
		};
		// First, since a message may come while the rest of the settling is done.
		pi.on("agent_settled", () => void (coming = false));
		pi.on("user_bash", () => {
			const local = createLocalBashOperations();
			return {
				operations: {
					async exec(...given) {
						commands++;
						try {
							return await local.exec(...given);
						} finally {
							commands--;
							following?.look();
						}
					},
				},
			};
		});
		let led: ReturnType<typeof whileItLeads> | undefined;
		// Before all else that a start does: where the lead moved since `hv` asked, the memory has gone to the new leader, and so has the mail.
		// The start then goes no further, as pi is ending.
		pi.on("session_start", async () => {
			led ??= whileItLeads(lead, failed("lead.jsonl"));
			if (!(await led.goesOn)) await new Promise(() => {});
		});
		// Before memory's own handlers, so that a prompt mx refuses is in no memory.
		keepsRecord(pi, { session, title: itself ? "hypervisor" : `hypervisor of ${profile}`, start: ["env", `HV_STORE=${config.store}`, `HV_PROFILE=${name}`, HV, "start"], refused });
		let waiting: ReturnType<typeof handsOver> | undefined;
		let emptied: (() => void) | undefined;
		const tools = [shell(pi, session), ...exploreTools(config).filter((tool) => tool.name === "read")];
		const time = turns(config.store, clock, (error) => void append(config.store, "time.jsonl", { at: new Date(clock()).toISOString(), error: String(error) }).catch(() => {}));
		let ranker: ReturnType<typeof watchQueue> | undefined;
		/** Whether the turn's last reply broke off. pi tries an error again, which ends in another agent_end, before it settles. */
		let broke = false;
		pi.on("agent_end", ({ messages }) => {
			const reply = messages.findLast((message) => message.role === "assistant");
			broke = reply?.stopReason === "error" || reply?.stopReason === "aborted";
		});
		// Before memory's own, which waits for a git commit: a message taken meanwhile starts the next turn.
		pi.on("agent_settled", () => ranker?.settled(broke));
		const memory = remembering(pi, { dir: profile, opening: () => open(), status: () => statusLine(waiting?.letters() ?? [], clock()) });
		tools.push(...memory.tools);
		for (const tool of tools) pi.registerTool(tool);
		/** The openings max's messages went out with, so one pi hands back to the editor and he sends again gets only a new one. */
		const opened = new Set<string>();
		const showed = (opening: string) => {
			time.shown();
			opened.add(opening);
			return opening;
		};
		const open = () => showed(time.opening());
		pi.on("input", async (event, ctx) => {
			// What another extension sends, a report among it, is not max's.
			if (event.source === "extension" || !event.text.trim()) return { action: "continue" };
			const given = [...opened].find((opening) => event.text.startsWith(`${opening}\n\n`));
			const text = given === undefined ? event.text : event.text.slice(given.length + 2);
			const saved = await save(config.home, text);
			const opening = time.opening();
			const typed = `${opening}\n\n${saved}`;
			const why = await memory.typed(typed, event.images ?? [], event.streamingBehavior !== undefined);
			if (why === undefined) {
				showed(opening);
				return { action: "transform", text: typed };
			}
			ctx.ui.notify(why, "error");
			ctx.ui.setEditorText(event.text);
			refused();
			return { action: "handled" };
		});
		// Every turn, max's or the harness's, is the hypervisor's last turn while it runs and once it ended.
		pi.on("agent_start", () => time.turned());
		pi.on("agent_end", () => time.turned());
		/** When each tool call in flight began, by its id. */
		const begun = new Map<string, number>();
		pi.on("tool_execution_start", (event) => void begun.set(event.toolCallId, clock()));
		pi.on("tool_result", (event) => {
			const started = begun.get(event.toolCallId);
			begun.delete(event.toolCallId);
			if (started === undefined) return undefined;
			const told = event.toolName === "bash" && !event.isError && OPENS_INBOX.test(String((event.input as { command?: unknown }).command));
			return { content: [...event.content, { type: "text" as const, text: `\n\n${took(started, clock())}` }], structuredContent: event.structuredContent, ...(told && { details: { ...(event.details as object | undefined), ...WORK_RESULT } }) };
		});
		const failed = (file: string) => (error: unknown) => void append(config.store, file, { at: new Date().toISOString(), error: String(error) }).catch(() => {});
		/** Starts a turn on what came. With no memory open none starts, and what came waits. */
		const report = (...came: string[]) => {
			if (leaving) return false;
			const taken = memory.report([time.opening(), ...came].join("\n"));
			if (taken) time.shown();
			return taken;
		};
		const keep = (messages: Message[]) => {
			const taken = report(...messages.map(delivered));
			if (taken && messages.some(({ from }) => from === ASKS_RANKING)) ranker?.taken();
			return taken;
		};
		pi.on("session_start", (_event, ctx) => {
			time.started();
			pi.setActiveTools(tools.map((tool) => tool.name));
			const ask = (body: string) => report(delivered({ id: "", from: ASKS_RANKING, body, at: clock() / 1000 }));
			ranker ??= watchQueue(hub, config.store, ask, failed("queue.jsonl"), { clock });
			try {
				emptied ??= emptiesOldInbox(config.store, session, failed("inbox.jsonl"));
			} catch (error) {
				failed("inbox.jsonl")(error);
			}
			waiting ??= handsOver(session, keep, failed("inbox.jsonl"));
			following ??= config.code && followCode(
				config.code,
				() => !coming && !commands && !memory.owes() && ctx.isIdle() && !ctx.hasPendingMessages() && !explores() && !ctx.ui.getEditorText().trim(),
				() => {
					leaving = true;
					ctx.shutdown();
				},
				(error) => {
					ctx.ui.notify(String(error), "warning");
					failed("code.jsonl")(error);
				},
			);
			// A draft he deletes brings no turn.
			unheard ??= following && ctx.ui.onTerminalInput(() => void setImmediate(() => ctx.ui.getEditorText().trim() || following?.look()));
		});
		pi.on("agent_settled", () => waiting?.look());
		pi.on("session_shutdown", () => {
			unheard?.();
			unheard = undefined;
			following?.stop();
			following = undefined;
			ranker?.stop();
			ranker = undefined;
			led?.stop();
			led = undefined;
			emptied?.();
			emptied = undefined;
			waiting?.stop();
			waiting = undefined;
		});
		const explores = exploring(pi, { store: config.store, usage: path.join(profile, "usage.jsonl"), open }, () => following?.look());
		// Last, once all that a turn's end does is done.
		pi.on("agent_settled", () => following?.look());
	};
}

/** The extension as pi loads it (`pi -e`), configured as `hv` sets the environment. */
export default live({ ...fromEnvironment(), profile: process.env.HV_PROFILE, code: ownCode({ ...process.env }) });
