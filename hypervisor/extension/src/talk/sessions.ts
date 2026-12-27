// max's sessions, as a talk speaks of them: which stand still until he answers, which are at work, what each last said,
// and the code he calls one by. All of it is the hub's.

import type { Session } from "../queue.ts";
import { namesWork } from "./outward.ts";

/** How many of the sessions that want nothing of him are listed, the latest used first. */
const RESTING = 60;
/** How many sessions a name that fits none well is answered with. */
const NEAR = 6;

const GROUPS = {
	stuck: "Held up in their own window, by something only he can press or type there",
	waits: "Standing still until he answers or does something, in the order of his queue",
	works: "At work now",
	rests: "Done with their last turn and wanting nothing of him, the latest first",
} as const;
type Group = keyof typeof GROUPS;

const groupOf = ({ state, asks, working }: Session): Group => (state === "waiting" ? "stuck" : working || state === "busy" ? "works" : asks.length ? "waits" : "rests");
/** What finds the session: its code, or where it has none yet the start of its id. */
const signOf = ({ code, unit }: Session) => code || `id ${unit.slice(0, 4)}`;

/** A session no one named: a scheduled run. */
const isRun = ({ title }: Session) => /^\d{4}-\d\d-\d\dt\d+z/i.test(title);

/** All sessions, a line each, for whoever answers him about them; `order` is what waits on him by its id, the most important first. What names his work is counted, and no more. */
export function overview(sessions: Session[], order: string[]): string {
	const named = sessions.filter((session) => !namesWork(session));
	const open = named.filter((session) => !isRun(session));
	const place = new Map(order.map((id, i) => [id, i]));
	const placeOf = ({ unit }: Session, { handle }: Session["asks"][0]) => place.get(`${unit}/${handle}`) ?? order.length;
	const first = (session: Session) => Math.min(...session.asks.map((ask) => placeOf(session, ask)));
	const groups = Map.groupBy(open, groupOf);
	const lines = (group: Group) =>
		(groups.get(group) ?? [])
			.toSorted((a, b) => (group === "waits" ? first(a) - first(b) : 0) || b.last - a.last)
			.slice(0, group === "rests" ? RESTING : undefined)
			.map((session) => {
				const [ask, ...more] = session.asks.toSorted((a, b) => placeOf(session, a) - placeOf(session, b));
				const what = group === "stuck" ? session.stuck : group === "rests" ? "" : [ask && `${ask.kind === "todo" ? "he is to" : "asks"}: ${ask.headline}${more.length ? ` (and ${more.length} more)` : ""}`, group === "works" && session.said].filter(Boolean).join("; ");
				return `- ${signOf(session)}: ${session.title}${session.peer ? `, on ${session.peer}` : ""}${what ? `. ${what}` : ""}`;
			});
	const at = sessions.length - named.length;
	const runs = named.length - open.length;
	return [
		`His open sessions, ${open.length}${at ? `, and ${at} at his work, which this talk leaves out` : ""}${runs ? `; ${runs} scheduled runs besides` : ""}. Before each stands its code, or "id" and the start of its id, where it has no code yet.`,
		...(Object.keys(GROUPS) as Group[]).flatMap((group) => (groups.has(group) ? [`${GROUPS[group]}: ${groups.get(group)!.length}.`, ...lines(group)] : [])),
	].join("\n");
}

/** The sessions `said` may mean, the likeliest first: by a code or the start of an id as it is spoken or typed, else by the words of a title. */
export function named(sessions: Session[], said: string): Session[] {
	const open = sessions.filter((session) => !namesWork(session));
	const sign = spelt(said);
	const signs = ({ code, unit }: Session) => [code, unit.replaceAll("-", "")].filter((one) => one !== "");
	const exact = sign.length < 4 ? [] : open.filter((session) => session.code === sign || signs(session)[signs(session).length - 1]!.startsWith(sign));
	if (exact.length) return exact;
	const near = sign.length === 4 ? open.filter((session) => signs(session).some((one) => [...sign].filter((letter, i) => letter !== one[i]).length === 1)) : [];
	const words = new Map(open.map((session) => [session, wordsOf(`${session.title} ${session.short} ${session.project}`)]));
	// The fewer sessions have a word, the more it says.
	const weight = new Map(wordsOf(said).map((word) => [word, 1 / [...words.values()].filter((has) => has.includes(word)).length]));
	const fits = (session: Session) => words.get(session)!.reduce((sum, word) => sum + (weight.get(word) ?? 0), 0);
	const best = Math.max(0, ...open.map(fits));
	return [...near, ...(best ? open.filter((session) => fits(session) === best) : [])].slice(0, NEAR);
}

const wordsOf = (text: string) => [...new Set(text.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) ?? [])];
const DIGITS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"];
/** A code as it was said, "K seven, M four", as it is written: k7m4. */
const spelt = (said: string) => (said.toLowerCase().match(/[a-z]+|\d/g) ?? []).map((part) => (DIGITS.includes(part) ? DIGITS.indexOf(part) : part)).join("");

/** One session, with all the hub has of it. */
export function whole(session: Session, now: number): string {
	const minutes = Math.round((now / 1000 - session.last) / 60);
	return [
		`${signOf(session)}: ${session.title}`,
		`Project ${session.project}${session.peer ? `, on the host ${session.peer}` : ""}. ${GROUPS[groupOf(session)]}${session.stuck ? `: ${session.stuck}` : ""}. Last used ${minutes < 90 ? `${minutes} minutes` : minutes < 2880 ? `${Math.round(minutes / 60)} hours` : `${Math.round(minutes / 1440)} days`} ago.`,
		session.said && `What it said last: ${session.said}`,
		...session.asks.map(({ kind, headline, detail }) => `${kind === "todo" ? "He is to" : "Asks him"}: ${headline}${detail ? ` (${detail})` : ""}`),
		session.used !== undefined && `Its context is ${session.used}% full.`,
		session.jobs && `${session.jobs} jobs of its own run.`,
		session.tickets.length && `Tickets it worked on: ${session.tickets.join(", ")}.`,
		session.dir && `It works in ${session.dir}.`,
		session.page && `Its page, with what it wrote to him, if it has one: ${session.page}`,
	].filter(Boolean).join("\n");
}
