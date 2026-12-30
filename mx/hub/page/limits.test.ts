import { expect, test } from "bun:test";
import type { Limit, Usage } from "./contract.ts";
import { all, click, texts } from "./fixtures.ts";
import { contextUse, limitsList, rings, weekUse, type Plans } from "./limits.ts";
import { dayHour } from "./times.ts";
import { h, text } from "./view.ts";

const NOW = 1_800_000_000, HOUR = 3600, DAY = 24 * HOUR, WEEK = 7 * DAY;
const week = (used: number, left: number | null, models = ""): Limit => ({ id: "w", window: "week", seconds: WEEK, used, resets_at: left && NOW + left + 60, models });
const five = (used: number, left: number | null, models = ""): Limit => ({ id: "f", window: "5h", seconds: 5 * HOUR, used, resets_at: left && NOW + left + 60, models });
const uses = (name: string, limits: Limit[], more: Partial<Usage> = {}): Usage => ({ account: `/home/a/.${name}`, at: NOW, limits, name, shared: false, ...more });
const plans = (usage: Usage[], more: Partial<Plans> = {}): Plans => ({ usage, accounts: usage.map((a) => a.account), hidden: new Set(), names: {}, now: NOW, ...more });
const ring = (p: Plans) => rings(p).map((r) => [texts(r, "span.name")[0], texts(r, "span.in")[0], r.props.dataset?.need ?? ""]);
const list = (p: Plans) => h("div", {}, ...limitsList(p));
/** Every cell but what a needy limit says of itself. */
const row = (p: Plans) => limitsList(p).filter((c) => !c.props.className?.startsWith("says")).map(text);

test("each plan has a ring: the share of its week used, or the time to its reset where it is about to lapse or to run out", () => {
  expect(ring(plans([uses("calm", [week(10, 4 * DAY), five(40, 2 * HOUR)]), uses("ebb", [week(41, DAY)]), uses("fast", [week(88, 3 * DAY)]), uses("gone", [week(100, 3 * HOUR)]),
    uses("near", [week(62, 3 * DAY)])]))).toEqual([["calm", "10", ""], ["ebb", "1d", "lapse"], ["fast", "3d", "out"], ["gone", "3h", "out"], ["near", "62", ""]]);
});

test("what is left is not said to lapse on a plan shared with others, nor while the quota spender spends it", () => {
  const spender = { at: "", accounts: [{ account: "drip", mode: "spending" }, { account: "ebb", mode: "armed" }] };
  const rest = [week(41, DAY)];
  expect(ring(plans([uses("team", rest, { shared: true }), uses("drip", rest), uses("ebb", rest)], { spender })).map((r) => r[2])).toEqual(["", "", "lapse"]);
});

test("of two weeks the ring is the one used most, a week past its reset being unused", () => {
  expect(ring(plans([uses("two", [week(90, -120, "gemini"), week(40, 4 * DAY, "claude")])]))).toEqual([["two", "40", ""]]);
});

test("a plan's 5 hours about to run out have a ring of their own beside its week's", () => {
  expect(ring(plans([uses("calm", [week(10, 4 * DAY), five(91, 2 * HOUR)])]))).toEqual([["calm", "10", ""], ["calm 5h", "2h", "out"]]);
});

test("with no limit known, a word stands where the rings do, for the accounts behind it", () => {
  expect([rings(plans([], { accounts: ["/x"] })).map(text), rings(plans([]))]).toEqual([["limits"], []]);
});

test("the list says in words which limits lapse or run out, and when", () => {
  const p = plans([uses("ebb", [week(41, DAY)]), uses("fast", [week(88, 3 * DAY)]), uses("gone", [week(100, 3 * HOUR)]), uses("calm", [week(10, 4 * DAY), five(91, 2 * HOUR)])]);
  const at = (left: number) => dayHour(NOW + left + 60);
  expect(texts(list(p), "span.says")).toEqual([`59% lapses ${at(DAY)}`, `runs out early, resets ${at(3 * DAY)}`, `used up until ${at(3 * HOUR)}`, `runs out early, resets ${at(2 * HOUR)}`]);
});

