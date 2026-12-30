// What stands around the cards: each source's heading, the history, the banners and the bar.
import { h, kept, type Child, type El } from "../../hub/page/view.ts";
import type { Commit, Data, FileDiff, Source } from "./data.ts";
import { changed, dirOfPath, sums } from "./files.ts";
import { icon, type IconName } from "./icons.ts";
import type { RunSource } from "./lens.ts";
import { button, churnBar, clickCopy, copyButton, dismiss, plusMinus, rangeCopy, rootCopy, specOf, stat, type Copies } from "./parts.ts";

const isRun = (s: Source): s is RunSource => s.kind === "lens";
/** A source's heading over its cards, and for a run, its commits' messages. */
export function heading(s: Source, churnMax: number, generated: string): El<Copies | "unfold">[] {
  const { adds, dels } = sums(s.files), size = [churnBar(adds, dels, churnMax), plusMinus(adds, dels)];
  if (isRun(s)) return [h<Copies>("div", { className: "src-hdr" }, h<Copies>("h2", { className: "mono" }, rootCopy(s, s.name)),
    h("span", { className: "dim" }, s.run.length > 1 ? `${s.run.length} commits, as one diff` : s.label), ...size), messages(s.run)];
  return [h<Copies>("div", { className: "src-hdr" }, h<Copies>("h2", {}, rootCopy(s, s.label)), h<Copies>("span", { className: "dim mono" }, rangeCopy(s, generated)), ...size,
    ...(s.commits ? [h("span", { className: "dim" }, `${s.commits.length} commits`)] : []))];
}
/** One commit in full, as git show heads its diff; several by subject, each opening to its body. */
function messages(run: readonly Commit[]): El<"unfold"> {
  const [c] = run;
  if (run.length === 1) return h("div", { className: "src-msg" }, ...kept([h("div", { className: "subj" }, c!.subject),
    c!.author && h("div", { className: "dim mono" }, `${c!.author} · ${c!.date.replace("T", " ").slice(0, 16)}`), c!.body && h("div", { className: "body" }, c!.body)]));
  return h<"unfold">("div", { className: "src-msg" }, ...run.map((c) => {
    const line = h<"unfold">("div", { className: `line${c.body ? " has-body" : ""}`, ...(c.body && { do: "unfold" as const }) },
      h("span", { className: "fold" }), h("span", { className: "mono dim" }, c.short + "  "), h("span", { className: "t" }, c.subject));
    return c.body ? h<"unfold">("div", { className: "item" }, line, h("div", { className: "body" }, c.body)) : line;
  }));
}
/** A source's headings in the tree, each with the files under it; the untouched ones stand apart. */
export function treeSections(s: Source, generated: string): { heading: El<Copies>; files: FileDiff[] }[] {
  if (isRun(s)) return [{ heading: h<Copies>("div", { className: "src" }, rootCopy(s, s.name), h("span", { className: "mono" }, s.detail)), files: s.files }];
  const untouched = s.files.filter((f) => !changed(f));
  return [{ heading: h<Copies>("div", { className: "src" }, rootCopy(s, s.label), h<Copies>("span", { className: "mono" }, rangeCopy(s, generated))), files: s.files.filter(changed) },
    ...(untouched.length ? [{ heading: h<Copies>("div", { className: "src", title: "files the diff does not touch, shown because an agent note points at them" }, "untouched · noted"), files: untouched }] : [])];
}

// ---- the history

export type HistoryDo = "close" | { unfold: string } | { select: string } | { file: string; si: number; short: string; path: string };
const commitDay = (iso: string): string => new Date(iso).toLocaleDateString("en", { weekday: "short", month: "short", day: "numeric" });
const commitTime = (iso: string): string => (iso ? new Date(iso).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "");
const count = (cls: "adds" | "dels", sign: string, n: number): El<never> => h("span", { className: cls + (n ? "" : " zero") }, sign + n);
const plural = (n: number): string => `commit${n === 1 ? "" : "s"}`;

