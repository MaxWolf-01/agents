import { expect, test } from "bun:test";
import { unit } from "./fixtures.ts";
import { freePlace, needs, oldestNews, ordered, stepped, VIEW, viewChanged, viewFrom, type Placed, type View } from "./rail.ts";

const numbers = (units: Placed[], view: Partial<View> = {}) => ordered(units, { ...VIEW, ...view }).filter((u) => u.number).map((u) => [u.unit, u.number]);
const order = (units: Placed[], view: Partial<View> = {}) => numbers(units, view).map(([key]) => key);
const pin = (place: number, at = 0) => ({ pinned: { place, at } });
const a = unit("a", { started: 1, last: 10, prompted: 30 }), b = unit("b", { started: 2, last: 30, prompted: 10 }), c = unit("c", { started: 3, last: 20, prompted: 20 });

test("the list is as the hub first saw it, whatever its turns and what needs you", () => {
  expect(numbers([c, { ...b, needs_you: { questions: 1, todos: 0, unseen: true } }, a])).toEqual([["a", 1], ["b", 2], ["c", 3]]);
});

test("a session waiting in its terminal or on a job's prompt rises, and goes back once it no longer waits", () => {
  expect(order([a, b, { ...c, state: "waiting" }])).toEqual(["c", "a", "b"]);
  expect(order([a, { ...b, tty_job: { job: "j", command: "sudo", at: 0 } }, c])).toEqual(["b", "a", "c"]);
});

test("the view sorts by the last turn or the last prompt, the sessions at work on top of either", () => {
  expect(order([a, b, c], { sort: "activity" })).toEqual(["b", "c", "a"]);
  expect(order([a, b, c], { sort: "prompted" })).toEqual(["a", "c", "b"]);
  expect(order([{ ...a, state: "busy" }, b, c], { sort: "activity", working: true })).toEqual(["a", "b", "c"]);
});

test("grouped by project or by host, each group's sessions stand together; ungrouped, they do not", () => {
  const units = [a, { ...b, project: "zeta", host: "laptop" }, { ...c, host: "laptop" }];
  expect([order(units), order(units, { group: "host" }), order(units, { group: "" })]).toEqual([["a", "c", "b"], ["b", "c", "a"], ["a", "b", "c"]]);
});

test("a project or a host left out of the view has no numbers, but for what is pinned", () => {
  expect(order([a, { ...b, project: "beta" }, { ...c, ...pin(1) }], { hidden: ["project:alpha"] })).toEqual(["c", "b"]);
  expect(order([a, { ...b, host: "laptop" }], { hidden: ["host:laptop"] })).toEqual(["a"]);
});

test("a pin puts a unit on top by its place, the rest numbered on from the highest", () => {
  expect(numbers([a, b, { ...c, ...pin(1) }])).toEqual([["c", 1], ["a", 2], ["b", 3]]);
  expect(numbers([a, { ...b, ...pin(4) }, { ...c, ...pin(2) }])).toEqual([["c", 2], ["b", 4], ["a", 5]]);
});

test("a place two hosts' units hold is the latest pin's, the other back in the list", () => {
  expect(ordered([{ ...a, ...pin(1, 5) }, { ...b, ...pin(1, 9) }], VIEW).map((u) => [u.unit, u.number, u.place])).toEqual([["b", 1, 1], ["a", 2, null]]);
});

test("ended, set aside, unreachable and session-less units have no number; a pin outlives its session's end alone", () => {
  const out = { ended: { state: "ended" }, aside: { dismissed: true }, unreachable: { unreachable: { at: null } }, loose: { session: null } };
  for (const over of Object.values(out)) expect(order([a, { ...b, ...over }])).toEqual(["a"]);
  expect(Object.entries(out).filter(([, over]) => order([{ ...b, ...over, ...pin(1) }]).length).map(([why]) => why)).toEqual(["ended"]);
});

test("what has no number comes last turn first, those set aside by when they were last used", () => {
  const ended = [a, b, c].map((u) => ({ ...u, state: "ended" }));
  expect(ordered(ended, VIEW).map((u) => u.unit)).toEqual(["b", "c", "a"]);
  expect(ordered([{ ...a, last: 1, prompted: 50, dismissed: true }, { ...b, dismissed: true }], VIEW).map((u) => u.unit)).toEqual(["a", "b"]);
});

test("ordering changes no unit it is given and does not depend on the order it is given them in", () => {
  const given = [{ ...c, ...pin(2) }, b, a, unit("d", { state: "ended" })], copy = structuredClone(given);
  expect(ordered(given, VIEW)).toEqual(ordered([...given].reverse(), VIEW));
  expect(given).toEqual(copy);
});

test("the keys step through the numbers and wrap; from outside them they enter at the near end", () => {
  const units = ordered([a, b, c], VIEW), to = (from: string | null, step: 1 | -1) => stepped(units, from, step)?.unit;
  expect([to("a", 1), to("c", 1), to("a", -1), to(null, 1), to(null, -1), stepped([], null, 1)?.unit]).toEqual(["b", "a", "c", "a", "c", undefined]);
});

test("the next unit with something new is the one waiting longest, never yours, an ended one or one you have seen", () => {
  const units = [{ ...a, agent_opened_at: [9] }, { ...b, agent_opened_at: [12, 7] }, { ...c, agent_opened_at: [3], visited: 3 }, unit("d", { state: "ended", agent_opened_at: [1] })];
  expect([oldestNews(units, null)?.unit, oldestNews(units, "b")?.unit, oldestNews([c], null)]).toEqual(["b", "a", null]);
});

test("an idle session says why it needs you, the unseen record left out for the unit you are in", () => {
  const u = { ...a, needs_you: { questions: 1, todos: 2, unseen: true } };
  expect(needs(u, null)).toEqual(["1 open question", "2 to-dos", "a turn record you have not seen"]);
  expect(needs(u, "a")).toEqual(["1 open question", "2 to-dos"]);
  expect([needs({ ...a, needs_you: { questions: 0, todos: 0, unseen: true } }, "a"), needs(a, null)]).toEqual([null, null]);
});

test("the pin on a row takes the first free place of the five", () => {
  expect([freePlace([]), freePlace([1, 2, 4].map((p) => unit(`u${p}`, { place: p }))), freePlace([1, 2, 3, 4, 5].map((p) => unit(`u${p}`, { place: p })))]).toEqual([1, 3, null]);
});

test("a browser profile's view is kept over the default, one it cannot read is the default", () => {
  expect([viewFrom('{"sort":"prompted"}').sort, viewFrom(null), viewFrom("{")]).toEqual(["prompted", VIEW, VIEW]);
  expect([viewChanged(VIEW), viewChanged({ ...VIEW, hidden: ["host:pc"] })]).toEqual([false, true]);
});
