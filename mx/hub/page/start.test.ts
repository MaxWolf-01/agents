import { expect, test } from "bun:test";
import type { Harness, Picked, StartOffer } from "./contract.ts";
import { all, cells, click, texts } from "./fixtures.ts";
import * as S from "./start.ts";
import { inkOf, pickRow, profileList, projectList } from "./startview.ts";

const HOME = "/home/a", NOW = 1_000_000, repo = (name: string) => `${HOME}/repos/${name}`;
const TO_HIGH = ["low", "medium", "high"], TO_MAX = [...TO_HIGH, "xhigh", "max"];
const CLAUDE: Harness = { id: "claude", name: "Claude Code", accounts: true, models: ["fable", "opus", "sonnet", "haiku"].map((name) => ({ name, efforts: TO_MAX })),
  efforts: TO_MAX, modes: ["manual", "acceptEdits", "auto", "plan", "dontAsk", "bypassPermissions"] };
const AGY: Harness = { id: "agy", name: "Antigravity", accounts: false, efforts: [...TO_HIGH, "xhigh"], modes: ["accept-edits", "auto", "plan"],
  models: [{ name: "gemini-4-neon", efforts: [...TO_HIGH, "xhigh"] }, { name: "claude-opus-5-5", efforts: TO_HIGH }] };
const PERSONAL = { name: "personal", dir: `${HOME}/.claude`, paths: [`${HOME}/repos`], colour: "blue", default: true };
const WORK = { name: "work", dir: `${HOME}/.claude-work`, paths: [repo("work")], colour: "violet", default: false };
const OLD = { name: "old", dir: `${HOME}/.claude-old`, paths: [repo("repos-old")], colour: "cyan" };
const picked = (over: Partial<Picked> = {}): Picked => ({ harness: "claude", account: PERSONAL.dir, model: "opus", effort: "high", mode: "auto", ...over });
const NAMES = ["dotfiles", "alpha", "work/helferline", "repos-old/dot-files-2019", "notes"];
const ALPHA = picked({ model: "fable", effort: "xhigh", mode: "plan", at: NOW - 7200 });
/** The latest project first, a minute between them; the hub started a session in alpha before. */
const offer = (over: Partial<StartOffer> = {}): StartOffer => ({ profiles: [PERSONAL, WORK], hidden: [OLD], harnesses: [CLAUDE, AGY], last: picked(), home: HOME,
  projects: NAMES.map((name, i) => ({ path: repo(name), agent: name === "alpha", at: NOW - 60 * i, ...(name === "alpha" && { last: ALPHA }) })), ...over });
const opened = (over: Partial<StartOffer> = {}, asked: string | null = null) => S.joined(S.empty("pc"), "pc", offer(over), ["pc"], true, asked);

const settings = (f: S.Form) => [f.harness, f.profile, f.model, f.effort, f.mode];
const paths = (f: S.Form) => f.shown.map((p) => p.path);
const labels = (f: S.Form, k: S.Setting) => S.options(f, k).map((o) => o.label);
const press = (f: S.Form, ...keys: string[]) => keys.reduce((g, key) => S.lineKey(g, key)!.form, f);
const pick = (f: S.Form, ...picks: [S.Setting, string][]) => picks.reduce((g, [k, value]) => S.picked(g, k, value), f);

test("the form opens on the latest project, with the host's last start's settings, under the profile owning its path", () => {
  const f = opened();
  expect([paths(f), f.project?.path, settings(f), f.taken]).toEqual([NAMES.map(repo), repo("dotfiles"), ["claude", "personal", "opus", "high", "auto"], false]);
});

test("each project shows what it would start with: its own last start's settings, else the host's last start's, quieter", () => {
  const list = projectList(opened(), NOW);
  const shown = Object.fromEntries(list.map((li) => { const [path, ...rest] = cells(li, "li")[0]!; return [path, [...rest, all(li, "li.fresh").length === 1]]; }));
  expect(shown["~/repos/alpha"]).toEqual(["fable", "xhigh", "plan", "pc", "2h", "personal", false]);
  expect(shown["~/repos/dotfiles"]).toEqual(["opus", "high", "auto", "pc", "", "personal", true]);
  expect(shown["~/repos/work/helferline"]).toEqual(["opus", "high", "auto", "pc", "", "work", true]);
  expect(shown["~/repos/repos-old/dot-files-2019"]!.at(-2)).toBe("personal"); // a hidden profile's path falls to the default
});

