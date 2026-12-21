#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Run a retro on a project: collect, then one model run per stage, then commit the living report
and its page into the project's agent repo, in its main checkout.

A retro is one per tracker. Its report is `retro/report.md` in the project's agent repo, and a
project whose `agent/` is no git repo of its own is refused.

The project's kind decides what a run reads and which stages it runs. The agents repo, which holds
the mx plugin, gets the workflow retro: it reads every session of every profile on this
host (`base_harness.recording_homes`), their permission data, and the git of the agents repo and of the
repos `retro/repos` lists in its agent repo, one path per line; its lens pass reads the agents
repo's code; it runs read-fresh, follow-up, go-deep, the lens pass and synthesize. Any other project
gets a repo retro: it reads the commits, tickets and code of the project's repo and of every repo
its `agent/repos.toml` lists but one with `retro = false` and one with an agent repo of its own,
which its own tracker's retro reads, and the sessions of every profile that worked in those repos
(`retro_collect.Worked`); it runs read-fresh, follow-up, the lens pass and synthesize. A run's
stages log in as the profile the environment names, as every session started here does. Both kinds also read
max's TODO files at the root of each repo whose git they read, as `retro_collect.py`'s docstring says.

A run's period starts where the last run committed to the report ended, or at --since; a
repo retro's first run, given no --since, takes the eight weeks before it (--first-weeks). Everything a run writes
but the report lives in its run directory, `<data>/<repo>/runs/<end of period>/`, outside every git
repo: what collect gathered, each stage's prompt, notes and output, and the new report. Each event
of a run is a line of `<data>/<repo>/runs.log`.

The stages run one after another, each a `claude -p` that may write only in the run directory.
The first, read-fresh, may read nothing outside it either, and runs before the earlier reports are
copied into it, under `previous/`. A repo retro's stages read sessions as the digests in the run
directory alone: they may not read the session pages in its agent repos, and run no git command
there.

The commit's body is the why of each change synthesis made, its `changes.md`. The commit holds the report, its page, `report.html` beside it, which `report_page.py` builds from it,
and the comments max saved on the page, `report.html.state.json`, alone, and leaves whatever else is
staged in the agent repo staged. It is not made, and the report stays in the run directory, when the
agent repo is mid-merge, mid-rebase, mid-cherry-pick or mid-revert, when the report or its page has
changes of its own there, or when the report was committed to while the run ran. Nothing is pushed.

Just before it, the run files a ticket, `open`, with `tracker new` in the agent repo, for each entry
a comment of max's took up, as synthesis's `take-ups.json` lists them; a ticket the tracker refuses
leaves the report uncommitted, and a ticket already filed for the same entry and comment, by an
attempt that did not commit, stays as it is. Once committed, the run pings the hypervisor with `hv
tell --ping`, its `hv` the agents repo's `hypervisor/hv` beside this mx, or the one on PATH where
that is absent, naming the tickets for it to delegate; one it could not tell exits {untold}, and the
log's last line says why.

A run that ends without its commit, there, in collect or at a stage that failed, left out a file
it owes or wrote take-ups its report disagrees with, exits 1, and its last line in the log says why. A run stopped by TERM, INT or HUP ends the
stage it is in, and whatever that stage started, before it exits; one stopped during the commit lets the
commit finish. On Linux, a run killed outright takes its stage down with it.

A new run given --after-merges N first checks whether it is due: when the trunks of the repos whose
code its lens pass reads took N merges since the period's start, or {backstop} days have passed
since it and one of its repos has a commit on any branch since. A run that is due is still held
once {caps} started, counted from the runs its log names, today included, in the host's calendar
days. One not due, or held, logs why it skipped and exits 3, having run no stage.

A run that ended without its commit, once collect had finished, is resumed with --resume and its
directory: it keeps the run's repo, period, focus and seed, picks up at the first stage that left
out a file it owes or whose take-ups failed their check, and commits as any run does.

Examples:

    retro_run.py ~/repos/github/MaxWolf-01/agents
    retro_run.py ~/repos/github/MaxWolf-01/agents --after-merges 10
    retro_run.py ~/repos/github/MaxWolf-01/agents --focus "the tests are overbuilt"
    retro_run.py ~/repos/github/MaxWolf-01/agents --since 2026-10-03 --seed ~/retro-2026-10/REPORT.md
    retro_run.py ~/.dotfiles --after-merges 10
    retro_run.py ~/.dotfiles --focus "the backup scripts"
    retro_run.py ~/work/helferline --after-merges 10 --homes <the work profile's directory>
    retro_run.py ~/repos/github/MaxWolf-01/agents --resume ~/.local/share/retro/agents/runs/<end of period>
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import tyro

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report_page  # noqa: E402
import retro_collect  # noqa: E402
import qualified  # noqa: E402  what a qualified tag on the report's page names, which the page links
from base_harness import recording_homes  # noqa: E402
from retro_collect import git, parse_time, stamp  # noqa: E402

