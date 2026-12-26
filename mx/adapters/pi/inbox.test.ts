// Whose a message in the inbox is, when its file goes, and what a pi session is given at the end of a turn; `job.full.ts`
// has the real pi. Run: make test TESTS=mx/adapters/pi/inbox.test.ts
import { afterEach, beforeEach, expect, test } from "bun:test";
import { mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { began, type Holder, readsInbox, take } from "./inbox.ts";

const HERE = { pid: String(process.pid), began: began(process.pid)! };
const ENDED = { pid: String(2 ** 22 + 1), began: "7" }; // past the highest pid Linux gives
const ALSO_ENDED = { ...ENDED, began: "8" };

let state: string;
let inbox: string;
const before = process.env.XDG_STATE_HOME;
beforeEach(() => {
  state = mkdtempSync(path.join(tmpdir(), "pi-inbox-"));
  inbox = path.join(state, "mx/pi-inbox");
  mkdirSync(inbox, { recursive: true });
  process.env.XDG_STATE_HOME = state;
});
afterEach(() => {
  if (before === undefined) delete process.env.XDG_STATE_HOME;
  else process.env.XDG_STATE_HOME = before;
  rmSync(state, { recursive: true });
});

/** Leaves a message as `pi_send.py` does, for `session` in a process. */
function left(id: string, session: string, { pid, began }: { pid: string; began: string }) {
  writeFileSync(path.join(inbox, `${session}@${pid}@${began}@${id}.json`), JSON.stringify({ id, from: "job build", to: [session], subject: "", body: `${id} ended` }));
}
const holder = (session: string, at: { pid: string; began: string }, more: Partial<Holder> = {}): Holder => ({ session, ...at, durable: true, holds: () => false, ...more });
const taken = (by: Holder) => take(inbox, by).messages.map(({ id }) => id);

test("a message is for the process it was sent to, whatever session that holds by now, and for no other while it runs", () => {
  left("1", "a", HERE);
  expect(take(inbox, holder("a", ENDED))).toEqual({ messages: [], later: true });
  expect(taken(holder("b", HERE))).toEqual(["1"]);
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
  const holds = (id: string) => id === "1";
  expect(taken(holder("a", HERE, { holds, durable: false }))).toEqual(["2"]);
  expect(readdirSync(inbox).length).toBe(2);
  expect(taken(holder("a", HERE, { holds }))).toEqual(["2"]);
  expect(readdirSync(inbox).length).toBe(1);
});

/** A pi in its TUI that loaded the extension, and holds session `a` with nothing in it. */
function pi() {
  const handlers = new Map<string, (event: object, ctx: object) => unknown>();
  const sent: { content: string; turn: boolean }[] = [];
  readsInbox({
    on: (event: string, handler: never) => handlers.set(event, handler),
    sendMessage: ({ content }: { content: string }, { triggerTurn }: { triggerTurn: boolean }) => sent.push({ content, turn: triggerTurn }),
  } as unknown as ExtensionAPI);
  const ctx = { mode: "tui", isIdle: () => true, sessionManager: { getSessionId: () => "a", getSessionFile: () => undefined, getEntries: () => [] } };
  const on = (event: string, about: object = {}) => handlers.get(event)!(about, ctx);
  on("session_start");
  on("agent_start");
  return { on, sent, turnEnds: (outcome: string) => on("turn_end", { outcome, entries: ["another's"] }) as { entries: { content?: string }[]; continue: boolean } | undefined };
}

test("messages that came in a turn go in together at its end, beside what others put there, and the agent goes on", () => {
  const { on, turnEnds } = pi();
  left("1", "a", HERE);
  left("2", "a", HERE);
  const given = turnEnds("completed")!;
  expect([given.entries.map((entry) => entry.content ?? entry), given.continue]).toEqual([["another's", "1 ended\n\n2 ended"], true]);
  expect(turnEnds("completed")).toBeUndefined(); // though the session never came to hold them: it would go on for ever
  on("session_shutdown");
});

test.each([[false, true], [true, false]])("a message that came in a turn that failed is given once pi rests, with a turn of its own unless the user stopped it (%p)", (aborted, turn) => {
  const { on, sent, turnEnds } = pi();
  left("1", "a", HERE);
  expect(turnEnds(aborted ? "aborted" : "error")).toBeUndefined();
  on("agent_settled", { aborted });
  expect(sent).toEqual([{ content: "1 ended", turn }]);
  on("session_shutdown");
});
