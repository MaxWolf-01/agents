"""mq, run as its callers run it, on throwaway repos: what lands, in which order, and what it leaves alone."""

import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import pytest

import forked
import mq
from one_machine import one_machine

SCRIPT = Path(__file__).resolve().parent / "mq.py"
ENV = {**{name: value for name, value in os.environ.items() if name != "ROOM_MAY"}, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


# `run-checks` without its machines: the command, on a clone of the commit, and all of it gone when this is stopped.
RUN_CHECKS = """#!/usr/bin/env bash
while [ "$1" != --commit ]; do shift; done
export TMPDIR=$(mktemp -d)
trap 'trap "" TERM HUP INT; pkill -TERM -s 0; wait; rm -rf "$TMPDIR"; exit 143' TERM HUP INT
git clone -q . "$TMPDIR/src" && git -C "$TMPDIR/src" checkout -q --detach "$2" && cd "$TMPDIR/src" || exit 125
shift 2
"$@" & wait $!; status=$?
rm -rf "$TMPDIR"
exit $status
"""


STARTED: list[subprocess.Popen[str]] = []


@pytest.fixture(autouse=True)
def no_call_outlives_its_test():
    """A check that fails midway leaves calls waiting on a gate nobody opens; stopping each takes its check with it."""
    yield
    while STARTED:
        run = STARTED.pop()
        if run.poll() is None:
            run.terminate()
            run.wait()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo with master out, one commit on it, and its scratch worktrees made under the test's own directory."""
    repo = tmp_path / "a:repo"  # a colon, which would split its path in a list joined as PATH is
    repo.mkdir()
    (tmp_path / "scratch").mkdir()
    (tmp_path / "run-checks").write_text(RUN_CHECKS)
    (tmp_path / "run-checks").chmod(0o755)
    git(repo, "init", "-q", "-b", "master")
    write(repo, "base.txt", "base\n")
    return repo


@pytest.mark.starts_process
def test_a_merge_lands_as_a_merge_commit_with_the_callers_message(repo: Path) -> None:
    tip = branch(repo, "feature", "feature.txt")
    before = git(repo, "rev-parse", "master")

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "test -f feature.txt", message="Feature lands\n\nTicket: feature\n")

    assert run.returncode == 0, run.stderr
    assert git(repo, "rev-parse", "master^1", "master^2").split() == [before, tip]
    assert git(repo, "log", "-1", "--format=%B", "master") == "Feature lands\n\nTicket: feature"
    assert run.stdout.strip() == git(repo, "rev-parse", "master")
    assert git(repo, "reflog", "-1", "--format=%gs", "master") == "mq: feature"


@pytest.mark.starts_process
def test_a_conflict_leaves_the_target_where_it_was_and_names_the_paths(repo: Path) -> None:
    branch(repo, "feature", "base file.txt")
    before = write(repo, "base file.txt", "master's own line\n")

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "true", "--json")

    assert run.returncode == 3
    assert git(repo, "rev-parse", "master") == before
    result = json.loads(run.stdout)
    assert (result["outcome"], result["conflicts"], result["commit"]) == ("conflict", ["base file.txt"], None)
    assert "conflict" in run.stderr and "base file.txt" in run.stderr


@pytest.mark.full_path
@pytest.mark.starts_process
def test_an_agents_landing_is_refused_before_its_setup_while_the_machine_takes_no_heavy_run(repo: Path, tmp_path: Path) -> None:
    (tmp_path / "list").mkdir()
    for name in ("lock", "by-word"):
        (tmp_path / "list" / name).touch()
    # One other machine, which is this one under another name and so answers.
    (tmp_path / "machines.json").write_text(json.dumps([{"name": "other", "workers": [{"user": "agent"}]}]))
    (tmp_path / "ssh").write_text("#!/bin/sh\nexec bash -s\n")
    (tmp_path / "ssh").chmod(0o755)
    branch(repo, "feature", "feature.txt")
    before = git(repo, "rev-parse", "master")
    env = {**ENV, "ROOM_MAY": "1", "ROOM_DIR": str(tmp_path / "list"), "MACHINES_FILE": str(tmp_path / "machines.json"), "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    done = subprocess.run([SCRIPT, "merge", "feature", "--into", "master", "--check", "echo ran", "--setup", f"touch {tmp_path}/set-up"], cwd=repo, env=env, input="a merge\n",
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == mq.EXIT["refused"] and "while other answers" in done.stdout + done.stderr
    assert git(repo, "rev-parse", "master") == before and not (tmp_path / "set-up").exists()


@pytest.mark.starts_process
def test_a_red_check_leaves_the_target_where_it_was_and_gives_the_checks_tail(repo: Path) -> None:
    branch(repo, "feature", "feature.txt")
    before = git(repo, "rev-parse", "master")

    run = queue(repo, "merge", "feature", "--into", "master", "--setup", "echo the installer talks", "--check", "echo the suite says no; exit 1", "--json")

    assert run.returncode == 4
    assert git(repo, "rev-parse", "master") == before
    result = json.loads(run.stdout)
    assert (result["outcome"], result["tail"]) == ("red", "the installer talks\nthe suite says no")
    assert Path(result["log"]).read_text() == "the installer talks\nthe suite says no\n"
    assert "the suite says no" in run.stderr

    run = queue(repo, "merge", "feature", "--into", "master", "--setup", "echo a stale lockfile; exit 1", "--check", f"touch {repo.parent}/checked", "--json")

    assert run.returncode == 4, "a tree that cannot be set up is red too"
    assert git(repo, "rev-parse", "master") == before
    result = json.loads(run.stdout)
    assert result["outcome"] == "red" and re.fullmatch(r"a stale lockfile\nmq: the setup of [0-9a-f]+ exited 1", result["tail"]) and "exit 1` failed" in result["reason"]

    setup = "echo resolved; echo fresh > base.txt; git mv feature.txt 'moved feature.txt'; touch untracked"
    run = queue(repo, "merge", "feature", "--into", "master", "--setup", setup, "--check", f"touch {repo.parent}/checked", "--json")

    assert run.returncode == 4, "a setup that changes tracked files is red, since they land without the change"
    assert git(repo, "rev-parse", "master") == before
    assert not (repo.parent / "checked").exists()
    result = json.loads(run.stdout)
    assert result["outcome"] == "red" and re.fullmatch(r"resolved\nmq: the setup of [0-9a-f]+ changed .*", result["tail"], re.S)
    assert result["reason"].endswith(": base.txt, feature.txt, moved feature.txt")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_conflict_in_a_file_whose_name_is_no_text_is_a_conflict(repo: Path) -> None:
    name = os.fsdecode(b"caf\xe9.txt")
    for at in ("feature", "master"):
        git(repo, "checkout", "-q", "-B", at, "master")
        (repo / name).write_text(at)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", at)

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "true", "--json")

    assert run.returncode == 3, run.stderr
    assert [os.fsencode(path) for path in json.loads(run.stdout)["conflicts"]] == [b"caf\xe9.txt"]


