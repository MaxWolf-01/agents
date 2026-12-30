import { expect, test } from "bun:test";
import type { Ask, Judgment, LaterTime, Mark, TrackedItem } from "./contract.ts";
import { all, click, texts, unit } from "./fixtures.ts";
import type { Placed } from "./rail.ts";
import * as Queue from "./queue.ts";
import { inHand, listOf, queueEntry, queueView, shownOf, type Queue as Shown } from "./queueview.ts";
import { h, text } from "./view.ts";

const NOW = 1_800_000_000, HOUR = 3600;
const ask = (handle: string, over: Partial<Ask> = {}): Ask => ({ handle, kind: handle[0] === "A" ? "todo" : "question", written: NOW - 2 * HOUR, headline: `${handle}?`, sig: `${handle} as signed`, detail: "", recap: "", unblocks: "", options: [], links: [], ...over });
const session = (asks: Ask[], over: Partial<Placed> = {}) => unit("s", { title: "The picker", asks, ...over });
const judge = (urgent: number, important: number, over: Partial<Judgment> = {}): Judgment => ({ urgent, important, ...over });
const read = (over: Partial<Shown["read"]> = {}): Shown["read"] => ({ queue: {}, life: { items: [], failed: [] }, tracked: { items: [], failed: [] }, judged: {}, judgedFailed: [], ranking: null, ...over });
const queue = (units: Placed[], r = read(), over: Partial<Shown> = {}): Shown => ({ all: Queue.items(units, r, new Map(), NOW), read: r, view: "next", project: "", hand: null, sent: new Map(), failed: new Map(),
  asked: null, later: null, unfolded: new Set(), current: null, now: NOW, url: (href, host) => `served:${host}:${href}`, ...over });
const drawn = (q: Shown) => h("div", {}, ...queueView(q));
const heads = (q: Shown, inside = "div") => texts(drawn(q), `${inside} ${q.view === "plan" ? "span.q-title" : "h3.q-head"}`);
const key = (k: string, q: Shown, repeat = false) => Queue.queueKey(k, { list: listOf(q), hand: inHand(q)?.id ?? null, view: q.view, later: q.later, repeat });
const id = (handle: string) => `pc\u0000s/${handle}`;
const THREE = [session([ask("Q1"), ask("Q2"), ask("A1")])], JUDGED = read({ judged: { "s/Q1": judge(3, 3), "s/Q2": judge(3, 2), "s/A1": judge(2, 2) } });

// ---- the items, and where each sits

test("the few to start now are the judged ones, the unjudged in the plan alone", () => {
  const r = read({ judged: { "s/Q1": judge(3, 3, { why: "The picker waits on it.", step: "Look at the list." }) } }), q = queue([session([ask("Q1"), ask("A1")])], r);
  expect([heads(q), texts(drawn(q), "p.q-why"), texts(drawn(q), "p.q-step"), texts(drawn(q), "div.q-top p")]).toEqual([["Q1?"], ["The picker waits on it."], ["Look at the list."], ["1 to start now, 1 more in the plan, 1 not ranked yet"]]);
  const plan = { ...q, view: "plan" as const };
  expect([heads(plan, "section[data-drop=0]"), heads(plan, "section.qd-unjudged")]).toEqual([["Q1?"], ["A1?"]]);
});

test("what is graded 2 or 3 is urgent, or important, each quadrant its own", () => {
  const judged = { "s/Q1": judge(2, 2), "s/Q2": judge(1, 3), "s/Q3": judge(3, 1), "s/Q4": judge(1, 1) }, q = queue([session(["Q1", "Q2", "Q3", "Q4"].map((x) => ask(x)))], read({ judged }), { view: "plan" });
  expect([0, 1, 2, 3].map((n) => heads(q, `section[data-drop=${n}]`))).toEqual([["Q1?"], ["Q2?"], ["Q3?"], ["Q4?"]]);
  expect(heads({ ...q, view: "next" })).toEqual(["Q1?", "Q2?", "Q3?"]);
});

test("within a quadrant the higher graded comes first, then the one waiting longest", () => {
  const judged = { "s/Q1": judge(2, 2), "s/Q2": judge(3, 3), "s/Q3": judge(2, 2) }, asks = [ask("Q1", { written: 20 }), ask("Q2", { written: 30 }), ask("Q3", { written: 10 })];
  expect(heads(queue([session(asks)], read({ judged })))).toEqual(["Q2?", "Q3?", "Q1?"]);
});

test("of things graded alike one of your life stands by when it is due, one that nothing dates last", () => {
  const life = (id: string, due?: number) => ({ id, source: "followup", title: id, host: "pc", ...(due && { due }) }), items = [life("some day"), life("tomorrow", NOW + 24 * HOUR), life("overdue", NOW - 3 * HOUR)];
  const q = queue([session([ask("Q1")])], read({ life: { items, failed: [] }, judged: Object.fromEntries(["s/Q1", ...items.map((l) => `life/${l.id}`)].map((x) => [x, judge(3, 3)])) }), { view: "plan" });
  expect(heads(q)).toEqual(["overdue", "Q1?", "tomorrow", "some day"]);
});

