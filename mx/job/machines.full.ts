// Full-path check: `job` asked for the jobs of a second machine, which is a second home here behind a stand-in for ssh. Both
// run the real `job` in tmux servers of the check's own. Run: make test-full-path TESTS=mx/job/machines.full.ts
import { afterAll, beforeAll, expect, test } from "bun:test";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { chmodSync, closeSync, cpSync, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync, utimesSync, watch, writeFileSync } from "node:fs";
import { hostname, tmpdir, userInfo } from "node:os";
import path from "node:path";
import { THERE as READS } from "./machines.ts";

const BIN = path.resolve(import.meta.dirname, "../bin");
const HERE = `${userInfo().username}@${hostname()}`;
const AWAY = "away.invalid"; // which no machine that runs this is called
const THERE = `agent@${AWAY}`;
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "job-machines-")));
const [home, away, lines] = [path.join(dir, "here"), path.join(dir, "away"), path.join(dir, "lines")];
const uv = (what: string) => execFileSync("uv", [what, "dir"], { encoding: "utf8" }).trim();
const env = (of: string): Record<string, string> => ({
  PATH: `${path.join(dir, of === home ? "bin" : "no-way-in")}:${BIN}:${process.env.PATH}`, HOME: of, MX_MACHINE: of === home ? HERE : THERE, LANG: "C.UTF-8", TMUX_TMPDIR: path.join(of, "tmux"), SHELL: "/bin/sh",
  MACHINES_FILE: path.join(dir, "machines.json"),
  UV_CACHE_DIR: process.env.UV_CACHE_DIR ?? uv("cache"), UV_PYTHON_INSTALL_DIR: process.env.UV_PYTHON_INSTALL_DIR ?? uv("python"),
});
for (const of of [home, away]) {
  for (const made of ["tmux", ".local/bin"]) mkdirSync(path.join(of, made), { recursive: true });
  symlinkSync(path.join(BIN, "job"), path.join(of, ".local/bin/job"));
  // Holds the server open while the last job of a check ends.
  execFileSync("tmux", ["-f", "/dev/null", "new-session", "-d", "-s", "server", "sleep", "infinity"], { env: env(of) });
}
for (const made of ["bin", "no-way-in", "lines"]) mkdirSync(path.join(dir, made));
writeFileSync(path.join(dir, "no-way-in/ssh"), "#!/bin/sh\nexit 255\n");
chmodSync(path.join(dir, "no-way-in/ssh"), 0o755);
writeFileSync(path.join(dir, "machines.json"), JSON.stringify([{ name: AWAY, workers: [{ user: "agent" }] }, { name: hostname(), workers: [{ user: userInfo().username }] }]));
// Like ssh, it holds the only ends of the pipes to there, so killing it is a lost line; and a login there greets on stderr. While `down` is there, no line comes about or fails.
writeFileSync(path.join(dir, "bin/ssh"), `#!${process.execPath}
import { spawn } from "node:child_process";
import { appendFileSync, existsSync, writeFileSync } from "node:fs";
const command = process.argv.at(-1);
const line = ${JSON.stringify(lines)} + "/" + process.pid;
if (existsSync(${JSON.stringify(`${dir}/down`)})) writeFileSync(line, command), setInterval(() => {}, 1e6);
else {
  const there = spawn("sh", ["-c", command], { cwd: ${JSON.stringify(away)}, env: ${JSON.stringify(env(away))}, detached: true });
  writeFileSync(line, "leads " + there.pid + "\\n" + command);
  process.stderr.write("Disk nearly full: 12 GB free\\n");
  process.stdin.pipe(there.stdin);
  there.stdin.on("error", () => {});
  there.stdout.on("data", (part) => process.stdout.write(part, () => appendFileSync(line, part)));
  there.stderr.pipe(process.stderr);
  there.on("close", (code) => (process.exitCode = code ?? 255, process.stdin.destroy()));
}
`);
chmodSync(path.join(dir, "bin/ssh"), 0o755);
afterAll(() => {
  for (const of of [home, away]) execFileSync("tmux", ["kill-server"], { env: env(of) });
  rmSync(dir, { recursive: true, force: true });
});

