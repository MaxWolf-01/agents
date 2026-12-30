// Where the pages of the units stand in the workspace, rebuilt from the state at every change.
import type { Row } from "./contract.ts";
import { pageTitle, shown, type Page } from "./pages.ts";
import { lasting, type Net } from "./hosts.ts";
import type { Placed } from "./rail.ts";

/** The workspace's document, as trellis has it. */
export interface Panel {
  kind: "panel";
  id: string;
  views: string[];
  selected: string | null;
}
export interface Split {
  kind: "split";
  id: string;
  axis: "x" | "y";
  children: Node[];
  weights: number[];
}
export type Node = Panel | Split;
export interface Doc {
  root: Node | null;
  floating: readonly { panel: Panel }[];
  views: Record<string, { params: { group?: string; pane?: Pane } }>;
}

/** A unit is two panes side by side, each a panel whose tabs are pages: its higher levels (concept and output) on the left, its code on the
 * right. Its session page is in the session sidebar, never here. */
const PANES = ["left", "right"] as const;
export type Pane = (typeof PANES)[number];
const PANE_WEIGHT: Record<Pane, number> = { left: 1, right: 1.4 }; // a diffview lays out wide
const paneOf = (m: Pick<Page, "lane">): Pane => (m.lane === "code" ? "right" : "left");

/** The units in the layout: every numbered one, and the one you are in. They stack in the order they first appeared, so the rail reordering
 * moves no page. */
export const laidOut = <U extends Pick<Row, "number" | "unit" | "first">>(units: readonly U[], current: string | null): U[] =>
  units.filter((u) => u.number || u.unit === current).sort((a, b) => a.first - b.first || (a.unit < b.unit ? -1 : a.unit > b.unit ? 1 : 0));

const leaves = (n: Node): string[] => (n.kind === "panel" ? n.views : n.children.flatMap(leaves));
const panelsIn = (n: Node): Panel[] => (n.kind === "panel" ? [n] : n.children.flatMap(panelsIn));
const find = (n: Node | null, id: string): Node | null => (!n ? null : n.id === id ? n : n.kind === "split" ? n.children.map((c) => find(c, id)).find(Boolean) ?? null : null);

/** The unit most of a subtree's pages are of, its own ids breaking a tie: a page dragged in from another unit does not take it over. */
function groupOf(doc: Doc, n: Node): string | null {
  const score = new Map<string, number>();
  for (const v of leaves(n)) {
    const g = doc.views[v]?.params.group;
    const name = v.slice(0, v.lastIndexOf("~")); // the unit's lasting one (vid)
    if (g) score.set(g, (score.get(g) ?? (n.id === `g:${name}` || n.id.startsWith(`p:${name}:`) ? 0.5 : 0)) + 1);
  }
  return [...score].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}
export const nodeOf = (doc: Doc, U: string | null): Node | null =>
  (doc.root?.kind === "split" && doc.root.id === "root" ? doc.root.children : [doc.root]).find((n) => n && groupOf(doc, n) === U) ?? null;
export const panelsOf = (doc: Doc, U: string | null): Panel[] => { const n = nodeOf(doc, U); return n ? panelsIn(n) : []; };

/** The unit a node of the document is in, a range of a split's children (what trellis frames siblings as) too. */
export function unitAt(doc: Doc, id: string | null | undefined): string | null {
  if (!id || id === "root") return null;
  const n = find(doc.root, id.startsWith("range:") ? JSON.parse(id.slice(6))[0] : id);
  return n && groupOf(doc, n);
}

/** The page of the panel `step` tabs on, wrapping round; null where it holds no other. */
export function tabBeside(doc: Doc, panel: string | null, step: 1 | -1): string | null {
  const p = panel ? find(doc.root, panel) ?? doc.floating.map((f) => f.panel).find((x) => x.id === panel) : null;
  return p?.kind === "panel" && p.views.length > 1 ? p.views[(p.views.indexOf(p.selected!) + step + p.views.length) % p.views.length]! : null;
}

/** The user's arrangement of a unit (panes resized, a page dragged beside another): the unit's subtree of the document, with the pane each
 * page was in. */
