import { expect, test } from "bun:test";
import * as B from "./box.ts";
import type { GoesOn, Harness, Targets } from "./contract.ts";
import { all, click, unit } from "./fixtures.ts";
import { choiceOf, repicked, type Choice, type OnPart } from "./goeson.ts";
import type { Placed } from "./rail.ts";
import { h, text } from "./view.ts";

const TO_HIGH = ["low", "medium", "high"], TO_MAX = [...TO_HIGH, "xhigh", "max"];
const CLAUDE: Harness = { id: "claude", name: "Claude Code", accounts: true, models: ["opus", "sonnet"].map((name) => ({ name, efforts: TO_MAX })), efforts: TO_MAX, modes: [] };
const AGY: Harness = { id: "agy", name: "Antigravity", accounts: false, modes: [], efforts: [...TO_HIGH, "xhigh"],
  models: [{ name: "gemini-4-neon", efforts: [...TO_HIGH, "xhigh"] }, { name: "gemini-4-carbon", efforts: TO_HIGH }] };
const PERSONAL = { name: "personal", dir: "/h/.claude", paths: [], colour: "blue", default: true }, WORK = { name: "work", dir: "/h/.claude-work", paths: ["/h/work"], colour: "violet" };
const TARGETS: Targets = { harnesses: [CLAUDE, AGY], profiles: [PERSONAL, WORK], slots: null };
const FRESH = { offer: "hand-off" as const, path: "/a/handoffs/u.md", url: "/f/a/handoffs/u.md", at: 5 };

const on = (harness: string, model: string, effort: string | null, over: Partial<Placed> = {}) =>
  unit("u", { cwd: "/h/work/shop", handoff: { ...FRESH, harness }, context: { used_percentage: 1, total_input_tokens: 1, model, effort }, ...over });
const OPUS = on("claude", "Opus 5.6", "high"), CARBON = on("agy", "Gemini Carbon (High)", null);
const choice = (u: Placed): Choice => choiceOf(u, TARGETS)!;
const row = (u: Placed, picked: GoesOn = {}) => h("div", {}, ...B.offerRow(u, false, choice(u), picked));
/** Each select's options, the one it stands at in brackets. */
const offered = (u: Placed, picked: GoesOn = {}) => all(row(u, picked), "select").map((s) => s.children.map((o) => (typeof o !== "string" && o.props.selected ? `[${text(o)}]` : text(o))).join(" "));
const pick = (u: Placed, ...picks: [OnPart, string][]) => picks.reduce<GoesOn>((was, [k, value]) => repicked(choice(u), was, k, value), {});

test("hand off offers the program, the model and the effort, set to what the session runs on", () => {
  expect(offered(OPUS)).toEqual(["[Claude Code] Antigravity", "[Opus 5.6] opus sonnet", "low medium [high] xhigh max"]);
  expect(offered(CARBON)).toEqual(["Claude Code [Antigravity]", "[Gemini Carbon] gemini-4-neon gemini-4-carbon", "low medium [high]"]);
  expect(offered(unit("u", { handoff: { ...FRESH, harness: "claude" } }))).toEqual(["[Claude Code] Antigravity", "[as now] opus sonnet", "[as now] low medium high xhigh max"]);
});

test("a hand-off with nothing picked, or what was picked put back, goes as before", () => {
  expect(click(row(OPUS, pick(OPUS, ["model", "sonnet"], ["model", ""])), "button", "hand off")).not.toHaveProperty("on");
  expect(pick(OPUS, ["harness", "agy"], ["model", "gemini-4-neon"], ["harness", ""])).toEqual({});
});

test("what is picked goes with the press, and the button says what it ends and starts", () => {
  const picked = pick(OPUS, ["harness", "agy"], ["model", "gemini-4-neon"], ["effort", "xhigh"]), button = all(row(OPUS, picked), "button")[0]!;
  expect(button.props.do).toMatchObject({ as: "hand-off", on: { harness: "agy", model: "gemini-4-neon", effort: "xhigh" } });
  expect(button.props.title).toStartWith("ends the session's process and starts Antigravity, gemini-4-neon, xhigh effort in its pane");
});

test("another program starts on its defaults, under the profile that owns the session's directory, which is named", () => {
  const picked = pick(CARBON, ["effort", "low"], ["harness", "claude"]);
  expect(picked).toEqual({ harness: "claude", account: WORK.dir });
  expect([offered(CARBON, picked), all(row(CARBON, picked), "span").map(text)]).toEqual([["[Claude Code] Antigravity", "[default] opus sonnet", "[default] low medium high xhigh max"], ["work"]]);
});

test("an effort is dropped with a model that does not take it", () => {
  expect(pick(OPUS, ["harness", "agy"], ["model", "gemini-4-neon"], ["effort", "xhigh"], ["model", "gemini-4-carbon"])).toEqual({ harness: "agy", model: "gemini-4-carbon" });
  expect(pick(OPUS, ["effort", "max"], ["model", "sonnet"])).toEqual({ effort: "max", model: "sonnet" });
});

test("nothing is offered to pick where the host's hub is older, or the session is a dispatched worker's", () => {
  expect([choiceOf(OPUS, { profiles: [PERSONAL], slots: null }), choiceOf(OPUS, null), choiceOf(unit("u", { handoff: FRESH }), TARGETS)]).toEqual([null, null, null]);
});

test("a pick that waits for what the session left running asks nothing, and a kept one names where it goes", () => {
  for (const over of [{ unheard: true }, { behind: true }]) {
    const left = on("agy", "Gemini Neon", "low", { handoff: { ...FRESH, harness: "agy", background: true, ...over } }), picked = row(left, { effort: "high" });
    expect(click(row(left), "button", "hand off")).toEqual({ confirm: true });
    expect(click(picked, "button", "hand off")).toMatchObject({ as: "hand-off", on: { effort: "high" } });
    expect(all(picked, "button")[0]!.props.title).toStartWith("once what it left running has ended and its handoff is up to date: ends the session's process");
  }
  const kept = { ...OPUS, state: "busy", handoff: { ...FRESH, harness: "claude", kept: { waits: 1, on: { harness: "agy", effort: "low" } } } };
  expect(text(row(kept))).toBe("handoffhands off to Antigravity, low effort once its turn has endedtake back");
});
