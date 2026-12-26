"""What a round of the disk watch reads once something changed: that, and no other unit or file. That every change reaches
the read is test_work_containers.py's, which holds a hub that watched it to one started anew."""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

import fakes
from fakes import InProcess, page

ONE = "aaaaaaaa-0000-4000-8000-000000000001"
OTHER = "bbbbbbbb-0000-4000-8000-000000000002"


@pytest.fixture
def agent(w: InProcess) -> Iterator[Path]:
    """The agent repo two running sessions work in, each with a page and a commit on a ticket of its own, the hub listening."""
    alpha = w.repo("alpha", [("map-columns", None, ONE), ("csv-import", None, OTHER), ("unrelated", None, "")])
    for session, slug in ((ONE, "map-columns"), (OTHER, "csv-import")):
        w.registered(session, cwd=alpha)
        w.statusline(session, w.clock.now, context=(10, 1000))
        page(w.home / ".claude/projects/-alpha" / f"{session}.jsonl", fakes.transcript(session, alpha))
        w.opened(page(alpha / f"agent/show/{slug}/p.html"), session)
    assert w.hub.WATCH.start()
    settled(w)
    yield alpha / "agent"
    w.hub.WATCH.off("the test is done")


def settled(w: InProcess) -> None:
    """Read until a read finds nothing: what a read first listens for is read once more."""
    for _ in range(10):
        with fakes.Reads(w.hub) as read:
            w.rail()
        if read.heard == [set()]:
            return
    raise AssertionError(f"every read finds something: {read.heard}")


def units_read(w: InProcess) -> set[str]:
    with fakes.Reads(w.hub) as read:
        w.rail()
        settled(w)
    return set(read)


def test_a_ticket_written_reads_the_unit_that_shows_it_alone(w: InProcess, agent: Path) -> None:
    fakes.ticket(agent, "map-columns", "review")
    assert units_read(w) == {ONE}
    assert [t["status"] for t in w.view(ONE)["tickets"]] == ["review"]


def test_a_ticket_no_unit_shows_reads_none(w: InProcess, agent: Path) -> None:
    fakes.ticket(agent, "unrelated", "review")
    assert units_read(w) == set()


def test_a_commit_reads_the_unit_of_the_session_that_made_it_alone(w: InProcess, agent: Path) -> None:
    w.committed(agent, "unrelated", ONE)
    assert units_read(w) == {ONE}
    assert [t["slug"] for t in w.view(ONE)["tickets"]] == ["unrelated", "map-columns"]


def test_a_transcript_that_comes_reads_the_unit_of_its_session_alone(w: InProcess, agent: Path) -> None:
    page(w.home / ".claude/projects/-elsewhere" / f"{ONE}.jsonl", fakes.transcript(ONE, agent.parent))
    assert units_read(w) == {ONE}


@pytest.mark.parametrize("change", ["statusline", "state"])
def test_a_round_opens_the_file_that_changed_and_no_other_sessions(w: InProcess, agent: Path, change: str, monkeypatch: pytest.MonkeyPatch) -> None:
    kept = {"statusline": w.home / ".local/state/mx/status" / f"{ONE}.json", "state": w.home / ".claude/sessions" / f"{ONE[:8]}.json"}[change]
    if change == "statusline":
        w.statusline(ONE, w.clock.now, context=(43, 86000))
    else:
        w.registered(ONE, "busy", cwd=agent.parent)
    opened, read_text = [], Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda path, *a, **k: (opened.append(path), read_text(path, *a, **k))[1])
    assert units_read(w) == {ONE}
    monkeypatch.undo()
    assert [p for p in opened if p.parent == kept.parent] == [kept]
    assert (w.view(ONE)["context"]["used_percentage"] == 43) if change == "statusline" else (w.view(ONE)["state"] == "busy")


def test_what_a_write_leaves_as_it_was_reads_no_unit(w: InProcess, agent: Path) -> None:
    status = w.home / ".local/state/mx/status" / f"{ONE}.json"
    page(status, json.dumps(json.loads(status.read_text()), indent=1))
    assert units_read(w) == set()


def test_a_tracker_that_failed_is_asked_again_once_its_retry_comes_with_nothing_written(w: InProcess, agent: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuses(_: Path) -> dict:
        raise RuntimeError("a ticket caught mid-write")
    with monkeypatch.context() as broken:
        broken.setattr(w.hub, "tracker_data", refuses)
        fakes.ticket(agent, "map-columns", "review")
        assert units_read(w) == set()
    assert units_read(w) == set()
    w.clock.tick(w.hub.RETRY_FIRST)
    assert units_read(w) == {ONE}
    assert [t["status"] for t in w.view(ONE)["tickets"]] == ["review"]


def test_a_transcript_that_grows_builds_its_unit_again_only_where_it_says_something_new(w: InProcess, agent: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built, unit_view = [], w.hub.unit_view
    monkeypatch.setattr(w.hub, "unit_view", lambda key, *rest: (built.append(key), unit_view(key, *rest))[1])
    transcript = w.home / ".claude/projects/-alpha" / f"{ONE}.jsonl"

    def grows(line: dict) -> None:
        with transcript.open("a") as f:
            f.write(json.dumps(line, separators=(",", ":")) + "\n")

    grows({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "a step"}]}})
    assert (units_read(w), built) == ({ONE}, [])
    grows({"type": "ai-title", "aiTitle": "The columns"})
    assert (units_read(w), built) == ({ONE}, [ONE])
    assert w.view(ONE)["title"] == "The columns"
