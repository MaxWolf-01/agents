// Full-path check: a real pi TUI, set up by `install pi` in a home of its own, in a tmux server of the check's own, against
// a stand-in for the Anthropic endpoint whose model runs the shell calls a prompt names. Each check has its own pi, and all
// run at once, since a call left running takes job's 30 s window. Run: make test-full-path TESTS=mx/adapters/pi/job.full.ts
import { afterAll, expect, test } from "bun:test";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { type Request, standInAnthropic, standInModels, textOf } from "../../../hypervisor/extension/tests/stand-in-anthropic.ts";

const REPO = path.resolve(import.meta.dirname, "../../..");
const PI = path.join(REPO, "hypervisor/extension/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js");
const AWAIT_LINE = readFileSync(path.join(REPO, "base-harness/AGENTS.md"), "utf8").split("\n").find((line) => line.startsWith("A shell call still running after 30 s"))!;
const ENDED = /Job (\S+) ended with exit 0 after/;

const dir = realpathSync(mkdtempSync(path.join(tmpdir(), "pi-job-")));
// Nothing of the session that runs this check, which may be a spawned one, is in what it starts.
const CLEAN = { PATH: process.env.PATH!, LANG: "C.UTF-8" };
const tmux = (...args: string[]) => execFileSync("tmux", ["-L", path.basename(dir), ...args], { encoding: "utf8", env: CLEAN });
const closing: (() => Promise<void>)[] = [];
afterAll(async () => {
  tmux("kill-server");
  await Promise.all(closing.map((close) => close()));
  rmSync(dir, { recursive: true, force: true });
});
// Holds the server open while a check ends its pi's session.
tmux("-f", "/dev/null", "new-session", "-d", "-s", "server", "sleep", "infinity");

const userText = (m: Request["messages"][number]) => (m.role === "user" ? textOf(m, false) : "");
const calls = (messages: Request["messages"]) => messages.filter((m) => m.role === "assistant" && Array.isArray(m.content) && m.content.some((b) => b.type === "tool_use")).length;
const last = (request: Request) => request.messages.at(-1)!;