test("a prefix owns the paths under it and itself, not one that only begins with its letters", () => {
  const owner = (path: string) => S.ownerOf(opened(), path).profile?.name;
  expect([repo("work"), `${repo("work")}/`, "~/repos/work/x", repo("workshop"), "/srv/x"].map(owner)).toEqual(["work", "work", "work", "personal", "personal"]);
});

test("every option of a row is in sight, a hidden profile never offered", () => {
  const f = opened();
  expect(Object.fromEntries(S.ROWS.map((k) => [k, labels(f, k)]))).toEqual({ harness: ["claude", "agy"], profile: ["personal", "work"], host: ["pc"],
    model: ["default", "fable", "opus", "sonnet", "haiku", "other"], effort: ["default", ...TO_MAX], mode: CLAUDE.modes });
  const rows = S.ROWS.flatMap((k) => pickRow(f, k, false)).filter((e) => e.props.className?.split(" ").includes("on"));
  expect(rows.map((e) => e.props.dataset?.["value"])).toEqual(["claude", "personal", "pc", "opus", "high", "auto"]);
});

test("a path typed finds projects, offered itself after them; one that finds none is picked as typed", () => {
  const f = S.typed(opened(), "~/rep/dot-f");
  expect([paths(f), f.project?.path]).toEqual([[repo("repos-old/dot-files-2019"), `${HOME}/rep/dot-f`], repo("repos-old/dot-files-2019")]);
  const none = S.typed(f, "/srv/new-project");
  expect([paths(none), none.project?.path]).toEqual([["/srv/new-project"], "/srv/new-project"]);
  const under = S.typed(f, "~/repos/work/new-thing");
  expect([under.project?.path, under.profile]).toEqual([repo("work/new-thing"), "work"]);
});

test("a path the hub says is a directory goes ahead of what it finds, unless something else was typed or picked since", () => {
  const f = S.typed(opened(), "~/repos"), asked = { host: "pc", path: `${HOME}/repos` };
  expect(S.dirAsked(f)).toEqual(asked);
  const said = S.dirAnswered(f, asked, true);
  expect([paths(said)[0], said.project?.path, said.shown.length > 1, S.dirAsked(said)]).toEqual([`${HOME}/repos`, `${HOME}/repos`, true, null]);
  const since = S.typed(f, "~/repos/x");
  expect(S.dirAnswered(since, asked, true)).toBe(since);
  expect(S.dirAnswered(f, { ...asked, host: "laptop" }, true)).toBe(f);
  expect(S.dirAsked(S.typed(f, "~/repos/alpha"))).toBeNull();
  const two = S.typed(both(), "~/scratch/foo"), path = `${HOME}/scratch/foo`;
  expect([two, S.picked(two, "host", "laptop"), said].map(S.dirAsked)).toEqual([{ host: "pc", path }, { host: "laptop", path }, null]);
});

test("typing finds as fzf ranks, the first found picked; the arrows and ctrl+j, k go along the list and stop at its ends", () => {
  const f = S.typed(opened(), "dtfl");
  expect(paths(f)).toEqual([repo("repos-old/dot-files-2019"), repo("dotfiles")]);
  const second = S.lineKey(f, "j", true)!.form;
  expect([second.project?.path, press(second, "ArrowDown").project?.path, press(second, "ArrowUp").project?.path, press(second, "ArrowUp", "ArrowUp").hl])
    .toEqual([repo("dotfiles"), repo("dotfiles"), repo("repos-old/dot-files-2019"), 0]);
  expect(S.lineKey(f, "j")).toBeNull();
});

