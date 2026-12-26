import { readFile, realpath, stat } from "node:fs/promises";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { append, lines } from "./journal.ts";
import { absolute, shown } from "./paths.ts";
import { left, place, type Work } from "./place.ts";
import { run } from "./run.ts";

/** Where the session tools find things: max's home, under which the base harnesses list the live sessions, and the store. */
export interface SessionConfig {
	home: string;
	store: string;
}

/** The configuration from the environment: the store `$HV_STORE`, or `~/.local/share/hypervisor`; the home `$HV_HOME`, or home. */
export function fromEnvironment(): SessionConfig {
	return { store: process.env.HV_STORE ?? path.join(homedir(), ".local/share/hypervisor"), home: process.env.HV_HOME ?? homedir() };
}

/** A session as mx's adapters list it, and the tmux window its pane is in. */
export interface Session {
	/** The id mx gave it, which outlives its contexts, and the code, the start of it, that it is called by; null where mx keeps no record of it. */
	session: string | null;
	code: string | null;
	/** What its work has been called, the newest first. */
	names: string[];
	/** Its code and every id that names it: its own, those it was given up from and its contexts'. */
	ids: string[];
	/** The base harness that runs it, by its adapter's name. */
	harness: string;
	/** Its context's id, by its base harness. */
	id: string;
	/** Empty where it has none. */
	name: string;
	state: string;
	cwd: string | null;
	/** None for a session its base harness runs in the background. */
	pid: number | null;
	/** The tmux pane, as `%N`. */
	pane: string | null;
	/** Whether its base harness runs it in the background, with no terminal. */
	background: boolean;
	/** The tmux window, as `session:window`; unknown when tmux does not list the pane. */
	window?: string;
}

/** A window spawn opened, as `spawned.jsonl` in the store keeps it, with the pid of the session it runs. */
export interface Spawned {
	at: string;
	pane: string;
	pid: number;
	window: string;
	dir: string;
}

/** The `hv` script, which an orchestrator runs to report back. */
const HV = fileURLToPath(new URL("../../hv", import.meta.url));
/** mx's own command for the sessions of every base harness. */
const SESSIONS = fileURLToPath(new URL("../../../mx/adapters/sessions", import.meta.url));
const SPAWNED = "spawned.jsonl";
/** How long a delegated task runs before it is stopped. */
export const DELEGATE_MINUTES = 45;
/** How many lines of a pane `look` shows. */
const PANE_LINES = 50;
const BRIEFLY = "Your answer goes back to the hypervisor, an agent that coordinates max's sessions and pays for every word it reads: answer with what it asked for and nothing else, as briefly as the answer allows.";

/** How to start a session, as mx's `sessions` answers it. */
interface Opening {
	argv: string[];
	/** What differs from the environment it is started in; null for a variable to unset. */
	env: Record<string, string | null>;
	warning: string;
}

/**
 * Opens a tmux window named `name` in the tmux session of the repo `dir` lies in, running an interactive session
 * in `dir` with `prompt` as its first message, on the model `pick-model` gives `work`. The repo's tmux session is
 * started if it does not run yet.
 */
export async function spawn(config: SessionConfig, { dir, name, prompt, ...work }: { dir: string; name: string; prompt: string } & Work, signal?: AbortSignal): Promise<string> {
	const where = await directory(config.home, dir);
	const window = slug(name);
	const group = slug(path.basename(await repo(where)));
	if (!window) throw new Error(`"${name}" leaves no window name; use letters, digits, - or _`);
	if (!prompt.trim()) throw new Error("the prompt is empty");
	const running = await run("tmux", ["has-session", "-t", `=${group}`]).then(
		() => true,
		() => false,
	);
	if (running && (await run("tmux", ["list-windows", "-t", `=${group}`, "-F", "#{window_name}"])).split("\n").includes(window))
		throw new Error(`${group}:${window} exists already; look at it, or give the new one another name`);
	const { args, says } = await place(config.home, work, "window", signal);
	const { argv, env, warning } = JSON.parse(await adapters(config.home, ["open", "--name", window, "--dir", where, ...args], `${prompt.trim()}\n\n${reportBack(config.store)}`)) as Opening;
	// tmux starts a window in an environment of its own, and its -e cannot unset a variable of that one.
	const unset = Object.keys(env).filter((name) => env[name] === null);
	const set = Object.entries(env).filter(([, value]) => value !== null);
	const command = ["env", ...unset.flatMap((name) => ["-u", name]), ...set.map(([name, value]) => `${name}=${value}`), ...argv];
	// The window runs the session itself, not a shell that starts it, so the pane's process is the session's: env execs it.
	const at = ["-n", window, "-c", where, "-P", "-F", "#{pane_id} #{pane_pid}"];
	const opened = running ? ["new-window", "-d", "-t", `=${group}:`, ...at] : ["new-session", "-d", "-s", group, ...at];
	const [pane, pid] = (await run("tmux", [...opened, ...command])).trim().split(" ");
	const spawned: Spawned = { at: new Date().toISOString(), pane, pid: Number(pid), window: `${group}:${window}`, dir: where };
	await append(config.store, SPAWNED, spawned);
	return [`Started ${spawned.window} in ${where}. max steps in with: tmux switch-client -t ${pane || `=${group}:${window}`}`, says, ...(warning ? [warning] : [])].join("\n");
}