def test_a_target_named_beside_others_in_one_rule_is_a_target_and_a_variable_is_none(tmp_path: Path) -> None:
    (tmp_path / "Makefile").write_text("lint check: deps\n\t@echo test: x\ninstall :: deps\ntest:=no\nsetup := a:b\nall::=x\n")
    assert mq.make_targets(tmp_path) == {"lint", "check", "install"}
    assert mq.default_check(tmp_path) == "make check"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_check_that_leaves_a_directory_nobody_may_write_to_changes_no_outcome_and_leaves_no_worktree(repo: Path) -> None:
    tip = branch(repo, "feature", "feature.txt")
    leaves = "mkdir -p cache/module && touch cache/module/file && chmod 555 cache/module"
    git(repo, "worktree", "add", str(repo.parent / "unmounted"), "-b", "elsewhere")
    (repo.parent / "unmounted").rename(repo.parent / "away")

    red = queue(repo, "merge", "feature", "--into", "master", "--check", f"{leaves}; exit 1")
    assert red.returncode == 4, red.stderr
    landed = queue(repo, "merge", "feature", "--into", "master", "--check", leaves)
    assert landed.returncode == 0, landed.stderr
    assert git(repo, "rev-parse", "master^2") == tip and landed.stdout.strip() == git(repo, "rev-parse", "master")
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 2, "mq's own went, and the one out of reach stays"
    assert not list((repo.parent / "scratch").glob("mq-*/"))


