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
repo's code; it runs read-fresh, read-messages, follow-up, go-deep, the lens pass, prompting and synthesize. Any other project
gets a repo retro: it reads the commits, tickets and code of the project's repo and of every repo
its `agent/repos.toml` lists but one with `retro = false` and one with an agent repo of its own,
which its own tracker's retro reads, and the sessions of every profile that worked in those repos
(`retro_collect.Worked`); it runs read-fresh, read-messages, follow-up, the lens pass, prompting and synthesize. A run's
stages log in as the profile the environment names, as every session started here does; with --place, as the worker user's own
account, on a worker host (`placed.py`). Both kinds also read
the user's TODO files at the root of each repo whose git they read, as `retro_collect.py`'s docstring says.

A run's period starts where the last run committed to the report ended, or at --since; a
repo retro's first run, given no --since, takes the eight weeks before it (--first-weeks). Everything a run writes
but the report lives in its run directory, `<data>/<repo>/runs/<end of period>/`, outside every git
repo: what collect gathered, each stage's prompt, notes and output, and the new report. Each event
of a run is a line of `<data>/<repo>/runs.log`.

The stages run one after another, each a model run that may write only in the run directory, but for read-messages:
a script, `read_messages.py`, which has models without tools sort the user's messages of the last month.
The lens pass runs a repo's tests against probes it writes there, through `probe.py`, which sandboxes them.
Prompting puts messages of the user's to a model again, worded another way, through `replay.py`.
The first, read-fresh, may read nothing outside it either, and runs before the earlier reports are
copied into it, under `previous/`. A repo retro's stages read sessions as the digests in the run
directory alone: they may not read the session pages in its agent repos, and run no git command
there. A stage hands its reading to readers, each a model run it starts with `spawn` and waits on
with `job wait`, held to what the stage itself may do. They end with their stage, and `readers/<stage>/` then holds
the run and the output of each.

The commit's body is the why of each change synthesis made, its `changes.md`. The commit holds the report, its page, `report.html` beside it, which `report_page.py` builds from it,
what its part on how the user prompts draws, `prompting.json`, their quoted messages among it,
the patches of its prepared diffs, `diffs/<id>.patch`, in place of the last run's,
and the comments the user saved on the page, `report.html.state.json`, alone, and leaves whatever else is
staged in the agent repo staged. It is not made, and the report stays in the run directory, when the
agent repo is in the middle of a git operation, when the report or its page has
changes of its own there, or when the report was committed to while the run ran. Nothing is pushed.

Just before it, the run files a ticket, `open`, with `tracker new` in the agent repo, for each entry
a comment of the user's took up, as synthesis's `take-ups.json` lists them; a ticket the tracker refuses
leaves the report uncommitted, and a ticket already filed for the same entry and comment, by an
attempt that did not commit, stays as it is. Once committed, the run pings the hypervisor with `hv
tell --ping`, its `hv` the agents repo's `hypervisor/hv` beside this mx, or the one on PATH where
that is absent, naming the tickets for it to delegate; one it could not tell exits {untold}, and the
log's last line says why.

A run that ends without its commit, there, in collect or at a stage that failed, left out a file
it owes or wrote one that fails its check, exits 1, and its last line in the log says why. A run stopped by TERM, INT or HUP ends the
stage it is in, and whatever that stage started, before it exits, but for stages on another host, which go on there; one stopped during the commit lets the
commit finish. On Linux, a run killed outright takes a stage it runs here down with it, its readers included.

A new run given --after-merges N first checks whether it is due: when the trunks of the repos whose
code its lens pass reads took N merges since the period's start, or {backstop} days have passed
since it and one of its repos has a commit on any branch since. A run that is due is still held
until {apart} days after the project's last start in its log.
Resuming a run is no new start.
A run not due, or held, logs why it skipped and exits 3, having run no stage. With --check nothing runs and nothing is
logged: it prints {{"due": bool, "starts": bool, "why": str}}, a run that is due and held having "starts" false.

A run that ended without its commit, once collect had finished, is resumed with --resume and its
directory: it keeps the run's repo, period, focus and seed, picks up at the first stage that left
out a file it owes or wrote one that failed its check, and commits as any run does.

