import { expect, test } from "bun:test";
import { row, unit, NET } from "./fixtures.ts";
import { addressOf, base, hosted, hostIn, hostOf, keyIn, keyOf, lasting, named, outgoing, toHost, under, unitAt } from "./hosts.ts";

test("a unit of this host keeps its key, a peer's is keyed under its host and back", () => {
  expect([keyIn(NET, "pc", "s1"), keyIn(NET, "laptop", "s1"), keyIn(NET, "laptop", null)]).toEqual(["s1", "laptop/s1", null]);
  expect([keyOf("laptop/s1"), keyOf("s1"), hostOf(NET, "laptop/s1"), hostOf(NET, "s1"), hostOf(NET, null)]).toEqual(["s1", "s1", "laptop", "pc", "pc"]);
});

test("a unit has an address of its own, a peer's under its host, and the homepage the hub's root", () => {
  expect(["s1", "laptop/s1", "a b/s1", null].map(addressOf)).toEqual(["/u/s1", "/u/laptop/s1", "/u/a%20b/s1", "/"]);
  expect(["/u/s1", "/u/laptop/s1", "/u/a%20b/s1", "/", "/landscape"].map(unitAt)).toEqual(["s1", "laptop/s1", "a b/s1", null, null]);
});

test("a session's unit has one name in every context, and is found by it, by its key and by the contexts before it, each on its own host", () => {
  const units = [unit("c3", { called: "k7m4", contexts: ["c1", "c2"] }), unit("laptop/d2", { called: "k7m4", contexts: ["d1"] }), unit("plain")];
  expect(units.map(lasting)).toEqual(["k7m4", "laptop/k7m4", "plain"]);
  expect(["k7m4", "c1", "c3", "laptop/k7m4", "laptop/d1", "laptop/c1", "d1", "", null].map((key) => named(units, key)?.unit ?? null))
    .toEqual(["c3", "c3", "c3", "laptop/d2", "laptop/d2", null, null, null, null]);
});

test("a peer's address goes through its relay and back, whole or from the root, and any other stays as it is", () => {
  for (const [theirs, here] of [["/f/a.html", "/h/laptop/f/a.html"], ["https://hub.test/f/a.html", "https://hub.test/h/laptop/f/a.html"],
    ["//cdn.test/a", "//cdn.test/a"], ["https://elsewhere.test/a", "https://elsewhere.test/a"]] as const) {
    expect([under(NET, "laptop", theirs), toHost(NET, "laptop", here)]).toEqual([here, theirs]);
    expect(under(NET, "pc", theirs)).toBe(theirs);
  }
  expect(under(NET, "laptop", null)).toBeNull();
});

test("an address names the peer it is under only where this hub relays that host", () => {
  expect(["/h/laptop/f/a", "https://hub.test/h/laptop/f/a", "/h/tower/f/a", "/f/h/laptop/a", "/h/laptop"].map((url) => hostIn(NET, url)))
    .toEqual(["laptop", "laptop", null, null, null]);
  expect(base({ ...NET, peers: ["a b"] }, "a b")).toBe("/h/a%20b");
  expect(hostIn({ ...NET, peers: ["a b"] }, "/h/a%20b/f/x")).toBe("a b");
});

test("every address of a peer's unit is one this tab reaches", () => {
  const page = { id: "m", url: "/f/a.html" } as any;
  const u = { ...row("s1", { board: "/f/board.html", refusing: ["https://app.test/deny", "/f/x"], handoff: { offer: "write", url: "/f/h.md" } }),
    members: [page], pages: [page], session_page: { url: "/pages/s1", id: "p" } };
  const v = hosted(NET, "laptop", u);
  expect([v.unit, v.host, v.board, v.refusing, v.handoff?.url, v.members[0]!.url, v.pages[0]!.url, v.session_page.url]).toEqual(["laptop/s1", "laptop",
    "/h/laptop/f/board.html", ["https://app.test/deny", "/h/laptop/f/x"], "/h/laptop/f/h.md", "/h/laptop/f/a.html", "/h/laptop/f/a.html", "/h/laptop/pages/s1"]);
  expect(hosted(NET, "pc", u)).toEqual({ ...u, host: "pc" });
});

test("a request about a peer's unit names the unit and the page as that peer's hub does", () => {
  expect(outgoing(NET, { unit: "laptop/s1", target: "/h/laptop/f/a.html", title: "a" })).toEqual({ unit: "s1", target: "/f/a.html", title: "a" });
  expect(outgoing(NET, { job: "x" })).toEqual({ job: "x" });
});
