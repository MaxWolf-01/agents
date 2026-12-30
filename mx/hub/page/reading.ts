// The hosts' indexes made into the one the tab draws.
import type { Counted, Details, Index, Judgment, Life, LifeItem, Mark, Member, Numbers, Ranking, Row, Unreachable, Usage } from "./contract.ts";
import { hosted, type Net } from "./hosts.ts";

/** A unit of the index as the tab has it: keyed and addressed by its host, unreachable where that host does not answer. */
export type Hosted = Row & { host: string; unreachable?: Unreachable | null };

export interface Whole extends Omit<Index, "units" | "queue" | "life" | "judged" | "ranking" | "kills_missed" | "agent_hours"> {
  units: Hosted[];
  /** With the host that counted them. */
  agent_hours?: Counted | null;
  hosts: { host: string; unreachable: Unreachable | null }[];
  /** The marks by the item's host and its id there. */
  queue: Record<string, Mark>;
  life: { items: (LifeItem & { host: string })[]; failed: Life["failed"] };
  judged: Record<string, Judgment>;
  judgedFailed: string[];
  ranking: (Ranking & { host: string }) | null;
  /** The hosts that answer and record no session that closes unexpectedly. */
  killsMissed: string[];
}

/** A host whose index the tab has not read. */
export const NOT_READ: Index = { units: [], usage: [], unreachable: { at: null, why: "not read yet" } };

/** A numbers event carries the usage and each unit's row of them whole. */
export const withNumbers = (index: Index, { usage, spender, agent_hours, accounts, rows }: Numbers & { rows: Record<string, Partial<Row>> }): Index => ({
  ...index, usage, spender: spender ?? null, agent_hours: agent_hours ?? null, accounts: { ...index.accounts, ...accounts },
  units: index.units.map((u) => ({ ...u, ...rows[u.unit] })),
});

/** What of a unit's row changes once it is visited at `at`, by the hub's rule (needs_you and rail_index in mx/hub/units.py). */
export const visitedAt = (u: Pick<Row, "agent_opened_at" | "needs_you">, at: number): Pick<Row, "visited" | "agent_opened_at" | "needs_you"> => ({
  visited: at, agent_opened_at: u.agent_opened_at.filter((t) => t > at),
  needs_you: u.needs_you?.questions ? { ...u.needs_you, unseen: false } : null,
});

/** The changes made here and not yet in the index that a visit the hub tells of overtakes: its own of the unit, which would hide what came since. */
export const overtaken = <C extends { what: string; body: { unit?: string } }>(pending: Iterable<C>, unit: string): C[] =>
  [...pending].filter((p) => p.what === "visit" && p.body.unit === unit);

const newest = <T>(all: T[], newer: (a: T, b: T) => boolean): T | null =>
  all.reduce<T | null>((a, b) => (a === null || newer(b, a) ? b : a), null);

/** A worker's home is copied to each of your machines, and what was set aside in it listed by the hub of each: here once, by the host that
 * keeps an act on it, where one does. */
function once(items: Whole["life"]["items"], queue: Whole["queue"]): Whole["life"]["items"] {
  const oneOf = (id: string) => { const twins = items.filter((l) => l.id === id); return twins.find((l) => queue[`${l.host}\u0000life/${id}`]?.sig === l.sig) ?? twins[0]; };
  return items.filter((l) => l.source !== "keep" || oneOf(l.id) === l);
}

/** Every host's units in one index. An account's usage is the account's, not the host's, so its row is the one whose limits came last on
 * any host: a host whose sessions on the account have been idle for days still holds a reading from back then. */