test("a peer's item is judged by the judgments this host's hub reads", () => {
  const u = unit("laptop/s", { host: "laptop", asks: [ask("A1")] });
  expect(heads(queue([u], read({ judged: { "s/A1": judge(2, 3) } })))).toEqual(["A1?"]);
});

test("a session that ended, or whose host does not answer, waits on nothing", () => {
  expect(queue([session([ask("Q1")], { state: "ended" }), unit("l", { asks: [ask("Q1")], unreachable: { at: null } })]).all).toEqual([]);
});

test("a mark holds while its item is as it was, and lapses once it changes", () => {
  const [q1, a1] = queue([session([ask("Q1"), ask("A1")])]).all as [Queue.Item, Queue.Item];
  const marks: Record<string, Mark> = { [q1.id]: { sig: q1.sig, act: "let-go" }, [a1.id]: { sig: a1.sig, place: [0, 0] } };
  const at = (units: Placed[]) => queue(units, read({ queue: marks })).all.map((i) => [i.away, i.place]);
  expect(at([session([ask("Q1"), ask("A1")])])).toEqual([[true, null], [false, [0, 0]]]);
  expect(at([session([ask("Q1", { sig: "asked anew" }), ask("A1", { sig: "all of them" })])])).toEqual([[false, null], [false, null]]);
});

test("a mark sent is laid over the hub's until it answers with every one it keeps", () => {
  const i = queue(THREE, JUDGED).all[0]!, sent = Queue.marked(i, { sig: "as it was", place: [0, 0] }, "let-go", {}, NOW);
  expect(sent).toEqual({ sig: i.sig, at: NOW, act: "let-go" });
  expect(Queue.items(THREE, read(), new Map([[i.id, { mark: sent, answered: null }]]), NOW).map((x) => x.away)).toEqual([true, false, false]);
  expect(Queue.answered({ "pc\u0000old": {}, "laptop\u0000kept": {} }, "pc", { new: { at: 1 } })).toEqual({ "laptop\u0000kept": {}, "pc\u0000new": { at: 1 } });
});

const sent = (mark: Mark, answered: number | null = null): Queue.Marking => ({ mark, answered });
test("an item marked again before its first mark is answered keeps the second, answered or refused", () => {
  const i = queue(THREE, JUDGED).all[0]!, other = sent({ sig: "o" }), first = sent(Queue.marked(i, undefined, "let-go", {}, NOW)), second = sent(Queue.marked(i, first.mark, "take-back", {}, NOW));
  const both = new Map([[i.id, second], ["other", other]]), kept = sent({ sig: i.sig, at: NOW + 1 }, 500);
  expect([Queue.settled(both, i.id, first, kept), Queue.settled(both, i.id, first, null)]).toEqual([both, both]);
  expect([Queue.settled(both, i.id, second, kept).get(i.id), Queue.settled(both, i.id, second, null)]).toEqual([kept, new Map([["other", other]])]);
});

test("a mark stays over a read that began before its answer, which still holds the one it replaced, until one that began after", () => {
  const let_go: Mark = { sig: "Q1 as signed", at: NOW, act: "let-go" }, stale = read({ queue: { [id("Q1")]: let_go } }), back = new Map([[id("Q1"), sent({ sig: "Q1 as signed", at: NOW + 1 }, 500)]]);
  const away = (started: number, host = "pc") => Queue.items(THREE, stale, Queue.stillMarking(back, host, started), NOW)[0]!.away;
  expect([away(499), away(501), away(501, "laptop")]).toEqual([false, true, false]);
  const unanswered = new Map([[id("Q1"), sent({ sig: "Q1 as signed" })]]);
  expect(Queue.stillMarking(unanswered, "pc", 501)).toEqual(unanswered);
});

test("an act ends the one before it, a place outlasts them all, and a place ends none", () => {
  const i = queue(THREE, JUDGED).all[0]!, was: Mark = { sig: i.sig, at: 1, act: "later", until: NOW + HOUR, place: [0, 0] }, on = (...[act, more = {}]: [Parameters<typeof Queue.marked>[2], Queue.More?]) => Queue.marked(i, was, act, more, NOW);
  const left = { sig: i.sig, at: NOW, place: [0, 0] };
  expect([on("done", { word: "all of it" }), on("take-back"), on("later", { until: NOW + 9, past_deadline: true }), on("place", { place: [1, 1] })])
    .toEqual([{ ...left, act: "done", word: "all of it" }, left, { ...left, act: "later", until: NOW + 9 }, { ...was, at: NOW, place: [1, 1] }] as Mark[]);
});

