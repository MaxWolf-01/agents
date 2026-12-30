// The review: the comments, and the reader's verdicts and seen marks, and how what two pages did to it comes together.
import type { Comment, StateFile } from "./data.ts";

export interface Review {
  comments: Comment[];
  /** Comment id -> the reader's call, only where it differs from the agent's. */
  verdict: Map<number, boolean>;
  /** Note id -> its text when it was marked seen. */
  seen: Map<number, string>;
  nextId: number;
}
/** What a state file holds, copied, so what is done to it here never moves the file's. */
export const reviewOf = (file: StateFile): Review => ({ comments: structuredClone(file.comments ?? []), verdict: new Map(file.verdict ?? []),
  seen: new Map(file.seen ?? []), nextId: file.nextId || 1 });
export const fileOf = (r: Review): Required<Pick<StateFile, "comments" | "verdict" | "seen" | "nextId">> =>
  ({ comments: structuredClone(r.comments), nextId: r.nextId, verdict: [...r.verdict], seen: [...r.seen] });

export interface Merged {
  review: Review;
  /** The comments of this page that take another id, since another page took theirs first. */
  renamed: Map<number, number>;
  /** What the reader is told of it, if anything. */
  says: string | null;
}
const same = (a: Comment, b: Comment): boolean => a.fileKey === b.fileKey && a.hi === b.hi && a.side === b.side && a.start === b.start
  && a.end === b.end && a.text === b.text && (a.re ?? null) === (b.re ?? null);
/** Three ways: what the file last held as this page knew it, this page's review, and the file. A comment the first lacks is this page's
 * addition, a deleted one brought back included; it keeps its id unless the file holds another comment under it, and then takes the next free
 * one. An edit lands on the file's copy, or is dropped where the file no longer has that comment. A deletion deletes. A verdict or a seen mark
 * this page changed applies. Everything else is the file's. The page's own comments stay the objects they were, changed in place, so an editor
 * open on one, or the comment deleted last, still is the right one. */
export function merged(landed: Review, mine: Review, theirs: Review): Merged {
  const byId = (r: Review) => new Map(r.comments.map((c) => [c.id, c]));
  const was = byId(landed), here = byId(mine), there = byId(theirs);
  const out = new Map<number, Comment>(), renamed = new Map<number, number>(), dropped: number[] = [];
  let next = Math.max(theirs.nextId, mine.nextId);
  for (const t of theirs.comments) {
    const m = here.get(t.id), w = was.get(t.id);
    if (w) {
      if (!m) continue;   // deleted here
      out.set(t.id, same(m, w) ? Object.assign(m, t) : Object.assign(m, t, { text: m.text, start: m.start, end: m.end, excerpt: m.excerpt }));
    } else out.set(t.id, m && same(m, t) ? Object.assign(m, t) : t);   // added here and landed after all, or the file's own
  }
  for (const c of mine.comments) {
    const w = was.get(c.id);
    if (w) { if (!same(c, w) && !there.has(c.id)) dropped.push(c.id); continue; }   // edited here, deleted there
    if (out.get(c.id) === c) continue;
    if (out.has(c.id)) {
      while (out.has(next)) next++;   // a file edited by hand may hold an id past its own counter
      renamed.set(c.id, next);
      c.id = next++;
    }
    out.set(c.id, c);
    next = Math.max(next, c.id + 1);
  }
  const marks = <V>(mine: Map<number, V>, was: Map<number, V>, held: Map<number, V>, idOf: (id: number) => number = (id) => id): Map<number, V> => {
    const all = new Map(held);
    for (const id of new Set([...mine.keys(), ...was.keys()]))
      if (mine.get(id) !== was.get(id)) mine.has(id) ? all.set(idOf(id), mine.get(id)!) : all.delete(idOf(id));
    return all;
  };
  const comments = [...out.values()], says = [
    ...(renamed.size ? [[...renamed].map(([from, to]) => `C${from} is now C${to}`).join(", ") + ": another page took the number first"] : []),
    ...(dropped.length ? [`your edit of ${dropped.map((id) => "C" + id).join(", ")} was dropped: another page deleted it`] : [])];
  return { renamed, says: says.length ? says.join(". ") : null, review: { comments, nextId: Math.max(next, ...comments.map((c) => c.id + 1)),
    verdict: marks(mine.verdict, landed.verdict, theirs.verdict, (id) => renamed.get(id) ?? id), seen: marks(mine.seen, landed.seen, theirs.seen) } };
}
