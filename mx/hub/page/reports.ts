// The reports: every page a scheduled job rewrites and names in its job run log line (`run-log --page`), the home's last entry.
import type { Report, Reports } from "./contract.ts";
import { placeIcon } from "./icons.ts";
import { ago } from "./times.ts";
import { h, type Child, type El } from "./view.ts";

export type ReportsDo = { look: string };
type Part = El<ReportsDo>;

const changedSince = ({ reports }: Reports): number => reports.filter((r) => r.fresh).length;
export const freshReports = (all: Reports): { count: number; title: string } => ({ count: changedSince(all), title: `${changedSince(all)} changed since you looked` });

export function reportsPane(all: Reports, now: number): Part {
  const { reports, days } = all;
  return h("section", { className: "pane reports" },
    h("div", { className: "top" }, h("div", {}, h("h2", { textContent: "reports" }),
      h("div", { className: "q", textContent: `${changedSince(all)} changed since you looked · ${reports.length} reports` }))),
    ...[...Map.groupBy(reports, (r) => r.group)].flatMap(([group, rs]) => [h("h3", { textContent: group }), ...rs.map((r) => row(r, days, now))]),
    h("div", { className: "q legend" }, `the last ${days} days: a tick per change, `, h("i", { className: "tick" }), "one you have not looked at since, a dot per look"));
}

/** What the report says now: its last run's failure, else its headline beside what it was at the last look. */
function says(r: Report): Part {
  if (r.last_run.outcome === "fail") return h("span", { className: "q what failed", textContent: `last run failed: ${r.last_run.reason ?? ""}` });
  const was = new Map(r.was ?? []);
  return h("span", { className: "q what" }, ...(r.headline ?? []).flatMap(([label, value], i): Child<never>[] => [
    ...(i ? [" · "] : []), was.has(label) && was.get(label) !== value ? h("b", { textContent: `${was.get(label)} → ${value}` }) : `${value}`, ` ${label}`]));
}

/** A tick per change, in the accent where no look came after it, and a dot per look. */
function strip(r: Report, days: number, now: number): Part {
  const W = 200, from = now - days * 86400, x = (t: number) => (2 + ((t - from) / (now - from)) * (W - 4)).toFixed(1);
  return h("div", { className: "days", title: `the last ${days} days: ${r.changes.length} changes, ${r.looks.length} looks` },
    h("svg", { viewBox: `0 0 ${W} 22`, preserveAspectRatio: "none", "aria-hidden": "true" }, h("line", { className: "base", x1: 0, x2: W, y1: 13.5, y2: 13.5 }),
      ...r.changes.map((t) => h("line", { className: `chg${r.looked == null || t > r.looked ? " unseen" : ""}`, x1: x(t), x2: x(t), y1: 2, y2: 13 })),
      ...r.looks.map((t) => h("circle", { className: "look", cx: x(t), cy: 18, r: 2.6 }))));
}

const when = (label: string, at: number | null, now: number): Child<never>[] =>
  [label, h("span", { className: "ago", textContent: at ? ago(at, now) : "never", ...(at && { dataset: { at } }) })];

function row(r: Report, days: number, now: number): Part {
  const justNow = r.looked != null && now - r.looked < 120;
  return h("div", { className: `rrow${r.fresh ? "" : " quiet"}` },
    h("span", { className: "rmark", dataset: { fresh: r.fresh }, title: r.fresh ? "changed since you last looked" : "nothing new since you looked" }),
    h("div", { className: "name" },
      h("a", { className: "t", href: "/f" + r.page.split("/").map(encodeURIComponent).join("/"), target: "_blank", textContent: r.title, title: r.page }), says(r)),
    strip(r, days, now),
    h("span", { className: "q when" }, ...when("changed ", r.changed, now), " · ", ...when("looked ", r.looked, now)),
    h("button", { className: "seen", dataset: { job: r.job }, title: "you looked at it now: the next change marks it again", do: { look: r.job } },
      placeIcon(justNow ? "check" : "eye", "1.1em"), "seen"));
}
