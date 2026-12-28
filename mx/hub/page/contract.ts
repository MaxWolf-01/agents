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
  detail: string;
  recap: string;
  unblocks: string;
  options: { letter: string; text: string }[];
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
  used: number | null;
  model?: string | null;
  effort?: string | null;
  [more: string]: unknown;
}

/** A unit as both the index and its details have it. */
export interface Unit {
  unit: string;
  session: string | null;
  account: string | null;
  title: string;
  short: string | null;
  called: string;
  tree: string | null;
  repo: string | null;
  project: string | null;
  state: string;
  waiting_for: string | null;
  pane: string | null;
  panes: unknown[];
  untyped: string | null;
  moves: boolean;
  runs: string[];
  refused: unknown[];
  resume: string | null;
  last: number;
  started: number;
  prompted: number | null;
  first: number;
  visited: number;
  number: number | null;
  status_line: string | null;
  needs_you: NeedsYou | null;
  asks: Ask[];
  tty_job: TtyJob | null;
  background: Background[];
  jobs_unread: string | null;
  context: Context | null;
  board: string | null;
  worked_on: string[];
  dismissed: boolean;
  unlisted: boolean;
  pinned: { place: number; at: number } | null;
  handoff: { offer: string; url?: string; [more: string]: unknown } | null;
  forked: unknown;
  released: unknown;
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
}

export interface Usage {
  account: string;
  at: number;
  [more: string]: unknown;
}

export interface Unreachable {
  at: number | null;
  why?: string;
  slow?: boolean;
}

export interface Life {
  items: { id: string; [more: string]: unknown }[];
  failed: string[];
}

/** What a numbers event lays over an index. */
export interface Numbers {
  usage: Usage[];
  spender?: { at: number; [more: string]: unknown } | null;
  agent_hours?: { at: number; read: unknown[]; [more: string]: unknown } | null;
  accounts?: Record<string, unknown>;
}

/** /api/hub, and what a peer's relay answers of it. A hub of another version leaves out what it does not know. */
export interface Index extends Numbers {
  units: Row[];
  host?: string;
  peers?: string[];
  queue?: Record<string, unknown>;
  life?: Life;
  judged?: { items: Record<string, unknown>; failed?: string | null };
  unreachable?: Unreachable | null;
}
