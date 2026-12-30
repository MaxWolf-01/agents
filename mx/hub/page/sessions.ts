// What a unit's session says of itself in words, and what may be done with it: the rail, the home and the session's box say the same.
import type { Background, Stale, Unreachable } from "./contract.ts";
import { needs, type Placed } from "./rail.ts";
import { dayClock } from "./times.ts";
import { h, type El } from "./view.ts";

export const STALE_AGE = 5;
export const STALE_HOLD = 0.5;

/** A host whose state is stale and more than STALE_AGE seconds old says from when it is, in one place per host;
 * a peer that does not answer is shown as today. STALE_HOLD keeps a quick refresh after a quiet spell from flashing. */
export function staleHosts(
  hosts: readonly { host: string; unreachable: Unreachable | null; stale: Stale | null }[],
  since: ReadonlyMap<string, number>,
  now: number,
): { lines: string[]; nextMs: number; tracked: Map<string, number> } {
  const tracked = new Map<string, number>();
  const lines: string[] = [];
  let nextMs = Infinity;
  for (const h of hosts) {
    if (h.unreachable || !h.stale) continue;
    const first = since.get(h.host) ?? now;
    tracked.set(h.host, first);
    const held = now - first;
    const at = typeof h.stale.at === "number" ? h.stale.at : null;
    const age = at !== null ? now - at : held;
    if (age > STALE_AGE && (at === null || held >= STALE_HOLD)) {
      lines.push(at !== null ? `${h.host}: as read at ${dayClock(at * 1000)}` : `reading ${h.host}`);
    } else {
      const wait = Math.max(STALE_AGE - age, at !== null ? STALE_HOLD - held : 0);
      nextMs = Math.min(nextMs, Math.max(50, Math.ceil(wait * 1000) + 50));
    }
  }
  return { lines, nextMs, tracked };
}

export const silent = (host: string, slow?: boolean): string => `${host} ${slow ? "answers too slowly" : "does not answer"}`;
export const notAnswering = (host: string, { at, slow }: Unreachable): string => `${silent(host, slow)}${at ? `; as read at ${dayClock(at * 1000)}` : ""}`;

const waitsWords = (job: { job: string; command: string }) => `job ${job.job} waits for you: ${job.command}`;
/** Where its status line goes on the rail: a job of its own that waits on you comes first. */
export const saidLine = (u: Placed): string | null => (u.tty_job ? waitsWords(u.tty_job) : u.status_line);
/** Its running jobs, runs and watchers apart (container-hub's docstring defines both). */
export const runs = (u?: Placed | null): Background[] => (u?.background ?? []).filter((r) => !r.watcher);
export const watchers = (u?: Placed | null): Background[] => (u?.background ?? []).filter((r) => r.watcher);
/** Why its jobs could not be read, in words, which leaves those above as last read; null where they were. */
export const unreadJobs = (u?: Placed | null): string | null =>
  u?.jobs_unread && !u.unreachable ? `its jobs could not be read, so it may wait on one that does not show: ${u.jobs_unread}` : null;
export const readyToHandOff = (u: Placed): boolean => u.state === "idle" && u.handoff?.offer === "hand-off" && !u.handoff.behind && !u.handoff.unheard;

/** One the search found, which no unit holds, is gone to and not resumed from its row. */
export const resumable = (u: Placed & { indexed?: true | undefined }): boolean =>
  u.state === "ended" && !!u.session && !u.unreachable && !u.forked && !u.released && !u.indexed;
/** Why nothing is typed into its pane, and "" where it is. The tab says these without asking the hub. */
export function paneRefusal(u?: Placed | null): string {
  if (!u?.session) return "the loose pages are of no session";
  if (u.unreachable) return silent(u.host, u.unreachable.slow);
  if (u.state === "ended") return "the session has ended";
  if (!u.panes?.length) return "the session runs in no tmux pane";
  return "";
}

