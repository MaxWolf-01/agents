"""The live hook: the turn under way's tool calls, as the page's log polls them. The seam is the
hook as Claude Code calls it, a payload on stdin, and the oracle the file it leaves beside the page,
read as the page reads it. Run: pytest test_live_hook.py"""

import base64
import io
import json
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

import live_hook
from live_hook import LIVE, PREFIX
from session_page import pages_directory

SESSION = "5e55i0n0-0000-4000-8000-000000000000"


@pytest.fixture
def directory(registry: Path) -> Path:
    """The session's directory, which a session gets with its first record."""
    made = pages_directory(registry.parent, SESSION)
    made.mkdir(parents=True)
    return made


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, registry: Path) -> Callable[..., None]:
    """Call the hook the way Claude Code does, on an event of the session's."""

    def call(event: str, **fields: object) -> None:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"session_id": SESSION, "hook_event_name": event,
                                                                  "transcript_path": str(registry.parent / "t.jsonl"), **fields})))
        live_hook.main()

    return call


def live(directory: Path) -> dict | None:
    """The file as the page reads it: the value it sets `window.liveCalls` to; None where it is absent."""
    path = directory / LIVE
    if not path.exists():
        return None
    text = path.read_text()
    assert text.startswith(PREFIX)
    return json.loads(text.removeprefix(PREFIX))


def begun(directory: Path) -> tuple[str, list]:
    """What the page shows of a turn just begun: its prompt and its steps."""
    return live(directory)["heard"][0]["text"], live(directory)["steps"]


def lines(directory: Path) -> list[tuple]:
    return [(s["verb"], s["subject"], s["output"], s["failed"], s["done"] is not None) for s in live(directory)["steps"]]


BASH = {"command": "make test", "description": "Run the suite"}
READ = {"file_path": "/repo/page.js"}


def test_a_turns_calls_show_as_they_start_and_as_they_come_back(directory: Path, run: Callable[..., None]) -> None:
    run("UserPromptSubmit", prompt="\nfix the log\nplease")
    assert begun(directory) == ("\nfix the log\nplease", [])
    run("PreToolUse", tool_name="Bash", tool_input=BASH, tool_use_id="a")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    assert lines(directory) == [("ran", "Run the suite", "", False, False), ("read", "/repo/page.js", "", False, False)]
    run("PostToolUseFailure", tool_name="Bash", tool_input=BASH, tool_use_id="a", error="Exit code 2")
    run("PostToolBatch", tool_calls=[
        {"tool_name": "Bash", "tool_input": BASH, "tool_use_id": "a", "tool_response": "Exit code 2\n3 failed"},
        {"tool_name": "Read", "tool_input": READ, "tool_use_id": "b", "tool_response": [{"type": "text", "text": "1→const a"}]},
    ])
    assert lines(directory) == [("ran", "Run the suite", "Exit code 2\n3 failed", True, True), ("read", "/repo/page.js", "1→const a", False, True)]


def test_an_image_a_call_brought_back_is_a_file_beside_the_page(directory: Path, run: Callable[..., None]) -> None:
    """The page loads the live file again every two seconds, so it names an image and never holds it."""
    seen = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b"a picture").decode()}}
    run("UserPromptSubmit", prompt="go")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    run("PostToolBatch", tool_calls=[{"tool_name": "Read", "tool_input": READ, "tool_use_id": "b", "tool_response": [seen]}])
    [image] = live(directory)["steps"][0]["images"]
    assert (directory / image).read_bytes() == b"a picture"
    assert seen["source"]["data"] not in (directory / LIVE).read_text()


def test_a_prompt_before_the_turn_ended_keeps_its_calls(directory: Path, run: Callable[..., None]) -> None:
    """A message sent mid-turn, or after an interrupt, fires no Stop between: the turn goes on."""
    run("UserPromptSubmit", prompt="fix the log")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    run("UserPromptSubmit", prompt="also the tests")
    run("PreToolUse", tool_name="Bash", tool_input=BASH, tool_use_id="a")
    assert live(directory)["heard"][0]["text"] == "fix the log"
    assert lines(directory) == [("read", "/repo/page.js", "", False, False), ("ran", "Run the suite", "", False, False)]


