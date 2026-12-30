import { expect, test } from "bun:test";
import { index, NET, row } from "./fixtures.ts";
import { freshened, freshDraws, lacks, letGo, merged, NOT_READ, overtaken, overtakenClose, readingRetry, settledBy, shownOf, unreadHost, visitedAt, withNumbers } from "./reading.ts";

const both = (own: object, theirs: object) => merged(NET, index([], own), [["laptop", index([], theirs)]]);

test("one rail holds every host's units, a peer's marked where it does not answer", () => {
  const gone = { at: 5, why: "gone" };
  const whole = merged(NET, index([row("a")]), [["laptop", index([row("b")], { unreachable: gone })]]);
  expect(whole.units.map((u) => [u.unit, u.host, u.unreachable ?? null])).toEqual([["a", "pc", null], ["laptop/b", "laptop", gone]]);
  expect(whole.hosts).toEqual([{ host: "pc", unreachable: null, stale: null, read_at: null }, { host: "laptop", unreachable: gone, stale: null, read_at: null }]);
  expect(merged(NET, index([]), [["laptop", NOT_READ]]).hosts[1]?.unreachable?.why).toBe("not read yet");
});

test("an account two hosts count shows the usage read last, whichever host read it", () => {
  const at = (n: number) => ({ usage: [{ account: "x", at: n }] });
  expect([both(at(1), at(2)).usage[0]!.at, both(at(2), at(1)).usage[0]!.at, both(at(1), {}).usage[0]!.at]).toEqual([2, 2, 1]);
});
test("an account another host alone counts shows too, though its limits were never read", () => {
  expect(both({ usage: [{ account: "x", at: 1 }] }, { usage: [{ account: "y" }] }).usage.map((a) => a.account)).toEqual(["x", "y"]);
});

test("of two quota spenders the newer shows, and of two counts of the hours the widest, then the newer", () => {
  expect([both({ spender: { at: "1" } }, { spender: { at: "2" } }).spender?.at, both({ spender: { at: "3" } }, {}).spender?.at, both({}, {}).spender]).toEqual(["2", "3", null]);
  const hours = (read: number, at: number) => ({ agent_hours: { at, read: Array(read).fill("home") } });
  expect([both(hours(2, 1), hours(1, 9)), both(hours(1, 1), hours(1, 2)), both(hours(1, 2), hours(1, 1))].map((w) => w.agent_hours?.host))
    .toEqual(["pc", "laptop", "pc"]);
});

test("the ranking is that of the one host that ranks, while it answers", () => {
  const ranking = { on: true, running: false, last: 1, next: 2, every: 3 };
  expect([both({}, { ranking }).ranking, both({ ranking: null }, { ranking, unreachable: { at: 1 } }).ranking]).toEqual([{ ...ranking, host: "laptop" }, null]);
});

test("the hosts that record no session that closes unexpectedly are named, one that does not answer aside", () => {
  expect([both({ kills_missed: true }, { kills_missed: true }), both({ kills_missed: false }, { kills_missed: true, unreachable: { at: 1 } })].map((w) => w.killsMissed)).toEqual([["pc", "laptop"], []]);
});

test("a read lets go the details of the units out of the layout, but for a hidden account's, whose pages are back as you show it", () => {
  const units = [row("shown"), row("out"), row("hidden", { account: "/work" }), row("loose", { account: null })];
  expect(letGo(["shown", "out", "hidden", "loose", "gone"], ["shown"], units, new Set(["/work"]))).toEqual(["out", "loose", "gone"]);
});

test("a queue's mark is known by its item's host, a life item names its host, and a judgment holds on every host", () => {
  const w = both({ queue: { "s/Q1": { at: 1 } }, judged: { items: { "t/A1": { urgent: 2, important: 1 } }, failed: "unreadable" } }, { queue: { "s/Q1": { at: 3 } }, life: { items: [{ id: "l", source: "moodle", title: "L" }], failed: [{ source: "lifelog", why: "gone" }] } });
  expect([w.queue, w.life, w.judged, w.judgedFailed]).toEqual([{ "pc\u0000s/Q1": { at: 1 }, "laptop\u0000s/Q1": { at: 3 } },
    { items: [{ id: "l", source: "moodle", title: "L", host: "laptop" }], failed: [{ source: "lifelog", why: "gone" }] }, { "t/A1": { urgent: 2, important: 1 } }, ["unreadable"]]);
});

