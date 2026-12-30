#!/usr/bin/env bun
import { spawnSync, type SpawnSyncOptions } from "node:child_process";
import { closeSync, copyFileSync, existsSync, mkdirSync, openSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, resolve } from "node:path";
import { cli, optional, str } from "../mx/cli/cli.ts";

export type Ticket = { slug: string; status: string; text: string };
/** What a run came to. `lost` and `broken` say nothing of the commit: `lost` may pass by itself, `broken` is a fault of the far machine's setup. */
export type Verdict =
  | { is: "passed" }
  | { is: "lost" | "broken"; why: string }
  /** `errors` as the run's own ERROR lines, and whether any check `ran`. */
  | { is: "failed"; errors: string[]; ran: boolean };
type Outcome = { outcome: "ok" | "skip" | "fail"; reason?: string; stats?: { commit: string; failed: number; tickets: string[] } };

const REPO = resolve(import.meta.dirname, "..");
const SLUG = "the-slow-check-failed-at-";
const NOT_SET_UP = 75;
const BUSY = 76;
const NO_SSH = 255;
const TIMED_OUT = [124, 137]; // ended by timeout's TERM, by its KILL
const LIMIT = "180m"; // the wait for room included
// ServerAlive: a machine that goes silent ends the ssh within two minutes.
const SSH = ["-oBatchMode=yes", "-oConnectTimeout=20", "-oServerAliveInterval=15", "-oServerAliveCountMax=8"];
const THERE = ".cache/mx-nightly-check";
// A run whose line dropped goes on there until its limit, and holds the lock as long.
const RUN = `cd ~/${THERE} || exit ${NOT_SET_UP}
exec 9>lock; flock -n 9 || { echo "another run is under way there"; exit ${BUSY}; }
rm -rf tree && git -C repo.git worktree prune && git -C repo.git worktree add --quiet --detach ../tree "$1" || exit ${NOT_SET_UP}
(cd tree && exec timeout --kill-after=60 ${LIMIT} tools/release_check test-full-path) 9>&- </dev/null
status=$?
rm -rf tree
exit $status`;

export function verdict(status: number, output: string): Verdict {
  const last = output.trimEnd().split("\n").at(-1) ?? "";
  if (status === 0) return { is: "passed" };
  if (status === NO_SSH) return { is: /Permission denied|Host key verification failed/.test(last) ? "broken" : "lost", why: last };
  if (status === BUSY) return { is: "lost", why: last };
  if (status === NOT_SET_UP) return { is: "broken", why: `no tree could be made: ${last}` };
  const ran = output.includes("\n==== .test.log");
  const errors = (output.split("\n==== what failed\n").at(-1) ?? "").split("\n").filter((line) => line.startsWith("ERROR "));
  if (TIMED_OUT.includes(status)) {
    if (!ran) return { is: "lost", why: `no check had started after ${LIMIT}: ${last}` };
    errors.push(`ERROR make test-full-path, at its limit - still running after ${LIMIT}`);
  }
  return { is: "failed", ran, errors: errors.length ? errors : [`ERROR make test-full-path, before any check - exited ${status}: ${last}`] };
}

/** What an ERROR line is about: the check it names, or the whole line where it names a stage alone. */
function subject(error: string): string {
  const name = error.slice("ERROR ".length).split(" - ")[0]!;
  return ["pytest", "pytest-user-systemd", "node", "bun", "unhandled error between tests"].includes(name) ? error : name;
}

/** The unfinished tickets of earlier nights that name a failure of tonight's, and the failures that none names. */
export function sorted(tickets: Ticket[], errors: string[]): { known: string[]; fresh: string[] } {
  const unfinished = tickets.filter((ticket) => ticket.slug.startsWith(SLUG) && ticket.status !== "done");
  const named = unfinished.map(({ slug, text }) => ({ slug, subjects: text.split("\n").filter((line) => line.startsWith("ERROR ")).map(subject) }));
  const on = (error: string) => named.filter(({ subjects }) => subjects.includes(subject(error))).map(({ slug }) => slug);
  return { known: [...new Set(errors.flatMap(on))], fresh: errors.filter((error) => !on(error).length) };
}

export const slugOf = (commit: string) => SLUG + commit.slice(0, 8);

export const brief = (run: { commit: string; host: string; date: string; log: string; errors: string[] }): string => `\
The whole slow check of mx (\`make test-full-path\`) failed on ${run.host} in the night of ${run.date}, on master at ${run.commit.slice(0, 8)}:

\`\`\`
${run.errors.join("\n")}
\`\`\`

Everything it printed is in \`${run.log}\`. A later night in which one of these fails again puts its output beside that file.
A check that fails now and then may be older than what landed last, and may fail for a fault of what it checks.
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
function runThere(host: string, commit: string, log: string): Verdict {
  const into = openSync(log, "w");
  const ssh = (script: string, ...args: string[]) =>
    spawnSync("ssh", [...SSH, host, ["bash", "-c", script, "nightly-check", ...args].map(quoted).join(" ")], { stdio: ["ignore", into, into] }).status;
  try {
    let status = ssh(`git init --quiet --bare ~/${THERE}/repo.git || exit ${NOT_SET_UP}`);
    if (status === 0) {
      const env = { ...process.env, GIT_SSH_COMMAND: ["ssh", ...SSH].join(" ") };
      const push = ["push", "--quiet", "--force", `${host}:${THERE}/repo.git`, `${commit}:refs/heads/master`];
      const pushed = spawnSync("git", push, { cwd: REPO, env, stdio: ["ignore", into, into] }).status;
      status = pushed === 0 ? ssh(RUN, commit) : pushed === 128 ? NO_SSH : NOT_SET_UP; // git's 128: the line
    }
    return verdict(status ?? NO_SSH, readFileSync(log, "utf8"));
  } finally {
    closeSync(into);
  }
}

const quoted = (word: string) => `'${word.replaceAll("'", `'\\''`)}'`;

