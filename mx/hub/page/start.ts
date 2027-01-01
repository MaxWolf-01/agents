// The form that starts a session: one typed line finds the project and takes tokens for the rest, a project brings what it would start with,
// and every setting is a row of direct picks. What it offers is each answering host's hub's to say.
import type { Harness, Picked, Profile, StartOffer } from "./contract.ts";
import { fzfRank } from "./finding.ts";
import type { Start } from "./rows.ts";

/** The rows of picks, from the top. */
export const ROWS = ["harness", "profile", "host", "model", "effort", "mode"] as const;
export type Setting = (typeof ROWS)[number];
/** A path several hosts offer is one project, `last` its latest start through a hub, on any of them. */
export interface Project {
  path: string;
  /** With the home directory as ~, or as typed. */
  shown: string;
  hosts: string[];
  agent?: boolean;
  at?: number;
  last?: Picked & { host: string };
  /** A path typed that is no project. */
  typed?: true;
}
export interface Form extends Readonly<Record<Setting, string>> {
  /** The host whose hub serves this tab. */
  readonly home: string;
  readonly offers: ReadonlyMap<string, StartOffer>;
  /** Why a host offers nothing, in words, once that is known. */
  readonly silent: ReadonlyMap<string, string>;
  readonly projects: readonly Project[];
  readonly line: string;
  /** The projects the line finds, and the place in them of the one highlighted. */
  readonly shown: readonly Project[];
  readonly hl: number;
  readonly project: Project | null;
  /** Whether the project is settled on, which folds the list away. */
  readonly taken: boolean;
  /** Whether a path no project of the host's is at is a directory there, as its hub said, by `dirKey`. */
  readonly dirs: ReadonlyMap<string, boolean>;
  /** The settings picked by hand, which another project leaves as they are. */
  readonly touched: ReadonlySet<Setting>;
}

export const empty = (home: string): Form => ({ home, offers: new Map(), silent: new Map(), projects: [], line: "", shown: [], hl: 0, project: null, taken: false, dirs: new Map(),
  touched: new Set(), host: "", harness: "", profile: "", model: "", effort: "", mode: "" });

export const offerOf = (f: Form, host = f.host): StartOffer | undefined => f.offers.get(host);
/** The host a start goes to where none is picked. */
const startsOn = (f: Form): string => offerOf(f, f.home)?.starts_on ?? f.home;
/** Whether the form shows another host's offer in place of that one's, which a start takes only once it is picked. */
const standsIn = (f: Form): boolean => f.host !== startsOn(f) && !f.touched.has("host");
const dirKey = (host: string, path: string): string => `${host} ${path}`;
/** Whether a host has the directory; undefined where that is not known yet. */
const has = (f: Form, path: string, host = f.host): boolean | undefined => offerOf(f, host)?.projects.some((p) => p.path === path) || f.dirs.get(dirKey(host, path));
const profiles = (f: Form, host = f.host): Profile[] => offerOf(f, host)?.profiles ?? [];
export const profileNamed = (f: Form, name = f.profile, host = f.host): Profile | undefined => profiles(f, host).find((p) => p.name === name);
export const tilde = (path: string, home = ""): string => (home && path.startsWith(`${home}/`) ? `~${path.slice(home.length)}` : path);
const untilde = (path: string, home = ""): string => (path === "~" ? home : path.startsWith("~/") ? home + path.slice(1) : path);

