// The rail's rows and its lists. A row says of its unit, each as an icon and a number or a word with its meaning in its title: beside its
// title, what asks for you; under it, in columns that line up from row to row, when its last turn ended, its context use, its host where
// there are several, and its session's names. The rest is in its detail (`peek`).
import type { Unreachable } from "./contract.ts";
import { ACT_ICONS, icon, RAIL_ICONS } from "./icons.ts";
import { contextUse } from "./limits.ts";
import { pickedIn, type Findable } from "./finding.ts";
import { addressOf } from "./hosts.ts";
import { fresh, keepsPin, viewGroup, type Placed, type View } from "./rail.ts";
import type { Whole } from "./reading.ts";
import { copyWords, forkedWords, forkTitle, killedWords, mark, notAnswering, paneRefusal, readyToHandOff, releasedWords, resumable, resumeTitle, runs, saidLine, unreadJobs } from "./sessions.ts";
import { ago, dayClock } from "./times.ts";
import { type Child, type El, h, kept, type Props } from "./view.ts";

/** What a click on the rail does, by the unit, the start's ask or the text it is about. */
export type RailDo =
  | { go: string } | { pick: string } | { pin: string } | { close: string } | { resume: string } | { fork: string }
  | { read: string } | { back: string } | { list: string; listed: boolean } | { copy: string } | { fold: string } | { ended: true }
  | { again: string } | { dismiss: string } | { move: [from: string, to: string] };
type Row = El<RailDo>;

/** A start under way or failed, as the start form made it. */
export interface Start {
  ask: string;
  host: string;
  project: string;
  shown: string;
  harness: string;
  profile: string;
  model: string;
  effort: string;
  mode: string;
  prompt: string;
  phase: keyof typeof START_PHASES | null;
  unit: string | null;
  error: string | null;
  /** Where its first prompt went. */
  kept?: string;
  /** Override title for a unit waiting to be read (resume, fork, handoff, link). */
  title?: string;
  /** Hub time the action landed at; the start waits until read_at >= at. */
  at?: number | null;
  /** Whether to frame the unit once it lands (only if the user stayed at `from`). */
  frame?: boolean;
  from?: string | null;
  /** Whether landing should unhide the session's account (true for a start form submit). */
  unhide?: boolean;
  /** Callback invoked once the unit lands (e.g. handOff status/refusal). */
  onLand?: (() => void) | null;
  /** The rail lists its session already, in the context before. */
  listed?: boolean;
}

export interface Rail {
  home: string;
  hosts: readonly { host: string; unreachable: Unreachable | null }[];
  /** Those the tab says do not answer. */
  silent: readonly { host: string; unreachable: Unreachable | null }[];
  /** Those that record no session that closes unexpectedly. */
  missed: readonly string[];
  /** In the rail's order. */
  units: readonly Placed[];
  current: string | null;
  view: View;
  starts: readonly Start[];
  /** The sections folded to their headings. */
  folded: ReadonlySet<string>;
  endedUnfolded: boolean;
  /** The units taken off the list just now, still in their places. */
  leaving: ReadonlySet<string>;
  /** How long ago, in ms, the start of a unit that just took its row's place did so. */
  arrived: ReadonlyMap<string, number>;
  /** The hosts that answer, and of a move of every session between two, the one asked for that a second click confirms. */
  answering: readonly string[];
  moving: string | null;
  /** In epoch seconds. */
  now: number;
}

const span = (className: string, textContent: string, title?: string): Row => h("span", { className, textContent, ...(title && { title }) });
const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
const badge = (name: keyof typeof RAIL_ICONS, className: string, says: string, title: string): Row =>
  h("span", { className: `ic ${className}`, title }, icon(RAIL_ICONS[name], "i"), says);
/** Shows `says`; a click copies `value`. */
const copyable = (className: string, says: string, value: string, title: string): Row =>
  h("span", { className, textContent: says, title, dataset: { copy: value }, do: { copy: value } });

