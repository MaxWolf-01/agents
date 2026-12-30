"""What a unit's box does with its session's handoff while the session is at work, and the hand-off kept until its turn has ended."""

import contextlib
import json
import os
import queue
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from fakes import InProcess, page
from hub_checks import NOVICE, ORCHESTRATOR, TREE, WORKER, prompted, transcript_of, written

HANDOFF = "handoffs/2026-12-30-columns.md"


class Terminal:
    """The session's terminal: what is sent into it, and what its input box holds. A /clear does what `cleared` says."""

    typing = contextlib.nullcontext()

    def __init__(self):
        self.sent: list[str] = []
        self.draft, self.fails = "", ""
        self.cleared: Callable[[], None] = lambda: None

    def holds_nothing(self, pane: str) -> bool:
        return not self.draft

    def quoted(self, command: str) -> str:
        return command

    def paste(self, pane: str, text: str) -> str:
        if self.fails and text != "/clear":
            return self.fails
        self.sent.append(text)
        if text == "/clear":
            self.cleared()
        return ""


class Desk:
    """The orchestrator's session in a pane, and its box."""

    def __init__(self, w: InProcess, monkeypatch: pytest.MonkeyPatch):
        self.w, self.patch, self.terminal = w, monkeypatch, Terminal()
        self.alpha = w.repo("alpha", TREE)
        self.handoff = self.alpha / "agent" / HANDOFF
        self.terminal.cleared = lambda: self.runs("idle", WORKER)
        self.runs_on(w.hub)
        self.runs("busy")
        w.opened(page(w.home / "notes/columns.html"), ORCHESTRATOR)

    def runs_on(self, hub) -> None:
        self.hub = self.w.hub = hub
        self.patch.setattr(hub.handoff.handoff_hooks, "handoffs_of", lambda cwd: self.alpha / "agent/handoffs")
        self.patch.setattr(hub.panes, "terminal", lambda entry: self.terminal)
        self.patch.setattr(hub.panes, "tmux", lambda *_, **__: subprocess.CompletedProcess("tmux", 0, str(os.getpid()), ""))

    def runs(self, status: str, session: str = ORCHESTRATOR, **more) -> None:
        self.w.registered(session, status, file="the-process", tmux="columns:@0.%7", cwd=self.alpha, **more)

    def says(self, at: float, text: str = "go on") -> None:
        written(transcript_of(self.w, ORCHESTRATOR), prompted(at, text))

    def commits_handoff(self, at: float) -> None:
        page(self.handoff, f"---\nsession: {ORCHESTRATOR}\n---\n\n# As of {at}\n")
        self.w.answers.commit(self.alpha / "agent", "handoff", int(at), (HANDOFF,))

    def box(self, session: str = ORCHESTRATOR) -> dict:
        return self.w.view(session)["handoff"]

    def press(self, offer: str, session: str = ORCHESTRATOR) -> tuple[int, dict]:
        return self.hub.handoff.hand_off({"unit": session, **self.box(session), "offer": offer})

    def looks(self) -> bool:
        """The hub looks at what it keeps, as it does once it hears of a change."""
        return self.hub.handoff.carry_round()


