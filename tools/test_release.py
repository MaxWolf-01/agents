"""`make release-patch`, run on a scratch repo holding this repo's Makefile and what its release recipe and the setup mq gives each check run."""

import json
import os
import shutil
import signal
import subprocess
from pathlib import Path
from typing import IO

import pytest

from one_machine import one_machine

ROOT = Path(__file__).resolve().parent.parent
RELEASE_RUNS = ("Makefile", ".githooks/pre-commit", "tools/changelog_section.py", "tools/release_check", "mx/bin/mq", "mx/skills/mq/mq.py", "mx/skills/mq/move_branch.py",
                "mx/bin/run-checks", "mx/skills/run-checks/run_checks.py", "mx/skills/run-checks/check_runs.py",
                "mx/skills/run-checks/check_needs.py", "mx/skills/run-checks/on_host.py", "mx/bin/hosts", "mx/bin/room", "mx/hub/__init__.py", "mx/hub/translation.py", "mx/unfinished/unfinished.py",
                *(str(path.relative_to(ROOT)) for path in (ROOT / "mx/adapters").glob("**/*.py")))
PLUGIN = "mx/.claude-plugin/plugin.json"
MANIFESTS = ("mx/.antigravity-plugin/plugin.json", PLUGIN)
SCRIPTS = ("mx/diffview/page/released.js", "mx/hub/page/released.js")
ENV = {**{name: value for name, value in os.environ.items() if not name.startswith(("MAKE", "MFLAGS", "TESTS"))},  # what the `make` this suite runs under hands on
       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


@pytest.mark.starts_process
def test_a_release_queued_behind_a_merge_lands_after_it_and_holds_the_version_and_the_changelog_alone(tmp_path: Path) -> None:
    """2026-11-29: a release run in the master checkout while another session's merge was in progress there failed to
    commit and left its changelog section staged, which that merge's commit swept in. Here the checkout holds an
    uncommitted changelog line, so it cannot follow the release, and the tag has to name the commit that landed."""
    repo, env = releasing(tmp_path, {})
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
    until(merge.stderr, "checking")
    release = subprocess.Popen(["make", "release-patch", "RELEASE_NEEDS=", "RELEASE_CHECK=grep -q 1.0.1 " + PLUGIN], cwd=repo, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    until(release.stderr, "position 2")
    gate.write_text("")
    merge.stderr.read(), release.stderr.read()

    assert (merge.wait(), release.wait()) == (0, 0)
    assert git(repo, "log", "--first-parent", "--format=%s", "master").splitlines() == [
        "mx v1.0.1", "feat: the feature the release ships", "mx v1.0.0"]
    assert git(repo, "show", "--format=", "--name-only", "master").splitlines() == [*MANIFESTS, "mx/CHANGELOG.md", *SCRIPTS]
    assert [json.loads(git(repo, "show", f"master:{manifest}")) for manifest in MANIFESTS] == [{"version": "1.0.1"}] * 2
    assert git(repo, "show", "master:mx/CHANGELOG.md") == "## 1.0.1\n\n- feat: the feature the release ships\n\n## 1.0.0\n\n- the first release"
    for released in SCRIPTS:
        script = git(repo, "show", f"master:{released}")
        assert "console.log(what)" in script and ": string" not in script
    assert git(repo, "rev-parse", "mx-v1.0.1^{commit}") == git(repo, "rev-parse", "master")
    assert git(repo, "cat-file", "-t", "mx-v1.0.1") == "tag"
    assert (repo / "mx/CHANGELOG.md").read_text() == "a line nobody committed\n"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_machine_given_the_tests_another_left_runs_their_files_alone(tmp_path: Path) -> None:
    repo, env = releasing(tmp_path, {"GNUmakefile": "check test test-full-path:\n\t@echo '$@' of $(or $(TESTS),all)\n"})
    (tmp_path / "only").write_text("tests/a.test::a\nmx/test_b.py::test_1[x y]\nmx/test_b.py::test_2\n")

    def runs(only: str) -> list[str]:
        return subprocess.run(["tools/release_check"], cwd=repo, env=env | {"CHECK_ONLY": only}, capture_output=True, text=True, check=True).stdout.splitlines()

    assert runs("") == ["check of all", "test of all", "test-full-path of all"]
    assert runs(str(tmp_path / "only")) == [f"{target} of mx/test_b.py tests/a.test" for target in ("test", "test-full-path")]


CHECKS = """install release-commit:
\t@$(MAKE) -f Makefile $@
check:
\t@echo manifests parse
test:
\t@echo "test_flaky saw a page half drawn" >.test.log; yes "test_passes PASSED" | head -99 >>.test.log
\t@echo "ERROR test_flaky - 1 is not 2"; exit 1
test-full-path:
\t@echo test_slow is under way >.test.log.pytest.1; echo started; exec sleep 600
"""
"""What stands in for the repo's checks: make reads a GNUmakefile before a Makefile."""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_refused_release_keeps_the_failed_checks_whole_output_in_the_file_its_last_lines_name(tmp_path: Path) -> None:
    repo, env = releasing(tmp_path, {"GNUmakefile": CHECKS})
    (repo / "mx/feature").write_text("a feature\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "feat: a feature to release")

    refused = subprocess.run(["make", "-f", "Makefile", "release-patch", "RELEASE_NEEDS="], cwd=repo, env=env, capture_output=True, text=True)

    assert refused.returncode != 0
    said = refused.stderr.splitlines()
    *_, kept, _ = said  # the last is make's own, on the recipe that failed
    assert "ERROR test_flaky - 1 is not 2" in said[-8:], refused.stderr
    assert "test_flaky saw a page half drawn" in Path(kept.split(": ")[-1]).read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_release_check_stopped_midway_prints_what_its_stages_had_said(tmp_path: Path) -> None:
    """Stopped as mq stops it at its deadline: SIGTERM to its whole process group."""
    repo, env = releasing(tmp_path, {"GNUmakefile": CHECKS.replace("exit 1", "")})
    check = subprocess.Popen(["tools/release_check"], cwd=repo, env=env, start_new_session=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    until(check.stdout, "started")

    os.killpg(check.pid, signal.SIGTERM)

    said, _ = check.communicate(timeout=120)
    assert check.returncode != 0
    assert "==== .test.log.pytest.1\ntest_slow is under way\n" in said
    assert "ERROR test_flaky - 1 is not 2" in said.partition("==== what failed\n")[2]


def releasing(tmp_path: Path, files: dict[str, str]) -> tuple[Path, dict[str, str]]:
    """A repo at mx v1.0.0 that a release can be made in, holding these files too, and the environment to make it in."""
    repo = tmp_path / "repo"
    for path in RELEASE_RUNS:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / path, repo / path)
    for manifest in MANIFESTS:
        (repo / manifest).parent.mkdir()
        (repo / manifest).write_text('{"version": "1.0.0"}\n')
    mains = [Path(script).with_name("main.ts") for script in SCRIPTS]
    for main in mains:
        (repo / main.parent).mkdir(parents=True)
    for path, text in {"mx/CHANGELOG.md": "## 1.0.0\n\n- the first release\n\n",
                       **{main: "const what: string = 'the page';\nconsole.log(what);\n" for main in mains}, **files}.items():
        (repo / path).write_text(text)
    (tmp_path / "scratch").mkdir()
    git(repo, "init", "-q", "-b", "master")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "mx v1.0.0")
    return repo, {**ENV, **one_machine(tmp_path / "home"), "TMPDIR": str(tmp_path / "scratch")}


def until(output: IO[str], word: str) -> None:
    """Reads a run's output up to the first line holding the word; the run saying it is the event the test waits on."""
    said = []
    for line in output:
        if word in line:
            return
        said.append(line)
    raise AssertionError(f"the run ended without saying {word!r}: {''.join(said)}")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, env=ENV, capture_output=True, text=True, check=True).stdout.strip()
