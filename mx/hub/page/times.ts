// Times as the tab writes them, by the browser's own locale.

export const WEEK = 7 * 86400;
// One formatter each, made once: the rail asks for a time per row at every draw, and a formatter is slow to make.
const CLOCK = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const DAY_CLOCK = new Intl.DateTimeFormat([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
export const clock = (ms: number): string => CLOCK.format(ms);
/** A time that may be days ago, as a host down for days leaves its copy: the clock alone where it is today's. */
export const dayClock = (ms: number, now = Date.now()): string => (new Date(ms).toDateString() === new Date(now).toDateString() ? clock(ms) : DAY_CLOCK.format(ms));
export const dayOf = (at: number): string => new Date(at * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
