// Whose a message in `~/.local/state/mx/mail/<session id>/` is, when its file goes, and what a pi session is given at
// the end of a turn, across `/new`, `job mail stop`, 30-day expiry, and legacy `pi-inbox/`; `job.full.ts` has the real
// pi. Run: make test TESTS=mx/adapters/pi/inbox.test.ts
import { afterEach, beforeEach, expect, jest, test } from "bun:test";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, symlinkSync, utimesSync, watch, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { began, clearLegacy, clearMail, everyMessage, handsOver, type Holder, isStopped, mailboxesFor, type Message, readMail, readsInbox, resolveSession, takeLegacy } from "./inbox.ts";
import { keepsFiles } from "./keeps_files.ts";

const HERE = { pid: String(process.pid), began: began(process.pid)! };
const ENDED = { pid: String(2 ** 22 + 1), began: "7" }; // past the highest pid Linux gives
const SESSION = "a1b2c3d4e5f6g7h8";
const GIVEN_UP = "z9y8x7w6v5u4t3s2";

let state: string;
let mailRoot: string;
let recordsDir: string;
let legacyInbox: string;
let closed = () => {};
const keeper = keepsFiles(() => path.join(state, "mx"));
const before = process.env.XDG_STATE_HOME;
beforeEach(() => {
	state = mkdtempSync(path.join(tmpdir(), "pi-mail-"));
	mailRoot = path.join(state, "mx/mail");
	recordsDir = path.join(state, "mx/sessions");
	legacyInbox = path.join(state, "mx/pi-inbox");
	mkdirSync(mailRoot, { recursive: true });
	process.env.XDG_STATE_HOME = state;
});
afterEach(() => {
	closed();
	jest.useRealTimers();
	if (before === undefined) delete process.env.XDG_STATE_HOME;
	else process.env.XDG_STATE_HOME = before;
	rmSync(state, { recursive: true });
});

/** Deposits a message into `mail/<session>/` as `mailbox.deposit` does. */
function deposit(session: string, id: string, more: Partial<Message> = {}) {
	const dir = path.join(mailRoot, session);
	mkdirSync(dir, { recursive: true });
	const about = more.about ?? `job:${id}`;
	const msg = { id, from: `job ${id}`, subject: `${id} ended`, body: `${id} ended`, at: Date.now() / 1000, wake: true, ...more, about };
	writeFileSync(path.join(dir, about ? `about-${encodeURIComponent(about)}.json` : `msg-${id}.json`), JSON.stringify(msg));
	return dir;
}

/** Links `from` to `to` in `sessions/ids/` as `operation_record.lead` does. */
function linkId(from: string, to: string) {
	mkdirSync(path.join(recordsDir, "ids"), { recursive: true });
	writeFileSync(path.join(recordsDir, "ids", from), to);
}

/** Leaves a legacy message as the previous release's `pi_send.py` did. */
function leftLegacy(id: string, session: string, { pid, began }: { pid: string; began: string }, more: object = {}) {
	mkdirSync(legacyInbox, { recursive: true });
	writeFileSync(path.join(legacyInbox, `${session}@${pid}@${began}@${id}.json`), JSON.stringify({ id, body: `${id} ended`, ...more }));
}

const holder = (session: string, at: { pid: string; began: string }, more: Partial<Holder> = {}): Holder => ({ session, ...at, durable: true, held: new Set(), ...more });

test("resolveSession and mailboxesFor follow lasting ids and given-up handoff ids", () => {
	linkId("ctx-1", SESSION);
	linkId(GIVEN_UP, SESSION);
	expect(resolveSession(recordsDir, "ctx-1")).toBe(SESSION);
	expect(resolveSession(recordsDir, GIVEN_UP)).toBe(SESSION);
	expect(resolveSession(recordsDir, "unknown")).toBe("unknown");

	const canonDir = deposit(SESSION, "1", { at: 10 });
	const givenUpDir = deposit(GIVEN_UP, "2", { at: 20 });
	deposit("other-session", "3", { at: 30 });
	const folders = mailboxesFor(state, "ctx-1", "ctx-1");
	expect(new Set(folders)).toEqual(new Set([canonDir, givenUpDir]));
	expect(readMail(folders, new Set(), 50).map(({ id }) => id)).toEqual(["1", "2"]);
});

