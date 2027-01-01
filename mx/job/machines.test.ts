import { expect, test } from "bun:test";
import { type Answer, type Asked, type Asking, main, type What, type World } from "./machines.ts";

const [HERE, PC, XMG] = ["max@zephylux", "agent@pc", "agent@xmg19"] as const;
const AT_FIVE = new Date(2026, 11, 29, 17, 5).getTime();

type Held = { probe: string; log?: string; status?: string; asks?: string; left?: string };
/** What a machine does with one question: the job held there answers, or an `Answer` of the test's own. */
type Machine = { jobs: Record<string, Held>; answers?: (what: What, args: string[], how: Asked) => Partial<Answer> | Promise<Partial<Answer>> | undefined };
const NO_LINE: Partial<Answer> = { code: null, reached: false, err: "ssh: connect to host pc port 22: No route to host" };
const DROPPED = (run: string): Partial<Answer> => ({ code: null, reached: true, out: Buffer.from(`${run}\n`) });

const BUILD: Held = { probe: "build running  since 2026-12-29T17:00:00+01:00  log: half way" };
const ENDED: Held = { probe: "build done  exit=3 ended=2026-12-29T17:04:00+01:00 secs=9", status: "exit=3 ended=2026-12-29T17:04:00+01:00 secs=9", log: "abc" };

/** Machines to ask, on a clock that only a sleep moves. */
class Stage implements World {
  me = HERE;
  clock = AT_FIVE;
  said = "";
  complaints = "";
  asked: [string, What, ...string[]][] = [];
  ranHere: string[][] = [];
  mine: Record<string, Held> = {};
  kept: Buffer | undefined;
  facts = new Map<string, { names: string[]; at: number }>();
  stop: () => Promise<unknown> = async () => {};
  machines: Record<string, Machine>;
  constructor(machines: Record<string, Machine>) {
    this.machines = machines;
  }

  now = () => this.clock;
  sleep = async (ms: number) => void (this.clock += ms);
  others = () => Object.keys(this.machines);
  session = () => "the-session";
  /** The address of the session that asks, nothing for one no message reaches. */
  address = "";
  asks = (m: string, waitsFor?: string) => (this.address && this.did.push(waitsFor === undefined ? `claims ${m}` : `links ${m} for ${waitsFor || "no job"}`), this.address);
  shown = (printed: string, by: string) => void this.did.push(`shown by ${by}: ${printed}`);
  did: string[] = [];
  known = (m: string) => this.facts.get(m);
  learn = (m: string, names: string[]) => void this.facts.set(m, { names, at: this.clock });
  interrupted = (first: () => Promise<unknown>) => void (this.stop = first);
  keep = (name: string, output: Buffer) => ((this.kept = output), `/outputs/${name}`);
  out = (text: string | Buffer) => void (this.said += text);
  err = (line: string) => void (this.complaints += `${line}\n`);
  here = (args: string[]) => (this.ranHere.push(args), 0);
  heard = ([, name]: string[]) => answer(this.mine[name!] ? { out: Buffer.from(`${this.mine[name!]!.probe}\n`) } : { code: 64 });

  async ask(m: string, what: What, args: string[], how: Asked = {}): Promise<Answer> {
    this.asked.push([m, what, ...args]);
    const { jobs, answers } = this.machines[m]!;
    const own = await answers?.(what, args, how);
    if (own) return answer(own);
    const text = (out: string) => answer({ out: Buffer.from(out) });
    if (what === "job" && args[0] === "probe") return text(Object.values(jobs).map((job) => `${job.probe}\n`).join(""));
    const held = jobs[args[what === "job" ? 1 : 0]!];
    if (what === "read" && held) return text(`${held.status ?? ""}\n${held.asks ?? ""}\n${held.left ?? ""}\n${held.log ?? ""}`);
    if (what === "job" && args[0] === "rm") return delete jobs[args[1]!], text("");
    throw new Error(`nothing answers ${what} ${args}`);
  }
}
const answer = (part: Partial<Answer>): Answer => ({ code: 0, reached: true, out: Buffer.alloc(0), err: "", ...part });

