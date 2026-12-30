import { expect, test } from "bun:test";
import type { Comment, StateFile } from "./data.ts";
import { remark } from "./fixtures.ts";
import { reading } from "./reading.ts";
import { type Merged } from "./review.ts";
import { RETRY_MS, saving, serverSaves, type World } from "./saving.ts";

/** Lets every answer that has come be acted on. */
const settle = () => new Promise<void>((done) => setImmediate(done));
class Store {
  held = new Map<string, string>();
  full = false;
  getItem(key: string) { return this.held.get(key) ?? null; }
  setItem(key: string, value: string) { if (this.full) throw new Error("full"); this.held.set(key, value); }
  removeItem(key: string) { this.held.delete(key); }
}
/** The hub with the state file: it refuses a write based on another version than it holds, unless that is the writer's own. */
class Hub {
  file: StateFile | null = null;
  up = true;
  answers: number[] = [];
  /** What another page does just before the next write arrives. */
  before: (() => void) | null = null;
  write(file: StateFile): number {
    this.before?.();
    this.before = null;
    const refused = this.file && this.file.savedAt !== file.since && this.file.writer !== file.writer;
    if (!refused) this.file = structuredClone(file);
    this.answers.push(refused ? 409 : 200);
    return this.answers.at(-1)!;
  }
  /** Another page's save, on the file as it is. */
  other(change: (comments: Comment[]) => Comment[]) {
    const comments = change(structuredClone(this.file?.comments ?? []));
    this.file = { ...this.file, comments, savedAt: (this.file?.savedAt ?? 0) + 1000, writer: "other", nextId: Math.max(0, ...comments.map((c) => c.id)) + 1 };
  }
  get texts() { return this.file?.comments?.map((c) => [c.id, c.text]) ?? []; }
}
/** A page open on the hub, whose reads and writes can be held back until they are let go. */
function page(hub: Hub, { store = new Store(), writer = "me", baked = null as StateFile | null } = {}) {
  const said: string[] = [], works: boolean[] = [], merges: Merged[] = [], timers = new Set<() => void>(), held: (() => void)[] = [];
  const holding = { reads: false, writes: false };
  const slowly = async <T>(hold: boolean, answer: T): Promise<T> => { if (hold) await new Promise<void>((go) => held.push(go)); return answer; };
  const world: World = {
    read: () => slowly(holding.reads, hub.up ? structuredClone(hub.file) : null),
    write: (file) => (hub.up ? slowly(holding.writes, hub.write(file)) : Promise.reject(new Error("down"))),
    store, now: () => 100,
    every: (ms, run) => { expect(ms).toBe(RETRY_MS); timers.add(run); return () => timers.delete(run); },
    merging: (merge) => { merges.push(merge()); },
    say: (words) => said.push(words), works: (is) => works.push(is),
  };
  const file = saving(world, { copyKey: "copy", writer }), start = file.load(hub.up ? hub.file : null, baked, true);
  return { file, start, said, works, merges, timers, holding, store,
    comment(text: string) { file.review.comments.push(remark(file.review.nextId++, { text })); file.persist(); },
    async letGo() { held.splice(0).forEach((go) => go()); await settle(); },
    get texts() { return file.review.comments.map((c) => [c.id, c.text]); } };
}