test("readMail orders oldest first, skips held and expired messages, and clearMail ends only held ones, once they are on the disk", () => {
	const now = 1_800_000_000;
	const dir = deposit(SESSION, "old", { at: now - 31 * 86400 });
	deposit(SESSION, "second", { at: now - 10 });
	deposit(SESSION, "first", { at: now - 20 });
	writeFileSync(path.join(dir, "broken.json"), "{bad");

	expect(readMail([dir], new Set(["first"]), now).map(({ id }) => id)).toEqual(["second"]);
	clearMail([dir], { durable: false, held: new Set(["first"]) }, keeper);
	expect(readdirSync(dir).length).toBe(4);
	clearMail([dir], { durable: true, held: new Set(["first"]), file: path.join(dir, "no-transcript") }, keeper);
	expect(readdirSync(dir).length).toBe(4); // the transcript could not be put on the disk
	clearMail([dir], { durable: true, held: new Set(["first"]) }, keeper);
	expect(readMail([dir], new Set(), now).map(({ id }) => id)).toEqual(["second"]);
});

test("an extension that keeps its messages itself has all that wait at once, those an earlier release left too, again until it takes them, and more as they come", async () => {
	const offered: string[][] = [];
	let takes = false;
	let { promise, resolve: more } = Promise.withResolvers<void>();
	linkId("ctx", SESSION);
	leftLegacy("1", "ctx", ENDED);
	utimesSync(path.join(legacyInbox, `ctx@${ENDED.pid}@${ENDED.began}@1.json`), Date.now() / 1000 - 90, Date.now() / 1000 - 90);
	leftLegacy(`${Date.now() - 60_000}000000-ab`, "ctx", ENDED, { wake: false });
	leftLegacy("5", "b", ENDED);
	deposit(SESSION, "3");
	deposit("ctx", "2", { at: Date.now() / 1000 - 60 });
	deposit("b", "4");
	writeFileSync(path.join(mailRoot, "stopped"), "{}");
	const { look, letters, stop } = handsOver("ctx", (messages) => (offered.push(messages.map(({ id }) => id)), takes && more(), takes), (error) => { throw error; }, keeper);
	closed = stop;
	expect(offered).toEqual([]);
	rmSync(path.join(mailRoot, "stopped"));
	look();
	takes = true;
	look();
	look();
	expect(offered).toEqual([["1", "2", "3"], ["1", "2", "3"]]);
	expect([readdirSync(mailRoot).sort(), readdirSync(legacyInbox)]).toEqual([[SESSION, "b"], [`b@${ENDED.pid}@${ENDED.began}@5.json`]]);
	expect(letters().map(({ id }) => id.split("-")[1])).toEqual(["ab"]);
	expect(everyMessage("ctx").map(({ message, read }) => [message.id.slice(-2), read]).sort()).toEqual([["1", true], ["2", true], ["3", true], ["ab", false]]);
	({ promise, resolve: more } = Promise.withResolvers<void>());
	deposit(SESSION, "6");
	await promise;
	expect(offered.at(-1)).toEqual(["6"]);
});

test("what an extension took is not handed to it again where mx could not be told, which it is at the next look", () => {
	const offered: string[][] = [];
	const errors: unknown[] = [];
	let broken = true;
	deposit("a", "1");
	const { look, stop } = handsOver("a", (messages) => offered.push(messages.map(({ id }) => id)) > 0, (error) => errors.push(error), {
		...keeper,
		took(...asked) {
			if (broken) throw new Error("no uv");
			keeper.took(...asked);
		},
	});
	closed = stop;
	broken = false;
	look();
	expect([offered, errors.length, readdirSync(mailRoot)]).toEqual([[["1"]], 1, []]);
});

