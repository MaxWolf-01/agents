// Where a session runs, its profile and its host, and the places it may move to: each profile with its week's usage, each host with its free
// slots and its sessions at work.
import type { Profile, Usage } from "./contract.ts";
import { placeIcon as icon } from "./icons.ts";
import { label, weekUse } from "./limits.ts";
import type { Placed } from "./rail.ts";
import { h, type El } from "./view.ts";

/** What a host's hub says of moving there (GET /api/move-targets). */
export interface Targets {
  profiles: Profile[];
  slots: { slots: number; held: number } | null;
}
/** An idle or ended session its host still owns, of a base harness whose sessions move. */
export const movable = (u: Placed | null | undefined): u is Placed =>
  !!u?.session && !u.unreachable && !u.forked && !u.released && u.moves !== false && ["idle", "ended"].includes(u.state);
/** The hosts it may move to: between this tab's host and a peer that answers. */
export const moveTargets = (u: Placed | null | undefined, home: string, answering: readonly string[]): string[] =>
  !movable(u) ? [] : u.host === home ? answering.filter((x) => x !== home) : answering.includes(home) ? [home] : [];

export interface Places {
  u: Placed;
  home: string;
  answering: readonly string[];
  targets: ReadonlyMap<string, Targets | null>;
  units: readonly Pick<Placed, "host" | "state">[];
  usage: readonly Usage[];
  /** The names the hub gives accounts of its own host. */
  names: Record<string, string>;
  /** The row a first click armed. */
  armed: string | null;
  /** In epoch seconds. */
  now: number;
}
export type PlaceDo = { menu: true } | { to: string; profile: Profile } | { to: string; host: string };
type Part = El<PlaceDo>;

/** The profile it runs under, as its host's hub names and colours it; named by its directory where it declares none. */
export const profileOf = ({ targets, names }: Pick<Places, "targets" | "names">, host: string, account: string | null): Profile =>
  targets.get(host)?.profiles?.find((x) => x.dir === account) ?? { name: label(names, account ?? ""), dir: account ?? "", paths: [], colour: "" };
const dot = (colour: string): Part => h("span", { className: "hub-dot", ...(colour && { style: `--ink:var(--profile-${colour})` }) });

export function chip(p: Places, open: boolean): Part {
  const { name, colour } = profileOf(p, p.u.host, p.u.account);
  return h("button", { type: "button", className: "hub-chip", ariaHasPopup: "menu", ariaExpanded: String(open), do: { menu: true },
    title: `${p.u.account} on ${p.u.host}: move the session to another profile or host` },
    h("span", {}, dot(colour), name), h("span", {}, icon("server", 12), p.u.host), icon("chevron", 12));
}
/** The menu's rows. The first click on one arms it, the second moves the session there. */
export function menu(p: Places): Part[] {
  const row = (does: Exclude<PlaceDo, { menu: true }>, lead: Part, name: string, here: boolean, right: (Part | string)[]): Part => {
    const armed = p.armed === does.to;
    return h("button", { type: "button", className: `row${armed ? " armed" : ""}`, role: "menuitem", dataset: { what: does.to }, ...(here ? { ariaCurrent: "true" } : { do: does }) },
      lead, h("span", { textContent: name }), h("span", { className: "right" }, ...(armed ? ["click again to move"] : [...(here ? [icon("check", 13)] : []), ...right])));
  };
  const load = (host: string): string => {
    const s = p.targets.get(host)?.slots, busy = p.units.filter((x) => x.host === host && x.state === "busy").length;
    return [s && `${Math.max(0, s.slots - s.held)} of ${s.slots} slots free`, busy && `${busy} at work`].filter(Boolean).join(" · ");
  };
  const profiles = p.targets.get(p.u.host)?.profiles ?? [profileOf(p, p.u.host, p.u.account)], hosts = [...new Set([p.u.host, ...moveTargets(p.u, p.home, p.answering)])];
  return [h("div", { className: "head", textContent: "profile" }), ...profiles.map((x) => {
    const week = weekUse(p.usage.find((a) => a.account === x.dir), p.now);
    return row({ to: `profile:${x.dir}`, profile: x }, dot(x.colour), x.name, x.dir === p.u.account, week ? [week] : []);
  }), h("div", { className: "hr" }), h("div", { className: "head", textContent: "host" }),
  ...hosts.map((x) => row({ to: `host:${x}`, host: x }, icon("server", 13), x, x === p.u.host, [load(x)]))];
}
