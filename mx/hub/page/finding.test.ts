import { expect, test } from "bun:test";
import { found, fzfRank, movedPick, pickedIn, type Findable, type Known } from "./finding.ts";
import { unit } from "./fixtures.ts";

const ids = ["e6e6e6e6-0000-4000-8000-000000000016", "11111111-0000-4000-8000-000000000001"];
const ended = (session: string, title: string, last = 0) => unit(session, { title, state: "ended", last, short: session.slice(0, 8) });
const running = (session: string, title: string, last = 0) => unit(session, { title, last, number: 1, short: session.slice(0, 8) });
const search = (query: string, sessions: Findable[], records: Record<string, Known> = {}) => found(query, sessions, (u) => records[u.session!])?.map((u) => u.title);
const SESSIONS = [running(ids[1]!, "Mend the lamp"), ended("a", "Hash bread"), ended("b", "Hub redesign"), ended(ids[0]!, "Instagram saves pass 1")];

test("a session is found by its id, whole or by its start, by its short id, and by words of its title in any order and case", () => {
  for (const query of ["e6e6e6", ids[0]!, "SAVES insta", "e6e6e6e6"]) expect(search(query, SESSIONS)).toEqual(["Instagram saves pass 1"]);
});

test("an empty query searches nothing, and one that nothing matches finds nothing", () => {
  expect([search("  ", SESSIONS), search("nothing-is-called-this", SESSIONS)]).toEqual([undefined, []]);
});

test("a query's characters in order with gaps find a title, ranked as fzf ranks them", () => {
  // as fzf 0.74.4 --filter hbrd ranks these lines: Hub redesign first, though longer and later
  expect([search("hbrd", SESSIONS), search("HbRd", SESSIONS)]).toEqual([["Hub redesign", "Hash bread"], ["Hub redesign", "Hash bread"]]);
});

test("a space splits the query into terms that must all match", () => {
  expect(search("hub rd", SESSIONS)).toEqual(["Hub redesign"]);
});

test("a title holding the word typed comes before one that scatters its letters, and those as the rail would, whatever fzf scores", () => {
  const sessions = [running("p", "mild apple pie", 10), running("q", "my aged pear", 50), ended("m", "Map", 0), running("0000002f", "Many ants", 90)];
  expect(search("map", sessions)).toEqual(["Map", "my aged pear", "mild apple pie"]);
});

test("a term's letters scattered over a session id match nothing", () => {
  expect(search("maf", [running("0000002f", "Many ants")])).toEqual([]);
});

test("an id the query starts comes before one it is only inside of", () => {
  expect(search("0000001", [running("99990000001", "inside", 9), running("00000010", "starts", 1)])).toEqual(["starts", "inside"]);
});

test("a session is found by a name it had, an id it gave up and what it is called, a code typed whole putting its session first", () => {
  const sessions = [{ ...running("x", "Another", 9), called: "k7m4t" }, { ...ended("y", "Quiet refactor of the parser"), called: "k7m4" }];
  const records = { y: { ids: ["k7m4xffffffffff2", "w2f9mffffffffff2"], names: ["Quiet refactor of the parser", "Mend the lamp"] } };
  for (const query of ["K7m4x", "mend the LAMP", "w2f9", "quiet parser"]) expect(search(query, sessions, records)).toEqual(["Quiet refactor of the parser"]);
  expect(search("k7m4", sessions, records)).toEqual(["Quiet refactor of the parser", "Another"]);
});

test("the numbered come first, then the rest of the rail, the ended, and last those no unit holds", () => {
  const no = { unit: "n", host: "pc", session: "n", title: "same", short: "n", account: "", last: 99, state: "ended", number: null, indexed: true } as const;
  const sessions = [no, ended("e", "same", 50), unit("aside", { title: "same", last: 9 }), running("r", "same")];
  expect(found("same", sessions, () => undefined)!.map((u) => u.unit)).toEqual(["r", "aside", "e", "n"]);
});

test("the arrows move the pick within the list, which stays on its session as the list reorders", () => {
  const [a, b, c] = ["a", "b", "c"].map((k) => unit(k)) as [Findable, Findable, Findable];
  expect([movedPick([a, b, c], null, 1), movedPick([a, b, c], "c", 1), movedPick([a, b, c], null, -1), movedPick([], null, 1)]).toEqual(["b", "c", "a", null]);
  expect([pickedIn([c, b, a], "b")?.unit, pickedIn([c, a], "b")?.unit]).toEqual(["b", "c"]);
});

test("projects rank as fzf ranks their paths, one typed whole first", () => {
  const paths = ["~/repos/hub-old", "~/repos/hub", "~/hub", "~/notes"];
  expect(fzfRank(paths, ["hub"], (p) => p, (p) => p === "~/repos/hub-old")).toEqual(["~/repos/hub-old", "~/hub", "~/repos/hub"]);
});
