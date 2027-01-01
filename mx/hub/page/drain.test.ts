import { expect, test } from "bun:test";
import * as Page from "./drain.js";
import { DAY, HOUR } from "./week.js";

// Friday 1 January 2027, 16:00 here, in a week that began on Monday at 08:00
const at = (day: number, hour: number) => new Date(2027, 0, day, hour).getTime() / 1000, NOW = at(1, 16), END = at(4, 8);
type View = Parameters<typeof Page.body>[0];
const budget = (more = {}) => ({ name: "Gemini", shared: false, used: 50, resets_at: END, until: 97, by: null, rate: null, paused: false, own: 0, top: 6, queued: [{ job: "videos", items: 40, points: 80 }], course: [[at(-3, 9), 1], [NOW, 50]], read_at: NOW, error: null, ...more });
const item = (job: string, name: string, when: number, result = true) => ({ at: when, job, item: name, title: `About ${name}`, result });
const went = (more = {}) => ({ since: END - 7 * DAY, before: NOW, course: [[NOW, 50]], used: 50, jobs: [], bins: [], failed: [], items: [item("videos", "a", NOW - HOUR), item("papers", "b", NOW - 2 * HOUR), item("videos", "c", NOW - DAY, false), item("videos", "d", NOW - DAY)], ...more });
const view = (more: Partial<View> = {}): View => ({ budgets: { "agy/gemini": budget() }, id: "agy/gemini", prompt: "", readAs: null, back: 0, went: went(), day: null, job: null, open: null, result: null, menu: null, more: 12, width: 1100, now: NOW, inHub: false, trouble: "", ...more });
/** What a reader meets in it, a line a piece of text. */
const read = (markup: { toString(): string }) => String(markup).replace(/<title>.*?<\/title>/g, "").replace(/<[^>]*>/g, "\n").split("\n").map((l) => l.trim()).filter(Boolean);

test("no title, result or error that came from the web is markup", () => {
  const bad = `<img src=x onerror="alert(1)">`, v = view({ went: went({ items: [{ ...item("videos", "a", NOW), title: bad }], failed: [{ job: "videos", item: "x", title: bad, error: bad, times: 3, aside: true }] }), open: "videos/a", result: bad, prompt: bad, readAs: bad,
    budgets: { "agy/gemini": budget({ error: bad, items: [{ run: "1", job: "videos", title: bad, since: NOW }] }) }, trouble: bad });
  const page = String(Page.head(v)) + Page.batteries(v) + Page.body(v);
  expect(page.match(/&#60;img src=x/g)!.length).toBeGreaterThan(6);
  expect(page).not.toMatch(/<img|onerror="/);
});

test("the items stand under their days, those of a day or of a kind of work picked alone", () => {
  const names = (v: View) => read(Page.body(v)).filter((l) => l.startsWith("About"));
  expect(names(view())).toEqual(["About a", "About b", "About c", "About d"]);
  expect(names(view({ job: "videos" }))).toEqual(["About a", "About c", "About d"]);
  expect(names(view({ job: "videos", day: at(1, 0) }))).toEqual(["About a"]);
  expect(read(Page.body(view({ more: 3 })))).toContain("1 more");
  expect(Page.openable(view({ job: "videos" }))).toEqual(["videos/a", "videos/d"]);
});

test("everybody else's use is yours, and the team's on a subscription others use too", () => {
  const bins = [{ at: NOW - 3 * HOUR, job: null, points: 4 }, { at: NOW - 3 * HOUR, job: "videos", points: 0.3 }];
  expect(read(Page.calendar(view({ went: went({ bins }) })))).toEqual(expect.arrayContaining(["you", "4%", "videos", "&#60;1%"]));
  expect(read(Page.calendar(view({ went: went({ bins }), budgets: { "agy/gemini": budget({ shared: true }) } })))).toContain("the team");
});

test("what waits is drawn ahead in the order it runs, as far as the limit lets it", () => {
  const ahead = (b = {}) => [...String(Page.calendar(view({ budgets: { "agy/gemini": budget(b) } }))).matchAll(/class="next" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"/g)].map(([, x, w]) => [+x!, +x! + +w!]);
  const queued = [{ job: "papers", items: 5, points: 10 }, { job: "videos", items: 90, points: 90 }, { job: "reviews", items: 2, points: 5 }];
  const [papers, videos, ...more] = ahead({ queued });
  expect(more).toEqual([]); // 47 points are left to its limit: ten for the papers, the rest for the videos
  expect(papers![1]).toBeCloseTo(videos![0]!, 1);
  expect((videos![1]! - videos![0]!) / (papers![1]! - papers![0]!)).toBeCloseTo(3.7, 1);
  expect(ahead({ queued, paused: true })).toEqual([]);
});

test("an earlier week is told by its days and what was wasted of it, once that is read, and has nothing to press", () => {
  // The meter went back shortly before the week's end, so its last reading is not what the week ended at.
  const was = view({ back: 1, went: went({ course: [[END - 10 * DAY, 40], [END - 8 * DAY, 88], [END - 7 * DAY - HOUR, 2]], used: 88 }) });
  expect(read(Page.head(was)).join(" ")).toContain("Mon 21 Dec to Mon 28 Dec, 12% wasted");
  expect(read(Page.head({ ...was, went: null })).join(" ")).not.toContain("wasted");
  expect(String(Page.body(was))).not.toMatch(/class="(lever|words|grip)"/);
  expect(read(Page.body(was))).not.toContain("What comes next");
});

test("what did not work stands once for each reason, and can be tried again where it was set aside", () => {
  const failed = ["a", "b", "c", "d"].map((item, i) => ({ job: i < 3 ? "videos" : "papers", item, title: `The ${item}`, error: "it is private", times: 3, aside: i < 2 }));
  const page = Page.body(view({ went: went({ failed: [...failed, { job: "papers", item: null, title: null, error: null, times: 1, aside: false }] }) })), lines = read(page);
  expect(lines.filter((l) => l === "it is private")).toHaveLength(1);
  expect(lines.slice(lines.indexOf("Did not work"))).toEqual(["Did not work", "it is private", "The a", "The b", "The c", "and 1 more", "try again", "No reason given.", "papers"]);
  expect(String(page)).toContain(`data-items="[[&#34;videos&#34;,&#34;a&#34;],[&#34;videos&#34;,&#34;b&#34;]]"`);
});

test("the batteries stand on the page only where no rail has them", () => {
  expect([read(Page.batteries(view())), read(Page.batteries(view({ inHub: true })))]).toEqual([["Gemini"], []]);
});

test("why a site gave nothing is said in words, with what the log has of it at a closer look", () => {
  const curl = (code: number) => `the page did not load: curl: (22) The requested URL returned error: ${code}`;
  const failed = [curl(502), curl(503), curl(429), curl(403), curl(404), "exit 1", "still running after 60 minutes"].map((error, i) => ({ job: "papers", item: `${i}`, title: `Paper ${i}`, error, times: 1, aside: false }));
  const page = Page.body(view({ went: went({ failed }) })), lines = read(page);
  expect(lines.slice(lines.indexOf("Did not work") + 1)).toEqual(["The site did not answer.", "Paper 0", "Paper 1", "The site refused us.", "Paper 2", "Paper 3", "The site no longer has it.", "Paper 4",
    "It stopped and did not say why.", "Paper 5", "still running after 60 minutes", "Paper 6"]);
  expect(String(page)).toContain(`title="${curl(502)}\n${curl(503)}"`);
});