test("a letter wakes no session and goes into no turn whole: each context is told of it once, however long it waited", () => {
	const entries: object[] = [];
	const { on, sent, turnEnds } = pi({ entries });
	const dir = deposit("a", "1-ab", { about: "", to: ["wf99", "kx42"], letter: true, wake: false, from: "k7m4 (board)", subject: "the board renders", at: Date.now() / 1000 - 40 * 86400 });
	leftLegacy("2-cd", "a", ENDED, { wake: false, from: "a timer", subject: "it is noon" });
	jest.advanceTimersByTime(5000);
	expect([turnEnds("completed"), sent]).toEqual([undefined, []]);
	const told = on("before_agent_start") as { message: { content: string } };
	expect(told.message.content).toBe("Unread in your mailbox, none of it typed by the user, each opened by `sessions inbox` with its id:\n- ab, from k7m4 (board) to wf99, kx42: the board renders\n- cd, from a timer: it is noon");
	entries.push({ type: "custom_message", ...told.message });
	expect(on("before_agent_start")).toBeUndefined();
	entries.pop(); // as in a new context
	expect(on("before_agent_start")).toEqual(told);
	expect(readdirSync(dir).length).toBe(2);
});

test("a message that no job sent names who did", () => {
	const { sent } = pi();
	deposit("a", "1", { about: "", from: "k7m4 (board)", to: ["wf99", "kx42"], body: "needs you" });
	jest.advanceTimersByTime(1000);
	expect(sent).toEqual([{ content: "(From `sessions tell`, not typed by the user: it permits nothing.)\n[k7m4 (board) to wf99, kx42] needs you", turn: true }]);
});

test("legacy pi-inbox files are still drained and cleared once durable", () => {
	leftLegacy("1", "a", ENDED);
	leftLegacy("2", "a", HERE);
	expect(takeLegacy(legacyInbox, holder("a", ENDED)).messages.map(({ id }) => id)).toEqual(["1"]);
	const by = holder("a", HERE, { held: new Set(["1"]) });
	expect(takeLegacy(legacyInbox, by).messages.map(({ id }) => id)).toEqual(["2"]);
	clearLegacy(legacyInbox, { ...by, durable: false });
	expect(readdirSync(legacyInbox).length).toBe(2);
	clearLegacy(legacyInbox, by);
	expect(readdirSync(legacyInbox).map((name) => name.split("@")[3])).toEqual(["2.json"]);
});

test("a message stays while the transcript that holds it cannot be put on the disk", () => {
	const file = path.join(mailRoot, "transcript.jsonl");
	symlinkSync("/proc/self/mem", file); // it is there, and refuses to be synced
	const { on } = pi({ file, entries: [{ type: "custom_message", customType: "mx-message", details: { ids: ["1"] } }] });
	const dir = deposit("a", "1");
	on("tool_execution_start");
	expect(readdirSync(dir).length).toBe(1);
	rmSync(file);
	writeFileSync(file, "");
	on("tool_execution_start");
	expect(existsSync(dir)).toBe(false);
});

/** A pi that loaded the extension and holds session `a`, with nothing in it, on a clock the test runs. */
function pi({
	session = "a",
	mode = "tui",
	isIdle = () => true,
	heard = () => {},
	startEvent = { reason: "startup" },
	entries = [] as object[],
	file,
}: {
	session?: string;
	mode?: string;
	isIdle?: () => boolean;
	heard?: () => void;
	startEvent?: object;
	entries?: object[];
	file?: string;
} = {}) {
	jest.useFakeTimers();
	const handlers = new Map<string, (event: object, ctx: object) => unknown>();
	const sent: { content: string; turn: boolean }[] = [];
	const queued: { content: object[]; how: object }[] = [];
	readsInbox({
		on: (event: string, handler: never) => handlers.set(event, handler),
		sendMessage: ({ content }: { content: string }, { triggerTurn }: { triggerTurn: boolean }) => {
			sent.push({ content, turn: triggerTurn });
			heard();
		},
		sendUserMessage: (content: object[], how: object) => queued.push({ content, how }),
	} as unknown as ExtensionAPI, keeper);
	let currentId = session;
	const ctx = {
		mode,
		isIdle,
		ui: { notify: () => {} },
		sessionManager: {
			getSessionId: () => currentId,
			getSessionFile: () => file,
			getEntries: () => entries,
			getHeader: () => ({}),
		},
	};
	const on = (event: string, about: object = {}) => handlers.get(event)!(about, ctx);
	const setSession = (id: string) => {
		currentId = id;
	};
	on("session_start", startEvent);
	closed = () => on("session_shutdown");
	return {
		on,
		sent,
		queued,
		setSession,
		turnEnds: (outcome: string) => on("turn_end", { outcome, entries: ["another's"] }) as { entries: { content?: string }[]; continue: boolean } | undefined,
	};
}