test("what a tracker holds names the host that read it, and what no host could read is kept", () => {
  const item = { id: "ticket/alpha:x", kind: "ticket" as const }, failed = [{ source: "beta", why: "gone" }];
  expect(both({ tracked: { items: [item], failed: [] } }, { tracked: { items: [item], failed } }).tracked as unknown).toEqual({ items: [{ ...item, host: "pc" }, { ...item, host: "laptop" }], failed });
  expect(both({}, {}).tracked).toEqual({ items: [], failed: [] });
});

test("numbers told are laid over the rows they name and leave the rest", () => {
  const told = withNumbers(index([row("a"), row("b")], { accounts: { x: "one" }, spender: { at: "1" } }), { usage: [{ account: "x", at: 9, limits: [] }], accounts: { y: "two" }, rows: { b: { last: 7 } } });
  expect([told.units.map((u) => u.last), told.usage[0]!.at, told.accounts, told.spender]).toEqual([[0, 7], 9, { x: "one", y: "two" }, null]);
});

test("a visit clears what was new before it: opens until then and the unseen record, never an open question", () => {
  expect(visitedAt({ agent_opened_at: [1, 5], needs_you: { questions: 1, todos: 0, unseen: true } }, 3))
    .toEqual({ visited: 3, agent_opened_at: [5], needs_you: { questions: 1, todos: 0, unseen: false } });
  expect(visitedAt({ agent_opened_at: [], needs_you: { questions: 0, todos: 0, unseen: true } }, 3).needs_you).toBeNull();
});

test("the tab shows nothing of a hidden account's units, each other one with its details and its pages keyed by it", () => {
  const read = merged(NET, index([row("a"), row("b", { account: "/work" }), row("loose", { account: null })]), []);
  const page = { id: "m1", title: "sketch" }, details = new Map([["a", { host: "pc", members: [page], pages: [] }], ["b", { host: "pc", members: [page] }]]) as any;
  const shown = shownOf(read, details, { hidden: new Set(["/work"]) });
  expect([shown.units.map((u) => u.unit), shown.members.map((m) => [m.id, m.mid, m.group])]).toEqual([["a", "loose"], [["a~m1", "m1", "a"]]]);
});

test("a session gone to from the search that no unit holds is shown while it is sought", () => {
  const details = new Map([["quiet", { ...row("quiet", { state: "ended" }), host: "pc", members: [] }]]) as any, read = merged(NET, index([row("a")]), []);
  const units = (sought: string | null) => shownOf(read, details, { hidden: new Set(), sought }).units.map((u) => [u.unit, u.found]);
  expect([units("quiet"), units(null)]).toEqual([[["a", undefined], ["quiet", true]], [["a", undefined]]]);
});

test("a unit's details are read again when the index names others, when a hub that names none says they changed, and once its host answers", () => {
  const seen = { indexed: 5, named: false };
  expect([lacks({ digest: "x" }, undefined, seen), lacks({ digest: "x" }, { digest: "w" }, seen), lacks({ digest: "x" }, { digest: "x", unreachable: {} }, seen),
    lacks({} as any, {}, { ...seen, named: true })]).toEqual([true, true, true, true]);
  expect([lacks({ digest: "x" }, { digest: "x" }, { ...seen, named: true }), lacks({} as any, {}, seen), lacks({ digest: "x", unreachable: { at: 1, why: "" } }, { digest: "x", unreachable: {} }, seen),
    lacks({ digest: "x" }, undefined, { ...seen, asked: 6 }), lacks(undefined, undefined, seen)]).toEqual([false, false, false, false, false]);
});

test("a visit the hub tells of takes the place of this tab's own of that unit on an older hub, and waits for read_at on a newer one", () => {
  const change = (what: string, unit: string, id?: string) => ({ what, body: { unit, ...(id && { id }) } }), mine = change("visit", "a");
  expect(overtaken([mine, change("visit", "b"), change("dismiss", "a")], "a")).toEqual([mine]);
  expect(overtaken([mine], "a", { read_at: 100 })).toEqual([]);
  const closed = change("close", "a", "m1");
  expect(overtakenClose([closed, change("close", "a", "m2"), change("close", "b", "m1")], "a", "m1")).toEqual([closed]);
});

