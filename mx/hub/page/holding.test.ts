import { expect, test } from "bun:test";
import { unit } from "./fixtures.ts";
import { HELD, held } from "./holding.ts";

const none = () => false;
/** `n` running sessions, the first of them visited last. */
const running = (n: number) => Array.from({ length: n }, (_, i) => unit(`s${i}`, { number: i + 1, visited: 1000 - i }));

test("a tab holds every session while they are few, and as many of a hundred as of a thousand", () => {
  expect(held(running(5), null, new Set(), none).size).toBe(5);
  expect([held(running(100), "s50", new Set(), none).size, held(running(1000), "s50", new Set(), none).size]).toEqual([HELD, HELD]);
});

test("it holds the one you are in, numbered or not, and the ones you were in last", () => {
  const ended = unit("ended", { state: "ended" });
  const got = held([...running(100), ended], "ended", new Set(), none);
  expect(got.has("ended")).toBe(true);
  expect(["s0", "s1", "s2", "s3", "s4", "s5"].every((U) => got.has(U))).toBe(true);
  expect(held([...running(3), ended], null, new Set(), none).has("ended")).toBe(false);
});

test("what waits on you is held, the one that waits longest first, beside the ones you were in last", () => {
  const waiting = { needs_you: { questions: 1, todos: 0, unseen: false } };
  const units = running(100).map((u, i) => (i >= 50 ? { ...u, ...waiting, last: 200 - i } : u));
  expect([...held(units, null, new Set(), none)].sort()).toEqual(["s0", "s1", "s2", "s3", "s4", "s5", "s94", "s95", "s96", "s97", "s98", "s99"]);
  const asks = running(100).map((u, i) => (i === 70 ? { ...u, state: "waiting" } : i === 71 ? { ...u, agent_opened_at: [2000] } : u));
  expect([held(asks, null, new Set(), none).has("s70"), held(asks, null, new Set(), none).has("s71")]).toEqual([true, true]);
});

test("a session held whose page holds something of yours stays beside the others, however many do, until it ends", () => {
  const units = running(100), typed = new Set(units.slice(40, 60).map((u) => u.unit)), keeps = (U: string) => typed.has(U);
  const got = held(units, null, typed, keeps);
  expect([...typed].every((U) => got.has(U))).toBe(true);
  expect(got.size).toBe(HELD + typed.size);
  expect(held(units, null, new Set(["s40"]), keeps).size).toBe(HELD + 1);
  expect(held(units.map((u) => (u.unit === "s40" ? { ...u, number: null } : u)), null, typed, keeps).has("s40")).toBe(false);
});
test("a page is asked what it holds only as its session is about to go", () => {
  const asked: string[] = [], units = running(13);
  held(units, null, new Set(units.map((u) => u.unit)), (U) => { asked.push(U); return false; });
  expect(asked).toEqual(["s12"]);
});
