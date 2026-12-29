// Full-path check: `job` asked for the jobs of a second machine, which is a second home here behind a stand-in for ssh. Both
// run the real `job` in tmux servers of the check's own. Run: make test-full-path TESTS=mx/job/machines.full.ts
import { afterAll, expect, test } from "bun:test";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync, utimesSync, watch, writeFileSync } from "node:fs";
import { hostname, tmpdir, userInfo } from "node:os";
import path from "node:path";

const BIN = path.resolve(import.meta.dirname, "../bin");
const HERE = `${userInfo().username}@${hostname()}`;
const THERE = "agent@pc";
const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "job-machines-")));
const [home, away, lines] = [path.join(dir, "here"), path.join(dir, "pc"), path.join(dir, "lines")];
const uv = (what: string) => execFileSync("uv", [what, "dir"], { encoding: "utf8" }).trim();
const env = (of: string): Record<string, string> => ({
  PATH: `${of === home ? `${dir}/bin:` : ""}${process.env.PATH}`, HOME: of, LANG: "C.UTF-8", TMUX_TMPDIR: path.join(of, "tmux"), SHELL: "/bin/sh",
  MACHINES_FILE: path.join(dir, "machines.json"),
  UV_CACHE_DIR: process.env.UV_CACHE_DIR ?? uv("cache"), UV_PYTHON_INSTALL_DIR: process.env.UV_PYTHON_INSTALL_DIR ?? uv("python"),
});
for (const of of [home, away]) {
  for (const made of ["tmux", ".local/bin"]) mkdirSync(path.join(of, made), { recursive: true });
  symlinkSync(path.join(BIN, "job"), path.join(of, ".local/bin/job"));
  // Holds the server open while the last job of a check ends.
  execFileSync("tmux", ["-f", "/dev/null", "new-session", "-d", "-s", "server", "sleep", "infinity"], { env: env(of) });
}
for (const made of ["bin", "lines"]) mkdirSync(path.join(dir, made));
writeFileSync(path.join(dir, "machines.json"), JSON.stringify([{ name: "pc", workers: [{ user: "agent" }] }, { name: hostname(), workers: [{ user: userInfo().username }] }]));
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

