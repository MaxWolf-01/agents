// The extension pi's install links, by which mx keeps its record of pi's sessions (`operation_record.py`): it hands a
// prompt, a turn's end, a compaction and a `/resume` to mx's hook, which may refuse the prompt, and lists the running pi
// for `pi_sessions.py`. The first prompt after a `/new` it hands the handoff that the session before left. It says in
// pi's environment which pi a call is of, for `pi_hook.py` to read, and puts mx's commands on a call's PATH, since pi
// takes no plugin that would.

import { execFile } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { ImageContent } from "@earendil-works/pi-ai";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const MX = path.resolve(realpathSync(fileURLToPath(import.meta.url)), "../../..");
const RECORD = "hooks/record_hook.py";
const CHECKPOINT = "skills/handoff/checkpoint.py";
const RUNNING = path.join(process.env.XDG_STATE_HOME || path.join(homedir(), ".local", "state"), "mx", "pi", "running");
/** Milliseconds a prompt waits for the hook, which gives up sooner by itself. */
const DEADLINE = 10_000;

/** The images of refused prompts by session, which the input box cannot hold: kept past this module, which pi loads anew at a `/resume`. */
const kept: Map<string, ImageContent[]> = ((globalThis as { mxRefusedImages?: Map<string, ImageContent[]> }).mxRefusedImages ??= new Map());

type State = "idle" | "busy" | "waiting";
type Answer = { context?: string; shown?: string; refuse?: string; called?: string };

export default (pi: ExtensionAPI) => keepsRecord(pi);

/** A pi each of whose starts goes on with one session of mx's, though pi's own is new: its id, what it is called and the command that starts it; `refused` is called once a prompt was refused. Its prompt says who it is, so nothing else tells it. */
export type Lasting = { session: string; title: string; start: string[]; refused?: () => void };

export function keepsRecord(pi: ExtensionAPI, lasting?: Lasting) {
	const mine = (ctx: ExtensionContext) => lasting?.session ?? ctx.sessionManager.getSessionId();
	Object.assign(process.env, { MX_PI_PID: String(process.pid), MX_PI_PANE: `${process.env.TMUX ?? ""} ${process.env.TMUX_PANE ?? ""}`, PATH: `${path.join(MX, "bin")}:${process.env.PATH}` });
	/** How the session began, until its first prompt has said so. */
	let came: { reason?: string | undefined; previous?: string | undefined } = {};
	let tell = "";
	let failed = false;

	const said = (ctx: ExtensionContext, event: string, more: object = {}) => {
		const usage = ctx.getContextUsage();
		return JSON.stringify({
			pi_event: event, session: mine(ctx), transcript: ctx.sessionManager.getSessionFile() ?? "", cwd: ctx.cwd,
			title: lasting?.title ?? ctx.sessionManager.getSessionName() ?? "", ...(lasting && { start: lasting.start }), runs_on: { model: ctx.model?.id ?? "", effort: ctx.thinkingLevel ?? "" },
			context: usage?.tokens ? { used: usage.percent ?? 0, tokens: usage.tokens } : null, ...more,
		});
	};
	const show = (ctx: ExtensionContext, text: string) => (ctx.hasUI ? ctx.ui.notify(text, "warning") : console.error(text));
	/** What the hook answers; nothing where it fails, which keeps no session from going on. */
	const hook = async (ctx: ExtensionContext, event: string, more?: object): Promise<Answer> => {
		try {
			const printed = await run(mine(ctx), [RECORD], said(ctx, event, more));
			const answer: Answer = printed.trim() ? JSON.parse(printed) : {};
			if (answer.called && ctx.hasUI) ctx.ui.setStatus("mx", answer.called);
			if (answer.shown) show(ctx, answer.shown);
			return answer;
		} catch (error) {
			if (!failed) show(ctx, `mx keeps no record of this session for now, and it goes on without: ${error}`);
			failed = true;
			return {};
		}
	};

	/** What the first prompt after a `/new` is told of a handoff that the session before it left. */
	const offered = async (ctx: ExtensionContext, previous: string): Promise<string | undefined> => {
		try {
			const printed = await run(mine(ctx), [CHECKPOINT, "after", previous], said(ctx, "input"));
			return printed.trim() ? JSON.parse(printed).context : undefined;
		} catch (error) {
			show(ctx, `mx could not look for a handoff of the session before: ${error}`);
		}
	};

	/** Has the record there, by its name, before a first prompt: others write to the session as soon as it runs. pi would wait for it. */
	const begun = async (ctx: ExtensionContext) => {
		came = {};
		const { refuse } = await hook(ctx, "input", { prompt: "" });
		if (refuse) show(ctx, refuse);
		await hook(ctx, "agent_settled");
	};
	const list = (ctx: ExtensionContext, state: State) => listed(ctx, mine(ctx), state);

	pi.on("session_start", async (event, ctx) => {
		process.env.MX_PI_MODE = ctx.mode;
		const parent = event.reason === "startup" ? ctx.sessionManager.getHeader()?.parentSession : undefined; // as `--fork` leaves it
		const previous = event.previousSessionFile ?? parent;
		came = { reason: parent ? "fork" : event.reason, previous: previous && idOf(previous) };
		list(ctx, "idle");
		const resumed = event.reason === "startup" && !parent && ctx.sessionManager.getEntries().some((entry) => entry.type === "message"); // as `--session` leaves it
		if (ctx.hasUI) ctx.ui.setStatus("mx", undefined);
		if (lasting) return void begun(ctx);
		if (resumed || event.reason === "resume") await hook(ctx, "session_start", { reason: "resume" });
	});
	pi.on("input", async (event, ctx) => {
		const { context, refuse } = await hook(ctx, "input", { prompt: event.text, ...came });
		const session = mine(ctx);
		const images = [...(kept.get(session) ?? []), ...(event.images ?? [])];
		if (refuse) {
			if (!ctx.hasUI) {
				show(ctx, refuse);
				unlist();
				process.exit(1); // pi would print the session's last answer, as if it were this prompt's
			}
			kept.set(session, images);
			show(ctx, images.length ? `${refuse} Its images go along with your next message.` : refuse);
			ctx.ui.setEditorText([event.text, ctx.ui.getEditorText()].filter(Boolean).join("\n"));
			lasting?.refused?.();
			return { action: "handled" };
		}
		const offer = came.reason === "new" && came.previous ? await offered(ctx, came.previous) : undefined;
		came = {};
		if (!lasting) tell = [context ?? tell, offer].filter(Boolean).join("\n\n");
		if (kept.delete(session)) return { action: "transform", text: event.text, images };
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

/** What a hook of mx's prints, told of the session as one of its calls is. */
function run(session: string, [hook, ...args]: [string, ...string[]], input: string): Promise<string> {
	return new Promise((resolve, reject) => {
		const env = { ...process.env, PI_SESSION_ID: session };
		const child = execFile(path.join(MX, hook), args, { env, cwd: MX, timeout: DEADLINE }, (error, stdout) => (error ? reject(error) : resolve(stdout)));
		child.stdin?.on("error", () => {}); // it may end without reading all of it
		child.stdin?.end(input);
	});
}

/** Writes down which session this pi has open and what it does. */
function listed(ctx: ExtensionContext, session: string, state: State) {
	try {
		mkdirSync(RUNNING, { recursive: true });
		for (const name of readdirSync(RUNNING)) if (began(name.split(".")[0]!) === undefined) rmSync(path.join(RUNNING, name), { force: true });
		const entry = { session, state, changed: Date.now() / 1000, cwd: ctx.cwd, began: began(process.pid), mode: ctx.mode };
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