/** Every commit with the files it changed, under the day it was made. */
export function history(sources: readonly Source[]): El<HistoryDo>[] {
  const n = sources.reduce((n, s) => n + (s.commits?.length ?? 0), 0);
  return [
    h<HistoryDo>("div", { className: "hist-top" }, h("span", { className: "label" }, `${n} ${plural(n)}, oldest first`),
      h<HistoryDo>("button", { className: "rox", style: "position:static", title: "close the history", ariaLabel: "close the history", do: "close" }, icon("close"))),
    h("div", { className: "hist-hint" }, "Click a commit to see its changes. Ctrl-click adds or removes one, Shift-click selects a range."),
    ...sources.flatMap((s, si) => {
      if (!s.commits?.length) return [];
      const max = Math.max(1, ...s.commits.flatMap((c) => c.files.map((f) => f.adds + f.dels)));
      let day = "";
      return [...(sources.length > 1 ? [h("div", { className: "label", style: "margin:12px 4px 4px" }, s.label)] : []), ...s.commits.flatMap((c) => {
        const was = day;
        if (c.date) day = commitDay(c.date);
        return [...(day !== was ? [h("div", { className: "hist-day" }, day)] : []), commitRow(c, si, max)];
      })];
    })];
}
function commitRow(c: Commit, si: number, max: number): El<HistoryDo> {
  const id = `${si}:${c.short}`;
  return h<HistoryDo>("div", { className: `hc${c.short === "worktree" ? " wt" : ""}`, dataset: { id }, do: { select: id } }, ...kept<Child<HistoryDo>>([
    h<HistoryDo>("div", { className: "hc-head" }, c.body ? h<HistoryDo>("button", { className: "fold", title: "show the whole commit message", do: { unfold: id } }) : h("span", { className: "fold" }),
      h("span", { className: "sha" }, c.short), h("span", { className: "subj", title: c.subject }, c.subject), h("span", { className: "when", title: c.date }, commitTime(c.date))),
    c.body && h("div", { className: "hc-body" }, c.body),
    h<HistoryDo>("div", { className: "hc-files" }, ...c.files.map((f) => {
      const dir = dirOfPath(f.path);
      return h<HistoryDo>("div", { className: "hc-file", title: (f.oldPath ? f.oldPath + " → " : "") + f.path, do: { file: id, si, short: c.short, path: f.path } },
        stat(f), h("span", { className: "hc-p" }, ...kept([dir && h("span", { className: "d" }, dir), h("b", {}, f.path.slice(dir.length))])),
        count("adds", "+", f.adds), count("dels", "−", f.dels), churnBar(f.adds, f.dels, max));
    }))]));
}
/** How many characters wide the history's counts of a kind are, their sign included. */
export const widest = (sources: readonly Source[], of: "adds" | "dels"): number =>
  String(Math.max(0, ...sources.flatMap((s) => (s.commits ?? []).flatMap((c) => c.files.map((f) => f[of]))))).length + 1;

// ---- the banners

export type BannerDo = Copies | "dismiss" | "full";
/** Over a lens: what it shows, and the way back. */
export const lensBar = (selected: number, commits: number): El<BannerDo> => h<BannerDo>("div", { className: "lensbar" },
  h("span", {}, h("b", {}, `${selected} of ${commits} ${plural(commits)} selected.`),
    ` Below are only ${selected === 1 ? "its" : "their"} changes. A comment written here shows on its file in the full diff too; the agent's notes on the full diff stay there.`),
  button<BannerDo>("", "back", "full diff", "back to every change (H)", "full"));
const banner = (cls: string, strong: string, ...words: Child<BannerDo>[]) => h<BannerDo>("div", { className: `readonly ${cls}` }, h("strong", {}, strong), ...words, dismiss<BannerDo>("dismiss"));
export const readOnly = (http: boolean, key: string): El<BannerDo> => http
  ? banner("", "read-only", ", served by a server that does not save comments: it shows the ones saved and takes no new ones.")
  : banner("", "read-only", ", opened as a file. To comment, run ", h("code", {}, `diffview --serve ${key}`), " and open the page it prints.");
export const notSaving = (key: string): El<BannerDo> => banner("savefail", "not saving",
  ": the container hub stopped answering. What you type stays in this browser and is saved once the hub is back; reload only after that. Start it again with ",
  h("code", {}, `diffview --serve ${key}`), copyButton(`diffview --serve ${key}`),
  ", and this page saves everything back on its own. Or press ", h("code", {}, "y"), " to copy your comments out.");
/** The watcher is gone: for good once a repo it read was removed, where its command would only fail. */
export const notFollowing = (gone: boolean, restart: string): El<BannerDo> => banner("watchgone", "not following its sources.", ...(gone
  ? [" A repo this page was read from has been removed, so this page is final; comments still save."]
  : [" The diffview watcher that rebuilt this page has stopped; comments still save. Start it again with ", h("code", {}, restart), copyButton(restart), " and the page catches up."]));
export const nothingHere = (lensed: boolean): string => lensed ? "the selected commits undo each other, so together they change nothing"
  : "no changes in the sources yet. The page regenerates when they appear";

// ---- the bar

export type BarDo = Copies | { press: Tool };
export type Tool = "session" | "side" | "split" | "wrap" | "notes" | "hist" | "all" | "comments" | "diff" | "annotated" | "more" | "scheme";
/** A control: its icon, a number beside it where it has one, and a tooltip that keys.js adds its key to. The bar folds the ones with a rank behind ⋯
 * while it is too narrow for them, the lowest first. */
