import { expect, test } from "bun:test";
import { NET, unit } from "./fixtures.ts";
import { arrangementIn, followed, laidOut, layoutOf, layoutSignature, nearestTo, nodeOf, paneBeside, panelsOf, tabBeside, unitAt, type Arrangement, type Doc, type Laid, type Node } from "./layout.ts";
import type { Page } from "./pages.ts";

const page = (id: string, group: string, over: Partial<Page> = {}): Page => ({ id: `${group}~${id}`, mid: id, group, url: `/f/${id}.html`, path: null, tracker: null, ticket: null, kind: "show",
  title: id, first: 0, at: 0, by: "agent", closed: false, lane: "concept", ...over });
const A = unit("a", { number: 1, first: 1 }), B = unit("b", { number: 2, first: 0 });
const EMPTY: Doc = { root: null, floating: [], views: {} };
/** The document trellis holds once it is given what was laid out. */
const doc = ({ tree, views }: Laid): Doc => ({ root: tree, floating: [], views: Object.fromEntries([...views].map(([id, v]) => [id, { params: v.params }])) });
const lay = (members: Page[], over: { before?: Doc; held?: ReadonlySet<string>; stored?: (U: string) => Arrangement | null; select?: string; units?: (typeof A)[] } = {}): Laid =>
  layoutOf({ units: [A, B], members, held: new Set(["a", "b"]), net: NET, before: EMPTY, stored: () => null, ...over });
/** Its panels by their tabs, the one in front starred, and the widths of a split. */
const shape = (n: Node | null): unknown => !n ? null : n.kind === "panel" ? n.views.map((v) => v.split("~")[1] + (v === n.selected ? "*" : "")).join(" ")
  : { [n.axis]: n.children.map(shape), weights: n.weights.map((w) => Math.round(w * 100) / 100) };

test("a unit's pages stand in two panes, its code on the right and wider, in the order they came", () => {
  const { tree, views } = lay([page("plan", "a", { first: 2 }), page("diff", "a", { lane: "code", kind: "diff", ticket: "t", url: "/f/r.html" }), page("plot", "a", { lane: "output", first: 1 })]);
  expect(shape(tree)).toEqual({ x: ["plot* plan", "diff*"], weights: [1, 1.4] });
  expect(views.get("a~diff")).toEqual({ type: "diff", id: "a~diff", title: "review · t", params: { url: "/f/r.html", group: "a", ticket: "t", kind: "diff", pane: "right" } });
});

test("a page minimized, one that refuses to be framed and the session page are in no pane", () => {
  expect(lay([page("shut", "a", { closed: true }), page("out", "a", { tab: "refuses" }), page("s", "a", { kind: "session" })]).tree).toBeNull();
});

test("the units the tab holds are laid out, in the order they were first seen", () => {
  const gone = unit("c", { first: 2 });
  expect(laidOut([A, B, gone], new Set(["a", "b"])).map((u) => u.unit)).toEqual(["b", "a"]);
  expect(laidOut([A, B, gone], new Set(["a", "b", "c"])).map((u) => u.unit)).toEqual(["b", "a", "c"]);
  expect(shape(lay([page("p", "a"), page("q", "b")]).tree)).toEqual({ y: ["q*", "p*"], weights: [1, 1] });
});

const three = [page("plan", "a"), page("diff", "a", { lane: "code" }), page("plot", "a")];
/** A unit whose user widened the left pane and dragged the plot into a panel of its own right of the diff. */
const arranged: Doc = { ...doc(lay(three)), root: { kind: "split", id: "g:a", axis: "x", weights: [3, 1, 2], children: [
  { kind: "panel", id: "p:a:left", views: ["a~plan"], selected: "a~plan" }, { kind: "panel", id: "p:a:right", views: ["a~diff"], selected: "a~diff" },
  { kind: "panel", id: "mine", views: ["a~plot"], selected: "a~plot" }] } };

test("panes resized and a page put beside another stay so, a page opened later going to its own pane", () => {
  expect(shape(lay(three, { before: arranged }).tree)).toEqual({ x: ["plan*", "diff*", "plot*"], weights: [3, 1, 2] });
  expect(shape(lay([...three, page("late", "a")], { before: arranged }).tree)).toEqual({ x: ["plan* late", "diff*", "plot*"], weights: [3, 1, 2] });
});

