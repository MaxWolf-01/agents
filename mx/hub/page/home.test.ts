import { expect, test } from "bun:test";
import type { Report, Reports } from "./contract.ts";
import { all, cells, click, texts, unit } from "./fixtures.ts";
import { homeShown, homeView, midnights, projectsOf, REPORTS, type Home } from "./home.ts";
import { QUEUE } from "./queueview.ts";
import { text, type El } from "./view.ts";

const NOW = +new Date(2026, 11, 28, 15) / 1000, HOUR = 3600, DAY = 86400;
const life = (items: { id: string; source: string; title: string; host: string }[] = []) => ({ queue: {}, life: { items, failed: [] }, tracked: { items: [], failed: [] }, judged: {}, judgedFailed: [], ranking: null });
const home = (over: Partial<Home> = {}): Home => ({ units: [], picked: null, whole: false, numbers: false, queue: { all: [], read: life(), project: "" }, reports: null, hours: null,
  silent: [], names: {}, targets: new Map(), now: NOW, ...over });
const a = unit("a", { repo: "alpha", last: NOW - 2 * HOUR, first: NOW - 2 * HOUR }), b = unit("b", { repo: "alpha", last: NOW - HOUR, first: NOW - 2 * DAY });
const c = unit("c", { repo: "beta", last: NOW - 60, first: NOW - 60 });
const list = (el: El<any>) => cells(el, "nav.plist button"), rows = (el: El<any>) => texts(el, "section.pane .srow .t");

test("each repo is a project with its live sessions counted, the most live first, the one active last in view", () => {
  const el = homeView(home({ units: [a, b, c] }));
  expect(list(el)).toEqual([["alpha", "2"], ["beta", "1"]]);
  expect(texts(el, "h2")).toEqual(["beta"]);
  expect(click(el, "nav.plist button", "alpha")).toEqual({ pick: "alpha" });
});

test("the project picked shows its sessions, the latest first, and what it counts; one gone gives way to the last active", () => {
  const el = homeView(home({ units: [a, b, c], picked: "alpha" }));
  expect(rows(el)).toEqual(["b", "a"]);
  expect(texts(el, ".top div.q")[0]).toBe("2 live · 2 active in 7 days");
  expect(texts(el, ".plist button.current")).toEqual(["alpha2"]);
  expect(click(el, ".srow", "b")).toEqual({ go: "b" });
  expect(texts(homeView(home({ units: [a, b, c], picked: "gone" })), "h2")).toEqual(["beta"]);
});

test("a session set aside or ended is live no more, still active this week, and unfolded with the project's tickets", () => {
  const units = [{ ...a, tree: "hub", worked_on: ["one", "two"] }, { ...b, dismissed: true, tree: "hub", worked_on: ["one"] }];
  const folded = homeView(home({ units, picked: "alpha" }));
  expect([rows(folded), texts(folded, ".top div.q")[0]]).toEqual([["a"], "1 live · 2 active in 7 days"]);
  expect(texts(folded, ".more")).toEqual(["ended, tickets"]);
  expect(click(folded, ".more")).toEqual({ whole: true });
  const whole = homeView(home({ units, picked: "alpha", whole: true }));
  expect(texts(whole, ".detail h3")).toEqual(["live sessions", "set aside or ended, latest", "ticket trees this week", "tickets worked on this week"]);
  expect(rows(whole)).toEqual(["a", "b"]);
  expect(all(whole, ".chips span").map((e) => [text(e), e.props.title])).toEqual([["hub", "2 sessions this week"], ["one", "2 sessions this week"], ["two", "1 session this week"]]);
  expect(click(whole, ".more")).toEqual({ whole: false });
});

test("a project of many shows six live sessions, the others behind the link, and thirty unfolded", () => {
  const units = [...Array(32)].map((_, i) => unit(`u${i}`, { repo: "alpha", last: NOW - i }));
  const el = homeView(home({ units }));
  expect([rows(el).length, texts(el, ".more")]).toEqual([6, ["26 more live"]]);
  const whole = homeView(home({ units, whole: true }));
  expect([rows(whole).length, texts(whole, ".detail .q").at(-1)]).toEqual([30, "2 more on the rail"]);
});