/** `job <words>`, as mx/bin/job hands it on. */
function job(stage: Stage, command: string, asked = "", ...rest: string[]): Promise<number> {
  const at = asked.indexOf("@");
  const on = rest.indexOf("--on");
  const machine = on >= 0 ? rest.splice(on, 2)[1]! : at < 0 ? "" : asked.slice(at + 1);
  const asking: Asking = { command, machine, asked, args: asked ? [at < 0 ? asked : asked.slice(0, at), ...rest] : rest };
  return main(stage, asking);
}

test("a name one machine holds is answered by it, and the machine is named", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD } }, [XMG]: { jobs: {} } });
  expect(await job(stage, "probe", "build")).toBe(0);
  expect(stage.said).toBe("build running on agent@pc  since 2026-12-29T17:00:00+01:00  log: half way\n");
});

test("a name two machines hold is answered with both, each as a name every command takes", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD } }, [XMG]: { jobs: { build: ENDED } } });
  for (const command of ["log", "wait", "stop", "probe", "rm"]) {
    stage.complaints = "";
    expect(await job(stage, command, "build")).toBe(64);
    expect(stage.complaints).toContain("build@agent@pc     running  since");
    expect(stage.complaints).toContain("build@agent@xmg19  done  exit=3");
  }
  for (const whole of ["build@agent@xmg19", "build@xmg19"]) {
    stage.said = "";
    expect(await job(stage, "probe", whole)).toBe(0);
    expect(stage.said).toBe("build done on agent@xmg19  exit=3 ended=2026-12-29T17:04:00+01:00 secs=9\n");
  }
});

test("a job of this machine that another was known to hold is answered with both, and no machine is waited for", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => new Promise(() => {}) } });
  stage.mine = { build: BUILD };
  stage.facts.set(PC, { names: ["build"], at: AT_FIVE });
  expect(await job(stage, "log", "build")).toBe(64);
  expect(stage.complaints).toContain("build@max@zephylux  running");
  expect(stage.complaints).toContain("build@agent@pc      as agent@pc last answered, on 2026-12-29 at 17:05");
  expect(stage.asked).toEqual([]);
});

test("a machine that does not answer is out of reach, with when it last answered, and never without the job", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => NO_LINE }, [XMG]: { jobs: {} } });
  expect(await job(stage, "log", "build")).toBe(69);
  expect(stage.complaints).toBe(
    "job: no job 'build' on max@zephylux, agent@xmg19, and whether another machine holds a job 'build' is unknown:\n" +
      "  agent@pc is out of reach (ssh: connect to host pc port 22: No route to host), and has never answered from here\n");

  stage.facts.set(PC, { names: ["build"], at: AT_FIVE });
  stage.complaints = "";
  expect(await job(stage, "log", "build")).toBe(69);
  expect(stage.complaints).toBe("job: build is a job of agent@pc's, and agent@pc is out of reach (ssh: connect to host pc port 22: No route to host), and last answered on 2026-12-29 at 17:05\n");
});

test("a machine out of reach that held the name as it last answered counts as holding it", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD } }, [XMG]: { jobs: {}, answers: () => NO_LINE } });
  stage.facts.set(XMG, { names: ["build"], at: AT_FIVE });
  expect(await job(stage, "stop", "build")).toBe(64);
  expect(stage.complaints).toContain("build@agent@xmg19  as agent@xmg19 last answered, on 2026-12-29 at 17:05");
});

test("a machine whose own job cannot answer is not taken to hold none", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => ({ code: 1, err: "job: out of memory" }) } });
  expect(await job(stage, "log", "build")).toBe(69);
  expect(stage.complaints).toContain("agent@pc cannot say which jobs it holds (job: out of memory)");
});

test("once every machine has answered, a name none holds is no job", async () => {
  const stage = new Stage({ [PC]: { jobs: {} } });
  expect(await job(stage, "stop", "build")).toBe(64);
  expect(stage.complaints).toBe("job: no job 'build' on max@zephylux, agent@pc\n");
});

test("a silent machine holds up a job of a third for a second at most", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD } }, [XMG]: { jobs: {}, answers: () => new Promise(() => {}) } });
  expect(await job(stage, "probe", "build")).toBe(0);
  expect(stage.clock - AT_FIVE).toBe(1000);
});

