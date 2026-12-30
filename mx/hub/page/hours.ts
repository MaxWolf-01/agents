// The agent hours by week, as the hub's --agent-hours counts them (`container-hub --help`): the figures it marks for it a line each, a point a
// week, or every figure as a table; what the hours went on, by week and by role; and the tickets that took the most of them. What the figures,
// the roles and the parts are is its to say.
import type { Activity, Amounts, Cost, Counted, Figure, Group, Named, Purposes, Sorted, Week } from "./contract.ts";
import { DAY_CLOCK, dayOf } from "./times.ts";
import { h, type Child, type El } from "./view.ts";

/** What of the panel is picked, which a load of the tab forgets. */
export interface HoursUi {
  /** Its figures as tables, or as charts. */
  readonly table: boolean;
  /** The role the weeks are of, or "all". */
  readonly role: string;
  /** The roles unfolded into their parts or jobs. */
  readonly open: readonly string[];
  /** The roles whose every job is listed. */
  readonly all: readonly string[];
  readonly measure: "hours" | "dollars";
  /** What the hours went on, or what they were for. */
  readonly view: "did" | "for";
  /** When a sorting was asked for that the hub has not said runs, in ms, or 0. */
  readonly asked: number;
}
export const HOURS_UI: HoursUi = { table: false, role: "all", open: [], all: [], measure: "hours", view: "did", asked: 0 };

/** What a click in the panel does. `focus` names the button that has the keyboard once it is drawn anew. */
export type HoursDo = { ui: Partial<HoursUi>; focus: string } | { sort: string } | { copy: string; what: string } | { turn: true };
type Drawn = El<HoursDo>;

/** What the bars are split into. */
interface Band extends Named { ink: string; work: boolean }
/** How the bars are split, how much of each band a week has for the roles named, and an amount as each place writes it. */
interface Measure {
  bands: Band[];
  of: (week: Week, roles: Named[]) => Amounts;
  besideRole: (n: number) => string;
  inReading: (n: number) => string;
  aboveBar: (n: number) => string;
  atTick: (n: number) => string;
}

const oneDecimal = (n: number | null | undefined) => n?.toFixed(1) ?? "–";
const numberOf = (week: Week, key: string) => { const n = week[key]; return typeof n === "number" ? n : null; };
const toggled = (keys: readonly string[], key: string) => (keys.includes(key) ? keys.filter((k) => k !== key) : [...keys, key]);
const swatch = (b: { ink: string }) => h("i", { className: "swatch", style: `background:${b.ink}` });
/** The last 7 days and then the weeks, the newest first, each named. */
const lastThenWeeks = (found: Counted, last = "last 7 days", week = (day: string) => day): [string, Week][] =>
  [[last, found.last_7_days], ...found.weeks.toReversed().map((w): [string, Week] => [week(dayOf(w.from)), w])];

