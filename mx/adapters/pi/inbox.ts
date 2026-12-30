// The messages that wait for a pi session, in `~/.local/state/mx/mail/<session id>/`, given to the session from inside.
//
// A message is stored under mx's lasting session id (or the context id where unrecorded), and stays on disk until its
// id stands in the session's own durable transcript file. A `/new` inherits the previous context's lasting session id
// until the first prompt records it; a fork does not. Legacy files left in `pi-inbox/` by an earlier release are still
// drained so no in-flight job's end is lost across an upgrade.
//
// While pi works, the message goes in at the end of a turn, as an entry pi writes at once: Escape empties the queue that
// `pi.sendMessage` puts it in.

import { closeSync, existsSync, type FSWatcher, fsyncSync, linkSync, mkdirSync, openSync, readdirSync, readFileSync, renameSync, rmdirSync, rmSync, statSync, watch } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const TYPE = "mx-message";
const ID_RE = /^[a-z0-9]{16}$/;
const MAIL_MARK_RE = /\[mx-mail:([^\]\s]+)\]/g;
const MAIL_TTL_SECS = 30 * 86400;
/**
 * Milliseconds a session's first message leaves the prompt of pi's command line to go first, so that one turn answers
 * both: pi says nowhere that it has none, or has sent it.
 */
const STARTING = 1000;
/**
 * Milliseconds between looks while a message waits for what no event tells of: another process to end, or pi to finish
 * compacting.
 */
const AGAIN = 1000;

/** What a session is given of a message in its mailbox (or legacy `pi-inbox/`). */
export type Message = { id: string; body: string; about?: string; from?: string; subject?: string; at?: number; wake?: boolean };
/** A session in the process that holds it: whether a resume would find what it holds, and which messages those are. */
export type Holder = { session: string; context?: string; pid: string; began: string; durable: boolean; file?: string | undefined; held: Set<string> };

