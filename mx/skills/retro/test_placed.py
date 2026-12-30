"""Checks for a retro whose stages run on a worker host (`retro_run.py --place`). What it decides is
test_retro_decisions.py's; the two waits enter at `placed.free_host` and `placed.wait`, given what answers and the clock.
What a run makes of what `placed` answers enters at `retro_run`'s own functions, `placed` standing in.

The full-path checks go through the command: a scratch home with the project in it, and a worker host that is a second
home on this machine, reached by a stand-in `ssh` that runs what it is handed there, `rsync`'s own remote side included.
`hosts` and `host-slots` are stand-ins too. Their oracles are git's record of the agent repo, what the stub `claude`
recorded of where it ran and what it found there, the run log, and the bytes `rsync` handed to `ssh`."""

import fcntl
import itertools
import json
import os
import random
import select
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest

import placed
import retro_decisions
import retro_run
from retro_checks import FIRST, SINCE, SLOW_SUITE, Transcript, git, last_logged

SSH = r"""#!/usr/bin/env bash
# `tee -a`, since the one of uutils 0.10.0, Ubuntu's, panics on a pipe that is read in parts (src/uu/tee/src/tee.rs:188).
COPY='import os, signal, sys
signal.signal(signal.SIGPIPE, signal.SIG_DFL)
with open(sys.argv[1], "ab", 0) as kept:
    while part := os.read(0, 65536):
        kept.write(part)
        sys.stdout.buffer.write(part)
        sys.stdout.buffer.flush()'
while [[ $1 = -* ]]; do case $1 in -l|-o) shift 2 ;; *) shift ;; esac; done
host=$1; shift
echo "${host#*@}" >> "$STUB_LOG/reached"
[ -e "$STUB_LOG/down" ] && { echo "ssh: connect to host $host: No route to host" >&2; exit 255; }
cd "$WORKER" && export HOME=$WORKER
case $* in *"rsync --server"*)
    echo >> "$STUB_LOG/copies"
    [ "$(wc -l < "$STUB_LOG/copies")" = "$FAILING_COPY" ] && { echo "rsync: [Receiver] mkstemp failed: No space left on device (28)" >&2; exit 11; }
    sh -c "$*" < <(exec python3 -c "$COPY" "$STUB_LOG/sent"); exit ;; esac
sh -c "$*"  # no exec: what runs on a host outlives the ssh that started it
"""
HOSTS = r"""#!/usr/bin/env bash
[ "$1" = targets ] && { echo '[{"target": "agent@box", "account": "personal"}, {"target": "max@laptop", "account": null}]'; exit; }
echo "$*" >> "$STUB_LOG/hosts"
[ -e "$STUB_LOG/answers" ] || { printf 'max@laptop\tnot isolated\nagent@box\tisolated\n'; exit; }
IFS= read -r line < "$STUB_LOG/answers"; sed -i 1d "$STUB_LOG/answers"
printf "${line#* }"; exit "${line%% *}"
"""
# A machine whose slots are all held at the first take, and never again.
SLOTS = r"""#!/usr/bin/env bash
echo "$1" >> "$STUB_LOG/slots"
[ "$(wc -l < "$STUB_LOG/slots")" -gt 1 ] || exit 3
"""
LAPTOP_ALONE = "0 max@laptop\\tnot isolated\\n\n"  # a line of `answers`: the exit status, then what is printed
TARGETS = '[{"target": "agent@box", "account": "personal"}, {"target": "max@laptop", "account": null}]'
TREE = "agents-2026-10-12T020000Z"


def test_a_run_waits_an_hour_for_a_free_host_and_says_so(capsys: pytest.CaptureFixture) -> None:
    laptop_alone, now = (0, "max@laptop\tnot isolated\n"), [0.0]
    answers = iter([(3, ""), laptop_alone, (0, "max@laptop\tnot isolated\nagent@box\tisolated\n")])

    def hosts(*args: str) -> tuple[int, str]:
        return (0, TARGETS) if args[0] == "targets" else next(answers)

    def sleep(seconds: float) -> None:
        now[0] += seconds

    assert placed.free_host("personal", hosts, sleep, lambda: now[0]) == "agent@box"
    assert now[0] == 120 and "no worker host on personal is free" in capsys.readouterr().err
    answers = itertools.repeat(laptop_alone)
    assert placed.free_host("personal", hosts, sleep, lambda: now[0]) == ""
    assert 3600 <= now[0] - 120 <= 3720


