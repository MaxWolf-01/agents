"""Checks that a retro's run is joined: that `retro_run.py` hands what it reads, off git, the homes and
its run directory, to the rules of `retro_decisions.py` and `retro_collect.py`, and does what they say.
What each rule decides is test_retro_decisions.py's and test_retro_collect.py's.

A few whole runs go through the command, their model runs a stub `claude` on PATH that records its command
line and what the run directory held when it started, and writes what its stage owes: a workflow retro's
first run from a worktree, one that takes up a comment of max's after earlier runs, a repo retro over the
repos its tracker plans, one resumed after a stage failed, one stopped and one killed. The oracle is the
stub's record and git's own of the commit and the index (retro-semi-automated, "The run script's commit").

The end of a run enters at `land`: given a run directory whose stages are done and a scratch agent repo,
what is committed and filed, and what a commit that fails leaves. The refusals enter at `run_retro`.
Each scratch repo is written in one git call.
Run: make test, or pytest on this file with tyro, pyyaml and markdown-it-py[linkify].
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest

import retro_collect
import retro_run
from history import InMemory
from retro_checks import FIRST, SINCE, SLOW_SUITE, Transcript, at, checked_out, eventually, git, last_logged, ticket
from retro_decisions import WORKFLOW, Terms, dirname

WEEK, DAY = timedelta(weeks=1), timedelta(days=1)

def reported(agent: Path, state: str = "live", runs: int = 1) -> None:
    """Commits on top of `agent`'s branch: `runs` earlier runs' reports, the last ended at FIRST, then
    max's verdict written into the newest; and his comment C1 on its page, not committed."""
    held = InMemory()
    tip: tuple[str, ...] = ()
    files = {name: (agent / name).read_text() for name in ("retro/repos", "tickets/a.md")}
    for back in reversed(range(runs)):
        until = FIRST - back * WEEK
        tip = (held.commit(f"retro: a run\n\nRetro-since: {retro_run.stamp(until - WEEK)}\nRetro-until: {retro_run.stamp(until)}", *tip,
                           files={**files, "retro/report.md": f"# Workflow retro: agents\n\nRun {until.date()}\n", "retro/report.html": "a page", "retro/prompting.json": "{}",
                                  "retro/diffs/F1.patch": "the last run's\n", "retro/diffs/F9.patch": "the last run's\n"},
                           at=at(until)),)
    held.tips["refs/heads/main"] = held.commit("verdict", *tip, files={
        "retro/report.md": f"# Workflow retro: agents\n\nRun {FIRST.date()}\n\n" + SLOW_SUITE.format(state=state, history="; answered C2 2026-10-12: kept")},
        at=at(FIRST + DAY))
    checked_out(held, agent)
    (agent / "retro/report.html.state.json").write_text(json.dumps({"comments": [
        {"id": "C1", "entry": "F1", "at": "2026-10-14T09:00:00Z", "report": "2026-10-12", "text": "definitely fix this please"},
        {"id": "C2", "entry": "F1", "at": "2026-10-11T09:00:00Z", "report": "2026-10-05", "text": "keep it"}]}))


def took_up(*slugs: str, comment: str = "C1") -> str:
    """Synthesis's take-ups: one ticket per slug for max's comment on F1."""
    return json.dumps([dict(entry="F1", comment=comment, slug=slug, title="Run the suite in parallel", priority=2, size="S",
                            brief="The suite takes nine minutes.", criteria=["The suite runs in under two minutes"])
                       for slug in slugs])


def names_its_patch(eid: str) -> str:
    return f"## Findings and candidates\n\n### {eid} The suite is slow\n\n#### Evidence and references\n\n- **State**: live\n- **Artefacts**: `retro/diffs/{eid}.patch`\n"


def ran(stub: Path) -> list[str]:
    """The stages the stub ran, in order."""
    return (stub / "order").read_text().splitlines() if (stub / "order").exists() else []


def rules(stub: Path, stage: str) -> tuple[list[str], list[str], list[str]]:
    """A stage's command line as Claude Code got it, the rules it denies and those it allows."""
    args = (stub / f"{stage}.argv").read_text().splitlines()
    return args, args[args.index("--disallowedTools") + 1:args.index("--allowedTools")], args[args.index("--allowedTools") + 1:args.index("--tools")]


