"""What a unit's box does with its session's handoff while the session is at work, and the hand-off kept until its turn has ended."""

import contextlib
import os
import queue
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

import fakes
from fakes import InProcess, page, started
from hub.session import handoff
from hub_checks import NOVICE, ORCHESTRATOR, TREE, WORKER, line, prompted, said, transcript_of, written

HANDOFF = "handoffs/2026-12-30-columns.md"
BESIDE = os.getppid()
"""A process that runs for as long as this one."""


class Terminal:
    """The session's terminal: what is sent into it, and what its input box holds. A /clear does what `cleared` says."""

    typing = contextlib.nullcontext()

    def __init__(self):
        self.sent: list[str] = []
        self.said: list[tuple[str, str]] = []
        """The start of each text sent, up to its colon, and the session it was sent to."""
        self.of = ""
        self.draft, self.fails = "", ""
        self.cleared: Callable[[], None] = lambda: None
        self.looked_at: Callable[[], object] = lambda: None
        """What happens as its input box is looked at, right before a /clear nobody watches."""

    def holds_nothing(self, pane: str) -> bool:
        self.looked_at()
        return not self.draft

    def quoted(self, command: str) -> str:
        return command

    def held(self, pane: str) -> str | None:
        return self.draft or None

    def paste(self, pane: str, text: str) -> str:
        if self.fails and text != "/clear":
            return self.fails
        self.sent.append(text)
        self.said.append((text.split(":")[0], self.of))
        if text == "/clear":
            self.cleared()
        return ""


class Desk:
    """The orchestrator's session in a pane, and its box."""

    def __init__(self, w: InProcess, monkeypatch: pytest.MonkeyPatch):
        self.w, self.patch, self.terminal = w, monkeypatch, Terminal()
        self.alpha, self.pid = w.repo("alpha", TREE), os.getpid()
        self.handoff = self.alpha / "agent" / HANDOFF
        self.terminal.cleared = lambda: self.runs("idle", WORKER)
        self.runs_on(w.hub)
        self.runs("busy")
        w.opened(page(w.home / "notes/columns.html"), ORCHESTRATOR)

    def runs_on(self, hub) -> None:
        self.hub = self.w.hub = hub
        self.patch.setattr(hub.panes, "terminal", self.terminal_of)
        self.patch.setattr(hub.panes, "tmux", lambda *args, **__: subprocess.CompletedProcess("tmux", 0, str(BESIDE if "%8" in args else self.pid), ""))

    def terminal_of(self, entry: dict) -> Terminal:
        self.terminal.of = entry["session"]
        return self.terminal

    def runs_beside(self, session: str) -> None:
        """Another session runs idle in a pane of its own."""
        self.w.registered(session, pid=BESIDE, started=started(BESIDE), tmux="columns:@1.%8", cwd=self.alpha)

    def runs(self, status: str, session: str = ORCHESTRATOR, **more) -> None:
        self.w.registered(session, status, pid=self.pid, started=started(self.pid), file="the-process", tmux="columns:@0.%7", cwd=self.alpha, **more)

    def says(self, at: float, text: str = "go on") -> None:
        written(transcript_of(self.w, ORCHESTRATOR), prompted(at, text))

    def commits_handoff(self, at: float, goes_on: bool = False) -> None:
        page(self.handoff, f"---\nsession: {ORCHESTRATOR}\n{'goes-on: here' * goes_on}\n---\n\n# As of {at}\n")
        self.w.answers.commit(self.alpha / "agent", "handoff", int(at), (HANDOFF,))

    def box(self, session: str = ORCHESTRATOR) -> dict:
        return self.w.view(session)["handoff"]

    def press(self, offer: str, session: str = ORCHESTRATOR) -> tuple[int, dict]:
        return self.hub.handoff.hand_off({"unit": session, **self.box(session), "offer": offer})

    def looks(self) -> bool:
        """The hub looks at what it keeps, as it does once it hears of a change."""
        return self.hub.handoff.carry_round(self.hub.at_work)

    def message_waits(self) -> threading.Event:
        """Set once a message waits for a change of context to be over."""
        waits, changed = threading.Event(), self.hub.handoff.changed
        wait_for = changed.wait_for
        self.patch.setattr(changed, "wait_for", lambda over: wait_for(lambda: over() or waits.set()))
        return waits

    def renews(self) -> list[str]:
        """What it types once it has kept one itself."""
        self.looks()
        self.looks()
        return [text.split(":")[0] for text in self.terminal.sent]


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


