import { expect, test } from "bun:test";
import { all, cells, click, texts } from "../../hub/page/fixtures.ts";
import { h, text } from "../../hub/page/view.ts";
import { threads, type Reviewed } from "./annotations.ts";
import * as Boxes from "./boxes.ts";
import * as Cards from "./cards.ts";
import { commit, edited, file, full, grown, remark, reviewed, source, threes, untouched } from "./fixtures.ts";
import { expandAbove } from "./hunks.ts";
import { lensView } from "./lens.ts";
import { specOf } from "./parts.ts";
import * as S from "./sections.ts";

const page = <Do>(...els: ReturnType<typeof h<Do>>[]) => h<Do>("main", {}, ...els);

// ---- the boxes

const view = threes(), f = view.all[0]!.f;
const box = (r: Reviewed, key: string, over: Partial<{ saves: boolean; orphan: boolean; top: boolean; ids: string[] }> = {}) =>
  page(Boxes.boxOf(threads(r, "0:b.txt").find((a) => (a.kind === "note" ? "a" : "c") + a.obj.id === key)!, f, { top: !!over.top, orphan: !!over.orphan }, { r, saves: over.saves ?? true, ids: over.ids ?? ["0:aaa"] }));
const offers = (el: ReturnType<typeof box>) => texts(el, "button");
test("a comment offers to be resolved, edited and deleted; one with its lines gone cannot be edited, and on a page that saves nothing none of it", () => {
  const c = remark(1), r = reviewed(view, [], [c]);
  expect([offers(box(r, "c1")), offers(box(r, "c1", { orphan: true })), offers(box(r, "c1", { saves: false })), offers(box({ ...r, verdict: new Map([[1, true]]) }, "c1"))])
    .toEqual([["resolve", "edit", "delete"], ["resolve", "delete"], [], ["unresolve", "edit", "delete"]]);
  expect(click(box(r, "c1"), "button", "edit")).toEqual({ edit: c });
  expect(click(box(r, "c1"), "button", "delete")).toHaveProperty("ask");   // it asks before anything is deleted
  expect(all(box({ ...r, verdict: new Map([[1, true]]) }, "c1"), ".cbox.resolved").length).toBe(1);
});
test("a note offers a reply and a seen mark, nested or not, and says when it is seen", () => {
  const r = reviewed(view, [{ id: 1, path: "b.txt", line: 3, text: "a `b`" }, { id: 5, re: 1, path: "b.txt", text: "x" }], [remark(1)]);
  expect([offers(box(r, "a1")), offers(box(r, "a5")), offers(box(r, "a1", { saves: false }))]).toEqual([["reply", "mark seen"], ["reply", "mark seen"], []]);
  expect([all(box(r, "a5"), "[data-ann=a5]")[0]!.props.style, texts(box(r, "a1"), ".atext")]).toEqual(["--depth:1", ["a b"]]);
  const seen = box({ ...r, seen: new Map([[1, "a `b`"]]) }, "a1");
  expect([offers(seen), all(seen, ".abox.seen").length, texts(seen, ".aref span")[0]]).toEqual([["reply", "mark unseen"], 1, "A1 · new L3 · seen"]);
});
test("a comment written on commits leads back to them, while they are in the history", () => {
  const r = reviewed(view, [], [remark(1, { fileKey: "@aaa:b.txt" })]);
  expect(offers(box(r, "c1"))).toEqual(["show those commits", "resolve", "delete"]);
  expect(click(box(r, "c1"), "button", "show")).toEqual({ select: new Set(["0:aaa"]), comment: r.comments[0]! });
  expect(() => click(box(r, "c1", { ids: [] }), "button", "show")).toThrow();
});
test("what is typed shows as typed", () => {
  expect(texts(box(reviewed(view, [], [remark(1, { text: "<b>bold</b>" })]), "c1"), ".ctext")).toEqual(["<b>bold</b>"]);
});
test("the editor says what the comment is on, and offers to delete only one that exists", () => {
  const ref = { fileKey: "0:b.txt", hi: 0, side: "new" as const, start: 2, end: 3 }, fresh = page(Boxes.editor({ ...ref, re: 4 }, null, f)), old = page(Boxes.editor(ref, remark(7), f));
  expect([texts(fresh, ".cref"), texts(fresh, "button"), texts(old, ".cref"), texts(old, "button")]).toEqual([["b.txt · new L2–3 · re A4"], ["cancel", "save"], ["C7 · b.txt · new L2–3"], ["delete", "cancel", "save"]]);
  expect([all(fresh, "div.cbox")[0]!.props.dataset, all(old, ".cbox")[0]!.props.dataset!.existingId]).toEqual([{ editing: "1", fileKey: "0:b.txt", hi: 0, side: "new", start: 2, end: 3, re: 4 }, 7]);
});
test("the comments of files the full diff leaves out stand with the way back to their commits", () => {
  const c = remark(2, { fileKey: "@aaa:gone.txt" }), el = Boxes.straysBox([c], { r: reviewed(view, [], [c]), ids: ["0:aaa"] });
  expect([texts(el, ".cref"), texts(el, "button"), click(el, "button")]).toEqual([["C2 · gone.txt · written on commit aaa, at new L3"], ["show those commits"], { select: new Set(["0:aaa"]) }]);
});
test("a comment is deleted by the button of the question alone", () => {
  const c = remark(1), asked = page(Boxes.question(c));
  expect([click(asked, ".yes"), click(asked, ".keep")]).toEqual([{ remove: c }, { keep: true }]);
});

