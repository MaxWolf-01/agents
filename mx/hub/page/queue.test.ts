import { expect, test } from "bun:test";
import type { Ask, Judgment, Mark } from "./contract.ts";
import { all, click, texts, unit } from "./fixtures.ts";
import type { Placed } from "./rail.ts";
import * as Queue from "./queue.ts";
import { inHand, listOf, queueEntry, queueView, shownOf, type Queue as Shown } from "./queueview.ts";
import { h, text } from "./view.ts";

const NOW = 1_800_000_000, HOUR = 3600;
const ask = (handle: string, over: Partial<Ask> = {}): Ask => ({ handle, kind: handle[0] === "A" ? "todo" : "question", written: NOW - 2 * HOUR, headline: `${handle}?`, detail: "", recap: "", unblocks: "", options: [], links: [], ...over });
const session = (asks: Ask[], over: Partial<Placed> = {}) => unit("s", { title: "The picker", asks, ...over });
const judge = (urgent: number, important: number, over: Partial<Judgment> = {}): Judgment => ({ urgent, important, ...over });
const read = (over: Partial<Shown["read"]> = {}): Shown["read"] => ({ queue: {}, life: { items: [], failed: [] }, judged: {}, judgedFailed: [], ...over });
const queue = (units: Placed[], r = read(), over: Partial<Shown> = {}): Shown => ({ all: Queue.items(units, r, new Map(), NOW), read: r, view: "next", project: "", hand: null, sent: new Map(), failed: new Map(),
  current: null, now: NOW, url: (href, host) => `served:${host}:${href}`, ...over });
const drawn = (q: Shown) => h("div", {}, ...queueView(q));
const heads = (q: Shown, inside = "div") => texts(drawn(q), `${inside} ${q.view === "plan" ? "span.q-title" : "h3.q-head"}`);
const key = (k: string, q: Shown, repeat = false) => Queue.queueKey(k, { list: listOf(q), hand: inHand(q)?.id ?? null, view: q.view, repeat });
const id = (handle: string) => `pc\u0000s/${handle}`;
const THREE = [session([ask("Q1"), ask("Q2"), ask("A1")])], JUDGED = read({ judged: { "s/Q1": judge(3, 3), "s/Q2": judge(3, 2), "s/A1": judge(2, 2) } });

// ---- the items, and where each sits