Examples:

    retro_run.py ~/repos/github/MaxWolf-01/agents
    retro_run.py ~/repos/github/MaxWolf-01/agents --after-merges 10
    retro_run.py ~/repos/github/MaxWolf-01/agents --after-merges 10 --check
    retro_run.py ~/repos/github/MaxWolf-01/agents --focus "the tests are overbuilt"
    retro_run.py ~/repos/github/MaxWolf-01/agents --since 2026-10-03 --seed ~/retro-2026-10/REPORT.md
    retro_run.py ~/.dotfiles --after-merges 10
    retro_run.py ~/.dotfiles --focus "the backup scripts"
    retro_run.py ~/work/helferline --after-merges 10 --homes <the work profile's directory>
    retro_run.py ~/repos/github/MaxWolf-01/agents --after-merges 10 --place personal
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
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import tyro

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "run-checks")]
import placed  # noqa: E402
import prompting  # noqa: E402
import report_page  # noqa: E402
import retro_collect  # noqa: E402
import qualified  # noqa: E402  what a qualified tag on the report's page names, which the page links
from base_harness import recording_homes  # noqa: E402
from in_step import underway_in  # noqa: E402
from retro_collect import git, parse_time, stamp  # noqa: E402
from retro_decisions import (  # noqa: E402
    APART, BACKSTOP, BUILT, DIFFS, DIFFS_PATH, FIRST_WEEKS, PATCHES, REPO, REPORT_PATH, SEND_AT_MOST, TAKE_UPS, WORKFLOW, Kind, Reach, Read, Stage, Terms,
    batches, code_of, commit_message, delegation, dirname, earlier_reports, environment, failure, filing, gate, held, kept_repos, launch, pack, period_start,
    picked_up, prompt_values, reach, resumed, stage_prompt, stages_command, stages_to_run, start_line, started, take_ups, told_line, unbuildable, uncommittable, uncommitted,
    went_wrong, why_started)

SKIPPED = 3  # the exit status of an --after-merges run that was not due, or was held
UNTOLD = 4  # the exit status of a run that committed and filed take-ups the hypervisor could not be told of
PAGE_PATH = f"{qualified.RETRO}/report.html"
CHARTS_PATH = f"{qualified.RETRO}/{prompting.CHARTS}"
COMMENTS_PATH = f"{qualified.RETRO}/report.html.state.json"  # the container hub writes it as the user comments on the page
TRACKER = HERE.parent / "tracker" / "tracker.py"
# The hypervisor's command, which a run tells of the tickets it filed: the agents repo's own, beside the mx this
# file is in, since a unit's PATH may lack the `~/bin` that links to it; `hv` on PATH for an installed plugin copy.
HV = str(OWN_HV) if (OWN_HV := HERE.parents[2] / "hypervisor" / "hv").is_file() else "hv"


def kind_of(repo: Path) -> Kind:
    return WORKFLOW if (repo / retro_collect.PLUGIN).exists() else REPO


# ── what runs ────────────────────────────────────────────────────────────────


def run_retro(repo: Path, data: Path, homes: Sequence[Path], since: datetime | None = None, focus: str = "",
              seed: Sequence[Path] = (), until: datetime | None = None, resume: Path | None = None,
              after_merges: int = 0, model: str = "", effort: str = "", first_weeks: int = FIRST_WEEKS,
              place: str | None = None, stages_only: bool = False,
              send_at_most: int = SEND_AT_MOST, unprompted: Sequence[Path] = (), check: bool = False) -> Path:
    """A whole retro on `repo`, or the rest of the one `resume` names; returns its run directory.
    The handlers of STOP are the caller's again afterwards, for a caller that goes on in the same
    process: a signal left ignored is inherited by every process it starts later, which no TERM then
    stops. `model` and `effort`, where given, replace every stage's own."""
    found = {s: signal.getsignal(s) for s in STOP}
    try:
        return retro(repo, data, homes, since, focus, seed, until, resume, after_merges, model, effort, first_weeks,
                     place, stages_only, send_at_most, unprompted, check)
    finally:
        for s, handler in found.items():
            signal.signal(s, handler)