test("enter settles on the project found, its last start's settings with it, and goes to the prompt", () => {
  const { form, to } = S.lineKey(S.typed(opened(), "alph"), "Enter")!;
  expect([form.taken, form.line, settings(form), to]).toEqual([true, "~/repos/alpha ", ["claude", "personal", "fable", "xhigh", "plan"], "prompt"]);
  expect(S.lineKey(form, "Enter")).toEqual({ form, to: "prompt" });
  expect(S.lineKey(form, "ArrowDown")).toEqual({ form, to: "harness" });
  expect(S.lineKey(form, "Enter", true)).toBeNull(); // which starts
});

test("words of the line set what they name, the rest finding the project", () => {
  const f = S.typed(opened(), "helf haiku max plan ");
  expect([f.project?.path, ...settings(f)]).toEqual([repo("work/helferline"), "claude", "work", "haiku", "max", "plan"]);
  expect(S.took(f).line).toBe("~/repos/work/helferline haiku max plan ");
  expect(S.typed(opened(), "accept").mode).toBe("acceptEdits"); // by its first word
});

test("# offers the profiles and @ the hosts, tab taking the first; one picked over the project's usual is marked, and says why", () => {
  const f = S.typed(opened(), "helf haiku #pers");
  expect(texts(projectList(f, NOW)[0]!, "li span")).toEqual(["#personal", "personal", "profile"]);
  expect(click(projectList(f, NOW)[0]!, "li")).toEqual({ complete: "#personal" });
  const over = press(f, "Tab");
  expect([over.line, over.profile]).toEqual(["helf haiku #personal ", "personal"]);
  const on = pickRow(over, "profile", false).find((e) => e.props.className === "o on mine")!;
  expect(on.props.title).toBe("picked by you; usual here: work (~/repos/work is work's); /home/a/.claude; key p or 1");
  expect(S.why(opened())).toBe("usual here (~/repos is personal's)");
  expect(S.completions(S.typed(over, "@"))?.map((c) => [c.word, c.sub])).toEqual([["@pc", "host, this hub"]]);
  expect(S.lineKey(f, "Tab", false, true)).toBeNull();
});

test("another project drops a profile picked, and keeps every other setting picked by hand", () => {
  const f = pick(S.typed(opened(), "helf haiku max plan"), ["profile", "personal"]);
  const back = S.typed(S.typed(f, "notes"), "helf");
  expect(settings(back)).toEqual(["claude", "work", "haiku", "max", "plan"]);
});

test("a key in a row picks by digit or by the letter underlined, each letter once", () => {
  const row = S.options(opened(), "mode"), by = (key: string) => S.optionAt(row, key)?.value;
  expect([by("a"), by("2"), by("u"), by("P"), by("9"), by("z"), by("ArrowRight")]).toEqual(["acceptEdits", "acceptEdits", "auto", "plan", undefined, undefined, undefined]);
  expect(S.optionAt(S.options(opened(), "model"), "t")?.value).toBe(S.OTHER);
  expect(texts(pickRow(opened(), "model", false).at(-1)!, "button u")).toEqual(["t"]);
});

test("the arrows go from row to row, the line above them and the prompt below, past the profiles where none is picked", () => {
  const f = opened(), agy = S.picked(f, "harness", "agy");
  expect([S.rowFrom(f, "host", -1), S.rowFrom(agy, "host", -1), S.rowFrom(f, "harness", -1), S.rowFrom(f, "mode", 1)]).toEqual(["profile", "harness", "line", "prompt"]);
});

test("another base harness brings its own models, efforts and modes, and drops the picks it does not take", () => {
  const f = pick(opened(), ["model", "opus"], ["effort", "max"], ["mode", "dontAsk"], ["harness", "agy"]);
  expect([labels(f, "model"), labels(f, "effort"), labels(f, "mode")]).toEqual([["default", "gemini-4-neon", "claude-opus-5-5", "other"], ["default", ...TO_HIGH, "xhigh"], AGY.modes]);
  expect([f.model, f.effort, f.mode, S.takesProfile(f), inkOf(f)]).toEqual(["", "", "", false, "var(--edge)"]);
  const limited = pick(f, ["effort", "xhigh"], ["model", "claude-opus-5-5"]);
  expect([labels(limited, "effort"), limited.effort]).toEqual([["default", ...TO_HIGH], ""]);
  expect(labels(pick(limited, ["model", "gemini-4-neon"]), "effort")).toContain("xhigh");
  expect(S.takesProfile(pick(limited, ["harness", "claude"]))).toBe(true);
});