test("the skipped stand at the foot, of their quadrant and of the few to start now, the one skipped first before the others", () => {
  const judged = { "s/Q1": judge(3, 3), "s/Q2": judge(3, 3), "s/Q3": judge(3, 3), "s/Q4": judge(1, 3) }, asks = ["Q1", "Q2", "Q3", "Q4"].map((x, n) => ask(x, { written: n + 1 }));
  const skipped = (at: number): Mark => ({ sig: "", act: "skip", until: at }), marks = { [id("Q1")]: { ...skipped(NOW + 90), sig: "Q1 as signed" }, [id("Q2")]: { ...skipped(NOW + 60), sig: "Q2 as signed" } };
  const at = (now: number) => ({ ...queue([session(asks)], read({ judged, queue: marks })), all: Queue.items([session(asks)], read({ judged, queue: marks }), new Map(), now) });
  expect([heads(at(NOW)), heads({ ...at(NOW), view: "plan" }, "section[data-drop=0]"), heads(at(NOW + 61))]).toEqual([["Q3?", "Q4?", "Q2?"], ["Q3?", "Q2?", "Q1?"], ["Q2?", "Q3?", "Q4?"]]);
  const just = Queue.marked(at(NOW).all[2]!, undefined, "skip", {}, NOW); // sent, and not answered yet: behind those the hub has skipped
  expect(Queue.waiting(Queue.items([session(asks)], read({ judged, queue: marks }), new Map([[id("Q3"), sent(just)]]), NOW), "").map((i) => i.handle)).toEqual(["Q2", "Q1", "Q3", "Q4"]);
});

test("an item put off is back at its time", () => {
  const later = (now: number) => Queue.items(THREE, read({ queue: { [id("Q1")]: { sig: "Q1 as signed", act: "later", until: NOW + 60 } } }), new Map(), now)[0]!.away;
  expect([later(NOW), later(NOW + 60)]).toEqual([true, false]);
});

test("a host whose hub signs nothing yet lists its items, and what this tab does to one holds", () => {
  const { sig, ...unsigned } = ask("Q1"), q = queue([session([unsigned as Ask])], JUDGED);
  expect([heads(q), Queue.marked(q.all[0]!, undefined, "let-go", {}, NOW).act]).toEqual([["Q1?"], "let-go"]);
});

test("a source of life items that cannot be read says since when its items are, by the date once that is a week ago", () => {
  const says = (read: { read?: number | null }) => texts(drawn(queue(THREE, { ...JUDGED, life: { items: [], failed: [{ source: "followup", why: "timed out", ...read }] } })), "p.bad")[0];
  expect(says({ read: NOW - 60 })).toBe("Jarvis cannot be read now: its items are from 07:59");
  expect(says({ read: NOW - 9 * 24 * HOUR })).toMatch(/ from .*\b6\b/);
  expect([says({ read: null }), says({})]).toEqual(Array(2).fill("lifelog listed nothing from Jarvis"));
});

test("a session whose hub names no questions has none", () => {
  const { asks, ...older } = session([]);
  expect(queue([older as Placed]).all).toEqual([]);
});

test("an appointment shows at its time, apart from the items, and a life item no judgment grades is not among the few to start now", () => {
  const life = { items: [{ id: "c", source: "primary", title: "Dentist", detail: "Main St", at: NOW + 3 * HOUR, host: "pc" }, { id: "past", source: "primary", title: "Gone", at: NOW - HOUR, host: "pc" },
    { id: "f", source: "followup", title: "Reply <now>", due: NOW - 2 * HOUR, host: "pc" }], failed: [{ source: "moodle", why: "no login" }] };
  const q = queue(THREE, { ...JUDGED, life });
  expect([texts(drawn(q), "span.q-appt span"), heads(q), texts(drawn(q), "p.bad")]).toEqual([["Dentist"], ["Q1?", "Q2?", "A1?"], ["lifelog listed nothing from Moodle"]]);
  const plan = drawn({ ...q, view: "plan" }), row = all(plan, "section.qd-unjudged div.q-drow")[0]!;
  expect(texts(row, "span.q-title").concat(texts(row, "span.q-meta"))).toEqual(["Reply <now>", "Jarvis · overdue 2 h"]);
});

// ---- what the trackers hold

const tracked = (id: string, over: Partial<TrackedItem & { host: string }> = {}) => ({ id, kind: id.split("/")[0] as TrackedItem["kind"], of: "alpha", title: id.split(":")[1]!, detail: "", says: "proposed, priority 2", options: [], asks: [], unblocks: "",
  links: [{ text: "its file", href: `file:///${id}` }], sig: id, host: "pc", ...over });
const RETRY = "ticket/alpha:retry", BLUE = "finding/alpha:F9";
const holding = (items: ReturnType<typeof tracked>[], over: Partial<Shown["read"]> = {}) => read({ tracked: { items, failed: [] }, ...over });
const folds = (q: Shown) => texts(drawn(q), "details[data-fold=left] summary").map((said) => said.replace(/o O$/, ""));

