// The hub's keys, held on ctrl+alt: what each does, and the card that lists them.
import type { Placed } from "./rail.ts";
import { h, type El } from "./view.ts";

/** A row of the card. A key it names in its acts does that: ctrl+alt and that key, with shift held or not as `shift` says, either where it
 * says nothing. A row with keys of its own the card only lists. A key held down acts once, but one that steps, whose row says it repeats. */
interface Row {
  keys?: string;
  acts?: Record<string, Act>;
  shift?: boolean;
  repeats?: true;
  /** What the card says after the keys. */
  then?: string;
  words: string;
}
export type Act = "armPin" | "enterSections" | "toggleViewPanel" | "startSearch" | "nextUnit" | "previousUnit" | "nextNewUnit" | "toggleAside" | 
  "toggleListed" | "paneLeft" | "paneRight" | "toggleSession" | "toggleQuestions" | "toNewestTurn" | "focusBox" | "jump" | "closePanes" | 
  "toggleMaximize" | "previousTab" | "nextTab" | "toggleDrain" | "scheme" | "closeFocused" | "restoreLast" | "openFocusedInTab" | "turnHours" | 
  "toggleQueue" | "openStarter" | "toggleProfiles" | "toggleBoard" | "toggleLandscape" | "toggleRail";
const ROWS: readonly Row[] = [
  { keys: "ctrl+alt+1…9", words: "the orchestrator with that number on the rail: 1 to 5 the places pinned on top, the rest numbered on down the list" },
  { acts: { p: "armPin" }, then: ", then 1…5", words: "pin the orchestrator you are in to that place on top of the rail, as the pin on its row does; then 0, unpin it" },
  { acts: { e: "enterSections" }, words: "the keyboard to the rail's section headings, at the section you are in: ↑ ↓ (j k) to another, enter or space folds it to its heading and the count of its rows, and back, as a click on it does; esc, back where you were" },
  { acts: { v: "toggleViewPanel" }, words: "the rail's view, the keyboard on it: its order, the sessions at work on top, grouped by host or project, hosts, accounts or projects left out. ← → (h l) to a control, enter or space or its letter toggles it, esc back where you were; again, it folds away" },
  { acts: { f: "startSearch" }, words: 'find a session of any host, ended ones and those the rail does not list too, by its title as fzf would, or by a name it had, its code (k7m4) or an id, whole (hbrd finds "Hub redesign"; a space starts another term; a title holding the word typed comes first); ↑ ↓ pick, enter goes there and keeps the query, esc clears' },
  { acts: { j: "nextUnit", k: "previousUnit" }, repeats: true, words: "the next, previous orchestrator down the rail, past nine too" },
  { acts: { enter: "nextNewUnit" }, words: "next orchestrator with something new" },
  { acts: { d: "toggleAside" }, shift: false, words: "set the orchestrator you are in aside, at the rail's foot and out of the numbers, and close its session; one with something still running is left running unless you press again within a few seconds. It stays aside until you resume, pin or prompt it; again, back, its session resumed where it was closed" },
  { acts: { d: "toggleListed" }, shift: true, words: "take the orchestrator you are in, set aside, off the rail's list, as the icon on its row does; its page and transcript stay, and the search still finds it. Again, back on the list" },
  { acts: { h: "paneLeft", l: "paneRight" }, shift: false, repeats: true, words: "the keyboard to the pane left, right; left of the panes is the session page" },
  { acts: { s: "toggleSession" }, words: "fold the session page's sidebar away, and back" },
  { acts: { q: "toggleQuestions" }, words: "show or fold the questions waiting on you at the session page's top, as q does inside it, from the box too" },
  { acts: { n: "toNewestTurn" }, words: "the session page's newest turn, as n does inside it, from the box too, the keyboard staying there" },
  { acts: { r: "focusBox" }, words: "the input box under the session page, which types into the session's tmux pane; from inside it, its other height: as tall as it is empty, what it holds scrolling inside it, or half the sidebar" },
  { keys: "enter, shift+enter", words: "in the box: send, a new line; a pasted or dropped file goes in as its path" },
  { keys: "enter twice, ctrl+enter", words: "in the box, with answers staged on the session page: the first enter shows them with the box's words below, as they would go, the second sends both, esc goes back; ctrl+enter sends the box's words alone" },
  { acts: { g: "jump" }, words: 'the tmux client you typed in last to the session\'s pane, as "jump" over the box does; again, to its next pane where it runs in several. The terminal\'s window you raise yourself' },
  { acts: { x: "closePanes" }, words: 'close every tmux pane the session runs in, shell and all, as "close" over the box and the ✕ on its row on the rail do; again to confirm. One at work, or with something running in the background, is told what still runs, and killed only by the second press' },
  { acts: { z: "toggleMaximize" }, words: "the focused panel over the whole window, the sidebars out of sight, and back, as a double-click on a panel's tabs does for that panel; with the keyboard in the session page or its box, the session page over the whole window. Moving the keyboard to another pane, ctrl+alt+a or s, or another orchestrator brings everything back" },
  { acts: { u: "previousTab", i: "nextTab" }, shift: false, repeats: true, words: "previous, next tab in the panel" },
  { acts: { u: "toggleDrain" }, shift: true, words: "what each subscription's week goes into, over everything, as a click on its battery on the rail shows it, and how far down the drain may take it; again, away" },
  { acts: { i: "scheme" }, shift: true, words: "the hub's colour scheme, picked on a card at the rail's foot: ← → to another, ↑ ↓ between night, day and the button under them, enter keeps it, esc away. Each kind of page keeps a pick of its own" },
  { keys: "i, I", words: "with the keyboard in no page or field: the hub by day or by night, and the same card" },
  { acts: { w: "closeFocused" }, shift: false, words: "minimize the page (–); the session page still lists it" },
  { keys: "click its line", words: "in the session page's right rail: the page back in its pane, or, for one that refuses to be framed (↗), a browser tab" },
  { keys: "1…9", words: "in the session page: the focused turn's pages, back in their panes" },
  { acts: { w: "restoreLast" }, shift: true, words: "the page minimized last, back in its pane, or as a browser tab for one that refuses to be framed" },
  { keys: "ctrl+alt+ +/-", words: "zoom what holds the keyboard alone: the focused page; the session sidebar while the keyboard is in its page or box; the rail while it is in the rail. The − + at the rail's foot and at the session sidebar's top do the same" },
  { keys: "ctrl+alt+#", words: "its zoom back to 100%, as a click on a sidebar's percentage does; a figure back to fit" },
  { keys: "wheel, drag", words: "zoom, pan a figure" },
  { keys: "double-click", words: "a figure at 100%, and back to fit" },
  { keys: "click an image", words: "in a page, not linked elsewhere: it over the whole tab, zoomed and panned as a figure is; esc closes, p keeps it as a page, o opens it as a browser tab; ctrl+click straight to a browser tab" },
  { acts: { o: "openFocusedInTab" }, words: "the focused page as a browser tab" },
  { keys: "ctrl+alt+0", words: "home: the sessions by project, as the hub's name on the rail and its home entry go to" },
  { acts: { y: "turnHours" }, words: "the agent hours by week as a table, on the homepage, the keyboard on its copy, so enter copies it as text; again, back to the charts" },
  { keys: "super+w", words: "what waits on you over any view, and away again: the few to start now, or the plan on the urgent × important matrix (p swaps them, n has what waits ranked now); hold ctrl for its keys. The home's first entry opens the same in the home" },
  { acts: { c: "openStarter" }, words: "start a session, on the host the form names, in a new window of its tmux session hub, as the + beside the rail's search does; esc folds the form away" },
  { keys: "type, ↑ ↓", words: "in the start form's line: find a project as fzf would, and the next, previous one found (ctrl+j / k too), which is the pick; a word naming a model, effort or mode sets it, a model with the base harness it runs on, @host a host, #profile a profile, m:name another model" },
  { keys: "tab, enter", words: "in the start form's line: take the @ or # completion offered; enter takes the project and goes to the first prompt, ↓ then to the rows" },
  { keys: "a letter, 1…9", words: "in a row of the start form: the option with that letter underlined, or that number; ↑ ↓ to the row above, below, enter to the first prompt, whose ↑ at its start goes back to the rows" },
  { keys: "ctrl+enter", words: "in the start form: start" },
  { acts: { m: "toggleProfiles" }, words: "the profiles the start form offers, hidden ones too, folded open under its profile row, as a click on that row's label does; again, or esc, folds them away" },
  { acts: { b: "toggleBoard" }, words: "board, over everything" },
  { acts: { l: "toggleLandscape" }, shift: true, words: "the landscape of the unfinished work, over everything" },
  { acts: { a: "toggleRail" }, words: "fold the rail" },
  { keys: "ctrl+alt+?", words: "fold this list open and shut; a focused page that lists its own keys adds them at its foot" },
  { keys: "click", words: "link as a panel; another session's session page, that session's unit; a page that refuses to be framed, as a tab; a directory or a file the hub does not serve, its path copied" },
  { keys: "click inline code", words: "its text copied" },
  { keys: "ctrl+click", words: "link as a tab" },
];
export const keyCard = (): El[] => ROWS.flatMap((k) => [
  h("kbd", { textContent: k.keys ?? `ctrl+alt+${k.shift ? "shift+" : ""}${Object.keys(k.acts!).join(" / ")}${k.then ?? ""}` }), h("span", { textContent: k.words })]);

