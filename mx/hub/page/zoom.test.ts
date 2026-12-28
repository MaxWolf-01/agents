import { expect, test } from "bun:test";
import { fitted, scaledAbout, sizeOf, stepped } from "./zoom.ts";

test("a zoom steps up and down between a half and twice, and back to 100%", () => {
  expect([stepped(1, 1), stepped(1, -1), stepped(2, 1), stepped(0.5, -1), stepped(1.5, 0)]).toEqual([1.1, 0.9, 2, 0.5, 1]);
});

test("an image is fitted whole into the middle of its box", () => {
  expect(fitted({ w: 400, h: 400 }, { w: 200, h: 100 })).toEqual({ s: 2, x: 0, y: 100 });
});

test("the point under the pointer stays there as a figure is scaled, between a twentieth and forty times", () => {
  const at = { s: 2, x: 10, y: 20 }, to = scaledAbout(at, 3, 110, 220), under = (a: typeof at, c: number, from: number) => (c - from) / a.s;
  expect([to.s, under(to, 110, to.x), under(to, 220, to.y)]).toEqual([3, under(at, 110, at.x), under(at, 220, at.y)]);
  expect([scaledAbout(at, 1000, 0, 0).s, scaledAbout(at, 0, 0, 0).s]).toEqual([40, 0.05]);
});

test("a drawing that fills its page is as large as its viewBox, one with a size in pixels as that, else as drawn", () => {
  const drawn = { w: 300, h: 150 }, svg = (viewBox: string | null, width: string | null = null, height: string | null = null) => sizeOf(drawn, { viewBox, width, height });
  expect([svg("0 0 40 20", "100%"), svg("0,0,40,20"), svg(null, "80px", "60"), svg(null, "100%"), svg("0 0")]).toEqual([{ w: 40, h: 20 }, { w: 40, h: 20 }, { w: 80, h: 60 }, drawn, drawn]);
});
