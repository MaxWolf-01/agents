"""The open sessions' pages drawn anew, as a new version of mx has them drawn. The seam is the command, beside a registry of
the check's own, and the oracle the pages it leaves and the log. Run: pytest test_redraw_pages.py"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import redraw_pages
import unfinished_service
from session_checks import SESSION
from session_page import PAGE, pages_directory

MX = Path(__file__).resolve().parents[2]
UV_CACHE = os.environ.get("UV_CACHE_DIR") or str(Path.home() / ".cache" / "uv")
TURN_OVER = {"type": "system", "subtype": "turn_duration", "timestamp": "2026-12-30T10:00:00.000Z", "durationMs": 1}
IDS = [SESSION, *(f"00000000-0000-4000-8000-00000000000{n}" for n in range(1, 4))]


@pytest.fixture
def opened(worked_example: Path, transcript: Path, registry: Path, stale_page: str) -> Callable[..., Path]:
    """Opens a session with the worked example's records and a page of the version before; its page."""
    ids = iter(IDS)

    def opens(status: str, *more: dict) -> Path:
        session = next(ids)
        directory = pages_directory(registry.parent, session)
        if not directory.exists():
            shutil.copytree(worked_example, directory)
        (projects := registry.parent / "projects" / "lamp").mkdir(parents=True, exist_ok=True)
        (projects / f"{session}.jsonl").write_text("\n".join([transcript.read_text().rstrip(), *(json.dumps(line, separators=(",", ":")) for line in more), ""]))
        (registry / f"{session}.json").write_text(json.dumps({"sessionId": session, "pid": os.getpid(), "status": status, "cwd": str(registry)}))
        (directory / "session.md").write_text(f"# The work of {session}\n")
        (directory / PAGE).write_text(stale_page)
        return directory / PAGE
    return opens


@pytest.fixture
def redraw(monkeypatch: pytest.MonkeyPatch, attended: Path) -> Callable[[], dict[str, dict]]:
    """Runs the command; the line it logged of each session."""
    def run() -> dict[str, dict]:
        monkeypatch.setattr(sys, "argv", ["redraw_pages.py", "session-pages:1.0.0"])
        redraw_pages.main()
        return {line["session_id"]: line for line in map(json.loads, attended.read_text().splitlines())} if attended.exists() else {}
    return run


def test_each_open_session_with_no_turn_under_way_has_its_page_drawn(opened: Callable, redraw: Callable, stale_page: str) -> None:
    pages = [opened("idle"), opened("shell"), opened("busy", TURN_OVER)]
    logged = redraw()
    assert [f"<title>The work of {session} " in page.read_text() for session, page in zip(IDS, pages)] == [True] * 3
    assert {session: line["redraw"] for session, line in logged.items()} == dict.fromkeys(IDS[:3], "page rendered")


def test_a_session_open_twice_and_at_work_in_one_process_is_left(opened: Callable, redraw: Callable, registry: Path, stale_page: str) -> None:
    page = opened("busy")
    entry = json.loads((registry / f"{IDS[0]}.json").read_text())
    for beside in ("0", "z"):  # listed before the one at work, and after it
        (registry / f"{beside}.json").write_text(json.dumps(entry | {"status": "idle"}))
    assert redraw() == {} and page.read_text() == stale_page


def test_a_session_that_takes_a_prompt_while_others_are_drawn_is_left(
    opened: Callable, redraw: Callable, registry: Path, stale_page: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages, read = [opened("idle"), opened("idle")], redraw_pages.read_session

    def read_as_the_other_starts(directory: Path, transcript: Path) -> object:
        for session in {*IDS[:2]} - {directory.name}:
            entry = registry / f"{session}.json"
            entry.write_text(json.dumps(json.loads(entry.read_text()) | {"status": "busy"}))
        return read(directory, transcript)
    monkeypatch.setattr(redraw_pages, "read_session", read_as_the_other_starts)
    assert len(redraw()) == 1
    assert [page.read_text() for page in pages].count(stale_page) == 1


def test_a_session_at_work_and_one_with_no_page_are_left(opened: Callable, redraw: Callable, stale_page: str) -> None:
    waits, works, none = opened("waiting"), opened("busy"), opened("idle")
    none.unlink()
    assert redraw() == {}
    assert (waits.read_text(), works.read_text(), none.exists()) == (stale_page, stale_page, False)


def test_a_page_that_cannot_be_drawn_is_logged_and_stays_and_the_others_are_drawn(opened: Callable, redraw: Callable, registry: Path, stale_page: str) -> None:
    broken, untold, sound = opened("idle"), opened("idle"), opened("idle")
    (broken.parent / "turns" / "04.md").write_text("no frontmatter")
    (registry.parent / "projects" / "lamp" / f"{IDS[1]}.jsonl").unlink()
    logged = redraw()
    assert broken.read_text() == untold.read_text() == stale_page != sound.read_text()
    assert [logged[session]["redraw"] for session in IDS[:3]] == ["page left as it was", "page left as it was", "page rendered"]
    assert "04.md" in logged[IDS[0]]["why"] and "no transcript" in logged[IDS[1]]["why"]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_an_mx_put_in_place_draws_the_pages_once(
    opened: Callable, tmp_path: Path, stale_page: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All but systemd: what the service would start is started here."""
    page = opened("idle")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("UV_CACHE_DIR", UV_CACHE)
    monkeypatch.setenv("UNFINISHED_DIR", str(tmp_path / "unfinished"))
    monkeypatch.setattr(unfinished_service.shutil, "which", lambda _: "systemctl")

    def ask(*command: str | Path) -> None:
        if command[0] != "systemctl":
            subprocess.run(command, check=True, timeout=60)
    for drawn in (True, False):
        page.write_text(stale_page)
        assert unfinished_service.put_in_place([("1.0.0", MX)], ask) == {}
        subprocess.run([MX / "bin/unfinished", "go"], check=True, timeout=120)
        assert (page.read_text() != stale_page) == drawn, (tmp_path / "logs/session-page/log.jsonl").read_text()
