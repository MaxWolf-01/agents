/** How the hypervisor is told a time: local, with its weekday and UTC offset, as `Fri 2026-12-11 15:07 +01:00`. */
export function stamp(ms: number): string {
	if (Number.isNaN(ms)) return "an unknown time";
	const at = new Date(ms);
	const two = (n: number) => String(n).padStart(2, "0");
	const offset = -at.getTimezoneOffset();
	const sign = offset < 0 ? "-" : "+";
	const weekday = at.toLocaleDateString("en-US", { weekday: "short" });
	return `${weekday} ${at.getFullYear()}-${two(at.getMonth() + 1)}-${two(at.getDate())} ${two(at.getHours())}:${two(at.getMinutes())} ${sign}${two(Math.floor(Math.abs(offset) / 60))}:${two(Math.abs(offset) % 60)}`;
}

/** A span of `ms`: in minutes, in hours below two days, else in days. */
export function age(ms: number): string {
	const minutes = Math.max(0, Math.floor(ms / 60_000));
	if (minutes < 60) return `${minutes}m`;
	if (minutes < 48 * 60) return `${Math.floor(minutes / 60)}h`;
	return `${Math.floor(minutes / (24 * 60))}d`;
}