/** The profile a path starts under on a host. */
export const ownerOf = (f: Form, path: string, host = f.host): { profile?: Profile; prefix: string } => owning(profiles(f, host), untilde(path, offerOf(f, host)?.home));
/** The profile of these a path starts under: the one owning the longest prefix of it, else the default. */
export function owning(all: readonly Profile[], path: string): { profile?: Profile; prefix: string } {
  const full = path.replace(/(.)\/$/, "$1");
  const owner = all.flatMap((profile) => profile.paths.map((prefix) => ({ profile, prefix })))
    .filter(({ prefix: x }) => full === x || full.startsWith(x === "/" ? x : `${x}/`)).sort((a, b) => b.prefix.length - a.prefix.length)[0];
  const profile = all.find((p) => p.default) ?? all[0];
  return owner ?? { ...(profile && { profile }), prefix: "" };
}
/** A base harness as a host's hub offers it; the default one, the first, where that hub offers no such. */
export const harnessOf = (f: Form, host = f.host, id = f.harness): Harness | undefined => {
  const all = offerOf(f, host)?.harnesses;
  return all?.find((x) => x.id === id) ?? all?.[0];
};
/** Whether a start there is made under a profile. */
export const takesProfile = (f: Form, host = f.host, id = f.harness): boolean => harnessOf(f, host, id)?.accounts !== false;
const offers = (on: Harness | undefined, model: string): boolean => !!on?.models.some((m) => m.name === model);
export const effortsOf = (on: Harness, model: string): string[] => on.models.find((m) => m.name === model)?.efforts ?? on.efforts;
const usual = (f: Form): string | undefined => f.project ? ownerOf(f, f.project.path).profile?.name : undefined;
/** Whether the profile picked is not the project's usual one. */
export const overridden = (f: Form): boolean => !!f.project && !!f.profile && f.profile !== usual(f);
export function why(f: Form): string {
  const { profile, prefix } = f.project ? ownerOf(f, f.project.path) : {};
  if (!profile) return "";
  const own = prefix ? `${tilde(prefix, offerOf(f)?.home)} is ${profile.name}'s` : `no profile owns this path; ${profile.name} is the default`;
  return overridden(f) ? `picked by you; usual here: ${profile.name} (${own})` : `usual here (${own})`;
}

/** Every answering host's projects as one list, latest first. */
function merged(all: ReadonlyMap<string, StartOffer>): Project[] {
  const byPath = new Map<string, Project>();
  for (const [host, o] of all) for (const p of o.projects) {
    const last = p.last && { ...p.last, host }, had = byPath.get(p.path);
    const latest = !had?.last || (last && (last.at ?? 0) > (had.last.at ?? 0)) ? last : had.last;
    byPath.set(p.path, { path: p.path, shown: had?.shown ?? tilde(p.path, o.home), agent: p.agent || !!had?.agent, at: Math.max(p.at, had?.at ?? 0),
      hosts: [...(had?.hosts ?? []), host], ...(latest && { last: latest }) });
  }
  return [...byPath.values()].sort((a, b) => b.at! - a.at!);
}
/** What a project starts with: the host a start goes to, or while that one offers nothing, this host or the first that has the project; its
 * profile there by its path; and its last start's settings, on whichever host that was, else those of the host's last start. */
export function defaultsFor(f: Form, p: Project | null): Record<Setting, string> {
  const hosts = p?.hosts ?? [...f.offers.keys()], first = startsOn(f), host = f.offers.has(first) ? first : hosts.includes(f.home) ? f.home : hosts[0] ?? "";
  const last = p?.last ?? offerOf(f, host)?.last ?? {};
  return { host, harness: harnessOf(f, host, last.harness ?? "")?.id ?? "", model: last.model ?? "", effort: last.effort ?? "", mode: last.mode ?? "",
    profile: ownerOf(f, p?.path ?? "", host).profile?.name ?? "" };
}

/** Another host may lack the base harness picked, and another base harness or model take neither the effort nor the mode picked before it. */
function held(f: Form): Form {
  const on = harnessOf(f);
  if (!on) return f;
  const model = on.id === f.harness ? f.model : "";
  return { ...f, harness: on.id, model, effort: effortsOf(on, model).includes(f.effort) ? f.effort : "", mode: on.modes.includes(f.mode) ? f.mode : "" };
}
/** A project brings its defaults: its profile always, so an override is this project's alone, the rest where untouched. */
function withProject(f: Form, project: Project | null): Form {
  const d = defaultsFor(f, project), untouched = (["host", "harness", "model", "effort", "mode"] as const).filter((k) => !f.touched.has(k));
  const brought: Form = { ...f, project, ...Object.fromEntries(untouched.map((k) => [k, d[k]])) };
  const elsewhere = brought.harness !== d.harness && !f.touched.has("model"); // its last model ran on another base harness
  return held({ ...brought, ...(elsewhere && { model: "" }), profile: ownerOf(brought, project?.path ?? "").profile?.name ?? "" });
}
/** A setting picked. A model is picked on the base harness it is picked under. Another host has profiles of its own: the one picked where it
 * has it, else the project's usual there. */
