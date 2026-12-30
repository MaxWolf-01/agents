import { expect, test } from "bun:test";
import type { Activity, Cost, Counted, Named, Purposes, Week } from "./contract.ts";
import { all, cells, click, texts } from "./fixtures.ts";
import { agentHours, dollarsExplained, givenBack, HOURS_UI, unheard, type HoursDo, type HoursUi } from "./hours.ts";
import { DAY_CLOCK, dayOf } from "./times.ts";
import { text } from "./view.ts";

const DAY = 86400, monday = (n: number) => Date.UTC(2026, 11, 21, 12) / 1000 - n * 7 * DAY;
const named = (names: Record<string, string>): Named[] => Object.entries(names).map(([key, name]) => ({ key, name }));
const figure = (key: string, label: string, chart = false, band: [string, string] | null = null) => ({ key, head: key, label, says: `says ${label}`, chart, band });
const DONE = { ratio: 12, landed: 6, waiting: 0, any: 0.23, ratio_low: 9.6, ratio_high: 16 };
const NONE = { ratio: null, landed: null, waiting: 0, any: 0, ratio_low: null, ratio_high: null };
const week = (from: number, over: Partial<Week>): Week => ({ from, to: from + 7 * DAY, agent_hours: 0, activity: {}, ...NONE, ...over });

const ACTIVITY: Activity = {
  roles: named({ worker: "Workers", session: "Sessions with you", review: "Reviews" }), sleep_known_since: monday(2),
  groups: [{ key: "model", name: "Model at work", work: true, parts: named({ thinking: "Thinking and answering" }) },
    { key: "waiting", name: "Waiting for others or a clock", work: true, parts: named({ waiting: "A clock or a condition" }) },
    { key: "still", name: "Standing still", work: false, parts: named({ asleep: "Laptop asleep", held: "A quick call left open for over 5 minutes" }) }],
};
/** Eight weeks, something done in the last but one alone. */
const COUNTED: Counted = {
  host: "pc", at: monday(0), read: ["pc/max", "tower/agent"], note: "Your hours are a guess.",
  figures: [figure("ratio", "agent hours per hour of yours", true, ["ratio_low", "ratio_high"]), figure("landed", "landed hours per hour of yours", true),
    figure("waiting", "hours waiting on you", true), figure("any", "hours a day with an agent at work", true), figure("ratio_low", "low"), figure("ratio_high", "high")],
  last_7_days: week(monday(0), { ...DONE, agent_hours: 3, activity: { worker: { waiting: 1.2, asleep: 0.5, held: 0.3 }, session: { thinking: 1 } } }),
  weeks: [7, 6, 5, 4, 3, 2, 1, 0].map((n) => week(monday(n), n === 1 ? { ...DONE, agent_hours: 1.6, activity: { worker: { waiting: 0.6, held: 0.2 }, session: { thinking: 0.8 } } } : {})),
  activity: ACTIVITY,
  tickets: [{ title: "Ship the lamp", slug: "shipped", repo: "proj", path: "/home/a/shipped.md", hours: 0.8, became: "landed" }],
};

const LAMPS: [number, number][] = [[5, 2], [3, 1.5], [9, 1.4], [1, 1.2], [8, 1], [2, 0.8], [7, 0.5], [4, 0.3], [6, 0.3]];
const job = (role: string, name: string, hours: number, dollars: number | null, unpriced = 0) => ({ role, name, hours, dollars, unpriced, cost: { output: dollars ?? 0 } });
const price = { input: 4, cache_read: 0.2, write_5m: 5, write_1h: 8, output: 20, long_over: 0, long_times: 1, source: "https://prices.invalid/claude", read_on: "2026-12-27" };
const COST: Cost = {
  note: "Dollars are list prices.", unknown: ["claude-new-1"], kinds: named({ output: "Put out", first: "Read first", again: "Read again", untold: "Only the price known" }),
  jobs: [job("session", "proj", 1, 22, 0.2), ...LAMPS.map(([n, dollars]) => job("worker", `Lamp ${n}`, 0.1, dollars)), job("worker", "A lamp unpriced", 0.3, null, 0.3)],
  prices: [{ model: "claude-opus-5-6", ...price }, { model: "claude-haiku-5-5", ...price, long_over: 100_000, long_times: 5, read_on: "2026-12-20" }],
};
/** The same with what the tokens cost: a quarter of the workers' 1.2 hours at work with no price, the reviews' hours with none that is whole, and a first
 * week of 2 hours that nothing prices. */
