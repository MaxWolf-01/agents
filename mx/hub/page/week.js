// A subscription's week as the drain's status tells of it (`drain --help`, status --json): what becomes of it, in words and as a drawing.
// Plain JavaScript on values alone, since GNOME's top bar runs this file as it stands, beside the hub.

/** @typedef {{ job: string, items: number | null, points: number | null }} Work */
/** @typedef {{ run: string, job: string, title?: string | null, since: number }} Item */
/**
 * @typedef {object} Budget
 * @property {string} name
 * @property {number | null} used points of the week, by anyone
 * @property {number | null} resets_at
 * @property {number} until
 * @property {number | null} by null for every week
 * @property {number | null} rate
 * @property {boolean} [line] whether the drain keeps the week's use at or under the share of the week that has passed
 * @property {boolean} paused
 * @property {number | null} [own] points an hour of everybody but the drain
 * @property {number | null} [top] the most points an hour the drain can use
 * @property {readonly Work[]} [queued]
 * @property {readonly (readonly number[])[]} [course] [at, used]
 * @property {{ used: number, resets_at: number | null } | null} [five_hour]
 * @property {readonly Item[]} [items]
 * @property {number | null} [read_at]
 * @property {string | null} [error]
 */
/** @typedef {{ until?: number, by?: number | null, rate?: number | null, paused?: boolean }} Change */
/** @typedef {"ink" | "body" | "strong" | "muted" | "edge" | "accent" | "red" | "ground" | "today" | "spent" | "hatch" | "none"} Role */
/**
 * @typedef {object} Shape one of `path`, `rect`, `circle` and `text`, in the roles of a house page's colours
 * @property {readonly (readonly [number, number])[]} [path]
 * @property {boolean} [closed]
 * @property {readonly [number, number, number, number]} [rect]
 * @property {number} [round]
 * @property {readonly [number, number, number]} [circle]
 * @property {string} [text]
 * @property {readonly [number, number]} [at]
 * @property {number} [size]
 * @property {"start" | "middle" | "end"} [anchor]
 * @property {Role} [fill]
 * @property {Role} [stroke]
 * @property {number} [width]
 * @property {readonly number[]} [dash]
 * @property {number} [opacity]
 */
/** @typedef {{ text: string, menu?: "until" | "by", red?: boolean }} Said */
/** @typedef {{ x0: number, x1: number, y0: number, y1: number }} Box */

export const HOUR = 3600, DAY = 24 * HOUR, WEEK = 7 * DAY;
/** Points an hour that stand for as fast as it goes, as `drain set --rate` has it. */
export const FAST = 1000;
/** What `play` takes a budget to that had no limit, as the drain's skill reads words that name no amount. */
const UNTIL = 97;

/** @param {number} n @param {number} lo @param {number} hi */
export const clamp = (n, lo, hi) => Math.min(Math.max(n, lo), hi);
/** @param {number} n */
export const percent = (n) => `${Math.round(n)}%`;

