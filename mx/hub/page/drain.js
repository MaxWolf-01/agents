// The hub's page of the drain (container-hub-drain.html): what a subscription's week goes into, as markup made from what the drain says.
// The page's own script fetches, listens and puts it in place.
import * as Week from "./week.js";
import { HATCH, svg } from "./svg.js";

/** @typedef {import("./week.js").Budget} Budget */
/** @typedef {{ at: number, job: string | null, points: number }} Bin */
/** @typedef {{ at: number, job: string, item: string, title: string | null, result: boolean }} Done */
/** @typedef {{ job: string, item: string | null, title: string | null, error: string | null, times: number, aside: boolean }} Failed */
/** @typedef {{ since: number, before: number, course: number[][], used: number | null, jobs: { job: string, done: number, points: number }[], bins: Bin[], failed: Failed[], items: Done[] }} Went what `drain done --json` says */
/**
 * @typedef {object} View
 * @property {Record<string, Budget & { shared?: boolean }>} budgets
 * @property {string} id the budget in hand
 * @property {string} prompt
 * @property {string | null} readAs
 * @property {number} back how many weeks ago
 * @property {Went | null} went null until it is read
 * @property {number | null} day the midnight of the day picked
 * @property {string | null} job the kind of work picked, OTHERS for everybody else's
 * @property {string | null} open the key of the item that is open
 * @property {string | null} result what came of it, null until it is read
 * @property {string | null} menu
 * @property {number} more how many items are shown
 * @property {number} width
 * @property {number} now
 * @property {boolean} inHub the hub's rail stands beside it
 * @property {string} trouble why what is shown may be old, empty where it is not
 */

class Markup extends String {}
/** Markup, in which every value put in is text unless it is markup itself: titles and results come from the web.
 * @param {TemplateStringsArray} parts @param {...unknown} values */
export const html = (parts, ...values) => new Markup(parts.reduce((all, part, i) => all + put(values[i - 1]) + part));
/** @param {unknown} value @returns {string} */
const put = (value) => value instanceof Markup ? String(value) : Array.isArray(value) ? value.map(put).join("") : value === null || value === undefined || value === false ? ""
  : String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
/** @param {string} markup */
const raw = (markup) => new Markup(markup);

const ICONS = {
  pause: '<path d="M7 4h3v16H7zM14 4h3v16h-3z"/>', play: '<path d="M8 4l12 8-12 8z"/>', fast: '<path d="M3 5l9 7-9 7zM12 5l9 7-9 7z"/>', send: '<path d="M9 10 4 15l5 5"/><path d="M20 4v7a4 4 0 0 1-4 4H4"/>',
  pen: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>', back: '<path d="m15 18-6-6 6-6"/>', on: '<path d="m9 18 6-6-6-6"/>', again: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
}; // Lucide
/** @param {keyof typeof ICONS} name */
const icon = (name) => raw(`<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`);
/** A control: `act` is what the page does on a press, with `data` as its words.
 * @param {string} act @param {Record<string, string | number>} data @param {unknown} inner @param {string} [cls] @param {Record<string, string | number | boolean | undefined>} [more] */
const button = (act, data, inner, cls = "", more = {}) => html`<button type="button" class="${cls}" ${attributes(act, data, more)}>${inner}</button>`;
/** @param {string} act @param {Record<string, string | number>} data @param {Record<string, string | number | boolean | undefined>} more */
const attributes = (act, data, more) => Object.entries({ "data-act": act, ...Object.fromEntries(Object.entries(data).map(([k, v]) => [`data-${k}`, v])), "data-key": `${act} ${Object.values(data).join(" ")}`, ...more })
  .filter(([, v]) => v !== undefined).map(([k, v]) => html`${raw(k)}="${String(v)}" `);

export const OTHERS = "";
/** @param {View} v @param {string} job */
const named = (v, job) => (job === OTHERS ? (v.budgets[v.id]?.shared ? "the team" : "you") : job);
/** @param {string} s */
const capital = (s) => s.slice(0, 1).toUpperCase() + s.slice(1);

/** The subscription in hand. @param {View} v */
const current = (v) => /** @type {Budget} */ (v.budgets[v.id]);
/** The week shown, as a budget: the one it is in, or an earlier one as it went. @param {View} v */
export function shown(v) {
  const b = current(v), { end } = Week.weekOf(b, v.now);
  if (!v.back) return { b, now: v.now };
  const over = end - v.back * Week.WEEK, course = v.went?.course ?? [];
  return { b: { ...b, resets_at: over, used: v.went?.used ?? 0, until: 0, own: 0, queued: [], five_hour: null, error: null, course }, now: over - 1 };
}