test("a ticket the last ranking left on the list is an item of it, its words as text, with no act that needs a session", () => {
  const q = queue([], holding([tracked(RETRY, { title: "A <b> tag", detail: "Lost & <found>.", options: ["(a) <yes>"] })], { judged: { [RETRY]: judge(2, 2, { why: "You asked for it." }) } })), d = drawn(q), i = `pc\u0000${RETRY}`;
  expect([heads(q), texts(d, "p.q"), texts(d, "p.q-detail"), texts(d, "div.q-recap"), all(d, "span.mark")[0]!.props.dataset])
    .toEqual([["A <b> tag"], ["1 to start now", "alpha · ticket · proposed, priority 2"], ["Lost & <found>."], ["(a) <yes>"], { life: "ticket" }]);
  expect([texts(d, "div.q-acts button.q-btn"), texts(d, "p.q-said"), all(d, "slot").map((s) => s.props.dataset)]).toEqual([["doned", "skips", "laterl", "let gox"], [], [{ field: i }]]);
  expect([Queue.entered(q.all[0]!), key("g", q), key("d", q)]).toEqual([{ done: i }, "nothing", { done: i }]);
});

test("what the ranking left out is folded under the list, the highest first, with why, its file and a way onto the list, and what nothing ranked is counted alone", () => {
  const items = ["ticket/alpha:low", BLUE, RETRY, "ticket/alpha:new"].map((x) => tracked(x));
  const q = queue(THREE, holding(items, { judged: { ...JUDGED.judged, "ticket/alpha:low": judge(0, 1, { left: true }), [BLUE]: judge(1, 2, { left: true, why: "Nothing waits on it." }), [RETRY]: judge(3, 3) } }));
  for (const view of ["next", "plan"] as const) {
    const d = drawn({ ...q, view, unfolded: new Set(view === "plan" ? ["left"] : []) });
    expect([texts(d, "details summary"), all(d, "details")[0]!.props.open, texts(d, "div.q-gone a"), texts(d, "div.q-gone span.q-why"), all(d, "div.q-gone a")[0]!.props.href, click(d, "div.q-gone button")])
      .toEqual([["2 left out, 1 more not ranked yeto O"], view === "plan", ["F9", "low"], ["Nothing waits on it."], `served:pc:file:///${BLUE}`, { place: `pc\u0000${BLUE}`, quadrant: 1 }]);
  }
  expect([heads({ ...q, view: "plan" }), queueEntry(q, false).map(text)[0]]).toEqual([["Q1?", "retry", "Q2?", "A1?"], "waiting on you3 now · 4"]);
});

test("what is graded most important stands though the judgments leave it out, and so does what you placed", () => {
  const judged = { [RETRY]: judge(0, 3, { left: true }), [BLUE]: judge(0, 1, { left: true }) }, items = [tracked(RETRY), tracked(BLUE)];
  const q = queue([], holding(items, { judged })), placed = queue([], holding(items, { judged, queue: { [`pc\u0000${BLUE}`]: { sig: BLUE, place: [0, 1] } } }));
  expect([heads(q), folds(q), heads(placed), folds(placed)]).toEqual([["retry"], ["1 left out"], ["retry", "F9"], []]);
});

test("a tracker two hosts read gives each thing once, as the host has it that keeps your mark, and none whose every question a session asks", () => {
  const of = (host: string) => [tracked(RETRY, { host }), tracked("ticket/alpha:asked", { host, asks: ["Q1"] }), tracked("ticket/alpha:half", { host, asks: ["Q1", "Q7"] })];
  const got = (queue_: Record<string, Mark>) => queue(THREE, holding([...of("pc"), ...of("laptop")], { queue: queue_ })).all.filter((i) => i.tracked).map((i) => i.id.replace("\u0000", " "));
  expect([got({}), got({ [`laptop\u0000${RETRY}`]: { sig: RETRY, act: "skip", until: NOW + 9 } })]).toEqual([[`pc ${RETRY}`, "pc ticket/alpha:half"], [`laptop ${RETRY}`, "pc ticket/alpha:half"]]);
});

test("your word on what a tracker holds is said to be carried out by the next ranking", () => {
  const q = queue([], holding([tracked(RETRY)], { queue: { [`pc\u0000${RETRY}`]: { sig: RETRY, act: "done", word: "build it", at: 5 } } }));
  expect([texts(drawn(q), "details[data-fold=away] span.q"), folds(q)]).toEqual([[" done, build it; the next ranking carries it out"], []]);
});

test("a tracker that cannot be read now says since when its items are", () => {
  const failed = [{ source: "the tracker of alpha", why: "timed out", ids: ["ticket/alpha:"], read: NOW - 60 }, { source: "the tracker of gamma", why: "timed out", ids: ["ticket/gamma:"], read: null }];
  expect(texts(drawn(queue(THREE, { ...JUDGED, tracked: { items: [], failed } })), "p.bad")).toEqual(["the tracker of alpha cannot be read now: its items are from 07:59", "not read: the tracker of gamma"]);
});

test("a tracker that could not be read is named, and a project that holds only what is left out is none to pick", () => {
  const q = queue(THREE, { ...holding([tracked(BLUE, { of: "beta" })]), tracked: { items: [tracked(BLUE, { of: "beta" })], failed: [{ source: "gamma", why: "no such file" }] } }, { view: "plan" });
  expect([texts(drawn(q), "p.bad"), all(drawn(q), "button.q-pill"), heads({ ...q, project: "beta" }).length]).toEqual([["not read: gamma"], [], 3]);
  expect(shownOf(q) === shownOf({ ...q, read: { ...q.read, tracked: { ...q.read.tracked, failed: [] } } })).toBe(false);
});

