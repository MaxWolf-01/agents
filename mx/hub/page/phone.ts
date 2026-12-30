// At phone width: one screen at a time, the rail, the unit's session page with its box, or the unit's pages; a page opens over all three.
import type { Listed } from "./contract.ts";
import { samePage } from "./links.ts";
import { needs, type Placed } from "./rail.ts";
import { h, type El } from "./view.ts";

export type Screen = "rail" | "session" | "pages";
export interface Paged {
  unit: string;
  url: string;
  title: string;
}
/** A step of the browser's history, which the back gesture comes back to. */
export interface Step {
  /** null at the desk, which shows them all. */
  screen: Screen | null;
  unit: string | null;
  page: Paged | null;
  /** What waits on you is open over it. */
  queue: boolean;
}
type Unit = Placed & { pages?: readonly Listed[] };

/** A reload stays where the tab was. A tab opened at a unit's address starts in its session page, with the page the address names over it, a
 * step of its own, as any page opened over a screen; any other starts at the rail. */
export function startsAt(kept: Step | null, unit: string | null, asked: boolean, over: Paged | null): Step[] {
  if (kept?.screen && !asked) return [{ ...kept, unit, queue: false }];
  const first: Step = { screen: asked && unit ? "session" : "rail", unit, page: null, queue: false };
  return over ? [first, { ...first, page: over }] : [first];
}

/** Those that can be framed, which a page over the screens steps through, and where it is among them. */
function among(origin: string, pages: readonly Listed[] | undefined, url: string): { framed: Listed[]; at: number } {
  const framed = (pages ?? []).filter((p) => !p.tab);
  return { framed, at: framed.findIndex((p) => samePage(origin, p.url, url)) };
}
/** "2/3", or nothing where there is none to step to. */
export function placeAmong(origin: string, pages: readonly Listed[] | undefined, url: string): string {
  const { framed, at } = among(origin, pages, url);
  return at >= 0 && framed.length > 1 ? `${at + 1}/${framed.length}` : "";
}
export function pageBeside(origin: string, pages: readonly Listed[] | undefined, url: string, step: 1 | -1): Listed | null {
  const { framed, at } = among(origin, pages, url);
  return at < 0 ? null : framed[(at + step + framed.length) % framed.length]!;
}

/** What the bar at the bottom says: how many sessions want you, the unit you are in, and its pages. */
export const barOf = (units: readonly Unit[], u: Unit | null, current: string | null): { waiting: number | ""; label: string; title: string; pages: number | ""; none: boolean } => {
  const numbered = units.filter((x) => x.number);
  return { waiting: numbered.filter((x) => x.state === "waiting" || x.tty_job || needs(x, current)).length || "", label: u?.title ?? "session",
    title: u ? `session · ${u.title}` : "the first session on the rail", pages: u?.pages?.length ?? "", none: !u && !numbered.length };
};

/** What a row says of a page beside its title: why it opens otherwise, and where it is. */
const placeOf = (p: Listed): string => [p.tab && "opens as a browser tab", !p.linked && "no turn links it", p.artefact?.split("/agent/").pop()].filter(Boolean).join(" · ");
export type PagesDo = { tab: string } | { over: Paged };
/** The unit's pages, each by the title its line on the session page has. */
export function pagesList(u: Unit, titles: readonly string[]): El<PagesDo>[] {
  const pages = u.pages ?? [], where = [u.tree, u.repo].filter(Boolean).join(" · ") || "no ticket";
  return [h("div", { className: "head" }, h("div", { className: "v-h3", textContent: u.title }),
    h("div", { className: "v-meta", textContent: `${pages.length} page${pages.length === 1 ? "" : "s"} · ${where}` })),
  pages.length ? h("ol", {}, ...pages.map((p, i) => h("li", {}, h<PagesDo>("button", { type: "button", do: p.tab ? { tab: p.url } : { over: { unit: u.unit, url: p.url, title: titles[i]! } } },
    h("b", { textContent: titles[i]! }), h("span", { className: "v-meta", textContent: placeOf(p) })))))
    : h("p", { className: "v-meta none", textContent: "no page yet: the pages its turns link, and those its agents open, are listed here" })];
}
