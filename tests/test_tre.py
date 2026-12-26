"""What mx/bin/tre cuts from a listing, and what it asks tree(1) to leave out.

The listings are drawn as whole trees and written the way tree(1) writes them, colours included, so the cut is checked against
the tree itself: --limit shows the first entries of each directory and one line saying how many it left out there.
"""

import signal
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from check import bin_module, checked

on_pipe = signal.getsignal(signal.SIGPIPE)
tre = bin_module("tre")
signal.signal(signal.SIGPIPE, on_pipe)  # tre lets a closed pager end it, which the test run is not to inherit

ON, OFF = "│\xa0\xa0 ", "    "
"""What tree(1) writes for each level above an entry: a parent with later siblings, and one without."""

name = st.text(st.characters(codec="utf-8", exclude_categories=["C", "Z"]), min_size=1, max_size=6) | st.sampled_from(["a b", "├── x", "    y", "3 directories"])
trees = st.recursive(st.lists(name.map(lambda n: (n, [])), max_size=6),
                     lambda below: st.lists(st.tuples(name, below), max_size=5), max_leaves=30)


def drawn(entries: list, before: str = "") -> list[str]:
    """The entries as tree -C writes them: a directory's name coloured."""
    lines = []
    for i, (entry, below) in enumerate(entries):
        last = i == len(entries) - 1
        lines.append(f"{before}{'└── ' if last else '├── '}" + (f"\033[01;34m{entry}\033[0m" if below else entry))
        lines += drawn(below, before + (OFF if last else ON))
    return lines


def cut(entries: list, limit: int, before: str = "") -> list[str]:
    """What --limit is to leave of them: each directory's first entries, under the lines they had, then how many are gone."""
    lines = []
    for i, (entry, below) in enumerate(entries[:limit]):
        last = i == len(entries) - 1
        lines.append(f"{before}{'└── ' if last else '├── '}{entry}")
        lines += cut(below, limit, before + (OFF if last else ON))
    if len(entries) > limit:
        lines.append(f"{before}└── … ({len(entries) - limit} more)")
    return lines


def listing(*roots: list) -> str:
    return "\n".join([line for root in roots for line in [".", *drawn(root)]] + ["", "2 directories, 3 files", ""])


@checked(100)
@given(st.lists(trees, min_size=1, max_size=2), st.integers(1, 5))
def test_a_limit_leaves_each_directorys_first_entries_and_counts_the_rest(roots: list, limit: int):
    expected = [line for root in roots for line in [".", *cut(root, limit)]] + ["", "2 directories, 3 files", ""]
    assert tre.strip_ansi(tre.apply_limit(listing(*roots), limit)).split("\n") == expected


@checked(50)
@given(trees)
def test_a_limit_nothing_reaches_leaves_the_listing_as_tree_wrote_it(entries: list):
    assert tre.apply_limit(listing(entries), 30) == listing(entries)


# --- what tree(1) is asked for


class Commands:
    """Stands in for subprocess: git answers what the case says, and tree and the pager are only written down."""

    PIPE, DEVNULL = subprocess.PIPE, subprocess.DEVNULL

    def __init__(self, git: dict[str, str], listing: str = ""):
        self.git, self.listing, self.asked, self.paged, self.stdout = git, listing, [], None, self

    def run(self, cmd: list[str], **_) -> subprocess.CompletedProcess:
        if cmd[0] == "git":
            said = self.git.get(cmd[1])
            return subprocess.CompletedProcess(cmd, int(said is None), f"{said}\n" if said else "")
        self.asked.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, self.listing)

    def Popen(self, cmd: list[str], **_) -> "Commands":
        if cmd[0] == "tree":
            self.asked.append(cmd)
        return self

    def communicate(self, text: str) -> None:
        self.paged = text

    def close(self) -> None: ...
    def wait(self) -> None: ...


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config/git").mkdir(parents=True)
    (tmp_path / "repo/sub").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "repo/sub")
    return tmp_path


def asks(monkeypatch: pytest.MonkeyPatch, *args: str, git: dict[str, str], listing: str = "") -> Commands:
    commands = Commands(git, listing)
    monkeypatch.setattr(tre, "subprocess", commands)
    monkeypatch.setattr("sys.argv", ["tre", *args])
    tre.main()
    return commands


def test_what_the_repo_and_the_user_ignore_is_left_out_from_any_directory_of_the_repo(home: Path, monkeypatch: pytest.MonkeyPatch):
    (home / "repo/.gitignore").write_text("# built\n\nbuild/\n./dist\n**/cache/\n  *.log  \na/b\n")
    (home / "config/git/ignore").write_text(".direnv\n")
    (home / "mine").write_text("*.swp\n")
    repo = {"rev-parse": str(home / "repo")}
    assert asks(monkeypatch, "-e", "docs", "-e", "x*", git=repo).asked == [["tree", "-aC", "--dirsfirst", "-I", ".git|build|dist|cache|*.log|a/b|.direnv|docs|x*"]]
    assert asks(monkeypatch, git=repo | {"config": "~/mine"}).asked[0][-1] == ".git|build|dist|cache|*.log|a/b|*.swp"


def test_outside_a_repo_the_directorys_own_gitignore_counts(home: Path, monkeypatch: pytest.MonkeyPatch):
    assert asks(monkeypatch, git={}).asked[0][-1] == ".git"
    (home / "repo/sub/.gitignore").write_text("out\n")
    assert asks(monkeypatch, git={}).asked[0][-1] == ".git|out"


@pytest.mark.parametrize(("args", "asked"), [
    (["--no-ignore"], ["-I", ".git"]), (["--no-ignore", "-e", "a", "-e", "b"], ["-I", ".git|a|b"]),
    (["-L", "2", "src", "docs"], ["-I", ".git|out", "-L", "2", "src", "docs"]),
], ids=" ".join)
def test_the_options_reach_tree(home: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], asked: list[str]):
    (home / "repo/.gitignore").write_text("out\n")
    assert asks(monkeypatch, *args, git={"rev-parse": str(home / "repo")}).asked == [["tree", "-aC", "--dirsfirst", *asked]]


def test_the_pager_gets_the_listing_cut_to_the_limit(home: Path, monkeypatch: pytest.MonkeyPatch):
    paged = asks(monkeypatch, "--limit", "1", git={}, listing=listing([("a", []), ("b", [])])).paged
    assert tre.strip_ansi(paged).split("\n")[:3] == [".", "├── a", "└── … (1 more)"]