function badges(r: Rail, u: Placed): Row[] {
  const n = u.needs_you, opened = fresh(u, r.current).length, idle = u.state === "idle", waits = idle ? runs(u) : [], unread = idle && unreadJobs(u);
  return kept([
    u.state === "waiting" && badge("alarm", "blocked", "blocked", `blocked in its terminal${u.waiting_for ? `: ${u.waiting_for}` : ""}`),
    u.tty_job && badge("terminal", "tty", u.tty_job.job, saidLine(u)!),
    n?.questions && badge("question", "needs", String(n.questions), plural(n.questions, "open question")),
    n?.todos && badge("todo", "needs", String(n.todos), plural(n.todos, "to-do")),
    opened && badge("page", "new", String(opened), `${plural(opened, "page")} an agent opened since you were last here`),
    (waits.length || unread) && badge("hourglass", "runs", `${waits.length || ""}${unread ? "?" : ""}`,
      kept([waits.length && `waiting on ${waits.map((w) => w.what).join("; ")}`, unread]).join("; ")),
    readyToHandOff(u) && badge("handoff", "handoff", "", "ready to hand off"),
  ]);
}
function facts(r: Rail, u: Placed): Row[] {
  const id8 = u.session?.slice(0, 8), name = u.short || id8;
  return kept<Row>([
    // ago and ctx hold their column on a row that has neither, so the columns after them line up
    u.last ? h("span", { className: "ago", textContent: ago(u.last, r.now), title: `last turn ended ${dayClock(u.last * 1000)}`, dataset: { at: u.last } }) : span("ago", ""),
    u.context ? contextUse(u.context) : span("ctx", ""),
    r.hosts.length > 1 && badge("server", "host", u.host, `runs on ${u.host}`),
    u.called && copyable("called", u.called, u.called, "what the session is called, the same through every handoff, move and rename: a click copies it"),
    name && !(u.called && name === id8) && (name === id8 ? copyable("sid", name, u.session!, `session ${u.session}: a click copies it`)
      : copyable("sid", name, name, "the session's name: a click copies it")),
    u.unreachable && u.copy && span("copy", `copy, ${u.copy.state} ${dayClock(u.copy.at * 1000)}`, copyWords(u.copy)),
    u.started_by && span("starter", `by ${u.started_by}`, `started by the session ${u.started_by}`),
    u.forked && span("forked", `forked on ${u.forked.on}`, forkedWords(u.forked)),
    u.released && span("released", `released to ${u.released.to}`, releasedWords(u.released)),
  ]);
}

const iconButton = (name: keyof typeof RAIL_ICONS, title: string, does: RailDo, more: { className?: string; ariaDisabled?: string } = {}, ...children: Child<RailDo>[]): Row =>
  h("button", { type: "button", className: name, title, ...more, do: does }, icon(RAIL_ICONS[name], "i"), ...children);
/** What brings a unit set aside back, and takes it off their list or puts it back on, under its row. */
function asideActs(u: Placed): Row {
  const act = (name: "back" | "relist" | "unlist", words: string, does: RailDo, ...children: string[]) =>
    iconButton(name, u.unreachable ? `${words}: not while its host does not answer` : words, does, { ariaDisabled: String(!!u.unreachable) }, ...children);
  return h("span", { className: "aside-acts" },
    act("back", `bring it back (ctrl+alt+d in it)${resumable(u) ? `: ${resumeTitle(u)}` : u.state === "ended" ? ", among the ended" : ", into the numbers"}`, { back: u.unit }),
    u.unlisted ? act("relist", "put it back on the list of those set aside (ctrl+alt+shift+d in it)", { list: u.unit, listed: true }, "put back")
      : act("unlist", "take it off this list (ctrl+alt+shift+d in it): its page and transcript stay, and the search still finds it", { list: u.unit, listed: false }));
}

/** A row's entry: a link to `to`, or a button where there is no unit to link. */
const nav = (to: string | null, props: Props<RailDo>, marked: Row, title: string, badged: Row[], cap: Row, said: Row[]): Row =>
  h(to === null ? "button" : "a", { ...props, ...(to !== null && { href: addressOf(to) }) }, marked, span("name", title), h("span", { className: "badges" }, ...badged), cap, h("span", { className: "icons" }, ...said));

const resumeButton = (u: Placed): Row => h("button", { className: "resume", textContent: "resume", title: resumeTitle(u), do: { resume: u.unit } });

