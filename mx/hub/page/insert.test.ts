import { expect, test } from "bun:test";
import { edited, putIn, type Place } from "./insert.ts";

/** A field as a browser edits it: each edit replaces the selection, the cursor after it. */
class Field {
  value: string;
  from: number;
  to: number;
  constructor(value: string, from: number, to = from) { [this.value, this.from, this.to] = [value, from, to]; }
  type(words: string) { this.value = this.value.slice(0, this.from) + words + this.value.slice(this.to); this.from = this.to = this.from + words.length; }
  go(at: number) { this.from = this.to = at; }
}
const pasted = (f: Field): Place => ({ from: f.from, to: f.to, was: f.value });
/** The path of a file pasted at `place`, saved now. */
function land(f: Field, place: Place, path = "<shot>") {
  const { put, selection } = putIn(place, [path], [f.from, f.to]);
  f.value = f.value.slice(0, place.from) + put + f.value.slice(place.to);
  [f.from, f.to] = selection;
}
/** What the field holds and what of it is before the cursor, a file pasted over `from` to `to`, and each edit made before it is saved. */
function after(value: string, from: number, to: number, ...edits: (string | number)[]) {
  const f = new Field(value, from, to);
  let place = pasted(f);
  for (const e of edits) {
    if (typeof e === "number") { f.go(e < 0 ? f.value.length : e); continue; }
    f.type(e);
    place = edited(place, f.value, f.to);
  }
  land(f, place);
  return [f.value, f.value.slice(0, f.from)];
}

test("a path is set apart from the words around it", () => {
  expect([after("then ", 5, 5), after("then", 4, 4), after("see for", 3, 3)].map(([value]) => value)).toEqual(["then <shot>", "then <shot>", "see <shot> for"]);
});

test("what is typed while a file is saved stays whole, the path where it was pasted, the cursor where the typing left it", () => {
  expect(after("then ", 5, 5, "look")).toEqual(["then <shot> look", "then <shot> look"]);
  expect(after("see  for this", 4, 4, -1, " now", 0, "please ")).toEqual(["please see <shot> for this now", "please "]);
  expect(after("see this now", 4, 8, "that")).toEqual(["see <shot> that now", "see <shot> that"]);
});

test("two files pasted one after the other land in that order, the second saved first", () => {
  const f = new Field("see ", 4);
  let one = pasted(f);
  const two = pasted(f);
  land(f, two, "<two>");
  one = edited(one, f.value, f.to); // the later file's path is no edit of the one before it
  land(f, one, "<one>");
  expect(f.value).toBe("see <one> <two>");
  const g = new Field("see ", 4);
  let later = pasted(g);
  land(g, pasted(g), "<one>");
  later = edited(later, g.value, g.to, true);
  land(g, later, "<two>");
  expect(g.value).toBe("see <one> <two>");
});
