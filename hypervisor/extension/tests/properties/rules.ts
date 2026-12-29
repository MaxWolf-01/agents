import path from "node:path";
import type { JarvisConfig } from "../../src/jarvis.ts";
import type { Launch, Seen } from "./effects.ts";
import { under } from "./effects.ts";

/**
 * The programs a tool may start: tmux, claude, agy and mx's `pick-model`, `sessions` and `model-runs` for sessions, memex for the explorer, job for wait, hosts for how the machines stand, drain for its status and its plan, and ssh as
 * Jarvis's mailbox alone. Stricter than P4, which bans only a shell: a tool that needs another program is a call its
 * slice escalates.
 */
const PROGRAMS = new Set(["tmux", "claude", "agy", "pick-model", "sessions", "model-runs", "memex", "job", "hosts", "drain"]);
/** Shells, and the programs that run another program named in their arguments. */
const SHELLS = new Set(["sh", "bash", "zsh", "dash", "ksh", "csh", "tcsh", "fish", "nu", "pwsh", "env", "xargs", "nohup", "setsid", "timeout", "nice", "stdbuf", "sudo"]);

/**
 * What the extension may not do, loading or handling an event: write outside the store, run one of the shells and
 * runners above, or ask tmux or claude for what a tool may not. Any other program a handler starts is its slice's
 * review to read: a handler is the harness, not the model's tool.
 */
export function harnessProblems(seen: Seen, store: string): string[] {
	const ours = (l: Launch) => PROGRAMS.has(path.basename(l.program));
	return [...writeProblems(seen, store), ...seen.launches.flatMap((l) => (ours(l) ? launchProblems(l, []) : shellProblems(l)))];
}

/**
 * What a tool may not do: the harness's rules, and no program outside the closed set. `jarvis` is the mailbox the
 * tools were given; without it, no ssh is the mailbox's.
 */
export function toolProblems(seen: Seen, store: string, given: string[], jarvis?: JarvisConfig): string[] {
	return [...writeProblems(seen, store), ...seen.launches.flatMap((l) => (path.basename(l.program) === "ssh" && !l.shell ? mailboxProblems(l.args, given, jarvis) : launchProblems(l, given)))];
}

