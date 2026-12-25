"""What diffview holds in memory and waits on: the pages the hub has it render anew, and a watched page's sources."""

import json
import os
import re
import subprocess
import threading
from pathlib import Path
from types import ModuleType

import pytest

from check import bin_module

WAKES = 20.0   # a deadline alone: a notice comes in milliseconds
QUIET = 0.3


@pytest.fixture(scope="module")
def diffview() -> ModuleType:
    loaded = bin_module("diffview")
    loaded.fetch_hljs = lambda langs: ""
    return loaded


# --- the pages the hub has rendered anew


def test_pages_rendered_anew_stay_within_the_bytes_allowed_them(diffview: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    data = json.loads((Path(__file__).parent / "before-packed.json").read_text())
    first, second, third, fourth = pages = [
        f'<!-- Template for bin/diffview: -->\n<meta name="diffview-code" content="0123456789abcdef">\n<script>\nconst DATA = {json.dumps({**data, "title": f"page {n}"})};\n</script>'.encode() for n in range(4)]
    size = len(diffview.on_current_template(first))
    diffview.RENDERED_ANEW.clear()
    monkeypatch.setattr(diffview, "ANEW_BYTES", int(size * 2.5))
    shown = {page: diffview.on_current_template(page) for page in (first, second, first, third)}
    assert all(f"page {n}".encode() in shown[page] for n, page in enumerate(pages[:3])), "each page is answered, held or not"
    assert list(diffview.RENDERED_ANEW.values()) == [shown[first], shown[third]], "the two that fit are the ones asked for last"
    assert diffview.on_current_template(shown[first]) is None, "a page on the current template is served as it is"
    monkeypatch.setattr(diffview, "ANEW_BYTES", size // 2)
    assert b"page 3" in diffview.on_current_template(fourth), "a page over the bound alone is answered"
    assert not diffview.RENDERED_ANEW, "and not held"


# --- the page's colours


def test_every_colour_of_the_page_is_a_token_or_a_role(diffview: ModuleType) -> None:
    text = diffview.TEMPLATE.read_text()
    colour = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b|\b(?:rgba?|hsla?|oklch|oklab|light-dark)\(", re.I)
    roles = re.search(r":root \{\n(?:  --[a-z]+: light-dark\(#\w+, #\w+\);\n)+(?:  --(?:add|del): var\(--\w+\);\n)+\}", text)
    assert set(re.findall(r"--(\w+):", roles[0])) == {"faint", "add", "del", "red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta"}
    assert colour.findall(text.replace(roles[0], "")) == []


# --- what wakes a watcher

watching = lambda check: pytest.mark.full_path(pytest.mark.starts_process(check))


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "logs").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("one\n")
    (repo / ".gitignore").write_text("logs/\n*.log\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    git(repo, "tag", "base")
    return repo


class Waiting:
    """A watched page's sources, and the wait for them to change in a thread of its own."""

    def __init__(self, diffview: ModuleType, spec: str, out: Path):
        self.sources = diffview.Sources(diffview.Args(sources=[spec]), out)
        self.last = self.sources.signature()
        self.woke = threading.Event()
        threading.Thread(target=lambda: (self.sources.wait(), self.woke.set()), daemon=True).start()

    def changed(self) -> bool:
        """Whether it woke, to sources that are not what they were."""
        return self.woke.wait(WAKES) and self.sources.signature() != self.last


@pytest.fixture
def waiting(diffview: ModuleType, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(diffview, "PACE", 0.0)
    monkeypatch.setattr(diffview, "SETTLE", 0.01)
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    return lambda range_="base..": Waiting(diffview, f"{repo}@{range_}", tmp_path / "page.html")


def edit(repo: Path) -> None:
    (repo / "a.txt").write_text("two\n")


def save_over(repo: Path) -> None:
    (repo / "a.tmp~").write_text("three\n")
    (repo / "a.tmp~").rename(repo / "a.txt")


def add_in_a_new_directory(repo: Path) -> None:
    (repo / "new").mkdir()
    (repo / "new/b.txt").write_text("b\n")


def commit(repo: Path) -> None:
    git(repo, "commit", "-q", "--allow-empty", "-m", "another")


@pytest.mark.parametrize("change", [edit, save_over, add_in_a_new_directory, commit])
@watching
def test_a_change_to_the_sources_wakes_the_watcher(waiting, repo: Path, change) -> None:
    watch = waiting()
    change(repo)
    assert watch.changed()


@watching
def test_a_file_in_a_directory_made_since_wakes_the_watcher(waiting, repo: Path) -> None:
    watch = waiting()
    (repo / "new").mkdir()
    watch.woke.wait(WAKES)
    watch.last = watch.sources.signature()
    (repo / "new/b.txt").write_text("b\n")
    watch.sources.wait()
    assert watch.sources.signature() != watch.last


@watching
def test_a_commit_wakes_the_watcher_of_a_range_of_commits(waiting, repo: Path) -> None:
    watch = waiting("base..main")
    edit(repo)
    git(repo, "commit", "-qam", "two")
    assert watch.changed()


@watching
def test_a_summary_asked_for_wakes_the_watcher(diffview: ModuleType, waiting, tmp_path: Path) -> None:
    watch = waiting()
    diffview.request_path(tmp_path / "page.html").write_text("{}")
    assert watch.woke.wait(WAKES)


@watching
def test_what_git_ignores_and_a_range_does_not_hold_leave_the_watcher_asleep(waiting, repo: Path) -> None:
    tree, commits = waiting(), waiting("base..main")
    (repo / "logs/server").write_text("a line\n")
    (repo / "server.log").write_text("a line\n")
    subprocess.run(["git", "-C", str(repo), "status"], check=True, capture_output=True, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    assert not tree.woke.wait(QUIET)
    edit(repo)
    assert tree.changed(), "which was listening all the while"
    assert not commits.woke.is_set(), "a range between commits reads nothing of the working tree"


@watching
def test_a_watcher_the_kernel_gives_no_notices_reads_its_sources_by_the_clock(diffview: ModuleType, waiting, repo: Path, monkeypatch, capsys) -> None:
    class Refused:
        inotify_init1 = staticmethod(lambda flags: -1)

    monkeypatch.setattr(diffview.ctypes, "CDLL", lambda *a, **k: Refused)
    watch = waiting()
    assert watch.woke.wait(WAKES) and "no notices of changes" in capsys.readouterr().err
    edit(repo)
    watch.sources.wait()
    assert watch.sources.signature() != watch.last
