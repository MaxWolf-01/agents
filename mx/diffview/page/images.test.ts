import { expect, test } from "bun:test";
import type { ImageVersion } from "./data.ts";
import { file } from "./fixtures.ts";
import * as I from "./images.ts";

const v = (over: Partial<ImageVersion> = {}): ImageVersion => ({ type: "image/png", size: 2048, src: "data:", w: 240, h: 160, ...over });
const image = (old: ImageVersion | undefined, now: ImageVersion | undefined) => file("i.png", { status: "modified", hunks: [], image: { ...(old && { old }), ...(now && { new: now }) } });
const both = image(v(), v()), room = (across: number) => ({ across, cap: 600, scrollbar: 10 });

test("an overlaid view needs both versions on screen, or the card is 2-up", () => {
  expect([I.viewIn(both, "swipe"), I.viewIn(image(undefined, v()), "swipe"), I.viewIn(image(v({ broken: true }), v()), "difference"), I.viewIn(image(v({ src: undefined! }), v()), "swipe")]).toEqual(["swipe", "2-up", "2-up", "2-up"]);
});
test("the views are picked by digit, and l goes round them", () => {
  expect([[I.viewKey("2-up"), I.viewKey("swipe"), I.viewKey("onion skin"), I.viewKey("difference")], I.nextView("2-up"), I.nextView("difference")]).toEqual([[1, 2, 3, 4], "swipe", "2-up"]);
});
test("the slider goes from one end to the other, and where there is none it says why", () => {
  expect([I.slid(both, "swipe", 50, 10), I.slid(both, "onion skin", 95, 10), I.slid(both, "swipe", 50, -100)]).toEqual([60, 100, 0]);
  expect(I.slid(both, "2-up", 50, 10)).toBe("the 2-up view has no slider; 2 switches to swipe, 3 switches to onion skin");
  expect(I.slid(image(undefined, v()), "swipe", 50, 10)).toBe("this image has one version on the page, so there is nothing to slide between");
});
test("fit fills the room or the height cap, never past natural size, one scale for both versions", () => {
  const fit = (f: typeof both, across: number) => I.drawn(f, null, room(across))!.fit;
  expect([fit(both, 1000), fit(image(v({ w: 900, h: 60 }), v({ w: 960, h: 60 })), 480), fit(image(v({ w: 80, h: 1000 }), v({ w: 80, h: 1000 })), 500)]).toEqual([1, .5, .6]);
  expect([I.drawn(image(v({ w: 0, h: 0 }), undefined), null, room(500)), I.drawn(both, null, room(0))]).toEqual([null, null]);
});
test("zoomed, it is drawn past its room, with a scrollbar's height added, in blocks from twice its size on; at fit it says so", () => {
  const at = (zoom: number | null, across = 300) => { const { width, zoom: z, magnified, says, window } = I.drawn(both, zoom, room(across))!; return [width, z, magnified, says, window]; };
  expect(at(null)).toEqual([240, null, false, "fit · 100%", "min(160px, max(160px, var(--view-cap)))"]);
  expect(at(4)).toEqual([960, 4, true, "400%", "min(650px, max(160px, var(--view-cap)))"]);
  expect(at(.5)).toEqual(at(null));
});
test("+ and - go a stop at a time, 0 to fit, and no further than fit or the most", () => {
  const steps = (dir: number, scale: number, fit = .6) => I.zoomStep({ fit, scale }, dir);
  expect([steps(1, .6), steps(1, 2 / 3), steps(1, 1), steps(-1, 1.5), steps(-1, 2 / 3), steps(0, 4), steps(1, 32)]).toEqual([2 / 3, 1, 1.5, 1, .6, .6, 32]);
  expect([I.zoomTo(.6, .6), I.zoomTo(1, .6), I.zoomTo(50, .6)]).toEqual([null, 1, 32]);
});
test("a click goes in to the last zoom, or to a round stop at least twice fit and natural size, and from there back to fit", () => {
  expect([I.zoomClick({ fit: .6, zoom: null }, null), I.zoomClick({ fit: .3, zoom: null }, null), I.zoomClick({ fit: .6, zoom: null }, 3), I.zoomClick({ fit: .6, zoom: null }, .5), I.zoomClick({ fit: .6, zoom: 3 }, 3)]).toEqual([1.5, 1, 3, 1.5, .6]);
});
test("Ctrl and the wheel zoom about half again a notch, however hard it is turned, and the point under the pointer holds still", () => {
  const at = { fit: .5, scale: 1 };
  expect([I.zoomWheel(at, -40, false), I.zoomWheel(at, -400, false), I.zoomWheel(at, -3, true)].map((z) => +z.toFixed(2))).toEqual([1.49, 1.49, 1.49]);
  expect(I.zoomWheel(at, 400, false)).toBeCloseTo(.67, 2);
  expect(I.zoomWheel({ fit: .5, scale: .5 }, 400, false)).toBe(.5);
  const scroll = I.heldAt(400, 50, 4, 6);
  expect((scroll + 50) / 6).toBeCloseTo((400 + 50) / 4);
});
test("the facts name once what both versions share, else old first", () => {
  expect(I.imageFacts(both)).toBe("240×160 · 2 KB");
  expect(I.imageFacts(image(v({ w: 900, h: 60 }), v({ w: 960, h: 60, size: 5 * 1048576 })))).toBe("900×60 → 960×60 · 2 KB → 5 MB");
  expect(I.imageFacts(image(v({ w: undefined!, size: null }), v({ w: undefined!, broken: true })))).toBe("… → ? · unreadable → 2 KB");
  expect([I.sizeChange(image(v({ size: 9 }), v())), I.humanSize(1023), I.humanSize(1.5 * 1048576)]).toEqual(["9 B → 2 KB", "1023 B", "1.5 MB"]);
});
test("a card without lines says what it is", () => {
  expect([I.cardFacts(file("x", { image: undefined!, binary: true })), I.cardFacts(file("x")), I.cardFacts(image(v({ type: "image/svg+xml", w: undefined!, size: null }), v()))])
    .toEqual([["binary file"], ["no textual hunks (mode change or rename only)"], ["old SVG", "new PNG 240×160, 2 KB"]]);
});
test("a version that is not shown says why", () => {
  expect([I.missing(v({ broken: true }), 1), I.missing(v({ size: null }), 1), I.missing(v({ size: 5242881 }), 5242880)]).toEqual(["not shown: these bytes do not decode as PNG",
    "not shown: the source has no readable copy of this version", "not shown: 5,242,881 bytes, over the 5,242,880 an image may bring into the page"]);
});
