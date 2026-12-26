"""How the full-path checks type into a real session. The session is a stand-in that draws late. Run: make test, or
pytest on this file."""

import plugin_session_checks
import pytest

RULE = "─" * 40


class Slow(plugin_session_checks.Session):
    """A session that draws what was typed at the third look, broken over two lines, and loses an Enter until then."""

    pane = "%7"

    def __init__(self) -> None:
        self.box, self.looks, self.sent = "", 0, []

    def tmux(self, *args: str) -> str:
        if args[0] == "capture-pane":
            self.looks += 1
            return f"{RULE}\n❯\xa0{self.box if self.looks > 2 else ''}\n{RULE}\n"
        if args[-1] == "Enter":
            self.sent.append(self.box if self.looks > 2 else "")
        else:
            self.box = args[-1].replace(" and ", " and\n  ")
        return ""


def test_enter_is_pressed_once_the_words_stand_in_the_box(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(plugin_session_checks.time, "sleep", lambda _: None)
    session = Slow()
    session.type("Run `true` and stop.")
    assert session.sent == ["Run `true` and\n  stop."]