const STATE_WORDS: Record<string, string> = { busy: "working", idle: "idle", waiting: "blocked" };
const COPY_WORDS: Record<string, string> = {
  ended: "its process had exited, so the copy is complete",
  idle: "its turn had ended with nothing left running, so the copy is complete unless someone typed into it since",
  working: "it was working, so the copy is behind",
};
export const copyWords = (copy: NonNullable<Placed["copy"]>): string => `Its copy was pulled at ${dayClock(copy.at * 1000)}, when ${COPY_WORDS[copy.state] ?? copy.state}.`;
export function forkedWords({ on, at, session, pulled, after }: NonNullable<Placed["forked"]>): string {
  const went = !after ? "what it wrote here since is not known"
    : !after.bytes ? "it wrote nothing after the point the fork started from"
    : `it wrote ${Math.max(1, Math.round(after.bytes / 1024))} kB after the point the fork started from`
      + (after.turns ? `, ${after.turns} turn${after.turns > 1 ? "s" : ""} of it ended` : ", in no turn that ended");
  return `forked on ${on} at ${dayClock(at * 1000)} as ${session.slice(0, 8)}, from its copy pulled at ${dayClock(pulled * 1000)}; ${went}. It goes on there, and nothing is typed into it here.`;
}
export const releasedWords = ({ to, at }: NonNullable<Placed["released"]>): string =>
  `released to ${to} at ${dayClock(at * 1000)}; it is ${to}'s now, and resumes there under its own id. Nothing is typed into it here.`;
export const resumeTitle = (u: Placed): string => `resume it in a new tmux window, under its own id, on the model, effort and permission mode it last ran with: ${u.resume}`;
export const forkTitle = (u: Placed, home: string): string =>
  `a new session on ${home}, under a new id, from the history in ${u.host}'s copy; ${u.copy ? copyWords(u.copy) : ""}`;

export const killedWords = (u: Placed, manyHosts: boolean): string =>
  `closed unexpectedly at ${dayClock(u.killed!.at * 1000)}${manyHosts ? ` on ${u.host}` : ""}: ${u.killed!.cause}`;

/** The dot beside "hub": slow where a peer answers too slowly, else gone where one does not answer, each named with why. */
export const connShown = (peers: readonly { host: string; unreachable: Pick<Unreachable, "why" | "slow"> }[]): { state: "slow" | "gone" | ""; title: string } => ({
  state: peers.some((h) => h.unreachable.slow) ? "slow" : peers.length ? "gone" : "",
  title: peers.map(({ host, unreachable: { why, slow } }) => (why?.startsWith(`${host} `) ? why : `${silent(host, slow)}${why ? `: ${why}` : ""}`)).join("\n"),
});

/** Whether a turn of it is under way, one blocked in its terminal included; null where its host does not answer. */
export const turnRuns = (u: Placed | undefined | null): boolean | null => (!u || u.unreachable ? null : u.state === "busy" || u.state === "waiting");

/** Its state in the session page's bar: null where the box says what there is to know (ended, on another host, forked, released). */
export function stateShown(u: Placed | undefined | null, current: string | null): { word: string; state: string; needs?: true } | null {
  if (!u?.session || u.state === "ended" || u.unreachable || u.forked || u.released || !u.pane) return null;
  if (u.tty_job) return { word: `job ${u.tty_job.job} waits for you`, state: "tty-job" };
  if (u.state === "waiting") return { word: "blocked", state: "blocked" };
  if (u.state === "idle" && needs(u, current)) return { word: "waiting on you", state: "waiting", needs: true };
  return { word: STATE_WORDS[u.state] ?? u.state, state: u.state === "busy" ? "working" : "waiting" };
}

/** Its state as a mark: a ring idle, turning while it works, filled where it needs you or waits on a run, red while it is blocked in its
 * terminal, two rings where it is ready to hand off, and the purple dot alone, whatever else holds, where a job of its own waits on you. Nothing
 * for an ended session. */
export function mark(u: Placed | null | undefined, current: string | null): El<never> {
  if (!u?.state || u.state === "ended") return h("span", { className: "mark" });
  const idle = u.state === "idle", why = needs(u, current), waits = idle ? runs(u) : [], unread = unreadJobs(u), ready = readyToHandOff(u);
  const says = [why ? `needs you: ${why.join(", ")}` : waits.length ? `waiting on ${waits.map((r) => r.what).join("; ")}`
    : idle ? "idle, nothing on its page waits on you" : [STATE_WORDS[u.state] ?? u.state, u.waiting_for].filter(Boolean).join(": "),
  ready && "ready to hand off", unread].filter(Boolean).join("; ");
  const drawn = u.tty_job ? { ttyJob: "" } : {
    ...(why ? { needs: "" } : waits.length ? { runs: "" } : unread ? { jobsUnread: "" } : {}),
    ...(ready && (why || waits.length || !unread) ? { handoff: "" } : {}),
  };
  const title = u.tty_job ? `${waitsWords(u.tty_job)}; ${says}` : says;
  return h("span", { className: "mark", dataset: { state: u.state, ...(u.unreachable && { unreachable: "" }), ...drawn },
    title: u.unreachable ? `${notAnswering(u.host, u.unreachable)}, when it was ${title}` : title });
}
