"""How the full-path checks type into a real session. The session is a stand-in that draws late. Run: make test, or
pytest on this file."""

import json
import subprocess

import base_harness
import plugin_session_checks
import pytest

RULE = "─" * 40


class Slow(plugin_session_checks.Session):
    """A session that draws what was typed at the fifth look, broken over two lines, and loses an Enter until then. It has
    had the same prompt before, and shows a placeholder in its empty box."""

    pane = "%7"

    def __init__(self) -> None:
        self.box, self.looks, self.sent = "", 0, []
        self.panes = base_harness.terminal(plugin_session_checks.CONFIG, lambda *args, **_: subprocess.CompletedProcess(args, 0, self.tmux(*args)))

    def tmux(self, *args: str) -> str:
        if args[0] == "capture-pane":
            self.looks += 1
            shown = self.box if self.looks > 4 else 'Try "fix the build"'
            return f"❯ Run `true` and\n  stop.\n\n{RULE}\n❯\xa0{shown}\n{RULE}\n"
        if args[-1] == "Enter":
            self.sent.append(self.box if self.looks > 4 else "")
        else:
            self.box = args[-1].replace(" and ", " and\n  ")
        return ""


def test_enter_is_pressed_once_the_words_stand_in_the_box(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plugin_session_checks.time, "sleep", lambda _: None)
    session = Slow()
    session.type("Run `true` and stop.")
    assert session.sent == ["Run `true` and\n  stop."]


def test_a_turn_ends_with_the_answer_to_its_own_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    """The answer to a job's message may still be written as the prompt goes in."""
    line = lambda kind, text: json.dumps({"type": kind, "message": {"content": text}})
    session, transcript = Slow(), [line("user", "Job build ended.")]
    coming = iter([line("assistant", "It ended."), line("user", 'Say "done".'), line("assistant", "done")])
    monkeypatch.setattr(session, "idle", lambda: True)
    monkeypatch.setattr(session, "type", lambda _: None)
    monkeypatch.setattr(session, "lines", lambda: list(transcript))
    monkeypatch.setattr(plugin_session_checks.time, "sleep", lambda _: transcript.append(next(coming)))
    session.turn('Say "done".')
    assert transcript[-1] == line("assistant", "done")