const PRICED: Counted = {
  ...COUNTED, cost: COST,
  last_7_days: { ...COUNTED.last_7_days, dollars: 31.05, activity: { ...COUNTED.last_7_days.activity, review: { thinking: 0.4 } },
    unpriced: { worker: { waiting: 0.3 }, review: { thinking: 0.4 } }, cost: { worker: { output: 6, again: 2.5, untold: 0.5 }, session: { first: 22 }, review: { first: 0.05 } } },
  weeks: COUNTED.weeks.map((w, i) => i === 0 ? { ...w, agent_hours: 2, dollars: null, activity: { worker: { waiting: 2 } }, unpriced: { worker: { waiting: 2 } } }
    : w.agent_hours ? { ...w, dollars: 1.75, cost: { worker: { output: 1, again: 0.25 }, session: { first: 0.5 } } } : w),
};

const draw = (found: Counted, ui: Partial<HoursUi> = {}) => agentHours(found, { ...HOURS_UI, ...ui }, (path) => `/h/pc/f${path}`);
/** The panel after these clicks, each at a selector and a text. */
const after = (found: Counted, ...clicks: [string, string?][]) => clicks.reduce<HoursUi>((ui, [at, reads]) => {
  const what = click<HoursDo>(draw(found, ui), at, reads);
  return "ui" in what ? { ...ui, ...what.ui } : "turn" in what ? { ...ui, table: !ui.table } : ui;
}, HOURS_UI);
const roles = (found: Counted, ui: Partial<HoursUi> = {}) => all(draw(found, ui), ".role").map((r) => r.children.filter((c) => typeof c !== "string" && c.props.className !== "bar").map(text));
const bars = (found: Counted, ui: Partial<HoursUi> = {}) => texts(draw(found, ui), ".stack b");
const tables = (found: Counted) => all(draw(found, { table: true }), ".went-table").map((t) => cells(t, "tr"));
const shown = (found: Counted, ui: Partial<HoursUi>, selector: string) => all(draw(found, ui), selector).filter((e) => !e.props.hidden);

test("each charted figure stands with its last 7 days, and the note says how the hours were counted and from where", () => {
  const panel = draw(COUNTED);
  expect(all(panel, ".lines figure").map((f) => [texts(f, "h3")[0], texts(f, "b")[0]])).toEqual([["agent hours per hour of yours", "12.0"],
    ["landed hours per hour of yours", "6.0"], ["hours waiting on you", "0.0"], ["hours a day with an agent at work", "0.2"]]);
  expect(texts(panel, "p.q").at(-1)).toMatch(/^Your hours are a guess\. Counted .* from pc\/max, tower\/agent\.$/);
});

test("a point of a line says its week and its number, with the band of the guess where it has one; a week with none breaks the line", () => {
  const [ratio, landed] = all(draw(COUNTED), ".lines figure");
  expect(texts(ratio!, "title").slice(-2)).toEqual([`week from ${dayOf(monday(1))}: 12.0 (9.6 to 16.0)`, `week from ${dayOf(monday(0))}: –`]);
  expect(texts(landed!, "title").at(-2)).toBe(`week from ${dayOf(monday(1))}: 6.0`);
  expect([all(ratio!, "polyline").length, all(ratio!, "circle.point").length, all(ratio!, "circle.now").length]).toEqual([0, 1, 0]);
});

test("what the hours went on is by who the agent was, what stood still in no number but named beside them", () => {
  expect(roles(COUNTED)).toEqual([["Workers", "1.2 h"], ["Sessions with you", "1.0 h"]]);
  expect(texts(draw(COUNTED), ".sum")).toEqual(["The last 7 days' 3.0 agent hours are 2.2 at work and 0.8 standing still (0.5 laptop asleep, 0.3 a quick call left open for over 5 minutes). "
    + `When pc slept is known from ${dayOf(monday(2))} on; hours it slept through before count as the call that was open.`]);
  expect(texts(draw({ ...COUNTED, activity: { ...ACTIVITY, sleep_known_since: null } }), ".sum")[0]).toContain("known for no week");
  expect(texts(draw({ ...COUNTED, activity: { ...ACTIVITY, sleep_known_since: monday(9) } }), ".sum")[0]).not.toContain("slept");
});

test("a click on a role unfolds its parts, and folds them again", () => {
  const open = after(COUNTED, [".role", "Workers"]);
  expect(shown(COUNTED, {}, ".parts")).toEqual([]);
  expect(shown(COUNTED, open, ".parts").map((p) => p.children.map(text))).toEqual([["A clock or a condition", "1.2 h", "60%", "Laptop asleep", "0.5 h", "25%",
    "A quick call left open for over 5 minutes", "0.3 h", "15%"]]);
  expect(after(COUNTED, [".role", "Workers"], [".role", "Workers"]).open).toEqual([]);
});