MODEL = "claude-opus-5-5"
EFFORT = "high"
SKIPPED = 3  # the exit status of an --after-merges run that was not due, or was held
UNTOLD = 4  # the exit status of a run that committed and filed take-ups the hypervisor could not be told of
BACKSTOP = timedelta(days=14)  # a gated run with any commit since the period's start is due this long after it
CAPS = ((1, 1), (3, 7))  # (runs, days): a gated run is held once this many started in the last this many days, today included
RUN_NAME = "%Y-%m-%dT%H%M%SZ"  # a run's directory and its name in the log: the end of its period, in UTC
STARTED = re.compile(r"\S+ (\S+) started: ")  # a log line saying a run started, its run's name captured
STAGE_TIMEOUT = 4 * 3600  # seconds; a stage reading a heavy week runs about an hour
BATCH_CHARS = 300_000  # digest text one read-fresh subagent reads
FIRST_WEEKS = 8  # how far back a repo retro's first run reads, given no --since; --first-weeks overrides it
REPORT_PATH = f"{qualified.RETRO}/report.md"  # in the agent repo, which synthesis writes
PAGE_PATH = f"{qualified.RETRO}/report.html"
COMMENTS_PATH = f"{qualified.RETRO}/report.html.state.json"  # the container hub writes it as max comments on the page
MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
TRACKER = HERE.parent / "tracker" / "tracker.py"
TAKE_UPS = "take-ups.json"  # in the run directory: the tickets synthesis asks the run to file for max's take-ups
# The hypervisor's command, which a run tells of the tickets it filed: the agents repo's own, beside the mx this
# file is in, since the nightly units' PATH lacks the `~/bin` that links to it; `hv` on PATH for an installed plugin copy.
HV = str(OWN_HV) if (OWN_HV := HERE.parents[2] / "hypervisor" / "hv").is_file() else "hv"
AUTO_MODE_CRITIQUE = HERE / "auto_mode_critique.py"
# `status` is left out: it refreshes the index, a write into the repo. `diff` is left out: given a
# path outside the work tree it diffs files from disk, `--no-index` or not, so it reads any file;
# `log -p` and `show` read the same history from the repo's objects alone.
GIT_READS = ("log", "show", "blame", "rev-parse", "rev-list", "merge-base", "ls-files", "ls-tree",
             "cat-file", "shortlog")
IN_PROGRESS = {"MERGE_HEAD": "merge", "rebase-merge": "rebase", "rebase-apply": "rebase",
               "CHERRY_PICK_HEAD": "cherry-pick", "REVERT_HEAD": "revert"}  # marker in the git dir: operation


@dataclass(frozen=True)
class Stage:
    name: str
    owes: tuple[str, ...]
    """Files in the run directory the stage writes; `{batch}` stands for each batch's name."""
    fresh: bool = False
    """Confined to the run directory, which holds no earlier report while it runs."""
    runs: tuple[Path, ...] = ()
    """Scripts the stage may run, each given the run directory and nothing else."""
    model: str = MODEL
    """The model the stage and its subagents run on; a run's --model overrides it for every stage."""
    effort: str = EFFORT
    check: Callable[[Path], list[str]] | None = None
    """What is wrong with what the stage wrote in the run directory, beyond a file left out; a stage
    whose output fails it is run again on --resume."""


@dataclass(frozen=True)
class Kind:
    name: str
    """As the report's title, its commit and the stages' prompts name it."""
    stages: tuple[Stage, ...]


READ_FRESH = Stage("read-fresh", ("notes/{batch}.md", "notes/git.md"), fresh=True)
LENS_PASS = Stage("lens-pass", tuple(f"lens-pass/{lens}.md" for lens in
                                     ("architecture", "bloat", "tests", "footguns", "escaped-defects")))
FOLLOW_UP = Stage("follow-up", ("follow-up.md",))
SYNTHESIZE = Stage("synthesize", ("report.md", "changes.md", TAKE_UPS), check=lambda run: take_up_problems(run))
WORKFLOW = Kind("workflow retro", (
    READ_FRESH,
    FOLLOW_UP,
    Stage("go-deep", ("deep/leading-words.md", "deep/permissions.md", "deep/critique.md"), runs=(AUTO_MODE_CRITIQUE,)),
    LENS_PASS,
    SYNTHESIZE,
))
REPO = Kind("repo retro", (READ_FRESH, FOLLOW_UP, LENS_PASS, SYNTHESIZE))


def kind_of(repo: Path) -> Kind:
    return WORKFLOW if (repo / retro_collect.PLUGIN).exists() else REPO


# ── what runs ────────────────────────────────────────────────────────────────


def run_retro(repo: Path, data: Path, homes: Sequence[Path], since: datetime | None = None, focus: str = "",
              seed: Sequence[Path] = (), until: datetime | None = None, resume: Path | None = None,
              after_merges: int = 0, model: str = "", effort: str = "", first_weeks: int = FIRST_WEEKS) -> Path:
    """A whole retro on `repo`, or the rest of the one `resume` names; returns its run directory.
    The handlers of STOP are the caller's again afterwards, for a caller that goes on in the same
    process: a signal left ignored is inherited by every process it starts later, which no TERM then
    stops. `model` and `effort`, where given, replace every stage's own."""
    found = {s: signal.getsignal(s) for s in STOP}
    try:
        return retro(repo, data, homes, since, focus, seed, until, resume, after_merges, model, effort, first_weeks)
    finally:
        for s, handler in found.items():
            signal.signal(s, handler)