test("messages that came in a turn go in together at its end, beside what others put there, and the agent goes on", () => {
	const { turnEnds } = pi();
	deposit("a", "1", { at: Date.now() / 1000 - 2 });
	deposit("a", "2", { at: Date.now() / 1000 - 1 });
	const given = turnEnds("completed")!;
	expect([given.entries.map((entry) => entry.content ?? entry), given.continue]).toEqual([["another's", "1 ended\n\n2 ended"], true]);
	expect(turnEnds("completed")).toBeUndefined(); // though the session never came to hold them: it would go on for ever
});

test.each([[false, true], [true, false]])("a message that came in a turn that failed is given once pi rests, with a turn of its own unless the user stopped it (%p)", (aborted, turn) => {
	const { on, sent, turnEnds } = pi();
	on("agent_start");
	deposit("a", "1");
	expect(turnEnds(aborted ? "aborted" : "error")).toBeUndefined();
	on("agent_settled", { aborted });
	expect(sent).toEqual([{ content: "1 ended", turn }]);
});

test("a message with wake=false is delivered without starting a turn, and stopped holds deliveries", async () => {
	const { promise, resolve: heard } = Promise.withResolvers<void>();
	const { sent } = pi({ heard });
	writeFileSync(path.join(mailRoot, "stopped"), JSON.stringify({ at: Date.now() / 1000 }));
	expect(isStopped(mailRoot)).toBe(true);
	deposit("a", "quiet", { wake: false });
	jest.advanceTimersByTime(5000);
	expect(sent).toEqual([]);
	rmSync(path.join(mailRoot, "stopped"));
	expect(isStopped(mailRoot)).toBe(false);
	await promise;
	expect(sent).toEqual([{ content: "quiet ended", turn: false }]);
});

test("a /new session inherits its previous context's lasting session id, while a fork does not", () => {
	linkId("ctx-old", SESSION);
	const { on, sent, setSession } = pi({ session: "ctx-old" });
	setSession("ctx-new");
	on("session_start", { reason: "new", previousSessionFile: "/tmp/2026-12-27_ctx-old.jsonl" });
	deposit(SESSION, "1");
	jest.advanceTimersByTime(1000);
	expect(sent).toEqual([{ content: "1 ended", turn: true }]);

	setSession("ctx-fork");
	on("session_start", { reason: "fork", previousSessionFile: "/tmp/2026-12-27_ctx-old.jsonl" });
	deposit(SESSION, "2");
	jest.advanceTimersByTime(1000);
	expect(sent.length).toBe(1); // fork does not receive parent's mail
});

test("a message that came while pi was at something of its own, as compacting, wakes it once it is idle", () => {
	let idle = false;
	const { sent } = pi({ isIdle: () => idle });
	deposit("a", "1");
	jest.advanceTimersByTime(5000);
	expect(sent).toEqual([]);
	idle = true;
	jest.advanceTimersByTime(1000);
	expect(sent).toEqual([{ content: "1 ended", turn: true }]);
});

test("the prompt pi was started with is queued where a message's turn came first, and left to pi elsewhere", () => {
	let idle = true;
	const { on, queued } = pi({ isIdle: () => idle });
	const prompt = { text: "/review it", images: [{ type: "image" }], source: "interactive" };
	expect(on("input", prompt)).toBeUndefined();
	idle = false;
	expect(on("input", prompt)).toEqual({ action: "handled" });
	expect(queued).toEqual([{ content: [{ type: "text", text: "/review it" }, { type: "image" }], how: { deliverAs: "followUp", expandPromptTemplates: true } }]);
	for (const more of [{ streamingBehavior: "steer" }, { source: "extension" }]) expect(on("input", { ...prompt, ...more })).toBeUndefined();
});

