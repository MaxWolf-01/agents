import { describe, expect, test } from "bun:test";
import * as Week from "./week.js";
import type { Budget } from "./week.js";

const { DAY, HOUR } = Week, BOX = { x0: 1, x1: 411, y0: 5, y1: 73 };
// Wednesday 6 January 2027, 10:00 where the test runs; the week ends on Friday at 16:00.
const at = (day: number, hour: number) => new Date(2027, 0, day, hour).getTime() / 1000;
const NOW = at(6, 10), RESET = at(8, 16);
const budget = (more: Partial<Budget> = {}): Budget => ({ name: "Gemini", used: 40, resets_at: RESET, until: 97, by: null, rate: null, paused: false, own: 0, top: null, queued: [{ job: "videos", items: 900, points: 300 }], read_at: NOW, error: null, ...more });
const off = { until: 0 };
const said = (b: Budget, now = NOW) => Week.says(b, now).map((line) => line.map((s) => s.text).join(""));
const red = (b: Budget, now = NOW) => Week.says(b, now).flat().filter((s) => s.red).map((s) => s.text);

describe("what becomes of a week", () => {
  test("an even pace comes down to its point by its time, and nobody goes on below it", () => {
    for (const by of [null, at(7, 8), RESET + 3 * DAY]) {
      const f = Week.forecast(budget({ by }), NOW);
      expect(f.low).toBeCloseTo(3, 0);
      expect(f.atEnd).toBeCloseTo(3, 0);
      expect(Math.abs(f.stop - Math.min(by ?? RESET, RESET))).toBeLessThan(HOUR);
    }
  });
  test("everybody else goes on after the drain has stopped", () => {
    const f = Week.forecast(budget({ until: 60, by: at(7, 10), own: 0.5 }), NOW);
    expect(f.atEnd).toBeLessThan(40);
    expect(f.atEnd).toBeGreaterThan(40 - 0.5 * 54);
    expect(Week.forecast(budget({ ...off, own: 0.5 }), NOW).atEnd).toBeCloseTo(60 - 0.5 * 54, 5);
  });
  test("held to the line, it waits while the week is ahead of it, then goes along it to its point", () => {
    const passed = (t: number) => 100 * (1 - (RESET - t) / (7 * DAY));
    for (const used of [80, 40]) {
      const f = Week.forecast(budget({ line: true, used, own: 0.1 }), NOW);
      expect(f.ahead.every(([t, u]) => u <= Math.max(passed(t), used + 0.1 * (t - NOW) / HOUR) + 1e-6)).toBe(true);
      expect(f.atEnd).toBeGreaterThan(2);
      expect(f.atEnd).toBeLessThanOrEqual(3);
    }
  });
  test("it goes no faster than the drain can, and stops where its work does", () => {
    expect(Week.forecast(budget({ rate: Week.FAST, top: 2 }), NOW).stop).toBeCloseTo(NOW + 28.5 * HOUR, -4);
    const f = Week.forecast(budget({ queued: [{ job: "videos", items: 9, points: 10 }] }), NOW);
    expect([f.short, Math.round(f.low)]).toEqual([true, 50]);
    expect(Week.forecast(budget({ queued: [{ job: "videos", items: null, points: null }] }), NOW).short).toBe(false);
    expect(Week.forecast(budget({ queued: [] }), NOW).took).toBe(0);
  });
  test("a week whose reset is past, or that nobody has begun, is a full one", () => {
    expect(Week.weekOf(budget(), RESET + HOUR)).toEqual({ start: RESET, end: RESET + 7 * DAY, used: 0 });
    expect(Week.weekOf(budget({ resets_at: null, used: 0 }), NOW).end).toBe(NOW + 7 * DAY);
  });
});

