// The diff as text, rebuilt from the hunks as the page shows them: opened context is in, a file folded back is out, and each @@ line counts the
// lines under it. What git prints and the page does not carry stays out: index and mode lines, and "no newline at end of file", so a patch for a file
// without a final newline does not apply cleanly.
import { WHOLE, type FileDiff } from "./data.ts";
import { isFolded, span, threads, type Ann, type Reviewed } from "./annotations.ts";
import { changed, type View } from "./files.ts";

/** Annotated, the open comments and the unseen notes follow the lines they are about, as # lines; an untouched file is in only then, and only
 * with something on it. `notes` is whether the notes show on the page. */
export function patchOf(view: View, r: Reviewed, title: string, annotated: boolean, notes: boolean): string {
  const showing = (a: Ann) => !isFolded(r, a) && (a.kind === "comment" || notes);
  const on = (key: string) => (annotated ? threads(r, key).filter(showing) : []), top = on(WHOLE).flatMap(asText);
  return [
    ...(annotated ? [`# ${title}`, '# "## C4" opens a reviewer comment, "## A3" an agent note, its text on the # lines after it; each sits under the line it is about.', ""] : []),
    ...(top.length ? [...top, ""] : []),
    ...view.sources.flatMap((s) => [...(view.sources.length > 1 || r.lensed ? [`# ${s.label} · ${s.detail}`, ""] : []),
      ...s.files.flatMap((f) => { const anns = on(f.key); return changed(f) || anns.length ? fileDiff(f, anns) : []; })]),
  ].join("\n") + "\n";
}
const TAG = [" ", "+", "-"];
function fileDiff(f: FileDiff, anns: Ann[]): string[] {
  const from = f.oldPath || f.path, out = [`diff --git a/${from} b/${f.path}`];
  if (f.status === "renamed") out.push(`rename from ${from}`, `rename to ${f.path}`);
  // the mode line is what tells git that /dev/null below is not a path
  if (f.status === "added") out.push(`new file mode ${f.mode}`);
  if (f.status === "deleted") out.push(`deleted file mode ${f.mode}`);
  if (!changed(f)) out.push("# untouched by the diff; here for the notes on it");
  if (f.binary) out.push(`Binary files a/${from} and b/${f.path} differ`);
  else if (f.hunks.length) out.push(f.status === "added" ? "--- /dev/null" : `--- a/${from}`, f.status === "deleted" ? "+++ /dev/null" : `+++ b/${f.path}`);
  // what is on the whole file, and a comment whose hunk has left the diff, goes before the hunks
  out.push(...anns.filter((a) => !f.hunks[a.hi]).flatMap(asText));
  f.hunks.forEach((hk, hi) => {
    const range = (start: number, n: number) => n === 1 ? `${start}` : `${start},${n}`;
    const olds = hk.lines.filter((ln) => ln[1] != null).length, news = hk.lines.filter((ln) => ln[2] != null).length;
    /** The line it follows: the last one on its side up to its end; -1 is the @@ line. */
    const at = (a: Ann) => a.side === "hunk" ? -1 : hk.lines.findLastIndex((ln) => { const no = a.side === "old" ? ln[1] : ln[2]; return no != null && no <= a.end; });
    const after = Map.groupBy(anns.filter((a) => a.hi === hi), at), texts = (i: number) => (after.get(i) ?? []).flatMap(asText);
    out.push(`@@ -${range(hk.os, changed(f) ? olds : news)} +${range(hk.ns, news)} @@${hk.header ? " " + hk.header : ""}`, ...texts(-1));
    hk.lines.forEach((ln, i) => out.push(TAG[ln[0]] + ln[3], ...texts(i)));
  });
  return out;
}
function asText(a: Ann): string[] {
  const where = a.side === "diff" ? "the whole diff"
    : a.kind === "note" ? (a.obj.line == null ? "whole file" : `${a.obj.side} ${span(a.obj.line, a.obj.end)}`)
    : a.obj.side === "hunk" ? "hunk" : a.obj.side === "file" ? "whole file" : `${a.obj.side} ${span(a.obj.start, a.obj.end)}`;
  const [letter, who, other] = a.kind === "note" ? ["A", "agent", "C"] : ["C", "reviewer", "A"];
  return [`## ${letter}${a.obj.id} · ${who} · ${where}${a.obj.re != null ? ` · re ${other}${a.obj.re}` : ""}`, ...a.obj.text.split("\n").map((l) => "#  " + l)];
}
