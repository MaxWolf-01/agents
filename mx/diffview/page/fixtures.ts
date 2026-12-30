// What the tests of these modules are given.
import { placedNotes, type Reviewed } from "./annotations.ts";
import type { Comment, Commit, FileDiff, Line, Note, Source, Texts } from "./data.ts";
import { viewOf, type View } from "./files.ts";
import { diffHunks } from "./linediff.ts";

export const lines = (n: number, name = "line"): string[] => Array.from({ length: n }, (_, i) => `${name} ${i + 1}`);
export const file = (path: string, over: Partial<FileDiff> = {}): FileDiff => ({ path, oldPath: null, status: "added", mode: "100644", adds: 1, dels: 0,
  binary: false, lang: null, hunks: [{ os: 0, ns: 1, header: "", lines: [[1, null, 1, path]] }], key: "", ...over });
/** A file changed from `old` to `now`, as git shows it, its old text in `texts` under its path. */
export function edited(path: string, old: string[], now: string[], over: Partial<FileDiff> = {}): FileDiff {
  const hunks = diffHunks(old, now, 3), count = (kind: Line[0]) => hunks.reduce((n, hk) => n + hk.lines.filter((ln) => ln[0] === kind).length, 0);
  return file(path, { status: "modified", hunks, adds: count(1), dels: count(2), old: path, length: now.length, ...over });
}
/** A file the diff leaves alone, open around the lines a note is on. */
export const untouched = (path: string, text: string[], from: number, to: number): FileDiff => file(path, { status: "untouched", adds: 0, dels: 0, text: path, length: text.length,
  hunks: [{ os: from, ns: from, header: "", lines: text.slice(from - 1, to).map((t, i): Line => [0, null, from + i, t]) }] });
export const source = (files: FileDiff[], over: Partial<Source> = {}): Source => ({ label: "repo", kind: "git", detail: "base..HEAD", root: "/repo", spec: "/repo@1..2", files, commits: null, ...over });
export const full = (...sources: Source[]): View => viewOf(sources, (_, si, path) => `${si}:${path}`);
/** Its date names no zone, so it is 10:00 wherever the test runs. */
export const commit = (short: string, files: FileDiff[], over: Partial<Commit> = {}): Commit => ({ short, author: "a", date: "2026-03-02T10:00:00", subject: `subject of ${short}`, body: "",
  files: files.map((f) => ({ blobs: ["", `${short}:${f.path}`], ...f })), ...over });

export const remark = (id: number, over: Partial<Comment> = {}): Comment => ({ id, fileKey: "0:b.txt", hi: 0, side: "new", start: 3, end: 3, text: `comment ${id}`, excerpt: ["+ three"], ...over });
export function reviewed(view: View, notes: Note[] = [], comments: Comment[] = [], over: Partial<Reviewed> = {}): Reviewed {
  return { comments, verdict: new Map(), seen: new Map(), notes: placedNotes(notes, view.all), agentResolved: new Set(), lensed: false, many: view.sources.length > 1, ...over };
}

/** 80 lines, with line 20 changed and one put in after it, and line 60 changed: two hunks, with a gap over, between and under them. */
export function grown(): { f: FileDiff; texts: Texts; view: View; now: string[] } {
  const old = lines(80), now = [...old];
  now[19] = "line 20 changed";
  now.splice(20, 0, "line 20b inserted");
  now[60] = "line 60 changed";
  const f = edited("a.txt", old, now);
  f.hunks[0]!.header = "line 16";
  return { f, now, texts: { "a.txt": old, "b.txt": lines(30, "other") }, view: full(source([f, untouched("b.txt", lines(30, "other"), 2, 9)])) };
}
/** b.txt grown by a third line. */
export const threes = (): View => full(source([edited("b.txt", ["one", "two"], ["one", "two", "three"])]));
/** The numbers a hunk's lines have on a side. */
export const numbers = (f: FileDiff, hi: number, side: "old" | "new"): number[] => f.hunks[hi]!.lines.flatMap((ln) => ln[side === "old" ? 1 : 2] ?? []);
