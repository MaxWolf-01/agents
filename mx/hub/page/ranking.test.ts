import { expect, test } from "bun:test";
import type { Ranking } from "./contract.ts";
import { all, texts } from "./fixtures.ts";
import { askedStill, offShown, press, refused, ring, standing } from "./ranking.ts";
import { h } from "./view.ts";

const NOW = 1_800_000_000, HOUR = 3600, asked = { at: NOW - 30, last: NOW - HOUR, on: true }; // 08:00
const ranking = (over: Partial<Ranking> = {}): Ranking => ({ on: true, running: false, last: NOW - HOUR, next: NOW + 3 * HOUR, every: 4 * HOUR, ...over });
const said = (r: Ranking, by: Parameters<typeof standing>[1] = null, now = NOW) => { const s = standing(r, by, now); return [s.state, s.full, s.label, s.when]; };

test("the ring fills from one ranking to the time the next may run, with when that is", () => {
  expect([said(ranking()), said(ranking(), null, NOW + HOUR), said(ranking(), null, NOW + 4 * HOUR)]).toEqual([["", 0.25, "rank", "in 3 h"], ["", 0.5, "rank", "in 2 h"], ["", 1, "rank", "now"]]);
  expect([said(ranking({ next: null })), said(ranking({ last: null, every: null }))]).toEqual([["", 0.25, "rank", ""], ["", 1, "rank", "in 3 h"]]);
  expect(standing(ranking(), null, NOW).title).toBe("Ranks what waits now, rather than at 11:00. The last ranking was 1 h ago.");
  expect([all(h("div", {}, ring(0.5)), "circle.full").map((c) => c.props["stroke-dasharray"]), all(h("div", {}, ring(0)), "circle.full")]).toEqual([["50 100"], []]);
});

test("a ranking under way, one asked for and a hypervisor that is off each show as that", () => {
  expect([said(ranking({ running: true })), said(ranking(), asked), said(ranking({ on: false }))]).toEqual([["running", 1, "ranking", ""], ["running", 0, "asked", ""], ["off", 0, "rank", "hypervisor off"]]);
});

test("a press asks for one, and for no second while it runs or is asked for, a minute at most", () => {
  expect([press(ranking(), null, NOW), press(ranking({ running: true }), null, NOW), press(ranking(), asked, NOW)]).toEqual([{ at: NOW, last: NOW - HOUR, on: true }, "a ranking is under way", "a ranking is under way"]);
  expect([press(ranking(), asked, NOW + 30), said(ranking(), asked, NOW + 30)[2], said(ranking({ last: NOW - 1 }), asked)[2]]).toEqual([{ at: NOW + 30, last: NOW - HOUR, on: true }, "rank", "rank"]);
});

test("a refusal that comes late leaves a later press its own", () => {
  const later = { ...asked, at: NOW };
  expect([refused({ ...asked, on: false }, asked), refused(later, asked)]).toEqual([null, later]);
});

test("the rail says what ranks is off, and that it starts once pressed, and says it is off again where it ended before it ranked", () => {
  const off = ranking({ on: false }), started = { ...asked, on: false }, shown = (r: Ranking | null, by: typeof asked | null) => { const o = offShown(r, by, NOW); return o && [o.starts, texts(h("div", {}, ...o.parts), "span"), texts(h("div", {}, ...o.parts), "b")]; };
  expect([shown(null, null), shown(ranking(), null), shown(off, null), shown(off, started)]).toEqual([null, null, [false, ["hypervisor off"], ["start"]], [true, ["hypervisor starts"], []]]);
  const ran = askedStill(ranking(), askedStill(off, started));
  expect([askedStill(off, started), ran, askedStill(off, ran), askedStill(null, ran)]).toEqual([started, asked, null, asked]);
});
