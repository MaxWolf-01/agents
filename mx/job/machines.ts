// `job` for the jobs of other machines: which machine holds a name, and that machine's own `job` asked over ssh.
// mx/bin/job starts it, with JOB_STATE_DIR unset, for a job this machine does not hold; its --help says what each command does.
//
// JOB_STATE_DIR set there keeps the asked `job` to its own machine, and is known to every release of it.
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const USAGE = 64;
const OUT_OF_REACH = 69; // sysexits' EX_UNAVAILABLE

/** What a machine said. `code` is null where the line to it was lost before the end, or never there. */
export type Answer = { code: number | null; out: Buffer; err: string; reached: boolean };
export type Asked = {
  /** Milliseconds in which it has to have answered whole. */
  within?: number;
  /** The command there ends as this process does, or the line to it. */
  tied?: boolean;
};

/** What the commands below touch. */
export interface World {
  me: string;
  now(): number;
  sleep(ms: number): Promise<unknown>;
  /** Every machine but this one. */
  others(): string[];
  ask(machine: string, what: What, args: string[], how?: Asked): Promise<Answer>;
  /** This machine's own `job`, on this process's stdout and stderr; its exit. */
  here(args: string[]): number;
  /** The same, its output kept. */
  heard(args: string[]): Answer;
  /** The address of the session this runs in, or nothing. */
  session(): string;
  /**
   * Has the machine know which session of here asks it for a job, over the link its end comes by; that session's address, or
   * nothing where no message reaches one. The link is held from now where `waitsFor` is given: the job there whose end the
   * session waits for, or "" for none.
   */
  asks(machine: string, waitsFor?: string): string;
  /** That what was printed there is shown to the session, the ends of jobs in it among that. */
  shown(printed: string, by: "out" | "err"): void;
  /** The names a machine held as it last answered, and when that was. */
  known(machine: string): { names: string[]; at: number } | undefined;
  learn(machine: string, names: string[]): void;
  /** What an interrupt does before this ends. */
  interrupted(first: () => Promise<unknown>): void;
  /** Keeps a call's output as a file here, and says where. */
  keep(name: string, output: Buffer): string;
  out(text: string | Buffer): void;
  err(line: string): void;
}

export type Asking = {
  command: string;
  /** The machine named, `user@host` or its host alone; empty where none is. */
  machine: string;
  /** The job as the caller named it. */
  asked: string;
  /** What follows the command, the name first where it takes one. */
  args: string[];
};

// ---- the commands ------------------------------------------------------------------------------------------------

export async function main(w: World, { command, machine, asked, args }: Asking): Promise<number> {
  try {
    if (command === "again") return await again(w, args);
    const name = args[0] ?? "";
    if (command === "running" || (command === "probe" && !name)) return await list(w, command, args);
    if (command === "run" || command === "call") {
      const on = only(w, machine);
      if (on === w.me) return w.here([command, `${name}@${w.me}`, ...args.slice(1)]);
      return command === "run" ? await run(w, on, args) : await call(w, on, args);
    }
    const holder = await find(w, name, machine, command);
    if (holder.machine === w.me) return w.here([command, `${name}@${w.me}`, ...args.slice(1)]);
    if (command === "wait") return await wait(w, holder.machine, args);
    if (holder.line) return (show(w, `${placed(holder.line, holder.machine)}\n`), 0);
    return await pass(w, holder.machine, command, asked, args);
  } catch (why) {
    if (!(why instanceof Refused)) throw why;
    w.err(`job: ${why.message}`);
    return why.code;
  }
}

class Refused extends Error {
  readonly code: number;
  constructor(message: string, code = USAGE) {
    super(message);
    this.code = code;
  }
}

/** Asks those of `machines` that are still listed what they hold now. */
async function again(w: World, machines: string[]): Promise<number> {
  await Promise.all(w.others().filter((m) => machines.includes(m)).map((m) => probed(w, m)));
  return 0;
}

