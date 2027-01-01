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

from history import InMemory

MUTATE = Path(__file__).parent / "mutate"
PYTEST = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_m.py"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def committed(at: Path, files: dict[str, str]) -> Path:
    repo = InMemory()
    repo.tips["refs/heads/main"] = repo.commit("add", files=files)
    return repo.write(at)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Nothing is checked out in it: a run mutates HEAD, whatever the tree it is called from holds."""
    # A line after the one the patches mutate: git apply pins a hunk with no context below it to
    # the end of the file unless it is told otherwise.
    return committed(tmp_path / "repo", {"m.py": "def add(a, b):\n    return a + b\n\nNAME = 'm'\n",
                                         "test_m.py": "from m import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"})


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


@pytest.mark.starts_process
def test_each_patch_reads_killed_naming_its_failed_test_survived_or_not_applied_in_the_order_given(repo):
    """Run from a worktree of the tip on no branch, as a review's checkout is, which holds an edit
    not yet committed: it stays, and is not what is mutated."""
    minus = patch(repo, "minus", "return a + b", "return a - b")
    swapped = patch(repo, "swapped", "return a + b", "return b + a")
    stale = patch(repo, "stale", "return a * b", "return a / b")
    checkout = repo.parent / "checkout"
    git(repo, "worktree", "add", "-q", "--detach", str(checkout), "HEAD")
    edited = "def add(a, b):\n    return a * b  # an edit not yet committed\n"
    (checkout / "m.py").write_text(edited)

    done = mutate(checkout, minus, swapped, stale, "--", *PYTEST)

    assert [Path(line.split(": ")[0]).stem for line in done.stdout.splitlines()] == ["minus", "swapped", "stale"], done.stdout
    found = verdicts(done)
    assert found["minus"].startswith("killed:") and "test_m.py::test_add" in found["minus"], done.stdout
    assert found["swapped"] == "survived"
    assert found["stale"].startswith("does not apply"), done.stdout
    assert done.returncode == 1, "a patch that did not apply is no clean run"
    assert "assert -1 == 5" in Path(f"{minus}.log").read_text()
    assert (checkout / "m.py").read_text() == edited
    assert git(checkout, "status", "--porcelain") == " M m.py\n"


@pytest.mark.starts_process
def test_a_baseline_that_fails_says_no_failure_under_a_patch_is_evidence(repo):
    done = mutate(repo, patch(repo, "minus", "return a + b", "return a - b"), "--", "false")

    assert done.stdout.startswith("baseline: HEAD unmutated failed"), done.stdout
    assert done.returncode == 1


@pytest.mark.starts_process
def test_two_calls_with_their_patches_in_one_directory_keep_a_baseline_each(repo):
    """Two calls whose patches share a directory each write a baseline log of their own."""
    one, more, two = (patch(repo, n, "return a + b", "return b + a") for n in ("one", "more", "two"))

    mutate(repo, one, more, "--", "echo", "the first call")
    mutate(repo, two, "--", "echo", "the second call")

    assert Path(f"{one}.baseline.log").read_text() == "the first call\n"
    assert not Path(f"{more}.baseline.log").exists(), "the baseline log goes beside the first patch alone"
    assert Path(f"{two}.baseline.log").read_text() == "the second call\n"


@pytest.mark.starts_process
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


@pytest.mark.starts_process
def test_a_run_past_its_timeout_reads_as_timed_out(repo):
    done = mutate(repo, "--timeout", "1", patch(repo, "minus", "return a + b", "return a - b"),
                  "--", "sleep", "30")

    assert verdicts(done) == {"minus": "timed out after 1s"}


# What a test command prints when it fails, and the verdict that names the failure.
FAILURES = {
    "pytest": ("FAILED tests/test_parse.py::test_empty - assert 0 == 1",) * 2,
    "go": ("--- FAIL: TestEmpty (0.00s)",) * 2,
    "cargo": ("test parse::empty ... FAILED",) * 2,
    "tap": ("not ok 1 - empty input",) * 2,
    "node": ("✖ empty input (1.2ms)",) * 2,
    "make, in no runner's words, by its last line": ("make: *** [Makefile:3: test] Error 1\n", "done"),
}


@pytest.mark.starts_process
def test_a_killed_patch_names_the_failed_test_in_each_runners_words(repo):
    """One call, each patch having the command print one runner's failure. The last kills the command,
    as an OOM kill does: a SIGKILL, the signal timeout's own --kill-after sends."""
    patches = []
    for n, (printed, _) in enumerate(FAILURES.values()):
        (repo.parent / f"{n}.log.txt").write_text(f"ok\n{printed}\ndone\n\n")
        patches.append(patch(repo, str(n), "return a + b", f"exit {n}"))
    patches.append(patch(repo, "oom", "return a + b", "kill"))
    command = (f"grep -q 'a + b' m.py && exit 0; grep -q kill m.py && kill -9 $$; "
               f"cat {repo.parent}/$(sed -n 's/^    exit //p' m.py).log.txt; exit 1")

    found = verdicts(mutate(repo, *patches, "--", "bash", "-c", command))

    assert found.pop("oom").startswith("killed: died of SIGKILL after ")
    assert list(found.values()) == [f"killed: {named}" for _, named in FAILURES.values()]


