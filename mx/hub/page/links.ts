// What a link clicked in a page does.
import type { Listed } from "./contract.ts";
import { base, hostIn, hostOf, keyIn, peerOf, toHost, unitAt, type Net } from "./hosts.ts";
import type { Placed } from "./rail.ts";

/** A page on another origin that refuses to be framed, as its unit lists it. */
export const refuses = (units: readonly Pick<Placed, "refusing">[], href: string, origin: string): boolean =>
  units.some((u) => u.refusing.some((url) => new URL(url, origin).href === href));

/** The page a link in one of the unit's pages goes to: by the path the session page's line names, else by its address. */
export const samePage = (origin: string, a: string, b: string): boolean => new URL(a, origin).href.split("#")[0] === new URL(b, origin).href.split("#")[0];
const pageOf = (origin: string, pages: readonly Listed[] | undefined, link: { href: string; artefact?: string | undefined }): Listed | null =>
  pages?.find((p) => (!!link.artefact && p.artefact === link.artefact) || samePage(origin, p.url, link.href)) ?? null;

type Keys = Pick<MouseEvent, "ctrlKey" | "metaKey" | "shiftKey">;
export interface Link {
  href: string;
  artefact?: string | undefined;
  download: boolean;
}
export type LinkDo = { tab: string } | { over: Listed } | { route: string } | null;
/** A click on a link in the page at `here`: null leaves it to the browser. `pages` is the unit's, on a phone, where one opens over the screens. */
export function onLink(origin: string, link: Link, here: string, keys: Keys, pages: readonly Listed[] | null = null): LinkDo {
  if (link.download || link.href.startsWith("javascript:") || link.href.split("#")[0] === here) return null; // the last a jump within the page
  if (keys.ctrlKey || keys.metaKey || keys.shiftKey) return { tab: link.href };
  const over = pages && pageOf(origin, pages, link);
  return over ? { over } : { route: link.href };
}

/** The hub a link in a page of unit U goes to, and its target as that hub spells it: a peer's page is under its prefix, a file:// link is on
 * the unit's host. */
export function targetOf(net: Net, href: string, U: string | null): { host: string; target: string } {
  const host = hostIn(net, href) ?? hostOf(net, U);
  return { host, target: toHost(net, host, href.startsWith(`${net.origin}/`) ? href.slice(net.origin.length) : href) };
}

/** The address the hub tab opens at with the list of what waits on you open, and a link to it. */
export const WAITING = "/#waiting";
/** What an address asks of that list, by its fragment, whatever unit the address is at: to show it, or to put it away where it is open. */
export const listAsked = (hash: string): "show" | "toggle" | null => (hash === "#waiting" ? "show" : hash === "#waiting-toggle" ? "toggle" : null);
/** The budget whose week an address asks to be shown over the tab, by its fragment: `#drain=agy/gemini`, or `#drain` for the one looked at last, "". */
export const drainAsked = (hash: string): string | null => (hash === "#drain" ? "" : hash.startsWith("#drain=") ? decodeURIComponent(hash.slice(7)) : null);
/** A link the tab follows itself, asking the hub nothing: the list of what waits on you, or a unit by its address. */
export function within(net: Net, href: string, U: string | null): { waiting: true } | { go: string } | null {
  if (href === net.origin + WAITING) return { waiting: true };
  const { host, target } = targetOf(net, href, U), key = /[?#]/.test(target) ? null : unitAt(target), peer = peerOf(key);
  return key ? { go: peer && net.peers.includes(peer) ? key : keyIn(net, host, key) } : null;
}

/** What the hub made of a link (POST /api/open), its unit and addresses as this tab has them. */
export interface Opened {
  board?: string;
  unit?: string;
  id?: string;
  copy?: string;
  error?: string;
  tab?: string | null;
}
export type OpenedDo = { board: string } | { go: string } | { copy: string } | { note: string } | { over: string; of: string } | { tab: true } | null;
export const opened = (r: Opened, U: string | null, phone: boolean): OpenedDo => r.board ? { board: r.board } : r.unit && r.unit !== U ? { go: r.unit }
  : r.copy ? { copy: r.copy } : r.error ? { note: `not opened: ${r.error}` } : phone && r.id && r.unit ? { over: r.id, of: r.unit } : r.tab ? { tab: true } : null;

/** A link to a session goes there at once where the tab holds it, else once the hub has read it, seconds on a busy host. It takes nobody
 * away who has gone elsewhere since the click, made in unit `from`. */
export const follows = (held: boolean, from: string | null, current: string | null): "now" | "once read" | null => current !== from ? null : held ? "now" : "once read";

/** The image a click looks at closer: one not in a link, or in a link to itself, and no icon. */
export const lookable = (img: { src: string; width: number; height: number }, link: string | null): boolean =>
  !!img.src && (link === null || link.split("#")[0] === img.src.split("#")[0]) && img.width >= 48 && img.height >= 48;

export type LookDo = { close: true } | { keep: true } | { tab: true } | { note: string } | null;
export function lookKey(key: string, src: string): LookDo {
  if (key === "Escape") return { close: true };
  if (key === "o") return { tab: true };
  if (key !== "p") return null;
  return src.startsWith("data:") ? { note: "the image is part of its page, with no address to keep it by; o opens it as a browser tab" } : { keep: true };
}

/** The address a browser tab opens a link by: it cannot open file:// from an http page, and the hub of the host the file is on serves the same file. */
export function inTab(net: Net, href: string, host: string): string {
  if (!href.startsWith("file://")) return href;
  const { pathname, search, hash } = new URL(href);
  return `${net.origin}${base(net, host)}/f${pathname}${search}${hash}`;
}