/** `probe` without a name, and `running`, of every machine but this one, whose own lines are out already; under --json, of this one too. */
async function list(w: World, command: string, args: string[]): Promise<number> {
  const json = args.includes("--json");
  const jobs: Record<string, unknown>[] = [];
  if (json) {
    const mine = w.heard([command, ...args]);
    if (mine.code !== 0) throw new Refused(mine.err.trim().replace(/^job: /, ""), mine.code ?? 1);
    jobs.push(...JSON.parse(mine.out.toString()).map((job: object) => ({ ...job, machine: w.me })));
  }
  await Promise.all(w.others().map(async (m) => {
    const said = command === "probe" ? await probed(w, m) : await question(w, m, [command, ...args]);
    if (said.code !== 0) return w.err(`job: ${silence(w, m, said)}`);
    if (json) return void jobs.push(...JSON.parse(said.out.toString()).map((job: object) => ({ ...job, machine: m })));
    const lines = said.out.toString().split("\n").filter((line) => (command === "probe" ? PROBED : /^\S+  since /).test(line));
    if (lines.length) show(w, lines.map((line) => `${placed(line, m)}\n`).join(""));
  }));
  if (json) w.out(`${JSON.stringify(jobs.sort((a, b) => Date.parse(String(a.started)) - Date.parse(String(b.started))))}\n`);
  return 0;
}

/** `log`, `stop` and `rm`, whose answer is passed on. */
async function pass(w: World, m: string, command: string, asked: string, args: string[]): Promise<number> {
  const name = args[0]!;
  const said = await w.ask(m, "job", [command, ...args]);
  if (said.code === null) {
    const left = said.reached && command !== "log" ? `; whether that ${command === "stop" ? "stopped" : "removed"} ${name} is unknown` : "";
    throw new Refused(`${silence(w, m, said)}${left}`, OUT_OF_REACH);
  }
  heardFrom(w, m, name, !lacks(said) && (command !== "rm" || said.code !== 0));
  if (said.err.trim()) w.err(ofMachine(said.err.trimEnd(), m));
  if (said.out.length) show(w, command === "log" ? logOf(said.out.toString(), m, name, asked) : placed(said.out.toString(), m));
  return said.code;
}

/** Waits for a job of `m`, over as many connections as it takes. */
async function wait(w: World, m: string, args: string[]): Promise<number> {
  const said = await waited(w, m, args);
  if (said.err.trim()) w.err(ofMachine(said.err.trimEnd(), m));
  if (said.out.length) show(w, placed(said.out.toString(), m));
  return said.code!;
}

/** Prints what `job` says of a job elsewhere, and where that tells an end, no message does. */
function show(w: World, text: string, by: "out" | "err" = "out"): void {
  w[by](text);
  marks(w, text, by);
}

function marks(w: World, text: string, by: "out" | "err" = "out"): void {
  if (/exit=\d+ ended=/.test(text)) w.shown(text, by);
}

const RETRY = [1, 2, 4, 8, 15, 30]; // seconds between two tries: a machine out of reach has no way to say that it is back
const LATE = 5; // seconds after its deadline that a wait there has to say so
const LONGEST = 2 ** 31 - 1; // ms, past which setTimeout fires at once