export function picked(f: Form, k: Setting, value: string): Form {
  const loses = k === "harness" && value !== f.harness && !offers(harnessOf(f, f.host, value), f.model);
  const next: Form = { ...f, ...(loses && { model: "" }), [k]: value, touched: new Set([...f.touched, k, ...(k === "model" ? ["harness" as const] : [])]) };
  if (k !== "host") return held(next);
  const keeps = profileNamed(next) && f.touched.has("profile");
  return held(find({ ...next, ...(!keeps && { profile: usual(next) ?? defaultsFor(next, null).profile }) }));
}

type Token = { k: Exclude<Setting, "harness" | "model">; value: string } | { k: "model"; value: string; harness: string };
/** What a word of the line sets, or null where it is part of the project's name. An effort or a mode only another base harness or model takes
 * is a setting too. A model comes with the base harness it runs on: the one picked where that offers it, else one that does; a name after m:
 * is the picked one's to take. */
function token(f: Form, word: string): Token | null {
  const w = word.toLowerCase(), on = harnessOf(f);
  if (!on) return null;
  const all = [on, ...offerOf(f)!.harnesses], named = (sign: string) => w.startsWith(sign) && w.length > 1;
  if (named("@")) { const value = [...f.offers.keys()].find((x) => x.toLowerCase().startsWith(w.slice(1))); return value ? { k: "host", value } : null; }
  if (named("#")) { const p = profiles(f).find((x) => x.name.toLowerCase().startsWith(w.slice(1))); return p ? { k: "profile", value: p.name } : null; }
  if (/^m:./.test(word)) return { k: "model", value: word.slice(2), harness: on.id };
  const offering = all.find((x) => offers(x, w));
  if (offering) return { k: "model", value: w, harness: offering.id };
  if (all.some((x) => x.efforts.includes(w))) return { k: "effort", value: w };
  const mode = all.flatMap((x) => x.modes).find((m) => [m, m.split(/-|(?=[A-Z])/)[0]!].some((x) => x.toLowerCase() === w));
  return mode ? { k: "mode", value: mode } : null;
}
const words = (line: string): string[] => line.split(/\s+/).filter(Boolean);
const tokens = (f: Form): Token[] => words(f.line).flatMap((w) => token(f, w) ?? []);
const query = (f: Form): string => words(f.line).filter((w) => !token(f, w)).join(" ");

export interface Completion {
  word: string;
  label: string;
  sub: string;
  colour?: string;
}
/** What the word being typed completes to, one starting @ or # though it already names a host or profile; null where nothing. */
export function completions(f: Form): Completion[] | null {
  const last = /\S*$/.exec(f.line)![0], starts = (name: string) => name.toLowerCase().startsWith(last.slice(1).toLowerCase());
  const all = last.startsWith("@") ? [...f.offers.keys()].filter(starts).map((x) => ({ word: `@${x}`, label: x, sub: x === f.home ? "host, this hub" : "host" }))
    : last.startsWith("#") ? profiles(f).filter((p) => starts(p.name)).map((p) => ({ word: `#${p.name}`, label: p.name, colour: p.colour, sub: "profile" })) : [];
  return all.length ? all : null;
}
/** The line's tokens set, a model first and the rest read anew under it, since they are held to what it takes; one whose value is already
 * set leaves it touched or not as it was. */
function withTokens(f: Form): Form {
  const model = tokens(f).findLast((t) => t.k === "model"), stands = (t: Token) => f.touched.has(t.k) && f[t.k] === t.value;
  if (model && !(stands(model) && f.harness === model.harness)) f = picked(picked(f, "harness", model.harness), "model", model.value);
  for (const t of tokens(f)) if (t.k !== "model" && !stands(t)) f = picked(f, t.k, t.value);
  return f;
}

/** The projects the line finds: latest first, and as fzf ranks them once something is typed, one whose path is what was typed first.
 * A typed path no project is comes first where the host's hub says it is a directory, since typed whole it means itself, and last otherwise,
 * so a fragment of one (~/rep/dot-f) finds the projects. The highlighted one is the pick; it stays on `keep`, a path, where that is found. */