test("a fresh event updates read_at (including after a clock step back) and stale", () => {
  const cur = index([row("a")], { read_at: 100, stale: { at: 100 } });
  expect(freshened(cur, { read_at: 105 })).toEqual({ ...cur, read_at: 105, stale: null });
  expect(freshened(cur, { read_at: 90 })).toEqual({ ...cur, read_at: 90, stale: null });
  expect(freshened(cur, { read_at: 105, stale: { at: 102 } })).toEqual({ ...cur, read_at: 105, stale: { at: 102 } });
  expect(freshened(cur, {})).toEqual({ ...cur, read_at: 100, stale: null });
});

test("a local change stays laid over stale reads until read_at reaches its hub time, or until refused", () => {
  const p = (over: object = {}) => ({ body: { unit: "a" }, answered: 10, at: 100, refused: false, unsent: false, ...over });
  expect(settledBy(p(), null, index([], { read_at: 99 }))).toBe(false);
  expect(settledBy(p(), null, index([], { read_at: 99, stale: { at: 99 } }))).toBe(false);
  expect(settledBy(p(), null, index([], { read_at: 100 }))).toBe(true);
  expect(settledBy(p(), null, index([], { read_at: 105, stale: { at: 105 } }))).toBe(true);
  expect(settledBy(p(), null, index([], { read_at: 105, unreachable: { at: 105 } }))).toBe(false);
  expect(settledBy(p({ refused: true }), null, index([], { read_at: 50 }))).toBe(true);
  expect(settledBy(p({ unsent: true }), null, index([], { read_at: 200 }))).toBe(false);
  expect(settledBy(p({ answered: null }), null, index([], { read_at: 200 }))).toBe(false);
  expect(settledBy(p(), "laptop", index([], { read_at: 200 }))).toBe(false);
  expect(settledBy(p({ body: { unit: "laptop/a" } }), "laptop", index([], { read_at: 100 }))).toBe(true);
  // Older hub without `at`: waits for a fresh read started after answered
  expect(settledBy(p({ at: null }), null, index([], { stale: { at: 90 } }), 20)).toBe(false);
  expect(settledBy(p({ at: null }), null, index([]), 20)).toBe(true);
  expect(settledBy(p({ at: null }), null, index([]), 5)).toBe(false);
});

test("unreadHost marks unreachable hosts and hosts never read yet, never answering stale ones", () => {
  expect(unreadHost({ unreachable: { at: 1 }, stale: null })).toBe(true);
  expect(unreadHost({ unreachable: null, stale: { at: null } })).toBe(true);
  expect(unreadHost({ unreachable: null, stale: { at: 100 } })).toBe(false);
  expect(unreadHost({ unreachable: null, stale: null })).toBe(false);
});

test("readingRetry returns only the reading units and search hit belonging to the host that caught up", () => {
  const units = new Set(["a", "laptop/b", "c"]);
  expect(readingRetry(units, { host: "pc" }, "pc", NET)).toEqual({ units: ["a", "c"], found: true });
  expect(readingRetry(units, { host: "pc" }, "laptop", NET)).toEqual({ units: ["laptop/b"], found: false });
  expect(readingRetry(units, null, "laptop", NET)).toEqual({ units: ["laptop/b"], found: false });
});

test("freshDraws skips a redraw when fresh only settles visits already laid over, and draws on unread flip, start landing, or other settled changes", () => {
  expect(freshDraws([], false, false, false)).toBe(false);
  expect(freshDraws([{ what: "visit", refused: false }], false, false, false)).toBe(false);
  expect(freshDraws([{ what: "visit", refused: true }], false, false, false)).toBe(true);
  expect(freshDraws([{ what: "pin", refused: false }], false, false, false)).toBe(true);
  expect(freshDraws([], true, false, false)).toBe(true);
  expect(freshDraws([], false, false, true)).toBe(true);
});