async function waited(w: World, m: string, [name, ...flags]: string[]): Promise<Answer> {
  const at = flags.indexOf("--deadline");
  const deadline = at < 0 ? undefined : flags[at + 1] ?? "";
  if (deadline !== undefined && !/^\d+$/.test(deadline)) throw new Refused("wait: --stall and --deadline take whole seconds");
  if (at >= 0) flags = flags.toSpliced(at, 2);
  const ends = deadline === undefined ? Infinity : w.now() + Number(deadline) * 1000;
  // Which run it is, so that a later one of its name does not pass for it after a lost connection.
  let run = "";
  for (let tries = 0, away = false; ; ) {
    const left = Math.max(0, Math.ceil((ends - w.now()) / 1000));
    const bound = ends === Infinity ? {} : { within: Math.min((left + LATE) * 1000, LONGEST) };
    const said = await w.ask(m, "wait", [name!, run, ...flags, ...(ends === Infinity ? [] : ["--deadline", String(left)])], { tied: true, ...bound });
    const line = said.out.indexOf("\n");
    if (line >= 0) {
      run ||= said.out.subarray(0, line).toString();
      if (away) w.err(`job: ${m} answers again`);
      [tries, away] = [0, false];
      heardFrom(w, m, name!, !lacks(said));
    }
    if (said.code !== null) return { ...said, out: said.out.subarray(line + 1) };
    if (!away) w.err(`job: ${silence(w, m, said)}; the wait for ${name} goes on, and hears of its end once ${m} is back`);
    away = true;
    const pause = Math.min(RETRY[Math.min(tries++, RETRY.length - 1)]! * 1000, ends - w.now());
    if (pause > 0) await w.sleep(pause);
    if (w.now() >= ends) return { code: 5, out: Buffer.from(`deadline  not finished ${deadline}s into this wait, as far as is known: ${m} is out of reach\n`), err: "", reached: false };
  }
}

/** Starts the job on `m`. */
async function run(w: World, m: string, args: string[]): Promise<number> {
  // Written down before the job is there, so that its end finds the way even where this ends early.
  // And once more when it is there, since a link may have come and gone meanwhile.
  const asker = w.asks(m);
  const said = await asksToRun(w, m, args, asker);
  const mayRun = said.code === null ? said.reached : /^a message will say /m.test(said.out.toString());
  if (asker) w.asks(m, mayRun ? args[0]! : "");
  begun(w, m, args[0]!, said);
  if (said.code === USAGE) w.err(ofMachine(said.err.trimEnd(), m));
  else if (said.err.trim()) show(w, placed(said.err.trimEnd(), m), "err");
  const out = said.out.toString();
  const promise = /^(no|a) message will say .*\n/m.exec(out)?.[0] ?? "";
  const printed = out.replace(promise, () => "");
  if (printed) show(w, attached(placed(printed, m), m));
  if (asker && said.code === 0 && printed.startsWith("started ")) w.out(promise || `${UNTOLD}: \`job wait ${args[0]}\` waits for its end\n`);
  return said.code!;
}

const UNTOLD = "no message will say when it ends, since the mx there cannot send one here yet";

const asksToRun = (w: World, m: string, args: string[], asker: string) => w.ask(m, "run", [w.session(), asker, "run", ...args]);

/** Refuses where `m` did not say whether it started the job. */
function begun(w: World, m: string, name: string, said: Answer): Answer {
  if (said.code === null) {
    const unknown = said.reached ? `; whether ${name} started there is unknown, and \`job probe ${name}@${m}\` says so once it is back` : "";
    throw new Refused(`${silence(w, m, said)}${unknown}`, OUT_OF_REACH);
  }
  if (said.code !== USAGE) heardFrom(w, m, name, true);
  return said;
}

/**
 * `call` on `m`: a job started there, waited for, and forgotten only once its output is here, so that a line lost at any
 * point leaves a job to ask for.
 */
