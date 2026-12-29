// The live hypervisor: this extension in pi (`hv` starts it). It keeps the hypervisor's memory (`remembering.ts`) and registers the
// session tools, hosts, the inbox, plan_drain, tell_jarvis, waiting, judge, act and tell_talk, wait, bash, the explorer's read tools and memory's `zoom` and `date`, which
// are the whole active set. A message waits in the inbox, listed on the status line, until the hypervisor
// reads it; a ping reaches it as a report and starts a turn, as does what wait, a background delegate and a job that bash left running post.
// While it runs it follows the hub's queue of what waits on max, and a ping asks for a ranking when one is due.
// Every turn, max's, a report's or an explore step's, opens with what `turns.ts` tells of the time, and
// every tool result ends with when it finished and how long it took.
// Each message max types is saved as a numbered file and reaches the hypervisor with that file's path under it, so it passes a
// message on by path. `/explore` runs explore steps on the same memory (`exploring.ts`).

import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { exploreTools } from "./explore.ts";
import { exploring } from "./exploring.ts";
import { inbox } from "./inbox.ts";
import { type JarvisConfig, jarvisFromEnvironment } from "./jarvis.ts";
import { append } from "./journal.ts";
import { fromEnvironment, type SessionConfig } from "./sessions.ts";
import { background, waitTool } from "./pace.ts";
import { save } from "./inputs.ts";
import { type HubConfig, hubOf, watchQueue } from "./queue.ts";
import { remembering } from "./remembering.ts";
import { shell } from "./shell.ts";
import { drainTool, hostsTool, inboxTool, jarvisTool, queueTools, sessionTools } from "./tools.ts";
import { took, turns } from "./turns.ts";
import { watch } from "./watch.ts";

/** How often the watch takes what mx sent and the inbox's pings. */
const WATCH_MS = 3000;

/** Under `config.home`'s `.local/share/hypervisor-inputs/`: max's messages. Under `config.store`: `spawned.jsonl`, the windows start_session opened; `inbox/`, the messages that wait, and `inbox/read/` those read or delivered; `watch.jsonl`, a line for each take of the pings, or of what mx sent, that failed; `explore.jsonl`, what explore runs found; `alive`, `last-turn` and `downtime-notice.txt`, what each turn's opening is told from (`turns.ts`), and `time.jsonl`, a line for each write of theirs that failed; `judgments.json`, the place of each thing that waits on max, and `ranking.json`, how the ranking of them stands (`queue.ts`), and `queue.jsonl`, a line for each failure to follow the hub. `config.clock` tells the time. `optchat/profiles/<config.profile>/`, by default `hv`'s, is the hypervisor's memory, its usage log among it, and lies where pi-optchat kept it. `config.jarvis` is where tell_jarvis reaches Jarvis's mailbox, by default where the environment says, and `config.hub` where the container hub listens, by default its socket in `config.home`. */
export function live(config: SessionConfig & { profile?: string; jarvis?: JarvisConfig; hub?: HubConfig; clock?: () => number }): (pi: ExtensionAPI) => void {
	const clock = config.clock ?? Date.now;
	const hub = config.hub ?? hubOf(config.home);
	const profile = path.join(config.store, "optchat", "profiles", config.profile ?? "hv");
	return (pi) => {
		const messages = inbox(config.store);
		const work = background(messages);
		const { tool: bash, arrive } = shell(pi, profile, messages);
		const tools = [...sessionTools(config, work), hostsTool(config.home), inboxTool(messages), drainTool(config.home), jarvisTool(config.jarvis ?? jarvisFromEnvironment()), ...queueTools(hub, config.store, clock), waitTool(work), bash, ...exploreTools(config)];
		const time = turns(config.store, clock, (error) => void append(config.store, "time.jsonl", { at: new Date(clock()).toISOString(), error: String(error) }).catch(() => {}));
		let ranker: ReturnType<typeof watchQueue> | undefined;
		/** Whether the turn's last reply broke off. pi tries an error again, which ends in another agent_end, before it settles. */
		let broke = false;
		pi.on("agent_end", ({ messages }) => {
			const reply = messages.findLast((message) => message.role === "assistant");
			broke = reply?.stopReason === "error" || reply?.stopReason === "aborted";
		});
		// Before memory's own, which waits for a git commit: a ping taken meanwhile starts the next turn.
		pi.on("agent_settled", () => ranker?.settled(broke));
		const memory = remembering(pi, { dir: profile, opening: () => open(), status: messages.statusLine });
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
			// What another extension sends, a ping or a report among them, is not max's.
			if (event.source === "extension" || !event.text.trim()) return { action: "continue" };
			const given = [...opened].find((opening) => event.text.startsWith(`${opening}\n\n`));
			const text = given === undefined ? event.text : event.text.slice(given.length + 2);
			const saved = await save(config.home, text);
			const opening = time.opening();
			const typed = `${opening}\n\n${saved}`;
			const refused = await memory.typed(typed, event.images ?? [], event.streamingBehavior !== undefined);
			if (refused === undefined) {
				showed(opening);
				return { action: "transform", text: typed };
			}
			ctx.ui.notify(refused, "error");
			ctx.ui.setEditorText(event.text);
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
			return { content: [...event.content, { type: "text" as const, text: `\n\n${took(started, clock())}` }], structuredContent: event.structuredContent };
		});
		const failed = (error: unknown) => void append(config.store, "watch.jsonl", { at: new Date().toISOString(), error: String(error) }).catch(() => {});
		let watching: ReturnType<typeof watch> | undefined;
		pi.on("session_start", () => {
			time.started();
			pi.setActiveTools(tools.map((tool) => tool.name));
			ranker ??= watchQueue(hub, config.store, messages, (error) => void append(config.store, "queue.jsonl", { at: new Date().toISOString(), error: String(error) }).catch(() => {}), { clock });
			watching ??= watch(
				async () => {
					await arrive().catch(failed);
					await messages.takePings((pings) => {
						// With no memory open nothing takes the report, and the inbox keeps the pings for the next take.
						const taken = memory.report([time.opening(), ...pings].join("\n"));
						if (taken) {
							time.shown();
							ranker?.taken(pings);
						}
						return taken;
					});
				},
				WATCH_MS,
				failed,
			);
		});
		pi.on("session_shutdown", async () => {
			ranker?.stop();
			ranker = undefined;
			watching?.stop();
			watching = undefined;
			// What still runs posts that it stopped, which the next session's watch delivers.
			await work.stop();
		});
		exploring(pi, { store: config.store, usage: path.join(profile, "usage.jsonl"), open });
	};
}

/** The extension as pi loads it (`pi -e`), configured as `hv` sets the environment. */
export default live({ ...fromEnvironment(), profile: process.env.HV_PROFILE });
