import { expect, test } from "bun:test";
import * as A from "./annotations.ts";
import { WHOLE, type Comment, type Note } from "./data.ts";
import { edited, file, full, grown, lines, remark, reviewed, source, threes, untouched } from "./fixtures.ts";
import { patchOf } from "./patch.ts";

const note = (id: number, over: Partial<Note> = {}): Note => ({ id, path: "b.txt", line: 3, text: `note ${id}`, ...over });
const keys = (anns: readonly A.Ann[]) => anns.map(A.keyOf);

// ---- where each stands

test("a note naming its source lands there, one naming none in the first source with its file", () => {
  const readme = () => edited("README.md", ["title"], ["new title"]), twins = full(source([readme()], { root: "/one" }), source([readme(), untouched("same.txt", ["same"], 1, 1)], { root: "/two" }));
  const placed = A.placedNotes([note(1, { path: "README.md", line: 1, source: "/two" }), note(2, { path: "same.txt", source: "/two" }), note(3, { path: "README.md", line: 1 }), note(4, { path: "nowhere" })], twins.all);
  expect([...placed].map(([key, ns]) => [key, ns.map((n) => n.id)])).toEqual([["1:README.md", [1]], ["1:same.txt", [2]], ["0:README.md", [3]]]);
});
test("of two sources with its file, a note goes to the one whose hunks hold its line, on its own side", () => {
  const two = full(source([edited("x", lines(9), lines(9).with(0, "new"))]), source([edited("x", lines(9), lines(9).with(8, "new"))]));
  const [n] = [...A.placedNotes([note(1, { path: "x", line: 9 })], two.all).values()].flat();
  expect([n!.fileKey, n!.hi, n!.side]).toEqual(["1:x", 0, "new"]);
  expect([...A.placedNotes([note(1, { path: "x", line: 40, side: "old" })], two.all).values()].flat().map((n) => [n.fileKey, n.hi, n.side])).toEqual([["0:x", -1, "old"]]);
});
test("a note on the whole diff, and one answering a comment on commits, stand where those do", () => {
  expect([...A.placedNotes([note(1, { whole: true }), note(2, { re: 4, lensKey: "@aaa:b.txt" })], threes().all).keys()]).toEqual([WHOLE, "@aaa:b.txt"]);
});
test("a reply stands under what it answers, one step in, the thread at its root's lines; roots go by line, notes first", () => {
  const r = reviewed(threes(), [note(1), { id: 5, re: 1, path: "b.txt", text: "answers C1" }, { id: 6, re: 3, path: "b.txt", text: "answers C3" }], [remark(1), remark(2), remark(3, { re: 1 }), remark(4, { start: 1, end: 1 })]);
  expect(A.threads(r, "0:b.txt").map((a) => `${A.keyOf(a)}:${a.depth}:${a.start}`)).toEqual(["c4:0:1", "a1:0:3", "c3:1:3", "a6:2:3", "c1:0:3", "a5:1:3", "c2:0:3"]);
});
test("a reply whose parent is gone is a root, and replies in a circle still each show once", () => {
  expect(A.threads(reviewed(threes(), [note(1, { re: 9 })]), "0:b.txt").map((a) => a.depth)).toEqual([0]);
  const r = reviewed(threes(), [note(1, { re: 1 })], [remark(1, { re: 1 })]);
  expect(keys(A.threads(r, "0:b.txt")).sort()).toEqual(["a1", "c1"]);
});
test("on its card each stands under its last line on its side, or the hunk's header; what is on no line at the top, orphans told apart", () => {
  const { view, f } = grown(), at = (id: number, over: Partial<Comment>) => remark(id, { fileKey: "0:a.txt", ...over });
  const r = reviewed(view, [note(1, { path: "a.txt", line: undefined! })], [at(1, { start: 20, end: 22 }), at(2, { side: "old", start: 60, end: 60, hi: 1 }), at(3, { side: "hunk", start: 0, end: 0 }), at(4, { side: "file", hi: -1 }), at(5, { hi: 7 }), at(6, { hi: 7, re: 1 }), at(7, { start: 20, end: 99 })]);
  const { top, rows } = A.arranged(f, A.threads(r, "0:a.txt"));
  expect(top.map((t) => [A.keyOf(t.ann), t.orphan])).toEqual([["a1", false], ["c6", false], ["c4", false], ["c5", true]]);
  expect(rows.map((x) => [A.keyOf(x.ann), x.ann.hi, x.no])).toEqual([["c3", 0, null], ["c1", 0, 22], ["c7", 0, 24], ["c2", 1, 60]]);
});

