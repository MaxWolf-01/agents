"""The now line: what a small model is asked, and where its answer goes. The seam is `now_line.main` as the live hook
starts it, on a session's directory, with the model stood in for; the oracle is the live file, as the page reads it.
Run: pytest test_now_line.py (`-m full_path` for the one that starts it as the hook does)"""

import json
import os
import runpy
import subprocess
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


ASK_NOW_LINE = live_hook.ask_now_line  # the real one, which the autouse stub replaces


def turn(directory: Path, *said: str, steps: int = 3) -> None:
    write(directory / LIVE, {
        "prompt": said[0], "heard": [{"at": f"2026-12-24T10:0{n}:00+00:00", "text": text, "user": n == 0} for n, text in enumerate(said)],
        "steps": [{"id": str(n), "kind": "command", "verb": "ran", "subject": f"step {n}", "at": "2026-12-24T10:00:30+00:00"} for n in range(steps)]})


@pytest.fixture
def ask(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., dict]:
    """Ask for a now line, the model answering with `answer`, or doing what it does; what the page then reads."""
    def run(answer: str | Callable[[], str]) -> dict:
        def stand_in(system: str, prompt: str, **how: object) -> str:
            run.asked, run.at = (prompt, how), datetime.now(UTC)
            return answer() if callable(answer) else answer
        monkeypatch.setattr(model_call, "answer", stand_in)
        monkeypatch.setattr(sys, "argv", ["now_line.py", str(tmp_path)])
        now_line.main()
        return read(tmp_path / LIVE)
    return run


def test_the_model_reads_what_was_said_and_the_newest_steps_and_what_the_agent_says_of_them(tmp_path: Path, ask: Callable[..., dict]) -> None:
    (tmp_path / "session.md").write_text("# The upload that gets lost\n")
    turn(tmp_path, "fix the upload", "and say so in the log", steps=100)
    begun = read(tmp_path / LIVE)
    begun["steps"].insert(99, {"id": "said", "kind": "said", "verb": "said", "subject": "It is about the upload. " * 30 + "Now I fix the retry.",
                               "at": "2026-12-24T10:00:30+00:00"})
    write(tmp_path / LIVE, begun)
    before = datetime.now(UTC)
    live = ask("Making a failed upload try again")
    assert live["now"]["line"] == "Making a failed upload try again" and len(live["steps"]) == 101
    assert before <= datetime.fromisoformat(live["now"]["asked"]) <= ask.at, "the page counts a line's age from here"
    prompt, how = ask.asked
    assert how["site"] == "now-line", "the site the run log counts its cost under"
    assert all(words in prompt for words in ("The upload that gets lost", "They said:\nfix the upload", "background job reported:\nand say so in the log", "ran: step 99"))
    assert "ran: step 20\n" not in prompt and "ran: step 21\n" in prompt, "the newest eighty"
    assert prompt.index("ran: step 98") < prompt.index("said: ") < prompt.index("Now I fix the retry.\n") < prompt.index("ran: step 99")


def test_an_answer_that_quotes_or_explains_its_line_gives_the_line_alone(tmp_path: Path, ask: Callable[..., dict]) -> None:
    turn(tmp_path, "go")
    assert ask('\n"Fixing the log."\n\nIt reads better.')["now"]["line"] == "Fixing the log"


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


@pytest.mark.parametrize("site", model_call.MODELS)
def test_the_calls_made_at_every_turn_alone_leave_no_session(site: str) -> None:
    assert ("--unsaved" in model_call.command_of("the system", site, "low", 45)) == (site in ("now-line", "questions"))


def test_the_hook_starts_the_script_on_the_sessions_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def in_this_process(argv: list[str], **_: object) -> None:
        monkeypatch.setattr(sys, "argv", argv[1:])
        runpy.run_path(argv[1], run_name="__main__")
    monkeypatch.setattr(live_hook.subprocess, "Popen", in_this_process)
    monkeypatch.setattr(model_call, "answer", lambda *_, **__: "Making a failed upload try again")
    turn(tmp_path, "go")
    ASK_NOW_LINE(tmp_path)
    assert read(tmp_path / LIVE)["now"]["line"] == "Making a failed upload try again"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_hook_starts_it_in_a_process_of_its_own_and_its_call_is_logged_by_site_and_leaves_no_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    where = tmp_path / "bin"
    where.mkdir()
    answer = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Making a failed upload try again", "total_cost_usd": 0.0004})
    (where / "claude").write_text(f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > {where}/argv\ncat > /dev/null\necho '{answer}'\n")
    (where / "claude").chmod(0o755)
    for name, value in {"PATH": f"{where}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path), "MODEL_RUNS_LOG": str(where / "runs.jsonl"),
                        "XDG_STATE_HOME": str(where / "state")}.items():
        monkeypatch.setenv(name, value)
    started: list[subprocess.Popen] = []
    popen = subprocess.Popen
    monkeypatch.setattr(live_hook.subprocess, "Popen", lambda *a, **k: started.append(popen(*a, **k)) or started[-1])
    turn(tmp_path, "go")
    ASK_NOW_LINE(tmp_path)
    assert started[0].wait(timeout=120) == 0
    assert read(tmp_path / LIVE)["now"]["line"] == "Making a failed upload try again"
    [run] = [json.loads(line) for line in (where / "runs.jsonl").read_text().splitlines()]
    assert (run["site"], run["cost_usd"]) == ("now-line", 0.0004)
    assert "--no-session-persistence" in (where / "argv").read_text().splitlines()


def test_with_no_turn_under_way_no_model_is_asked(tmp_path: Path, ask: Callable[..., dict]) -> None:
    live_hook.no_turn(tmp_path)
    assert ask(lambda: pytest.fail("asked")) is None


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", "-m", "not full_path"]))
