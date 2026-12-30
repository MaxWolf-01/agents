// The ranking of what waits on you, which places every item: how it stands, and having it run now.
import type { Ranking } from "./contract.ts";
import { icon, QUEUE_ICONS } from "./icons.ts";
import { agoWords, untilWords } from "./queue.ts";
import { clock } from "./times.ts";
import { type El, h } from "./view.ts";

/** A ranking asked for: when, the last one's start then, and whether what ranks ran since. */
export interface Asked {
  at: number;
  last: number | null;
  on: boolean;
}
/** It shows as asked for until it begins, or for a minute where none does. */
export const asking = (r: Ranking, asked: Asked | null, now: number): boolean => !!asked && asked.last === r.last && now - asked.at < 60;
/** What was asked for, once the hubs say how the ranking stands: what a press started and has ended since will not rank. */
export const askedStill = (r: Ranking | null, asked: Asked | null): Asked | null => (!r || !asked ? asked : r.on ? { ...asked, on: true } : asked.on ? null : asked);
/** A press: a ranking asked for, or why not. */
export const press = (r: Ranking, asked: Asked | null, now: number): Asked | string => (r.running || asking(r, asked, now) ? "a ranking is under way" : { at: now, last: r.last, on: r.on });
/** What is asked for still once `press` is refused: a refusal that comes late leaves a later press its own. */
export const refused = (asked: Asked | null, press: Asked): Asked | null => (asked?.at === press.at ? null : asked);

/** The button: a ring that is `full` from one ranking to the time the next may run, when that is, and what a press does. */
export interface Standing {
  state: "" | "running" | "off";
  full: number;
  label: string;
  when: string;
  title: string;
}
export function standing(r: Ranking, asked: Asked | null, now: number): Standing {
  if (r.running) return { state: "running", full: 1, label: "ranking", when: "", title: "What waits on you is being ranked." };
  if (asking(r, asked, now)) return { state: "running", full: 0, label: "asked", when: "", title: r.on ? "The hypervisor is asked to rank." : "The hypervisor starts, and ranks." };
  const last = r.last ? ` The last ranking was ${agoWords(r.last, now)} ago.` : "";
  if (!r.on) return { state: "off", full: 0, label: "rank", when: "hypervisor off", title: `The hypervisor is off, so nothing is ranked. A press starts it, and it ranks.${last}` };
  const full = r.last && r.every ? Math.min(1, (now - r.last) / r.every) : 1;
  if (!r.next) return { state: "", full, label: "rank", when: "", title: `Ranks what waits again. No ranking is due, since nothing came that wants one.${last}` };
  const [when, then] = r.next > now ? [untilWords(r.next, now), `at ${clock(r.next * 1000)}`] : ["now", "within moments"];
  return { state: "", full, label: "rank", when, title: `Ranks what waits now, rather than ${then}.${last}` };
}
export const ring = (full: number): El<never> => h("svg", { className: "i q-ring", viewBox: "0 0 16 16", "aria-hidden": "true" }, h("circle", { cx: 8, cy: 8, r: 6.5 }),
  ...(full ? [h("circle", { className: "full", cx: 8, cy: 8, r: 6.5, pathLength: 100, "stroke-dasharray": `${full * 100} 100` })] : []));

/** What ranks being off, said on the rail whatever is open, where a press starts it; null while it runs or no hub can ask for a ranking. */
export const offShown = (r: Ranking | null, asked: Asked | null, now: number): { starts: boolean; title: string; parts: El[] } | null =>
  !r || r.on ? null : asking(r, asked, now) ? { starts: true, title: "", parts: [h("span", { textContent: "hypervisor starts" })] }
    : { starts: false, title: "nothing is ranked while it is off; a press starts it in its tmux window, and it ranks", parts: [h("span", { textContent: "hypervisor off" }), h("b", {}, icon(QUEUE_ICONS.start, "i"), "start")] };