@pytest.fixture
def desk(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> Desk:
    return Desk(w, monkeypatch)


def test_the_box_offers_a_handoff_at_work_as_it_does_idle(desk: Desk) -> None:
    now, shown = desk.w.clock.now, []
    for step in (lambda: None, lambda: desk.commits_handoff(now - 50), lambda: desk.says(now - 40), lambda: desk.handoff.write_text(desk.handoff.read_text() + "more\n")):
        step()
        for status, more in (("idle", {}), ("busy", {}), ("waiting", {"waiting_for": "permission prompt"})):
            desk.runs(status, **more)
            shown.append((desk.box()["offer"], desk.box().get("behind")))
    assert shown == [("write", None)] * 3 + [("hand-off", False)] * 3 + [("hand-off", True)] * 3 + [("update", None)] * 3


def test_a_request_to_a_session_at_work_waits_its_turn_there(desk: Desk) -> None:
    assert desk.press("write") == (200, {"asked": "write", "pane": "%7", "queued": True})
    desk.runs("idle")
    assert desk.press("write")[1]["queued"] is False
    assert [text.split(" handoff")[0] for text in desk.terminal.sent] == ["/mx:handoff Write the"] * 2


@pytest.mark.parametrize("doing", ["working", "blocked"])
def test_a_request_that_could_not_wait_its_turn_is_refused(desk: Desk, doing: str) -> None:
    if doing == "blocked":
        desk.runs("waiting", waiting_for="permission prompt")
    else:
        desk.patch.setattr(desk.hub.sources.adapter_at(str(desk.w.home / ".claude")), "QUEUES", False)
    status, answer = desk.press("write")
    assert (status, desk.terminal.sent) == (409, []) and answer["error"].startswith(f"the session is {doing}")


def test_a_hand_off_pressed_at_work_is_carried_out_once_the_turn_has_ended(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    tab: queue.Queue = queue.Queue()
    desk.hub.kept.join(tab)
    assert desk.press("hand-off") == (200, {"kept": True}) and desk.hub.handoff.kept_heard.is_set()
    assert desk.box()["kept"] == {"waits": desk.w.clock.now}
    for status, more in (("busy", {}), ("waiting", {"waiting_for": "permission prompt"})):
        desk.runs(status, **more)
        assert (desk.looks(), desk.terminal.sent) == (False, [])
    desk.runs("idle")
    assert desk.looks() is False
    clear, pickup = desk.terminal.sent
    assert clear == "/clear" and pickup.startswith(f"Continue from {desk.handoff.resolve()}")
    assert {"type": "handed-off", "unit": ORCHESTRATOR, "to": WORKER} in [tab.get_nowait() for _ in range(tab.qsize())]
    assert (desk.looks(), len(desk.terminal.sent), "kept" in desk.box(WORKER)) == (False, 2, False)


def test_a_kept_hand_off_waits_for_the_handoff_asked_for_though_the_request_is_still_queued(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 50)
    desk.press("update")
    desk.press("hand-off")
    desk.runs("idle")  # between the turn's end and the queued request's own
    assert (desk.looks(), desk.box()["behind"]) == (False, True)
    desk.says(now + 1, "/mx:handoff Update it")
    desk.looks()
    assert "/clear" not in desk.terminal.sent
    desk.commits_handoff(now + 9)
    desk.looks()
    assert desk.terminal.sent[1:2] == ["/clear"]


def test_a_kept_hand_off_waits_for_the_answer_to_a_prompt_sent_since(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 50)
    desk.press("hand-off")
    desk.says(now, "one more thing")
    desk.runs("idle")
    assert (desk.looks(), desk.terminal.sent) == (False, [])


def test_a_kept_hand_off_waits_for_what_would_end_unheard(desk: Desk) -> None:
    desk.patch.setattr(desk.hub.sources.adapter_at(str(desk.w.home / ".claude")), "CLEAR_CARRIES", False)
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("shell")
    assert (desk.looks(), desk.box()["unheard"], desk.terminal.sent) == (False, True, [])
    desk.runs("idle")
    desk.looks()
    assert desk.terminal.sent[0] == "/clear"


def test_a_kept_hand_off_is_taken_back(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    assert desk.press("take-back")[0] == 409, "none is kept"
    desk.press("hand-off")
    assert desk.press("take-back") == (200, {"taken_back": True})
    desk.runs("idle")
    assert (desk.looks(), desk.terminal.sent, "kept" in desk.box()) == (False, [], False)


def test_a_hand_off_taken_back_as_it_comes_due_types_nothing(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    [(entry, offer)] = desk.hub.handoff.due()
    desk.press("take-back")
    assert desk.hub.handoff.carried_out(entry, offer) and desk.terminal.sent == []
    assert "kept" not in desk.box()


def test_a_kept_hand_off_types_over_no_draft_and_goes_on_once_it_is_gone(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    desk.terminal.draft = "half a thou"
    assert (desk.looks(), desk.looks(), desk.terminal.sent) == (True, True, []), "it is tried again"
    assert desk.box()["kept"]["held"] == "the input box in tmux pane %7 holds something"
    desk.terminal.draft = ""
    assert (desk.looks(), desk.terminal.sent[0]) == (False, "/clear")


def test_a_kept_hand_off_that_stops_after_its_clear_says_so_where_the_session_went_until_it_is_read(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    desk.terminal.fails = "tmux paste-buffer into %7: no space"
    assert desk.looks() is False
    assert desk.box(WORKER)["kept"] == {"failed": f"tmux paste-buffer into %7: no space; the handoff is {desk.handoff.resolve()}"}
    assert (desk.looks(), desk.terminal.sent) == (False, ["/clear"]), "it is not tried again"
    desk.press("take-back", WORKER)
    assert "kept" not in desk.box(WORKER)


def test_a_kept_hand_off_outlives_the_hub_but_not_the_sessions_process(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs_on(desk.w.loaded(desk.hub.kept.state))
    assert "waits" in desk.box()["kept"]
    records = desk.hub.handoff.records_file()
    records.write_text(records.read_text().replace('"began": "', '"began": "1'))  # as of a process before this one, under its pid
    desk.runs("idle")
    assert (desk.looks(), desk.terminal.sent, "kept" in desk.box()) == (False, [], False)
    desk.runs("busy", NOVICE)
    desk.hub.handoff.keep(desk.hub.sources.registry()[NOVICE], waits=1.0)
    assert list(json.loads(records.read_text())) == [NOVICE], "what an ended process had is let go of"


def test_what_could_not_be_read_is_looked_at_again(desk: Desk) -> None:
    desk.patch.setattr(desk.hub.handoff, "due", lambda: Path("/nowhere/at-all").read_text())
    assert desk.looks() is True
