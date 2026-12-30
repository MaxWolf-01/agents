import { expect, test } from "bun:test";
import { all, click, texts, unit } from "./fixtures.ts";
import { chip, menu, movable, moveTargets, type Places } from "./place.ts";
import type { Placed } from "./rail.ts";
import { h, text } from "./view.ts";

const NOW = 1_000_000, DAY = 86400, HOSTS = ["laptop", "pc", "xmg19"];
const ended = (over: Partial<Placed> = {}) => unit("u", { state: "ended", host: "laptop", account: "/home/a/.claude", ...over });
const profile = (name: string, colour = "blue") => ({ name, dir: `/home/a/.claude${name === "claude" ? "" : `-${name}`}`, paths: [], colour });
const week = (account: string, used: number, resets: number) => ({ account, at: NOW, limits: [{ id: "week", window: "week", seconds: 7 * DAY, used, resets_at: NOW + resets, models: "" }] });
const places = (over: Partial<Places> = {}): Places => ({ u: ended(), home: "laptop", answering: HOSTS, names: {}, armed: null, now: NOW,
  targets: new Map([["laptop", { profiles: [profile("claude"), profile("other", "violet"), profile("pc", "cyan")], slots: null }],
    ["pc", { profiles: [], slots: { slots: 6, held: 2 } }], ["xmg19", { profiles: [], slots: { slots: 8, held: 1 } }]]),
  units: [{ host: "pc", state: "busy" }], usage: [week("/home/a/.claude", 100, 2 * DAY + 60), week("/home/a/.claude-other", 31, 16 * 3600 + 60)], ...over });
const drawn = (p: Places) => h("div", {}, ...menu(p));
const right = (p: Places, what: string) => texts(drawn(p), `button[data-what=${what}] span.right`)[0];

test("an idle or ended session moves, unless its host does not answer, it went elsewhere, or its base harness's do not", () => {
  const moves = (over: Partial<Placed>) => movable(ended(over));
  expect([moves({}), moves({ state: "idle" }), moves({ state: "busy" }), moves({ unreachable: { at: 1 } }), moves({ released: { to: "pc", at: 1 } }), moves({ moves: false }), moves({ session: null })])
    .toEqual([true, true, false, false, false, false, false]);
  expect([moveTargets(ended(), "laptop", HOSTS), moveTargets(ended({ host: "pc" }), "laptop", HOSTS), moveTargets(ended({ host: "pc" }), "laptop", ["pc"])]).toEqual([["pc", "xmg19"], ["laptop"], []]);
});

test("its chip names its profile, then its host; by its directory where its host's hub has not said the profile's name", () => {
  expect([text(chip(places(), false)), text(chip(places({ targets: new Map() }), true))]).toEqual(["claudelaptop", "claudelaptop"]);
  expect([chip(places(), true).props.ariaExpanded, chip(places(), false).props.do]).toEqual(["true", { menu: true }]);
});

test("the menu lists its host's profiles, then the hosts that answer, those it runs on marked and no move", () => {
  const m = drawn(places()), rows = all(m, "button.row");
  expect(rows.map((r) => [r.props.dataset!["what"], !!r.props.ariaCurrent, !!r.props.do])).toEqual([["profile:/home/a/.claude", true, false],
    ["profile:/home/a/.claude-other", false, true], ["profile:/home/a/.claude-pc", false, true], ["host:laptop", true, false], ["host:pc", false, true], ["host:xmg19", false, true]]);
  expect([all(rows[2]!, "span.hub-dot").length, all(rows[4]!, "svg").length]).toEqual([1, 1]); // the profile pc is not the host pc
});

test("each profile shows its week's usage and its reset, each other host its free slots and its sessions at work", () => {
  const p = places();
  expect([right(p, "profile:/home/a/.claude"), right(p, "profile:/home/a/.claude-other"), right(p, "profile:/home/a/.claude-pc")]).toEqual(["100%2d", "31%16h", ""]);
  expect(all(drawn(p), "span.win[data-tone=over]")).toHaveLength(1);
  expect([right(p, "host:pc"), right(p, "host:xmg19")]).toEqual(["4 of 6 slots free · 1 at work", "7 of 8 slots free"]);
});

test("a host whose workers take no slots names its sessions at work alone", () => {
  expect(right(places({ targets: new Map([["pc", { profiles: [], slots: null }]]) }), "host:pc")).toBe("1 at work");
});

test("a click on a row names the move, and the row it armed asks for the second", () => {
  expect(click(drawn(places()), "button.row", "xmg19")).toEqual({ to: "host:xmg19", host: "xmg19" });
  expect(click(drawn(places()), "button.row", "other")).toMatchObject({ to: "profile:/home/a/.claude-other", profile: { name: "other" } });
  expect(right(places({ armed: "host:pc" }), "host:pc")).toBe("click again to move");
});