async function call(w: World, m: string, args: string[]): Promise<number> {
  const name = args[0]!;
  const { within, rest } = window(args.slice(1));
  const starting = asksToRun(w, m, [name, ...rest], "").then((said) => begun(w, m, name, said)); // a call that returns the end needs no message of it
  // Interrupting the call stops the command, as it does one that runs here.
  let cut = false;
  w.interrupted(async () => {
    cut = true;
    await starting.catch(() => {});
    await w.ask(m, "job", ["stop", name], { within: 2 * ANSWER });
  });
  const start = await starting;
  if (start.code === USAGE) return (w.err(ofMachine(start.err.trimEnd(), m)), USAGE);
  const end = await waited(w, m, [name, ...(within === undefined ? [] : ["--deadline", String(within)])]);
  if (cut) return 130;
  const read = await w.ask(m, "read", [name]);
  if (read.code !== null && end.code === 4 && read.code !== 0) throw new Refused(`${m}: ${name} was removed before this call saw its end`, 4);
  if (read.code !== 0) throw new Refused(`${silence(w, m, read)}; \`job log ${name}@${m}\` shows its output once it is back`, OUT_OF_REACH);
  const [status, asks, left] = read.out.toString().split("\n", 3) as [string, string, string];
  const log = read.out.subarray(Buffer.byteLength(`${status}\n${asks}\n${left}\n`));
  const exit = /exit=(\d+)/.exec(status)?.[1];
  const chars = [...log.toString()].length;
  const long = (before: string, after: string) => {
    const lines = log.toString().replace(/\n$/, "").split("\n").length;
    return `${before}${lines} line${lines === 1 ? "" : "s"} and ${chars} characters of output${after}, the whole of it in ${w.keep(name, log)}\n`;
  };
  const give = (before: string, after: string) => {
    w.out(chars <= 10000 ? log : long(before, after));
    if (chars <= 10000) marks(w, log.toString()); // it may hold the end of another job
  };
  if (exit !== undefined || end.code === 4) {
    give(`exit ${exit ?? 4}, `, "");
    if (exit === undefined) w.err(`job: ${name}'s runner on ${m} died without a status line`);
    const missing = /output missing: .*/.exec(status);
    if (missing) w.err(`job: some of ${name}'s ${missing[0]}`);
    if (left) w.err(`job: ${name} left ${left}`);
    if (exit !== undefined && (await w.ask(m, "job", ["rm", name])).code === 0) heardFrom(w, m, name, false);
    return Number(exit ?? 4);
  }
  give("", " so far");
  if (log.length && chars <= 10000 && log.at(-1) !== 10) w.out("\n");
  const attaches = `job-${name}${name.includes(".") ? ":" : ""}`; // tmux reads a dot in a bare name as the start of a pane's
  const waits: Record<string, string> = {
    typed: `waits for input in its pane, which \`ssh -t ${m} tmux attach -t ${attaches}\` reaches`,
    touch: "waits for a touch of the user's security key",
  };
  const state = waits[asks] ?? `is still running after ${within}s`;
  if (start.err.trim()) show(w, placed(start.err.trimEnd(), m), "err");
  const asker = w.asks(m);
  const told = asker !== "" && (await w.ask(m, "tell", [asker, name], { within: ANSWER })).code === 0;
  if (asker) w.asks(m, told ? name : "");
  w.out(`job ${name} on ${m} ${state}: \`job wait ${name}\` waits for its end, \`job log ${name}\` reads its output, \`job stop ${name}\` ends it${asker && `, and ${told ? "a message will say when it ends" : UNTOLD}`}\n`);
  return 0;
}

/** A call's window in seconds, none where it waits however long, and what of its flags is `run`'s. */
function window(args: string[]): { within: number | undefined; rest: string[] } {
  let within: number | undefined = 30;
  const rest: string[] = [];
  for (let i = 0; i < args.length; i++) {
    const arg = args[i]!;
    if (arg === "--") return { within, rest: [...rest, ...args.slice(i)] };
    if (arg === "--no-window") within = undefined;
    else if (arg === "--within") {
      const given = args[++i] ?? "";
      if (!/^\d+$/.test(given)) throw new Refused(`--within takes whole seconds, not '${given}'`);
      within = Number(given);
    } else if (arg === "--as" || arg === "--cwd") rest.push(arg, args[++i] ?? "");
    else throw new Refused(`call: unexpected argument '${arg}' (the command goes after --)`);
  }
  throw new Refused("call needs a command after --");
}

// ---- which machine -----------------------------------------------------------------------------------------------

const ANSWER = 15_000; // ms a machine has to say what it holds
const GRACE = 1_000; // ms that the others have once one has said that it holds the name

type Holder = { machine: string; line?: string };