// ---- the cards

const head = (f: ReturnType<typeof file>, over = {}) => page(Cards.cardHead(f, { comments: 0, notes: 2, viewed: false, churnMax: 4, ...over }));
test("a card's header has the file's path, size, and its open comments and unseen notes", () => {
  const el = head(edited("src/a.ts", ["1"], ["1", "2"], { oldPath: "src/b.ts", status: "renamed" }));
  expect([texts(el, ".st"), texts(el, ".path"), texts(el, ".adds"), texts(el, ".dels"), texts(el, ".acount"), all(el, ".ccount.hidden").length, all(el, "input").length]).toEqual([["R"], ["src/b.ts → src/a.ts"], ["+1"], ["−0"], ["2"], 1, 1]);
});
test("an untouched file has no size and no viewed box, and an image the size of its versions", () => {
  const w = head(untouched("w", ["w"], 1, 1)), i = head(file("i.png", { hunks: [], status: "modified", image: { old: { type: "image/png", size: 9 }, new: { type: "image/png", size: 2048 } } }));
  expect([texts(w, ".dim"), all(w, "input").length, texts(i, ".mono"), all(i, ".adds").length]).toEqual([["untouched · here because a note points at it"], 0, ["9 B → 2 KB"], 0]);
});
test("a card without lines says why", () => {
  expect([Cards.noLines(file("x", { hunks: [], why: "too big" })), Cards.noLines(file("x", { hunks: [], binary: true }))]).toEqual(["too big", "binary file"]);
});

const table = (f: ReturnType<typeof file>, split: boolean) => h("table", {}, ...Cards.hunkBodies(f, split, (t) => t.replace("<", "&lt;")));
test("a hunk stands under its header, between its gaps, each line with its numbers", () => {
  const { f, view: _ } = grown(), el = table(f, false);
  expect(all(el, "tr.gap td").map((td) => td.children[0])).toEqual(["⋯ 16 unchanged lines", "⋯ 33 unchanged lines", "⋯ 17 unchanged lines"]);
  expect(texts(el, "tr.hunkhdr")).toEqual(["@@ −17 +17  line 16", "@@ −57 +58"]);
  expect(cells(all(el, "tbody.hunk")[0]!, "tr").slice(5, 9).map((c) => c.join("|"))).toEqual(["20||line 20", "|20|line 20 changed", "|21|line 20b inserted", "21|22|line 21"]);
  expect(all(el, "td.no[data-side=new]").slice(0, 2).map((td) => td.props.dataset!.no)).toEqual([17, 18]);
  expect(click(el, "tr.gap button", "↑ 20")).toMatchObject({ hi: 0, dir: -1, lines: 20 });
});
test("changed words are marked in the line's markup, and two columns are for a changed file alone", () => {
  const f = full(source([edited("x", ["a < b"], ["a < c"])])).all[0]!.f, w = grown().view.all[1]!.f;
  expect(all(table(f, true), "td.code").map((td) => td.props.innerHTML)).toEqual(["a &lt; <mark>b</mark>", "a &lt; <mark>c</mark>"]);
  expect([all(table(w, true), "td.no[data-side=old]").length, all(table(w, true), "tr")[1]!.children.length, all(table(f, true), "tr.split").length]).toEqual([0, 1, 1]);
  expect(texts(table(w, true), "tr.hunkhdr")).toEqual(["L2"]);
});
test("a hunk whose gap over it is open has a joined header", () => {
  const { f, texts } = grown(), joined = () => all(table(f, false), "tr.hunkhdr.joined").length, before = joined();
  expandAbove(f, 1, Infinity, texts);
  expect([before, joined()]).toEqual([0, 1]);
});