type Ended = { code: number | null; out: string; err: string };
/** `job <args>` typed here, or, for `of` the other home, there. */
function start(args: string[], of = home) {
  const child = spawn(path.join(BIN, "job"), args, { env: env(of), cwd: of, stdio: ["ignore", "pipe", "pipe"] });
  const said = { out: "", err: "" };
  child.stdout.on("data", (part) => (said.out += part));
  child.stderr.on("data", (part) => (said.err += part));
  return { child, said, ended: new Promise<Ended>((resolve) => child.on("close", (code) => resolve({ code, ...said }))) };
}
const job = (...args: string[]) => start(args).ended;

/** Once `holds` of what is in `at`, looked at whenever something changes there, and twice a second: bun 1.4.5 tells nothing of a file's second change within about 2 ms of its first, which node does. */
async function until<T>(at: string, holds: () => T | undefined, recursive = false): Promise<T> {
  let told = () => {};
  const changes = watch(at, { recursive }, () => told());
  try {
    for (;;) {
      const next = new Promise<void>((resolve) => (told = resolve));
      const seen = holds();
      if (seen !== undefined) return seen;
      await Promise.race([next, Bun.sleep(500)]);
    }
  } finally {
    changes.close();
  }
}
/** The stand-in ssh that waits for the job `name`, but for those in `not`. */
const waitingLine = (name: string, not: number[] = []) =>
  until(lines, () => readdirSync(lines).map(Number).find((pid) => {
    const command = readFileSync(path.join(lines, String(pid)), "utf8");
    return !not.includes(pid) && command.includes("exec 3<&0") && command.includes(`'${name}'`);
  }));
/** The same, once it has said which run it waits for. */
async function reached(name: string): Promise<number> {
  const pid = await waitingLine(name);
  return until(lines, () => (/^pid=\d+ born=/m.test(readFileSync(path.join(lines, String(pid)), "utf8")) ? pid : undefined));
}

/** What a command said, without what no two jobs share: the machine, the times, a pid and the file's place. */
const alike = ({ code, out, err }: Ended) => ({ code, out: plain(out), err: plain(err) });
const plain = (text: string) =>
  text.replaceAll(HERE, "M").replaceAll(THERE, "M").replace(/\d{4}-\d\d-\d\dT[\d:+-]+/g, "T").replace(/secs=\d+/g, "secs=S").replace(/written to the log for \d+s/, "written to the log for Ns").replace(/the file \S+\/\.local/g, "the file .local").replace(/\b(here|there)-/g, "").replace(/job log lives@\S+/, "job log lives@M");

test("log, wait, stop, probe and running say the same of a job here and there, and exit the same", async () => {
  const lived = ["--", "sh", "-c", "seq 30; exec sleep 100"];
  const failed = ["--", "sh", "-c", "seq 30; sleep 1.2; exit 7"];
  await Promise.all([job("run", "here-lives", ...lived), job("run", "there-lives", "--on", AWAY, ...lived), job("run", "here-fails", ...failed), job("run", "there-fails", "--on", AWAY, ...failed)]);
  const asked = [["wait", "fails"], ["log", "fails"], ["log", "fails", "all"], ["probe", "fails"], ["log", "lives", "3"], ["probe", "lives"], ["wait", "lives", "--watch", "^30$"],
    ["wait", "lives", "--deadline", "1"], ["wait", "lives", "--stall", "1"], ["stop", "fails"], ["stop", "lives"], ["wait", "lives"], ["rm", "fails"], ["rm", "lives"]];
  const codes: (number | null)[] = [];
  for (const [command, name, ...more] of asked) {
    // Asked by the name alone, and by the whole one.
    const at = name === "lives" ? [`@${HERE}`, codes.length % 2 ? `@${AWAY}` : `@${THERE}`] : ["", ""];
    const [here, there] = await Promise.all([job(command!, `here-${name}${at[0]}`, ...more), job(command!, `there-${name}${at[1]}`, ...more)]);
    expect(alike(there)).toEqual(alike(here));
    expect([here.out + here.err, there.out + there.err]).toEqual([expect.stringContaining(HERE), expect.stringContaining(THERE)]);
    codes.push(there.code);
  }
  expect(codes).toEqual([1, 0, 0, 0, 0, 0, 3, 5, 2, 64, 0, 1, 0, 0]);

  await Promise.all([job("run", "here-listed", ...lived), job("run", "there-listed", "--on", AWAY, ...lived)]);
  const listed = (await job("running")).out.split("\n").filter((line) => line.includes("listed")).map(plain);
  expect(listed).toEqual([listed[0]!, listed[0]!]);
  const machines = JSON.parse((await job("running", "--json")).out).map((each: { job: string; machine: string }) => [each.job, each.machine]);
  expect(Object.fromEntries(machines)).toEqual({ "here-listed": HERE, "there-listed": THERE });
  await Promise.all([job("stop", "here-listed"), job("stop", "there-listed")]);
});

