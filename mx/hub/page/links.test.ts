import { expect, test } from "bun:test";
import type { Listed } from "./contract.ts";
import { NET, unit } from "./fixtures.ts";
import { follows, inTab, drainAsked, listAsked, lookable, lookKey, onLink, opened, refuses, targetOf, within, type Link } from "./links.ts";

const HERE = "https://hub.test/f/a/index.html", NONE = { ctrlKey: false, metaKey: false, shiftKey: false };
const link = (href: string, over: Partial<Link> = {}): Link => ({ href, download: false, ...over });
const page: Listed = { id: "p", url: "/f/a/plan.html", artefact: "/home/a/plan.html", title: "plan", lane: "concept", kind: "show", ticket: null };

test("a click on a link is the hub's, with a modifier a browser tab's; a jump, a download and a script stay the page's", () => {
  const on = (l: Link, keys = NONE) => onLink(NET.origin, l, HERE, keys);
  expect(on(link("https://hub.test/f/a/plan.html"))).toEqual({ route: "https://hub.test/f/a/plan.html" });
  for (const key of ["ctrlKey", "metaKey", "shiftKey"]) expect(on(link("https://x.test/"), { ...NONE, [key]: true })).toEqual({ tab: "https://x.test/" });
  expect([on(link(`${HERE}#t02`)), on(link("https://hub.test/f/a.zip", { download: true })), on(link("javascript:void 0"))]).toEqual([null, null, null]);
});

test("on the phone a link to a page of the unit opens it over the screens, by its line's path or its address", () => {
  const on = (l: Link) => onLink(NET.origin, l, HERE, NONE, [page]);
  expect(on(link("file:///home/a/plan.html", { artefact: "/home/a/plan.html" }))).toEqual({ over: page });
  expect(on(link("https://hub.test/f/a/plan.html#part"))).toEqual({ over: page });
  expect(on(link("https://hub.test/f/a/other.html"))).toEqual({ route: "https://hub.test/f/a/other.html" });
});

test("a link goes to the hub its page is under, spelt as that hub spells it, a file's to the unit's host", () => {
  expect(targetOf(NET, "https://hub.test/f/a/plan.html", "u")).toEqual({ host: "pc", target: "/f/a/plan.html" });
  expect(targetOf(NET, "https://hub.test/h/laptop/f/a/plan.html", "u")).toEqual({ host: "laptop", target: "/f/a/plan.html" });
  expect(targetOf(NET, "file:///home/a/x.html", "laptop/u")).toEqual({ host: "laptop", target: "file:///home/a/x.html" });
  expect(targetOf(NET, "https://x.test/", "u")).toEqual({ host: "pc", target: "https://x.test/" });
});

test("a page a unit lists as refusing to be framed is known by its address", () => {
  const units = [unit("a", { refusing: ["https://x.test/", "/f/own.html"] })];
  expect([refuses(units, "https://x.test/", NET.origin), refuses(units, "https://hub.test/f/own.html", NET.origin), refuses(units, "https://y.test/", NET.origin)]).toEqual([true, true, false]);
});

test("what the hub made of a link: the board, another session's unit, a path to copy, a refusal, or a browser tab", () => {
  expect(opened({ board: "/b", unit: "u" }, "u", false)).toEqual({ board: "/b" });
  expect(opened({ unit: "v", id: "p" }, "u", false)).toEqual({ go: "v" });
  expect(opened({ copy: "/home/a/dir" }, "u", false)).toEqual({ copy: "/home/a/dir" });
  expect(opened({ error: "no such file" }, "u", true)).toEqual({ note: "not opened: no such file" });
  expect(opened({ unit: "u", id: "p", tab: "refuses" }, "u", false)).toEqual({ tab: true });
  expect(opened({ unit: "u", id: "p" }, "u", false)).toBeNull();
  expect(opened({ unit: "u", id: "p" }, "u", true)).toEqual({ over: "p", of: "u" });
});

test("a link to a session goes there at once where the tab holds it, else once it is read, and takes nobody away who went elsewhere", () => {
  expect([follows(true, "u", "u"), follows(false, "u", "u"), follows(true, "u", "v"), follows(false, "u", null)]).toEqual(["now", "once read", null, null]);
});

test("a click looks at an image closer unless it is an icon or links elsewhere", () => {
  const img = { src: "https://hub.test/f/a.png", width: 200, height: 100 };
  expect([lookable(img, null), lookable(img, "https://hub.test/f/a.png#x"), lookable(img, "https://hub.test/f/b.html"), lookable({ ...img, height: 40 }, null), lookable({ ...img, src: "" }, null)])
    .toEqual([true, true, false, false, false]);
});

test("over an image looked at, esc closes, p keeps it as a page where it has an address, o opens a tab", () => {
  expect([lookKey("Escape", "/a.png"), lookKey("p", "/a.png"), lookKey("o", "data:x"), lookKey("j", "/a.png")]).toEqual([{ close: true }, { keep: true }, { tab: true }, null]);
  expect(lookKey("p", "data:image/png;x")).toHaveProperty("note");
});

test("a link opened in a browser tab of its own goes by the hub of the host its file is on, its query and fragment kept", () => {
  const file = "file:///home/m/abs%20target.html?v=1#sec";
  expect([inTab(NET, file, NET.home), inTab(NET, file, "laptop"), inTab(NET, "https://x.org/a#b", "laptop")])
    .toEqual([`${NET.origin}/f/home/m/abs%20target.html?v=1#sec`, `${NET.origin}/h/laptop/f/home/m/abs%20target.html?v=1#sec`, "https://x.org/a#b"]);
});

test("an address asks for the list of what waits on you by its fragment alone", () => {
  expect(["#waiting", "#waiting-toggle", "", "#p", "#waiting-room"].map(listAsked)).toEqual(["show", "toggle", null, null, null]);
});

test("an address asks for a budget's week by its fragment, or for the one looked at last", () => {
  expect(["#drain=agy/gemini", "#drain=agy%2Fgemini", "#drain", "#waiting", ""].map(drainAsked)).toEqual(["agy/gemini", "agy/gemini", "", null, null]);
});

test("a link to what waits on you or to a unit's address asks the hub nothing, a peer's unit under its host", () => {
  const on = (path: string) => within(NET, `${NET.origin}${path}`, "u");
  expect([on("/#waiting"), on("/u/a%20b"), on("/h/laptop/u/a")]).toEqual([{ waiting: true }, { go: "a b" }, { go: "laptop/a" }]);
  expect([on("/u/a#page"), on("/f/a.html"), on("/"), within(NET, "https://x.test/u/a", "u")]).toEqual([null, null, null, null]);
  expect(["u", "laptop/b"].map((U) => within(NET, `${NET.origin}/u/laptop/a`, U))).toEqual(Array(2).fill({ go: "laptop/a" })); // the address the tab has there
});