def retro(repo: Path, data: Path, homes: Sequence[Path], since: datetime | None, focus: str,
          seed: Sequence[Path], until: datetime | None, resume: Path | None, after_merges: int,
          model: str = "", effort: str = "", first_weeks: int = FIRST_WEEKS, place: str | None = None, stages_only: bool = False,
          send_at_most: int = SEND_AT_MOST, unprompted: Sequence[Path] = (), check: bool = False) -> Path:
    repo = repo.expanduser().resolve()
    if not repo.is_dir():
        sys.exit(f"{repo} does not exist")
    if check and (not after_merges or resume):
        sys.exit("--check goes with --after-merges and without --resume")
    kind = kind_of(repo)
    agent = main_checkout(repo / "agent")
    runs = run_commits(agent)
    head = blob(agent, REPORT_PATH)
    seed = [Path(p).expanduser().resolve() for p in seed]
    if len({p.name for p in seed}) < len(seed):
        sys.exit("two seed files share a name; each is copied into previous/seed/ under its own")
    resume = resume and resume.expanduser().resolve()
    left = placed.still_out(data.expanduser().resolve() / repo.name.lstrip(".")) if place is not None else None
    unasked = picked_up(left, placed.host_of(left) if left else "", resume, since, focus, seed)
    if resume := resume or left:
        run = resume
        terms = resumed(run, reads(run)("run.json"), repo, agent / REPORT_PATH, head, since, focus, seed, (run / placed.RECORD).is_file())
        home = run.parent.parent
    else:
        until = until or datetime.now(UTC)
        start = period_start(kind, agent / REPORT_PATH, runs[0][1] if runs else None, until, since, first_weeks)
        terms = Terms(repo, start, until, focus, seed, head)
        home = data.expanduser() / repo.name.lstrip(".")
        run = home / "runs" / dirname(terms.until)
    retro_collect.refuse_inside_git(home)
    log = Log(home / "runs.log", run.name)
    if resume and (kept := kept_repos(reads(run)("run.json") or "{}")):
        listed, left_out, trunks = kept, [], {}
    elif kind is WORKFLOW:
        listed, left_out, trunks = [Path(p).expanduser().resolve() for p in read_list(agent / "retro" / "repos")], [], {}
    else:
        listed, left_out, trunks = retro_collect.planned(agent)
    repos = list(dict.fromkeys([repo, *listed]))

    def gated() -> tuple[str, str]:
        return gate(after_merges, retro_collect.merges(code_of(kind, repos), terms.since, trunks), terms.since, terms.until,
                    starts, retro_collect.latest_commit(repos, terms.since))

    starts = started(log.path.read_text() if log.path.is_file() else "")
    if check:
        retro_collect.refuse_unless_git(repos)
        due, held = gated()
        starts = []  # which alone hold a run that is due
        print(json.dumps({"due": bool(gated()[0]), "starts": not held, "why": due or held}))
        sys.exit()
    where = "the check whether it is due"
    try:
        retro_collect.refuse_unless_git(repos)
        due, held = due_or_held(run, unasked, None if resume else place, gated if after_merges and not resume else None)
        if held:
            log(f"skipped: {held}")
            sys.exit(SKIPPED)
        log(start_line(kind, terms, bool(resume), due))
        for s in STOP:
            signal.signal(s, on_stop)
        where = "collect"
        if not (run / "run.json").is_file():
            collect(kind, terms, run, home, list(homes), repos, agent, left_out, unprompted)
        values = prompt_values(kind, terms, run, agent, repos)
        within = reach(kind, repos, [d.resolve() for d in (agent, *(r / "agent" for r in repos if (r / "agent" / ".git").exists()))])
        where = "the stages on another host"
        stages_elsewhere(kind, run, place, unasked, log, lambda host: send_stages(host, run, home, agent, within, terms, model, effort, send_at_most, log))
        for stage in stages_to_run(kind, bool(resume) or place is not None, reads(run), model, effort):
            where = stage.name
            if not stage.fresh and not (run / "previous").exists():
                write_previous(run, agent, runs, terms.seed)
            if failed := run_stage(stage, run, values, within, dict(zip(retro_collect.repo_names(repos), repos))):
                log(f"failed: {stage.name} {failed}; its output is {run / stage.name}.log")
                sys.exit(1)
            log(f"{stage.name} done")
        if stages_only:
            log(f"stages done; the report is {run / 'report.md'}")
            return run
    except Stopped as stop:
        log(stopped_line(run, stop.signal, where))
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
    land(agent, run, terms, kind, log)
    return run