/** The panel, `address` where the tab reaches a file of the host that counted. */
export function agentHours(found: Counted, ui: HoursUi, address: (path: string) => string): Drawn {
  const rows: string[][] = [["week from", ...found.figures.map((f) => f.head)],
    ...lastThenWeeks(found).map(([name, w]) => [name, ...found.figures.map((f) => oneDecimal(numberOf(w, f.key)))])];
  const tickets = [["ticket", "repo", "hours", ""], ...found.tickets.map((t) => [t.title, t.repo, oneDecimal(t.hours), t.became])];
  const went = wentTables(found);
  const all = [rows, ...went, tickets].map((t) => t.map((r) => r.join("\t")).join("\n")).join("\n\n");
  const cells = (tag: string, row: string[]) => h("tr", {}, ...row.map((textContent, i): Drawn => h(tag, { textContent, title: (tag === "th" && found.figures[i - 1]?.says) || "" })));
  const plainRow = (tag: string, row: string[]) => h("tr", {}, ...row.map((textContent) => h(tag, { textContent })));
  const counted = new Date(found.at * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return h("section", { className: "agent-hours" },
    h("div", { className: "foot" }, h("h3", { textContent: "agent hours by week" }),
      h("button", { className: "q link turn", dataset: { cap: "y" }, textContent: ui.table ? "charts" : "table", do: { turn: true },
        title: ui.table ? "the figures over time (ctrl+alt+y)" : "every figure of every week, to copy as text (ctrl+alt+y)" }),
      ...(ui.table ? [h("button", { className: "q link copy", textContent: "copy", title: "every table here as tab-separated text",
        do: { copy: all, what: "the agent hours by week" } })] : [])),
    ...(ui.table ? [h("div", { className: "scroll" }, h("table", { className: "weeks" }, h("thead", {}, cells("th", rows[0]!)), h("tbody", {}, ...rows.slice(1).map((r) => cells("td", r))))),
      ...went.map(([head = [], ...body]) => h("div", { className: "scroll" }, h("table", { className: "went-table" }, h("thead", {}, plainRow("th", head)), h("tbody", {}, ...body.map((r) => plainRow("td", r)))))),
      mostWorked(found, address)]
      : [h("div", { className: "lines" }, ...found.figures.filter((f) => f.chart).map((f) => weekLine(found, f))),
        wentOn(found, ui), mostWorked(found, address)]),
    h("p", { className: "q", textContent: `${found.note} Counted ${counted} from ${found.read.join(", ")}.` }));
}

// One figure over the weeks from zero up: its last 7 days in a number, the line, its band where it has one, the peak
// named, and the week under way as a dot of its own.
function weekLine(found: Counted, f: Figure, W = 260, H = 64): Drawn {
  const weeks = found.weeks, at = (i: number, key: string) => numberOf(weeks[i]!, key), [low, high] = f.band ?? [f.key, f.key], n = weeks.length;
  const top = Math.max(...weeks.map((w) => Math.max(numberOf(w, f.key) ?? 0, numberOf(w, high) ?? 0))) || 1;
  const x = (i: number) => 6 + (n > 1 ? i * (W - 12) / (n - 1) : 0), y = (v: number | null) => H - (v ?? 0) / top * (H - 16);
  // a week with no number breaks the line
  const runs = weeks.reduce<number[][]>((runs, w, i) => (numberOf(w, f.key) === null ? [...runs, []] : [...runs.slice(0, -1), [...runs.at(-1)!, i]]), [[]]).filter((r) => r.length);
  const points = (run: number[], key: string) => run.map((i) => `${x(i).toFixed(1)},${y(at(i, key)).toFixed(1)}`);
  const peak = weeks.reduce((p, _, i) => ((at(i, f.key) ?? 0) > (at(p, f.key) ?? 0) ? i : p), 0), last = at(n - 1, f.key), most = at(peak, f.key);
  const says = (w: Week) => {
    const from = numberOf(w, low), to = numberOf(w, high);
    return `week from ${dayOf(w.from)}: ${oneDecimal(numberOf(w, f.key))}${f.band && from !== null && to !== null ? ` (${oneDecimal(from)} to ${oneDecimal(to)})` : ""}`;
  };
  const plot = h("svg", { viewBox: `0 0 ${W} ${H + 18}`, role: "img", "aria-label": `${f.label}, by week` },
    h("line", { className: "base", x1: 0, x2: W, y1: H, y2: H }),
    ...(f.band ? runs.map((r) => h("polygon", { className: "band", points: [...points(r, high), ...points(r, low).reverse()].join(" ") })) : []),
    ...runs.map((r) => (r.length > 1 ? h("polyline", { className: "line", points: points(r, f.key).join(" ") })
      : h("circle", { className: "point", cx: x(r[0]!), cy: y(at(r[0]!, f.key)), r: 2 }))),
    ...(last === null ? [] : [h("circle", { className: "now", cx: x(n - 1), cy: y(last), r: 4 })]),
    ...(most ? [h("text", { x: x(peak), y: y(most) - 7, "text-anchor": peak === 0 ? "start" : peak === n - 1 ? "end" : "middle" }, oneDecimal(most))] : []),
    h("text", { x: 0, y: H + 14 }, dayOf(weeks[0]!.from)), h("text", { x: W, y: H + 14, "text-anchor": "end" }, "this week"),
    ...weeks.map((w, i) => h("rect", { className: "week", x: x(i) - W / n / 2, y: 0, width: W / n, height: H }, h("title", {}, says(w)))));
  return h("figure", { dataset: { key: f.key } }, h("h3", { textContent: f.label, title: f.says }),
    h("div", { className: "said" }, h("b", { textContent: oneDecimal(numberOf(found.last_7_days, f.key)) }), h("span", { className: "q", textContent: "last 7 days" })), h("div", {}, plot));
}

// What the agent hours went on, or the dollars their tokens cost: a bar a week, of every role or of one, and a bar a role
// over the last 7 days that opens into its parts, or its jobs. Hours that stood still are no work: they are in no bar's number, and stand beside it.
const JOBS_FIRST = 8;
const GROUP_INKS: Record<string, string> = { tests: "--accent", model: "--series-2", programs: "--series-1", waiting: "--series-4", still: "--edge" };
const inkOf = (g: Group) => `var(${GROUP_INKS[g.key] ?? "--rest"})`;
const inGroup = (g: Group, parts: Amounts) => g.parts.reduce((sum, p) => sum + (parts[p.key] ?? 0), 0);
const hoursOver = (groups: Group[], parts: Amounts) => groups.reduce((sum, g) => sum + inGroup(g, parts), 0);
/** A week's hours by part, of the roles named, or whatever else it holds by role. */
const partsOf = (week: Week, roles: Named[], of: "activity" | "cost" | "unpriced" = "activity"): Amounts => roles.reduce<Amounts>((all, r) => {
  for (const [part, amount] of Object.entries(week[of]?.[r.key] ?? {})) all[part] = (all[part] ?? 0) + amount;
  return all;
}, {});
const inHours = ({ groups }: Activity): Measure => ({
  bands: groups.map((g) => ({ ...g, ink: inkOf(g) })), besideRole: (n) => `${oneDecimal(n)} h`, inReading: oneDecimal,
  aboveBar: (n) => (n < 9.95 ? oneDecimal(n) : String(Math.round(n))), atTick: String,
  of: (week, roles) => { const parts = partsOf(week, roles); return Object.fromEntries(groups.map((g) => [g.key, inGroup(g, parts)])); },
});
const inDollars = ({ kinds }: Cost): Measure => ({
  bands: kinds.map((k) => ({ ...k, work: true, ink: KIND_INKS[k.key] ?? "var(--rest)" })), besideRole: usd, inReading: usd, aboveBar: usd, atTick: usd,
  of: (week, roles) => partsOf(week, roles, "cost"),
});
const overall = (bands: readonly { key: string }[], amounts: Amounts) => bands.reduce((sum, b) => sum + (amounts[b.key] ?? 0), 0);
const usd = (n: number) => `$${n > 0 && n < 9.995 ? n.toFixed(2) : Math.round(n).toLocaleString("en-US")}`;
const KIND_INKS: Record<string, string> = { output: "var(--series-3)", first: "color-mix(in srgb, var(--series-3) 62%, var(--ground))", again: "color-mix(in srgb, var(--series-3) 32%, var(--ground))",
  untold: "repeating-linear-gradient(135deg, color-mix(in srgb, var(--series-3) 55%, var(--ground)) 0 2px, transparent 2px 5px)" };
/** The hours at work of a week that no price is told for. */
const unpricedHours = (activity: Activity, week: Week, roles: Named[]) => hoursOver(activity.groups.filter((g) => g.work), partsOf(week, roles, "unpriced"));
/** What an agent hour at work of a role cost in the last 7 days, null where no hour of it has a price. */
function hourly(week: Week, activity: Activity, cost: Cost, role: Named): number | null {
  const hours = hoursOver(activity.groups.filter((g) => g.work), week.activity?.[role.key] ?? {}) - unpricedHours(activity, week, [role]);
  return hours > 0.005 ? overall(cost.kinds, week.cost?.[role.key] ?? {}) / hours : null;
}

function wentOn(found: Counted, ui: HoursUi): Drawn | string {
  const { activity, cost, purposes } = found;
  if (!activity) return ""; // a host on an older agent-hours counted
  const view = (key: HoursUi["view"], name: string): Drawn => h("button", { textContent: name, ariaPressed: String(ui.view === key), dataset: { view: key },
    do: { ui: { view: key }, focus: `[data-view="${key}"]` } });
  const did = `what the agent hours ${cost && ui.measure === "dollars" ? "cost" : "went on"}`;
  const heading = purposes ? h("div", { className: "views" }, view("did", did), view("for", "what they were for")) : h("h3", { textContent: did });
  const sorted = purposes && ui.view === "for";
  const measured = (key: HoursUi["measure"], title: string): Drawn => h("button", { textContent: key, title, ariaPressed: String(ui.measure === key), dataset: { measure: key },
    do: { ui: { measure: key }, focus: `[data-measure="${key}"]` } });
  return h("div", { className: "went" }, h("div", { className: "heads" }, heading, ...(cost && !sorted ? [h("div", { className: "views" },
    measured("hours", ""), measured("dollars", "what the tokens cost (ctrl+alt+? says how they are counted)"))] : [])),
  ...(sorted ? wentFor(purposes, activity, found.host, ui) : wentDid(found, activity, ui)));
}

// What a random sample of the last week's runs was for, as a model sorted their steps, and the button that has it sort
// another, whose price stands beside it. From the press until the hub hears the sorting run, the tab holds the button.
/** The button given back by the press at `asked`; one pressed since holds it for its own time. */
export const givenBack = (ui: HoursUi, asked: number): HoursUi => (ui.asked === asked ? { ...ui, asked: 0 } : ui);

/** Whether a sorting asked for at `asked`, in ms, or 0, is one the hub has said nothing of since. */
export const unheard = ({ result, failed, running }: Purposes, asked: number): boolean =>
  asked > 0 && !running && (failed?.at ?? 0) * 1000 <= asked && (result?.at ?? 0) * 1000 <= asked;

function wentFor({ result, failed, running, can_sort }: Purposes, activity: Activity, host: string, ui: HoursUi): Drawn[] {
  const when = (at: number) => DAY_CLOCK.format(at * 1000), names: Record<string, string> = Object.fromEntries(activity.roles.map((r) => [r.key, r.name]));
  const inks = (result?.purposes ?? []).map((p, i) => (p.key === "unclear" ? "var(--rest)" : `var(--series-${i + 1})`));
  const rows = Object.entries(result?.hours ?? {}).map(([role, hours]) => {
    const whole = Object.values(hours).reduce((a, b) => a + b, 0) || 1;
    const shown = result!.purposes.map((p, i) => ({ ...p, ink: inks[i], share: (hours[p.key] ?? 0) / whole })).filter((p) => p.share >= 0.005);
    return h("div", { className: "purpose", dataset: { role } }, h("span", { textContent: names[role] ?? role }),
      h("span", { className: "bar" }, ...shown.map((p) => h("span", { style: `width:${p.share * 100}%;background:${p.ink}` }))),
      h("span", { className: "legend q" }, ...shown.map((p) => h("span", { title: p.says }, h("i", { className: "swatch", style: `background:${p.ink}` }), `${p.name} `, h("b", { textContent: `${Math.round(p.share * 100)}%` })))));
  });
  const busy = !!running || ui.asked > 0;
  return [...rows,
    h("p", { className: "q sum", textContent: result
      ? `Shares of the hours at work in ${result.runs.worker + result.runs.session} runs drawn at random from the 7 days before ${when(result.at)}: ${result.runs.worker} of workers, ${result.runs.session} sessions with you. Sonnet read their steps. In a comparison it gave 92% of the time the purpose a stronger model did.`
      : "No sample has been sorted yet." }),
    ...(failed ? [h("p", { className: "q failed", textContent: `The sorting of ${when(failed.at)} failed: ${failed.why}.${result ? " What stands here is the one before it." : ""}` })] : []),
    ...(can_sort ? [h("div", { className: "foot" }, h("button", { className: "start", disabled: busy, textContent: busy ? "sorting" : "sort a fresh sample", do: { sort: host },
      title: "Sonnet reads the steps of about 30 of the last week's finished runs and sessions, which takes a few minutes. It also runs by itself once a week." }),
    h("span", { className: "q price", textContent: running ? `at work since ${when(running.at)}` : busy ? "starting" : result ? `costs about $${result.cost.toFixed(2)}, as the last one did, and never over $2` : "costs under $2" }))] : [])];
}

function wentDid(found: Counted, activity: Activity, ui: HoursUi): Drawn[] {
  const { roles } = activity, { cost } = found, priced = ui.measure === "dollars" ? cost : undefined;
  const { bands, of, besideRole, inReading, aboveBar, atTick } = priced ? inDollars(priced) : inHours(activity);
  const work = bands.filter((b) => b.work), still = bands.filter((b) => !b.work), lately = found.last_7_days, all = of(lately, roles);
  const reading = (title: string, rows: [Band | null, string, string][]) => h("span", { className: "reading" }, h("span", { className: "q", textContent: title }),
    ...rows.map(([b, amount, says]): Drawn => h("span", {}, b ? swatch(b) : "", h("b", { textContent: amount }), says)));
  const worked = roles.filter((r) => lately.activity?.[r.key] || found.weeks.some((w) => w.activity?.[r.key]));
  const choice = (key: string, name: string): Drawn => h("button", { textContent: name, ariaPressed: String(ui.role === key), dataset: { role: key },
    do: { ui: { role: key }, focus: `[data-role="${key}"]` } });

  const picked = roles.filter((r) => ui.role === "all" || r.key === ui.role);
  const weeks = found.weeks.map((w) => ({ from: w.from, amounts: of(w, picked), unpriced: priced ? unpricedHours(activity, w, picked) : 0 }));
  const most = Math.max(...weeks.map(({ amounts }) => Math.max(overall(work, amounts), overall(still, amounts)))) || 1;
  const step = [0.25, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].find((n) => most / n <= 4) ?? 5000, top = Math.ceil(most / step) * step;
  const stack = (bands: Band[], amounts: Amounts, className: string, above = "") => h("span", { className }, ...bands.filter((b) => amounts[b.key]).map((b): Drawn =>
    h("i", { style: `height:${amounts[b.key]! / top * 100}%;background:${b.ink}` })), ...(above ? [h("b", { textContent: above })] : []));
  const column = ({ from, amounts, unpriced }: (typeof weeks)[number]) => {
    const sum = overall(work, amounts), bar = stack(work, amounts, "stack", sum ? aboveBar(sum) : unpriced ? "no prices" : "");
    return h("div", { className: "column", tabIndex: 0 }, bar, stack(still, amounts, "stack still"), h("span", { className: "q", textContent: dayOf(from) }),
      reading(`week from ${dayOf(from)}`, [...bands.filter((b) => amounts[b.key]).map((b): [Band, string, string] => [b, inReading(amounts[b.key]!), b.name]),
        ...(unpriced >= 0.05 ? [[null, `${oneDecimal(unpriced)} h`, "with no price"] as [null, string, string]] : [])]));
  };

  const widest = Math.max(...worked.map((r) => overall(bands, of(lately, [r])))) || 1;
  const role = (r: Named): Drawn[] => {
    const amounts = of(lately, [r]), whole = overall(bands, amounts), share = (n: number) => `${Math.round(n / whole * 100)}%`, rate = cost ? hourly(lately, activity, cost, r) : null, open = ui.open.includes(r.key);
    const detail = priced ? jobsOf(priced, r, bands, ui) : partsIn(lately, activity, r, !open);
    return [h<HoursDo>("button", { className: `role${cost ? " rated" : ""}`, ariaExpanded: String(open), dataset: { opens: r.key },
      do: { ui: { open: toggled(ui.open, r.key) }, focus: `[data-opens="${r.key}"]` } }, h("span", { textContent: r.name }), h("span", { className: "q", textContent: priced && !whole ? "–" : besideRole(overall(work, amounts)) }),
    h("span", { className: "bar" }, ...bands.filter((b) => (amounts[b.key] ?? 0) / widest >= 0.002).map((b): Drawn =>
      h("span", { className: b.work ? "" : "still", style: `width:${amounts[b.key]! / widest * 100}%;background:${b.ink}` },
        reading(r.name, [[b, inReading(amounts[b.key]!), `${b.name}, ${share(amounts[b.key]!)}`]])))),
    ...(cost ? [h("span", { className: "q", textContent: rate === null ? "no price" : `${usd(rate)} an hour` })] : [])), detail];
  };

  return [h("div", { className: "choices" }, choice("all", "All"), ...worked.map((r) => choice(r.key, r.name))),
    h("div", { className: "legend q" }, ...bands.filter((b) => all[b.key] || weeks.some((w) => w.amounts[b.key])).map((b) => h("span", {}, swatch(b), b.name))),
    h("div", { className: `columns${priced ? " dollars" : ""}` }, ...Array.from({ length: Math.round(top / step) + 1 }, (_, i) =>
      h("div", { className: "tick", style: `bottom:${i * step / top * 100}%` }, h("span", { className: "q", textContent: atTick(i * step) }))), ...weeks.map(column)),
    h("div", { className: "roles" }, h("h3", { textContent: "last 7 days, by who the agent was" }), ...worked.filter((r) => lately.activity?.[r.key]).flatMap(role)),
    h("p", { className: "q sum", textContent: priced ? dollarsSummed(found, activity, priced) : hoursSummed(found, activity) })];
}

/** What a role's hours of the last 7 days went on, part by part. */
function partsIn(lately: Week, { groups }: Activity, r: Named, hidden: boolean): Drawn {
  const parts = lately.activity?.[r.key] ?? {}, whole = hoursOver(groups, parts);
  return h("div", { className: "parts", hidden }, ...groups.flatMap((g) => g.parts.filter((p) => (parts[p.key] ?? 0) / whole >= 0.005).flatMap((p): Drawn[] => [
    h("span", {}, swatch({ ink: inkOf(g) }), p.name), h("span", { className: "q", textContent: `${oneDecimal(parts[p.key]!)} h` }),
    h("span", { className: "q", textContent: `${Math.round(parts[p.key]! / whole * 100)}%` })])));
}

/** A role's jobs of the last 7 days, the dearest first: the hours of each to the left, its dollars to the right. */
function jobsOf(cost: Cost, r: Named, kinds: Band[], ui: HoursUi): Drawn {
  const all = ui.all.includes(r.key), jobs = cost.jobs.filter((j) => j.role === r.key), shown = all ? jobs : jobs.slice(0, JOBS_FIRST), rest = jobs.slice(JOBS_FIRST);
  const longest = Math.max(0, ...jobs.map((j) => j.hours)) || 1, dearest = Math.max(0, ...jobs.map((j) => j.dollars ?? 0)) || 1;
  const bar = (className: string, ...parts: [number, string][]) => h("span", { className }, ...parts.map(([part, ink]): Drawn => h("i", { style: `width:${part * 100}%;background:${ink}` })));
  return h("div", { className: "jobs", hidden: !ui.open.includes(r.key) }, ...shown.map((j): Drawn => h("div", { className: "job" }, h("span", { textContent: j.name, title: j.name }),
    h("span", { className: "q", textContent: `${oneDecimal(j.hours)} h` }), bar("took", [j.hours / longest, "var(--rest)"]),
    bar("cost", ...kinds.filter((k) => (j.cost[k.key] ?? 0) / dearest >= 0.002).map((k): [number, string] => [j.cost[k.key]! / dearest, k.ink])),
    h("span", { className: "q", textContent: j.dollars === null ? "no price" : usd(j.dollars) }),
    ...(j.dollars !== null && j.unpriced >= 0.05 ? [h("span", { className: "q lacks", textContent: `${oneDecimal(j.unpriced)} h of it with no price` })] : []))),
  ...(rest.length ? [h("button", { className: "q link more", dataset: { more: r.key },
    do: { ui: { all: toggled(ui.all, r.key) }, focus: `[data-more="${r.key}"]` }, textContent: all ? `the ${JOBS_FIRST} dearest` : `${rest.length} more, ${rest.some((j) => j.dollars !== null) ? usd(rest.reduce((sum, j) => sum + (j.dollars ?? 0), 0)) : "no price"}` })] : []));
}

function hoursSummed(found: Counted, { groups, roles, sleep_known_since: known }: Activity): string {
  const lately = found.last_7_days, all = partsOf(lately, roles), still = groups.filter((g) => !g.work);
  const stood = still.flatMap((g) => g.parts).filter((p) => all[p.key]).map((p) => `${oneDecimal(all[p.key]!)} ${p.name.charAt(0).toLowerCase()}${p.name.slice(1)}`);
  return `The last 7 days' ${oneDecimal(lately.agent_hours)} agent hours are ${oneDecimal(hoursOver(groups.filter((g) => g.work), all))} at work and ${oneDecimal(hoursOver(still, all))} standing still${stood.length ? ` (${stood.join(", ")})` : ""}.`
    + (known === null || known > found.weeks[0]!.from ? ` When ${found.host} slept is known ${known === null ? "for no week" : `from ${dayOf(known)} on`}; hours it slept through before count as the call that was open.` : "");
}

/** The last 7 days' dollars, and the hours no price is told for, of every time they are 1% or more of. */
function dollarsSummed(found: Counted, activity: Activity, cost: Cost): string {
  const { roles } = activity, lately = found.last_7_days;
  const lacks = lastThenWeeks(found, "the last 7 days", (day) => `the week from ${day}`)
    .map(([when, w]): [string, number, number] => [when, unpricedHours(activity, w, roles), w.agent_hours]).filter(([, hours, all]) => hours >= 0.05 && hours / all >= 0.01);
  return (lately.dollars === null ? "No price is known for the last 7 days' agents." : `The last 7 days' agents cost ${usd(overall(cost.kinds, partsOf(lately, roles, "cost")))}.`)
    + (lacks.length ? ` Hours with no price known, left out here: ${lacks.map(([when, hours]) => `${oneDecimal(hours)} in ${when}`).join(", ")}.` : "");
}

/** The same as tables: the groups by week, the last 7 days on top, the last 7 days' parts by role, the dollars alike with
 * the dearest jobs, and the sample's hours by purpose. */
function wentTables(found: Counted): string[][][] {
  const { activity, cost } = found;
  if (!activity) return [];
  const { groups, roles } = activity, parts = groups.flatMap((g) => g.parts), lately = found.last_7_days;
  const row = ([name, week]: [string, Week]) => { const of = partsOf(week, roles); return [name, ...groups.map((g) => oneDecimal(inGroup(g, of))), oneDecimal(week.agent_hours)]; };
  const of = (r: Named) => lately.activity?.[r.key] ?? {};
  return [[["agent hours, week from", ...groups.map((g) => g.name), "all"], ...lastThenWeeks(found).map(row)],
    [["agent hours, last 7 days", ...roles.map((r) => r.name)], ...parts.map((p) => [p.name, ...roles.map((r) => oneDecimal(of(r)[p.key] ?? 0))]),
      ["all", ...roles.map((r) => oneDecimal(hoursOver(groups, of(r))))]], ...(cost ? dollarTables(found, activity, cost) : []), ...purposesTable(found.purposes?.result, activity)];
}
const JOBS_IN_TABLE = 20;
function dollarTables(found: Counted, activity: Activity, cost: Cost): string[][][] {
  const { roles } = activity, { kinds, jobs } = cost, lately = found.last_7_days, cents = (n: number | null | undefined) => n?.toFixed(2) ?? "–";
  const row = ([name, week]: [string, Week]) => { const of = partsOf(week, roles, "cost"); return [name, ...kinds.map((k) => cents(of[k.key] ?? 0)), cents(week.dollars), oneDecimal(unpricedHours(activity, week, roles))]; };
  const of = (r: Named) => lately.cost?.[r.key] ?? {}, name = (key: string) => roles.find((r) => r.key === key)?.name ?? key;
  return [[["dollars, week from", ...kinds.map((k) => k.name), "all", "hours with no price"], ...lastThenWeeks(found).map(row)],
    [["dollars, last 7 days", ...roles.map((r) => r.name)], ...kinds.map((k) => [k.name, ...roles.map((r) => cents(of(r)[k.key] ?? 0))]),
      ["all", ...roles.map((r) => cents(overall(kinds, of(r))))], ["an agent hour", ...roles.map((r) => cents(hourly(lately, activity, cost, r)))]],
    [[`the ${JOBS_IN_TABLE} dearest jobs, last 7 days`, "role", "hours", "dollars", "hours with no price"], ...jobs.slice(0, JOBS_IN_TABLE).map((j) => [j.name, name(j.role), oneDecimal(j.hours), cents(j.dollars), oneDecimal(j.unpriced)])]];
}

/** What the dollars are and the prices they are counted at, for the card behind `?`. */
export function dollarsExplained(cost: Cost): El {
  const rows = cost.prices.map((p) => [p.model, ...[p.input, p.cache_read, p.write_5m, p.write_1h, p.output].map((n) => (n ? `$${n.toFixed(n % 1 ? Math.max(2, String(n).split(".")[1]!.length) : 0)}` : "–"))]);
  const sources = [...new Map(cost.prices.map((p): [string, [string, string]] => [`${p.source} ${p.read_on}`, [p.source, p.read_on]])).values()];
  return h("details", { className: "dollars" }, h("summary", { textContent: "the dollars beside the agent hours" }), h("p", { textContent: cost.note }),
    h("table", {}, h("thead", {}, h("tr", {}, ...["per million tokens", "read first", "read again", "read first, kept\u00a05\u00a0min", "read first, kept\u00a01\u00a0h", "put out"].map((textContent) => h("th", { textContent })))),
      h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((textContent) => h("td", { textContent })))))),
    ...cost.prices.filter((p) => p.long_over).map((p) => h("p", { textContent: `${p.model} costs ${p.long_times} times as much for a prompt of over ${p.long_over.toLocaleString("en-US")} tokens.` })),
    ...(cost.unknown.length ? [h("p", { textContent: `No price is known here for ${cost.unknown.join(", ")}.` })] : []),
    h("p", {}, "Read from ", ...sources.flatMap(([url, day], i): Child[] => [i ? " and " : "", h("a", { href: url, target: "_blank", rel: "noreferrer", textContent: new URL(url).host }), ` on ${dayOf(Date.parse(`${day}T00:00`) / 1000)}`]), "."));
}
function purposesTable(sorted: Sorted | null | undefined, activity: Activity): string[][][] {
  if (!sorted) return [];
  const roles = Object.keys(sorted.hours), name = (role: string) => activity.roles.find((r) => r.key === role)?.name ?? role;
  return [[[`hours of a sample, ${dayOf(sorted.at)}`, ...roles.map(name)], ...sorted.purposes.map((p) => [p.name, ...roles.map((r) => oneDecimal(sorted.hours[r]![p.key] ?? 0))])]];
}

// The tickets that took the most of the workers' hours in the last 7 days, each a link to its file on the host that
// counted, which shows one its agent repo took out as it last stood.
function mostWorked(found: Counted, address: (path: string) => string): Drawn | string {
  if (!found.tickets.length) return "";
  return h("div", { className: "scroll" }, h("h3", { textContent: "most worked on, last 7 days" }), h("table", { className: "worked" },
    h("tbody", {}, ...found.tickets.map((t): Drawn => h("tr", {},
      h("td", {}, t.path ? h("a", { href: address(t.path), target: "_blank", textContent: t.title, title: t.slug }) : t.title),
      h("td", { textContent: t.repo }), h("td", { textContent: `${oneDecimal(t.hours)} h` }), h("td", { textContent: t.became }))))));
}