def alive(pid: int) -> bool:
    """A process killed but not yet reaped is a zombie, already gone."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):  # the second when it goes mid-read
        return False


@pytest.mark.starts_process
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
                             "bash", "-c", f"echo > {started}/$$; exec sleep 600"],
                            cwd=repo, env={**os.environ, "TMPDIR": str(tmp_path)}, preexec_fn=ignore,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    runs = []
    try:
        deadline = time.monotonic() + 120
        while len(runs := [int(run.name) for run in started.iterdir()]) < 2:
            assert time.monotonic() < deadline, "the runs never started"
            time.sleep(0.05)

        os.killpg(proc.pid, sig)
        proc.wait(timeout=120)
        # A signal reaches a process when it is next scheduled, a moment after the kill.
        deadline = time.monotonic() + 30
        while [pid for pid in runs if alive(pid)] and time.monotonic() < deadline:
            time.sleep(0.05)

        assert not [pid for pid in runs if alive(pid)], f"runs still going after {how}"
    finally:
        proc.kill()
        for pid in runs:
            with contextlib.suppress(ProcessLookupError):  # it ended between the look and the kill
                os.kill(pid, signal.SIGKILL)


# A node repo whose test requires `dep`.
WEB = {"m.js": "module.exports = (a, b) => a + b;\n",
       "m.test.js": "const test = require('node:test');\nconst assert = require('node:assert');\n"
                    "const add = require('./m');\nconst two = require('dep');\n"
                    "test('add', () => assert.strictEqual(add(two, 3), 5));\n"}


def node_patch(repo: Path, path: str, old: str, new: str) -> Path:
    patch = repo.parent / f"{Path(path).stem}.patch"
    patch.write_text(f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{old}\n+{new}\n")
    return patch


@pytest.mark.starts_process
def test_every_run_reaches_the_installs_of_the_tree_it_runs_from_by_link_and_leaves_them_there(tmp_path):
    """A suite that needs its installed dependencies once failed in every copy, which held none.
    A copy links them rather than installing them again, and links no virtualenv: a linked one
    would import the tree's own code instead of the copy's."""
    web = committed(tmp_path / "web", WEB)
    dep = web / "node_modules" / "dep" / "index.js"
    dep.parent.mkdir(parents=True)
    dep.write_text("module.exports = 2;\n")
    (web / ".venv").mkdir()
    mutation = node_patch(web, "m.js", "module.exports = (a, b) => a + b;", "module.exports = (a, b) => a - b;")

    done = mutate(web, mutation, "--", "bash", "-c", "test -L node_modules && test ! -e .venv && node --test m.test.js")

    assert done.returncode == 0, done.stdout
    assert verdicts(done)["m"].startswith("killed:"), done.stdout
    assert dep.read_text() == "module.exports = 2;\n"


@pytest.mark.starts_process
def test_a_mutation_of_a_workspace_package_never_reads_as_survived(tmp_path):
    """A workspace's node_modules links to the repo's own packages, which a copy that linked it
    would import from the tree it was copied from, unmutated."""
    web = committed(tmp_path / "web", {**WEB, "dep/index.js": "module.exports = 2;\n"})
    (web / "dep").mkdir()
    (web / "dep" / "index.js").write_text("module.exports = 2;\n")
    (web / "node_modules").mkdir()
    (web / "node_modules" / "dep").symlink_to("../dep")
    three = node_patch(web, "dep/index.js", "module.exports = 2;", "module.exports = 3;")

    done = mutate(web, three, "--", "node", "--test", "m.test.js")

    assert verdicts(done)["index"] != "survived", done.stdout
    assert done.stdout.startswith("baseline: HEAD unmutated failed"), done.stdout
