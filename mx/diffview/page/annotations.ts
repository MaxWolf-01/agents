// The agent's notes and the reader's comments: where each stands, in which thread, what it is called, and which one comes next.
import { WHOLE, type Comment, type FileDiff, type Hunk, type Note } from "./data.ts";
import { changed, type Placed, type View } from "./files.ts";
import { cardFacts } from "./images.ts";
import { lensOf, runSelection } from "./lens.ts";

/** A note where the page holds it. */
export interface PlacedNote extends Note {
  fileKey: string;
  hi: number;
  side: "old" | "new" | "diff";
}
/** The notes and comments with what the reader and the agent made of them. */
export interface Reviewed {
  comments: Comment[];
  /** The reader's own word on whether a comment is resolved, kept only where it differs from the agent's. */
  verdict: ReadonlyMap<number, boolean>;
  /** The text each note had when it was marked seen, so one rewritten since comes back unseen. */
  seen: ReadonlyMap<number, string>;
  /** By file key. */
  notes: ReadonlyMap<string, PlacedNote[]>;
  agentResolved: ReadonlySet<number>;
  /** Whether commits are selected, and whether the page has several sources. */
  lensed: boolean;
  many: boolean;
}
export type Kind = "note" | "comment";
export type Ann = ({ kind: "note"; obj: PlacedNote } | { kind: "comment"; obj: Comment }) & {
  fileKey: string;
  /** How many steps in it sits, under what it answers. */
  depth: number;
  /** Where the thread's root is, and so the whole thread. */
  hi: number;
  side: Comment["side"];
  start: number;
  end: number;
};

export const annKey = (kind: Kind, id: number): string => (kind === "note" ? "a" : "c") + id;
export const keyOf = (a: Pick<Ann, "kind" | "obj">): string => annKey(a.kind, a.obj.id);

/** The notes by the file they are on. One naming its source goes to that source's section, one naming none to the first section with its file, a
 * section holding its line before the rest. One on no file of the page is left out. */
export function placedNotes(notes: readonly Note[], files: readonly Placed[]): Map<string, PlacedNote[]> {
  const out = new Map<string, PlacedNote[]>();
  for (const n of notes) {
    const at = placeOf(n, files);
    if (at) out.set(at.fileKey, [...(out.get(at.fileKey) ?? []), { ...n, ...at }]);
  }
  return out;
}
function placeOf(n: Note, files: readonly Placed[]): Pick<PlacedNote, "fileKey" | "hi" | "side"> | null {
  if (n.whole) return { fileKey: WHOLE, hi: -1, side: "diff" };
  if (n.lensKey) return { fileKey: n.lensKey, hi: -1, side: "new" };   // it answers a comment written with commits selected, and shows where those do
  const matches = files.filter((x) => (!n.source || x.s.root === n.source) && (x.f.path === n.path || x.f.path.endsWith("/" + n.path)));
  const side = n.side === "old" ? "old" : "new";
  const hunkOf = (x: Placed) => n.line == null ? -1 : x.f.hunks.findIndex((hk) => hk.lines.some((ln) => (side === "new" ? ln[2] : ln[1]) === n.line));
  const x = matches.find((m) => hunkOf(m) >= 0) ?? matches[0];
  return x ? { fileKey: x.f.key, hi: hunkOf(x), side } : null;
}

export const isSeen = (r: Reviewed, n: Note): boolean => r.seen.get(n.id) === n.text;
export const isResolved = (r: Reviewed, id: number): boolean => r.verdict.get(id) ?? r.agentResolved.has(id);
export const isFolded = (r: Reviewed, a: Pick<Ann, "kind" | "obj">): boolean => a.kind === "note" ? isSeen(r, a.obj as PlacedNote) : isResolved(r, a.obj.id);
export const unseenNotes = (r: Reviewed, fileKey: string): number => (r.notes.get(fileKey) ?? []).filter((n) => !isSeen(r, n)).length;
export const openComments = (r: Reviewed): number => r.comments.filter((c) => !isResolved(r, c.id)).length;
/** The marks once a note is marked seen, or unseen again. */
export function seenToggled(r: Reviewed, n: Note): Map<number, string> {
  const seen = new Map(r.seen);
  isSeen(r, n) ? seen.delete(n.id) : seen.set(n.id, n.text);
  return seen;
}
/** The verdicts once a comment is resolved, or open again: agreeing with the agent leaves none, so none goes stale when the agent changes its word. */
export function verdictToggled(r: Reviewed, id: number): Map<number, boolean> {
  const verdict = new Map(r.verdict), want = !isResolved(r, id);
  want === r.agentResolved.has(id) ? verdict.delete(id) : verdict.set(id, want);
  return verdict;
}