test("a model typed picks the base harness it runs on, and the words before it are read under that one", () => {
  const at = (line: string, f = opened()) => { const g = S.typed(f, line); return [g.harness, g.model, g.effort, g.mode]; };
  const agy = S.typed(opened(), "claude-opus-5-5 ");
  expect([agy.harness, agy.model]).toEqual(["agy", "claude-opus-5-5"]);
  expect(at("claude-opus-5-5 max dontAsk opus", agy)).toEqual(["claude", "opus", "max", "dontAsk"]);
  expect(at("accept opus", agy)[3]).toBe("acceptEdits");
  expect(at("m:claude-opus-5-5 ").slice(0, 2)).toEqual(["claude", "claude-opus-5-5"]);
  expect(at("m:opus[1m] ", agy).slice(0, 2)).toEqual(["agy", "opus[1m]"]);
});

test("a model named under other stays on the base harness picked, and shows by its name", () => {
  const f = pick(opened(), ["harness", "agy"], ["model", "named-by-hand"]);
  expect([f.harness, texts(pickRow(f, "model", false).at(-1)!, "button")[0]]).toEqual(["agy", "other: named-by-hand4"]);
});

test("a project last started on another base harness shows and brings that one, a base harness picked by hand staying without its model", () => {
  const f = opened({ projects: [{ path: repo("alpha"), agent: true, at: NOW },
    { path: repo("beta"), agent: false, at: NOW - 60, last: picked({ harness: "agy", model: "gemini-4-neon", effort: "low", mode: "accept-edits", at: NOW - 60 }) }] });
  expect(projectList(f, NOW).map((li) => texts(li, "li span.who")[0])).toEqual(["personal", "agy"]);
  const beta = S.typed(f, "beta");
  expect([beta.harness, beta.model, beta.effort, beta.mode]).toEqual(["agy", "gemini-4-neon", "low", "accept-edits"]);
  const claude = S.typed(S.typed(S.picked(beta, "harness", "claude"), "alpha"), "beta");
  expect([claude.harness, claude.model, claude.effort, claude.mode]).toEqual(["claude", "", "low", ""]);
});

// ---- several hosts
const LAPTOP = offer({ profiles: [{ ...PERSONAL, name: "mine", colour: "rose" }], hidden: [], last: picked({ model: "haiku" }),
  projects: [{ path: repo("alpha"), agent: true, at: NOW - 30, last: picked({ model: "sonnet", at: NOW - 60 }) },
    { path: repo("gamma"), agent: false, at: NOW - 40, last: picked({ model: "sonnet", effort: "low", at: NOW - 40 }) }] });
const both = (untouched = true, f = opened()) => S.joined(f, "laptop", LAPTOP, ["pc", "laptop"], untouched);

test("a start goes to one host, whichever host the project last started on, with that start's settings, unless another is picked", () => {
  const f = both(), alpha = S.typed(f, "alpha"), there = S.typed(f, "alpha @laptop ");
  expect(labels(f, "host")).toEqual(["pc", "laptop"]);
  expect(f.projects.find((p) => p.path === repo("alpha"))!.hosts).toEqual(["pc", "laptop"]);
  expect([alpha.host, alpha.model, alpha.profile, S.blocked(alpha)]).toEqual(["pc", "sonnet", "personal", null]);
  expect([there.host, there.model, there.profile, S.blocked(there)]).toEqual(["laptop", "sonnet", "mine", null]);
  expect(S.typed(there, "dotfiles @laptop ").host).toBe("laptop");
});