test("the weeks' bars are of every role or of the one picked, what stood still in a bar of its own", () => {
  expect([bars(COUNTED), all(draw(COUNTED), ".columns .still i").length]).toEqual([["1.4"], 1]);
  const picked = after(COUNTED, [".choices button", "Sessions with you"]);
  expect([bars(COUNTED, picked), all(draw(COUNTED, picked), ".choices button").filter((b) => b.props.ariaPressed === "true").map(text)]).toEqual([["0.8"], ["Sessions with you"]]);
});

test("each button that redraws the panel names a button of the new one, which keeps the keyboard", () => {
  for (const [at, reads] of [[".choices button", "Workers"], [".role", "Workers"], [".went button", "dollars"]] as const) {
    const what = click<HoursDo>(draw(PRICED), at, reads);
    const [, key, value] = ("focus" in what ? what.focus : "").match(/^\[data-(\w+)="(.*)"\]$/)!;
    expect(texts(draw(PRICED, after(PRICED, [at, reads])), `button[data-${key}=${value}]`).join()).toContain(reads);
  }
});

test("the tickets that took the most work link to their files on the host that counted, one with no file to none", () => {
  const panel = draw({ ...COUNTED, tickets: [...COUNTED.tickets, { ...COUNTED.tickets[0]!, title: "Gone", path: "" }] });
  expect(cells(panel, ".worked tr")).toEqual([["Ship the lamp", "proj", "0.8 h", "landed"], ["Gone", "proj", "0.8 h", "landed"]]);
  expect(all(panel, ".worked a").map((a) => a.props.href)).toEqual(["/h/pc/f/home/a/shipped.md"]);
  expect(all(draw({ ...COUNTED, tickets: [] }), ".worked")).toEqual([]);
});

test("as a table: the last 7 days, then the newest week first, and what they went on by week, by role and by purpose", () => {
  const rows = cells(draw(COUNTED, { table: true }), ".weeks tr");
  expect([rows.length, rows[1], rows[2]![0], rows[3]!.slice(0, 3)]).toEqual([10, ["last 7 days", "12.0", "6.0", "0.0", "0.2", "9.6", "16.0"], dayOf(monday(0)), [dayOf(monday(1)), "12.0", "6.0"]]);
  const [byWeek, byRole] = tables(COUNTED);
  expect([byWeek![0], byWeek![1], byWeek![3]]).toEqual([["agent hours, week from", "Model at work", "Waiting for others or a clock", "Standing still", "all"],
    ["last 7 days", "1.0", "1.2", "0.8", "3.0"], [dayOf(monday(1)), "0.8", "0.6", "0.2", "1.6"]]);
  expect(byRole).toEqual([["agent hours, last 7 days", "Workers", "Sessions with you", "Reviews"], ["Thinking and answering", "0.0", "1.0", "0.0"], ["A clock or a condition", "1.2", "0.0", "0.0"],
    ["Laptop asleep", "0.5", "0.0", "0.0"], ["A quick call left open for over 5 minutes", "0.3", "0.0", "0.0"], ["all", "2.0", "1.0", "0.0"]]);
});

test("the copy holds every table as text, the tickets under them", () => {
  const panel = draw(COUNTED, { table: true }), what = click<HoursDo>(panel, ".copy");
  const drawn = [cells(panel, ".weeks tr"), ...tables(COUNTED), [["ticket", "repo", "hours", ""], ["Ship the lamp", "proj", "0.8", "landed"]]];
  expect(what).toEqual({ copy: drawn.map((t) => t.map((r) => r.join("\t")).join("\n")).join("\n\n"), what: "the agent hours by week" });
  expect(click<HoursDo>(panel, ".turn", "charts")).toEqual({ turn: true });
});

test("hours counted by a program that does not say what they went on are the figures and the tickets alone", () => {
  const { activity, ...older } = COUNTED;
  expect([all(draw(older), ".lines figure").length, all(draw(older), ".went").length]).toEqual([4, 0]);
  expect([all(draw(older, { table: true }), ".weeks").length, tables(older)]).toEqual([1, []]);
  expect(texts(draw(COUNTED), ".heads button")).toEqual([]);
});

test("priced, each role says what an hour of it cost, the hours no price is known for left out", () => {
  expect([bars(PRICED), roles(PRICED)]).toEqual([["2.0", "1.4"], [["Workers", "1.2 h", "$10 an hour"], ["Sessions with you", "1.0 h", "$22 an hour"], ["Reviews", "0.4 h", "no price"]]]);
});