// ---- the lever

/** @param {Budget} b @param {number} now */
const buttons = (b, now) => html`<div class="pace" role="radiogroup" aria-label="the drain on ${b.name}">${/** @type {Week.Pace[]} */ (["pause", "play", "fast"]).map((p) =>
  button("pace", { pace: p }, icon(p), "", { role: "radio", "aria-checked": Week.paceOf(b, now) === p, "aria-label": Week.PACES[p], title: Week.PACES[p] }))}</div>`;
/** @param {View} v */
function sentence(v) {
  const b = current(v);
  return html`<p class="said">${Week.says(b, v.now).map((line) => html`<span>${line.map(({ text, menu, red }) => menu ? html`<span class="at">${button("menu", { menu }, text, "val", { "aria-haspopup": "menu", "aria-expanded": v.menu === menu })}${v.menu === menu
    ? html`<span class="menu" role="menu">${Week.choices(b, menu, v.now).map((c, i) => button("choose", { menu, i }, html`<span>${c.label}</span><span class="num">${c.small}</span>`, "", { role: "menuitemradio", "aria-checked": c.on }))}</span>` : ""}</span>`
    : red ? html`<b class="red">${text}</b>` : text)}</span>`)}</p>`;
}
/** @param {View} v */
const prompt = (v) => html`<div class="words">${icon("pen")}<textarea rows="1" aria-label="what the drain should do, in your words" placeholder="what the drain should do, in your words">${v.prompt}</textarea>${button("send", {}, icon("send"), "send", { "aria-label": "tell the drain", title: "Tell the drain (enter)" })}</div>
  ${v.prompt && v.readAs ? html`<p class="read-as">${v.readAs}</p>` : ""}`;

// ---- the calendar

/** The room the names of the lanes take. @param {number} width */
const names = (width) => (width < 600 ? 92 : 132);
const TOP = 32, FOOT = 150, LANE = 32, BIN = 3 * Week.HOUR;
/** @param {number} width @returns {Week.Box} */
export const calendarBox = (width) => ({ x0: names(width), x1: width - 1, y0: TOP, y1: FOOT });

/** The week by day and by kind of work: what is left, then how much each kind used and when, and what comes next.
 * @param {View} v */
