import { expect, test } from "bun:test";
import { unit } from "./fixtures.ts";
import { keyCard, numberedAs, pageKeys, pressed, type Press } from "./keys.ts";
import { text } from "./view.ts";

const press = (key: string, code: string, over: Partial<Press> = {}): Press => ({ key, code, ctrlKey: true, altKey: true, shiftKey: false, metaKey: false, repeat: false, ...over });
const does = (key: string, code: string, over: Partial<Press> = {}, pinning = false) => pressed(press(key, code, over), pinning).does;
const SHIFT = { shiftKey: true };

test("ctrl+alt+a digit goes to that unit, 0 home; a key without both is the page's", () => {
  expect([does("3", "Digit3"), does("0", "Digit0")]).toEqual([{ unit: 3 }, { home: true }]);
  expect([does("3", "Digit3", { altKey: false }), does("w", "KeyW", { ctrlKey: false }), does("F6", "F6"), does("ArrowUp", "ArrowUp")]).toEqual([null, null, null, null]);
});

test("super+w alone toggles what waits on you, once while it is held", () => {
  const superW = (over: Partial<Press> = {}) => does("w", "KeyW", { ctrlKey: false, altKey: false, metaKey: true, ...over });
  expect([superW(), superW({ repeat: true }), superW({ shiftKey: true }), superW({ ctrlKey: true }), superW({ metaKey: false })])
    .toEqual([{ act: "toggleQueue" }, { nothing: true }, null, null, null]);
});

test("a letter counts by the character typed, on a German keyboard too, and by its key where AltGr types something else", () => {
  expect([does("z", "KeyY"), does("y", "KeyZ"), does("Z", "KeyZ"), does("¿", "KeyW")])
    .toEqual([{ act: "toggleMaximize" }, { act: "turnHours" }, { act: "toggleMaximize" }, { act: "closeFocused" }]);
});

test("shift makes another key of w, d, i, l and u, and of h none", () => {
  expect([does("w", "KeyW"), does("W", "KeyW", SHIFT), does("D", "KeyD", SHIFT), does("I", "KeyI", SHIFT), does("U", "KeyU", SHIFT), does("H", "KeyH", SHIFT), does("L", "KeyL", SHIFT), does("Z", "KeyZ", SHIFT)])
    .toEqual([{ act: "closeFocused" }, { act: "restoreLast" }, { act: "toggleListed" }, { act: "scheme" }, { act: "toggleDrain" }, null, { act: "toggleLandscape" }, { act: "toggleMaximize" }]);
});

test("a key held down steps on where it steps, and else acts once", () => {
  const held = { repeat: true };
  expect([does("j", "KeyJ", held), does("l", "KeyL", held), does("x", "KeyX", held), does("d", "KeyD", held)]).toEqual([{ act: "nextUnit" }, { act: "paneRight" }, { nothing: true }, { nothing: true }]);
});

test("the keys list opens by ? on either keyboard, and the zoom keys are by their character", () => {
  expect([does("?", "Slash", SHIFT), does("\\", "Minus", SHIFT)]).toEqual([{ card: true }, { card: true }]);
  expect([does("_", "Minus", SHIFT), does("-", "Slash"), does("+", "BracketRight"), does("=", "Equal"), does("-", "NumpadSubtract"), does("#", "Backslash")])
    .toEqual([{ zoom: -1 }, { zoom: -1 }, { zoom: 1 }, { zoom: 1 }, { zoom: -1 }, { zoom: 0 }]);
});

test("a pin asked for takes the next digit, 0 unpinning, and any other key lets it go", () => {
  expect(pressed(press("2", "Digit2"), true)).toMatchObject({ does: { pin: 2 }, pinning: false });
  expect(does("0", "Digit0", {}, true)).toEqual({ pin: 0 });
  expect(pressed(press("Control", "ControlLeft"), true).pinning).toBe(true);
  expect(pressed(press("a", "KeyA", { ctrlKey: false, altKey: false }), true).pinning).toBe(false);
});

test("a hub key puts an image looked at away, but one that zooms it", () => {
  const unlooks = (key: string, code: string, over = {}) => pressed(press(key, code, over), false).unlooks;
  expect([unlooks("j", "KeyJ"), unlooks("+", "BracketRight"), unlooks("#", "Backslash"), unlooks("Alt", "AltLeft"), unlooks("j", "KeyJ", { altKey: false })]).toEqual([true, false, false, false, false]);
});

test("the card names every key that does something, and what it does", () => {
  const card = keyCard().map(text), said = (keys: string) => card[card.indexOf(keys) + 1];
  expect(said("ctrl+alt+shift+w")).toStartWith("the page minimized last");
  expect(said("ctrl+alt+j / k")).toStartWith("the next, previous orchestrator");
  expect(said("ctrl+alt+p, then 1…5")).toStartWith("pin the orchestrator");
  expect(card.length % 2).toBe(0);
});

test("a page that declares its keys has them listed under its title, one that declares none or not in JSON nothing", () => {
  expect(pageKeys(JSON.stringify({ title: "Retro", keys: [{ keys: "n", does: "comment" }] })).map((e) => [e.tag, text(e)])).toEqual([["h3", "Retro"], ["kbd", "n"], ["span", "comment"]]);
  expect([pageKeys("{"), pageKeys(null), pageKeys(undefined)]).toEqual([[], [], []]);
});

test("a number none has says whether it is a place to pin to", () => {
  expect([numberedAs([unit("a", { number: 2 })], 2), numberedAs([], 5), numberedAs([], 6)]).toEqual([{ go: "a" }, { note: "nothing is pinned to 5" }, { note: "nothing on 6" }]);
});
