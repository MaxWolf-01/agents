// The live hypervisor: this extension beside our pi-optchat fork, which holds the memory (`hv` starts pi with both). It
// registers the session tools, the inbox, tell_jarvis, waiting and judge, wait and the explorer's read tools, and makes them, with
// OptChat's `zoom` and `date`, the whole active set: OptChat's own `spawn` and `tell` run pi subagents with pi's coding tools, which
// lifelong-hypervisor#P4 rules out. A message waits in the inbox, listed on OptChat's status line, until the hypervisor
// reads it; a ping reaches OptChat as a report and starts a turn, as does what wait and a background delegate post.
// While it runs it follows the hub's queue of what waits on max, and a ping says when something there is to judge.
// Every turn, max's, a report's or an explore step's, opens with what `turns.ts` tells of the time, and
// every tool result ends with when it finished and how long it took.
// Either way memory logs it as `work`, not as max's. Each message max types is saved as a numbered file and reaches
// the hypervisor with that file's path under it, so it passes a message on by path. `hv` loads this extension before
// OptChat, whose input handler journals the message as it will arrive, path line included. `/explore` runs explore steps
// on the same profile (`exploring.ts`).

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { exploreTools } from "./explore.ts";
import { exploring, usageLog } from "./exploring.ts";
import { inbox } from "./inbox.ts";
import { type JarvisConfig, jarvisFromEnvironment } from "./jarvis.ts";
import { append } from "./journal.ts";
import { fromEnvironment, type SessionConfig } from "./sessions.ts";
import { background, waitTool } from "./pace.ts";
import { save } from "./inputs.ts";
import { type HubConfig, hubOf, watchQueue } from "./queue.ts";
import { inboxTool, jarvisTool, queueTools, sessionTools } from "./tools.ts";
import { took, turns } from "./turns.ts";
import { watch } from "./watch.ts";

/** OptChat's memory tools, which stay active. */
export const MEMORY = ["zoom", "date"];
/** Where OptChat takes a report from another extension (pi-optchat's `REPORT_CHANNEL`). */
const REPORT_CHANNEL = "optchat:report";
/** Where OptChat asks other extensions for their status line (pi-optchat's `STATUS_CHANNEL`). */
const STATUS_CHANNEL = "optchat:status";
/** How often the watch takes the inbox's pings. */
const WATCH_MS = 3000;

/** Under `config.home`'s `.local/share/hypervisor-inputs/`: max's messages. Under `config.store`: `spawned.jsonl`, the windows start_session opened; `inbox/`, the messages that wait, and `inbox/read/` those read or delivered; `watch.jsonl`, a line for each take of the pings that failed; `explore.jsonl`, what explore runs found; `alive`, `last-turn` and `downtime-notice.txt`, what each turn's opening is told from (`turns.ts`), and `time.jsonl`, a line for each write of theirs that failed; `judgments.json`, the place of each thing that waits on max (`queue.ts`), and `queue.jsonl`, a line for each failure to follow the hub. `config.clock` tells the time. `config.usage` is OptChat's usage log for the profile, which an explore run's token cap reads. `config.jarvis` is where tell_jarvis reaches Jarvis's mailbox, by default where the environment says, and `config.hub` where the container hub listens, by default its socket in `config.home`. */
export function live(config: SessionConfig & { usage?: string; jarvis?: JarvisConfig; hub?: HubConfig; clock?: () => number }): (pi: ExtensionAPI) => void {
	const clock = config.clock ?? Date.now;
	const hub = config.hub ?? hubOf(config.home);
	return (pi) => {
		const messages = inbox(config.store);
		const work = background(messages);
		const tools = [...sessionTools(config, work), inboxTool(messages), jarvisTool(config.jarvis ?? jarvisFromEnvironment()), ...queueTools(hub, config.store, clock), waitTool(work), ...exploreTools(config)];
		for (const tool of tools) pi.registerTool(tool);
		pi.events.on(STATUS_CHANNEL, (data) => {
			const line = messages.statusLine();
			if (line) (data as { lines: string[] }).lines.push(line);
		});
		const time = turns(config.store, clock, (error) => void append(config.store, "time.jsonl", { at: new Date(clock()).toISOString(), error: String(error) }).catch(() => {}));
		/** The openings max's messages went out with, so one pi hands back to the editor and he sends again gets only a new one. */
		const opened = new Set<string>();
		const open = () => {
			const opening = time.opening();
			time.shown();
			opened.add(opening);
			return opening;
		};
		pi.on("input", async (event) => {
			// What another extension sends, a ping or a report among them, is not max's.
			if (event.source === "extension" || !event.text.trim()) return { action: "continue" };
			const given = [...opened].find((opening) => event.text.startsWith(`${opening}\n\n`));
			const text = given === undefined ? event.text : event.text.slice(given.length + 2);
			const saved = await save(config.home, text);
			return { action: "transform", text: `${open()}\n\n${saved}` };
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
		let watching: ReturnType<typeof watch> | undefined;
		let unfollow: (() => void) | undefined;
		pi.on("session_start", () => {
			time.started();
			pi.setActiveTools([...MEMORY, ...tools.map((tool) => tool.name)]);
			watching ??= watch(
				messages,
				WATCH_MS,
				(pings) => {
					// No profile open yet, or an import running: nothing takes the report, and the inbox keeps the pings for the next take.
					const report: { text: string; taken?: boolean } = { text: [time.opening(), ...pings].join("\n") };
					pi.events.emit(REPORT_CHANNEL, report);
					if (report.taken === true) time.shown();
					return report.taken === true;
				},
				(error) => void append(config.store, "watch.jsonl", { at: new Date().toISOString(), error: String(error) }).catch(() => {}),
			);
			unfollow ??= watchQueue(hub, config.store, messages, (error) => void append(config.store, "queue.jsonl", { at: new Date().toISOString(), error: String(error) }).catch(() => {}), { clock });
		});
		pi.on("session_shutdown", async () => {
			unfollow?.();
			unfollow = undefined;
			watching?.stop();
			watching = undefined;
			// What still runs posts that it stopped, which the next session's watch delivers.
			await work.stop();
		});
		exploring(pi, { store: config.store, usage: config.usage, open });
	};
}

/** The extension as pi loads it (`pi -e`), configured as `hv` sets the environment. */
export default live({ ...fromEnvironment(), usage: usageLog() });
