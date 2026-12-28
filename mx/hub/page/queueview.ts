// What waits on you, drawn in the home under its first entry and over any view (ctrl+alt+space): the few to start now, or the matrix to plan on.
import { icon, QUEUE_ICONS } from "./icons.ts";
import type { Whole } from "./reading.ts";
import { agoWords, answerOf, appointments, dayTime, gradeWords, lifeName, nextOf, QUADRANTS, quadrantOf, typeable, untilWords, waiting, whenWords, type Item, type QueueDo } from "./queue.ts";
import { mark } from "./sessions.ts";
import { h, plain, type El } from "./view.ts";

type Part = El<QueueDo>;
export interface Queue {
  all: readonly Item[];
  read: Pick<Whole, "queue" | "life" | "judged" | "judgedFailed">;
  view: "plan" | "next";
  /** The project or source picked, "" for every one. */
  project: string;
  /** The item in hand, or the list's first where it is not in it (`inHand`). */
  hand: string | null;
  /** What was typed into its session's pane, and why the hub refused, each by the item. */
  sent: ReadonlyMap<string, { at: number; text: string }>;
  failed: ReadonlyMap<string, string>;
  current: string | null;
  now: number;
  /** A link of an item's session, where its hub serves it. */
  url: (href: string, host: string) => string;
}

/** The list the keys move along, and the item of it in hand. */
export const listOf = (q: Queue): Item[] => { const list = waiting(q.all, q.project); return q.view === "plan" ? list : nextOf(list); };
export const inHand = (q: Queue): Item | undefined => { const list = listOf(q); return list.find((i) => i.id === q.hand) ?? list[0]; };

const kept = <T>(xs: (T | false | null | undefined | "" | 0)[]): T[] => xs.filter((x): x is T => !!x);
/** A key, shown beside its control while ctrl is held alone. */
const cap = (key: string): Part => h("kbd", { className: "q-k", textContent: key });
const line = (textContent: string, className = "q-said", title?: string): Part => h("p", { className, textContent, ...(title && { title }) });
const glyph = (name: keyof typeof QUEUE_ICONS): Part => icon(QUEUE_ICONS[name], "i");
const button = (name: keyof typeof QUEUE_ICONS, label: string, title: string, does: QueueDo, className = "", key?: string): Part =>
  h("button", { className: `q-btn ${className}`, title, do: does }, glyph(name), h("span", { textContent: label }), ...(key ? [cap(key)] : []));

function markOf(q: Queue, i: Item): Part {
  const drawn = i.u ? mark(i.u, q.current) : h("span", { className: "mark", dataset: { life: i.source! } });
  return { ...drawn, props: { ...drawn.props, className: "mark q-mark" } };
}
/** Why it is where it is, and the first small step into it. */
const judged = (i: Item): Part[] => i.judgment ? kept([i.judgment.why && line(i.judgment.why, "q-why"),
  i.judgment.step && h("p", { className: "q-step", title: "the first small step into it" }, h("span", {}, glyph("step")), i.judgment.step)])
  : [line(i.placed ? "placed by you, not judged" : "not judged yet", "q-why unjudged")];
const KINDS: Record<string, string> = { question: "question", todo: "to do" };
const head = (q: Queue, i: Item): Part[] => [line(kept([i.kind === "life" ? i.context : i.project, KINDS[i.kind], whenWords(i, q.now)]).join(" · "), "q"),
  h("h3", { className: "q-head", innerHTML: i.title }), ...judged(i)];

/** What it asks, its recap and the artefacts it leans on as its session page shows them, its options, a field typed straight into its
 * session's pane, and its actions. The field, whose words outlive a redraw, is the shell's to put in the slot. */