test("a wait outlives lost lines, goes on for the same run, and ends as the job does", async () => {
  const lines = [DROPPED("pid=7 born=b 1 "), NO_LINE, NO_LINE, { code: 1, out: Buffer.from("pid=7 born=b 1 \ndone build  exit=3 ended=x secs=9\n-- log tail\nbye\n") }];
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => lines.shift() } });
  expect(await job(stage, "wait", "build@pc", "--stall", "60")).toBe(1);
  expect(stage.said).toBe("done build on agent@pc  exit=3 ended=x secs=9\n-- log tail\nbye\n");
  expect(stage.asked.map(([, , , run]) => run)).toEqual(["", "pid=7 born=b 1 ", "pid=7 born=b 1 ", "pid=7 born=b 1 "]);
  expect(stage.asked.at(-1)!.slice(-2)).toEqual(["--stall", "60"]);
  expect(stage.complaints.split("\n").slice(0, -1)).toEqual([expect.stringMatching(/^job: agent@pc is out of reach.*the wait for build goes on/), "job: agent@pc answers again"]);
});

test("a wait's deadline counts from its start, across lost lines and while the machine is away", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => NO_LINE } });
  expect(await job(stage, "wait", "build@pc", "--deadline", "20")).toBe(5);
  expect(stage.clock - AT_FIVE).toBe(20_000);
  expect(stage.said).toBe("deadline on agent@pc  not finished 20s into this wait, as far as is known: agent@pc is out of reach\n");
  const left = stage.asked.map((words) => Number(words.at(-1)));
  expect(left[0]).toBe(20);
  expect(left.at(-1)!).toBeLessThan(6);
});

test("a wait of a month is bound by no timer that has already run over", async () => {
  let within = 0;
  const stage = new Stage({ [PC]: { jobs: {}, answers: (_what, _args, how) => ((within = how.within!), { out: Buffer.from("r\ndone build  exit=0 ended=x secs=1\n") }) } });
  expect(await job(stage, "wait", "build@pc", "--deadline", "2592000")).toBe(0);
  expect(within).toBeLessThan(2 ** 31); // past which setTimeout fires at once
});

test("a wait for a job whose machine is away waits for the machine", async () => {
  let away = 2;
  const stage = new Stage({ [PC]: { jobs: {}, answers: (what) => (what === "job" || away-- > 0 ? NO_LINE : { out: Buffer.from("r\ndone build  exit=0 ended=x secs=1\n") }) } });
  stage.facts.set(PC, { names: ["build"], at: AT_FIVE });
  expect(await job(stage, "wait", "build")).toBe(0);
});

test("a stop whose line is lost midway says that its outcome is unknown", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => ({ code: null, err: "Timeout, server pc not responding." }) } });
  expect(await job(stage, "stop", "build@pc")).toBe(69);
  expect(stage.complaints).toContain("whether that stopped build is unknown");
});

test("the listing has every machine's jobs by their start, and says which machine is missing", async () => {
  const listed = (name: string, started: string) => ({ out: Buffer.from(JSON.stringify([{ job: name, started }])) });
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => listed("early", "2026-12-29T16:00:00+01:00") }, [XMG]: { jobs: {}, answers: () => NO_LINE } });
  stage.heard = () => answer(listed("late", "2026-12-29T15:30:00+00:00"));
  expect(await main(stage, { command: "running", machine: "", asked: "", args: ["--json"] })).toBe(0);
  expect(JSON.parse(stage.said).map((j: { job: string; machine: string }) => `${j.job} ${j.machine}`)).toEqual([`early ${PC}`, `late ${HERE}`]);
  expect(stage.complaints).toStartWith("job: agent@xmg19 is out of reach");
});

test("the listing in lines names each job's machine", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD } }, [XMG]: { jobs: {}, answers: () => NO_LINE } });
  expect(await main(stage, { command: "probe", machine: "", asked: "", args: [] })).toBe(0);
  expect(stage.said).toBe("build running on agent@pc  since 2026-12-29T17:00:00+01:00  log: half way\n");
  expect(stage.complaints).toStartWith("job: agent@xmg19 is out of reach");
});