def test_a_wait_outlasts_a_connection_that_drops_after_hours_and_ends_after_an_hour_of_silence() -> None:
    now, tries = [0.0], []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    def ask(*seconds: float, then: str | None) -> Callable[[], str | None]:
        """Each connection holds so many seconds and drops; after those, every try has `then` for an answer."""
        held = iter(seconds)

        def one() -> str | None:
            tries.append(now[0])
            if (took := next(held, None)) is None:
                return then
            now[0] += took
            return None
        return one

    assert placed.wait(ask(7200, 5, 7200, then="done\n0\n"), sleep, lambda: now[0]) == "done\n0\n"
    assert len(tries) == 4
    started = now[0]
    assert placed.wait(ask(7200, then=None), sleep, lambda: now[0]) is None
    assert 3600 <= now[0] - started - 7200 <= 3720, "counted from when the connection dropped"


@pytest.fixture
def a_run(tmp_path: Path) -> Path:
    """The directory of a run whose stages are on a worker host, all of them still to do."""
    run = tmp_path / "data/agents/runs" / TREE.removeprefix("agents-")
    run.mkdir(parents=True)
    (run / placed.RECORD).write_text(json.dumps({"host": "agent@box", "tree": TREE}))
    (run / "batches.json").write_text("[]")
    return run


@pytest.fixture
def log(a_run: Path) -> retro_run.Log:
    return retro_run.Log(a_run.parent.parent / "runs.log", a_run.name)


def done(run: Path) -> None:
    """What the stages owe, written."""
    for stage in retro_decisions.WORKFLOW.stages:
        for name in stage.owes:
            (run / name).parent.mkdir(exist_ok=True)
            (run / name).write_text("{}" if name == "prompting.json" else "[]")


