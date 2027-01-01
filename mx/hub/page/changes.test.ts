import { describe, expect, test } from "bun:test";
import { changes } from "./changes.js";
import { FAST, type Budget } from "./week.js";

const WEEK: Budget = { name: "Gemini", used: 20, resets_at: 2e9, until: 50, by: null, rate: null, paused: false };

/** A page on Gemini and Claude, over a drain that answers each command as the test says. */
function page() {
  const sent: string[] = [], answers: (string | null)[] = [], waiting: ((why: string | null) => void)[] = [], due: (() => void)[] = [];
  const held = changes({
    send: (args) => { sent.push(args.join(" ")); return new Promise((done) => waiting.push(done)); },
    changed: () => {},
    answered: (why) => { answers.push(why); },
    later: (act) => { due.push(act); return () => { due.splice(due.indexOf(act), 1); }; },
  });
  const tick = () => new Promise((done) => setImmediate(done));
  return {
    held, sent, answers,
    until: (id = "gemini") => held.shown(id, WEEK).until,
    says: async (why: string | null = null) => { await tick(); waiting.shift()!(why); await tick(); },
    paused: async () => { for (const act of due.splice(0)) act(); await tick(); },
  };
}

describe("a change", () => {
  test("shows at once, and until the drain's next word holds it", async () => {
    const { held, until, says } = page();
    held.change("gemini", WEEK, { until: 80 });
    expect(until()).toBe(80);
    held.heard(); // of something else, before it was sent
    expect(until()).toBe(80);
    await says();
    expect(until()).toBe(80);
    held.heard();
    expect(until()).toBe(50);
  });

  test("is sent once the one before it has landed, which takes nothing of it back", async () => {
    const { held, sent, until, says } = page();
    held.change("gemini", WEEK, { until: 80 });
    held.change("gemini", WEEK, { rate: FAST });
    await says();
    held.heard();
    expect([until(), held.shown("gemini", WEEK).rate]).toEqual([80, FAST]);
    await says();
    expect(sent).toEqual(["set gemini --until 80 --in-words", `set gemini --until 80 --rate ${FAST} --in-words`]);
  });

  test("the drain refuses is taken back and said, unless another came after it", async () => {
    const { held, answers, until, says } = page();
    held.change("gemini", WEEK, { until: 80 });
    await says("no such budget");
    expect([until(), answers]).toEqual([50, ["no such budget"]]);
    held.change("gemini", WEEK, { until: 80 });
    held.change("gemini", WEEK, { until: 90 });
    await says("busy");
    expect(until()).toBe(90);
  });
});

test("the arrows' presses are sent as one, each budget's for itself", async () => {
  const { held, sent, until, paused, says } = page();
  held.nudge("gemini", WEEK, { until: 51 });
  held.nudge("gemini", WEEK, { until: 52 });
  held.nudge("claude", WEEK, { until: 70 });
  expect([until(), until("claude"), sent]).toEqual([52, 70, []]);
  await paused();
  await says();
  await says();
  expect(sent).toEqual(["set gemini --until 52 --in-words", "set claude --until 70 --in-words"]);
});

describe("the prompt", () => {
  test("typed is kept as the drain's own changes, and stays as sent until it says it back", async () => {
    const { held, says } = page();
    expect(held.field("Videos first.", "")).toEqual({ text: "Videos first.", changed: false });
    expect(held.field("Take Gemini down to 3%. Videos first.", "Videos first. No papers.")).toEqual({ text: "Take Gemini down to 3%. Videos first. No papers.", changed: true });
    held.tell("Papers first.");
    held.heard(); // of something before it
    expect(held.field("Videos first.", "Papers first.")).toEqual({ text: "Papers first.", changed: false });
    await says();
    held.heard();
    expect(held.field("Papers first.", "Papers first.")).toEqual({ text: "Papers first.", changed: false });
  });

  test("the drain could not be told is still there to send", async () => {
    const { held, answers, says } = page();
    held.field("Videos first.", "");
    held.tell("Papers first.");
    await says("no route to host");
    expect([held.field("Videos first.", "Papers first."), answers]).toEqual([{ text: "Papers first.", changed: true }, ["no route to host"]]);
  });
});

describe("a dragged point", () => {
  test("shows where it is and is sent where it is let go", async () => {
    const { held, sent, until, says } = page();
    held.attempt("gemini", { until: 60 });
    held.attempt("gemini", { until: 70 });
    expect([until(), sent]).toEqual([70, []]);
    held.drop(WEEK, true);
    await says();
    expect(sent).toEqual(["set gemini --until 70 --in-words"]);
  });

  test("taken back leaves what stood, also where the drain spoke meanwhile", async () => {
    const { held, until, says } = page();
    held.change("gemini", WEEK, { until: 80 });
    held.attempt("gemini", { until: 60 });
    await says();
    held.heard();
    held.drop(WEEK, false);
    expect(until()).toBe(50);
  });
});
