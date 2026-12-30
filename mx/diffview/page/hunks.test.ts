import { expect, test } from "bun:test";
import { edited, file, full, grown, lines, numbers, source, untouched } from "./fixtures.ts";
import { applyHunks, closeWhole, expandAbove, expandBelow, gapAbove, gapBelow, gapsOf, joined, nothingToOpen, opensWhole, openWhole, reopen, rowsOf, widened } from "./hunks.ts";

const gaps = (f: ReturnType<typeof grown>["f"]) => [...f.hunks.map((_, hi) => gapAbove(f, hi)), gapBelow(f, f.hunks.length - 1)];

test("the gaps are counted over, between and under the hunks", () => {
  expect(gaps(grown().f)).toEqual([16, 33, 17]);
});
test("opening upwards stops at the file's start, its lines carrying equal numbers on both sides", () => {
  const { f, texts } = grown();
  expect(expandAbove(f, 0, 20, texts)).toBe(16);
  expect([numbers(f, 0, "old").slice(0, 16), numbers(f, 0, "new").slice(0, 16)]).toEqual([lines(16, "").map(Number), lines(16, "").map(Number)]);
  expect(f.hunks[0]!.label).toBe("@@ −17 +17  line 16");
});
test("lines opened under a hunk that grew by one are off by one on the old side, and hold the file's own text", () => {
  const { f, texts, now } = grown();
  expect(expandBelow(f, 0, 20, texts)).toBe(20);
  expect([numbers(f, 0, "new").at(-1), numbers(f, 0, "old").at(-1)]).toEqual([44, 43]);
  expect(f.hunks[0]!.lines.at(-1)![3]).toBe(now[43]!);
  expect(gaps(f)).toEqual([16, 13, 17]);
});
test("a gap opened to its end joins the two hunks", () => {
  const { f, texts } = grown();
  expect(joined(f, 1)).toBe(false);
  expandAbove(f, 1, Infinity, texts);
  expect([numbers(f, 1, "new")[0], joined(f, 1), gapsOf(f, 1).above]).toEqual([25, true, null]);
  expandAbove(f, 0, Infinity, texts);
  expect(joined(f, 0)).toBe(false);   // at the file's start there is no hunk to join
});
test("the whole file opens to its last line, and closing it goes back to what was open before", () => {
  const { f, texts, now } = grown();
  expandAbove(f, 0, 16, texts);
  const was = widened(undefined, 0, 16, 0), all = openWhole(f, was, texts);
  expect([gaps(f), f.hunks.flatMap((hk) => hk.lines).filter((ln) => ln[0] !== 2).map((ln) => ln[3])]).toEqual([[0, 0, 0], now]);
  expect(closeWhole(f, all)).toEqual({ h: { 0: [16, 0] }, all: false });
  expect(gaps(f)).toEqual([0, 33, 17]);
  const bare = grown();
  expect(closeWhole(bare.f, openWhole(bare.f, undefined, bare.texts))).toBeNull();
});
test("a file has more to open while a gap is left, more to close once all of it is open, and neither where its hunks are the whole of it", () => {
  const { f, texts } = grown(), bare = grown().f;
  expect(opensWhole(f)).toBe(true);
  openWhole(f, undefined, texts);
  expect([gaps(f), opensWhole(f)]).toEqual([[0, 0, 0], true]);
  delete bare.length;
  const tail = untouched("t", lines(9), 1, 8), all = untouched("w", lines(9), 1, 9);
  expect([opensWhole(bare), opensWhole(file("i", { hunks: [], length: 3 })), opensWhole(tail), opensWhole(all)]).toEqual([false, false, true, false]);
});
test("what was opened is opened again on the page's next load, and a hunk the diff lost is passed over", () => {
  const { f, texts } = grown(), opened = widened(widened(widened(undefined, 0, 16, 0), 0, 0, 20), 1, 13, 0);
  expect(opened).toEqual({ h: { 0: [16, 20], 1: [13, 0] }, all: false });
  reopen(f, { ...opened, h: { ...opened.h, 7: [5, 5] } }, texts);
  expect(gaps(f)).toEqual([0, 0, 17]);
  const again = grown();
  reopen(again.f, { h: {}, all: true }, again.texts);
  expect(gaps(again.f)).toEqual([0, 0, 0]);
});
test("an untouched file opens from its own text, and has no numbers on the old side", () => {
  const { view, texts } = grown(), f = view.all[1]!.f;
  expandBelow(f, 0, Infinity, texts);
  expect([numbers(f, 0, "new").at(-1), numbers(f, 0, "old")]).toEqual([30, []]);
});
test("nothing opens where the page has no copy of the file, and it says why", () => {
  const { f, texts } = grown();
  delete f.length;
  expect([expandAbove(f, 0, 5, texts), expandBelow(f, 0, 5, texts), gapsOf(f, 0).above]).toEqual([0, 0, { lines: 16, opens: [] }]);
  expect([nothingToOpen(f), nothingToOpen(file("n")), nothingToOpen(file("i", { hunks: [] }))].map((s) => s.slice(19, 39)))
    .toEqual(["this page has no cop", "the diff already hol", "this card has no lin"]);
});
test("a gap's buttons open it from either end, or all of it, and name the key that does so on that hunk", () => {
  const { f } = grown(), said = (g: ReturnType<typeof gapsOf>["above"]) => g!.opens.map((o) => [o.label, o.key, o.hi, o.dir, o.lines, o.holds]);
  expect(said(gapsOf(f, 0).above)).toEqual([["↑ 20", "[", 0, -1, 20, undefined], ["⇕ all", "{", 0, -1, Infinity, undefined]]);
  expect(said(gapsOf(f, 1).above)).toEqual([["↓ 20", "]", 0, 1, 20, 1], ["↑ 20", "[", 1, -1, 20, undefined], ["⇕ all", "{", 1, -1, Infinity, undefined]]);
  expect(said(gapsOf(f, 1).below)).toEqual([["↓ 20", "]", 1, 1, 20, undefined], ["⇕ all", "}", 1, 1, Infinity, undefined]]);
  expect(gapsOf(f, 0).below).toBeNull();
});

