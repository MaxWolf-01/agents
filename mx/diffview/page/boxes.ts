// The boxes a note and a comment stand in, the one a comment is written in, and what each offers.
import { h, kept, type El } from "../../hub/page/view.ts";
import { annKey, commentRef, editorRef, isResolved, isSeen, noteRef, writtenOn, type Ann, type PlacedNote, type Ref, type Reviewed } from "./annotations.ts";
import type { Comment, FileDiff } from "./data.ts";
import { icon } from "./icons.ts";
import { lensOf, runSelection } from "./lens.ts";
import { inline } from "./markdown.ts";
import { button } from "./parts.ts";

/** What a click in a box does; `arrive` is one on the box itself. */
export type BoxDo = { arrive: Ann } | { reply: PlacedNote } | { see: PlacedNote } | { resolve: Comment } | { edit: Comment } | { ask: Ann }
  | { remove: Comment } | { keep: true } | { select: Set<string>; comment?: Comment };
export interface Shown {
  r: Reviewed;
  /** The page takes comments. */
  saves: boolean;
  /** The history, which a comment on selected commits leads back to. */
  ids: readonly string[];
}
const placed = (a: Ann, atTop: boolean) => ({ style: `--depth:${a.depth}`, dataset: { ann: annKey(a.kind, a.obj.id) }, do: { arrive: a }, cls: atTop ? " file" : "" });

export const boxOf = (a: Ann, f: FileDiff | undefined, at: { top: boolean; orphan: boolean }, shown: Shown): El<BoxDo> =>
  a.kind === "note" ? noteBox(a, at.top, shown) : commentBox(a, f, at, shown);

function noteBox(a: Ann & { kind: "note" }, atTop: boolean, { r, saves }: Shown): El<BoxDo> {
  const n = a.obj, seen = isSeen(r, n), { cls, ...props } = placed(a, atTop);
  return h<BoxDo>("div", { ...props, className: `abox${seen ? " seen" : ""}${cls}` },
    h<BoxDo>("div", { className: "aref" }, ...kept([icon("agent"), h("span", {}, noteRef(r, n, a.depth)),
      saves && h<BoxDo>("span", { className: "btns", dataset: { keys: "below" } }, button<BoxDo>("reply", "reply", "reply", "answer this note (c)", { reply: n }),
        seen ? button<BoxDo>("seen", "back", "mark unseen", "open it again (r)", { see: n })
          : button<BoxDo>("seen", "eye", "mark seen", "read, nothing to add: fold it away (r)", { see: n }))])),
    h("div", { className: "atext", innerHTML: inline(n.text) }));
}
function commentBox(a: Ann & { kind: "comment" }, f: FileDiff | undefined, { top, orphan }: { top: boolean; orphan: boolean }, { r, saves, ids }: Shown): El<BoxDo> {
  const c = a.obj, elsewhere = c.fileKey !== a.fileKey, resolved = isResolved(r, c.id), { cls, ...props } = placed(a, top);
  return h<BoxDo>("div", { ...props, className: `cbox${resolved ? " resolved" : ""}${cls}` },
    h("div", { className: "cref" }, commentRef(r, c, a.fileKey, f, orphan)),
    h("div", { className: "ctext" }, c.text),
    h<BoxDo>("div", { className: "cbtns", dataset: { keys: "below" } }, ...kept([
      elsewhere && toCommits(r, c, ids, { comment: c }),
      saves && (resolved ? button<BoxDo>("resolve", "back", "unresolve", "open it again (r)", { resolve: c })
        : button<BoxDo>("resolve", "check", "resolve", "dealt with: fold it away and leave it out of the copy (r)", { resolve: c })),
      saves && !orphan && !elsewhere && button<BoxDo>("edit", "edit", "edit", "edit this comment (e)", { edit: c }),
      saves && button<BoxDo>("delete", "trash", "delete", "delete this comment (Backspace); it asks first, and u brings it back", { ask: a })])));
}
/** The way back to the commits a comment was written on, and `then` to the comment, disabled once they are gone from the history. */
function toCommits(r: Reviewed, c: Comment, ids: readonly string[], then: { comment?: Comment } = {}): El<BoxDo> {
  const select = runSelection(lensOf(c.fileKey, r.many)!, ids);
  return button<BoxDo>("", "commit", "show those commits", select ? "the page as it was when this was written" : "those commits are no longer in the history",
    { select: select ?? new Set(), ...then }, !select);
}
/** What stands beside a comment's buttons before it is deleted. */
export const question = (c: Comment): El<BoxDo> => h<BoxDo>("span", { className: "ask" }, "delete this comment?",
  h<BoxDo>("button", { className: "btn yes", do: { remove: c } }, icon("trash"), "delete", h("kbd", {}, "enter")),
  h<BoxDo>("button", { className: "btn keep", do: { keep: true } }, "keep", h("kbd", {}, "esc")));

/** The comments written on commits, on files the full diff does not show, over the cards. */
export const straysBox = (strays: readonly Comment[], { r, ids }: Pick<Shown, "r" | "ids">): El<BoxDo> =>
  h<BoxDo>("div", { className: "strays" }, h("div", { className: "label" }, "comments on files the full diff does not show"), ...strays.map((c) =>
    h<BoxDo>("div", { className: "cbox file", dataset: { ann: annKey("comment", c.id) } },
      h("div", { className: "cref" }, `C${c.id} · ${lensOf(c.fileKey, r.many)!.path} · ${writtenOn(c, r.many)}`),
      h("div", { className: "ctext" }, c.text),
      h<BoxDo>("div", { className: "cbtns" }, toCommits(r, c, ids)))));

export type EditorDo = "delete" | "cancel" | "save";
/** Where a comment is written, or `existing` rewritten. */
export const editor = (ref: Ref, existing: Comment | null, f: FileDiff | undefined): El<EditorDo> => {
  const re = existing ? existing.re : ref.re, atFile = ref.side === "file";
  return h<EditorDo>("div", { className: `cbox${atFile ? " file" : ""}`, dataset: { editing: "1", fileKey: ref.fileKey, hi: ref.hi, side: ref.side, start: ref.start, end: ref.end,
    ...(re != null && { re }), ...(existing && { existingId: existing.id }) } },
    h("div", { className: "cref" }, editorRef(f, ref, re, existing?.id)),
    h("textarea", { placeholder: "a comment for the agent that wrote this" }),
    h<EditorDo>("div", { className: "cbtns" }, ...kept([
      existing && button<EditorDo>("", "trash", "delete", "delete this comment", "delete"),
      button<EditorDo>("cancel", "close", "cancel", "leave it as it was (Esc)", "cancel"),
      button<EditorDo>("solid save", "check", "save", "save the comment (Ctrl+Enter)", "save")])));
};
