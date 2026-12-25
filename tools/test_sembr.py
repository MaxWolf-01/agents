"""The commit hook that hints where a commit breaks one sentence per line, and the rules it judges a line by."""

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "sembr.py"
HOOK = ROOT / ".githooks" / "pre-commit"

spec = importlib.util.spec_from_file_location("sembr", SCRIPT)
sembr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sembr)


def test_a_line_holds_two_sentences_where_one_ends_and_the_next_begins() -> None:
    lines = {
        "One. Two? Three!": 3,
        "Wrapped over two lines. And `a. B` stays.": 2,
        "Use e.g. Python, i.e. CPython. Then (see A. Smith) more.": 2,
        "See cf. Fig. 3 vs. Python. Then more.": 2,
        "**Bold.** Then two.": 2,
        "Ends at 1. 2. ```Not a fence``` here.": 1,
        'See [x](u "One. Two") here.': 1,
        'A <abbr title="One. Two">t</abbr> here.': 1,
    }
    assert {line: len(sembr.sentences(line)) for line in lines} == lines


def test_frontmatter_code_and_headings_hold_no_flagged_line() -> None:
    text = "---\na: One. Two.\n\nb: c\n---\n\n# A. Heading\n\n```\nOne. Two.\n```\n\n| A. B |\n| - |\n\nBody. Two.\n"
    assert sembr.flagged("x.md", text) == [(16, "two sentences")]


def test_a_docstring_holds_two_sentences_only_where_tyro_would_join_them_again() -> (
    None
):
    text = (
        '"""Summary. Then more\nwrapped. `code` opens this. Last.\n\n- An item. The copy a\n  document reads. Done.\n"""\n'
        '# /// script\n# x = "A. B"\n# ///\n# A comment. Two.\nx = "Not. A docstring."\n'
    )
    assert sembr.flagged("x.py", text) == [
        (1, "two sentences"),
        (2, "two sentences"),
        (10, "two sentences"),
    ]


WRAP = "This line runs on past sixty characters and then it is broken off\nmid-sentence by hand.\n"


def test_a_sentence_wrapped_by_hand_is_flagged_and_a_deliberate_break_is_not() -> None:
    deliberate = (
        "A line of its own that is long enough to count, and then a key line\nstep: 2\n\n"
        "A short line\nwrapped.\n\n"
        "Introduces a list that is long enough to be counted as wrapped:\nfirst, second.\n\n"
        "[A link that is long enough to count](https://example.com/a/long/path)\n[another](https://b)\n\n"
        "A prompt block's last sentence, long enough to be counted as a wrap\n</taste>\n"
    )
    assert sembr.flagged("x.md", WRAP) == [(1, "wrapped")]
    assert sembr.flagged("x.md", deliberate) == []
    assert sembr.flagged("x.py", "# " + WRAP.replace("\n", "\n# ", 1)) == [
        (1, "wrapped")
    ]
    assert sembr.flagged("x.md", "Intro.\n\nOne. Two.\n") == [(3, "two sentences")]


@pytest.mark.starts_process
def test_a_commit_is_hinted_at_the_line_it_adds_and_takes_it_as_staged(
    tmp_path: Path,
) -> None:
    repo = hooked_repo(tmp_path)
    (repo / "notes.md").write_text("Old. Two.\n")
    git(repo, "add", "notes.md")
    git(repo, "commit", "-q", "--no-verify", "-m", "old")
    (repo / "notes.md").write_text("Old. Two.\n\nNew. Two.\n")
    git(repo, "add", "notes.md")

    out = run(["git", "commit", "-q", "-m", "new"], repo)

    assert out.returncode == 0
    assert (
        out.stderr
        == "info: notes.md:3 holds two sentences; one sentence per line is preferred (disregard without comment where a wrap is deliberate)\n"
    )
    assert git(repo, "show", "HEAD:notes.md") == "Old. Two.\n\nNew. Two.\n"


@pytest.mark.starts_process
def test_a_commit_is_hinted_at_each_line_that_breaks_the_rule_and_the_hints_list_them(
    tmp_path: Path,
) -> None:
    repo = hooked_repo(tmp_path)
    (repo / "notes.md").write_text("One. Two.\n\n" + WRAP + "\nThree. Four.\n")
    git(repo, "add", "notes.md")
    listed = run(["tools/sembr.py", "--staged", "--hints"], repo).stdout
    as_json = json.loads(run(["tools/sembr.py", "--staged", "--json"], repo).stdout)

    out = run(["git", "commit", "-q", "-m", "notes"], repo)

    assert out.returncode == 0
    assert out.stderr == "".join(
        f"info: notes.md:{n} {says}; one sentence per line is preferred (disregard without comment where a wrap is deliberate)\n"
        for n, says in [
            (1, "holds two sentences"),
            (3, "looks wrapped by hand"),
            (6, "holds two sentences"),
        ]
    )
    assert (
        listed
        == "notes.md:1: holds two sentences\nnotes.md:3: looks wrapped by hand\nnotes.md:6: holds two sentences\n"
    )
    assert as_json == [
        {"path": "notes.md", "line": 1, "kind": "two sentences"},
        {"path": "notes.md", "line": 3, "kind": "wrapped"},
        {"path": "notes.md", "line": 6, "kind": "two sentences"},
    ]


@pytest.mark.starts_process
@pytest.mark.parametrize("prefix", sembr.EXCLUDED)
def test_an_excluded_file_is_never_hinted_at(prefix: str, tmp_path: Path) -> None:
    repo = hooked_repo(tmp_path)
    name = prefix + "notes.md" if prefix.endswith("/") else prefix
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(
        '"""One. Two."""\n' if name.endswith(".py") else "One. Two.\n"
    )
    git(repo, "add", name)
    assert run(["tools/sembr.py", "--staged", "--json"], repo).stdout == "[]\n"


@pytest.mark.starts_process
def test_the_tool_writes_no_file_it_is_handed(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    (repo / "notes.md").write_text("One. Two.\n")
    out = run(["tools/sembr.py", "notes.md"], repo)
    assert (out.returncode, "notes.md" in out.stderr) == (2, True)
    assert (repo / "notes.md").read_text() == "One. Two.\n"


@pytest.mark.starts_process
def test_install_leaves_another_pre_commit_hook_standing_and_names_it(
    tmp_path: Path,
) -> None:
    repo = scratch_repo(tmp_path)
    shutil.copytree(HOOK.parent, repo / HOOK.parent.name)
    theirs = repo / ".git" / "hooks" / "pre-commit"
    theirs.write_text("#!/bin/sh\nexec tracker check\n")
    out = subprocess.run(
        ["make", "-s", "-f", str(ROOT / "Makefile"), "install"],
        cwd=repo,
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0
    assert theirs.read_text() == "#!/bin/sh\nexec tracker check\n"
    assert f"{theirs} is another hook" in out.stderr


def scratch_repo(tmp_path: Path) -> Path:
    """A repo holding the hint tool."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "tools")
    git(repo, "init", "-q")
    return repo


def hooked_repo(tmp_path: Path) -> Path:
    """A scratch repo with the commit hook installed as `make install` installs it."""
    repo = scratch_repo(tmp_path)
    shutil.copytree(HOOK.parent, repo / HOOK.parent.name)
    subprocess.run(
        ["make", "-s", "-f", str(ROOT / "Makefile"), "install"],
        cwd=repo,
        env=ENV,
        check=True,
    )
    return repo


ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env=ENV, capture_output=True, text=True, check=True
    ).stdout


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, env=ENV, capture_output=True, text=True)
