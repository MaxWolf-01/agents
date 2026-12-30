import { expect, test } from "bun:test";
import { lines } from "./fixtures.ts";
import { applyHunks } from "./hunks.ts";
import { diffHunks, wordDiff } from "./linediff.ts";

const shape = (a: string[], b: string[], ctx = 3) => diffHunks(a, b, ctx).map((hk) => [hk.os, hk.ns, hk.lines.map((ln) => " +-"[ln[0]] + ln[3]).join("|")]);
/** The same sequence for the same seed. */
function draws(seed: number): (n: number) => number {
  return (n) => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
}

test("a hunk has its lines of context, and starts where git says", () => {
  expect(shape(lines(9, "").map((s) => s.trim()), ["1", "2", "3", "4", "five", "6", "7", "8", "9"], 1)).toEqual([[4, 4, " 4|-5|+five| 6"]]);
});
test("a side without lines is numbered by the line it follows", () => {
  expect(shape([], ["a", "b"])).toEqual([[0, 1, "+a|+b"]]);
  expect(shape(["a", "b"], ["a", "x", "b"], 0)).toEqual([[1, 2, "+x"]]);
});
test("changes whose context touches are one hunk", () => {
  const with_ = (...at: number[]) => lines(30).map((t, i) => (at.includes(i + 1) ? t + "!" : t));
  expect([diffHunks(lines(30), with_(5, 12), 3).length, diffHunks(lines(30), with_(5, 13), 3).length]).toEqual([1, 2]);
});
test("within a block of changes the removals come first", () => {
  expect(shape(["a", "b", "c"], ["x", "y", "c"], 0)).toEqual([[1, 1, "-a|-b|+x|+y"]]);
});
test("whatever the two versions, the hunks turn the one into the other, number their lines right, and change no line both have in place", () => {
  for (let seed = 1; seed <= 200; seed++) {
    const draw = draws(seed), some = () => Array.from({ length: draw(12) }, () => "abc"[draw(3)]!), a = some(), b = some(), hunks = diffHunks(a, b, draw(4));
    expect(applyHunks(a, hunks)).toEqual(b);
    for (const [, on, nn, text] of hunks.flatMap((hk) => hk.lines)) expect([on == null ? text : a[on - 1], nn == null ? text : b[nn - 1]]).toEqual([text, text]);
  }
});
test("the lines a diff keeps are as many as any could", () => {
  const longest = (a: string[], b: string[]): number => !a.length || !b.length ? 0
    : a[0] === b[0] ? 1 + longest(a.slice(1), b.slice(1)) : Math.max(longest(a.slice(1), b), longest(a, b.slice(1)));
  for (let seed = 1; seed <= 60; seed++) {
    const draw = draws(seed), some = () => Array.from({ length: draw(8) }, () => "ab"[draw(2)]!), a = some(), b = some();
    expect(a.length - diffHunks(a, b, 0).flatMap((hk) => hk.lines).filter((ln) => ln[0] === 2).length).toBe(longest(a, b));
  }
});

const words = (a: string, b: string) => wordDiff(a, b).map((spans, i) => spans.map(([s, e]) => [a, b][i]!.slice(s, e)));
test("the words that differ between two lines, as stretches of each", () => {
  expect(words("return old(x, y)", "return new(x, z)")).toEqual([["old", "y"], ["new", "z"]]);
  expect(words("a b", "a b c")).toEqual([[], [" c"]]);
  expect(words("same", "same")).toEqual([[], []]);
});
test("of two lines too long to compare, everything between what they share at both ends", () => {
  const long = (w: string) => `start ${Array(300).fill(w).join(" ")} end`;
  expect(words(long("x"), long("y"))).toEqual([[Array(300).fill("x").join(" ")], [Array(300).fill("y").join(" ")]]);
});
