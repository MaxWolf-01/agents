// Full-path check: the Blood library, built by Nix from its pinned compiler, and `cli.ts` are given the same command lines.
import { expect, test } from "bun:test";
import { execFileSync, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { choice, command, flag, int, list, optional, pos, rest, run, short, str, zshCompletion, type App, type Args, type Field, type Sys } from "./cli.ts";
import { hosts, tracker } from "./blood/compare/tracker.ts";

type MadeField = { name: string; help: string; short: string; pos: boolean; kind: "STR" | "INT" | "{S,M}" | "flag" | "optional" | "list"; default: string | null };
type Made = { name: string; help: string; examples: string; schema: string; runs: boolean; fields: MadeField[]; subs: Made[] };
type Ask = { app: "tracker" | "hosts" | "made"; argv: string[]; colour: { out: boolean; err: boolean }; width: number; made: Made | null; rows: string[][] };
type Said = { code: number; out: string; err: string };

const built = execFileSync("nix-build", ["--no-out-link", `${import.meta.dirname}/blood`], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();

// ── What is asked ───────────────────────────────────────────────────────────

let state = 0;
const random = () => {
  state = (state + 0x6d2b79f5) | 0;
  let t = Math.imul(state ^ (state >>> 15), 1 | state);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
};
const chance = (p: number) => random() < p;
const pick = <T>(from: readonly T[]): T => from[Math.floor(random() * from.length)]!;
const times = <T>(most: number, make: () => T): T[] => Array.from({ length: Math.floor(random() * (most + 1)) }, make);

const VALUES = [
  "x", "a.md", "map-columns", "-", "x=1", "été", "two words", "S", "M", "personal", "work", "", " ", "soon", "$HOME", '"q"', "it's", "naïve—dash", "🙂", "a\tb", "a\nb",
  "0", "3", "7", "007", "+7", " 7 ", "-5", "-1.5", "7.0", "1e3", "-1e3", "1e", ".5", "5.", "0x10", "-0x10", "0b11", "0o17", "0x", "0x+1", "\u00a07", "\ufeff7", "\u00857", "1_000", "NaN", "-nan", "inf", "-inf", "Infinity", "-Infinity", "-.5",
];
const LINES = {
  tracker: {
    commands: ["new", "new", "new", "check", "nwe", "chekc", "n🙂🙂ew", "constructor"],
    flags: ["--priority", "--size", "--blocked-by", "--needs-user", "--no-needs-user", "--merge", "--no-merge", "--weeks", "--no-weeks", "--width", "--json", "-n", "-w", "-j", "-nj", "-jw", "-w7", "-nw=-2", "-q", "-nqj", "--priorty", "--sise", "--blockedby", "-é", "--", "--="],
  },
  hosts: {
    commands: ["place", "place", "list", "plce", "pc"],
    flags: ["--watch", "-w", "--no-watch", "--needs-a-capability-with-a-long-name", "--size", "--wach", "--needs", "-x"],
  },
};

function commandLine(app: "tracker" | "hosts"): string[] {
  const { commands, flags } = LINES[app];
  const argv = chance(0.9) ? [pick(commands)] : [];
  if (argv[0] === "new" && chance(0.7)) argv.push("slug", pick(["--priority=1", "--priority=2", "--priority"]));
  return [...argv, ...times(5, () => {
    if (chance(0.08)) return pick(["--", "--help", "-h", "--plain", "--zsh-completion"]);
    if (chance(0.45)) return pick(VALUES);
    return pick(flags) + (chance(0.25) ? `=${pick(VALUES)}` : "");
  })];
}

const WORDS = ["a", "host", "e.g. the", "size.", "Where:", "it's", "[gpu]", "naïve—dash", "🙂", "back\\slash", "$HOME", "`x`", "sentence ends here. Another", "a-word-longer-than-the-narrowest-column-there-is", "#", "etc."];
const prose = (most: number) => ["Some", ...times(most, () => pick(WORDS))].join(" ");
const broken = (text: string) => text.replace(/ /g, () => (chance(0.1) ? "\n" : " "));
const page = () => [prose(30), ...times(3, () => (chance(0.3) ? `  ${prose(3)}\n    ${prose(3)}` : broken(prose(12))))].join("\n\n");
const block = () => (chance(0.5) ? "" : `\n${["", ...times(3, () => pick(["", "  "]))].map((indent) => `    ${indent}${prose(3)}${pick(["", "   # why", " # why", "  #"])}`).join("\n")}\n  `);

function madeField(name: string, short: string): MadeField {
  const kind = pick(["STR", "INT", "{S,M}", "flag", "optional", "list"] as const);
  const fallback = { STR: ["none", "", "🙂"], INT: ["4", "-3"], "{S,M}": ["S", "M"], flag: ["true", "false"], optional: [], list: [] }[kind];
  const has = kind === "flag" || (fallback.length > 0 && chance(0.5));
  const loose = kind !== "flag" && chance(0.3);
  return { name, help: chance(0.3) ? broken(prose(20)) : prose(20), short: loose ? "" : short, pos: loose, kind, default: has ? pick(fallback) : null };
}
const NAMES = ["target", "json", "blocked_by", "needs_a_capability_with_a_long_name", "n", "size"];
const fields = () => NAMES.filter(() => chance(0.5)).map((name, i) => madeField(name, chance(0.4) ? "tjbnsw"[i]! : ""));
const made = (name: string, subs: Made[]): Made => ({ name, help: page(), examples: block(), schema: block(), runs: !subs.length || chance(0.5), fields: [], subs });
function madeProgram(): Made {
  const program = made("prog", chance(0.5) ? ["new", "check-all", "a-command-with-quite-a-long-name"].filter(() => chance(0.7)).map((name) => ({ ...made(name, []), fields: fields() })) : []);
  return { ...program, fields: program.runs ? fields() : [] };
}

function ask(): Ask {
  const app = pick(["tracker", "tracker", "hosts", "made"] as const);
  return {
    app,
    argv: app === "made" ? [] : commandLine(app),
    colour: { out: chance(0.4), err: chance(0.4) },
    width: app === "made" ? 20 + Math.floor(random() * 81) : pick([200, 100, 80, 60, 40, 10]),
    made: app === "made" ? madeProgram() : null,
    rows: [["pc", "up"], ...times(3, () => [pick(VALUES), pick(VALUES)].slice(0, chance(0.8) ? 2 : 1))],
  };
}

// ── What cli.ts answers ─────────────────────────────────────────────────────

const KINDS: Record<MadeField["kind"], (help: string, ...fallback: [string?]) => Field<any>> = {
  STR: (help, ...fallback) => str(help, ...fallback),
  INT: (help, ...fallback) => int(help, ...(fallback.map(Number) as [number?])),
  "{S,M}": (help, ...fallback) => choice(["S", "M"], help, ...(fallback as ["S"?])),
  flag: (help, fallback) => flag(help, fallback === "true"),
  optional: (help) => optional(str(help)),
  list: (help) => list(str(help)),
};
const camel = (name: string) => name.replace(/_(.)/g, (_, letter: string) => letter.toUpperCase());
const args = (fields: MadeField[]): Args => Object.fromEntries(fields.map((f) => {
  const plain = KINDS[f.kind](f.help, ...(f.default === null ? [] : [f.default]) as [string?]);
  const placed = !f.pos ? plain : f.kind === "list" ? rest(str(f.help)) : pos(plain);
  return [camel(f.name), f.short ? short(f.short, placed) : placed];
}));
const spec = (m: Made) => ({ help: m.help, ...(m.examples && { examples: m.examples }), ...(m.schema && { schema: m.schema }) });
const appOf = (m: Made): App<any> => ({
  name: m.name, ...spec(m), ...(m.runs && { args: args(m.fields), run: () => {} }),
  ...(m.subs.length && { commands: Object.fromEntries(m.subs.map((s) => [s.name, command<any>({ ...spec(s), schema: s.schema, args: args(s.fields), run: () => {} })])) }),
}) as App<any>;

async function answer({ app, argv, colour, width, made, rows }: Ask): Promise<Said> {
  const said = { code: -1, out: "", err: "" };
  const sys: Sys = { out: (t) => void (said.out += t), err: (t) => void (said.err += t), outTty: colour.out, errTty: colour.err, columns: width, env: {} };
  if (made) {
    said.code = await run(appOf(made), ["--help"], sys);
    said.out += zshCompletion(appOf(made));
  } else said.code = await run(app === "hosts" ? hosts(rows) : tracker, argv, sys);
  return said;
}

/** The first line the two differ in, and the command line that led to it. */
function difference({ made, ...line }: Ask, blood: Said, typescript: Said): string {
  const [ours, theirs] = [blood, typescript].map(({ code, out, err }) => `exit ${code}\n${err}${out}`.split("\n"));
  const at = theirs!.findIndex((text, i) => text !== ours![i]);
  return `${JSON.stringify(line)}\n  blood      ${JSON.stringify(ours![at])}\n  typescript ${JSON.stringify(theirs![at])}`;
}

// ── The comparison ──────────────────────────────────────────────────────────

test("the Blood library answers a command line as cli.ts does: the same output, errors and exit status", async () => {
  const seed = Number(process.env.SEED ?? 1);
  state = seed;
  const asks = Array.from({ length: 20_000 }, ask);
  const blood = spawnSync(`${built}/bin/answers`, { input: asks.map((a) => JSON.stringify(a) + "\n").join(""), encoding: "utf8", maxBuffer: 2 ** 30 });
  expect(blood).toMatchObject({ status: 0, stderr: "" });
  const answers: Said[] = blood.stdout.trimEnd().split("\n").map((line) => JSON.parse(line));
  expect(answers).toHaveLength(asks.length);
  const kinds = { ran: 0, page: 0, refused: 0 };
  const differ: string[] = [];
  for (const [i, asked] of asks.entries()) {
    const said = await answer(asked);
    kinds[said.err ? "refused" : asked.made || said.out.includes("Usage: ") || said.out.startsWith("#compdef") ? "page" : "ran"]++;
    if (!Bun.deepEquals(answers[i], said)) differ.push(difference(asked, answers[i]!, said));
  }
  if (differ.length) throw new Error(`${differ.length} of ${asks.length} differ (SEED=${seed}), the first of them:\n${differ.slice(0, 5).join("\n")}`);
  // Each kind of answer is a good part of the lines, so that none is compared on a handful.
  for (const count of Object.values(kinds)) expect(count).toBeGreaterThan(asks.length / 20);
}, 600_000);

type Terminal = { cols: number; env?: Record<string, string> };

/** What a program writes to a terminal, its status last. */
async function onTerminal(program: string[], argv: string[], { cols, env = {} }: Terminal): Promise<string> {
  let written = "";
  const decoder = new TextDecoder();
  const { promise: closed, resolve } = Promise.withResolvers<void>();
  const child = Bun.spawn([...program, ...argv], {
    env: { PATH: process.env.PATH!, ...env },
    terminal: { cols, data: (_, data) => void (written += decoder.decode(data, { stream: true })), exit: () => resolve() },
  });
  await closed;
  return `${written}exit ${await child.exited}`;
}

const PROGRAMS = { blood: [`${built}/bin/tracker`], typescript: [process.execPath, `${import.meta.dirname}/blood/compare/tracker.ts`] };

test("a Blood program reads its command line, terminal and environment as one on cli.ts does", async () => {
  const cases: [string[], Terminal][] = [
    [["new", "--help"], { cols: 50 }],
    [["new", "--help"], { cols: 160 }],
    [["new", "--help"], { cols: 80, env: { NO_COLOR: "1" } }],
    [["new", "x", "--priority", "2"], { cols: 80 }],
    [["nwe"], { cols: 80 }],
  ];
  for (const [argv, terminal] of cases) {
    const [blood, typescript] = await Promise.all([PROGRAMS.blood, PROGRAMS.typescript].map((program) => onTerminal(program, argv, terminal)));
    expect({ argv, terminal, said: blood }).toEqual({ argv, terminal, said: typescript });
  }
  // One stream on the terminal and the other in a pipe: each is styled by where it goes itself.
  for (const apart of ['{ "$0" "$@" 2>&1 >&3 | cat; } 3>&1', '"$0" "$@" | cat']) {
    for (const argv of [["--help"], ["nwe"]]) {
      const [blood, typescript] = await Promise.all([PROGRAMS.blood, PROGRAMS.typescript].map((program) => onTerminal(["sh", "-c", apart, ...program], argv, { cols: 80 })));
      expect({ argv, apart, said: blood }).toEqual({ argv, apart, said: typescript });
    }
  }
  for (const env of [{}, { FORCE_COLOR: "1" }, { FORCE_COLOR: "0" }, { FORCE_COLOR: "1", NO_COLOR: "1" }]) {
    for (const argv of [["--help"], ["nwe"], ["check", "a.md"]]) {
      const [blood, typescript] = [PROGRAMS.blood, PROGRAMS.typescript].map(([command, ...first]) => {
        const { status, stdout, stderr } = spawnSync(command!, [...first, ...argv], { encoding: "utf8", env: { PATH: process.env.PATH, ...env } });
        return { status, stdout, stderr };
      });
      expect({ argv, env, ...blood }).toEqual({ argv, env, ...typescript! });
    }
  }
}, 60_000);

test("zsh offers the commands of a command, and nothing is printed over the prompt", () => {
  const fpath = mkdtempSync(`${tmpdir()}/zsh-blood-`);
  try {
    writeFileSync(`${fpath}/_cli_gitlet`, execFileSync(`${built}/bin/gitlet`, ["--zsh-completion"]));
    const offers = (line: string) => execFileSync(`${import.meta.dirname}/zsh-offers.zsh`, [fpath, line], { encoding: "utf8", timeout: 50_000 }).trim().split("\n").sort();
    expect(offers("gitlet remote-host ")).toEqual(["add", "remove"]);
    expect(offers("gitlet remote-host add --")).toEqual(["--help", "--plain"]);
  } finally {
    rmSync(fpath, { recursive: true });
  }
}, 60_000);
