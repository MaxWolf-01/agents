import { expect, test } from "bun:test";
import { row, unit } from "./fixtures.ts";
import { opens, starts, waits, type Tab } from "./opening.ts";
import type { Page } from "./pages.ts";

const page = (group: string, mid: string, over: Partial<Page> = {}): Page => ({ id: `${group}~${mid}`, mid, group, url: `/f/${mid}.html`, path: null, tracker: null, ticket: null,
  kind: "show", title: mid, first: 0, at: 0, by: "agent", closed: false, lane: "concept", ...over });
const tab = (over: Partial<Tab> = {}): Tab => ({ asked: null, fragment: "", current: "a", peers: ["laptop"], settled: new Set(), held: new Map(), moved: false, phone: false, had: null, ...over });
const at = (U: string, over: Partial<Tab> = {}) => tab({ asked: U, current: U, ...over });
const UNITS = [unit("a", { title: "Import" }), unit("b")], PAGES = [page("a", "plan"), page("a", "shut", { closed: true }), page("b", "map")];
const opened = (t: Tab, read = UNITS) => opens(t, read, UNITS, PAGES);

test("a tab starts in the unit its address names, come to by it or in it still after a reload; at the root in the one last entered, unless it was at home there", () => {
  expect(starts("/u/laptop/a", null, "b")).toEqual({ asked: "laptop/a", current: "laptop/a" });
  expect(starts("/u/a", { unit: "a" }, "b")).toEqual({ asked: null, current: "a" });
  expect(starts("/", null, "b")).toEqual({ asked: null, current: "b" });
  expect(starts("/", { unit: null }, "b")).toEqual({ asked: null, current: null });
});

test("a tab at a peer's unit waits for the peer, unless it can draw the unit already or the peer has answered", () => {
  const theirs = at("laptop/x"), units = [unit("laptop/x")], held = new Map([["laptop/x", {}]]);
  expect(waits(theirs, [])).toBe(true);
  expect(waits(theirs, units)).toBe(true);
  expect(waits({ ...theirs, held }, units)).toBe(false);
  expect(waits({ ...theirs, settled: new Set(["laptop"]) }, [])).toBe(false);
  expect(waits(at("gone/x"), [])).toBe(false);
  expect(waits(at("a"), [])).toBe(false);
});

test("a link to a unit enters it, the keyboard on the page it names; a reload is in the unit still, on the page that had the keyboard", () => {
  expect(opened(at("a", { fragment: "plan" }))).toMatchObject({ note: null, at: "a", enters: true, arrived: { mid: "plan" }, front: "a~plan" });
  expect(opened(at("a", { fragment: "map", had: "a~plan" }))).toMatchObject({ enters: true, arrived: null, front: null });
  expect(opened(tab({ had: "a~plan" }))).toMatchObject({ at: "a", enters: false, front: "a~plan" });
  expect(["a~shut", "b~map", null].map((had) => opened(tab({ had })).front)).toEqual([null, null, null]);
});

test("the keyboard stays where you have it once you did something meanwhile, and a phone has none to give", () => {
  for (const over of [{ moved: true }, { phone: true }]) expect(opened(at("a", { fragment: "plan", ...over }))).toMatchObject({ at: "a", arrived: { mid: "plan" }, front: null });
});

test("an address at a unit the tab does not show says why; one remembered from before is dropped in silence", () => {
  expect(opened(at("x"))).toMatchObject({ note: "no orchestrator x here yet", at: null });
  expect(opened(at("x"), [...UNITS, { ...unit("x"), ...row("x", { title: "Export", account: "work" }) }])).toMatchObject({ note: "Export is under work, hidden on the rail", at: null });
  expect(opened(tab({ current: "x" }))).toMatchObject({ note: null, at: null, front: null });
});
