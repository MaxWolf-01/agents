import { expect, test } from "bun:test";
import { unit } from "./fixtures.ts";
import { connShown, STALE_AGE, STALE_HOLD, staleHosts, turnRuns } from "./sessions.ts";

const peer = (host: string, unreachable: { why?: string; slow?: boolean } = {}) => ({ host, unreachable });

test("the dot beside the hub is slow where any peer answers too slowly, gone where one does not answer, each named with why", () => {
  expect(connShown([])).toEqual({ state: "", title: "" });
  expect(connShown([peer("laptop", { why: "no route" })])).toEqual({ state: "gone", title: "laptop does not answer: no route" });
  expect(connShown([peer("laptop", { why: "laptop is asleep" }), peer("desk", { slow: true })])).toEqual({ state: "slow", title: "laptop is asleep\ndesk answers too slowly" });
});

test("staleHosts says from when a host is once older than 5 s and held past the flash guard, and omits unreachable or fresh hosts", () => {
  const t = 1_700_000_100;
  // Fresh or under 5 s: nothing shown
  const young = staleHosts([{ host: "pc", unreachable: null, stale: { at: t - 3 } }], new Map(), t);
  expect(young.lines).toEqual([]);
  expect(young.nextMs).toBeGreaterThan(2000);
  expect(young.tracked.get("pc")).toBe(t);

  // Older than 5 s, but just turned stale (< STALE_HOLD): held back to avoid flash
  const flash = staleHosts([{ host: "pc", unreachable: null, stale: { at: t - 10 } }], new Map(), t);
  expect(flash.lines).toEqual([]);
  expect(flash.nextMs).toBeGreaterThanOrEqual(STALE_HOLD * 1000);

  // Past both STALE_AGE and STALE_HOLD: shows host and clock time
  const old = staleHosts([{ host: "pc", unreachable: null, stale: { at: t - 10 } }], flash.tracked, t + STALE_HOLD);
  expect(old.lines).toHaveLength(1);
  expect(old.lines[0]).toMatch(/^pc: as read at .*\d\d:\d\d$/);
  expect(old.nextMs).toBe(Infinity);

  // Never read yet (stale.at === null) past STALE_AGE: says reading <host>
  const first = staleHosts([{ host: "laptop", unreachable: null, stale: { at: null } }], new Map(), t);
  expect(first.lines).toEqual([]);
  const reading = staleHosts([{ host: "laptop", unreachable: null, stale: { at: null } }], first.tracked, t + STALE_AGE + 1);
  expect(reading.lines).toEqual(["reading laptop"]);

  // Unreachable and fresh hosts are omitted and dropped from tracked
  const cleared = staleHosts([
    { host: "pc", unreachable: null, stale: null },
    { host: "laptop", unreachable: { at: t - 20, why: "gone" }, stale: { at: t - 20 } },
  ], new Map([["pc", t], ["laptop", t]]), t + 10);
  expect(cleared.lines).toEqual([]);
  expect(cleared.tracked.size).toBe(0);
  expect(cleared.nextMs).toBe(Infinity);
});

test("a turn runs while the session works or is blocked in its terminal, and where its host does not answer nobody knows", () => {
  expect(["busy", "waiting", "idle", "ended"].map((state) => turnRuns(unit("a", { state })))).toEqual([true, true, false, false]);
  expect(turnRuns(unit("a", { state: "busy", unreachable: { at: 0, why: "no route" } }))).toBeNull();
});
