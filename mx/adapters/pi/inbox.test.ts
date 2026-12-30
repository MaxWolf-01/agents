// Whose a message in the inbox is, when its file goes, and what a pi session is given at the end of a turn; `job.full.ts`
// has the real pi. Run: make test TESTS=mx/adapters/pi/inbox.test.ts
import { afterEach, beforeEach, expect, jest, test } from "bun:test";
import { mkdirSync, mkdtempSync, readdirSync, rmSync, watch, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { began, clear, handsOver, type Holder, readsInbox, take } from "./inbox.ts";

const HERE = { pid: String(process.pid), began: began(process.pid)! };
const ENDED = { pid: String(2 ** 22 + 1), began: "7" }; // past the highest pid Linux gives
const ALSO_ENDED = { ...ENDED, began: "8" };

let state: string;
let inbox: string;
let closed = () => {};
const before = process.env.XDG_STATE_HOME;
beforeEach(() => {
  state = mkdtempSync(path.join(tmpdir(), "pi-inbox-"));
  inbox = path.join(state, "mx/pi-inbox");
  mkdirSync(inbox, { recursive: true });
  process.env.XDG_STATE_HOME = state;
});
afterEach(() => {
  closed();
  jest.useRealTimers();
  if (before === undefined) delete process.env.XDG_STATE_HOME;
  else process.env.XDG_STATE_HOME = before;
  rmSync(state, { recursive: true });
});

/** Leaves a message as `pi_send.py` does, for `session` in a process. */
function left(id: string, session: string, { pid, began }: { pid: string; began: string }, more: object = {}) {
  writeFileSync(path.join(inbox, `${session}@${pid}@${began}@${id}.json`), JSON.stringify({ id, body: `${id} ended`, ...more }));
}
const holder = (session: string, at: { pid: string; began: string }, more: Partial<Holder> = {}): Holder => ({ session, ...at, durable: true, held: new Set(), ...more });
const taken = (by: Holder) => take(inbox, by).messages.map(({ id }) => id);

test("a message is for the process it was sent to, whatever session that holds by now, and for no other while it runs", () => {
  left("1", "a", HERE);
  expect(take(inbox, holder("a", ENDED))).toEqual({ messages: [], later: true });
  expect(taken(holder("b", HERE))).toEqual(["1"]);
});

test("an extension that keeps its messages itself has all that wait at once, from every process its session had, again until it takes them, and more as they come", async () => {
  const offered: string[][] = [];
  let takes = false;
  let { promise, resolve: more } = Promise.withResolvers<void>();
  left("1", "a", ENDED);
  left("2", "a", HERE);
  left("3", "b", ENDED);
  const { look, letters, stop } = handsOver("a", (messages) => (offered.push(messages.map(({ id }) => id)), takes && more(), takes), (error) => { throw error; });
  closed = stop;
  takes = true;
  look();
  look();
  expect(offered).toEqual([["1", "2"], ["1", "2"]]);
  expect(readdirSync(inbox).sort()).toEqual([`b@${ENDED.pid}@${ENDED.began}@3.json`, "read"]);
  expect(readdirSync(path.join(inbox, "read")).length).toBe(2);
  ({ promise, resolve: more } = Promise.withResolvers<void>());
  left("4", "a", HERE);
  await promise;
  left("5", "a", HERE, { wake: false });
  look();
  expect(offered.at(-1)).toEqual(["4"]);
  expect(letters().map(({ id }) => id)).toEqual(["5"]);
});

test("a letter wakes no session and goes into no turn whole: the next turn is told of it, once", () => {
  const { on, sent, turnEnds } = pi();
  left("1-ab", "a", ENDED, { wake: false, from: "k7m4 (board)", subject: "the board renders" });
  jest.advanceTimersByTime(5000);
  expect([turnEnds("completed"), sent]).toEqual([undefined, []]);
  const told = on("before_agent_start") as { message: { content: string } };
  expect(told.message.content).toBe("Unread in your inbox, each opened by `sessions inbox` with its id:\n- ab, from k7m4 (board): the board renders");
  expect(on("before_agent_start")).toBeUndefined();
  expect(readdirSync(inbox).length).toBe(1);
});

test("a message to a process that ended is for whoever resumes the session, oldest first, and for no other session", () => {
  left("2", "a", ENDED);
  left("1", "a", { ...HERE, began: "an earlier process of this pid" });
  expect(take(inbox, holder("b", HERE))).toEqual({ messages: [], later: false });
  expect(taken(holder("a", HERE))).toEqual(["1", "2"]);
});

test("of two processes that hold the session, one takes the message, and the other has it once that one died", () => {
  left("1", "a", ENDED);
  expect(taken(holder("a", HERE))).toEqual(["1"]);
  expect(take(inbox, holder("a", ALSO_ENDED))).toEqual({ messages: [], later: true });
  rmSync(inbox, { recursive: true });
  mkdirSync(inbox);
  left("1", "a", ENDED);
  expect(taken(holder("a", ALSO_ENDED))).toEqual(["1"]);
  expect(taken(holder("a", HERE))).toEqual(["1"]);
});

test("a message another process takes first is that one's, and those after it are still given", () => {
  left("1", "a", ENDED);
  left("2", "a", ENDED);
  const [first] = readdirSync(inbox).sort();
  const has = (id: string) => {
    if (id === "1") rmSync(path.join(inbox, first!));
    return false;
  };
  expect(taken(holder("a", HERE, { held: Object.assign(new Set<string>(), { has }) }))).toEqual(["2"]);
});

test("a message taken after a /new is the new session's from then on, once that can be resumed", () => {
  left("1", "a", ENDED);
  const [old, begun] = [holder("a", ALSO_ENDED), holder("b", ALSO_ENDED)];
  expect(taken(old)).toEqual(["1"]);
  expect(taken({ ...begun, durable: false })).toEqual(["1"]);
  expect(take(inbox, holder("b", HERE)).messages).toEqual([]);
  expect(taken(begun)).toEqual(["1"]);
  expect(take(inbox, holder("a", HERE)).messages).toEqual([]);
  expect(taken(holder("b", HERE))).toEqual(["1"]);
});

test("a message the session holds is not given again, and its file goes once a resume would find it there", () => {
  left("1", "a", ENDED);
  left("2", "a", ENDED);
  const by = holder("a", HERE, { held: new Set(["1"]) });
  expect(taken(by)).toEqual(["2"]);
  clear(inbox, { ...by, durable: false });
  expect(readdirSync(inbox).length).toBe(2);
  clear(inbox, by);
  expect(readdirSync(inbox).map((name) => name.split("@")[3])).toEqual(["2.json"]);
});

/** A pi that loaded the extension and holds session `a`, with nothing in it, on a clock the test runs. */
function pi({ mode = "tui", isIdle = () => true, heard = () => {} }: { mode?: string; isIdle?: () => boolean; heard?: () => void } = {}) {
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
  } as unknown as ExtensionAPI);
  const ctx = { mode, isIdle, sessionManager: { getSessionId: () => "a", getSessionFile: () => undefined, getEntries: () => [] } };
  const on = (event: string, about: object = {}) => handlers.get(event)!(about, ctx);
  on("session_start");
  closed = () => on("session_shutdown");
  return { on, sent, queued, turnEnds: (outcome: string) => on("turn_end", { outcome, entries: ["another's"] }) as { entries: { content?: string }[]; continue: boolean } | undefined };
}

