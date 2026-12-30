#!/usr/bin/env bun
import { spawnSync, type SpawnSyncOptions } from "node:child_process";
import { closeSync, copyFileSync, mkdirSync, openSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, relative, resolve } from "node:path";
import { cli, int, optional, str } from "../mx/cli/cli.ts";

export type Ticket = { slug: string; status: string; text: string };
/** What a run came to: `lost` says nothing of the commit, and `failed` names the failed checks as the run's ERROR lines do. */
export type Verdict = { is: "passed" } | { is: "lost"; why: string } | { is: "failed"; errors: string[] };
type Outcome = { outcome: "ok" | "skip" | "fail"; reason?: string; stats?: Record<string, string | number> };

const REPO = resolve(import.meta.dirname, "..");
const SLUG = "the-slow-check-failed-at-";
const NOT_SET_UP = 75;
const NO_SSH = 255;
const TIMED_OUT = 124;
// ServerAlive: a machine that goes silent ends the ssh within two minutes.
const SSH = ["-oBatchMode=yes", "-oConnectTimeout=20", "-oServerAliveInterval=15", "-oServerAliveCountMax=8"];
const THERE = ".cache/mx-nightly-check";
// A run whose line dropped goes on there until its limit, and holds the lock as long.
const RUN = `cd ~/${THERE} || exit ${NOT_SET_UP}
exec 9>lock; flock -n 9 || { echo "another run is under way there"; exit ${NOT_SET_UP}; }
rm -rf tree && git -C repo.git worktree prune && git -C repo.git worktree add --quiet --detach ../tree "$1" || exit ${NOT_SET_UP}
(cd tree && exec timeout --kill-after=60 "$2" tools/release_check test-full-path) 9>&- </dev/null
status=$?
rm -rf tree
exit $status`;

export function verdict(status: number, output: string): Verdict {
  const last = output.trimEnd().split("\n").at(-1) ?? "";
  if (status === 0) return { is: "passed" };
  if (status === NO_SSH) return { is: "lost", why: `the line dropped: ${last}` };
  if (status === NOT_SET_UP) return { is: "lost", why: `no tree could be made: ${last}` };
  const errors = (output.split("\n==== what failed\n").at(-1) ?? "").split("\n").filter((line) => line.startsWith("ERROR "));
  if (status === TIMED_OUT) errors.push("ERROR make test-full-path - still running at its limit");
  return { is: "failed", errors: errors.length ? errors : [`ERROR make test-full-path - exited ${status} before a check failed: ${last}`] };
}

/** The check an ERROR line names. */
const check = (error: string) => error.slice("ERROR ".length).split(" - ")[0]!;

/** The unfinished ticket of an earlier night that names every check that failed tonight. */
export const alreadyOn = (tickets: Ticket[], errors: string[]): string | undefined =>
  tickets.find((ticket) => {
    const named = new Set(ticket.text.split("\n").filter((line) => line.startsWith("ERROR ")).map(check));
    return ticket.slug.startsWith(SLUG) && ticket.status !== "done" && errors.every((error) => named.has(check(error)));
  })?.slug;

export const slugOf = (commit: string) => SLUG + commit.slice(0, 8);

export const brief = (run: { commit: string; before: string | undefined; host: string; night: string; log: string; errors: string[] }): string => `\
The whole slow check of mx (\`make test-full-path\`) failed on ${run.host} in the night of ${run.night}, on master at ${run.commit.slice(0, 8)}:

\`\`\`
${run.errors.join("\n")}
\`\`\`

Everything it printed is in \`${run.log}\`. A later night that fails in these checks alone files no ticket and puts its output beside that file.
${run.before ? `\`git log ${run.before.slice(0, 8)}..${run.commit.slice(0, 8)}\` is what landed since the last night's run. ` : ""}A check that fails now and then may be older than that, and may fail for a fault of what it checks.
`;

const CRITERIA = `- [ ] The cause of each failure above is mended, in the product where the fault is there, shown by the check failing for that cause before and passing after.
- [ ] No check is taken out of the slow check or run again when it fails.
`;

function did(command: string, args: string[], options: SpawnSyncOptions = {}): string {
  const run = spawnSync(command, args, { cwd: REPO, encoding: "utf8", maxBuffer: 1 << 28, ...options });
  if (run.status !== 0) throw new Error(`${command} ${args.join(" ")}: ${run.error?.message ?? String(run.stderr).trim()}`);
  return String(run.stdout).trim();
}

/** Runs the check of `commit` on `host`, everything it prints going to the file `log`. */
function runThere(host: string, commit: string, limit: number, log: string): Verdict {
  const into = openSync(log, "w");
  const ssh = (script: string, ...args: string[]) =>
    spawnSync("ssh", [...SSH, host, ["bash", "-c", script, "nightly-check", ...args].map(quoted).join(" ")], { stdio: ["ignore", into, into] }).status;
  try {
    let status = ssh(`git init --quiet --bare ~/${THERE}/repo.git || exit ${NOT_SET_UP}`);
    if (status === 0) {
      const env = { ...process.env, GIT_SSH_COMMAND: ["ssh", ...SSH].join(" ") };
      const push = ["push", "--quiet", "--force", `${host}:${THERE}/repo.git`, `${commit}:refs/heads/master`];
      status = spawnSync("git", push, { cwd: REPO, env, stdio: ["ignore", into, into] }).status === 0 ? ssh(RUN, commit, `${limit}m`) : NOT_SET_UP;
    }
    return verdict(status ?? NO_SSH, readFileSync(log, "utf8"));
  } finally {
    closeSync(into);
  }
}

const quoted = (word: string) => `'${word.replaceAll("'", `'\\''`)}'`;