export interface Arrangement {
  tree: Node;
  panes?: Record<string, Pane | undefined>;
}
export function arrangementIn(doc: Doc, U: string): Arrangement | null {
  const n = nodeOf(doc, U), own = n ? leaves(n).filter((v) => doc.views[v]?.params.group === U) : [];
  const tree = n && prune(n, (v) => own.includes(v));
  return tree && { tree, panes: Object.fromEntries(own.map((v) => [v, doc.views[v]!.params.pane])) };
}

/** What is left of a tree holding only the views `stays` keeps: a panel with none goes, and a split of one child is that child. */
function prune(n: Node, stays: (view: string, panel: Panel) => boolean): Node | null {
  if (n.kind === "panel") {
    const views = n.views.filter((v) => stays(v, n));
    return views.length ? { ...n, views, selected: views.includes(n.selected!) ? n.selected : views[0]! } : null;
  }
  const kids = n.children.map((c) => prune(c, stays)), children = kids.filter((k) => k !== null);
  return children.length > 1 ? { ...n, children, weights: n.weights.filter((_, i) => kids[i]) } : children[0] ?? null;
}

type PaneAt = (view: string) => Pane;
/** A column's place among the panes: its pane panel's, else that of the leftmost page's pane in it. */
const rankOf = (n: Node, paneAt: PaneAt): number => {
  const own = n.kind === "panel" ? PANES.findIndex((p) => n.id.endsWith(`:${p}`)) : -1;
  return own >= 0 ? own : Math.min(...leaves(n).map((v) => PANES.indexOf(paneAt(v))));
};
const sum = (xs: readonly number[]): number => xs.reduce((a, b) => a + b, 0);

/** A page goes into its pane's panel. A pane without one gets one, among the unit's columns in pane order, as wide beside them as the pane
 * is by default. */
function placed(tree: Node | null, name: string, m: Page, paneAt: PaneAt): Node {
  const pane = paneOf(m), id = `p:${name}:${pane}`, weight = (n: Node) => PANE_WEIGHT[PANES[rankOf(n, paneAt)]!];
  const panel: Panel = { kind: "panel", id, views: [m.id], selected: m.id };
  if (!tree) return panel;
  if (find(tree, id)) return within(tree, id, m.id);
  const row: Split = tree.kind === "split" && tree.axis === "x" && tree.id === `g:${name}` ? tree
    : { kind: "split", id: `g:${name}`, axis: "x", children: [tree], weights: [weight(tree)] };
  const after = row.children.findIndex((c) => rankOf(c, paneAt) > PANES.indexOf(pane)), at = after < 0 ? row.children.length : after;
  const scale = sum(row.weights) / sum(row.children.map(weight));
  return { ...row, children: row.children.toSpliced(at, 0, panel), weights: row.weights.toSpliced(at, 0, PANE_WEIGHT[pane] * scale) };
}
const within = (n: Node, id: string, view: string): Node =>
  n.kind === "split" ? { ...n, children: n.children.map((c) => within(c, id, view)) } : n.id === id ? { ...n, views: [...n.views, view] } : n;

/** A unit's pages in the arrangement kept of it: a page no longer shown leaves it, a page not in it goes to its pane's panel, and so does
 * one an agent has put in a lane of the other pane since, unless it sits in a panel of the user's own. */
function treeOf(name: string, pages: readonly Page[], kept: Arrangement | null): Node | null {
  const panes = new Map(pages.map((m) => [m.id, paneOf(m)])), paneAt = (v: string) => panes.get(v)!;
  const moved = (v: string, panel: Panel) => panel.id.startsWith(`p:${name}:`) && !!kept!.panes?.[v] && kept!.panes[v] !== panes.get(v);
  let tree = kept && prune(kept.tree, (v, panel) => panes.has(v) && !moved(v, panel));
  for (const m of pages) if (!tree || !leaves(tree).includes(m.id)) tree = placed(tree, name, m, paneAt);
  return tree;
}

/** The document with each page in the unit that `now` says its unit is by now. */
export const followed = (doc: Doc, now: (U: string) => string): Doc => ({ ...doc, views: Object.fromEntries(Object.entries(doc.views).map(([id, v]) =>
  [id, v.params.group ? { ...v, params: { ...v.params, group: now(v.params.group) } } : v])) });

