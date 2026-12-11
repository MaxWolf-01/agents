// Times as the hypervisor reads them, in the format of Jarvis's src/time.ts, so a time either agent shows means the same
// to both. Storage stays UTC; what the model reads is local wall-clock with the zone named, since a bare `…T21:54Z` next
// to a local now line gets read as local: Jarvis once read one two hours off, and invented a fault to explain it.

/** max's zone, which Jarvis's agent tells its times in too. */
export const AGENT_TIMEZONE = "Europe/Vienna";

/** Wall-clock time in max's zone with the zone named: `Sun, 16 Aug 2026, 07:00 CEST`. */
export function formatLocal(date: Date, timeZone: string = AGENT_TIMEZONE): string {
	return date.toLocaleString("en-GB", { timeZone, weekday: "short", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
}

/** `formatLocal` of an ISO time, or the string as it came when it is no time, so one bad stamp breaks no delivery. */
export function formatLocalFromISO(iso: string, timeZone: string = AGENT_TIMEZONE): string {
	const date = new Date(iso);
	return Number.isNaN(date.getTime()) ? iso : formatLocal(date, timeZone);
}

/** A span of `ms`: in minutes, in hours below two days, else in days. */
export function age(ms: number): string {
	const minutes = Math.max(0, Math.floor(ms / 60_000));
	if (minutes < 60) return `${minutes}m`;
	if (minutes < 48 * 60) return `${Math.floor(minutes / 60)}h`;
	return `${Math.floor(minutes / (24 * 60))}d`;
}
