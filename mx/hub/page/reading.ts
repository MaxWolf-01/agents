// The hosts' indexes made into the one the tab draws.
import type { Index, Numbers, Row, Unreachable, Usage } from "./contract.ts";
import { hosted, type Net } from "./hosts.ts";

/** A unit of the index as the tab has it: keyed and addressed by its host, unreachable where that host does not answer. */
export type Hosted = Row & { host: string; unreachable?: Unreachable | null };

export interface Whole extends Omit<Index, "units" | "queue" | "life" | "judged"> {
  units: Hosted[];
  hosts: { host: string; unreachable: Unreachable | null }[];
  /** The marks by the item's host and its id there. */
  queue: Record<string, unknown>;
  life: { items: { id: string; host: string; [more: string]: unknown }[]; failed: string[] };
  judged: Record<string, unknown>;
  judgedFailed: string[];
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

const newest = <T>(all: T[], newer: (a: T, b: T) => boolean): T | null =>
  all.reduce<T | null>((a, b) => (a === null || newer(b, a) ? b : a), null);

/** Every host's units in one index. An account's usage is the account's, not the host's, so its row is the one whose limits came last on
 * any host: a host whose sessions on the account have been idle for days still holds a reading from back then. */
export function merged(net: Net, own: Index, others: [host: string, index: Index][]): Whole {
  const units: Hosted[] = own.units.map((u) => hosted(net, net.home, u));
  const usage = new Map<string, Usage>(own.usage.map((a) => [a.account, a]));
  for (const [host, index] of others) {
    units.push(...index.units.map((u) => ({ ...hosted(net, host, u), unreachable: index.unreachable ?? null })));
    for (const a of index.usage) if (!((usage.get(a.account)?.at ?? -Infinity) >= a.at)) usage.set(a.account, a);
  }
  const every: [string, Index][] = [[net.home, own], ...others];
  return {
    ...own, units, usage: [...usage.values()],
    // the quota spender runs on one host; where two hold a state, the newer
    spender: newest(every.flatMap(([, i]) => (i.spender ? [i.spender] : [])), (a, b) => a.at > b.at),
    // each host counts the homes it holds, all of them max's own: the widest count holds the others
    agent_hours: newest(every.flatMap(([host, i]) => (i.agent_hours ? [{ ...i.agent_hours, host }] : [])),
      (a, b) => a.read.length > b.read.length || (a.read.length === b.read.length && a.at > b.at)),
    accounts: Object.assign({}, ...others.map(([, i]) => i.accounts), own.accounts),
    queue: Object.fromEntries(every.flatMap(([host, i]) => Object.entries(i.queue ?? {}).map(([id, m]) => [`${host}\u0000${id}`, m]))),
    life: { items: every.flatMap(([host, i]) => (i.life?.items ?? []).map((l) => ({ ...l, host }))), failed: every.flatMap(([, i]) => i.life?.failed ?? []) },
    // a judgment is by the item's id alone: one host's file judges the items of every host
    judged: Object.assign({}, ...every.map(([, i]) => i.judged?.items)),
    judgedFailed: every.flatMap(([, i]) => i.judged?.failed || []),
    hosts: every.map(([host, i], n) => ({ host, unreachable: n ? i.unreachable ?? null : null })),
  };
}
