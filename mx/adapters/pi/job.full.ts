// Full-path check: a real pi TUI, set up by `install pi` in a home of its own, in a tmux server of the check's own, against
// a stand-in for the Anthropic endpoint whose model runs the shell calls a prompt names. Each check has its own pi, and all
// run at once, since a call left running takes job's 30 s window. Run: make test-full-path TESTS=mx/adapters/pi/job.full.ts
import { afterAll, expect, test } from "bun:test";
import { Glob } from "bun";
import { execFile, execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";
import { type Reply, type Request, standInAnthropic, standInModels, textOf } from "../../../hypervisor/extension/tests/stand-in-anthropic.ts";

const REPO = path.resolve(import.meta.dirname, "../../..");
const PI = path.join(REPO, "hypervisor/extension/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");
const AWAIT_LINE = readFileSync(path.join(REPO, "base-harness/AGENTS.md"), "utf8").split("\n").find((line) => line.startsWith("A shell call still running after 30 s"))!;
/** Milliseconds a wait lasts for what never comes: far past what a pi takes beside other test runs. */
const PATIENCE = 120_000;
const ENDED = /Job (\S+) ended with exit 0 after/;

const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "pi-job-")));
// Nothing of the session that runs this check, which may be a spawned one, is in what it starts.
const CLEAN = { PATH: process.env.PATH!, LANG: "C.UTF-8" };
// The model answers from this process, which a call that blocks it would keep from answering the other pis: on a busy machine for minutes.
const ran = promisify(execFile);
const tmux = async (...args: string[]) => (await ran("tmux", ["-L", path.basename(dir), ...args], { env: CLEAN })).stdout;
const uv = (what: string) => execFileSync("uv", [what, "dir"], { encoding: "utf8" }).trim();
const UV = { UV_CACHE_DIR: process.env.UV_CACHE_DIR ?? uv("cache"), UV_PYTHON_INSTALL_DIR: process.env.UV_PYTHON_INSTALL_DIR ?? uv("python") };
const closing: (() => Promise<void>)[] = [];
afterAll(async () => {
  await tmux("kill-server");
  await Promise.all(closing.map((close) => close()));
  rmSync(dir, { recursive: true, force: true });
});
// Holds the server open while a check ends its pi's session.
await tmux("-f", "/dev/null", "new-session", "-d", "-s", "server", "sleep", "infinity");

const userText = (m: Request["messages"][number]) => (m.role === "user" ? textOf(m, false) : "");
const calls = (messages: Request["messages"]) => messages.filter((m) => m.role === "assistant" && Array.isArray(m.content) && m.content.some((b) => b.type === "tool_use")).length;
const last = (request: Request) => request.messages.at(-1)!;
/** Each job a request says the end of, once for each time it does. */
const told = (request: Request) => request.messages.flatMap((m) => [...userText(m).matchAll(new RegExp(ENDED, "g"))].map((match) => match[1]!));

/** A pi in a home `install pi` set up, whose model makes the calls of `planned` one after another on the prompt `go`, each with `timeout`, and gives a job's end the `answer`. */
class Pi {
  requests: Request[] = [];
  pane = "";
  readonly home: string;
  readonly work: string;
  readonly name: string;
  private constructor(name: string) {
    this.name = name;
    [this.home, this.work] = [path.join(dir, name, "home"), path.join(dir, name, "work")];
  }