def test_a_scratch_git_cannot_remove_is_deleted_past_closed_directories_and_what_stays_is_said(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(mq, "git", lambda *args, **kwargs: SimpleNamespace(returncode=1))
    held = tmp_path / "held"

    def scratch_with_a_closed_directory() -> Path:
        closed = held / "mq-1" / "tree" / "module"
        closed.mkdir(parents=True)
        (closed / "file").touch()
        (closed.parent / "link").symlink_to(tmp_path)
        closed.chmod(0o555)
        return held / "mq-1"

    scratch = scratch_with_a_closed_directory()
    mq.discard(scratch / "tree", scratch)
    assert not scratch.exists() and capsys.readouterr().err == ""

    scratch = scratch_with_a_closed_directory()
    held.chmod(0o555)
    mq.discard(scratch / "tree", scratch)
    held.chmod(0o755)
    assert scratch.exists() and f"{scratch} could not be deleted whole" in capsys.readouterr().err


@pytest.mark.starts_process
def test_the_check_defaults_to_the_makefiles_check_target_then_its_test_target(repo: Path) -> None:
    write(repo, "Makefile", "test:\n\t@echo ran test; exit 1\n")
    branch(repo, "feature", "feature.txt")
    assert "ran test" in queue(repo, "merge", "feature", "--into", "master").stderr

    write(repo, "Makefile", "check:\n\t@echo ran check; exit 1\ntest:\n\t@exit 1\n")
    assert "ran check" in queue(repo, "merge", "feature", "--into", "master").stderr


@pytest.mark.parametrize(("files", "setup"), [
    ({"Makefile": "install:\n\tuv sync\ncheck:\n"}, "make install"),
    ({"Makefile": "check:\n"}, ""),
    ({"justfile": "install:\n"}, ""),
])
def test_the_setup_defaults_to_the_makefiles_install_target(tmp_path: Path, files: dict[str, str], setup: str) -> None:
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    assert mq.default_setup(tmp_path) == setup


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_check_runs_in_the_environment_its_setup_installed_not_the_one_uv_made_for_mq(repo: Path) -> None:
    """2026-12-21, yapit: the check's tools found mq's virtualenv and resolved the project's imports against its packages.
    mq is started by its path, so uv makes that virtualenv."""
    write(repo, "Makefile", f"install:\n\t@touch installed\ncheck:\n\t@test -f installed && env > '{repo.parent}/seen'\n")
    branch(repo, "feature", "feature.txt")
    callers = {name: value for name, value in env(repo).items() if name not in ("VIRTUAL_ENV", "UV", "UV_RUN_RECURSION_DEPTH", "MQ_RUN_CHECKS")}

    run = subprocess.run([SCRIPT, "merge", "feature", "--into", "master"], cwd=repo, env=callers, input="a merge\n", capture_output=True, text=True)

    assert run.returncode == 0, run.stderr
    seen = dict(line.partition("=")[::2] for line in (repo.parent / "seen").read_text().splitlines())
    assert not {"VIRTUAL_ENV", "UV", "UV_RUN_RECURSION_DEPTH"} & seen.keys() and seen["PATH"] == callers["PATH"]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_setup_that_only_makes_ignored_and_untracked_files_lands_whatever_git_showed_as_modified_before_it(repo: Path) -> None:
    write(repo, ".gitignore", ".venv\n")
    (repo / "crlf.txt").write_bytes(b"one\r\ntwo\r\n")
    git(repo, "add", "crlf.txt")
    git(repo, "commit", "-q", "-m", "a file every checkout shows as modified once the next commit is in")
    write(repo, ".gitattributes", "crlf.txt text\n")
    build = "echo 2 > version; git add version; git commit -q -m release; echo left over >> base.txt"

    run = queue(repo, "commit", "--into", "master", "--build", build, "--setup", "mkdir .venv; touch .venv/lib untracked", "--check", "test -f .venv/lib -a -f untracked", real=True)

    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == git(repo, "rev-parse", "master")


@pytest.mark.starts_process
def test_a_repo_with_no_check_lands_the_merge_and_says_it_went_unchecked(repo: Path) -> None:
    tip = branch(repo, "feature", "feature.txt")

    run = queue(repo, "merge", "feature", "--into", "master")

    assert run.returncode == 0, run.stderr
    assert git(repo, "rev-parse", "master^2") == tip
    assert "lands unchecked" in run.stderr


@pytest.mark.starts_process
def test_merges_into_one_target_land_in_the_order_queued_each_checked_on_top_of_the_last(repo: Path, tmp_path: Path) -> None:
    tips = [branch(repo, name, f"{name}.txt") for name in ("first", "second", "third")]
    gate = tmp_path / "gate"
    os.mkfifo(gate)

    first = start(repo, "merge", "first", "--into", "master", "--check", f"cat {gate}")
    assert "running now: first into master" in until(first, "running")
    until(first, "checking")
    second = start(repo, "merge", "second", "--into", "master", "--check", "test -f first.txt")
    assert "queued into master at position 2, behind: first" in until(second, "queued")
    third = start(repo, "merge", "third", "--into", "master", "--check", "test -f first.txt -a -f second.txt")
    assert "queued into master at position 3, behind: first, second" in until(third, "queued")
    gate.write_text("")

    assert "its turn: running second into master" in until(second, "turn")
    assert [finish(run) for run in (first, second, third)] == [0, 0, 0]
    assert git(repo, "log", "--first-parent", "--format=%P", "-3", "master").split()[1::2] == tips[::-1]


@pytest.mark.starts_process
def test_status_lists_each_targets_running_request_and_those_waiting_and_joins_no_queue(repo: Path, tmp_path: Path) -> None:
    git(repo, "branch", "dev")
    for name in ("first", "second", "third", "other"):
        branch(repo, name, f"{name}.txt")
    # One each: a write lets go every reader waiting on a FIFO, and the next then waits for one for good.
    gate, dev_gate = tmp_path / "gate", tmp_path / "dev-gate"
    os.mkfifo(gate)
    os.mkfifo(dev_gate)
    first = start(repo, "merge", "first", "--into", "master", "--check", f"cat {gate}")
    until(first, "checking")
    waiting = []
    for name in ("second", "third"):
        waiting.append(start(repo, "merge", name, "--into", "master", "--check", "true"))
        until(waiting[-1], "queued")
    other = start(repo, "merge", "other", "--into", "dev", "--check", f"cat {dev_gate}")
    until(other, "checking")

    listed = json.loads(queue(repo, "status", "--json").stdout)
    said = queue(repo, "status").stdout
    requests_after = sorted(path.name for path in (repo / ".git/mq/master").glob("*.json"))
    gate.write_text("")
    dev_gate.write_text("")

    assert [finish(run) for run in (first, *waiting, other)] == [0, 0, 0, 0]
    assert [(one["target"], one["running"]["what"], [request["what"] for request in one["waiting"]]) for one in listed] == [
        ("dev", "other", []), ("master", "first", ["second", "third"])]
    running = listed[1]["running"]
    assert running["check"] == f"cat {gate}" and Path(running["log"]).name == "check.log" and running["started"] >= running["queued"]
    assert listed[1]["waiting"][0]["started"] is None
    assert said.splitlines()[2:] == [
        "master",
        f"  running  first, since {running['started']}, check `cat {gate}`, its output in {running['log']}",
        f"  2        second, queued {listed[1]['waiting'][0]['queued']}",
        f"  3        third, queued {listed[1]['waiting'][1]['queued']}"]
    assert requests_after == ["1.json", "2.json", "3.json"]
    assert queue(repo, "status").stdout == "no request is running or queued in this repo\n"


@pytest.mark.starts_process
def test_status_outside_a_repo_says_so(tmp_path: Path) -> None:
    run = queue(tmp_path, "status")

    assert run.returncode == 1 and "is in no git repo" in run.stderr


@pytest.mark.starts_process
def test_merges_into_different_targets_run_at_the_same_time(repo: Path, tmp_path: Path) -> None:
    git(repo, "branch", "dev")
    branch(repo, "slow", "slow.txt")
    tip = branch(repo, "quick", "quick.txt")
    gate = tmp_path / "gate"
    os.mkfifo(gate)

    slow = start(repo, "merge", "slow", "--into", "dev", "--check", f"cat {gate}")
    until(slow, "checking")
    quick = queue(repo, "merge", "quick", "--into", "master", "--check", "true")
    landed_while_the_other_checked = git(repo, "rev-parse", "master^2")
    gate.write_text("")

    assert (quick.returncode, finish(slow)) == (0, 0)
    assert landed_while_the_other_checked == tip


@pytest.mark.starts_process
def test_a_tip_that_moved_during_the_check_sends_the_merge_round_again_on_the_new_tip(repo: Path, tmp_path: Path) -> None:
    tip = branch(repo, "feature", "feature.txt")
    moves_master_once = tmp_path / "check"
    moves_master_once.write_text(
        f"[ -e installed ] || exit 1\necho round >> {tmp_path}/rounds\n"
        f"[ -e {tmp_path}/moved ] && exec test -f outside.txt\n"
        f"touch {tmp_path}/moved; cd {repo} && echo outside > outside.txt && git add outside.txt && git commit -q -m outside\n"
    )

    run = queue(repo, "merge", "feature", "--into", "master", "--setup", "touch installed", "--check", f"sh {moves_master_once}")

    assert run.returncode == 0, run.stderr
    assert (tmp_path / "rounds").read_text() == "round\nround\n"
    assert git(repo, "log", "-1", "--format=%s", "master^1") == "outside"
    assert git(repo, "rev-parse", "master^2") == tip


@pytest.mark.starts_process
def test_a_checkout_with_the_target_out_follows_it_and_keeps_its_unrelated_changes(repo: Path, tmp_path: Path) -> None:
    branch(repo, "feature", "feature.txt")
    (repo / "base.txt").write_text("uncommitted\n")
    (repo / "notes.txt").write_text("untracked\n")
    git(repo, "worktree", "add", "-q", "--force", str(tmp_path / "deleted"), "master")
    shutil.rmtree(tmp_path / "deleted")

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "true", "--json")

    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["followed"] == [str(repo)]
    assert (repo / "feature.txt").read_text() == "feature.txt on feature\n"
    assert git(repo, "status", "--porcelain", "--branch") == "## master\n M base.txt\n?? notes.txt"


