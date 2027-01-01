// What the hub answers, as `container-hub --help` tells it route by route. tests/container-hub/test_contract.py holds these types to a
// hub's own answers. A time is in epoch seconds.

export type Lane = "session" | "concept" | "output" | "code";

export interface Member {
  id: string;
  url: string;
  path: string | null;
  tracker: string | null;
  ticket: string | null;
  kind: string;
  title: string;
  first: number;
  at: number;
  by: string;
  agent?: boolean;
  closed: boolean;
  /** When it was last minimized. */
  closed_at?: number;
  lane: Lane;
  /** Why it refuses to be framed, where it does. */
  tab?: string | null;
}

/** A page as its unit's session page lists it. */
export interface Listed {
  id: string;
  url: string;
  artefact?: string;
  linked?: boolean;
  title: string;
  lane: Lane;
  kind: string;
  ticket: string | null;
  closed?: boolean;
  tab?: string | null;
}

export interface Ask {
  handle: string;
  kind: string;
  written: number;
  headline: string;
  /** The item as it stands, as its host signs it. */
  sig: string;
  detail: string;
  recap: string;
  unblocks: string;
  options: { letter: string; text: string; pick?: boolean }[];
  /** What the session would take and why, as HTML; "" where it says nothing of it, absent from a host whose hub is older. */
  pick?: string;
  links: { text: string; href: string }[];
}

export interface NeedsYou {
  questions: number;
  todos: number;
  unseen: boolean;
}

export interface Background {
  what: string;
  command: string;
  at: number;
  watcher: boolean;
}

export interface TtyJob {
  job: string;
  command: string;
  at: number;
}

export interface Context {
  used_percentage: number | null;
  total_input_tokens: number | null;
  model?: string | null;
  effort?: string | null;
}

/** What a hand-off goes on in, where that was picked: what it leaves out is as the session runs now, or the default of another base harness. */
export interface GoesOn {
  harness?: string;
  account?: string;
  model?: string;
  effort?: string;
}

/** What the session's box offers it. */
export interface Handoff {
  offer: "hand-off" | "update" | "write";
  path?: string;
  url?: string;
  at?: number | null;
  /** A prompt came after the handoff's commit, or a newer one was asked for. */
  behind?: boolean;
  /** What the session left running would tell its end to nobody. */
  unheard?: boolean;
  jobs?: { job: string; command: string }[];
  /** The base harness the session runs on, where a hand-off may pick what it goes on in. */
  harness?: string;
  /** It left something running, which a hand-off that goes on in something else waits for. */
  background?: boolean;
  /** A hand-off kept since `waits`, `held` where it was due and refused; `failed` where one stopped after its /clear, `asked` when a request was typed that
   * still waits its turn. */
  kept?: { asked?: number; waits?: number; held?: string; failed?: string; on?: GoesOn };
}

/** A unit as both the index and its details have it. */
export interface Unit {
  unit: string;
  session: string | null;
  account: string | null;
  title: string;
  short: string | null;
  called: string;
  /** The contexts its session went on from, the oldest first; absent from a host whose hub is older. */
  contexts?: string[];
  /** What the session that started it is called, "" where none did. */
  started_by?: string;
  tree: string | null;
  repo: string | null;
  /** The directory the session was started in, empty where that is not known; left out of a session shown from its copy. */
  cwd?: string;
  project: string | null;
  state: string;
  /** Where its session closed unexpectedly, until it is resumed or marked read: when, and of what. */
  killed?: { at: number; cause: string } | null;
  waiting_for: string | null;
  pane: string | null;
  panes: unknown[];
  untyped: string | null;
  moves: boolean;
  /** Left out of a session shown from its copy, as `asks` and `released` are. */
  runs?: string[];
  /** The slash commands its base harness refused, and what it said of each. */
  refused: { command: string; at: number; says: string }[];
  resume: string | null;
  last: number;
  started: number;
  prompted: number | null;
  first: number;
  visited: number;
  number: number | null;
  status_line: string | null;
  needs_you: NeedsYou | null;
  asks?: Ask[];
  tty_job: TtyJob | null;
  background: Background[];
  jobs_unread: string | null;
  context: Context | null;
  board: string | null;
  worked_on: string[];
  dismissed: boolean;
  unlisted: boolean;
  pinned: { place: number; at: number } | null;
  handoff: Handoff | null;
  /** Where the session was forked, and what it wrote here `after` the point the fork started from, null where that is not known. */
  forked: { on: string; session: string; at: number; pulled: number; after: { bytes: number; turns: number } | null } | null;
  released?: { to: string; at: number; [more: string]: unknown } | null;
  /** The copy this hub's host holds of the session, where the session's own host does not answer. */
  copy?: { state: string; at: number };
  /** The version of its details. */
  digest?: string | null;
}