/** The file a comment shows on in the view on screen: one written with commits selected shows there, and in the full diff on the file it is about. */
export function shownOn(r: Reviewed, c: Pick<Comment, "fileKey">): string {
  const lens = lensOf(c.fileKey, r.many);
  return !lens || r.lensed ? c.fileKey : `${lens.si}:${lens.path}`;
}
export const commentsOn = (r: Reviewed, fileKey: string): Comment[] => r.comments.filter((c) => shownOn(r, c) === fileKey);
export const openOn = (r: Reviewed, fileKey: string): number => commentsOn(r, fileKey).filter((c) => !isResolved(r, c.id)).length;
/** The open comments written on commits, on a file the full diff leaves as it was: no card carries them. */
export const strays = (r: Reviewed, files: readonly Placed[]): Comment[] =>
  r.comments.filter((c) => lensOf(c.fileKey, r.many) && !isResolved(r, c.id) && !files.some((x) => x.f.key === shownOn(r, c)));

/** What stands on a file, thread by thread: a reply under what it answers, the whole thread at its root's place. A reply whose parent is gone from
 * the page is a root itself. Roots under one line go notes first, then comments, by id. */
export function threads(r: Reviewed, fileKey: string): Ann[] {
  type One = { kind: "note"; obj: PlacedNote } | { kind: "comment"; obj: Comment };
  const all: One[] = [...(r.notes.get(fileKey) ?? []).map((obj): One => ({ kind: "note", obj })), ...commentsOn(r, fileKey).map((obj): One => ({ kind: "comment", obj }))];
  const parentOf = (a: One) => a.obj.re == null ? null : annKey(a.kind === "note" ? "comment" : "note", a.obj.re);
  const present = new Set(all.map(keyOf)), kids = new Map<string, One[]>(), roots: One[] = [];
  for (const a of all) {
    const p = parentOf(a);
    if (p && present.has(p)) kids.set(p, [...(kids.get(p) ?? []), a]);
    else roots.push(a);
  }
  const at = (a: One): Pick<Ann, "hi" | "side" | "start" | "end"> => a.kind === "note"
    ? { hi: a.obj.hi, side: a.obj.side, start: a.obj.line || 0, end: a.obj.end || a.obj.line || 0 }
    // a comment written on selected commits has no lines here: it sits at the top of the file it is about
    : a.obj.fileKey !== fileKey ? { hi: -1, side: "file", start: 0, end: 0 }
    : { hi: a.obj.hi, side: a.obj.side, start: a.obj.start, end: a.obj.end };
  const byId = (a: One, b: One) => a.obj.id - b.obj.id;
  roots.sort((a, b) => at(a).hi - at(b).hi || at(a).start - at(b).start || (a.kind === b.kind ? byId(a, b) : a.kind === "note" ? -1 : 1));
  const out: Ann[] = [], done = new Set<string>();
  const walk = (a: One, depth: number, root: One) => {
    if (done.has(keyOf(a))) return;   // replies that go in a circle
    done.add(keyOf(a));
    out.push({ ...a, fileKey, depth, ...at(root) });
    for (const k of (kids.get(keyOf(a)) ?? []).sort(byId)) walk(k, depth + 1, root);
  };
  for (const root of roots) walk(root, 0, root);
  for (const a of all) walk(a, 0, a);   // what a circle kept from being reached
  return out;
}
/** The number of the last line of a side up to `end` that a hunk has, which what is on those lines stands under; null for the hunk's header. */
export const lineOf = (hk: Hunk, side: Comment["side"], end: number): number | null =>
  side === "hunk" ? null : hk.lines.findLast((ln) => { const no = side === "old" ? ln[1] : ln[2]; return no != null && no <= end; })?.[side === "old" ? 1 : 2] ?? null;
