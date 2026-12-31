import { expect, test } from "bun:test";
import type { FileDiff, Texts } from "./data.ts";
import { expandAbove } from "./hunks.ts";
import { commit, edited, file, lines, numbers, source } from "./fixtures.ts";
import { clicked, fileIn, fromHash, hashOf, historyIds, lensOf, lensView, runSelection, stepped } from "./lens.ts";

const IDS = ["0:aaa", "0:bbb", "0:ccc", "1:ddd"], NONE = new Set<string>();
const by = (ctrl: boolean, shift: boolean) => ({ ctrl, shift });
const click = (selected: string[], anchor: string | null, id: string, ctrl = false, shift = false) => {
  const after = clicked(IDS, new Set(selected), anchor, id, by(ctrl, shift));
  return [[...after.selected].sort(), after.anchor];
};

test("commits are selected as in a file manager", () => {
  expect(click(["0:aaa", "0:bbb"], "0:aaa", "0:ccc")).toEqual([["0:ccc"], "0:ccc"]);
  expect(click(["0:aaa"], "0:aaa", "0:ccc", true)).toEqual([["0:aaa", "0:ccc"], "0:ccc"]);
  expect(click(["0:aaa", "0:ccc"], "0:ccc", "0:ccc", true)).toEqual([["0:aaa"], "0:ccc"]);
  expect(click(["0:ccc"], "0:ccc", "0:aaa", false, true)).toEqual([["0:aaa", "0:bbb", "0:ccc"], "0:ccc"]);
  expect(click(["1:ddd"], "0:aaa", "0:bbb", true, true)).toEqual([["0:aaa", "0:bbb", "1:ddd"], "0:aaa"]);
  expect(click([], null, "0:bbb", false, true)).toEqual([["0:bbb"], "0:bbb"]);
});
test("< and > go one commit from the selection, or in from either end, and no further", () => {
  expect([stepped(IDS, NONE, 1), stepped(IDS, NONE, -1), stepped(IDS, new Set(["0:ccc", "0:aaa"]), 1), stepped(IDS, new Set(["0:bbb", "0:ccc"]), -1)]).toEqual(["0:aaa", "1:ddd", "1:ddd", "0:aaa"]);
  expect([stepped(IDS, new Set(["1:ddd"]), 1), stepped(IDS, new Set(["0:aaa"]), -1)]).toEqual([null, null]);
});
test("the address keeps the selection over a reload, less the commits gone since", () => {
  expect(fromHash(hashOf(new Set(["0:aaa", "1:ddd"])), IDS)).toEqual(new Set(["0:aaa", "1:ddd"]));
  expect([[...fromHash("#lens=0:aaa,0:zzz", IDS)], fromHash("", IDS).size, hashOf(NONE)]).toEqual([["0:aaa"], 0, ""]);
});
test("a file key says which commits it is of; on a page of one source a short id of digits is no source", () => {
  expect(lensOf("@1234567:a/b:c.txt", false)).toEqual({ si: 0, name: "1234567", path: "a/b:c.txt" });
  expect(lensOf("@1.aaa..bbb:x", true)).toEqual({ si: 1, name: "aaa..bbb", path: "x" });
  expect([lensOf("0:x", false), lensOf("", false), lensOf("0:@x:y", true)]).toEqual([null, null, null]);
});
test("a run is selected again by its name, while its commits are in the history", () => {
  expect([runSelection({ si: 0, name: "aaa..ccc" }, IDS), runSelection({ si: 1, name: "ddd" }, IDS), runSelection({ si: 0, name: "aaa..zzz" }, IDS), runSelection({ si: 1, name: "aaa" }, IDS)])
    .toEqual([new Set(["0:aaa", "0:bbb", "0:ccc"]), new Set(["1:ddd"]), null, null]);
});

