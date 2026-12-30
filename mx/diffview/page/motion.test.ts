import { expect, test } from "bun:test";
import { foldOf } from "./files.ts";
import { file, full, grown, source, untouched } from "./fixtures.ts";
import * as M from "./motion.ts";

const TREE = ["b.txt", "Makefile", "a/x.txt", "c/d.txt", "c/z.txt", "c/e/f.txt", "n/file2.txt", "n/file10.txt"];
const view = full(source([...TREE.map((p) => file(p)), untouched("c/w.txt", ["w"], 1, 1)]));
const open: M.Standing = { hidden: () => false, closed: () => false, folded: [] };
const path = (i: number | null) => (i == null ? null : view.hunks[i]!.x.f.path);
/** The files a key comes to, pressed until it moves no more. */
function walk(by: M.By, dir: number, standing = open, from = -1): (string | null)[] {
  const stops = M.stopsOf(view.hunks, standing), out: (string | null)[] = [];
  for (let at: number | null = from; (at = M.step(view.hunks, stops, at, dir, by)) != null;) out.push(path(at));
  return out;
}
const fold = (p: string) => foldOf(view.all.find((x) => x.f.path === p)!);

test("the keys walk the files in the page's order, both ways, and stop at the ends", () => {
  expect(walk("file", 1)).toEqual([...TREE, "c/w.txt"]);
  expect(walk("hunk", -1)).toEqual([...TREE, "c/w.txt"].reverse());
});
test("a directory at a time, the untouched section on its own; back, to the first file of each", () => {
  expect(walk("dir", 1)).toEqual(["b.txt", "a/x.txt", "c/d.txt", "c/e/f.txt", "n/file2.txt", "c/w.txt"]);
  expect(walk("dir", -1, open, 8)).toEqual(["n/file2.txt", "c/e/f.txt", "c/d.txt", "a/x.txt", "b.txt"]);
});
test("back a file is to its first hunk", () => {
  const { view } = grown(), all = M.stopsOf(view.hunks, open);
  expect([all, M.step(view.hunks, all, 2, -1, "file"), M.step(view.hunks, all, 0, 1, "file"), M.step(view.hunks, all, 2, -1, "hunk")]).toEqual([[0, 1, 2], 0, 2, 1]);
});
test("a closed file is one stop, a folded directory one for all in it, and a filtered file none", () => {
  const { view: v } = grown();
  expect(M.stopsOf(v.hunks, { ...open, closed: (key) => key === "0:a.txt" })).toEqual([0, 2]);
  expect(walk("file", 1, { hidden: (key) => key === "0:Makefile", closed: (key) => key.startsWith("0:c/"), folded: [fold("c/d.txt")] })).toEqual(["b.txt", "a/x.txt", "c/d.txt", "n/file2.txt", "n/file10.txt", "c/w.txt"]);
});
test("a card without hunks is a stop", () => {
  const v = full(source([file("a"), file("i.png", { hunks: [] }), file("z")]));
  expect(M.stopsOf(v.hunks, open)).toEqual([0, 1, 2]);
});
test("once a directory is folded the keyboard is past all it holds, or on it where nothing follows", () => {
  const past = (p: string) => path(M.pastFold(view.all, view.hunks, M.stopsOf(view.hunks, { ...open, folded: [fold(p)] }), fold(p)));
  expect([past("c/d.txt"), past("c/e/f.txt"), past("b.txt"), past("c/w.txt")]).toEqual(["n/file2.txt", "n/file2.txt", "a/x.txt", "c/w.txt"]);
});

const seen = (top: number, bottom: number) => ({ top, bottom, under: 100, height: 500 });
test("a hunk taller than the window is read a page at a time to its end, and no further", () => {
  expect([M.pageOn(seen(100, 1000), 1), M.pageOn(seen(-600, 560), 1), M.pageOn(seen(-600, 501), 1), M.pageOn(seen(-600, 300), -1), M.pageOn(seen(60, 300), -1), M.pageOn(seen(99, 300), -1)]).toEqual([340, 60, null, -340, -40, null]);
  expect(M.pageOn({ top: 0, bottom: 900, under: 100, height: 110 }, 1)).toBe(40);
});
test("arriving, a hunk that fits is in the middle, a taller one starts under the headers", () => {
  expect([M.arriveBy(seen(700, 1100)), M.arriveBy(seen(700, 1101))]).toEqual(["center", 600]);
});
test("a press let go some way off is a drag", () => {
  expect([M.isDrag([0, 0], [4, 0]), M.isDrag([0, 0], [3, 3])]).toEqual([false, true]);
});

test("the line cursor starts at the first changed line on screen, else the first there, else the first changed", () => {
  const rows = (s: string) => s.split(" ").map((r) => ({ edited: r.includes("e"), seen: r.includes("s") }));
  expect(["e s es", "e s s", "- e e", "- -"].map((s) => M.firstLine(rows(s)))).toEqual([2, 1, 1, 0]);
});
const rows: M.Numbered[] = [{ side: "new", no: 9 }, { side: "old", no: 10 }, { side: "old", no: 11 }, { side: "new", no: 10 }];
test("the picked lines are the new side's, the old one's where all were removed, whichever way the range went", () => {
  const pick = (cur: number, anchor: number | null = null) => { const p = M.picked({ rows, cur, anchor }); return [p.side, p.start, p.end]; };
  expect([pick(0), pick(1), pick(2, 1), pick(0, 3), pick(3, 2)]).toEqual([["new", 9, 9], ["old", 10, 10], ["old", 10, 11], ["new", 9, 10], ["new", 10, 10]]);
});
test("the cursor stays within the hunk", () => {
  expect([M.moved({ rows, cur: 0, anchor: null }, -1), M.moved({ rows, cur: 2, anchor: null }, 1), M.moved({ rows, cur: 3, anchor: null }, 1)]).toEqual([0, 3, 3]);
});
test("Escape leaves the innermost of what is open", () => {
  const none = { typing: null, filter: false, asked: null, lines: null, tree: false, history: false, annotation: null };
  expect([M.innermost({ ...none, annotation: 1, tree: true }), M.innermost({ ...none, annotation: 1, asked: 1, typing: 1 }), M.innermost({ ...none, history: true, annotation: 1 }), M.innermost(none)]).toEqual(["tree", "typing", "history", null]);
});