test("the dollars show the same weeks and roles, the role picked and the one opened as they were", () => {
  const ui = after(PRICED, [".choices button", "Workers"], [".role", "Workers"], [".went button", "dollars"]), panel = draw(PRICED, ui);
  expect([ui.role, ui.open, texts(panel, ".heads h3")]).toEqual(["worker", ["worker"], ["what the agent hours cost"]]);
  expect([bars(PRICED, ui), roles(PRICED, ui)]).toEqual([["no prices", "$1.25"], [["Workers", "$9.00", "$10 an hour"], ["Sessions with you", "$22", "$22 an hour"], ["Reviews", "$0.05", "no price"]]]);
  const column = all(panel, ".column").find((c) => all(c, ".stack i").length)!;
  expect([all(column, ".stack i").length, texts(column, ".reading span").slice(1)]).toEqual([2, ["$1.00Put out", "$0.25Read again"]]);
  expect(texts(panel, ".legend span")).toEqual(["Put out", "Read first", "Read again", "Only the price known"]);
  expect(texts(all(panel, ".role")[0]!, ".reading")).toEqual(["Workers$6.00Put out, 67%", "Workers$2.50Read again, 28%", "Workers$0.50Only the price known, 6%"]);
  expect(texts(panel, ".sum")[0]).toBe(`The last 7 days' agents cost $31. Hours with no price known, left out here: 0.7 in the last 7 days, 2.0 in the week from ${dayOf(monday(7))}.`);
});

test("an opened role lists its dearest jobs, then all of them, each saying the hours of it with no price", () => {
  const open = after(PRICED, [".went button", "dollars"], [".role", "Workers"]), whole = after(PRICED, [".went button", "dollars"], [".role", "Workers"], [".more"]);
  const jobs = (ui: HoursUi) => shown(PRICED, ui, ".jobs").flatMap((j) => cells(j, ".job")).map((c) => c.filter(Boolean));
  expect(jobs(open)).toEqual(LAMPS.slice(0, 8).map(([n, dollars]) => [`Lamp ${n}`, "0.1 h", `$${dollars.toFixed(2)}`]));
  expect([texts(draw(PRICED, open), ".more"), texts(draw(PRICED, whole), ".more")]).toEqual([["2 more, $0.30"], ["the 8 dearest"]]);
  expect([jobs(whole).length, jobs(whole).at(-1)]).toEqual([10, ["A lamp unpriced", "0.3 h", "no price"]]);
  expect(texts(draw(PRICED, open), ".lacks")).toEqual(["0.2 h of it with no price"]);
});

test("what nothing prices is told so and never as $0", () => {
  const last = COST.jobs.at(-1)!, none: Counted = { ...PRICED, last_7_days: { ...PRICED.last_7_days, dollars: null, cost: {} },
    cost: { ...COST, jobs: [...COST.jobs.slice(1, 9), last, { ...last, name: "Another unpriced" }] } };
  const panel = draw(none, { measure: "dollars", open: ["worker"] });
  expect([texts(panel, ".more"), texts(panel, ".sum")[0]!.split(".")[0], roles(none, { measure: "dollars" })[0]![1]]).toEqual([["2 more, no price"], "No price is known for the last 7 days' agents", "–"]);
});

test("the tables have the dollars by week, by role with what an hour cost, and the dearest jobs", () => {
  const [, , byWeek, byRole, byJob] = tables(PRICED);
  expect([byWeek![1], byWeek!.at(-1)!.slice(1)]).toEqual([["last 7 days", "6.00", "22.05", "2.50", "0.50", "31.05", "0.7"], ["0.00", "0.00", "0.00", "0.00", "–", "2.0"]]);
  expect(byRole!.slice(-2)).toEqual([["all", "9.00", "22.00", "0.05"], ["an agent hour", "10.00", "22.00", "–"]]);
  expect(byJob![1]).toEqual(["proj", "Sessions with you", "1.0", "22.00", "0.2"]);
});

test("the card says what the dollars are, each price by what it is for, a long prompt's, the models with none, and where they were read", () => {
  const card = dollarsExplained(COST);
  expect(cells(card, "tr").slice(0, 2)).toEqual([["per million tokens", "read first", "read again", "read first, kept\u00a05\u00a0min", "read first, kept\u00a01\u00a0h", "put out"], ["claude-opus-5-6", "$4", "$0.20", "$5", "$8", "$20"]]);
  const day = (d: number) => dayOf(new Date(2026, 11, d).getTime() / 1000);
  expect(texts(card, "p")).toEqual(["Dollars are list prices.", "claude-haiku-5-5 costs 5 times as much for a prompt of over 100,000 tokens.", "No price is known here for claude-new-1.",
    `Read from prices.invalid on ${day(27)} and prices.invalid on ${day(20)}.`]);
  expect(text(draw(PRICED))).not.toContain("list prices");
});