/** A pi in a home `install pi` set up, whose model makes the calls of `planned` one after another on the prompt `go`, each with `timeout`. */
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

  static async of(name: string, planned: string[], timeout?: number): Promise<Pi> {
    const pi = new Pi(name);
    const github = path.join(pi.home, "repos/github/MaxWolf-01");
    for (const made of [github, pi.work]) mkdirSync(made, { recursive: true });
    symlinkSync(REPO, path.join(github, "agents"));
    execFileSync(path.join(REPO, "mx/adapters/install"), ["pi"], { env: pi.env(), stdio: "pipe" });
    const anthropic = await standInAnthropic((request) => {
      if (ENDED.test(userText(last(request)))) return { text: "noted" };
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
    const uv = (what: string) => execFileSync("uv", [what, "dir"], { encoding: "utf8" }).trim();
    return {
      ...CLEAN, HOME: this.home, PI_OFFLINE: "1",
      UV_CACHE_DIR: process.env.UV_CACHE_DIR ?? uv("cache"), UV_PYTHON_INSTALL_DIR: process.env.UV_PYTHON_INSTALL_DIR ?? uv("python"),
    };
  }

  /** Starts it in a tmux session of its own, and returns once its editor is drawn. */
  async start(args: string[] = [], more: Record<string, string> = {}): Promise<void> {
    const vars = Object.entries({ ...this.env(), ...more }).flatMap(([k, v]) => ["-e", `${k}=${v}`]);
    this.pane = tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", `${this.name}${args.length}`, "-x", "150", "-y", "40", "-c", this.work, ...vars,
      "node", PI, "--model", "stand-in/claude-opus-5-5", ...args).trim();
    await this.until("its editor", () => this.editor() !== undefined, 30_000);
  }

  screen = () => tmux("capture-pane", "-p", "-t", this.pane);

  shown(): string {
    try {
      return this.screen();
    } catch {
      return "(it is closed)";
    }
  }

  /** The text between the last two rules on the screen, undefined while none are drawn. */
  editor(): string | undefined {
    const lines = this.screen().trimEnd().split("\n");
    const rules = lines.flatMap((line, i) => (line.startsWith("─") ? [i] : []));
    return rules.length < 2 ? undefined : lines.slice(rules.at(-2)! + 1, rules.at(-1)).join("\n").trim();
  }

  async until(what: string, check: () => boolean, within: number) {
    for (const end = Date.now() + within; !check(); await sleep(100)) {
      if (Date.now() > end) throw new Error(`${this.name}: ${what} not within ${within} ms; the pane reads:\n${this.shown()}`);
    }
  }

  async type(text: string) {
    await this.until("an empty editor", () => this.editor() === "", 10_000);
    tmux("send-keys", "-t", this.pane, "-l", text);
    await this.until("the text typed", () => this.editor() === text, 5000);
    tmux("send-keys", "-t", this.pane, "Enter");
  }

  told = () => this.requests.find((r) => ENDED.test(userText(last(r))));

  /** The request that first carries the end of `job`. */
  async hears(job: string, within = 20_000): Promise<Request> {
    await this.until(`the end of ${job}`, () => this.told() !== undefined, within);
    expect(ENDED.exec(userText(last(this.told()!)))![1]).toBe(job);
    return this.told()!;
  }

  /** The job a call's result says is still running. */
  async leavesRunning(): Promise<string> {
    const named = () => this.requests.map((r) => /job (\S+) is still running after 30s: .*a message will say when it ends/.exec(textOf(last(r)))?.[1]).find(Boolean);
    await this.until("a call left running", () => named() !== undefined, 60_000);
    return named()!;
  }

  /** The same, once the turn that made the call is over. */
  async leavesRunningAndRests(): Promise<string> {
    const job = await this.leavesRunning();
    await this.until("the end of the turn", () => !this.screen().split("\n").some((line) => line.startsWith("─") && line.includes("Working")), 10_000);
    return job;
  }

  ended(job: string): boolean {
    try {
      return readFileSync(path.join(this.home, ".local/state/jobs", job, "status"), "utf8").startsWith("exit=");
    } catch {
      return false;
    }
  }

  /** Lets the job end while `inTheWay` stands in the editor's place, and holds that nothing was typed there. */
  async holdsBack(job: string, inTheWay: string | undefined) {
    writeFileSync(path.join(this.work, "end"), "");
    await this.until("the job's end", () => this.ended(job), 10_000);
    await this.until("a message waiting on the pane", () => tmux("display-message", "-p", "-t", this.pane, "#{pane_pipe}").trim() === "1", 20_000);
    await sleep(1000); // an absence: what is typed without a wait is typed at once
    expect(this.editor()).toBe(inTheWay);
    expect(this.told()).toBeUndefined();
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
  await pi.until("the call's result", () => pi.requests.length > 1, 20_000);
  expect(textOf(last(pi.requests[1]!)).replaceAll("\\n", "\n")).toMatch(new RegExp(`hi\n${plugin}/bin/job\n+Command exited with code 3`));
  expect(JSON.stringify(pi.requests[0]!.system)).toContain(JSON.stringify(AWAIT_LINE).slice(1, -1));
}, 120_000);

test.concurrent("a pi started from a Claude Code session is the one its calls name, and a pane of a tmux server they start names none", async () => {
  const asks = `tmux -L own-$PPID new-session -d "PATH=$PATH session-message address > pane 2> why; echo exit \\$? >> pane; touch asked"`;
  const pi = await Pi.of("named", [`${asks}; until [ -e asked ]; do sleep 0.2; done; session-message address; echo in the pane:; cat pane why`]);
  await pi.start([], { CLAUDE_CODE_SESSION_ID: "s-outer", CLAUDE_PID: String(process.pid) });
  await pi.type("go");
  await pi.until("the call's result", () => pi.requests.length > 1, 20_000);
  const running = readdirSync(path.join(pi.home, ".local/state/mx/pi-running"));
  const said = textOf(last(pi.requests[1]!)).replaceAll("\\n", "\n").replaceAll('\\"', '"');
  expect(said).toContain(`{"base": "pi", "unattended": false, "pid": ${parseInt(running[0]!)},`);
  expect(said).toContain("in the pane:\nexit 0");
}, 120_000);