// ---- on selected commits

const onCommit = remark(1, { fileKey: "@aaa:b.txt", start: 25, end: 26 });
test("a comment written on a commit shows there, and in the full diff at the top of its file, saying where it was written", () => {
  const view = threes(), whole = reviewed(view, [], [onCommit]), lens = { ...whole, lensed: true };
  expect([A.shownOn(whole, onCommit), A.shownOn(lens, onCommit)]).toEqual(["0:b.txt", "@aaa:b.txt"]);
  expect(A.threads(whole, "0:b.txt").map((a) => [a.hi, a.side])).toEqual([[-1, "file"]]);
  expect(A.commentRef(whole, onCommit, "0:b.txt", view.all[0]!.f, false)).toBe("C1 · b.txt · written on commit aaa, at new L25–26");
  expect([A.commitsNamed("a..b"), A.commitsNamed("worktree")]).toEqual(["commits a..b", "the uncommitted changes"]);
});
test("one whose file the full diff leaves out is listed apart, until it is resolved", () => {
  const r = reviewed(threes(), [], [onCommit, remark(2, { fileKey: "@aaa:gone.txt" }), remark(3, { fileKey: "0:gone.txt" })]);
  expect(A.strays(r, threes().all).map((c) => c.id)).toEqual([2]);
  expect(A.strays({ ...r, verdict: new Map([[2, true]]) }, threes().all)).toEqual([]);
});

// ---- resolved and seen

test("the reader's word on a comment stands over the agent's, and agreeing again leaves none", () => {
  const r = reviewed(threes(), [], [remark(1), remark(2)], { agentResolved: new Set([1]) });
  expect([A.isResolved(r, 1), A.openComments(r)]).toEqual([true, 1]);
  const against = { ...r, verdict: A.verdictToggled(r, 1) };
  expect([[...against.verdict], A.openComments(against), A.openOn(against, "0:b.txt")]).toEqual([[[1, false]], 2, 2]);
  expect([...A.verdictToggled(against, 1)]).toEqual([]);
  expect([...A.verdictToggled(r, 2)]).toEqual([[2, true]]);
});
test("a note marked seen comes back once the agent rewrites it", () => {
  const r = reviewed(threes(), [note(1), note(2)]), [one] = r.notes.get("0:b.txt")!, seen = A.seenToggled(r, one!);
  expect([[...seen], A.unseenNotes({ ...r, seen }, "0:b.txt"), [...A.seenToggled({ ...r, seen }, one!)]]).toEqual([[[1, "note 1"]], 1, []]);
  expect(A.isSeen({ ...r, seen }, { ...one!, text: "said better" })).toBe(false);
});
test("a card is drawn again only for what shows on it", () => {
  const of = (r: A.Reviewed) => A.signature(r, "0:b.txt"), r = reviewed(threes(), [note(1)], [remark(1)]);
  expect(of({ ...r, comments: [remark(1), remark(2, { fileKey: "0:c" })] })).toBe(of(r));
  for (const changed of [{ ...r, comments: [remark(1, { text: "else" })] }, { ...r, verdict: new Map([[1, true]]) }, { ...r, seen: new Map([[1, "note 1"]]) }]) expect(of(changed)).not.toBe(of(r));
});

// ---- from one to the next