test("a comment lands in the file, and the browser's copy of it is then dropped", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("one");
  expect(JSON.parse(a.store.getItem("copy")!).comments[0].text).toBe("one");
  await settle();
  expect([hub.texts, a.store.held.size, a.works]).toEqual([[[1, "one"]], 0, []]);
});
test("each write is later than the one before, on a clock that stands still", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("one"); a.comment("two");
  await settle();
  expect([hub.file!.savedAt, hub.file!.since]).toEqual([101, null]);
});
test("the browser's copy of a write outlives the answer to the one before", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("one");
  a.holding.writes = true;
  a.comment("two");
  await settle();
  expect(JSON.parse(a.store.getItem("copy")!).comments.length).toBe(2);
  await a.letGo();
  expect(a.store.held.size).toBe(0);
});
test("with the server gone the page says so, keeps what is typed, and lands it all when the server is back", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("while it lived");
  await settle();
  hub.up = false;
  a.comment("typed while it was gone");
  await settle();
  expect([a.file.stuck, a.works.at(-1), hub.texts.length, a.timers.size]).toEqual([true, false, 1, 1]);
  a.comment("and more");
  [...a.timers][0]!();
  await settle();
  expect(a.timers.size).toBe(1);
  hub.up = true;
  [...a.timers][0]!();
  await settle();
  expect([hub.texts, a.file.stuck, a.works.at(-1), a.timers.size, a.store.held.size]).toEqual([[[1, "while it lived"], [2, "typed while it was gone"], [3, "and more"]], false, true, 0, 0]);
});
test("a tab opened after an outage merges what never landed into what the file gained by hand, and saves it", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("landed"); a.comment("to be deleted by hand");
  await settle();
  hub.up = false;
  a.comment("typed during the outage");
  await settle();
  hub.up = true;
  hub.other((cs) => [...cs.filter((c) => c.id !== 2), remark(9, { text: "restored by hand" })]);
  const b = page(hub, { store: a.store, writer: "later" });
  expect([b.start.unsaved, b.texts]).toEqual([true, [[1, "landed"], [9, "restored by hand"], [3, "typed during the outage"]]]);
  b.file.persist();
  await settle();
  expect([hub.texts, b.said, b.store.held.size]).toEqual([[[1, "landed"], [9, "restored by hand"], [3, "typed during the outage"]], [], 0]);
  expect(page(hub, { store: a.store }).start.unsaved).toBe(false);
});
test("a write that landed though its answer was never heard is not taken for one that did not", async () => {
  const hub = new Hub(), a = page(hub);
  a.holding.writes = true;
  a.comment("one");
  await settle();
  const b = page(hub, { store: a.store });
  expect([b.start.unsaved, b.texts, b.store.held.size]).toEqual([false, [[1, "one"]], 0]);
});
test("before there is a file the page starts from what the render baked in; a server that saves nothing leaves the copy alone", () => {
  const baked = { comments: [remark(4)], nextId: 5 }, store = new Store();
  expect(page(new Hub(), { baked }).texts).toEqual([[4, "comment 4"]]);
  store.setItem("copy", JSON.stringify({ savedAt: 1, comments: [remark(1)] }));
  const file = saving({ store } as unknown as World, { copyKey: "copy", writer: "me" });
  expect([file.load(null, baked, false).unsaved, file.review.comments[0]!.id, store.held.size]).toEqual([false, 4, 1]);
  file.load({ savedAt: 2, comments: [remark(3)] }, baked, false);
  expect(file.review.comments.map((c) => c.id)).toEqual([3]);
});
test("a save another page raced is refused, merged and sent again, the reader told which number moved", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("one");
  await settle();
  hub.before = () => hub.other((cs) => [...cs, remark(2, { text: "raced in" })]);
  a.comment("typed as the race ran");
  await settle();
  expect([hub.answers, hub.texts, a.texts]).toEqual([[200, 409, 200], [[1, "one"], [2, "raced in"], [3, "typed as the race ran"]], hub.texts]);
  expect([a.said, a.works]).toEqual([["C2 is now C3: another page took the number first"], []]);
});
test("the page takes in what another page saved, and a file it knows changes nothing", async () => {
  const hub = new Hub(), a = page(hub), b = page(hub, { writer: "b" });
  a.comment("from a");
  await settle();
  b.file.follow();
  await settle();
  a.file.follow();
  await settle();
  expect([b.texts, b.merges.length, a.merges.length]).toEqual([[[1, "from a"]], 1, 0]);
});
test("nothing is taken in while a write is in the air or waits for the server", async () => {
  const hub = new Hub(), a = page(hub);
  a.holding.writes = true;
  a.comment("one");
  hub.other((cs) => [...cs, remark(7)]);
  a.file.follow();
  await settle();
  expect(a.merges.length).toBe(0);
  await a.letGo();
  hub.up = a.holding.writes = false;
  a.comment("two");
  await settle();
  hub.up = true;
  a.file.follow();
  await settle();
  expect(a.merges.length).toBe(0);
});
test("a read that a save of the page's own landed during is not merged over it", async () => {
  const hub = new Hub(), a = page(hub);
  a.comment("about to be edited");
  await settle();
  a.holding.reads = true;
  a.file.follow();   // reads the file as it is now, and is answered late
  a.holding.reads = false;
  a.file.review.comments[0]!.text = "edited as the read hung";
  a.file.persist();
  await settle();
  await a.letGo();
  expect([hub.texts, a.texts, a.merges.length]).toEqual([[[1, "edited as the read hung"]], [[1, "edited as the read hung"]], 0]);
});
test("told of a save while it reads, the page reads once more", async () => {
  const hub = new Hub(), a = page(hub);
  hub.other(() => [remark(1)]);
  a.holding.reads = true;
  a.file.follow();
  hub.other((cs) => [...cs, remark(2)]);
  a.file.follow();
  a.holding.reads = false;
  await a.letGo();
  await settle();
  expect(a.texts.map(([id]) => id)).toEqual([1, 2]);
});
test("an answer to an earlier write that comes after a later one's changes nothing", async () => {
  const hub = new Hub(), a = page(hub);
  a.holding.writes = true;
  a.comment("one");
  a.holding.writes = false;
  a.comment("two");
  await settle();
  await a.letGo();
  a.comment("three");
  await settle();
  expect([hub.file!.since, hub.answers]).toEqual([101, [200, 200, 200]]);
});
test("a browser that refuses the copy is reported once, and saving goes on", async () => {
  const hub = new Hub(), a = page(hub);
  a.store.full = true;
  a.comment("one"); a.comment("two");
  await settle();
  expect([a.said.length, hub.texts.length]).toEqual([1, 2]);
});