/** The machine that holds `name`; for `probe`, with what it says of it. Refuses where none does, or more than one. */
async function find(w: World, name: string, named: string, command: string): Promise<Holder> {
  const asked = named ? matching(w, named) : [w.me, ...w.others()];
  if (named && asked.length === 1 && command !== "probe") return { machine: asked[0]! };
  const mine = asked.includes(w.me) ? lineOf(w.heard(["probe", name]), name) : undefined;
  const holding = (machines: string[]) => machines.filter((m) => w.known(m)?.names.includes(name));
  if (mine !== undefined && !named) {
    // One of this machine's waits for no other: that another holds it too is known from before.
    const elsewhere = holding(w.others());
    if (elsewhere.length) refuseMany(w, name, new Map([[w.me, mine]]), elsewhere);
    return { machine: w.me };
  }
  const others = asked.filter((m) => m !== w.me);
  const answers = new Map<string, Answer>();
  let found = () => {};
  const one = new Promise<void>((resolve) => (found = resolve));
  const all = Promise.all(others.map(async (m) => {
    const said = await probed(w, m);
    answers.set(m, said);
    if (lineOf(said, name) !== undefined) found();
  }));
  if (mine === undefined) await Promise.race([all, one.then(() => w.sleep(GRACE))]);
  else await all;

  const held = new Map(mine === undefined ? [] : [[w.me, mine]]);
  const silent = others.filter((m) => answers.get(m)?.code !== 0);
  for (const [m, said] of answers) {
    const line = lineOf(said, name);
    if (line !== undefined) held.set(m, line);
  }
  const before = holding(silent);
  if (held.size + before.length > 1) refuseMany(w, name, held, before);
  const [holder] = held;
  if (holder) return { machine: holder[0], ...(command === "probe" ? { line: holder[1] } : {}) };
  if (before.length) {
    const m = before[0]!;
    if (command === "wait") return { machine: m };
    throw new Refused(`${name} is a job of ${m}'s, and ${silence(w, m, answers.get(m))}`, OUT_OF_REACH);
  }
  const heard = asked.filter((m) => !silent.includes(m));
  if (!silent.length) throw new Refused(`no job '${name}' on ${heard.join(", ")}`);
  throw new Refused(`${heard.length ? `no job '${name}' on ${heard.join(", ")}, and ` : ""}whether another machine holds a job '${name}' is unknown:\n${silent.map((m) => `  ${silence(w, m, answers.get(m))}`).join("\n")}`, OUT_OF_REACH);
}

/** Refuses a name that more than one machine holds: those of `held` by what they say of it, those of `before` that held it as they last answered. */
function refuseMany(w: World, name: string, held: Map<string, string>, before: string[]): never {
  const lines = [...held].map(([m, line]) => [`${name}@${m}`, line.slice(name.length + 1)]);
  for (const m of before) lines.push([`${name}@${m}`, `as ${m} last answered, on ${clock(w.known(m)!.at)}`]);
  const wide = Math.max(...lines.map(([ref]) => ref!.length));
  throw new Refused(`${lines.length} machines hold a job '${name}'; ask for one of them by its whole name:\n${lines.map(([ref, said]) => `  ${ref!.padEnd(wide)}  ${said}`).join("\n")}`);
}

/** The one machine that `named` says. */
function only(w: World, named: string): string {
  const found = matching(w, named);
  if (found.length > 1) throw new Refused(`${named} is more than one machine: ${found.join(", ")}`);
  return found[0]!;
}

function matching(w: World, named: string): string[] {
  const all = [w.me, ...w.others()];
  const found = all.filter((m) => m === named || m.slice(m.indexOf("@") + 1) === named);
  if (!found.length) throw new Refused(`no machine '${named}'; there are ${all.join(", ")}`);
  return found;
}

const PROBED = /^(\S+) (done|running|gone)  /;

const question = (w: World, m: string, args: string[]) => w.ask(m, "job", args, { within: ANSWER });