def due_or_held(run: Path, unasked: bool, place: str | None, gated: Callable[[], tuple[str, str]] | None) -> tuple[str, str]:
    """Why `run` is due, empty where nobody asks, and "", or "" and why it skips. `gated` is the --after-merges gate and
    `place` the account a new run's stages need a free host on, None where the run has none."""
    if unasked and placed.waited_for(run):
        return "", "another retro is waiting for this run's stages"
    due, held = gated() if gated else ("", "")
    if not held and place is not None and not placed.free_host(place):
        return "", f"no worker host on {place} was free"
    return due, held


def stopped_line(run: Path, sig: signal.Signals, where: str) -> str:
    if (run / placed.RECORD).is_file():
        return f"stopped: {sig.name}; the stages go on on {placed.host_of(run)}, and the next run with --place brings them back"
    return f"stopped: {sig.name} during {where}, which ended with it; the run's directory is {run}"


def stages_elsewhere(kind: Kind, run: Path, place: str | None, last_try: bool, log: Log, start: Callable[[str], None]) -> None:
    """Bring back the stages of `run` that are on another host; then, given `place`, have a host run those
    still missing. Exits, the run's log saying why, when they ended without finishing."""
    def lacking() -> list[Stage]:
        return stages_to_run(kind, True, reads(run), "", "")

    while (out := (run / placed.RECORD).is_file()) or (place is not None and lacking()):
        if not out:
            if not (host := placed.free_host(place)):
                sys.exit(f"no worker host on {place} was free; --resume {run} --place {place} goes on")
            start(host)
            log(f"stages started on {host}")
        host = placed.host_of(run)
        ended = placed.bring_back(run, last_try)
        log.take_in(ended.logged(run.name))
        if failed := ended.failed(host, lacking()):
            log(f"failed: {failed}")
            sys.exit(1)
        last_try = False


def send_stages(host: str, run: Path, home: Path, agent: Path, within: Reach, terms: Terms, model: str, effort: str,
                at_most: int, log: Log) -> None:
    """Start the stages `run` still lacks on `host`, on the repos they may read here."""
    comments = agent / COMMENTS_PATH  # the hub saves them uncommitted, so no clone holds them
    placed.send(host, run, home.name, [d for d in within.read if (d / ".git").exists()],
                [*terms.seed, *([comments] if comments.is_file() else [])], stages_command(terms.repo, run, model, effort), at_most, log)


def land(agent: Path, run: Path, terms: Terms, kind: Kind, log: Log) -> None:
    """Commit the report of a run whose stages are done, and tell the hypervisor of the tickets it
    filed; exits when it did not commit, or could tell nobody."""
    try:
        refused = commit_report(agent, run, terms, kind)
    except Exception as e:
        log(f"failed: the commit: {failure(e)}; the report stays in {run}")
        raise
    if refused:
        log(f"not committed: {refused}; the report stays in {run}")
        sys.exit(1)
    log(f"committed {git(agent, 'rev-parse', '--short', 'HEAD').strip()} in {agent}")
    if asked := take_ups((run / TAKE_UPS).read_text()):
        untold = tell_hypervisor(delegation(asked, kind, terms.repo, agent))
        log(told_line(asked, untold))
        if untold:
            sys.exit(UNTOLD)


def collect(kind: Kind, terms: Terms, run: Path, home: Path, homes: list[Path], repos: list[Path], agent: Path,
            left_out: list[Path], unprompted: Sequence[Path]) -> None:
    """Stage 1, by script: the sessions the kind reads, the git records and tickets, the workflow
    retro's permission data, and the files the period's commits touched where the lens pass reads."""
    retro_collect.collect_sessions(terms.since, terms.until, run, home / "digest-cache", homes, repos, agent=agent,
                                   worked=None if kind is WORKFLOW else retro_collect.Worked.of(repos, left_out), unprompted=unprompted)
    if kind is WORKFLOW:
        retro_collect.collect_permissions(run, homes)
    rows = [json.loads(line) for line in (run / "sessions.jsonl").read_text().splitlines()]
    (run / "batches.json").write_text(json.dumps(batches(rows, lambda digest: (run / digest).stat().st_size), indent=1) + "\n")
    talks = [str(p.relative_to(run)) for p in sorted((run / "prompting").glob("*.md"))]
    (run / prompting.BATCHES).write_text(json.dumps(pack("month", talks, lambda talk: (run / talk).stat().st_size), indent=1) + "\n")
    code = code_of(kind, repos)
    retro_collect.collect_touched(terms.since, terms.until, run, code)
    # What a resumed run keeps; written last, so its presence says collect finished.
    (run / "run.json").write_text(terms.kept({name: r for r, name in zip(repos, retro_collect.repo_names(repos)) if r in code}, repos))