// ---- the item in hand

test("the item in hand shows its recap and what it leans on, linked where the hub serves it", () => {
  const q1 = ask("Q1", { recap: "<p>One voice &amp; no more.</p>", links: [{ text: "the layouts", href: "agent/x.html" }], options: [{ letter: "a", text: "A list" }, { letter: "b", text: "A grid" }] });
  const d = drawn(queue([session([q1])], JUDGED));
  expect([texts(d, "div.q-recap"), all(d, "div.q-links a")[0]!.props.href, click(d, "button.q-opt", "A grid")]).toEqual([["One voice & no more."], "served:pc:agent/x.html", { option: id("Q1"), letter: "b" }]);
});

test("the item in hand marks the option its session would take, with why under the options", () => {
  const q1 = ask("Q1", { options: [{ letter: "a", text: "A list", pick: true }, { letter: "b", text: "A grid" }], pick: "<p>I would take a: it <em>scans</em>.</p>" });
  const d = drawn(queue([session([q1])], JUDGED));
  expect([texts(d, "button.q-opt").map((t) => t.includes("my pick")), texts(d, "div.q-would")]).toEqual([[true, false], ["I would take a: it scans."]]);
});

test("a session at work takes no answer, and says so, its field there for a word on what is done", () => {
  const of = (state: string) => { const q = queue([session([ask("Q1")], { state })], JUDGED), d = drawn(q); return [all(d, "slot").map((s) => s.props.dataset), all(d, "button.solid").length, texts(d, "p.q-said"), Queue.entered(q.all[0]!)]; };
  expect(of("idle")).toEqual([[{ field: id("Q1") }, { files: id("Q1") }], 1, [], { send: id("Q1") }]);
  expect(of("busy")).toEqual([[{ field: id("Q1") }], 0, ["The session is at work: it takes an answer once its turn ends."], null]);
});

test("what was sent and what the hub refused is said on the item", () => {
  const q = queue(THREE, JUDGED, { sent: new Map([[id("Q1"), { at: NOW - 5, text: "Q1: b" }]]), failed: new Map([[id("Q1"), Queue.refusedWords("later", "the pane is gone")]]) });
  expect(texts(drawn(q), "p.q-said")).toEqual(["sent just now: Q1: b", "not put off: the pane is gone"]);
});

// ---- the keys

test("j and k move along the list and stop at its ends", () => {
  const at = (hand: string | null) => queue(THREE, JUDGED, { hand });
  expect([key("j", at(null)), key("ArrowDown", at(id("A1"))), key("k", at(id("Q2"))), key("k", at(null))]).toEqual([{ hand: id("Q2") }, { hand: id("A1") }, { hand: id("Q1") }, { hand: id("Q1") }]);
});

test("a key does of the item in hand what its button does", () => {
  const q = queue([session([ask("A1", { options: [{ letter: "b", text: "B" }] })])], JUDGED);
  expect(["Enter", "g", "v", "x", "r", "d", "s", "l", "4", "0", "b"].map((k) => key(k, q))).toEqual([{ enter: id("A1") }, { pane: id("A1") }, { open: id("A1") }, { letGo: id("A1") }, { field: id("A1") }, { done: id("A1") }, { skip: id("A1") }, { later: id("A1") },
    { place: id("A1"), quadrant: 3 }, { place: id("A1"), quadrant: null }, { option: id("A1"), letter: "b" }]);
  const d = drawn(q);
  expect(["send", "upload", "done", "skip", "later", "switch in", "pane", "let go"].map((b) => click(d, "button.q-btn", b))).toEqual([{ send: id("A1") }, { upload: id("A1") }, { done: id("A1") }, { skip: id("A1") }, { later: id("A1") }, { enter: id("A1") }, { pane: id("A1") }, { letGo: id("A1") }]);
});

test("o and O unfold and fold what is off the list, and answer nothing", () => {
  const q = queue(THREE, JUDGED);
  expect([key("o", q), key("O", q), key("o", queue([])), key("o", q, true)]).toEqual([{ unfold: true }, { unfold: false }, { unfold: true }, "nothing"]);
});

test("an option lettered d is picked by d, which then never says done, nor while the session is at work", () => {
  const four = ["a", "b", "c", "d"].map((letter) => ({ letter, text: letter }));
  const [free, busy] = [session([ask("A1", { options: four })]), session([ask("A1", { options: four })], { state: "working" })].map((s) => queue([s], JUDGED));
  expect([key("d", free!), key("d", busy!)]).toEqual([{ option: id("A1"), letter: "d" }, "nothing"]);
  expect(texts(drawn(free!), "button.q-btn").filter((b) => b.startsWith("done"))).toEqual(["done"]);
});

