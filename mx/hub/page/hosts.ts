// This hub's own units and those of the peers it relays at /h/<host>/ (container-hub's docstring).
// A peer's unit is keyed here as <host>/<its key>, and its addresses sit under its host's prefix, so the rest of the tab handles every
// unit alike. A unit's key is a session id or "loose", neither of which holds a /.
import type { Details, Row } from "./contract.ts";

export interface Net {
  /** This hub's host. */
  home: string;
  /** The hosts it relays. */
  peers: readonly string[];
  /** The tab's own. */
  origin: string;
}

type Key = string | null | undefined;

/** null for a unit of this hub's own host */
export const peerOf = (U: Key): string | null => (U?.includes("/") ? U.slice(0, U.indexOf("/")) : null);
export const hostOf = (net: Net, U: Key): string => peerOf(U) ?? net.home;
export const keyOf = <K extends Key>(U: K): K | string => (U?.includes("/") ? U.slice(U.indexOf("/") + 1) : U);
export const keyIn = <K extends Key>(net: Net, host: string, key: K): K | string => (host === net.home || key == null ? key : `${host}/${key}`);
export const base = (net: Net, host: string | null | undefined): string => (!host || host === net.home ? "" : `/h/${encodeURIComponent(host)}`);

/** The address the hub tab has while you are in the unit, the homepage's where you are in none, and the unit an address names. */
export const addressOf = (U: string | null): string => (U === null ? "/" : `/u/${U.split("/").map(encodeURIComponent).join("/")}`);
export const unitAt = (path: string): string | null => (path.startsWith("/u/") ? decodeURIComponent(path.slice(3)) : null);

type Known = Pick<Row, "unit"> & Partial<Pick<Row, "called" | "contexts">>;
/** What names a unit in every context its session goes on in: what the session is called, its key where it is called nothing. */
export const lasting = (u: Known): string => (u.called ? [peerOf(u.unit), u.called].filter(Boolean).join("/") : u.unit);
/** The unit a key names among these: its own, or that of the session it is the lasting name or an earlier context of. */
export const named = <U extends Known>(units: readonly U[], key: Key): U | undefined => units.find((u) => u.unit === key)
  ?? units.find((u) => lasting(u) === key || (peerOf(u.unit) === peerOf(key) && !!u.contexts?.includes(keyOf(key)!)));

/** The peer an address of this hub's is under, or null. */
export function hostIn(net: Net, url: unknown): string | null {
  const named = String(url).replace(net.origin, "").match(/^\/h\/([^/?#]+)\//)?.[1];
  const host = named === undefined ? null : decodeURIComponent(named);
  return host !== null && net.peers.includes(host) ? host : null;
}

/** An address a host's hub gave, as this tab reaches it: the relay's prefix put in. */
export function under<T>(net: Net, host: string | null, url: T): T | string {
  const b = base(net, host);
  if (typeof url !== "string" || !b) return url;
  if (url.startsWith("/") && !url.startsWith("//")) return b + url;
  return url.startsWith(`${net.origin}/`) ? net.origin + b + url.slice(net.origin.length) : url;
}

/** ...and back: the prefix taken out. */
export function toHost<T>(net: Net, host: string | null, url: T): T | string {
  const b = base(net, host);
  if (typeof url !== "string" || !b) return url;
  if (url.startsWith(`${b}/`)) return url.slice(b.length);
  return url.startsWith(`${net.origin}${b}/`) ? net.origin + url.slice(net.origin.length + b.length) : url;
}

type Answered = Pick<Row, "unit" | "board" | "handoff"> & Partial<Pick<Row, "refusing">> & Partial<Pick<Details, "members" | "pages" | "session_page">>;

/** A unit, or a hub's answer about one, as this tab has it. */
export function hosted<U extends Partial<Answered>>(net: Net, host: string, u: U): U & { host: string } {
  if (host === net.home) return { ...u, host };
  const here = (url: string) => under(net, host, url);
  const v: U & { host: string } = { ...u, host };
  if (u.unit !== undefined) v.unit = keyIn(net, host, u.unit);
  if (u.board) v.board = here(u.board);
  if (u.refusing) v.refusing = u.refusing.map(here);
  if (u.handoff?.url) v.handoff = { ...u.handoff, url: here(u.handoff.url) };
  if (u.session_page) v.session_page = { ...u.session_page, url: here(u.session_page.url) };
  if (u.members) v.members = u.members.map((m) => ({ ...m, url: here(m.url) }));
  if (u.pages) v.pages = u.pages.map((m) => ({ ...m, url: here(m.url) }));
  return v;
}

/** A request's body as the unit's host's hub takes it. */
export function outgoing(net: Net, body: { unit?: string | null; target?: unknown; [more: string]: unknown }): Record<string, unknown> {
  return {
    ...body,
    ...(body.unit !== undefined && { unit: keyOf(body.unit) }),
    ...(typeof body.target === "string" && { target: toHost(net, hostOf(net, body.unit), body.target) }),
  };
}
