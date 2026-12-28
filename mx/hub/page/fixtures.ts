// What the tests of these modules are given.
import type { Index, Row } from "./contract.ts";
import type { Net } from "./hosts.ts";
import type { Placed } from "./rail.ts";

export const NET: Net = { home: "pc", peers: ["laptop"], origin: "https://hub.test" };

/** An idle session's row, first seen at 0, none of whose turns has ended. */
export const row = (unit: string, over: Partial<Row> = {}): Row => ({
  unit, session: unit, account: "/home/a/.claude", title: unit, short: null, called: "", tree: null, repo: null, project: "alpha", state: "idle",
  waiting_for: null, pane: null, panes: [], untyped: null, moves: true, runs: [], refused: [], resume: null, last: 0, started: 0, prompted: null,
  first: 0, visited: 0, number: null, status_line: null, needs_you: null, asks: [], tty_job: null, background: [], jobs_unread: null, context: null,
  board: null, worked_on: [], dismissed: false, unlisted: false, pinned: null, handoff: null, forked: null, released: null, digest: "d",
  refusing: [], agent_opened_at: [], ...over,
});

export const unit = (key: string, over: Partial<Placed> = {}): Placed => ({ ...row(key), host: "pc", ...over });

export const index = (units: Row[], over: Partial<Index> = {}): Index => ({ units, usage: [], ...over });
