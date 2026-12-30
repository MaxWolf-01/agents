// The lines of a file's hunks: opened further into the file, applied to a version of it, and laid out as rows.
import type { FileDiff, Hunk, Line, Opened, Side, Texts } from "./data.ts";
import { changed } from "./files.ts";
import { wordDiff, type Span } from "./linediff.ts";

/** How many lines one press opens. */
export const STEP = 20;

/** This version of a file whose length is known, as lines. */
function contentOf(f: FileDiff, texts: Texts): string[] {
  return f.content ??= f.text != null ? texts[f.text]! : applyHunks(texts[f.old!]!, f.hunks) || [];
}
/** The old and the new line number just past the hunk. */
function hunkEnd(hk: Hunk): [number, number] {
  let on = hk.os, nn = hk.ns;
  for (const ln of hk.lines) { if (ln[1] != null) on++; if (ln[2] != null) nn++; }
  return [on, nn];
}
/** How many unchanged lines stand between the hunk before, or the file's start, and this one. */
export function gapAbove(f: FileDiff, hi: number): number {
  return f.hunks[hi]!.ns - (hi > 0 ? hunkEnd(f.hunks[hi - 1]!)[1] : 1);
}
/** How many stand between this one and the next, or the file's end; none where its length is not known. */
export function gapBelow(f: FileDiff, hi: number): number {
  const to = hi + 1 < f.hunks.length ? f.hunks[hi + 1]!.ns : f.length != null ? f.length + 1 : 0;
  return Math.max(0, to - hunkEnd(f.hunks[hi]!)[1]);
}
/** Moves up to n lines of a gap into the hunk below it or above it, so all that reads the hunk has them as any context line, and hunk
 * indices never shift. The answer is how many moved. */
export function expandAbove(f: FileDiff, hi: number, n: number, texts: Texts): number {
  n = Math.min(n, f.length != null ? gapAbove(f, hi) : 0);
  if (n <= 0) return 0;
  const content = contentOf(f, texts), hk = f.hunks[hi]!, off = hk.ns - hk.os, rows: Line[] = [];
  for (let no = hk.ns - n; no < hk.ns; no++) rows.push([0, changed(f) ? no - off : null, no, content[no - 1]!]);
  hk.lines.unshift(...rows);
  hk.ns -= n; hk.os -= n;
  return n;
}
export function expandBelow(f: FileDiff, hi: number, n: number, texts: Texts): number {
  n = Math.min(n, f.length != null ? gapBelow(f, hi) : 0);
  if (n <= 0) return 0;
  const content = contentOf(f, texts), hk = f.hunks[hi]!, [on, nn] = hunkEnd(hk);
  for (let i = 0; i < n; i++) hk.lines.push([0, changed(f) ? on + i : null, nn + i, content[nn + i - 1]!]);
  return n;
}
/** Whether there is more of a file to show than its hunks do, or all of it is open and can be closed. */
export const opensWhole = (f: FileDiff): boolean => f.length != null && (!!f.before || f.hunks.some((_, hi) => gapAbove(f, hi) > 0 || gapBelow(f, hi) > 0));
/** Opens the whole file, or takes its hunks back to what was open before; the answer is what is open around them now. */
export function openWhole(f: FileDiff, was: Opened | undefined, texts: Texts): Opened {
  f.before ??= structuredClone(f.hunks);
  f.hunks.forEach((_, hi) => expandAbove(f, hi, Infinity, texts));
  expandBelow(f, f.hunks.length - 1, Infinity, texts);
  return { h: was?.h ?? {}, all: true };
}
export function closeWhole(f: FileDiff, was: Opened | undefined): Opened | null {
  f.hunks.forEach((hk, hi) => Object.assign(hk, f.before![hi]));
  delete f.before;
  const h = was?.h ?? {};
  return Object.keys(h).length ? { h, all: false } : null;
}
/** Opens on a file as the page loads it what was open around its hunks; a hunk the diff no longer has is passed over. */
export function reopen(f: FileDiff, e: Opened, texts: Texts): void {
  if (f.length == null) return;
  for (const [hi, [above, below]] of Object.entries(e.h || {})) {
    if (!f.hunks[+hi]) continue;
    expandAbove(f, +hi, above, texts);
    expandBelow(f, +hi, below, texts);
  }
  if (e.all) openWhole(f, e, texts);
}
/** What is open around a file's hunks once this many more lines are. */
export function widened(e: Opened | undefined, hi: number, above: number, below: number): Opened {
  const [a, b] = e?.h[hi] ?? [0, 0];
  return { h: { ...e?.h, [hi]: [a + above, b + below] }, all: e?.all ?? false };
}
/** Why nothing opens around a file's hunks. */
export const nothingToOpen = (f: FileDiff): string =>
  !f.hunks.length ? "nothing to expand: this card has no lines"
    : f.status === "added" || f.status === "deleted" ? "nothing to expand: the diff already holds this whole file"
    : "nothing to expand: this page has no copy of the file (unreadable, or over the size limit, when it was rendered)";