def test_a_prompt_after_the_turn_ended_starts_anew(directory: Path, run: Callable[..., None]) -> None:
    run("UserPromptSubmit", prompt="fix the log")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    live_hook.no_turn(directory)  # as the Stop hook does once the page holds the turn
    run("PostToolBatch", tool_calls=[{"tool_name": "Read", "tool_input": READ, "tool_use_id": "b", "tool_response": "x"}])
    assert live(directory) is None, "a late result starts no turn"
    run("UserPromptSubmit", prompt="next")
    assert begun(directory) == ("next", [])


def test_a_result_before_its_calls_own_event_adds_the_call(directory: Path, run: Callable[..., None]) -> None:
    run("UserPromptSubmit", prompt="go")
    run("PostToolBatch", tool_calls=[{"tool_name": "Read", "tool_input": READ, "tool_use_id": "b", "tool_response": "x"}])
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    assert lines(directory) == [("read", "/repo/page.js", "x", False, True)]


def test_only_a_prompt_starts_the_file(directory: Path, run: Callable[..., None]) -> None:
    """In a session whose first turn has not ended, which has no file yet, a result starts none."""
    run("PostToolBatch", tool_calls=[{"tool_name": "Read", "tool_input": READ, "tool_use_id": "b", "tool_response": "x"}])
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    assert live(directory) is None


def test_an_event_the_hook_has_no_step_for_leaves_the_file_as_it_was(directory: Path, run: Callable[..., None]) -> None:
    """What a registration in hooks.json beyond the four the hook handles would send it."""
    run("UserPromptSubmit", prompt="go")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    run("PostToolUse", tool_name="Read", tool_input=READ, tool_use_id="b", tool_response="x")
    assert lines(directory) == [("read", "/repo/page.js", "", False, False)]


def test_what_was_said_to_the_turn_is_kept_and_a_new_message_drops_the_line_written_without_it(directory: Path, run: Callable[..., None]) -> None:
    run("UserPromptSubmit", prompt="fix the log\nplease")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    live_hook.write(directory / LIVE, live(directory) | {"now": {"line": "Fixing the log", "asked": "2026-12-24T10:00:00+00:00"}})
    run("PostToolBatch", tool_calls=[{"tool_name": "Read", "tool_input": READ, "tool_use_id": "b", "tool_response": "x"}])
    assert live(directory)["now"]["line"] == "Fixing the log", "a call leaves the line standing"
    run("UserPromptSubmit", prompt="x" * 5000)
    run("UserPromptSubmit", prompt="<agent-message from='tests'>the suite is done</agent-message>")
    assert "now" not in live(directory)
    assert [(len(h["text"]), h["user"]) for h in live(directory)["heard"]][:2] == [(18, True), (2000, True)]
    assert live(directory)["heard"][2]["user"] is False, "a subagent's report is not the user's word"


def test_what_the_agent_says_stands_ahead_of_the_calls_it_said_it_before(directory: Path, run: Callable[..., None], registry: Path) -> None:
    """A text reaches the transcript with its message, by the time that message's calls are done, stamped before them. What
    the agent said in the turn before is not this turn's, nor what a subagent says, and none is there twice."""
    transcript = registry.parent / "t.jsonl"
    says = lambda text, at, **more: json.dumps({"type": "assistant", "timestamp": at.isoformat(), "message": {"content": [{"type": "text", "text": text}]}, **more}) + "\n"
    result = {"tool_name": "Read", "tool_input": READ, "tool_response": "x"}
    transcript.write_text(says("The turn before is done.", datetime.now(UTC)))
    run("UserPromptSubmit", prompt="fix the log")
    said = datetime.now(UTC)
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="a")
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="b")
    with transcript.open("a") as f:
        f.write(says("It is `log.js`. Now I am reading it.", said) + says("not mine", said, isSidechain=True)
                + json.dumps({"type": "summary", "summary": "a line that says no time"}) + "\n")
    run("PostToolBatch", tool_calls=[result | {"tool_use_id": "a"}, result | {"tool_use_id": "b"}])
    assert [(s["kind"], s["subject"]) for s in live(directory)["steps"]] == [("said", "It is log.js. Now I am reading it."), ("read", READ["file_path"]), ("read", READ["file_path"])]
    then = datetime.now(UTC)
    run("PreToolUse", tool_name="Bash", tool_input=BASH, tool_use_id="c")
    with transcript.open("a") as f:
        f.write(says("Next, the suite.", then))
    run("PostToolBatch", tool_calls=[result | {"tool_use_id": "c"}])
    assert [s["subject"] for s in live(directory)["steps"] if s["kind"] == "said"] == ["It is log.js. Now I am reading it.", "Next, the suite."]
    assert [s["kind"] for s in live(directory)["steps"]][-2:] == ["said", "command"]


