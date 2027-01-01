import { expect, test } from "bun:test";
import { alongTo, boardOpens, arrival, changedBy, forPages, nextToLoad, reloadsIn, toldBy, wouldLose, type Holds } from "./events.ts";
import { NET } from "./fixtures.ts";

const page = (group = "a", tab: string | null = null) => ({ group, tab });
const seen = { current: "a", was: "a", title: "plan", of: "Import", own: false, inLayout: false, phone: false };
const agent = { type: "added", by: "agent" }, user = { type: "added", by: "user" };

test("a page an agent opens in your unit comes to the front, marked, and takes no keyboard; in another it is only said", () => {
  expect(arrival(agent, page(), seen)).toEqual({ front: true, focus: false, reload: false, marked: true, note: "Import opened plan" });
  expect(arrival(agent, page("b"), seen)).toEqual({ front: false, focus: false, reload: false, marked: false, note: "Import opened plan (new there)" });
  expect(arrival(agent, page("a", "refuses"), seen).note).toBe("Import opened plan, which refuses to be framed and is listed on its session page");
});
test("a page an agent opened before you came to its unit stays behind the one you have there", () => {
  expect(arrival(agent, page(), { ...seen, was: "b" })).toMatchObject({ front: false, focus: false, marked: false });
  expect(arrival(user, page(), { ...seen, was: "b" })).toMatchObject({ front: true, focus: true });
});
test("a page an agent opens again is loaded anew, unless its frame is new", () => {
  const again = { type: "reopened", by: "agent" };
  expect([arrival(again, page(), { ...seen, inLayout: true }).reload, arrival(again, page(), seen).reload, arrival({ ...again, by: "user" }, page(), { ...seen, inLayout: true }).reload]).toEqual([true, false, false]);
});
test("a page you open has the keyboard, but one this tab opened itself, which may have given it away since, and on the phone", () => {
  expect(arrival(user, page("b"), seen)).toEqual({ front: true, focus: true, reload: false, marked: false, note: "you opened plan" });
  expect([arrival(user, page(), { ...seen, own: true }), arrival(user, page(), { ...seen, phone: true })]).toMatchObject([{ front: false, focus: false }, { front: true, focus: false }]);
});

test("a peer's event is keyed and addressed as this tab has that host's units", () => {
  expect(toldBy(NET, "laptop", { type: "added", unit: "u", units: ["u", "v"], url: "/f/a.html", id: "p" }))
    .toEqual({ type: "added", unit: "laptop/u", units: ["laptop/u", "laptop/v"], url: "/h/laptop/f/a.html", id: "p" });
  expect(toldBy(NET, "laptop", { type: "handed-off", unit: "u", to: "v" })).toEqual({ type: "handed-off", unit: "laptop/u", to: "laptop/v" });
  expect(toldBy(NET, "laptop", { type: "disk" })).toEqual({ type: "disk" });
});
test("a kept hand-off carried out takes you along from its session, though that has no unit any more, and from nowhere else", () => {
  const ev = { type: "handed-off", unit: "u", to: "v" };
  expect([alongTo(ev, "u", null), alongTo(ev, null, "u"), alongTo(ev, "w", "u"), alongTo(ev, null, null), alongTo({ type: "disk" }, "u", null)]).toEqual(["v", "v", null, null, null]);
});
test("an event names the units to read again, by its list or by the page it is of", () => {
  expect([changedBy({ type: "disk", units: ["u", "v"] }), changedBy({ type: "close", unit: "u" }), changedBy({ type: "sessions", unit: "u" }), changedBy({ type: "disk" })]).toEqual([["u", "v"], ["u"], [], []]);
});

test("a tab reloads for new code once that loses no words kept nowhere else, no change unanswered and no frame's", () => {
  const none: Holds = { search: "", reply: "", answers: [undefined, " "], form: { open: false, prompt: " " }, starts: [], changes: [{ answered: 1, unsent: false }], frames: false };
  expect(wouldLose({ ...none, starts: [{ error: "refused", prompt: "words", kept: "its draft" }, { error: "refused", prompt: "" }] })).toBe(false);
  const held: Partial<Holds>[] = [{ search: "x" }, { reply: "x" }, { answers: ["x"] }, { form: { open: true, prompt: "" } }, { form: { open: false, prompt: "x" } }, { starts: [{ error: null, prompt: "" }] },
    { starts: [{ error: "refused", prompt: "words" }] }, { changes: [{ answered: null, unsent: false }] }, { changes: [{ answered: 1, unsent: true }] }, { frames: true }];
  expect(held.map((h) => wouldLose({ ...none, ...h }))).toEqual(held.map(() => true));
});

test("a tab that would show itself bare reloads for new code once out of sight, or 10 minutes after it was last touched; any other at once", () => {
  const bare = { pictured: false, hidden: false, untouched: 0 };
  expect([reloadsIn(bare), reloadsIn({ ...bare, untouched: 599_000 }), reloadsIn({ ...bare, untouched: 600_000 }), reloadsIn({ ...bare, untouched: 9_000_000 })]).toEqual([600_000, 1000, 0, 0]);
  expect([reloadsIn({ ...bare, hidden: true }), reloadsIn({ ...bare, pictured: true })]).toEqual([0, 0]);
});

test("frames out of sight load one at a time, this hub's before any peer's, and a peer's while it answers", () => {
  const of = (f: string) => ({ peer: f.includes("/") ? f.split("/")[0]! : null, unreachable: f.startsWith("down/") });
  expect(nextToLoad(["laptop/a", "b"], [], of)).toBe("b");
  expect(nextToLoad(["laptop/a", "b"], ["c"], of)).toBeNull();
  expect(nextToLoad(["laptop/a", "down/b", "nas/c"], ["laptop/d"], of)).toBe("nas/c");
  expect(nextToLoad(["down/b"], [], of)).toBeNull();
});

test("a board an agent hands the hub opens over the tab, but a hidden account's, and one you opened is there already", () => {
  expect([boardOpens({ type: "board", by: "agent" }, false), boardOpens({ type: "board", by: "agent" }, true), boardOpens({ type: "board", by: "user" }, false)]).toEqual([true, false, false]);
});

test("what the hub tells of a page or the landscape or of its list put away is not for the tab, a board or a page added is", () => {
  expect(["page", "landscape", "landscape-view", "drain", "queue-away", "board", "added"].map((type) => forPages({ type }))).toEqual([true, true, true, true, true, false, false]);
});
