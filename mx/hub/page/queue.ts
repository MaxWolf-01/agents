// What waits on you: one item per question or to-do of every host's sessions, per life item (what lifelog lists, and the work `unfinished` has set aside), and per ticket and retro finding that
// waits on you in the trackers the hubs read. A judgment, which the hub reads,
// grades each item; what the acts left of one (skipped, put off, done, let go, placed by hand) its host keeps, whose POST /api/queue says what
// each does and how long it holds.
import type { Act, Ask, Judgment, LaterTime, Mark, Place } from "./contract.ts";
import { keyOf } from "./hosts.ts";
import type { Placed } from "./rail.ts";
import type { Whole } from "./reading.ts";
import { clock } from "./times.ts";
import { escaped } from "./view.ts";

const MIN = 60, HOUR = 3600, DAY = 86400;
/** Where nothing dates an item, it comes after those of its grade that something does. */
const UNDATED = Number.MAX_VALUE;

export interface Item {
  /** Its host and its id there, which its mark and its judgment are kept by. */
  id: string;
  host: string;
  local: string;
  /** The item as it stands, which a mark kept under another sig no longer holds. */
  sig: string;
  kind: string;
  /** As HTML, as the hub renders a question's. */
  title: string;
  detail: string;
  project: string;
  context: string;
  since: number;
  judgment: Judgment | null;
  /** The act it is under, until when, what was said with it, and when it was done. */
  act: Mark["act"] | undefined;
  until: number | undefined;
  word: string | undefined;
  actedAt: number;
  /** Off the list. */
  away: boolean;
  /** Left out of the list, by the last ranking or since nothing ranked it yet. */
  left: boolean;
  /** A tracker's, so no session hears your word on it: the next ranking carries it out. */
  tracked: boolean;
  /** Until when it is at the foot of the list, 0 where it is not skipped. One whose time the hub has yet to give stands behind those that have
   * theirs, which were skipped before it. */
  skipped: number;
  /** By hand. */
  placed: boolean;
  place: Place | null;
  score: number;
  /** A session's item: its unit, and what the session wrote of it. */
  u?: Placed;
  handle?: string;
  recap?: string;
  options?: Ask["options"];
  pick?: Ask["pick"];
  links?: Ask["links"];
  /** A life item's. */
  source?: string;
  due?: number | null;
  /** A tracker's: how it stands there. */
  says?: string;
}
type Read = Pick<Whole, "queue" | "life" | "tracked" | "judged">;

const LIFE_NAMES: Record<string, string> = { followup: "Jarvis", moodle: "Moodle", kusss: "KUSSS", primary: "calendar", unfinished: "unfinished work" };
export const lifeName = (source: string): string => LIFE_NAMES[source] ?? source;
/** What a life item that is marked done still is, where it comes from. */
export const stillIs = (i: Item): string => (i.source === "unfinished" ? "set aside" : "pending in lifelog");

/** Where an item sits is [urgent, important], each 0 or 1: as you placed it, else as its judgment grades it, 2 and 3 being urgent, or
 * important; none where nothing judged it. The quadrants are in the matrix's reading order, and the next view takes its few from the first three. */
export const QUADRANTS: readonly { place: Place; name: string; hint: string }[] = [
  { place: [1, 1], name: "urgent, important", hint: "start these first" }, { place: [0, 1], name: "important", hint: "important, not urgent: give it a time" },
  { place: [1, 0], name: "urgent", hint: "urgent, not important: quick, or hand it on" }, { place: [0, 0], name: "neither", hint: "let it go, or keep it for a slow day" }];
const NEXT_FEW = 3;
/** The acts that take an item off the list, and how the list counts them. */
export const AWAY = { later: "put off", done: "done", "let-go": "let go" };
const graded = (j: Judgment | null): Place | null => (j ? [+(j.urgent >= 2), +(j.important >= 2)] : null);
export const quadrantOf = (place: Place | null): number => (place ? QUADRANTS.findIndex((q) => q.place[0] === place[0] && q.place[1] === place[1]) : QUADRANTS.length);

/** Every item. What the rail shows already (a session blocked in its terminal, a job waiting on a touch, a turn to read) is none, and an
 * appointment is a time to be somewhere (`appointments`). `marking` is laid over the hub's marks. */