@pytest.mark.parametrize("prompted_at, behind", [(0.25, False), (0.75, True)], ids=["before it was written", "since"])
def test_a_handoff_committed_in_the_second_of_a_prompt_is_behind_only_a_prompt_sent_since(desk: Desk, prompted_at: float, behind: bool) -> None:
    second = int(desk.w.clock.now) - 50
    desk.says(second + prompted_at)
    desk.commits_handoff(second + 0.5)
    os.utime(desk.handoff, (second + 0.5, second + 0.5))
    assert (desk.box()["offer"], desk.box()["behind"]) == ("hand-off", behind)


def test_a_request_to_a_session_at_work_waits_its_turn_there(desk: Desk) -> None:
    assert desk.press("write") == (200, {"asked": "write", "pane": "%7", "queued": True, "at": desk.w.clock.now})
    desk.runs("idle")
    assert desk.press("write")[1]["queued"] is False
    assert desk.box().get("kept", {}).keys() == {"asked"}, "until the session has it"
    desk.says(desk.w.clock.now, "/mx:handoff Write it")
    assert "kept" not in desk.box()
    assert [text.split(" handoff")[0] for text in desk.terminal.sent] == ["/mx:handoff Write the"] * 2


@pytest.mark.parametrize("doing", ["working", "blocked"])
def test_a_request_that_could_not_wait_its_turn_is_refused(desk: Desk, doing: str) -> None:
    if doing == "blocked":
        desk.runs("waiting", waiting_for="permission prompt")
    else:
        desk.patch.setattr(desk.hub.sources.adapter_at(str(desk.w.home / ".claude")), "QUEUES", False)
    status, answer = desk.press("write")
    assert (status, desk.terminal.sent) == (409, []) and answer["error"].startswith(f"the session is {doing}")


@pytest.mark.parametrize("pressed", ["busy", "waiting"])
def test_a_hand_off_pressed_at_work_is_carried_out_once_the_turn_has_ended(desk: Desk, pressed: str) -> None:
    desk.runs(pressed)
    restarts: list[bool] = []
    desk.terminal.cleared = lambda: (restarts.append(desk.hub.work_done(0)), desk.runs("idle", WORKER))
    desk.commits_handoff(desk.w.clock.now - 50)
    tab: queue.Queue = queue.Queue()
    desk.hub.kept.join(tab)
    assert desk.press("hand-off") == (200, {"kept": True})
    assert desk.box()["kept"] == {"waits": desk.w.clock.now}
    for status, more in (("busy", {}), ("waiting", {"waiting_for": "permission prompt"})):
        desk.runs(status, **more)
        assert (desk.looks(), desk.terminal.sent) == (False, [])
    desk.runs("idle")
    assert desk.looks() is False
    assert (restarts, desk.hub.work_done(0)) == ([False], True), "a restart waits for it"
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
    desk.handoff.write_text(desk.handoff.read_text() + "One more thing.\n")
    assert (desk.looks(), desk.terminal.sent) == (False, []), "nor from one it has not committed"
    desk.commits_handoff(now + 9)
    desk.looks()
    assert desk.terminal.sent[0] == "/clear"


def test_a_hand_off_the_box_showed_at_work_is_kept_though_the_turn_has_ended_since(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 50)
    desk.says(now - 40)
    box = desk.box()
    desk.runs("idle")
    assert desk.hub.handoff.hand_off({"unit": ORCHESTRATOR, **box, "working": True}) == (200, {"kept": True})
    assert (desk.looks(), desk.terminal.sent) == (False, [])