def retro(repo: Path, data: Path, homes: Sequence[Path], since: datetime | None, focus: str,
          seed: Sequence[Path], until: datetime | None, resume: Path | None, after_merges: int,
          model: str = "", effort: str = "", first_weeks: int = FIRST_WEEKS) -> Path:
    repo = repo.expanduser().resolve()
    if not repo.is_dir():
        sys.exit(f"{repo} does not exist")
    kind = kind_of(repo)
    agent = main_checkout(repo / "agent")
    runs = run_commits(agent)
    seed = [Path(p).expanduser().resolve() for p in seed]
    if len({p.name for p in seed}) < len(seed):
        sys.exit("two seed files share a name; each is copied into previous/seed/ under its own")
    if resume:
        run = resume.expanduser().resolve()
        since, until, focus, seed, base = resumed(run, repo, agent, since, focus, seed)
        home = run.parent.parent
    else:
        until = until or datetime.now(UTC)
        if since is None and not runs and kind is WORKFLOW:
            sys.exit(f"no earlier run of this retro in {agent}/{REPORT_PATH}'s history: pass --since")
        since = since or (runs[0][1] if runs else until - timedelta(weeks=first_weeks))
        home = data.expanduser() / repo.name.lstrip(".")
        run = home / "runs" / dirname(until)
        base = blob(agent, REPORT_PATH)
    retro_collect.refuse_inside_git(home)
    log = Log(home / "runs.log", run.name)
    if kind is WORKFLOW:
        listed, left_out, trunks = [Path(p).expanduser().resolve() for p in read_list(agent / "retro" / "repos")], [], {}
    else:
        listed, left_out, trunks = retro_collect.planned(agent)
    repos = list(dict.fromkeys([repo, *listed]))
    code = [repo] if kind is WORKFLOW else repos  # the repos whose code the lens pass reads
    where = "the check whether it is due"
    try:
        retro_collect.refuse_unless_git(repos)
        due = ""
        if after_merges and not resume:
            due, held = gate(after_merges, retro_collect.merges(code, since, trunks), since, until,
                             started(log.path), retro_collect.latest_commit(repos, since))
            if held:
                log(f"skipped: {held}")
                sys.exit(SKIPPED)
        log(f"{'resumed' if resume else 'started'}: {kind.name} of {repo}, {stamp(since)} to {stamp(until)}"
            + (f", focus: {focus}" if focus else "") + (f"; due: {due}" if due else ""))
        for s in STOP:
            signal.signal(s, on_stop)
        where = "collect"
        if not (run / "run.json").is_file():
            collect(kind, since, until, run, home, list(homes), repos, code, agent, left_out)
            # What a resumed run keeps; written last, so its presence says collect finished.
            (run / "run.json").write_text(json.dumps(dict(repo=str(repo), since=stamp(since), until=stamp(until),
                                                          focus=focus, seed=[str(p) for p in seed], base=base)) + "\n")
        values = dict(run=str(run), repo=str(repo), skills=str(HERE.parent), since=stamp(since), until=stamp(until),
                      critique=f"{AUTO_MODE_CRITIQUE} {run}",
                      kind=kind.name, agent=str(agent), repos="\n".join(f"- {r}" for r in repos),
                      code="\n".join(f"- {r}" for r in code),
                      sessions="every interactive session of max's, from every Claude Code profile" if kind is WORKFLOW
                               else "max's interactive sessions that worked in its repos, listed below",
                      sample=f"about {retro_collect.SAMPLE_SIZE} older sessions that started "
                             f"{retro_collect.SAMPLE_WINDOW[0].days // 7} to {retro_collect.SAMPLE_WINDOW[1].days // 7} "
                             f"weeks before the period's end",
                      focus=f'max named a focus for this run: "{focus}".' if focus else "max named no focus for this run.")
        within = reach(kind, repos, agent)
        for stage in kind.stages:
            stage = replace(stage, model=model or stage.model, effort=effort or stage.effort)
            where = stage.name
            if resume and not unfinished(stage, run):
                continue
            if not stage.fresh and not (run / "previous").exists():
                write_previous(run, agent, runs, seed)
            if failed := run_stage(stage, run, values, within):
                log(f"failed: {stage.name} {failed}; its output is {run / stage.name}.log")
                sys.exit(1)
            log(f"{stage.name} done")
    except Stopped as stop:
        log(f"stopped: {stop.signal.name} during {where}, which ended with it; the run's directory is {run}")
        sys.exit(128 + stop.signal)
    except SystemExit as e:
        if isinstance(e.code, str):  # a refusal, which says why; an exit status is a line already logged
            log(f"failed: {where}: {e.code}")
            sys.exit(1)
        raise
    except Exception as e:
        log(f"failed: {where}: {failure(e)}")
        raise
    for s in STOP:  # the commit takes a moment, and one cut short leaves the agent repo half-changed
        signal.signal(s, signal.SIG_IGN)
    try:
        committed, line = commit_report(agent, run, base, since, until, kind)
    except Exception as e:
        log(f"failed: the commit: {failure(e)}; the report stays in {run}")
        raise
    log(line)
    if not committed:
        sys.exit(1)
    if take_ups := read_take_ups(run):
        told, line = tell_hypervisor(take_ups, kind, repo, agent)
        log(line)
        if not told:
            sys.exit(UNTOLD)
    return run


