"""`tools/nightly_check.ts` over several nights: a scratch repo with a tracker and an origin, and an `ssh` that runs what it
is handed in the home of a machine that stands in for the far one."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
SSH = """#!/usr/bin/env bash
while [[ $1 == -* ]]; do [ "$1" = -o ] && shift; shift; done
[ "$1" = agent@far ] || exit 9
[ ! -e "$FAR/down" ] || { echo "ssh: connect to host far port 22: No route to host" >&2; exit 255; }
shift; cd "$FAR" && HOME=$FAR exec sh -c "$*"
"""
CHECKS = """test-full-path:
\t@echo ran >>$(HOME)/runs
\t@echo "test_flaky saw a page half drawn" >.test.log
\t@echo "ERROR test_flaky - 1 is not 2"; exit 1
"""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_nights_failure_is_one_open_ticket_with_its_whole_output_and_a_good_night_leaves_nothing(tmp_path: Path) -> None:
    repo, far = tmp_path / "repo", tmp_path / "far"
    env = {**ENV, "FAR": str(far), "PATH": f"{tmp_path / 'bin'}:{ENV['PATH']}", "XDG_STATE_HOME": str(tmp_path / "state"),
           "RUN_LOG_DIR": str(tmp_path / "logs")}

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, env=env, capture_output=True, text=True, check=True).stdout.strip()

    def lands(name: str, text: str) -> None:
        (repo / name).write_text(text)
        git("add", name)
        git("commit", "-qm", f"{name} changes")
        git("push", "-q", "origin", "HEAD:master")

    def night() -> dict:
        run = subprocess.run([ROOT / "node_modules/.bin/bun", "tools/nightly_check.ts", "--host", "agent@far", "--run-log", ROOT / "tests/fake-run-log"],
                             cwd=repo, env=env, capture_output=True, text=True)
        logged = json.loads((tmp_path / "logs/nightly-check.jsonl").read_text().splitlines()[-1])
        assert run.returncode == (logged["outcome"] == "fail"), run.stderr
        return logged

    def filed() -> tuple[list[Path], list[Path]]:
        assert git("-C", "agent", "status", "--porcelain") == ""
        return sorted(repo.glob("agent/tickets/*.md")), sorted(repo.glob("agent/show/*/*.log"))

    for directory in (repo / "tools", repo / "agent/tickets", far, tmp_path / "bin"):
        directory.mkdir(parents=True)
    (tmp_path / "bin/ssh").write_text(SSH)
    (tmp_path / "bin/ssh").chmod(0o755)
    for tool in ("nightly_check.ts", "release_check"):
        shutil.copy(ROOT / "tools" / tool, repo / "tools" / tool)
    (repo / "mx").symlink_to(ROOT / "mx")
    (repo / ".gitignore").write_text("agent/\n")
    git("init", "-q", "--bare", "-b", "master", str(tmp_path / "origin.git"))
    git("init", "-q", "-b", "master")
    git("init", "-q", "-b", "main", "agent")
    git("remote", "add", "origin", str(tmp_path / "origin.git"))
    git("add", "tools", ".gitignore")
    lands("Makefile", CHECKS)

    (far / "down").touch()
    assert night()["outcome"] == "skip"
    (far / "down").unlink()
    (repo / "agent/.git/index.lock").touch()
    assert night()["outcome"] == "fail", "no ticket could be committed"
    (repo / "agent/.git/index.lock").unlink()
    first = night()
    [ticket], [output] = filed()
    assert (first["outcome"], first["stats"]["failed"], first["stats"]["tickets"]) == ("ok", 1, [ticket.stem])
    assert "\nstatus: open\n" in ticket.read_text() and "ERROR test_flaky - 1 is not 2" in ticket.read_text()
    assert str(output.relative_to(repo)) in ticket.read_text()
    assert "test_flaky saw a page half drawn" in output.read_text()

    assert night()["outcome"] == "skip", "nothing landed"
    assert (far / "runs").read_text() == "ran\nran\n"

    lands("other", "a change that mends nothing\n")
    assert night()["stats"]["tickets"] == [ticket.stem]
    tickets, outputs = filed()
    assert tickets == [ticket] and len(outputs) == 2 and {o.parent.name for o in outputs} == {ticket.stem}

    lands("Makefile", "test-full-path:\n\t@echo 1 passed\n")
    before = git("-C", "agent", "rev-parse", "HEAD")
    good = night()
    assert (good["outcome"], good["stats"]["failed"]) == ("ok", 0)
    assert git("-C", "agent", "rev-parse", "HEAD") == before
    assert not (far / ".cache/mx-nightly-check/tree").exists()