@pytest.mark.starts_process
def test_a_checkout_follows_past_a_file_that_was_rewritten_with_the_content_it_had(repo: Path) -> None:
    """A build or an editor's save leaves a file's content as committed and its timestamp new, which git takes for a
    change until the index is refreshed."""
    branch(repo, "feature", "base.txt")
    os.utime(repo / "base.txt", (1, 1))

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "true", "--json")

    assert json.loads(run.stdout)["followed"] == [str(repo)]
    assert (repo / "base.txt").read_text() == "base.txt on feature\n"


@pytest.mark.starts_process
def test_a_checkout_with_a_change_in_the_merges_way_stays_on_the_old_tip_untouched(repo: Path) -> None:
    branch(repo, "feature", "base.txt")
    before = git(repo, "rev-parse", "master")
    (repo / "base.txt").write_text("uncommitted\n")

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "true", "--json")

    result = json.loads(run.stdout)
    assert run.returncode == 0 and git(repo, "rev-parse", "master") == result["commit"] != before
    assert [(left["checkout"], left["at"]) for left in result["left"]] == [(str(repo), before)]
    assert (repo / "base.txt").read_text() == "uncommitted\n"
    assert git(repo, "status", "--porcelain", "--branch") == "## HEAD (no branch)\n M base.txt"
    assert git(repo, "rev-parse", "HEAD") == before
    assert str(repo) in run.stderr and "base.txt" in run.stderr


@pytest.mark.starts_process
def test_a_call_through_a_git_alias_builds_and_checks_outside_the_checkout_it_was_made_in(repo: Path, tmp_path: Path) -> None:
    """In a linked worktree git runs an alias with GIT_DIR set to that worktree's."""
    branch(repo, "feature", "feature.txt")
    git(repo, "worktree", "add", "-q", "-b", "dev", str(tmp_path / "linked"))
    before = git(repo, "rev-parse", "dev")
    git(repo, "config", "alias.land", f"!echo a merge | {SCRIPT} merge feature --into dev --check 'git config mq.seen >{tmp_path}/seen; false'")

    run = subprocess.run(["git", "-c", "mq.seen=the callers", "land"], cwd=tmp_path / "linked", env=env(repo), capture_output=True, text=True)

    assert run.returncode == 4, run.stderr
    assert git(repo, "rev-parse", "dev") == before
    assert (tmp_path / "seen").read_text() == "the callers\n", "the settings the call was made with still hold"
    assert git(tmp_path / "linked", "status", "--porcelain", "--branch") == "## dev"


@pytest.mark.starts_process
def test_a_target_that_cannot_move_with_its_checkouts_refuses_the_request(repo: Path) -> None:
    branch(repo, "feature", "feature.txt")
    before = git(repo, "rev-parse", "master")
    (repo / ".git/index").write_text("no index")

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "true", "--json")

    assert (run.returncode, git(repo, "rev-parse", "master")) == (1, before)
    result = json.loads(run.stdout)
    assert result["outcome"] == "refused" and str(repo) in result["reason"]
    assert "so master is unchanged" in run.stderr


@pytest.mark.starts_process
def test_another_sessions_merge_in_progress_in_the_shared_checkout_is_still_there_afterwards(repo: Path) -> None:
    theirs = branch(repo, "theirs", "theirs.txt")
    ours = branch(repo, "ours", "ours.txt")
    git(repo, "merge", "-q", "--no-ff", "--no-commit", "theirs")

    run = queue(repo, "merge", "ours", "--into", "master", "--check", "true")

    assert run.returncode == 0, run.stderr
    assert git(repo, "rev-parse", "MERGE_HEAD") == theirs
    assert git(repo, "status", "--porcelain") == "A  theirs.txt"
    git(repo, "commit", "-q", "-m", "their merge")
    assert git(repo, "rev-parse", "master^1^2", "master^2").split() == [ours, theirs]
    assert sorted(path.name for path in repo.glob("*.txt")) == ["base.txt", "ours.txt", "theirs.txt"]