test("an image has a frame for each version it has, and the views once it has both", () => {
  const v = { type: "image/png", size: 9, src: "data:x" }, of = (image: object) => Cards.imageBlock(file("i.png", { hunks: [], image }), 30, 5);
  const two = of({ old: v, new: { type: "image/png", size: 9 } }), one = of({ new: v });
  expect([texts(two, ".pill"), texts(two, ".imglabel"), texts(two, ".imgmiss"), all(two, "img").length, all(two, "input")[0]!.props.value]).toEqual([["2-up", "swipe", "onion skin", "difference"], ["old", "new"], ["not shown: 9 bytes, over the 5 an image may bring into the page"], 1, "30"]);
  expect([texts(one, ".pill"), texts(one, ".imglabel"), all(one, ".imgside.new").length, click(two, ".pill", "onion")]).toEqual([[], [], 1, "onion skin"]);
});
test("the tree has the files in the page's order under their directories, each folding its own", () => {
  const view = full(source(["b.txt", "c/d.txt", "c/e/f.txt"].map((p) => file(p)))), el = Cards.tree(view.sources[0]!.files, 0, new Set(["0:c/d.txt"]), 1);
  expect([all(el, ".tree-file").map((r) => r.props.dataset!.key), texts(el, ".tree-dir"), texts(el, ".tree-file.viewed .nm")]).toEqual([["0:b.txt", "0:c/d.txt", "0:c/e/f.txt"], ["c/", "e/"], ["d.txt"]]);
  expect([click(el, ".tree-dir", "e/"), click(el, ".tree-file", "b.txt")]).toEqual([{ fold: { si: 0, changed: true, dir: "c/e/" } }, { file: "0:b.txt" }]);
  expect(click(Cards.tree([untouched("c/w", ["w"], 1, 1)], 0, new Set(), 1), ".tree-dir")).toEqual({ fold: { si: 0, changed: false, dir: "c/" } });
});

// ---- around the cards

test("a source's heading copies where it is and what it compares, pinned where it can be", () => {
  const s = source([file("a")], { commits: [commit("aaa", [])] }), el = page(...S.heading(s, 1, "10:00"));
  expect([click(el, "button", "repo"), click(el, "button", "base..HEAD"), texts(el, ".dim")]).toEqual([{ copy: "/repo" }, { copy: "/repo@1..2" }, ["base..HEAD", "1 commits"]]);
  expect([specOf({ ...s, spec: "/repo@1.." }, "10:00"), specOf({ ...s, kind: "paths" }, "10:00")]).toEqual(["/repo@1..  # as rendered 10:00", "/repo@1..2  # as rendered 10:00"]);
  const { root, spec, ...old } = s;   // rendered before a source carried either
  expect(all(page(...S.heading(old, 1, "")), "button").length).toBe(0);
});
test("the untouched files stand apart in the tree", () => {
  const sections = (...files: Parameters<typeof source>[0]) => S.treeSections(source(files), "").map((s) => [text(s.heading), s.files.map((f) => f.path)]);
  expect([sections(file("a")), sections(file("a"), untouched("w", ["w"], 1, 1))]).toEqual([[["repobase..HEAD", ["a"]]], [["repobase..HEAD", ["a"]], ["untouched · noted", ["w"]]]]);
});
test("a run is headed by its commits: one in full, several by subject, each with a body opening to it", () => {
  const s = source([], { commits: [commit("aaa", [file("a")], { body: "why" }), commit("bbb", [file("b")])] }), run = (...ids: string[]) => page(...S.heading(lensView([s], new Set(ids), {}).sources[0]!, 1, ""));
  expect([texts(run("0:aaa"), ".src-msg .subj"), texts(run("0:aaa"), ".body"), texts(run("0:aaa"), "h2"), texts(run("0:aaa"), ".src-msg .mono")]).toEqual([["subject of aaa"], ["why"], ["aaa"], ["a · 2026-03-02 10:00"]]);
  const two = run("0:aaa", "0:bbb");
  expect([texts(two, ".line .t"), texts(two, ".src-hdr .dim"), click(two, ".has-body"), all(two, ".has-body").length]).toEqual([["subject of aaa", "subject of bbb"], ["2 commits, as one diff"], "unfold", 1]);
});
test("the history lists each commit under its day with the files it changed; a click selects the commit, or shows its file", () => {
  const days = [commit("aaa", [file("d/a", { adds: 10 })], { body: "b" }), commit("bbb", [file("b"), file("c", { oldPath: "o", adds: 0 })]), commit("worktree", [], { date: "2026-03-03T09:05:00+00:00" })];
  const sources = [source([], { commits: days })], el = page(...S.history(sources));
  expect([texts(el, ".label"), texts(el, ".hist-day"), texts(el, ".hc .when"), texts(el, ".hc-p"), texts(el, ".hc.wt .sha")]).toEqual([["3 commits, oldest first"], ["Mon, Mar 2", "Tue, Mar 3"], ["10:00", "10:00", "09:05"], ["d/a", "b", "c"], ["worktree"]]);
  expect([click(el, ".hc", "aaa"), click(el, ".hc-file", "b"), click(el, "button.fold"), all(el, ".hc-file")[2]!.props.title]).toEqual([{ select: "0:aaa" }, { file: "0:bbb", si: 0, short: "bbb", path: "b" }, "unfold", "o → c"]);
  expect([S.widest(sources, "adds"), S.widest([], "dels"), all(el, ".adds.zero").length]).toEqual([3, 2, 1]);
});
test("the banners say why nothing is saved, and the command that changes that", () => {
  const commands = (el: ReturnType<typeof S.readOnly>) => texts(el, "code");
  expect([commands(S.readOnly(false, "/p.html")), commands(S.readOnly(true, "/p.html")), commands(S.notSaving("/p.html")), commands(S.notFollowing(false, "diffview x --watch")), commands(S.notFollowing(true, "diffview x --watch"))])
    .toEqual([["diffview --serve /p.html"], [], ["diffview --serve /p.html", "y"], ["diffview x --watch"], []]);
  expect([click(S.notSaving("/p.html"), "button", "copy"), text(S.readOnly(true, "")).includes("does not save"), text(S.notFollowing(true, "")).includes("this page is final")]).toEqual([{ copy: "diffview --serve /p.html" }, true, true]);
});
test("over selected commits stands how many, and the way back", () => {
  expect([texts(S.lensBar(1, 1), "b"), texts(S.lensBar(2, 3), "b"), click(S.lensBar(1, 3), "button")]).toEqual([["1 of 1 commit selected."], ["2 of 3 commits selected."], "full"]);
  expect([S.nothingHere(true), S.nothingHere(false)].map((s) => s.split(" ")[0])).toEqual(["the", "no"]);
});

