import { expect, test } from "bun:test";
import { all, click, texts, unit } from "./fixtures.ts";
import { VIEW, type View } from "./rail.ts";
import { h } from "./view.ts";
import { alongKey, filterList, viewBar, type Account } from "./viewbar.ts";

const UNITS = [unit("a", { project: "alpha" }), unit("b", { project: null, host: "laptop" }), unit("e", { project: "ended", state: "ended" })];
const view = (over: Partial<View> = {}): View => ({ ...VIEW, ...over });
const list = (v: View, units = UNITS) => h("div", {}, ...filterList(units, v));

test("each control takes what it says, and says what is taken", () => {
  const bar = viewBar(UNITS, view());
  const does = (pill: string) => click(bar, `button[data-pill=${pill}]`);
  expect(all(bar, "button").filter((b) => b.props.ariaPressed === "true").map((b) => b.props.dataset?.pill)).toEqual(["sort:started", "group:project"]);
  expect([does("sort:activity"), does("working"), does("group:host"), does("group:project"), does("filters")])
    .toEqual([{ view: { sort: "activity" } }, { view: { working: true } }, { view: { group: "host" } }, { view: { group: "" } }, { filters: true }]);
});

test("a view other than the default offers the way back to it", () => {
  expect(all(viewBar(UNITS, view()), "button[data-pill=reset]")).toEqual([]);
  expect(click(viewBar(UNITS, view({ sort: "prompted" })), "button[data-pill=reset]")).toEqual({ view: VIEW });
});

test("the filter lists the hosts and projects of the sessions that run, the hosts only where there are several", () => {
  expect(texts(list(view()), "span.name")).toEqual(["laptop", "pc", "alpha", "no project"]);
  expect(texts(list(view(), [UNITS[0]!]), "span.name")).toEqual(["alpha"]);
});

test("a click leaves a project out and lists it again, the filter counting and naming what is out", () => {
  const out = click(list(view()), "button", "alpha");
  expect(out).toEqual({ view: { hidden: ["project:alpha"] } });
  const left = view({ hidden: ["project:alpha", "project:gone"] }), filter = all(viewBar(UNITS, left), "button[data-pill=filters]")[0]!;
  expect([texts(filter, "span.count"), filter.props.title]).toEqual([["1"], "left out: alpha. A click picks what to leave out"]);
  expect(click(list(left), "button", "alpha")).toEqual({ view: { hidden: ["project:gone"] } });
});

test("the accounts are left out as the hosts are, once there are several, or one is out", () => {
  const one = { account: "/home/a/.claude", name: "claude", hidden: false }, out = { account: "/home/a/.work", name: "work", hidden: true };
  const named = (...accounts: Account[]) => texts(h("div", {}, ...filterList(UNITS, view(), accounts)), "span.name");
  expect([named(one), named(out), named(one, out)]).toEqual([["laptop", "pc", "alpha", "no project"], ["laptop", "pc", "work", "alpha", "no project"], ["laptop", "pc", "claude", "work", "alpha", "no project"]]);
  expect(click(h("div", {}, ...filterList(UNITS, view(), [one, out])), "button", "work")).toEqual({ account: out.account });
  const filter = all(viewBar(UNITS, view({ hidden: ["project:alpha"] }), [one, out]), "button[data-pill=filters]")[0]!;
  expect([texts(filter, "span.count"), filter.props.title]).toEqual([["2"], "left out: alpha, work. A click picks what to leave out"]);
});

test("the arrows and h j k l go round the row, a letter takes its control, and Esc leaves", () => {
  const letters = ["s", "t", undefined];
  expect(["ArrowRight", "l", "j", "ArrowLeft", "h", "k", "Home", "End"].map((k) => alongKey(k, letters, 0)))
    .toEqual([1, 1, 1, 2, 2, 2, 0, 2].map((focus) => ({ focus })));
  expect([alongKey("ArrowRight", letters, 2), alongKey("t", letters, 0), alongKey("Escape", letters, 0), alongKey("x", letters, 0)]).toEqual([{ focus: 0 }, { focus: 1, take: true }, "leave", null]);
});