export function merged(net: Net, own: Index, others: [host: string, index: Index][]): Whole {
  const units: Hosted[] = own.units.map((u) => hosted(net, net.home, u));
  const usage = new Map<string, Usage>(own.usage.map((a) => [a.account, a]));
  for (const [host, index] of others) {
    units.push(...index.units.map((u) => ({ ...hosted(net, host, u), unreachable: index.unreachable ?? null })));
    for (const a of index.usage) if (!usage.has(a.account) || (a.at ?? -Infinity) > (usage.get(a.account)!.at ?? -Infinity)) usage.set(a.account, a);
  }
  const every: [string, Index][] = [[net.home, own], ...others];
  const queue = Object.fromEntries(every.flatMap(([host, i]) => Object.entries(i.queue ?? {}).map(([id, m]) => [`${host}\u0000${id}`, m])));
  return {
    ...own, units, usage: [...usage.values()],
    // the quota spender runs on one host; where two hold a state, the newer
    spender: newest(every.flatMap(([, i]) => (i.spender ? [i.spender] : [])), (a, b) => a.at > b.at),
    // each host counts the homes it holds, all of them the user's own: the widest count holds the others
    agent_hours: newest(every.flatMap(([host, i]) => (i.agent_hours ? [{ ...i.agent_hours, host }] : [])),
      (a, b) => a.read.length > b.read.length || (a.read.length === b.read.length && a.at > b.at)),
    accounts: Object.assign({}, ...others.map(([, i]) => i.accounts), own.accounts),
    queue,
    life: { items: once(every.flatMap(([host, i]) => (i.life?.items ?? []).map((l) => ({ ...l, host }))), queue), failed: every.flatMap(([, i]) => i.life?.failed ?? []) },
    // a judgment is by the item's id alone: one host's file judges the items of every host
    judged: Object.assign({}, ...every.map(([, i]) => i.judged?.items)),
    // what ranks it runs on one host too, which is asked only while it answers
    ranking: every.flatMap(([host, i]) => (i.ranking && !i.unreachable ? [{ ...i.ranking, host }] : []))[0] ?? null,
    killsMissed: every.filter(([, i]) => i.kills_missed && !i.unreachable).map(([host]) => host),
    judgedFailed: every.flatMap(([, i]) => i.judged?.failed || []),
    hosts: every.map(([host, i], n) => ({ host, unreachable: n ? i.unreachable ?? null : null })),
  };
}

/** A page two orchestrators opened is a member of each unit under one id; in the layout, where a view's id is unique, it is a view of each. */
export const vid = (unit: string, member: string): string => `${unit}~${member}`;

export interface Shown extends Omit<Whole, "units"> {
  /** With what the tab has read of each one's details; the one gone to from the search that no unit holds is `found`. */
  units: (Hosted & Partial<Details> & { found?: true })[];
  /** Every unit's in one list, each knowing its unit, which is what the layout and the keys walk. */
  members: (Member & { mid: string; group: string })[];
}
/** What the tab shows of the index: nothing of the hidden accounts' units. */
export function shownOf(read: Whole, details: ReadonlyMap<string, Details & { host: string }>, { hidden, sought }: { hidden: ReadonlySet<string>; sought?: string | null }): Shown {
  const extra = sought ? details.get(sought) : undefined;
  const units = [...read.units, ...(extra ? [{ ...extra, number: null, found: true } as unknown as Shown["units"][number]] : [])]
    .filter((u) => u.account === null || !hidden.has(u.account)).map((u) => ({ ...details.get(u.unit), ...u }));
  return { ...read, units, members: units.flatMap((u) => ((u as Partial<Details>).members ?? []).map((m) => ({ ...m, id: vid(u.unit, m.id), mid: m.id, group: u.unit }))) };
}

/** The units of `held` whose details a read lets go: neither laid out nor a hidden account's, whose pages are back as you show it. */
export const letGo = (held: Iterable<string>, laidOut: readonly string[], units: readonly Pick<Hosted, "unit" | "account">[], hidden: ReadonlySet<string>): string[] =>
  [...held].filter((U) => !laidOut.includes(U) && !hidden.has(units.find((u) => u.unit === U)?.account ?? ""));

/** Whether the tab lacks a unit's details as its host's index has them: it holds none, or others than the index names (a hub of another
 * version names none, and an event `named` the unit as changed), or what was kept from before the host answered. Those `asked` for since that
 * index are as new as it, and a unit that left the tab meanwhile lacks none. */
export const lacks = (u: Pick<Hosted, "digest" | "unreachable"> | undefined, held: { digest?: string | null; unreachable?: unknown } | undefined,
  { asked = 0, indexed, named }: { asked?: number | undefined; indexed: number; named: boolean }): boolean =>
  !!u && asked <= indexed && (!held || held.digest !== u.digest || (!u.digest && named) || !!(held.unreachable && !u.unreachable));