function answer(q: Queue, i: Item): Part {
  const can = typeable(i), life = i.kind === "life", sent = q.sent.get(i.id), failed = q.failed.get(i.id);
  return h("div", { className: "q-answer" }, ...kept<Part>([
    i.detail && h("p", { className: "q-detail", innerHTML: i.detail }), i.recap && h("div", { className: "q-recap prose", innerHTML: i.recap }),
    i.links?.length && h("div", { className: "q-links" }, ...i.links.map((l, n) => h<QueueDo>("a", { href: q.url(l.href, i.host), target: "_blank", rel: "noopener", title: `opens ${plain(l.text)} in a tab of its own` },
      h("span", {}, glyph("open")), h("span", { textContent: l.text }), ...(n ? [] : [cap("v")])))),
    i.options?.length && h("div", { className: "q-options" }, ...i.options.map((o) => h<QueueDo>("button", { className: "q-opt", do: { option: i.id, letter: o.letter },
      title: `puts "${answerOf(i, o.letter)}" in the field, for your words after it; ctrl+enter sends it` }, h("b", { textContent: o.letter }), h("span", { innerHTML: o.text })))),
    can && h("slot", { dataset: { field: i.id } }), !can && !life && line("The session is at work: its pane takes words once its turn ends."),
    sent && line(`sent ${q.now - sent.at < 60 ? "just now" : `${agoWords(sent.at, q.now)} ago`}: ${sent.text}`), failed && line(`not sent: ${failed}`, "q-said bad"),
    h("div", { className: "q-acts" }, ...kept([
      can && button("send", "send", "types what the field holds into the session's pane, and presses Enter", { send: i.id }, "solid", "ctrl+enter"),
      can && button("attach", "upload", "a file from this device, which goes into the field as the path the hub saved it under", { upload: i.id }),
      can && i.kind === "todo" && button("done", "done", `tells the session it is done: types "${answerOf(i, "done")}"`, { done: i.id }, "", "o"),
      !life && button("enter", "switch in", "into the session: its page, and its box to type in", { enter: i.id }, "", "enter"),
      !life && button("pane", "pane", "moves your terminal to the session's tmux pane", { pane: i.id }, "ghost", "g"),
      button("x", "let go", `off the list until it changes${life ? "" : "; the session is not told"}`, { letGo: i.id }, "ghost", "x")])),
  ]));
}

function unread({ life, judgedFailed }: Queue["read"]): Part[] {
  return kept([life.failed.length && line(`lifelog listed nothing from ${life.failed.map((f) => lifeName(f.source)).join(", ")}`, "q-said bad", life.failed.map((f) => `${f.source}: ${f.why}`).join("\n")),
    judgedFailed.length && line("some judgments could not be read", "q-said bad", judgedFailed.join("\n"))]);
}
const top = (title: string, says: string, other: Part): Part => h("div", { className: "q-top" }, h("div", {}, h("h2", { textContent: title }), line(says, "q")), other);

/** The few judged worth starting now, each with why and its first step, the one in hand open; the rest are the plan's. */
function nextView(q: Queue): Part[] {
  const list = waiting(q.all, q.project), next = nextOf(list), hand = inHand(q), rest = list.length - next.length, unjudged = list.filter((i) => !i.place).length;
  const ahead = appointments(q.read, q.now);
  const card = (i: Item) => h<QueueDo>("article", { className: kept(["q-card", i === hand && "current", q.sent.has(i.id) && "sent"]).join(" "), dataset: { id: i.id } },
    h("div", { className: "q-crow", role: "button", title: i === hand ? gradeWords(i) : `${gradeWords(i)}; a click opens it`, do: { hand: i.id } },
      markOf(q, i), h("span", { className: "q-crow-text" }, ...head(q, i)), ...(i === hand ? [cap("j k")] : [])), ...(i === hand ? [answer(q, i)] : []));
  return [
    top("waiting on you", next.length ? `${next.length} to start now${rest ? `, ${rest} more in the plan` : ""}${unjudged ? `, ${unjudged} not judged` : ""}` : `${list.length} wait, ${unjudged} of them not judged`,
      button("plan", "plan", "every item on the urgent × important matrix, where you place an item or let it go", { view: "plan" }, "", "p")),
    ...(ahead.length ? [h<QueueDo>("div", { className: "q-appts" }, ...ahead.map((a) => h("span", { className: "q-appt", title: `${a.detail}, ${untilWords(a.at!, q.now)}` },
      h("b", { className: "v-num", textContent: dayTime(a.at!, q.now) }), h("span", { textContent: a.title }))))] : []), ...unread(q.read),
    next.length ? h("div", { className: "q-cards" }, ...next.map(card))
      : line(list.length ? "Nothing judged is worth starting now. The plan holds the rest: place an item there to bring it here." : "Nothing waits on you.", "q-empty")];
}

/** Every item on the matrix, the unjudged apart, the item in hand beside them. An element with a `data-drop` takes a row dragged onto it to
 * that quadrant, or out of every one. */