export function find(f: Form, keep?: string): Form {
  const typed = query(f), terms = words(typed.toLowerCase()), typedIs = (p: Project) => [p.path, p.shown].includes(typed);
  const ranked = terms.length ? fzfRank(f.projects, terms, (p) => p.shown, typedIs) : f.projects;
  const itself: Project = { path: untilde(typed, offerOf(f)?.home), shown: typed, typed: true, hosts: [f.host] };
  const shown = !/^[/~]/.test(typed) || ranked.some(typedIs) ? ranked : has(f, itself.path) ? [itself, ...ranked] : [...ranked, itself];
  const kept = shown.findIndex((p) => p.path === keep), hl = kept >= 0 ? kept : Math.min(f.hl, Math.max(0, shown.length - 1)), at = shown[hl];
  const found = { ...f, shown, hl };
  return withTokens(!f.taken && at && f.project?.path !== at.path ? withProject(found, at) : found);
}
export interface DirAsked {
  host: string;
  path: string;
}
/** The path the form's host is to be asked whether it is a directory: the one typed, or the project's where that host lists no such project. Null
 * where there is nothing to ask. */
export function dirAsked(f: Form): DirAsked | null {
  const unknown = [f.shown.find((p) => p.typed), f.project].find((p) => p && has(f, p.path) === undefined);
  return unknown && f.offers.has(f.host) ? { host: f.host, path: unknown.path } : null;
}
/** Whether the form's host has yet to say if it has the project, which a start waits for. */
export const undecided = (f: Form): boolean => !!f.project && f.offers.has(f.host) && has(f, f.project.path) === undefined;
export const sameDir = (a: DirAsked | null, b: DirAsked | null): boolean => a?.host === b?.host && a?.path === b?.path;
/** The host's answer, where the form still asks. */
export const dirAnswered = (f: Form, asked: DirAsked, dir: boolean): Form =>
  sameDir(dirAsked(f), asked) ? find({ ...f, dirs: new Map([...f.dirs, [dirKey(asked.host, asked.path), dir]]) }) : f;

/** The other host to offer in place of one that cannot take the start: one that has the project where one is known, never one that said it has not. */
function instead(f: Form, not: string): string {
  const others = [...f.offers.keys()].filter((x) => x !== not && !(f.project && has(f, f.project.path, x) === false)), other = others.find((x) => f.project?.hosts.includes(x)) ?? others[0];
  return other ? `; pick ${other} to start it there` : "";
}
/** Why the start cannot go to its host, and the host to pick instead; null where it can, or that is not known yet. */
export function blocked(f: Form): string | null {
  const first = startsOn(f);
  if (standsIn(f)) return f.silent.has(first) ? f.silent.get(first)! + instead(f, first) : null;
  return f.project && has(f, f.project.path) === false ? `${f.host} has no ${f.project.shown}${instead(f, f.host)}` : null;
}

export const typed = (f: Form, line: string): Form => find({ ...f, line, taken: false, hl: 0 });
export const completed = (f: Form, word: string): Form => find({ ...f, line: f.line.replace(/\S*$/, `${word} `) });
/** A project settled on: the line keeps its path and the tokens typed. */
export function took(f: Form, at = f.hl): Form {
  const p = f.shown[at];
  if (!p) return f;
  const on = withTokens(f.project?.path === p.path ? f : withProject(f, p));
  return { ...on, hl: at, taken: true, line: `${[p.shown, ...words(f.line).filter((w) => token(on, w))].join(" ")} ` };
}
export type Place = Setting | "line" | "prompt";
/** The row the arrow keys go to from one, past the last the first prompt, before the first the line. */
export function rowFrom(f: Form, k: Setting, step: 1 | -1): Place {
  const rows = ROWS.filter((r) => r !== "profile" || takesProfile(f)), at = rows.indexOf(k) + step;
  return at < 0 ? "line" : rows[at] ?? "prompt";
}
/** What a key does in the line: the form after it, and where the keyboard goes; null where it is the field's own. */
export function lineKey(f: Form, key: string, ctrl = false, shift = false): { form: Form; to?: Place } | null {
  const step = key === "ArrowDown" || (ctrl && (key === "j" || key === "n")) ? 1 : key === "ArrowUp" || (ctrl && (key === "k" || key === "p")) ? -1 : 0;
  const offered = completions(f)?.[0];
  if (step && !f.taken && !offered) {
    const hl = Math.max(0, Math.min(f.shown.length - 1, f.hl + step)), at = f.shown[hl];
    return { form: at ? withProject({ ...f, hl }, at) : f };
  }
  if (step > 0 && f.taken) return { form: f, to: ROWS[0] };
  if (offered && ((key === "Tab" && !shift) || (key === "Enter" && !ctrl))) return { form: completed(f, offered.word) };
  if (key !== "Enter" || ctrl) return null;
  if (f.taken) return { form: f, to: "prompt" };
  const form = took(f);
  return { form, ...(form.taken && { to: "prompt" as const }) };
}

