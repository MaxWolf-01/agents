// The homepage, with no unit selected: the sessions by project, one project in view at a time, what waits on you and the reports as entries
// of their own, and every number in a fold.
import type { Counted, Reports } from "./contract.ts";
import { agentHours, type HoursDo, type HoursUi } from "./hours.ts";
import { label } from "./limits.ts";
import { profileOf, type Places } from "./place.ts";
import { holds, QUEUE, queueEntry, type Queue } from "./queueview.ts";
import type { Placed } from "./rail.ts";
import { freshReports, reportsPane, type ReportsDo } from "./reports.ts";
import { mark } from "./sessions.ts";
import { ago, dayOf, WEEK } from "./times.ts";
import { h, type Child, type El } from "./view.ts";

/** What is picked where the reports are, which no repo is named. */
export const REPORTS = "\u0000reports";

export interface Home {
  /** Those of the shown accounts. */
  units: readonly Placed[];
  /** The project by its repo, QUEUE or REPORTS. */
  picked: string | null;
  /** The picked project's every session and ticket unfolded, and the fold of numbers open. */
  whole: boolean;
  numbers: boolean;
  queue: Pick<Queue, "all" | "read" | "project">;
  reports: Reports | null;
  hours: { found: Counted; ui: HoursUi; address: (path: string) => string } | null;
  /** The hosts that do not answer. */
  silent: readonly string[];
  names: Places["names"];
  targets: Places["targets"];
  /** In epoch seconds. */
  now: number;
}
export type HomeDo = { pick: string } | { whole: boolean } | { start: string | null } | { board: string; of: string } | { go: string } | ReportsDo | HoursDo;
type Part = El<HomeDo>;

/** A project is the repository its sessions work in, as the hub names it; the sessions outside any form one more. */
export interface Project {
  repo: string;
  name: string;
  /** Latest first, as the rest is, which holds the last few. */
  live: Placed[];
  rest: Placed[];
  latest: number;
  week: number;
  board: { url: string; of: string } | null;
  perDay: number[];
  trees: [string, number][];
  tickets: [string, number][];
}

const DAYS = 14, REST = 6, SHOWN = 6, WHOLE = 30;
const live = (u: Placed): boolean => !!u.session && u.state !== "ended" && !u.dismissed;
/** Those a homepage counts: one found by a search is in the tab only while you are in it. */
const counted = (units: readonly Placed[]): Placed[] => units.filter((u) => u.session && !u.found);

/** The midnights that bound the last days, today's included. */
export function midnights(now: number): number[] {
  const d = new Date(now * 1000);
  return [...Array(DAYS + 1)].map((_, i) => +new Date(d.getFullYear(), d.getMonth(), d.getDate() - DAYS + 1 + i) / 1000);
}
/** A session's start is its unit's first page the hub still keeps: the hub records no start of its own. */
const startedPerDay = (units: readonly Placed[], at: readonly number[]): number[] =>
  at.slice(0, -1).map((day, i) => units.filter((u) => u.first >= day && u.first < at[i + 1]!).length);
const tally = (xs: readonly (string | null | undefined)[]): [string, number][] =>
  [...Map.groupBy(xs.filter((x): x is string => !!x), (x) => x)].map(([k, v]): [string, number] => [k, v.length]).sort((a, b) => b[1] - a[1]);

/** The most live first, then the latest. */
export function projectsOf(units: readonly Placed[], now: number): Project[] {
  const days = midnights(now);
  return [...Map.groupBy(counted(units), (u) => u.repo || "")].map(([repo, us]) => {
    const byLast = us.toSorted((a, b) => (b.last ?? 0) - (a.last ?? 0)), week = us.filter((u) => u.last > now - WEEK), boarded = byLast.find((u) => u.board);
    return { repo, name: repo || "no repo", live: byLast.filter(live), rest: byLast.filter((u) => !live(u)).slice(0, REST), latest: byLast[0]!.last ?? 0,
      week: week.length, board: boarded ? { url: boarded.board!, of: boarded.unit } : null, perDay: startedPerDay(us, days),
      trees: tally(week.map((u) => u.tree)).slice(0, 6), tickets: tally(week.flatMap((u) => u.worked_on ?? [])).slice(0, 8) };
  }).sort((a, b) => b.live.length - a.live.length || b.latest - a.latest);
}

