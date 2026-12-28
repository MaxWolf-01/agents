"""`make release-patch`, run on a scratch repo holding this repo's Makefile and what its release recipe and the setup mq gives each check run."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RELEASE_RUNS = ("Makefile", ".githooks/pre-commit", "tools/changelog_section.py", "mx/bin/mq", "mx/skills/mq/mq.py", "mx/skills/mq/move_branch.py")
PLUGIN = "mx/.claude-plugin/plugin.json"
MANIFESTS = ("mx/.antigravity-plugin/plugin.json", PLUGIN)
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


@pytest.mark.starts_process
def test_a_release_queued_behind_a_merge_lands_after_it_and_holds_the_version_and_the_changelog_alone(tmp_path: Path) -> None:
    """2026-11-29: a release run in the master checkout while another session's merge was in progress there failed to
    commit and left its changelog section staged, which that merge's commit swept in. Here the checkout holds an
    uncommitted changelog line, so it cannot follow the release, and the tag has to name the commit that landed."""
    repo = tmp_path / "repo"
    for path in RELEASE_RUNS:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, repo / path)
    for manifest in MANIFESTS:
        (repo / manifest).parent.mkdir()
        (repo / manifest).write_text('{"version": "1.0.0"}\n')
    (repo / "mx/CHANGELOG.md").write_text("## 1.0.0\n\n- the first release\n\n")
    (tmp_path / "scratch").mkdir()
    env = {**ENV, "TMPDIR": str(tmp_path / "scratch")}
    git(repo, "init", "-q", "-b", "master")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "mx v1.0.0")
    git(repo, "checkout", "-q", "-b", "feature")
    (repo / "mx/feature").write_text("a feature\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "wip")
    git(repo, "checkout", "-q", "master")
    (repo / "mx/CHANGELOG.md").write_text("a line nobody committed\n")
    gate = tmp_path / "gate"
    os.mkfifo(gate)

    merge = subprocess.Popen(["mx/bin/mq", "merge", "feature", "--into", "master", "--check", f"cat {gate}"],
                             cwd=repo, env=env, stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    merge.stdin.write("feat: the feature the release ships\n")
    merge.stdin.close()
    until(merge, "checking")
    release = subprocess.Popen(["make", "release-patch", "RELEASE_CHECK=grep -q 1.0.1 " + PLUGIN], cwd=repo, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    until(release, "position 2")
    gate.write_text("")
    merge.stderr.read(), release.stderr.read()

    assert (merge.wait(), release.wait()) == (0, 0)
    assert git(repo, "log", "--first-parent", "--format=%s", "master").splitlines() == [
        "mx v1.0.1", "feat: the feature the release ships", "mx v1.0.0"]
    assert git(repo, "show", "--format=", "--name-only", "master").splitlines() == [*MANIFESTS, "mx/CHANGELOG.md"]
    assert [json.loads(git(repo, "show", f"master:{manifest}")) for manifest in MANIFESTS] == [{"version": "1.0.1"}] * 2
    assert git(repo, "show", "master:mx/CHANGELOG.md") == "## 1.0.1\n\n- feat: the feature the release ships\n\n## 1.0.0\n\n- the first release"
    assert git(repo, "rev-parse", "mx-v1.0.1^{commit}") == git(repo, "rev-parse", "master")
    assert git(repo, "cat-file", "-t", "mx-v1.0.1") == "tag"
    assert (repo / "mx/CHANGELOG.md").read_text() == "a line nobody committed\n"


MAKEFILE = """check:
\t@echo manifests parse
test:
\t@echo "test_flaky saw a page half drawn" >.test.log; yes "test_passes PASSED" | head -99 >>.test.log
\t@echo "ERROR test_flaky - 1 is not 2"; exit 1
"""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_refused_release_keeps_the_failed_checks_whole_output_in_the_file_its_last_line_names(tmp_path: Path) -> None:
    """27 December 2026: sixteen tries in a row were refused, and each left the names of the failed checks alone."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "Makefile").write_text(MAKEFILE)
    git(repo, "init", "-q", "-b", "master")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "mx v1.0.0")

    refused = release(repo)

    assert refused.returncode == 4
    *said, last = refused.stderr.splitlines()
    assert "ERROR test_flaky - 1 is not 2" in said[-3:]
    assert "test_flaky saw a page half drawn" in Path(last.split(": ")[-1]).read_text()

    (repo / "Makefile").write_text("check test:\n\t@:\ntest-full-path:\n\t@echo test_slow is under way >.test.log.pytest.1; exec sleep 600\n")
    git(repo, "commit", "-aqm", "a check outlasts the deadline")
    *_, last = release(repo, "--deadline", "3").stderr.splitlines()
    assert "test_slow is under way" in Path(last.split(": ")[-1]).read_text()


def release(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([ROOT / "mx/bin/mq", "commit", "--into", "master", "--build", "git commit -q --allow-empty -m 'mx v1.0.1'",
                           "--check", ROOT / "tools/release_check", *args], cwd=repo, env={**ENV, "TMPDIR": str(repo.parent)}, capture_output=True, text=True)


def until(run: subprocess.Popen, word: str) -> None:
    """Reads the run's stderr up to the first line holding the word; the run saying it is the event the test waits on."""
    for line in run.stderr:
        if word in line:
            return
    raise AssertionError(f"the run ended without saying {word!r}")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, env=ENV, capture_output=True, text=True, check=True).stdout.strip()