/** Where a file's threads stand on its card: under a line of a hunk, or its header, in the threads' order, or at the card's top. An orphan is a
 * comment whose lines left the diff; a reply, and what is on the whole file, never had any. */
export function arranged(f: FileDiff, anns: readonly Ann[]): { top: { ann: Ann; orphan: boolean }[]; rows: { ann: Ann; no: number | null }[] } {
  const isTop = (a: Ann) => !f.hunks[a.hi];
  return { rows: anns.filter((a) => !isTop(a)).map((ann) => ({ ann, no: lineOf(f.hunks[ann.hi]!, ann.side, ann.end) })),
    top: anns.filter(isTop).map((ann) => ({ ann, orphan: ann.kind === "comment" && ann.depth === 0 && ann.obj.side !== "file" })) };
}
/** What a card's annotations show, so a merge redraws only the cards where that changed. */
export const signature = (r: Reviewed, fileKey: string): string => JSON.stringify([
  commentsOn(r, fileKey).map((c) => [c.id, c.text, c.hi, c.side, c.start, c.end, c.re ?? null, isResolved(r, c.id)]),
  (r.notes.get(fileKey) ?? []).map((n) => isSeen(r, n))]);

// ---- going from one to the next

/** The annotations of these files, in the order the page shows them. */
export function listed(r: Reviewed, fileKeys: readonly string[], { kind = "all", withFolded = false }: { kind?: Kind | "all"; withFolded?: boolean } = {}): Ann[] {
  return fileKeys.flatMap((key) => threads(r, key)).filter((a) => (kind === "all" || a.kind === kind) && (withFolded || !isFolded(r, a)));
}
/** The next one of `ring` from where the reader stands. The hop is over the place on the page, among `everything`, never over an index into the
 * ring: where the reader stands is often outside it, a comment just resolved or a note while the keys walk comments. Walking a ring stops at its
 * end; entering one from outside, with nothing ahead, lands on the nearest behind. */