function tool(id: string, press: Tool, name: IconName, what: string, more: string | null, { count = false, end = false, rank }: { count?: boolean; end?: boolean; rank?: number } = {}): El<BarDo> {
  return h<BarDo>("span", { className: `tool${end ? " end" : ""}`, ...(rank && { dataset: { fold: rank } }) },
    h<BarDo>("button", { className: "icon-button", id, ariaLabel: what, do: { press } }, ...(press === "scheme" ? [icon("sun", "sun"), icon("moon", "moon")] : [icon(name)]),
      ...(count ? [h("span", { className: "count" })] : [])),
    h("div", { className: "tip", role: "tooltip" }, h("p", {}, what), ...(more ? [h("p", {}, more)] : [])));
}
export function bar(data: Pick<Data, "title" | "session" | "resume" | "generated" | "sources">, commits: number, modes: readonly { mode: string; title: string; on: boolean }[]): El<BarDo> {
  // the title copies every source's range, one to a line: what the page showed, to paste where it is talked about
  const specs = data.sources.filter((s) => s.spec).map((s) => specOf(s, data.generated)), copies = clickCopy(data.title, specs.join("\n"), "the ranges");
  const title: Child<Copies> = specs.length ? { ...copies, props: { ...copies.props, title: `${data.title}\n\n${copies.props.title}` } } : data.title;
  const more = "the controls that do not fit in the bar";
  return h<BarDo>("div", { className: "top", dataset: { keys: "below" } },
    h<BarDo>("span", { className: "title" }, h<BarDo>("h1", { id: "title", title: data.title }, title),
      ...(data.session ? [tool("session-btn", "session", "terminal", "copy the command that resumes the session", data.resume, { rank: 4 })] : [])),
    h("span", { className: "totals", title: "lines added and removed", dataset: { fold: 1 } }),
    h("span", { className: "progress", title: "files viewed" }, h("span", { className: "count", id: "viewed-count" })),
    h("span", { className: "filterbox", dataset: { fold: 7 } }, h("input", { type: "search", placeholder: "filter files", id: "filter", ariaLabel: "filter the files" }),
      h("span", { className: "modes" }, ...modes.map((m) => h("button", { className: `pill${m.on ? " on" : ""}`, title: m.title, dataset: { mode: m.mode } }, m.mode)))),
    h<BarDo>("span", { className: "tools" },
      tool("side-btn", "side", "tree", "the file tree", null),
      tool("split-btn", "split", "split", "two columns, or one", "The old version beside the new, or removed lines above added ones.", { rank: 3 }),
      tool("wrap-btn", "wrap", "wrap", "wrap long lines", null, { rank: 2 }),
      tool("notes-btn", "notes", "agent", "the agent's notes", "Shown among the code, or hidden.", { rank: 5 }),
      ...(commits ? [tool("hist-btn", "hist", "commit", "the commits", "The files each one changed. Select commits to see only their changes.", { count: true, rank: 9 })] : []),
      tool("comment-all", "all", "addComment", "comment on the whole diff", "On no file or line; it stands at the top of the page."),
      tool("copy-btn", "comments", "copy", "copy your comments", "The open ones, as markdown for the agent that wrote this.", { count: true }),
      tool("diff-btn", "diff", "patch", "copy the patch", "The diff as the page shows it, the lines you opened around it included.", { rank: 6 }),
      tool("diff-ann-btn", "annotated", "patchComments", "copy the patch with the comments in it", "Your open comments and the agent's notes, each under the lines it is about.", { end: true, rank: 8 }),
      h<BarDo>("span", { className: "tool end more-tool" }, h<BarDo>("button", { className: "icon-button", id: "more-btn", ariaLabel: more, title: more, do: { press: "more" } }, icon("more"))),
      tool("scheme", "scheme", "sun", "colour scheme", "Kept for every diff.", { end: true })));
}
/** The ranks that fold for the bar to fit, lowest first, as few as do; `over` says whether it still is too wide with these folded. */
export function folding(ranks: readonly number[], over: (folded: readonly number[]) => boolean): number[] {
  const order = [...ranks].sort((a, b) => a - b);
  for (let n = 0; n < order.length; n++) if (!over(order.slice(0, n))) return order.slice(0, n);
  return order;
}
/** The bar's numbers and which of its controls are on. */
export const barNow = (at: { side: boolean; split: boolean; wrap: boolean; notes: boolean; history: boolean; selected: number; commits: number; open: number; viewed: number; files: number }) => ({
  on: { "side-btn": at.side, "split-btn": at.split, "wrap-btn": at.wrap, "notes-btn": at.notes, "hist-btn": at.selected > 0 || at.history },
  counts: { "hist-btn": at.selected ? `${at.selected}/${at.commits}` : String(at.commits), "copy-btn": String(at.open) },
  viewed: `${at.viewed}/${at.files}`,
});