export function calendar(v) {
  const { b, now } = shown(v), box = calendarBox(v.width), wide = names(v.width), week = Week.weekOf(b, now), f = Week.forecast(b, now), bins = v.went?.bins ?? [];
  const x = (/** @type {number} */ t) => box.x0 + (box.x1 - box.x0) * (t - week.start) / Week.WEEK;
  const next = v.back ? [] : comes(b, f, now), lanes = [...new Set([...(bins.some((n) => n.job === null) ? [OTHERS] : []), ...bins.flatMap((n) => n.job ?? []), ...next.map((n) => n.job)])];
  const first = FOOT + 12, height = first + lanes.length * LANE, peak = Math.max(...bins.map((n) => n.points), 0.1), total = (/** @type {string} */ job) => bins.filter((n) => (n.job ?? OTHERS) === job).reduce((n, { points }) => n + points, 0);
  const grip = v.back ? null : Week.grip(b, box, now), today = Week.midnight(v.now), right = !!grip && grip.x + grip.text.length * 7.6 + 20 > box.x1;
  return html`<svg class="week" width="${v.width}" height="${height + 2}" role="group" aria-label="the week, by day and by kind of work">${raw(HATCH)}
    ${Week.daysOf(week).map(({ day, from, to }) => html`<g class="day${day === today ? " now" : ""}${day === v.day ? " on" : ""}" ${day <= now ? attributes("day", { day }, { tabindex: 0, role: "button", "aria-pressed": day === v.day, "aria-label": Week.dayName(day, v.now) }) : raw('style="pointer-events: none"')}>
      <rect x="${x(from)}" y="0" width="${x(to) - x(from)}" height="${height}" rx="4"/><path d="M${x(from)} 24V${height}"/>${x(to) - x(from) > 34 ? html`<text x="${x(from) + 7}" y="17">${x(to) - x(from) > 88 ? Week.dayName(day, v.now) : Week.weekday(day)}</text>` : ""}</g>`)}
    <text class="lane-name" x="0" y="${TOP + 10}">left</text>
    ${lanes.map((job, i) => {
      const base = first + (i + 1) * LANE, used = total(job), soon = next.find((n) => n.job === job), h = (/** @type {number} */ points) => Math.max(2, (LANE - 7) * points / peak);
      return html`<g class="lane${v.job === job ? " on" : ""}" ${job === OTHERS ? "" : attributes("job", { job }, { tabindex: 0, role: "button", "aria-pressed": v.job === job, "aria-label": job })}><rect x="-8" y="${base - LANE + 2}" width="${wide}" height="${LANE - 3}" rx="4"/>
        <text class="lane-name" x="0" y="${base - 9}">${named(v, job)}</text><text x="${wide - 14}" y="${base - 9}" text-anchor="end">${used >= 0.5 ? Week.percent(used) : used ? "<1%" : ""}</text></g>
        <g class="use${job === OTHERS ? " others" : ""}"><path d="M${wide} ${base}H${v.width}"/>${bins.filter((n) => (n.job ?? OTHERS) === job).map((n) => html`<rect x="${x(n.at)}" y="${base - h(n.points)}" width="${Math.max(x(Math.min(n.at + BIN, now)) - x(n.at) - 1, 1.5)}" height="${h(n.points)}"><title>${Week.clock(n.at)} to ${Week.clock(Math.min(n.at + BIN, now))}: ${n.points < 1 ? "under 1" : Math.round(n.points)}% of the week</title></rect>`)}
        ${soon ? html`<rect class="next" x="${x(soon.from)}" y="${base - 19}" width="${Math.max(x(soon.to) - x(soon.from), 2)}" height="19"/>` : ""}</g>`;
    })}
    <path class="at-now" d="M${x(now)} ${FOOT}V${height}"/><g pointer-events="none">${raw(svg(Week.plot(b, box, now)))}</g>
    ${grip ? html`<g class="grip" tabindex="0" role="slider" data-key="grip" aria-label="how far down the drain may take ${b.name}, and by when" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(100 - b.until)}" aria-valuetext="${grip.text}"><title>Drag it: down to let the drain use more, left to have it there sooner. Or the arrow keys.</title>
      <circle cx="${grip.x}" cy="${grip.y}" r="16" fill="transparent"/><circle class="halo" cx="${grip.x}" cy="${grip.y}" r="12"/><circle class="dot" cx="${grip.x}" cy="${grip.y}" r="8"/>
      <text x="${grip.x + (right ? -14 : 14)}" y="${grip.y < TOP + 14 ? grip.y + 18 : grip.y - 8}" text-anchor="${right ? "end" : "start"}">${grip.text}</text></g>` : ""}</svg>`;
}
/** When each kind of work that waits runs, as far as the forecast lets it. @param {Budget} b @param {ReturnType<typeof Week.forecast>} f @param {number} now */
function comes(b, f, now) {
  const found = [];
  let done = 0;
  for (const { job, points } of f.took ? b.queued ?? [] : []) {
    const from = done, to = Math.min(points === null ? Infinity : done + points, f.took), at = (/** @type {number} */ p) => now + (f.stop - now) * p / f.took;
    if (to > from) found.push({ job, from: at(from), to: at(to) });
    done = to;
  }
  return found;
}

// ---- what came of it

/** @param {View} v */
const picked = (v) => (v.went?.items ?? []).filter((i) => (v.job === null || i.job === v.job) && (v.day === null || Week.midnight(i.at) === v.day));
/** The items whose result can be opened, in the order they are listed, by key. @param {View} v */
export const openable = (v) => picked(v).slice(0, v.more).filter((i) => i.result).map(keyOf);
/** @param {Done} i */
const keyOf = (i) => `${i.job}/${i.item}`;