export function readsInbox(pi: ExtensionAPI) {
	const { stateDir, mailRoot, legacyInbox } = places();
	const recordsDir = path.join(stateDir, "mx", "sessions");
	const own = thisProcess();
	let openedAt = Date.now() / 1000;
	const given = new Set<string>();
	const watchers = new Map<string, FSWatcher>();
	let ctx: ExtensionContext | undefined;
	let inheritedSession: string | undefined;
	let resting = true;
	let timer: NodeJS.Timeout | undefined;

	const holder = ({ sessionManager }: ExtensionContext): Holder => {
		const contextId = sessionManager.getSessionId();
		const resolved = resolveSession(recordsDir, contextId);
		const session = resolved !== contextId ? resolved : (inheritedSession ?? contextId);
		const file = sessionManager.getSessionFile();
		const held = new Set<string>();
		for (const entry of sessionManager.getEntries()) {
			if (entry.type === "custom_message" && entry.customType === TYPE) {
				const ids = (entry.details as { ids?: string[] } | undefined)?.ids ?? [];
				for (const id of ids) held.add(id);
			}
			if (entry.type === "custom_message" && typeof entry.content === "string") {
				for (const match of entry.content.matchAll(MAIL_MARK_RE)) if (match[1]) held.add(match[1]);
			}
		}
		return { ...own, session, context: contextId, durable: !file || existsSync(file), file, held };
	};

	const closeWatchers = () => {
		for (const w of watchers.values()) w.close();
		watchers.clear();
	};

	const watchDir = (dir: string) => {
		if (watchers.has(dir) || !existsSync(dir)) return;
		try {
			const w = watch(dir, () => look());
			w.on("error", () => {
				w.close();
				watchers.delete(dir);
			});
			watchers.set(dir, w);
		} catch {}
	};

	const ensureWatches = (current?: ExtensionContext) => {
		mkdirSync(mailRoot, { recursive: true });
		const wanted = new Set<string>([mailRoot]);
		if (current) {
			const h = holder(current);
			for (const folder of mailboxesFor(stateDir, h.session, h.context)) wanted.add(folder);
		}
		if (existsSync(legacyInbox)) wanted.add(legacyInbox);
		for (const [dir, w] of watchers) {
			if (!wanted.has(dir) || !existsSync(dir)) {
				w.close();
				watchers.delete(dir);
			}
		}
		for (const dir of wanted) watchDir(dir);
	};

	const clearAll = (current: ExtensionContext) => {
		const h = holder(current);
		clearMail(mailboxesFor(stateDir, h.session, h.context), h.durable, h.held, h.file);
		if (existsSync(legacyInbox)) clearLegacy(legacyInbox, { ...h, session: h.context ?? h.session });
	};

	/**
	 * The messages that wait for the session, as the one it is given. A message is given once in the life of this
	 * extension, whatever becomes of it, so that none is given in a loop.
	 */
	const unread = (current: ExtensionContext) => {
		const h = holder(current);
		const folders = mailboxesFor(stateDir, h.session, h.context);
		clearMail(folders, h.durable, h.held, h.file);
		if (existsSync(legacyInbox)) clearLegacy(legacyInbox, { ...h, session: h.context ?? h.session });
		if (isStopped(mailRoot)) return { message: undefined, triggerTurn: false, later: false };
		const messages = readMail(folders, h.held);
		let later = false;
		if (existsSync(legacyInbox)) {
			const legacy = takeLegacy(legacyInbox, { ...h, session: h.context ?? h.session });
			messages.push(...legacy.messages);
			later = legacy.later;
		}
		const fresh = messages.filter(({ id }) => !given.has(id));
		for (const { id } of fresh) given.add(id);
		const triggerTurn = fresh.some((m) => m.wake !== false && (typeof m.at !== "number" || m.at >= openedAt));
		const message = fresh.length
			? { customType: TYPE, content: fresh.map(({ body }) => body).join("\n\n"), display: true, details: { ids: fresh.map(({ id }) => id) } }
			: undefined;
		return { message, triggerTurn, later };
	};

	const look = () => {
		clearTimeout(timer);
		if (!ctx) return;
		try {
			ensureWatches(ctx);
			if (!resting) return;
			const { message, triggerTurn, later } = ctx.isIdle() ? unread(ctx) : { message: undefined, triggerTurn: false, later: true };
			if (message) pi.sendMessage(message, { triggerTurn });
			if (later) timer = setTimeout(look, AGAIN);
		} catch (error) {
			ctx.ui.notify(`${mailRoot}: ${error}`, "error"); // thrown from a timer, it would end pi
		}
	};

	pi.on("session_start", (event, started) => {
		if (started.mode !== "tui") return;
		clearTimeout(timer);
		closeWatchers();
		ctx = started;
		resting = true;
		const parent = event.reason === "startup" ? started.sessionManager.getHeader()?.parentSession : undefined;
		if (event.reason === "new" && event.previousSessionFile) {
			inheritedSession = resolveSession(recordsDir, idOf(event.previousSessionFile));
		} else if (parent || event.reason === "fork" || event.reason === "resume" || event.reason === "startup") {
			inheritedSession = undefined;
		}
		if (event.reason === "startup" || event.reason === "resume" || event.reason === "fork") {
			openedAt = Date.now() / 1000;
		}
		mkdirSync(mailRoot, { recursive: true });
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
			}, STARTING);
			return;
		}
		pi.sendUserMessage([{ type: "text", text }, ...images], { deliverAs: "followUp", expandPromptTemplates: true });
		return { action: "handled" };
	});
	pi.on("agent_start", () => {
		clearTimeout(timer);
		resting = false;
		if (ctx) ensureWatches(ctx);
	});
	// A new session's file is there from its first answer on, whose commands may run for long: a message it holds is no
	// longer to wait for the session before.
	pi.on("tool_execution_start", () => {
		if (ctx) clearAll(ctx);
	});
	pi.on("turn_end", (event) => {
		if (ctx) ensureWatches(ctx);
		const { message } = ctx && event.outcome === "completed" ? unread(ctx) : { message: undefined };
		if (message) return { entries: [...event.entries, { type: "custom_message", ...message }], continue: true };
	});
	pi.on("agent_settled", ({ aborted }) => {
		resting = true;
		if (ctx) ensureWatches(ctx);
		const { message } = ctx && aborted ? unread(ctx) : { message: undefined };
		if (message) pi.sendMessage(message, { triggerTurn: false }); // whoever pressed Escape wants no turn
		look();
	});
	pi.on("session_shutdown", () => {
		clearTimeout(timer);
		closeWatchers();
		if (ctx) clearAll(ctx);
		ctx = undefined;
	});
}

