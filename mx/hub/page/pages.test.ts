import { expect, test } from "bun:test";
import type { Listed } from "./contract.ts";
import { all, NET, texts, unit } from "./fixtures.ts";
import { bareSays, boardSays, floatKey, floats, marksOf, minimizedLast, pageTitle, unlinked, type Page } from "./pages.ts";

const page = (id: string, over: Partial<Page> = {}): Page => ({ id: `a~${id}`, mid: id, group: "a", url: `/f/${id}.html`, path: null, tracker: null, ticket: null, kind: "show", title: id,
  first: 0, at: 0, by: "agent", closed: false, lane: "concept", ...over });
const listed = (id: string, over: Partial<Listed> = {}): Listed => ({ id, url: `/f/home/${id}.html`, artefact: `/home/${id}.html`, linked: true, title: id, lane: "concept", kind: "show", ticket: null, ...over });

test("a page is named by its artefact, a ticket's diff by what it is first, a session page by its session", () => {
  const units = [unit("a", { title: "Import" })], title = (over: Partial<Page>) => pageTitle(NET, units, page("plan", over));
  expect(title({})).toBe("plan");
  expect(title({ kind: "diff", ticket: "csv" })).toBe("review · csv");
  expect(title({ kind: "diff", ticket: "csv", url: "/diff?t=csv" })).toBe("diff · csv");
  expect(title({ kind: "diff", url: "/h/laptop/diff?t=csv" })).toBe("diff · plan");
  expect(title({ kind: "session" })).toBe("session · Import");
});

test("a session page's lines say how each page stands", () => {
  const u = { ...unit("a"), pages: [listed("open"), listed("shut"), listed("new"), listed("out", { tab: "refuses" })] };
  expect([...marksOf(u, [page("open"), page("shut", { closed: true }), page("new", { group: "b" }), page("out")]).values()]).toEqual(["open", "minimized", "", "tab"]);
});

test("the pages no turn links are a fold of their own, in the order they were opened, each saying where it is", () => {
  const el = unlinked(NET, [listed("linked"), listed("other page", { linked: false, url: "/f/home/other%20page.html" }), listed("far", { linked: false, url: "https://far.test/x" })])!;
  expect([el.tag, ...texts(el, "summary .count")]).toEqual(["details", "2 other pages it opened"]);
  expect(texts(el, "a.artefact")).toEqual(["other page", "far"]);
  expect(all(el, "a").map((a) => [a.props.href, a.props.title])).toEqual([["https://hub.test/f/home/other%20page.html", "/home/other page.html"], ["https://far.test/x", "https://far.test/x"]]);
  expect(unlinked(NET, [listed("linked")])).toBeNull();
});

test("the page brought back is the one minimized last, or one that refuses framing you have not opened since an agent did", () => {
  const members = [page("open", { at: 90 }), page("first", { closed: true, closed_at: 10 }), page("last", { closed: true, closed_at: 20 }), page("s", { kind: "session", closed: true, closed_at: 99 }),
    page("theirs", { group: "b", closed: true, closed_at: 98 }), page("out", { tab: "refuses", at: 30, url: "https://out.test" })];
  const last = (tabbed?: number) => minimizedLast(members, "a", (url) => (url === "https://out.test" ? tabbed : undefined))?.mid;
  expect([last(), last(25), last(35)]).toEqual(["out", "out", "last"]);
  expect(minimizedLast([page("open")], "a", () => undefined)).toBeNull();
});

test("beside a session page with no page open the tab says how one opens, or which host it waits for", () => {
  expect(bareSays(null, unit("a", { title: "Import" }))).toBe("nothing of Import is open beside its session page. Its lines there open a page, ctrl+alt+shift+w the one minimized last.");
  expect(bareSays("laptop", undefined)).toBe("laptop has not answered yet; its session opens here once it does");
});

test("the board's entry says whose tickets the board marks, or that the unit you are in has none", () => {
  expect(boardSays(true, unit("a", { title: "Import", worked_on: ["csv"] }))).toBe("ctrl+alt+b · marks Import's tickets");
  expect([boardSays(true, unit("a")), boardSays(true, null), boardSays(false, null)]).toEqual(["ctrl+alt+b", "ctrl+alt+b", "none here, in no tracker"]);
});

test("one thing floats over the units, the landscape, the drain's page or a tree's board, which needs a tracker", () => {
  expect([floats("landscape", null), floats("drain", null), floats("board", "/b.html"), floats("board", null), floats("", "/b.html")])
    .toEqual([{ id: "/landscape", url: "/landscape" }, { id: "/drain", url: "/drain" }, { id: "board~/b.html", url: "/b.html" }, null, null]);
  expect([floatKey("board"), floatKey("landscape"), floatKey("drain"), floatKey("page"), floatKey(undefined)]).toEqual(["b", "⇧l", "⇧u", null, null]);
});