/** A history as diffview packs it: each step makes a version of the file from the one it names, and the texts hold what no commit in the list made. */
function story(steps: { short: string; from: string; to: string; edit: (at: string[]) => string[] }[], start: Record<string, string[]>) {
  const versions: Record<string, string[]> = { ...start }, texts: Texts = structuredClone(start);
  const commits = steps.map(({ short, from, to, edit }) => {
    versions[to] = edit([...versions[from]!]);
    const { old, length, ...f } = edited("notes.txt", versions[from]!, versions[to]!, { blobs: [from, to] });
    return commit(short, [f as FileDiff]);
  });
  return { s: source([], { commits }), texts, versions };
}
const put = (at: number, text: string) => (v: string[]) => v.with(at - 1, text);
// two branches of one base: "early" forked before main changed line 20, "late" after it; the history lists early, late, late
const forked = () => story([{ short: "e1", from: "base", to: "E", edit: put(5, "n 5 early") }, { short: "l1", from: "main", to: "L1", edit: put(25, "n 25 late") },
  { short: "l2", from: "L1", to: "L2", edit: put(26, "n 26 late") }], { base: lines(30, "n"), main: lines(30, "n").with(19, "n 20 main") });
const shown = (h: ReturnType<typeof story>, ...shorts: string[]) => lensView([h.s], new Set(shorts.map((s) => `0:${s}`)), h.texts);
const added = (f: FileDiff) => f.hunks.flatMap((hk) => hk.lines).filter((ln) => ln[0] === 1).map((ln) => ln[3]);