test("the few to start now are the judged ones, the unjudged in the plan alone", () => {
  const r = read({ judged: { "s/Q1": judge(3, 3, { why: "The picker waits on it.", step: "Look at the list." }) } }), q = queue([session([ask("Q1"), ask("A1")])], r);
  expect([heads(q), texts(drawn(q), "p.q-why"), texts(drawn(q), "p.q-step"), texts(drawn(q), "div.q-top p")]).toEqual([["Q1?"], ["The picker waits on it."], ["Look at the list."], ["1 to start now, 1 more in the plan, 1 not judged"]]);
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

test("a peer's item is judged by the judgments this host's hub reads", () => {
  const u = unit("laptop/s", { host: "laptop", asks: [ask("A1")] });
  expect(heads(queue([u], read({ judged: { "s/A1": judge(2, 3) } })))).toEqual(["A1?"]);
});

test("a session that ended, or whose host does not answer, waits on nothing", () => {
  expect(queue([session([ask("Q1")], { state: "ended" }), unit("l", { asks: [ask("Q1")], unreachable: { at: null } })]).all).toEqual([]);
});

test("a mark holds while its item is as it was, and lapses once it changes", () => {
  const [q1, a1] = queue([session([ask("Q1"), ask("A1")])]).all as [Queue.Item, Queue.Item];
  const marks: Record<string, Mark> = { [q1.id]: { sig: q1.sig, dismissed: true }, [a1.id]: { sig: a1.sig, place: [0, 0] } };
  const at = (units: Placed[]) => queue(units, read({ queue: marks })).all.map((i) => [i.dismissed, i.place]);
  expect(at([session([ask("Q1"), ask("A1")])])).toEqual([[true, null], [false, [0, 0]]]);
  expect(at([session([ask("Q1", { written: NOW }), ask("A1", { headline: "all of them" })])])).toEqual([[false, null], [false, null]]);
});

test("a mark sent is laid over the hub's until it answers with every one it keeps", () => {
  const i = queue(THREE, JUDGED).all[0]!, sent = Queue.marked(i, { sig: "as it was", place: [0, 0] }, { dismissed: true });
  expect(sent).toEqual({ sig: i.sig, dismissed: true });
  expect(Queue.marked(i, { sig: i.sig, place: [0, 0] }, { dismissed: true })).toEqual({ sig: i.sig, place: [0, 0], dismissed: true });
  expect(Queue.items(THREE, read(), new Map([[i.id, sent]]), NOW).map((x) => x.dismissed)).toEqual([true, false, false]);
  expect(Queue.answered({ "pc\u0000old": {}, "laptop\u0000kept": {} }, "pc", { new: { at: 1 } })).toEqual({ "laptop\u0000kept": {}, "pc\u0000new": { at: 1 } });
});

test("an item marked again before its first mark is answered keeps the second", () => {
  const i = queue(THREE, JUDGED).all[0]!, other = { sig: "o" }, first = Queue.marked(i, undefined, { dismissed: true }), second = Queue.marked(i, first, { dismissed: false });
  const left = Queue.stillMarking(new Map([[i.id, second], ["other", other]]), i.id, first);
  expect([left.get(i.id), Queue.stillMarking(left, i.id, second)]).toEqual([second, new Map([["other", other]])]);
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

// ---- the item in hand

test("the item in hand shows its recap and what it leans on, linked where the hub serves it", () => {
  const q1 = ask("Q1", { recap: "<p>One voice &amp; no more.</p>", links: [{ text: "the layouts", href: "agent/x.html" }], options: [{ letter: "a", text: "A list" }, { letter: "b", text: "A grid" }] });
  const d = drawn(queue([session([q1])], JUDGED));
  expect([texts(d, "div.q-recap"), all(d, "div.q-links a")[0]!.props.href, click(d, "button.q-opt", "A grid")]).toEqual([["One voice & no more."], "served:pc:agent/x.html", { option: id("Q1"), letter: "b" }]);
});

test("a session at work takes no words, and says so", () => {
  const d = (state: string) => drawn(queue([session([ask("Q1")], { state })], JUDGED));
  expect([all(d("idle"), "slot[data-field=" + id("Q1") + "]").length, all(d("idle"), "button.solid").length]).toEqual([1, 1]);
  expect([all(d("busy"), "slot"), all(d("busy"), "button.solid"), texts(d("busy"), "p.q-said")]).toEqual([[], [], ["The session is at work: its pane takes words once its turn ends."]]);
});

test("what was sent and what the hub refused is said on the item", () => {
  const q = queue(THREE, JUDGED, { sent: new Map([[id("Q1"), { at: NOW - 5, text: "Q1: b" }]]), failed: new Map([[id("Q1"), "the pane is gone"]]) });
  expect(texts(drawn(q), "p.q-said")).toEqual(["sent just now: Q1: b", "not sent: the pane is gone"]);
});

// ---- the keys

test("j and k move along the list and stop at its ends", () => {
  const at = (hand: string | null) => queue(THREE, JUDGED, { hand });
  expect([key("j", at(null)), key("ArrowDown", at(id("A1"))), key("k", at(id("Q2"))), key("k", at(null))]).toEqual([{ hand: id("Q2") }, { hand: id("A1") }, { hand: id("Q1") }, { hand: id("Q1") }]);
});

test("a key does of the item in hand what its button does", () => {
  const q = queue([session([ask("A1", { options: [{ letter: "b", text: "B" }] })])], JUDGED);
  expect(["Enter", "g", "v", "x", "r", "o", "4", "0", "b"].map((k) => key(k, q))).toEqual([{ enter: id("A1") }, { pane: id("A1") }, { open: id("A1") }, { letGo: id("A1") }, { field: id("A1") }, { done: id("A1") },
    { place: id("A1"), quadrant: 3 }, { place: id("A1"), quadrant: null }, { option: id("A1"), letter: "b" }]);
  const d = drawn(q);
  expect(["send", "upload", "done", "switch in", "pane", "let go"].map((b) => click(d, "button.q-btn", b))).toEqual([{ send: id("A1") }, { upload: id("A1") }, { done: id("A1") }, { enter: id("A1") }, { pane: id("A1") }, { letGo: id("A1") }]);
});

test("p swaps the few to start now and the plan, u brings the last let go back, on an empty list too", () => {
  const none = queue([]);
  expect([key("p", none), key("p", { ...none, view: "plan" }), key("u", none), key("x", none), key("z", none)]).toEqual([{ view: "plan" }, { view: "next" }, { back: null }, "nothing", null]);
});

test("a key held down moves on and lets nothing go", () => {
  const q = queue(THREE, JUDGED);
  expect([key("j", q, true), key("x", q, true), key("o", q, true)]).toEqual([{ hand: id("Q2") }, "nothing", "nothing"]);
});

test("only a to-do of a session that takes words is said done, and a life item has no pane", () => {
  const life = { items: [{ id: "f", source: "followup", title: "Reply", host: "pc" }], failed: [] };
  const only = queue([], read({ life, judged: { "life/f": judge(3, 3) } }));
  expect([key("o", queue([session([ask("Q1")])], JUDGED)), key("o", queue([session([ask("A1")], { state: "busy" })], JUDGED)), key("g", only), all(drawn(only), "button.solid")]).toEqual(["nothing", "nothing", "nothing", []]);
});

test("once one is answered or let go the one after it is in hand, after the last the one before", () => {
  const list = queue(THREE, JUDGED).all;
  expect([Queue.after(list, id("Q1")), Queue.after(list, id("A1")), Queue.after(list.slice(0, 1), id("Q1"))]).toEqual([id("Q2"), id("Q2"), null]);
});

test("the last let go is the one marked last", () => {
  const i = queue(THREE, JUDGED).all, sigOf = (n: number, at: number) => [i[n]!.id, { sig: i[n]!.sig, dismissed: true, at }], marks = Object.fromEntries([sigOf(0, 5), sigOf(1, 9)]);
  const gone = queue(THREE, { ...JUDGED, queue: marks }, { view: "plan" });
  expect(Queue.lastLetGo(gone.all, marks)?.id).toBe(id("Q2"));
  expect([texts(drawn(gone), "details.q-dismissed summary"), click(drawn(gone), "div.q-gone button")]).toEqual([["2 let go"], { back: id("Q1") }]);
});

// ---- around it

test("the plan shows one project alone, where several wait", () => {
  const units = [session([ask("Q1")]), unit("t", { project: "beta", asks: [ask("Q2")] })], q = queue(units, read(), { view: "plan" });
  expect([texts(drawn(q), "button.q-pill"), click(drawn(q), "button.q-pill", "beta")]).toEqual([["alpha 1", "beta 1"], { project: "beta" }]);
  expect([heads({ ...q, project: "beta" }), click(drawn({ ...q, project: "beta" }), "button.on"), all(drawn(queue(THREE, read(), { view: "plan" })), "button.q-pill")]).toEqual([["Q2?"], { project: "" }, []]);
});

test("the home's first entry says how many to start now, of how many, and is there while anything waits", () => {
  const entry = (q: Shown) => queueEntry(q, false).map(text);
  expect([entry(queue([session([ask("Q1"), ask("A1")])], read({ judged: { "s/Q1": judge(3, 3) } }))), entry(queue([]))]).toEqual([["waiting on you1 now · 2", ""], []]);
  const life = { items: [{ id: "c", source: "primary", title: "Dentist", at: NOW + HOUR, host: "pc" }], failed: [] };
  expect(entry(queue([], read({ life })))).toEqual(["waiting on you", ""]);
});

test("nothing waiting is said, and so is nothing worth starting now", () => {
  expect([texts(drawn(queue([])), "p.q-empty"), texts(drawn(queue(THREE)), "p.q-empty")]).toEqual([["Nothing waits on you."], ["Nothing judged is worth starting now. The plan holds the rest: place an item there to bring it here."]]);
});

test("the queue is drawn anew for what of it changed, and for each minute gone", () => {
  const q = queue(THREE, JUDGED);
  expect([shownOf(q) === shownOf({ ...q }), shownOf(q) === shownOf({ ...q, hand: id("Q2") }), shownOf(q) === shownOf({ ...q, now: NOW + 61 })]).toEqual([true, false, false]);
});