test("the page takes comments only from a server that says it saves them, asked again while it restarts", async () => {
  const answers = (...all: (Response | null)[]) => { let asked = 0; return [() => { const r = all[Math.min(asked++, all.length - 1)]; return r ? Promise.resolve(r.clone()) : Promise.reject(new Error("down")); }, () => asked] as const; };
  const yes = Response.json({ saves: true }), wait = async () => {};
  const ask = async (...all: (Response | null)[]) => { const [health, asked] = answers(...all); return [await serverSaves(health, wait), asked()]; };
  expect([await ask(yes), await ask(null, new Response("", { status: 502 }), yes), await ask(new Response("", { status: 404 })), await ask(new Response("ok")), await ask(Response.json({})), await ask(null)])
    .toEqual([[true, 1], [true, 3], [false, 1], [false, 1], [false, 1], [false, 10]]);
});

const marks = (viewed: string[], expand: [string, { h: {}; all: boolean }][] = []) => ({ viewed: new Set(viewed), expand: new Map(expand) });
test("viewed marks are the browser's, shared by its tabs, each changing its own", () => {
  const store = new Store(), a = reading(store, "k"), b = reading(store, "k");
  expect(a.changedElsewhere(new Set())).toBeNull();
  const one = a.change(marks([]), (m) => m.viewed.add("x")), both = b.change(marks([]), (m) => m.viewed.add("y"));
  expect([[...one], [...both], [...a.changedElsewhere(one)!], a.changedElsewhere(both)]).toEqual([["x"], ["x", "y"], ["x", "y"], null]);
});
test("a state file from when they were its own hands them over once", () => {
  const store = new Store(), r = reading(store, "k"), old = { viewed: ["x"], expand: [["x", { h: {}, all: true }]] } as StateFile;
  expect([...r.load(old).viewed]).toEqual(["x"]);
  r.change(marks(["x"]), (m) => m.viewed.delete("x"));
  expect([[...r.load(old).viewed], r.load(old).expand.get("x")]).toEqual([[], { h: {}, all: true }]);
});
test("a browser that keeps nothing, or something else under the key, leaves the page its own marks", () => {
  const store = new Store(), r = reading(store, "k");
  store.setItem("k", "not json");
  expect(r.load({}).viewed.size).toBe(0);
  store.full = true;
  expect([...r.change(marks(["x"]), (m) => m.viewed.add("y"))]).toEqual(["x", "y"]);
});