  static async of(name: string, planned: string[], timeout?: number, answer: Reply = { text: "noted" }): Promise<Pi> {
    const pi = new Pi(name);
    const github = path.join(pi.home, "repos/github/MaxWolf-01");
    for (const made of [github, pi.work]) mkdirSync(made, { recursive: true });
    symlinkSync(REPO, path.join(github, "agents"));
    await ran(path.join(REPO, "mx/adapters/install"), ["pi"], { env: pi.env() });
    const anthropic = await standInAnthropic((request) => {
      if (ENDED.test(userText(last(request)))) return answer;
      const made = calls(request.messages.slice(request.messages.findLastIndex((m) => userText(m).trim() === "go")));
      return made < planned.length ? { tool: "bash", input: { command: planned[made]!, timeout } } : { text: "done" };
    });
    closing.push(anthropic.close);
    pi.requests = anthropic.requests;
    standInModels(path.join(pi.home, ".pi/agent"), anthropic.url);
    writeFileSync(path.join(pi.home, ".pi/agent/settings.json"), JSON.stringify({ quietStartup: true }));
    return pi;
  }

  env(): Record<string, string> {
    return { ...CLEAN, ...UV, HOME: this.home, PI_OFFLINE: "1" };
  }

  /** Starts it in a tmux session of its own, and returns once its editor is drawn. */
  async start(args: string[] = [], more: Record<string, string> = {}): Promise<void> {
    const vars = Object.entries({ ...this.env(), ...more }).flatMap(([k, v]) => ["-e", `${k}=${v}`]);
    this.pane = (await tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", `${this.name}${args.length}`, "-x", "150", "-y", "40", "-c", this.work, ...vars,
      "node", PI, "--model", "stand-in/claude-opus-5-5", ...args)).trim();
    await this.until("its editor", async () => (await this.editor()) !== undefined);
  }

  screen = () => tmux("capture-pane", "-p", "-t", this.pane);

  async shown(): Promise<string> {
    try {
      return await this.screen();
    } catch {
      return "(it is closed)";
    }
  }

  /** The text between the last two rules on the screen, undefined while none are drawn. */
  async editor(): Promise<string | undefined> {
    const lines = (await this.screen()).trimEnd().split("\n");
    const rules = lines.flatMap((line, i) => (line.startsWith("─") ? [i] : []));
    return rules.length < 2 ? undefined : lines.slice(rules.at(-2)! + 1, rules.at(-1)).join("\n").trim();
  }

  async until(what: string, check: () => boolean | Promise<boolean>) {
    for (const end = Date.now() + PATIENCE; !(await check()); await sleep(100)) {
      if (Date.now() > end) throw new Error(`${this.name}: ${what} not within ${PATIENCE} ms; the pane reads:\n${await this.shown()}`);
    }
  }

  async type(text: string) {
    await this.until("an empty editor", async () => (await this.editor()) === "");
    await tmux("send-keys", "-t", this.pane, "-l", text);
    await this.until("the text typed", async () => (await this.editor()) === text);
    await tmux("send-keys", "-t", this.pane, "Enter");
  }

  toldIn = () => this.requests.find((r) => ENDED.test(userText(last(r))));

  /** The request that first carries the end of `job`. */
  async hears(job: string): Promise<Request> {
    await this.until(`the end of ${job}`, () => this.toldIn() !== undefined);
    expect(ENDED.exec(userText(last(this.toldIn()!)))![1]).toBe(job);
    return this.toldIn()!;
  }

  /** The job a call's result says is still running. */
  async leavesRunning(): Promise<string> {
    const named = () => this.requests.map((r) => /job (\S+) is still running after 30s: /.exec(textOf(last(r)))?.[1]).find(Boolean);
    await this.until("a call left running", () => named() !== undefined);
    return named()!;
  }

  /** The same, once the turn that made the call is over. */
  async leavesRunningAndRests(): Promise<string> {
    const job = await this.leavesRunning();
    await this.until("the end of the turn", async () => !(await this.screen()).split("\n").some((line) => line.startsWith("─") && line.includes("Working")));
    return job;
  }

  /** Lets the job end, and returns the request that first carries it. */
  async endsAndTells(job: string): Promise<Request> {
    writeFileSync(path.join(this.work, "end"), "");
    return this.hears(job);
  }

  /** The id of the one session it has kept. */
  session(): string {
    const [file, ...more] = [...new Glob("**/*.jsonl").scanSync(path.join(this.home, ".pi/agent/sessions"))];
    expect(more).toEqual([]);
    return /_([^_]+)\.jsonl$/.exec(file!)![1]!;
  }

  pid = async () => Number(await tmux("display-message", "-p", "-t", this.pane, "#{pane_pid}"));

  inbox(): string[] {
    const at = path.join(this.home, ".local/state/mx/mail");
    if (!existsSync(at)) return [];
    return [...new Glob("*/*.json").scanSync(at)].sort();
  }
}