test("a job that cannot be stopped is told of with its machine, its pane as reached from here", async () => {
  let said = "job: build is not running\n";
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => ({ code: 64, err: said }) } });
  await job(stage, "stop", "build@pc");
  said = "job: build wrote no status line 30s after TERM; `tmux attach -t job-build` shows what it is doing\n";
  await job(stage, "stop", "build@pc");
  expect(stage.complaints).toBe("job: agent@pc: build is not running\n" +
    "job: agent@pc: build wrote no status line 30s after TERM; `ssh -t agent@pc tmux attach -t job-build` shows what it is doing\n");
});

test("a run that no machine took is not remembered as one's job", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => NO_LINE } });
  for (const command of ["run", "call"]) {
    expect(await job(stage, command, "build", "--on", "pc", "--", "make")).toBe(69);
    expect(stage.known(PC)).toBeUndefined();
  }
});

const STARTED = "started build  pid=7  (tmux attach -t job-build)\n";
const STARTED_THERE = "started build on agent@pc  pid=7  (ssh -t agent@pc tmux attach -t job-build)\n";

test("a run on another machine names it, and promises nobody a message where no session asks", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => ({ out: Buffer.from(STARTED) }) } });
  expect(await job(stage, "run", "build", "--on", "pc", "--", "make")).toBe(0);
  expect(stage.asked).toEqual([[PC, "run", "the-session", "", "run", "build", "--", "make"]]);
  expect(stage.said).toBe(STARTED_THERE);
  expect(stage.known(PC)!.names).toEqual(["build"]);
});

test("a run on another machine tells it which session asks, and promises the message the machine does", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => (stage.did.push("asked"), { out: Buffer.from(`${STARTED}a message will say when it ends, go on\n`) }) } });
  stage.address = "address";
  await job(stage, "run", "build", "--on", "pc", "--", "make");
  expect(stage.asked).toEqual([[PC, "run", "the-session", "address", "run", "build", "--", "make"]]);
  expect(stage.did).toEqual(["claims agent@pc", "asked", "links agent@pc for build"]);
  expect(stage.said).toBe(`${STARTED_THERE}a message will say when it ends, go on\n`);
});

test("a machine whose mx sends no message promises none", async () => {
  const stage = new Stage({ [PC]: { jobs: {}, answers: () => ({ out: Buffer.from(STARTED) }) } });
  stage.address = "address";
  await job(stage, "run", "build", "--on", "pc", "--", "make");
  expect(stage.said).toStartWith(`${STARTED_THERE}no message will say when it ends, since the mx there cannot send one here yet: \`job wait build\``);
  expect(stage.did.at(-1)).toBe("links agent@pc for no job");
});

test("a run whose line was lost is waited for where it may have started, and not where the machine never answered", async () => {
  for (const [said, job_] of [[DROPPED(""), "build"], [{ ...DROPPED(""), reached: false }, "no job"]] as const) {
    const stage = new Stage({ [PC]: { jobs: {}, answers: () => said } });
    stage.address = "address";
    expect(await job(stage, "run", "build", "--on", "pc", "--", "make")).toBe(69);
    expect(stage.did).toEqual(["claims agent@pc", `links agent@pc for ${job_}`]);
  }
});

test("an end that is printed counts as shown, and a job that runs does not", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD, ended: { ...ENDED, probe: `ended done  ${ENDED.status}` } }, answers: (what) => (what === "run" ? { code: 1, err: `job: build failed at once  ${ENDED.status}\n-- log, last line: port taken\n` } : undefined) } });
  await job(stage, "probe", "build");
  expect(stage.did).toEqual([]);
  await job(stage, "probe", "ended");
  await job(stage, "run", "build", "--on", "pc", "--", "false");
  expect(stage.did).toEqual([`shown by out: ended done on agent@pc  ${ENDED.status}\n`, `shown by err: job: build failed at once on agent@pc  ${ENDED.status}\n-- log, last line: port taken`]);
});