/** The unit's row; in the search's list its click goes to it from there, the one enter goes to marked. */
export function unitRow(r: Rail, u: Placed, search?: { picked: boolean }): Row {
  const key = !!u.number && u.number < 10, arrived = r.arrived.get(u.unit), looks = kept(["unit", !u.number && "quiet", u.unlisted && "unlisted", arrived !== undefined && "landed"]);
  const tools = kept<Row>([
    keepsPin(u) && iconButton("pin", u.place ? `pinned to ${u.place}: click to unpin` : "pin to the first free place on top (ctrl+alt+p, then a number, picks the place)",
      { pin: u.unit }, { className: u.place ? "pin on" : "pin" }),
    !paneRefusal(u) && h<RailDo>("button", { className: "close", textContent: "✕", do: { close: u.unit },
      title: "kill every tmux pane this session runs in, its shell too; a second click confirms (ctrl+alt+x)" }),
  ]);
  // drawn anew mid-wash, it goes on where it was
  return h("div", { className: looks.join(" "), dataset: { unit: u.unit }, ...(arrived !== undefined && { style: `animation-delay: ${-arrived}ms` }) },
    nav(u.unit, { className: kept(["nav", u.unit === r.current && "current", search?.picked && "picked"]).join(" "), dataset: u.session ? { session: u.session } : { loose: "" },
      do: search ? { pick: u.unit } : { go: u.unit } }, mark(u, r.current), u.title, badges(r, u),
    h("kbd", { className: "cap", ...(key && { textContent: u.number!, title: `ctrl+alt+${u.number}` }) }), facts(r, u)),
    ...(tools.length ? [h("span", { className: "tools" }, ...tools)] : []),
    ...(u.dismissed ? [asideActs(u)] : resumable(u) ? [resumeButton(u)] : []),
    ...(u.unreachable && u.copy && !u.forked ? [h<RailDo>("button", { className: "resume", textContent: `fork onto ${r.home}`, title: forkTitle(u, r.home), do: { fork: u.unit } })] : []));
}

const START_PHASES = {
  asked: "asking the hub to start it",
  environment: "loading the project's environment",
  session: "waiting for the session to register",
  reading: "started, waiting for the hub to read it",
};
/** A start's row: its first prompt's first line as its title, and under it what its host is at; a failed one says why, with its dismissal and,
 * where no session came of it, the form again. */
function startRow(r: Rail, s: Start): Row {
  const landed = r.units.some((u) => u.unit === s.unit), prompt = s.prompt.trim();
  const act = (className: "again" | "close", words: string, title: string, does: RailDo) =>
    h("button", { type: "button", className, title, do: does }, icon(ACT_ICONS[className]), h("span", { textContent: words }));
  return h("div", { className: `unit starting${s.error ? " failed" : ""}`, dataset: { ask: s.ask } },
    nav(landed ? s.unit : null, { className: "nav", ...(landed && { do: { go: s.unit! } }), title: kept([s.error ? `failed start: ${s.error}` : "starting",
      kept([s.shown, s.host !== r.home && `on ${s.host}`, s.harness, s.profile, s.model, s.effort, s.mode]).join(" · "), prompt && `first prompt: ${prompt}`, s.kept]).join("\n") },
    h("span", { className: "mark", dataset: { state: s.error ? "failed" : "starting" } }), s.title || prompt.split("\n")[0] || `new session in ${s.shown}`, [],
    // a reason's first clause, before its advice; the whole is in the row's tooltip
    h("kbd", { className: "cap" }), [span("phase", s.error ? s.error.split("; ")[0]! : START_PHASES[s.phase ?? "asked"])]),
    ...(s.error ? [h("div", { className: "acts" },
      ...(landed ? [] : [act("again", "start again", `the start form as this start had it${prompt ? ", its first prompt in it" : ""}`, { again: s.ask })]),
      act("close", "dismiss", "take this failed start off the rail", { dismiss: s.ask }))] : []));
}

/** A heading that folds its rows away, saying how many, and back. */
function section(r: Rail, id: string, label: string, rows: Row[], count = rows.length): Row[] {
  const shut = r.folded.has(id) && count > 0;
  return [h("h2", { className: "section", dataset: { section: id } }, h("button", { type: "button", className: "fold", ariaExpanded: String(!shut), do: { fold: id },
    title: shut ? `${count} folded away: a click shows them` : "a click folds this away to its heading" },
  span("label", label), ...(shut ? [span("count", String(count))] : []))), ...(shut ? [] : rows)];
}

/** One that closed unexpectedly: its name and when, and under them the cause and what is to be done of it. A click resumes it where it can be. */
function killedRow(r: Rail, u: Placed): Row {
  const resumes = resumable(u);
  return h("div", { className: "unit quiet died", dataset: { unit: u.unit } },
    nav(u.unit, { className: `nav${u.unit === r.current ? " current" : ""}`, dataset: { session: u.session! }, do: resumes ? { resume: u.unit } : { go: u.unit },
      ...(resumes && { title: "a click resumes it in a new tmux window" }) },
    h("span", { className: "mark" }), u.title, [span("when", dayClock(u.killed!.at * 1000))], h("kbd", { className: "cap" }), [span("cause", u.killed!.cause)]),
    h("span", { className: "died-acts" }, ...(resumes ? [resumeButton(u)] : []),
      ...(u.unreachable ? [] : [h<RailDo>("button", { className: "mark-read", textContent: "mark read", do: { read: u.unit },
        title: "take it off this list, among the ended: its page and transcript stay" })])));
}
/** Those that closed unexpectedly, the last first, one pinned on top among them; over them the hosts that record none, which stand there while
 * the rows are folded away too. */
