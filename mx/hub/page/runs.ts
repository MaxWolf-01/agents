// What an idle session waits on, at the top of its page's turns: one line naming the run, or how many, and how long the oldest has run, which
// opens to each run's age and command and the watchers in one quiet line after them.
import type { Placed } from "./rail.ts";
import { runs, unreadJobs, watchers } from "./sessions.ts";
import { clock, shortTime } from "./times.ts";
import { h, type El } from "./view.ts";

/** When a command started, the day too where that was before today, and how long it has run. */
function since(at: number, now: number): string {
  const started = new Date(at * 1000), today = started.toDateString() === new Date(now * 1000).toDateString();
  return `since ${today ? "" : `${started.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} `}${clock(at * 1000)} · ${age(at, now)}`;
}
const age = (at: number, now: number): string => shortTime(Math.max(0, now - at));

export function runsBlock(u: Placed | null | undefined, now: number): El<never> | null {
  const waits = runs(u), quiet = watchers(u), unread = unreadJobs(u), n = waits.length;
  if (!u || !["idle", "busy"].includes(u.state) || !(n || unread)) return null;
  const known = waits.map((r) => r.at).filter(Boolean), span = (textContent: string, className = "") => h("span", { className, textContent });
  return h("details", { id: "hub-runs", ariaLabel: "the session's jobs that still run" },
    h("summary", { title: waits.map((r) => r.what).join("\n") }, span("", "mark"), h("span", { className: "v-meta head" }, span(u.state === "idle" ? "idle" : "working", "who"),
      span(!n ? "" : u.state === "idle" ? " · waiting on " : " · also running "), span(n === 1 ? waits[0]!.what : n ? `${n} jobs` : "", "what"),
      span(known.length ? ` · ${age(Math.min(...known), now)}` : ""), ...(unread ? [span(" · its jobs could not be read", "unread")] : []))),
    h("div", { className: "body" }, ...(unread ? [h("p", { className: "v-meta unread", textContent: `it may wait on one that does not show: ${u.jobs_unread}` })] : []),
      ...(n ? [h("ul", {}, ...waits.map((r) => h("li", {}, r.what, span(r.at ? since(r.at, now) : "", "v-meta age"), h("code", { textContent: r.command }))))] : []),
      ...(quiet.length ? [h("p", { className: "v-meta watching", title: quiet.map((r) => r.command).join("\n"),
        textContent: `also running until stopped: ${quiet.map((r) => (r.at ? `${r.what} · ${age(r.at, now)}` : r.what)).join("; ")}` })] : [])));
}