@pytest.mark.starts_process
def test_a_command_builds_the_commit_on_the_tip_and_runs_again_on_a_tip_that_moved(repo: Path, tmp_path: Path) -> None:
    """The release's shape: the commit is made from what the tip holds, so it is made again when the tip moves."""
    counts_the_files = "ls *.txt | wc -l > count && touch left-by-the-build.txt && git add count && git commit -q -m count"
    moves_master_once = tmp_path / "check"
    moves_master_once.write_text(
        f"[ -e {tmp_path}/moved ] && exit 0\n"
        f"touch {tmp_path}/moved; cd {repo} && echo outside > outside.txt && git add outside.txt && git commit -q -m outside\n"
    )

    run = queue(repo, "commit", "--into", "master", "--build", counts_the_files, "--check", f"sh {moves_master_once}")

    assert run.returncode == 0, run.stderr
    assert git(repo, "log", "--format=%s", "-2", "master").split() == ["count", "outside"]
    assert (repo / "count").read_text().strip() == "2"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_check_runs_through_run_checks_on_the_commit_that_lands(repo: Path, tmp_path: Path) -> None:
    branch(repo, "feature", "feature.txt")
    says = f'{{ pwd; git rev-parse HEAD; }} > "{tmp_path}/checked"'

    for call in (("commit", "--build", "git commit -q --allow-empty -m release"), ("merge", "feature")):
        run = queue(repo, *call, "--into", "master", "--check", says, real=True)
        assert run.returncode == 0, run.stderr
        where, checked = (tmp_path / "checked").read_text().split("\n")[:2]
        assert (Path(where).is_relative_to(tmp_path / "home/.cache/mx-runs"), checked) == (True, git(repo, "rev-parse", "master"))


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_commits_check_past_its_deadline_is_stopped_where_it_runs(repo: Path, tmp_path: Path) -> None:
    run = queue(repo, "commit", "--into", "master", "--build", "git commit -q --allow-empty -m release", "--deadline", "5",
                "--check", "echo stuck here; sleep 300", real=True)
    assert run.returncode == 4 and "was still running after 5 s and was killed" in run.stderr and "stuck here" in run.stderr
    assert not list((tmp_path / "home/.cache/mx-runs").iterdir())


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_commit_no_machine_can_check_is_refused_and_not_red(repo: Path) -> None:
    before = git(repo, "rev-parse", "master")
    run = queue(repo, "commit", "--into", "master", "--build", "git commit -q --allow-empty -m release", "--needs", "camera", "--check", "make check", real=True)
    assert (run.returncode, git(repo, "rev-parse", "master")) == (1, before)
    assert "gave no result" in run.stderr and "does not offer camera" in run.stderr


@pytest.mark.starts_process
@pytest.mark.parametrize(("build", "reason"), [
    ("echo no compiler; exit 1", "no compiler"),
    ("true", "adds no commit to master"),
    ("git checkout -q --orphan elsewhere && git commit -q --allow-empty -m unrelated", "adds no commit to master"),
])
def test_a_command_that_fails_or_adds_no_commit_to_the_tip_is_refused(repo: Path, build: str, reason: str) -> None:
    before = git(repo, "rev-parse", "master")

    run = queue(repo, "commit", "--into", "master", "--build", build, "--check", "true")

    assert (run.returncode, git(repo, "rev-parse", "master")) == (1, before)
    assert reason in run.stderr


@pytest.mark.starts_process
@pytest.mark.parametrize(("args", "message", "reason"), [
    (("merge", "feature", "--into", "master"), "", "message comes on stdin"),
    (("merge", "nowhere", "--into", "master"), "m", "nowhere names no commit"),
    (("merge", "feature", "--into", "nowhere"), "m", "no git repo with a branch nowhere"),
    (("merge", "master", "--into", "master"), "m", "master is already in master"),
    (("merge", "unrelated", "--into", "master"), "m", "git did not merge unrelated into master"),
])
def test_a_request_that_cannot_land_is_refused_with_the_reason(repo: Path, args: tuple[str, ...], message: str, reason: str) -> None:
    branch(repo, "feature", "feature.txt")
    git(repo, "checkout", "-q", "--orphan", "unrelated")
    git(repo, "commit", "-q", "--allow-empty", "-m", "unrelated")
    git(repo, "checkout", "-q", "-f", "master")
    before = git(repo, "rev-parse", "master")

    run = queue(repo, *args, "--check", "true", message=message)

    assert (run.returncode, git(repo, "rev-parse", "master")) == (1, before)
    assert reason in run.stderr


