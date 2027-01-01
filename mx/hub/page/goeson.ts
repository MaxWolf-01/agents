// What a hand-off goes on in: the base harness, the model and the effort, set to what the session runs on now.
import type { GoesOn, Harness, Targets } from "./contract.ts";
import type { Placed } from "./rail.ts";
import { effortsOf, owning } from "./start.ts";
import { h, kept, type El } from "./view.ts";

export type OnPart = "harness" | "model" | "effort";
/** A session, and what its host's hub says a hand-off there may go on in. */
export interface Choice {
  u: Placed;
  harnesses: readonly Harness[];
  profiles: Targets["profiles"];
}
/** Null where the session's hub lets a hand-off pick nothing. */
export const choiceOf = (u: Placed | null | undefined, targets: Targets | null | undefined): Choice | null =>
  u?.handoff?.harness && targets?.harnesses?.some((x) => x.id === u.handoff!.harness) ? { u, harnesses: targets.harnesses, profiles: targets.profiles } : null;

const harnessOf = (c: Choice, on: GoesOn): Harness => c.harnesses.find((x) => x.id === (on.harness ?? c.u.handoff!.harness))!;
const words = (name: string): string[] => name.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
/** What the session runs on as its status line names it: Antigravity names the effort in the model, as in `Gemini Carbon (High)`. */
function now(c: Choice): { model: string; effort: string } {
  const model = c.u.context?.model ?? "", named = /^(.*\S)\s*\((\w+)\)$/.exec(model), effort = named?.[2]!.toLowerCase() ?? "";
  return named && harnessOf(c, {}).efforts.includes(effort) ? { model: named[1]!, effort } : { model, effort: c.u.context?.effort ?? "" };
}
/** The efforts there are on what is picked, and the one it has where none is, empty where that is the base harness's to say. */
function efforts(c: Choice, on: GoesOn): { all: string[]; own: string } {
  const harness = harnessOf(c, on), runs = now(c);
  if (on.harness) return { all: effortsOf(harness, on.model ?? ""), own: "" };
  const running = runs.model && harness.models.find((m) => words(runs.model).every((w) => words(m.name).includes(w)))?.name;
  const all = effortsOf(harness, on.model ?? (running || ""));
  return { all, own: all.includes(runs.effort) ? runs.effort : "" };
}

/** What is picked once `k` is set to `value`, empty for what it is now: another base harness starts on its defaults, under the profile that owns
 * the session's directory, and an effort stays where the model takes it. */
export function repicked(c: Choice, on: GoesOn, k: OnPart, value: string): GoesOn {
  if (k === "harness") {
    const account = c.harnesses.find((x) => x.id === value)?.accounts && owning(c.profiles, c.u.cwd ?? "").profile?.dir;
    return value ? { harness: value, ...(account && { account }) } : {};
  }
  const { [k]: _, ...rest } = on, next: GoesOn = { ...rest, ...(value && { [k]: value }) };
  const { effort, ...without } = next;
  return effort && !efforts(c, next).all.includes(effort) ? without : next;
}
/** What is picked, in words: the base harness where that is another, the model and the effort. */
export const onWords = (on: GoesOn, harnesses: readonly Harness[] = []): string =>
  kept([on.harness && (harnesses.find((x) => x.id === on.harness)?.name ?? on.harness), on.model, on.effort && `${on.effort} effort`]).join(", ");

export function picks(c: Choice, on: GoesOn): El<{ pick: OnPart }>[] {
  const runs = now(c), effort = efforts(c, on), harness = harnessOf(c, on), unsaid = on.harness ? "default" : "as now";
  const select = (k: OnPart, title: string, options: [value: string, label: string][], picked: string): El<{ pick: OnPart }> =>
    h("select", { ariaLabel: k === "harness" ? "base harness" : k, title, className: picked ? "picked" : "", do: { pick: k } },
      ...options.map(([value, label]) => h<{ pick: OnPart }>("option", { value, textContent: label, selected: value === picked })));
  const own = c.u.handoff!.harness!, profile = c.profiles.find((p) => p.dir === on.account);
  return kept([
    select("harness", "the program the fresh context runs in; another than now starts in the same pane, in its default permission mode",
      c.harnesses.map((x) => [x.id === own ? "" : x.id, x.name]), on.harness ?? ""),
    profile && c.profiles.length > 1 && h<{ pick: OnPart }>("span", { textContent: profile.name, title: `the profile that owns ${c.u.cwd}` }),
    select("model", "the model the fresh context runs on", [["", (!on.harness && runs.model) || unsaid], ...harness.models.map((m): [string, string] => [m.name, m.name])], on.model ?? ""),
    select("effort", "its effort", [...(effort.own ? [] : [["", on.model ? "default" : unsaid] as [string, string]]), ...effort.all.map((e): [string, string] => [e === effort.own ? "" : e, e])], on.effort ?? ""),
  ]);
}
