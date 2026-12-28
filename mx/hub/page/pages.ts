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
export const diffLabel = (net: Net, m: Pick<Page, "url">): string => (own(net, m.url).startsWith("/diff?") ? "diff" : "review");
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

/** The unit's pages no turn links, as a group of its session page's column like a turn's, under no turn's number; null where there are none. */
export function unlinked(net: Net, pages: readonly Listed[]): El | null {
  const rest = pages.filter((p) => !p.linked);
  return rest.length ? h("section", { className: "group", id: "hub-unlinked", dataset: { listed: JSON.stringify(rest.map((p) => [p.url, p.title])) } },
    h("span", { className: "v-num turn-ref", title: "pages of this unit no turn links", textContent: "+" }),
    h("div", { className: "tl" }, h("span", { className: "hl", textContent: "pages no turn links" }), h("ol", {}, ...rest.map((p) => h("li", {}, h("span", { className: "n" }),
      h("a", { className: "artefact", href: new URL(p.url, net.origin).href, textContent: pageTitle(net, [], p), dataset: { artefact: p.artefact ?? "" },
        title: own(net, p.url).startsWith("/f/") ? decodeURIComponent(own(net, p.url).slice(2)) : p.url })))))) : null;
}
