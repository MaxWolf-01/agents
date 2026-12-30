// The small parts the page is drawn of.
import { h, type Child, type El } from "../../hub/page/view.ts";
import type { FileDiff, Source } from "./data.ts";
import { churn } from "./files.ts";
import { icon, type IconName } from "./icons.ts";

export const button = <Do>(cls: string, name: IconName, label: string, title: string, does: Do, disabled = false): El<Do> =>
  h<Do>("button", { className: `btn ${cls}`, title, do: does, disabled }, icon(name), label);
export const dismiss = <Do>(does: Do): El<Do> => h<Do>("button", { className: "rox", title: "dismiss", ariaLabel: "dismiss", do: does }, icon("close"));

const LETTER = { added: "A", deleted: "D", modified: "M", renamed: "R", untouched: "·" };
export const stat = (f: FileDiff): El<never> => h("span", { className: `st ${f.status}`, title: f.status }, LETTER[f.status]);
export function churnBar(adds: number, dels: number, max: number): El<never> {
  const w = churn(adds, dels, max);
  return h("span", { className: "churn", title: `+${adds} −${dels}`, style: `width:${w.width}px` },
    h("i", { className: "ca", style: `width:${w.adds}%` }), h("i", { className: "cd", style: `width:${w.dels}%` }));
}
export const plusMinus = (adds: number, dels: number): El<never> =>
  h("span", { style: "white-space:nowrap" }, h("span", { className: "adds" }, `+${adds}`), " ", h("span", { className: "dels" }, `−${dels}`));

/** Text that a click copies something else for. */
export type Copies = { copy: string };
export const clickCopy = (text: string, value: string, what: string): El<Copies> =>
  h<Copies>("button", { className: "root-copy", title: `${value}\nclick to copy ${what}`, do: { copy: value } }, text);
export const copyButton = (command: string): El<Copies> =>
  h<Copies>("button", { className: "btn", title: "copy the command", do: { copy: command } }, icon("copy"), "copy");
/** A source's name, which copies the absolute path of the tree it was read from. */
export const rootCopy = (s: Source, text: string): Child<Copies> => (s.root ? clickCopy(text, s.root, "the path") : text);
/** A source's range as diffview takes it, its ends pinned to commits. A working tree or a directory has no commit to pin, so it says when the page
 * read it. */
export const specOf = (s: Source, generated: string): string => s.kind === "paths" || s.spec!.endsWith("..") ? `${s.spec}  # as rendered ${generated}` : s.spec!;
export const rangeCopy = (s: Source, generated: string): Child<Copies> => (s.spec ? clickCopy(s.detail, specOf(s, generated), "the range") : s.detail);
