// What waits on you, drawn in the home under its first entry and over any view (ctrl+alt+space): the few to start now, or the matrix to plan on.
import { icon, QUEUE_ICONS } from "./icons.ts";
import type { Whole } from "./reading.ts";
import { agoWords, answerOf, appointments, atWords, AWAY, awayWords, dayTime, doneKey, gradeWords, heldTo, leftOut, lifeName, likely, nextOf, pastDeadline, QUADRANTS, quadrantOf, stands, stillIs, stopName, stopWords, typeable, unranked, untilWords, waiting,
  whenWords, type Item, type Later, type QueueDo } from "./queue.ts";
import { ring, standing, type Asked } from "./ranking.ts";
import { mark } from "./sessions.ts";
import { type El, h, kept, plain } from "./view.ts";

type Part = El<QueueDo>;
/** What is folded under the list: what it leaves out, and what is off it. */
export const FOLDS = ["left", "away"] as const;
export type Fold = (typeof FOLDS)[number];
export interface Queue {
  all: readonly Item[];
  read: Pick<Whole, "queue" | "life" | "tracked" | "judged" | "judgedFailed" | "ranking">;
  /** A ranking asked for, until it begins. */
  asked: Asked | null;
  view: "plan" | "next";
  /** The project or source picked, "" for every one. */
  project: string;
  /** The item in hand, or the list's first where it is not in it (`inHand`). */
  hand: string | null;
  /** The item being put off, and which folds under the list are open. */
  later: Later | null;
  unfolded: ReadonlySet<Fold>;
  /** What was typed into its session's pane, and what the hub refused and why, each by the item. */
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

/** A key, shown beside its control while ctrl is held alone. */
const cap = (key: string): Part => h("kbd", { className: "q-k", textContent: key });
const line = (textContent: string, className = "q-said", title?: string): Part => h("p", { className, textContent, ...(title && { title }) });
const glyph = (name: keyof typeof QUEUE_ICONS): Part => icon(QUEUE_ICONS[name], "i");
const button = (name: keyof typeof QUEUE_ICONS, label: string, title: string, does: QueueDo, className = "", key?: string): Part =>
  h("button", { className: `q-btn ${className}`, title, do: does }, glyph(name), ...(label ? [h("span", { textContent: label })] : []), ...(key ? [cap(key)] : []));

function markOf(q: Queue, i: Item): Part {
  const drawn = i.u ? mark(i.u, q.current) : h("span", { className: "mark", dataset: { life: i.source ?? i.kind } });
  return { ...drawn, props: { ...drawn.props, className: "mark q-mark" } };
}
/** Why it is where it is, and the first small step into it. */
const judged = (i: Item): Part[] => i.judgment ? kept([i.judgment.why && line(i.judgment.why, "q-why"),
  i.judgment.step && h("p", { className: "q-step", title: "the first small step into it" }, h("span", {}, glyph("step")), i.judgment.step)])
  : [line(i.placed ? "placed by you, not ranked yet" : "not ranked yet", "q-why unjudged")];
const KINDS: Record<string, string> = { question: "question", todo: "to do", ticket: "ticket" };
const meta = (q: Queue, i: Item): string => kept([i.kind === "life" ? i.context : i.project, KINDS[i.kind], whenWords(i, q.now)]).join(" · ");
const head = (q: Queue, i: Item): Part[] => [line(meta(q, i), "q"),
  h("h3", { className: "q-head", innerHTML: i.title }), ...judged(i)];

/** What it asks, its recap and the artefacts it leans on as its session page shows them, its options, a field whose words go into
 * its session's pane, or with "done", and its actions. The fields, whose words outlive a redraw, and the file picker are the shell's to put in the slots. */
function answer(q: Queue, i: Item): Part {
  const can = typeable(i), sent = q.sent.get(i.id), failed = q.failed.get(i.id);
  return h("div", { className: "q-answer" }, ...kept<Part>([
    i.detail && h("p", { className: "q-detail", innerHTML: i.detail }), i.recap && h("div", { className: "q-recap prose", innerHTML: i.recap }),
    i.links?.length && h("div", { className: "q-links" }, ...i.links.map((l, n) => h<QueueDo>("a", { href: q.url(l.href, i.host), target: "_blank", rel: "noopener", title: `opens ${plain(l.text)} in a tab of its own` },
      h("span", {}, glyph("open")), h("span", { textContent: l.text }), ...(n ? [] : [cap("v")])))),
    i.options?.length && h("div", { className: "q-options" }, ...i.options.map((o) => h<QueueDo>("button", { className: "q-opt", do: { option: i.id, letter: o.letter },
      title: `puts "${answerOf(i, o.letter)}" in the field, for your words after it; ctrl+enter sends it` }, h("b", { textContent: o.letter }), h("span", {}, h("span", { innerHTML: o.text }), ...(o.pick ? [h("span", { className: "q-pick", textContent: "my pick" })] : []))))),
    i.pick && h("div", { className: "q-would", innerHTML: i.pick }),
    h("slot", { dataset: { field: i.id } }), can && h("slot", { dataset: { files: i.id } }), !can && i.u && line("The session is at work: it takes an answer once its turn ends."),
    sent && line(`sent ${q.now - sent.at < 60 ? "just now" : `${agoWords(sent.at, q.now)} ago`}: ${sent.text}`), failed && line(failed, "q-said bad"),
    ...(q.later?.id === i.id ? times(q.later, i, q.now) : [h<QueueDo>("div", { className: "q-acts" }, ...kept([
      can && button("send", "send", "types what the field holds into the session's pane, and presses Enter", { send: i.id }, "solid", "ctrl+enter"),
      can && button("attach", "upload", "a file from this device, which goes into the field as the path the hub saved it under", { upload: i.id }),
      button("done", "done", i.kind === "life" ? `off the list, what the field holds kept as a word on it; it is still ${stillIs(i)}`
        : i.tracked ? "off the list; what the field holds is your word on it, which the hypervisor carries out at its next ranking" : `tells the session: types "${answerOf(i, "done")}" and what the field holds after it`, { done: i.id }, "", doneKey(i)),
      button("skip", "skip", "to the foot of the list, for this sitting", { skip: i.id }, "", "s"),
      button("later", "later", "off the list until a time you pick, or until it changes", { later: i.id }, "", "l"),
      i.u && button("enter", "switch in", "into the session: its page, and its box to type in", { enter: i.id }, "", "enter"),
      i.u && button("pane", "pane", "moves your terminal to the session's tmux pane", { pane: i.id }, "ghost", "g"),
      button("x", "let go", `off the list until it changes${i.u ? "; the session is not told" : ""}`, { letGo: i.id }, "ghost", "x")]))]),
  ]));
}
/** The times to put it off to, as stops on one line in the place of its buttons. */
function times({ times, other, late }: Later, i: Item, now: number): Part[] {
  const marked = likely(i, times, now);
  return kept([
    h("div", { className: "q-time", role: "group", ariaLabel: "until when" }, ...times.map(({ name, until }, n) => {
      const tooLate = !!until && pastDeadline(i, until, now);
      return h<QueueDo>("button", { className: kept(["q-stop", n === marked && "likely", tooLate && "late"]).join(" "), disabled: !until, do: { putOff: i.id, until: until ?? 0 },
        title: until ? `off the list until ${atWords(until, now)}${tooLate ? `, after its deadline, ${atWords(i.due!, now)}` : ""}` : "it has begun" },
      h("b", { textContent: n + 1 }), h("span", {}, stopName(name), ...(n === marked ? [cap("l")] : [])), h("small", { textContent: !until ? "now" : tooLate ? "too late" : stopWords(until, now) }));
    }), button("date", "", "any other time", { otherTime: i.id }, "ghost", "t"), button("back", "", "leaves it as it is", { closeLater: i.id }, "ghost", "esc")),
    other && h("div", { className: "q-acts" }, h("slot", { dataset: { when: i.id } }), button("later", "put off", "off the list until then", { typedTime: i.id }, "", "enter")),
    late && h("p", { className: "q-said bad", role: "alert" }, `${atWords(late, now)} is after its deadline, ${atWords(i.due!, now)}. `,
      button("later", "put off all the same", "off the list until then, past its deadline", { putOff: i.id, until: late }, "", "enter"))]);
}

function unread({ read: { life, tracked, judgedFailed }, now }: Queue): Part[] {
  const stale = (name: string, f: { why: string; read?: number | null }) => f.read && line(`${name} cannot be read now: its items are from ${atWords(f.read, now)}`, "q-said bad", f.why);
  const missing = tracked.failed.filter((f) => !f.read), aside = life.failed.filter((f) => f.of);
  return kept([...life.failed.filter((f) => !f.of).map((f) => stale(lifeName(f.source), f) || line(`lifelog listed nothing from ${lifeName(f.source)}`, "q-said bad", f.why)),
    aside.length && line(`the unfinished work set aside by ${aside.map((f) => f.of).join(", ")} could not be read`, "q-said bad", aside.map((f) => `${f.of}: ${f.why}`).join("\n")),
    ...tracked.failed.map((f) => stale(f.source, f)),
    missing.length && line(`not read: ${missing.map((f) => f.source).join(", ")}`, "q-said bad", missing.map((f) => f.why).join("\n")),
    judgedFailed.length && line("some judgments could not be read", "q-said bad", judgedFailed.join("\n"))]);
}
/** The line over the list in either view: what it is and how much waits, then every control of the list as a whole. */
const top = (q: Queue, title: string, says: string, swap: Part): Part => h("div", { className: "q-top" }, h("div", {}, h("h2", { textContent: title }), line(says, "q")),
  h("div", { className: "q-does" }, ...rank(q), ...filter(q), swap));
/** The ranking, and a press that has it run now, which starts what ranks where it is off. */
function rank({ read: { ranking }, asked, now }: Queue): Part[] {
  if (!ranking) return [];
  const { state, full, label, when, title } = standing(ranking, asked, now);
  return [h<QueueDo>("button", { className: "q-btn q-rank", dataset: { state }, title, do: { rank: true } }, ring(full), h("span", { textContent: label }), ...(when ? [h("span", { className: "q-due", textContent: when })] : []), cap("n"))];
}

/** The few judged worth starting now, each with why and its first step, the one in hand open; the rest are the plan's. */
function nextView(q: Queue): Part[] {
  const list = waiting(q.all, q.project), next = nextOf(list), hand = inHand(q), rest = list.length - next.length, without = unranked(list);
  const ahead = appointments(q.read, q.now);
  const card = (i: Item) => h<QueueDo>("article", { className: kept(["q-card", i === hand && "current", q.sent.has(i.id) && "sent"]).join(" "), dataset: { id: i.id } },
    h("div", { className: "q-crow", role: "button", title: i === hand ? gradeWords(i) : `${gradeWords(i)}; a click opens it`, do: { hand: i.id } },
      markOf(q, i), h("span", { className: "q-crow-text" }, ...head(q, i)), ...(i === hand ? [cap("j k")] : [])), ...(i === hand ? [answer(q, i)] : []));
  return [
    top(q, "waiting on you", next.length ? `${next.length} to start now${rest ? `, ${rest} more in the plan` : ""}${without ? `, ${without} not ranked yet` : ""}` : `${list.length} wait, ${without} of them not ranked yet`,
      button("plan", "plan", "every item on the urgent × important matrix, where you place an item or let it go", { view: "plan" }, "", "p")),
    ...(ahead.length ? [h<QueueDo>("div", { className: "q-appts" }, ...ahead.map((a) => h("span", { className: "q-appt", title: `${a.detail}, ${untilWords(a.at!, q.now)}` },
      h("b", { className: "v-num", textContent: dayTime(a.at!, q.now) }), h("span", { textContent: a.title }))))] : []), ...unread(q),
    next.length ? h("div", { className: "q-cards" }, ...next.map(card))
      : line(list.length ? "Nothing ranked is worth starting now. The plan holds the rest: place an item there to bring it here." : "Nothing waits on you.", "q-empty"), ...leftLine(q), ...awayLine(q)];
}

/** Every item on the matrix, the unplaced apart, the item in hand beside them. An element with a `data-drop` takes a row dragged onto it to
 * that quadrant, or out of every one. */
function planView(q: Queue): Part[] {
  const list = waiting(q.all, q.project), hand = inHand(q), unplaced = list.filter((i) => !i.place), without = unranked(list);
  // a div, not a button: Chromium starts no drag from a button
  const row = (i: Item) => h<QueueDo>("div", { role: "button", className: kept(["q-drow", i === hand && "current", q.sent.has(i.id) && "sent"]).join(" "), draggable: true, dataset: { id: i.id }, title: gradeWords(i), do: { hand: i.id } },
    markOf(q, i), h("span", { className: "q-title", innerHTML: i.title }), ...(i === hand ? [cap("j k")] : []),
    h("span", { className: "q-meta", textContent: kept([i.kind === "life" ? i.context : i.project, whenWords(i, q.now)]).join(" · ") }));
  const held = (className: string, drop: string, title: string, name: string, key: string | null, here: Item[]) => h<QueueDo>("section", { className, dataset: { drop } },
    h("h3", { className: "q", title }, h("span", { className: "qd-name", textContent: name }), ...(key ? [cap(key)] : []), h("span", { className: "qd-sum", textContent: here.length || "" })), ...here.map(row));
  return [
    top(q, "plan", `${list.length} wait on you${without ? `, ${without} not ranked yet` : ""}`, button("next", "next", "the few to start now, each with why and its first step", { view: "next" }, "", "p")),
    ...unread(q),
    h("div", { className: "qd-body" }, h("div", {},
      h("div", { className: "qd-grid" }, ...QUADRANTS.map(({ name, hint }, n) => held("qd-q", String(n), `${hint}. Drag an item here, or ${n + 1} moves the highlighted one`, name, String(n + 1), list.filter((i) => quadrantOf(i.place) === n)))),
      ...(unplaced.length ? [held("qd-unjudged", "", "what came since the last ranking: 1 to 4 places the highlighted one", "not ranked yet", null, unplaced)] : [])),
    h("div", { className: "q-hand" }, ...(hand ? [...head(q, hand), answer(q, hand)] : [line("Nothing waits on you.", "q-empty")]),
      ...leftLine(q), ...awayLine(q)))];
}
const fold = (q: Queue, name: Fold, says: string, title: string, rows: Part[]): Part => h<QueueDo>("details", { className: "q-away", open: q.unfolded.has(name), dataset: { fold: name } },
  h("summary", { className: "q", title }, says, cap("o O")), ...rows);
/** What the list leaves out, each with why and its way onto it. */
function leftLine(q: Queue): Part[] {
  const judged = leftOut(q.all), unjudged = q.all.filter((i) => i.left && !i.away).length - judged.length;
  return judged.length || unjudged ? [fold(q, "left", kept([judged.length && `${judged.length} left out`, unjudged && `${unjudged} more not ranked yet`]).join(", "), "worth less of your time than what the list holds, by the last ranking",
    judged.map((i) => h<QueueDo>("div", { className: "q-gone", dataset: { id: i.id } },
      h("span", { title: gradeWords(i) }, i.links?.[0] ? h("a", { href: q.url(i.links[0].href, i.host), target: "_blank", rel: "noopener", innerHTML: i.title }) : h("span", { innerHTML: i.title }),
        h("span", { className: "q", textContent: ` ${meta(q, i)}` }), ...(i.judgment!.why ? [h("span", { className: "q-why", textContent: i.judgment!.why })] : [])),
      button("enter", "put on the list", "among what is important and not urgent, where it stays until you place it anew or it changes", { place: i.id, quadrant: 1 }, "ghost"))))] : [];
}
/** What is off the list, the next to come back first, the rest by the act, the newest first. */
function awayLine(q: Queue): Part[] {
  const until = (i: Item) => i.until ?? Number.MAX_VALUE, away = q.all.filter((i) => i.away).sort((a, b) => until(a) - until(b) || b.actedAt - a.actedAt);
  const counts = Object.entries(AWAY).flatMap(([act, words]) => { const n = away.filter((i) => i.act === act).length; return n ? [`${n} ${words}`] : []; });
  return away.length ? [fold(q, "away", counts.join(", "), "off the list: each comes back at its time, or once it changes",
    away.map((i) => h<QueueDo>("div", { className: "q-gone" }, h("span", {}, h("span", { innerHTML: i.title }), h("span", { className: "q", textContent: ` ${awayWords(i, q.now)}` })),
      button("undo", "take back", "on the list again; a session told it is done is told it is not", { back: i.id }, "ghost"))))] : [];
}
/** Each project and source with something waiting, where there are several: a click shows it alone, or every one again. */
function filter(q: Queue): Part[] {
  const live = q.all.filter(stands), held = heldTo(q.all, q.project), projects = [...new Set(live.map((i) => i.project))].sort();
  return projects.length < 2 ? [] : [h("div", { className: "q-where" }, ...projects.map((p) => {
    const on = held === p;
    return h<QueueDo>("button", { className: `q-pill${on ? " on" : ""}`, title: on ? "every project and source again" : `only what ${p} holds`, do: { project: on ? "" : p } },
      p, h("span", { className: "n", textContent: ` ${live.filter((i) => i.project === p).length}` }));
  }))];
}
export const queueView = (q: Queue): Part[] => (q.view === "plan" ? planView(q) : nextView(q));

/** What is picked on the home where the queue is, which no repo is named. */
export const QUEUE = "\u0000queue";
/** The home's first entry, there while anything waits, an item off the list or an appointment included. */
export function queueEntry(q: Pick<Queue, "all" | "read" | "project" | "now">, picked: boolean): El<{ pick: string }>[] {
  if (!holds(q)) return [];
  const list = waiting(q.all, q.project), next = nextOf(list).length;
  return [h("button", { className: `queue-entry${picked ? " current" : ""}`, do: { pick: QUEUE },
    title: `${list.length} wait on you, ${list.length - unranked(list)} of them ranked: the few to start now first, the rest one key away. ctrl+alt+space opens it over any view` },
  h("span", { textContent: "waiting on you" }), h("span", { className: next ? "q new" : "q", textContent: next ? `${next} now · ${list.length}` : list.length || "" })), h("div", { className: "sep" })];
}
export const holds = (q: Pick<Queue, "all" | "read" | "now">): boolean => q.all.length > 0 || appointments(q.read, q.now).length > 0;
/** What of the list and what is said of it shows, to redraw only where that changed. */
export const shownOf = (q: Queue): string => JSON.stringify([q.all.map((i) => [i.id, i.sig, i.act, i.until, i.word, i.place, i.judgment, i.u?.state]), appointments(q.read, q.now).map((a) => a.id), q.read.life.failed, q.read.tracked.failed,
  q.read.judgedFailed, q.read.ranking, q.asked, q.hand, q.view, q.project, [...q.sent.keys()], [...q.failed], q.later?.id, Math.floor(q.now / 60)]);