type Shown = { queue: true } | { reports: Reports } | { project: Project } | null;
/** What the picked entry shows, or, where it is there no more, the project last active; null where there is nothing. */
function shown(s: Home, projects: readonly Project[]): Shown {
  if (s.picked === QUEUE && queueWaits(s)) return { queue: true };
  const reports = s.reports?.reports.length ? { reports: s.reports } : null;
  if (s.picked === REPORTS && reports) return reports;
  const project = projects.find((p) => p.repo === s.picked) ?? projects.toSorted((a, b) => b.latest - a.latest)[0];
  return project ? { project } : reports;
}
const queueWaits = (s: Home): boolean => holds({ ...s.queue, now: s.now });

/** The whole of it; where the queue is picked, its slot is the shell's to fill with the list, which it draws by itself. */
export function homeView(s: Home): Part {
  const projects = projectsOf(s.units, s.now), on = shown(s, projects);
  if (!on) return h("div", { className: "home" }, h("p", { className: "none" }, "No session to show yet. ",
    h<HomeDo>("button", { className: "start", textContent: "start a session", do: { start: null } })));
  const list = h("nav", { className: "plist", ariaLabel: "projects" },
    ...queueEntry({ ...s.queue, now: s.now }, "queue" in on),
    ...projects.map((p) => entry(p.name, p.repo, "project" in on && on.project === p, h("span", { className: "q", textContent: p.live.length || "" }))),
    ...reportsEntry(s, projects.length > 0, "reports" in on));
  if ("queue" in on) return h("div", { className: "home" }, list, h("section", { className: "pane queue-slot" }));
  return h("div", { className: "home" }, list, "reports" in on ? reportsPane(on.reports, s.now) : projectPane(s, on.project),
    ...(s.hours ? [agentHours(s.hours.found, s.hours.ui, s.hours.address)] : []), numbers(s));
}

const entry = (name: string, pick: string, on: boolean, count: Part): Part => h("button", { className: on ? "current" : "", do: { pick } }, h("span", { textContent: name }), count);
function reportsEntry(s: Home, below: boolean, on: boolean): Part[] {
  if (!s.reports?.reports.length) return [];
  const { count, title } = freshReports(s.reports);
  return [...(below ? [h("div", { className: "sep" })] : []), entry("reports", REPORTS, on, h("span", { className: count ? "q new" : "q", textContent: count || "", title }))];
}

function projectPane(s: Home, p: Project): Part {
  const more = p.live.length - SHOWN;
  const behind = [more > 0 && `${more} more live`, p.rest.length && "ended", p.trees.length + p.tickets.length > 0 && "tickets"].filter(Boolean).join(", ");
  return h("section", { className: "pane" },
    h("div", { className: "top" }, h("div", {}, h("h2", { textContent: p.name }),
      h("div", { className: "q", textContent: `${p.live.length} live · ${p.week} active in 7 days` })), sparkline(p, s.now)),
    h("div", { className: "foot" },
      ...(p.repo ? [h<HomeDo>("button", { className: "start", textContent: "start a session here", do: { start: p.repo } })] : []),
      ...(p.board ? [h<HomeDo>("button", { className: "q link", textContent: "board", do: { board: p.board.url, of: p.board.of } })] : [])),
    s.whole ? wholeOf(p, s.now) : h("div", { className: "rows" }, ...p.live.slice(0, SHOWN).map((u) => sessionRow(u, s.now)), ...(p.live.length ? [] : [quiet("no live session")])),
    ...(s.whole || behind ? [h("div", { className: "foot" }, h<HomeDo>("button", { className: "q link more", textContent: s.whole ? "fold" : behind, do: { whole: !s.whole } }))] : []));
}