test("a reload lays a unit out as this browser kept it", () => {
  const kept = arrangementIn(arranged, "a")!;
  expect(shape(lay(three, { stored: (U) => (U === "a" ? kept : null) }).tree)).toEqual({ x: ["plan*", "diff*", "plot*"], weights: [3, 1, 2] });
});

test("a unit whose session goes on in another context keeps its panels, its pages' views and the arrangement of them", () => {
  const as = (key: string) => ({ units: [unit(key, { number: 1, first: 1, called: "k7m4" })], held: new Set([key]) }), of = (key: string) => three.map((m) => ({ ...m, id: `k7m4~${m.mid}`, group: key }));
  const first = doc(lay(of("a"), as("a"))), wide = { ...first, root: { ...(first.root as Extract<Node, { kind: "split" }>), weights: [3, 1] } };
  const next = lay(of("c"), { ...as("c"), before: followed(wide, (U) => (U === "a" ? "c" : U)) });
  expect(next.tree).toEqual(wide.root);
  expect([...next.views].map(([id, v]) => [id, v.params.group])).toEqual(three.map((m) => [`k7m4~${m.mid}`, "c"]));
});

test("a page an agent puts in the other pane's lane moves there, unless it sits in a panel of the user's own", () => {
  const code = (id: string) => three.map((m) => (m.mid === id ? { ...m, lane: "code" as const } : m));
  expect(shape(lay(code("plan"), { before: arranged }).tree)).toEqual({ x: ["diff* plan", "plot*"], weights: [1, 2] });
  expect(shape(lay(code("plot"), { before: arranged }).tree)).toEqual({ x: ["plan*", "diff*", "plot*"], weights: [3, 1, 2] });
});

test("a page that goes takes its panel with it, and a pane that comes back is as wide beside the others as by default", () => {
  const { tree } = lay([three[0]!, three[1]!], { before: arranged });
  expect(shape(tree)).toEqual({ x: ["plan*", "diff*"], weights: [3, 1] });
  const left = doc(lay([three[1]!], { before: arranged }));
  expect(shape(left.root)).toBe("diff*");
  expect(shape(lay(three, { before: left }).tree)).toEqual({ x: ["plan* plot", "diff*"], weights: [1, 1.4] });
});

test("the page asked for comes to the front of its panel, which keeps its own otherwise", () => {
  const before = doc(lay([page("p", "a"), page("q", "a")]));
  expect(shape(before.root)).toBe("p* q");
  expect(shape(lay([page("p", "a"), page("q", "a")], { before, select: "a~q" }).tree)).toBe("p q*");
});

test("a page dragged into another unit's panel goes back to its own at the next change, the panel staying its unit's", () => {
  const before: Doc = { root: { kind: "split", id: "root", axis: "y", weights: [2, 1], children: [
    { kind: "panel", id: "p:b:left", views: ["b~q"], selected: "b~q" }, { kind: "panel", id: "p:a:left", views: ["a~p", "b~r"], selected: "a~p" }] }, floating: [],
  views: { "a~p": { params: { group: "a", pane: "left" } }, "b~q": { params: { group: "b", pane: "left" } }, "b~r": { params: { group: "b", pane: "left" } } } };
  expect(nodeOf(before, "a")!.id).toBe("p:a:left");
  expect(shape(lay([page("p", "a"), page("q", "b"), page("r", "b")], { before }).tree)).toEqual({ y: ["q* r", "p*"], weights: [2, 1] });
});

test("a node of the workspace is in the unit its pages are of, a range of siblings too, and the whole of it in none", () => {
  const two = doc(lay([...three, page("q", "b")]));
  expect([unitAt(two, "p:a:left"), unitAt(two, "g:a"), unitAt(two, 'range:["p:a:left","p:a:right"]'), unitAt(two, "p:b:left"), unitAt(two, "root"), unitAt(two, null)]).toEqual(["a", "a", "a", "b", null, null]);
  expect(panelsOf(two, "a").map((p) => p.id)).toEqual(["p:a:left", "p:a:right"]);
  expect(panelsOf(two, "gone")).toEqual([]);
});