/** Puts a failed run on the tickets that name its failures, a new one for those that none names, and returns their slugs. */
function file(commit: string, host: string, errors: string[], log: string): string[] {
  const tracker = `${REPO}/mx/bin/tracker`;
  const agent = dirname(did(tracker, ["root"]));
  const date = new Date().toLocaleDateString("sv"); // YYYY-MM-DD, here
  const tickets = JSON.parse(did(tracker, ["data"])).tickets as { slug: string; status: string; path: string }[];
  const { known, fresh } = sorted(tickets.map(({ slug, status, path }) => ({ slug, status, text: readFileSync(path, "utf8") })), errors);
  const slugs = fresh.length ? [...known, slugOf(commit)] : known;
  const kept = slugs.map((slug) => `show/${slug}/${date}-${commit.slice(0, 8)}.log`);
  for (const path of kept) {
    mkdirSync(dirname(`${agent}/${path}`), { recursive: true });
    copyFileSync(log, `${agent}/${path}`);
  }
  did("git", ["-C", agent, "add", "--force", ...kept]);
  if (fresh.length) {
    const criteria = `${dirname(log)}/criteria.md`;
    writeFileSync(criteria, CRITERIA);
    did(tracker, ["new", slugOf(commit), "--status", "open", "--priority", "2", "--size", "XS", "--title", `The slow check failed in the night of ${date}`,
      "--brief", "-", "--criteria", criteria], { input: brief({ commit, host, date, log: `agent/${kept.at(-1)}`, errors: fresh }) });
  }
  // git commits no single file while a merge is under way; the merge's own commit then takes what is staged.
  const merging = existsSync(did("git", ["-C", agent, "rev-parse", "--path-format=absolute", "--git-path", "MERGE_HEAD"]));
  if (!merging && did("git", ["-C", agent, "status", "--porcelain", "--", ...kept]))
    did("git", ["-C", agent, "commit", "--quiet", "-m", `the slow check's output of ${date}`, "--", ...kept]);
  return slugs;
}

function tonight(host: string, state: string): Outcome {
  try {
    did("git", ["fetch", "--quiet", "origin", "master"]);
  } catch (error) {
    return { outcome: "skip", reason: (error as Error).message };
  }
  const commit = did("git", ["rev-parse", "FETCH_HEAD"]);
  mkdirSync(state, { recursive: true });
  const checked = `${state}/checked`;
  if (existsSync(checked) && readFileSync(checked, "utf8").trim() === commit)
    return { outcome: "skip", reason: `nothing landed since ${commit.slice(0, 8)} was checked` };
  const log = `${state}/output.log`;
  const came = runThere(host, commit, log);
  if (came.is === "lost" || came.is === "broken") return { outcome: came.is === "lost" ? "skip" : "fail", reason: `${host}: ${came.why}` };
  const errors = came.is === "failed" ? came.errors : [];
  let tickets: string[] = [];
  if (errors.length) {
    spawnSync(`${REPO}/mx/bin/tracker`, ["sync"], { cwd: REPO, stdio: "inherit" }); // where it cannot, the ticket goes with a later one
    tickets = file(commit, host, errors, log);
  }
  if (came.is !== "failed" || came.ran) writeFileSync(checked, `${commit}\n`);
  return { outcome: "ok", stats: { commit, failed: errors.length, tickets } };
}

if (import.meta.main)
  await cli({
    name: "nightly_check",
    help: `Run mx's whole slow check on another machine, if something landed since the last run, and file what fails as an open ticket.

Fetches origin's master, sends it to HOST and runs \`make test-full-path\` there in a tree of its own, for three hours at most, the wait for room included; the tree is removed afterwards. A failure that an unfinished ticket of an earlier night names puts everything the run printed beside that ticket's own output, in agent/show/<ticket>/. The failures that none names get a new ticket in this repo's tracker, with the output.

A commit whose checks ran is not run again. Any other is, by the next call.

The outcome goes to stdout and to --run-log: ok, with the commit, the number of failures and their tickets, whether or not a check failed; skip, where nothing landed, HOST was out of reach or had no room, or the line dropped; fail, where HOST could not be used or the failures could not be filed. Exits 1 on a fail. The last run's output stays in $XDG_STATE_HOME/mx/nightly-check/output.log (~/.local/state).`,
    examples: `
      tools/nightly_check.ts --host agent@xmg19
      tools/nightly_check.ts --host agent@xmg19 --run-log ~/.dotfiles/bin/run-log`,
    args: {
      host: str("the machine to run it on, as ssh reaches it."),
      runLog: optional(str("a command handed the outcome, as `COMMAND nightly-check ok|skip|fail --stats JSON [--reason TEXT]`.")),
    },
    run: ({ host, runLog }, io) => {
      if (runLog && !Bun.which(runLog)) {
        console.error(`nightly_check: no command ${runLog} to log to`);
        return 2;
      }
      let came: Outcome;
      try {
        came = tonight(host, `${process.env.XDG_STATE_HOME || `${homedir()}/.local/state`}/mx/nightly-check`);
      } catch (error) {
        came = { outcome: "fail", reason: (error as Error).message };
      }
      const stats = came.stats && JSON.stringify(came.stats);
      io.print(`${came.outcome}: ${came.reason ?? stats}`);
      if (runLog) did(runLog, ["nightly-check", came.outcome, ...(stats ? ["--stats", stats] : []), ...(came.reason ? ["--reason", came.reason.slice(0, 300)] : [])]);
      return came.outcome === "fail" ? 1 : 0;
    },
  });
