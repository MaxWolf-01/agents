// The rail's order and numbers, over every host's units, as each hub orders its own (container-hub's docstring), the list under the pins as
// the view has it.
import type { Hosted } from "./reading.ts";

export type Placed = Hosted & { place?: number | null; found?: boolean };

export interface View {
  sort: keyof typeof SORTS;
  /** The sessions at work on top. */
  working: boolean;
  group: "project" | "host" | "";
  /** What the list leaves out, each `host:<name>` or `project:<name>`. */
  hidden: string[];
}

type Sort = { key: string; label: string; tip: string; by: (a: Placed, b: Placed) => number };

export const SORTS = {
  started: { key: "s", label: "started", tip: "in the order the hub first saw them, the oldest first; a new one joins at the foot", by: (a, b) => a.started - b.started },
  activity: { key: "t", label: "last turn", tip: "the latest turn's end first", by: (a, b) => b.last - a.last },
  prompted: { key: "p", label: "last prompt", tip: "the session you last sent a prompt first", by: (a, b) => (b.prompted ?? 0) - (a.prompted ?? 0) },
} satisfies Record<string, Sort>;

export const VIEW: View = { sort: "started", working: false, group: "project", hidden: [] };

/** The view as a browser profile kept it, or the default. */
export function viewFrom(kept: string | null): View {
  try {
    return { ...VIEW, ...JSON.parse(kept ?? "{}") };
  } catch {
    return { ...VIEW };
  }
}

export const viewChanged = (view: View): boolean => JSON.stringify({ ...view, hidden: [...view.hidden].sort() }) !== JSON.stringify(VIEW);
export const projectOf = (u: Pick<Placed, "project">): string => u.project || "no project";
export const viewGroup = (view: View, u: Pick<Placed, "host" | "project">): string => (view.group === "host" ? u.host : view.group === "project" ? projectOf(u) : "");
export const inView = (view: View, u: Placed): boolean => !view.hidden.includes(`host:${u.host}`) && !view.hidden.includes(`project:${projectOf(u)}`);

/** Nothing reaches a unit whose host does not answer, so it has no number. */
const numberable = (u: Placed) => !!u.session && u.state !== "ended" && !u.dismissed && !u.unreachable;
/** A pin outlives its session's process: ended, it keeps its place. */
export const keepsPin = (u: Placed) => !!u.session && !u.dismissed && !u.unreachable;
export const rises = (u: Placed): boolean => u.state === "waiting" || !!u.tty_job;
const lastUsed = (u: Placed) => Math.max(u.last ?? 0, u.prompted ?? 0);
const first = (is: (u: Placed) => boolean) => (a: Placed, b: Placed) => +is(b) - +is(a);

/** The units in the rail's order, each with its number and the place it is pinned to, null where it has none. */
export function ordered(units: readonly Placed[], view: View): Placed[] {
  const places = new Map<number, Placed>(); // a place two hosts' units hold is the latest pin's
  const pins = units.flatMap((u) => (keepsPin(u) && u.pinned ? [{ u, ...u.pinned }] : []));
  for (const { u, place } of pins.sort((a, b) => a.at - b.at)) places.set(place, u);
  const pinned = [...places].sort(([a], [b]) => a - b).map(([place, u]) => ({ ...u, number: place, place }));
  const held = new Set(places.values());
  const rest = units.filter((u) => numberable(u) && !held.has(u) && inView(view, u)).sort((a, b) =>
    viewGroup(view, a).localeCompare(viewGroup(view, b)) || first(rises)(a, b) || (view.working ? first((u) => u.state === "busy")(a, b) : 0)
    || SORTS[view.sort].by(a, b) || a.started - b.started || (a.unit < b.unit ? -1 : 1));
  const listed = new Set([...held, ...rest]);
  const others = units.filter((u) => !listed.has(u)).sort((a, b) => (a.dismissed && b.dismissed ? lastUsed(b) - lastUsed(a) : b.last - a.last));
  const top = Math.max(0, ...places.keys());
  return [...pinned, ...rest.map((u, i) => ({ ...u, number: top + i + 1, place: null })), ...others.map((u) => ({ ...u, number: null, place: null }))];
}

const count = (n: number, one: string) => n > 0 && `${n} ${one}${n === 1 ? "" : "s"}`;

/** When an agent opened each page it opened since you were last in the unit, counted only for a session that runs: an ended session's or the
 * loose pages' are listed in their session page, not pressed on you. */
export const fresh = (u: Placed, current: string | null): number[] =>
  u.unit === current || !u.session || u.state === "ended" ? [] : u.agent_opened_at.filter((at) => at > u.visited);

/** Why an idle session needs you, or null: its open questions and to-dos, and a turn record written since you last visited its unit, which
 * the unit you are in has none of. */
export function needs(u: Placed, current: string | null): string[] | null {
  const why = [count(u.needs_you?.questions ?? 0, "open question"), count(u.needs_you?.todos ?? 0, "to-do"),
    !!u.needs_you?.unseen && u.unit !== current && "a turn record you have not seen"].filter((w) => typeof w === "string");
  return why.length ? why : null;
}

/** The unit whose news is the oldest, of those but the one you are in. */
export function oldestNews(units: readonly Placed[], current: string | null): Placed | null {
  const news = units.flatMap((u) => { const at = fresh(u, current); return at.length ? [{ u, at: Math.min(...at) }] : []; });
  return news.sort((a, b) => a.at - b.at)[0]?.u ?? null;
}

/** The unit `step` on from the one you are in, wrapping round; from outside the numbers, the first or the last. */
export function stepped(units: readonly Placed[], current: string | null, step: 1 | -1): Placed | null {
  const numbered = units.filter((u) => u.number), at = numbered.findIndex((u) => u.unit === current);
  return numbered[at < 0 ? (step > 0 ? 0 : numbered.length - 1) : (at + step + numbered.length) % numbered.length] ?? null;
}

/** The first of the five places no unit is pinned to. */
export const freePlace = (units: readonly Placed[]): number | null => [1, 2, 3, 4, 5].find((p) => !units.some((u) => u.place === p)) ?? null;
