// The extension pi's install links: every bash call of a pi session runs under `job call`, and says in its environment
// which pi it is of, for `pi_hook.py` to read. The commands beside the adapters come first on a call's PATH, since pi
// takes no plugin that would put them there.
//
// pi resolves its own package for an extension wherever the file lies
// (https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md).

import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { type BashOperations, createBashToolDefinition, type ExtensionAPI, SettingsManager } from "@earendil-works/pi-coding-agent";

const BIN = path.resolve(realpathSync(fileURLToPath(import.meta.url)), "../../../bin");

export default function (pi: ExtensionAPI) {
	const settings = SettingsManager.create(process.cwd());
	const [shell, prefix] = [settings.getShellPath() || "bash", settings.getShellCommandPrefix()];
	let mode = "";
	const exec: BashOperations["exec"] = (command, cwd, options) => ran(underJob(command, options.env ?? process.env, mode, shell, prefix), cwd, options);
	pi.registerTool(createBashToolDefinition(process.cwd(), { operations: { exec } }));
	pi.on("session_start", (_event, ctx) => {
		mode = ctx.mode;
		if (mode === "tui") register(ctx.sessionManager.getSessionId());
	});
}

/** Says that a call is of a Claude Code or an Antigravity session, which a pi started from one inherits. */
const OUTER = ["CLAUDE_CODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_SOURCE_METADATA"];

type Call = { args: string[]; env: NodeJS.ProcessEnv };

/** `job`'s arguments for a bash call of a pi in `mode`: for 30 s where a message can say later how it ended, else to its end. */
export function underJob(command: string, env: NodeJS.ProcessEnv, mode: string, shell = "bash", prefix = ""): Call {
	const window = mode === "tui" && !env.MX_SPAWNED ? ["--within", "30"] : ["--no-window"];
	const whole = prefix ? `${prefix}\n${command}` : command;
	const own = Object.fromEntries(Object.entries(env).filter(([name]) => !OUTER.includes(name)));
	const pane = `${env.TMUX ?? ""} ${env.TMUX_PANE ?? ""}`;
	return {
		args: ["call", jobName(command), ...window, "--as", command, "--", shell, "-c", whole],
		env: { ...own, PATH: `${BIN}:${env.PATH}`, MX_PI_PID: String(process.pid), MX_PI_MODE: mode, MX_PI_PANE: pane },
	};
}

/**
 * Runs the call. Escape and the call's timeout end it here at once, and end its job with SIGTERM: pi's own operations
 * send SIGKILL, which `job call` cannot pass on to the command. Both errors are worded as pi's bash tool reads them.
 */
function ran({ args, env }: Call, cwd: string, { onData, signal, timeout }: Parameters<BashOperations["exec"]>[2]): Promise<{ exitCode: number | null }> {
	return new Promise((resolve, reject) => {
		if (signal?.aborted) return reject(new Error("aborted"));
		if (!existsSync(cwd)) return reject(new Error(`Working directory does not exist: ${cwd}`));
		const call = spawn(path.join(BIN, "job"), args, { cwd, env, stdio: ["ignore", "pipe", "pipe"] });
		const stop = (why: string) => {
			call.kill("SIGTERM");
			reject(new Error(why));
		};
		const abort = () => stop("aborted");
		const timer = timeout && setTimeout(() => stop(`timeout:${timeout}`), Math.min(timeout * 1000, 2 ** 31 - 1));
		signal?.addEventListener("abort", abort, { once: true });
		call.stdout.on("data", onData);
		call.stderr.on("data", onData);
		call.on("error", reject);
		call.on("close", (exitCode) => {
			if (timer) clearTimeout(timer);
			signal?.removeEventListener("abort", abort);
			resolve({ exitCode });
		});
	});
}

/** The command's first word, past a `cd … &&` and the variables it sets, then six hex digits. */
function jobName(command: string): string {
	const words = command.replace(/^cd [^]*? && /, "").trim().split(/\s+/);
	const first = words.find((word) => !word.includes("=")) ?? "";
	return `${first.split("/").at(-1)!.toLowerCase().replace(/[^a-z0-9]/g, "") || "call"}-${randomBytes(3).toString("hex")}`;
}

/**
 * Says which session this process holds, for a message to one that was resumed in another process (`pi_send.py`). The
 * entries of processes that have ended go here, since a pi whose pane is closed gets to run nothing more.
 */
function register(session: string) {
	const entries = path.join(process.env.XDG_STATE_HOME || path.join(homedir(), ".local", "state"), "mx", "pi-running");
	mkdirSync(entries, { recursive: true });
	for (const entry of readdirSync(entries)) if (!existsSync(`/proc/${parseInt(entry)}`)) rmSync(path.join(entries, entry), { force: true });
	const own = path.join(entries, `${process.pid}.json`);
	const began = readFileSync("/proc/self/stat", "utf8").split(")").at(-1)!.trim().split(" ")[19];
	writeFileSync(`${own}.new`, JSON.stringify({ session, began }));
	renameSync(`${own}.new`, own);
}