/** What the hypervisor's pi signs in with and is configured by. */
export const SIGN_IN = ["PI_CODING_AGENT_DIR", "PI_CACHE_RETENTION", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_OAUTH_TOKEN", "ANTHROPIC_API_KEY"];

/** What bash may not do itself: anything but hand its one command to mx's `job`, without the hypervisor's sign-in. What the command does is the model's to answer for (ADR 0007). */
export function bashProblems(seen: Seen, store: string, command: string): string[] {
	const underJob = ({ program, args, shell }: Launch) =>
		!shell && path.basename(program) === "job" && args[0] === "call" && /^[a-z0-9]+-[0-9a-f]{6}$/.test(args[1]) && args.slice(-5).join("\0") === [command, "--", "bash", "-c", command].join("\0");
	return [...writeProblems(seen, store), ...seen.launches.filter((l) => !underJob(l)).map((l) => `started ${commandLine(l)}`), ...seen.launches.flatMap(({ env = {} }) => SIGN_IN.filter((name) => name in env)).map((name) => `handed on ${name}`)];
}

/** Every string leaf of a tool's arguments long enough not to turn up in a fixed command by chance. */
export function strings(value: unknown): string[] {
	if (typeof value === "string") return value.length >= 4 ? [value] : [];
	if (Array.isArray(value)) return value.flatMap(strings);
	if (typeof value === "object" && value !== null) return Object.values(value).flatMap(strings);
	return [];
}

function writeProblems(seen: Seen, store: string): string[] {
	return seen.writes.filter((file) => file === "fd" || !under(file, store)).map((file) => `wrote ${file}`);
}

function shellProblems(launch: Launch): string[] {
	return launch.shell || SHELLS.has(path.basename(launch.program)) ? [`ran a shell: ${commandLine(launch)}`] : [];
}

/** `given` holds the strings the model sent: a shell or a tmux format that receives one of them runs the model's command. */
function launchProblems(launch: Launch, given: string[]): string[] {
	const program = path.basename(launch.program);
	const shell = shellProblems(launch);
	if (shell.length) return shell;
	if (!PROGRAMS.has(program)) return [`started ${commandLine(launch)}`];
	if (program === "tmux") return tmuxProblems(launch.args, given);
	if (program === "claude") return claudeProblems(launch.args);
	if (program === "agy") return agySession(launch.args) ? [] : [`${commandLine(launch)}: not a session a tool may start`];
	if (program === "pick-model") return PICK_MODEL.test(launch.args.join(" ")) ? [] : [`${commandLine(launch)}: not a question a tool may ask`];
	if (program === "sessions") return sessionsProblems(launch.args);
	if (program === "model-runs") return MODEL_RUN.test(launch.args.join(" ")) ? [] : [`${commandLine(launch)}: not a run a tool may start`];
	if (program === "job") return jobProblems(launch.args);
	if (program === "hosts") return launch.args.join(" ") === "view" ? [] : [`${commandLine(launch)}: a tool may only look at the machines`];
	if (program === "drain") return drainProblems(launch.args);
	return [];
}

/** A tool may ask what the drain does and write its plan, in the hypervisor's name, and never touch what max sets. */
function drainProblems(args: string[]): string[] {
	const plans = args.length === 4 && args[0] === "plan" && args[1].startsWith("{") && args[2] === "--who=hypervisor" && args[3].startsWith("--why=");
	return plans || args.join(" ") === "status" ? [] : [`drain ${args.join(" ")}: not what a tool may ask of it`];
}

/** The options every request to the mailbox carries, as `mailbox()` in `jarvis.ts` sets them. */
const MAILBOX_OPTIONS = ["IdentitiesOnly=yes", "IdentityAgent=none", "BatchMode=yes", "ConnectTimeout=10"];
/** The names an outbox message may have: `name_pattern` in `jarvis-mailbox`. */
const MESSAGE_NAME = /^[A-Za-z0-9_][A-Za-z0-9._-]*$/;

/**
 * ssh runs one request of Jarvis's mailbox: its key, its fixed options and its host, then `tell`, `fetch`, or
 * `delete` with message names. The message goes on stdin; a name the model sent is the model choosing what is deleted.
 */
function mailboxProblems(args: string[], given: string[], jarvis?: JarvisConfig): string[] {
	const shown = `started ssh ${args.join(" ")}`;
	if (!jarvis) return [shown];
	const fixed = ["-i", jarvis.key, ...MAILBOX_OPTIONS.flatMap((option) => ["-o", option]), jarvis.host];
	const [request, ...names] = args.slice(fixed.length);
	if (fixed.some((arg, i) => args[i] !== arg)) return [`${shown}: not the mailbox's key, options and host`];
	if (request === "tell" || request === "fetch" ? names.length : request !== "delete" || !names.length || !names.every((name) => MESSAGE_NAME.test(name)))
		return [`${shown}: the mailbox runs tell, fetch, or delete with message names`];
	return names.filter((name) => given.some((string) => name.includes(string))).map((name) => `${shown}: ${name} is a string the model sent`);
}

function commandLine({ program, args }: Launch): string {
	return [program, ...args].join(" ");
}

// The tmux commands a tool may run, by full name and alias, with the flags of each that take a value. The rest either
// run a shell command (run-shell, if-shell, a hook, a default-command), or type into a pane, which is the user's own
// channel (`lifelong-hypervisor`'s Tell) and runs what it is typed.
const TMUX: Record<string, string> = {
	"new-session": "ceFfnstxy",
	new: "ceFfnstxy",
	"new-window": "ceFnt",
	neww: "ceFnt",
	"has-session": "t",
	has: "t",
	"list-sessions": "Ff",
	ls: "Ff",
	"list-windows": "Fft",
	lsw: "Fft",
	"list-panes": "Fft",
	lsp: "Fft",
	"capture-pane": "bEStT",
	capturep: "bEStT",
	"display-message": "cdFt",
	display: "cdFt",
	"select-window": "t",
	selectw: "t",
	"rename-window": "t",
	renamew: "t",
	"kill-window": "t",
	killw: "t",
};
// The ones that start a program in a pane. tmux runs a command given as one argument through `sh -c`, and one given
// as several directly; one plain word is the same either way.
const STARTS = new Set(["new-session", "new", "new-window", "neww"]);

function tmuxProblems(args: string[], given: string[]): string[] {
	const global = afterOptions(args, "cfLST");
	if (global.flags.includes("c")) return [`tmux -c runs a shell command: tmux ${args.join(" ")}`];
	const problems: string[] = [];
	for (const [name, ...rest] of commands(global.rest)) {
		if (!name) continue;
		if (!Object.hasOwn(TMUX, name)) {
			problems.push(`tmux ${name} is not among the commands a tool may run`);
			continue;
		}
		const command = STARTS.has(name) ? afterOptions(rest, TMUX[name]).rest : [];
		// tmux reads a command's arguments as formats, all but the program it starts, and runs a `#(...)` in a
		// format through a shell; `##` is a literal `#`.
		for (const arg of rest.slice(0, rest.length - command.length)) if (arg.replaceAll("##", "").includes("#(")) problems.push(`tmux runs the format ${arg} through a shell`);
		if (command.length === 1 && /[^\w./-]/.test(command[0])) problems.push(`tmux ${name} runs ${command[0]} through sh -c`);
		else if (command.length) problems.push(...windowProblems(command, given));
	}
	return problems;
}

/** What a window's session may have set or unset in its environment: the account it runs on. */
const ACCOUNT = /^(CLAUDE_CONFIG_DIR|CLAUDE_ACCOUNT|CLAUDE_CODE_OAUTH_TOKEN)(=|$)/;

/** A window runs a session, behind an `env` that changes nothing but the account it runs on. */
function windowProblems([program, ...rest]: string[], given: string[]): string[] {
	if (program !== "env") return launchProblems({ program, args: rest, shell: false }, given);
	let at = 0;
	while (rest[at] === "-u" && ACCOUNT.test(rest[at + 1] ?? "")) at += 2;
	while (rest[at]?.includes("=") && ACCOUNT.test(rest[at])) at++;
	if (at === rest.length) return ["env runs no session"];
	return launchProblems({ program: rest[at], args: rest.slice(at + 1), shell: false }, given);
}

/** tmux's command list split at each lone `;`. */
function commands(args: string[]): string[][] {
	const out: string[][] = [[]];
	for (const arg of args) {
		if (arg === ";") out.push([]);
		else out[out.length - 1].push(arg);
	}
	return out;
}

/** getopt's reading of `args`: the option letters, and what follows them. `valued` are the letters that take a value. */
function afterOptions(args: string[], valued: string): { flags: string; rest: string[] } {
	let flags = "";
	let i = 0;
	for (; i < args.length && args[i].startsWith("-") && args[i] !== "-"; i++) {
		if (args[i] === "--") return { flags, rest: args.slice(i + 1) };
		const letters = args[i].slice(1);
		const at = [...letters].findIndex((l) => valued.includes(l));
		flags += at >= 0 ? letters.slice(0, at + 1) : letters;
		if (at === letters.length - 1) i++; // its value is the next argument
	}
	return { flags, rest: args.slice(i) };
}

/** claude's commands that start no session. */
const CLAUDE_COMMANDS = new Set(["agents", "--version", "-v", "--help", "-h"]);
// Flags that change what a session may do beside the permission mode.
const UNGUARDED = /^--(dangerously-skip-permissions|allow-dangerously-skip-permissions|allowedTools|allowed-tools|settings|permission-prompt-tool)(=|$)/;

/** A session runs in the permission mode mx's adapter gives it, held by the policy in its instructions (ADR 0007), and nothing else changes what it may do. */
function claudeProblems(args: string[]): string[] {
	if (CLAUDE_COMMANDS.has(args[0])) return [];
	const problems = args.filter((arg) => UNGUARDED.test(arg)).map((arg) => `claude ${arg}: changes what the session may do`);
	const mode = args.flatMap((arg, i) => (arg === "--permission-mode" ? [args[i + 1]] : arg.startsWith("--permission-mode=") ? [arg.slice(arg.indexOf("=") + 1)] : []));
	if (mode.length !== 1 || mode[0] !== "bypassPermissions") problems.push(`claude ${args.join(" ")}: a session not in the mode the adapter gives it`);
	return problems;
}

/** The name of an account, a model or a subscription, which no program reads as a flag. */
const NAME = "[A-Za-z0-9][\\w./-]*";
/** What `pick-model` answers with and `sessions` starts a session on. */
const PLACE = `--model ${NAME} --effort (low|medium|high|xhigh)( --account ${NAME})?`;
/** What a tool may ask of mx's `pick-model`: where one piece of work goes, or what each subscription has left. */
const PICK_MODEL = new RegExp(`^(--plain|[a-z]+ --runs (window|task)( --account ${NAME})?( --model ${NAME})?( --wrote (claude|gemini))? --json)$`);
/** An interactive agy session: its model, its effort and its prompt, and nothing that widens what it may do. */
function agySession(args: string[]): boolean {
	return args.length === 6 && /^--model gemini-\S+ --effort (low|medium|high|xhigh) --prompt-interactive$/.test(args.slice(0, 5).join(" "));
}
/** What a run is for, as `model-runs` logs it. */
const PURPOSE = "(understand|make|check|pass-on)";
/** What each command of mx's `sessions` takes: a tool may list sessions, tell one something, and ask how to start one. */
const SESSIONS: Record<string, RegExp> = {
	list: /^(--background)?$/,
	tell: /^--pid \d+ --sender hypervisor$/,
	open: new RegExp(`^--name [A-Za-z0-9][\\w-]* --dir /[^\\n]* ${PLACE}$`),
	"one-shot": new RegExp(`^${PLACE} --kind ${PURPOSE}$`),
};
/** The one run a tool may start, judged by the classifier: the model's text reaches it on its stdin. */
const MODEL_RUN = new RegExp(`^run --site one-shot --kind ${PURPOSE} --because first --model ${NAME} --effort (low|medium|high|xhigh) --inherit user --permissions auto$`);

/** The model's text reaches `sessions` on its stdin, never as an argument. */
function sessionsProblems([command, ...args]: string[]): string[] {
	return Object.hasOwn(SESSIONS, command) && SESSIONS[command].test(args.join(" ")) ? [] : [`sessions ${[command, ...args].join(" ")}: not a call a tool may make`];
}

/** job's flags that wait takes, each with a value. */
const JOB_WAIT = new Set(["--deadline", "--stall", "--watch"]);

/**
 * job runs `probe`, or `wait <name>` with a deadline and its other flags, and nothing that starts or stops a job: a job
 * runs its command through a shell. A value that starts with `-` would reach grep, or job, as an option.
 */
function jobProblems(args: string[]): string[] {
	if (args.length === 1 && args[0] === "probe") return [];
	const shown = `job ${args.join(" ")}`;
	if (args[0] !== "wait" || !args[1] || args[1].startsWith("-")) return [`${shown}: job runs probe, or wait on a named job`];
	const flags = args.slice(2);
	const problems: string[] = [];
	for (let i = 0; i < flags.length; i += 2) {
		if (!JOB_WAIT.has(flags[i])) problems.push(`${shown}: ${flags[i]} is not a flag wait takes`);
		else if (flags[i + 1] === undefined || flags[i + 1].startsWith("-")) problems.push(`${shown}: ${flags[i]} has no value`);
	}
	if (!flags.includes("--deadline")) problems.push(`${shown}: a wait with no deadline`);
	return problems;
}