test("each account's week stands under the window's name: a meter in the tone of its pace, a tick at the share gone, the time to its reset", () => {
  const p = plans([uses("claude", [week(90, 6 * DAY + HOUR)]), uses("pro", [week(50, null)]), uses("work", [week(70, -120)])]);
  expect(row(p)).toEqual(["", "week", "claude", "90%6d", "pro", "50%", "work", "0%fresh"]);
  const metered = all(list(p), "span.win").map((w) => [w.props.dataset?.tone, all(w, "span.fill")[0]!.props.style, all(w, "span.tick")[0]?.props.style]);
  expect(metered.map(([tone, fill]) => [tone, fill])).toEqual([["over", "width: 90%"], ["ok", "width: 50%"], ["ok", "width: 0%"]]); // no reset time: no pace to fall behind
  expect(metered.map(([, , tick]) => String(tick).split(".")[0])).toEqual(["left: 13", "undefined", "undefined"]);
});

test("usage up to 15 points past the share of its window gone is ahead, beyond it over", () => {
  const half = 3.5 * DAY - 60;
  expect([50, 51, 65, 66].map((used) => weekUse(uses("a", [week(used, half)]), NOW)!.props.dataset?.tone)).toEqual(["ok", "ahead", "ahead", "over"]);
  expect(weekUse(uses("a", [five(1, HOUR)]), NOW)).toBeNull();
});

test("a limit of some models alone, or of another window, has a row that names it", () => {
  const p = plans([uses("agy", [five(90, 2 * HOUR, "gemini"), week(20, 3 * DAY, "gemini"), five(0, null, "claude")])]);
  expect(row(p)).toEqual(["", "week", "agy", "", "gemini 5h", "90%2h", "gemini week", "20%3d", "claude 5h", "0%"]);
  expect(all(list(p), "span.win")[1]!.props.title).toStartWith("gemini 5h: 90% used");
});

test("a quota spender's row per account it drains is in its own words", () => {
  const p = plans([], { spender: { at: "", accounts: [{ account: "pro", mode: "spending", says: "spending · gap 31.1", detail: "line 91.1%" }, { account: "work", mode: "armed" }] } });
  expect(limitsList(p).map((c) => [text(c), c.props.title])).toEqual([["drain pro", undefined], ["spending · gap 31.1", "line 91.1%"], ["drain work", undefined], ["armed", "armed"]]);
});

test("an account's name toggles it once there is more than one, or one is hidden, which dims its limits", () => {
  const one = uses("work", [week(10, HOUR), five(5, 2 * HOUR)]), two = plans([uses("claude", []), one], { hidden: new Set([one.account]) });
  expect(all(list(plans([one])), "button")).toEqual([]);
  expect(all(list(two), "button").map((b) => [text(b), b.props.ariaPressed])).toEqual([["claude", "true"], ["work", "false"]]);
  expect(click(list(two), "button", "work")).toEqual({ toggle: one.account });
  expect(limitsList(two).filter((c) => c.props.className?.endsWith(" off") && !c.props.className.startsWith("says")).map(text)).toEqual(["work", "10%1h", "5h", "5%2h"]);
  expect(all(list(plans([one], { hidden: new Set([one.account]) })), "button").length).toBe(1);
});

test("an account is named as the hub that lists it names it, else by its directory", () => {
  expect(row(plans([uses("claude-work", []), uses("x", [])], { names: { "/home/a/.x": "mine" } })).filter(Boolean)).toEqual(["week", "claude-work", "mine"]);
});

test("a session's context use is its share and its tokens, in the tone of how full it is", () => {
  const use = (pct: number | null, n: number | null) => contextUse({ used_percentage: pct, total_input_tokens: n });
  expect([use(42.5, 85_000), use(74.9, 1_250_000), use(75, 900), use(null, null)].map((c) => [text(c), c.props.dataset?.tone, c.props.title])).toEqual([
    ["42%", "ok", "context 42% used, 85k tokens"], ["74%", "ahead", "context 74% used, 1.3M tokens"], ["75%", "over", "context 75% used, 900 tokens"], ["0%", "ok", "context 0% used"]]);
});