test("d is nothing where a ticket's question shows an option (d) in its words, and done on any other ticket", () => {
  const of = (more: string) => queue([], holding([tracked(RETRY, { options: [`(D1) Tell him? (a) yes (b) no (c) later${more}`] })], { judged: { [RETRY]: judge(2, 2) } }));
  expect([key("d", of(" (d) never")), key("d", of(""))]).toEqual(["nothing", { done: `pc\u0000${RETRY}` }]);
  expect(texts(drawn(of(" (d) never")), "button.q-btn").filter((b) => b.startsWith("done"))).toEqual(["done"]);
});

test("p swaps the few to start now and the plan, n has what waits ranked and u takes the last act back, on an empty list too", () => {
  const none = queue([]);
  expect([key("p", none), key("p", { ...none, view: "plan" }), key("n", none), key("u", none), key("x", none), key("z", none)]).toEqual([{ view: "plan" }, { view: "next" }, { rank: true }, { back: null }, "nothing", null]);
});

test("a key held down moves on and lets nothing go", () => {
  const q = queue(THREE, JUDGED);
  expect([key("j", q, true), key("x", q, true), key("d", q, true), key("5", { ...q, later: TIMES }, true)]).toEqual([{ hand: id("Q2") }, "nothing", "nothing", "nothing"]);
});

test("a life item is done with the word in its field, and has no pane and takes no file", () => {
  const life = { items: [{ id: "f", source: "followup", title: "Reply", host: "pc" }], failed: [] };
  const only = queue([], read({ life, judged: { "life/f": judge(3, 3) } })), f = "pc\u0000life/f";
  expect([key("d", only), Queue.entered(only.all[0]!), key("g", only), all(drawn(only), "button.solid"), all(drawn(only), "slot").map((s) => s.props.dataset)]).toEqual([{ done: f }, { done: f }, "nothing", [], [{ field: f }]]);
});

test("once one is answered or acted on the one after it is in hand, after the last the one before", () => {
  const list = queue(THREE, JUDGED).all;
  expect([Queue.after(list, id("Q1")), Queue.after(list, id("A1")), Queue.after(list.slice(0, 1), id("Q1"))]).toEqual([id("Q2"), id("Q2"), null]);
});

test("the act taken back is this tab's last, or the newest kept once a reload forgot it, a skip too", () => {
  const all = queue(THREE, { ...JUDGED, queue: { [id("Q1")]: { sig: "Q1 as signed", act: "let-go", at: 5 }, [id("Q2")]: { sig: "Q2 as signed", act: "skip", until: NOW + 9, at: 9 }, [id("A1")]: { sig: "A1 as signed", place: [0, 0], at: 11 } } }).all;
  expect([Queue.lastActed(all, id("Q1")), Queue.lastActed(all, null), Queue.lastActed(all, id("A1")), Queue.lastActed(queue(THREE).all, null)].map((i) => i?.handle)).toEqual(["Q1", "Q2", "Q2", undefined]);
});

test("the word on what is done is what the field holds, without the handle an option put there", () => {
  const i = queue(THREE).all[0]!;
  expect(["", " all of it \n", "Q1: b, the second", "Q2: b"].map((draft) => Queue.wordOf(i, draft))).toEqual(["", "all of it", "b, the second", "Q2: b"]);
});

test("work that was set aside is in the list with the commands that go on with it, and marked done it is said to be set aside still", () => {
  const life = { items: [{ id: "unfinished:max@pc/job:a", source: "unfinished", title: "job:a", detail: "exit 1 <x>. This unfinished work was set aside on pc, where `unfinished resume job:a` takes it up, `unfinished end job:a` ends it.", due: null, sig: "s", host: "pc" }], failed: [{ source: "unfinished", of: "w@lamp", why: "damaged" }] };
  const over = { life, judged: { "life/unfinished:max@pc/job:a": judge(3, 3) } }, d = drawn(queue([], read(over)));
  expect([texts(d, "h3.q-head"), all(d, "p.q-detail")[0]!.props.innerHTML, texts(d, "p.bad"), all(d, "button.q-btn").filter((b) => text(b).includes("done"))[0]!.props.title]).toEqual([["job:a"],
    "exit 1 &lt;x&gt;. This unfinished work was set aside on pc, where <code>unfinished resume job:a</code> takes it up, <code>unfinished end job:a</code> ends it.", ["the unfinished work set aside by w@lamp could not be read"], "off the list, what the field holds kept as a word on it; it is still set aside"]);
  const done = queue([], read({ ...over, queue: { "pc\u0000life/unfinished:max@pc/job:a": { sig: "s", act: "done", at: 1 } } }));
  expect(texts(drawn(done), "div.q-gone span.q")).toEqual([" done; still set aside"]);
});

test("work set aside that two of your machines tell of is there once, as the one has it that keeps a mark made on it as it stands", () => {
  const twin = (host: string) => ({ id: "unfinished:w@worker/job:a", source: "unfinished", title: "job:a", due: null, sig: "s", host });
  const hosts = (marks: Record<string, string>) => queue([], read({ life: { items: [twin("pc"), twin("laptop")], failed: [] },
    queue: Object.fromEntries(Object.entries(marks).map(([host, sig]) => [`${host}\u0000life/unfinished:w@worker/job:a`, { sig, act: "done", at: 1 }])) })).all.map((i) => [i.host, i.act]);
  expect([hosts({}), hosts({ laptop: "s" }), hosts({ pc: "s" }), hosts({ laptop: "older" })]).toEqual([[["pc", undefined]], [["laptop", "done"]], [["pc", "done"]], [["pc", undefined]]]);
});