def test_a_run_skips_where_another_waits_for_it_or_it_is_not_due_or_no_host_is_free(a_run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(placed, "free_host", {"personal": "agent@box", "work": ""}.get)
    held = retro_run.due_or_held
    assert held(a_run, True, "personal", lambda: ("12 merges", "")) == ("12 merges", "")
    assert held(a_run, False, None, None) == ("", "")
    assert held(a_run, True, "work", lambda: ("", "2 of 10 merges")) == ("", "2 of 10 merges")
    assert held(a_run, True, "work", lambda: ("12 merges", "")) == ("", "no worker host on work was free")
    with (a_run / placed.RECORD).open() as other:
        fcntl.flock(other, fcntl.LOCK_EX)
        assert held(a_run, True, "personal", None) == ("", "another retro is waiting for this run's stages")
        assert held(a_run, False, "personal", None) == ("", ""), "a resume asked for it, and is refused as it brings the stages back"


def test_a_stopped_run_says_whether_its_stages_go_on(a_run: Path) -> None:
    assert "TERM; the stages go on on agent@box" in retro_run.stopped_line(a_run, signal.SIGTERM, "synthesize")
    (a_run / placed.RECORD).unlink()
    assert "TERM during synthesize, which ended with it" in retro_run.stopped_line(a_run, signal.SIGTERM, "synthesize")


def test_stages_a_full_host_gave_back_are_sent_to_the_next_free_one(a_run: Path, log: retro_run.Log, monkeypatch: pytest.MonkeyPatch) -> None:
    """The log takes in what they logged there."""
    line, last_tries, ends = f"2026-10-12T03:00:00Z {a_run.name} read-fresh done", [], iter(["full", "0"])

    def bring_back(run: Path, last_try: bool) -> retro_decisions.Ended:
        last_tries.append(last_try)
        (run / placed.RECORD).unlink()
        if (status := next(ends)) == "0":
            done(run)
        return retro_decisions.Ended(line if status == "0" else "", status)

    def start(host: str) -> None:
        (a_run / placed.RECORD).write_text(json.dumps({"host": host, "tree": TREE}))

    monkeypatch.setattr(placed, "bring_back", bring_back)
    monkeypatch.setattr(placed, "free_host", lambda account: "agent@crate")
    retro_run.stages_elsewhere(retro_decisions.WORKFLOW, a_run, "personal", True, log, start)
    assert last_tries == [True, False], "given up on silence only where an earlier run left them"
    said = log.path.read_text().splitlines()
    assert said[0].endswith("stages started on agent@crate") and said[1:] == [line]


@pytest.mark.parametrize(("status", "why"), [("1", "exited 1: no quota"), ("gone", "left nothing there: no quota")])
def test_stages_that_ended_unfinished_there_fail_the_run(
        a_run: Path, log: retro_run.Log, monkeypatch: pytest.MonkeyPatch, status: str, why: str) -> None:
    monkeypatch.setattr(placed, "bring_back", lambda run, last_try: retro_decisions.Ended("no quota", status))
    with pytest.raises(SystemExit) as ended:
        retro_run.stages_elsewhere(retro_decisions.WORKFLOW, a_run, "personal", False, log, lambda host: pytest.fail("started again"))
    assert ended.value.code == 1 and log.path.read_text().endswith(f"failed: the stages on agent@box {why}\n")


def test_a_resumed_run_that_finds_no_free_host_says_how_to_go_on(a_run: Path, log: retro_run.Log, monkeypatch: pytest.MonkeyPatch) -> None:
    (a_run / placed.RECORD).unlink()
    monkeypatch.setattr(placed, "free_host", lambda account: "")
    with pytest.raises(SystemExit, match=f"--resume {a_run} --place personal goes on"):
        retro_run.stages_elsewhere(retro_decisions.WORKFLOW, a_run, "personal", False, log, lambda host: pytest.fail("started"))


def test_the_stages_are_sent_with_the_repos_they_read_and_max_s_uncommitted_comments(
        a_run: Path, log: retro_run.Log, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple] = []
    monkeypatch.setattr(placed, "send", lambda *args: sent.append(args))
    agent, seed = tmp_path / "agent", tmp_path / "seed.md"
    (agent / ".git").mkdir(parents=True)
    (agent / "retro").mkdir()
    terms = retro_decisions.Terms(tmp_path, SINCE, FIRST, "", [seed], None)
    within = retro_decisions.Reach([agent, tmp_path / "homes"], [], [])
    for comments in ([], [agent / retro_run.COMMENTS_PATH]):
        for path in comments:
            path.write_text("{}")
        retro_run.send_stages("agent@box", a_run, a_run.parent.parent, agent, within, terms, "claude-sonnet-5-5", "medium", 500, log)
        host, run, name, repos, files, command, at_most, _ = sent.pop()
        assert (host, run, name, at_most) == ("agent@box", a_run, "agents", 500)
        assert (repos, files) == ([agent], [seed, *comments])
        assert command == ["skills/retro/retro_run.py", str(tmp_path), "--resume", str(a_run), "--stages-only", "--model", "claude-sonnet-5-5", "--effort", "medium"]


@pytest.fixture
def worker(tmp_path: Path, stub: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The worker user's home on the other host, with this machine's own uv cache, so the run there fetches nothing."""
    home = tmp_path / "worker"
    home.mkdir()
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("UV_CACHE_DIR", subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=True).stdout.strip())
    for name, text in {"ssh": SSH, "hosts": HOSTS, "host-slots": SLOTS}.items():
        (stub / "bin" / name).write_text(text)
        (stub / "bin" / name).chmod(0o755)
    monkeypatch.setenv("WORKER", str(home))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    return home


@pytest.fixture
def mine(tmp_path: Path, repo: Path, worker: Path) -> Path:
    """The agents repo in max's home, which the stand-ins lie outside of, as the worker's home does."""
    mine = repo.rename(tmp_path / "home/agents")
    commit(mine / "agent", {"retro/repos": f"{mine}\n"}, "the repos")
    return mine


def commit(repo: Path, files: dict[str, str], message: str) -> None:
    """Those files alone, whatever else is staged."""
    for name, text in files.items():
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text)
    git(repo, "add", "--", *files)
    git(repo, "commit", "-q", "-m", message, "--only", "--", *files)


def command(mine: Path, *args: str) -> list[str]:
    Transcript(mine.parent / ".claude/projects", "/home/u/elsewhere", FIRST - timedelta(days=2)).says("why is the suite so slow").answers(
        "Looking.").calls("Read", {"file_path": str(mine / "key")}, "a key")
    return [sys.executable, retro_run.__file__, str(mine), "--data", str(mine.parent / "data"), *args]


def ran(mine: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command(mine, *args), capture_output=True, text=True, timeout=600)


def run_of(mine: Path) -> Path:
    return next((mine.parent / f"data/{mine.name.lstrip('.')}/runs").glob("*Z"))


def left(mine: Path) -> Path:
    """A run whose collect has finished and whose record says its stages are on the other host."""
    run = mine.parent / "data/agents/runs/2026-10-12T020000Z"
    run.mkdir(parents=True)
    (run / "run.json").write_text(json.dumps(dict(repo=str(mine), since=SINCE.isoformat(), until=FIRST.isoformat(),
                                                  repos=[str(mine)], focus="", seed=[], base=None)))
    (run / "batches.json").write_text("[]")
    (run / placed.RECORD).write_text(json.dumps({"host": "agent@box", "tree": TREE}))
    return run


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("kind", ["workflow retro", "repo retro"])
def test_a_placed_runs_stages_get_what_they_read_and_no_more_and_its_report_is_committed_here(
        tmp_path: Path, stub: Path, worker: Path, request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    """The paths are the ones they have here, on a host whose own files at those paths are others. Its slots are all
    held when the stages first get there, so it is asked for once more."""
    if kind == "workflow retro":
        mine, stages = request.getfixturevalue("mine"), ["read fresh", "follow up", "go deep", "lens pass", "how the user prompts", "synthesize"]
    else:
        request.getfixturevalue("code")
        for one in (".dotfiles", "quartz", "jarvis"):
            (tmp_path / one).rename(tmp_path / "home" / one)
        mine = tmp_path / "home/.dotfiles"
        stages = ["read fresh", "follow up", "lens pass", "how the user prompts", "synthesize"]
    agent, seed = mine / "agent", mine.parent / "october/REPORT.md"
    seed.parent.mkdir()
    seed.write_text("# An earlier retro\n")
    (mine / ".env").write_text("a key nobody committed\n")
    commit(mine, {"key": "a key committed and taken back\n"}, "oops")
    taken_back = git(mine, "rev-parse", "HEAD:key").strip()
    git(mine, "reset", "-q", "--hard", "HEAD~1")
    (mine.parent / "diary.md").write_text("in the home, in no repo\n")
    commit(agent, {"retro/report.md": SLOW_SUITE.format(state="live", history="")}, "a report")
    comment = {"id": "C1", "entry": "F1", "at": "2026-10-14T09:00:00Z", "report": "2026-10-12", "text": "keep an eye on this"}
    (agent / "retro/report.html.state.json").write_text(json.dumps({"comments": [comment]}))
    monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", f"ls -A {mine.parent} {mine} > $STUB_LOG/there; "
                                                f"git -C {mine} cat-file -e {taken_back} && echo taken-back >> $STUB_LOG/there")
    done = ran(mine, "--place", "personal", "--since", SINCE.isoformat(), "--seed", str(seed), "--model", "claude-sonnet-5-5")
    assert done.returncode == 0, done.stderr

    assert (stub / "hosts").read_text().splitlines() == ["place personal"] * 3, "before collect, after it, and once the host was full"
    assert set((stub / "reached").read_text().split()) == {"box"}, "the host max's own files are on is never chosen"
    assert (stub / "order").read_text().split("\n")[:-1] == stages
    there = set((stub / "there").read_text().split())
    assert {"agent", mine.name} <= there and not {".env", "diary.md", ".claude", "taken-back"} & there
    run = run_of(mine)
    assert "keep an eye on this" in (run / "previous/comments.md").read_text() and (run / "previous/seed/REPORT.md").is_file()
    assert "claude-sonnet-5-5" in (stub / "lens pass.argv").read_text().split()
    assert git(agent, "show", "HEAD:retro/report.md") == (run / "report.md").read_text()
    assert list((run / "sessions").glob("*.md")), "the digests were collected here"
    log = (run.parents[1] / "runs.log").read_text()
    assert [log.count(line) for line in ("synthesize done", " started: ", "committed ")] == [1, 1, 1]
    assert list((worker / ".cache/retro").iterdir()) == [], "nothing of the run stays on the host"


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("then", ["the next check", "a resume", "a verdict committed meanwhile"])
def test_a_run_whose_host_was_shut_down_while_its_stages_ran_is_brought_back_later(
        stub: Path, mine: Path, monkeypatch: pytest.MonkeyPatch, then: str) -> None:
    for fifo in ("go", "waiting"):
        os.mkfifo(stub / fifo)
    waiting = os.open(stub / "waiting", os.O_RDWR)
    monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", "echo > $STUB_LOG/waiting; read -r < $STUB_LOG/go")
    first = subprocess.Popen(command(mine, "--place", "personal", "--since", SINCE.isoformat()), stderr=subprocess.DEVNULL)
    assert select.select([waiting], [], [], 300)[0], "synthesis never started on the other host"
    os.close(waiting)
    first.send_signal(signal.SIGTERM)
    assert first.wait(30) == 128 + signal.SIGTERM
    assert last_logged(mine.parent) == "stopped: SIGTERM; the stages go on on agent@box, and the next run with --place brings them back"
    focused = ran(mine, "--place", "personal", "--focus", "the tests are overbuilt")
    assert focused.returncode == 1 and "are still on agent@box" in focused.stderr, "a focus the run out there does not have is refused"
    if then == "a verdict committed meanwhile":
        commit(mine / "agent", {"retro/report.md": "F1 dismissed by max\n"}, "verdict")
    (stub / "go").write_text("\n")

    done = ran(mine, *(["--resume", str(run_of(mine))] if then == "a resume" else ["--place", "personal", "--after-merges", "10"]))
    assert (stub / "order").read_text().count("\n") == 6, "no stage ran twice, and no second run started"
    assert placed.still_out(mine.parent / "data/agents") is None
    if then == "a verdict committed meanwhile":
        assert done.returncode == 1 and last_logged(mine.parent).startswith("not committed: ")
        assert git(mine / "agent", "log", "-1", "--format=%s") == "verdict\n" and (run_of(mine) / "report.md").is_file()
    else:
        assert done.returncode == 0, done.stderr
        assert git(mine / "agent", "log", "-1", "--format=%s").startswith("retro: the workflow retro of 2026-10-05")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_whose_stages_failed_there_says_why_and_a_resume_places_the_rest(
        stub: Path, mine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_FAILS_AT", "lens pass")
    assert ran(mine, "--place", "personal", "--since", SINCE.isoformat()).returncode == 1
    assert "failed: the stages on agent@box exited 1: " in last_logged(mine.parent) and "lens-pass exited 1" in last_logged(mine.parent)
    assert "retro: " not in git(mine / "agent", "log", "--format=%s")
    monkeypatch.delenv("STUB_FAILS_AT")
    done = ran(mine, "--place", "personal", "--resume", str(run_of(mine)))
    assert done.returncode == 0, done.stderr
    assert (stub / "order").read_text().split("\n")[3:-1] == ["lens pass", "lens pass", "how the user prompts", "synthesize"]


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("there", ["nothing", "a tree whose stages never ended"])
def test_a_run_its_host_lost_fails_saying_so_and_holds_up_no_later_run(worker: Path, mine: Path, there: str) -> None:
    """A worker host rebooted, or its cache was cleared."""
    run = left(mine)
    if there != "nothing":
        (worker / f".cache/retro/{TREE}{run}").mkdir(parents=True)
    assert ran(mine, "--place", "personal").returncode == 1
    assert last_logged(mine.parent).startswith("failed: the stages on agent@box " + ("left nothing there" if there == "nothing" else "were cut off"))
    assert placed.still_out(mine.parent / "data/agents") is None


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_on_a_silent_host_is_kept_for_the_next_check_which_gives_it_up(
        stub: Path, mine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = left(mine)
    (stub / "down").touch()
    monkeypatch.setattr(retro_decisions, "GIVE_UP", 0)
    with pytest.raises(SystemExit):
        retro_run.run_retro(mine, mine.parent / "data", [], place="personal", resume=run)
    assert "the next run with --place looks for its stages there" in last_logged(mine.parent)
    with pytest.raises(SystemExit):
        retro_run.run_retro(mine, mine.parent / "data", [], place="personal")
    assert "the run is given up" in last_logged(mine.parent)
    assert placed.still_out(mine.parent / "data/agents") is None


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_retro_that_finds_no_free_host_is_a_skip_and_a_resumed_one_says_how_to_go_on(
        stub: Path, mine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = left(mine)
    (run / placed.RECORD).unlink()
    (stub / "answers").write_text(LAPTOP_ALONE * 100)
    monkeypatch.setattr(retro_decisions, "GIVE_UP", 0)
    with pytest.raises(SystemExit) as ended:
        retro_run.run_retro(mine, mine.parent / "data", [], SINCE, place="personal")
    assert ended.value.code == retro_run.SKIPPED and last_logged(mine.parent) == "skipped: no worker host on personal was free"
    with pytest.raises(SystemExit):
        retro_run.run_retro(mine, mine.parent / "data", [], place="personal", resume=run)
    assert f"--resume {run} --place personal goes on" in last_logged(mine.parent)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_of_its_stages_alone_leaves_the_report_for_a_resume_to_commit(stub: Path, mine: Path) -> None:
    head = git(mine / "agent", "rev-parse", "HEAD")
    done = ran(mine, "--since", SINCE.isoformat(), "--stages-only")
    assert done.returncode == 0, done.stderr
    assert (run_of(mine) / "report.md").is_file() and git(mine / "agent", "rev-parse", "HEAD") == head
    assert ran(mine, "--resume", str(run_of(mine))).returncode == 0
    assert git(mine / "agent", "log", "-1", "--format=%s").startswith("retro: ")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_check_that_meets_a_run_another_retro_waits_for_is_a_skip(mine: Path) -> None:
    """The nightly check, and a run started by hand whose stages are still out."""
    run = left(mine)
    with (run / placed.RECORD).open() as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert ran(mine, "--place", "personal", "--after-merges", "10").returncode == retro_run.SKIPPED
        assert last_logged(mine.parent) == "skipped: another retro is waiting for this run's stages"
        with pytest.raises(SystemExit, match="another retro is already waiting"):
            placed.bring_back(run)
    assert placed.still_out(mine.parent / "data/agents") == run, "the run stays the other one's"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_new_tree_clears_the_repos_older_ones_and_no_other_repos(tmp_path: Path) -> None:
    trees, older, other = tmp_path / placed.TREES, "web-2026-10-05T020000Z", "web-2-2026-10-05T020000Z"
    for tree in (older, other):
        (trees / tree).mkdir(parents=True)
    subprocess.run(["bash", "-c", placed.CLEAR, "clear", "web", "web-2026-10-12T020000Z"], env=os.environ | {"HOME": str(tmp_path)}, check=True)
    assert sorted(p.name for p in trees.iterdir()) == [other, "web-2026-10-12T020000Z"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_send_that_fails_leaves_nothing_on_the_host(stub: Path, worker: Path, mine: Path) -> None:
    run = left(mine)
    (run / placed.RECORD).unlink()
    with pytest.raises(SystemExit, match="is outside"):
        placed.send("agent@box", run, "agents", [Path("/srv/elsewhere")], [], ["skills/retro/retro_run.py"], 100, print)
    with pytest.raises(SystemExit, match=r"could not measure the run directory for agent@box: .*gone\.md.* No such file"):
        placed.send("agent@box", run, "agents", [mine], [mine.parent / "gone.md"], ["skills/retro/retro_run.py"], 100, print)
    assert list((worker / ".cache/retro").iterdir()) == []
    assert placed.still_out(mine.parent / "data/agents") is None


@pytest.fixture
def small_mx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An mx of NOISE / 2 bytes compressed, whose one script ends at once."""
    (tmp_path / "mx").mkdir()
    (tmp_path / "mx/true").write_text("#!/bin/sh\n")
    (tmp_path / "mx/true").chmod(0o755)
    (tmp_path / "mx/picture").write_text(noise(9))
    monkeypatch.setattr(placed, "MX", tmp_path / "mx")


NOISE = 1_000_000  # hex digits, which compress to half


def noise(seed: int) -> str:
    return random.Random(seed).randbytes(NOISE // 2).hex()


def sent(stub: Path, worker: Path, *repos: Path) -> tuple[int, Path]:
    """Place a run that reads `repos`; the bytes that went over the line, and the copy of the home its stages got."""
    home = worker.parent / "home"
    run = home / "data/agents/runs/2026-10-12T020000Z"
    run.mkdir(parents=True, exist_ok=True)
    (stub / "slots").write_text("held\n")
    (stub / "sent").write_text("")
    placed.send("agent@box", run, "agents", repos, [], ["true"], 100, print)
    got = worker / "got"
    shutil.rmtree(got, ignore_errors=True)
    shutil.copytree(worker / f".cache/retro/{TREE}{home}", got, symlinks=True)
    placed.bring_back(run)
    return (stub / "sent").stat().st_size, got


def refs(repo: Path) -> str:
    return git(repo, "for-each-ref", "refs/heads", "refs/tags") + git(repo, "rev-parse", "HEAD", "--symbolic-full-name", "HEAD")


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("held", ["nothing", "dispatch copies"])
def test_a_run_sends_what_its_host_lacks_of_each_repo(
        stub: Path, worker: Path, mine: Path, small_mx: None, capsys: pytest.CaptureFixture, held: str) -> None:
    repos = [mine, mine / "agent"]
    for n, repo in enumerate(repos):
        commit(repo, {"old": noise(n)}, "old")
        git(repo, "tag", "-a", "v1", "-m", "one")
        if held == "dispatch copies":
            git(repo, "clone", "-q", "--bare", str(repo), str(worker / f"repos/dispatch/.any-name-{n}.git"))
        commit(repo, {"new": "a line\n"}, "new")
    first, got = sent(stub, worker, *repos)
    assert NOISE * 1.4 < first < NOISE * 1.7 if held == "nothing" else NOISE * 0.4 < first < NOISE * 0.6, "mx, and the old commits where they are missing"
    assert [refs(got / "agents"), refs(got / "agents/agent")] == [refs(repo) for repo in repos]

    for n, repo in enumerate(repos):
        commit(repo, {"newer": noise(n + 2)[:20_000]}, "newer")
    second, got = sent(stub, worker, *repos)
    assert 20_000 < second < NOISE / 20, "the second run's own commits alone, and no mx"
    assert "to send to agent@box: 0.0 MB (" in capsys.readouterr().out.splitlines()[-1]
    assert [refs(got / "agents"), refs(got / "agents/agent")] == [refs(repo) for repo in repos]
    assert (worker / ".cache/retro-kept").stat().st_mode & 0o777 == 0o700


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("since", ["history rewritten", "history rewritten and the old one pruned", "branch deleted", "head detached",
                                   "clone made shallow", "kept objects cut short", "kept object changed", "kept head lost"])
def test_the_stages_get_the_repo_as_it_is_here_whatever_the_kept_copy_holds(
        stub: Path, worker: Path, mine: Path, small_mx: None, since: str) -> None:
    for n in range(3):
        commit(mine, {f"file{n}": noise(n)[:200_000]}, f"commit {n}")
    git(mine, "branch", "side")
    sent(stub, worker, mine)
    dropped, kept = git(mine, "rev-parse", "HEAD").strip(), next((worker / ".cache/retro-kept").glob("*agents.git"))
    if since.startswith("history rewritten"):
        git(mine, "branch", "-D", "side")
        git(mine, "reset", "-q", "--hard", "HEAD~1")
        commit(mine, {"file2": "another\n"}, "rewritten")
    match since:
        case "history rewritten and the old one pruned":
            git(mine, "reflog", "expire", "--expire=now", "--all")
            git(mine, "gc", "-q", "--prune=now")
        case "branch deleted":
            git(mine, "branch", "-D", "side")
        case "head detached":
            git(mine, "checkout", "-q", "--detach", "HEAD~1")
        case "clone made shallow":
            git(mine, "fetch", "-q", "--depth=1", "--update-shallow", f"file://{mine}", "HEAD")
        case "kept objects cut short" | "kept object changed":
            biggest = max(kept.glob("objects/pack/*.pack"), key=lambda pack: pack.stat().st_size)
            held = bytearray(biggest.read_bytes())
            held[len(held) // 2] ^= 1
            biggest.chmod(0o644)
            biggest.write_bytes(held[:len(held) // 2] if since == "kept objects cut short" else held)
        case "kept head lost":
            (kept / "HEAD").unlink()
    sizes = []
    for _ in range(2):  # and again from the copy that run kept
        size, got = sent(stub, worker, mine)
        sizes.append(size)
        clone = got / "agents"
        assert refs(clone) == refs(mine)
        assert git(clone, "log", "--format=%H", "--all") == git(mine, "log", "--format=%H", "--branches", "--tags", "HEAD")
        git(clone, "fsck", "--full", "--strict")
        assert git(clone, "status", "--porcelain") == ""
        if since.startswith("history rewritten"):
            with pytest.raises(subprocess.CalledProcessError):
                git(clone, "cat-file", "-e", dropped)
    if since != "clone made shallow":
        assert sizes[1] < 20_000, "the copy is whole again"
        assert (sizes[0] > 200_000) == since.startswith("kept"), "a commit both hold is not sent again"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_kept_copy_goes_with_the_first_run_after_sixty_days_without_its_repo(stub: Path, worker: Path, mine: Path, small_mx: None) -> None:
    sent(stub, worker, mine, mine / "agent")
    kept = worker / ".cache/retro-kept"
    for copy in (copies := list(kept.glob("*.git"))):
        os.utime(copy, (copy.stat().st_mtime - 62 * 86400,) * 2)
    sent(stub, worker, mine)
    assert len(copies) == 2 and [copy.name[-10:] for copy in kept.glob("*.git")] == ["agents.git"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_with_more_to_send_than_its_bound_sends_nothing_and_a_resume_with_a_higher_one_goes_on(stub: Path, worker: Path, mine: Path) -> None:
    (stub / "slots").write_text("held\n")
    refused = ran(mine, "--place", "personal", "--since", SINCE.isoformat(), "--send-at-most", "0")
    assert refused.returncode == 1 and "more than the 0 MB --send-at-most allows" in last_logged(mine.parent)
    assert " to send to agent@box: " in (mine.parent / "data/agents/runs.log").read_text()
    assert (stub / "sent").stat().st_size < 50_000, "the names rsync compared"
    assert list((worker / ".cache/retro").iterdir()) == []
    done = ran(mine, "--place", "personal", "--resume", str(run_of(mine)), "--send-at-most", "100")
    assert done.returncode == 0, done.stderr


# As a clone the stopped run's script was in: it ends once that script has been, and writes until then.
SLOW_CLONE = r"""#!/usr/bin/env bash
if [ "$1" = clone ]; then echo > "$STUB_LOG/cloning"; tree=$PWD; tail --pid=$PPID -f /dev/null > /dev/null; mkdir -p "$tree/late"; touch "$STUB_LOG/ended"; exit 1; fi
exec GIT "$@"
"""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_stopped_while_its_host_rebuilds_the_repos_leaves_nothing_there(stub: Path, worker: Path, mine: Path) -> None:
    os.mkfifo(stub / "cloning")
    cloning = os.open(stub / "cloning", os.O_RDWR)
    starts = command(mine, "--place", "personal", "--since", SINCE.isoformat())
    (stub / "bin/git").write_text(SLOW_CLONE.replace("GIT", shutil.which("git")))
    (stub / "bin/git").chmod(0o755)
    run = subprocess.Popen(starts, stderr=subprocess.DEVNULL)
    assert select.select([cloning], [], [], 300)[0], "the host never cloned"
    os.close(cloning)
    run.send_signal(signal.SIGTERM)
    assert run.wait(30) == 128 + signal.SIGTERM
    assert (stub / "ended").exists(), "the tree goes once nothing writes there"
    assert list((worker / ".cache/retro").iterdir()) == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_step_that_fails_on_the_host_is_logged_by_its_name_and_reason(worker: Path, mine: Path) -> None:
    (worker / ".cache/retro-kept/lock").mkdir(parents=True)
    assert ran(mine, "--place", "personal", "--since", SINCE.isoformat()).returncode == 1
    logged = last_logged(mine.parent)
    assert "could not take what its copies hold on agent@box: " in logged and logged.endswith("Is a directory")


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize(("nth", "step"), [(3, "send the repos to"), (6, "bring back the run directory from")])
def test_a_copy_that_fails_is_logged_by_its_name_and_what_rsync_said(
        stub: Path, mine: Path, monkeypatch: pytest.MonkeyPatch, nth: int, step: str) -> None:
    (stub / "slots").write_text("held\n")
    monkeypatch.setenv("FAILING_COPY", str(nth))
    assert ran(mine, "--place", "personal", "--since", SINCE.isoformat()).returncode == 1
    logged = last_logged(mine.parent)
    assert f"could not {step} agent@box: " in logged and "No space left on device" in logged


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.user_systemd
def test_a_placed_run_probes_a_repos_tests_on_its_host(user_systemd: None, stub: Path, mine: Path) -> None:
    """The probes' scope and sandbox start inside the tree's view of the home, on the clone there."""
    commit(mine, {"Makefile": "test:\n\t@for t in $(TESTS); do sh $$t || { echo FAILED $$t; exit 1; }; done\n",
                  "retries": "3\n", "test_retries.sh": '[ "$(cat retries)" -gt 1 ]\n'}, "retries")
    run = left(mine)
    (run / placed.RECORD).unlink()
    (run / "run.json").write_text(json.dumps({"code": {"agents": str(mine)}}))
    group = run / "lens-pass/probes/agents/retries"
    group.mkdir(parents=True)
    (group / "tests").write_text("test_retries.sh\n")
    for name, value in {"fewer": 2, "none": 0}.items():
        (group / f"{name}.patch").write_text(f"--- a/retries\n+++ b/retries\n@@ -1,1 +1,1 @@\n-3\n+{value}\n")
    (stub / "slots").write_text("held\n")

    placed.send("agent@box", run, "agents", [mine], [], ["skills/retro/probe.py", str(run)], 100, print)
    ended = placed.bring_back(run)

    assert ended.status == "0", ended.printed
    assert (group / "verdicts.txt").read_text().splitlines() == ["fewer.patch: survived", "none.patch: killed: FAILED test_retries.sh"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_placed_runs_readers_run_in_the_trees_view_of_the_home_and_their_reports_come_back(
        stub: Path, worker: Path, mine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (stub / "bin/tmux").unlink()
    (mine.parent / "diary.md").write_text("in the home, in no repo\n")
    monkeypatch.setenv("STUB_READER", "looks")
    done = ran(mine, "--place", "personal", "--since", SINCE.isoformat())
    assert done.returncode == 0, done.stderr
    run = run_of(mine)
    saw = (stub / "reader-saw").read_text().split()
    assert "agents" in saw and "diary.md" not in saw and str(run) in saw
    assert (run / "readers/read-fresh/looks/1/report.md").read_text() == "looked\n"
    assert list((worker / ".cache/retro").iterdir()) == [], "nothing of the run stays on the host"
