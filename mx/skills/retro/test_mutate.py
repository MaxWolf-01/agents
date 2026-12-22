"""Checks for `mutate`, the mutation runner the retro's tests lens calls. Run: uv run --with pytest pytest test_mutate.py

The seam is the script itself, run in a scratch repo whose one function has one test. The oracle
is the user's ruling D1 in `agent/tickets/tests-review-under-ten-minutes.md`: the caller writes
each mutation as a patch, and the script applies each in its own copy of the pinned tip, runs the
named tests there, and reports per patch whether a test failed and which; and the lost-work case
the retro of 2026-11-02 names, a mutation loop reverting edits in the tree it stood in.
"""

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

MUTATE = Path(__file__).parent / "mutate"
PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_m.py"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", str(repo))
    # A line after the one the patches mutate: git apply pins a hunk with no context below it to
    # the end of the file unless it is told otherwise.
    (repo / "m.py").write_text("def add(a, b):\n    return a + b\n\nNAME = 'm'\n")
    (repo / "test_m.py").write_text("from m import add\n\ndef test_add():\n    assert add(2, 3) == 5\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "add")
    return repo


def patch(repo: Path, name: str, old: str, new: str) -> Path:
    """A mutation of m.py's return line, written as a model writes one: by hand, with no
    context, its header's line and counts wrong."""
    path = repo.parent / f"{name}.patch"
    path.write_text(f"--- a/m.py\n+++ b/m.py\n@@ -7,9 +7,9 @@\n-    {old}\n+    {new}\n")
    return path


def mutate(repo: Path, *args: str | Path) -> subprocess.CompletedProcess:
    return subprocess.run([str(MUTATE), *map(str, args)], cwd=repo, capture_output=True, text=True, timeout=120)


def verdicts(done: subprocess.CompletedProcess) -> dict[str, str]:
    return {Path(p).stem: v for p, v in (line.split(": ", 1) for line in done.stdout.splitlines()
                                        if not line.startswith("baseline:"))}


def test_each_patch_reads_killed_naming_its_failed_test_survived_or_not_applied_in_the_order_given(repo):
    """Run from a worktree of the tip on no branch, as a review's checkout is."""
    minus = patch(repo, "minus", "return a + b", "return a - b")
    swapped = patch(repo, "swapped", "return a + b", "return b + a")
    stale = patch(repo, "stale", "return a * b", "return a / b")
    checkout = repo.parent / "checkout"
    git(repo, "worktree", "add", "-q", "--detach", str(checkout), "HEAD")

    done = mutate(checkout, minus, swapped, stale, "--", *PYTEST)

    assert [Path(line.split(": ")[0]).stem for line in done.stdout.splitlines()] == ["minus", "swapped", "stale"]
    found = verdicts(done)
    assert found["minus"].startswith("killed:") and "test_m.py::test_add" in found["minus"], done.stdout
    assert found["swapped"] == "survived"
    assert found["stale"].startswith("does not apply"), done.stdout
    assert done.returncode == 1, "a patch that did not apply is no clean run"
    assert "assert -1 == 5" in Path(f"{minus}.log").read_text()


def test_a_baseline_that_fails_says_no_failure_under_a_patch_is_evidence(repo):
    (repo / "test_m.py").write_text("def test_add():\n    assert False\n")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qam", "break")

    done = mutate(repo, patch(repo, "minus", "return a + b", "return a - b"), "--", *PYTEST)

    assert done.stdout.startswith("baseline: HEAD unmutated failed"), done.stdout
    assert done.returncode == 1


def test_two_calls_with_their_patches_in_one_directory_keep_a_baseline_each(repo):
    """Two calls whose patches share a directory each write a baseline log of their own."""
    one, more, two = (patch(repo, n, "return a + b", "return b + a") for n in ("one", "more", "two"))

    mutate(repo, one, more, "--", "echo", "the first call")
    mutate(repo, two, "--", "echo", "the second call")

    assert Path(f"{one}.baseline.log").read_text() == "the first call\n"
    assert not Path(f"{more}.baseline.log").exists(), "the baseline log goes beside the first patch alone"
    assert Path(f"{two}.baseline.log").read_text() == "the second call\n"


def test_the_runs_go_at_once(repo, tmp_path):
    """Each run waits until all three, the baseline and two patches, have started; run one after
    another, the first never sees the others and times out."""
    started = tmp_path / "started"
    started.mkdir()
    barrier = f"touch {started}/$$; until [ $(ls {started} | wc -l) -ge 3 ]; do sleep 0.05; done"
    patches = [patch(repo, n, "return a + b", new) for n, new in (("one", "return b + a"), ("two", "return a+b"))]

    done = mutate(repo, "--jobs", "3", "--timeout", "20", *patches, "--", "bash", "-c", barrier)

    assert done.returncode == 0, f"timed out runs went one after another, not at once: {done.stdout}"
    assert verdicts(done) == {"one": "survived", "two": "survived"}


def test_a_run_past_its_timeout_reads_as_timed_out(repo):
    done = mutate(repo, "--timeout", "1", patch(repo, "minus", "return a + b", "return a - b"),
                  "--", "sleep", "30")

    assert verdicts(done) == {"minus": "timed out after 1s"}


def test_a_run_killed_before_its_timeout_reads_as_killed_not_timed_out(repo):
    """An OOM kill is a SIGKILL, the signal timeout's own --kill-after sends."""
    done = mutate(repo, patch(repo, "minus", "return a + b", "return a - b"),
                  "--", "bash", "-c", "git diff --quiet || kill -9 $$")

    assert verdicts(done)["minus"].startswith("killed: died of SIGKILL after "), done.stdout


def test_the_tree_it_runs_from_keeps_its_uncommitted_edits_and_they_are_not_what_is_mutated(repo):
    edited = "def add(a, b):\n    return a + b  # an edit not yet committed\n"
    (repo / "m.py").write_text(edited)

    done = mutate(repo, patch(repo, "minus", "return a + b", "return a - b"), "--", *PYTEST)

    assert verdicts(done)["minus"].startswith("killed:"), done.stdout
    assert (repo / "m.py").read_text() == edited
    assert git(repo, "status", "--porcelain") == " M m.py\n"


@pytest.mark.parametrize("failed", [
    "FAILED tests/test_parse.py::test_empty - assert 0 == 1",  # pytest
    "--- FAIL: TestEmpty (0.00s)",  # go test
    "test parse::empty ... FAILED",  # cargo test
    "not ok 1 - empty input",  # TAP
    "✖ empty input (1.2ms)",  # node --test
])
def test_a_killed_patch_names_the_failed_test_in_each_runners_words(repo, failed):
    done = mutate(repo, patch(repo, "minus", "return a + b", "return a - b"), "--",
                  "bash", "-c", f"git diff --quiet || {{ echo ok; echo {failed!r}; echo done; exit 1; }}")

    assert verdicts(done) == {"minus": f"killed: {failed}"}


def test_a_killed_patch_whose_log_is_in_no_runners_words_reads_as_its_last_line(repo):
    done = mutate(repo, patch(repo, "minus", "return a + b", "return a - b"), "--", "bash", "-c",
                  "git diff --quiet || { echo ok; echo 'make: *** [Makefile:3: test] Error 1'; echo; exit 1; }")

    assert verdicts(done) == {"minus": "killed: make: *** [Makefile:3: test] Error 1"}


def alive(pid: int) -> bool:
    """A process killed but not yet reaped is a zombie, already gone."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):  # the second when it goes mid-read
        return False


@pytest.mark.parametrize(("how", "sig", "deaf"), [
    ("a TERM to its process group, as a tool call's timeout sends", signal.SIGTERM, False),
    ("that TERM, to a mutate started with TERM ignored", signal.SIGTERM, True),
    ("a kill -9 to its process group", signal.SIGKILL, False),
])
def test_a_mutate_stopped_mid_run_leaves_none_of_its_runs_going(repo, tmp_path, how, sig, deaf):
    started = tmp_path / "started"
    started.mkdir()
    ignore = (lambda: signal.signal(signal.SIGTERM, signal.SIG_IGN)) if deaf else None
    proc = subprocess.Popen([str(MUTATE), str(patch(repo, "minus", "return a + b", "return a - b")), "--",
                             "bash", "-c", f"echo > {started}/$$; exec sleep 60"],
                            cwd=repo, env={**os.environ, "TMPDIR": str(tmp_path)}, preexec_fn=ignore,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    runs = []
    try:
        deadline = time.monotonic() + 30
        while len(runs := [int(run.name) for run in started.iterdir()]) < 2:
            assert time.monotonic() < deadline, "the runs never started"
            time.sleep(0.05)

        os.killpg(proc.pid, sig)
        proc.wait(timeout=30)
        # A signal reaches a process when it is next scheduled, a moment after the kill.
        deadline = time.monotonic() + 5
        while [pid for pid in runs if alive(pid)] and time.monotonic() < deadline:
            time.sleep(0.05)

        assert not [pid for pid in runs if alive(pid)], f"runs still going after {how}"
    finally:
        proc.kill()
        for pid in runs:
            with contextlib.suppress(ProcessLookupError):  # it ended between the look and the kill
                os.kill(pid, signal.SIGKILL)


@pytest.fixture
def web(tmp_path: Path) -> Path:
    """A node repo whose test requires `dep`, the one package of its node_modules, untracked as
    an install is; and `m.js`, the code a patch from `node_patch` mutates."""
    repo = tmp_path / "web"
    git(tmp_path, "init", "-q", str(repo))
    (repo / "m.js").write_text("module.exports = (a, b) => a + b;\n")
    (repo / "m.test.js").write_text("const test = require('node:test');\nconst assert = require('node:assert');\n"
                                    "const add = require('./m');\nconst two = require('dep');\n"
                                    "test('add', () => assert.strictEqual(add(two, 3), 5));\n")
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "add")
    (repo / "node_modules").mkdir()
    return repo


def node_patch(repo: Path, path: str, old: str, new: str) -> Path:
    patch = repo.parent / f"{Path(path).stem}.patch"
    patch.write_text(f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{old}\n+{new}\n")
    return patch


def test_every_run_reaches_the_installs_of_the_tree_it_runs_from_by_link_and_leaves_them_there(web):
    """A suite that needs its installed dependencies once failed in every copy, which held none.
    A copy links them rather than installing them again, and links no virtualenv: a linked one
    would import the tree's own code instead of the copy's."""
    dep = web / "node_modules" / "dep" / "index.js"
    dep.parent.mkdir()
    dep.write_text("module.exports = 2;\n")
    (web / ".venv").mkdir()
    mutation = node_patch(web, "m.js", "module.exports = (a, b) => a + b;", "module.exports = (a, b) => a - b;")

    done = mutate(web, mutation, "--", "bash", "-c", "test -L node_modules && test ! -e .venv && node --test m.test.js")

    assert done.returncode == 0, done.stdout
    assert verdicts(done)["m"].startswith("killed:"), done.stdout
    assert dep.read_text() == "module.exports = 2;\n"


def test_a_mutation_of_a_workspace_package_never_reads_as_survived(web):
    """A workspace's node_modules links to the repo's own packages, which a copy that linked it
    would import from the tree it was copied from, unmutated."""
    (web / "dep").mkdir()
    (web / "dep" / "index.js").write_text("module.exports = 2;\n")
    git(web, "add", ".")
    git(web, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "workspace")
    (web / "node_modules" / "dep").symlink_to("../dep")
    three = node_patch(web, "dep/index.js", "module.exports = 2;", "module.exports = 3;")

    done = mutate(web, three, "--", "node", "--test", "m.test.js")

    assert verdicts(done)["index"] != "survived", done.stdout
    assert done.stdout.startswith("baseline: HEAD unmutated failed"), done.stdout
