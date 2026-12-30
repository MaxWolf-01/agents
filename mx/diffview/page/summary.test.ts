import { expect, test } from "bun:test";
import { arrived, rewrite, slotOf } from "./summary.ts";

const page = { lensed: false, saves: true, asked: false, summary: "", pending: false, files: 1, declined: false };
test("the summary's place holds the one given, the one awaited, or the offer of one", () => {
  const slot = (over: Partial<typeof page>) => slotOf({ ...page, ...over });
  expect([slot({ summary: "s" }), slot({ summary: "s", asked: true }), slot({ pending: true }), slot({}), slot({ declined: true }), slot({ files: 0 })]).toEqual(["given", "awaited", "awaited", "offered", null, null]);
  expect([slot({ lensed: true, summary: "s" }), slot({ saves: false, pending: true }), slot({ saves: false, asked: true, summary: "s" }), slot({ saves: false })]).toEqual([null, null, "given", null]);
});
test("a page waits until the sidecar is there, and takes what it says", () => {
  expect([arrived(null), arrived({ summary: "s" }), arrived({ summary: "old", error: "refused" }), arrived({ summary: "", error: "refused" }), arrived({})])
    .toEqual([null, { summary: "s" }, { summary: "old", error: "refused" }, { failed: "refused" }, "gone"]);
});
const now = { files: 1, adds: 4, dels: 2 }, was = (adds: number, dels = 2) => ({ summary: "s", for: { files: 1, adds, dels, at: 0 } }), clock = () => "14:32";
test("a watched summary says how far the diff has moved since, or that it is current", () => {
  expect([rewrite(was(3), now, true, clock), rewrite(was(4), now, true, clock)]).toEqual([
    { stale: true, title: "written 14:32 for +3 −2; the diff is now +4 −2. Click to rewrite it for the diff as it is." }, { stale: false, title: "written 14:32 for this diff. Click to rewrite it." }]);
  expect(rewrite(was(5, 1), now, true, clock)!.stale).toBe(true);
});
test("none is offered where no watcher runs, no size was recorded, or the summary was given by hand", () => {
  expect([rewrite(was(3), now, false, clock), rewrite(was(3), undefined, true, clock), rewrite(null, now, true, clock), rewrite({ summary: "s" }, now, true, clock)]).toEqual([null, null, null, null]);
});
test("a summary that failed can be tried again, watcher or not, size recorded or not", () => {
  expect(rewrite({ ...was(3), summary: "", error: "x" }, undefined, false, clock)).toEqual({ stale: true, title: "no summary was written. Click to try again." });
});