const data = { title: "a title", session: "", resume: "claude -r x", generated: "10:00", sources: [source([]), source([], { spec: "/other@1.." })] }, modes = [{ mode: "path", title: "by path", on: true }];
test("the title copies every source's range; the history and the session have controls where there is one", () => {
  const ids = (el: ReturnType<typeof S.bar>) => all(el, ".icon-button").map((b) => b.props.id), bare = S.bar(data, 0, modes);
  expect(click(bare, "h1 button")).toEqual({ copy: "/repo@1..2\n/other@1..  # as rendered 10:00" });
  expect([ids(bare).includes("hist-btn"), ids(bare).includes("session-btn"), ids(S.bar({ ...data, session: "x" }, 2, modes)).slice(0, 6)]).toEqual([false, false, ["session-btn", "side-btn", "split-btn", "wrap-btn", "notes-btn", "hist-btn"]]);
  expect([texts(S.bar({ ...data, sources: [] }, 0, modes), "h1"), all(S.bar({ ...data, sources: [] }, 0, modes), "h1 button").length]).toEqual([["a title"], 0]);
});
test("the bar folds as few of its controls as let it fit, the lowest rank first; copying comments never folds", () => {
  const needs = (n: number) => S.folding([5, 1, 9, 3], (folded) => folded.length < n);
  expect([needs(0), needs(2), needs(9)]).toEqual([[], [1, 3], [1, 3, 5, 9]]);
  expect(all(S.bar(data, 1, modes), ".tool").find((t) => t.children.some((c) => typeof c !== "string" && c.props.id === "copy-btn"))!.props.dataset).toBeUndefined();
});
test("the bar counts the open comments, the files viewed, and the commits selected of how many", () => {
  const at = { side: true, split: false, wrap: true, notes: true, history: false, selected: 0, commits: 3, open: 2, viewed: 1, files: 4 };
  expect([S.barNow(at).counts, S.barNow(at).viewed, S.barNow(at).on["hist-btn"]]).toEqual([{ "hist-btn": "3", "copy-btn": "2" }, "1/4", false]);
  expect([S.barNow({ ...at, selected: 2 }).counts["hist-btn"], S.barNow({ ...at, selected: 2 }).on["hist-btn"]]).toEqual(["2/3", true]);
});
