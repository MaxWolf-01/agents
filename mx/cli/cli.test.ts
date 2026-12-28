import { expect, test } from "bun:test";
import { choice, command, custom, flag, int, list, optional, pos, rest, run, short, str, type App, type Sys } from "./cli.ts";

type Outcome = { code: number; out: string; err: string };

async function call(app: App<any>, argv: string[], terminal: Partial<Pick<Sys, "outTty" | "errTty" | "env">> = {}): Promise<Outcome> {
  const outcome = { code: -1, out: "", err: "" };
  const sys: Sys = { out: (t) => void (outcome.out += t), err: (t) => void (outcome.err += t), outTty: false, errTty: false, columns: 100, env: {}, ...terminal };
  outcome.code = await run(app, argv, sys);
  return outcome;
}

const even = custom("EVEN", (raw) => {
  if (Number(raw) % 2) throw new Error(`expected an even number; got "${raw}"`);
  return Number(raw);
});

const file = command({
  help: "File a ticket.\n\nIt is committed.",
  examples: "tracker new map-columns --priority 2   # the usual",
  schema: `{"slug": "str"}`,
  args: {
    slug: pos(str("the ticket's id.")),
    after: pos(str("the ticket it follows.", "none")),
    priority: choice([1, 2, 3], "how soon it matters."),
    size: choice(["S", "M"], "the user's time on it.", "M"),
    blockedBy: list(str("the tickets to do first.")),
    needsUser: short("n", flag("the user is in the loop.")),
    merge: flag("merge it.", true),
    weeks: short("w", int("how long it may wait.", 4)),
    width: optional(even("the column width.")),
    json: short("j", flag("print it as JSON.")),
  },
  run: (args, io) => io.print(JSON.stringify(args)),
});
const check = command({ help: "Check ticket files.", args: { paths: rest(str("the files.")) }, run: (args, io) => io.print(JSON.stringify(args)) });
const tracker: App = { name: "tracker", help: "Every operation on ticket files.", commands: { new: file, check } };
const given = async (argv: string[]) => JSON.parse((await call(tracker, argv)).out);

test("a handler is given every field under its own key, typed, with the defaults of the fields left out", async () => {
  expect(await given(["new", "map-columns", "--priority", "2"])).toEqual({
    slug: "map-columns", after: "none", priority: 2, size: "M", blockedBy: [], needsUser: false, merge: true, weeks: 4, json: false,
  });
});

test("a flag is named after its key in kebab case, and a boolean one is cleared by --no-", async () => {
  const args = await given(["new", "x", "--priority=3", "--blocked-by", "a", "--blocked-by", "b", "--needs-user", "--no-merge", "--weeks", "12", "--width", "8"]);
  expect(args).toMatchObject({ priority: 3, blockedBy: ["a", "b"], needsUser: true, merge: false, weeks: 12, width: 8 });
});

test("a flag answers to its short letter, letters bundle, and the last of a bundle may take a value", async () => {
  const quiet = { needsUser: false, json: false, weeks: 4 };
  expect(await given(["new", "x", "--priority", "1", "-n"])).toMatchObject({ ...quiet, needsUser: true });
  expect(await given(["new", "x", "--priority", "1", "-jn"])).toMatchObject({ ...quiet, needsUser: true, json: true });
  expect(await given(["new", "x", "--priority", "1", "-jw", "9"])).toMatchObject({ ...quiet, json: true, weeks: 9 });
  expect(await given(["new", "x", "--priority", "1", "-w7"])).toMatchObject({ ...quiet, weeks: 7 });
  expect(await given(["new", "x", "--priority", "1", "-nw=-2"])).toMatchObject({ ...quiet, needsUser: true, weeks: -2 });
});

test("positionals are taken in the order written, a rest field takes what is left, and -- ends the flags", async () => {
  expect(await given(["new", "--priority", "1", "one", "two"])).toMatchObject({ slug: "one", after: "two" });
  expect(await given(["check", "a.md", "--", "--odd-name.md", "-"])).toEqual({ paths: ["a.md", "--odd-name.md", "-"] });
  expect(await given(["check", "--", "--plain", "--help"])).toEqual({ paths: ["--plain", "--help"] });
  expect(await given(["check", "-5", "a.md"])).toEqual({ paths: ["-5", "a.md"] });
  expect(await given(["new", "x", "--priority", "1", "--weeks", "-3"])).toMatchObject({ weeks: -3 });
});