export function killed(r: Rail): Row[] {
  const units = r.units.filter((u) => u.killed).sort((a, b) => b.killed!.at - a.killed!.at), command = "systemctl --user start killed-sessions";
  if (!units.length && !r.missed.length) return [];
  const [heading, ...rows] = section(r, "killed", "closed unexpectedly", units.map((u) => killedRow(r, u)));
  return [heading!, ...(r.missed.length ? [h("span", { className: "kills-missed" }, `not recording on ${r.missed.join(", ")}`,
    copyable("", command, command, `starts what records them, run on ${r.missed.join(" and on ")}: a click copies it`))] : []), ...rows];
}

/** The project a session in `path` joins on the rail, as the hub names it: its directory's name, a leading dot dropped. */
export const projectNamed = (path: string) => path.replace(/\/+$/, "").split("/").pop()!.replace(/^\.+/, "");
/** The units pinned on top, in their places, then the rest as the view orders and groups them, the starts under them. */
export function listed(r: Rail): Row[] {
  const numbered = r.units.filter((u) => u.number), rest = numbered.filter((u) => !u.place), pins = numbered.filter((u) => u.place);
  const groupOf = (u: Pick<Placed, "host" | "project">) => viewGroup(r.view, u);
  const starts = r.starts.filter((s) => !s.listed).map((s) => ({ s, group: groupOf(r.units.find((u) => u.unit === s.unit) ?? { host: s.host, project: projectNamed(s.project) }) }));
  const groups = r.view.group ? [...new Set([...rest.map(groupOf), ...starts.map((s) => s.group)])].sort((a, b) => a.localeCompare(b)) : [""];
  return [...pins.map((u) => unitRow(r, u)), ...groups.flatMap((g) => {
    const rows = [...rest.filter((u) => groupOf(u) === g).map((u) => unitRow(r, u)), ...starts.filter((s) => s.group === g).map((s) => startRow(r, s.s))];
    return g ? section(r, `${r.view.group}:${g}`, g, rows) : rows;
  })];
}

/** The ended list shows this many, the latest, and the unit you are in; the rest fold under "N more". */
const ENDED_SHOWN = 5;
/** Under the numbered: the hosts that do not answer, the loose pages, the ended, and last the units set aside. */
export function besides(r: Rail): Row[] {
  const rows = (units: Placed[]) => units.map((u) => unitRow(r, u));
  const ended = (units: Placed[]) => {
    if (units.length <= ENDED_SHOWN) return rows(units);
    const shown = r.endedUnfolded ? units : units.filter((u, i) => i < ENDED_SHOWN || u.unit === r.current);
    return [...rows(shown), h<RailDo>("button", { className: "more", textContent: r.endedUnfolded ? "fewer" : `${units.length - shown.length} more`, do: { ended: true } })];
  };
  const list = (id: string, label: string, holds: (u: Placed) => boolean, draw = rows, always = false) => {
    const units = r.units.filter((u) => !u.number && holds(u) && (!u.unlisted || r.leaving.has(u.unit)));
    return units.length || always ? section(r, id, label, draw(units), units.length) : [];
  };
  return [...r.silent.flatMap((x) => list(`down:${x.host}`, notAnswering(x.host, x.unreachable!), (u) => u.host === x.host && !!u.session && u.state !== "ended", rows, true)),
    ...list("loose", "no session", (u) => !u.session), ...list("ended", "ended", (u) => u.state === "ended" && !u.dismissed && !u.killed, ended),
    ...list("aside", "set aside", (u) => u.dismissed && !u.killed && (!u.unreachable || u.state === "ended"))];
}

/** What the search finds, in the list's stead, and how many transcripts each host has yet to read. */
export function foundRows(r: Rail, hits: readonly Findable[], picked: string | null, unread: readonly (readonly [host: string, left: number])[]): Row[] {
  const none = (textContent: string) => h("div", { className: "found-none", textContent });
  // of a session no unit holds the row reads what the index says of it, and an ended session says no more
  return [...(hits.length ? hits.map((u) => unitRow(r, u as Placed, { picked: u === pickedIn(hits, picked) })) : [none("no session matches")]),
    ...unread.filter(([, left]) => left).map(([host, left]) => none(`reading ${host}'s transcripts, ${left} to go`))];
}

