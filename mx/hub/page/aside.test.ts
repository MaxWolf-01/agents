import { expect, test } from "bun:test";
import { asideKey, asideSaid, broughtBack, listKey, type Armed } from "./aside.ts";
import { unit } from "./fixtures.ts";
import type { Placed } from "./rail.ts";

const key = (u: Partial<Placed>, armed: Armed = null, clock = 0) => asideKey([unit("a", u)], "a", armed, clock);
const list = (u: Partial<Placed>) => listKey([unit("a", u)], "a");

test("ctrl+alt+d sets the unit you are in aside, an ended one too, and again brings it back", () => {
  expect([key({}), key({ state: "ended" }), key({ dismissed: true })]).toEqual([{ aside: "a" }, { aside: "a" }, { back: "a" }]);
});

test("...resuming a session that was closed, as the arrow on its row does", () => {
  const closed = { dismissed: true, state: "ended" };
  expect([key(closed), broughtBack(unit("a", closed)), key({ ...closed, released: { to: "laptop", at: 1 } })]).toEqual([{ resume: "a" }, { resume: "a" }, { back: "a" }]);
});

test("one left running is closed by a second press within the few seconds, and brought back by a later one", () => {
  const armed = { unit: "a", until: 5000 };
  expect([key({ dismissed: true }, armed, 4500), key({ dismissed: true }, armed, 5500), key({ dismissed: true }, { ...armed, unit: "b" }, 4500)]).toEqual([{ close: "a" }, { back: "a" }, { back: "a" }]);
});

test("nothing is set aside or brought back where it cannot be, and says why", () => {
  expect([asideKey([], null, null, 0), key({ session: null }), key({ unreachable: { at: null } }), key({ unreachable: { at: null }, dismissed: true })].map((a) => "note" in a && a.note)).toEqual([
    "you are in no orchestrator", "a cannot be set aside: it has no session", "a cannot be set aside: its host does not answer", "a cannot be brought back: its host does not answer"]);
});

test("ctrl+alt+shift+d takes a unit set aside off the list and puts it back on, and one not set aside nowhere", () => {
  expect([list({ dismissed: true }), list({ dismissed: true, unlisted: true }), list({}), listKey([], null)]).toEqual([{ list: "a", listed: false }, { list: "a", listed: true },
    { note: "a is not set aside; ctrl+alt+d sets it aside" }, { note: "you are in no orchestrator" }]);
});

test("one at work is left running, the log and its box saying what still runs and how to close it anyway", () => {
  const text = "not closed: its turn still runs; ctrl+alt+d again to close it anyway";
  expect(asideSaid("A", { runs: ["its turn"] })).toEqual({ note: `A set aside, ${text}`, armed: true, over: { text: `set aside, ${text}`, refused: true } });
  expect(asideSaid("A", { runs: ["its turn", "job make"] }).note).toContain("its turn, job make still run;");
});

test("a close says which panes went and what outlives it; the second press says so over the box as well", () => {
  const closed = { closed: ["%1", "%2"], left: ["make"], jobs_unread: "no job" };
  expect(asideSaid("A", closed)).toEqual({ armed: false, over: null, note: "A set aside, closed (tmux panes %1, %2); job make still runs in its own tmux session; "
    + "its jobs could not be read, so others may still run: no job; ctrl+alt+d in it resumes it, as the arrow on its row does" });
  expect(asideSaid("A", { error: "the session runs in no tmux pane" }, true).over).toEqual({ text: "set aside, not closed: the session runs in no tmux pane", refused: true });
  expect(asideSaid("A", {}).note).toBe("A set aside");
});
