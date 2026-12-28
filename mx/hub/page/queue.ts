// What waits on you: one item per question or to-do of every host's sessions, and per life item lifelog lists. A judgment, which the hub reads,
// grades each item; a mark you put on one (let go, placed by hand) is kept by the item's host with the item as it stood, and lapses once the
// item changes.
import type { Ask, Judgment, Mark, Place } from "./contract.ts";
import { keyOf } from "./hosts.ts";
import type { Placed } from "./rail.ts";
import type { Whole } from "./reading.ts";
import { clock } from "./times.ts";
import { escaped } from "./view.ts";

const MIN = 60, HOUR = 3600;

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
  dismissed: boolean;
  /** By hand. */
  placed: boolean;
  place: Place | null;
  score: number;
  /** A session's item: its unit, and what the session wrote of it. */
  u?: Placed;
  handle?: string;
  recap?: string;
  options?: Ask["options"];
  links?: Ask["links"];
  /** A life item's. */
  source?: string;
  due?: number | null;
}
type Read = Pick<Whole, "queue" | "life" | "judged">;

const LIFE_NAMES: Record<string, string> = { followup: "Jarvis", moodle: "Moodle", kusss: "KUSSS", primary: "calendar" };
export const lifeName = (source: string): string => LIFE_NAMES[source] ?? source;

/** Where an item sits is [urgent, important], each 0 or 1: as you placed it, else as its judgment grades it, 2 and 3 being urgent, or
 * important; none where nothing judged it. The quadrants are in the matrix's reading order, and the next view takes its few from the first three. */
export const QUADRANTS: readonly { place: Place; name: string; hint: string }[] = [
  { place: [1, 1], name: "urgent, important", hint: "start these first" }, { place: [0, 1], name: "important", hint: "important, not urgent: give it a time" },
  { place: [1, 0], name: "urgent", hint: "urgent, not important: quick, or hand it on" }, { place: [0, 0], name: "neither", hint: "let it go, or keep it for a slow day" }];
const NEXT_FEW = 3;
const graded = (j: Judgment | null): Place | null => (j ? [+(j.urgent >= 2), +(j.important >= 2)] : null);
export const quadrantOf = (place: Place | null): number => (place ? QUADRANTS.findIndex((q) => q.place[0] === place[0] && q.place[1] === place[1]) : QUADRANTS.length);

/** Every item. What the rail shows already (a session blocked in its terminal, a job waiting on a touch, a turn to read) is none, and an
 * appointment is a time to be somewhere (`appointments`). `marking` holds each mark sent and not yet answered, laid over the hub's. */
export function items(units: readonly Placed[], read: Read, marking: ReadonlyMap<string, Mark>, now: number): Item[] {
  const item = (host: string, local: string, as: unknown[], of: Omit<Item, "id" | "host" | "local" | "sig" | "judgment" | "dismissed" | "placed" | "place" | "score">): Item => {
    const id = `${host}\u0000${local}`, sig = JSON.stringify(as), kept = marking.get(id) ?? read.queue[id], mark = kept?.sig === sig ? kept : {};
    const judgment = read.judged[local] ?? null;
    return { ...of, id, host, local, sig, judgment, dismissed: !!mark.dismissed, placed: !!mark.place, place: mark.place ?? graded(judgment), score: judgment ? judgment.urgent + judgment.important : 0 };
  };
  const asked = units.filter((u) => u.session && !u.unreachable && ["idle", "busy", "waiting"].includes(u.state)).flatMap((u) => (u.asks ?? []).map((a) =>
    item(u.host, `${keyOf(u.unit)}/${a.handle}`, [a.headline, a.options.map((o) => o.letter), a.written],
      { ...a, title: a.headline, u, project: u.project || "no project", context: u.title, since: a.written || u.last || u.started || now })));
  return [...asked, ...read.life.items.filter((l) => !l.at).map((l) => item(l.host, `life/${l.id}`, [l.title, l.due],
    { kind: "life", source: l.source, project: lifeName(l.source), context: lifeName(l.source), title: escaped(l.title), detail: escaped(l.detail ?? ""), due: l.due ?? null, since: l.due ?? now }))];
}

/** Those of the next two days still ahead, at their time, apart from what is ranked. */
export const appointments = (read: Read, now: number) => read.life.items.filter((l) => l.at && l.at > now - 15 * MIN).sort((a, b) => a.at! - b.at!);
/** What still waits, of one project or source where one is picked, by where it sits, the higher graded first, then the one waiting longest. */
export const waiting = (all: readonly Item[], project = ""): Item[] => all.filter((i) => !i.dismissed && (!project || i.project === project))
  .sort((a, b) => quadrantOf(a.place) - quadrantOf(b.place) || b.score - a.score || a.since - b.since);
export const nextOf = (list: readonly Item[]): Item[] => list.filter((i) => quadrantOf(i.place) < 3).slice(0, NEXT_FEW);

