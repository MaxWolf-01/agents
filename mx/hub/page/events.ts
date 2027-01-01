// What the tab does with what the hub tells it.
import { keyIn, under, type Net } from "./hosts.ts";
import type { Page } from "./pages.ts";

export interface Told {
  type: string;
  id?: string;
  unit?: string;
  /** The unit a session was handed off to. */
  to?: string;
  units?: string[];
  url?: string;
  by?: string;
  [more: string]: unknown;
}
/** A peer's event, as this tab keys and addresses it. */
export const toldBy = (net: Net, host: string, ev: Told): Told => ({ ...ev, ...(ev.unit && { unit: keyIn(net, host, ev.unit) }), ...(ev.to && { to: keyIn(net, host, ev.to) }),
  ...(ev.units && { units: ev.units.map((k) => keyIn(net, host, k)) }), ...(ev.url && { url: under(net, host, ev.url) }) });
/** An event for the pages in the tab's frames, or a program that follows /events/pages, alone, which changes nothing of the hub's index. */
export const forPages = (ev: Told): boolean => ["page", "landscape", "landscape-view", "drain", "queue-away"].includes(ev.type);
/** The units whose details an event may have changed though the index names no other version of them. */
export const changedBy = (ev: Told): string[] => ev.units ?? (["added", "reopened", "listed", "close"].includes(ev.type) && ev.unit ? [ev.unit] : []);

/** The session the tab goes along to as a kept hand-off is carried out: where you are in the one it was of, or were until its unit went (`gone`). */
export const alongTo = (ev: Told, current: string | null, gone: string | null): string | null => (ev.type === "handed-off" && ev.unit === (current ?? gone) ? ev.to! : null);

/** Whether a board handed to the hub opens over the tab: your own click has been answered already, and a hidden account's agent puts nothing over it. */
export const boardOpens = (ev: Told, hidden: boolean): boolean => ev.by !== "user" && !hidden;

/** A page added to a unit or opened again: whether it comes to the front of its panel, takes the keyboard, is loaded anew, has its panel
 * marked for a moment, and what the log says of it. */
export interface Arrival {
  front: boolean;
  focus: boolean;
  reload: boolean;
  marked: boolean;
  note: string;
}
/** `own` is a page you opened in this tab, which is in front already or gave the keyboard away since; `inLayout` one that was in the
 * layout before, a page back from minimized being in a new frame, which loads it anew. `was` is the unit you were in as the hub told of it:
 * going to its unit since, you keep in front the page you found there. */
export function arrival(ev: Told, m: Pick<Page, "group" | "tab">, s: { current: string | null; was: string | null; title: string; of: string; own: boolean; inLayout: boolean; phone: boolean }): Arrival {
  const here = m.group === s.current && s.was === s.current, agent = ev.by === "agent", user = ev.by === "user";
  return { front: !s.own && (here || user), focus: user && !s.own && !s.phone, reload: s.inLayout && agent && ev.type === "reopened", marked: here && !user,
    note: `${agent ? `${s.of} opened` : "you opened"} ${s.title}${m.tab ? ", which refuses to be framed and is listed on its session page" : ""}${agent && !here ? " (new there)" : ""}` };
}

/** What a reload of the tab would lose: a search held, a reply being typed (its draft is kept, the keys typed during a reload are not), the
 * start form open, words only this tab holds (an answer typed in the queue, a first prompt in the form or on the row of a start under way or
 * failed), a change the hub has not answered, or what a frame says it would lose. */
export interface Holds {
  search: string;
  reply: string;
  answers: readonly (string | undefined)[];
  form: { open: boolean; prompt: string };
  starts: readonly { error: string | null; prompt: string; kept?: unknown }[];
  changes: readonly { answered: number | null; unsent: boolean }[];
  frames: boolean;
}
export const wouldLose = (s: Holds): boolean => !!(s.search || s.reply || s.form.open || s.form.prompt.trim() || s.frames || s.answers.some((a) => a?.trim())
  || s.starts.some((x) => !x.error || (x.prompt.trim() && !x.kept)) || s.changes.some((p) => p.answered === null || p.unsent));

const UNTOUCHED_MS = 10 * 60_000;
/** How long, in ms, a tab that runs old code waits before it reloads, where it is not touched meanwhile: not at all under a picture of itself
 * (`pictured`), nor out of sight. */
export const reloadsIn = (s: { pictured: boolean; hidden: boolean; untouched: number }): number => (s.pictured || s.hidden ? 0 : Math.max(0, UNTOUCHED_MS - s.untouched));

/** The frames a page is loaded into next while the tab idles, one of each host at a time, this hub's first and before any peer's, whose pages
 * out of sight load only while it answers. */
export const nextToLoad = <F>(waiting: readonly F[], coming: readonly F[], of: (frame: F) => { peer: string | null; unreachable: boolean }): F | null => {
  const busy = new Set(coming.map((f) => of(f).peer));
  if (busy.has(null)) return null;
  return waiting.toSorted((a, b) => +!!of(a).peer - +!!of(b).peer).find((f) => (!of(f).peer || !busy.has(of(f).peer)) && !of(f).unreachable) ?? null;
};