test("a project starts a session and opens its board; the sessions of no repo do neither", () => {
  const el = homeView(home({ units: [{ ...a, board: "/f/board.html" }, c, unit("d", { last: 1 })], picked: "alpha" }));
  expect(click(el, "button.start")).toEqual({ start: "alpha" });
  expect(click(el, ".link", "board")).toEqual({ board: "/f/board.html", of: "a" });
  expect(list(el)).toContainEqual(["no repo", "1"]);
  const none = homeView(home({ units: [unit("d", { last: 1 })], picked: "" }));
  expect([texts(none, "h2"), texts(none, ".start"), texts(none, ".link")]).toEqual([["no repo"], [], []]);
});

test("a session found by a search, or a unit no session is in, counts in no project", () => {
  expect(projectsOf([a, { ...b, found: true }, unit("x", { session: null, repo: "alpha" })], NOW)[0]!.live.map((u) => u.unit)).toEqual(["a"]);
});

test("with nothing to show the home says so and starts a session", () => {
  const el = homeView(home());
  expect(text(el)).toBe("No session to show yet. start a session");
  expect(click(el, "button.start")).toEqual({ start: null });
});

test("a project's sparkline has a bar a day of the last 14, today's last", () => {
  const el = homeView(home({ units: [a, b], picked: "alpha" }));
  expect(all(el, ".started")[0]!.props.title).toBe("sessions started per day in alpha: 0 0 0 0 0 0 0 0 0 0 0 1 0 1");
  expect(all(el, ".started rect").map((r) => r.props.height)).toEqual([...Array(11).fill(1), 39, 1, 39]);
});

test("the days are the calendar's, one a clock change shortens or lengthens included", () => {
  const zone = process.env["TZ"], days = (month: number, day: number) => midnights(+new Date(2026, month, day, 15) / 1000);
  process.env["TZ"] = "Europe/Berlin";
  try {
    const autumn = days(9, 28), spring = days(2, 31);
    expect(autumn.map((t) => new Date(t * 1000).getDate())).toEqual([15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29]);
    expect([...autumn, ...spring].every((t) => new Date(t * 1000).getHours() === 0)).toBe(true);
    const hours = (at: number[]) => at.slice(1).map((t, i) => (t - at[i]!) / HOUR).filter((n) => n !== 24);
    expect([hours(autumn), hours(spring)]).toEqual([[25], [23]]);
  } finally {
    if (zone === undefined) delete process.env["TZ"];
    else process.env["TZ"] = zone;
  }
});

test("every other number is in one fold, which stays as you left it", () => {
  const use = (used_percentage: number, model: string) => ({ used_percentage, total_input_tokens: 1, model });
  const units = [unit("a", { repo: "alpha", last: NOW - HOUR, first: NOW - 1, context: use(60, "opus") }), unit("b", { repo: "alpha", last: NOW - DAY, first: NOW - 1, context: use(81.5, "opus") }),
    unit("w", { repo: "gamma", host: "laptop", state: "busy", account: "/home/a/.claude-work", last: NOW, first: NOW - 1, context: use(10, "sonnet") })];
  const targets = new Map([["pc", { profiles: [{ name: "main", dir: "/home/a/.main", paths: [], colour: "teal" }], slots: null }]]);
  const el = homeView(home({ units, silent: ["laptop"], targets })), fold = all(el, "details.numbers")[0]!;
  expect([fold.props.open, all(homeView(home({ units, numbers: true })), "details.numbers")[0]!.props.open]).toEqual([false, true]);
  expect(texts(fold, "figure h3")).toEqual(["sessions started per day, last 14 days, every project", "live sessions per model", "context in use, per live session",
    "idle the longest", "live sessions per host"]);
  expect(cells(fold, ".bars.ctx")).toEqual([["b", "", "81%", "a", "", "60%", "w", "", "10%"]]);
  expect(all(fold, ".bars.ctx .bar").map((e) => e.props.dataset?.tone)).toEqual(["over", "ahead", undefined]);
  expect(texts(fold, ".idle button")).toEqual(["b", "a"]);
  expect(cells(fold, "figure .bars")[0]).toEqual(["opus", "", "2", "sonnet", "", "1"]);
  expect(texts(fold, "figure .q").at(-1)).toBe("laptop did not answer");
  expect(all(fold, "svg rect").map((r) => [text(r), r.props.fill])).toEqual([["claude-work: 1", "var(--muted)"], ["main: 2", "var(--profile-teal)"]]);
  expect(text({ ...el, children: el.children.slice(0, 2) })).not.toContain("%");
});