def reads(run: Path) -> Read:
    return lambda name: (run / name).read_text() if (run / name).is_file() else None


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

    def take_in(self, lines: Sequence[str]) -> None:
        """Lines this run logged on another host."""
        for line in lines:
            print(line, file=sys.stderr)
        with self.path.open("a") as f:
            f.writelines(f"{line}\n" for line in lines)


def read_list(path: Path) -> list[str]:
    """A list file's entries, one per line, `#` starting a comment; exits when the file is missing."""
    if not path.is_file():
        sys.exit(f"{path} is missing")
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.lstrip().startswith("#")]


# ── the stages ───────────────────────────────────────────────────────────────


def run_stage(stage: Stage, run: Path, values: dict[str, str], within: Reach, repos: Mapping[str, Path]) -> str:
    """One stage, a model run from its prompt filled in with `values`, or a script; what went wrong, or nothing. Its readers end with it.
    `repos` is the run's repos by their names in its directory."""
    prompt = ""
    if stage.prepares:  # a stage that ran before can delete none of what it prepared then
        shutil.rmtree(run / DIFFS, ignore_errors=True)
    if not stage.script:
        prompt = stage_prompt(stage, *((HERE / "stages" / f"{name}.md").read_text() for name in (stage.name, "readers")), values)
        (run / "prompts").mkdir(exist_ok=True)
        (run / "prompts" / f"{stage.name}.md").write_text(prompt)
    limits = held(stage, run, within)
    log = run / f"{stage.name}.log"  # there already where the stage ran before
    because = why_started(stage, log.exists(), reads(run))
    with log.open("w") as out, readers_place() as place:
        env = {**os.environ, **environment(limits, place, os.environ["PATH"])}
        # A session of its own, so a signal meant for the run (a closed terminal's HUP, a Ctrl-C) reaches
        # the stage only through `end`, which `model-runs` turns into the model run's end.
        process = subprocess.Popen(launch(stage, run, limits, place, because), cwd=run, stdin=subprocess.PIPE, stdout=out,
                                   stderr=subprocess.STDOUT, text=True, start_new_session=True,
                                   preexec_fn=dies_with(os.getpid()), env=env)
        try:
            process.communicate(prompt)
        except Stopped:
            end(process)
            raise
        finally:
            end_readers(place, env)
            keep(place, run / "readers" / stage.name)
    if stage.prepares and process.returncode == 0:  # one cut off leaves BUILT, by which --resume knows what failed before
        build_patches(run, repos)
    return went_wrong(stage, process.returncode, reads(run))


def build_patches(run: Path, repos: Mapping[str, Path]) -> None:
    """Build the patch of each prepared diff under DIFFS into PATCHES, and say in BUILT of each why it has none."""
    shutil.rmtree(run / PATCHES, ignore_errors=True)
    (run / PATCHES).mkdir()
    built = {}
    for entry in sorted((run / DIFFS).glob("*")):
        held = sorted(d.name for d in entry.iterdir()) if entry.is_dir() else []
        if why := unbuildable(held, repos):
            built[entry.name] = why
            continue
        try:
            repo = repos[held[0]]
            diff = diff_of(entry / held[0], repo)
        except subprocess.CalledProcessError as e:
            built[entry.name] = f"is no change git can make a patch of: {e.stderr.decode(errors='replace').strip()}"
            continue
        if not diff:
            built[entry.name] = f"changes nothing in {held[0]}"
            continue
        built[entry.name] = ""
        # above the diff, where `git apply` passes over it
        opening = f"The retro's {entry.name}, prepared against {repo} at {git(repo, 'rev-parse', '--short', 'HEAD').strip()}: git -C {repo} apply <this file>\n\n"
        (run / PATCHES / f"{entry.name}.patch").write_bytes(opening.encode() + diff)
    (run / BUILT).write_text(json.dumps(built) + "\n")