test("what is off the list is counted by its act in either view, the next to come back first, each with why it is off and its way back", () => {
  const life = { items: [{ id: "f", source: "followup", title: "Rent", sig: "f", host: "pc" }], failed: [] };
  const marks: Record<string, Mark> = { [id("Q1")]: { sig: "Q1 as signed", act: "done", word: "sent", at: 5 }, [id("Q2")]: { sig: "Q2 as signed", act: "let-go", at: 9 }, [id("A1")]: { sig: "A1 as signed", act: "later", until: NOW + 25 * HOUR, at: 1 }, "pc\u0000life/f": { sig: "f", act: "done", at: 2 } };
  const q = queue(THREE, { ...JUDGED, life, queue: marks });
  for (const view of ["next", "plan"] as const) {
    const d = drawn({ ...q, view, unfolded: new Set(view === "plan" ? ["away"] : []) });
    expect([texts(d, "details.q-away summary"), texts(d, "div.q-gone span.q"), click(d, "div.q-gone button"), all(d, "details.q-away")[0]!.props.open])
      .toEqual([["1 put off, 2 done, 1 let goo O"], [" until Sat 09:00", " let go", " done, sent", " done; still pending in lifelog"], { back: id("A1") }, view === "plan"]);
  }
  expect(all(drawn(queue(THREE)), "details.q-away")).toEqual([]);
});

// ---- putting off

// It is Friday 15 January 2027, 08:00.
const at = (name: string, until: number | null): LaterTime => ({ name, until });
const NAMED = [at("an hour", NOW + HOUR), at("tonight", NOW + 12 * HOUR), at("tomorrow", NOW + 25 * HOUR), at("three days", NOW + 73 * HOUR), at("a week", NOW + 169 * HOUR)];
const TIMES: Queue.Later = { id: id("Q1"), times: NAMED, other: false, late: null };
const rent = (due: number, over: Partial<Queue.Later> = {}) => queue([], read({ life: { items: [{ id: "f", source: "followup", title: "Rent", due, sig: "f", host: "pc" }], failed: [] }, judged: { "life/f": judge(3, 3) } }), { later: { ...TIMES, id: "pc\u0000life/f", ...over } });

test("the five times stand in the place of the buttons, tomorrow marked, each doing what its number does", () => {
  const q = queue(THREE, JUDGED, { later: TIMES }), d = drawn(q);
  expect([all(d, "button.q-stop").map(text), texts(d, "button.likely span kbd"), all(d, "button.solid")]).toEqual([["11 hour09:00", "2tonight20:00", "3tomorrowl09:00", "43 daysMon", "5a weekJan 22"], ["l"], []]);
  expect([click(d, "button.q-stop", "tonight"), key("2", q), key("l", q), key("Enter", q)]).toEqual([{ putOff: id("Q1"), until: NOW + 12 * HOUR }, { putOffTo: id("Q1"), stop: 1 }, { putOffTo: id("Q1"), stop: null }, { putOffTo: id("Q1"), stop: null }]);
  expect([key("t", q), key("Escape", q), key("j", q)]).toEqual([{ otherTime: id("Q1") }, { closeLater: id("Q1") }, { hand: id("Q2") }]);
  expect([all(d, "slot[data-when=" + id("Q1") + "]").length, all(drawn({ ...q, later: { ...TIMES, other: true } }), "slot[data-when=" + id("Q1") + "]").length]).toEqual([0, 1]);
});

test("with another item in hand the times' keys are the list's again", () => {
  const q = queue(THREE, JUDGED, { later: TIMES, hand: id("Q2") });
  expect([key("Escape", q), key("l", q), key("2", q), all(drawn(q), "button.q-stop")]).toEqual([null, { later: id("Q2") }, { place: id("Q2"), quadrant: 1 }, []]);
});

test("a tonight that has begun cannot be picked", () => {
  const d = drawn(queue(THREE, JUDGED, { later: { ...TIMES, times: NAMED.map((t) => (t.name === "tonight" ? { ...t, until: null } : t)) } }));
  expect([all(d, "button.q-stop").map((b) => b.props.disabled), text(all(d, "button.q-stop")[1]!)]).toEqual([[false, true, false, false, false], "2tonightnow"]);
});

test("the time marked is tomorrow, or the nearest before it that the deadline leaves", () => {
  const marked = (due: number) => texts(drawn(rent(due)), "button.likely span").map((s) => s.replace(/l$/, ""));
  expect([marked(NOW + 48 * HOUR), marked(NOW + 20 * HOUR), marked(NOW + 5 * HOUR), marked(NOW - HOUR)]).toEqual([["tomorrow"], ["tonight"], ["1 hour"], ["tomorrow"]]);
});