@pytest.mark.starts_process
@pytest.mark.parametrize("stop", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_caller_that_is_stopped_gives_up_its_place_and_takes_its_check_and_worktree_with_it(repo: Path, tmp_path: Path, stop: signal.Signals) -> None:
    branch(repo, "stopped", "stopped.txt")
    tip = branch(repo, "next", "next.txt")
    before = git(repo, "rev-parse", "master")
    gate, held = tmp_path / "gate", tmp_path / "held"
    os.mkfifo(gate)
    os.mkfifo(held)

    stopped = start(repo, "merge", "stopped", "--into", "master", "--check", f"exec cat {gate} > {held}")
    until(stopped, "checking")
    waiting = start(repo, "merge", "next", "--into", "master", "--check", "true")
    until(waiting, "queued")
    with open(held) as held_open_by_the_check:
        os.killpg(stopped.pid, stop)
        assert held_open_by_the_check.read() == "", "reads to its end once the check is gone"

    assert (finish(stopped), finish(waiting)) == (128 + stop, 0)
    assert git(repo, "rev-parse", "master^1", "master^2").split() == [before, tip]
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert [path.name for path in (tmp_path / "scratch").glob("mq-*")] == []


@pytest.mark.starts_process
def test_a_caller_stopped_as_its_scratch_worktree_is_made_leaves_none(repo: Path, tmp_path: Path) -> None:
    """Halfway through adding a worktree git creates its HEAD, and runs this hook."""
    branch(repo, "feature", "feature.txt")
    stops = repo / ".git/hooks/reference-transaction"
    stops.parent.mkdir(exist_ok=True)
    stops.write_text("#!/bin/sh\nkill -s TERM -- -$(ps -o pgid= -p $$ | tr -d ' ')\n")
    stops.chmod(0o755)

    stopped = start(repo, "merge", "feature", "--into", "master", "--check", "true")

    assert finish(stopped) == 143
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert [path.name for path in (tmp_path / "scratch").glob("mq-*")] == []


@pytest.mark.starts_process
def test_a_call_under_nohup_lives_through_a_hangup(repo: Path, tmp_path: Path) -> None:
    tip = branch(repo, "feature", "feature.txt")
    os.mkfifo(tmp_path / "gate")
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        run = start(repo, "merge", "feature", "--into", "master", "--check", f"cat {tmp_path}/gate")
    finally:
        signal.signal(signal.SIGHUP, before)
    until(run, "checking")
    os.killpg(run.pid, signal.SIGHUP)
    (tmp_path / "gate").write_text("")

    assert finish(run) == 0
    assert git(repo, "rev-parse", "master^2") == tip


@pytest.mark.starts_process
def test_a_killed_callers_request_holds_nobody_up(repo: Path, tmp_path: Path) -> None:
    branch(repo, "killed", "killed.txt")
    tip = branch(repo, "next", "next.txt")
    gate, held = tmp_path / "gate", tmp_path / "held"
    os.mkfifo(gate)
    os.mkfifo(held)

    killed = start(repo, "merge", "killed", "--into", "master", "--check", f"exec cat {gate} > {held}")
    until(killed, "checking")
    with open(held) as held_open_by_the_check:
        os.killpg(killed.pid, signal.SIGKILL)
        killed.wait()
        listed_after_the_kill = queue(repo, "status", "--json").stdout
        run = queue(repo, "merge", "next", "--into", "master", "--check", "true")
        gate.write_text("")
        held_open_by_the_check.read()
        killed.stderr.read()  # to its end, once what runs the check has ended too

    assert json.loads(listed_after_the_kill) == [], "a request with no caller is in no list"
    assert run.returncode == 0 and "running now: next into master" in run.stderr
    assert git(repo, "rev-parse", "master^2") == tip
    assert list((repo / ".git/mq/master").glob("*.json")) == [], "the dead caller's request went with the next one"


@pytest.mark.starts_process
@pytest.mark.parametrize("call", ["status", "merge other --into dev"])
def test_a_call_from_a_check_or_a_build_is_refused_in_the_repo_whose_queue_runs_it(repo: Path, call: str) -> None:
    git(repo, "branch", "dev")
    branch(repo, "feature", "feature.txt")
    branch(repo, "other", "other.txt")
    before = git(repo, "rev-parse", "master", "dev")

    checked = queue(repo, "merge", "feature", "--into", "master", "--check", f"cd '{repo}' && echo m | {SCRIPT} {call}")
    built = queue(repo, "commit", "--into", "master", "--build", f"echo m | {SCRIPT} {call}")

    assert (checked.returncode, built.returncode) == (4, 1)
    for run in (checked, built):
        assert "cannot use the queues" in run.stderr
    assert git(repo, "rev-parse", "master", "dev") == before


@pytest.mark.starts_process
def test_a_check_uses_the_queues_of_another_repo_whose_checks_cannot_use_the_first_ones(repo: Path, tmp_path: Path) -> None:
    branch(repo, "feature", "feature.txt")
    git(tmp_path, "clone", "-q", str(repo), "another")
    calls_back = tmp_path / "calls-back"
    calls_back.write_text(f"cd {repo} && ! {SCRIPT} status 2> {tmp_path}/said\n")

    run = queue(repo, "merge", "feature", "--into", "master", "--check",
                f"cd {tmp_path}/another && echo m | {SCRIPT} merge origin/feature --into master --check 'sh {calls_back}'")

    assert run.returncode == 0, run.stderr
    assert git(tmp_path / "another", "rev-parse", "master^2") == git(repo, "rev-parse", "feature")
    assert "cannot use the queues" in (tmp_path / "said").read_text()


@pytest.mark.starts_process
def test_a_check_past_its_deadline_is_stopped_and_the_next_request_runs(repo: Path, tmp_path: Path) -> None:
    tips = [branch(repo, name, f"{name}.txt") for name in ("first", "hangs", "next")]
    gate = tmp_path / "gate"
    os.mkfifo(gate)
    os.mkfifo(tmp_path / "never")

    first = start(repo, "merge", "first", "--into", "master", "--check", f"cat {gate}")
    until(first, "checking")
    hangs = start(repo, "merge", "hangs", "--into", "master", "--deadline", "2", "--check", f"echo stuck here; cat {tmp_path}/never")
    until(hangs, "queued")
    following = start(repo, "merge", "next", "--into", "master", "--check", "true")
    until(following, "queued")
    gate.write_text("")
    said = hangs.stderr.read()

    assert [finish(run) for run in (first, hangs, following)] == [0, 4, 0]
    assert "was still running after 2 s and was killed" in said and "stuck here" in said
    assert git(repo, "rev-parse", "master^1^2", "master^2").split() == [tips[0], tips[2]]
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


@pytest.mark.starts_process
def test_a_stopped_check_takes_the_request_it_made_in_another_repo_with_it(repo: Path, tmp_path: Path) -> None:
    branch(repo, "feature", "feature.txt")
    git(tmp_path, "clone", "-q", str(repo), "another")
    gate, held = tmp_path / "gate", tmp_path / "held"
    os.mkfifo(gate)
    os.mkfifo(held)

    run = start(repo, "merge", "feature", "--into", "master", "--check",
                f"cd {tmp_path}/another && echo m | {SCRIPT} merge origin/feature --into master --check 'echo > {held}; exec cat {gate}'")
    inner_check_runs, call_ended = os.open(held, os.O_RDONLY | os.O_NONBLOCK), os.pidfd_open(run.pid)
    first, _, _ = select.select([inner_check_runs, call_ended], [], [])
    os.close(inner_check_runs)
    os.close(call_ended)
    assert first == [inner_check_runs], run.stderr.read()
    run.send_signal(signal.SIGTERM)
    assert finish(run) == 143

    for one in (repo, tmp_path / "another"):
        assert git(one, "worktree", "list", "--porcelain").count("worktree ") == 1


FINISHES = "import signal; signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGTERM]); open('ready', 'w').close(); signal.sigwait([signal.SIGTERM]); open('gate').close(); open('finished', 'w').close()"
IGNORES = "import os, signal; os.closerange(3, 256); signal.signal(signal.SIGTERM, signal.SIG_IGN); open('ready', 'w').close(); open('never')"


@pytest.mark.starts_process
@pytest.mark.parametrize("command", [
    "trap '' TERM; echo > ready; cat never",
    f'exec {sys.executable} -c "{IGNORES}"',
    f"""{sys.executable} -c 'import subprocess, sys; subprocess.run([sys.executable, "-c", sys.argv[1]])' "{IGNORES}\"""",
], ids=["a shell", "a program that closed its descriptors", "a child of a program that ends"])
def test_a_command_that_ignores_being_stopped_is_killed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str) -> None:
    """The leak check fails this where any of it is left."""
    monkeypatch.setenv(mq.RUNS_FOR, "a repo")
    time_stands_in(tmp_path, monkeypatch, takes=1000)

    assert mq.failure(command, tmp_path, tmp_path / "log", deadline=60, room_wait=60) == mq.Failure("was still running after 60 s and was killed")