/** Puts a failed run on a ticket and returns its slug. */
function file(run: { commit: string; before: string | undefined; host: string; errors: string[] }, log: string): string {
  const tracker = `${REPO}/mx/bin/tracker`;
  const agent = dirname(did(tracker, ["root"]));
  const night = new Date().toLocaleDateString("sv"); // YYYY-MM-DD, here
  const tickets = JSON.parse(did(tracker, ["data"])).tickets as { slug: string; status: string; path: string }[];
  const known = alreadyOn(tickets.map(({ slug, status, path }) => ({ slug, status, text: readFileSync(path, "utf8") })), run.errors);
  const slug = known ?? slugOf(run.commit);
  const kept = `${agent}/show/${slug}/${night}-${run.commit.slice(0, 8)}.log`;
  mkdirSync(dirname(kept), { recursive: true });
  copyFileSync(log, kept);
  did("git", ["-C", agent, "add", "--force", kept]);
  if (did("git", ["-C", agent, "status", "--porcelain", "--", kept]))
    did("git", ["-C", agent, "commit", "--quiet", "-m", `the slow check's output of ${night}, for ${slug}`, "--", kept]);
  if (known) return known;
  const criteria = `${dirname(log)}/criteria.md`;
  writeFileSync(criteria, CRITERIA);
  const input = brief({ ...run, night, log: `agent/${relative(agent, kept)}` });
  did(tracker, ["new", slug, "--status", "open", "--priority", "2", "--size", "XS", "--title", `The slow check failed in the night of ${night}`,
    "--brief", "-", "--criteria", criteria], { input });
  return slug;
}

function night(host: string, limit: number, state: string): Outcome {
  try {
    did("git", ["fetch", "--quiet", "origin", "master"]);
  } catch (error) {
    return { outcome: "skip", reason: (error as Error).message };
  }
  const commit = did("git", ["rev-parse", "FETCH_HEAD"]);
  mkdirSync(state, { recursive: true });
  const checked = Bun.file(`${state}/checked`).size ? readFileSync(`${state}/checked`, "utf8").trim() : undefined;
  if (checked === commit) return { outcome: "skip", reason: `nothing landed since ${commit.slice(0, 8)} was checked` };
  const log = `${state}/output.log`;
  const came = runThere(host, commit, limit, log);
  if (came.is === "lost") return { outcome: "skip", reason: `${host}: ${came.why}` };
  const stats: Record<string, string | number> = { commit, failed: came.is === "failed" ? came.errors.length : 0 };
  if (came.is === "failed") {
    spawnSync(`${REPO}/mx/bin/tracker`, ["sync"], { cwd: REPO, stdio: "inherit" }); // where it cannot, the ticket goes with a later one
    stats.ticket = file({ commit, before: checked, host, errors: came.errors }, log);
  }
  writeFileSync(`${state}/checked`, `${commit}\n`);
  return { outcome: "ok", stats };
}

if (import.meta.main)
  await cli({
    name: "nightly_check",
    help: `Run mx's whole slow check on another machine, if something landed since the last run, and file what fails as an open ticket.

Fetches origin's master, sends it to HOST and runs \`make test-full-path\` there in a tree of its own, which is removed afterwards. A run that fails puts everything it printed into agent/show/<ticket>/ and files the ticket in this repo's tracker. Where an unfinished ticket of an earlier night names every check that failed, the output goes beside that one's and no ticket is filed.

A commit that ran is not run again. One whose run was lost (HOST out of reach, the line dropped) is, by the next call.

The outcome goes to stdout and to --run-log: ok, with the commit, the number of failures and the ticket, whether or not a check failed; skip, where nothing landed or the run was lost, and why; fail, where the outcome could not be put down. Exits 1 on a fail. The last run's output stays in $XDG_STATE_HOME/mx/nightly-check/output.log (~/.local/state).`,
    examples: `
      tools/nightly_check.ts --host agent@xmg19
      tools/nightly_check.ts --host agent@xmg19 --run-log ~/.dotfiles/bin/run-log`,
    args: {
      host: str("the machine to run it on, as ssh reaches it."),
      limit: int("minutes the run may take there, its wait for room included.", 180),
      runLog: optional(str("a command handed the outcome, as `COMMAND nightly-check ok|skip|fail --stats JSON [--reason TEXT]`.")),
    },
    run: ({ host, limit, runLog }, io) => {
      let came: Outcome;
      try {
        came = night(host, limit, `${process.env.XDG_STATE_HOME || `${homedir()}/.local/state`}/mx/nightly-check`);
      } catch (error) {
        came = { outcome: "fail", reason: (error as Error).message };
      }
      const said = [...(came.stats ? ["--stats", JSON.stringify(came.stats)] : []), ...(came.reason ? ["--reason", came.reason.slice(0, 300)] : [])];
      io.print([came.outcome, ...said.filter((word) => !word.startsWith("--"))].join(" "));
      if (runLog) did(runLog, ["nightly-check", came.outcome, ...said]);
      return came.outcome === "fail" ? 1 : 0;
    },
  });