def test_a_kept_hand_off_types_nothing_into_a_turn_begun_since_it_came_due(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    desk.terminal.looked_at = lambda: desk.runs("busy")
    assert (desk.looks(), desk.terminal.sent, "waits" in desk.box()["kept"]) == (True, [], True)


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
    answers: list[tuple[int, dict]] = []
    desk.terminal.looked_at = lambda: answers.append(desk.press("take-back"))
    desk.looks()
    assert (answers, desk.terminal.sent, "kept" in desk.box()) == ([(200, {"taken_back": True})], [], False)


def test_a_kept_hand_off_types_over_no_draft_and_goes_on_once_it_is_gone(desk: Desk, capsys: pytest.CaptureFixture) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    desk.terminal.draft = "half a thou"
    assert (desk.looks(), desk.looks(), desk.terminal.sent) == (True, True, []), "it is tried again"
    assert capsys.readouterr().err.count("holds something") == 1, "said once in the log"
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
    desk.terminal.fails = ""
    desk.runs("busy", WORKER)
    desk.press("write", WORKER)
    assert "failed" in desk.box(WORKER)["kept"], "no other press reads it for you"
    desk.press("take-back", WORKER)
    assert "failed" not in desk.box(WORKER)["kept"]


def test_a_kept_hand_off_outlives_the_hub_but_not_the_sessions_process(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs_on(desk.w.loaded(desk.hub.kept.state))
    assert "waits" in desk.box()["kept"]
    desk.pid = os.getppid()  # resumed in another
    desk.runs("idle")
    assert (desk.looks(), desk.terminal.sent, "kept" in desk.box()) == (False, [], False)


def test_a_kept_hand_off_whose_record_cannot_be_written_is_tried_again(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    desk.terminal.draft = "half a thou"
    with desk.patch.context() as full:
        full.setattr("hub.session.handoff.write_json", lambda *_: (_ for _ in ()).throw(OSError("No space left on device")))
        assert desk.looks() is True
    desk.terminal.draft = ""
    assert (desk.looks(), desk.terminal.sent[0]) == (False, "/clear")


def test_a_hub_started_again_shows_the_handoff_of_a_session_that_went_to_work_meanwhile(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.runs("idle")
    desk.box()
    handed_on = desk.hub.units.hand_on()
    desk.runs("busy")
    hub = desk.w.loaded(desk.hub.kept.state)
    hub.units.take_up(handed_on)
    row = next(u for u in hub.units.hub_view()["units"] if u["unit"] == ORCHESTRATOR)
    assert hub.units.stale and (row["state"], row["handoff"]["offer"]) == ("busy", "hand-off")


def test_a_kept_hand_off_that_tmux_took_nothing_of_is_tried_again(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.press("hand-off")
    desk.runs("idle")
    with desk.patch.context() as gone:
        gone.setattr(desk.terminal, "paste", lambda *_: (_ for _ in ()).throw(FileNotFoundError("tmux")))
        assert (desk.looks(), desk.box()["kept"]["held"]) == (True, "tmux: tmux")
    assert (desk.looks(), desk.terminal.sent[0]) == (False, "/clear")


def test_a_hand_off_is_kept_and_taken_back_while_another_session_is_handed_off(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    with desk.hub.handoff.handing_off:
        assert (desk.press("hand-off")[0], desk.press("take-back")[0]) == (200, 200)


# ---- one nobody pressed


def test_a_session_goes_on_in_a_fresh_context_once_it_has_committed_a_handoff_that_says_so(desk: Desk) -> None:
    now = desk.w.clock.now
    assert (desk.renews(), "kept" in desk.box()) == ([], False), "it has written none"
    desk.commits_handoff(now - 40, goes_on=True)
    assert (desk.renews(), desk.box()["kept"]) == ([], {"waits": now}), "its turn goes on"
    desk.runs("idle")
    assert desk.renews() == ["/clear", f"Continue from {desk.handoff.resolve()}"]


@pytest.mark.parametrize("why", ["it does not say that the session goes on", "a dispatched worker's"])
def test_any_other_handoff_waits_for_a_press(desk: Desk, why: str) -> None:
    if why == "a dispatched worker's":
        desk.w.workers.add(desk.pid)
    desk.commits_handoff(desk.w.clock.now - 40, goes_on=why == "a dispatched worker's")
    desk.runs("idle")
    assert (desk.renews(), desk.box()["offer"], "kept" in desk.box()) == ([], "hand-off", False)


def test_a_session_outside_any_project_goes_on_from_a_handoff_it_wrote_in_one(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 40, goes_on=True)
    written(transcript_of(desk.w, ORCHESTRATOR), line(type="assistant", message={"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": str(desk.handoff)}}]}))
    desk.w.registered(ORCHESTRATOR, "idle", pid=desk.pid, started=started(desk.pid), file="the-process", tmux="columns:@0.%7", cwd=desk.w.home)
    assert desk.renews()[:1] == ["/clear"]


def test_a_message_sent_after_the_handoff_was_committed_keeps_the_context_until_the_handoff_has_it(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 40, goes_on=True)
    desk.says(now - 30, "one more thing")
    desk.runs("idle")
    assert desk.renews() == []
    desk.commits_handoff(now - 20, goes_on=True)
    assert desk.renews()[:1] == ["/clear"]


@pytest.mark.parametrize("ended", ["taken back", "failed"])
def test_a_change_of_context_taken_back_or_failed_is_tried_again_from_a_newer_handoff_alone(desk: Desk, ended: str) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 40, goes_on=True)
    if ended == "taken back":
        desk.renews()
        assert desk.press("take-back")[0] == 200
        desk.runs("idle")
    else:
        desk.runs("idle")
        with desk.patch.context() as lost:
            lost.setattr(desk.terminal, "paste", lambda *_: desk.hub.handoff.front_end.base_harness.NotTaken("not taken"))
            desk.renews()
        assert desk.box()["kept"]["failed"].startswith("not taken")
    assert desk.renews() == []
    desk.commits_handoff(now - 20, goes_on=True)
    assert desk.renews()[:1] == ["/clear"]


def test_what_was_taken_back_stays_so_in_a_session_resumed_since(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 40, goes_on=True)
    desk.renews()
    assert desk.press("take-back")[0] == 200
    desk.pid = BESIDE
    desk.runs("idle")
    assert desk.renews() == []
    desk.commits_handoff(now - 20, goes_on=True)
    assert desk.renews()[:1] == ["/clear"]


def test_a_message_sent_as_a_change_of_context_is_due_goes_to_the_new_one_though_its_record_is_late(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 40, goes_on=True)
    desk.runs("idle")
    desk.hub.disk.SETTLE = 0
    assert desk.hub.handoff.say({"unit": ORCHESTRATOR, "text": "and the footer"}) == (200, {"ok": True, "pane": "%7", "at": now})
    assert desk.terminal.said == [("/clear", ORCHESTRATOR), ("Continue from " + str(desk.handoff.resolve()), WORKER), ("and the footer", WORKER)]


def test_an_answer_from_the_queue_as_a_change_of_context_is_due_goes_to_the_new_one(desk: Desk) -> None:
    now = desk.w.clock.now
    pages = desk.w.home / ".claude/session-pages" / ORCHESTRATOR
    desk.w.turn_record(pages, 1, "Two layouts", todos=("A1",))
    desk.w.opened(page(pages / "index.html"), ORCHESTRATOR)
    desk.commits_handoff(now - 40, goes_on=True)
    desk.runs("idle")
    desk.hub.disk.SETTLE = 0
    assert desk.hub.acts.act({"id": f"{ORCHESTRATOR}/A1", "act": "done"})[0] == 200
    assert desk.terminal.said[-1] == ("A1", WORKER)


@pytest.mark.parametrize("to", [ORCHESTRATOR, WORKER], ids=["by the context that went", "by the new one"])
def test_a_message_sent_while_a_change_of_context_runs_goes_to_the_new_one_after_what_starts_it(desk: Desk, to: str) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.runs("idle")
    waits = desk.message_waits()
    with ThreadPoolExecutor() as pool:
        def changes() -> int:
            desk.runs("busy", WORKER)  # its start's hooks run
            sent = pool.submit(desk.hub.handoff.say, {"unit": to, "text": "and the footer"})
            assert waits.wait(20), "the message waits for the change"
            desk.runs("idle", WORKER)
            return sent.result(timeout=20)[0]
        change: list[Future] = []
        desk.terminal.cleared = lambda: change.append(pool.submit(changes))
        assert (desk.press("hand-off")[0], change[0].result()) == (200, 200)
    assert desk.terminal.said == [("/clear", ORCHESTRATOR), ("Continue from " + str(desk.handoff.resolve()), WORKER), ("and the footer", WORKER)]


@pytest.mark.parametrize(("ends", "why"), [(True, ""), (False, f"session {WORKER[:8]} it started was still working after 30 s")], ids=["ends", "goes on"])
def test_the_context_a_clear_starts_takes_nothing_while_its_starts_hooks_run(desk: Desk, ends: bool, why: str) -> None:
    before, clock = desk.hub.sources.registry()[ORCHESTRATOR], [0.0]
    desk.runs("busy", WORKER)

    def sleep(seconds: float) -> None:
        clock[0] += seconds
        if ends and clock[0] > 5:
            desk.runs("idle", WORKER)

    desk.patch.setattr(handoff, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    new, said = desk.hub.handoff.cleared(before)
    assert (new and new["session"], said) == (WORKER if ends else None, why)
    assert clock[0] == pytest.approx(5 if ends else 30, abs=0.5)


def test_a_message_to_another_session_waits_for_no_change_of_context(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.runs("idle")
    desk.runs_beside(NOVICE)
    with ThreadPoolExecutor() as pool:
        def clears() -> int:
            status, _ = desk.hub.handoff.say({"unit": NOVICE, "text": "and the footer"})
            desk.runs("idle", WORKER)
            return status
        sent: list[Future] = []
        desk.terminal.cleared = lambda: sent.append(pool.submit(clears))
        assert (desk.press("hand-off")[0], sent[0].result()) == (200, 200)
    assert [text.split(":")[0] for text in desk.terminal.sent] == ["/clear", "and the footer", f"Continue from {desk.handoff.resolve()}"]


def test_a_message_to_a_context_that_still_runs_beside_the_next_one_goes_to_it(desk: Desk) -> None:
    fakes.recorded(desk.w.home, "k7m4xffffffffff2", ORCHESTRATOR, WORKER)
    desk.runs_beside(WORKER)
    assert desk.hub.handoff.say({"unit": ORCHESTRATOR, "text": "and the footer"})[0] == 200
    assert desk.terminal.said == [("and the footer", ORCHESTRATOR)]


def test_a_press_hands_off_in_a_pane_whose_input_box_cannot_be_read(desk: Desk) -> None:
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.runs("idle")
    desk.patch.setattr(desk.terminal, "holds_nothing", lambda pane: False)
    assert desk.press("hand-off")[0] == 200
    assert [text for text, _ in desk.terminal.said] == ["/clear", f"Continue from {desk.handoff.resolve()}"]


def test_what_is_typed_in_the_terminal_while_the_context_changes_stays_in_its_input_box(desk: Desk) -> None:
    now = desk.w.clock.now
    desk.commits_handoff(now - 40, goes_on=True)
    desk.runs("idle")
    desk.terminal.cleared = lambda: (desk.runs("idle", WORKER), setattr(desk.terminal, "draft", "half a thou"))
    assert desk.renews() == ["/clear"]
    assert "picks the handoff up with the next message" in desk.box(WORKER)["kept"]["failed"]


def test_a_handoff_written_and_committed_at_work_is_heard_and_a_step_of_the_turn_is_not(desk: Desk) -> None:
    disk, heard, now = desk.hub.disk, desk.hub.handoff.kept_heard, desk.w.clock.now
    index = desk.alpha / "agent/.git/index"
    index.parent.mkdir(exist_ok=True)

    def hears(step: Callable[[], object]) -> bool:
        desk.looks()
        heard.clear()
        step()
        with disk.reading:
            disk.watch.drain()
        return heard.is_set()

    desk.says(now - 60)
    assert disk.watch.start()
    try:
        assert not hears(lambda: desk.says(now - 50))
        assert hears(lambda: page(desk.handoff, f"---\nsession: {ORCHESTRATOR}\ngoes-on: here\n---\n"))
        assert hears(lambda: index.write_text("committed"))
    finally:
        disk.watch.off("the test is done")


# ---- one that goes on in what was picked


NEURAL = {"harness": "agy", "model": "gemini-4-neon", "effort": "low"}


class Launches:
    """tmux, which starts a base harness in a pane: what it was told to start and where, the line to type once it is idle, and what came of it."""

    def __init__(self, desk: Desk):
        self.desk, self.made = desk, []
        self.answer: tuple[int, dict] = (200, {"unit": WORKER, "pane": "%7"})
        self.opens = True
        self.meanwhile: Callable[[], object] = lambda: None
        """What happens before the session it starts has its first prompt."""

    def __call__(self, session, cwd, adapter, command, prompt, ask, prompted, into, opened) -> tuple[int, dict]:
        told = lambda text: text.replace(str(self.desk.handoff.resolve()), "HANDOFF").split(": first run")[0]
        self.made.append((told(command.replace(f" --session-id {session}", "").replace("env -u CLAUDE_CONFIG_DIR ", "")), "" if prompted else told(prompt), cwd, into))
        if self.opens:
            opened()
            self.desk.ends()
            self.meanwhile()
        if "unit" in self.answer[1]:
            self.desk.pid = BESIDE
            self.desk.runs("idle", WORKER)
        return self.answer


@pytest.fixture
def launches(desk: Desk) -> Launches:
    desk.ends = lambda: next((desk.w.home / ".claude/sessions").glob("the-process*")).unlink()
    made = Launches(desk)
    desk.patch.setattr(desk.hub.starts, "launch", made)
    page(transcript_of(desk.w, ORCHESTRATOR), "")
    written(transcript_of(desk.w, ORCHESTRATOR), said(desk.w.clock.now - 90, "go", promptSource="typed", origin={"kind": "human"}, permissionMode="plan"),
            line(type="assistant", effort="high", message={"model": "claude-opus-5-5", "content": []}))
    desk.commits_handoff(desk.w.clock.now - 50)
    desk.runs("idle")
    return made


def picks(desk: Desk, on: dict, **more) -> tuple[int, dict]:
    return desk.hub.handoff.hand_off({"unit": ORCHESTRATOR, **desk.box(), "offer": "hand-off", "on": on, **more})


@pytest.mark.parametrize("on, command, typed", [
    (NEURAL, "agy --model gemini-4-neon --effort low --prompt-interactive 'Continue from HANDOFF", ""),
    ({"harness": "agy"}, "agy --prompt-interactive 'Continue from HANDOFF", ""),
    ({"model": "sonnet"}, "claude --model sonnet --effort high --permission-mode plan", "Continue from HANDOFF"),
    ({"effort": "low"}, "claude --model claude-opus-5-5 --effort low --permission-mode plan", "Continue from HANDOFF"),
])
def test_a_hand_off_goes_on_in_what_was_picked_in_the_same_pane_and_the_rest_as_it_ran(desk: Desk, launches: Launches, on: dict, command: str, typed: str) -> None:
    status, answer = picks(desk, on)
    assert (status, answer["unit"]) == (200, WORKER)
    assert launches.made == [(command, typed, desk.alpha, "%7")]
    assert desk.terminal.sent == [], "no /clear in a session that ends"


def test_an_effort_the_session_ran_at_is_left_out_where_the_model_picked_does_not_take_it(desk: Desk, launches: Launches) -> None:
    claude = desk.hub.handoff.front_end.SHOWN["claude"]
    desk.patch.setattr(claude, "OFFERED", {**claude.OFFERED, "haiku": ("low",)})
    picks(desk, {"model": "haiku"})
    assert launches.made[0][0] == "claude --model haiku --permission-mode plan"


@pytest.mark.parametrize("ran_under, on", [(".claude", {"account": ".claude-work"}), (".claude-work", {})])
def test_a_hand_off_starts_under_the_account_picked_else_under_the_one_it_ran_under(desk: Desk, launches: Launches, ran_under: str, on: dict) -> None:
    work = desk.w.home / ".claude-work"
    (work / "projects").mkdir(parents=True)
    if ran_under == work.name:
        (desk.w.home / ".claude/sessions").rename(work / "sessions")
        desk.ends = lambda: next((work / "sessions").glob("the-process*")).unlink()
    picks(desk, {"effort": "low", **{k: str(desk.w.home / v) for k, v in on.items()}})
    assert f"CLAUDE_CONFIG_DIR={work} " in launches.made[0][0]


@pytest.mark.parametrize("on, why", [
    ({"harness": "vi"}, "'vi' is no base harness the hub starts"),
    ({"harness": "agy", "model": "gemini-4-carbon", "effort": "xhigh"}, "'xhigh' is no effort Antigravity takes on gemini-4-carbon"),
])
@pytest.mark.parametrize("status", ["idle", "busy"])
def test_a_pick_no_base_harness_takes_is_refused_as_it_is_pressed(desk: Desk, launches: Launches, on: dict, why: str, status: str) -> None:
    desk.runs(status)
    assert picks(desk, on) == (400, {"error": why})
    assert (launches.made, "kept" in desk.box()) == ([], False)


def test_what_was_picked_at_work_is_kept_until_the_turn_has_ended(desk: Desk, launches: Launches) -> None:
    desk.runs("busy")
    assert picks(desk, NEURAL) == (200, {"kept": True})
    assert desk.box()["kept"] == {"waits": desk.w.clock.now, "on": NEURAL}
    desk.runs("idle")
    desk.looks()
    assert (len(launches.made), desk.terminal.sent) == (1, [])


def test_a_hand_off_that_would_end_what_the_session_left_running_waits_for_it(desk: Desk, launches: Launches) -> None:
    desk.runs("shell")
    assert (desk.box()["background"], "unheard" in desk.box()) == (True, False), "a /clear would carry it over"
    assert picks(desk, {"effort": "low"}) == (200, {"kept": True})
    assert (desk.looks(), desk.box()["unheard"], launches.made) == (False, True, [])
    desk.runs("idle")
    desk.looks()
    assert len(launches.made) == 1


def test_what_was_picked_and_taken_back_as_it_comes_due_starts_nothing_then_or_later(desk: Desk, launches: Launches) -> None:
    desk.runs("busy")
    picks(desk, NEURAL)
    desk.runs("idle")
    desk.terminal.looked_at = lambda: desk.press("take-back")
    desk.looks()
    desk.terminal.looked_at = lambda: None
    desk.looks()
    assert (launches.made, desk.terminal.sent, "kept" in desk.box()) == ([], [], False)


def test_a_draft_is_not_lost_with_the_process_it_was_typed_into(desk: Desk, launches: Launches) -> None:
    desk.terminal.draft = "half a thou"
    status, answer = picks(desk, NEURAL)
    assert (status, launches.made) == (409, []) and "holds something" in answer["error"]


def test_a_start_tmux_refuses_leaves_the_kept_hand_off_to_be_tried_again(desk: Desk, launches: Launches) -> None:
    desk.runs("busy")
    picks(desk, NEURAL)
    desk.runs("idle")
    launches.opens, launches.answer = False, (502, {"error": "tmux could not start anything in pane %7"})
    assert (desk.looks(), desk.box()["kept"]["held"]) == (True, "tmux could not start anything in pane %7")
    assert desk.box()["kept"]["on"] == NEURAL


def left_something_running(desk: Desk) -> None:
    desk.runs("shell")


def directory_gone(desk: Desk) -> None:
    there = os.path.isdir
    desk.patch.setattr(os.path, "isdir", lambda path: path != str(desk.alpha) and there(path))


def another_starts(desk: Desk) -> None:
    desk.hub.starts.starting.acquire()
    desk.patch.setattr(desk.hub.starts, "START_QUEUE", 0)


def no_longer_offered(desk: Desk) -> None:
    desk.patch.setattr(desk.hub.handoff.front_end.SHOWN["agy"], "OFFERED", {"gemini-4-neon": ()})


@pytest.mark.parametrize("meanwhile, why", [
    (left_something_running, "what the session left running"), (directory_gone, "is gone"), (another_starts, "start"), (no_longer_offered, "'low' is no effort")])
def test_a_kept_hand_off_that_could_not_start_ends_nothing_and_says_why(desk: Desk, launches: Launches, meanwhile: Callable, why: str) -> None:
    desk.runs("busy")
    picks(desk, NEURAL)
    desk.runs("idle")
    [(entry, offer, record)] = desk.hub.handoff.due(desk.hub.sources.registry())
    meanwhile(desk)
    assert desk.hub.handoff.carried_out(entry, offer, record) is True
    assert launches.made == [] and why in desk.box()["kept"]["held"]


@pytest.mark.parametrize("refuses, ended", [("respawn-pane", False), ("display-message", True)])
def test_a_pane_that_does_not_start_what_was_picked_ends_the_session_only_where_its_process_has_gone(desk: Desk, launches: Launches, refuses: str, ended: bool) -> None:
    desk.patch.undo()
    desk.runs_on(desk.hub)
    asked, tmux = [], desk.hub.panes.tmux

    def answers(*args, **more) -> subprocess.CompletedProcess:
        asked.append(args[0])
        if args[0] == refuses and "respawn-pane" in asked:
            return subprocess.CompletedProcess("tmux", 1, "", "no such pane")
        if args[0] == "respawn-pane":
            desk.ends()
        return tmux(*args, **more)
    desk.patch.setattr(desk.hub.panes, "tmux", answers)
    status, answer = picks(desk, NEURAL)
    assert (status, desk.w.view(ORCHESTRATOR)["state"]) == ((409, "ended") if ended else (502, "idle")), answer


def test_a_session_that_ended_with_nothing_to_take_over_shows_as_closed_unexpectedly(desk: Desk, launches: Launches) -> None:
    launches.answer = (409, {"error": "Antigravity had not registered the session after 60 s", "pane": "%7"})
    assert picks(desk, NEURAL)[0] == 409
    u = desk.w.view(ORCHESTRATOR)
    assert (u["state"], u["killed"]["cause"]) == ("ended", "its hand-off to Antigravity failed: Antigravity had not registered the session after 60 s")


def test_a_kept_hand_off_whose_line_was_not_typed_says_so_in_the_session_it_started(desk: Desk, launches: Launches) -> None:
    desk.runs("busy")
    picks(desk, {"effort": "low"})
    desk.runs("idle")
    launches.answer = (409, {"error": "its first prompt was not typed", "unit": WORKER})
    desk.looks()
    assert desk.box(WORKER)["kept"] == {"failed": f"its first prompt was not typed; the handoff is {desk.handoff.resolve()}"}


def test_a_message_sent_while_another_program_starts_goes_to_it_after_its_first_prompt(desk: Desk, launches: Launches) -> None:
    waits = desk.message_waits()
    desk.patch.setattr(desk.hub.panes, "tmux", lambda *args, **__: subprocess.CompletedProcess("tmux", 0, str(desk.pid), ""))
    with ThreadPoolExecutor() as pool:
        sent: list[Future] = []
        launches.meanwhile = lambda: (sent.append(pool.submit(desk.hub.handoff.say, {"unit": ORCHESTRATOR, "text": "and the footer"})), waits.wait(20))
        assert picks(desk, NEURAL)[0] == 200
        assert sent[0].result(timeout=20)[0] == 200
    assert waits.is_set() and desk.terminal.said == [("and the footer", WORKER)]


def test_a_dispatched_workers_box_offers_no_pick_and_takes_none(desk: Desk, launches: Launches) -> None:
    assert desk.box()["harness"] == "claude"
    desk.w.workers.add(desk.pid)
    assert "harness" not in desk.box()
    assert picks(desk, NEURAL)[0] == 400