const refusal = (f: S.Form) => { const made = S.submitted(f, "", "a"); return "refused" in made ? made.refused : null; };
test("a project the host has no session of is asked for there, and where it has none the form says so and offers the host that has", () => {
  const gamma = S.typed(both(), "gamma"), asked = { host: "pc", path: repo("gamma") };
  expect([gamma.host, S.dirAsked(gamma), S.blocked(gamma), S.undecided(gamma)]).toEqual(["pc", asked, null, true]);
  expect(S.blocked(S.dirAnswered(gamma, asked, true))).toBeNull();
  const none = S.dirAnswered(gamma, asked, false);
  expect([S.blocked(none), refusal(none)]).toEqual(["pc has no ~/repos/gamma; pick laptop to start it there", "not started: pc has no ~/repos/gamma; pick laptop to start it there"]);
  expect([S.blocked(S.picked(none, "host", "laptop")), refusal(S.picked(none, "host", "laptop"))]).toEqual([null, null]);
  expect(S.blocked(S.typed(none, "alpha"))).toBeNull();
  expect([S.undecided(none), S.undecided(S.typed(none, "alpha"))]).toEqual([false, false]);
  const neither = [1, 2].reduce((f) => { const g = S.dirAnswered(f, S.dirAsked(f)!, false); return g.host === "pc" ? S.picked(g, "host", "laptop") : g; }, S.typed(both(), "/srv/none"));
  expect(S.blocked(neither)).toBe("laptop has no /srv/none"); // pc said it has none either
  const alone = S.typed(opened(), "/srv/none");
  expect(S.blocked(S.dirAnswered(alone, S.dirAsked(alone)!, false))).toBe("pc has no /srv/none");
});

/** The form of the laptop's hub, where a start goes to pc, before pc has answered. */
const onLaptop = () => S.joined(S.empty("laptop"), "laptop", { ...LAPTOP, starts_on: "pc" }, ["laptop", "pc"], true);
const hostsOn = (f: S.Form) => S.options(f, "host").filter((o) => o.on).map((o) => o.value);
test("while the host a start goes to has not answered the laptop's offer stands in, and nothing starts there unless it is picked", () => {
  const f = S.typed(onLaptop(), "alpha");
  expect([hostsOn(f), S.blocked(f), refusal(f)]).toEqual([[], null, "not started: pc has not answered yet; pick laptop to start it there"]);
  const off = S.withSilent(f, "pc", "pc does not answer");
  expect([S.blocked(off), refusal(off)]).toEqual(["pc does not answer; pick laptop to start it there", "not started: pc does not answer; pick laptop to start it there"]);
  const here = S.picked(off, "host", "laptop");
  expect([hostsOn(here), S.blocked(here), refusal(here), here.model]).toEqual([["laptop"], null, null, "sonnet"]);
});

test("once that host answers, a form typed in meanwhile goes to it, and one whose host was picked stays", () => {
  const late = (f: S.Form) => S.joined(f, "pc", offer(), ["laptop", "pc"], false), typed = S.typed(onLaptop(), "alpha opus");
  const f = late(typed), stays = late(S.picked(typed, "host", "laptop"));
  expect([f.host, f.line, f.project?.path, f.model, f.profile, refusal(f)]).toEqual(["pc", "alpha opus", repo("alpha"), "opus", "personal", null]);
  expect([stays.host, stays.profile]).toEqual(["laptop", "mine"]);
  const shared = S.joined(S.empty("laptop"), "laptop", offer({ starts_on: "pc" }), ["laptop", "pc"], true);
  expect(late(S.picked(shared, "profile", "work")).profile).toBe("work");
});

test("a host's offer that comes late joins what was typed meanwhile, the highlight where it was", () => {
  const f = press(S.typed(opened(), "~/repos opus"), "ArrowDown"), late = both(false, f);
  expect([late.line, late.project?.path]).toEqual([f.line, f.project!.path]);
  expect(paths(late)).toContain(repo("gamma"));
  expect(both(true, f).line).toBe("");
});

