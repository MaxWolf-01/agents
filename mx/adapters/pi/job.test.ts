// What `job` is handed for a bash call of pi's; `job.full.ts` has the real pi, bash and job.
// Run: make test TESTS=mx/adapters/pi/job.test.ts
import { expect, test } from "bun:test";
import fc from "fast-check";
import { underJob } from "./job.ts";

const handed = (command: string, env: NodeJS.ProcessEnv = {}, ...rest: [mode?: string, shell?: string, prefix?: string]) =>
  underJob(command, { PATH: "/bin", ...env }, rest[0] ?? "tui", ...(rest.slice(1) as [string?, string?]));

test("a job has a name `job` takes, whatever the command holds", () => {
  const text = fc.string({ unit: fc.constantFrom("'", '"', "\\", "$", " ", "\n", "\t", "*", ";", "&", "=", "/", "(", "a", "é", "-") });
  fc.assert(fc.property(text, (command) => expect(handed(command).args[1]).toMatch(/^[a-z0-9]+-[0-9a-f]{6}$/)));
});

test("a job is named for what the call runs", () => {
  const named = (command: string) => handed(command).args[1]!.split("-")[0];
  expect(["make test", "cd /w/a && FOO=1 ./tools/build.sh --all", "  \n"].map(named)).toEqual(["make", "buildsh", "call"]);
});

test("a call comes back after 30 s where a message can say how it ended, and runs to its end where none can", () => {
  const window = (mode: string, env = {}) => handed("sleep 40", env, mode).args.join(" ").match(/--within 30|--no-window/)![0];
  expect([window("tui"), window("print"), window("rpc"), window("tui", { MX_SPAWNED: "1" })]).toEqual(["--within 30", "--no-window", "--no-window", "--no-window"]);
});

test("a call runs in pi's shell after pi's shell prefix, and its messages name the command alone", () => {
  const { args } = handed("make test", {}, "tui", "/opt/bash", "shopt -s expand_aliases");
  expect(args.slice(4)).toEqual(["--as", "make test", "--", "/opt/bash", "-c", "shopt -s expand_aliases\nmake test"]);
});

test("a call says which pi it is of and not which session pi was started from, and finds the job beside the adapters first", () => {
  const outer = { CLAUDE_CODE_SESSION_ID: "s-claude", ANTIGRAVITY_CONVERSATION_ID: "s-agy-sub", ANTIGRAVITY_SOURCE_METADATA: '{"rootConversationId":"s-agy"}', MX_PI_PID: "1", MX_PI_PANE: "/tmp/other,1,0 %1" };
  const { env } = handed("true", { ...outer, PI_SESSION_ID: "s", TMUX: "/tmp/tmux,1,0", TMUX_PANE: "%3" });
  expect(env).toEqual({
    PATH: `${import.meta.dirname.replace(/adapters\/pi$/, "bin")}:/bin`, PI_SESSION_ID: "s", TMUX: "/tmp/tmux,1,0", TMUX_PANE: "%3",
    MX_PI_PID: String(process.pid), MX_PI_MODE: "tui", MX_PI_PANE: "/tmp/tmux,1,0 %3",
  });
});
