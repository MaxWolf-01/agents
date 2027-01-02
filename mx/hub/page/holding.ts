// Which sessions a tab holds: their details read, their pages loaded. The rest it reads and loads as you go to them.
import { fresh, needs, rises, type Placed } from "./rail.ts";

/** How many a tab holds, whatever runs, but for those it cannot let go. */
export const HELD = 12;
/** How many of them go to those you were in last, before any that waits on you. */
const LAST = 6;

const waits = (u: Placed): boolean => rises(u) || !!needs(u, null) || fresh(u, null).length > 0;

/** The units the tab holds: the one you are in, those of `keeps`, whose pages hold something of yours that would go with them, the ones you
 * were in last, then those that wait on you, the one that waits longest first, which ctrl+alt+n goes to, then again by when you were there. */
export function held(units: readonly Placed[], current: string | null, keeps: (unit: string) => boolean): Set<string> {
  const numbered = units.filter((u) => u.number), last = numbered.toSorted((a, b) => b.visited - a.visited || a.number! - b.number!);
  const stay = units.filter((u) => u.unit === current || (u.number && keeps(u.unit)));
  const order = [...last.slice(0, LAST), ...numbered.filter(waits).sort((a, b) => a.last - b.last), ...last];
  const out = new Set(stay.map((u) => u.unit));
  for (const u of order) if (out.size < HELD) out.add(u.unit);
  return out;
}