def gate(needed: int, merged: int, since: datetime, now: datetime, starts: list[datetime],
         commit: str) -> tuple[str, str]:
    """Whether a run given --after-merges runs: why it is due and "", or "" and why it skips.
    `merged` is the merges its trunks took since `since`, `starts` when its earlier runs started,
    and `commit` the newest commit since `since` on a branch of its repos, "" for none. Days are the
    host's calendar days."""
    if merged >= needed:
        due = f"{merged} merges into its trunks since {stamp(since)}"
    elif commit and now - since >= BACKSTOP:
        due = f"the {BACKSTOP.days}-day backstop, with {commit}"
    else:
        backstop = (f"its {BACKSTOP.days}-day backstop falls due at {stamp(since + BACKSTOP)}" if commit
                    else "with no commit since then, no backstop either")
        return "", f"{merged} of {needed} merges into its trunks since {stamp(since)}, and {backstop}"
    today = now.astimezone().date()
    for most, days in CAPS:
        recent = [s for s in starts if (today - s.astimezone().date()).days < days]
        if len(recent) >= most:
            window = "today" if days == 1 else f"in the {days} days to today"
            return "", f"due ({due}), but {len(recent)} run{'s' * (len(recent) > 1)} started {window}, the most it takes"
    return due, ""


def started(log: Path) -> list[datetime]:
    """When each run the log names started, by its run's name: the end of its period, which is
    the moment a new run began. A message can run over several lines, a git command's error
    among them, and only a line that starts as one of the log's own is read."""
    if not log.is_file():
        return []
    return [datetime.strptime(m[1], RUN_NAME).replace(tzinfo=UTC) for line in log.read_text().splitlines()
            if (m := STARTED.match(line))]


def failure(e: Exception) -> str:
    """An exception as a run log's line says it: a git command with what it printed, anything else by its type."""
    if isinstance(e, subprocess.CalledProcessError):
        return f"{' '.join(map(str, e.cmd))} exited {e.returncode}: {(e.stderr or '').strip()}"
    return f"{type(e).__name__}: {e}"


def collect(kind: Kind, since: datetime, until: datetime, run: Path, home: Path, homes: list[Path],
            repos: list[Path], code: list[Path], agent: Path, left_out: list[Path]) -> None:
    """Stage 1, by script: the sessions the kind reads, the git records and tickets, the workflow
    retro's permission data, and the files the period's commits touched where the lens pass reads."""
    retro_collect.collect_sessions(since, until, run, home / "digest-cache", homes, repos, agent=agent,
                                   worked=None if kind is WORKFLOW else retro_collect.Worked.of(repos, left_out))
    if kind is WORKFLOW:
        retro_collect.collect_permissions(run, homes)
    write_batches(run)
    retro_collect.collect_touched(since, until, run, code)


def resumed(run: Path, repo: Path, agent: Path, since: datetime | None, focus: str,
            seed: list[Path]) -> tuple[datetime, datetime, str, list[Path], str | None]:
    """The period, focus, seed and base of the run in `run`, from its `run.json`. Exits when the
    run was of another repo, or when the report was committed to since the run began: its stages
    read the report as it was, and its commit would undo the change."""
    if not (run / "run.json").is_file():
        sys.exit(f"{run} holds no run.json: no retro run finished collecting into it; start a new run")
    if since or focus or seed:
        sys.exit(f"{run} keeps its own period, focus and seed in run.json; --resume takes none of them")
    state = json.loads((run / "run.json").read_text())
    if state.get("repo") != str(repo):
        sys.exit(f"{run} is a run of {state.get('repo', 'a repo its run.json does not name')}, not of {repo}; start a new run")
    report = agent / REPORT_PATH
    if blob(agent, REPORT_PATH) != state["base"]:
        sys.exit(f"{report} was committed to since {run.name} began; start a new run, which reads it as it is")
    return (parse_time(state["since"]), parse_time(state["until"]), state["focus"],
            [Path(p) for p in state["seed"]], state["base"])


def main_checkout(agent: Path) -> Path:
    """The agent repo's main checkout, where the report is committed, also when `agent` is a
    worktree of it on another branch. Exits when `agent` is no git repo of its own: git would
    otherwise answer for the code repo around it, and the report land in that."""
    done = subprocess.run(["git", "-C", str(agent), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                          capture_output=True, text=True)
    common = Path(done.stdout.strip())
    if not (agent / ".git").exists() or done.returncode != 0 or common.name != ".git":
        sys.exit(f"{agent} is no agent repo with a main checkout, a git repo of its own, which a retro's report is "
                 f"committed in; /mx:project-setup makes one")
    return common.parent


def dirname(until: datetime) -> str:
    return until.astimezone(UTC).strftime(RUN_NAME)


class Log:
    """One line per event of a run, appended to the retro's log and printed."""

    def __init__(self, path: Path, run: str) -> None:
        self.path, self.run = path, run
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, message: str) -> None:
        line = f"{stamp(datetime.now(UTC))} {self.run} {message}"
        print(line, file=sys.stderr)
        with self.path.open("a") as f:
            f.write(line + "\n")


def read_list(path: Path) -> list[str]:
    """A list file's entries, one per line, `#` starting a comment; exits when the file is missing."""
    if not path.is_file():
        sys.exit(f"{path} is missing")
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.lstrip().startswith("#")]


@dataclass(frozen=True)
class Reach:
    """What a stage after read-fresh may reach beside its run directory."""
    read: list[Path]
    git: list[Path]
    """Where it may run git's read commands."""
    hidden: list[Path]
    """Directories inside `read` it may not read."""


