import { expect, test } from "bun:test";
import { index, NET, row } from "./fixtures.ts";
import { lacks, letGo, merged, NOT_READ, overtaken, visitedAt, withNumbers, shownOf } from "./reading.ts";

const both = (own: object, theirs: object) => merged(NET, index([], own), [["laptop", index([], theirs)]]);

test("one rail holds every host's units, a peer's marked where it does not answer", () => {
  const gone = { at: 5, why: "gone" };
  const whole = merged(NET, index([row("a")]), [["laptop", index([row("b")], { unreachable: gone })]]);
  expect(whole.units.map((u) => [u.unit, u.host, u.unreachable ?? null])).toEqual([["a", "pc", null], ["laptop/b", "laptop", gone]]);
  expect(whole.hosts).toEqual([{ host: "pc", unreachable: null }, { host: "laptop", unreachable: gone }]);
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

test("work set aside that two hosts list is there once, by the one that keeps an act on it as it stands, and what lifelog lists on both is there twice", () => {
  const listed = (sig: string, act = {}) => ({ life: { items: [{ id: "keep:a", source: "keep", title: "a", sig: "s" }, { id: "m", source: "moodle", title: "m" }], failed: [] }, queue: { "life/keep:a": { sig, ...act } } });
  const hosts = (own: object, theirs: object) => both(own, theirs).life.items.map((l) => [l.id, l.host]);
  const twice = [["m", "pc"], ["m", "laptop"]], by = (host: string) => expect.arrayContaining([["keep:a", host], ...twice]);
  for (const [own, theirs, host] of [[{ queue: {} }, { queue: {} }, "pc"], [{ queue: {} }, {}, "laptop"], [{}, {}, "pc"], [listed("before"), {}, "laptop"]] as const) {
    const found = hosts({ ...listed("s"), ...own }, { ...listed("s"), ...theirs });
    expect([found, found.length]).toEqual([by(host), 3]);
  }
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

test("a visit the hub tells of takes the place of this tab's own of that unit, and of nothing else", () => {
  const change = (what: string, unit: string) => ({ what, body: { unit } }), mine = change("visit", "a");
  expect(overtaken([mine, change("visit", "b"), change("dismiss", "a")], "a")).toEqual([mine]);
});