describe("its words", () => {
  test("red is a week that does not come out even, and the word says which way", () => {
    expect(Week.word(budget(), NOW)).toBeNull();
    const fast = budget({ ...off, used: 70, own: 1 });
    expect(Week.word(fast, NOW)).toEqual({ text: "too fast", red: true });
    expect(said(fast)).toEqual(["The drain leaves it alone.", "Used too fast: at this pace it is empty Thu 16:00."]);
    const last = at(7, 16), idle = budget({ ...off, own: 0.5 });
    expect(Week.word(idle, last)).toEqual({ text: "48% wasted", red: true });
    expect(said(idle, last)[1]).toBe("48% will be wasted: nobody is going to use it.");
    expect(red(idle, last)).toEqual(["48% will be wasted:"]);
    expect(Week.word(idle, NOW)).toBeNull();
    expect(said(idle)[1]).toBe("At this pace 33% is left over.");
    expect(said(budget({ queued: [{ job: "videos", items: 9, points: 10 }] }))[1]).toMatch(/^It has work until .+, and 50% is left over\.$/);
    expect(said(budget({ queued: [{ job: "videos", items: 9, points: 10 }] }), last)[1]).toStartWith("50% will be wasted: the drain has work until ");
  });
  test("what the drain may do is said as it was set", () => {
    expect(said(budget())[0]).toBe("The drain may take it down to 3% every week.");
    expect(said(budget({ until: 60, by: at(7, 8), rate: 2.5 }))[0]).toBe("The drain may take it down to 40% by Thu 08:00, at 2.5% an hour.");
    expect(said(budget({ rate: Week.FAST, by: at(6, 18) }))[0]).toBe("The drain may take it down to 3% by 18:00, as fast as it can.");
    expect(said(budget({ until: 30 }))[0]).toBe("The drain leaves it alone below 70%, every week.");
    expect(said(budget({ paused: true }))[0]).toBe("The drain is paused here.");
    expect(said(budget({ by: at(6, 9) }))[0]).toBe("The drain leaves it alone.");
  });
  test("a week that cannot be read says why, and how old it is", () => {
    expect(said(budget({ used: null }))).toEqual(["Nobody has read it yet."]);
    const old = budget({ error: "signed out", read_at: at(5, 9) });
    expect(said(old)).toEqual(["It cannot be read: signed out. This is from Tue 09:00."]);
    expect(Week.word(old, NOW)).toEqual({ text: "not read", red: false });
    expect(Week.word(budget({ error: "one try failed", read_at: NOW - 300 }), NOW)).toBeNull();
  });
  test("a closer look has the time to go, and the five hours where they count", () => {
    expect(Week.closer(budget({ five_hour: { used: 73, resets_at: at(6, 14) } }), NOW)).toBe("60% left for the 2 days 6 h to go. 27% left of the 5 hours that end 14:00.");
    expect(Week.word(budget({ five_hour: { used: 100, resets_at: at(6, 14) } }), NOW)).toEqual({ text: "back 14:00", red: false });
  });
});

describe("the point", () => {
  test("a point let go where it stands changes nothing", () => {
    for (const b of [budget(), budget({ until: 70, by: at(7, 20) })]) {
      const g = Week.grip(b, BOX, NOW)!;
      expect(Week.dragged(b, g.x, g.y, BOX, NOW)).toEqual({ until: b.until, by: b.by });
    }
  });
  test("it goes no higher than the week stands, no lower than empty, and never into the past", () => {
    expect(Week.dragged(budget(), -50, -50, BOX, NOW)).toEqual({ until: 41, by: NOW + 2 * HOUR });
    expect(Week.dragged(budget({ by: at(7, 8) }), 900, 900, BOX, NOW)).toEqual({ until: 100, by: RESET });
  });
  test("the arrows move it a percent and an hour, and shift six", () => {
    const b = budget({ until: 70, by: at(7, 20) });
    expect(Week.nudged(b, "ArrowDown", false, NOW)).toEqual({ until: 71, by: at(7, 20) });
    expect(Week.nudged(b, "ArrowLeft", true, NOW)).toEqual({ until: 70, by: at(7, 14) });
    expect(Week.nudged(budget(), "ArrowLeft", false, NOW)).toEqual({ until: 97, by: RESET - HOUR });
    expect(Week.nudged(b, "x", false, NOW)).toBeNull();
  });
  test("there is none where the drain is off", () => {
    for (const b of [budget(off), budget({ paused: true }), budget({ used: null })]) expect(Week.grip(b, BOX, NOW)).toBeNull();
  });
});