test("a command line that cannot be read exits 2 with every reason on stderr and nothing on stdout", async () => {
  const cases: [string[], string][] = [
    [["new", "x"], "tracker new: missing --priority {1,2,3}"],
    [["new", "--priority", "1"], "tracker new: missing SLUG"],
    [["new", "x", "--priority", "7"], 'tracker new: --priority: expected one of 1, 2, 3; got "7"'],
    [["new", "x", "--priority", "1", "--weeks", "soon"], '--weeks: expected an integer; got "soon"'],
    [["new", "x", "--priority", "1", "--weeks="], '--weeks: expected an integer; got ""'],
    [["new", "x", "--priority", "1", "--no-weeks", "3"], "unknown flag --no-weeks"],
    [["new", "x", "--priority", "1", "--width", "3"], '--width: expected an even number; got "3"'],
    [["new", "x", "--priorty", "1"], "unknown flag --priorty; did you mean --priority?"],
    [["new", "x", "--priority"], "--priority takes a value: {1,2,3}"],
    [["new", "x", "--priority", "1", "--weeks", "3", "--weeks", "9"], "--weeks is given twice"],
    [["new", "x", "--priority", "1", "--weeks", "3", "-w", "9"], "-w is given twice"],
    [["new", "x", "--priority", "1", "--merge", "--no-merge"], "--no-merge is given twice"],
    [["new", "x", "--priority", "1", "-nn"], "-n is given twice"],
    [["new", "x", "--priority", "1", "-q"], "unknown flag -q\n"],
    [["new", "x", "--priority", "1", "-🙂"], "unknown flag -🙂\n"],
    [["new", "x", "--priority", "1", "-nqj"], "unknown flag -q in -nqj"],
    [["new", "x", "--priority", "1", "-w"], "-w takes a value: INT"],
    [["new", "x", "--priority", "1", "--size", "--needs-user"], "--size takes a value: {S,M}"],
    [["new", "x", "--priority", "1", "--blocked-by", "-n"], "--blocked-by takes a value: STR"],
    [["new", "x", "y", "z", "--priority", "1"], 'unexpected argument "z"'],
    [["new", "x", "--priority", "1", "--needs-user=yes"], "--needs-user takes no value"],
    [["nwe", "x"], "tracker: unknown command nwe; did you mean new?"],
    [[], "tracker: missing a command: new, check"],
  ];
  for (const [argv, reason] of cases) {
    const outcome = await call(tracker, argv);
    expect(outcome).toMatchObject({ code: 2, out: "" });
    expect(outcome.err).toContain(reason);
    expect(outcome.err).toContain("--help says what it takes");
  }
});

test("the exit status is the handler's, 0 when it returns nothing", async () => {
  const app = { name: "probe", help: "", run: () => 3 };
  expect((await call(app, [])).code).toBe(3);
  expect((await call(tracker, ["check"])).code).toBe(0);
});

test("--help shows defaults, choices, required flags, examples and the JSON's schema", async () => {
  const { code, out } = await call(tracker, ["new", "--help"]);
  expect(code).toBe(0);
  expect(out).toContain("Usage: tracker new SLUG [AFTER] --priority {1,2,3} [options]");
  expect(out).toContain("File a ticket.\n\nIt is committed.");
  for (const line of [
    /--priority \{1,2,3\} +how soon it matters\. \(required\)/,
    /--size \{S,M\} +the user's time on it\. \(default: M\)/,
    /--blocked-by STR +the tickets to do first\. \(repeatable\)/,
    /--no-merge +merge it\./,
    /-n, --needs-user +the user is in the loop\./,
    /-w, --weeks INT +how long it may wait\. \(default: 4\)/,
    /\[AFTER\] +the ticket it follows\. \(default: none\)/,
    /Examples\n  tracker new map-columns --priority 2   # the usual/,
    /JSON schema \(--json\)\n  \{"slug": "str"\}/,
  ]) expect(out).toMatch(line);
});

test("the program's --help lists each command with the first sentence of its help", async () => {
  const { out } = await call(tracker, ["--help"]);
  expect(out).toContain("Usage: tracker COMMAND [options]");
  expect(out).toMatch(/new +File a ticket\.\n/);
  expect(out).toMatch(/check +Check ticket files\.\n/);
});

