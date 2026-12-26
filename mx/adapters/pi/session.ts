// The extension pi's install links, by which mx keeps its record of pi's sessions (`operation_record.py`): it hands a
// prompt, a turn's end, a compaction and a `/resume` to mx's hook, which may refuse the prompt, and lists the running pi
// for `pi_sessions.py`. It says in pi's environment which pi a call is of, for `pi_hook.py` to read, and puts mx's
// commands on a call's PATH, since pi takes no plugin that would.

import { execFile } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const MX = path.resolve(realpathSync(fileURLToPath(import.meta.url)), "../../..");
const RUNNING = path.join(process.env.XDG_STATE_HOME || path.join(homedir(), ".local", "state"), "mx", "pi", "running");
/** Milliseconds a prompt waits for the hook, which gives up sooner by itself. */
const DEADLINE = 10_000;

type Answer = { context?: string; shown?: string; refuse?: string };

export default function (pi: ExtensionAPI) {
	Object.assign(process.env, { MX_PI_PID: String(process.pid), MX_PI_PANE: `${process.env.TMUX ?? ""} ${process.env.TMUX_PANE ?? ""}`, PATH: `${path.join(MX, "bin")}:${process.env.PATH}` });
	/** How the session began, until its first prompt has said so. */
	let came: { reason?: string; previous?: string } = {};
	let tell = "";
	let failed = false;
	/** What mx does as a session opens. pi empties its input box once every `session_start` of a `/clone` has returned, and
	 * with it what was typed meanwhile, so none waits for this; the first prompt does. */
	let opening: Promise<void> = Promise.resolve();

	const said = (ctx: ExtensionContext, event: string, more: object = {}) => {
		const usage = ctx.getContextUsage();
		return JSON.stringify({
			pi_event: event, session: ctx.sessionManager.getSessionId(), transcript: ctx.sessionManager.getSessionFile() ?? "", cwd: ctx.cwd,
			title: ctx.sessionManager.getSessionName() ?? "", runs_on: { model: ctx.model?.id ?? "", effort: ctx.thinkingLevel ?? "" },
			context: usage?.tokens ? { used: usage.percent ?? 0, tokens: usage.tokens } : null, ...more,
		});
	};
	const show = (ctx: ExtensionContext, text: string) => (ctx.hasUI ? ctx.ui.notify(text, "warning") : console.error(text));
	/** What the hook answers; nothing where it fails, which keeps no session from going on. */
	const hook = async (ctx: ExtensionContext, event: string, more?: object): Promise<Answer> => {
		try {
			const printed = await run(ctx, "hooks/record_hook.py", [], said(ctx, event, more));
			return printed.trim() ? JSON.parse(printed) : {};
		} catch (error) {
			if (!failed) show(ctx, `mx keeps no record of this session for now, and it goes on without: ${error}`);
			failed = true;
			return {};
		}
	};
	const called = async (ctx: ExtensionContext) => {
		if (ctx.hasUI) ctx.ui.setStatus("mx", await run(ctx, "bin/sessions", ["id", "--short"]).then((id) => id.trim(), () => undefined));
	};

	pi.on("session_start", (event, ctx) => {
		process.env.MX_PI_MODE = ctx.mode;
		const parent = event.reason === "startup" ? ctx.sessionManager.getHeader()?.parentSession : undefined; // as `--fork` leaves it
		const previous = event.previousSessionFile ?? parent;
		came = { reason: parent ? "fork" : event.reason, previous: previous && idOf(previous) };
		list(ctx, "idle");
		const resumed = event.reason === "startup" && ctx.sessionManager.getEntries().some((entry) => entry.type === "message"); // as `--session` leaves it
		const open = async () => {
			const { shown } = resumed || event.reason === "resume" ? await hook(ctx, "session_start", { reason: "resume" }) : {};
			if (shown) show(ctx, shown);
			if (resumed || event.reason !== "startup") await called(ctx);
		};
		opening = open().catch(() => {}); // where another session was opened meanwhile, this one's screen is gone
	});
	pi.on("input", async (event, ctx) => {
		await opening;
		const { context, shown, refuse } = await hook(ctx, "input", { prompt: event.text, ...came });
		if (refuse) {
			show(ctx, event.images?.length ? `${refuse} Its images have to be pasted again.` : refuse);
			if (!ctx.hasUI) {
				unlist();
				process.exit(1); // pi would print the session's last answer, as if it were this prompt's
			}
			ctx.ui.setEditorText([event.text, ctx.ui.getEditorText()].filter(Boolean).join("\n"));
			return { action: "handled" };
		}
		came = {};
		if (shown) show(ctx, shown);
		if (context) {
			tell = context;
			await called(ctx);
		}
	});
	pi.on("before_agent_start", () => {
		const content = tell;
		tell = "";
		if (content) return { message: { customType: "mx-session", content, display: false } };
	});
	pi.on("agent_start", (_event, ctx) => list(ctx, "busy"));
	pi.on("ui_prompt_start", (_event, ctx) => list(ctx, "waiting"));
	pi.on("ui_prompt_end", (_event, ctx) => list(ctx, ctx.isIdle() ? "idle" : "busy"));
	pi.on("agent_settled", async (_event, ctx) => {
		list(ctx, "idle");
		await hook(ctx, "agent_settled");
	});
	pi.on("session_compact", async (_event, ctx) => {
		tell = (await hook(ctx, "session_compact")).context ?? tell;
	});
	pi.on("session_shutdown", ({ reason }) => {
		if (reason === "quit") unlist();
	});
}

/** What an mx command prints, told of the session as one of its calls is. */
function run(ctx: ExtensionContext, command: string, args: string[], input = ""): Promise<string> {
	return new Promise((resolve, reject) => {
		const env = { ...process.env, PI_SESSION_ID: ctx.sessionManager.getSessionId() };
		const child = execFile(path.join(MX, command), args, { env, cwd: MX, timeout: DEADLINE }, (error, stdout) => (error ? reject(error) : resolve(stdout)));
		child.stdin?.on("error", () => {}); // it may end without reading all of it
		child.stdin?.end(input);
	});
}

/** Writes down which session this pi has open and what it does. */
function list(ctx: ExtensionContext, state: "idle" | "busy" | "waiting") {
	try {
		mkdirSync(RUNNING, { recursive: true });
		for (const name of readdirSync(RUNNING)) if (began(name.split(".")[0]!) === undefined) rmSync(path.join(RUNNING, name), { force: true });
		const entry = { session: ctx.sessionManager.getSessionId(), state, changed: Date.now() / 1000, cwd: ctx.cwd, began: began(process.pid), mode: ctx.mode };
		const partial = path.join(RUNNING, `${process.pid}.new`);
		writeFileSync(partial, JSON.stringify(entry));
		renameSync(partial, path.join(RUNNING, `${process.pid}.json`));
	} catch {} // an unlisted pi works as before
}

const unlist = () => rmSync(path.join(RUNNING, `${process.pid}.json`), { force: true });

/** When a process started, as `base_harness.began` has it; undefined once it has ended. */
function began(pid: number | string): string | undefined {
	try {
		return readFileSync(`/proc/${pid}/stat`, "utf8").split(")").at(-1)!.trim().split(" ")[19];
	} catch {
		return undefined;
	}
}

/** The session of a file named `<when it began>_<session>.jsonl`. */
const idOf = (file: string) => path.basename(file, ".jsonl").split("_").slice(1).join("_");