test("--on takes one machine there is, this one among them", async () => {
  const stage = new Stage({ [PC]: { jobs: {} }, "agent-hl@pc": { jobs: {} } });
  expect(await job(stage, "run", "build", "--on", "pc", "--", "make")).toBe(64);
  expect(stage.complaints).toBe("job: pc is more than one machine: agent@pc, agent-hl@pc\n");
  expect(await job(stage, "run", "build", "--on", "moon", "--", "make")).toBe(64);
  expect(await job(stage, "run", "build", "--on", "zephylux", "--", "make")).toBe(0);
  expect(stage.ranHere).toEqual([["run", "build@max@zephylux", "--", "make"]]);
});

/** A machine whose `call`ed job is `held`, its wait ending with `code`. */
const calling = (held: Held, code: number, name = "build"): Machine => ({
  jobs: { [name]: held },
  answers: (what) => (what === "run" ? { out: Buffer.from("started build  pid=7  (tmux)\n") } : what === "wait" ? { code, out: Buffer.from("r\n") } : undefined),
});

test("a call on another machine gives the command's own output and exit, and forgets the job", async () => {
  const stage = new Stage({ [PC]: calling(ENDED, 1) });
  expect(await job(stage, "call", "build", "--on", "pc", "--", "make")).toBe(3);
  expect(stage.said).toBe("abc");
  expect(stage.machines[PC]!.jobs).toEqual({});
});

test("a call on another machine says what its command left running there", async () => {
  const stage = new Stage({ [PC]: calling({ ...ENDED, left: "1 process running, now ended: `sleep 60` (pid 7)" }, 1) });
  expect(await job(stage, "call", "build", "--on", "pc", "--", "make")).toBe(3);
  expect(stage.said).toBe("abc");
  expect(stage.complaints).toContain("job: build left 1 process running, now ended: `sleep 60` (pid 7)");
});

test("a call left running on another machine says what the start there said of leftovers", async () => {
  const stage = new Stage({ [PC]: calling({ probe: "", log: "a" }, 5) });
  const { answers } = stage.machines[PC]!;
  stage.machines[PC]!.answers = (what, args, how) => (what === "run" ? { out: Buffer.from("started build\n"), err: "job: nothing ends leftovers\n" } : answers!(what, args, how));
  expect(await job(stage, "call", "build", "--on", "pc", "--within", "2", "--", "make")).toBe(0);
  expect(stage.complaints).toBe("job: nothing ends leftovers on agent@pc\n");
});

test("the log of a job elsewhere names its file there, also below what its command left", async () => {
  const log = "build done on agent@pc  make\nexit=0 ended=x secs=9 left=1\n-- it left 1 process running\n-- log, last 1 of 3 lines; all of it: job log build all, or the file /s/build/log\nbye\n";
  const stage = new Stage({ [PC]: { jobs: { build: { probe: "build  done" } }, answers: (what, args) => (what === "job" && args[0] === "log" ? { out: Buffer.from(log) } : undefined) } });
  expect(await job(stage, "log", "build@pc", "1")).toBe(0);
  expect(stage.said).toContain("job log build@pc all, or the file agent@pc:/s/build/log\n");
});

test("a call's output past 10000 characters is a file here", async () => {
  const stage = new Stage({ [PC]: calling({ ...ENDED, log: "é".repeat(10_001) }, 1) });
  expect(await job(stage, "call", "build", "--on", "pc", "--", "make")).toBe(3);
  expect(stage.said).toBe("exit 3, 1 line and 10001 characters of output, the whole of it in /outputs/build\n");
  expect(stage.kept!.toString()).toBe("é".repeat(10_001));
});

test("the end of another job in a call's output counts as shown", async () => {
  const other = `lint done on agent@ci  ${ENDED.status}\n`;
  const stage = new Stage({ [PC]: calling({ ...ENDED, log: other }, 1) });
  await job(stage, "call", "build", "--on", "pc", "--", "job", "wait", "lint");
  expect(stage.did).toEqual([`shown by out: ${other}`]);
});

