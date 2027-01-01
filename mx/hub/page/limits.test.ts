import { expect, test } from "bun:test";
import type { Limit, Usage } from "./contract.ts";
import { all, click, texts } from "./fixtures.ts";
import { batteries, contextUse, weekUse, type Plans } from "./limits.ts";
import { h, text } from "./view.ts";
import type { Budget } from "./week.js";

const NOW = 1_800_000_000, HOUR = 3600, DAY = 24 * HOUR, WEEK = 7 * DAY;
const week = (used: number, left: number | null, models = ""): Limit => ({ id: "w", window: "week", seconds: WEEK, used, resets_at: left && NOW + left, models });
const five = (used: number, left: number | null, models = ""): Limit => ({ id: "f", window: "5h", seconds: 5 * HOUR, used, resets_at: left && NOW + left, models });
const uses = (name: string, limits: Limit[], more: Partial<Usage> = {}): Usage => ({ account: `/home/a/.${name}`, at: NOW, limits, name, shared: false, ...more });
const budget = (name: string, used: number, more: Partial<Budget> = {}): Budget => ({ name, used, resets_at: NOW + 3.5 * DAY, until: 0, by: null, rate: null, paused: false, read_at: NOW, error: null, own: 0, ...more });
const plans = (more: Partial<Plans> = {}): Plans => ({ budgets: null, silent: "", usage: [], names: {}, now: NOW, ...more });
const list = (p: Plans) => h("div", {}, ...batteries(p));
/** Each row's name, what is left, and the word for it, marked where it is red. */
const rows = (p: Plans) => batteries(p).map((b) => [texts(b, "span.name")[0], texts(b, "span.left")[0], ...all(b, "span.says").map((s) => `${text(s)}${s.props.dataset?.red === undefined ? "" : "!"}`)]);

test("each subscription the drain reads has its battery, which opens what its week went into", () => {
  const p = plans({ budgets: { "claude/personal": budget("Claude", 50), "agy/gemini": budget("Gemini", 30, { own: 3 }) } });
  expect(rows(p)).toEqual([["Claude", "50% left"], ["Gemini", "70% left", "too fast!"]]); // 70 points at 3 an hour are gone in a day, of three and a half
  expect(click(list(p), "button[data-budget=agy/gemini]")).toEqual({ budget: "agy/gemini" });
});

test("a week the drain does not read is judged by its use so far, and opens nothing", () => {
  const usage = [uses("calm", [week(50, 3.5 * DAY)]), uses("fast", [week(88, 3.5 * DAY)]), uses("ebb", [week(41, DAY)]), uses("bare", [five(3, HOUR)])];
  expect(rows(plans({ usage }))).toEqual([["calm", "50% left"], ["fast", "12% left", "too fast!"], ["ebb", "59% left", "52% wasted!"]]); // 41 in six days is seven more in the last
  expect(all(list(plans({ usage })), "button")).toEqual([]);
});

test("a week the drain reads stands once, under the drain's name for it, whether its account or its models name it", () => {
  const usage = [uses("personal", [week(20, 3 * DAY)]), uses("agy", [week(10, 3 * DAY, "gemini"), week(40, 3 * DAY, "3p")]), uses("drip", [week(5, 6 * DAY)])];
  const p = plans({ budgets: { "claude/personal": budget("Claude", 50), "agy/gemini": budget("Gemini", 50) }, usage });
  expect(rows(p).map(([name]) => name)).toEqual(["Claude", "Gemini", "agy 3p", "drip"]);
});

test("five hours that are used up say when they are back, and a week past its reset is whole", () => {
  const [row] = rows(plans({ usage: [uses("calm", [week(50, 3.5 * DAY), five(100, 2 * HOUR)])] }));
  expect(row![2]).toMatch(/^back \d\d:\d\d$/);
  expect(rows(plans({ usage: [uses("new", [week(90, -60)])] }))).toEqual([["new", "100% left"]]);
});

test("a battery says at a closer look that the drain is not heard of, and why", () => {
  const p = plans({ budgets: { "agy/gemini": budget("Gemini", 50) }, silent: "no route to host" });
  expect(batteries(p)[0]!.props.title).toEndWith("\nThe drain is not heard of: no route to host");
});

test("usage up to 15 points past the share of its window gone is ahead, beyond it over", () => {
  const half = 3.5 * DAY - 60;
  expect([50, 51, 65, 66].map((used) => weekUse(uses("a", [week(used, half)]), NOW)!.props.dataset?.tone)).toEqual(["ok", "ahead", "ahead", "over"]);
  expect(weekUse(uses("a", [five(1, HOUR)]), NOW)).toBeNull();
});

test("an account is named as the hub that lists it names it, else by its directory", () => {
  expect(rows(plans({ usage: [uses("claude-work", [week(1, WEEK - 60)]), uses("x", [week(1, WEEK - 60)])], names: { "/home/a/.x": "mine" } })).map(([name]) => name)).toEqual(["claude-work", "mine"]);
});

test("a session's context use is its share and its tokens, in the tone of how full it is", () => {
  const use = (pct: number | null, n: number | null) => contextUse({ used_percentage: pct, total_input_tokens: n });
  expect([use(42.5, 85_000), use(74.9, 1_250_000), use(75, 900), use(null, null)].map((c) => [text(c), c.props.dataset?.tone, c.props.title])).toEqual([
    ["42%", "ok", "context 42% used, 85k tokens"], ["74%", "ahead", "context 74% used, 1.3M tokens"], ["75%", "over", "context 75% used, 900 tokens"], ["0%", "ok", "context 0% used"]]);
});