test("a name both machines hold is answered with both, until one lets it go", async () => {
  await Promise.all([job("run", "both", "--on", AWAY, "--", "true"), job("run", "both", "--", "true")]);
  const both = await job("log", "both");
  expect(both.code).toBe(64);
  for (const whole of [`both@${HERE} `, `both@${THERE} `]) expect(both.err).toContain(whole);
  const known = path.join(home, ".local/state/jobs/.machines");
  execFileSync("flock", [path.join(known, ".asking"), "true"]); // what is asked behind the commands above, before the job goes
  await start(["rm", "both"], away).ended;
  await job("log", "both"); // at once, from what was known; asked again behind it
  await until(known, () => (readFileSync(path.join(known, THERE), "utf8").includes("both") ? undefined : true));
  expect((await job("log", "both")).out).toStartWith(`both done on ${HERE}  true`);
});

test("a wait goes on after a lost line, ends with the job, and one that is killed leaves nothing there", async () => {
  await job("run", "lost", "--on", AWAY, "--", "sh", "-c", "until [ -e go ]; do sleep 0.1; done; exit 3");
  const waits = start(["wait", "lost"]);
  const first = await reached("lost");
  process.kill(first, "SIGKILL");
  await waitingLine("lost", [first]);
  writeFileSync(path.join(away, "go"), "");
  const { code, out, err } = await waits.ended;
  expect(code).toBe(1);
  expect(out).toStartWith(`done lost on ${THERE}  exit=3`);
  expect(err).toStartWith(`job: ${THERE} is out of reach, and last answered on `);

  await job("run", "left", "--on", AWAY, "--", "sleep", "100");
  const left = start(["wait", "left"]);
  const line = path.join(lines, String(await reached("left")));
  const leader = Number(/^leads (\d+)/.exec(readFileSync(line, "utf8"))![1]);
  const ended = (pid: number) => execFileSync("tail", [`--pid=${pid}`, "-f", "/dev/null"], { timeout: 20_000 });
  left.child.kill("SIGKILL");
  ended(leader);
  for (const pid of spawnSync("pgrep", ["-g", String(leader)], { encoding: "utf8" }).stdout.split("\n").filter(Boolean)) ended(Number(pid));
  expect((await job("probe", "left")).out).toStartWith("left running");
  await job("stop", "left");
});

test("a wait whose job was replaced while the line was lost does not tell the later run's end", async () => {
  await job("run", "again", "--on", AWAY, "--", "sleep", "100");
  const waits = start(["wait", "again"]);
  const first = await reached("again");
  writeFileSync(path.join(dir, "down"), "");
  process.kill(first, "SIGKILL");
  const second = await waitingLine("again", [first]);
  await start(["stop", "again"], away).ended;
  await start(["run", "again", "--", "true"], away).ended;
  rmSync(path.join(dir, "down"));
  process.kill(second, "SIGKILL");
  const { code, out } = await waits.ended;
  expect([code, out]).toEqual([4, `gone on ${THERE}  the job was removed or replaced before this wait saw its end\n`]);
});

test("a machine that does not answer holds up no command on a job of this one, and is asked again behind one only after minutes", async () => {
  await job("run", "mine", "--", "true");
  await job("probe"); // so that the other is known
  const known = path.join(home, ".local/state/jobs/.machines");
  execFileSync("flock", [path.join(known, ".asking"), "true"]);
  writeFileSync(path.join(dir, "down"), "");
  const before = new Set(readdirSync(lines));
  const asking = () => readdirSync(lines).filter((pid) => !before.has(pid));
  const answered = async () => {
    for (const command of ["log", "probe", "wait"]) {
      const { code, err } = await job(command, "mine");
      expect([code, err]).toEqual([0, ""]);
    }
  };
  const minutes = (ago: number) => new Date(Date.now() - ago * 60_000);
  for (const [file, ago] of [[".asking", 6], [THERE, 4]] as const) utimesSync(path.join(known, file), minutes(ago), minutes(ago));
  await answered();
  for (const file of [".asking", THERE]) utimesSync(path.join(known, file), minutes(6), minutes(6));
  await answered();
  // Each came back while the line asked behind the first, which never answers, was still out.
  const pid = await until(lines, () => asking()[0]);
  process.kill(Number(pid), "SIGKILL");
  execFileSync("flock", [path.join(known, ".asking"), "true"]);
  await answered();
  execFileSync("flock", [path.join(known, ".asking"), "true"]);
  expect(asking()).toEqual([pid]);
  rmSync(path.join(dir, "down"));
});

