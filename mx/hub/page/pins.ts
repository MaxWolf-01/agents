// Pinned: on top of the rail in its place, 1 to 5, numbered by it, until you unpin it or set it aside.
import { peerOf } from "./hosts.ts";
import { freePlace, type Placed } from "./rail.ts";

/** What is done of it: `change` made to the units at once, `posts` told to their hubs, the first with the change, and the words for the log. */
export interface Pinned {
  note: string;
  posts?: { what: "pin" | "unpin"; unit: string; place?: number }[];
  change?: (units: Placed[]) => void;
}

/** Pinning one set aside brings it back, and the unit that held the place lets it go, on its own host as on another; `place` null unpins. */
export function pinned(units: readonly Placed[], key: string, place: number | null, at: number): Pinned {
  const u = units.find((x) => x.unit === key);
  if (!u?.session || u.unreachable) return { note: `${u?.title ?? key} cannot be pinned: ${u?.unreachable ? "its host does not answer" : "it has no session"}` };
  const holder = place ? units.find((x) => x.place === place && x.unit !== key) : undefined;
  return {
    note: place ? `${u.title} pinned to ${place}${holder ? `, in place of ${holder.title}` : ""}` : `${u.title} unpinned`,
    posts: [place ? { what: "pin", unit: key, place } : { what: "unpin", unit: key }, ...(holder && peerOf(holder.unit) !== peerOf(key) ? [{ what: "unpin" as const, unit: holder.unit }] : [])],
    change: (all) => {
      for (const x of all) {
        if (x.unit === key) Object.assign(x, place ? { pinned: { place, at }, dismissed: false, unlisted: false } : { pinned: null });
        else if (place && x.pinned?.place === place) x.pinned = null;
      }
    },
  };
}
/** The pin on a row: unpins a pinned unit, else pins it to the first free place. */
export function toggled(units: readonly Placed[], key: string, at: number): Pinned {
  if (units.find((x) => x.unit === key)?.place) return pinned(units, key, null, at);
  const free = freePlace(units);
  return free ? pinned(units, key, free, at) : { note: "every place is taken: ctrl+alt+p and a number pins in that place's stead" };
}
/** The number after ctrl+alt+p: 1 to 5 pins the unit you are in there, 0 unpins it. */
export const pinKey = (units: readonly Placed[], current: string, n: number, at: number): Pinned =>
  n > 5 ? { note: "the places are 1 to 5" } : pinned(units, current, n || null, at);