// ---- times

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** @param {number} t */
const date = (t) => new Date(t * 1000);
/** @param {number} n */
const two = (n) => String(n).padStart(2, "0");
/** @param {number} t */
export const clock = (t) => `${two(date(t).getHours())}:${two(date(t).getMinutes())}`;
/** @param {number} t */
export const midnight = (t) => date(t).setHours(0, 0, 0, 0) / 1000;
/** The midnight after the day of `t`, on a day of 23 or 25 hours too. @param {number} t */
const nextDay = (t) => midnight(midnight(t) + 1.5 * DAY);
/** @param {number} t @param {number} now */
const daysOff = (t, now) => Math.round((midnight(t) - midnight(now)) / DAY);
/** @param {number} t */
export const weekday = (t) => DAYS[date(t).getDay()] ?? "";
/** A moment of the week around `now`. @param {number} t @param {number} now */
export const when = (t, now) => `${daysOff(t, now) === 0 ? "today" : Math.abs(daysOff(t, now)) < 7 ? weekday(t) : `${weekday(t)} ${date(t).getDate()} ${MONTHS[date(t).getMonth()]}`} ${clock(t)}`;
/** @param {number} t @param {number} now */
export const dayName = (t, now) => ({ 0: "Today", "-1": "Yesterday", 1: "Tomorrow" })[daysOff(t, now)] ?? `${weekday(t)} ${date(t).getDate()} ${MONTHS[date(t).getMonth()]}`;
/** @param {number} t */
const wholeHour = (t) => Math.round(t / HOUR) * HOUR;
/** A moment as `drain set --by` takes it, with the zone it was picked in, since the drain may run in another. @param {number} t */
export function moment(t) {
  const d = date(t), off = -d.getTimezoneOffset(), at = Math.abs(off);
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}:${two(d.getMinutes())}${off < 0 ? "-" : "+"}${two(Math.floor(at / 60))}:${two(at % 60)}`;
}

// ---- what becomes of a week

/** The week it is in. The meter names a reset only once something was used of it, and a reading may be of the week before.
 * @param {Budget} b @param {number} now */
export function weekOf(b, now) {
  const past = b.resets_at !== null && b.resets_at <= now;
  const end = b.resets_at === null ? now + WEEK : past ? b.resets_at + Math.ceil((now - b.resets_at + 1) / WEEK) * WEEK : b.resets_at;
  return { start: end - WEEK, end, used: past ? 0 : b.used ?? 0 };
}
/** Whether the drain may start anything on it. @param {Budget} b @param {number} now */
export const isOn = (b, now) => b.until > 0 && !b.paused && (b.by === null || b.by > now);
/** @param {Budget} b @param {number} now */
export const isUnread = (b, now) => b.used === null || (!!b.error && now - (b.read_at ?? 0) > HOUR);
/** Where its point stands in the week. @param {Budget} b @param {number} now */
const pointAt = (b, now) => Math.min(b.by ?? Infinity, weekOf(b, now).end);

const STEPS = 336;
/** What becomes of the week: the drain works until its point, its time or the end of its work, and everybody else goes on at their pace.
 * @param {Budget} b @param {number} now */
export function forecast(b, now) {
  const { start, end, used } = weekOf(b, now), own = b.own ?? 0, on = isOn(b, now), until = pointAt(b, now);
  const work = (b.queued ?? []).reduce((n, w) => n + (w.points ?? Infinity), 0), known = b.queued !== undefined;
  const step = (end - now) / STEPS;
  let u = used, took = 0, stop = now, low = used, working = on && used < b.until && !(known && work === 0);
  /** @type {number | null} */
  let empty = used >= 100 ? now : null;
  /** @type {[number, number][]} */
  const ahead = [[now, used]];
  for (let i = 0; i < STEPS && empty === null; i++) {
    const t = now + i * step, hours = step / HOUR;
    let does = 0;
    if (working) {
      const evenly = b.line ? Infinity : (b.until - u) / Math.max((until - t) / HOUR, hours);
      const room = b.line ? clamp(100 * (t + step - start) / WEEK - own * hours, u, b.until) : b.until;
      does = Math.min(Math.min(b.rate ?? evenly, b.top ?? Infinity) * hours, room - u, known ? work - took : Infinity);
    }
    const after = u + does + own * hours;
    took += does;
    if (after >= 100) empty = t + step * (100 - u) / (after - u);
    u = Math.min(after, 100);
    ahead.push([empty ?? t + step, u]);
    if (working) {
      [stop, low] = [empty ?? t + step, u];
      working = u < b.until - 1e-6 && t + step < until - 1 && !(known && took >= work - 1e-6);
    }
  }
  const atEnd = 100 - u, dayLeft = (end - now) / HOUR;
  const fast = empty !== null && empty < end - 6 * HOUR, wasted = dayLeft <= 30 && atEnd - (on ? 100 - b.until : 0) >= 10;
  const unread = isUnread(b, now);
  return { left: 100 - used, hours: dayLeft, ahead, stop, low: 100 - low, atEnd, empty, took,
    /** The drain runs out of work before its point. */
    short: on && known && took >= work - 1e-6 && took > 0 && low < b.until - 1 && stop < until - HOUR,
    idle: on && used >= b.until, fast: fast && !unread, wasted: wasted && !fast && !unread, unread };
}

/** @param {Budget} b @param {number} now */
export function word(b, now) {
  const f = forecast(b, now), five = b.five_hour;
  if (f.unread) return { text: "not read", red: false };
  if (f.fast) return { text: "too fast", red: true };
  if (f.wasted) return { text: `${percent(f.atEnd)} wasted`, red: true };
  if (five && five.used >= 99.5 && five.resets_at && five.resets_at > now) return { text: `back ${clock(five.resets_at)}`, red: false };
  return null;
}

/** @param {number} hours */
const span = (hours) => (hours >= 48 ? `${Math.floor(hours / 24)} days ${Math.round(hours % 24)} h` : `${Math.round(hours)} h`);
/** What a battery says at a closer look. @param {Budget} b @param {number} now */
export function closer(b, now) {
  const f = forecast(b, now), five = b.five_hour;
  if (f.unread) return unreadSays(b, now);
  return `${percent(f.left)} left for the ${span(f.hours)} to go`
    + (f.fast ? `: at this pace it is empty ${when(wholeHour(f.empty ?? now), now)}.` : f.wasted ? `: ${percent(f.atEnd)} of it will be wasted.` : ".")
    + (five && five.resets_at && five.resets_at > now ? ` ${percent(Math.max(100 - five.used, 0))} left of the 5 hours that end ${clock(five.resets_at)}.` : "");
}
/** @param {Budget} b @param {number} now */
const unreadSays = (b, now) => (b.error ? `It cannot be read: ${b.error}.` : "Nobody has read it yet.") + (b.used !== null && b.read_at ? ` This is from ${when(b.read_at, now)}.` : "");

// ---- what the drain may do, in words

/** What the drain may do with the week, then what comes of it. A word with a menu can be pressed.
 * @param {Budget} b @param {number} now @returns {Said[][]} */
export function says(b, now) {
  const f = forecast(b, now), { end } = weekOf(b, now), left = percent(100 - b.until);
  if (f.unread) return [[{ text: unreadSays(b, now) }]];
  const by = b.by === null ? "every week" : `by ${when(b.by, now).replace("today ", "")}`, pace = b.rate === null ? "" : b.rate >= FAST ? ", as fast as it can" : `, at ${+b.rate.toFixed(2)}% an hour`, line = b.line ? ", never ahead of the week" : "";
  /** @type {Said[]} */
  const may = b.paused ? [{ text: "The drain is paused here." }] : !isOn(b, now) ? [{ text: "The drain leaves it alone." }]
    : f.idle ? [{ text: "The drain leaves it alone below " }, { text: left, menu: "until" }, { text: ", " }, { text: by, menu: "by" }, { text: "." }]
    : [{ text: "The drain may take it " }, { text: `down to ${left}`, menu: "until" }, { text: " " }, { text: by, menu: "by" }, { text: `${pace}${line}.` }];
  const stop = when(wholeHour(f.stop), now);
  /** @type {Said[]} */
  const then = f.fast ? [{ text: "Used too fast:", red: true }, { text: ` at this pace it is empty ${when(wholeHour(f.empty ?? end), now)}.` }]
    : f.wasted ? [{ text: `${percent(f.atEnd)} will be wasted:`, red: true }, { text: f.short ? ` the drain has work until ${stop}.` : isOn(b, now) ? " the week ends before that." : " nobody is going to use it." }]
    : f.short ? [{ text: `It has work until ${stop}${f.atEnd >= 1 ? `, and ${percent(f.atEnd)} is left over` : ""}.` }]
    : !isOn(b, now) && f.atEnd >= 10 ? [{ text: `At this pace ${percent(f.atEnd)} is left over.` }] : [];
  return then.length ? [may, then] : [may];
}

// ---- what a press changes

/** @param {string} id @param {Budget} b @param {Change} change @returns {string[][]} the commands of `drain` that make it */
export function commands(id, b, change) {
  const to = { ...b, ...change }, set = ["until", "by", "rate"].some((k) => k in change);
  return [...(set ? [["set", id, "--until", String(to.until), ...(to.by === null ? [] : ["--by", moment(to.by)]), ...(to.rate === null ? [] : ["--rate", String(to.rate)]), ...(to.line ? ["--line"] : []), "--in-words"]] : []),
    ...(to.paused !== b.paused ? [[to.paused ? "pause" : "resume", id]] : [])];
}

/** The three buttons: paused, working evenly, as fast as it can. @typedef {"pause" | "play" | "fast"} Pace */
/** @type {Record<Pace, string>} */
export const PACES = { pause: "The drain leaves it alone. What runs is finished first.", play: "The drain works evenly, and is done by the time you give it.", fast: "The drain works as fast as the subscription lets it." };
/** Which of them is down. @param {Budget} b @param {number} now @returns {Pace} */
export const paceOf = (b, now) => (!isOn(b, now) ? "pause" : b.rate !== null && b.rate >= FAST ? "fast" : "play");
/** @param {Budget} b @param {Pace} pace @param {number} now @returns {Change} */
export function press(b, pace, now) {
  if (pace === "pause") return { paused: true };
  const over = !(b.until > 0) || (b.by !== null && b.by <= now), rate = pace === "fast" ? FAST : null;
  const limit = over ? { until: UNTIL, by: null, rate } : b.rate !== rate ? { rate } : {};
  return { ...limit, paused: false };
}

/** What a word's menu offers, the one that holds now marked.
 * @param {Budget} b @param {"until" | "by"} word @param {number} now @returns {{ label: string, small: string, on: boolean, change: Change }[]} */
export function choices(b, word, now) {
  const { end, used } = weekOf(b, now);
  if (word === "until") {
    const named = /** @type {[string, number][]} */ ([["half", 50], ["a quarter", 25], ["a tenth", 10], ["almost nothing", 3], ["nothing", 0]]), held = 100 - b.until;
    return [...named, ...(named.some(([, left]) => left === held) ? [] : [/** @type {[string, number]} */ ([percent(held), held])])]
      .filter(([, left]) => left < 100 - used || left === held).sort(([, a], [, b]) => b - a)
      .map(([name, left]) => ({ label: `down to ${name}`, small: name === percent(left) ? "" : percent(left), on: left === held, change: { until: 100 - left } }));
  }
  const mornings = [];
  for (let day = nextDay(now); day + 8 * HOUR < end - 3 * HOUR; day = nextDay(day)) mornings.push(day + 8 * HOUR);
  const once = [...mornings, end].map((t) => ({ label: `by ${when(t, now)}`, small: t === end ? "full again" : "", on: b.by !== null && Math.abs(b.by - t) < HOUR / 2, change: { by: t } }));
  return [...once, { label: "every week", small: "", on: b.by === null, change: { by: null } }];
}

/** Where a pointer at x, y puts the point: down for more, left for sooner. At the week's end a limit for every week stays one.
 * @param {Budget} b @param {number} x @param {number} y @param {Box} box @param {number} now @returns {Change} */
export function dragged(b, x, y, box, now) {
  const { start, end } = weekOf(b, now), t = start + WEEK * (x - box.x0) / (box.x1 - box.x0);
  return placed(b, 100 * (y - box.y0) / (box.y1 - box.y0), t > end - 3 * HOUR ? end : t, now, end);
}
/** What an arrow key does to the point, null where the key is none of its keys.
 * @param {Budget} b @param {string} key @param {boolean} shift @param {number} now @returns {Change | null} */
export function nudged(b, key, shift, now) {
  const more = { ArrowDown: 1, ArrowUp: -1, PageDown: 10, PageUp: -10 }[key], later = { ArrowRight: 1, ArrowLeft: -1 }[key], at = pointAt(b, now);
  if (!more && !later) return null;
  if (more) return placed(b, b.until + more, at, now, weekOf(b, now).end);
  return placed(b, b.until, wholeHour(at) + (later ?? 0) * (shift ? 6 : 1) * HOUR, now, weekOf(b, now).end);
}
/** @param {Budget} b @param {number} until @param {number} t @param {number} now @param {number} end @returns {Change} */
function placed(b, until, t, now, end) {
  const at = clamp(wholeHour(t), Math.floor(now / HOUR) * HOUR + 2 * HOUR, end), last = at > end - HOUR;
  return { until: clamp(Math.round(until), Math.min(Math.ceil(weekOf(b, now).used) + 1, 100), 100), by: !last ? at : b.by === null ? null : end };
}

/** What someone is typing once the prompt under it changed from `was` to `now`: their words, with the change in them.
 * @param {string} was @param {string} now @param {string} draft */
export function carried(was, now, draft) {
  if (draft === was || draft === now) return now;
  if (!was) return `${now}\n${draft}`;
  let from = 0, to = 0;
  while (from < Math.min(was.length, now.length) && was[from] === now[from]) from++;
  while (to < Math.min(was.length, now.length) - from && was.at(-1 - to) === now.at(-1 - to)) to++;
  const gone = was.slice(from, was.length - to), come = now.slice(from, now.length - to);
  const before = was.slice(0, from), after = was.slice(was.length - to);
  if (draft.startsWith(before + gone)) return before + come + draft.slice((before + gone).length);
  if (draft.endsWith(gone + after)) return draft.slice(0, draft.length - (gone + after).length) + come + after;
  return gone && draft.includes(gone) ? draft.replace(gone, () => come) : `${draft}\n${come.trim()}`;
}

/** Where the caret at `at` of `was` stands once the text is `now`: before the same letters. @param {string} was @param {string} now @param {number} at */
export function caret(was, now, at) {
  let same = 0;
  while (same < at && was[same] === now[same]) same++;
  return same === at ? at : Math.max(same, now.length - (was.length - at));
}

// ---- drawings

/** @param {Shape[]} s */
const shapes = (...s) => s;

/** The small battery: what is left, and under it what is left of the week's seven days. Red is the part that does not come out even.
 * @param {Budget} b @param {number} now @returns {Shape[]} */
export function battery(b, now, w = 34, h = 13) {
  const f = forecast(b, now), x0 = 2.5, wide = w - 8, full = x0 + wide * f.left / 100, days = Math.min(f.hours / 24, 7), d = wide / 7, even = x0 + d * days;
  const filled = f.wasted ? Math.min(even, full) : full;
  return [
    { rect: [0.6, 0.6, w - 4.2, h - 1.2], round: 3, stroke: "ink", width: 1.2, opacity: 0.75 },
    { rect: [w - 2.5, h / 2 - 2.5, 2, 5], round: 1, fill: "ink", opacity: 0.75 },
    ...(f.unread ? [] : shapes(
      { rect: [x0, 2.5, Math.max(filled - x0, 0), h - 5], round: 0.8, fill: "ink" },
      ...(f.wasted && full > even ? shapes({ rect: [even + 0.6, 2.5, full - even - 0.6, h - 5], fill: "red" }) : []),
      ...(f.fast && even > full ? shapes({ rect: [full + 1.2, 3.1, Math.max(even - full - 1.8, 0.6), h - 6.2], stroke: "red", width: 1.2 }) : []),
    )),
    ...[0, 1, 2, 3, 4, 5, 6].flatMap((i) => shapes(
      { rect: [x0 + i * d + 0.6, h + 2.5, d - 1.2, 3], fill: "ink", opacity: 0.28 },
      ...(days > i && !f.unread ? shapes({ rect: [x0 + i * d + 0.6, h + 2.5, (d - 1.2) * Math.min(days - i, 1), 3], fill: "ink" }) : []),
    )),
  ];
}

/** The week's days as far as they are in it. @param {{ start: number, end: number }} week */
export function daysOf({ start, end }) {
  const days = [];
  for (let t = midnight(start); t < end; t = nextDay(t)) days.push({ day: t, from: Math.max(t, start), to: Math.min(nextDay(t), end) });
  return days;
}

/** What is left over the week: as it went, as it will, and the thin straight line of a week used evenly.
 * @param {Budget} b @param {Box} box @param {number} now @returns {Shape[]} */
export function plot(b, { x0, x1, y0, y1 }, now) {
  const f = forecast(b, now), week = weekOf(b, now), on = isOn(b, now);
  const x = (/** @type {number} */ t) => x0 + (x1 - x0) * (t - week.start) / WEEK, y = (/** @type {number} */ used) => y0 + (y1 - y0) * used / 100;
  const at = (/** @type {readonly number[]} */ [t = 0, used = 0]) => /** @type {[number, number]} */ ([x(t), y(used)]);
  const known = (b.course ?? []).filter(([t = 0]) => t >= week.start && t <= now), first = known[0];
  const past = [...(first && (first[0] ?? 0) - week.start < 12 * HOUR ? [at([week.start, 0])] : []), ...known.map(at), at([now, week.used])];
  const splits = f.ahead.findLastIndex(([t]) => t <= f.stop), bydrain = f.ahead.slice(0, splits + 1), alone = f.ahead.slice(Math.max(splits, 0));
  const begins = past[0] ?? at([now, week.used]), stopped = /** @type {[number, number]} */ ([x(f.stop), y(100 - f.low)]);
  return [
    { path: [[begins[0], y1], ...past, [x(now), y1]], closed: true, fill: "spent" },
    ...(f.wasted ? shapes({ path: [stopped, [x1, y(100 - f.atEnd)], [x1, y(on ? b.until : 100)], [stopped[0], y(on ? b.until : 100)]], closed: true, fill: "hatch" }) : []),
    ...(f.fast ? shapes({ rect: [x(f.empty ?? now), y0, x1 - x(f.empty ?? now), y1 - y0], fill: "hatch" }) : []),
    { path: [[x0, y0], [x1, y1]], stroke: "muted", width: 1, opacity: 0.75 },
    { path: [[x0, y1], [x1, y1]], stroke: "muted", width: 1 },
    ...(f.unread ? [] : shapes(
      { path: past, stroke: "body", width: 2 },
      ...(f.short ? shapes({ path: [stopped, [x(pointAt(b, now)), y(b.until)]], stroke: "accent", width: 1.5, dash: [3, 4] }) : []),
      { path: thinned(alone.map(at)), stroke: f.fast || f.wasted ? "red" : "body", width: 2, opacity: f.fast || f.wasted ? 1 : 0.6 },
      ...(f.took ? shapes({ path: thinned(bydrain.map(at)), stroke: "accent", width: 2.5 }) : []),
      { path: [[x(now), y0 - 4], [x(now), y1]], stroke: "strong", width: 1.2 },
      { circle: [x(now), y(week.used), 4], fill: "strong" },
    )),
  ];
}
/** @param {[number, number][]} path */
const thinned = (path) => path.filter((_, i) => i % 8 === 0 || i === path.length - 1);

/** The point he drags, and what it says. Null where the drain is off. @param {Budget} b @param {Box} box @param {number} now */
export function grip(b, box, now) {
  if (!isOn(b, now) || isUnread(b, now)) return null;
  const { start } = weekOf(b, now), t = pointAt(b, now);
  return { x: box.x0 + (box.x1 - box.x0) * (t - start) / WEEK, y: box.y0 + (box.y1 - box.y0) * b.until / 100,
    text: `${percent(100 - b.until)} ${b.by === null ? "every week" : when(t, now)}` };
}

/** A whole week as the panel draws it, its days named under it. @param {Budget} b @param {number} now @param {number} w @param {Box} box @returns {Shape[]} */
export function line(b, now, w, box) {
  const week = weekOf(b, now), x = (/** @type {number} */ t) => box.x0 + (box.x1 - box.x0) * (t - week.start) / WEEK;
  return [
    ...daysOf(week).flatMap(({ day, from, to }, i) => {
      const today = daysOff(day, now) === 0, wide = x(to) - x(from);
      return shapes(
        ...(today ? shapes({ rect: [x(from), box.y0 - 4, wide, box.y1 - box.y0 + 23], round: 3, fill: "today" }) : i ? shapes({ path: [[x(from), box.y0], [x(from), box.y1]], stroke: "edge", width: 1, opacity: 0.7 }) : []),
        ...(wide > w / 16 ? shapes({ text: weekday(day), at: [x(from) + wide / 2, box.y1 + 13], anchor: "middle", size: 11, fill: today ? "strong" : "muted" }) : []),
      );
    }),
    ...plot(b, box, now),
  ];
}
