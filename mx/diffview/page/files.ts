// Which files a view shows, in which order, and what their directories, the tree and the filter make of them.
import type { FileDiff, Hunk, Source } from "./data.ts";

/** A file with the source it is in, and that source's place on the page. */
export interface Placed<S extends Source = Source> {
  s: S;
  si: number;
  f: FileDiff;
}
/** Where the keyboard can stop: a hunk, or a card without hunks, at hunk index -1. */
export interface Stop {
  x: Placed;
  hk: Hunk | null;
  hi: number;
}
export interface View<S extends Source = Source> {
  sources: S[];
  all: Placed<S>[];
  hunks: Stop[];
  churnMax: number;
  totals: { files: number; adds: number; dels: number };
}

/** An untouched file is on the page because a note put it there. */
export const changed = (f: Pick<FileDiff, "status">): boolean => f.status !== "untouched";

const NAME_ORDER = new Intl.Collator("en", { numeric: true, sensitivity: "base" });
/** The tree's order, read top to bottom, which everything that lists files follows: the changed files, then the untouched ones; within a
 * directory its own files, then its subdirectories; names compare without case, digits as numbers. */
export function treeOrder(a: Pick<FileDiff, "path" | "status">, b: Pick<FileDiff, "path" | "status">): number {
  if (changed(a) !== changed(b)) return changed(a) ? -1 : 1;
  const pa = a.path.split("/"), pb = b.path.split("/");
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    const fileA = i === pa.length - 1, fileB = i === pb.length - 1;
    if (fileA !== fileB) return fileA ? -1 : 1;
    // names equal but for case are still two entries in the tree; code units keep them apart
    const c = NAME_ORDER.compare(pa[i]!, pb[i]!) || (pa[i]! < pb[i]! ? -1 : pa[i]! > pb[i]! ? 1 : 0);
    if (c) return c;
  }
  return 0;
}

/** What the page shows: the full diff, or a lens on some commits. Each view names its files by keys of its own, so a mark or opened context in
 * one never applies to another. Sorts the sources' files, and names them and their hunks, in place. */
export function viewOf<S extends Source>(sources: S[], keyOf: (s: S, si: number, path: string) => string): View<S> {
  sources.forEach((s, si) => s.files.sort(treeOrder).forEach((f) => { f.key = keyOf(s, si, f.path); }));
  const all = sources.flatMap((s, si) => s.files.map((f) => ({ s, si, f })));
  const hunks = all.flatMap((x): Stop[] => x.f.hunks.length ? x.f.hunks.map((hk, hi) => ({ x, hk, hi })) : [{ x, hk: null, hi: -1 }]);
  for (const { x, hk } of hunks) {
    if (!hk) continue;
    hk.at = changed(x.f) ? `@@ −${hk.os} +${hk.ns}` : `L${hk.ns}`;
    hk.label = hk.at + (hk.header ? "  " + hk.header : "");
  }
  return { sources, all, hunks, churnMax: Math.max(...all.map((x) => x.f.adds + x.f.dels), 1), totals: {
    files: all.filter((x) => changed(x.f)).length, ...sums(all.map((x) => x.f)) } };
}
export const sums = (files: readonly Pick<FileDiff, "adds" | "dels">[]): { adds: number; dels: number } =>
  ({ adds: files.reduce((n, f) => n + f.adds, 0), dels: files.reduce((n, f) => n + f.dels, 0) });

/** How wide a churn bar of `room` pixels is, beside the most changed file, and how much of it is additions, in percent. */
export function churn(adds: number, dels: number, max: number, room = 52): { width: number; adds: string; dels: string } {
  const total = adds + dels || 1, w = Math.max(0.08, Math.sqrt(total / max)), part = (n: number) => (100 * n / total).toFixed(1);
  return { width: Math.round(room * Math.min(1, w)), adds: part(adds), dels: part(dels) };
}

/** Its directory with the slash after it, empty for a file at the root. */
export const dirOfPath = (path: string): string => path.slice(0, path.lastIndexOf("/") + 1);

// ---- the tree

export interface Dir {
  name: string;
  /** Its path from the root, with the slash after it. */
  dir: string;
  files: FileDiff[];
  dirs: Dir[];
}
/** The directories of files given in the tree's order, each with its own files and directories in that order. */
export function treeOf(files: readonly FileDiff[]): Dir {
  const root: Dir = { name: "", dir: "", files: [], dirs: [] };
  for (const f of files) {
    let at = root;
    for (const name of f.path.split("/").slice(0, -1)) {
      let next = at.dirs.find((d) => d.name === name);
      if (!next) at.dirs.push(next = { name, dir: `${at.dir}${name}/`, files: [], dirs: [] });
      at = next;
    }
    at.files.push(f);
  }
  return root;
}

// ---- folded directories

/** A directory folded in the tree and on the page, in the changed files of a source or in its untouched ones. The root has no row in the
 * tree, so folding it takes its own files alone. */
export interface Fold {
  si: number;
  changed: boolean;
  dir: string;
}
export const foldKey = (fold: Fold): string => [fold.si, fold.changed, fold.dir].join(":");
/** The directory a file stands in, as the tree heads it. */
export const foldOf = (x: Placed): Fold => ({ si: x.si, changed: changed(x.f), dir: dirOfPath(x.f.path) });
export const holds = (fold: Fold, x: Placed): boolean => x.si === fold.si && changed(x.f) === fold.changed
  && (fold.dir ? x.f.path.startsWith(fold.dir) : !x.f.path.includes("/"));
/** The outermost folded directory a file is in. */
export function foldHolding(folded: Iterable<Fold>, x: Placed): Fold | null {
  let out: Fold | null = null;
  for (const fold of folded) if (holds(fold, x) && (!out || fold.dir.length < out.dir.length)) out = fold;
  return out;
}

// ---- the filter

const inPath = (f: FileDiff, q: string): boolean => f.path.toLowerCase().includes(q);
export const FILTERS = {
  path: { title: "by path", match: inPath },
  text: { title: "by path or any line of the diff", match: (f: FileDiff, q: string) => inPath(f, q) || f.hunks.some((hk) => hk.lines.some((ln) => ln[3].toLowerCase().includes(q))) },
  fuzzy: { title: "by the letters typed, in order, anywhere in the path", match: (f: FileDiff, q: string) => {
    let i = 0;
    for (const ch of f.path.toLowerCase()) if (ch === q[i]) i++;
    return i >= q.length;
  } },
};
export type FilterMode = keyof typeof FILTERS;
/** Whether a file stays on the page with these words in the filter. */
export function passes(f: FileDiff, mode: FilterMode, words: string): boolean {
  const q = words.trim().toLowerCase();
  return !q || FILTERS[mode].match(f, q);
}