/** Sends `message` to a session, as a message from the hypervisor. */
export async function tell(config: SessionConfig, { session, message }: { session: string; message: string }): Promise<string> {
	if (!message.trim()) throw new Error("the message is empty");
	const target = find(await sessions(config.home), session);
	await adapters(config.home, ["tell", "--pid", String(target.pid), "--sender", "hypervisor"], `${message.trim()}\n\n${reportBack(config.store)}`);
	return `Sent to ${label(target)}.`;
}

/**
 * Without a session, a line for each session of every base harness, those in the background last, then what each
 * subscription has left. With one, its state and the tail of its pane.
 */
export async function look(config: SessionConfig, { session }: { session?: string }): Promise<string> {
	if (session === undefined) {
		const [live, subscriptions] = await Promise.all([sessions(config.home, { background: true }), left(config.home)]);
		const spawned = new Set((await spawnedWindows(config.store)).map((s) => s.pid));
		const listed = live.map((s) => `${called(s)} · ${standing(config.home, s)} · ${s.window ?? (s.background ? "background" : "no tmux")}${s.pid !== null && spawned.has(s.pid) ? " · spawned by you" : ""}`);
		return [...listed, "", "Left on each subscription:", subscriptions].join("\n");
	}
	const target = find(await sessions(config.home), session);
	const head = `${label(target)} · ${standing(config.home, target)}`;
	if (!target.pane) return `${head}\n(no tmux pane)`;
	const pane = await run("tmux", ["capture-pane", "-p", "-J", "-t", target.pane, "-S", `-${PANE_LINES}`]);
	return `${head}\n${pane.replace(/\n{3,}/g, "\n\n").trimEnd()}`;
}

/**
 * `task` checked, and where it runs resolved: refused now, not once it runs. `says` is where it goes and why, and `run`
 * runs it in a one-shot session, in `dir` or max's home, and answers with what the session answered.
 */
export async function delegation(config: SessionConfig, { task, dir, purpose, ...work }: { task: string; dir?: string; purpose: string } & Work, signal?: AbortSignal): Promise<{ says: string; run: (signal?: AbortSignal) => Promise<string> }> {
	if (!task.trim()) throw new Error("the task is empty");
	const cwd = dir === undefined ? config.home : await directory(config.home, dir);
	const { args, says } = await place(config.home, work, "task", signal);
	const { argv, env: differs } = JSON.parse(await adapters(config.home, ["one-shot", ...args, "--kind", purpose])) as Opening;
	// Marked as spawned, so its long shell calls block: its run ends with its turn.
	const env: NodeJS.ProcessEnv = { ...process.env, MX_SPAWNED: "1" };
	for (const [name, value] of Object.entries(differs)) {
		if (value === null) delete env[name];
		else env[name] = value;
	}
	return {
		says,
		run: (stopped) => {
			const stop = AbortSignal.any([AbortSignal.timeout(DELEGATE_MINUTES * 60_000), ...(stopped ? [stopped] : [])]);
			return run(argv[0], argv.slice(1), { cwd, env, signal: stop, input: `${task.trim()}\n\n${BRIEFLY}` });
		},
	};
}

/**
 * The line every orchestrator's prompt and every message the hypervisor tells ends with: how to report back, to the
 * inbox of the store this hypervisor watches.
 */
export function reportBack(store: string): string {
	const tell = `HV_STORE=${quoted(store)} ${quoted(HV)} tell`;
	return `To report back to the hypervisor, the agent that keeps track of max's sessions, run \`${tell} "<what happened, and where max should look>"\` when you finish; it waits in the hypervisor's inbox. When you need max, run \`${tell} --ping "<what you need from him>"\`, which reaches it at once.`;
}

/** The live sessions, each with its tmux window where tmux lists its pane; with `background`, those without a terminal too. */
export async function sessions(home: string, { background = false } = {}): Promise<Session[]> {
	const [listed, windows] = await Promise.all([adapters(home, background ? ["list", "--background"] : ["list"]), panes()]);
	return (JSON.parse(listed) as Session[]).map((s) => ({ ...s, ...(s.pane && windows.has(s.pane) ? { window: windows.get(s.pane) } : {}) }));
}