export function items(units: readonly Placed[], read: Read, marking: ReadonlyMap<string, Marking>, now: number): Item[] {
  const item = (host: string, local: string, sig: string, of: Pick<Item, "kind" | "title" | "detail" | "project" | "context" | "since"> & Partial<Item>): Item => {
    const id = `${host}\u0000${local}`, kept = marking.get(id)?.mark ?? read.queue[id], mark: Mark = kept && kept.sig === sig ? kept : {};
    const judgment = read.judged[local] ?? null, act = (mark.until ?? Infinity) <= now ? undefined : mark.act;
    return { tracked: false, ...of, id, host, local, sig, judgment, act, until: mark.until, word: mark.word, actedAt: mark.at ?? now, away: !!act && act in AWAY,
      // what is graded most important stands, whatever an older judgments file says of it
      left: !mark.place && (judgment ? !!judgment.left && judgment.important < 3 : !!of.tracked),
      skipped: act === "skip" ? mark.until ?? Infinity : 0, placed: !!mark.place, place: mark.place ?? graded(judgment), score: judgment ? judgment.urgent + judgment.important : 0 };
  };
  const asked = units.filter((u) => u.session && !u.unreachable && ["idle", "busy", "waiting"].includes(u.state)).flatMap((u) => (u.asks ?? []).map((a) =>
    item(u.host, `${keyOf(u.unit)}/${a.handle}`, a.sig,
      { ...a, title: a.headline, u, project: u.project || "no project", context: u.title, since: a.written || u.last || u.started || now })));
  const handles = new Set(asked.map((i) => i.handle));
  const life = read.life.items.filter((l) => !l.at), aside = life.filter((l) => l.source === "unfinished"); // a worker's home is copied to each of your machines
  return [...asked, ...[...life.filter((l) => l.source !== "unfinished"), ...once(aside, (l) => read.queue[`${l.host}\u0000life/${l.id}`]?.sig === l.sig)].map((l) => item(l.host, `life/${l.id}`, l.sig ?? "",
    { kind: "life", source: l.source, project: lifeName(l.source), context: lifeName(l.source), title: escaped(l.title), detail: escaped(l.detail ?? "").replace(/`([^`]+)`/g, "<code>$1</code>"), due: l.due ?? null, since: l.due ?? UNDATED })),
  ...once(read.tracked.items, (t) => !!read.queue[`${t.host}\u0000${t.id}`]).filter((t) => !t.asks.length || !t.asks.every((handle) => handles.has(handle))).map((t) => item(t.host, t.id, t.sig,
    { tracked: true, kind: t.kind, project: t.of, context: t.of, says: t.says, title: escaped(t.title), detail: escaped(t.detail), recap: t.options.map((o) => `<p>${escaped(o)}</p>`).join(""), links: t.links, since: 0 }))];
}
/** What two hosts may list, once: as the one has it that keeps a mark of yours. */
function once<T extends { host: string; id: string }>(all: readonly T[], marked: (one: T) => boolean): T[] {
  const held = new Map<string, T>();
  for (const one of all) { const was = held.get(one.id); if (!was || (marked(one) && !marked(was))) held.set(one.id, one); }
  return [...held.values()];
}

/** Earliest future `until` among active marks, or Infinity where none will expire on its own. */
export function nextExpiry(read: Pick<Read, "queue">, marking: ReadonlyMap<string, Marking>, now: number): number {
  let soonest = Infinity;
  for (const m of Object.values(read.queue)) if (m.until !== undefined && m.until > now && m.until < soonest) soonest = m.until;
  for (const { mark: m } of marking.values()) if (m.until !== undefined && m.until > now && m.until < soonest) soonest = m.until;
  return soonest;
}

/** Those of the next two days still ahead, at their time, apart from what is ranked. */
export const appointments = (read: Read, now: number) => read.life.items.filter((l) => l.at && l.at > now - 15 * MIN).sort((a, b) => a.at! - b.at!);
const foot = (a: Item, b: Item): number => (a.skipped === b.skipped ? 0 : a.skipped - b.skipped);
/** On the list. */
export const stands = (i: Item): boolean => !i.away && !i.left;
/** The project or source the list is held to, while anything of it waits. */
export const heldTo = (all: readonly Item[], project: string): string => (all.some((i) => stands(i) && i.project === project) ? project : "");
/** What still waits, of one project or source where the list is held to one, by where it sits, the skipped at the foot of each quadrant, the one skipped first before
 * the others, then as `worth` has it. */
export const waiting = (all: readonly Item[], project: string): Item[] => { const held = heldTo(all, project); return all.filter((i) => stands(i) && (!held || i.project === held))
  .sort((a, b) => quadrantOf(a.place) - quadrantOf(b.place) || foot(a, b) || worth(a, b)); };
/** The higher graded first; of two graded alike, what a session or your life asks before what a tracker holds, then the one waiting longest, or due first. */
const worth = (a: Item, b: Item): number => b.score - a.score || +a.tracked - +b.tracked || a.since - b.since;
/** What the list leaves out and something ranked, the highest first; what nothing ranked has no order, and is counted alone. */
export const leftOut = (all: readonly Item[]): Item[] => all.filter((i) => i.left && !i.away && i.judgment).sort((a, b) => quadrantOf(a.place) - quadrantOf(b.place) || worth(a, b));
export const unranked = (list: readonly Item[]): number => list.filter((i) => !i.judgment).length;
export const nextOf = (list: readonly Item[]): Item[] => list.filter((i) => quadrantOf(i.place) < 3).sort(foot).slice(0, NEXT_FEW);

/** What an act sends beside its name. */
export interface More {
  until?: number;
  past_deadline?: true;
  word?: string;
  place?: Place | null;
}
/** The mark an act leaves, as the hub will answer it, over `kept` where that still holds of the item: a place outlasts every act, and an act
 * ends the one before it. */
export function marked(i: Item, kept: Mark | undefined, act: Act, { past_deadline, ...more }: More, now: number): Mark {
  const was: Mark = kept && kept.sig === i.sig ? kept : {}, bare: Mark = { sig: i.sig, at: now };
  if (act === "place") return { ...was, ...more, ...bare };
  return { ...(was.place && { place: was.place }), ...(act !== "take-back" && { act, ...more }), ...bare };
}
const REFUSED: Record<Act, string> = { skip: "not skipped", later: "not put off", done: "not done", "let-go": "not let go", place: "not placed", "take-back": "not taken back" };
export const refusedWords = (act: Act, error: string): string => `${REFUSED[act]}: ${error}`;
/** A mark made in this tab, laid over the hub's until a read that started after its answer: an older one may hold what the mark replaced.
 * `answered` is when it was, null until then. */
export interface Marking {
  mark: Mark;
  answered: number | null;
}
/** Once `sent` is answered it stays as its host `kept` it, or goes where that refused it (null); one made of the item meanwhile stays as it is. */
export const settled = (marking: ReadonlyMap<string, Marking>, id: string, sent: Marking, kept: Marking | null): ReadonlyMap<string, Marking> =>
  new Map([...marking].flatMap(([of, m]) => (of !== id || m !== sent ? [[of, m] as const] : kept ? [[of, kept] as const] : [])));
/** What is still laid over the marks of a read of `host` that started then. */
export const stillMarking = (marking: ReadonlyMap<string, Marking>, host: string, started: number): ReadonlyMap<string, Marking> =>
  new Map([...marking].filter(([id, { answered }]) => answered === null || answered >= started || !id.startsWith(`${host}\u0000`)));
/** A host answers an act with every mark it keeps, which replace what the tab had of that host's. */
export const answered = (queue: Read["queue"], host: string, marks: Record<string, Mark>): Read["queue"] => ({
  ...Object.fromEntries(Object.entries(queue).filter(([id]) => !id.startsWith(`${host}\u0000`))), ...Object.fromEntries(Object.entries(marks).map(([id, m]) => [`${host}\u0000${id}`, m])) });
/** Whose act is taken back: `last`, the one this tab acted on last, else the newest its hosts keep, as a reload leaves it. */
export function lastActed(all: readonly Item[], last: string | null): Item | undefined {
  const under = all.filter((i) => i.act);
  return under.find((i) => i.id === last) ?? under.sort((a, b) => b.actedAt - a.actedAt)[0];
}
/** Once `id` is answered or acted on, the one in hand is the one after it, the last's being the one before. */
export const after = (list: readonly Item[], id: string): string | null => { const at = list.findIndex((i) => i.id === id); return (list[at + 1] ?? list[at - 1])?.id ?? null; };

/** The line the session page's own batch sends for an answer: the handle, then the letter or the words. */
export const answerOf = (i: Item, words: string): string => `${i.handle}: ${words}`;
/** The word on what is done: what its field holds, without the handle an option put before it. */
export const wordOf = (i: Item, draft: string): string => (draft.startsWith(answerOf(i, "")) ? draft.slice(answerOf(i, "").length) : draft).trim();
/** Its session's pane takes words. */
export const typeable = (i: Item): boolean => i.u?.state === "idle";
/** What ctrl+enter in its field does. */
export const entered = (i: Item): QueueDo | null => (!i.u ? { done: i.id } : typeable(i) ? { send: i.id } : null);

// ---- putting off

/** The item being put off: the times by name, as the hub reckons them, whether the field for any other is out, and the time past its deadline
 * that was said and is not confirmed yet. */
export interface Later {
  id: string;
  times: readonly LaterTime[];
  other: boolean;
  late: number | null;
}
export const pastDeadline = (i: Item, until: number, now: number): boolean => !!i.due && i.due > now && until > i.due;
/** The time that is marked, which l and Enter take: tomorrow, or the nearest before it where the deadline comes sooner. */
export const likely = (i: Item, times: readonly LaterTime[], now: number): number =>
  [2, 1, 0].find((n) => { const until = times[n]?.until; return !!until && !pastDeadline(i, until, now); }) ?? 0;
/** Putting it off until then: what the act sends, or `late`, a time past the item's deadline, which is said first and taken once it is asked
 * for again. */
export const putOff = (i: Item, until: number, late: number | null, now: number): { send: More } | { late: number } =>
  !pastDeadline(i, until, now) ? { send: { until } } : late === until ? { send: { until, past_deadline: true } } : { late: until };

/** What a press does, by the item's id: `hand` takes it in hand, `option` puts the letter's answer in its field, `send` sends the field. `later`
 * opens the times to put it off to, `putOffTo` takes the one of that place or the marked, `typedTime` the one in the field `otherTime` opens. */
export type QueueDo =
  | { hand: string } | { option: string; letter: string } | { send: string } | { upload: string } | { done: string } | { enter: string } | { pane: string } | { open: string }
  | { skip: string } | { later: string } | { closeLater: string } | { otherTime: string } | { typedTime: string } | { putOff: string; until: number } | { putOffTo: string; stop: number | null }
  | { letGo: string } | { back: string | null } | { place: string; quadrant: number | null } | { field: string } | { view: "plan" | "next" } | { project: string } | { rank: true } | { unfold: boolean } | { close: true };

/** The key that says an item is done: none where it shows an option lettered so. A press then picks a session's; a ticket's stands in its
 * question's words, where no key picks. */
export const doneKey = (i: Item): string | undefined => (i.options?.some((o) => o.letter === "d") || (i.tracked && i.recap?.includes("(d)")) ? undefined : "d");
const HELD = ["j", "k", "ArrowDown", "ArrowUp"];
/** What a key does on the list, the item `hand` in hand; null where the key is none of the list's, "nothing" where it is and does nothing now.
 * Held down, only a move repeats: x would let go of one after another. The item in hand being put off (`later`), the keys of its times come first. */
export function queueKey(key: string, { list, hand, view, later = null, repeat = false }: { list: readonly Item[]; hand: string | null; view: "plan" | "next"; later?: Later | null; repeat?: boolean }): QueueDo | "nothing" | null {
  const at = list.findIndex((x) => x.id === hand), i = list[at];
  const times = i && later?.id === i.id ? timesKey(key, i.id, later.late) : null;
  if (times) return repeat ? "nothing" : times;
  const move = (step: number): QueueDo | null => { const to = list[Math.max(0, Math.min(list.length - 1, at + step))]; return to ? { hand: to.id } : null; };
  const own = (does: (i: Item) => QueueDo | null): QueueDo | null => (i ? does(i) : null), place = (quadrant: number | null) => own(({ id }) => ({ place: id, quadrant }));
  const keys: Record<string, () => QueueDo | null> = {
    j: () => move(1), ArrowDown: () => move(1), k: () => move(-1), ArrowUp: () => move(-1), Enter: () => own(({ id }) => ({ enter: id })),
    g: () => own((x) => (x.u ? { pane: x.id } : null)), v: () => own(({ id }) => ({ open: id })), x: () => own(({ id }) => ({ letGo: id })), u: () => ({ back: null }),
    r: () => own(({ id }) => ({ field: id })), d: () => own(({ id }) => ({ done: id })), o: () => ({ unfold: true }), O: () => ({ unfold: false }), s: () => own(({ id }) => ({ skip: id })), l: () => own(({ id }) => ({ later: id })),
    p: () => ({ view: view === "plan" ? "next" : "plan" }), n: () => ({ rank: true }),
    1: () => place(0), 2: () => place(1), 3: () => place(2), 4: () => place(3), 0: () => place(null),
  };
  if (key === "d" && i && !doneKey(i) && !i.options) return "nothing";
  if (Object.hasOwn(keys, key) && !(key === "d" && i && !doneKey(i))) return (repeat && !HELD.includes(key) ? null : keys[key]!()) ?? "nothing";
  return i && i.options?.some((o) => o.letter === key) ? (typeable(i) ? { option: i.id, letter: key } : "nothing") : null;
}
const timesKey = (key: string, id: string, late: number | null): QueueDo | null =>
  key === "Escape" ? { closeLater: id } : key === "t" ? { otherTime: id } : key === "Enter" && late ? { putOff: id, until: late }
    : key === "l" || key === "Enter" ? { putOffTo: id, stop: null } : /^[1-5]$/.test(key) ? { putOffTo: id, stop: Number(key) - 1 } : null;

// ---- in words

export const agoWords = (t: number, now: number): string => { const s = now - t; return s < HOUR ? `${Math.max(1, Math.round(s / MIN))} min` : s < 48 * HOUR ? `${Math.round(s / HOUR)} h` : `${Math.round(s / DAY)} d`; };
export const untilWords = (t: number, now: number): string => (t < now ? `${agoWords(t, now)} ago` : `in ${agoWords(now, t)}`);
export const whenWords = (i: Item, now: number): string =>
  i.tracked ? i.says! : i.kind !== "life" ? `waiting ${agoWords(i.since, now)}` : !i.due ? "" : i.due < now ? `overdue ${agoWords(i.due, now)}` : `due ${untilWords(i.due, now)}`;
export const dayTime = (t: number, now: number): string => {
  return `${sameDay(t, now) ? "today" : new Date(t * 1000).toLocaleDateString([], { weekday: "short" })} ${clock(t * 1000)}`;
};
const sameDay = (t: number, now: number) => new Date(t * 1000).toDateString() === new Date(now * 1000).toDateString();
/** A time: its day only where that is another, its date from a week away. */
export const atWords = (t: number, now: number): string =>
  `${sameDay(t, now) ? "" : `${new Date(t * 1000).toLocaleDateString([], { weekday: "short", ...(Math.abs(t - now) > 6 * DAY && { day: "numeric", month: "short" }) })} `}${clock(t * 1000)}`;
const STOPS: Record<string, string> = { "an hour": "1 hour", "three days": "3 days" };
/** A time by name as its stop says it, and when that is. */
export const stopName = (name: string): string => STOPS[name] ?? name;
export const stopWords = (t: number, now: number): string => { const days = (t - now) / DAY;
  return days < 2 ? clock(t * 1000) : new Date(t * 1000).toLocaleDateString([], days < 6 ? { weekday: "short" } : { day: "numeric", month: "short" }); };
/** Why it is off the list. */
export const awayWords = (i: Item, now: number): string => i.act === "later" ? `until ${atWords(i.until!, now)}`
  : `${AWAY[i.act as keyof typeof AWAY]}${i.word ? `, ${i.word}` : ""}${i.act === "done" && i.kind === "life" ? `; still ${stillIs(i)}` : i.tracked && i.word ? "; the next ranking carries it out" : ""}`;
export const gradeWords = (i: Item): string => i.placed ? `placed here by you; 0 puts it where ${i.judgment ? "its judgment has it" : "it was, not ranked yet"}`
  : i.judgment ? `urgent ${i.judgment.urgent} of 3, important ${i.judgment.important} of 3${i.judgment.why ? `: ${i.judgment.why}` : ""}` : "not ranked yet: 1 to 4 places it";
