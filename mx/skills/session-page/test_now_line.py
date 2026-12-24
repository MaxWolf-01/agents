"""The now line: what a small model is asked, and where its answer goes. The seam is `now_line.main` as the live hook
starts it, on a session's directory, with the model stood in for; the oracle is the live file, as the page reads it.
Run: pytest test_now_line.py"""

import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

import live_hook
import model_call
import now_line
import session_log
from live_hook import LIVE, read, write


def turn(directory: Path, *said: str, steps: int = 3) -> None:
    write(directory / LIVE, {
        "prompt": said[0], "heard": [{"at": f"2026-12-24T10:0{n}:00+00:00", "text": text, "user": True} for n, text in enumerate(said)],
        "steps": [{"id": str(n), "kind": "command", "verb": "ran", "subject": f"step {n}", "at": "2026-12-24T10:00:30+00:00"} for n in range(steps)]})


@pytest.fixture
def ask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict]:
    """Ask for a now line, the model answering with `answer`, or doing what it does; what the page then reads."""
    def run(answer: str | Callable[[], str]) -> dict:
        def stand_in(system: str, prompt: str, **how: object) -> str:
            run.asked = prompt, how
            return answer() if callable(answer) else answer
        monkeypatch.setattr(model_call, "answer", stand_in)
        monkeypatch.setattr(sys, "argv", ["now_line.py", str(tmp_path)])
        now_line.main()
        return read(tmp_path / LIVE)
    return run


def test_the_model_reads_what_was_said_and_the_newest_steps(tmp_path: Path, ask: Callable[..., dict]) -> None:
    (tmp_path / "session.md").write_text("# The upload that gets lost\n")
    turn(tmp_path, "fix the upload", "and say so in the log", steps=100)
    before = datetime.now(UTC)
    live = ask("Making a failed upload try again")
    assert live["now"]["line"] == "Making a failed upload try again" and len(live["steps"]) == 100
    assert before <= datetime.fromisoformat(live["now"]["asked"]) <= datetime.now(UTC), "the page counts a line's age from here"
    prompt, how = ask.asked
    assert all(words in prompt for words in ("The upload that gets lost", "fix the upload", "and say so in the log", "ran: step 99"))
    assert "ran: step 19\n" not in prompt and "ran: step 20\n" in prompt, "the newest eighty"
    assert how["timeout_s"] + model_call.GRACE_S < live_hook.NOW_LINE_EVERY_S, "one call at a time"


@pytest.mark.parametrize("answer, line", [
    ("one two three four five six seven eight nine ten eleven twelve thirteen", "one two three four five six seven eight nine ten eleven twelve…"),
    ('\n"Fixing the log."\n\nIt reads better.', "Fixing the log"),
    ("NOW: Fixing the log", "Fixing the log"),
])
def test_a_line_is_one_line_of_twelve_words(tmp_path: Path, ask: Callable[..., dict], answer: str, line: str) -> None:
    turn(tmp_path, "go")
    assert ask(answer)["now"]["line"] == line


def test_a_line_goes_nowhere_once_the_turn_it_was_asked_about_ended_or_heard_more(tmp_path: Path, ask: Callable[..., dict]) -> None:
    """An answer comes some fifteen seconds after it was asked for: by then the turn may have ended, another begun
    with the very same words, or the user said more."""
    def meanwhile(change: Callable[[], object]) -> Callable[[], str]:
        return lambda: (change(), "Fixing the log")[1]
    turn(tmp_path, "go")
    assert ask(meanwhile(lambda: live_hook.no_turn(tmp_path))) is None
    turn(tmp_path, "go")
    said_again = read(tmp_path / LIVE)
    said_again["heard"][0]["at"] = "2026-12-24T11:00:00+00:00"
    assert "now" not in ask(meanwhile(lambda: write(tmp_path / LIVE, said_again)))
    turn(tmp_path, "go")
    assert "now" not in ask(meanwhile(lambda: turn(tmp_path, "go", "no, the other one")))
    turn(tmp_path, "go")
    assert ask(meanwhile(lambda: turn(tmp_path, "go", steps=5)))["steps"][4], "a step added meanwhile stays"


@pytest.mark.parametrize("answer", ["", "raises"])
def test_a_call_that_gave_no_line_leaves_the_turn_as_it_was_and_says_why_in_the_log(tmp_path: Path, ask: Callable[..., dict], answer: str) -> None:
    def fails() -> str:
        raise RuntimeError("the now-line's model exited 1: Not logged in")
    turn(tmp_path, "go")
    before = read(tmp_path / LIVE)
    assert ask(fails if answer else "") == before
    [entry] = [json.loads(line) for line in session_log.LOG.read_text().splitlines()]
    assert entry["verb"] == "now-line" and entry["why"]


def test_with_no_turn_under_way_no_model_is_asked(tmp_path: Path, ask: Callable[..., dict]) -> None:
    live_hook.no_turn(tmp_path)
    assert ask(lambda: pytest.fail("asked")) is None


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
