"""What diffview holds in memory and waits on: the pages the hub has it render anew, and a watched page's sources."""

import base64
import json
import os
import re
import subprocess
import threading
import zlib
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from check import bin_module

WAKES = 20.0   # a deadline alone: a notice comes in milliseconds


SCRIPT = b"say('</script>')"


@pytest.fixture(scope="module")
def diffview() -> ModuleType:
    loaded = bin_module("diffview")
    loaded.fetch_hljs = lambda langs: ""
    loaded.page_script = lambda: SimpleNamespace(read=lambda: SCRIPT)
    return loaded


# --- the pages the hub has rendered anew


def test_pages_rendered_anew_stay_within_the_bytes_allowed_them(diffview: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    data = json.loads((Path(__file__).parent / "before-packed.json").read_text())
    pages = [
        f'<!-- Template for bin/diffview: -->\n<meta name="diffview-code" content="0123456789abcdef">\n<script>\nconst DATA = {json.dumps({**data, "title": f"page {n}"})};\n</script>'.encode() for n in range(4)]
    size = len(diffview.on_current_template(pages[0]))
    diffview.RENDERED_ANEW.clear()
    monkeypatch.setattr(diffview, "ANEW_BYTES", int(size * 2.5))
    held = lambda: sum(map(len, diffview.RENDERED_ANEW.values()))
    for n in (0, 1, 0, 2):
        assert f"page {n}".encode() in diffview.on_current_template(pages[n]), "each page is answered, held or not"
        assert 0 < held() <= diffview.ANEW_BYTES
    monkeypatch.setattr(diffview, "ANEW_BYTES", size // 2)
    assert b"page 3" in diffview.on_current_template(pages[3]), "a page over the bound alone is answered"
    assert held() <= diffview.ANEW_BYTES


def test_a_page_carries_its_script_which_ends_no_script_element(diffview: ModuleType, tmp_path: Path) -> None:
    out = tmp_path / "page.html"
    diffview.write_page(out, {"title": "a page", "sources": []}, "")
    page = out.read_text()
    assert r"say('<\/script>')" in page and "__PAGE__" not in page


def test_a_page_whose_script_cannot_be_had_is_not_written_and_says_why(diffview: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def missing() -> bytes:
        raise OSError("no bun")
    monkeypatch.setattr(diffview, "page_script", lambda: SimpleNamespace(read=missing))
    with pytest.raises(SystemExit, match="diffview: no bun"):
        diffview.write_page(tmp_path / "page.html", {"title": "a page", "sources": []}, "")
    assert not (tmp_path / "page.html").exists()


def test_an_empty_file_an_old_page_starts_its_history_from_is_a_text_and_an_unreadable_one_is_not(diffview: ModuleType) -> None:
    data = {"sources": [{"files": [], "commits": [], "historyBlobs": {"empty": [], "binary": False}}]}
    diffview.pack_anew(data)
    assert json.loads(zlib.decompress(base64.b64decode(data["packed"])))["texts"] == {"empty": []}


# --- the page's colours


def test_every_colour_of_the_page_is_a_token(diffview: ModuleType) -> None:
    text = diffview.TEMPLATE.read_text()
    colour = re.compile(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b|\b(?:ok)?(?:lab|lch)\(|\b(?:rgba?|hsla?|hwb|color|light-dark)\(", re.I)
    named = re.compile(r"(?<![\w-])(?:white|black|gr[ae]y|silver|red|maroon|orange|yellow|gold|olive|lime|green|teal|cyan|aqua|blue|navy|purple|fuchsia|magenta|pink|brown|beige)(?![\w-])", re.I)
    styles = re.sub(r"/\*.*?\*/", "", "".join(re.findall(r"<style>(.*?)</style>", text, re.S)), flags=re.S)
    assert colour.findall(text) == [] and named.findall(styles) == []


# --- what wakes a watcher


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

    def __init__(self, notices):
        self.notices = notices
        self.again()

    def again(self) -> None:
        self.last = self.notices.signature()
        self.woke = threading.Event()
        threading.Thread(target=lambda woke: (self.notices.wait(), woke.set()), args=(self.woke,), daemon=True).start()

    def changed(self) -> bool:
        """Whether it woke, to sources that are not what they were."""
        return self.woke.wait(WAKES) and self.notices.signature() != self.last


@pytest.fixture
def notices(diffview: ModuleType, repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(diffview, "PACE", 0.0)
    monkeypatch.setattr(diffview, "SETTLE", 0.01)
    monkeypatch.setenv("GIT_OPTIONAL_LOCKS", "0")
    return lambda range_="base..", **of: diffview.Notices(diffview.Args(**{"sources": [f"{repo}@{range_}"], **of}), tmp_path / "page.html")


@pytest.fixture
def waiting(notices):
    return lambda *a, **k: Waiting(notices(*a, **k))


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
@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_change_to_the_sources_wakes_the_watcher(waiting, repo: Path, change) -> None:
    watch = waiting()
    change(repo)
    assert watch.changed()


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_file_in_a_directory_made_since_wakes_the_watcher(waiting, repo: Path) -> None:
    watch = waiting()
    (repo / "new").mkdir()
    assert watch.woke.wait(WAKES)
    watch.again()
    (repo / "new/b.txt").write_text("b\n")
    assert watch.changed()


def notes_written(repo: Path) -> tuple[dict, Callable[[], object]]:
    notes = repo.parent / "notes.json"
    return {"notes": str(notes)}, lambda: notes.write_text('{"notes": []}')


def notes_git_ignores(repo: Path) -> tuple[dict, Callable[[], object]]:
    return {"notes": str(repo / "logs/notes.json")}, lambda: (repo / "logs/notes.json").write_text('{"notes": []}')


def file_in_a_compared_directory(repo: Path) -> tuple[dict, Callable[[], object]]:
    old, new = repo.parent / "old", repo.parent / "new"
    old.mkdir(), (new / "sub").mkdir(parents=True)
    return {"sources": [f"{old}={new}"]}, lambda: (new / "sub/a.txt").write_text("one\n")


def commit_in_a_linked_worktree(repo: Path) -> tuple[dict, Callable[[], object]]:
    linked = repo.parent / "linked"
    git(repo, "worktree", "add", "-q", "-b", "other", str(linked))
    return {"sources": [f"{linked}@base.."]}, lambda: commit(linked)


@pytest.mark.parametrize("source", [notes_written, notes_git_ignores, file_in_a_compared_directory, commit_in_a_linked_worktree])
@pytest.mark.full_path
@pytest.mark.starts_process
def test_every_kind_of_source_wakes_the_watcher(waiting, repo: Path, source) -> None:
    of, change = source(repo)
    watch = waiting(**of)
    change()
    assert watch.changed()


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_commit_wakes_the_watcher_of_a_range_of_commits(waiting, repo: Path) -> None:
    watch = waiting("base..main")
    edit(repo)
    git(repo, "commit", "-qam", "two")
    assert watch.changed()


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_summary_asked_for_wakes_the_watcher(diffview: ModuleType, waiting, tmp_path: Path) -> None:
    watch = waiting()
    diffview.request_path(tmp_path / "page.html").write_text("{}")
    assert watch.woke.wait(WAKES)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_nothing_git_ignores_or_a_range_does_not_hold_is_a_change_to_the_sources(notices, repo: Path) -> None:
    tree, commits = notices(), notices("base..main")
    tree.signature(), commits.signature()
    (repo / "logs/server").write_text("a line\n")
    (repo / "server.log").write_text("a line\n")
    subprocess.run(["git", "-C", str(repo), "status"], check=True, capture_output=True, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    assert not tree.heard()
    edit(repo)
    assert tree.heard(), "which was listening all the while"
    assert not commits.heard(), "a range between commits reads nothing of the working tree"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_watcher_the_kernel_gives_no_notices_reads_its_sources_by_the_clock(diffview: ModuleType, waiting, repo: Path, monkeypatch, capsys) -> None:
    class Refused:
        inotify_init1 = staticmethod(lambda flags: -1)

    monkeypatch.setattr(diffview.ctypes, "CDLL", lambda *a, **k: Refused)
    watch = waiting()
    assert watch.woke.wait(WAKES) and "no notices of changes" in capsys.readouterr().err
    edit(repo)
    watch.notices.wait()
    assert watch.notices.signature() != watch.last
