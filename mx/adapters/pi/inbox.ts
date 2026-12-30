// The messages that wait for pi's sessions, each a file `pi_send.py` puts in `pi-inbox/`, given to the session from inside.
//
// A file's name says who has the message: a session, the process that held it, and when that process started. While the
// process runs, the message is for whatever session it holds, and after that for the process that resumes the session.
// Renaming the file moves the message, and of two processes that try only one succeeds.
// The file goes once the session's own file holds the message, by whose id a process that finds both knows it was given.
//
// While pi works, the message goes in at the end of a turn, as an entry pi writes at once: Escape empties the queue that
// `pi.sendMessage` puts it in.
//
// A message that is not to wake the session is a letter: the session's next turn is told who sent it and its subject, and
// `sessions inbox` opens it.

import { existsSync, type FSWatcher, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, watch } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const TYPE = "mx-message";
/**
 * Milliseconds a session's first message leaves the prompt of pi's command line to go first, so that one turn answers
 * both: pi says nowhere that it has none, or has sent it.
 */
const STARTING = 1000;
/**
 * Milliseconds a prompt pi has heard may take to begin its turn: other extensions have it first, of which `session.ts`
 * gives it to two hooks of 10 s each. Past them one has taken the prompt.
 */
const HEARD = 30_000;
/**
 * Milliseconds between looks while a message waits for what no event tells of: another process to end, or pi to finish
 * compacting.
 */
const AGAIN = 1000;

/** What a session is given of a message `pi_send.py` wrote. */
export type Message = { id: string; body: string; from?: string; subject?: string; wake?: false };
/** A session in the process that holds it: whether a resume would find what it holds, and which messages those are. */
export type Holder = { session: string; pid: string; began: string; durable: boolean; held: Set<string> };