def diff_of(files: Path, repo: Path) -> bytes:
    """What `git apply` takes to give `repo`, as its HEAD stands, the files under `files`, each at its path there.
    The index and the objects it takes are in a directory of its own, so nothing is written into the repo."""
    with tempfile.TemporaryDirectory() as scratch:
        objects = Path(scratch) / "objects"
        objects.mkdir()
        env = {**os.environ, "GIT_INDEX_FILE": f"{scratch}/index", "GIT_OBJECT_DIRECTORY": str(objects),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip()}

        def scratch_git(*args: str) -> bytes:
            return subprocess.run(["git", "-C", str(repo), "--literal-pathspecs", *args], check=True, capture_output=True, env=env).stdout

        scratch_git("read-tree", "HEAD")
        for file in sorted(f for f in files.rglob("*") if f.is_file()):
            path = file.relative_to(files).as_posix()
            mode = scratch_git("ls-files", "--stage", "--", path)[:6].decode() or "100644"
            blob = scratch_git("hash-object", "-w", "--no-filters", str(file)).decode().strip()
            scratch_git("update-index", "--add", "--cacheinfo", f"{mode},{blob},{path}")
        # not `git diff`, which takes the user's settings, a prefix `git apply` cannot read among them
        return scratch_git("diff-index", "--cached", "--patch", "--binary", "HEAD")


@contextmanager
def readers_place() -> Iterator[Path]:
    """A directory for one stage's readers, which holds their runs, their jobs and the socket of a tmux server for those. The
    server is the run's own child, so it and every job on it end with the run, one killed outright included, and the jobs see
    the run's own file system where that is not the host's (a server already running on the host would start them in its own)."""
    # Of a short path, since a socket's is at most 107 bytes. A job's last writes can come as it is removed.
    with tempfile.TemporaryDirectory(prefix="retro-", ignore_cleanup_errors=True) as scratch:
        place = Path(scratch)
        (place / "readers").mkdir()
        socket, settings = place / "tmux", place / "tmux.conf"
        # `job` types a line of bash into a new pane, and a zsh without its files asks a question there first.
        settings.write_text(f"set -g default-shell {shutil.which('bash')}\n")
        server = subprocess.Popen(["tmux", "-D", "-S", str(socket), "-f", str(settings)], stdin=subprocess.DEVNULL,
                                  start_new_session=True, preexec_fn=dies_with(os.getpid()))
        try:
            while not socket.exists():  # tmux tells nobody when it listens
                if server.poll() is not None:
                    raise RuntimeError(f"tmux exited {server.returncode} before a reader could run on it")
                time.sleep(0.01)
            yield place
        finally:
            end(server)


def end_readers(place: Path, env: dict[str, str]) -> None:
    """Stop the readers still running, each of which writes its line in the model run log as it ends."""
    for meta in sorted(place.glob("jobs/*/meta")):
        if not meta.with_name("status").exists():
            subprocess.run(["job", "stop", meta.parent.name], env=env, capture_output=True)


def keep(place: Path, into: Path) -> None:
    """The runs of a stage's readers and what each printed, for the run directory."""
    shutil.copytree(place / "readers", into, dirs_exist_ok=True)
    for log in place.glob("jobs/*/log"):
        (into / log.parent.name).mkdir(exist_ok=True)
        shutil.copy(log, into / log.parent.name / "log")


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
    parent-death signal. `model-runs` ends the model run on TERM, with every process the model started."""
    def arm() -> None:  # pragma: no cover: runs in the forked stage process before exec, which coverage cannot see; test_a_run_stopped_or_killed_ends_the_stage_it_is_in[killed] holds it
        if LIBC is not None:
            LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGTERM)
            if os.getppid() != parent:  # the run died before the signal was armed
                os.kill(os.getpid(), signal.SIGTERM)
    return arm


def end(process: subprocess.Popen, grace: float = 60) -> None:
    """TERM a process of the run's and wait for it, KILL once `grace` seconds have passed."""
    process.terminate()
    try:
        process.wait(grace)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


# ── the earlier reports ──────────────────────────────────────────────────────


def run_commits(agent: Path) -> list[tuple[str, datetime]]:
    """The commits a run made of the report, newest first, each with the end of its period."""
    out = git(agent, "log", "--format=%H %(trailers:key=Retro-until,valueonly,separator=)", "--", REPORT_PATH)
    return [(sha, parse_time(until)) for sha, until in (line.split(" ", 1) for line in out.splitlines()) if until]