/** `kept`, with the change laid over it where it still holds of the item. */
export const marked = (i: Item, kept: Mark | undefined, change: Mark): Mark => ({ ...(kept?.sig === i.sig ? kept : {}), ...change, sig: i.sig });
/** The marks still under way once `mark` is answered: one made of the item meanwhile stays, laid over the hub's until its own answer. */
export const stillMarking = (marking: ReadonlyMap<string, Mark>, id: string, mark: Mark): ReadonlyMap<string, Mark> => new Map([...marking].filter(([of, m]) => of !== id || m !== mark));
/** A host answers a mark with every mark it keeps, which replace what the tab had of that host's. */
export const answered = (queue: Read["queue"], host: string, marks: Record<string, Mark>): Read["queue"] => ({
  ...Object.fromEntries(Object.entries(queue).filter(([id]) => !id.startsWith(`${host}\u0000`))), ...Object.fromEntries(Object.entries(marks).map(([id, m]) => [`${host}\u0000${id}`, m])) });
/** The one let go last, by its mark, as a reload leaves it. */
export const lastLetGo = (all: readonly Item[], queue: Read["queue"]): Item | undefined =>
  all.filter((i) => i.dismissed).sort((a, b) => (queue[b.id]?.at ?? 0) - (queue[a.id]?.at ?? 0))[0];
/** Once `id` is answered or let go, the one in hand is the one after it, the last's being the one before. */
export const after = (list: readonly Item[], id: string): string | null => { const at = list.findIndex((i) => i.id === id); return (list[at + 1] ?? list[at - 1])?.id ?? null; };

/** The line the session page's own batch sends for an answer: the handle, then the letter or the words. */
export const answerOf = (i: Item, words: string): string => `${i.handle}: ${words}`;
/** Its session's pane takes words. */
export const typeable = (i: Item): boolean => i.kind !== "life" && i.u?.state === "idle";

/** What a press does, by the item's id: `hand` takes it in hand, `option` puts the letter's answer in its field, `send` sends the field. */
export type QueueDo =
  | { hand: string } | { option: string; letter: string } | { send: string } | { upload: string } | { done: string } | { enter: string } | { pane: string } | { open: string }
  | { letGo: string } | { back: string | null } | { place: string; quadrant: number | null } | { field: string } | { view: "plan" | "next" } | { project: string } | { close: true };

const HELD = ["j", "k", "ArrowDown", "ArrowUp"];
/** What a key does on the list, the item `hand` in hand; null where the key is none of the list's, "nothing" where it is and does nothing now.
 * Held down, only a move repeats: x would let go of one after another. */
export function queueKey(key: string, { list, hand, view, repeat = false }: { list: readonly Item[]; hand: string | null; view: "plan" | "next"; repeat?: boolean }): QueueDo | "nothing" | null {
  const at = list.findIndex((x) => x.id === hand), i = list[at];
  const move = (step: number): QueueDo | null => { const to = list[Math.max(0, Math.min(list.length - 1, at + step))]; return to ? { hand: to.id } : null; };
  const own = (does: (i: Item) => QueueDo | null): QueueDo | null => (i ? does(i) : null), place = (quadrant: number | null) => own(({ id }) => ({ place: id, quadrant }));
  const keys: Record<string, () => QueueDo | null> = {
    j: () => move(1), ArrowDown: () => move(1), k: () => move(-1), ArrowUp: () => move(-1), Enter: () => own(({ id }) => ({ enter: id })),
    g: () => own((x) => (x.kind === "life" ? null : { pane: x.id })), v: () => own(({ id }) => ({ open: id })), x: () => own(({ id }) => ({ letGo: id })), u: () => ({ back: null }),
    r: () => own(({ id }) => ({ field: id })), o: () => own((x) => (x.kind === "todo" && typeable(x) ? { done: x.id } : null)), p: () => ({ view: view === "plan" ? "next" : "plan" }),
    1: () => place(0), 2: () => place(1), 3: () => place(2), 4: () => place(3), 0: () => place(null),
  };
  if (Object.hasOwn(keys, key)) return (repeat && !HELD.includes(key) ? null : keys[key]!()) ?? "nothing";
  return i && i.options?.some((o) => o.letter === key) ? (typeable(i) ? { option: i.id, letter: key } : "nothing") : null;
}

// ---- in words

export const agoWords = (t: number, now: number): string => { const s = now - t; return s < HOUR ? `${Math.max(1, Math.round(s / MIN))} min` : s < 48 * HOUR ? `${Math.round(s / HOUR)} h` : `${Math.round(s / 86400)} d`; };
export const untilWords = (t: number, now: number): string => (t < now ? `${agoWords(t, now)} ago` : `in ${agoWords(now, t)}`);
export const whenWords = (i: Item, now: number): string =>
  i.kind !== "life" ? `waiting ${agoWords(i.since, now)}` : !i.due ? "" : i.due < now ? `overdue ${agoWords(i.due, now)}` : `due ${untilWords(i.due, now)}`;
export const dayTime = (t: number, now: number): string => {
  const d = new Date(t * 1000);
  return `${d.toDateString() === new Date(now * 1000).toDateString() ? "today" : d.toLocaleDateString([], { weekday: "short" })} ${clock(t * 1000)}`;
};
export const gradeWords = (i: Item): string => i.placed ? `placed here by you; 0 puts it where ${i.judgment ? "its judgment has it" : "it was, unjudged"}`
  : i.judgment ? `urgent ${i.judgment.urgent} of 3, important ${i.judgment.important} of 3${i.judgment.why ? `: ${i.judgment.why}` : ""}` : "not judged yet: 1 to 4 places it";
