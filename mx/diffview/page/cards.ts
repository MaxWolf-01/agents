// A file's card: its header, its hunks as a table, or its image's versions; and its row in the tree.
import { h, kept, type Child, type El } from "../../hub/page/view.ts";
import type { FileDiff, Side } from "./data.ts";
import { changed, dirOfPath, foldKey, treeOf, type Dir, type Fold } from "./files.ts";
import { marked } from "./highlight.ts";
import { gapsOf, joined, rowsOf, type Cell, type Gap, type Opens } from "./hunks.ts";
import { cardFacts, missing, SIDES, sizeChange, VIEW_NAMES, type ImageView } from "./images.ts";
import { icon } from "./icons.ts";
import { churnBar, plusMinus, stat } from "./parts.ts";

/** How many open comments and unseen notes a file has, at its header. */
export const counts = (comments: number, notes: number): El<never>[] => [
  h("span", { className: `ccount${comments ? "" : " hidden"}` }, icon("comment"), h("span", {}, String(comments))),
  h("span", { className: `acount${notes ? "" : " hidden"}`, title: "agent notes not yet marked seen" }, icon("agent"), h("span", {}, String(notes)))];
export function cardHead(f: FileDiff, on: { comments: number; notes: number; viewed: boolean; churnMax: number }): El<never> {
  const dir = dirOfPath(f.path);
  return h("div", { className: "fhead" }, ...kept<Child<never>>([
    stat(f),
    h("span", { className: "path", title: f.path }, ...kept([f.oldPath && h("span", {}, f.oldPath + " → "), h("span", {}, dir), h("b", {}, f.path.slice(dir.length))])),
    changed(f) && churnBar(f.adds, f.dels, on.churnMax),
    !changed(f) ? h("span", { className: "dim" }, "untouched · here because a note points at it")
      : f.image && !f.hunks.length ? h("span", { className: "dim mono", style: "font-size:12px;white-space:nowrap" }, sizeChange(f)) : plusMinus(f.adds, f.dels),
    ...counts(on.comments, on.notes),
    h("span", { className: "spacer" }),
    h("span", { className: "pos" }),
    changed(f) && h("label", {}, h("input", { type: "checkbox", checked: on.viewed }), h("span", {}, "viewed"))]));
}
/** What stands in a card without lines. */
export const noLines = (f: FileDiff): string => f.why || cardFacts(f)[0]!;
/** About how tall a card's lines come out, held for it until they are drawn. */
export const roomFor = (f: FileDiff): number => Math.min(600, 24 * f.hunks.reduce((n, hk) => n + hk.lines.length, 4));

/** The hunks as the bodies of one table. An untouched file has one side, which two columns would show twice. */
export function hunkBodies(f: FileDiff, twoColumns: boolean, code: (text: string) => string): El<Opens>[] {
  const split = twoColumns && changed(f), cols = split ? 4 : 3;
  const gap = (g: Gap | null) => g && h<Opens>("tr", { className: "gap" }, h<Opens>("td", { colSpan: cols }, `⋯ ${g.lines} unchanged lines`, ...g.opens.map((o) =>
    h<Opens>("button", { dataset: { opens: `${o.key} ${f.key}:${o.hi}` }, do: o }, o.label))));
  return f.hunks.map((hk, hi) => {
    const { above, below } = gapsOf(f, hi);
    return h<Opens>("tbody", { className: "hunk", dataset: { key: f.key, hi, cols } }, ...kept<Child<Opens>>([
      gap(above),
      h("tr", { className: `hunkhdr${joined(f, hi) ? " joined" : ""}` }, h("td", { colSpan: cols }, hk.label!)),
      ...rowsOf(hk, split).map((row) => h("tr", row.cls ? { className: row.cls } : {}, ...row.cells.map((c) => cell(c, code)))),
      gap(below)]));
  });
}
function cell({ kind, cls, side, no, text, marks }: Cell, code: (text: string) => string): El<never> {
  if (kind === "code") return h("td", { className: kept(["code", cls]).join(" "), ...(text !== undefined && { innerHTML: marked(code(text), marks ?? []) }) });
  return h("td", { className: kept(["no", cls]).join(" "), ...(no != null && { dataset: { side: side!, no }, title: "comment on this line; drag over several for a range" }) },
    ...(no != null ? [String(no)] : []));
}

/** An image's versions, with the views to compare them in. */
export function imageBlock(f: FileDiff, slider: number, limit: number): El<ImageView> {
  const both = SIDES.every((s) => f.image![s]);
  const version = (side: Side) => {
    const v = f.image![side];
    return v && h("div", { className: `imgside ${side}`, dataset: { side } }, ...kept([both && h("div", { className: "imglabel" }, side), h("div", { className: "imgframe" }, v.src
      ? h("div", { className: "imgcanvas" }, h("img", { src: v.src, alt: `${side} version of ${f.path}`, draggable: false,
        title: "click: zoom in here ⇄ fit · Ctrl+scroll or pinch: zoom · drag or scroll: move both versions" }), h("div", { className: "imgghost" }))
      : h("div", { className: "imgmiss" }, missing(v, limit)))]));
  };
  return h<ImageView>("div", { className: `imgblock${changed(f) ? "" : " untouched"}`, dataset: { key: f.key } },
    h<ImageView>("div", { className: "imgmeta" }, ...kept<Child<ImageView>>([h("span", { className: "imgdims" }), h("span", { className: "imgzoom" }),
      both && h<ImageView>("span", { className: "pills" }, ...VIEW_NAMES.map((view) =>
        h<ImageView>("button", { className: "pill", dataset: { view }, title: "the view for every image on the page", do: view }, view)))])),
    h("div", { className: "imgscroll" }, h("div", { className: "imgview" }, ...kept(SIDES.map(version)))),
    h("div", { className: "imgslider" }, h("span", {}, "old"), h("input", { type: "range", min: "0", max: "100", value: String(slider), ariaLabel: "from the old version to the new" }), h("span", {}, "new")));
}

export type TreeDo = { file: string } | { fold: Fold };
/** The files of a section of the tree, all changed or all untouched, under their directories. */
export function tree(files: readonly FileDiff[], si: number, viewed: ReadonlySet<string>, churnMax: number): El<TreeDo> {
  const section = files.every(changed);
  const drawn = (d: Dir): El<TreeDo> => h<TreeDo>("div", {},
    ...d.files.map((f) => h<TreeDo>("div", { className: `tree-file${viewed.has(f.key) ? " viewed" : ""}`, dataset: { key: f.key }, title: f.path, do: { file: f.key } },
      stat(f), h("span", { className: "nm" }, f.path.split("/").pop()!), churnBar(f.adds, f.dels, churnMax))),
    ...d.dirs.flatMap((kid) => {
      const fold = { si, changed: section, dir: kid.dir };
      return [h<TreeDo>("div", { className: "tree-dir", dataset: { fold: foldKey(fold) }, do: { fold } }, kid.name + "/"), h<TreeDo>("div", { className: "tree-kids" }, drawn(kid))];
    }));
  return drawn(treeOf(files));
}