export const OTHER = "\u0000other";
export interface Option {
  value: string;
  label: string;
  title?: string;
  colour?: string;
  on: boolean;
  /** Where in its label its key is, the first letter no earlier option in the row took; -1 where none is left. */
  key: number;
}
/** Every option of a row; a model none of them names is `other`'s. */
export function options(f: Form, k: Setting): Option[] {
  const on = harnessOf(f), none = { value: "", label: "default", title: `${on?.name ?? "the base harness"}'s default` };
  const plain = (all: string[] = []) => all.map((value) => ({ value, label: value }));
  const all: Omit<Option, "on" | "key">[] = {
    harness: () => (offerOf(f)?.harnesses ?? []).map((x) => ({ value: x.id, label: x.id, title: x.name })),
    profile: () => profiles(f).map((p) => ({ value: p.name, label: p.name, colour: p.colour, title: p.dir })),
    host: () => [...f.offers.keys()].map((x) => ({ value: x, label: x, title: x === f.home ? "this hub" : "" })),
    model: () => [none, ...plain(on?.models.map((m) => m.name)), { value: OTHER, label: "other", title: "another model, named" }],
    effort: () => [none, ...plain(on && effortsOf(on, f.model))],
    mode: () => plain(on?.modes),
  }[k]();
  const used = new Set<string>(), custom = !!f.model && !offers(on, f.model);
  return all.map((o) => {
    const letters = o.label.toLowerCase(), key = [...letters].findIndex((c) => /[a-z]/.test(c) && !used.has(c));
    if (key >= 0) used.add(letters[key]!);
    return { ...o, key, on: o.value === OTHER ? custom : f[k] === o.value && !(k === "host" && standsIn(f)) };
  });
}
/** The option of a row that a key picks: its digit or its letter. */
export const optionAt = (row: readonly Option[], key: string): Option | undefined =>
  /^[1-9]$/.test(key) ? row[+key - 1] : row.find((o) => o.key >= 0 && o.label[o.key]!.toLowerCase() === key.toLowerCase());

/** Why a host whose hub predates the base harnesses' row offers nothing. */
export const tooOld = (host: string, offer: Partial<StartOffer>): string | null => (offer.harnesses ? null : `${host} runs an older hub: update it to start a session there`);
/** Whether a host's offer sets the form anew, dropping a model's name half typed: where you did nothing yet, or no host had offered. */
export const setsAnew = (f: Form, untouched: boolean): boolean => untouched || !f.offers.size;
/** A host's offer come in, of the `hosts` asked: it sets the form anew where you did nothing yet, a repo's checkout taken where one is asked
 * for, or the repo's name typed in for the list to find; else it joins what is there, the highlight where it was. */
export function joined(f: Form, host: string, offer: StartOffer, hosts: readonly string[], untouched: boolean, repo: string | null = null): Form {
  const offers = new Map(hosts.flatMap((x) => { const o = x === host ? offer : f.offers.get(x); return o ? [[x, o] as const] : []; })), projects = merged(offers);
  if (offers.size > 1 && !untouched) {
    const g = { ...f, offers, projects }, project = projects.find((p) => p.path === f.project?.path) ?? f.project;
    // the host a start goes to takes the place of the one that stood in for it, a profile picked staying where that host has it
    const on = standsIn(g) && offers.has(startsOn(g)) ? withProject(g, project) : g;
    return find({ ...on, ...(f.touched.has("profile") && profileNamed(on, f.profile) && { profile: f.profile }) }, f.shown[f.hl]?.path);
  }
  const anew = find(withProject({ ...empty(f.home), silent: f.silent, offers, projects }, null));
  if (!repo) return anew;
  // the hub names a repo by its main checkout's directory, `.dotfiles` read as `dotfiles`
  const checkout = projects.find((p) => p.agent && p.path.split("/").pop()!.replace(/^\./, "") === repo), at = find({ ...anew, line: checkout?.shown ?? repo });
  return checkout ? took(at, 0) : at;
}

/** A host known to offer nothing, and why. */
export const withSilent = (f: Form, host: string, why: string): Form => ({ ...f, silent: new Map([...f.silent, [host, why]]) });

