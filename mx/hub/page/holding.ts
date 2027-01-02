// Which sessions a tab holds: their details read, their pages loaded. The rest it reads and loads as you go to them.
import { fresh, needs, rises, type Placed } from "./rail.ts";

/** How many a tab holds, whatever runs, beside those it cannot let go of. */
export const HELD = 12;
/** How many of them go to those you were in last, before any that waits on you. */
const LAST = 6;

const waits = (u: Placed): boolean => rises(u) || !!needs(u, null) || fresh(u, null).length > 0;

/** The units the tab holds, having held `was`: the one you are in, the ones you were in last, then those that wait on you, the one that waits
 * longest first, which ctrl+alt+n goes to, then again by when you were there. One of `was` whose pages hold something of yours that would go
 * with them (`keeps`) stays; only one about to go is asked. */
export function held(units: readonly Placed[], current: string | null, was: ReadonlySet<string>, keeps: (unit: string) => boolean): Set<string> {
  const numbered = units.filter((u) => u.number), last = numbered.toSorted((a, b) => b.visited - a.visited || a.number! - b.number!);
  const order = [...last.slice(0, LAST), ...numbered.filter(waits).sort((a, b) => a.last - b.last), ...last];
  const out = new Set(units.filter((u) => u.unit === current).map((u) => u.unit));
  for (const u of order) if (out.size < HELD) out.add(u.unit);
  for (const u of numbered) if (was.has(u.unit) && !out.has(u.unit) && keeps(u.unit)) out.add(u.unit);
  return out;
}
