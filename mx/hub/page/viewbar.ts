// The rail's view: one row of icons under the search, each a toggle with its words in its tooltip: the three orders, at work on top, the two
// groupings, the filter, which carries the count of what it leaves out and names it, and the reset once the view is not the default. The filter
// opens a list of every host, account and project, each a toggle taken while it is left out.
import { icon, VIEW_ICONS } from "./icons.ts";
import { projectOf, SORTS, VIEW, viewChanged, type Placed, type View } from "./rail.ts";
import { h, type Child, type El } from "./view.ts";

export type ViewDo = { view: Partial<View> } | { filters: true } | { account: string };
/** An account whose sessions the rail may leave out, by its directory. */
export interface Account {
  account: string;
  name: string;
  hidden: boolean;
}
interface Choice {
  id: string;
  /** The letter that takes it. */
  key?: string;
  on: boolean;
  tip: string;
  does: ViewDo;
}

/** The hosts and projects of the sessions that run, as the view's `hidden` names them. */
function leavable(units: readonly Placed[]): { hosts: string[]; projects: string[] } {
  const live = units.filter((u) => u.session && u.state !== "ended" && !u.unreachable), each = (of: (u: Placed) => string) => [...new Set(live.map(of))].sort();
  return { hosts: each((u) => `host:${u.host}`), projects: each((u) => `project:${projectOf(u)}`) };
}
const named = (id: string) => id.slice(id.indexOf(":") + 1);

const toggle = (c: Choice, ...children: Child<ViewDo>[]): El<ViewDo> =>
  h("button", { type: "button", className: `toggle${c.on ? " on" : ""}`, title: c.tip, dataset: { pill: c.id, ...(c.key && { key: c.key }) }, ariaPressed: String(c.on), do: c.does },
    ...children, ...(c.key ? [h("kbd", { className: "cap", textContent: c.key })] : []));

export function viewBar(units: readonly Placed[], view: View, accounts: readonly Account[] = []): El<ViewDo> {
  const { hosts, projects } = leavable(units), left = [...[...hosts, ...projects].filter((id) => view.hidden.includes(id)).map(named), ...accounts.filter((a) => a.hidden).map((a) => a.name)];
  const button = (name: keyof typeof VIEW_ICONS, c: Choice, ...more: Child<ViewDo>[]) => toggle(c, h("span", { className: "icon" }, icon(VIEW_ICONS[name], "i")), ...more);
  const group = (...buttons: El<ViewDo>[]) => h("span", { className: "icons-group", role: "group" }, ...buttons);
  return h("div", { className: "bar", role: "toolbar" },
    group(...(Object.keys(SORTS) as (keyof typeof SORTS)[]).map((k) =>
      button(k, { id: `sort:${k}`, key: SORTS[k].key, on: view.sort === k, tip: `order: ${SORTS[k].tip}`, does: { view: { sort: k } } }))),
    group(button("working", { id: "working", key: "w", on: view.working, does: { view: { working: !view.working } },
      tip: "at work on top: the sessions at work first, the order under them as it is" })),
    group(...(["host", "project"] as const).map((g) => button(g, { id: `group:${g}`, key: g === "host" ? "o" : "g", on: view.group === g,
      does: { view: { group: view.group === g ? "" : g } }, tip: view.group === g ? `grouped by ${g}: a click lists them as one` : `a heading for each ${g}, its sessions under it` }))),
    group(button("filter", { id: "filters", key: "f", on: left.length > 0, does: { filters: true },
      tip: left.length ? `left out: ${left.join(", ")}. A click picks what to leave out` : "a click picks hosts, accounts or projects to leave out" },
    ...(left.length ? [h("span", { className: "count", textContent: left.length })] : []))),
    ...(viewChanged(view) ? [group(button("reset", { id: "reset", key: "r", on: false, does: { view: VIEW },
      tip: "back to the default view: every session, grouped by project, in the order the hub first saw them" }))] : []));
}

/** The filter's list: every host and every account, each where there are several or one is left out, and every project. */
export function filterList(units: readonly Placed[], view: View, accounts: readonly Account[] = []): El<ViewDo>[] {
  const { hosts, projects } = leavable(units);
  const one = (id: string, name: string, on: boolean, does: ViewDo) =>
    toggle({ id, on, tip: on ? `${name}'s sessions are left out: a click lists them again` : `a click leaves ${name}'s sessions out`, does }, h("span", { className: "name", textContent: name }));
  const ofView = (id: string) => one(id, named(id), view.hidden.includes(id), { view: { hidden: view.hidden.includes(id) ? view.hidden.filter((x) => x !== id) : [...view.hidden, id] } });
  return [...(hosts.length > 1 ? hosts : []).map(ofView), ...(accounts.length > 1 || accounts.some((a) => a.hidden) ? accounts : []).map((a) => one(`account:${a.account}`, a.name, a.hidden, { account: a.account })),
    ...projects.map(ofView)];
}

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowUp: -1, h: -1, k: -1, ArrowRight: 1, ArrowDown: 1, l: 1, j: 1 };
/** What a key does on a row of controls whose letters are `letters`, the keyboard on the one at `at`: which one it goes to, taking it too
 * where the key is its letter, or that it leaves the row; null where the key is none of the row's. */
export function alongKey(key: string, letters: readonly (string | undefined)[], at: number): { focus: number; take?: true } | "leave" | null {
  const step = STEPS[key], n = letters.length, own = letters.indexOf(key);
  if (key === "Escape") return "leave";
  if (step && n) return { focus: (at + step + n) % n };
  if (key === "Home" || key === "End") return { focus: key === "Home" ? 0 : n - 1 };
  return own < 0 ? null : { focus: own, take: true };
}