const walked = reviewed(threes(), [note(9), note(2, { line: 1 })], [remark(1, { start: 1, end: 1 }), remark(2, { start: 2, end: 2 }), remark(3, { start: 2, end: 2 })]);
const go = (r: A.Reviewed, standing: string | null, dir: number, kind: A.Kind) => {
  const at = standing ? { kind: standing[0] === "a" ? "note" as const : "comment" as const, id: +standing.slice(1) } : null;
  const next = A.nextAnn(A.listed(r, ["0:b.txt"], { withFolded: true }), A.listed(r, ["0:b.txt"], { kind }), at, dir, kind);
  return next && A.keyOf(next);
};
test("the keys walk notes and comments in the page's order, from where the reader stands, and stop at the end", () => {
  expect(keys(A.listed(walked, ["0:b.txt"]))).toEqual(["a2", "c1", "c2", "c3", "a9"]);
  expect([go(walked, null, 1, "note"), go(walked, "a2", 1, "note"), go(walked, "a9", 1, "note"), go(walked, null, -1, "comment")]).toEqual(["a2", "a9", null, "c3"]);
});
test("a hop goes on from a comment just resolved, and into the comments from a note, back where none is ahead", () => {
  const r = { ...walked, verdict: new Map([[2, true]]) };
  expect([go(r, "c2", 1, "comment"), go(r, "c3", 1, "note"), go(r, "a9", 1, "comment"), go(r, "a2", -1, "comment"), go(r, "c3", 1, "comment")]).toEqual(["c3", "a9", "c3", "c1", null]);
});
test("a seen note is passed by", () => {
  expect(go({ ...walked, seen: new Map([[2, "note 2"]]) }, "a9", -1, "note")).toBeNull();
});
test("an id typed by hand leads to it on this view, or to the view it is in, and says when there is none", () => {
  const ids = ["0:aaa", "0:bbb"], r = reviewed(threes(), [note(1)], [remark(1), remark(2, { fileKey: "@aaa..bbb:x" }), remark(3, { fileKey: "@zzz:x" })]), shown = A.listed(r, ["0:b.txt"]);
  const to = (typed: string, on = shown) => { const t = A.jump(typed, r, on, ids); return "ann" in t ? A.keyOf(t.ann) : "select" in t ? [...t.select] : t.none; };
  expect([to(" #C1 "), to("a1"), to("c2"), to("a1", []), to("c3"), to("c9"), to(""), to("x1")])
    .toEqual(["c1", "a1", ["0:aaa", "0:bbb"], [], "no c3 on this page", "no c9 on this page", "no annotation on this page", "no x1 on this page"]);
});

// ---- what c comments on, and what a comment quotes

