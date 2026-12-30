import { expect, test } from "bun:test";
import { unit } from "./fixtures.ts";
import { connShown, turnRuns } from "./sessions.ts";

const peer = (host: string, unreachable: { why?: string; slow?: boolean } = {}) => ({ host, unreachable });

test("the dot beside the hub is slow where any peer answers too slowly, gone where one does not answer, each named with why", () => {
  expect(connShown([])).toEqual({ state: "", title: "" });
  expect(connShown([peer("laptop", { why: "no route" })])).toEqual({ state: "gone", title: "laptop does not answer: no route" });
  expect(connShown([peer("laptop", { why: "laptop is asleep" }), peer("desk", { slow: true })])).toEqual({ state: "slow", title: "laptop is asleep\ndesk answers too slowly" });
});

test("a turn runs while the session works or is blocked in its terminal, and where its host does not answer nobody knows", () => {
  expect(["busy", "waiting", "idle", "ended"].map((state) => turnRuns(unit("a", { state })))).toEqual([true, true, false, false]);
  expect(turnRuns(unit("a", { state: "busy", unreachable: { at: 0, why: "no route" } }))).toBeNull();
});