def alive(pid: int) -> bool:
    """Whether a process runs: it exists and is not a zombie waiting to be reaped."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError, IndexError):  # a process exiting mid-read raises the second
        return False


# ── whole runs ───────────────────────────────────────────────────────────────


@pytest.mark.starts_process
def test_the_commit_holds_the_reports_files_alone_and_another_staged_change_stays_staged(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A first run from a session's ticket worktree, whose agent/ is a worktree of the agent repo: the
    report lands in the agent repo's main checkout."""
    monkeypatch.delenv("MX_SPAWNED", raising=False)
    agent, worktree, branch = repo / "agent", tmp_path / "agents-ticket", "ticket/x"
    git(repo, "worktree", "add", "-q", "-b", branch, str(worktree))
    git(agent, "worktree", "add", "-q", "-b", branch, str(worktree / "agent"))
    ticket_branch = git(agent, "rev-parse", branch)
    (worktree / "notes.txt").write_bytes(b"caf\xe9\r\nopen\r\n")
    (worktree / "notes.txt").chmod(0o755)
    (worktree / "draft.txt").touch()
    git(worktree, "add", "notes.txt", "draft.txt")
    git(worktree, "commit", "-qm", "notes")
    (worktree / "draft.txt").write_text("not committed yet\n")
    git(worktree, "add", "draft.txt")
    git(worktree, "config", "diff.noprefix", "true")
    before = git(worktree, "count-objects"), git(worktree, "status", "--porcelain")
    monkeypatch.setenv("STUB_REPORT", names_its_patch("F1"))
    monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", "d=diffs/F1/agents-ticket; mkdir -p $d/mx/.claude-plugin $d/docs; "
                       "printf 'caf\\351\\r\\nshut\\r\\n' > $d/notes.txt; printf '{}' > $d/mx/.claude-plugin/plugin.json; echo new > $d/docs/new.md")
    dotfiles = InMemory()
    dotfiles.tips["refs/heads/main"] = dotfiles.commit("backup: retry once", at=at(SINCE + DAY))
    (agent / "retro/repos").write_text(f"{dotfiles.write(tmp_path / 'dotfiles')}\n")
    read = Transcript(tmp_path / ".claude/projects", str(tmp_path / "elsewhere"), FIRST - 2 * DAY).says("why is the suite so slow")

    run = retro_run.run_retro(worktree, tmp_path / "data", [tmp_path / ".claude"], SINCE, until=FIRST)

    assert ran(stub) == ["read fresh", "follow up", "go deep", "lens pass", "how the user prompts", "synthesize"]
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == [
        "retro/diffs/F1.patch", "retro/prompting.json", "retro/report.html", "retro/report.md"]
    assert (git(worktree, "count-objects"), git(worktree, "status", "--porcelain")) == before, "building the patch wrote nothing into the repo"
    assert b"draft.txt" not in (agent / "retro/diffs/F1.patch").read_bytes(), "nor does it hold what the user has staged there"
    git(worktree, "apply", str(agent / "retro/diffs/F1.patch"))
    assert [(worktree / name).read_bytes() for name in ("notes.txt", "mx/.claude-plugin/plugin.json", "docs/new.md")] == [
        b"caf\xe9\r\nshut\r\n", b"{}", b"new\n"], "the patch gives the files as synthesis wrote them"
    assert os.access(worktree / "notes.txt", os.X_OK)
    assert git(agent, "diff", "--cached", "--name-only").split() == ["tickets/a.md"], \
        "the session's staged ticket is neither committed nor unstaged"
    assert git(agent, "show", "HEAD:retro/report.md") == (run / "report.md").read_text()
    assert git(agent, "log", "-1", "--format=%B").startswith(
        f"retro: the workflow retro of 2026-10-05 to 2026-10-12\n\n- F1 sharpened: seen again {run.name}\n\nRetro-since: 2026-10-05T00:00:00Z\n")
    assert last_logged(tmp_path, "agents-ticket") == f"committed {git(agent, 'rev-parse', '--short', 'HEAD').strip()} in {agent}"
    assert git(agent, "rev-parse", branch) == ticket_branch, "the report went to the main checkout, not the ticket's branch"

    assert [b["digests"] for b in json.loads((run / "batches.json").read_text())] == [[f"sessions/{read.sid}.md"]]
    assert [b["digests"] for b in json.loads((run / "prompting/batches.json").read_text())] == [[f"prompting/{read.sid}.md"]]
    assert "USER: why is the suite so slow" in (run / f"prompting/{read.sid}.md").read_text()
    assert [(line["key"], line["n"], line["example"]["text"]) for line in json.loads(git(agent, "show", "HEAD:retro/prompting.json"))["does"] if line["n"]] == [
        ("asks", 1, "why is the suite so slow")]
    assert json.loads((run / "run.json").read_text())["code"] == {"agents-ticket": str(worktree)}, "not that of the repo `retro/repos` lists"
    assert re.findall(r"^- ([\d.]+) \w{10} \(.*\): (.*)$", (run / "versions.md").read_text(), re.M) == [("1.0.0", "mx v1.0.0")]
    assert (run / "permissions/claude/auto-mode.json").is_file()
    fresh = (stub / "read fresh.argv").read_text().splitlines()
    assert "--restricted" in fresh and Path(fresh[fresh.index("--add-dir") + 1]).name == "readers"
    assert fresh[fresh.index("--add-dir") + 2].startswith("--"), "beside its readers' reports, its run directory alone"
    assert "Bash(spawn *)" in fresh
    args, denied, allowed = rules(stub, "lens pass")
    assert args[args.index("--permission-mode") + 1] == "manual" and args[args.index("--permission-prompts") + 1] == "none"
    assert f"Bash({retro_run.HERE / 'probe.py'} {run})" in allowed and f"Bash(git -C {agent} * --output*)" in denied
    assert [a for a in allowed if a.startswith("Edit(")] == [f"Edit(/{run}/**)"]
    env = (stub / "lens pass.env").read_text().splitlines()
    assert {"BASH_DEFAULT_TIMEOUT_MS=14400000", "GIT_OPTIONAL_LOCKS=0", "MX_SPAWNED=1"} <= set(env)
    assert "Agent" not in args[args.index("--tools") + 1].split(",") and not any("SUBAGENT_MODEL" in line for line in env)