/** @param {View} v */
function results(v) {
  const all = picked(v), what = [v.job && capital(v.job), v.day !== null && Week.dayName(v.day, v.now)].filter(Boolean).join(", ");
  let day = "";
  const rows = all.slice(0, v.more).map((i) => {
    const key = keyOf(i), head = Week.dayName(i.at, v.now), open = v.open === key;
    const inner = html`<span class="t">${i.title || i.item}</span><span class="kind">${i.job}</span><span class="when">${Week.clock(i.at)}</span>`;
    return html`${head !== day && v.day === null ? html`<h3>${(day = head)}</h3>` : ""}${i.result ? button("item", { item: key }, inner, `item${open ? " on" : ""}`, { "aria-expanded": open }) : html`<div class="item">${inner}</div>`}${open ? html`<div class="result">${v.result ?? "…"}</div>` : ""}`;
  });
  return html`<section><h2>${what || "What came of it"}${what ? button("whole", {}, icon("x"), "bare", { "aria-label": "show the whole week", title: "Show the whole week" }) : ""}</h2>
    ${!v.went ? html`<p class="dim">…</p>` : rows.length ? rows : html`<p class="dim">Nothing${v.back || what ? "" : " yet"}.</p>`}${all.length > v.more ? button("more", {}, `${all.length - v.more} more`, "button", { title: "List more of them" }) : ""}</section>`;
}
/** Why an item did not work, where the drain's log has the number a site answered with or a command ended on. @param {string | null} error */
function inWords(error) {
  const answered = Number(error?.match(/returned error: (\d{3})\b/)?.[1]);
  return !error ? "No reason given." : [401, 403, 429].includes(answered) ? "The site refused us." : [404, 410].includes(answered) ? "The site no longer has it." : answered >= 500 ? "The site did not answer."
    : /^exit -?\d+$/.test(error) ? "It stopped and did not say why." : error;
}
/** @param {number} n @param {string} job */
const count = (n, job) => `${n.toLocaleString("en")} ${n === 1 ? job.replace(/s$/, "") : job}`;
/** @param {View} v */
function beside(v) {
  const b = current(v), items = v.back ? [] : b.items ?? [], queued = v.back ? [] : b.queued ?? [];
  /** @type {Map<string, Failed[]>} */
  const why = new Map();
  for (const f of v.went?.failed ?? []) why.set(inWords(f.error), [...(why.get(inWords(f.error)) ?? []), f]);
  return html`<aside>${items.length ? html`<section><h2>Running</h2>${items.map((r) => html`<div class="item"><span class="t">${r.title || r.job}</span><span class="when">${Math.max(1, Math.round((v.now - r.since) / 60))} min</span></div>`)}</section>` : ""}
    ${queued.length ? html`<section><h2>${Week.isOn(b, v.now) ? "What comes next" : "What waits"}</h2>${queued.map((q) => html`<div class="item"><span class="t">${q.items === null ? q.job : count(q.items, q.job)}</span>${q.points === null ? "" : html`<span class="when">${q.points < 1 ? "<1" : Math.round(q.points)}%</span>`}</div>`)}</section>` : ""}
    ${why.size ? html`<section><h2>Did not work</h2>${[...why].map(([error, fs]) => {
      const aside = fs.filter((x) => x.aside);
      return html`<div class="failed"><p title="${[...new Set(fs.map((x) => x.error ?? error))].join("\n")}">${error}</p><ul>${fs.slice(0, 3).map((x) => html`<li>${x.title || x.item || x.job}</li>`)}</ul>${fs.length > 3 ? html`<p class="dim">and ${fs.length - 3} more</p>` : ""}${aside.length ? button("retry", { items: JSON.stringify(aside.map((x) => [x.job, x.item])) }, html`${icon("again")}try again`, "button", { title: "The drain set these aside after three attempts. This has it try them again." }) : ""}</div>`;
    })}</section>` : ""}</aside>`;
}

// ---- the page

/** @param {View} v */
export function head(v) {
  const { b, now } = shown(v), week = Week.weekOf(b, now), day = (/** @type {number} */ t) => Week.dayName(t, -Infinity);
  return html`<div class="who"><h1>${b.name}</h1><span class="dim">${v.back ? html`${day(week.start)} to ${day(week.end)}${v.went?.course.length ? `, ${Week.percent(100 - week.used)} wasted` : ""}` : b.used === null ? "" : html`${Week.percent(100 - week.used)} left until ${Week.when(week.end, now)}`}</span></div>
    <span class="weeks">${button("back", { by: 1 }, icon("back"), "bare", { "aria-label": "the week before", title: "The week before" })}${button("back", { by: -1 }, icon("on"), "bare", { "aria-label": "the week after", title: "The week after", ...(!v.back && { disabled: "" }) })}</span>`;
}
/** The batteries, for a window with no rail beside it. @param {View} v */
export const batteries = (v) => (v.inHub ? html`` : html`${Object.entries(v.budgets).map(([id, b]) => {
  const w = Week.word(b, v.now);
  return button("budget", { budget: id }, html`${b.name}<svg width="42" height="19" viewBox="0 0 42 19" aria-hidden="true">${raw(svg(Week.battery(b, v.now, 42)))}</svg>${w ? html`<span class="${w.red ? "red" : "dim"}">${w.text}</span>` : ""}`, "", { "aria-current": id === v.id, title: Week.closer(b, v.now) });
})}`);
/** @param {View} v */
export const body = (v) => html`${v.trouble ? html`<p class="trouble">${v.trouble}</p>` : ""}${v.back ? "" : html`<div class="lever">${buttons(current(v), v.now)}${sentence(v)}</div>`}
  ${calendar(v)}${v.back ? "" : prompt(v)}<div class="body">${results(v)}${beside(v)}</div>`;
