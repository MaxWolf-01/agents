import { expect, test } from "bun:test";
import { unit } from "./fixtures.ts";
import { pinKey, pinned, toggled, type Pinned } from "./pins.ts";
import { ordered, VIEW, type Placed } from "./rail.ts";

const units = (...us: Placed[]) => ordered(us, VIEW);
const after = (us: Placed[], p: Pinned) => { const copy = us.map((u) => ({ ...u })); p.change?.(copy); return ordered(copy, VIEW).map((u) => [u.unit, u.place, u.number]); };
const TWO = units(unit("a", { started: 1 }), unit("b", { started: 2 }));

test("ctrl+alt+p then 1 pins the session you are in on top, the rest numbered on from it", () => {
  const p = pinKey(TWO, "b", 1, 9);
  expect([after(TWO, p), p.posts, p.note]).toEqual([[["b", 1, 1], ["a", null, 2]], [{ what: "pin", unit: "b", place: 1 }], "b pinned to 1"]);
});

test("...then 0 unpins it, and a number past the places pins nothing", () => {
  const pin = units(unit("a", { started: 1 }), unit("b", { started: 2, pinned: { place: 1, at: 1 } })), p = pinKey(pin, "b", 0, 9);
  expect([after(pin, p), p.posts, pinKey(pin, "b", 6, 9)]).toEqual([[["a", null, 1], ["b", null, 2]], [{ what: "unpin", unit: "b" }], { note: "the places are 1 to 5" }]);
});

test("the pin on a row pins it to the first free place, and again unpins it", () => {
  const one = units(unit("a", { pinned: { place: 1, at: 1 } }), unit("b"));
  expect([toggled(one, "b", 9).posts, toggled(one, "a", 9).posts]).toEqual([[{ what: "pin", unit: "b", place: 2 }], [{ what: "unpin", unit: "a" }]]);
  const full = units(...[1, 2, 3, 4, 5].map((place) => unit(`p${place}`, { pinned: { place, at: 1 } })), unit("b"));
  expect(toggled(full, "b", 9)).toEqual({ note: "every place is taken: ctrl+alt+p and a number pins in that place's stead" });
});

test("the unit that held the place lets it go, told so on its own host where that is another", () => {
  const held = units(unit("a", { title: "A", pinned: { place: 1, at: 1 } }), unit("laptop/c", { host: "laptop" })), p = pinned(held, "laptop/c", 1, 9);
  expect([p.posts, p.note, after(held, p)[0]]).toEqual([[{ what: "pin", unit: "laptop/c", place: 1 }, { what: "unpin", unit: "a" }], "laptop/c pinned to 1, in place of A", ["laptop/c", 1, 1]]);
  expect(pinned(units(unit("a", { pinned: { place: 1, at: 1 } }), unit("b")), "b", 1, 9).posts).toHaveLength(1);
});

test("pinning one set aside brings it back", () => {
  const aside = units(unit("a", { dismissed: true, unlisted: true }));
  expect(after(aside, pinned(aside, "a", 1, 9))).toEqual([["a", 1, 1]]);
});

test("what has no session, or a host that does not answer, is not pinned, and says so", () => {
  expect([pinned([unit("loose", { session: null })], "loose", 1, 9), pinned([unit("l", { unreachable: { at: null } })], "l", 1, 9)])
    .toEqual([{ note: "loose cannot be pinned: it has no session" }, { note: "l cannot be pinned: its host does not answer" }]);
});
