// The start form drawn: the projects or completions under its line, its rows of picks, and the profiles as declared.
import type { Profile } from "./contract.ts";
import { completions, defaultsFor, offerOf, options, OTHER, overridden, ownerOf, profileNamed, takesProfile, tilde, why, type Form, type Project, type Setting } from "./start.ts";
import { ago } from "./times.ts";
import { h, type El } from "./view.ts";

/** What a click in the form does: a project settled on, a completion taken, a row's option picked, the profiles folded open or away. */
export type StartDo = { take: number } | { complete: string } | { pick: Setting; value: string } | { profiles: true };
type Part = El<StartDo>;

const inked = (colour: string) => ({ style: `--ink:var(--profile-${colour})` });
const cell = (textContent: string, className = "c", title?: string): Part => h("span", { className, textContent, ...(title && { title }) });
const word = (value: string): string => value || "default";
/** The colour of the form's composer: its profile's, or the edge's where it starts under none. */
export const inkOf = (f: Form): string => (takesProfile(f) ? `var(--profile-${profileNamed(f)?.colour ?? "blue"})` : "var(--edge)");

function pathOf({ path, shown }: Project): Part {
  const cut = shown.lastIndexOf("/", shown.length - 2) + 1;
  return h("span", { className: "path", title: path }, cell(shown.slice(0, cut), "dir"), cell(shown.slice(cut), "name"));
}
const PROJECTS_SHOWN = 60;
/** What the word being typed completes to, or the projects, each with what it would start with, quieter where the hub never started it. */
export function projectList(f: Form, now: number): Part[] {
  const offered = completions(f);
  if (offered) return offered.map((c, i) => h("li", { className: `completion${i ? "" : " picked"}`, role: "option", do: { complete: c.word } }, cell(c.word, "word"),
    c.colour ? h("span", { className: "who", textContent: c.label, ...inked(c.colour) }) : h("span", { textContent: c.label }), cell(c.sub, "sub")));
  if (!f.shown.length) return [h("li", { className: "none", textContent: "no project matches; a path starting with ~/ or / is taken as typed" })];
  return f.shown.slice(0, PROJECTS_SHOWN).map((p, i) => {
    const d = defaultsFor(f, p), owner = takesProfile(f, d.host, d.harness) && ownerOf(f, p.path, d.host).profile;
    return h("li", { className: `${i === f.hl ? "picked" : ""}${p.last ? "" : " fresh"}`, role: "option", ariaSelected: String(i === f.hl), do: { take: i },
      title: p.last ? "" : p.typed ? "a directory, as typed: no start here yet" : "no start here through the hub yet: its host's last settings" },
      pathOf(p), cell(word(d.model), "c", d.model), ...[word(d.effort), word(d.mode), d.host].map((v) => cell(v)), cell(p.last?.at ? ago(p.last.at, now).replace(" ago", "") : "", "c age"),
      owner ? h("span", { className: "who", textContent: owner.name, ...inked(owner.colour) }) : cell(d.harness, "who bare"));
  });
}

/** A row's name and its options, every one in sight; `open`, whether the profiles are folded open under theirs. */
export function pickRow(f: Form, k: Setting, open: boolean): Part[] {
  const cap = (textContent: string | number): Part => h("kbd", { className: "cap", textContent });
  const name: Part = k !== "profile" ? h("span", { className: "k", textContent: k })
    : h("button", { type: "button", tabIndex: -1, className: "k", ariaExpanded: String(open), do: { profiles: true },
      title: `${open ? "fold away" : "the profiles"}: each one's directory, the paths it owns, hidden ones (ctrl+alt+m)` }, "profile", cap("ctrl+alt+m"));
  return [name, ...options(f, k).map((o, i): Part => {
    const own = k === "profile" && o.on, letter = o.label[o.key];
    return h("button", { type: "button", tabIndex: -1, className: `o${o.on ? " on" : ""}${own && overridden(f) ? " mine" : ""}`, ariaPressed: String(o.on),
      title: [own ? why(f) : "", o.title, `key ${letter ? `${letter.toLowerCase()} or ` : ""}${i + 1}`].filter(Boolean).join("; "),
      dataset: { value: o.value, ...(o.colour && { ink: "" }) }, ...(o.colour && inked(o.colour)), do: { pick: k, value: o.value } },
      ...(letter ? [o.label.slice(0, o.key), h("u", { textContent: letter }), o.label.slice(o.key + 1)] : [o.label]),
      ...(o.value === OTHER && o.on ? [`: ${f.model}`] : []), cap(i + 1));
  })];
}

/** The profiles as the form's host declares them, hidden ones too, which the form never offers. */
export function profileList(f: Form): Part[] {
  const o = offerOf(f), short = (path: string) => tilde(path, o?.home);
  const line = (p: Profile, hidden: boolean): Part => h("div", { className: `profile${hidden ? " gone" : ""}` }, h("span", { className: "who", textContent: p.name, ...inked(p.colour) }),
    cell(short(p.dir), "dir"), cell(p.paths.map(short).join(", ") || (p.default ? "every path no other profile owns" : "none"), "paths"),
    cell(hidden ? "hidden" : p.default ? "the default" : "shown", "state"));
  return [...(o?.profiles ?? []).map((p) => line(p, false)), ...(o?.hidden ?? []).map((p) => line(p, true))];
}