test.concurrent("Escape and a call's timeout end the command it runs", async () => {
  const runs = "touch began; trap 'touch ended' EXIT; while :; do sleep 0.1; done";
  for (const [name, timeout, said] of [["escaped", undefined, "Command aborted"], ["timed-out", 3, "Command timed out after 3 seconds"]] as const) {
    const pi = await Pi.of(name, [runs], timeout);
    await pi.start();
    await pi.type("go");
    await pi.until("the command", () => existsSync(path.join(pi.work, "began")), 20_000);
    if (!timeout) tmux("send-keys", "-t", pi.pane, "Escape");
    await pi.until("the call's end", () => pi.screen().includes(said), 10_000);
    await pi.until("the command's end", () => existsSync(path.join(pi.work, "ended")), 10_000);
  }
}, 120_000);

test.concurrent("a job's end reaches the session mid-turn, before the turn's answer", async () => {
  const pi = await Pi.of("mid-turn", [ON_WORD, "touch end; sleep 12"]);
  await pi.start();
  await pi.type("go");
  const request = await pi.hears(await pi.leavesRunning(), 40_000);
  expect(calls(request.messages)).toBe(2);
  expect(request.messages.filter((m) => m.role === "assistant").length).toBe(2);
}, 120_000);

test.concurrent("a job's end wakes an idle session, held back while its editor holds a draft and told alone once it is empty", async () => {
  const pi = await Pi.of("idle", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  tmux("send-keys", "-t", pi.pane, "-l", "half typed");
  await pi.until("the draft", () => pi.editor() === "half typed", 5000);
  await pi.holdsBack(job, "half typed");
  tmux("send-keys", "-t", pi.pane, "C-u");
  expect(userText(last(await pi.hears(job)))).toStartWith(`Job ${job} ended with exit 0 after`);
}, 120_000);

test.concurrent("an open dialog of pi's holds a job's end back until it closes", async () => {
  const pi = await Pi.of("dialog", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  await pi.type("/settings");
  await pi.until("the settings", () => pi.screen().includes("to cancel"), 10_000);
  await pi.holdsBack(job, pi.editor());
  tmux("send-keys", "-t", pi.pane, "Escape");
  await pi.hears(job);
}, 120_000);

test.concurrent("a job's end reaches the session pi's /new started in the same process", async () => {
  const pi = await Pi.of("new", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  await pi.type("/new");
  await pi.until("the new session", () => !pi.screen().includes("done"), 10_000);
  writeFileSync(path.join(pi.work, "end"), "");
  expect((await pi.hears(job)).messages.length).toBe(1);
}, 120_000);

test.concurrent("a job that ended while its session was closed reaches it once it is resumed in another pane", async () => {
  const pi = await Pi.of("resumed", [ON_WORD]);
  await pi.start();
  await pi.type("go");
  const job = await pi.leavesRunningAndRests();
  const running = path.join(pi.home, ".local/state/mx/pi-running");
  const [entry] = readdirSync(running);
  const { session } = JSON.parse(readFileSync(path.join(running, entry!), "utf8"));
  tmux("kill-session", "-t", "=resumed0");
  await pi.until("the end of the closed pi", () => !existsSync(`/proc/${parseInt(entry!)}`), 10_000);
  writeFileSync(path.join(pi.work, "end"), "");
  await pi.until("the job's end", () => pi.ended(job), 10_000);
  await pi.start(["--session", session]);
  expect((await pi.hears(job)).messages.some((m) => userText(m).trim() === "go")).toBe(true);
  expect(readdirSync(running)).not.toContain(entry);
}, 120_000);

test.concurrent("a pi without a terminal waits for its call's end, however long it runs, and is promised no message", async () => {
  const pi = await Pi.of("print", ["sleep 32; echo spawned-done"]);
  const own = { ...pi.env(), TMUX: `${tmux("display-message", "-p", "#{socket_path}").trim()},0,0`, TMUX_PANE: "" };
  // pi -p reads a piped stdin as more of its prompt, and waits for it to close
  const [code] = await once(spawn("node", [PI, "--model", "stand-in/claude-opus-5-5", "-p", "go"], { cwd: pi.work, env: own, stdio: "ignore", timeout: 90_000 }), "exit");
  expect(code).toBe(0);
  const result = textOf(last(pi.requests[1]!));
  expect(result).toContain("spawned-done");
  expect(result).not.toContain("still running");
}, 120_000);