/** The windows spawn opened, from the store, oldest first. A line that does not parse names no window. */
export function spawnedWindows(store: string): Promise<Spawned[]> {
	return lines<Spawned>(store, SPAWNED);
}

/**
 * The one session `wanted` names: its tmux window as `session:window`, the window alone, its name, its code, an id or its
 * pid; else a name its work has now, one it had, or the start of an id. Upper and lower case are one. What fits none, or
 * several, is refused with the candidates.
 */
export function find(live: Session[], wanted: string): Session {
	const folded = wanted.toLowerCase();
	const is = (names: (string | undefined)[]) => names.some((name) => name?.toLowerCase() === folded);
	const ways: ((s: Session) => boolean)[] = [
		(s) => is([s.window, s.window?.slice(s.window.indexOf(":") + 1), s.name, s.id, String(s.pid), ...s.ids]),
		(s) => is(s.names.slice(0, 1)),
		(s) => is(s.names),
		(s) => s.ids.some((id) => id.toLowerCase().startsWith(folded)),
	];
	const matches = (wanted ? ways.map((fits) => live.filter(fits)) : []).find((found) => found.length) ?? [];
	if (matches.length === 1) return matches[0];
	const listed = (matches.length ? matches : live).map(label).join(", ") || "none";
	throw new Error(matches.length ? `"${wanted}" names several sessions: ${listed}` : `no live session is called "${wanted}"; live: ${listed}`);
}

/** A session as the tools name it: its window and what it is `called`. */
export function label(s: Session): string {
	return s.window ? `${s.window} (${called(s)})` : called(s);
}

/** Its code, where it has one, and its name; the id of its context where it has neither. */
function called(s: Session): string {
	return [s.code, s.name].filter(Boolean).join(" ") || s.id;
}

/** `text` as a tmux name: runs of anything but letters, digits, `_` and `-` become one `-`, with none at its ends. */
export function slug(text: string): string {
	return text.replace(/[^A-Za-z0-9_-]+/g, "-").replace(/^[-_]+|-+$/g, "");
}

/** What a session is doing, and where: its base harness, its state and its directory. */
function standing(home: string, s: Session): string {
	return [s.harness, s.state, s.cwd ? shown(home, s.cwd) : "?"].join(" · ");
}

/** What `sessions`, mx's command for the sessions of every base harness, answers for those of `home`. */
function adapters(home: string, args: string[], input?: string): Promise<string> {
	return run(SESSIONS, args, { env: { ...process.env, HOME: home }, input });
}

/** Every tmux pane's window, as `session:window`; none when no tmux server runs. */
async function panes(): Promise<Map<string, string>> {
	const out = await run("tmux", ["list-panes", "-a", "-F", "#{pane_id}\t#{session_name}:#{window_name}"]).catch(() => "");
	return new Map(out.split("\n").flatMap((line) => (line.includes("\t") ? [line.split("\t", 2) as [string, string]] : [])));
}

/** A directory the model named, resolved. One with a `#` in its path is refused, since tmux reads its start directory as a format. */
async function directory(home: string, dir: string): Promise<string> {
	const where = await realpath(absolute(home, dir)).catch(() => undefined);
	if (!where || !(await stat(where)).isDirectory()) throw new Error(`${dir} is not a directory`);
	if (where.includes("#")) throw new Error(`${where}: a directory with # in its path cannot start a tmux window`);
	return where;
}

/**
 * The repo `dir` lies in: the nearest directory at or above it holding `.git`, and for a linked worktree, whose `.git`
 * is a file naming a directory under the main one's `.git/worktrees/`, that main worktree. `dir` itself when no
 * directory above it holds `.git`.
 */
export async function repo(dir: string): Promise<string> {
	for (let at = dir; ; at = path.dirname(at)) {
		const git = path.join(at, ".git");
		const info = await stat(git).catch(() => undefined);
		if (info?.isDirectory()) return at;
		if (info?.isFile()) {
			const linked = /^gitdir: (.*)\/\.git\/worktrees\/[^/]+\/?$/m.exec(await readFile(git, "utf8").catch(() => ""));
			return linked ? path.resolve(at, linked[1]) : at;
		}
		if (at === path.dirname(at)) return dir;
	}
}

/** `text` as one word of a POSIX shell command. */
function quoted(text: string): string {
	return /^[\w./-]+$/.test(text) ? text : `'${text.replaceAll("'", `'\\''`)}'`;
}