def test_a_turn_begun_under_the_version_before_goes_on_with_its_calls(directory: Path, run: Callable[..., None]) -> None:
    """A release updates the plugin under turns that run: their live file says nothing of what was heard."""
    live_hook.write(directory / LIVE, {"prompt": "fix the log", "steps": []})
    run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id="a")
    assert [s["id"] for s in live(directory)["steps"]] == ["a"]


def test_a_call_asks_for_a_now_line_at_most_once_a_minute_and_nothing_else_does(directory: Path, run: Callable[..., None], monkeypatch: pytest.MonkeyPatch) -> None:
    """the-page-says-now-and-next-and-loses-the-look-list: started by an event, a new step after the last call ended, at most one a
    minute, across the turns too."""
    asked: list[Path] = []
    clock = [1_000_000.0]
    monkeypatch.setattr(live_hook, "ask_now_line", asked.append)
    monkeypatch.setattr(live_hook.time, "time", lambda: clock[0])
    step = lambda name: run("PreToolUse", tool_name="Read", tool_input=READ, tool_use_id=name)
    run("UserPromptSubmit", prompt="go")
    assert asked == [], "a prompt is no step"
    step("a")
    assert asked == [directory]
    clock[0] += 59
    step("b")
    live_hook.no_turn(directory)
    step("c")
    run("UserPromptSubmit", prompt="next")
    step("d")
    assert len(asked) == 1, "within the minute, and in the next turn"
    clock[0] += 1
    run("PostToolBatch", tool_calls=[{"tool_name": "Read", "tool_input": READ, "tool_use_id": "d", "tool_response": "x"}])
    assert len(asked) == 1, "a result is no new step"
    step("e")
    assert len(asked) == 2


@pytest.mark.parametrize("why", ["subagent", "no directory"])
def test_calls_nobody_reads_live_are_left_alone(why: str, registry: Path, run: Callable[..., None]) -> None:
    directory = pages_directory(registry.parent, SESSION)
    if why != "no directory":
        directory.mkdir(parents=True)
    run("UserPromptSubmit", prompt="go", **({"agent_id": "agent-1"} if why == "subagent" else {}))
    assert live(directory) is None
    assert why != "no directory" or not directory.exists()


@pytest.mark.starts_process
def test_the_hook_as_claude_code_runs_it_starts_the_file_on_a_prompt(directory: Path) -> None:
    """The script itself, in a process of its own with the event's JSON on stdin, as the plugin's
    hooks.json has Claude Code run it on each of the four events."""
    hook = {"session_id": SESSION, "hook_event_name": "UserPromptSubmit", "prompt": "fix the log"}
    done = subprocess.run([sys.executable, "-S", Path(live_hook.__file__)], input=json.dumps(hook), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert begun(directory) == ("fix the log", [])


def test_a_result_cut_through_an_emoji_shows(directory: Path, run: Callable[..., None]) -> None:
    run("UserPromptSubmit", prompt="go")
    run("PostToolBatch", tool_calls=[{"tool_name": "Bash", "tool_input": BASH, "tool_use_id": "a", "tool_response": "3 passed \ud83d"}])
    assert lines(directory) == [("ran", "Run the suite", "3 passed \ufffd", False, True)]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
