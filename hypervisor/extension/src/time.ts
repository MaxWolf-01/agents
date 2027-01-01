// Times as the hypervisor reads them, in the format of Jarvis's src/time.ts, so a time either agent shows means the same
// to both. Storage stays UTC; what the model reads is local wall-clock with the zone named, since a bare `…T21:54Z` next
// to a local now line gets read as local: Jarvis once read one two hours off, and invented a fault to explain it.
// A line of memory leaves its zone out, since the prompt that shows such lines says whose clock they are on.

/** max's zone, which Jarvis's agent tells its times in too. */
export const AGENT_TIMEZONE = "Europe/Vienna";

/** Wall-clock time in max's zone with the zone named: `Sun, 16 Aug 2026, 07:00 CEST`. */
export function formatLocal(date: Date): string {
	return date.toLocaleString("en-GB", { timeZone: AGENT_TIMEZONE, weekday: "short", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
}

/** `formatLocal` of an ISO time, or the string as it came when it is no time, so one bad stamp breaks no delivery. */
export function formatLocalFromISO(iso: string): string {
	const date = new Date(iso);
	return Number.isNaN(date.getTime()) ? iso : formatLocal(date);
}

/** `2026-12-28 14:25` in max's zone. */
const STAMP = new Intl.DateTimeFormat("sv-SE", { timeZone: AGENT_TIMEZONE, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });

/**
 * From `first` to `last` in max's zone, as short as it can be told: `12-28 14:25`, `12-25 14:25-16:35`,
 * `12-25 14:25 - 12-27 09:10`, and with its years only where it crosses into another.
 */
export function formatSpan(first: Date, last: Date): string {
	const [from, to] = [STAMP.format(first), STAMP.format(last)];
	const short = (stamp: string) => (from.slice(0, 4) === to.slice(0, 4) ? stamp.slice(5) : stamp);
	if (from === to) return short(from);
	return from.slice(0, 10) === to.slice(0, 10) ? `${short(from)}-${to.slice(11)}` : `${short(from)} - ${short(to)}`;
}

/** A span of `ms`: in minutes, in hours below two days, else in days. */
export function age(ms: number): string {
	const minutes = Math.max(0, Math.floor(ms / 60_000));
	if (minutes < 60) return `${minutes}m`;
	if (minutes < 48 * 60) return `${Math.floor(minutes / 60)}h`;
	return `${Math.floor(minutes / (24 * 60))}d`;
}