/** For a planned shutdown of a host: every session of it to another, a click asked again to confirm. */
export function hostMoves(r: Rail): Row[] {
  const others = r.answering.filter((x) => x !== r.home);
  if (!others.length || !r.answering.includes(r.home)) return [];
  const button = (from: string, to: string) => {
    const armed = r.moving === `${from}>${to}`;
    return h<RailDo>("button", { className: `move-host${armed ? " armed" : ""}`, do: { move: [from, to] },
      textContent: armed ? `move every idle or ended session of ${from} to ${to}? again to confirm` : `move ${from}'s idle and ended sessions to ${to}`,
      title: `for a planned shutdown of ${from}: ${from} releases each of them, closing its pane where it is idle, and ${to} takes them over; one at work is refused, and said so` });
  };
  return [h("h2", { textContent: "hosts" }), ...others.flatMap((p) => [button(p, r.home), button(r.home, p)])];
}

/** The hosts whose jobs could not be read, and why, over the rows. */
export const jobsUnread = (units: readonly Placed[]): string =>
  [...new Map(units.filter((u) => unreadJobs(u)).map((u) => [u.host, u.jobs_unread]))].map(([host, why]) => `the jobs on ${host} could not be read: ${why}`).join("\n");

/** A row's detail, beside the rail while the pointer rests on it: its whole title, its status line, its state in words, its tree and session
 * id, and when the hub first saw it. */
export function peek(u: Placed, current: string | null, manyHosts: boolean): Row[] {
  const said = saidLine(u);
  return [span("title", u.title), ...(said ? [span("said", said)] : []),
    span("state", mark(u, current).props.title || (u.killed ? killedWords(u, manyHosts) : u.state === "ended" ? "ended" : u.session ? "" : "pages no session opened")),
    h("span", { className: "ids" }, ...kept<Row>([
      u.killed && u.called && copyable("called", u.called, u.called, "what the session is called: a click copies it"),
      u.tree && copyable("tree", u.tree, u.tree, `the tree it works on${u.repo ? ` in ${u.repo}` : ""}: a click copies it`),
      u.session && copyable("session", u.session, u.session, "a click copies the session id"),
      u.started && span("started", `first seen ${dayClock(u.started * 1000)}`)]))];
}

export interface KeyedRow {
  key: string;
  json: string;
}

/** Stable identity of a rail row for keyed patching: unchanged rows keep their DOM node. */
export function rowKey(row: Row, index: number): string {
  const ds = row.props.dataset;
  if (ds?.unit !== undefined) return `${row.props.className?.includes("died") ? "k:" : "u:"}${ds.unit}`;
  if (ds?.ask !== undefined) return `s:${ds.ask}`;
  if (ds?.section !== undefined) return `h:${ds.section}`;
  if (row.props.do && "move" in row.props.do) return `m:${row.props.do.move.join(">")}`;
  if (row.props.className === "more" || row.props.className === "kills-missed") return row.props.className;
  if (row.tag === "h2") return `h2:${row.props.textContent ?? index}`;
  return `i:${index}`;
}

export type ListPlan =
  | { sameOrder: true; changed: number[] }
  | { sameOrder: false; keep: (number | null)[] };

/** Diffs a keyed list against what is on screen: unchanged rows keep their index in `keep`, and `changed` names only those that must be mounted. */
export function planList(prev: readonly KeyedRow[], next: readonly KeyedRow[]): ListPlan {
  const sameOrder = prev.length === next.length && prev.every((p, i) => p.key === next[i]!.key);
  if (sameOrder) {
    const changed: number[] = [];
    for (let i = 0; i < next.length; i++) if (prev[i]!.json !== next[i]!.json) changed.push(i);
    return { sameOrder: true, changed };
  }
  const byKey = new Map<string, number>(), keep: (number | null)[] = [];
  for (let i = 0; i < prev.length; i++) if (!byKey.has(prev[i]!.key)) byKey.set(prev[i]!.key, i);
  for (let j = 0; j < next.length; j++) {
    const i = byKey.get(next[j]!.key);
    keep.push(i !== undefined && prev[i]!.json === next[j]!.json ? i : null);
  }
  return { sameOrder: false, keep };
}