test("a call there gives its output and exit as one here does, and an interrupt stops its command", async () => {
  expect((await job("call", "in", "--on", HERE, "--cwd", "/", "--", "pwd")).out).toBe("/\n");
  const [here, there] = await Promise.all([job("call", "c", "--", "sh", "-c", "printf 'a\\377b'; exit 9"), job("call", "c", "--on", AWAY, "--", "sh", "-c", "printf 'a\\377b'; exit 9")]);
  expect(there).toEqual(here);
  expect(there.code).toBe(9);
  expect((await job("probe", "c")).code).toBe(64);

  const call = start(["call", "cut", "--on", AWAY, "--", "sleep", "100"]);
  await waitingLine("cut");
  call.child.kill("SIGINT");
  expect((await call.ended).code).toBe(130);
  expect((await job("probe", "cut")).out).toStartWith(`cut done on ${THERE}`);
});

test("a call reads what a job there waits for, of a `job` that writes `asks` and of one that writes `tty`", () => {
  const metas = { typed: "waits=T\nasks=typed\ntty=0", touch: "waits=T\nasks=touch\ntty=0", none: "waits=\nasks=\ntty=0", older: "tty=1", olderNone: "tty=0" };
  const read = Object.entries(metas).map(([name, lines]) => {
    const at = path.join(away, ".local/state/jobs", `reads-${name}`);
    mkdirSync(at, { recursive: true });
    writeFileSync(path.join(at, "meta"), `pid=1\n${lines}\ncmd=echo\nasks=typed\ntty=1\n`);
    writeFileSync(path.join(at, "log"), "its first line\nits last");
    const said = execFileSync("bash", ["-c", READS.read, "there", `reads-${name}`], { env: env(away), encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
    rmSync(at, { recursive: true });
    return [name, said];
  });
  const all = (asks: string) => `job answers\n\n${asks}\n\nits first line\nits last`;
  expect(Object.fromEntries(read)).toEqual({ typed: all("typed"), touch: all("touch"), none: all(""), older: all("typed"), olderNone: all("") });
});

const [SESSION, CONTEXT] = ["y6m6w6kymk7k779w", "00000000-0000-4000-8000-000000000001"] as const;
const MX = ".local/state/mx";
/** `job <args>` as a command of a session here, which this process passes for: it has the file that the output goes to open. No message wakes it, so its mail stays in the mailbox. */
async function asAgent(...args: string[]): Promise<Ended> {
  const file = path.join(dir, `said-${args[0]}-${args[1]}`);
  const fd = openSync(file, "w+");
  const child = spawn(path.join(BIN, "job"), args, { cwd: home, stdio: ["ignore", fd, fd],
    env: { ...env(home), CLAUDECODE: "1", CLAUDE_CODE_SESSION_ID: CONTEXT, CLAUDE_PID: String(process.pid) } });
  const code = await new Promise<number | null>((resolve) => child.on("close", resolve));
  closeSync(fd);
  return { code, out: readFileSync(file, "utf8"), err: "" };
}
const mail = (of = home) => {
  const at = path.join(of, MX, "mail", SESSION);
  return existsSync(at) ? readdirSync(at).filter((file) => file.endsWith(".json")).map((file) => JSON.parse(readFileSync(path.join(at, file), "utf8")).subject) : [];
};
/** What the hub does with mx's own functions, on the machine of a home. */
const mx = (of: string, does: string, ...args: string[]) =>
  execFileSync("python3", ["-c", `import sys, json, pathlib; sys.path.insert(0, "${BIN}/../adapters"); import base_harness, crossing; ${does}`, ...args], { env: env(of) });
beforeAll(() => {
  const record = { id: SESSION, code: "y6m6", names: [], contexts: [{ id: CONTEXT, harness: "claude", since: 1, why: "new" }], origin: null, held: null,
    machine: { host: hostname(), moves: 0 }, cwd: "/", runs_on: { model: "", effort: "" }, context: null };
  mx(home, "base_harness.save(json.loads(sys.argv[1]))", JSON.stringify(record));
  for (const of of [home, away]) mkdirSync(path.join(of, MX, "mail"), { recursive: true });
});

test("a job there tells its end to the session here, over a line that only this side can open", async () => {
  const { out } = await asAgent("run", "tells", "--on", AWAY, "--", "sh", "-c", "until [ -e tell ]; do sleep 0.1; done; exit 3");
  expect(out).toContain("a message will say when it ends");
  writeFileSync(path.join(away, "tell"), "");
  await until(path.join(home, MX, "mail"), () => mail()[0], true);
  expect(mail()).toEqual([`Job tells on ${THERE} ended with exit 3`]);
});

const outcome = () => until(path.join(home, MX, "mail"), () => mail()[0], true);
const read = () => rmSync(path.join(home, MX, "mail", SESSION), { recursive: true, force: true });
/** Once no process here holds a link any more: what it held it for has been settled at both ends. */
const settled = () => {
  for (const pid of spawnSync("pgrep", ["-f", `link.py keep ${THERE}`], { encoding: "utf8" }).stdout.split("\n").filter(Boolean)) {
    let ours = false;
    try {
      ours = readFileSync(`/proc/${pid}/environ`, "utf8").includes(`HOME=${home}\0`);
    } catch {} // it has ended since
    if (ours) execFileSync("tail", [`--pid=${pid}`, "-f", "/dev/null"], { timeout: 40_000 });
  }
};
const link = () => until(lines, () => readdirSync(lines).map(Number).find((pid) => {
  const said = readFileSync(path.join(lines, String(pid)), "utf8");
  return existsSync(`/proc/${pid}`) && said.includes("__link serve") && said.includes('"expect"');
}));

test("a line cut while the job runs is opened again, and a job whose runner was killed there is told as cut off, once", async () => {
  read();
  await asAgent("run", "killed", "--on", AWAY, "--", "sh", "-c", "until [ -e killed ]; do sleep 0.1; done");
  process.kill(await link(), "SIGKILL");
  const pid = Number(/^pid=(\d+)/m.exec(readFileSync(path.join(away, ".local/state/jobs/killed/meta"), "utf8"))![1]);
  process.kill(pid, "SIGKILL");
  await outcome();
  writeFileSync(path.join(away, "killed"), "");
  settled();
  expect(mail()).toEqual([expect.stringMatching(/^Job killed on agent@away\.invalid (lost its runner|was cut off)$/)]); // by whether its pane was gone yet
  expect((await start(["mail", "--plain"], away).ended).out).toBe("no mail waiting\n");
});

test("a call left running there has its end told, and one the session waited for has not", async () => {
  read();
  const { out } = await asAgent("call", "slow", "--on", AWAY, "--within", "0", "--", "sh", "-c", "until [ -e slow ]; do sleep 0.1; done; exit 4");
  expect(out).toEndWith("ends it, and a message will say when it ends\n");
  await asAgent("run", "seen", "--on", AWAY, "--", "sh", "-c", "until [ -e seen ]; do sleep 0.1; done; exit 5");
  const waits = asAgent("wait", "seen");
  await reached("seen");
  writeFileSync(path.join(away, "seen"), "");
  expect((await waits).out).toStartWith(`done seen on ${THERE}  exit=5`);
  writeFileSync(path.join(away, "slow"), "");
  settled();
  expect(mail()).toEqual([`Job slow on ${THERE} ended with exit 4`]);
});

test("a session that moves while its job runs hears of the end where it went, once", async () => {
  read();
  await asAgent("run", "left", "--", "sh", "-c", "until [ -e left ]; do sleep 0.1; done; exit 6");
  mx(home, "base_harness.let_go_to(*sys.argv[1:])", SESSION, THERE);
  const copy = path.join(away, "copy");
  cpSync(path.join(home, MX, "sessions"), copy, { recursive: true });
  mx(away, "assert base_harness.arrived(sys.argv[1], pathlib.Path(sys.argv[2]))", SESSION, copy);
  mx(home, "crossing.start_links()");
  writeFileSync(path.join(home, "left"), "");
  await until(path.join(away, MX, "mail"), () => mail(away)[0], true);
  settled();
  expect([mail(away), mail()]).toEqual([[`Job left on ${HERE} ended with exit 6`], []]);
});
