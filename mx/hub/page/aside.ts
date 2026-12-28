// Set aside: out of the numbers, its session closed, until you bring it back, resume it, pin it or send it a prompt; you stay where you are.
// One with something still running is left running, said so, until ctrl+alt+d is pressed in it again within a few seconds.
import type { Placed } from "./rail.ts";
import { resumable } from "./sessions.ts";

/** How long a first press asks to be confirmed, in ms. */
export const CONFIRM_MS = 5000;
/** What a second press would close all the same, until when. */
export type Armed = { unit: string; until: number } | null;
/** What a press does of the unit: `aside` sets it aside, `back` brings it back into the numbers or among the ended, `resume` opens its session
 * again, `close` closes it whatever still runs, and `list` takes it off the list of those set aside or puts it back on. */
export type Aside = { note: string } | { aside: string } | { back: string } | { resume: string } | { close: string } | { list: string; listed: boolean };

export const isArmed = (armed: Armed, unit: string, clock: number): boolean => armed?.unit === unit && clock < armed.until;

/** ctrl+alt+d in the unit you are in. */
export function asideKey(units: readonly Placed[], current: string | null, armed: Armed, clock: number): Aside {
  const u = units.find((x) => x.unit === current);
  if (!current) return { note: "you are in no orchestrator" };
  if (u?.dismissed) return isArmed(armed, current, clock) ? { close: current } : broughtBack(u);
  if (!u?.session || u.unreachable) return { note: `${u?.title ?? current} cannot be set aside: ${u?.unreachable ? "its host does not answer" : "it has no session"}` };
  return { aside: current };
}
/** Back from those set aside: resumed where its session was closed and can be. */
export const broughtBack = (u: Placed): Aside =>
  u.unreachable ? { note: `${u.title} cannot be brought back: its host does not answer` } : resumable(u) ? { resume: u.unit } : { back: u.unit };

/** ctrl+alt+shift+d in the unit you are in. */
export function listKey(units: readonly Placed[], current: string | null): Aside {
  const u = units.find((x) => x.unit === current);
  if (!u) return { note: "you are in no orchestrator" };
  return u.dismissed ? listed(u, u.unlisted) : { note: `${u.title} is not set aside; ctrl+alt+d sets it aside` };
}
export const listed = (u: Placed, on: boolean): Aside =>
  u.unreachable ? { note: `${u.title} cannot be ${on ? "put back on" : "taken off"} the list: its host does not answer` } : { list: u.unit, listed: on };

/** What the hub answers of a dismissal or a close: what still runs, so that nothing was closed, or what it closed. */
export interface Closing {
  runs?: string[];
  error?: string;
  closed?: string[];
  /** The `job`s it started, which a close cannot end: each runs in a tmux session of its own. */
  left?: string[];
  jobs_unread?: string;
}
export const leftWords = ({ left = [], jobs_unread }: Closing): string =>
  (!left.length ? "" : left.length > 1 ? `; jobs ${left.join(", ")} still run, each in its own tmux session` : `; job ${left[0]} still runs in its own tmux session`)
  + (jobs_unread ? `; its jobs could not be read, so ${left.length ? "others" : "some"} may still run: ${jobs_unread}` : "");
export const paneWords = (closed: string[]): string => `tmux pane${closed.length > 1 ? "s" : ""} ${closed.join(", ")}`;
export const stillRun = (runs: string[]): string => `${runs.join(", ")} still ${runs.length > 1 ? "run" : "runs"}`;

/** What a set aside did: a line for the log and, where it left the session running, or a second press closed it or failed to, one over the
 * unit's box as well; `armed` where a second press now closes it. */
export function asideSaid(title: string, a: Closing, forced = false): { note: string; armed: boolean; over: { text: string; refused: boolean } | null } {
  const runs = a.runs?.length ? a.runs : null;
  const said = runs ? `not closed: ${stillRun(runs)}; ctrl+alt+d again to close it anyway` : a.error ? `not closed: ${a.error}`
    : a.closed?.length ? `closed (${paneWords(a.closed)})${leftWords(a)}; ctrl+alt+d in it resumes it, as the arrow on its row does` : "";
  return { note: `${title} set aside${said && `, ${said}`}`, armed: !!runs, over: runs || forced ? { text: `set aside, ${said || "closed"}`, refused: !!(runs || a.error) } : null };
}