/** Runs until the check puts a file `end` in the session's directory. */
const ON_WORD = "until [ -e end ]; do sleep 0.2; done";

test.concurrent("a call that ends in its window returns its output and exit code, and pi has the await line, with mx/ alone where the marketplace puts it", async () => {
  const pi = await Pi.of("quick", ["echo hi; command -v job; exit 3"]);
  const plugin = path.join(dir, "marketplace/mx");
  cpSync(path.join(REPO, "mx"), plugin, { recursive: true, filter: (from) => !/node_modules|__pycache__|\.hypothesis/.test(from) });
  rmSync(path.join(pi.home, ".pi/agent/extensions/mx-job.ts"));
  symlinkSync(path.join(plugin, "adapters/pi/job.ts"), path.join(pi.home, ".pi/agent/extensions/mx-job.ts"));
  await pi.start();
  await pi.type("go");
  await pi.until("the call's result", () => pi.requests.length > 1);
  expect(textOf(last(pi.requests[1]!)).replaceAll("\\n", "\n")).toMatch(new RegExp(`hi\n${plugin}/bin/job\n+Command exited with code 3`));
  expect(JSON.stringify(pi.requests[0]!.system)).toContain(JSON.stringify(AWAIT_LINE).slice(1, -1));
}, 3 * PATIENCE);

test.concurrent("a pi started from a Claude Code session is the one its calls name, and a pane of a tmux server they start names none", async () => {
  const asks = `tmux -L own-$PPID new-session -d "PATH=$PATH session-message address > pane 2> why; echo exit \\$? >> pane; touch asked"`;
  const pi = await Pi.of("named", [`${asks}; until [ -e asked ]; do sleep 0.2; done; session-message address; echo in the pane:; cat pane why`]);
  await pi.start([], { CLAUDE_CODE_SESSION_ID: "s-outer", CLAUDE_PID: String(process.pid) });
  await pi.type("go");
  await pi.until("the call's result", () => pi.requests.length > 1);
  const said = textOf(last(pi.requests[1]!)).replaceAll("\\n", "\n").replaceAll('\\"', '"');
  expect(said).toContain(`{"base": "pi", "unattended": false, "pid": ${await pi.pid()},`);
  expect(said).toContain("in the pane:\nexit 0");
}, 3 * PATIENCE);

test.concurrent("Escape and a call's timeout end the command it runs", async () => {
  const runs = "touch began; trap 'touch ended' EXIT; while :; do sleep 0.1; done";
  for (const [name, timeout, said] of [["escaped", undefined, "Command aborted"], ["timed-out", 3, "Command timed out after 3 seconds"]] as const) {
    const pi = await Pi.of(name, [runs], timeout);
    await pi.start();
    await pi.type("go");
    await pi.until("the command", () => existsSync(path.join(pi.work, "began")));
    if (!timeout) await tmux("send-keys", "-t", pi.pane, "Escape");
    await pi.until("the call's end", async () => (await pi.screen()).includes(said));
    await pi.until("the command's end", () => existsSync(path.join(pi.work, "ended")));
  }
}, 3 * PATIENCE);