/** What the workspace holds of a page. */
export interface View {
  type: "diff" | "page";
  id: string;
  title: string;
  params: { url: string; group: string; ticket: string | null; kind: string; pane: Pane };
}
export interface Laid {
  tree: Node | null;
  views: ReadonlyMap<string, View>;
}
function visibleViews(s: { units: readonly Placed[]; members: readonly Page[]; current: string | null; net: Net }) {
  const byGroup = new Map<string, Page[]>();
  for (const m of s.members) {
    if (m.kind === "session" || !shown(m) || m.tab) continue;
    let list = byGroup.get(m.group);
    if (!list) byGroup.set(m.group, list = []);
    list.push(m);
  }
  return laidOut(s.units, s.current).map((u) => {
    const U = u.unit;
    const pages = (byGroup.get(U) ?? []).sort((a, b) => a.first - b.first);
    const views: View[] = pages.map((m) => ({ type: m.lane === "code" ? "diff" : "page", id: m.id, title: pageTitle(s.net, s.units, m),
      params: { url: m.url, group: U, ticket: m.ticket, kind: m.kind, pane: paneOf(m) } }));
    return { unit: U, lasts: lasting(u), pages, views };
  });
}

export function layoutSignature(s: { units: readonly Placed[]; members: readonly Page[]; current: string | null; net: Net;
  top: { over?: string | null; id: string; url: string } | null }): string {
  const parts: string[] = [s.top ? `${s.top.over ?? ""}\u0001${s.top.id}\u0001${s.top.url}` : ""];
  for (const { unit: U, views } of visibleViews(s)) {
    parts.push(views.length ? `${U}:${views.map((v) => `${v.id}\u0001${v.type}\u0001${v.title}\u0001${v.params.url}\u0001${v.params.ticket ?? ""}\u0001${v.params.kind}\u0001${v.params.pane}`).join("\u0002")}` : U);
  }
  return parts.join("\u0000");
}

export function layoutOf(s: { units: readonly Placed[]; members: readonly Page[]; current: string | null; net: Net; before: Doc;
  /** The arrangement this browser keeps of a unit the document does not hold. */
  stored: (U: string) => Arrangement | null;
  /** The page to bring to the front of its panel. */
  select?: string | undefined }): Laid {
  const inFront = (n: Node): Node => n.kind === "split" ? { ...n, children: n.children.map(inFront) } : n.views.includes(s.select!) ? { ...n, selected: s.select! } : n;
  const views = new Map<string, View>();
  const rows = visibleViews(s).flatMap(({ unit: U, lasts, pages, views: unitViews }) => {
    for (const v of unitViews) views.set(v.id, v);
    const tree = treeOf(lasts, pages, arrangementIn(s.before, U) ?? s.stored(U));
    return tree ? [inFront(tree)] : [];
  });
  if (rows.length < 2) return { tree: rows[0] ?? null, views };
  const was = s.before.root, kept = was?.kind === "split" && was.id === "root" && was.weights.length === rows.length;
  return { tree: { kind: "split", id: "root", axis: "y", children: rows, weights: kept ? was.weights : rows.map(() => 1) }, views };
}

/** Where a panel stands on the screen. */
export interface At {
  id: string;
  r: { left: number; right: number; top: number; bottom: number };
}
const mid = ({ r }: At) => ({ x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 });
/** The pane left or right of the one the keyboard is in, the one beside most of it first, by where a unit's panes stand; from none of them,
 * as from the session page, right goes to the leftmost. null where the way ends, which left of them all is at the session page. */
export function paneBeside(panes: readonly At[], from: string | null, step: 1 | -1): string | null {
  const here = panes.find((p) => p.id === from);
  if (!here) return step < 0 ? null : panes.toSorted((a, b) => mid(a).x - mid(b).x || mid(a).y - mid(b).y)[0]?.id ?? null;
  const at = mid(here), overlap = ({ r }: At) => Math.max(0, Math.min(r.bottom, here.r.bottom) - Math.max(r.top, here.r.top));
  return panes.filter((p) => p !== here && (mid(p).x - at.x) * step > 1)
    .sort((a, b) => overlap(b) - overlap(a) || Math.abs(mid(a).x - at.x) - Math.abs(mid(b).x - at.x))[0]?.id ?? null;
}
/** The panel nearest the place of one that went. */
export function nearestTo(gone: At["r"], panels: readonly At[]): string | null {
  const from = mid({ id: "", r: gone }), far = (p: At) => Math.hypot(mid(p).x - from.x, mid(p).y - from.y);
  return panels.toSorted((a, b) => far(a) - far(b))[0]?.id ?? null;
}