def write_previous(run: Path, agent: Path, runs: list[tuple[str, datetime]], seed: list[Path]) -> None:
    """`previous/`: what `earlier_reports` puts there, of the report and the last three runs, and the
    seed, the reports a first run takes as its previous ones, under `seed/`. Built beside it and renamed
    into place, so a `previous/` a stopped run left is whole."""
    previous = run / "previous.partial"
    shutil.rmtree(previous, ignore_errors=True)
    previous.mkdir()
    current = git(agent, "show", f"HEAD:{REPORT_PATH}") if blob(agent, REPORT_PATH) else ""
    comments = report_page.open_comments((agent / REPORT_PATH).read_text(), report_page.versions(agent / REPORT_PATH), saved_comments(agent)) if current else ""
    reports = {until: git(agent, "show", f"{sha}:{REPORT_PATH}") for sha, until in runs[:3]}
    for name, text in earlier_reports(current, comments, reports).items():
        (previous / name).write_text(text)
    if seed:
        (previous / "seed").mkdir()
        for path in seed:
            shutil.copy(path, previous / "seed" / path.name)
    previous.rename(run / "previous")


def saved_comments(agent: Path) -> dict | None:
    """What the container hub saved of the user's comments on the page, None where they made none."""
    saved = agent / COMMENTS_PATH
    return json.loads(saved.read_text()) if saved.is_file() else None


# ── the commit ───────────────────────────────────────────────────────────────


def commit_report(agent: Path, run: Path, terms: Terms, kind: Kind) -> str:
    """Copy the run's report and its prepared diffs, in place of the last run's, into the report's directory, build its page
    there, and commit those with the page's comments alone. Why nothing was committed, or nothing."""
    patches = {f"{DIFFS_PATH}/{eid}.patch": run / PATCHES / f"{eid}.patch" for eid in json.loads(reads(run)(BUILT) or "{}")}
    last = git(agent, "ls-tree", "--name-only", "HEAD", f"{DIFFS_PATH}/").splitlines()
    written = [REPORT_PATH, PAGE_PATH, CHARTS_PATH, *sorted({*patches, *last})]
    paths = list(written)
    if refused := (uncommittable(agent, terms.base, underway_in(agent), blob(agent, REPORT_PATH),
                                 git(agent, "status", "--porcelain", "--", *paths))
                   or file_take_ups(agent, run, terms.until)):
        return refused
    (agent / qualified.RETRO).mkdir(parents=True, exist_ok=True)
    try:
        shutil.copy(run / "report.md", agent / REPORT_PATH)
        shutil.copy(run / prompting.CHARTS, agent / CHARTS_PATH)
        for path in last:
            (agent / path).unlink(missing_ok=True)
        for path, patch in patches.items():
            (agent / DIFFS_PATH).mkdir(exist_ok=True)
            shutil.copy(patch, agent / path)
        # the page reads the report's history beside it, so it is built where the report is committed
        report_page.render(agent / REPORT_PATH, agent / PAGE_PATH)
        link_tags(agent)
        if (agent / COMMENTS_PATH).is_file():
            paths.append(COMMENTS_PATH)
        # `--only` stages a tracked file itself, so a commit that fails leaves it unstaged; a first
        # run's files, untracked, need the add.
        if new := [path for path in paths if blob(agent, path) is None]:
            git(agent, "add", "--", *new)
        git(agent, "commit", "--quiet", "--only", "-m", commit_message(kind, terms, (run / "changes.md").read_text()), "--", *paths)
    except Exception as e:
        restore(agent, written)
        subprocess.run(["git", "-C", str(agent), "reset", "--quiet", "--", COMMENTS_PATH], capture_output=True)
        return uncommitted(e)
    return ""


# ── the user's take-ups ──────────────────────────────────────────────────────


def file_take_ups(agent: Path, run: Path, until: datetime) -> str:
    """File each take-up's ticket, open, in the tracker `agent` holds; what refused one, or nothing."""
    comments = (saved_comments(agent) or {}).get("comments", [])
    for t in take_ups((run / TAKE_UPS).read_text()):
        ticket = agent / "tickets" / f"{t.slug}.md"
        file = filing(t, comments, ticket.read_text() if ticket.is_file() else "", until)
        if file == "":
            continue
        if isinstance(file, str):
            return file
        criteria = run / "take-ups" / f"{t.slug}.criteria.md"
        criteria.parent.mkdir(exist_ok=True)
        criteria.write_text(file.criteria)
        done = subprocess.run([str(TRACKER), "new", *file.args, "--brief", "-", "--criteria", str(criteria)],
                              cwd=agent, input=file.brief, capture_output=True, text=True)
        if done.returncode != 0:
            return f"filing {t.slug}, which {t.comment} took up, was refused: {done.stderr.strip()}"
    return ""