/** The section a page's own keys get, from the <script type="application/json" id="page-keys"> it declares them in. */
export function pageKeys(json: string | null | undefined): El[] {
  let declared: { title: string; keys: { keys: string; does: string }[] } | null = null;
  try { declared = json ? JSON.parse(json) : null; } catch {}
  return !declared ? [] : [h("h3", { textContent: declared.title }),
    ...declared.keys.flatMap((k) => [h("kbd", { textContent: k.keys }), h("span", { textContent: k.does })])];
}

export type Press = Pick<KeyboardEvent, "key" | "code" | "ctrlKey" | "altKey" | "shiftKey" | "metaKey" | "repeat">;
export type KeyDo = { unit: number } | { pin: number } | { home: true } | { act: Act } | { zoom: 1 | -1 | 0 } | { card: true } | { nothing: true };
const MODIFIERS = ["Control", "Alt", "AltGraph", "Shift", "Meta"];

/** What a key does, null where it is not the hub's; whether a pin asked for still waits for its digit; and whether it puts away an image
 * looked at closer, which only the keys that zoom act on. */
export function pressed(e: Press, pinning: boolean): { does: KeyDo | null; pinning: boolean; unlooks: boolean } {
  // the desktop may take it before the browser sees it, and answer it itself
  if (e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "w")
    return { does: e.repeat ? { nothing: true } : { act: "toggleQueue" }, pinning: false, unlooks: true };
  const held = e.ctrlKey && e.altKey, modifier = MODIFIERS.includes(e.key), digit = held && /^Digit\d$/.test(e.code);
  const does = held ? keyOf(e, pinning) : null;
  return { does, pinning: pinning && (modifier || (digit && e.shiftKey)), unlooks: held && !modifier && !(does && "zoom" in does) };
}
function keyOf(e: Press, pinning: boolean): KeyDo | null {
  // Letters by the character typed, not the key's position: on QWERTZ the Z key sits where Y is on US keyboards.
  const letter = /^[a-z]$/i.test(e.key) ? e.key.toLowerCase() : e.code.startsWith("Key") ? e.code.slice(3).toLowerCase() : null;
  const name = letter ?? e.key.toLowerCase();
  if (/^Digit\d$/.test(e.code) && !e.shiftKey) {
    const n = Number(e.code.slice(5));
    return pinning ? { pin: n } : n ? { unit: n } : { home: true };
  }
  const row = ROWS.find((k) => k.acts?.[name] && (k.shift ?? e.shiftKey) === e.shiftKey);
  if (row) return e.repeat && !row.repeats ? { nothing: true } : { act: row.acts![name]! };
  // ? is shift+ß on a German layout, the key US layouts have - on, and ctrl+alt can act as AltGr there and type \
  if (e.key === "?" || (e.shiftKey && e.code === "Minus" && e.key !== "_")) return { card: true };
  // By the character, not the key's position: + and - have keys of their own on a German layout.
  if (e.key === "+" || ["Equal", "NumpadAdd"].includes(e.code)) return { zoom: 1 };
  if (e.key === "-" || ["Minus", "NumpadSubtract"].includes(e.code)) return { zoom: -1 };
  if (e.key === "#") return { zoom: 0 };
  // swallowed: trellis matches its ctrl+alt+z by the key's position, so ctrl+alt+y on a German keyboard would maximize too
  return e.code === "KeyZ" ? { nothing: true } : null;
}

/** The unit with that number on the rail, or what to say where none has it. */
export function numberedAs(units: readonly Pick<Placed, "unit" | "number">[], n: number): { go: string } | { note: string } {
  const u = units.find((x) => x.number === n);
  return u ? { go: u.unit } : { note: n <= 5 ? `nothing is pinned to ${n}` : `nothing on ${n}` };
}
