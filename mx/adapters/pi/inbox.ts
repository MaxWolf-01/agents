// The messages that wait for pi's sessions, each a file `pi_send.py` puts in `pi-inbox/`, given to the session from inside.
//
// A file's name says who has the message: a session, the process that held it, and when that process started. While the
// process runs, the message is for whatever session it holds, and after that for the process that resumes the session.
// Renaming the file moves the message, and of two processes that try only one succeeds.
// The file goes once the session's own file holds the message, by whose id a process that finds both knows it was given.
//
// While pi works, the message goes in at the end of a turn, as an entry pi writes at once: Escape empties the queue that
// `pi.sendMessage` puts it in.

import { existsSync, type FSWatcher, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, watch } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const TYPE = "mx-message";
/**
 * Milliseconds from a session's start to its first message: pi says nowhere that it has sent the prompt of its command
 * line, which it cannot while a turn runs.
 */
const STARTING = 1000;
/**
 * Milliseconds between looks while a message waits for what no event tells of: another process to end, or pi to finish
 * compacting.
 */
const AGAIN = 1000;

/** What a session is given of a message `pi_send.py` wrote. */
export type Message = { id: string; body: string };
/** A session in the process that holds it: whether a resume would find what it holds, and which messages those are. */
export type Holder = { session: string; pid: string; began: string; durable: boolean; holds: (id: string) => boolean };

export function readsInbox(pi: ExtensionAPI) {
	const inbox = path.join(process.env.XDG_STATE_HOME || path.join(homedir(), ".local", "state"), "mx", "pi-inbox");
	const own = { pid: String(process.pid), began: began(process.pid)! };
	const given = new Set<string>();
	let ctx: ExtensionContext | undefined;
	let resting = true;
	let watcher: FSWatcher | undefined;
	let timer: NodeJS.Timeout | undefined;

	/**
	 * The messages that wait for the session, as the one it is given. A message is given once in the life of this
	 * extension, whatever becomes of it, so that none is given in a loop.
	 */
	const unread = ({ sessionManager }: ExtensionContext) => {
		const file = sessionManager.getSessionFile();
		const ids = new Set(sessionManager.getEntries().flatMap((entry) => (entry.type === "custom_message" && entry.customType === TYPE ? (entry.details as { ids: string[] }).ids : [])));
		const { messages, later } = take(inbox, { ...own, session: sessionManager.getSessionId(), durable: !file || existsSync(file), holds: (id) => ids.has(id) });
		const fresh = messages.filter(({ id }) => !given.has(id));
		for (const { id } of fresh) given.add(id);
		const message = fresh.length > 0 && { customType: TYPE, content: fresh.map(({ body }) => body).join("\n\n"), display: true, details: { ids: fresh.map(({ id }) => id) } };
		return { message, later };
	};
	const look = () => {
		clearTimeout(timer);
		if (!ctx || !resting) return;
		try {
			watcher ??= watch(inbox, look);
			const { message, later } = ctx.isIdle() ? unread(ctx) : { message: false as const, later: true };
			if (message) pi.sendMessage(message, { triggerTurn: true });
			if (later) timer = setTimeout(look, AGAIN);
		} catch (error) {
			ctx.ui.notify(`${inbox}: ${error}`, "error"); // thrown from a timer, it would end pi
		}
	};

	pi.on("session_start", (_event, started) => {
		if (started.mode !== "tui") return;
		ctx = started;
		mkdirSync(inbox, { recursive: true });
		timer = setTimeout(look, STARTING);
	});
	pi.on("agent_start", () => {
		resting = false;
	});
	pi.on("turn_end", (event) => {
		const { message } = ctx && event.outcome === "completed" ? unread(ctx) : {};
		if (message) return { entries: [...event.entries, { type: "custom_message", ...message }], continue: true };
	});
	pi.on("agent_settled", ({ aborted }) => {
		resting = true;
		if (!aborted) return look();
		const { message } = ctx ? unread(ctx) : {};
		if (message) pi.sendMessage(message, { triggerTurn: false }); // whoever pressed Escape wants no turn
	});
	pi.on("session_shutdown", () => {
		clearTimeout(timer);
		watcher?.close();
		if (ctx) unread(ctx); // for the files of what it holds
		ctx = undefined;
	});
}

/** The messages in `inbox` that are the holder's to give, oldest first, each now its own; and whether one may be later. */
export function take(inbox: string, holder: Holder): { messages: Message[]; later: boolean } {
	const messages: Message[] = [];
	let later = false;
	const files = readdirSync(inbox).filter((name) => name.endsWith(".json")).map((name) => ({ name, at: name.slice(0, -".json".length).split("@") }));
	for (const { name, at: [session, pid, started, id] } of files.sort((a, b) => (a.at[3]! < b.at[3]! ? -1 : 1))) {
		if (pid !== holder.pid || started !== holder.began) {
			if (session !== holder.session) continue;
			if (began(pid!) === started) {
				later = true;
				continue;
			}
		}
		if (holder.holds(id!)) {
			if (holder.durable) rmSync(path.join(inbox, name), { force: true });
			continue;
		}
		// Until a session is durable, a message stays with the one before it, which can be resumed.
		const taken = path.join(inbox, `${[holder.durable ? holder.session : session, holder.pid, holder.began, id].join("@")}.json`);
		try {
			renameSync(path.join(inbox, name), taken);
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code === "ENOENT") continue; // another process took it
			throw error;
		}
		messages.push(JSON.parse(readFileSync(taken, "utf8")));
	}
	return { messages, later };
}

/** When a process started, as `base_harness.began` has it; undefined once it has ended. */
export function began(pid: number | string): string | undefined {
	try {
		return readFileSync(`/proc/${pid}/stat`, "utf8").split(")").at(-1)!.trim().split(" ")[19];
	} catch {
		return undefined;
	}
}