/**
 * For a pi whose extension keeps its messages itself, under a session id of its own that mx has no record of: each call
 * hands `keep` what waits for `session`, oldest first, with when it was sent, and removes a message once `keep` has it.
 * A call during another hands over nothing.
 */
export function handsOver(session: string, keep: (message: Omit<Message, "at"> & { at: Date }) => Promise<void>): () => Promise<void> {
	let handing = false;
	return async () => {
		const { mailRoot, legacyInbox } = places();
		if (handing || isStopped(mailRoot)) return;
		handing = true;
		try {
			const [folder, holder] = [path.join(mailRoot, session), { ...thisProcess(), session, durable: true, held: new Set<string>() }];
			for (const message of [...takeLegacy(legacyInbox, holder).messages, ...readMail([folder], holder.held)]) {
				await keep({ ...message, at: new Date((message.at ?? Date.now() / 1000) * 1000) });
				holder.held.add(message.id);
				clearMail([folder], true, holder.held);
				clearLegacy(legacyInbox, holder);
			}
		} finally {
			handing = false;
		}
	};
}

function places() {
	const stateDir = process.env.XDG_STATE_HOME || path.join(homedir(), ".local", "state");
	return { stateDir, mailRoot: path.join(stateDir, "mx", "mail"), legacyInbox: path.join(stateDir, "mx", "pi-inbox") };
}

const thisProcess = () => ({ pid: String(process.pid), began: began(process.pid)! });

/** Follows `sessions/ids/<id>` links to the canonical lasting session id, or returns `id` unchanged. */
export function resolveSession(recordsDir: string, id: string): string {
	let cur = id;
	const seen = new Set<string>();
	while (cur && !seen.has(cur)) {
		seen.add(cur);
		try {
			const next = readFileSync(path.join(recordsDir, "ids", cur), "utf8").trim();
			if (ID_RE.test(next)) {
				cur = next;
				continue;
			}
		} catch {}
		break;
	}
	return cur;
}

/** Every existing mailbox directory belonging to this session (canonical, context, or given-up session ids). */
export function mailboxesFor(stateDir: string, session: string, contextId = ""): string[] {
	const recordsDir = path.join(stateDir, "mx", "sessions");
	const mailRoot = path.join(stateDir, "mx", "mail");
	const canonical = resolveSession(recordsDir, session || contextId);
	if (!canonical) return [];
	const candidates = new Set<string>([canonical]);
	if (contextId) candidates.add(contextId);
	if (session) candidates.add(session);
	const idsDir = path.join(recordsDir, "ids");
	try {
		for (const name of readdirSync(idsDir)) {
			if (ID_RE.test(name) && resolveSession(recordsDir, name) === canonical) candidates.add(name);
		}
	} catch {}
	const existing: string[] = [];
	for (const id of candidates) {
		const folder = path.join(mailRoot, id);
		if (existsSync(folder)) existing.push(folder);
	}
	return existing;
}

/** Whether deliveries are stopped on this machine (`job mail stop`). */
export function isStopped(mailRoot: string): boolean {
	return existsSync(path.join(mailRoot, "stopped"));
}