/** Once `holds` of what is in `at`, looked at whenever something changes there. */
async function until<T>(at: string, holds: () => T | undefined): Promise<T> {
  const changes = watch(at);
  try {
    for (;;) {
      const next = new Promise((resolve) => changes.once("change", resolve));
      const seen = holds();
      if (seen !== undefined) return seen;
      await next;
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

/** What a command said, without what no two jobs share: the machine, the times, a pid and the file's place. */
const alike = ({ code, out, err }: Ended) => ({ code, out: plain(out), err: plain(err) });
const plain = (text: string) =>
  text.replaceAll(HERE, "M").replaceAll(THERE, "M").replace(/\d{4}-\d\d-\d\dT[\d:+-]+/g, "T").replace(/secs=\d+/g, "secs=S").replace(/written to the log for \d+s/, "written to the log for Ns").replace(/the file \S+\/\.local/g, "the file .local").replace(/\b(here|there)-/g, "").replace(/job log lives@\S+/, "job log lives@M");

test("log, wait, stop, probe and running say the same of a job here and there, and exit the same", async () => {
  const lived = ["--", "sh", "-c", "seq 30; exec sleep 100"];
  const failed = ["--", "sh", "-c", "seq 30; sleep 1.2; exit 7"];
  await Promise.all([job("run", "here-lives", ...lived), job("run", "there-lives", "--on", "pc", ...lived), job("run", "here-fails", ...failed), job("run", "there-fails", "--on", "pc", ...failed)]);
  const asked = [["wait", "fails"], ["log", "fails"], ["log", "fails", "all"], ["probe", "fails"], ["log", "lives", "3"], ["probe", "lives"], ["wait", "lives", "--watch", "^30$"],
    ["wait", "lives", "--deadline", "1"], ["wait", "lives", "--stall", "1"], ["stop", "fails"], ["stop", "lives"], ["wait", "lives"], ["rm", "fails"], ["rm", "lives"]];
  const codes: (number | null)[] = [];
  for (const [command, name, ...more] of asked) {
    // Asked by the name alone, and by the whole one.
    const at = name === "lives" ? [`@${HERE}`, codes.length % 2 ? "@pc" : `@${THERE}`] : ["", ""];
    const [here, there] = await Promise.all([job(command!, `here-${name}${at[0]}`, ...more), job(command!, `there-${name}${at[1]}`, ...more)]);
    expect(alike(there)).toEqual(alike(here));
    expect([here.out + here.err, there.out + there.err]).toEqual([expect.stringContaining(HERE), expect.stringContaining(THERE)]);
    codes.push(there.code);
  }
  expect(codes).toEqual([1, 0, 0, 0, 0, 0, 3, 5, 2, 64, 0, 1, 0, 0]);

  await Promise.all([job("run", "here-listed", ...lived), job("run", "there-listed", "--on", "pc", ...lived)]);
  const listed = (await job("running")).out.split("\n").filter((line) => line.includes("listed")).map(plain);
  expect(listed).toEqual([listed[0]!, listed[0]!]);
  const machines = JSON.parse((await job("running", "--json")).out).map((each: { job: string; machine: string }) => [each.job, each.machine]);
  expect(Object.fromEntries(machines)).toEqual({ "here-listed": HERE, "there-listed": THERE });
  await Promise.all([job("stop", "here-listed"), job("stop", "there-listed")]);
});

test("a name both machines hold is answered with both, until one lets it go", async () => {
  await Promise.all([job("run", "both", "--on", "pc", "--", "true"), job("run", "both", "--", "true")]);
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
  await job("run", "lost", "--on", "pc", "--", "sh", "-c", "until [ -e go ]; do sleep 0.1; done; exit 3");
  const waits = start(["wait", "lost"]);
  const first = await waitingLine("lost");
  process.kill(first, "SIGKILL");
  await waitingLine("lost", [first]);
  writeFileSync(path.join(away, "go"), "");
  const { code, out, err } = await waits.ended;
  expect(code).toBe(1);
  expect(out).toStartWith(`done lost on ${THERE}  exit=3`);
  expect(err).toStartWith(`job: ${THERE} is out of reach, and last answered on `);

  await job("run", "left", "--on", "pc", "--", "sleep", "100");
  const left = start(["wait", "left"]);
  const line = path.join(lines, String(await waitingLine("left")));
  await until(lines, () => (/^pid=\d+ born=/m.test(readFileSync(line, "utf8")) ? true : undefined));
  const leader = Number(/^leads (\d+)/.exec(readFileSync(line, "utf8"))![1]);
  const ended = (pid: number) => execFileSync("tail", [`--pid=${pid}`, "-f", "/dev/null"], { timeout: 20_000 });
  left.child.kill("SIGKILL");
  ended(leader);
  for (const pid of spawnSync("pgrep", ["-g", String(leader)], { encoding: "utf8" }).stdout.split("\n").filter(Boolean)) ended(Number(pid));
  expect((await job("probe", "left")).out).toStartWith("left running");
  await job("stop", "left");
});

test("a wait whose job was replaced while the line was lost does not tell the later run's end", async () => {
  await job("run", "again", "--on", "pc", "--", "sleep", "100");
  const waits = start(["wait", "again"]);
  const first = await waitingLine("again");
  // The line has said which run it is.
  await until(lines, () => (/^pid=\d+ born=/m.test(readFileSync(path.join(lines, String(first)), "utf8")) ? true : undefined));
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
  const [here, there] = await Promise.all([job("call", "c", "--", "sh", "-c", "printf 'a\\377b'; exit 9"), job("call", "c", "--on", "pc", "--", "sh", "-c", "printf 'a\\377b'; exit 9")]);
  expect(there).toEqual(here);
  expect(there.code).toBe(9);
  expect((await job("probe", "c")).code).toBe(64);

  const call = start(["call", "cut", "--on", "pc", "--", "sleep", "100"]);
  await waitingLine("cut");
  call.child.kill("SIGINT");
  expect((await call.ended).code).toBe(130);
  expect((await job("probe", "cut")).out).toStartWith(`cut done on ${THERE}`);
});