/** A unit in the index. */
export interface Row extends Unit {
  refusing: string[];
  agent_opened_at: number[];
}

/** /api/u/<key> */
export interface Details extends Unit {
  members: Member[];
  session_page: { url: string; id: string; written?: number } | null;
  pages: Listed[];
  /** Those it works on, as its session page lists them. */
  tickets: { [more: string]: unknown }[];
  stale?: Stale | null;
}

export interface Limit {
  id: string;
  window: string;
  seconds: number | null;
  used: number;
  resets_at: number | null;
  /** The models it is of, where it is not of all of them. */
  models: string;
}
export interface Usage {
  account: string;
  at: number | null;
  limits: Limit[];
  /** A declared profile's, and whether its plan is shared with others. */
  name?: string;
  shared?: boolean;
}
/** The quota spender's state, in its own words. */
export interface Spender {
  at: string;
  accounts?: { account: string; mode: string; says?: string; detail?: string }[];
  [more: string]: unknown;
}

export interface Unreachable {
  at: number | null;
  why?: string;
  slow?: boolean;
}
export interface Stale {
  at: number | null;
}

/** What lifelog lists: something to do, or, with an `at`, an appointment. And the work `unfinished` has set aside. */
export interface LifeItem {
  id: string;
  source: string;
  title: string;
  detail?: string;
  /** An appointment's start, which has no sig; `due` a deadline. */
  at?: number;
  due?: number | null;
  sig?: string;
}
export interface Life {
  items: LifeItem[];
  /** The sources that could not be read. `read` is when one last was, in epoch seconds, and its items as of then are still listed. It is null if the source was never read, and absent from an older hub, which lists no items of a failed source.
   * `of` is the user@host whose set-aside work could not be read, which has no `read`. */
  failed: { source: string; of?: string; why: string; read?: number | null }[];
}
export type Act = "skip" | "later" | "done" | "let-go" | "place" | "take-back";
/** What the acts left of an item, which holds while the item is as `sig` has it, its act until `until` where it has one. */
export interface Mark {
  sig?: string;
  act?: Exclude<Act, "place" | "take-back">;
  until?: number;
  /** What was said with "done". */
  word?: string;
  /** Urgent, important; null where its judgment has it. */
  place?: Place | null;
  at?: number;
}
/** A time an item is put off to by name (GET /api/later), null for one that has begun. */
export interface LaterTime {
  name: string;
  until: number | null;
}
/** How the ranking that writes the judgments stands: whether what ranks runs, whether a ranking is under way, when the last began, when the next
 * may run (null where nothing came that wants one) and the seconds from one to the next, null before the first. */
export interface Ranking {
  on: boolean;
  running: boolean;
  pid?: number | null;
  last: number | null;
  next: number | null;
  every: number | null;
}
export type Place = [urgent: number, important: number];
/** How urgent and how important an item is, each 0 to 3, why, and a first small step into it. */
export interface Judgment {
  urgent: number;
  important: number;
  why?: string;
  step?: string;
  /** The queue leaves its item out. */
  left?: boolean;
}
/** A ticket, or a finding of a retro, that waits on the user. */
export interface TrackedItem {
  id: string;
  kind: "ticket" | "finding";
  /** The repo whose tracker holds it. */
  of: string;
  title: string;
  detail: string;
  /** How it stands there. */
  says: string;
  options: string[];
  /** The handles a session asks its open questions under. */
  asks: string[];
  unblocks: string;
  links: Ask["links"];
  sig: string;
}
export interface Tracked {
  items: TrackedItem[];
  /** The repos whose tracker was read. A hub from before this says neither these nor whose items a failure keeps. */
  read?: string[];
  /** What could not be read. `ids` holds what the ids of its items begin with, each on a colon or a slash, or a ticket's whole id where that ticket alone does not read. `read` is when it was last read, whose items then are still listed; null for never. */
  failed: { source: string; why: string; ids?: string[]; read?: number | null }[];
}

/** What a numbers event lays over an index. */
export interface Numbers {
  usage: Usage[];
  spender?: Spender | null;
  agent_hours?: Omit<Counted, "host"> | null;
  /** Each account's name, by its directory. */
  accounts?: Record<string, string>;
}

