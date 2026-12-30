import { expect, test } from "bun:test";
import type { Comment, StateFile } from "./data.ts";
import { remark } from "./fixtures.ts";
import { fileOf, merged, reviewOf } from "./review.ts";

const at = (comments: Comment[], over: StateFile = {}) => reviewOf({ comments, nextId: Math.max(0, ...comments.map((c) => c.id)) + 1, ...over });
const said = (landed: ReturnType<typeof at>, mine: ReturnType<typeof at>, theirs: ReturnType<typeof at>) => {
  const m = merged(landed, mine, theirs);
  return { now: m.review.comments.map((c) => [c.id, c.text]), says: m.says, next: m.review.nextId };
};
const one = remark(1, { text: "one" }), two = remark(2, { text: "two" });

test("a comment added on each side lands under its own number, or this page's under the next free one, and that is said", () => {
  expect(said(at([one]), at([one, remark(2, { text: "mine" })]), at([one]))).toEqual({ now: [[1, "one"], [2, "mine"]], says: null, next: 3 });
  expect(said(at([one]), at([one, remark(2, { text: "mine" })]), at([one, remark(2, { text: "theirs" })])))
    .toEqual({ now: [[1, "one"], [2, "theirs"], [3, "mine"]], says: "C2 is now C3: another page took the number first", next: 4 });
});
test("a number the file holds past its own counter is not given twice", () => {
  expect(said(at([]), at([remark(1, { text: "mine" })]), at([remark(1, { text: "theirs" }), remark(2, { text: "by hand" })], { nextId: 1 })).now).toEqual([[1, "theirs"], [2, "by hand"], [3, "mine"]]);
});
test("a comment deleted on either side is gone", () => {
  expect(said(at([one, two]), at([one]), at([one, two])).now).toEqual([[1, "one"]]);
  expect(said(at([one, two]), at([one, two]), at([two])).now).toEqual([[2, "two"]]);
});
test("an edit stands over the file's text, takes the rest from it, and is dropped, with a word, where the other page deleted the comment", () => {
  const mine = remark(1, { text: "edited" });
  expect(said(at([one]), at([mine]), at([remark(1, { text: "theirs" })])).now).toEqual([[1, "edited"]]);
  expect(merged(at([one]), at([remark(1, { text: "edited" })]), at([remark(1, { text: "one", hi: 2 })])).review.comments[0]).toMatchObject({ text: "edited", hi: 2 });
  expect(said(at([one]), at([mine]), at([]))).toEqual({ now: [], says: "your edit of C1 was dropped: another page deleted it", next: 2 });
  expect(said(at([one]), at([one]), at([remark(1, { text: "theirs" })])).now).toEqual([[1, "theirs"]]);
});
test("a deleted comment brought back keeps its number beside what the other page wrote meanwhile", () => {
  expect(said(at([two]), at([two, one]), at([two, remark(3, { text: "meanwhile" })])).now).toEqual([[2, "two"], [3, "meanwhile"], [1, "one"]]);
});
test("one that landed after all is not doubled", () => {
  expect(said(at([]), at([one]), at([one]))).toEqual({ now: [[1, "one"]], says: null, next: 2 });
});
test("a mark this page set or cleared stands, the rest is the file's, and a verdict follows its comment to its new number", () => {
  const landed = at([one, two], { verdict: [[1, true]], seen: [[1, "a"], [2, "b"]] }), theirs = at([one, two, remark(3)], { verdict: [[1, true], [2, false]], seen: [[1, "a"], [2, "b"], [4, "d"]] });
  const mine = at([one, two, remark(3, { text: "mine" })], { verdict: [[3, true]], seen: [[1, "a2"]] });
  const { review } = merged(landed, mine, theirs);
  expect([[...review.verdict], [...review.seen]]).toEqual([[[2, false], [4, true]], [[1, "a2"], [4, "d"]]]);
});
test("the page's own comments stay the same objects, so an editor open on one is on the right one", () => {
  const mine = at([one, remark(2, { text: "mine" })]), [first, second] = mine.comments;
  const { review } = merged(at([one]), mine, at([remark(1, { text: "theirs" }), two]));
  expect([review.comments[0] === first, review.comments[2] === second, first!.text, second!.id]).toEqual([true, true, "theirs", 3]);
});
test("a review goes into its file whole, without the viewed marks an old file has", () => {
  const review = { comments: [one], nextId: 2, verdict: [[1, false]] as [number, boolean][], seen: [[2, "text"]] as [number, string][] };
  expect(fileOf(reviewOf({ ...review, viewed: ["0:b.txt"] }))).toEqual(review);
});