export function nextAnn(everything: readonly Ann[], ring: readonly Ann[], standing: { kind: Kind; id: number } | null, dir: number, kind: Kind): Ann | null {
  const order = new Map(everything.map((a, i) => [keyOf(a), i])), pos = (a: Ann) => order.get(keyOf(a))!;
  const here = (standing && order.get(annKey(standing.kind, standing.id))) ?? (dir > 0 ? -1 : everything.length);
  const ahead = ring.filter((a) => dir > 0 ? pos(a) > here : pos(a) < here);
  if (ahead.length) return dir > 0 ? ahead[0]! : ahead.at(-1)!;
  if (!standing || standing.kind === kind) return null;
  const behind = ring.filter((a) => dir > 0 ? pos(a) < here : pos(a) > here);
  return (dir > 0 ? behind.at(-1) : behind[0]) ?? null;
}
/** Where the annotation of an id typed by hand is: on the view on screen, or on another view, by its selection of commits (empty for the full diff). */
export function jump(typed: string, r: Reviewed, onScreen: readonly Ann[], ids: readonly string[]): { ann: Ann } | { select: Set<string>; none: string } | { none: string } {
  const q = typed.trim().toLowerCase().replace(/^#/, ""), none = { none: `no ${q || "annotation"} on this page` };
  const ann = onScreen.find((a) => keyOf(a) === q);
  if (ann) return { ann };
  const [, kind, id] = q.match(/^([ac])(\d+)$/) ?? [];
  const obj = kind === "c" ? r.comments.find((c) => c.id === +id!) : kind === "a" ? [...r.notes.values()].flat().find((n) => n.id === +id!) : null;
  if (!obj) return none;
  const lens = lensOf(obj.fileKey, r.many), select = lens ? runSelection(lens, ids) : new Set<string>();
  return select ? { select, ...none } : none;
}

// ---- what each is called

export const span = (start: number, end: number | null | undefined): string => `L${start}${end && end !== start ? "–" + end : ""}`;
export function refLabel(f: Pick<FileDiff, "path"> | undefined, { side, start, end }: Pick<Comment, "side" | "start" | "end">): string {
  if (side === "diff") return "the whole diff";
  return `${f!.path} · ${side === "hunk" ? "hunk" : side === "file" ? "whole file" : `${side} ${span(start, end)}`}`;
}
/** Over a comment being written. */
export const editorRef = (f: Pick<FileDiff, "path"> | undefined, ref: Pick<Comment, "side" | "start" | "end">, re?: number | null, id?: number | null): string =>
  (id != null ? `C${id} · ` : "") + refLabel(f, ref) + (re != null ? ` · re A${re}` : "");
/** The commits a run's name stands for, in words. */
export const commitsNamed = (name: string): string => name === "worktree" ? "the uncommitted changes" : `${name.includes("..") ? "commits" : "commit"} ${name}`;
/** Where a comment on selected commits was written. */
export function writtenOn(c: Comment, many: boolean): string {
  const where = c.side === "hunk" ? "a hunk" : c.side === "file" ? "the file" : `${c.side} ${span(c.start, c.end)}`;
  return `written on ${commitsNamed(lensOf(c.fileKey, many)!.name)}, at ${where}`;
}
/** Over a comment: its id and what it is on. An orphan's lines are no longer in the diff. */
export function commentRef(r: Reviewed, c: Comment, shownAt: string, f: Pick<FileDiff, "path"> | undefined, orphan: boolean): string {
  const resolved = isResolved(r, c.id) ? " · resolved" : "";
  if (c.fileKey !== shownAt) return `C${c.id} · ${f!.path} · ${writtenOn(c, r.many)}${resolved}`;
  return editorRef(f, c, c.re, c.id) + resolved + (orphan ? "  (these lines are no longer in the diff)" : "");
}
export function noteRef(r: Reviewed, n: PlacedNote, depth: number): string {
  const where = n.re != null ? `re C${n.re}${depth ? "" : " (deleted)"}` : n.line == null ? "whole file" : `${n.side} ${span(n.line, n.end)}`;
  return `A${n.id} · ${where}${isSeen(r, n) ? " · seen" : ""}`;
}
const MOST_QUOTED = 12;
/** What a comment quotes of what it is on. */
export function excerptFor(f: FileDiff | undefined, { hi, side, start, end }: Pick<Comment, "hi" | "side" | "start" | "end">): string[] {
  if (side === "diff") return [];
  if (side === "file") return f!.hunks.length ? [`+${f!.adds} −${f!.dels}`] : cardFacts(f!);
  if (side === "hunk") return [f!.hunks[hi]!.label!];
  const out = f!.hunks[hi]!.lines.flatMap((ln) => {
    const no = side === "old" ? ln[1] : ln[2];
    return no != null && no >= start && no <= end ? [["  ", "+ ", "- "][ln[0]] + ln[3]] : [];
  });
  return out.length > MOST_QUOTED ? [...out.slice(0, MOST_QUOTED), `… (+${out.length - MOST_QUOTED} more lines)`] : out;
}
/** What a comment written now is on. */
export type Ref = Pick<Comment, "fileKey" | "hi" | "side" | "start" | "end"> & { re?: number };
export const onAll: Ref = { fileKey: WHOLE, hi: -1, side: "diff", start: 0, end: 0 };
export const onFile = (fileKey: string): Ref => ({ fileKey, hi: -1, side: "file", start: 0, end: 0 });
/** An answer to a note goes to the thread's lines, or where the thread has none, on the file or the whole diff. */
export function replyTo(r: Reviewed, n: PlacedNote): Ref {
  const t = threads(r, n.fileKey).find((a) => a.kind === "note" && a.obj.id === n.id)!;
  if (t.hi >= 0) return { fileKey: n.fileKey, hi: t.hi, side: t.side, start: t.start, end: t.end, re: n.id };
  return { ...(n.fileKey === WHOLE ? onAll : onFile(n.fileKey)), re: n.id };
}
/** What `c` is about: the picked lines, else the note in hand, else the focused hunk, else its file, which is all a folded card offers. */
export function about(r: Reviewed, at: { picked: Ref | null; note: PlacedNote | null | undefined; fileKey: string | null | undefined; hi: number; closed: boolean }): Ref | null {
  if (at.picked) return at.picked;
  if (at.note) return replyTo(r, at.note);
  if (!at.fileKey) return null;
  return at.hi >= 0 && !at.closed ? { fileKey: at.fileKey, hi: at.hi, side: "hunk", start: 0, end: 0 } : onFile(at.fileKey);
}

// ---- copied out

const OPENING = "Anchor by excerpt; line numbers may have drifted. Once a comment is addressed, list it as " +
  '"resolved": ["C4"] in the --notes file and it stops coming back. ' +
  'A note with "re": "C4" answers it in the page but does not resolve it.';
/** The open comments as markdown for the agent that wrote the change, and the notes read with nothing to say. Comments live on the full diff,
 * whichever view is on screen. */
export function commentsMarkdown(r: Reviewed, title: string, full: View): string {
  const out = [`# review comments: ${title}`, "", OPENING, ""], said = new Set<number>();
  const section = (comments: Comment[], heading: string[], label: (c: Comment) => string) => {
    if (comments.length) out.push(...heading, "");
    for (const c of comments) {
      said.add(c.id);
      out.push(`- **C${c.id}** · ${label(c)}${c.re != null ? ` · reply to your note A${c.re}` : ""}`);
      if (c.excerpt.length) out.push("  ```", ...c.excerpt.map((ln) => "  " + ln), "  ```");
      out.push("  " + c.text.replace(/\n/g, "\n  "), "");
    }
  };
  const open = r.comments.filter((c) => !isResolved(r, c.id));
  const lines = (c: Comment) => `${c.side} line ${c.start}${c.end !== c.start ? "–" + c.end : ""}`;
  section(open.filter((c) => c.side === "diff"), ["## the whole diff"], () => "the whole diff");
  for (const { s, f } of full.all)
    section(open.filter((c) => c.fileKey === f.key).sort((a, b) => a.hi - b.hi || a.start - b.start),
      [`## ${s.label} · ${f.path}${changed(f) ? "" : " (untouched by the diff)"}`],
      (c) => c.side === "hunk" ? (f.hunks[c.hi] ? `hunk ${f.hunks[c.hi]!.at}` : "hunk (from an earlier version of this diff)") : c.side === "file" ? "whole file" : lines(c));
  section(open.filter((c) => lensOf(c.fileKey, r.many)).sort((a, b) => a.fileKey.localeCompare(b.fileKey) || a.hi - b.hi || a.start - b.start),
    ["## on selected commits", "", "Written while the page showed only some commits' changes. Line numbers are the file's as those " +
      "commits left it, and the line may no longer be in the full diff."],
    (c) => {
      const { si, name, path } = lensOf(c.fileKey, r.many)!;
      return `${r.many ? full.sources[si]!.label + " · " : ""}${path} · ${c.side === "hunk" ? "hunk" : c.side === "file" ? "whole file" : lines(c)} · in ${commitsNamed(name)}`;
    });
  section(open.filter((c) => !said.has(c.id)), ["## comments from an earlier version of this diff (file no longer in range)"],
    (c) => c.fileKey.replace(/^\d+:/, "") + (c.side === "hunk" ? " · hunk" : c.side === "file" ? " · whole file" : ` · ${c.side} line ${c.start}`));
  // a seen note that also has a reply is spoken for by the reply
  const read = listed(r, [WHOLE, ...full.all.map((x) => x.f.key)], { kind: "note", withFolded: true }).filter((a) => isFolded(r, a) && !r.comments.some((c) => c.re === a.obj.id));
  if (read.length) out.push("## notes read, nothing needed", "", read.map((a) => `A${a.obj.id}`).join(", "), "");
  return out.join("\n");
}
