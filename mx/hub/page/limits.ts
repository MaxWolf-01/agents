// The statusline's numbers on the rail: a ring for each plan beside "hub", every limit in the list a click on them opens, and a session's
// context use.
import type { Context, Limit, Spender, Usage } from "./contract.ts";
import { dayHour, shortTime } from "./times.ts";
import { h, type El } from "./view.ts";

export interface Plans {
  usage: readonly Usage[];
  spender?: Spender | null | undefined;
  /** Every account the hub knows, by its directory, those with no usage too. */
  accounts: readonly string[];
  hidden: ReadonlySet<string>;
  /** Each account as the hub that lists it names it. */
  names: Readonly<Record<string, string>>;
  /** In epoch seconds. */
  now: number;
}
export type LimitsDo = { toggle: string };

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

/** What a limit needs of you at its pace so far: "out" where it is used up, or will be well before its reset; "lapse" where a week ends soon
 * with much of it unused, which is not yours to use on a shared plan, and in hand where the quota spender is spending it. */
function needOf(p: Plans, a: Usage, l: Limit): "out" | "lapse" | null {
  const { left, fresh, used, gone } = standing(l, p.now);
  if (used >= 100) return "out";
  if (fresh || gone === null || gone <= 0) return null;
  if (used >= 50 && gone / used <= 6 / 7) return "out";
  const spent = (p.spender?.accounts ?? []).some((s) => s.account === a.name && s.mode === "spending");
  return l.window === "week" && left <= 2 * 86400 && used / gone <= 0.6 && !a.shared && !spent ? "lapse" : null;
}
function needWords(l: Limit, need: "out" | "lapse", now: number): string {
  const { used } = standing(l, now), at = l.resets_at ? ` ${dayHour(l.resets_at)}` : "";
  return need === "lapse" ? `${100 - used}% lapses${at}` : used >= 100 ? `used up until${at}` : `runs out early, resets${at}`;
}
const nameOf = (l: Limit) => words(l.models, l.window);
function limitWords(l: Limit, now: number): string {
  const { left, fresh, used, gone } = standing(l, now);
  return `${nameOf(l)}: ${used}% used${gone === null ? "" : `, ${Math.floor(gone)}% of the window gone`}${isFinite(left) && !fresh ? `, resets in ${shortTime(left)}` : ""}`;
}

type Ring = { account: string; l: Limit; need: "out" | "lapse" | null; name: string };
/** The limits that get a ring: of each account its week, the one used most where it has several, and any other about to run out. */
function ringed(p: Plans, a: Usage): Ring[] {
  const name = label(p.names, a.account), used = (l: Limit) => standing(l, p.now).used;
  const main = a.limits.filter((l) => l.window === "week").sort((x, y) => used(y) - used(x))[0] ?? a.limits[0]!;
  const others = a.limits.filter((l) => l !== main && needOf(p, a, l) === "out");
  return [{ account: a.account, l: main, need: needOf(p, a, main), name },
    ...others.map((l) => ({ account: a.account, l, need: "out" as const, name: words(name, l.models !== main.models && l.models, l.window !== "week" && l.window) }))];
}
function ringOf(p: Plans, { account, l, need, name }: Ring): El<never> {
  const { used, left } = standing(l, p.now), full = Math.min(100, used);
  const arc = (cls: string, from: number, long: number) => (long > 0
    ? [h("circle", { className: cls, cx: 15, cy: 15, r: 13, pathLength: 100, "stroke-dasharray": `${long} 100`, "stroke-dashoffset": -from })] : []);
  return h("span", { className: `ring${p.hidden.has(account) ? " off" : ""}`, ...(need && { dataset: { need } }),
    title: `${label(p.names, account)}, ${limitWords(l, p.now)}${need ? `\n${needWords(l, need, p.now)}` : ""}` },
  h("svg", { viewBox: "0 0 30 30", "aria-hidden": "true" }, ...arc("rest", full, 100 - full), ...arc("used", 0, full)),
  span("in", need && isFinite(left) ? shortTime(left) : String(used)), span("name", name));
}

/** The rings beside "hub", or a word for them where no limit is known. */
export function rings(p: Plans): El<never>[] {
  const all = p.usage.flatMap((a) => ringed(p, a));
  return all.length ? all.map((r) => ringOf(p, r)) : p.accounts.length ? [span("none", "limits")] : [];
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

/** Every account's limits, a row each: its week under the heading, a limit of some models alone or of another window named, one with a ring
 * that needs you saying why. An account's name is the toggle that hides its orchestrators, once there is more than one, or one is hidden. */
export function limitsList(p: Plans): El<LimitsDo>[] {
  const named = p.accounts.length > 1 || p.accounts.some((a) => p.hidden.has(a));
  const rows = p.accounts.flatMap((account) => {
    const a = p.usage.find((x) => x.account === account), needy = a?.limits.length ? ringed(p, a).filter((r) => r.need) : [];
    const says = (l: Limit | undefined) => needy.filter((r) => r.l === l).map((r) => span<LimitsDo>("says", needWords(r.l, r.need!, p.now), undefined, { need: r.need! }));
    const week = weekOf(a), off = p.hidden.has(account);
    const cells: El<LimitsDo>[] = [named ? accountName(p, account) : span("account", label(p.names, account), account), usedOf(week, p.now), ...says(week),
      ...(a?.limits ?? []).filter((l) => l !== week).flatMap((l) => [span<LimitsDo>("limit", nameOf(l)), usedOf(l, p.now), ...says(l)])];
    return off ? cells.map((c) => ({ ...c, props: { ...c.props, className: `${c.props.className} off` } })) : cells;
  });
  return [...(p.accounts.length ? [span<LimitsDo>("", ""), span<LimitsDo>("window", "week")] : []), ...rows, ...spenderRows(p.spender)];
}
function accountName(p: Plans, account: string): El<LimitsDo> {
  const hidden = p.hidden.has(account);
  return h("button", { className: "account", textContent: label(p.names, account), dataset: { account }, ariaPressed: String(!hidden), do: { toggle: account },
    title: `${account}: click to ${hidden ? "show" : "hide"} its orchestrators; this browser profile keeps the choice` });
}
/** The quota spender's rows, while it runs: one per account it drains, in its own words (`quota-spender --help`, says and detail). */
const spenderRows = (s: Plans["spender"]): El<never>[] =>
  (s?.accounts ?? []).flatMap((a) => [span("account", `drain ${a.account}`), span("spender", a.says ?? a.mode, a.detail ?? a.mode, { mode: a.mode })]);