test("the next tab of a panel wraps round, and one alone has none", () => {
  const two = doc(lay(three));
  expect([tabBeside(two, "p:a:left", 1), tabBeside(two, "p:a:left", -1), tabBeside(two, "p:a:right", 1), tabBeside(two, null, 1)]).toEqual(["a~plot", "a~plot", null, null]);
  const board: Doc = { ...EMPTY, floating: [{ panel: { kind: "panel", id: "board-panel", views: ["x", "y"], selected: "y" } }] };
  expect(tabBeside(board, "board-panel", 1)).toBe("x");
});

const at = (id: string, left: number, top: number, wide = 100, tall = 100) => ({ id, r: { left, top, right: left + wide, bottom: top + tall } });
test("the keyboard goes to the pane beside most of the one it is in, and stays at the last", () => {
  const panes = [at("left", 0, 0, 100, 200), at("top", 110, 0, 100, 60), at("low", 110, 60, 100, 140)];
  expect([paneBeside(panes, "left", 1), paneBeside(panes, "low", -1), paneBeside(panes, "top", -1), paneBeside(panes, "low", 1)]).toEqual(["low", "left", "left", null]);
  expect(paneBeside([at("a", 0, 0), at("far", 220, 0), at("near", 110, 0)], "a", 1)).toBe("near");
});
test("from the session page the keyboard goes to the leftmost pane, and left of them all it goes back there", () => {
  const panes = [at("right", 110, 0), at("left", 0, 0)];
  expect([paneBeside(panes, null, 1), paneBeside(panes, null, -1), paneBeside(panes, "left", -1), paneBeside([], null, 1)]).toEqual(["left", null, null, null]);
});
test("a page minimized gives the keyboard to the panel nearest its own", () => {
  expect(nearestTo(at("", 0, 0).r, [at("far", 500, 0), at("near", 120, 0)])).toBe("near");
  expect(nearestTo(at("", 0, 0).r, [])).toBeNull();
});

test("a layout's signature stays put when only rail fields move, and changes when pages, titles, laid-out units, or floats do", () => {
  const u1 = unit("a", { number: 1, first: 1, state: "busy", context: { used_percentage: 10, total_input_tokens: 1000 } });
  const u1Updated = unit("a", { number: 1, first: 1, state: "idle", context: { used_percentage: 80, total_input_tokens: 9000 }, last: 500 });
  const u2 = unit("b", { number: 2, first: 2 });
  const p1 = page("plan", "a");
  const sig = (over: Partial<Parameters<typeof layoutSignature>[0]> = {}) =>
    layoutSignature({ units: [u1, u2], members: [p1], held: new Set(["a", "b"]), net: NET, top: null, ...over });
  const base = sig();
  expect(sig({ units: [u1Updated, u2] })).toBe(base);
  expect(sig({ members: [p1, page("diff", "a", { lane: "code" })] })).not.toBe(base);
  expect(sig({ members: [page("plan", "a", { title: "renamed" })] })).not.toBe(base);
  expect(sig({ members: [page("plan", "a", { url: "/f/other.html" })] })).not.toBe(base);
  expect(sig({ members: [page("plan", "a", { lane: "code" })] })).not.toBe(base);
  expect(sig({ members: [page("plan", "a", { closed: true })] })).not.toBe(base);
  expect(sig({ members: [page("plan", "a", { tab: "refuses framing" })] })).not.toBe(base);
  expect(sig({ top: { over: "board", id: "b1", url: "/b" } })).not.toBe(base);
  expect(sig({ units: [u1] })).not.toBe(base);
  expect(sig({ held: new Set(["a"]) })).not.toBe(base);
});

test("reordering the rail moves no unit in the layout, even when units share the same first time", () => {
  const u1 = unit("a", { number: 1, first: 100 }), u2 = unit("b", { number: 2, first: 100 }), u3 = unit("c", { number: 3, first: 100 });
  const before = laidOut([u1, u2, u3], new Set(["a", "b", "c"])).map((u) => u.unit);
  const after = laidOut([u3, u1, u2], new Set(["a", "b", "c"])).map((u) => u.unit);
  expect(after).toEqual(before);
});