test("another host picked has profiles of its own: the project's usual there, or the one picked where it has it", () => {
  expect(S.picked(both(), "host", "laptop").profile).toBe("mine");
  const shared = S.joined(opened(), "laptop", offer(), ["pc", "laptop"], true);
  expect(pick(shared, ["profile", "work"], ["host", "laptop"]).profile).toBe("work");
});

test("a repo asked for opens settled on its checkout, or with its name typed where no host has it", () => {
  const dots = { projects: [{ path: repo("notes"), agent: false, at: NOW }, { path: `${HOME}/.dotfiles`, agent: true, at: NOW - 60 }] };
  const f = opened(dots, "dotfiles"), none = opened(dots, "gone");
  expect([f.taken, f.project?.path]).toEqual([true, `${HOME}/.dotfiles`]);
  expect([none.taken, none.line]).toEqual([false, "gone"]);
});

// ---- the start
test("a start asks for what the form holds, and is refused where it holds no project or no profile", () => {
  const f = pick(S.typed(opened(), "alpha"), ["model", "sonnet"], ["effort", "low"], ["mode", "acceptEdits"]);
  const made = S.submitted(f, "map the columns", "a1");
  if ("refused" in made) throw new Error(made.refused);
  expect(made.body).toEqual({ project: repo("alpha"), harness: "claude", account: PERSONAL.dir, model: "sonnet", effort: "low", mode: "acceptEdits", prompt: "map the columns", ask: "a1" });
  expect(S.submitted(S.empty("pc"), "", "a")).toEqual({ refused: "not started: no project picked" });
  const bare = opened({ profiles: [], hidden: [] });
  expect(S.submitted(bare, "", "a")).toEqual({ refused: "not started: pc offers no profile to start under" });
  expect(S.submitted(S.picked(bare, "harness", "agy"), "", "a")).toMatchObject({ body: { harness: "agy", account: "" } });
});

test("a first prompt that names a file saved on another host than it starts on is refused", () => {
  const f = S.typed(both(), "alpha"), saved = new Map([["/tmp/lamp.png", "pc"]]), on = (g: S.Form, prompt: string) => { const made = S.submitted(g, prompt, "a", saved); return "refused" in made ? made.refused : made.start.host; };
  expect([on(f, "see </tmp/lamp.png>"), on(S.picked(f, "host", "laptop"), "no file")]).toEqual(["pc", "laptop"]);
  expect(on(S.picked(f, "host", "laptop"), "see </tmp/lamp.png>")).toBe("not started: /tmp/lamp.png was saved on pc, where a session on laptop cannot read it; put the file in again");
});

const failed = (f: S.Form, prompt = "mend the lamp") => { const made = S.submitted(f, prompt, "a1"); if ("refused" in made) throw new Error(made.refused); return made.start; };
test("a failed start says how far it came", () => {
  const s = failed(opened()), said = (over: object) => S.answered(s, { ok: false, error: "no tmux server runs", ...over }).error;
  expect([said({}), said({ pane: "%3" }), said({ pane: "%3", unit: "u" }), S.answered(s, { ok: true, unit: "u" }).error])
    .toEqual(["not started: no tmux server runs", "started, unconfirmed: no tmux server runs", "no tmux server runs", null]);
});

test("started again, the form is as that start had it, on its host, its project settled on", () => {
  const was = pick(S.typed(both(), "alpha @pc "), ["profile", "work"], ["model", "opus[1m]"], ["effort", "max"], ["mode", "dontAsk"]);
  const f = S.again(both(), failed(was));
  expect([f.taken, f.host, f.project?.path, ...settings(f)]).toEqual([true, "pc", repo("alpha"), "claude", "work", "opus[1m]", "max", "dontAsk"]);
  const agy = pick(opened(), ["harness", "agy"], ["model", "named-by-hand"]);
  expect(settings(S.again(opened(), failed(agy))).slice(0, 3)).toEqual(["agy", "personal", "named-by-hand"]);
});

