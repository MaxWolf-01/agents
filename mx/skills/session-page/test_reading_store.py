# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What is kept of files read before, and when they are read again. Run: uv run pytest test_reading_store.py from the repo's root."""

import json
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from hypothesis import given
from hypothesis import strategies as st

import reading_store
from base_harness import read_transcript, title
from kept_transcripts import cut_down, needed

AT = "2026-12-20T10:00:00Z"
LINES = st.sampled_from([
    {"type": "user", "uuid": "u1", "timestamp": AT, "cwd": "/lamp", "message": {"content": "draw it – ü\u2028"}},
    {"type": "user", "timestamp": AT, "message": {"content": [{"type": "tool_result", "content": "x" * 400}]}},
    {"type": "user", "isMeta": True, "timestamp": AT, "message": {"content": "Base directory: /p/mx/1.2.5/skills/show"}},
    {"type": "assistant", "timestamp": AT, "message": {"model": "m", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "cat /p/mx/1.2.6/x"}}]}},
    {"type": "assistant", "timestamp": AT, "message": {"model": "m", "content": [{"type": "text", "text": "…"}, {"type": "tool_use", "name": "Write", "input": {"file_path": "/a.html", "content": "x"}}]}},
    {"type": "ai-title", "aiTitle": "The lamp"}, {"type": "system", "subtype": "local_command", "parentUuid": "u1", "timestamp": AT}, {"type": "attachment", "timestamp": AT, "attachment": {"type": "queued_command", "prompt": "and blue"}}])


@given(st.lists(LINES, max_size=12), st.lists(st.integers(0, 6000), max_size=4))
def test_a_transcript_read_on_as_it_grows_is_what_one_reading_gives(lines: list[dict], stops: list[int]) -> None:
    """Wherever it stood when it was read, in the middle of a line or of a character too."""
    text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines).encode()
    with tempfile.TemporaryDirectory() as where, pytest.MonkeyPatch.context() as patch:
        patch.setattr(reading_store, "store", lambda: Path(where) / "kept.sqlite")
        transcript = Path(where) / "s.jsonl"
        for stop in (*sorted(stops), len(text)):
            transcript.write_bytes(text[:stop])
            found = cut_down(transcript)
        assert found == list(needed(read_transcript(transcript)))


def test_a_transcript_cut_down_still_names_its_session(tmp_path: Path) -> None:
    transcript = tmp_path / "s.jsonl"
    transcript.write_text('{"type": "user", "timestamp": "%s", "message": {"content": "hi"}}\n{"type": "ai-title", "aiTitle": "The lamp"}\n' % AT)
    assert title(transcript, cut_down(transcript)) == "The lamp"


def test_a_transcript_written_anew_is_read_whole_and_one_as_it_was_not_at_all(tmp_path: Path) -> None:
    transcript = tmp_path / "s.jsonl"

    def holds(*said: str) -> list[str]:
        transcript.write_text("".join(json.dumps({"type": "user", "timestamp": AT, "message": {"content": text}}) + "\n" for text in said))
        return [entry["message"]["content"] for entry in cut_down(transcript)]

    assert holds("a", "b") == ["a", "b"]
    assert holds("c", "d", "e") == ["c", "d", "e"]
    reads: list[int] = []
    for _ in range(2):
        reading_store.grown("log", transcript, "v1", lambda start, end, before: reads.append(start) or ["read"])
    assert reads == [0]
    reading_store.grown("log", transcript, "v2", lambda start, end, before: reads.append(start) or ["read"])
    assert reads == [0, 0], "what other code read is read again"


def test_an_agy_transcript_that_grew_is_read_whole(tmp_path: Path) -> None:
    """A line of it may belong to a call before it."""
    transcript = tmp_path / "s.jsonl"
    starts = []
    for text in ("a\n", "a\nb\n"):
        transcript.write_text(text)
        reading_store.grown("log", transcript, "v1", lambda start, end, before: starts.append((start, before)) or ["read"], reads_on=False)
    assert starts == [(0, []), (0, [])]


def test_each_reading_is_kept_as_it_comes_and_a_slow_one_is_told_of(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(reading_store, "QUIET_S", 0)
    told, read = Event(), []
    monkeypatch.setattr(reading_store, "told", lambda text, tell=reading_store.told: tell(text) or told.set())

    def reads(key: str) -> list[str]:
        assert told.wait(20), "nothing was said of a reading that takes long"
        read.append(key)
        if key == "broken":
            raise OSError(key)
        return [key]

    with ThreadPoolExecutor(1) as pool:
        with pytest.raises(OSError, match="broken"):
            reading_store.every("sessions", {"a": "1", "broken": "1"}, reads, pool)
        assert "reading 2 sessions" in capsys.readouterr().err
        assert reading_store.every("sessions", {"a": "1"}, reads, pool) == {"a": ["a"]} and read == ["a", "broken"]
        assert capsys.readouterr().err == ""
        assert reading_store.every("sessions", {"a": "2"}, reads, pool) == {"a": ["a"]} and read[2:] == ["a"]


def test_a_broken_store_is_made_anew_and_a_busy_one_is_not(monkeypatch: pytest.MonkeyPatch) -> None:
    reading_store.put("log", "a", "1", ["x"])
    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *args, **given: connect(*args, **given | {"timeout": 0}))
    reading_store.store().write_bytes(b"no database at all" * 100)
    assert reading_store.get("log", "a") is None
    reading_store.put("log", "a", "1", ["x"])
    reading_store.store().unlink()
    holder = connect(reading_store.store(), isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    with pytest.raises(sqlite3.OperationalError):
        reading_store.get("log", "a")
    holder.close()


def test_what_is_gone_is_forgotten() -> None:
    reading_store.put("log", "a", "1", 1)
    reading_store.put("log", "b", "1", 2)
    reading_store.forget("log", lambda key: key == "a")
    assert reading_store.get("log", "a") is None and reading_store.get("log", "b") == ("1", 2)