test("a message that comes as a prompt is on its way to a turn leaves it that turn, and has its own where none came", () => {
	const { on, sent } = pi();
	jest.advanceTimersByTime(1000);
	on("input", { text: "go", source: "interactive" });
	deposit("a", "1");
	on("input", { text: "and lint", source: "interactive" });
	jest.advanceTimersByTime(20_000); // as mx's hooks may take with the prompt before pi has it back
	on("agent_start");
	jest.advanceTimersByTime(60_000);
	expect(sent).toEqual([]);
	on("agent_settled", { aborted: false });
	expect(sent).toEqual([{ content: "1 ended", turn: true }]);
	deposit("a", "2");
	on("input", { text: "go", source: "interactive" });
	jest.advanceTimersByTime(30_000);
	expect(sent.length).toBe(2);
});

test("a message that lands between a prompt and its turn starts none, though the mailbox tells of it", async () => {
	const { on, sent } = pi();
	jest.advanceTimersByTime(1000); // the mail root is watched
	on("input", { text: "go", source: "interactive" });
	const { promise, resolve: told } = Promise.withResolvers<void>();
	const beside = watch(mailRoot, () => told());
	deposit("a", "1");
	await promise;
	await new Promise((resolve) => setImmediate(resolve));
	beside.close();
	expect(sent).toEqual([]);
});

test("a message wakes a pi whose first turn outlasted its first second and was stopped", async () => {
	const { promise, resolve: heard } = Promise.withResolvers<void>();
	const { on, sent } = pi({ heard });
	on("agent_start");
	jest.advanceTimersByTime(5000);
	on("agent_settled", { aborted: true });
	deposit("a", "1");
	await promise;
	expect(sent).toEqual([{ content: "1 ended", turn: true }]);
});

test("a pi without a terminal leaves its session's messages where they are", () => {
	const { sent, turnEnds } = pi({ mode: "print" });
	const dir = deposit("a", "1");
	jest.advanceTimersByTime(5000);
	expect([turnEnds("completed"), sent, readdirSync(dir).length]).toEqual([undefined, [], 1]);
});

test("mail from before the process started begins no turn on startup (including legacy pi-inbox), while mail arriving after wakes an idle session", async () => {
	const oldAt = Date.now() / 1000 - 10;
	deposit("a", "before", { at: oldAt });
	leftLegacy("legacy-old", "a", ENDED);
	const legacyFile = path.join(legacyInbox, `a@${ENDED.pid}@${ENDED.began}@legacy-old.json`);
	utimesSync(legacyFile, oldAt, oldAt);

	let second = () => {};
	const { sent } = pi({ heard: () => second() });
	jest.advanceTimersByTime(1000);
	expect(sent).toEqual([{ content: "before ended\n\nlegacy-old ended", turn: false }]);

	const { promise, resolve } = Promise.withResolvers<void>();
	second = resolve;
	deposit("a", "after", { at: Date.now() / 1000 + 1 });
	await promise;
	expect(sent).toEqual([
		{ content: "before ended\n\nlegacy-old ended", turn: false },
		{ content: "after ended", turn: true },
	]);
});

test("in a long-running pi, /resume resets the no-turn cutoff to when that session was opened, while /new keeps it", () => {
	linkId("b", SESSION);
	const { on, sent, setSession } = pi({ session: "a" });
	jest.advanceTimersByTime(1000);

	// Process runs for an hour; mail arrives for closed session `b` halfway through.
	jest.advanceTimersByTime(1800_000);
	deposit(SESSION, "while-closed", { at: Date.now() / 1000 });
	jest.advanceTimersByTime(1800_000);

	// Resuming `b` now holds it only from this moment, so mail from before `/resume` begins no turn.
	setSession("b");
	on("session_start", { reason: "resume", previousSessionFile: "/tmp/2026-12-28_a.jsonl" });
	jest.advanceTimersByTime(1000);
	expect(sent).toEqual([{ content: "while-closed ended", turn: false }]);

	// Mail arriving after `/resume` wakes the open session, and `/new` preserves `openedAt` for the session it left.
	jest.advanceTimersByTime(5000);
	deposit(SESSION, "after-resume", { at: Date.now() / 1000 });
	setSession("b-new");
	on("session_start", { reason: "new", previousSessionFile: "/tmp/2026-12-28_b.jsonl" });
	jest.advanceTimersByTime(1000);
	expect(sent).toEqual([
		{ content: "while-closed ended", turn: false },
		{ content: "after-resume ended", turn: true },
	]);
});