const quiet = (textContent: string): Part => h("div", { className: "q", textContent });
/** When a session last finished a turn, which the rail's ticker moves on. */
const agoOf = (u: Placed, now: number): Part => h("span", { className: "q ago", textContent: u.last ? ago(u.last, now) : "", ...(u.last && { dataset: { at: u.last } }) });
const sessionRow = (u: Placed, now: number): Part => h("button", { className: `srow${live(u) ? "" : " quiet"}`, title: `session ${u.session}`, do: { go: u.unit } },
  mark(u, null), h("span", { className: "t", textContent: u.title }), agoOf(u, now));

/** Everything of a project: every live session, the latest set aside or ended, the week's ticket trees and tickets. */
function wholeOf(p: Project, now: number): Part {
  const head = (textContent: string) => h("h3", { textContent });
  const chips = (xs: Project["trees"]) => h("div", { className: "chips" }, ...xs.map(([t, n]) => h("span", { textContent: t, title: `${n} session${n === 1 ? "" : "s"} this week` })));
  return h("div", { className: "detail" },
    h("div", {}, head("live sessions"), ...(p.live.length ? p.live.slice(0, WHOLE).map((u) => sessionRow(u, now)) : [quiet("none")]),
      ...(p.live.length > WHOLE ? [quiet(`${p.live.length - WHOLE} more on the rail`)] : [])),
    ...(p.rest.length ? [h("div", {}, head("set aside or ended, latest"), ...p.rest.map((u) => sessionRow(u, now)))] : []),
    ...(p.trees.length + p.tickets.length ? [h("div", {},
      ...(p.trees.length ? [head("ticket trees this week"), chips(p.trees)] : []),
      ...(p.tickets.length ? [head("tickets worked on this week"), chips(p.tickets)] : []))] : []));
}

/** Every figure but the picked project's sparkline, in one fold: the starts per day by account first, then the rest. */
function numbers(s: Home): Part {
  const units = counted(s.units), on = units.filter(live);
  const figure = (title: string, ...drawn: Part[]) => h("figure", {}, h("h3", { textContent: title }), ...drawn);
  const name = (u: Placed) => h<HomeDo>("button", { className: "one", textContent: u.title, title: `session ${u.session}`, do: { go: u.unit } });
  const word = (what: string) => h("span", { className: "q one", textContent: what, title: what });
  const bars = <T>(rows: readonly T[], none: string, bar: (row: T) => { of: Part; share: number; says: string | number; tone?: string | null }, className = "bars") =>
    rows.length ? h("div", { className }, ...rows.map(bar).flatMap(({ of, share, says, tone }) => [of,
      h("div", { className: "bar", ...(tone && { dataset: { tone } }) }, h("i", { style: `width:${share}%` })), h("span", { className: "q", textContent: says })])) : quiet(none);
  const tallied = (rows: [string, number][], none: string) => bars(rows, none, ([what, n]) => ({ of: word(what), share: (100 * n) / rows[0]![1], says: n }));
  const used = (u: Placed): number => u.context!.used_percentage ?? 0;
  const tone = (pct: number) => (pct < 50 ? null : pct < 75 ? "ahead" : "over"); // as a session's meter on the rail has it
  const idle = on.filter((u) => u.state === "idle" && u.last).sort((a, b) => a.last - b.last).slice(0, 5);
  return h("details", { className: "numbers", open: s.numbers }, h("summary", { className: "q", textContent: "numbers" }),
    h("div", { className: "band" }, startsByAccount(s, units),
      figure("live sessions per model", tallied(tally(on.map((u) => u.context?.model)), "none reports its model"))),
    h("div", { className: "grid" },
      figure("context in use, per live session", bars(on.filter((u) => u.context).sort((a, b) => used(b) - used(a)), "no live session reports its context",
        (u) => ({ of: name(u), share: used(u), says: `${Math.floor(used(u))}%`, tone: tone(used(u)) }), "bars ctx")),
      figure("idle the longest", idle.length ? h("div", { className: "idle" }, ...idle.flatMap((u) => [agoOf(u, s.now), name(u)])) : quiet("no live session is idle")),
      figure("live sessions per host", tallied(tally(on.map((u) => u.host)), "none"), ...(s.silent.length ? [quiet(`${s.silent.join(", ")} did not answer`)] : []))));
}

