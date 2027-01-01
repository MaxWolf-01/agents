// The numbers on the rail: a battery for each subscription's week, an account's week where a start picks one, and a session's context use.
import type { Context, Limit, Usage } from "./contract.ts";
import { svg } from "./svg.js";
import { shortTime } from "./times.ts";
import { h, type El } from "./view.ts";
import { battery, closer, DAY, forecast, HOUR, percent, word, type Budget } from "./week.js";

export interface Plans {
  /** Each subscription the drain reads, by its key there; null while nothing is heard of it. */
  budgets: Readonly<Record<string, Budget>> | null;
  /** Why the drain is not heard of now, empty while it is. */
  silent: string;
  usage: readonly Usage[];
  /** Each account as the hub that lists it names it. */
  names: Readonly<Record<string, string>>;
  /** In epoch seconds. */
  now: number;
}
export type LimitsDo = { budget: string };

/** An account's directory as the rail names it. */
export const label = (names: Plans["names"], account: string): string => names[account] ?? account.split("/").pop()!.replace(/^\.+/, "");
const span = <Do = never>(className: string, textContent: string, title?: string, dataset?: Record<string, string>): El<Do> =>
  h<Do>("span", { className, textContent, ...(title && { title }), ...(dataset && { dataset }) });
const words = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");
const within = (pct: number) => Math.max(0, Math.min(100, pct));

/** A meter filled to `pct` in its tone, with a tick at `gone`, the share of its window gone by, where there is one. */
export const meter = (pct: number, tone: string, gone: number | null = null): El<never> =>
  h("span", { className: "meter", dataset: { tone } }, h("span", { className: "fill", style: `width: ${within(pct)}%` }),
    ...(gone !== null ? [h("span", { className: "tick", style: `left: ${within(gone)}%` })] : []));

const tokens = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${Math.floor(n / 1000)}k` : String(n));
export function contextUse({ used_percentage, total_input_tokens: n }: Context): El<never> {
  const pct = used_percentage ?? 0, tone = pct < 50 ? "ok" : pct < 75 ? "ahead" : "over";
  return h("span", { className: "ctx", title: `context ${Math.floor(pct)}% used${n ? `, ${tokens(n)} tokens` : ""}`, dataset: { tone } },
    meter(pct, tone), span("pct", `${Math.floor(pct)}%`));
}

/** Where a limit stands: the share used, the share of its window gone by (null with no reset time), the seconds to its reset. A window whose
 * reset time has passed is fresh, whatever the statusline last read of it. */
function standing(l: Limit, now: number) {
  const left = (l.resets_at ?? Infinity) - now, fresh = left <= 0;
  return { left, fresh, used: fresh ? 0 : Math.floor(l.used), gone: isFinite(left) && l.seconds ? (100 * (l.seconds - left)) / l.seconds : null };
}

const nameOf = (l: Limit) => words(l.models, l.window);
function limitWords(l: Limit, now: number): string {
  const { left, fresh, used, gone } = standing(l, now);
  return `${nameOf(l)}: ${used}% used${gone === null ? "" : `, ${Math.floor(gone)}% of the window gone`}${isFinite(left) && !fresh ? `, resets in ${shortTime(left)}` : ""}`;
}

/** The week of a limit, as of a subscription the drain leaves alone: used on at the pace it was used at so far. */
function unheld(p: Plans, a: Usage, l: Limit): Budget {
  const seconds = l.seconds || 7 * DAY, gone = l.resets_at ? seconds - (l.resets_at - p.now) : seconds;
  return { name: words(label(p.names, a.account), l.models), used: l.used, resets_at: l.resets_at, until: 0, by: null, rate: null, paused: false, own: (l.used / Math.max(gone, DAY)) * HOUR,
    five_hour: a.limits.find((x) => x.window === "5h" && x.models === l.models) ?? null, read_at: a.at };
}
/** Whether the drain reads this week itself: its key ends on the profile's name, or on the models that share the week. */
const held = (p: Plans, a: Usage, l: Limit) => Object.keys(p.budgets ?? {}).some((id) => [l.models || (a.name ?? label(p.names, a.account))].includes(id.slice(id.indexOf("/") + 1)));

/** A battery for each subscription: what is left of its week, what is left of the seven days, and the word for a week that will not come out
 * even. A press on one the drain reads opens what its week went into. */
export function batteries(p: Plans): El<LimitsDo>[] {
  const own = p.usage.flatMap((a) => a.limits.filter((l) => l.window === "week" && !held(p, a, l)).map((l) => unheld(p, a, l)));
  return [...Object.entries(p.budgets ?? {}).map(([id, b]) => row(p, b, id)), ...own.map((b) => row(p, b))];
}
function row(p: Plans, b: Budget, id?: string): El<LimitsDo> {
  const says = word(b, p.now), title = closer(b, p.now) + (id && p.silent ? `\nThe drain is not heard of: ${p.silent}` : "");
  const cells = [span<LimitsDo>("name", b.name), h<LimitsDo>("svg", { viewBox: "0 0 42 19", "aria-hidden": "true", innerHTML: svg(battery(b, p.now, 42)) }),
    h<LimitsDo>("span", { className: "left" }, span<LimitsDo>("num", percent(forecast(b, p.now).left)), " left"), ...(says ? [span<LimitsDo>("says", says.text, undefined, says.red ? { red: "" } : {})] : [])];
  return id ? h("button", { type: "button", className: "battery", title, dataset: { budget: id }, do: { budget: id } }, ...cells) : h("div", { className: "battery", title }, ...cells);
}

/** How much of a limit is used, as the statusline last read it: its meter, its percent and the time to its reset, in the tone of its pace,
 * "ok" while usage trails the share of the window gone by, "ahead" up to 15 points past it, "over" beyond; with no reset time to measure that
 * by, "ok". Empty where the statusline read none. */
function usedOf(l: Limit | undefined, now: number): El<never> {
  if (!l) return span("win", "");
  const { left, fresh, used, gone } = standing(l, now);
  const tone = gone === null || used <= gone ? "ok" : used <= gone + 15 ? "ahead" : "over";
  return h("span", { className: "win", title: limitWords(l, now), dataset: { tone } }, meter(used, tone, fresh ? null : gone), span("pct", `${used}%`),
    span("reset", fresh ? "fresh" : isFinite(left) ? shortTime(left) : ""));
}

const weekOf = (a: Usage | undefined) => a?.limits.find((l) => l.window === "week" && !l.models);
/** How much of its week an account has used, null where the statusline read none. */
export const weekUse = (a: Usage | undefined, now: number): El<never> | null => (weekOf(a) ? usedOf(weekOf(a), now) : null);
