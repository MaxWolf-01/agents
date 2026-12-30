// Where a tab opens: at the unit its address or its last visit names, once the host that holds the unit has answered.
import type { Index } from "./contract.ts";
import { peerOf, unitAt } from "./hosts.ts";
import { shown, type Page } from "./pages.ts";
import type { Step } from "./phone.ts";
import type { Placed } from "./rail.ts";

/** Where a load of the tab at this path starts: `kept` is the step of the browser's history it is at, null for an address come to, and `last`
 * the unit this browser was last in, whichever tab was. */
export function starts(path: string, kept: Pick<Step, "unit"> | null, last: string | null): Pick<Tab, "asked" | "current"> {
  const named = unitAt(path);
  return { asked: kept && kept.unit === named ? null : named, current: named ?? (kept ? kept.unit : last) };
}

export interface Tab {
  /** The unit you came to by the tab's address, null for an address at none and at a reload; and the page of it the fragment names. */
  asked: string | null;
  fragment: string;
  /** The unit it opens at. */
  current: string | null;
  peers: readonly string[];
  /** The peers read whole once, and the units whose details the tab holds. */
  settled: ReadonlySet<string>;
  held: { has(unit: string): boolean };
  /** You did something since the tab first waited: the keyboard stays where you have it. */
  moved: boolean;
  phone: boolean;
  /** The page that had the keyboard before a reload. */
  had: string | null;
}
type Units = readonly Pick<Placed, "unit">[];

export interface Opened {
  /** Why the tab opens at no unit, though one was named; null where it does, or none was asked for by address. */
  note: string | null;
  at: string | null;
  /** Whether you enter the unit, as a link to it does, or are in it still, as after a reload. */
  enters: boolean;
  /** The page the address names, and the one that gets the keyboard. */
  arrived: Page | null;
  front: string | null;
}

/** A unit of a peer that has not answered yet is waited for, unless the tab can draw it already. */
export const waits = (t: Tab, units: Units): boolean => {
  const peer = peerOf(t.current);
  return !!peer && t.peers.includes(peer) && !t.settled.has(peer) && !(units.some((u) => u.unit === t.current) && t.held.has(t.current!));
};

/** `read` is every unit the hub lists, `units` those the tab shows. */
export function opens(t: Tab, read: Index["units"], units: Units, members: readonly Page[]): Opened {
  const at = units.some((u) => u.unit === t.current) ? t.current : null;
  const hidden = read.find((u) => u.unit === t.asked);
  const note = !t.asked || at ? null : hidden ? `${hidden.title} is under ${hidden.account}, hidden on the rail` : `no orchestrator ${t.asked} here yet`;
  const arrived = (t.asked && members.find((m) => m.group === t.asked && m.mid === t.fragment)) || null;
  const before = !t.asked && at ? members.find((m) => m.id === t.had && m.group === at && shown(m)) : null;
  return { note, at, enters: !!t.asked, arrived, front: t.phone || t.moved ? null : (arrived ?? before)?.id ?? null };
}