// ---- a diff applied

/** A diff applied to a version of the file; false where its lines are not there. Strict, the diff applies to the version it was made on, exactly
 * where it says. Loose, as patch applies it to a version it was not made on: a hunk may sit some lines away, and failing that, may drop up to
 * two lines of context at either end. */
export function applyHunks(old: readonly string[], hunks: readonly Hunk[], loose = false): string[] | false {
  const out: string[] = [];
  let i = 0, drift = 0;
  for (const hk of hunks) {
    let placed = null;
    for (let fuzz = 0; fuzz <= (loose ? 2 : 0) && !placed; fuzz++) placed = placeHunk(old, hk, fuzz, loose ? drift : null, i);
    if (!placed) return false;
    drift = placed.start - placed.stated;
    while (i < placed.start) out.push(old[i++]!);
    for (const [kind, , , text] of placed.lines) {
      if (kind !== 1) i++;
      if (kind !== 2) out.push(text);
    }
  }
  while (i < old.length) out.push(old[i++]!);
  return out;
}
/** Where a hunk's lines, less `fuzz` lines of context at either end, sit in `old`: at the line it names, or with a drift given, the nearest place
 * at or after `from`. */
function placeHunk(old: readonly string[], hk: Hunk, fuzz: number, drift: number | null, from: number): { start: number; lines: Line[]; stated: number } | null {
  let a = 0, b = hk.lines.length;
  while (a < fuzz && a < b && hk.lines[a]![0] === 0) a++;
  while (b > a && hk.lines.length - b < fuzz && hk.lines[b - 1]![0] === 0) b--;
  const lines = hk.lines.slice(a, b), want = lines.filter((ln) => ln[0] !== 1).map((ln) => ln[3]);
  // git numbers a hunk with no old lines by the line it follows
  const stated = (hk.lines.some((ln) => ln[1] != null) ? hk.os - 1 : hk.os) + a;
  const fits = (p: number) => p >= from && p + want.length <= old.length && want.every((t, k) => old[p + k] === t);
  let start = -1;
  if (drift == null) start = fits(stated) ? stated : -1;
  else for (let d = 0, at = stated + drift; d <= old.length && start < 0; d++) start = fits(at - d) ? at - d : d && fits(at + d) ? at + d : -1;
  return start < 0 ? null : { start, lines, stated };
}

// ---- the rows of a hunk

