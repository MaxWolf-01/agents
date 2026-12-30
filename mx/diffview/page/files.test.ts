import { expect, test } from "bun:test";
import { churn, dirOfPath, foldHolding, foldKey, foldOf, holds, passes, treeOf, type Dir } from "./files.ts";
import { edited, file, full, source, untouched } from "./fixtures.ts";

const TREE = ["b.txt", "Makefile", "a/x.txt", "c/d.txt", "c/z.txt", "c/e/f.txt", "n/file2.txt", "n/file10.txt"];
const shuffled = () => full(source([untouched("c/w.txt", ["w"], 1, 1), ...[...TREE].sort().reverse().map((p) => file(p))]));

test("files go the way the tree reads: a directory's own before its subdirectories, without case, digits as numbers, the untouched ones last", () => {
  expect(shuffled().all.map((x) => x.f.path)).toEqual([...TREE, "c/w.txt"]);
});
test("names equal but for case keep one order whichever came first", () => {
  const order = (...paths: string[]) => full(source(paths.map((p) => file(p)))).all.map((x) => x.f.path);
  expect(order("readme", "README")).toEqual(order("README", "readme"));
});
test("a view names each file by its source, so the same path in two of them is two files", () => {
  expect(full(source([file("README.md")]), source([file("README.md")])).all.map((x) => x.f.key)).toEqual(["0:README.md", "1:README.md"]);
});
test("a hunk keeps the name git gave it, one of an untouched file is named by its first line, and a card without hunks is a stop of its own", () => {
  const f = edited("a.txt", ["1", "2"], ["1", "two"]);
  f.hunks[0]!.header = "def f():";
  expect(full(source([f, file("i.png", { hunks: [] }), untouched("w.txt", ["w", "x"], 2, 2)])).hunks.map((s) => [s.x.f.path, s.hi, s.hk?.label]))
    .toEqual([["a.txt", 0, "@@ −1 +1  def f():"], ["i.png", -1, undefined], ["w.txt", 0, "L2"]]);
});
test("the counts are of changed files alone", () => {
  expect(shuffled().totals).toEqual({ files: 8, adds: 8, dels: 0 });
});
test("a churn bar grows with the root of the change and never vanishes", () => {
  expect(churn(3, 1, 4)).toEqual({ width: 52, adds: "75.0", dels: "25.0" });
  expect(churn(1, 0, 4).width).toBe(26);
  expect(churn(0, 1, 100000).width).toBe(4);
});
test("the tree heads each directory once, its files before what is under it", () => {
  const shape = (d: Dir): unknown => [d.files.map((f) => f.path), d.dirs.map((k) => [k.dir, shape(k)])];
  expect(shape(treeOf(["b", "c/d", "c/e/f", "n/y"].map((p) => file(p))))).toEqual([["b"], [["c/", [["c/d"], [["c/e/", [["c/e/f"], []]]]]], ["n/", [["n/y"], []]]]]);
  expect([dirOfPath("c/e/f"), dirOfPath("b")]).toEqual(["c/e/", ""]);
});

const at = (path: string, view = shuffled()) => view.all.find((x) => x.f.path === path)!;
const held = (path: string) => { const view = shuffled(), fold = foldOf(at(path, view)); return view.all.filter((x) => holds(fold, x)).map((x) => x.f.path); };
test("a folded directory takes its subdirectories, not the untouched section's directory of the same name", () => {
  expect(held("c/d.txt")).toEqual(["c/d.txt", "c/z.txt", "c/e/f.txt"]);
  expect(held("c/w.txt")).toEqual(["c/w.txt"]);
});
test("the root has no row in the tree, so folding it takes its own files alone", () => {
  expect(held("b.txt")).toEqual(["b.txt", "Makefile"]);
});
test("of two folded directories a file is in, the outer one stands for it", () => {
  const inner = foldOf(at("c/e/f.txt")), outer = foldOf(at("c/d.txt"));
  expect(foldHolding([inner, outer], at("c/e/f.txt"))).toEqual(outer);
  expect(foldHolding([inner], at("c/d.txt"))).toBeNull();
  expect(foldKey(inner)).not.toBe(foldKey(outer));
});
test("a fold is of one source", () => {
  const two = full(source([file("c/d")]), source([file("c/d")]));
  expect(two.all.map((x) => holds(foldOf(two.all[0]!), x))).toEqual([true, false]);
});
test("the filter goes by path, by any line too, or by letters in order", () => {
  const f = edited("src/Main.ts", ["old"], ["const Answer = 42"]);
  expect([passes(f, "path", " main "), passes(f, "path", "answer"), passes(f, "text", "answer"), passes(f, "text", "main"), passes(f, "fuzzy", "smts"), passes(f, "fuzzy", "stm")])
    .toEqual([true, false, true, true, true, false]);
  expect(passes(f, "path", "  ")).toBe(true);
});