const SORTED = { at: monday(0), runs: { worker: 16, session: 14 }, cost: 1.254, hours: { worker: { understand: 1, make: 2, check: 5 }, session: { understand: 3, unclear: 1 } },
  purposes: ["understand", "make", "check", "unclear"].map((key) => ({ key, name: key[0]!.toUpperCase() + key.slice(1), says: `says ${key}` })) };
const sorting = (said: Partial<Purposes>): Counted => ({ ...COUNTED, purposes: { result: null, failed: null, running: null, can_sort: true, ...said } });
const button = (said: Partial<Purposes>, asked = 0) => { const panel = draw(sorting(said), { view: "for", asked }), [b] = all(panel, ".start"); return [text(b!), b!.props.disabled, texts(panel, ".price")[0]]; };

test("what the hours were for is one click from what they went on, by shares of a sample", () => {
  const found = sorting({ result: SORTED }), ui = after(found, [".views button", "what they were for"]), panel = draw(found, ui);
  expect(cells(panel, ".purpose").map(([role, , legend]) => `${role} ${legend}`)).toEqual(["Workers Understand 13%Make 25%Check 63%", "Sessions with you Understand 75%Unclear 25%"]);
  expect(texts(panel, ".sum")[0]).toContain(`in 30 runs drawn at random from the 7 days before ${DAY_CLOCK.format(SORTED.at * 1000)}: 16 of workers, 14 sessions with you.`);
  expect(after(found, [".views button", "what they were for"], [".views button", "what the agent hours went on"]).view).toBe("did");
  expect(tables(found)[2]!.slice(0, 1).concat([tables(found)[2]![3]!])).toEqual([[`hours of a sample, ${dayOf(SORTED.at)}`, "Workers", "Sessions with you"], ["Check", "5.0", "0.0"]]);
});

test("the button that sorts says what it costs, and is held while a sorting runs or was just asked for", () => {
  expect(button({})).toEqual(["sort a fresh sample", false, "costs under $2"]);
  expect(button({ result: SORTED })).toEqual(["sort a fresh sample", false, "costs about $1.25, as the last one did, and never over $2"]);
  expect(button({}, 5)).toEqual(["sorting", true, "starting"]);
  expect(button({ running: { at: SORTED.at } })).toEqual(["sorting", true, `at work since ${DAY_CLOCK.format(SORTED.at * 1000)}`]);
  expect(click<HoursDo>(draw(sorting({}), { view: "for" }), ".start")).toEqual({ sort: "pc" });
  expect(all(draw(sorting({ can_sort: false }), { view: "for" }), ".start")).toEqual([]);
  expect(texts(draw(sorting({}), { view: "for" }), ".sum")).toEqual(["No sample has been sorted yet."]);
});

test("a sorting that failed says when and why, beside the last result where there is one", () => {
  const failed = { at: SORTED.at, why: "the model sorted 0 of 30 runs" }, says = (said: Partial<Purposes>) => texts(draw(sorting(said), { view: "for" }), ".failed")[0];
  const line = `The sorting of ${DAY_CLOCK.format(SORTED.at * 1000)} failed: the model sorted 0 of 30 runs.`;
  expect([says({ failed }), says({ failed, result: SORTED })]).toEqual([line, `${line} What stands here is the one before it.`]);
  expect(all(draw(sorting({ failed, result: SORTED }), { view: "for" }), ".purpose").length).toBe(2);
});

test("a sorting asked for is unheard of until the hub says it runs, failed or ended since", () => {
  const none: Purposes = { result: null, failed: null, running: null, can_sort: true }, asked = 10_000;
  expect([unheard(none, asked), unheard({ ...none, result: { ...SORTED, at: 9 } }, asked), unheard(none, 0)]).toEqual([true, true, false]);
  expect([unheard({ ...none, running: { at: 1 } }, asked), unheard({ ...none, failed: { at: 11, why: "" } }, asked), unheard({ ...none, result: { ...SORTED, at: 11 } }, asked)]).toEqual([false, false, false]);
});

test("a press refused late, or its time run out, leaves the button to the press since", () => {
  const pressed = { ...HOURS_UI, asked: 7 };
  expect([givenBack(pressed, 7).asked, givenBack(pressed, 3).asked]).toEqual([0, 7]);
});