/** Unread, unexpired messages across `folders`, oldest first, excluding ids in `held`. */
export function readMail(folders: string[], held: Set<string>, nowSecs = Date.now() / 1000, ttlSecs = MAIL_TTL_SECS): Message[] {
	const found: Message[] = [];
	const seen = new Set<string>();
	for (const folder of folders) {
		let names: string[];
		try {
			names = readdirSync(folder).sort();
		} catch {
			continue;
		}
		for (const name of names) {
			if (!name.endsWith(".json") || name.startsWith(".")) continue;
			const msg = loadMessage(path.join(folder, name));
			if (!msg || held.has(msg.id) || seen.has(msg.id)) continue;
			if (typeof msg.at === "number" && nowSecs - msg.at > ttlSecs) continue;
			seen.add(msg.id);
			found.push(msg);
		}
	}
	found.sort((a, b) => (a.at ?? 0) - (b.at ?? 0) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
	return found;
}

/** Removes mailbox files whose message id stands in `held`, once the session transcript is durable, and `file`, which is that transcript, on the disk. */
export function clearMail(folders: string[], durable: boolean, held: Set<string>, file?: string | undefined): void {
	if (!durable || !held.size) return;
	let safe = !file;
	for (const folder of folders) {
		let names: string[];
		try {
			names = readdirSync(folder);
		} catch {
			continue;
		}
		let changed = false;
		for (const name of names) {
			if (!name.endsWith(".json") || name.startsWith(".")) continue;
			const full = path.join(folder, name);
			const msg = loadMessage(full);
			if (msg && held.has(msg.id)) {
				if (!safe && !(safe = synced(file!))) return;
				removeHeld(full, held);
				changed = true;
			}
		}
		if (changed) {
			try {
				rmdirSync(folder);
			} catch {}
		}
	}
}

/** Removes the message at a path, but not one that has just taken its place, as a job's end does its reminder's. */
function removeHeld(full: string, held: Set<string>): void {
	const aside = path.join(path.dirname(full), `aside-${path.basename(full)}`); // read as mail too, should pi die here
	try {
		renameSync(full, aside);
	} catch {
		return;
	}
	if (!held.has(loadMessage(aside)?.id ?? "")) {
		try {
			linkSync(aside, full);
		} catch (why) {
			if ((why as NodeJS.ErrnoException).code !== "EEXIST") return; // else a newer one has come
		}
	}
	rmSync(aside, { force: true });
}

/** Whether what the file holds is on the disk now, which pi leaves to the kernel. */
function synced(file: string): boolean {
	try {
		const fd = openSync(file, "r");
		try {
			fsyncSync(fd);
		} finally {
			closeSync(fd);
		}
		return true;
	} catch {
		return false;
	}
}

function loadMessage(file: string): Message | undefined {
	try {
		const data = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>;
		if (!data || typeof data !== "object" || typeof data.id !== "string" || typeof data.body !== "string") return undefined;
		return data as Message;
	} catch {
		return undefined;
	}
}

/** Legacy `pi-inbox/` drain for jobs started by the previous release (backward compatibility). */
export function takeLegacy(inbox: string, holder: Holder): { messages: Message[]; later: boolean } {
	const messages: Message[] = [];
	let later = false;
	for (const { name, session, pid, started, id } of legacyFiles(inbox).sort((a, b) => (a.id < b.id ? -1 : 1))) {
		if (pid !== holder.pid || started !== holder.began) {
			if (session !== holder.session) continue;
			if (began(pid) === started) {
				later = true;
				continue;
			}
		}
		if (holder.held.has(id)) continue;
		const taken = path.join(inbox, `${[holder.durable ? holder.session : session, holder.pid, holder.began, id].join("@")}.json`);
		try {
			renameSync(path.join(inbox, name), taken);
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code === "ENOENT") continue;
			throw error;
		}
		const loaded = loadMessage(taken);
		if (loaded) {
			if (loaded.at === undefined) {
				try {
					loaded.at = statSync(taken).mtimeMs / 1000;
				} catch {}
			}
			messages.push(loaded);
		}
	}
	return { messages, later };
}

/** Removes legacy `pi-inbox/` files once durable and present in `held`. */
export function clearLegacy(inbox: string, { durable, held }: Holder) {
	if (durable) for (const { name, id } of legacyFiles(inbox)) if (held.has(id)) rmSync(path.join(inbox, name), { force: true });
}

function legacyFiles(inbox: string) {
	try {
		return readdirSync(inbox).flatMap((name) => {
			const [, session, pid, started, id] = /^([^@]+)@([^@]+)@([^@]+)@([^@]+)\.json$/.exec(name) ?? [];
			return session && pid && started && id ? [{ name, session, pid, started, id }] : [];
		});
	} catch {
		return [];
	}
}

/** When a process started, as `base_harness.began` has it; undefined once it has ended. */
export function began(pid: number | string): string | undefined {
	try {
		return readFileSync(`/proc/${pid}/stat`, "utf8").split(")").at(-1)!.trim().split(" ")[19];
	} catch {
		return undefined;
	}
}

/** The session id of a file named `<when it began>_<session>.jsonl`. */
const idOf = (file: string) => path.basename(file, ".jsonl").split("_").slice(1).join("_");