/** /api/hub, and what a peer's relay answers of it. A hub of another version leaves out what it does not know. */
export interface Index extends Numbers {
  units: Row[];
  host?: string;
  peers?: string[];
  /** The marks, by the item's id on this host. */
  queue?: Record<string, Mark>;
  /** null until the hub first asked lifelog. */
  life?: Life | null;
  /** null while a hub with no kept read has not read the trackers. */
  tracked?: Tracked | null;
  judged?: { items: Record<string, Judgment>; failed?: string | null };
  /** Null where this hub can ask for none. */
  ranking?: Ranking | null;
  /** Whether those that close unexpectedly go unrecorded, though this host has a unit for what records them. */
  kills_missed?: boolean;
  unreachable?: Unreachable | null;
  /** The host's clock time when this read began, null before the first read. */
  read_at?: number | null;
  /** When the relay last heard this peer answer. */
  heard_at?: number | null;
  stale?: Stale | null;
}

/** An amount by its key. */
export type Amounts = Record<string, number>;
export interface Named {
  key: string;
  name: string;
}
export interface Figure {
  key: string;
  head: string;
  label: string;
  says: string;
  chart: boolean;
  band: [string, string] | null;
}
/** What the hours of some parts went on; one with no `work` stood still. */
export interface Group extends Named {
  work: boolean;
  parts: Named[];
}
export interface Activity {
  roles: Named[];
  groups: Group[];
  sleep_known_since: number | null;
}
export interface Job {
  role: string;
  name: string;
  hours: number;
  unpriced: number;
  dollars: number | null;
  cost: Amounts;
}
export interface Price {
  model: string;
  input: number;
  cache_read: number;
  write_5m: number;
  write_1h: number;
  output: number;
  source: string;
  read_on: string;
  long_over: number;
  long_times: number;
}
export interface Cost {
  note: string;
  kinds: Named[];
  jobs: Job[];
  prices: Price[];
  unknown: string[];
}
/** Some days' numbers, each figure's under its key, null where it has none; the rest by role and then by part or kind. */
export interface Week {
  from: number;
  to: number;
  agent_hours: number;
  dollars?: number | null;
  activity?: Record<string, Amounts>;
  cost?: Record<string, Amounts>;
  unpriced?: Record<string, Amounts>;
  [figure: string]: unknown;
}
export interface Sorted {
  at: number;
  runs: { worker: number; session: number };
  cost: number;
  purposes: (Named & { says: string })[];
  hours: Record<string, Amounts>;
}
/** The last sorting of a sample of the hours by what they were for. */
export interface Purposes {
  result: Sorted | null;
  failed: { at: number; why: string } | null;
  running: { at: number } | null;
  can_sort: boolean;
}
/** What the hub's --agent-hours prints, on the host that counted. An older one says no `activity`, no `cost`. */
export interface Counted {
  host: string;
  at: number;
  read: string[];
  note: string;
  figures: Figure[];
  last_7_days: Week;
  weeks: Week[];
  activity?: Activity;
  cost?: Cost;
  purposes?: Purposes | null;
  tickets: { title: string; slug: string; repo: string; path: string; hours: number; became: string }[];
}

/** What a start picked. A hub's last start is empty until it made one. */
export interface Picked {
  harness: string;
  account: string;
  model: string;
  effort: string;
  mode: string;
  at?: number;
}
export interface Profile {
  name: string;
  dir: string;
  /** The directories it owns: a project under one starts under this profile. */
  paths: string[];
  colour: string;
  default?: boolean;
}
export interface Harness {
  id: string;
  name: string;
  /** Whether it runs on accounts, and so under a profile. */
  accounts: boolean;
  models: { name: string; efforts: string[] }[];
  efforts: string[];
  modes: string[];
}
/** GET /api/move-targets: what a host offers a session moving to it, its job slots null where it counts none, and the base harnesses a hand-off there
 * may go on in, which an older hub leaves out. */
export interface Targets {
  profiles: Profile[];
  harnesses?: Harness[];
  slots: { slots: number; held: number } | null;
}

/** GET /api/start: what a host offers the form that starts a session. */
export interface StartOffer {
  projects: { path: string; agent: boolean; at: number; last?: Picked }[];
  profiles: Profile[];
  /** Those declared hidden, which no start is offered under. */
  hidden: Profile[];
  /** The base harnesses, the default first. */
  harnesses: Harness[];
  last: Partial<Picked>;
  /** The home directory there. */
  home: string;
  /** The host a start goes to where none is picked, as this host's hub says; an older hub says none. */
  starts_on?: string;
}

/** A page a scheduled job rewrites and names in its run log. */
export interface Report {
  job: string;
  page: string;
  title: string;
  group: string;
  last_run: { at: number; outcome: string | null; reason: string | null };
  changed: number | null;
  /** Those of the last `days`, as the looks are. */
  changes: number[];
  looked: number | null;
  looks: number[];
  fresh: boolean;
  /** Now, and as it stood at the last look. */
  headline: [label: string, value: string | number][] | null;
  was: [label: string, value: string | number][] | null;
}
/** /api/reports, and what a look answers. */
export interface Reports {
  days: number;
  reports: Report[];
}