test.concurrent("a job's end reaches the session mid-turn, before the turn's answer", async () => {
  const pi = await Pi.of("mid-turn", [ON_WORD, "touch end; until ls ~/.local/state/mx/mail/*/*.json >/dev/null 2>&1; do sleep 0.2; done"]);
  await pi.start();
  await pi.type("go");
  const request = await pi.hears(await pi.leavesRunning());
  expect(calls(request.messages)).toBe(2);
  expect(request.messages.filter((m) => m.role === "assistant").length).toBe(2);
}, 3 * PATIENCE);

test.concurrent("a job's end wakes an idle session at once, and leaves the draft in its editor as it was", async () => {
  const pi = await Pi.of("idle", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  await tmux("send-keys", "-t", pi.pane, "-l", "half typed");
  await pi.until("the draft", async () => (await pi.editor()) === "half typed");
  expect(userText(last(await pi.endsAndTells(job)))).toStartWith(`Job ${job} ended with exit 0 after`);
  await pi.until("the answer", async () => (await pi.screen()).includes("noted"));
  expect(await pi.editor()).toBe("half typed");
  expect(pi.inbox()).toEqual([]);
}, 3 * PATIENCE);

test.concurrent("a job's end reaches the session behind an open dialog of pi's, which stays open", async () => {
  const pi = await Pi.of("dialog", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  await pi.type("/settings");
  await pi.until("the settings", async () => (await pi.screen()).includes("to cancel"));
  await pi.endsAndTells(job);
  expect(await pi.screen()).toContain("to cancel");
}, 3 * PATIENCE);

test.concurrent("a job's end that came in a turn Escape ends starts no other, and is there at the next prompt", async () => {
  const pi = await Pi.of("cut-short", [ON_WORD, "touch end; sleep 60"]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunning();
  await pi.until("its message", () => pi.inbox().length === 1);
  const asked = pi.requests.length;
  await tmux("send-keys", "-t", pi.pane, "Escape");
  await pi.until("the message on the screen", async () => ENDED.test(await pi.screen()));
  await pi.type("what now");
  await pi.until("the next request", () => pi.requests.length > asked);
  const next = pi.requests[asked]!;
  expect(userText(last(next))).toContain("what now");
  expect(told(next)).toEqual([job]);
}, 3 * PATIENCE);

test.concurrent("a job's end reaches the session pi's /new started in the same process", async () => {
  const pi = await Pi.of("new", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  await pi.type("/new");
  await pi.until("the new session", async () => !(await pi.screen()).includes("done"));
  expect((await pi.endsAndTells(job)).messages.length).toBe(1);
}, 3 * PATIENCE);

test.concurrent("a job's end that a /new session answers with a command waits for the session before no more", async () => {
  const pi = await Pi.of("new-at-work", [ON_WORD], undefined, { tool: "bash", input: { command: "touch answering; sleep 20" } });
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  await pi.type("/new");
  await pi.until("the new session", async () => !(await pi.screen()).includes("done"));
  await pi.endsAndTells(job);
  await pi.until("the command", () => existsSync(path.join(pi.work, "answering")));
  expect(pi.inbox()).toEqual([]);
}, 3 * PATIENCE);

test.concurrent("a job that ended while its session was closed reaches it once it is resumed outside tmux, as does the prompt it is resumed with", async () => {
  const pi = await Pi.of("resumed", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const [job, session, pid] = [await pi.leavesRunningAndRests(), pi.session(), await pi.pid()];
  await tmux("kill-session", "-t", "=resumed0");
  await pi.until("the end of the closed pi", () => !existsSync(`/proc/${pid}`));
  writeFileSync(path.join(pi.work, "end"), "");
  await pi.until("the job's message", () => pi.inbox().length === 1);
  const waits = JSON.parse(readFileSync(path.join(pi.home, ".local/state/mx/mail", pi.inbox()[0]!), "utf8"));
  expect([waits.from, waits.subject, waits.wake]).toEqual([`job ${job}`, `Job ${job} ended with exit 0`, true]);
  const resumed = spawn("python3", ["-c", "import pty, sys; pty.spawn(sys.argv[1:])", "node", PI, "--model", "stand-in/claude-opus-5-5", "--session", session, "hello again"],
    { cwd: pi.work, env: { ...pi.env(), TERM: "xterm-256color" }, stdio: ["pipe", "ignore", "ignore"] });
  try {
    await pi.until(`the end of ${job}`, () => pi.requests.some((r) => told(r).includes(job)));
    const request = pi.requests.find((r) => told(r).includes(job))!;
    expect(request.messages.map(userText).map((text) => text.trim()).filter((text) => ["go", "hello again"].includes(text))).toEqual(["go", "hello again"]);
  } finally {
    resumed.kill("SIGKILL");
  }
}, 3 * PATIENCE);

test.concurrent("the prompt a session is resumed with is answered though a job's end came before it", async () => {
  const pi = await Pi.of("overtaken", [], undefined, { text: "noted", delay: 5000 });
  await pi.start();
  await pi.type("go");
  await pi.until("the answer", async () => (await pi.screen()).includes("done"));
  const [session, pid] = [pi.session(), await pi.pid()];
  await tmux("kill-session", "-t", "=overtaken0");
  await pi.until("the end of the closed pi", () => !existsSync(`/proc/${pid}`));
  const mailDir = path.join(pi.home, ".local/state/mx/mail", session);
  mkdirSync(mailDir, { recursive: true });
  writeFileSync(path.join(mailDir, "about-job%3A1.json"), JSON.stringify({ id: "1", about: "job:1", from: "job build", subject: "Job build ended with exit 0", body: "Job build ended with exit 0 after 1 s", at: Date.now() / 1000, wake: true }));
  // pi asks the extensions of its command line about a prompt first, so the message's turn has begun when mx's is asked.
  const slow = path.join(pi.work, "slow.ts");
  writeFileSync(slow, `export default (pi) => pi.on("input", () => new Promise((resolve) => setTimeout(resolve, 3000)));`);
  await pi.start(["--session", session, "-e", slow, "hello again"]);
  await pi.until("the prompt", () => pi.requests.some((r) => userText(last(r)).trim() === "hello again"));
  const req = pi.requests.find((r) => userText(last(r)).trim() === "hello again")!;
  expect(told(req)).toEqual(["build"]);
}, 3 * PATIENCE);

test.concurrent("a pi killed as it answers a job's end does not hear of it again when it is resumed", async () => {
  const pi = await Pi.of("killed", [ON_WORD], undefined, { text: "noted", delay: PATIENCE });
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  const session = pi.session();
  await pi.endsAndTells(job);
  expect(pi.inbox().length).toBe(1); // taken, and not removed yet
  process.kill(await pi.pid(), "SIGKILL");
  await pi.start(["--session", session]);
  await pi.until("the file's removal", () => pi.inbox().length === 0);
  const asked = pi.requests.length;
  await pi.type("what now");
  await pi.until("the next request", () => pi.requests.length > asked);
  expect(told(pi.requests[asked]!)).toEqual([job]);
}, 3 * PATIENCE);

test.concurrent("a pi without a terminal waits for its call's end, however long it runs, and is promised no message", async () => {
  const pi = await Pi.of("print", ["sleep 32; echo spawned-done"]);
  const own = { ...pi.env(), TMUX: `${(await tmux("display-message", "-p", "#{socket_path}")).trim()},0,0`, TMUX_PANE: "" };
  // pi -p reads a piped stdin as more of its prompt, and waits for it to close
  const [code] = await once(spawn("node", [PI, "--model", "stand-in/claude-opus-5-5", "-p", "go"], { cwd: pi.work, env: own, stdio: "ignore", timeout: 2 * PATIENCE }), "exit");
  expect(code).toBe(0);
  const result = textOf(last(pi.requests[1]!));
  expect(result).toContain("spawned-done");
  expect(result).not.toContain("still running");
}, 3 * PATIENCE);