/** The start the form holds, as its host's hub is asked for it, or why there is none. `saved` has the host each file put into a prompt was saved on, by
 * its path there. */
export function submitted(f: Form, prompt: string, ask: string, saved: ReadonlyMap<string, string> = new Map()): { start: Start; body: Record<string, string> } | { refused: string } {
  const profile = takesProfile(f) ? profileNamed(f) : null;
  if (!f.project) return { refused: "not started: no project picked" };
  const first = startsOn(f), why = blocked(f) ?? (standsIn(f) ? `${first} has not answered yet${instead(f, first)}` : null);
  if (why) return { refused: `not started: ${why}` };
  const astray = [...saved].find(([path, host]) => host !== f.host && prompt.includes(path));
  if (astray) return { refused: `not started: ${astray[0]} was saved on ${astray[1]}, where a session on ${f.host} cannot read it; put the file in again` };
  if (profile === undefined) return { refused: `not started: ${f.host} offers no profile to start under` };
  const { harness, model, effort, mode } = f, project = f.project.path;
  return { start: { ask, host: f.host, project, shown: f.project.shown, harness, profile: profile?.name ?? "", model, effort, mode, prompt, phase: null, unit: null, error: null },
    body: { project, harness, account: profile?.dir ?? "", model, effort, mode, prompt, ask } };
}
/** A start as its host's hub answered it. */
export const answered = (s: Start, answer: { ok: boolean; unit?: string; pane?: string; error?: string; at?: number }): Start => ({ ...s, unit: answer.unit ?? s.unit,
  ...(answer.at != null && { at: answer.at }),
  error: answer.ok ? null : answer.unit ? answer.error! : answer.pane ? `started, unconfirmed: ${answer.error}` : `not started: ${answer.error}` });
/** Whether a unit is not caught up yet in the held index and needs a `reading` row. */
export const shouldWait = (unitPresent: boolean, at: number | null, readAt: number | null): boolean =>
  !unitPresent || (at != null && readAt !== null && readAt < at);

/** Whether a start row gives way to its unit now, unhiding its account where asked, and whether to frame it
 * (only if the user stayed where they asked from); `gone` is true once a read beginning at or after `at` lacks the unit. */
export function landingStart(
  s: Pick<Start, "unit" | "host" | "error" | "at" | "frame" | "from" | "unhide">,
  rawUnits: readonly { unit: string; account: string | null }[],
  shownUnits: readonly { unit: string }[],
  readAt: number | null,
  hidden: ReadonlySet<string>,
  current: string | null,
): { land: boolean; gone: boolean; unhide: string | null; frame: boolean } {
  if (s.error || !s.unit) return { land: false, gone: false, unhide: null, frame: false };
  const raw = rawUnits.find((u) => u.unit === s.unit);
  if (!raw) return { land: false, gone: s.at != null && typeof readAt === "number" && readAt >= s.at, unhide: null, frame: false };
  if (s.at != null && typeof readAt === "number" && readAt < s.at) return { land: false, gone: false, unhide: null, frame: false };
  const unhide = s.unhide && raw.account && hidden.has(raw.account) ? raw.account : null;
  if (!unhide && !shownUnits.some((u) => u.unit === s.unit)) return { land: false, gone: false, unhide: null, frame: false };
  return { land: true, gone: false, unhide, frame: !!s.frame && current === s.from };
}

/** The form as a failed start had it. */
export function again(f: Form, s: Start): Form {
  f = find({ ...(f.offers.has(s.host) ? picked(f, "host", s.host) : f), line: s.shown });
  if (f.shown[0]?.path === s.project) f = took(f, 0);
  for (const k of ["harness", "profile", "model", "effort", "mode"] as const) if (f[k] !== s[k] && (k !== "profile" || s.profile)) f = picked(f, k, s[k]);
  return f;
}
/** The first prompt of a form that a failed start fills again: that start's, unless the form holds another, which leaves the start on its row. */
export const promptAgain = (typed: string, s: Start): { prompt: string; stays: boolean } =>
  ({ prompt: typed.trim() ? typed : s.prompt, stays: !!typed.trim() && typed.trim() !== s.prompt.trim() });
/** A failed start's first prompt in its session's box, below what was typed there since. */
export const belowTyped = (typed: string, prompt: string): string => [typed.trimEnd(), prompt].filter(Boolean).join("\n\n");