def test_a_check_whose_steps_keep_their_own_deadline_is_never_red_for_the_whole_of_its_time() -> None:
    overdue, waited = mq.Failure("was still running after 240 s and was killed"), mq.Failure("had waited 60 s", "refused")
    assert mq.stopped(overdue, held_to=60) == mq.Failure("gave no result", "refused") and mq.stopped(overdue, held_to=0) == overdue
    assert mq.stopped(waited, held_to=60) == waited


@pytest.mark.starts_process
@pytest.mark.parametrize(("queues", "finishes"), [("a repo", True), ("another\na repo", False)], ids=["the outer mq's", "an inner mq's"])
def test_a_stopped_command_has_time_to_finish_and_one_an_inner_mq_runs_has_less(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, queues: str, finishes: bool) -> None:
    """What a stopped check may be finishing is another repo's move, or an inner mq that is ending its own check."""
    monkeypatch.setenv(mq.RUNS_FOR, queues)
    time_stands_in(tmp_path, monkeypatch, takes=20)

    mq.failure(f'exec {sys.executable} -c "{FINISHES}"', tmp_path, tmp_path / "log", deadline=60, room_wait=60)

    assert (tmp_path / "finished").exists() == finishes


SIGNALLED = """import os, signal, subprocess, sys, mq
when, check = sys.argv[1:]
hit = lambda: os.kill(os.getpid(), signal.SIGTERM)
class Popen(subprocess.Popen):
    def __init__(self, *args, preexec_fn=lambda: None, **rest):
        self.check = "shell" in rest
        hits = self.check and when == "as it is forked"
        super().__init__(*args, preexec_fn=(lambda: (hit(), preexec_fn())) if hits else preexec_fn, **rest)
        if hits or self.check and when == "as it has started":
            hit()
    def wait(self, timeout=None):
        code = super().wait(timeout)
        if self.check and when == "as it has ended":
            hit()
        return code
subprocess.Popen = Popen
sys.exit(mq.main(mq.Merge("feature", "master", check=check)))"""


@pytest.mark.starts_process
@pytest.mark.parametrize(("when", "check"), [("as it is forked", "exec cat {}"), ("as it has started", "exec cat {}"), ("as it has ended", ":")])
def test_a_call_signalled_at_an_edge_of_its_check_ends_with_it(repo: Path, tmp_path: Path, when: str, check: str) -> None:
    """The leak check fails this where the check is left running."""
    branch(repo, "feature", "feature.txt")
    before = git(repo, "rev-parse", "master")
    os.mkfifo(tmp_path / "never")

    run = subprocess.run([sys.executable, "-c", SIGNALLED, when, check.format(tmp_path / "never")], cwd=repo,
                         env={**env(repo), "PYTHONPATH": os.pathsep.join(filter(None, [str(SCRIPT.parent), os.environ.get("PYTHONPATH")]))},
                         input="a merge\n", capture_output=True, text=True)

    assert run.returncode == 143, run.stderr
    assert git(repo, "rev-parse", "master") == before
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


@pytest.mark.starts_process
def test_a_check_starts_with_no_signal_held_back(repo: Path) -> None:
    branch(repo, "feature", "feature.txt")

    run = queue(repo, "merge", "feature", "--into", "master", "--check", "grep SigBlk /proc/self/status; grep -q 'SigBlk:[[:space:]]*0*$' /proc/self/status")

    assert run.returncode == 0, run.stderr


@pytest.mark.starts_process
def test_a_build_past_its_deadline_is_refused(repo: Path, tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "gate")
    before = git(repo, "rev-parse", "master")

    run = queue(repo, "commit", "--into", "master", "--deadline", "1", "--build", f"cat {tmp_path}/gate")

    assert (run.returncode, git(repo, "rev-parse", "master")) == (1, before)
    assert "was still running after 1 s and was killed" in run.stderr


@pytest.mark.parametrize(("status", "held_to", "says"), [
    (0, 60, None), (1, 60, mq.Failure("failed")), (125, 60, mq.Failure("gave no result", "refused")), (124, 0, mq.Failure("failed")),
    (124, 60, mq.Failure("was still running after 60 s and was killed")), (137, 60, mq.Failure("was still running after 60 s and was killed"))])
def test_a_check_is_judged_by_its_exit(status: int, held_to: int, says: mq.Failure | None) -> None:
    assert mq.said_by(status, held_to) == says


def test_a_check_runs_on_this_machine_first_unless_the_repos_dev_shell_brings_its_tools() -> None:
    assert mq.machine_for((), in_shell=True) == [] and mq.machine_for((), in_shell=False) == ["--here-first"]
    assert mq.machine_for(("mem=16G",), in_shell=True) == ["--needs", "mem=16G"]


@pytest.mark.parametrize(("line", "says"), [
    ("the suite says no", "`make check` failed"),
    ("mq: the setup of c0ffee exited 3", "`make install` failed"),
    ("mq: the setup of c0ffee exited 124", "`make install` was still running after 60 s and was killed"),
    ("mq: the setup of c0ffee changed a lock, uv.lock", "`make install` changed tracked files, which would land without the change: a lock, uv.lock"),
    ("mq: the setup of another exited 3", "`make check` failed")])
