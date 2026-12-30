import { expect, test } from "bun:test";
import type { Listed } from "./contract.ts";
import { all, cells, NET, texts, unit } from "./fixtures.ts";
import { barOf, pageBeside, pagesList, placeAmong, startsAt } from "./phone.ts";
import { h } from "./view.ts";

const page = (id: string, over: Partial<Listed> = {}): Listed => ({ id, url: `/f/${id}.html`, artefact: `/home/repo/agent/show/${id}.html`, linked: true, title: id, lane: "concept", kind: "show", ticket: null, ...over });
const over = { unit: "a", url: "/f/p.html", title: "p" };

test("the phone starts at the rail, or at the address's unit with the page it names a step over it; a reload stays", () => {
  expect(startsAt(null, "a", false, null)).toEqual([{ screen: "rail", unit: "a", page: null, queue: false }]);
  expect(startsAt(null, "a", true, over)).toEqual([{ screen: "session", unit: "a", page: null, queue: false }, { screen: "session", unit: "a", page: over, queue: false }]);
  expect(startsAt(null, null, true, null)).toEqual([{ screen: "rail", unit: null, page: null, queue: false }]);
  const kept = { screen: "pages" as const, unit: "a", page: over, queue: false };
  expect(startsAt(kept, "a", false, null)).toEqual([kept]);
  expect(startsAt({ ...kept, queue: true }, "a", false, null)).toEqual([kept]); // what waits on you is closed after a reload
  expect(startsAt(kept, "b", true, null)).toEqual([{ screen: "session", unit: "b", page: null, queue: false }]);
});

test("a page over the screens steps round the unit's pages that can be framed", () => {
  const pages = [page("one"), page("out", { tab: "refuses" }), page("two")];
  expect([placeAmong(NET.origin, pages, "/f/two.html#x"), placeAmong(NET.origin, pages, "/f/gone.html"), placeAmong(NET.origin, [page("one")], "/f/one.html")]).toEqual(["2/2", "", ""]);
  expect([pageBeside(NET.origin, pages, "/f/two.html", 1)?.id, pageBeside(NET.origin, pages, "/f/one.html", -1)?.id, pageBeside(NET.origin, pages, "/f/gone.html", 1)]).toEqual(["one", "two", null]);
});

test("the bar counts the sessions that want you, and names yours and its pages", () => {
  const a = { ...unit("a", { number: 1, state: "waiting" }), pages: [page("one")] }, b = unit("b", { number: 2, needs_you: { questions: 1, todos: 0, unseen: false } });
  expect(barOf([a, b, unit("c", { number: 3 }), unit("d", { state: "waiting" })], a, "a")).toEqual({ waiting: 2, label: "a", title: "session · a", pages: 1, none: false });
  expect(barOf([], null, null)).toEqual({ waiting: "", label: "session", title: "the first session on the rail", pages: "", none: true });
});

test("the unit's pages are listed with where each is, opening over the screens or as a browser tab", () => {
  const u = { ...unit("a", { title: "Import", tree: "hub", repo: "alpha" }), pages: [page("plan"), page("out", { tab: "refuses", linked: false, artefact: "https://out.test" })] };
  const el = h("div", {}, ...pagesList(u, ["The plan", "Out"]));
  expect(cells(el, "li button")).toEqual([["The plan", "show/plan.html"], ["Out", "opens as a browser tab · no turn links it · https://out.test"]]);
  expect(all(el, "li button").map((b) => b.props.do)).toEqual([{ over: { unit: "a", url: "/f/plan.html", title: "The plan" } }, { tab: "/f/out.html" }]);
  expect(texts(el, ".head .v-meta")).toEqual(["2 pages · hub · alpha"]);
  expect(texts(h("div", {}, ...pagesList(unit("b"), [])), ".v-meta")).toEqual(["0 pages · no ticket", "no page yet: the pages its turns link, and those its agents open, are listed here"]);
});