function planView(q: Queue): Part[] {
  const list = waiting(q.all, q.project), hand = inHand(q), unjudged = list.filter((i) => !i.place), gone = q.all.filter((i) => i.dismissed);
  // a div, not a button: Chromium starts no drag from a button
  const row = (i: Item) => h<QueueDo>("div", { role: "button", className: kept(["q-drow", i === hand && "current", q.sent.has(i.id) && "sent"]).join(" "), draggable: true, dataset: { id: i.id }, title: gradeWords(i), do: { hand: i.id } },
    markOf(q, i), h("span", { className: "q-title", innerHTML: i.title }), ...(i === hand ? [cap("j k")] : []),
    h("span", { className: "q-meta", textContent: kept([i.kind === "life" ? i.context : i.project, whenWords(i, q.now)]).join(" · ") }));
  const held = (className: string, drop: string, title: string, name: string, key: string | null, here: Item[]) => h<QueueDo>("section", { className, dataset: { drop } },
    h("h3", { className: "q", title }, h("span", { className: "qd-name", textContent: name }), ...(key ? [cap(key)] : []), h("span", { className: "qd-sum", textContent: here.length || "" })), ...here.map(row));
  return [
    top("plan", `${list.length} wait on you${unjudged.length ? `, ${unjudged.length} not judged` : ""}`, button("next", "next", "the few to start now, each with why and its first step", { view: "next" }, "", "p")),
    ...filter(q), ...unread(q.read),
    h("div", { className: "qd-body" }, h("div", {},
      h("div", { className: "qd-grid" }, ...QUADRANTS.map(({ name, hint }, n) => held("qd-q", String(n), `${hint}. Drag an item here, or ${n + 1} moves the highlighted one`, name, String(n + 1), list.filter((i) => quadrantOf(i.place) === n)))),
      ...(unjudged.length ? [held("qd-unjudged", "", "what no judgment places yet: 1 to 4 places the highlighted one", "not judged", null, unjudged)] : [])),
    h("div", { className: "q-hand" }, ...(hand ? [...head(q, hand), answer(q, hand)] : [line("Nothing waits on you.", "q-empty")]),
      ...(gone.length ? [h<QueueDo>("details", { className: "q-dismissed" }, h("summary", { className: "q", textContent: `${gone.length} let go`, title: "what you let go; each comes back on its own once it changes" }),
        ...gone.map((i) => h<QueueDo>("div", { className: "q-gone" }, h("span", { innerHTML: i.title }), button("undo", "back", "back on the list", { back: i.id }, "ghost"))))] : [])))];
}
/** Each project and source with something waiting, where there are several: a click shows it alone, or every one again. */
function filter(q: Queue): Part[] {
  const live = q.all.filter((i) => !i.dismissed), projects = [...new Set(live.map((i) => i.project))].sort();
  return projects.length < 2 ? [] : [h("div", { className: "q-controls" }, ...projects.map((p) => {
    const on = q.project === p;
    return h<QueueDo>("button", { className: `q-pill${on ? " on" : ""}`, title: on ? "every project and source again" : `only what ${p} holds`, do: { project: on ? "" : p } },
      p, h("span", { className: "n", textContent: ` ${live.filter((i) => i.project === p).length}` }));
  }))];
}
export const queueView = (q: Queue): Part[] => (q.view === "plan" ? planView(q) : nextView(q));

/** What is picked on the home where the queue is, which no repo is named. */
export const QUEUE = "\u0000queue";
/** The home's first entry, there while anything waits, an item let go or an appointment included. */
export function queueEntry(q: Pick<Queue, "all" | "read" | "now">, picked: boolean): El<{ pick: string }>[] {
  if (!holds(q)) return [];
  const list = waiting(q.all), next = nextOf(list).length;
  return [h("button", { className: `queue-entry${picked ? " current" : ""}`, do: { pick: QUEUE },
    title: `${list.length} wait on you, ${list.filter((i) => i.place).length} of them judged: the few to start now first, the rest one key away. ctrl+alt+space opens it over any view` },
  h("span", { textContent: "waiting on you" }), h("span", { className: next ? "q new" : "q", textContent: next ? `${next} now · ${list.length}` : list.length || "" })), h("div", { className: "sep" })];
}
export const holds = (q: Pick<Queue, "all" | "read" | "now">): boolean => q.all.length > 0 || appointments(q.read, q.now).length > 0;
/** What of the list and what is said of it shows, to redraw only where that changed. */
export const shownOf = (q: Queue): string => JSON.stringify([q.all.map((i) => [i.id, i.sig, i.dismissed, i.place, i.judgment, i.u?.state]), appointments(q.read, q.now).map((a) => a.id), q.read.life.failed,
  q.read.judgedFailed, q.hand, q.view, q.project, [...q.sent.keys()], [...q.failed], Math.floor(q.now / 60)]);