export interface Cell {
  kind: "number" | "code";
  cls?: "add" | "del" | "none";
  /** A number's side and line; a number without them stands for no line. */
  side?: Side;
  no?: number;
  text?: string;
  /** The parts of the text that differ from the line it stands against. */
  marks?: Span[];
}
export interface Row {
  cls?: "add" | "del" | "split";
  cells: Cell[];
}
/** The hunk as rows of cells: the old version beside the new one, or one column of code with what was removed above what was added. */
export function rowsOf(hunk: Hunk, split: boolean): Row[] {
  const number = (side: Side, no: number | null): Cell => ({ kind: "number", ...(no != null && { side, no }) });
  const code = (ln: Line, marks: Span[] = []): Cell => ({ kind: "code", text: ln[3], marks });
  return pairs(hunk).flatMap((pair): Row[] => {
    if ("both" in pair) {
      const [, on, nn] = pair.both;
      return [{ cells: split ? [number("old", on), code(pair.both), number("new", nn), code(pair.both)] : [number("old", on), number("new", nn), code(pair.both)] }];
    }
    const { del, add } = pair, [was, now] = del && add ? wordDiff(del[3], add[3]) : [[], []];
    if (split) {
      const half = (side: Side, ln: Line | null, no: number | null, marks: Span[], cls: "add" | "del"): Cell[] =>
        ln ? [{ ...number(side, no), cls }, { ...code(ln, marks), cls }] : [{ kind: "number" }, { kind: "code", cls: "none" }];
      return [{ cls: "split", cells: [...half("old", del, del && del[1], was, "del"), ...half("new", add, add && add[2], now, "add")] }];
    }
    return [...(del ? [{ cls: "del" as const, cells: [number("old", del[1]), { kind: "number" as const }, code(del, was)] }] : []),
      ...(add ? [{ cls: "add" as const, cells: [{ kind: "number" as const }, number("new", add[2]), code(add, now)] }] : [])];
  });
}
type Pair = { both: Line } | { del: Line | null; add: Line | null };
/** Each line both versions have, and between those the removed lines against the added ones, in order. */
function pairs(hunk: Hunk): Pair[] {
  const out: Pair[] = [];
  let dels: Line[] = [], adds: Line[] = [];
  const flush = () => {
    for (let k = 0; k < Math.max(dels.length, adds.length); k++) out.push({ del: dels[k] ?? null, add: adds[k] ?? null });
    dels = []; adds = [];
  };
  for (const ln of hunk.lines) {
    if (ln[0] === 2) dels.push(ln);
    else if (ln[0] === 1) adds.push(ln);
    else { flush(); out.push({ both: ln }); }
  }
  flush();
  return out;
}

/** What a press on a gap's button opens: into which hunk, which way, how many lines, and the hunk that stays where it is on screen. */
export interface Opens {
  label: string;
  /** The key that does the same with the keyboard on that hunk. */
  key: "[" | "]" | "{" | "}";
  hi: number;
  dir: 1 | -1;
  lines: number;
  holds?: number;
}
export interface Gap {
  lines: number;
  opens: Opens[];
}
/** The folded lines over a hunk, and under the last one: ↓ goes on from the hunk above, ↑ reaches up from the one below, ⇕ opens all of it. */
export function gapsOf(f: FileDiff, hi: number): { above: Gap | null; below: Gap | null } {
  const above = gapAbove(f, hi), below = hi === f.hunks.length - 1 ? gapBelow(f, hi) : 0, known = f.length != null;
  return {
    above: above > 0 ? { lines: above, opens: !known ? [] : [
      ...(hi > 0 ? [{ label: `↓ ${STEP}`, key: "]" as const, hi: hi - 1, dir: 1 as const, lines: STEP, holds: hi }] : []),
      { label: `↑ ${STEP}`, key: "[", hi, dir: -1, lines: STEP },
      { label: "⇕ all", key: "{", hi, dir: -1, lines: Infinity }] } : null,
    below: below > 0 ? { lines: below, opens: !known ? [] : [
      { label: `↓ ${STEP}`, key: "]", hi, dir: 1, lines: STEP },
      { label: "⇕ all", key: "}", hi, dir: 1, lines: Infinity }] } : null,
  };
}
/** Whether the hunk goes on where the one before it ends, its gap fully open. */
export const joined = (f: FileDiff, hi: number): boolean => hi > 0 && gapAbove(f, hi) === 0;