const report = (job: string, over: Partial<Report> = {}): Report => ({ job, page: `/home/a/dash boards/${job}.html`, title: job, group: "jobs", last_run: { at: NOW - 60, outcome: "ok", reason: null },
  changed: NOW - HOUR, changes: [NOW - DAY, NOW - HOUR], looked: NOW - 2 * HOUR, looks: [NOW - 2 * HOUR], fresh: true, headline: [["open", 3], ["done", 4]], was: [["open", 2], ["done", 4]], ...over });
const reports = (...of: Report[]): Reports => ({ days: 14, reports: of });

test("the reports are the last entry, with how many changed since you looked, and in view only once picked or alone", () => {
  const all14 = reports(report("backups"), report("retro", { fresh: false }));
  expect(list(homeView(home({ units: [a], reports: all14 })))).toEqual([["alpha", "1"], ["reports", "1"]]);
  expect(texts(homeView(home({ reports: all14 })), "h2")).toEqual(["reports"]);
  const el = homeView(home({ units: [a], picked: REPORTS, reports: all14 }));
  expect(texts(el, ".pane .top .q")).toEqual(["1 changed since you looked · 2 reports"]);
  expect(texts(homeView(home({ units: [a], picked: REPORTS })), "h2")).toEqual(["alpha"]);
});

test("a report says its headline beside what it was at your last look, or how its last run failed, and a press marks it seen", () => {
  const el = homeView(home({ picked: REPORTS, reports: reports(report("backups"), report("retro", { fresh: false, looked: NOW - 60, last_run: { at: NOW, outcome: "fail", reason: "no disk" } })) }));
  expect(texts(el, ".rrow .what")).toEqual(["2 → 3 open · 4 done", "last run failed: no disk"]);
  expect(all(el, ".rrow a")[0]!.props.href).toBe("/f/home/a/dash%20boards/backups.html");
  expect(texts(el, ".rrow .when")).toEqual(["changed 1h ago · looked 2h ago", "changed 1h ago · looked 1m ago"]);
  expect(all(el, ".rrow")[0]!.children.flatMap((e) => all(e as El, "line")).map((e) => e.props.className)).toEqual(["base", "chg", "chg unseen"]);
  expect(all(el, ".seen").map((e) => e.props.do)).toEqual([{ look: "backups" }, { look: "retro" }]);
});

test("the queue picked leaves its slot to the list, while anything waits", () => {
  const read = life([{ id: "mail", source: "mail", title: "Answer", host: "pc" }]) as unknown as Home["queue"]["read"], all1 = [{ id: "life:mail", kind: "life", source: "mail", title: "Answer", host: "pc" }] as unknown as Home["queue"]["all"];
  const el = homeView(home({ units: [a], picked: QUEUE, queue: { all: all1, read, project: "" } }));
  expect([all(el, ".queue-slot").length, texts(el, "h2")]).toEqual([1, []]);
  expect(click(el, ".queue-entry")).toEqual({ pick: QUEUE });
  expect(texts(homeView(home({ units: [a], picked: QUEUE })), "h2")).toEqual(["alpha"]);
});

test("a time that moved on is no change of the home, a turn that ended is", () => {
  const shown = (u: typeof a, now: number) => homeShown(homeView(home({ units: [u], now })));
  expect(shown(a, NOW + 60)).toBe(shown(a, NOW));
  expect(shown({ ...a, last: NOW }, NOW)).not.toBe(shown(a, NOW));
});