def reach(kind: Kind, repos: list[Path], agent: Path) -> Reach:
    """The repos, their agent repos and the skills, whose files the stages' prompts name. A repo
    retro reads the sessions worked in its repos as their digests in the run directory, and the
    session pages of its agent repos, which are of every session of the project, are hidden: git,
    which would show a committed page by its commit or blob, is not run in them, and their tickets
    are read as files."""
    agents = list(dict.fromkeys(d.resolve() for d in (agent, *(r / "agent" for r in repos if (r / "agent" / ".git").exists()))))
    read = list(dict.fromkeys(d.resolve() for d in (*repos, *agents, HERE.parent)))
    if kind is WORKFLOW:
        return Reach(read, read, [])
    return Reach(read, [d for d in read if d not in agents], [a / retro_collect.session_page.SESSIONS.name for a in agents])


# ── the stages ───────────────────────────────────────────────────────────────


def write_batches(run: Path) -> None:
    """`batches.json`: the period's digests in batches of about BATCH_CHARS, a project's sessions
    together and in order of their start, named `batch-01`, …; then the older sample's, in order of
    their start, named `sample-01`, …"""
    rows = [json.loads(line) for line in (run / "sessions.jsonl").read_text().splitlines()]
    period = sorted((r for r in rows if r["set"] == "sessions"), key=lambda r: (r["project"], r["start"]))
    sample = sorted((r for r in rows if r["set"] == "sample"), key=lambda r: r["start"])
    batches = pack(run, "batch", [f"sessions/{r['id']}.md" for r in period])
    batches += pack(run, "sample", [f"sample/{r['id']}.md" for r in sample])
    (run / "batches.json").write_text(json.dumps(batches, indent=1) + "\n")


def pack(run: Path, prefix: str, digests: list[str]) -> list[dict]:
    """The digests, in their order, in batches of at most BATCH_CHARS, but for a digest larger
    than that, which is a batch of its own."""
    batches: list[dict] = []
    for path in digests:
        size = (run / path).stat().st_size
        if not batches or batches[-1]["chars"] + size > BATCH_CHARS:
            batches.append(dict(name=f"{prefix}-{len(batches) + 1:02d}", digests=[], chars=0))
        batches[-1]["digests"].append(path)
        batches[-1]["chars"] += size
    return batches