@pytest.mark.starts_process
def test_a_comment_that_takes_an_entry_up_is_filed_as_an_open_ticket_the_entry_names_and_the_hypervisor_is_told(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A run after four others: its period starts where the last one's ended, its stages after
    read-fresh read the last three reports, the seed and max's open comment, and its commit holds the
    comments he saved."""
    agent, seed = repo / "agent", tmp_path / "retro-2026-09" / "REPORT.md"
    reported(agent, runs=4)
    seed.parent.mkdir()
    seed.write_text("# An earlier retro\n")
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="taken up as parallel-suite", history=""))
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite"))

    run = retro_run.run_retro(repo, tmp_path / "data", [], seed=[seed], until=FIRST + WEEK)

    filed = (agent / "tickets/parallel-suite.md").read_text()
    assert filed.startswith("---\nstatus: open\n") and "## Acceptance criteria\n\n- [ ] The suite runs in under two minutes\n" in filed
    assert "2026-10-14:\n\n> definitely fix this please\n\nThe suite takes nine minutes." in filed
    assert git(agent, "log", "-2", "--format=%s").splitlines() == [
        "retro: the workflow retro of 2026-10-12 to 2026-10-19", "file parallel-suite: the user took up the retro's F1 in C1"]
    told = (stub / "hv.argv").read_text().splitlines()
    assert told[:2] == ["tell", "--ping"] and "parallel-suite (F1, C1)" in told[2] and f"workflow retro of {repo} filed tickets in {agent / 'tickets'}," in told[2]
    assert last_logged(tmp_path) == "told the hypervisor of parallel-suite (F1, C1)"
    assert git(agent, "show", "--name-status", "--format=", "HEAD").split() == [
        "D", "retro/diffs/F1.patch", "D", "retro/diffs/F9.patch", "M", "retro/prompting.json", "M", "retro/report.html", "A", "retro/report.html.state.json", "M", "retro/report.md"], \
        "a prepared diff goes with the report it was made for"
    assert "definitely fix this please" in git(agent, "show", "HEAD:retro/report.html"), "the page bakes the comments in"

    assert "previous" not in (stub / "read fresh.seen").read_text()
    earlier = [p.removeprefix("./previous/") for p in (stub / "follow up.seen").read_text().split() if "/previous/" in p]
    assert earlier == sorted([*(f"{dirname(FIRST - n * WEEK)}.md" for n in (0, 1, 2)), "comments.md", "current.md", "seed/REPORT.md"])
    assert "answered C2" in (run / "previous/current.md").read_text(), "the report with max's verdict, not the last run's"
    assert (run / f"previous/{dirname(FIRST - WEEK)}.md").read_text().endswith("Run 2026-10-05\n")
    assert re.findall(r"^- (C\d)", (run / "previous/comments.md").read_text(), re.M) == ["C1"]


@pytest.mark.starts_process
def test_a_repo_retro_reads_every_repo_its_tracker_plans_and_keeps_one_report(tmp_path: Path, stub: Path, code: Path) -> None:
    """Its first run, given no --since, and due by the merge quartz took."""
    projects, agent, quartz, jarvis = tmp_path / ".claude/projects", code / "agent", tmp_path / "quartz", tmp_path / "jarvis"
    (agent / "tickets/backup-timer.md").write_text(ticket("review"))
    git(agent, "add", "tickets/backup-timer.md")
    worktree = tmp_path / "live worktrees/graph"
    git(quartz, "worktree", "add", "-q", "--detach", str(worktree))
    counted = [Transcript(projects, str(cwd), SINCE + 2 * DAY).says("the graph is wrong") for cwd in (quartz, worktree)]
    for elsewhere in (jarvis, code / "secrets"):
        Transcript(projects, str(elsewhere), SINCE + 2 * DAY).says("SOMEWHERE-ELSE")

    run = retro_run.run_retro(code, tmp_path / "data", [projects.parent], until=FIRST, after_merges=1, first_weeks=1)

    assert ran(stub) == ["read fresh", "follow up", "lens pass", "how the user prompts", "synthesize"]
    log = (tmp_path / "data/dotfiles/runs.log").read_text()
    assert "started: repo retro of " in log and "; due: 1 merges into its trunks since 2026-10-05T02:00:00Z\n" in log
    assert {p.stem for p in (run / "sessions").glob("*.md")} == {t.sid for t in counted}
    assert {Path(p).stem for b in json.loads((run / "prompting/batches.json").read_text()) for p in b["digests"]} == {t.sid for t in counted}
    assert not (run / "permissions").exists(), "the permission data is the workflow retro's"
    assert sorted(p.name for p in (run / "git").glob("*.md")) == ["dotfiles.md", "quartz.md"]
    assert "backup: retry once" in (run / "git/dotfiles.md").read_text() and "THEME-TOGGLE-REPORT" in (run / "git/dotfiles.md").read_text()
    assert f"## {code}\n\n- 1 .gitignore\n- 1 backup.sh\n\n## {quartz}\n\n- 1 quartz.config.ts\n" in (run / "touched.md").read_text()
    held = {kind: {p.stem: p.read_text() for p in (run / kind).glob("*.md")} for kind in ("proposed", "in-flight")}
    assert held == {"proposed": {"flaky-backup": ticket("proposed")}, "in-flight": {
        "theme-toggle": ticket("open", ("quartz",)), "backup-timer": ticket("claimed")}}, "as committed, not as a session left them"
    assert f"- {quartz}\n" in (run / "prompts/lens-pass.md").read_text().split("## Steps")[0]
    assert json.loads((run / "run.json").read_text())["code"] == {"dotfiles": str(code), "quartz": str(quartz)}, "each named as in git/"
    args, denied, allowed = rules(stub, "lens pass")
    assert f"Read(/{agent}/sessions/**)" in denied, "no stage may read the agent repo's session pages"
    assert str(quartz) in args[args.index("--add-dir") + 1:args.index("--disallowedTools")]
    assert f"Bash(git -C {quartz} log *)" in allowed and not any(f"git -C {agent} " in rule for rule in allowed)
    assert git(agent, "log", "-1", "--format=%s") == "retro: the repo retro of 2026-10-05 to 2026-10-12\n"
    assert git(agent, "diff", "--cached", "--name-only").split() == ["tickets/backup-timer.md"]
    assert not (quartz / "agent").exists()


@pytest.mark.starts_process
def test_a_resumed_run_keeps_its_period_and_runs_only_the_stages_that_left_out_a_file(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_FAILS_AT", "follow up")
    with pytest.raises(SystemExit) as failed:
        retro_run.run_retro(repo, tmp_path / "data", [], SINCE, until=FIRST)
    run = tmp_path / "data/agents/runs" / dirname(FIRST)
    assert failed.value.code == 1 and ran(stub) == ["read fresh", "follow up"], "no stage after the one that failed ran"
    assert last_logged(tmp_path) == f"failed: follow-up exited 1; its output is {run / 'follow-up'}.log"
    assert "API Error: overloaded" in (run / "follow-up.log").read_text()
    monkeypatch.delenv("STUB_FAILS_AT")
    (stub / "order").unlink()

    def resume(stages_only: bool = False) -> Path:
        return retro_run.run_retro(repo, tmp_path / "data", [], resume=run, model="claude-sonnet-5-5", effort="medium", stages_only=stages_only)

    head = git(repo / "agent", "rev-parse", "HEAD")
    monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", "mkdir -p diffs/F1/agents/mx/.claude-plugin diffs/F2/agents; echo x > diffs/F4; echo x > diffs/F2/agents/mx; "
                       "printf '{\"version\": \"1.0.0\"}' > diffs/F1/agents/mx/.claude-plugin/plugin.json")
    with pytest.raises(SystemExit):
        resume()
    for why in ("diffs/F1 changes nothing in agents", "diffs/F2 is no change git can make a patch of: error: ", "diffs/F4 holds no directory, "):
        assert why in (tmp_path / "data/agents/runs.log").read_text()
    monkeypatch.setenv("STUB_FAILS_AT", "synthesize")
    with pytest.raises(SystemExit):
        resume()
    monkeypatch.delenv("STUB_FAILS_AT")
    monkeypatch.delenv("STUB_BEFORE_SYNTHESIS")
    assert resume(stages_only=True) == run, "synthesis starts without what it prepared before"
    assert last_logged(tmp_path) == f"stages done; the report is {run / 'report.md'}"
    assert git(repo / "agent", "rev-parse", "HEAD") == head, "a run of its stages alone commits nothing"
    assert resume() == run
    assert ran(stub) == ["follow up", "go deep", "lens pass", "how the user prompts", "synthesize", "synthesize", "synthesize"], \
        "the stages that wrote what they owe ran once, and synthesis until what it wrote passed its check"
    logged = [json.loads(line)["because"] for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert logged == ["first", "first", "cut-off", "first", "first", "first", "first", "checks", "checks"], "the stages it had not come to run for the first time"
    message = git(repo / "agent", "log", "-1", "--format=%B")
    assert f"Retro-since: {retro_run.stamp(SINCE)}\nRetro-until: {retro_run.stamp(FIRST)}" in message
    args = (stub / "synthesize.argv").read_text().splitlines()
    assert args[args.index("--model") + 1] == "claude-sonnet-5-5" and args[args.index("--effort") + 1] == "medium"
    with pytest.raises(SystemExit, match="was committed to since"):
        resume()


@pytest.fixture
def short_tmp(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A TMPDIR for what a killed run leaves there, on a path short enough for a tmux socket."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
        monkeypatch.setenv("TMPDIR", scratch)
        yield


@pytest.mark.starts_process
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc, and the parent-death signal is Linux's")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL], ids=["stopped", "killed"])
def test_a_run_stopped_or_killed_ends_the_stage_it_is_in(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, sig: signal.Signals,
        awaited: Callable[..., None], short_tmp: None) -> None:
    """Started with no --homes, it has read the sessions of the profiles under the home by then."""
    monkeypatch.setenv("STUB_HANG", "1")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    read = Transcript(tmp_path / ".claude/projects", "/home/u/elsewhere", SINCE + timedelta(days=1)).says("why is the suite so slow")
    pids = stub / "read fresh.pids"
    run = subprocess.Popen([sys.executable, retro_run.__file__, str(repo), "--since", SINCE.isoformat(),
                            "--data", str(tmp_path / "data")],
                           env={**os.environ, "HOME": str(tmp_path)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started: list[int] = []
    try:
        assert eventually(pids.exists), "the read-fresh stage started its model run"
        started = [int(p) for p in pids.read_text().split()]
        assert [p.stem for p in (tmp_path / "data/agents/runs").glob("*/sessions/*.md")] == [read.sid]
        run.send_signal(sig)
        run.wait(60)
        if sig == signal.SIGTERM:  # a stopped run waits for its stage, which takes a second to end
            assert not any(map(alive, started)), "the stage's model run and its child ended before the run did"
        assert eventually(lambda: not any(map(alive, started))), "the stage's model run and its child ended with the run"
        awaited("model-runs run")  # which ran between the run and the stage's model run, and ends on its own
    finally:
        run.kill()
        for pid in filter(alive, started):
            os.kill(pid, signal.SIGKILL)
    if sig == signal.SIGTERM:
        assert run.returncode == 128 + signal.SIGTERM
        assert last_logged(tmp_path).startswith("stopped: SIGTERM during read-fresh, which ended with it")


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc, and the parent-death signal is Linux's")
@pytest.mark.parametrize("how", ["left", signal.SIGTERM, signal.SIGKILL], ids=["left by its stage", "stopped", "killed"])
def test_a_reader_ends_with_its_stage_however_that_ends(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, how: str | signal.Signals,
        awaited: Callable[..., None], short_tmp: None) -> None:
    """A real `spawn`, `job` and tmux, and the stub `claude` for the stage and for its reader."""
    (stub / "bin/tmux").unlink()
    monkeypatch.setenv("STUB_READER", "left" if how == "left" else "waited on")
    monkeypatch.setenv("STUB_FAILS_AT", "follow up")
    pids = stub / "reader.pids"
    run = subprocess.Popen([sys.executable, retro_run.__file__, str(repo), "--since", SINCE.isoformat(),
                            "--data", str(tmp_path / "data"), "--homes", str(tmp_path / ".claude")],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert eventually(pids.exists), "the reader started its model run"
        if how != "left":
            run.send_signal(how)
        run.wait(60)
        reader = [int(p) for p in pids.read_text().split()]
        if how != signal.SIGKILL:
            assert not any(map(alive, reader)), "the reader ended before the run went on"
            assert [json.loads(line)["exit"] for line in (tmp_path / "runs.jsonl").read_text().splitlines()
                    if json.loads(line)["site"] == "spawn"] == ["stopped"], "with its line in the model run log"
        assert eventually(lambda: not any(map(alive, reader))), "the reader ended with the run"
        for left in ("tmux -D", "job __exec", "session-message"):
            awaited(left)
    finally:
        run.kill()
        awaited(kill=True)


def test_the_readers_still_running_are_stopped_and_the_ended_ones_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("ended", "running"):
        (tmp_path / "jobs" / name).mkdir(parents=True)
        (tmp_path / "jobs" / name / "meta").touch()
    (tmp_path / "jobs/ended/status").write_text("exit=0\n")
    asked: list[tuple[list[str], dict[str, str]]] = []
    monkeypatch.setattr(retro_run.subprocess, "run", lambda command, env, **_: asked.append((command, env)))
    stages = {"JOB_STATE_DIR": str(tmp_path / "jobs")}
    retro_run.end_readers(tmp_path, stages)
    assert asked == [(["job", "stop", "running"], stages)], "in the stage's own jobs, not the user's of that name"


def test_the_run_directory_keeps_each_readers_run_and_output_and_none_of_its_jobs_other_files(tmp_path: Path) -> None:
    """A stage that ran again in a resumed run adds to what its first run left."""
    place, into = tmp_path / "place", tmp_path / "run/readers/lens-pass"
    for file, text in {"readers/tests/1/report.md": "found\n", "jobs/tests/log": "report: x\n", "jobs/tests/env": "TOKEN=x"}.items():
        (place / file).parent.mkdir(parents=True, exist_ok=True)
        (place / file).write_text(text)
    (into / "before/1").mkdir(parents=True)
    retro_run.keep(place, into)
    assert sorted(str(p.relative_to(into)) for p in into.rglob("*")) == [
        "before", "before/1", "tests", "tests/1", "tests/1/report.md", "tests/log"]


@pytest.mark.starts_process
def test_a_stage_that_outlives_its_grace_after_term_is_killed() -> None:
    """A stopped run ends its stage before it exits, also a stage that ignores TERM."""
    process = subprocess.Popen(["bash", "-c", "trap '' TERM; echo ready; exec sleep 60"], stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline() == "ready\n", "TERM is ignored from here on"

    retro_run.end(process, grace=0.2)

    assert process.returncode == -signal.SIGKILL


# ── the end of a run ─────────────────────────────────────────────────────────


def land(tmp_path: Path, repo: Path, report: str = "", asked: str = "[]", base: str | None = "at HEAD") -> Path:
    """Land a run whose period ended a week after FIRST and whose stages are done; its run directory."""
    run = tmp_path / "data/agents/runs" / dirname(FIRST + WEEK)
    (run / "patches").mkdir(parents=True, exist_ok=True)
    for name, text in {"patches/built.json": '{"F1": ""}', "patches/F1.patch": "a prepared diff\n", "report.md": f"# Workflow retro: agents\n\nRun 2026-10-19\n\n{report}", "changes.md": "- F1 new\n", "take-ups.json": asked, "prompting.json": '{"weeks": []}'}.items():
        (run / name).write_text(text)
    agent = repo / "agent"
    terms = Terms(repo, FIRST, FIRST + WEEK, "", [], retro_run.blob(agent, "retro/report.md") if base == "at HEAD" else base)
    retro_run.land(agent, run, terms, WORKFLOW, retro_run.Log(tmp_path / "data/agents/runs.log", run.name))
    return run


@pytest.mark.starts_process
def test_each_qualified_tag_on_the_committed_page_links_to_what_it_names_or_is_struck_where_that_is_gone(
        tmp_path: Path, stub: Path, repo: Path) -> None:
    """`tags-linked-on-board-and-review-pages`, for the retro's page: a ticket's question it cites is
    a link to its ticket with the question as its hover words, and an entry the report no longer
    holds is struck through, in the page the commit holds."""
    agent = repo / "agent"
    (agent / "tickets/held.md").write_text("---\nstatus: open\n---\n\n# Held\n\n## Questions\n\n- [D1] **Ship it?** Or wait.\n")
    land(tmp_path, repo, "Taken up in held D1; retro F9 dropped.")
    page = git(agent, "show", "HEAD:retro/report.html")
    links, gone = re.findall(r"<a [^>]*>held D1</a>", page), re.findall(r"<s [^>]*>retro F9</s>", page)
    assert links and all('href="../tickets/held.md"' in a and 'title="held D1 · Ship it? Or wait."' in a for a in links)
    assert gone and all("href" not in s and "no longer in the retro" in s for s in gone)
    assert "retro F9" not in re.sub(r"<s [^>]*>retro F9</s>", "", page), "every mention is struck"
    assert "held D1" not in re.sub(r"<a [^>]*>held D1</a>", "", page), "every mention is linked"


def test_a_run_from_the_agents_repo_finds_the_hypervisor_beside_it_with_nothing_on_path(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A unit's PATH may lack `~/bin`, where max's `hv` links to this repo's; only the command is
    resolved here, since running it would ping the live hypervisor."""
    monkeypatch.setenv("PATH", "")
    assert retro_run.shutil.which(retro_run.HV) == str(Path(__file__).resolve().parents[3] / "hypervisor/hv")


@pytest.mark.starts_process
def test_a_hypervisor_that_cannot_be_told_leaves_the_ticket_filed_and_the_run_log_says_so(tmp_path: Path, stub: Path, repo: Path) -> None:
    agent = repo / "agent"
    reported(agent)
    (stub / "bin/hv").write_text("#!/usr/bin/env bash\necho 'HV_STORE is not set' >&2; exit 1\n")
    assert retro_run.tell_hypervisor("filed") == "hv tell exited 1: HV_STORE is not set"
    (stub / "bin/hv").unlink()
    with pytest.raises(SystemExit) as untold:
        land(tmp_path, repo, asked=took_up("parallel-suite"))
    assert untold.value.code == retro_run.UNTOLD, "a run whose take-ups nobody heard of reads apart from one that went through"
    assert git(agent, "log", "-1", "--format=%s").startswith("retro: "), "the report is committed"
    assert git(agent, "ls-tree", "--name-only", "HEAD", "retro/diffs/").split() == ["retro/diffs/F1.patch"]
    assert git(agent, "show", "HEAD:retro/diffs/F1.patch") == "a prepared diff\n", "in place of the last run's of that entry"
    assert (agent / "tickets/parallel-suite.md").is_file()
    assert last_logged(tmp_path) == "the hypervisor was not told of parallel-suite (F1, C1): no hv on PATH"


@pytest.mark.starts_process
def test_a_take_up_the_tracker_refuses_leaves_the_report_uncommitted_and_its_resume_files_the_rest_once(
        tmp_path: Path, stub: Path, repo: Path) -> None:
    agent = repo / "agent"
    reported(agent)
    head, asked = git(agent, "rev-parse", "HEAD").strip(), took_up("parallel-suite", "a")
    with pytest.raises(SystemExit):
        land(tmp_path, repo, asked=took_up("parallel-suite", comment="C9"))
    assert last_logged(tmp_path).startswith("not committed: parallel-suite takes up C9, which the page's comments do not hold; ")
    assert git(agent, "rev-parse", "HEAD").strip() == head, "nor is a ticket filed without max's words"
    with pytest.raises(SystemExit):
        land(tmp_path, repo, asked=asked)
    assert last_logged(tmp_path).startswith("not committed: filing a, which C1 took up, was refused: ")
    assert git(agent, "log", "--format=%s", f"{head}..HEAD") == "file parallel-suite: the user took up the retro's F1 in C1\n"
    git(agent, "rm", "-q", "tickets/a.md")
    git(agent, "commit", "-qm", "a goes")

    land(tmp_path, repo, asked=asked)

    filings = git(agent, "log", "--format=%s", f"{head}..HEAD").splitlines()
    assert [f for f in filings if f.startswith("file ")] == ["file a: the user took up the retro's F1 in C1",
                                                             "file parallel-suite: the user took up the retro's F1 in C1"]


@pytest.mark.starts_process
def test_a_commit_that_fails_leaves_the_agent_repo_as_it_was_and_max_s_comments_unstaged(tmp_path: Path, stub: Path, repo: Path) -> None:
    agent = repo / "agent"
    (agent / "retro/report.html.state.json").write_text('{"comments": []}')
    hook = agent / ".git/hooks/pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    head = git(agent, "rev-parse", "HEAD")
    with pytest.raises(SystemExit) as failed:
        land(tmp_path, repo)
    assert failed.value.code == 1 and last_logged(tmp_path).startswith("not committed: git commit failed")
    assert git(agent, "rev-parse", "HEAD") == head
    assert not any((agent / "retro" / name).exists() for name in ("report.md", "report.html", "prompting.json"))
    assert git(agent, "diff", "--cached", "--name-only").split() == ["tickets/a.md"], "the comments are not left staged"
    assert (agent / "retro/report.html.state.json").read_text() == '{"comments": []}'


@pytest.mark.starts_process
@pytest.mark.parametrize("report", ["a first report", "a later report"])
def test_a_commit_another_git_process_holds_the_index_for_leaves_the_agent_repo_as_it_was(
        tmp_path: Path, stub: Path, repo: Path, report: str) -> None:
    agent = repo / "agent"
    if report == "a later report":
        reported(agent)
        (agent / "retro/report.html.state.json").unlink()
    before = git(agent, "rev-parse", "HEAD"), git(agent, "status", "--porcelain", "--untracked-files=all")
    (agent / ".git/index.lock").touch()

    with pytest.raises(SystemExit) as failed:
        land(tmp_path, repo)

    (agent / ".git/index.lock").unlink()
    assert failed.value.code == 1
    assert (git(agent, "rev-parse", "HEAD"), git(agent, "status", "--porcelain", "--untracked-files=all")) == before, \
        "the report's files are as HEAD has them, and the session's staged ticket still staged"
    run = tmp_path / "data/agents/runs" / dirname(FIRST + WEEK)
    said = (tmp_path / "data/agents/runs.log").read_text().split(f" {run.name} not committed: ", 1)  # git's message spans lines
    assert len(said) == 2 and "index.lock" in said[1] and said[1].endswith(f"; the report stays in {run}\n")


@pytest.mark.starts_process
def test_a_commit_git_cannot_make_logs_the_command_and_what_git_printed_and_the_report_stays(tmp_path: Path, stub: Path, repo: Path) -> None:
    agent = repo / "agent"
    (agent / ".git/index").write_text("corrupt")

    with pytest.raises(subprocess.CalledProcessError):
        land(tmp_path, repo)

    logged = (tmp_path / "data/agents/runs.log").read_text()
    assert f"failed: the commit: git -C {agent} status" in logged, logged
    assert "index" in logged and logged.endswith(f"; the report stays in {tmp_path / 'data/agents/runs' / dirname(FIRST + WEEK)}\n")


@pytest.mark.starts_process
def test_mid_rebase_or_merge_nothing_is_committed_and_the_run_log_says_why(tmp_path: Path, stub: Path, repo: Path) -> None:
    """The rebase and the merge are each stopped by git on a conflict; the other operations are asked about alone."""
    agent, held = repo / "agent", InMemory()
    base = held.commit("base", files={"notes.md": "1"})
    held.tips |= {f"refs/heads/{name}": held.commit(name, base, files={"notes.md": name}) for name in ("main", "other")}
    checked_out(held, agent)
    for operation in ("rebase", "merge"):
        assert subprocess.run(["git", "-C", str(agent), operation, "other"], capture_output=True).returncode == 1
        head = git(agent, "rev-parse", "HEAD")
        with pytest.raises(SystemExit) as failed:
            land(tmp_path, repo)
        assert failed.value.code == 1 and git(agent, "rev-parse", "HEAD") == head and not (agent / "retro/report.md").exists()
        assert last_logged(tmp_path) == (
            f"not committed: {agent} is in the middle of a {operation}; the report stays in {tmp_path / 'data/agents/runs' / dirname(FIRST + WEEK)}")
        git(agent, operation, "--abort")
    for start, end, said in ((("rebase", "--apply", "other"), ("rebase", "--abort"), "a rebase"),
                             (("cherry-pick", "other"), ("cherry-pick", "--abort"), "a cherry-pick"),
                             (("revert", "--no-commit", "HEAD"), ("revert", "--abort"), "a revert"),
                             (("bisect", "start"), ("bisect", "reset"), "a bisect")):
        subprocess.run(["git", "-C", str(agent), *start], capture_output=True)
        assert retro_run.underway_in(agent) == said
        git(agent, *end)
        assert retro_run.underway_in(agent) is None


@pytest.mark.starts_process
@pytest.mark.parametrize("verdict", ["committed while the run ran", "staged"])
def test_a_verdict_written_into_the_report_is_never_overwritten(tmp_path: Path, stub: Path, repo: Path, verdict: str) -> None:
    agent = repo / "agent"
    reported(agent)
    if verdict == "staged":
        with (agent / "retro/report.md").open("a") as report:
            report.write("F1 dismissed by max\n")
        git(agent, "add", "retro/report.md")
    head, text = git(agent, "rev-parse", "HEAD"), (agent / "retro/report.md").read_text()
    with pytest.raises(SystemExit):
        land(tmp_path, repo, base="at HEAD" if verdict == "staged" else "the report before it")
    assert (agent / "retro/report.md").read_text() == text and git(agent, "rev-parse", "HEAD") == head
    assert last_logged(tmp_path).startswith("not committed: ")


# ── a run that does not start ────────────────────────────────────────────────


@pytest.mark.starts_process
def test_a_gated_repo_retro_counts_the_merges_into_the_trunk_of_every_repo_its_tracker_plans_and_its_runs_hold_it(
        tmp_path: Path, stub: Path, code: Path, capsys: pytest.CaptureFixture) -> None:
    def checked(needed: int) -> dict:
        with pytest.raises(SystemExit) as ended:
            retro_run.run_retro(code, tmp_path / "data", [], SINCE, until=FIRST, after_merges=needed, check=True)
        assert not ended.value.code
        return json.loads(capsys.readouterr().out)

    def gated(needed: int) -> str:
        with pytest.raises(SystemExit) as skipped:
            retro_run.run_retro(code, tmp_path / "data", [], SINCE, until=FIRST, after_merges=needed)
        assert skipped.value.code == retro_run.SKIPPED
        return last_logged(tmp_path, "dotfiles")

    assert checked(1) == {"due": True, "starts": True, "why": "1 merges into its trunks since 2026-10-05T00:00:00Z"}
    assert checked(2) == {
        "due": False, "starts": False, "why": "1 of 2 merges into its trunks since 2026-10-05T00:00:00Z, and its 14-day backstop falls due at 2026-10-19T00:00:00Z"}
    with pytest.raises(SystemExit, match="--check goes with --after-merges"):
        retro_run.run_retro(code, tmp_path / "data", [], SINCE, until=FIRST, check=True)
    assert not (tmp_path / "data/dotfiles/runs.log").exists(), "a check leaves no line"
    assert gated(2) == "skipped: 1 of 2 merges into its trunks since 2026-10-05T00:00:00Z, and its 14-day backstop falls due at 2026-10-19T00:00:00Z"
    with (tmp_path / "data/dotfiles/runs.log").open("a") as log:
        log.write(f"2026-10-12T02:00:00Z {dirname(FIRST)} started: repo retro of {code}\n")
    assert gated(1).endswith("but held until 2026-10-15T02:00:00Z, 3 days after its last start")
    held = checked(1)
    assert (held["due"], held["starts"]) == (True, False) and "but held until 2026-10-15T02:00:00Z" in held["why"]
    assert ran(stub) == []


@pytest.mark.starts_process
def test_a_gated_workflow_retro_counts_the_merges_into_the_agents_repos_trunk_alone(tmp_path: Path, stub: Path, repo: Path) -> None:
    """The repos `retro/repos` lists are read for their git; their code, and so their merges, are not."""
    dotfiles = InMemory()
    base = dotfiles.commit("start", at=at(SINCE + DAY))
    dotfiles.tips["refs/heads/main"] = dotfiles.commit("Merge branch", base, dotfiles.commit("step", base, at=at(SINCE + DAY)), at=at(SINCE + DAY))
    (repo / "agent/retro/repos").write_text(f"{dotfiles.write(tmp_path / 'dotfiles')}\n")
    with pytest.raises(SystemExit) as skipped:
        retro_run.run_retro(repo, tmp_path / "data", [], SINCE, until=FIRST, after_merges=1)
    assert skipped.value.code == retro_run.SKIPPED and last_logged(tmp_path).startswith("skipped: 0 of 1 merges into its trunks ")


@pytest.mark.starts_process
def test_a_run_that_fails_before_its_stages_says_why_as_its_last_line(tmp_path: Path, stub: Path, repo: Path) -> None:
    (repo / "agent/retro/repos").write_text(f"{repo}\n{tmp_path / 'moved-away'}\n")

    with pytest.raises(SystemExit) as failed:
        retro_run.run_retro(repo, tmp_path / "data", [], SINCE, until=FIRST)

    assert failed.value.code == 1
    assert last_logged(tmp_path) == f"failed: the check whether it is due: {tmp_path / 'moved-away'} is no git repo"
    assert ran(stub) == []


@pytest.mark.starts_process
@pytest.mark.parametrize("broken, says", [("collect", "collect: NotADirectoryError: "),
                                          ("tmux", "read-fresh: RuntimeError: tmux exited 1 before a reader could run on it")])
def test_a_run_that_fails_on_an_error_nobody_foresaw_says_what_it_was_as_its_last_line(
        tmp_path: Path, stub: Path, repo: Path, broken: str, says: str) -> None:
    """And it leaves its caller's signal handlers as it found them: a run in-process once left TERM
    ignored, and every process started after it unstoppable."""
    if broken == "tmux":
        (stub / "bin/tmux").write_text("#!/usr/bin/env bash\nexit 1\n")
    else:
        (tmp_path / "data/agents").mkdir(parents=True)
        (tmp_path / "data/agents/runs").write_text("a file where the runs' directory goes")
    found = {s: signal.getsignal(s) for s in retro_run.STOP}

    with pytest.raises((OSError, RuntimeError)):
        retro_run.run_retro(repo, tmp_path / "data", [], SINCE, until=FIRST)

    assert last_logged(tmp_path).startswith(f"failed: {says}") and ran(stub) == []
    assert {s: signal.getsignal(s) for s in retro_run.STOP} == found


@pytest.mark.starts_process
def test_a_repo_whose_agent_directory_is_no_repo_of_its_own_is_refused_with_the_reason(tmp_path: Path, stub: Path) -> None:
    code = InMemory().write(tmp_path / "quartz-knowledge-base")
    (code / "agent/tickets").mkdir(parents=True)

    with pytest.raises(SystemExit, match=f"{code / 'agent'} is no agent repo"):
        retro_run.run_retro(code, tmp_path / "data", [], SINCE, until=FIRST)

    assert ran(stub) == [] and not (code / "agent/retro").exists()


@pytest.mark.starts_process
def test_nothing_a_run_writes_lands_in_a_git_repository(tmp_path: Path, stub: Path, repo: Path) -> None:
    scratch = InMemory().write(tmp_path / "scratch")

    with pytest.raises(SystemExit, match="inside a git work tree"):
        retro_run.run_retro(repo, scratch / "data", [], SINCE, until=FIRST)

    assert sorted(p.name for p in scratch.iterdir()) == [".git"]


@pytest.mark.starts_process
def test_a_run_refused_before_its_stages_names_what_is_wrong_and_runs_none(tmp_path: Path, stub: Path, repo: Path) -> None:
    with pytest.raises(SystemExit, match="two seed files share a name"):
        retro_run.run_retro(repo, tmp_path / "data", [], SINCE, seed=[Path("/2026-09/REPORT.md"), Path("/2026-10/REPORT.md")], until=FIRST)
    assert ran(stub) == [] and not (tmp_path / "data").exists()


def test_a_project_that_is_not_there_is_named_not_its_agent_repo(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as refused:
        retro_run.run_retro(tmp_path / "moved-away", tmp_path / "data", [])
    assert refused.value.code == f"{tmp_path / 'moved-away'} does not exist"


def test_a_repo_list_that_is_missing_or_names_a_repo_with_no_path_is_refused_by_name(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as missing:
        retro_run.read_list(tmp_path / "repos")
    assert missing.value.code == f"{tmp_path / 'repos'} is missing"
    (tmp_path / "repos").write_text("# the repos\n\n/agents\n  # another\n /dotfiles \n")
    assert retro_run.read_list(tmp_path / "repos") == ["/agents", "/dotfiles"]
    (tmp_path / "repos.toml").write_text('[quartz]\nintegration = "v4"\n')
    with pytest.raises(SystemExit) as unnamed:
        retro_collect.planned(tmp_path)
    assert "[quartz]" in str(unnamed.value.code) and "`path`" in str(unnamed.value.code)