test("c is about the picked lines, else the note in hand, else the hunk, else the file", () => {
  const r = reviewed(threes(), [note(1), note(2, { line: undefined! }), { id: 3, whole: true, text: "all" }]), [one, two] = r.notes.get("0:b.txt")!, all = r.notes.get(WHOLE)![0]!;
  const picked = { fileKey: "0:b.txt", hi: 0, side: "new" as const, start: 1, end: 2 }, at = { picked: null, note: null, fileKey: "0:b.txt", hi: 0, closed: false };
  expect([A.about(r, { ...at, picked, note: one! }), A.about(r, at), A.about(r, { ...at, closed: true }), A.about(r, { ...at, hi: -1 }), A.about(r, { ...at, fileKey: null })])
    .toEqual([picked, { ...A.onFile("0:b.txt"), hi: 0, side: "hunk" }, A.onFile("0:b.txt"), A.onFile("0:b.txt"), null]);
  const byId = new Map([one!, two!].map((n) => [n.id, n]));
  expect([A.about(r, { ...at, note: byId.get(1)! }), A.replyTo(r, byId.get(2)!), A.replyTo(r, all)])
    .toEqual([{ fileKey: "0:b.txt", hi: 0, side: "new", start: 3, end: 3, re: 1 }, { ...A.onFile("0:b.txt"), re: 2 }, { ...A.onAll, re: 3 }]);
});
test("a reply to a note deep in a thread is on the thread's lines", () => {
  const r = reviewed(threes(), [{ id: 5, re: 1, path: "b.txt", text: "x" }], [remark(1, { start: 2, end: 3 })]);
  expect(A.replyTo(r, r.notes.get("0:b.txt")![0]!)).toEqual({ fileKey: "0:b.txt", hi: 0, side: "new", start: 2, end: 3, re: 5 });
});
test("a comment quotes its lines with their signs, twelve at most; on a hunk its header, on a file its size, on an image its versions", () => {
  const { f } = grown(), on = (over: object) => A.excerptFor(f, { hi: 0, side: "new", start: 0, end: 0, ...over });
  expect([on({ start: 19, end: 21 }), on({ side: "old", start: 20, end: 20 }), on({ side: "hunk" }), on({ side: "file", hi: -1 }), on({ side: "diff" })])
    .toEqual([["  line 19", "+ line 20 changed", "+ line 20b inserted"], ["- line 20"], ["@@ −17 +17  line 16"], ["+3 −2"], []]);
  const long = edited("l", [], lines(20));
  expect(A.excerptFor(long, { hi: 0, side: "new", start: 1, end: 20 }).slice(-2)).toEqual(["+ line 12", "… (+8 more lines)"]);
  expect(A.excerptFor(file("i.png", { hunks: [], status: "modified", image: { old: { type: "image/png", size: 10, w: 900, h: 60 }, new: { type: "image/png", size: 2048, w: 960, h: 60 } } }), { hi: -1, side: "file", start: 0, end: 0 }))
    .toEqual(["old PNG 900×60, 10 B", "new PNG 960×60, 2 KB"]);
});
test("what is over a box names it, what it is on, and what became of it", () => {
  const view = threes(), f = view.all[0]!.f, r = reviewed(view, [note(1, { end: 4 }), note(2, { re: 9 })], [], { verdict: new Map([[1, true]]), seen: new Map([[1, "note 1"]]) });
  const ref = (c: Comment, orphan = false) => A.commentRef(r, c, "0:b.txt", f, orphan), [one, two] = r.notes.get("0:b.txt")!;
  expect([ref(remark(1, { end: 5, re: 2 })), ref(remark(2), true), ref(remark(3, { side: "file" })), A.refLabel(undefined, { side: "diff", start: 0, end: 0 }), A.noteRef(r, one!, 0), A.noteRef(r, two!, 0), A.noteRef(r, two!, 1)])
    .toEqual(["C1 · b.txt · new L3–5 · re A2 · resolved", "C2 · b.txt · new L3  (these lines are no longer in the diff)", "C3 · b.txt · whole file", "the whole diff", "A1 · new L3–4 · seen", "A2 · re C9 (deleted)", "A2 · re C9"]);
});

// ---- copied out

test("the open comments are copied by file and line, the whole diff's first, then those on commits and those whose file is gone", () => {
  const view = threes(), r = reviewed(view, [note(1), note(2), note(3)], [remark(4, { fileKey: "0:gone.txt" }), onCommit, remark(2, { re: 1, text: "two\nlines" }), remark(3, { side: "hunk", start: 0, excerpt: [] }), remark(5, { fileKey: WHOLE, side: "diff", excerpt: [] }), remark(6)],
    { verdict: new Map([[6, true]]), seen: new Map([[1, "note 1"], [2, "note 2"]]) });
  expect(A.commentsMarkdown(r, "a title", view).split("\n").filter((_, i) => i !== 2)).toEqual(["# review comments: a title", "", "",
    "## the whole diff", "", "- **C5** · the whole diff", "  comment 5", "",
    "## repo · b.txt", "", "- **C3** · hunk @@ −1 +1", "  comment 3", "", "- **C2** · new line 3 · reply to your note A1", "  ```", "  + three", "  ```", "  two", "  lines", "",
    "## on selected commits", "", "Written while the page showed only some commits' changes. Line numbers are the file's as those commits left it, and the line may no longer be in the full diff.", "",
    "- **C1** · b.txt · new line 25–26 · in commit aaa", "  ```", "  + three", "  ```", "  comment 1", "",
    "## comments from an earlier version of this diff (file no longer in range)", "", "- **C4** · gone.txt · new line 3", "  ```", "  + three", "  ```", "  comment 4", "",
    "## notes read, nothing needed", "", "A2", ""]);
});