def run_stage(stage: Stage, run: Path, values: dict[str, str], within: Reach) -> str:
    """One stage's model run, from its prompt filled in with `values`; what went wrong, or nothing."""
    prompt = render((HERE / "stages" / f"{stage.name}.md").read_text(), values)
    (run / "prompts").mkdir(exist_ok=True)
    (run / "prompts" / f"{stage.name}.md").write_text(prompt)
    with (run / f"{stage.name}.log").open("w") as out:
        # A session of its own, so a signal meant for the run (a closed terminal's HUP, a Ctrl-C) reaches
        # the stage only through `end`, which `model-runs` turns into the model run's end.
        process = subprocess.Popen(launch(stage, run, within), cwd=run, stdin=subprocess.PIPE, stdout=out,
                                   stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                   preexec_fn=dies_with(os.getpid()),
                                   env={**os.environ, "CLAUDE_CODE_SUBAGENT_MODEL": stage.model, "GIT_OPTIONAL_LOCKS": "0",
                                        # print mode otherwise stops a subagent still running 10 minutes after the last turn
                                        "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "0"})
        try:
            process.communicate(prompt)
        except Stopped:
            end(process)
            raise
    if process.returncode != 0:
        return f"exited {process.returncode}"
    if left := missing(stage, run):
        return f"left out {', '.join(left)}"
    if stage.check and (wrong := stage.check(run)):
        return f"wrote what fails its check: {'; '.join(wrong)}"
    return ""


def unfinished(stage: Stage, run: Path) -> list[str]:
    """What keeps the stage from counting as done: a file it owes left out, or its check failing."""
    return missing(stage, run) or (stage.check(run) if stage.check else [])


def missing(stage: Stage, run: Path) -> list[str]:
    """The files the stage owes that the run directory lacks, or holds empty."""
    batched = any("{batch}" in p for p in stage.owes)
    batches = [b["name"] for b in json.loads((run / "batches.json").read_text())] if batched else []
    owed = [p.format(batch=b) for p in stage.owes for b in (batches if "{batch}" in p else [""])]
    return [p for p in owed if not (run / p).is_file() or not (run / p).stat().st_size]


class Stopped(Exception):
    def __init__(self, sig: signal.Signals) -> None:
        super().__init__(sig)
        self.signal = sig


# What stops a run: `job stop` and a timer's stop send TERM, Ctrl-C INT, a closed terminal HUP.
STOP = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
PR_SET_PDEATHSIG = 1
LIBC = ctypes.CDLL(None) if sys.platform.startswith("linux") else None


def on_stop(signum: int, _frame: object) -> None:
    """Stop the run where it is. A second signal is ignored, so `end` ends the stage under way whole."""
    for s in STOP:
        signal.signal(s, signal.SIG_IGN)
    raise Stopped(signal.Signals(signum))


def dies_with(parent: int) -> Callable[[], None]:
    """For a stage's process: TERM when the run's process dies, SIGKILL included, through Linux's
    parent-death signal. `model-runs` ends the model run on TERM, and `timeout`, which it runs the
    model under, passes the signal to every process the model started."""
    def arm() -> None:  # pragma: no cover: runs in the forked stage process before exec, which coverage cannot see; test_a_run_stopped_or_killed_ends_the_stage_it_is_in[killed] holds it
        if LIBC is not None:
            LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
            if os.getppid() != parent:  # the run died before the signal was armed
                os.kill(os.getpid(), signal.SIGTERM)
    return arm


def end(process: subprocess.Popen, grace: float = 60) -> None:
    """TERM a stage's process and wait for it, KILL once `grace` seconds have passed."""
    process.terminate()
    try:
        process.wait(grace)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def launch(stage: Stage, run: Path, within: Reach) -> list[str]:
    """The command line of a stage's model run. It starts from none of the host's settings, and
    `--restricted` confines its file tools to the run directory and, after read-fresh, what is
    `within` its reach; the one write rule covers the run directory alone, the stage's scripts may
    be run on the run directory alone, git's options that write a file or read one outside the repo
    are denied, and every other write is refused, since nobody is there to approve it."""
    tools, allowed, add = "Read,Grep,Glob,Write,Edit,Agent", [f"Edit(/{run}/**)"], []
    if not stage.fresh:
        tools += ",Bash"
        # --output writes a file; blame's --contents reads any file on disk, a hidden one included.
        denied = [*(f"Bash(git -C {d} * {option}*)" for d in within.git for option in ("--output", "--contents")),
                  *(f"Read(/{h}/**)" for h in within.hidden)]
        add = ["--add-dir", *map(str, within.read), "--disallowedTools", *denied]
        allowed += [f"Bash(git -C {d} {sub}{rest})" for d in within.git for sub in GIT_READS for rest in ("", " *")]
        allowed += [f"Bash({script} {run})" for script in stage.runs]
    return ["bash", str(MODEL_RUNS), "run", "--site", f"retro-{stage.name}", "--timeout", str(STAGE_TIMEOUT), "--",
            "claude", "-p", "--model", stage.model, "--effort", stage.effort,
            "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
            "--settings", '{"autoMemoryEnabled": false}', "--restricted", *add, "--allowedTools", *allowed,
            "--tools", tools, "--permission-mode", "manual", "--permission-prompts", "none"]


def render(template: str, values: dict[str, str]) -> str:
    """A stage's prompt with each `{{name}}` replaced by its value; an unknown name is an error."""
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)


# ── the earlier reports ──────────────────────────────────────────────────────


def run_commits(agent: Path) -> list[tuple[str, datetime]]:
    """The commits a run made of the report, newest first, each with the end of its period."""
    out = git(agent, "log", "--format=%H %(trailers:key=Retro-until,valueonly,separator=)", "--", REPORT_PATH)
    return [(sha, parse_time(until)) for sha, until in (line.split(" ", 1) for line in out.splitlines()) if until]


def write_previous(run: Path, agent: Path, runs: list[tuple[str, datetime]], seed: list[Path]) -> None:
    """`previous/`: the report as it stands now, verdicts since the last run included, as
    `current.md`, with the comments of max's on its page that it has not answered as `comments.md`;
    the last three runs' reports, each named for the end of its period; and the seed, the reports a
    first run takes as its previous ones, under `seed/`. Built beside it and renamed into place, so a
    `previous/` a stopped run left is whole."""
    previous = run / "previous.partial"
    shutil.rmtree(previous, ignore_errors=True)
    previous.mkdir()
    if blob(agent, REPORT_PATH):
        (previous / "current.md").write_text(git(agent, "show", f"HEAD:{REPORT_PATH}"))
        comments = agent / COMMENTS_PATH
        state = json.loads(comments.read_text()) if comments.is_file() else None
        (previous / "comments.md").write_text(report_page.open_comments(agent / REPORT_PATH, state))
    for sha, until in runs[:3]:
        (previous / f"{dirname(until)}.md").write_text(git(agent, "show", f"{sha}:{REPORT_PATH}"))
    if seed:
        (previous / "seed").mkdir()
        for path in seed:
            shutil.copy(path, previous / "seed" / path.name)
    previous.rename(run / "previous")


# ── the commit ───────────────────────────────────────────────────────────────


def commit_report(agent: Path, run: Path, base: str | None, since: datetime, until: datetime,
                  kind: Kind) -> tuple[bool, str]:
    """Copy the run's report into the report's directory, build its page there, and commit those with
    the page's comments alone. Whether it committed, and the line the run log gets, saying what was
    committed or why nothing was."""
    paths = [REPORT_PATH, PAGE_PATH]
    gitdir = Path(git(agent, "rev-parse", "--absolute-git-dir").strip())
    if busy := [op for marker, op in IN_PROGRESS.items() if (gitdir / marker).exists()]:
        return False, f"not committed: {agent} is mid-{busy[0]}; the report stays in {run}"
    if blob(agent, REPORT_PATH) != base:
        return False, f"not committed: {agent}/{REPORT_PATH} was committed to while the run ran; the report stays in {run}"
    if changed := git(agent, "status", "--porcelain", "--", *paths).strip():
        changes = ", ".join(line[3:] for line in changed.splitlines())
        return False, f"not committed: {changes} has changes of its own in {agent}; the report stays in {run}"
    if refused := file_take_ups(agent, run, until):
        return False, f"not committed: {refused}; the report stays in {run}"
    (agent / qualified.RETRO).mkdir(parents=True, exist_ok=True)
    message = (f"retro: the {kind.name} of {since.date()} to {until.date()}\n\n"
               f"{(run / 'changes.md').read_text().strip()}\n\n"
               f"Retro-since: {stamp(since)}\nRetro-until: {stamp(until)}\n")
    try:
        shutil.copy(run / "report.md", agent / REPORT_PATH)
        # the page reads the report's history beside it, so it is built where the report is committed
        report_page.render(agent / REPORT_PATH, agent / PAGE_PATH)
        link_tags(agent)
        if (agent / COMMENTS_PATH).is_file():
            paths.append(COMMENTS_PATH)
        # `--only` stages a tracked file itself, so a commit that fails leaves it unstaged; a first
        # run's files, untracked, need the add.
        if new := [path for path in paths if blob(agent, path) is None]:
            git(agent, "add", "--", *new)
        git(agent, "commit", "--quiet", "--only", "-m", message, "--", *paths)
    except Exception as e:
        restore(agent, [REPORT_PATH, PAGE_PATH])
        subprocess.run(["git", "-C", str(agent), "reset", "--quiet", "--", COMMENTS_PATH], capture_output=True)
        why = (f"git {e.cmd[3]} failed ({(e.stderr or e.stdout).strip()})" if isinstance(e, subprocess.CalledProcessError)
               else f"its page failed ({failure(e)})")
        return False, f"not committed: {why}; the report stays in {run}"
    return True, f"committed {git(agent, 'rev-parse', '--short', 'HEAD').strip()} in {agent}"


# ── max's take-ups ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TakeUp:
    """A ticket synthesis files for a comment of max's that took an entry up, as `take-ups.json` holds it."""
    entry: str
    comment: str
    slug: str
    title: str
    priority: int
    size: str
    brief: str
    criteria: list[str]


def read_take_ups(run: Path) -> list[TakeUp]:
    return [TakeUp(**one) for one in json.loads((run / TAKE_UPS).read_text())]


def take_up_problems(run: Path) -> list[str]:
    """Where synthesis's take-ups and its report disagree: each take-up answers an open comment of
    max's and names an entry whose State is taken up as its ticket; no entry is left to take up; and
    the run's changes name every open comment, as a ruling or as context."""
    try:
        take_ups = read_take_ups(run)
    except (ValueError, TypeError) as e:
        return [f"{TAKE_UPS} is no list of take-ups ({e})"]
    comments, current = run / "previous" / "comments.md", run / "previous" / "current.md"
    open_ids = re.findall(r"^- (C\d+),", comments.read_text(), flags=re.M) if comments.is_file() else []
    # an older run answered such a comment and left its entry for a session to file
    left = {e.id: m[1] for e in (report_page.load(current.read_text())[4] if current.is_file() else [])
            if (m := re.search(r"\bto take up, (C\d+)", e.state))}
    states = {e.id: e.state for e in report_page.load((run / "report.md").read_text())[4] if e.id}
    problems = [f"{t.slug} answers {t.comment}, which is no open comment of max's" for t in take_ups
                if t.comment not in open_ids and left.get(t.entry) != t.comment]
    problems += [f"{t.entry}'s State does not say `taken up as {t.slug}`" for t in take_ups
                 if f"taken up as {t.slug}" not in states.get(t.entry, "")]
    problems += [f"{eid}'s State is `{state}`, and the run files a take-up itself" for eid, state in states.items()
                 if re.search(r"\bto take up\b", state)]
    changes = (run / "changes.md").read_text()
    problems += [f"changes.md does not say how it read {c}" for c in open_ids if not re.search(rf"\b{c}\b", changes)]
    return problems


def file_take_ups(agent: Path, run: Path, until: datetime) -> str:
    """File each take-up's ticket, open, in the tracker `agent` holds, its brief opening on the entry,
    the report and max's comment; what refused one, or nothing. A ticket already filed for the same
    entry and comment stays as it is."""
    saved = agent / COMMENTS_PATH
    said = {c["id"]: c for c in (json.loads(saved.read_text()).get("comments", []) if saved.is_file() else [])}
    for t in read_take_ups(run):
        if not (comment := said.get(t.comment)):
            return f"{t.slug} takes up {t.comment}, which the page's comments do not hold"
        took = f"which max took up in his comment {t.comment} on its page"
        ticket = agent / "tickets" / f"{t.slug}.md"
        if ticket.is_file() and re.search(rf"^From the retro's {t.entry}, .*, {took}", ticket.read_text(), flags=re.M):
            continue  # filed by an earlier run that failed to commit, or an earlier attempt at this one
        quoted = "\n".join(f"> {line}".rstrip() for line in comment["text"].splitlines())
        opening = f"From the retro's {t.entry}, `{REPORT_PATH}` of {until.date()}, {took}, {comment['at'][:10]}:\n\n{quoted}"
        criteria = run / "take-ups" / f"{t.slug}.criteria.md"
        criteria.parent.mkdir(exist_ok=True)
        criteria.write_text("".join(f"- [ ] {c}\n" for c in t.criteria))
        done = subprocess.run([str(TRACKER), "new", t.slug, "--status", "open", "--priority", str(t.priority),
                               "--size", t.size, "--title", t.title, "--brief", "-", "--criteria", str(criteria),
                               "--message", f"file {t.slug}: max took up the retro's {t.entry} in {t.comment}"],
                              cwd=agent, input=f"{opening}\n\n{t.brief.strip()}\n", capture_output=True, text=True)
        if done.returncode != 0:
            return f"filing {t.slug}, which {t.comment} took up, was refused: {done.stderr.strip()}"
    return ""


def tell_hypervisor(take_ups: list[TakeUp], kind: Kind, repo: Path, agent: Path) -> tuple[bool, str]:
    """Ping the hypervisor with the tickets the run filed, for it to delegate: whether it was told, and the run log's line on it."""
    filed = ", ".join(f"{t.slug} ({t.entry}, {t.comment})" for t in take_ups)
    message = (f"The {kind.name} of {repo} filed tickets in {agent / 'tickets'}, each open since max's comment on the "
               f"report's page took its entry up: {filed}. Delegate each to an orchestrator of {repo}, which dispatches it.")
    if not (hv := shutil.which(HV)):
        return False, f"the hypervisor was not told of {filed}: no hv on PATH"
    done = subprocess.run([hv, "tell", "--ping", message], capture_output=True, text=True)
    if done.returncode != 0:
        return False, f"the hypervisor was not told of {filed}: hv tell exited {done.returncode}: {done.stderr.strip()}"
    return True, f"told the hypervisor of {filed}"


def link_tags(agent: Path) -> None:
    """Make each qualified tag on the report's page in `agent` a link to what it names, as the
    tracker and the reviews stand now, the report's own entries included. A review finding found
    only in another checkout stays text: the page is committed, and that worktree is removed once
    its ticket lands."""
    page = agent / qualified.RETRO / "report.html"
    cite = qualified.cites(agent)

    def in_agent(m: re.Match) -> qualified.Cited | None:
        found = cite(m)
        return None if found and found.path and Path(found.path).is_absolute() else found

    page.write_text(qualified.link_html(page.read_text(), in_agent, qualified.hrefs(agent, page)))


def restore(agent: Path, paths: list[str]) -> None:
    """Put each file back as HEAD has it, unstaged. Each step stands alone, and the file's text
    comes from the object store, not the index: what failed the commit is most often another
    process holding the index's lock, which fails a reset too."""
    for path in paths:
        subprocess.run(["git", "-C", str(agent), "reset", "--quiet", "--", path], capture_output=True)
        if (committed := blob(agent, path)) is None:
            (agent / path).unlink(missing_ok=True)
        else:
            (agent / path).write_bytes(subprocess.run(["git", "-C", str(agent), "cat-file", "blob", committed],
                                                      capture_output=True, check=True).stdout)


def blob(agent: Path, path: str) -> str | None:
    """The object id of `path` at HEAD, None when HEAD has no such file."""
    done = subprocess.run(["git", "-C", str(agent), "rev-parse", "--verify", "--quiet", f"HEAD:{path}"],
                          capture_output=True, text=True)
    return done.stdout.strip() or None


# ── command line ─────────────────────────────────────────────────────────────


@dataclass
class Args:
    repo: tyro.conf.Positional[Path]
    """The project the retro is for, whose agent repo at `agent/` holds its tracker and the report: the agents repo, which holds the mx plugin, for the workflow retro; any other for a repo retro, which reads every repo its `agent/repos.toml` lists beside it but one with `retro = false` or an agent repo of its own."""
    focus: str = ""
    """What max names for this run to look at: a pattern ("the tests are overbuilt"), which becomes one of a workflow retro's deep-dives, or a module or pain point, which directs the lens pass."""
    since: str = ""
    """The period's start, an ISO date or time, UTC where it names no offset; by default the end of the last run committed to the report, and for a repo retro's first run `--first-weeks` before its end. A run after a gap reads the whole gap, since the last report."""
    first_weeks: int = FIRST_WEEKS
    """How many weeks a repo retro's first run reads back, given no --since."""
    seed: list[Path] = field(default_factory=list)
    """Files the run's later stages read as earlier reports, beside those in git history; no two may share a name."""
    data: Path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "retro"
    """The retro's data directory, outside every git repo."""
    homes: list[Path] = field(default_factory=recording_homes)
    """The directories a base harness keeps a profile's sessions under, whose sessions the workflow retro reads every one of and a repo retro those worked in its repos; by default every one on this host that holds a session. The stages log in as the profile the environment names, whichever these are, so a retro of another profile's sessions is started with that profile in its environment too, as `workflow-retro` starts one."""
    after_merges: int = 0
    """Skip the run, exiting 3, unless it is due and not held, as above; due once its trunks took this many merges since the period's start. 0 runs it regardless."""
    resume: Path | None = None
    """An earlier run's directory: the run keeps its period, focus and seed, and picks up at the first stage that left out a file it owes."""
    model: str = ""
    """The model every stage of this run runs on, in place of each stage's own (`Stage.model`, in this file's stage table); a try on a cheaper model is `--model claude-sonnet-5-5`."""
    effort: str = ""
    """The effort every stage of this run runs at, in place of each stage's own."""


if __name__ == "__main__":
    caps = " or ".join(f"{n} run{'s' * (n > 1)} in {'a day' if days == 1 else f'{days} days'}" for n, days in CAPS)
    args = tyro.cli(Args, description=__doc__.format(backstop=BACKSTOP.days, caps=caps, untold=UNTOLD))
    run_retro(args.repo, args.data, args.homes, parse_time(args.since) if args.since else None, args.focus, args.seed,
              resume=args.resume, after_merges=args.after_merges, model=args.model, effort=args.effort, first_weeks=args.first_weeks)