test("a program with a command of its own runs it for anything that names no subcommand", async () => {
  const hosts: App<any> = { name: "hosts", help: "", args: { target: pos(optional(str("a host."))) }, run: (args, io) => io.print(`view ${args.target}`), commands: { unlock: command({ help: "", run: (_, io) => io.print("unlock") }) } };
  expect((await call(hosts, ["pc"])).out).toBe("view pc\n");
  expect((await call(hosts, [])).out).toBe("view undefined\n");
  expect((await call(hosts, ["unlock"])).out).toBe("unlock\n");
  expect((await call(hosts, ["constructor"])).out).toBe("view constructor\n");
  expect((await call(hosts, ["--help"])).out).toContain("Usage: hosts [TARGET] [options]\n       hosts COMMAND [options]");
});

const ESCAPE = "\x1b[";
const listing = command({ help: "List hosts.", run: (_, io) => io.table(["host", "state"], [["pc", "up"], ["zephylux", "locked"]], (cell) => (cell === "up" ? "green" : [])) });
const hosts: App = { name: "hosts", help: "", commands: { list: listing } };

test("output is styled on a terminal: a bold header, aligned columns, colour", async () => {
  const { out } = await call(hosts, ["list"], { outTty: true });
  expect(out).toBe(`${ESCAPE}1mHOST${ESCAPE}0m      ${ESCAPE}1mSTATE${ESCAPE}0m\npc        ${ESCAPE}32mup${ESCAPE}0m\nzephylux  locked\n`);
  expect((await call(hosts, ["list", "--help"], { outTty: true })).out).toContain(`${ESCAPE}1mUsage: ${ESCAPE}0m`);
});

test("output is plain, a table tab-separated, for a pipe, --plain and NO_COLOR, and FORCE_COLOR styles a pipe", async () => {
  const tsv = "host\tstate\npc\tup\nzephylux\tlocked\n";
  expect((await call(hosts, ["list"])).out).toBe(tsv);
  expect((await call(hosts, ["list", "--plain"], { outTty: true })).out).toBe(tsv);
  expect((await call(hosts, ["list"], { outTty: true, env: { NO_COLOR: "1" } })).out).toBe(tsv);
  expect((await call(hosts, ["list", "--help"], { outTty: true, env: { NO_COLOR: "1" } })).out).not.toContain(ESCAPE);
  expect((await call(hosts, ["list"], { env: { FORCE_COLOR: "1" } })).out).toContain(ESCAPE);
  for (const off of ["", "0"]) expect((await call(hosts, ["list"], { env: { FORCE_COLOR: off } })).out).toBe(tsv);
});

test("an error is styled only where stderr is a terminal", async () => {
  expect((await call(hosts, ["lst"], { errTty: true })).err).toContain(`${ESCAPE}1;31merror${ESCAPE}0m`);
  expect((await call(hosts, ["lst"], { outTty: true })).err).not.toContain(ESCAPE);
});

test("any value a command line can carry comes back as it went in, whatever order its flags are in", async () => {
  let seed = 7;
  const random = (n: number) => (seed = (seed * 1103515245 + 12345) % 2 ** 31) % n;
  const word = () => ["a", "-", "x=1", "--", "été", "two words", "-5", "--priority"][random(8)]!;
  for (let i = 0; i < 300; i++) {
    const want = {
      slug: `s${i}`, after: word(), priority: [1, 2, 3][random(3)]!, size: ["S", "M"][random(2)]!, blockedBy: Array.from({ length: random(4) }, word),
      needsUser: !random(2), merge: !random(2), weeks: random(200) - 100, width: random(50) * 2, json: !random(2),
    };
    const flags = [
      [`--priority=${want.priority}`], ["--size", want.size], ...want.blockedBy.map((b) => [`--blocked-by=${b}`]), [want.needsUser ? "--needs-user" : "--no-needs-user"],
      [want.merge ? "--merge" : "--no-merge"], ["--weeks", String(want.weeks)], [`--width=${want.width}`], ...(want.json ? [["--json"]] : []),
    ];
    // Lists keep the order they were given in, so only the other flags move.
    const moved = flags.map((flag, at) => ({ flag, key: flag[0]!.startsWith("--blocked-by") ? at : random(1000) })).sort((a, b) => a.key - b.key).flatMap(({ flag }) => flag);
    expect(await given(["new", ...moved, "--", want.slug, want.after])).toEqual(want);
  }
});

test("--zsh-completion prints a completion function for the program and exits 0", async () => {
  const { code, out } = await call(tracker, ["--zsh-completion"]);
  expect(code).toBe(0);
  expect(out).toStartWith("#compdef tracker\n");
});
