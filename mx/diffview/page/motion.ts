// Where the keyboard goes: from stop to stop, a page at a time inside a hunk, and over the lines of one.
import { foldHolding, foldKey, foldOf, holds, type Fold, type Placed, type Stop } from "./files.ts";
import type { Ref } from "./annotations.ts";
import type { Side } from "./data.ts";

/** How the cards stand on the page, by file key. */
export interface Standing {
  hidden(key: string): boolean;
  closed(key: string): boolean;
  folded: readonly Fold[];
}
/** The stops, as places in the view's hunks: every hunk of an open file; a closed file is one stop, never opened on the way, and so is a folded
 * directory. */
export function stopsOf(hunks: readonly Stop[], { hidden, closed, folded }: Standing): number[] {
  const out: number[] = [];
  let last: string | null = null;
  hunks.forEach(({ x }, i) => {
    if (hidden(x.f.key)) return;
    const fold = foldHolding(folded, x), unit = fold ? "fold " + foldKey(fold) : closed(x.f.key) ? "file " + x.f.key : null;
    if (unit === null || unit !== last) out.push(i);
    last = unit;
  });
  return out;
}
export type By = "hunk" | "file" | "dir";
/** The stop a step comes to; null where nothing lies that way. By file or directory it is the first stop of the next one that way. */
export function step(hunks: readonly Stop[], stops: readonly number[], from: number, dir: number, by: By): number | null {
  if (from < 0) return (dir > 0 ? stops[0] : stops.at(-1)) ?? null;
  const unit = (i: number) => { const { x } = hunks[i]!; return by === "hunk" ? i : by === "file" ? x.f.key : foldKey(foldOf(x)); };
  const next = (dir > 0 ? stops.filter((i) => i > from) : stops.filter((i) => i < from).reverse()).find((i) => unit(i) !== unit(from));
  return next === undefined ? null : stops.find((i) => unit(i) === unit(next))!;
}
/** Where the keyboard goes on to once a directory is folded: the first stop past the last file it holds, else the directory itself. */
export function pastFold(all: readonly Placed[], hunks: readonly Stop[], stops: readonly number[], fold: Fold): number | null {
  const last = all.findLastIndex((x) => holds(fold, x)), at = (i: number) => all.findIndex((x) => x.f === hunks[i]!.x.f);
  return stops.find((i) => at(i) > last) ?? stops.find((i) => holds(fold, hunks[i]!.x)) ?? null;
}

/** Where something stands in the window, whose sticky headers take the first `under` pixels of its height. */
export interface Seen {
  top: number;
  bottom: number;
  under: number;
  height: number;
}
/** How far to scroll to read on in a hunk that runs past the window's edge that way, a page as in less, never past its end; null once its end
 * has been on screen. */
export function pageOn({ top, bottom, under, height }: Seen, dir: number): number | null {
  const page = Math.max(40, (height - under) * 0.85);
  if (dir > 0 && bottom > height + 1) return Math.min(page, bottom - height);
  if (dir < 0 && top < under - 1) return -Math.min(page, under - top);
  return null;
}
/** How arriving at a hunk scrolls: one that fits sits in the middle, one that does not starts right under the headers, by this many pixels. */
export const arriveBy = ({ top, bottom, under, height }: Seen): "center" | number => (bottom - top <= height - under ? "center" : top - under);

/** The pointer went far enough between press and release to be a drag. */
export const isDrag = (from: readonly [number, number], to: readonly [number, number]): boolean => Math.hypot(to[0] - from[0], to[1] - from[1]) > 4;

// ---- the line cursor

/** A row of the hunk with a number: the new side's, or the old one's where the line was removed. */
export interface Numbered {
  side: Side;
  no: number;
}
export interface Cursor {
  rows: readonly Numbered[];
  cur: number;
  /** Where a range started; null while one line is picked. */
  anchor: number | null;
}
/** Where the cursor starts: the first changed line on screen, else the first on screen, else the first changed one, else the first. */
export function firstLine(rows: readonly { edited: boolean; seen: boolean }[]): number {
  const tries = [(r: typeof rows[number]) => r.edited && r.seen, (r: typeof rows[number]) => r.seen, (r: typeof rows[number]) => r.edited];
  return tries.map((is) => rows.findIndex(is)).find((i) => i >= 0) ?? 0;
}
export const moved = (c: Cursor, dir: number): number => Math.max(0, Math.min(c.cur + dir, c.rows.length - 1));
/** The picked lines as a comment has them: on the new side, or on the old one where all of them were removed. */
export function picked({ rows, cur, anchor }: Cursor): Pick<Ref, "side" | "start" | "end"> {
  const [a, b] = [anchor ?? cur, cur].sort((m, n) => m - n) as [number, number], of = rows.slice(a, b + 1);
  const side = of.some((r) => r.side === "new") ? "new" : "old", nos = of.filter((r) => r.side === side).map((r) => r.no);
  return { side, start: Math.min(...nos), end: Math.max(...nos) };
}

/** What Escape leaves: the innermost of what is open. */
export const LEAVABLE = ["typing", "filter", "asked", "lines", "tree", "history", "annotation"] as const;
export type Leavable = typeof LEAVABLE[number];
export const innermost = (open: Readonly<Record<Leavable, unknown>>): Leavable | null => LEAVABLE.find((what) => open[what]) ?? null;