describe("what a press makes of it", () => {
  const does = (b: Budget, change: Week.Change | null) => Week.commands("agy/gemini", b, change!);
  test("a limit is set in words, with the moment in the zone it was picked in", () => {
    const [set] = does(budget(), { until: 50, by: at(7, 8) });
    expect(set!.slice(0, 5)).toEqual(["set", "agy/gemini", "--until", "50", "--by"]);
    expect(set![5]).toMatch(/^2027-01-07T08:00[+-]\d\d:\d\d$/);
    expect(new Date(set![5]!).getTime() / 1000).toBe(at(7, 8));
    expect(set!.at(-1)).toBe("--in-words");
  });
  test("a limit that holds to the line still does once its point is moved or a button is pressed", () => {
    const held = budget({ line: true });
    expect(does(held, { until: 50 })).toEqual([["set", "agy/gemini", "--until", "50", "--line", "--in-words"]]);
    expect(does(held, Week.press(held, "fast", NOW))).toEqual([["set", "agy/gemini", "--until", "97", "--rate", "1000", "--line", "--in-words"]]);
    expect(said(held)[0]).toBe("The drain may take it down to 3% every week, never ahead of the week.");
  });
  test("the three buttons pause, work evenly and work as fast as it can", () => {
    expect(does(budget(), Week.press(budget(), "pause", NOW))).toEqual([["pause", "agy/gemini"]]);
    const paused = budget({ paused: true, until: 60 });
    expect(does(paused, Week.press(paused, "play", NOW))).toEqual([["resume", "agy/gemini"]]);
    expect(does(budget(off), Week.press(budget(off), "play", NOW))).toEqual([["set", "agy/gemini", "--until", "97", "--in-words"]]);
    expect(does(paused, Week.press(paused, "fast", NOW))).toEqual([["set", "agy/gemini", "--until", "60", "--rate", "1000", "--in-words"], ["resume", "agy/gemini"]]);
    const fast = budget({ rate: Week.FAST });
    expect(does(fast, Week.press(fast, "play", NOW))).toEqual([["set", "agy/gemini", "--until", "97", "--in-words"]]);
    expect([budget(), paused, fast, budget(off)].map((b) => Week.paceOf(b, NOW))).toEqual(["play", "pause", "fast", "pause"]);
  });
  test("a word's menu offers what is still possible, and marks what holds", () => {
    expect(Week.choices(budget({ until: 90 }), "until", NOW).map((c) => [c.small, c.on])).toEqual([["50%", false], ["25%", false], ["10%", true], ["3%", false], ["0%", false]]);
    expect(Week.choices(budget({ used: 80 }), "until", NOW).map((c) => c.small)).toEqual(["10%", "3%", "0%"]);
    expect(Week.choices(budget({ used: 100, until: 80 }), "until", NOW).map((c) => [c.label, c.on])).toEqual([["down to 20%", true]]);
    expect(Week.choices(budget(), "by", NOW).map((c) => [c.label, c.on])).toEqual([["by Thu 08:00", false], ["by Fri 08:00", false], ["by Fri 16:00", false], ["every week", true]]);
  });
});

test("words being typed keep what the prompt became under them", () => {
  const was = "Take Gemini down to 3% each week. Videos first.", now = "Take Gemini down to 20% by Thu 7 Jan 08:00. Videos first.";
  expect(Week.carried(was, now, was)).toBe(now);
  expect(Week.carried(was, now, `${was} Then the papers.`)).toBe(`${now} Then the papers.`);
  expect(Week.carried(was, now, `Please: ${was}`)).toBe(`Please: ${now}`);
  expect(Week.carried("", "Leave Gemini alone.", "Videos")).toBe("Leave Gemini alone.\nVideos");
});

test("the caret stays before the letters it stood before, as the prompt changes around it", () => {
  const was = "Videos first. Down to 3%. Then", now = "Videos first. Take Gemini down to 40% each week. Then";
  expect([3, was.length, was.indexOf("Then")].map((at) => Week.caret(was, now, at))).toEqual([3, now.length, now.indexOf("Then")]);
});

describe("the drawings", () => {
  const filled = (b: Budget, now: number, role: string) => Week.battery(b, now).filter((s) => s.fill === role || s.stroke === role);
  const width = (shapes: Week.Shape[]) => shapes.reduce((n, s) => n + s.rect![2], 0);
  test("a battery is as full as the week, and red only where that does not come out even", () => {
    const fill = (b: Budget) => width(filled(b, NOW, "ink").filter((s) => s.opacity === undefined && s.rect![3] > 5));
    expect(fill(budget({ used: 0 }))).toBeCloseTo(2 * fill(budget({ used: 50 })), 5);
    expect(filled(budget(), NOW, "red")).toEqual([]);
    expect(filled(budget({ ...off, used: 70, own: 1 }), NOW, "red").map((s) => s.stroke)).toEqual(["red"]);
    expect(width(filled(budget(off), at(7, 16), "red"))).toBeGreaterThan(0);
  });
  test("under it stand the days still to come", () => {
    const days = (now: number) => Week.battery(budget(), now).filter((s) => s.fill === "ink" && s.opacity === undefined && s.rect![1] > 13).length;
    expect([days(NOW), days(at(8, 15)), days(RESET - 6.5 * DAY)]).toEqual([3, 1, 7]);
  });
  test("the line starts where the week did, and its days are named once each", () => {
    const b = budget({ course: [[RESET - 9 * DAY, 80], [RESET - 7 * DAY + HOUR, 1], [NOW - HOUR, 39]] });
    const drawn = Week.line(b, NOW, 412, BOX), past = drawn.find((s) => s.stroke === "body" && s.opacity === undefined)!.path!;
    expect(past[0]).toEqual([1, 5]);
    expect(past.length).toBe(4);
    expect(drawn.flatMap((s) => s.text ?? [])).toEqual(["Sat", "Sun", "Mon", "Tue", "Wed", "Thu", "Fri"]);
    expect(drawn.filter((s) => s.fill === "today").length).toBe(1);
  });
});