def test_a_red_check_names_the_step_that_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str, says: str) -> None:
    (tmp_path / "log").write_text(f"before\n{line}\n")
    monkeypatch.setattr(mq, "failure", lambda *_, **__: mq.Failure("failed"))
    assert mq.failed_check("c0ffee", tmp_path, tmp_path / "log", "make install", "make check", 60, 60, []) == mq.Failure(says)


@pytest.mark.parametrize(("room_wait", "stopped_at", "last_words", "outcome"), [
    (100, 60 + 95, ["mq: `make check` waits for room no longer"], mq.Failure("was still running after 60 s and was killed")),
    (90, 59 + 90, [], mq.Failure("had waited 90 s for room (--room-wait) and was stopped, though nothing in it is known to have failed; "
                    "`room list` on its machine shows what runs heavy there", "refused")),
], ids=["its waits stay under their limit", "its waits reach their limit"])
def test_the_time_a_check_waits_for_room_counts_towards_a_limit_of_its_own(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, room_wait: int, stopped_at: int, last_words: list[str], outcome: mq.Failure) -> None:
    fifo, now, held = tmp_path / "waits", [0.0], []
    os.mkfifo(fifo)

    def asks() -> None:
        held.append(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        os.write(held[-1], b"waits\n")

    def starts() -> None:
        os.close(held.pop(0))

    happens = iter([
        (20, asks), (40, starts),
        (39, asks), (30, asks), (0, starts), (25, starts),  # a second run asks before the first one starts: one wait of 55 s
    ])

    def ended(pid: int, within: float, *or_read: int) -> bool:
        if select.select(or_read, [], [], 0)[0]:
            return False
        after, event = next(happens, (within, lambda: None))
        now[0] += min(after, within)
        if after <= within:
            event()
        return False

    monkeypatch.setattr(mq, "ended", ended)
    monkeypatch.setattr(mq, "time", SimpleNamespace(monotonic=lambda: now[0]))
    try:
        assert mq.past_a_limit("make check", 0, fifo, 60, room_wait) == outcome
    finally:
        for one in held:
            os.close(one)

    assert now[0] == stopped_at
    said = capsys.readouterr().err.splitlines()
    waits = "mq: `make check` waits for room"
    assert [line.split(",")[0] for line in said] == [waits, "mq: `make check` waits for room no longer", waits, *last_words]
    assert f"{room_wait - 40} s more at most" in said[2]


def test_a_process_gone_before_it_is_waited_for_has_ended() -> None:
    above_every_pid = 2**22  # the kernel's PID_MAX_LIMIT

    assert mq.ended(above_every_pid, within=60)


def time_stands_in(where: Path, monkeypatch: pytest.MonkeyPatch, takes: float) -> None:
    """The deadline is reached once the command says it is `ready`, and stopped, it is done after `takes` seconds, by which its `gate` opens. No time passes in between."""
    for name in ("ready", "gate", "never"):
        os.mkfifo(where / name)
    now, waits, really_ended = [0.0], [], mq.ended

    def ended(pid: int, within: float, *or_read: int) -> bool:
        waits.append(within)
        if len(waits) == 1:
            (where / "ready").read_text()
            now[0] = within
            return False
        done = waits[0] + takes
        if now[0] < done:
            now[0] += min(within, takes)
            if now[0] < done:
                return False
            (where / "gate").write_text("")
        return really_ended(pid, 60)

    monkeypatch.setattr(mq, "ended", ended)
    monkeypatch.setattr(mq, "time", SimpleNamespace(monotonic=lambda: now[0]))


def queue(repo: Path, *args: str, message: str = "a merge\n", real: bool = False) -> subprocess.CompletedProcess[str]:
    """A call, whose check goes through the real `run-checks` where the test is of what that joins."""
    return forked.run([SCRIPT, *args], cwd=repo, env=env(repo) | ({"MQ_RUN_CHECKS": ""} if real else {}), input=message)


def start(repo: Path, *args: str) -> subprocess.Popen[str]:
    """A call left running, in a process group of its own: the script runs under `uv run`, so the group is the call.
    A shell's background job, as a test run can be, passes SIGINT on ignored."""
    make_mqs_environment()
    run = subprocess.Popen([str(SCRIPT), *args], cwd=repo, env=env(repo), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                           start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    STARTED.append(run)
    run.stdin.write("a merge\n")
    run.stdin.close()
    return run


@cache
def make_mqs_environment() -> None:
    """uv locks a script's environment in TMPDIR, which each repo here has its own of, so two calls would make it at once and one start without a Python."""
    subprocess.run([SCRIPT, "--help"], env=ENV, stdout=subprocess.DEVNULL, check=True)


def until(run: subprocess.Popen[str], word: str) -> str:
    """The first line of the run's stderr holding the word; the run saying it is the event the test waits on."""
    said = []
    for line in run.stderr:
        if word in line:
            return line
        said.append(line)
    raise AssertionError(f"the run ended without saying {word!r}, exited {run.wait()} and said: {''.join(said)}")


def finish(run: subprocess.Popen[str]) -> int:
    run.stderr.read()
    return run.wait()


def env(repo: Path) -> dict[str, str]:
    return {**ENV, **one_machine(repo.parent / "home"), "TMPDIR": str(repo.parent / "scratch"), "MQ_RUN_CHECKS": str(repo.parent / "run-checks")}


def branch(repo: Path, name: str, path: str) -> str:
    """A branch off master's tip with one commit, which writes the path; master stays out."""
    git(repo, "checkout", "-q", "-b", name, "master")
    tip = write(repo, path, f"{path} on {name}\n")
    git(repo, "checkout", "-q", "master")
    return tip


def write(repo: Path, path: str, text: str) -> str:
    (repo / path).write_text(text)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", f"write {path}")
    return git(repo, "rev-parse", "HEAD")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, env=ENV, capture_output=True, text=True, check=True).stdout.strip()