export function readsInbox(pi: ExtensionAPI) {
	const inbox = directory();
	const own = thisProcess();
	const given = new Set<string>();
	const announced = new Set<string>();
	let ctx: ExtensionContext | undefined;
	let resting = true;
	let watcher: FSWatcher | undefined;
	let timer: NodeJS.Timeout | undefined;

	const holder = ({ sessionManager }: ExtensionContext): Holder => {
		const file = sessionManager.getSessionFile();
		const held = sessionManager.getEntries().flatMap((entry) => (entry.type === "custom_message" && entry.customType === TYPE ? (entry.details as { ids: string[] }).ids : []));
		return { ...own, session: sessionManager.getSessionId(), durable: !file || existsSync(file), held: new Set(held) };
	};
	/**
	 * The messages that wait for the session, as the one it is given. A message is given once in the life of this
	 * extension, whatever becomes of it, so that none is given in a loop.
	 */
	const unread = (ctx: ExtensionContext) => {
		clear(inbox, holder(ctx));
		const { messages, later } = take(inbox, holder(ctx));
		const fresh = messages.filter(({ id }) => !given.has(id));
		for (const { id } of fresh) given.add(id);
		const message = fresh.length ? { customType: TYPE, content: fresh.map(({ body }) => body).join("\n\n"), display: true, details: { ids: fresh.map(({ id }) => id) } } : undefined;
		return { message, later };
	};
	const look = () => {
		clearTimeout(timer);
		if (!ctx || !resting) return;
		try {
			watcher ??= watch(inbox, look);
			const { message, later } = ctx.isIdle() ? unread(ctx) : { message: undefined, later: true };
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
	// pi refuses a prompt that finds a turn running and does not say how it is to be queued: one of its command line that
	// comes after the message.
	pi.on("input", ({ text, images = [], source, streamingBehavior }) => {
		if (!ctx || source === "extension" || streamingBehavior) return;
		if (ctx.isIdle()) {
			// The prompt's turn is about to start, unless another extension takes the prompt.
			resting = false;
			clearTimeout(timer);
			timer = setTimeout(() => {
				resting = true;
				look();
			}, HEARD);
			return;
		}
		pi.sendUserMessage([{ type: "text", text }, ...images], { deliverAs: "followUp", expandPromptTemplates: true });
		return { action: "handled" };
	});
	pi.on("before_agent_start", () => {
		const fresh = ctx ? letters(inbox, holder(ctx)).filter(({ id }) => !announced.has(id)) : [];
		for (const { id } of fresh) announced.add(id);
		const lines = fresh.map(({ id, from, subject }) => `- ${id.split("-")[1]}, from ${from}: ${subject}`);
		if (lines.length) return { message: { customType: TYPE, content: ["Unread in your inbox, each opened by `sessions inbox` with its id:", ...lines].join("\n"), display: true, details: { ids: [] } } };
	});
	pi.on("agent_start", () => {
		clearTimeout(timer);
		resting = false;
	});
	// A new session's file is there from its first answer on, whose commands may run for long: a message it holds is no
	// longer to wait for the session before.
	pi.on("tool_execution_start", () => {
		if (ctx) clear(inbox, holder(ctx));
	});
	pi.on("turn_end", (event) => {
		const { message } = ctx && event.outcome === "completed" ? unread(ctx) : {};
		if (message) return { entries: [...event.entries, { type: "custom_message", ...message }], continue: true };
	});
	pi.on("agent_settled", ({ aborted }) => {
		resting = true;
		const { message } = ctx && aborted ? unread(ctx) : {};
		if (message) pi.sendMessage(message, { triggerTurn: false }); // whoever pressed Escape wants no turn
		look();
	});
	pi.on("session_shutdown", () => {
		clearTimeout(timer);
		watcher?.close();
		if (ctx) clear(inbox, holder(ctx));
		ctx = undefined;
	});
}

/** When a message was sent: `pi_send.py` begins its id with the nanoseconds. */
export const sentAt = ({ id }: Message) => new Date(Number(BigInt(id.split("-")[0]!) / 1_000_000n));

/**
 * For a pi whose extension keeps its messages itself: hands `keep` all that wait for `session` or for this process, oldest
 * first, now and whenever more come. Those `keep` takes, by returning true, move to `read/`; the others wait for the next look.
 */
export function handsOver(session: string, keep: (messages: Message[]) => boolean, failed: (error: unknown) => void) {
	const inbox = directory();
	mkdirSync(path.join(inbox, "read"), { recursive: true });
	const holder = { ...thisProcess(), session, durable: true, held: new Set<string>() };
	const look = () => {
		try {
			const { messages } = take(inbox, holder);
			if (!messages.length || !keep(messages)) return;
			const kept = new Set(messages.map(({ id }) => id));
			for (const { name, id } of files(inbox)) if (kept.has(id)) renameSync(path.join(inbox, name), path.join(inbox, "read", name));
		} catch (error) {
			failed(error);
		}
	};
	const watcher = watch(inbox, { persistent: false }, look);
	look();
	return { look, letters: () => letters(inbox, holder), stop: () => watcher.close() };
}

/** The letters that wait for the holder, oldest first. */
export function letters(inbox: string, { session, pid, began }: Pick<Holder, "session" | "pid" | "began">): Message[] {
	const mine = files(inbox).filter((file) => file.session === session || (file.pid === pid && file.started === began));
	return mine.flatMap(({ name }) => read(path.join(inbox, name)) ?? []).filter(({ wake }) => wake === false).sort(byAge);
}

const byAge = (a: { id: string }, b: { id: string }) => (a.id < b.id ? -1 : 1);

/** A message, undefined where another process has moved it. */
function read(file: string): Message | undefined {
	try {
		return JSON.parse(readFileSync(file, "utf8"));
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
	}
}

/** Where every message waits. */
export const directory = () => path.join(process.env.XDG_STATE_HOME || path.join(homedir(), ".local", "state"), "mx", "pi-inbox");
const thisProcess = () => ({ pid: String(process.pid), began: began(process.pid)! });

/** The messages in `inbox` that are the holder's to give, the letters left out, oldest first, each now its own; and whether one may be later. */
export function take(inbox: string, holder: Holder): { messages: Message[]; later: boolean } {
	const messages: Message[] = [];
	let later = false;
	for (const { name, session, pid, started, id } of files(inbox).sort(byAge)) {
		if (pid !== holder.pid || started !== holder.began) {
			if (session !== holder.session) continue;
			if (began(pid) === started) {
				later = true;
				continue;
			}
		}
		if (holder.held.has(id)) continue;
		const message = read(path.join(inbox, name));
		if (!message || message.wake === false) continue;
		// Until a session is durable, a message stays with the one before it, which can be resumed.
		const taken = path.join(inbox, `${[holder.durable ? holder.session : session, holder.pid, holder.began, id].join("@")}.json`);
		try {
			renameSync(path.join(inbox, name), taken);
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code === "ENOENT") continue; // another process took it
			throw error;
		}
		messages.push(message);
	}
	return { messages, later };
}

/** Removes the files of the messages the session holds, once a resume would find them there. */
export function clear(inbox: string, { durable, held }: Holder) {
	if (durable) for (const { name, id } of files(inbox)) if (held.has(id)) rmSync(path.join(inbox, name), { force: true });
}

function files(inbox: string) {
	return readdirSync(inbox).flatMap((name) => {
		const [, session, pid, started, id] = /^([^@]+)@([^@]+)@([^@]+)@([^@]+)\.json$/.exec(name) ?? [];
		return session && pid && started && id ? [{ name, session, pid, started, id }] : [];
	});
}

/** When a process started, as `base_harness.began` has it; undefined once it has ended. */
export function began(pid: number | string): string | undefined {
	try {
		return readFileSync(`/proc/${pid}/stat`, "utf8").split(")").at(-1)!.trim().split(" ")[19];
	} catch {
		return undefined;
	}
}
