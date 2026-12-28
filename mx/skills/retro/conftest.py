"""What the checks of a whole retro share: a stand-in for the model, repos to run on, and whether a scope starts here."""

import os
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

import retro_collect
import retro_run
from history import InMemory
from retro_checks import IDENTITY, SINCE, STUB, at, checked_out, git, ticket

DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def a_tests_directory_is_a_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sessions the checks write ran under pytest's scratch directory, which a retro otherwise passes over."""
    monkeypatch.setattr(retro_collect, "TEMPORARY", set())


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "stub"
    (log / "bin").mkdir(parents=True)
    (log / "bin" / "claude").write_text(STUB)
    (log / "bin" / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{log / 'bin'}:{os.environ['PATH']}")
    for key, value in IDENTITY.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("STUB_LOG", str(log))
    monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    # a tmux server that hosts nothing, since no stage starts a reader but in the full-path checks, which take this away
    (log / "bin" / "tmux").write_text('#!/usr/bin/env bash\ntouch "$3"; exec sleep 300\n')
    (log / "bin" / "tmux").chmod(0o755)
    # the hypervisor a run tells of its take-ups: this records what it was told, and no real one is reached
    (log / "bin" / "hv").write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" > "$STUB_LOG/hv.argv"\n')
    (log / "bin" / "hv").chmod(0o755)
    monkeypatch.setattr(retro_run, "HV", str(log / "bin" / "hv"))
    return log


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The agents repo, holding the mx plugin, released before the period and in it, and its agent repo with
    `retro/repos` and a staged ticket."""
    code, agent = InMemory(), InMemory()
    before = code.commit("mx v0.9.0", files={"mx/.claude-plugin/plugin.json": '{"version": "0.9.0"}'}, at=at(SINCE - DAY))
    code.tips["refs/heads/main"] = code.commit("mx v1.0.0", before, files={"mx/.claude-plugin/plugin.json": '{"version": "1.0.0"}'}, at=at(SINCE + DAY))
    repo = checked_out(code, tmp_path / "agents")
    agent.tips["refs/heads/main"] = agent.commit("tracker", at=at(SINCE - DAY), files={
        "retro/repos": f"# the repos\n{repo}\n", "tickets/a.md": ticket("proposed")})
    checked_out(agent, repo / "agent")
    (repo / "agent/tickets/a.md").write_text(ticket("proposed") + "\nedited by a session\n")
    git(repo / "agent", "add", "tickets/a.md")
    return repo


@pytest.fixture
def code(tmp_path: Path) -> Path:
    """The dotfiles, whose tracker plans two repos beside them, quartz, which took a merge in the
    period, and jarvis, which has an agent repo of its own, and leaves out one inside them, secrets; a session's edit of a ticket is staged."""
    code, quartz, agent = InMemory(), InMemory("v4"), InMemory()
    code.tips["refs/heads/main"] = code.commit("backup: retry once", files={".gitignore": "agent/\n", "backup.sh": "1"}, at=at(SINCE + DAY))
    base = quartz.commit("quartz: dark mode", files={"quartz.config.ts": "1"}, at=at(SINCE + DAY))
    quartz.tips["refs/heads/v4"] = quartz.commit("Merge branch 'dark'", base, quartz.commit("dark", base, at=at(SINCE + DAY)), at=at(SINCE + DAY))
    agent.tips["refs/heads/main"] = agent.commit("plan quartz", at=at(SINCE + DAY), files={
        "repos.toml": '[quartz]\npath = "../quartz"\nintegration = "v4"\n\n[jarvis]\npath = "../jarvis"\n\n[secrets]\npath = "secrets"\nretro = false\n',
        "tickets/flaky-backup.md": ticket("proposed"), "tickets/theme-toggle.md": ticket("open", ("quartz",)),
        "tickets/backup-timer.md": ticket("claimed"), "tickets/old.md": ticket("done"),
        "show/theme-toggle/report.md": "status: proposed\n\nTHEME-TOGGLE-REPORT\n"})
    (tmp_path / "jarvis/agent/.git").mkdir(parents=True)
    checked_out(quartz, tmp_path / "quartz")
    checked_out(agent, checked_out(code, tmp_path / ".dotfiles") / "agent")
    return tmp_path / ".dotfiles"


@pytest.fixture(scope="session")
def user_systemd() -> None:
    """Whether this host has a user systemd manager that starts a scope."""
    if not shutil.which("systemd-run") or subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", "true"],
                                                         capture_output=True).returncode:
        pytest.skip("no user systemd manager here, without which probe.py runs nothing")
