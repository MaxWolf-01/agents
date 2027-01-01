// A unit's pages: what each is called, whether it is open, and the marks its session page's lines get.
import type { Listed } from "./contract.ts";
import { hostIn, toHost, type Net } from "./hosts.ts";
import type { Placed } from "./rail.ts";
import type { Shown } from "./reading.ts";
import { h, type El } from "./view.ts";

/** A page as a member of one unit, its `group`. */
export type Page = Shown["members"][number];

export const shown = (m: Pick<Page, "closed">): boolean => !m.closed;
const own = (net: Net, url: string): string => toHost(net, hostIn(net, url), url);
/** The review page an agent rendered reads "review", the render of the code ranges the ticket records reads "diff". */
const diffLabel = (net: Net, m: Pick<Page, "url">): string => (own(net, m.url).startsWith("/diff?") ? "diff" : "review");
/** A page is named by its artefact; the unit already says which ticket it works on. A diff page's artefact is the ticket's diff, so it is
 * named "review" or "diff" first, which a narrow tab keeps. */
export const pageTitle = (net: Net, units: readonly Pick<Placed, "unit" | "title">[], m: Pick<Page, "kind" | "url" | "ticket" | "title"> & { group?: string }): string =>
  m.kind === "session" ? `session · ${units.find((u) => u.unit === m.group)?.title ?? m.group}`
    : m.kind === "diff" ? `${diffLabel(net, m)} · ${m.ticket ?? m.title}` : m.title;

/** The unit's page that was minimized last. One that refuses to be framed counts as minimized from when an agent opened it until you open
 * it, `tabbed` telling when that was. */
export function minimizedLast(members: readonly Page[], U: string, tabbed: (url: string) => number | undefined): Page | null {
  const when = (m: Page) => (m.tab ? m.at : m.closed_at ?? 0);
  return members.filter((m) => m.group === U && m.kind !== "session" && (m.tab ? !(tabbed(m.url)! > m.at) : !shown(m))).sort((a, b) => when(b) - when(a))[0] ?? null;
}

/** What stands where a unit's pages would, while it has none open, or while the tab waits for `awaited`, the host it starts at. */
export const bareSays = (awaited: string | null, u: Pick<Placed, "title"> | null | undefined): string => awaited ? `${awaited} has not answered yet; its session opens here once it does`
  : `nothing of ${u?.title} is open beside its session page. Its lines there open a page, ctrl+alt+shift+w the one minimized last.`;
/** What the board's entry on the rail says under it: whose tickets the board marks, or why there is none. */
export const boardSays = (board: boolean, marking: Pick<Placed, "title" | "worked_on"> | null): string => !board ? "none here, in no tracker"
  : marking?.worked_on.length ? `ctrl+alt+b · marks ${marking.title}'s tickets` : "ctrl+alt+b";

/** What floats over every unit: the board, which is a whole tree's, the landscape, every tracker's, or what each subscription's week went into; "" for none. */
export type Over = "board" | "landscape" | "drain" | "";
export const LANDSCAPE = "/landscape", DRAIN = "/drain";
export const boardId = (url: string): string => `board~${url}`;
/** What floats, as a view of the workspace; null while nothing does, an open board with no tracker to show included. */
export const floats = (over: Over, board: string | null): { id: string; url: string } | null =>
  over === "landscape" ? { id: LANDSCAPE, url: LANDSCAPE } : over === "drain" ? { id: DRAIN, url: DRAIN } : over === "board" && board ? { id: boardId(board), url: board } : null;
/** The key on the tab of what floats. */
export const floatKey = (kind: string | undefined): string | null => kind === "board" ? "b" : kind === "landscape" ? "⇧l" : kind === "drain" ? "⇧u" : null;

export type How = "open" | "minimized" | "tab" | "";
export const GLYPH: Record<How, string> = { open: "●", minimized: "–", tab: "↗", "": "○" };
export const HOW: Record<How, string> = { open: "open", minimized: "minimized", tab: "refuses to be framed, so its line opens it as a browser tab", "": "not opened yet" };
/** How each page a session page lists stands, by its artefact. */
export function marksOf(u: Pick<Placed, "unit"> & { pages?: readonly Listed[] }, members: readonly Page[]): Map<string | undefined, How> {
  return new Map((u.pages ?? []).map((p) => {
    const m = members.find((x) => x.group === u.unit && x.mid === p.id);
    return [p.artefact, p.tab ? "tab" : !m ? "" : shown(m) ? "open" : "minimized"];
  }));
}

const CHEVRON = (): El => h("svg", { className: "ico chev", viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.7", "stroke-linecap": "round",
  "stroke-linejoin": "round", "aria-hidden": "true", innerHTML: '<path d="m9 18 6-6-6-6"/>' });

/** The unit's pages no turn links, as a fold of its session page's list like its files; null where there are none. */
export function unlinked(net: Net, pages: readonly Listed[]): El | null {
  const rest = pages.filter((p) => !p.linked);
  return rest.length ? h("details", { className: "more-links", id: "hub-unlinked", dataset: { listed: JSON.stringify(rest.map((p) => [p.url, p.title])) } },
    h("summary", { className: "fold-head", dataset: { tip: "Pages this session opened on the hub\nNo turn told you of them." } }, CHEVRON(),
      h("span", { className: "count", textContent: `${rest.length} other page${rest.length > 1 ? "s" : ""} it opened` })),
    h("ul", {}, ...rest.map((p) => h("li", {}, h("span", { className: "name" },
      h("a", { className: "artefact", href: new URL(p.url, net.origin).href, textContent: pageTitle(net, [], p), dataset: { artefact: p.artefact ?? "" },
        title: own(net, p.url).startsWith("/f/") ? decodeURIComponent(own(net, p.url).slice(2)) : p.url })))))) : null;
}