test("messages that came in a turn go in together at its end, beside what others put there, and the agent goes on", () => {
  const { turnEnds } = pi();
  left("1", "a", HERE);
  left("2", "a", HERE);
  const given = turnEnds("completed")!;
  expect([given.entries.map((entry) => entry.content ?? entry), given.continue]).toEqual([["another's", "1 ended\n\n2 ended"], true]);
  expect(turnEnds("completed")).toBeUndefined(); // though the session never came to hold them: it would go on for ever
});

test.each([[false, true], [true, false]])("a message that came in a turn that failed is given once pi rests, with a turn of its own unless the user stopped it (%p)", (aborted, turn) => {
  const { on, sent, turnEnds } = pi();
  on("agent_start");
  left("1", "a", HERE);
  expect(turnEnds(aborted ? "aborted" : "error")).toBeUndefined();
  on("agent_settled", { aborted });
  expect(sent).toEqual([{ content: "1 ended", turn }]);
});

test("a message that came while pi was at something of its own, as compacting, wakes it once it is idle", () => {
  let idle = false;
  const { sent } = pi({ isIdle: () => idle });
  left("1", "a", HERE);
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
  left("1", "a", HERE);
  on("input", { text: "and lint", source: "interactive" });
  jest.advanceTimersByTime(20_000); // as mx's hooks may take with the prompt before pi has it back
  on("agent_start");
  jest.advanceTimersByTime(60_000);
  expect(sent).toEqual([]);
  on("agent_settled", { aborted: false });
  expect(sent).toEqual([{ content: "1 ended", turn: true }]);
  left("2", "a", HERE);
  on("input", { text: "go", source: "interactive" });
  jest.advanceTimersByTime(30_000);
  expect(sent.length).toBe(2);
});

test("a message that lands between a prompt and its turn starts none, though the inbox tells of it", async () => {
  const { on, sent } = pi();
  jest.advanceTimersByTime(1000); // the inbox is watched
  on("input", { text: "go", source: "interactive" });
  const { promise, resolve: told } = Promise.withResolvers<void>();
  const beside = watch(inbox, () => told());
  left("1", "a", HERE);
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
  left("1", "a", HERE);
  await promise;
  expect(sent).toEqual([{ content: "1 ended", turn: true }]);
});

test("a session left before it was given its message leaves it for whoever resumes it, not for the next one of its process", () => {
  const { on } = pi();
  left("1", "a", ENDED);
  on("session_shutdown");
  expect(take(inbox, holder("b", HERE)).messages).toEqual([]);
  expect(taken(holder("a", HERE))).toEqual(["1"]);
});

test("a pi without a terminal leaves its session's messages where they are", () => {
  const { sent, turnEnds } = pi({ mode: "print" });
  left("1", "a", HERE);
  jest.advanceTimersByTime(5000);
  expect([turnEnds("completed"), sent, readdirSync(inbox).length]).toEqual([undefined, [], 1]);
});
