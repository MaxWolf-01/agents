// The line a bash call of pi's runs, read back by a small reader of single-quoted shell words; `job.full.ts` has the real
// pi, bash and job. Run: make test TESTS=mx/adapters/pi/job.test.ts
import { expect, test } from "bun:test";
import fc from "fast-check";
import { underJob } from "./job.ts";

const call = (command: string, env: NodeJS.ProcessEnv = {}) => ({ command, cwd: "/w", env: { PATH: "/bin", ...env } });

/** The words of a line that quotes with nothing but '…' and \', as POSIX has them (Shell Command Language, 2.2). */
function words(line: string): string[] {
  const whole = /(?:'[^']*'|\\'|[^\s'\\])+/g;
  return (line.match(whole) ?? []).map((word) => word.replace(/'([^']*)'|\\(')/g, (_, inside, escaped) => escaped ?? inside));
}

test("job is handed the command as the agent wrote it, whatever it holds, under a name it takes", () => {
  const text = fc.string({ unit: fc.constantFrom("'", '"', "\\", "$", "`", " ", "\n", "\t", "!", "*", ";", "&", "=", "/", "(", "#", "~", "a", "é", "-") });
  fc.assert(
    fc.property(text, (command) => {
      const [, , , name, ...rest] = words(underJob(call(command), "tui").command);
      expect(name).toMatch(/^[a-z0-9]+-[0-9a-f]{6}$/);
      expect(rest).toEqual(["--within", "30", "--as", command, "--", "bash", "-c", command]);
    }),
  );
});

test("a job is named for what the call runs", () => {
  const named = (command: string) => words(underJob(call(command), "tui").command)[3]!.split("-")[0];
  expect(["make test", "cd /w/a && FOO=1 ./tools/build.sh --all", "  \n"].map(named)).toEqual(["make", "buildsh", "call"]);
});

test("a call comes back after 30 s where a message can say how it ended, and runs to its end where none can", () => {
  const window = (mode: string, env = {}) => underJob(call("sleep 40", env), mode).command.match(/--within 30|--no-window/)![0];
  expect([window("tui"), window("print"), window("rpc"), window("tui", { MX_SPAWNED: "1" })]).toEqual(["--within 30", "--no-window", "--no-window", "--no-window"]);
});

test("a call runs after pi's shell prefix, and its messages name the command alone", () => {
  const handed = words(underJob(call("make test"), "tui", "shopt -s expand_aliases").command);
  expect([handed[handed.indexOf("--as") + 1], handed.at(-1)]).toEqual(["make test", "shopt -s expand_aliases\nmake test"]);
});

test("a call says which pi it is of and not which session pi was started from, and finds the job beside the adapters first", () => {
  const outer = { CLAUDE_CODE_SESSION_ID: "s-claude", ANTIGRAVITY_CONVERSATION_ID: "s-agy", MX_PI_PID: "1", MX_PI_PANE: "/tmp/other,1,0 %1" };
  const { env } = underJob(call("true", { ...outer, PI_SESSION_ID: "s", TMUX: "/tmp/tmux,1,0", TMUX_PANE: "%3" }), "tui");
  expect(env).toEqual({
    PATH: `${import.meta.dirname.replace(/adapters\/pi$/, "bin")}:/bin`, PI_SESSION_ID: "s", TMUX: "/tmp/tmux,1,0", TMUX_PANE: "%3",
    MX_PI_PID: String(process.pid), MX_PI_MODE: "tui", MX_PI_PANE: "/tmp/tmux,1,0 %3",
  });
});