test("its first prompt goes back where the form holds none, and into its session's box below what was typed", () => {
  const s = failed(opened());
  expect([S.promptAgain(" ", s), S.promptAgain("mend the lamp ", s), S.promptAgain("other", s)])
    .toEqual([{ prompt: "mend the lamp", stays: false }, { prompt: "mend the lamp ", stays: false }, { prompt: "other", stays: true }]);
  expect([S.belowTyped("typed there\n", "mend"), S.belowTyped("", "mend")]).toEqual(["typed there\n\nmend", "mend"]);
});

test("a host whose hub predates the harnesses is not offered, the form saying so", () => {
  expect(S.tooOld("laptop", { projects: [] })).toBe("laptop runs an older hub: update it to start a session there");
  expect(S.tooOld("laptop", offer())).toBeNull();
});

test("an offer sets the form anew where nothing was done yet or none had come, and only joins it else", () => {
  expect([S.setsAnew(S.empty("pc"), false), S.setsAnew(opened(), true), S.setsAnew(opened(), false)]).toEqual([true, true, false]);
});

test("the profiles fold open as declared, the hidden ones too", () => {
  expect(profileList(opened()).map((p) => cells(p, "div")[0])).toEqual([["personal", "~/.claude", "~/repos", "the default"], ["work", "~/.claude-work", "~/repos/work", "shown"],
    ["old", "~/.claude-old", "~/repos/repos-old", "hidden"]]);
  const label = pickRow(opened(), "profile", true)[0]!;
  expect([label.props.ariaExpanded, label.props.do, label.props.title?.startsWith("fold away")]).toEqual(["true", { profiles: true }, true]);
});

test("shouldWait holds a unit until present and caught up to its action's hub time", () => {
  expect(S.shouldWait(false, null, 100)).toBe(true);
  expect(S.shouldWait(true, 105, 100)).toBe(true);
  expect(S.shouldWait(true, 100, 100)).toBe(false);
  expect(S.shouldWait(true, null, 100)).toBe(false);
  expect(S.shouldWait(true, 105, null)).toBe(false);
});

test("landingStart waits for read_at >= at, ends the wait when a newer read lacks the unit, unhides hidden accounts when asked, and frames only if the user stayed at from", () => {
  const raw = [{ unit: "u1", account: "work" }];
  const shown = [{ unit: "u1" }];
  const base = { unit: "u1", host: "pc", error: null, at: 100, frame: true, from: "u0", unhide: false };
  // Stale read_at < at: does not land yet
  expect(S.landingStart(base, raw, shown, 95, new Set(), "u0")).toEqual({ land: false, gone: false, unhide: null, frame: false });
  // Caught up and user still at `from`: lands and frames
  expect(S.landingStart(base, raw, shown, 100, new Set(), "u0")).toEqual({ land: true, gone: false, unhide: null, frame: true });
  // User moved to another unit meanwhile: lands without pulling them back
  expect(S.landingStart(base, raw, shown, 100, new Set(), "u2")).toEqual({ land: true, gone: false, unhide: null, frame: false });
  // Start under a hidden account with unhide: unhides and lands even before shownUnits has it
  expect(S.landingStart({ ...base, unhide: true, frame: false }, raw, [], 100, new Set(["work"]), "u0")).toEqual({ land: true, gone: false, unhide: "work", frame: false });
  // Missing from a read older than at, or before any read: keeps waiting
  expect(S.landingStart(base, [], [], 95, new Set(), "u0")).toEqual({ land: false, gone: false, unhide: null, frame: false });
  expect(S.landingStart(base, [], [], null, new Set(), "u0")).toEqual({ land: false, gone: false, unhide: null, frame: false });
  expect(S.landingStart({ ...base, at: null }, [], [], 100, new Set(), "u0")).toEqual({ land: false, gone: false, unhide: null, frame: false });
  // Missing from a read that began at or after at: the wait ends
  expect(S.landingStart(base, [], [], 100, new Set(), "u0")).toEqual({ land: false, gone: true, unhide: null, frame: false });
  // Failed start never lands or goes away on its own
  expect(S.landingStart({ ...base, error: "failed" }, [], [], 100, new Set(), "u0")).toEqual({ land: false, gone: false, unhide: null, frame: false });
});