test("the patch has git's headers, each hunk counted as it stands, and no untouched file", () => {
  const { view } = grown(), r = reviewed(view);
  const text = patchOf(view, r, "t", false, true).split("\n");
  expect(text.slice(0, 5)).toEqual(["diff --git a/a.txt b/a.txt", "--- a/a.txt", "+++ b/a.txt", "@@ -17,7 +17,8 @@ line 16", " line 17"]);
  expect(text).toContain("@@ -57,7 +58,7 @@");
  expect(text.join("\n")).not.toContain("b.txt");
});
test("an added, a deleted and a renamed file carry the lines git needs, and a binary one says it is", () => {
  const view = full(source([file("n"), file("d", { status: "deleted", hunks: [{ os: 1, ns: 0, header: "", lines: [[2, 1, null, "d"]] }] }), file("to", { status: "renamed", oldPath: "from", hunks: [] }), file("x.bin", { status: "modified", binary: true, hunks: [] })]));
  expect(patchOf(view, reviewed(view), "t", false, true)).toBe(["diff --git a/d b/d", "deleted file mode 100644", "--- a/d", "+++ /dev/null", "@@ -1 +0,0 @@", "-d",
    "diff --git a/n b/n", "new file mode 100644", "--- /dev/null", "+++ b/n", "@@ -0,0 +1 @@", "+n", "diff --git a/from b/to", "rename from from", "rename to to",
    "diff --git a/x.bin b/x.bin", "Binary files a/x.bin and b/x.bin differ", ""].join("\n"));
});
test("annotated, each comment and unseen note follows the lines it is about, and hidden notes stay out with their untouched file", () => {
  const { view } = grown(), on = (id: number, over: object) => remark(id, { fileKey: "0:a.txt", ...over });
  const r = reviewed(view, [note(1, { path: "b.txt", line: 5, end: 6 }), note(2, { path: "b.txt" })], [on(1, { start: 18, end: 19, text: "two\nlines" }), on(2, { side: "hunk" }), on(3, { side: "file", hi: -1 }), on(4, {}), remark(5, { fileKey: WHOLE, side: "diff" })],
    { verdict: new Map([[4, true]]), seen: new Map([[2, "note 2"]]) });
  const text = patchOf(view, r, "a title", true, true);
  expect(text).toStartWith("# a title\n# \"## C4\" opens");
  for (const part of ["## C5 · reviewer · the whole diff\n#  comment 5\n\ndiff --git", "+++ b/a.txt\n## C3 · reviewer · whole file\n#  comment 3\n@@", "line 16\n## C2 · reviewer · hunk\n", " line 19\n## C1 · reviewer · new L18–19\n#  two\n#  lines\n-line 20",
    "diff --git a/b.txt b/b.txt\n# untouched", "@@ -2,8 +2,8 @@", " other 6\n## A1 · agent · new L5–6\n#  note 1\n other 7"]) expect(text).toContain(part);
  expect(text).not.toMatch(/^## (C4|A2)/m);
  expect(patchOf(view, r, "t", true, false)).not.toContain("b.txt");
});
test("a page of several sources, or of selected commits, heads each one's files", () => {
  const view = full(source([file("a")]), source([file("b")], { label: "other" }));
  expect(patchOf(view, reviewed(view), "t", false, true)).toContain("# other · base..HEAD\n\ndiff --git a/b b/b");
});