/** Every project's, a bar a day stacked by account in its profile's colour. */
function startsByAccount(s: Home, units: readonly Placed[]): Part {
  const W = 480, H = 96, wide = W / DAYS, at = midnights(s.now), accounts = [...new Set(units.map((u) => u.account))].sort();
  const per = accounts.map((a) => startedPerDay(units.filter((u) => u.account === a), at));
  const sums = at.slice(0, -1).map((_, i) => per.reduce((n, days) => n + days[i]!, 0)), top = Math.max(1, ...sums);
  const colours = accounts.map((a) => profileOf({ targets: s.targets, names: {} }, units.find((u) => u.account === a)!.host, a).colour);
  const fill = (k: number) => (colours[k] ? `var(--profile-${colours[k]})` : "var(--muted)"), named = (k: number) => label(s.names, accounts[k] ?? "");
  const day = (sum: number, i: number): Child<never>[] => {
    let y = H;
    const stack = per.flatMap((days, k): Child<never>[] => {
      const n = days[i]!, tall = (n / top) * (H - 20);
      y -= tall;
      return n ? [h("rect", { x: i * wide + 4, y, width: wide - 8, height: Math.max(0, tall - 1), rx: 2, fill: fill(k) }, h("title", { textContent: `${named(k)}: ${n}` }))] : [];
    });
    const middle = { x: i * wide + wide / 2, "text-anchor": "middle" };
    return [...stack, ...(sum ? [h("text", { ...middle, y: y - 6, textContent: sum })] : []), h("text", { ...middle, y: H + 15, textContent: new Date(at[i]! * 1000).getDate() })];
  };
  return h("figure", {}, h("h3", { textContent: `sessions started per day, last ${DAYS} days, every project` }),
    h("div", {}, h("svg", { viewBox: `0 0 ${W} ${H + 24}`, role: "img", "aria-label": "sessions started per day, by account" },
      h("line", { x1: 0, x2: W, y1: H, y2: H, stroke: "var(--edge)" }), ...sums.flatMap(day))),
    h("div", { className: "legend q" }, ...accounts.map((_, k) => h("span", {}, h("i", { style: `background:${fill(k)}` }), named(k)))));
}

/** The sessions started in the project per day, scaled to its busiest. */
function sparkline(p: Project, now: number): Part {
  const top = Math.max(1, ...p.perDay), days = midnights(now), about = `sessions started per day in ${p.name}`;
  return h("figure", { className: "started", title: `${about}: ${p.perDay.join(" ")}` }, quiet(`started, last ${DAYS} days`),
    h("div", {}, h("svg", { viewBox: "0 0 168 40", preserveAspectRatio: "none", role: "img", "aria-label": about },
      ...p.perDay.map((n, i) => { const tall = Math.max(1, (n / top) * 39); return h("rect", { x: i * 12 + 1, y: 40 - tall, width: 10, height: tall, rx: 1.5, fill: n ? "var(--muted)" : "var(--edge)" }); }))),
    h("div", { className: "q range" }, h("span", { textContent: dayOf(days[0]!) }), h("span", { textContent: dayOf(days[DAYS - 1]!) })));
}

/** What of it shows, a time the ticker moves on being no change. */
export const homeShown = (el: Part): string => JSON.stringify(el, (key, value) => (key === "props" && value.dataset?.at ? { ...value, textContent: "" } : value));