test("a diff applied to the version it was made on gives the other, and to none it was not", () => {
  const { f, texts, now } = grown();
  expect(applyHunks(texts["a.txt"]!, f.hunks)).toEqual(now);
  expect(applyHunks(["moved", ...texts["a.txt"]!], f.hunks)).toBe(false);
});
test("loosely, it finds its lines some way off, and with two lines of its context changed", () => {
  const { f, texts, now } = grown();
  expect(applyHunks(["moved", ...texts["a.txt"]!], f.hunks, true)).toEqual(["moved", ...now]);
  const near = (n: number) => texts["a.txt"]!.map((t, i) => (i >= 16 && i < 16 + n ? "other" : t));
  expect(applyHunks(near(2), f.hunks, true)).toEqual(now.map((t, i) => (i === 16 || i === 17 ? "other" : t)));
  expect(applyHunks(near(3), f.hunks, true)).toBe(false);
});

const cells = (split: boolean) => rowsOf(full(source([edited("x", ["same", "old one", "gone"], ["same", "new one"])])).hunks[0]!.hk!, split)
  .map((r) => [r.cls, ...r.cells.map((c) => [c.kind === "code" ? c.text : c.no, c.cls])]);
test("in one column what was removed stands over what was added", () => {
  expect(cells(false)).toEqual([[undefined, [1, undefined], [1, undefined], ["same", undefined]],
    ["del", [2, undefined], [undefined, undefined], ["old one", undefined]], ["add", [undefined, undefined], [2, undefined], ["new one", undefined]],
    ["del", [3, undefined], [undefined, undefined], ["gone", undefined]]]);
});
test("in two, beside it, with an empty half where there is none", () => {
  expect(cells(true)).toEqual([[undefined, [1, undefined], ["same", undefined], [1, undefined], ["same", undefined]],
    ["split", [2, "del"], ["old one", "del"], [2, "add"], ["new one", "add"]], ["split", [3, "del"], ["gone", "del"], [undefined, undefined], [undefined, "none"]]]);
});
test("a changed line has the words that changed marked", () => {
  expect(rowsOf(edited("x", ["the old one"], ["the new one"]).hunks[0]!, true)[0]!.cells.map((c) => c.marks)).toEqual([undefined, [[4, 7]], undefined, [[4, 7]]]);
});