test("one commit shows its own diff, with the file as that commit left it to open around it", () => {
  const h = forked(), view = shown(h, "l1"), f = view.all[0]!.f;
  expect([f.key, view.sources[0]!.detail, added(f), f.length]).toEqual(["@l1:notes.txt", "subject of l1", ["n 25 late"], 30]);
  expect([f.content![19], f.content![25], f.content![4]]).toEqual(["n 20 main", "n 26", "n 5"]);
});
test("commits of branches forked at different points come together as cherry-picking them would, without what no selected one changed", () => {
  const f = shown(forked(), "e1", "l1", "l2").all[0]!.f;
  expect([f.key, added(f), f.adds, f.dels]).toEqual(["@e1..l2:notes.txt", ["n 5 early", "n 25 late", "n 26 late"], 3, 3]);
  expect(f.content![19]).toBe("n 20");
});
test("they come together where a line no selected commit added has moved the rest down", () => {
  const main = ["added on main", ...lines(30, "n")];
  const h = story([{ short: "e1", from: "base", to: "E", edit: put(5, "n 5 early") }, { short: "l1", from: "main", to: "L1", edit: put(26, "n 25 late") }], { base: lines(30, "n"), main });
  const f = shown(h, "e1", "l1").all[0]!.f;
  expect([added(f), f.content!.length, f.content![24]]).toEqual([["n 5 early", "n 25 late"], 30, "n 25 late"]);
});
test("each stretch of selected commits is a section of its own", () => {
  const view = shown(forked(), "e1", "l2");
  expect(view.sources.map((s) => [s.name, added(s.files[0]!)])).toEqual([["e1", ["n 5 early"]], ["l2", ["n 26 late"]]]);
  expect(fileIn(view.sources, { si: 0, short: "l2", path: "notes.txt" })).toBe("@l2:notes.txt");
  expect([fileIn(view.sources, { si: 0, short: "l2", path: "other" }), fileIn(view.sources, { si: 0, short: "l1", path: "notes.txt" })]).toEqual([null, null]);
});
test("on a page of several sources a run names the one it is of", () => {
  const h = forked();
  expect(lensView([source([]), h.s], new Set(["1:e1"]), h.texts).all[0]!.f.key).toBe("@1.e1:notes.txt");
});
test("commits that undo each other leave the file out", () => {
  const h = story([{ short: "a", from: "0", to: "1", edit: put(2, "x") }, { short: "b", from: "1", to: "0'", edit: put(2, "n 2") }], { 0: lines(3, "n") });
  expect(shown(h, "a", "b").all).toEqual([]);
});
test("changes that overlap from different versions cannot be put together, and the card says so; so does one with no text", () => {
  const h = story([{ short: "a", from: "0", to: "1", edit: () => lines(9, "a") }, { short: "b", from: "0", to: "2", edit: () => lines(9, "b") }], { 0: lines(9, "n") });
  expect(shown(h, "a", "b").all[0]!.f.why).toStartWith("These commits were made on different versions");
  expect(shown({ ...h, s: { ...h.s }, texts: {} }, "a", "b").all[0]!.f.why).toStartWith("This file is over the size limit");
});
test("a file added, renamed and deleted within a run is what the run as a whole made of it", () => {
  const made = (path: string, over: Partial<FileDiff>) => file(path, over);
  const add = made("new", { blobs: ["", "n1"] }), run = (...files: FileDiff[]) => lensView([source([], { commits: files.map((f, i) => commit(`c${i}`, [f])) })],
    new Set(files.map((_, i) => `0:c${i}`)), { was: ["one", "two"] }).all.map(({ f }) => [f.status, f.oldPath, f.path, added(f)]);
  const gone = made("new", { status: "deleted", blobs: ["n1", ""], hunks: [{ os: 1, ns: 0, header: "", lines: [[2, 1, null, "new"]] }] });
  expect(run(add, gone)).toEqual([]);
  const moved = made("to", { status: "renamed", oldPath: "from", blobs: ["was", "was"], hunks: [] });
  const then = edited("to", ["one", "two"], ["one", "2"], { blobs: ["was", "w2"] });
  expect(run(moved, then)).toEqual([["renamed", "from", "to", ["2"]]]);
  expect(run(then, made("to", { status: "deleted", blobs: ["w2", ""], hunks: [] }))).toEqual([["deleted", null, "to", []]]);
});
test("an image moved, and one changed and changed back, show as what became of them", () => {
  const image = (path: string, from: string, to: string, over: Partial<FileDiff> = {}) => file(path, { status: "modified", binary: true, hunks: [], blobs: [from, to], ...over });
  const s = source([], { commits: [commit("c1", [image("b.png", "x", "x", { status: "renamed", oldPath: "a.png" })]), commit("c2", [image("c.png", "y", "z")]), commit("c3", [image("c.png", "z", "y")])] });
  const run = (...shorts: string[]) => lensView([s], new Set(shorts.map((c) => `0:${c}`)), {}).all.map(({ f }) => [f.status, f.path, f.binary]);
  expect([run("c1"), run("c2"), run("c2", "c3")]).toEqual([[["renamed", "b.png", true]], [["modified", "c.png", true]], [["modified", "c.png", true]]]);
});
test("a text file only moved over several commits has no gap to open", () => {
  const moved = (from: string, to: string) => file(to, { status: "renamed", oldPath: from, blobs: ["was", "was"], hunks: [] });
  const f = lensView([source([], { commits: [commit("c1", [moved("a", "b")]), commit("c2", [moved("b", "c")])] })], new Set(["0:c1", "0:c2"]), { was: ["one"] }).all[0]!.f;
  expect([f.oldPath, f.path, f.hunks, f.length]).toEqual(["a", "c", [], undefined]);
});
test("the history's commits are named source by source", () => {
  expect(historyIds([source([], { commits: [commit("a", []), commit("b", [])] }), source([]), source([], { commits: [commit("c", [])] })])).toEqual(["0:a", "0:b", "2:c"]);
});
test("a context opened in one commit's file numbers its lines as that commit left them", () => {
  const h = forked(), { f } = shown(h, "l1").all[0]!;
  expect([expandAbove(f, 0, 3, h.texts), numbers(f, 0, "new")[0], f.hunks[0]!.lines[1]![3]]).toEqual([3, 19, "n 20 main"]);
});
