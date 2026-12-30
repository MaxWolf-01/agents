import { expect, test } from "bun:test";
import { baseOf, heard, newerBuild, relayed, type Told } from "./following.ts";

const page = { path: "/f/a%20b.html", base: "", code: "v1", watched: true };
const said = (ev: Told, over = {}) => Object.entries(heard(ev, { ...page, ...over })).filter(([, is]) => is).map(([what]) => what);

test("a save of this page's file has it read, however its address is written; another page's does not", () => {
  expect([said({ type: "page", url: "/f/a b.html", saved: 1 }), said({ type: "page", url: "/f/other.html", saved: 1 }), said({ type: "index" })]).toEqual([["follow"], [], []]);
});
test("a page whose stream was down looks at everything once more", () => {
  expect([said({ type: "again" }), said({ type: "reached" }, { watched: false })]).toEqual([["follow", "look"], ["follow"]]);
});
test("the watcher's record is a watched page's alone", () => {
  const ev = { type: "page", url: page.path, watch: { alive: false } };
  expect([said(ev), said(ev, { watched: false })]).toEqual([["watch"], []]);
});
test("the page is newer once the hub that serves it renders with another template", () => {
  expect([said({ type: "code", diffview: "v2" }), said({ type: "code", diffview: "v1" }), said({ type: "code" }), said({ type: "code", diffview: "v2", base: "/h/x" }), said({ type: "code", diffview: "v2", base: "/h/x" }, { base: "/h/x" })])
    .toEqual([["newer"], [], [], [], ["newer"]]);
});
test("another build than the one on screen is newer, while its watcher runs", () => {
  expect([newerBuild({ alive: true, g: "2" }, "1"), newerBuild({ alive: true, g: "1" }, "1"), newerBuild({ alive: true }, "1"), newerBuild({ alive: false, g: "2" }, "1")]).toEqual([true, false, false, false]);
});
test("a relayed host's pages are under its name", () => {
  expect([baseOf("/h/laptop/f/x"), baseOf("/f/h/x"), relayed({ type: "page", url: "/f/x" }, "/h/laptop").url, relayed({ type: "again" }, "/h/laptop")]).toEqual(["/h/laptop", "", "/h/laptop/f/x", { type: "again" }]);
});