test("a time past the deadline is shown as that, said before it is taken, and taken when asked for again", () => {
  const due = NOW + 48 * HOUR, q = rent(due), i = q.all[0]!, week = NOW + 169 * HOUR;
  expect([texts(drawn(q), "button.late small"), texts(drawn(q), "p.bad")]).toEqual([["too late", "too late"], []]);
  const said = Queue.putOff(i, week, null, NOW), warned = rent(due, { late: week });
  expect([said, texts(drawn(warned), "p.bad"), key("Enter", warned), click(drawn(warned), "p.bad button")])
    .toEqual([{ late: week }, ["Fri, Jan 22 09:00 is after its deadline, Sun 08:00. put off all the sameenter"], { putOff: i.id, until: week }, { putOff: i.id, until: week }]);
  expect([Queue.putOff(i, week, week, NOW), Queue.putOff(i, week, week - 60, NOW), Queue.putOff(i, NOW + HOUR, null, NOW)]).toEqual([{ send: { until: week, past_deadline: true } }, { late: week }, { send: { until: NOW + HOUR } }]);
  expect(Queue.putOff(rent(NOW - HOUR).all[0]!, week, null, NOW)).toEqual({ send: { until: week } }); // overdue already
});

// ---- around it

test("the plan shows one project alone, where several wait", () => {
  const units = [session([ask("Q1")]), unit("t", { project: "beta", asks: [ask("Q2")] })], q = queue(units, read(), { view: "plan" });
  expect([texts(drawn(q), "button.q-pill"), click(drawn(q), "button.q-pill", "beta")]).toEqual([["alpha 1", "beta 1"], { project: "beta" }]);
  expect([heads({ ...q, project: "beta" }), click(drawn({ ...q, project: "beta" }), "button.on"), all(drawn(queue(THREE, read(), { view: "plan" })), "button.q-pill")]).toEqual([["Q2?"], { project: "" }, []]);
});

test("a project picked holds either view to what is its, until nothing of it waits", () => {
  const units = [session([ask("Q1")]), unit("t", { project: "beta", asks: [ask("Q2")] })], judged = { "s/Q1": judge(3, 3), "t/Q2": judge(3, 3) }, q = queue(units, read({ judged }), { project: "beta" });
  expect([heads(q), heads({ ...q, view: "plan" }), texts(drawn(q), "button.on"), queueEntry(q, false).map(text)[0]]).toEqual([["Q2?"], ["Q2?"], ["beta 1"], "waiting on you1 now · 1"]);
  const gone = queue([...units.slice(0, 1), unit("g", { project: "gamma", asks: [ask("Q3")] })], read({ judged }), { project: "beta" });
  expect([heads(gone), texts(drawn(gone), "button.on"), heads({ ...gone, view: "plan" }).length]).toEqual([["Q1?"], [], 2]);
});

test("an item you placed and nothing ranked counts as not ranked yet", () => {
  const q = queue([session([ask("Q1")])], read({ queue: { [id("Q1")]: { sig: "Q1 as signed", place: [1, 1] } } }));
  expect([texts(drawn(q), "div.q-top p"), texts(drawn(q), "p.unjudged")]).toEqual([["1 to start now, 1 not ranked yet"], ["placed by you, not ranked yet"]]);
});

test("the home's first entry says how many to start now, of how many, and is there while anything waits", () => {
  const entry = (q: Shown) => queueEntry(q, false).map(text);
  expect([entry(queue([session([ask("Q1"), ask("A1")])], read({ judged: { "s/Q1": judge(3, 3) } }))), entry(queue([]))]).toEqual([["waiting on you1 now · 2", ""], []]);
  const life = { items: [{ id: "c", source: "primary", title: "Dentist", at: NOW + HOUR, host: "pc" }], failed: [] };
  expect(entry(queue([], read({ life })))).toEqual(["waiting on you", ""]);
});

test("nothing waiting is said, and so is nothing worth starting now", () => {
  expect([texts(drawn(queue([])), "p.q-empty"), texts(drawn(queue(THREE)), "p.q-empty")]).toEqual([["Nothing waits on you."], ["Nothing ranked is worth starting now. The plan holds the rest: place an item there to bring it here."]]);
});

test("the queue is drawn anew for what of it changed, and for each minute gone", () => {
  const q = queue(THREE, JUDGED);
  expect([shownOf(q) === shownOf({ ...q }), shownOf(q) === shownOf({ ...q, hand: id("Q2") }), shownOf(q) === shownOf({ ...q, now: NOW + 61 }), shownOf(q) === shownOf({ ...q, later: TIMES }), shownOf(q) === shownOf({ ...q, asked: { at: 1, last: null, on: false } })]).toEqual([true, false, false, false, false]);
});

test("the next expiry of the queue is the earliest future until across hub marks and local ones", () => {
  const r = read({ queue: { a: { until: NOW - 10 }, b: { until: NOW + 300 } } });
  const marking = new Map([["c", { mark: { until: NOW + 120 }, answered: null }]]);
  expect(Queue.nextExpiry(r, marking, NOW)).toBe(NOW + 120);
  expect(Queue.nextExpiry(read(), new Map(), NOW)).toBe(Infinity);
});
