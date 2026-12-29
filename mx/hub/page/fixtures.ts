// What the tests of these modules are given.
import type { Index, Row } from "./contract.ts";
import type { Net } from "./hosts.ts";
import type { Placed } from "./rail.ts";
import { text, type El } from "./view.ts";

export const NET: Net = { home: "pc", peers: ["laptop"], origin: "https://hub.test" };

/** An idle session's row, first seen at 0, none of whose turns has ended. */
export const row = (unit: string, over: Partial<Row> = {}): Row => ({
  unit, session: unit, account: "/home/a/.main", title: unit, short: null, called: "", tree: null, repo: null, cwd: "", project: "alpha", state: "idle",
  waiting_for: null, pane: null, panes: [], untyped: null, moves: true, runs: [], refused: [], resume: null, last: 0, started: 0, prompted: null,
  first: 0, visited: 0, number: null, status_line: null, needs_you: null, asks: [], tty_job: null, background: [], jobs_unread: null, context: null,
  board: null, worked_on: [], dismissed: false, unlisted: false, pinned: null, handoff: null, forked: null, released: null, digest: "d",
  refusing: [], agent_opened_at: [], ...over,
});

export const unit = (key: string, over: Partial<Placed> = {}): Placed => ({ ...row(key), host: "pc", ...over });

export const index = (units: Row[], over: Partial<Index> = {}): Index => ({ units, usage: [], ...over });

/** Every element in it that the selector names: tags, classes and [data-key=value], one inside another by a space. */
export function all<Do>(el: El<Do>, selector: string): El<Do>[] {
  const steps = selector.split(" "), found: El<Do>[] = [];
  const is = (e: El<Do>, step: string) => {
    const [, tag, rest = ""] = step.match(/^([a-z0-9]*)(.*)$/)!;
    const data = [...rest.matchAll(/\[data-(\w+)=([^\]]*)\]/g)], classes = rest.replace(/\[.*?\]/g, "").split(".").filter(Boolean);
    return (!tag || e.tag === tag) && classes.every((c) => (e.props.className ?? "").split(" ").includes(c))
      && data.every(([, key, value]) => String(e.props.dataset?.[key!]) === value);
  };
  const walk = (e: El<Do>, at: number) => {
    const next = is(e, steps[at]!) ? at + 1 : at;
    if (next === steps.length) found.push(e);
    for (const c of e.children) if (typeof c !== "string") walk(c, Math.min(next, steps.length - 1));
  };
  walk(el, 0);
  return found;
}
export const texts = (el: El<any>, selector: string): string[] => all(el, selector).map(text);
/** The texts of each one's children. */
export const cells = (el: El<any>, selector: string): string[][] => all(el, selector).map((e) => e.children.map(text));

/** What a click on the one element of these that reads `reads` does; an error where none is there, or it is disabled. */
export function click<Do>(el: El<Do>, selector: string, reads = ""): Do {
  const on = all(el, selector).find((e) => text(e).includes(reads));
  if (on?.props.do === undefined || on.props.disabled) throw new Error(`nothing to click at ${selector} "${reads}"`);
  return on.props.do;
}