test("a call still running past its window is left running, as is one that asks in its pane", async () => {
  const stage = new Stage({ [PC]: calling({ probe: "", log: "a" }, 5) });
  expect(await job(stage, "call", "build", "--on", "pc", "--within", "2", "--", "make")).toBe(0);
  expect(stage.said).toStartWith("a\njob build on agent@pc is still running after 2s: `job wait build` waits for its end");
  expect(stage.said).toEndWith("ends it\n");
  for (const [code, promise] of [[0, "a message will say when it ends"], [64, "no message will say when it ends, since the mx there cannot send one here yet"]] as const) {
    const { answers } = calling({ probe: "" }, 5);
    stage.machines[PC] = { jobs: { build: { probe: "", log: "a" } }, answers: (what, args, how) => (what === "tell" ? { code } : answers!(what, args, how)) };
    [stage.address, stage.did] = ["address", []];
    await job(stage, "call", "build", "--on", "pc", "--within", "2", "--", "make");
    expect(stage.said).toEndWith(`ends it, and ${promise}\n`);
    expect(stage.did).toEqual(["claims agent@pc", `links agent@pc for ${code ? "no job" : "build"}`]);
  }
  stage.address = "";
  stage.machines[PC] = calling({ probe: "", asks: "typed" }, 5);
  stage.said = "";
  await job(stage, "call", "build", "--on", "pc", "--", "sudo make");
  expect(stage.said).toStartWith("job build on agent@pc waits for input in its pane, which `ssh -t agent@pc tmux attach -t job-build` reaches");
  stage.machines[PC] = calling({ probe: "", asks: "typed" }, 5, "build.x");
  stage.said = "";
  await job(stage, "call", "build.x", "--on", "pc", "--", "sudo make");
  expect(stage.said).toContain("`ssh -t agent@pc tmux attach -t job-build.x:` reaches");
  stage.machines[PC] = calling({ probe: "", asks: "touch", log: "a\n" }, 5);
  stage.said = "";
  await job(stage, "call", "build", "--on", "pc", "--", "sudo make");
  expect(stage.said).toStartWith("a\njob build on agent@pc waits for a touch of the user's security key: ");
});

test("an interrupted call stops its command and leaves the job, as one of this machine does", async () => {
  const stage = new Stage({ [PC]: { ...calling(ENDED, 1), answers: (what, args) => {
    if (what === "wait") return stage.stop().then(() => ({ code: 1, out: Buffer.from("r\n") }));
    return args[0] === "stop" ? {} : { out: Buffer.from("started build  pid=7  (tmux)\n") };
  } } });
  expect(await job(stage, "call", "build", "--on", "pc", "--", "make")).toBe(130);
  expect(stage.asked).toContainEqual([PC, "job", "stop", "build"]);
  expect(stage.machines[PC]!.jobs).toHaveProperty("build");
});

test("a call whose job is removed there says so, and promises no output", async () => {
  const held = calling({ probe: "" }, 4);
  const stage = new Stage({ [PC]: { jobs: {}, answers: (what, args, how) => (what === "read" ? { code: 1 } : held.answers!(what, args, how)) } });
  expect(await job(stage, "call", "build", "--on", "pc", "--", "make")).toBe(4);
  expect(stage.complaints).toBe("job: agent@pc: build was removed before this call saw its end\n");
});

test("a call whose output was lost on the way keeps the job", async () => {
  const held = calling(ENDED, 1);
  const stage = new Stage({ [PC]: { ...held, answers: (what, args, how) => (what === "read" ? NO_LINE : held.answers!(what, args, how)) } });
  expect(await job(stage, "call", "build", "--on", "pc", "--", "make")).toBe(69);
  expect(stage.complaints).toContain("`job log build@agent@pc` shows its output once it is back");
  expect(stage.machines[PC]!.jobs).toHaveProperty("build");
});

test("the machines asked anew behind a command are those it names, as far as they are still listed", async () => {
  const stage = new Stage({ [PC]: { jobs: { build: BUILD } }, [XMG]: { jobs: {} } });
  stage.facts.set(PC, { names: ["old"], at: 0 });
  expect(await main(stage, { command: "again", machine: "", asked: "", args: [PC, "agent@gone"] })).toBe(0);
  expect(stage.asked).toEqual([[PC, "job", "probe"]]);
  expect(stage.known(PC)).toEqual({ names: ["build"], at: AT_FIVE });
});