async function probed(w: World, m: string): Promise<Answer> {
  const said = await question(w, m, ["probe"]);
  if (said.code === 0) w.learn(m, said.out.toString().split("\n").flatMap((line) => PROBED.exec(line)?.[1] ?? []));
  return said;
}

/** What a `probe` said of one job. */
function lineOf(said: Answer, name: string): string | undefined {
  return said.code === 0 ? said.out.toString().split("\n").find((line) => PROBED.exec(line)?.[1] === name) : undefined;
}

const lacks = (said: Answer) => said.code === USAGE && /^job: no job '/m.test(said.err);

/** That `m` has just answered, and whether it holds `name`. */
function heardFrom(w: World, m: string, name: string, holds: boolean): void {
  const others = (w.known(m)?.names ?? []).filter((n) => n !== name);
  w.learn(m, holds ? [...others, name] : others);
}

// ---- wordings ----------------------------------------------------------------------------------------------------

/** What `job` says, with the machine in it where this machine's own `job` puts it: before the first double space, or ending the line. */
const placed = (text: string, m: string) => text.replace(/^(.*?)(  |\n|$)/, (_, before: string, end: string) => `${before} on ${m}${end}`);

const ofMachine = (err: string, m: string) => attached(err.replace(/^(job: no job '[^']*') under .*$/m, "$1").replace(/^job: /m, () => `job: ${m}: `), m);

/** The pane of a job of `m`, reached from here. */
const attached = (text: string, m: string) => text.replace(/^.*\btmux attach -t job-.*/, (line) => line.replace("tmux attach", () => `ssh -t ${m} tmux attach`));

/** A `log` of `m`'s, whose file is there and not here. */
function logOf(text: string, m: string, name: string, asked: string): string {
  const lines = placed(text, m).split("\n");
  const at = lines.slice(0, 4).findIndex((line) => line.startsWith("-- log, last "));
  if (at >= 0) lines[at] = lines[at]!.replace(`: job log ${name} all`, () => `: job log ${asked} all`).replace(/ or the file (?=\/)/, () => ` or the file ${m}:`);
  return lines.join("\n");
}

/** Why `m` gave no answer, and when it last did. */
function silence(w: World, m: string, said: Answer | undefined): string {
  const known = w.known(m);
  const why = said?.err.trim().split("\n").at(-1)?.trim();
  const state = said && said.code !== null ? "cannot say which jobs it holds" : "is out of reach";
  return `${m} ${state}${why ? ` (${why})` : ""}, and ${known ? `last answered on ${clock(known.at)}` : "has never answered from here"}`;
}

function clock(at: number): string {
  const d = new Date(at);
  const two = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} at ${two(d.getHours())}:${two(d.getMinutes())}`;
}

// ---- what runs there ---------------------------------------------------------------------------------------------

const MARK = "job answers\n"; // on stdout and on stderr, after whatever the login wrote there
const FIRST = readFileSync(path.join(import.meta.dirname, "there.sh"), "utf8");
export const THERE = {
  /** A command about the jobs there, asked for by its command line. */
  job: `${FIRST}JOB_STATE_DIR=$jobs exec "$job" "$@"`,
  /** The start of one, asked for by the address of the session an agent was spawned for, that of the session that hears of its end, each or nothing, and its command line. */
  run: `${FIRST}[ -z "$1" ] || export MX_ORIGIN_SESSION="$1"
[ -z "$2" ] || export MX_ASKED_BY="$2"
shift 2
exec "$job" "$@"`,
  /** That a session hears of the end of one that runs, asked for by the session's address and the job's name. */
  tell: `${FIRST}MX_ASKED_BY="$1" exec "$job" __tell "$2"`,
  /**
   * The wait for one, asked for by its name, the run it is known to be or nothing, and the flags. Its first line says the
   * run, by the two lines of its meta that name it. The read ends with the line to here, and takes the wait along.
   */
  wait: `${FIRST}run=$(head -n 2 "$jobs/$1/meta" 2>/dev/null | tr '\\n' ' ')
echo "$run"
[ -z "$2" ] || [ "$run" = "$2" ] || { echo "gone  the job was removed or replaced before this wait saw its end"; exit 4; }
name=$1
shift 2
exec 3<&0
JOB_STATE_DIR=$jobs "$job" wait "$name" "$@" </dev/null &
waits=$!
{ read -r _ <&3; kill "$waits"; } >/dev/null 2>&1 &
wait "$waits"
code=$?
kill "$!" 2>/dev/null
exit "$code"`,
  /**
   * All of one, asked for by its name: its status line, what it waits for the user with (`typed`, `touch` or nothing), what
   * its command left running, and its log as it is. A `job` whose meta has no `asks` says `tty=1` once its command has asked.
   */
  read: `${FIRST}cd "$jobs/$1" || exit 1
echo "$(cat status 2>/dev/null)"
echo "$(sed -n '/^cmd=/q;s/^asks=//p;s/^tty=1$/typed/p' meta)"
echo "$(cat left 2>/dev/null)"
cat log`,
};
export type What = keyof typeof THERE;

// ---- the real one ------------------------------------------------------------------------------------------------

const SSH = ["-T", "-a", "-oBatchMode=yes", "-oConnectTimeout=5", "-oServerAliveInterval=5", "-oServerAliveCountMax=3", "-oStrictHostKeyChecking=accept-new"];
const SSH_LOST = 255; // ssh's own exit, which `job` never has

/** What follows the mark; nothing where it never came. */
function marked(said: Buffer): Buffer {
  const mark = said.indexOf(MARK);
  return mark < 0 ? Buffer.alloc(0) : said.subarray(mark + MARK.length);
}

const WEEK = 7 * 24 * 60 * 60 * 1000; // for which `job` keeps a call's output

class Real implements World {
  readonly me: string;
  private readonly job: string;
  private readonly from: string;
  private readonly root = path.join(process.env.HOME!, ".local/state/jobs");
  private readonly children = new Set<ChildProcess>();
  private listed: string[] | undefined;
  private before: () => Promise<unknown> = async () => {};

  constructor(job: string, me: string, from: string) {
    [this.job, this.me, this.from] = [job, me, from];
  }

  now = () => Date.now();
  sleep = (ms: number) => sleep(ms);

  others(): string[] {
    return (this.listed ??= this.targets());
  }

  private targets(): string[] {
    const said = spawnSync(path.join(path.dirname(this.job), "hosts"), ["targets"], { encoding: "utf8" });
    if (said.status !== 0) throw new Refused(`which machines there are is unknown: ${said.stderr?.trim() || said.error?.message}`, OUT_OF_REACH);
    return said.stdout.split("\n").filter((m) => m && m !== this.me);
  }

  // ssh makes the files it is given non-blocking for whoever else holds them, so it gets none of this process's own.
  ask(machine: string, what: What, args: string[], { within, tied }: Asked = {}): Promise<Answer> {
    const line = ["bash", "-c", THERE[what], "job", ...args].map((word) => `'${word.replaceAll("'", `'\\''`)}'`).join(" ");
    const child = spawn("ssh", [...SSH, machine, line], { stdio: "pipe", detached: true }); // away from the terminal's Ctrl-C
    this.children.add(child);
    const [out, err]: [Buffer[], Buffer[]] = [[], []];
    child.stdout.on("data", (part: Buffer) => out.push(part));
    child.stderr.on("data", (part: Buffer) => err.push(part));
    child.stdin.on("error", () => {});
    if (!tied) child.stdin.end();
    return new Promise((resolve) => {
      const end = (code: number | null) => {
        clearTimeout(timer);
        this.children.delete(child);
        const [whole, complaints] = [Buffer.concat(out), Buffer.concat(err)];
        const reached = whole.includes(MARK);
        resolve({ code: reached && code !== SSH_LOST ? code : null, reached, out: marked(whole), err: (reached ? marked(complaints) : complaints).toString() });
      };
      // Not once it has closed, which a proxy that ssh started can put off.
      const timer = within === undefined ? undefined : setTimeout(() => {
        err.push(Buffer.from(`no answer within ${Math.round(within / 1000)} s`));
        child.kill();
        end(null);
      }, within);
      child.on("error", (why) => err.push(Buffer.from(why.message)));
      child.on("close", end);
    });
  }

  here(args: string[]): number {
    return spawnSync(this.job, args, { stdio: "inherit", cwd: this.from }).status ?? 1;
  }

  heard(args: string[]): Answer {
    const said = spawnSync(this.job, args, { env: { ...process.env, JOB_STATE_DIR: this.root }, maxBuffer: Infinity });
    return { code: said.status, out: said.stdout, err: String(said.stderr), reached: true };
  }

  session(): string {
    if (process.env.MX_ORIGIN_SESSION) return process.env.MX_ORIGIN_SESSION;
    const said = spawnSync("session-message", ["address"], { encoding: "utf8" });
    return (said.status === 0 && said.stdout.split("\n")[1]) || "";
  }

  // By python3, as the hooks and `job mail`: link.py needs nothing but the standard library.
  asks(machine: string, waitsFor?: string): string {
    const link = path.resolve(import.meta.dirname, "../adapters/link.py");
    const said = spawnSync("python3", [link, "asks", machine, ...(waitsFor === undefined ? [] : ["--start", waitsFor])], { encoding: "utf8" });
    return said.status === 0 ? said.stdout.trim() : "";
  }

  shown(printed: string, by: "out" | "err"): void {
    if (!existsSync(path.join(process.env.XDG_STATE_HOME || path.join(process.env.HOME!, ".local/state"), "mx/links/jobs"))) return;
    spawnSync("session-message", ["shown-away", "--reads-stdout"], { input: printed, stdio: ["pipe", by === "out" ? 1 : 2, "ignore"] });
  }

  known(machine: string): { names: string[]; at: number } | undefined {
    const file = path.join(this.root, ".machines", machine);
    try {
      return { names: readFileSync(file, "utf8").split("\n").filter(Boolean), at: statSync(file).mtimeMs };
    } catch {
      return undefined;
    }
  }

  learn(machine: string, names: string[]): void {
    const dir = path.join(this.root, ".machines");
    mkdirSync(dir, { recursive: true });
    const aside = path.join(dir, `.${machine}.${process.pid}`);
    writeFileSync(aside, names.map((name) => `${name}\n`).join(""));
    renameSync(aside, path.join(dir, machine));
  }

  interrupted(first: () => Promise<unknown>): void {
    this.before = first;
  }

  async interrupt(): Promise<void> {
    await this.before();
    this.close();
  }

  keep(name: string, output: Buffer): string {
    const outputs = path.join(this.root, ".outputs");
    mkdirSync(outputs, { recursive: true });
    for (const kept of readdirSync(outputs).map((each) => path.join(outputs, each))) if (Date.now() - statSync(kept).mtimeMs > WEEK) rmSync(kept);
    const file = path.join(outputs, `${name}.${process.pid}-${Date.now()}.log`);
    writeFileSync(file, output);
    return file;
  }

  out(text: string | Buffer): void {
    process.stdout.write(text);
  }

  err(line: string): void {
    process.stderr.write(`${line}\n`);
  }

  /** Ends every ssh still out, and with each what is tied to it there. */
  close(): void {
    for (const child of this.children) child.kill();
  }
}

if (import.meta.main) {
  const [job, me, from, command, machine = "", asked = "", ...args] = process.argv.slice(2) as [string, string, string, string, ...string[]];
  const w = new Real(job, me, from);
  for (const out of [process.stdout, process.stderr]) out.on("error", () => (w.close(), process.exit(1))); // its reader is gone
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(signal, () => void w.interrupt().finally(() => process.exit(130)));
  const code = await main(w, { command, machine, asked, args });
  w.close();
  for (const out of [process.stdout, process.stderr]) await new Promise((done) => out.write("", done));
  process.exit(code);
}