def tell_hypervisor(message: str) -> str:
    """Ping the hypervisor with `message`; why it could not be told, or nothing."""
    if not (hv := shutil.which(HV)):
        return "no hv on PATH"
    done = subprocess.run([hv, "tell", "--ping", message], capture_output=True, text=True)
    return f"hv tell exited {done.returncode}: {done.stderr.strip()}" if done.returncode != 0 else ""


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
    """What the user names for this run to look at: a pattern ("the tests are overbuilt"), which becomes one of a workflow retro's deep-dives, or a module or pain point, which directs the lens pass."""
    since: str = ""
    """The period's start, an ISO date or time, UTC where it names no offset; by default the end of the last run committed to the report, and for a repo retro's first run `--first-weeks` before its end. A run after a gap reads the whole gap, since the last report."""
    first_weeks: int = FIRST_WEEKS
    """How many weeks a repo retro's first run reads back, given no --since."""
    seed: list[Path] = field(default_factory=list)
    """Files the run's later stages read as earlier reports, beside those in git history; no two may share a name."""
    data: Path = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "retro"
    """The retro's data directory, outside every git repo."""
    homes: list[Path] = field(default_factory=recording_homes)
    """The directories a base harness keeps a profile's sessions under, whose sessions the workflow retro reads every one of and a repo retro those worked in its repos; by default every one on this host that holds a session. Without --place the stages log in as the profile the environment names, whichever these are, so a retro of another profile's sessions is started with that profile in its environment too."""
    unprompted: list[Path] = field(default_factory=lambda: [Path(p) for p in os.environ.get("RETRO_UNPROMPTED", "").split(":") if p])
    """Directories whose sessions the part on how the user prompts leaves out, since that part commits their messages: a project, a directory of projects, or one of --homes. By default those RETRO_UNPROMPTED names, `:` between them. The rest of the retro reads these sessions as any other."""
    after_merges: int = 0
    """Skip the run, exiting 3, unless it is due and not held, as above; due once its trunks took this many merges since the period's start. 0 runs it regardless."""
    check: bool = False
    """Say whether the run --after-merges gates would start now, and start none, as above."""
    resume: Path | None = None
    """An earlier run's directory: the run keeps its period, focus and seed, and picks up at the first stage that left out a file it owes."""
    model: str = ""
    """The model every stage of this run runs on, in place of each stage's own (`Stage.model`, in the stage table of `retro_decisions.py`); a try on a cheaper model is `--model claude-sonnet-5-5`. The models that sort the user's messages, which `read_messages.py` names, stay."""
    place: str | None = None
    """Run the stages on a worker host that `hosts place` names for this account, with collect and the commit here. The host holds the digests, and a clone of each repo the stages read, for as long as they run, and keeps a copy of each repo for the next run (`placed.py`). This host may sleep or shut down meanwhile: the next run given --place brings back the stages an earlier one left there and commits their report, and starts none of its own."""
    send_at_most: int = SEND_AT_MOST
    """The most a run given --place sends to its host, in MB before compression. The log says how much there is to send, which is what the host does not hold yet: one with more ends there, nothing sent, and --resume with the same --place and a higher number goes on with it."""
    stages_only: bool = False
    """End once the stages are done: the report stays in the run directory, uncommitted, for a later --resume to commit."""
    effort: str = ""
    """The effort every stage of this run runs at, in place of each stage's own."""


if __name__ == "__main__":
    args = tyro.cli(Args, description=__doc__.format(backstop=BACKSTOP.days, apart=APART.days, untold=UNTOLD))
    run_retro(args.repo, args.data, args.homes, parse_time(args.since) if args.since else None, args.focus, args.seed,
              resume=args.resume, after_merges=args.after_merges, model=args.model, effort=args.effort, first_weeks=args.first_weeks,
              place=args.place, stages_only=args.stages_only, send_at_most=args.send_at_most, unprompted=args.unprompted, check=args.check)
