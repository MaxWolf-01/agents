"""How the rail orders and numbers the units, what state it shows each session in, and the numbers beside them.

Which sessions run is what the HOME's session registry (`.claude/sessions/`) says; this process stands in for each.
"""

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

import fakes
from fakes import SELF_STARTED, InProcess, page
from hub_checks import (NOVICE, ORCHESTRATOR, SPIKER, STRANGER, TREE, WORKER, iso, line, note_of, prompted, said, transcript_of, values,
                        written)

ASKER = "efefefef-0000-4000-8000-000000000009"  # writes turn records with questions, and chat turns


def numbered(w: InProcess) -> list[tuple[str, int]]:
    return [(u["unit"], u["number"]) for u in w.rail() if u["number"]]


def state(w: InProcess, session: str) -> tuple[str, float]:
    return values(w.view(session), "state", "last")


@pytest.fixture
def four(w: InProcess) -> InProcess:
    """Four idle sessions, whose ids and whose turns' ends each give another order than the hub first saw them in."""
    for ago, session in ((10, WORKER), (50, ORCHESTRATOR), (5, STRANGER), (200, SPIKER)):
        w.opened(note_of(w, session), session)
        w.registered(session, "idle", w.clock.tick() - ago)
    return w


FIRST_SEEN = [(WORKER, 1), (ORCHESTRATOR, 2), (STRANGER, 3), (SPIKER, 4)]


# --- the order, which nothing but the user changes


def test_running_sessions_are_numbered_in_the_order_the_hub_first_saw_them(four: InProcess) -> None:
    assert numbered(four) == FIRST_SEEN
    four.registered(SPIKER, "shell", four.clock.tick())
    four.registered(ORCHESTRATOR, "busy", four.clock.tick())
    four.hub.kept.mark("visit", {"unit": SPIKER})
    assert numbered(four) == FIRST_SEEN, "a turn's end, a turn under way and a visit move none"


def test_a_session_blocked_in_its_terminal_rises_to_the_top_until_it_no_longer_waits(four: InProcess) -> None:
    four.registered(SPIKER, "waiting", four.clock.now - 1000, waiting_for="permission prompt")
    assert numbered(four) == [(SPIKER, 1), (WORKER, 2), (ORCHESTRATOR, 3), (STRANGER, 4)], "however long ago its turn ended"
    four.registered(SPIKER, "busy")
    assert numbered(four) == FIRST_SEEN


def test_a_unit_kept_from_before_the_hub_noted_when_it_first_saw_one_is_placed_by_its_first_page(four: InProcess) -> None:
    held = four.hub.kept.load(ORCHESTRATOR)
    held.pop("started")
    four.hub.kept.save(held)
    four.hub.units.views.clear()
    assert numbered(four) == FIRST_SEEN


def test_an_ended_session_has_no_number_and_comes_after_every_numbered_unit(four: InProcess) -> None:
    four.opened(note_of(four, NOVICE), NOVICE)  # which no process registers
    four.ended(WORKER)
    four.registered(STRANGER, started=str(int(SELF_STARTED) + 1))  # its pid another process has taken since
    assert [four.view(s)["state"] for s in (NOVICE, WORKER, STRANGER)] == ["ended"] * 3
    assert numbered(four) == [(ORCHESTRATOR, 1), (SPIKER, 2)] and [u["number"] for u in four.rail()] == [1, 2, None, None, None]
    four.registered(STRANGER)
    assert (four.number(STRANGER), four.view(STRANGER)["state"]) == (2, "idle"), "resumed, it is numbered again"


# --- a session's state


def test_a_turns_end_is_read_off_the_session_page_where_the_registry_has_none(w: InProcess) -> None:
    session_page = page(w.repo("alpha", TREE) / f"agent/sessions/{WORKER}/index.html")
    w.opened(session_page, WORKER)
    os.utime(session_page, (w.clock.now - 10,) * 2)
    w.registered(WORKER, "busy")
    assert w.view(WORKER)["last"] == w.clock.now - 10


def test_a_page_drawn_between_turns_moves_no_turns_end(w: InProcess) -> None:
    session_page = page(w.repo("alpha", TREE) / f"agent/sessions/{WORKER}/index.html")
    os.utime(page(session_page.parent / "turns/chat-20261228T090000Z.md", "Done.\n"), (w.clock.now - 500,) * 2)
    w.opened(session_page, WORKER)
    w.registered(WORKER, "busy")
    for drawn in (400, 10):
        os.utime(session_page, (w.clock.now - drawn,) * 2)
        assert w.view(WORKER)["last"] == w.clock.now - 500


def test_a_session_whose_turn_ended_with_a_shell_running_in_the_background_is_idle(four: InProcess) -> None:
    four.registered(SPIKER, "shell", at := four.clock.now - 1)
    assert state(four, SPIKER) == ("idle", at)


def test_a_session_the_registry_keeps_busy_is_idle_once_its_turn_ended_with_an_agent_running(w: InProcess) -> None:
    """A turn's model calls and its end, as Claude Code 2.1.302 writes them: it keeps the registry `busy` while an agent
    the session started in the background runs, its turn over or not."""
    w.opened(note_of(w, WORKER), WORKER)
    w.registered(WORKER, "busy")
    t0, transcript = w.clock.now, transcript_of(w, WORKER)
    called = lambda at: line(type="api-request", sessionId=WORKER, id="r", timestamp=iso(at), querySource="repl_main_thread")
    turn_end = lambda at: line(parentUuid="p", isSidechain=False, type="system", subtype="turn_duration", durationMs=1000, timestamp=iso(at))
    quoting = said(t0 - 4, [{"type": "tool_result", "content": turn_end(t0 - 4)}], toolUseResult={"stdout": turn_end(t0 - 4)})

    written(transcript, said(t0 - 9, "go"), called(t0 - 9), quoting, called(t0 - 4))
    assert w.view(WORKER)["state"] == "busy", "a command's output quoting a turn's end ends nothing"
    written(transcript, turn_end(t0 - 3))
    assert state(w, WORKER) == ("idle", t0 - 3)
    written(transcript, said(t0 - 2, "<command-name>/reload-plugins</command-name>"),
            line(type="system", subtype="local_command", timestamp=iso(t0 - 2), content="<local-command-stdout>Reloaded</local-command-stdout>"))
    assert w.view(WORKER)["state"] == "idle", "a local command calls no model"
    written(transcript, called(t0 - 1))
    assert w.view(WORKER)["state"] == "busy", "the next turn begun"
    written(transcript, turn_end(t0))
    assert state(w, WORKER) == ("idle", t0)
    w.hub = w.loaded(w.hub.kept.state)
    assert state(w, WORKER) == ("idle", t0), "a hub restarted reads the same from the whole transcript at once"


# --- setting a unit aside, and taking it back


def test_a_unit_set_aside_is_out_of_the_numbers_until_the_user_prompts_it(four: InProcess) -> None:
    aside = lambda: (four.number(ORCHESTRATOR), four.view(ORCHESTRATOR)["dismissed"])
    four.ended(STRANGER)
    assert four.hub.kept.mark("dismiss", {"unit": ORCHESTRATOR})[0] == 200
    assert aside() == (None, True) and four.rail()[-1]["unit"] == ORCHESTRATOR, "a unit set aside comes last, under the ended"
    transcript = transcript_of(four, ORCHESTRATOR)
    four.opened(page(four.home / "notes/while-dismissed.html"), ORCHESTRATOR)
    four.registered(ORCHESTRATOR, "idle", four.clock.tick())
    written(transcript, said(four.clock.tick(), "<command-name>/reload-plugins</command-name>\n            <command-message>reload-plugins</command-message>"),
            said(four.clock.tick(), "This session is being continued from a previous conversation that ran out of context.",
                 isCompactSummary=True, isVisibleInTranscriptOnly=True))
    assert aside() == (None, True), "a page opened, a turn's end, the hub's /reload-plugins and a compaction's summary bring none back"
    written(transcript, prompted(four.clock.tick(), "go on"))
    four.registered(ORCHESTRATOR, "idle", four.clock.tick())
    assert aside() == (2, False), "prompted, it is back in its place"


def test_a_unit_set_aside_is_brought_back_by_a_mark(four: InProcess) -> None:
    four.hub.kept.mark("dismiss", {"unit": ORCHESTRATOR})
    assert (four.hub.kept.mark("recall", {"unit": ORCHESTRATOR})[0], numbered(four)) == (200, FIRST_SEEN)
    assert four.hub.kept.mark("dismiss", {"unit": "no-such-unit"})[0] == 404


def test_the_units_set_aside_come_last_the_latest_used_first(four: InProcess) -> None:
    last_two = lambda: [u["unit"] for u in four.rail()][-2:]
    four.hub.kept.mark("dismiss", {"unit": SPIKER})
    four.hub.kept.mark("dismiss", {"unit": STRANGER})
    assert last_two() == [STRANGER, SPIKER]
    written(transcript_of(four, SPIKER, project="-home-repos-beta"), prompted(four.clock.tick(), "later"))
    four.hub.kept.mark("dismiss", {"unit": SPIKER})  # set aside again, after the prompt that brought it back
    assert last_two() == [SPIKER, STRANGER], "a prompt the user sent is as much a use as a turn"
    four.ended(STRANGER)
    assert last_two() == [SPIKER, STRANGER] and state(four, STRANGER)[0] == "ended", "its process gone, it stays among them"


def test_a_unit_set_aside_is_taken_off_the_list_until_it_is_brought_back_or_set_aside_anew(four: InProcess) -> None:
    shown = lambda: values(four.view(SPIKER), "dismissed", "unlisted")
    marked = lambda *marks: [four.hub.kept.mark(mark, {"unit": SPIKER})[0] for mark in marks]
    four.hub.kept.mark("dismiss", {"unit": SPIKER})
    assert (marked("unlist"), shown(), marked("relist"), shown()) == ([200], (True, True), [200], (True, False))
    marked("unlist", "recall")
    assert shown() == (False, False)
    marked("dismiss", "unlist")
    written(transcript_of(four, SPIKER), prompted(four.clock.tick(), "back to it"))
    four.registered(SPIKER, "idle", four.clock.tick())
    assert shown() == (False, False), "the user sent it a prompt since"
    marked("dismiss")
    assert shown() == (True, False)


# --- the places a unit is pinned to


def test_a_unit_pinned_to_a_place_is_numbered_by_it_and_the_rest_on_from_it(four: InProcess) -> None:
    def pinned(unit: str, place: int) -> list[tuple[str, int]]:
        four.clock.tick()
        four.hub.kept.mark("pin", {"unit": unit, "place": place})
        return numbered(four)

    assert pinned(SPIKER, 2) == [(SPIKER, 2), (WORKER, 3), (ORCHESTRATOR, 4), (STRANGER, 5)]
    assert pinned(WORKER, 2) == [(WORKER, 2), (ORCHESTRATOR, 3), (STRANGER, 4), (SPIKER, 5)], "the unit that held the place lets it go"
    assert four.view(SPIKER)["pinned"] is None
    pinned(SPIKER, 4)
    moved = [(WORKER, 1), (SPIKER, 4), (ORCHESTRATOR, 5), (STRANGER, 6)]
    assert pinned(WORKER, 1) == moved, "a unit pinned again moves, the places in their order"
    four.registered(WORKER, "waiting", four.clock.tick(), waiting_for="permission prompt")
    four.registered(SPIKER, "waiting", four.clock.tick(), waiting_for="permission prompt")
    assert numbered(four) == moved, "blocked in its terminal, it stays in its place"
    for unit in (SPIKER, WORKER):
        four.registered(unit)
        four.hub.kept.mark("unpin", {"unit": unit})
    assert numbered(four) == FIRST_SEEN


def test_there_are_five_places(four: InProcess) -> None:
    assert [four.hub.kept.mark("pin", {"unit": ORCHESTRATOR, "place": place})[0] for place in (0, 1, 5, 6)] == [400, 200, 200, 400]


def test_a_unit_set_aside_lets_its_place_go_and_pinning_it_brings_it_back(four: InProcess) -> None:
    held = lambda: (four.view(SPIKER)["dismissed"], four.number(SPIKER))
    four.hub.kept.mark("pin", {"unit": SPIKER, "place": 4})
    four.clock.tick()
    four.hub.kept.mark("dismiss", {"unit": SPIKER})
    assert (*held(), four.view(SPIKER)["pinned"]) == (True, None, None)
    four.hub.kept.mark("pin", {"unit": SPIKER, "place": 3})
    assert held() == (False, 3)


# --- a session with a job of its own that waits on the user does too


def test_a_session_waits_on_the_user_for_the_job_that_asked_first(four: InProcess) -> None:
    four.registered(WORKER, "busy")
    four.registered(SPIKER, "waiting", waiting_for="permission prompt")
    # The one that waited longest is neither the first made nor the last, nor the first started, and the time it asked,
    # in another offset as `date -Iseconds` writes it, sorts last as text.
    four.job("apt", WORKER, waits="2026-11-01T09:05:00+00:00", started="2026-11-01T08:00:00+00:00")
    four.job("unlock", WORKER, command="unlock --at 5", waits="2026-11-01T10:00:00+01:00", started="2026-11-01T08:30:00+00:00")
    four.job("pin", WORKER, waits="2026-11-01T09:02:00+00:00", started="2026-11-01T08:10:00+00:00")
    assert four.view(WORKER)["tty_job"] == {"job": "unlock", "command": "unlock --at 5", "at": datetime(2026, 11, 1, 9, 0, tzinfo=UTC).timestamp()}
    assert [unit for unit, _ in numbered(four)] == [WORKER, SPIKER, ORCHESTRATOR, STRANGER], "beside the session blocked in its terminal"
    four.job("unlock", WORKER, waits=False)
    four.job("pin", WORKER, waits=False)
    assert four.view(WORKER)["tty_job"]["job"] == "apt", "one that was answered runs on and waits no more"
    four.job("apt", WORKER, ended=True)
    assert four.view(WORKER)["tty_job"] is None
    assert [unit for unit, _ in numbered(four)] == [SPIKER, WORKER, ORCHESTRATOR, STRANGER]


def test_no_other_job_waits_on_the_user(w: InProcess) -> None:
    for session in (STRANGER, NOVICE):
        w.opened(note_of(w, session), session)
    w.registered(STRANGER)
    w.job("build", STRANGER, waits=False, command="make")
    w.job("done", STRANGER, ended=True)
    w.job("killed", STRANGER, pid=fakes.NO_PROCESS)
    w.job("ownerless", None)
    w.job("ended-session", NOVICE)
    page(w.home / ".local/state/jobs/old/meta", f"pid={os.getpid()}\nstarted=2026-11-01T08:00:00Z\ncwd=/\nawake=0\ncmd=sudo true\n")
    assert [w.view(s)["tty_job"] for s in (STRANGER, NOVICE)] == [None, None]


# --- what an idle session's page says it needs


class Asker:
    """An idle session whose page asked Q1 in its first turn, since visited."""

    def __init__(self, w: InProcess):
        self.w, self.kept = w, w.home / ".claude/session-pages" / ASKER  # outside the checkout, where the mx plugin keeps it
        page(self.kept / "agent-repo", f"{w.repo('alpha', TREE) / 'agent'}\n")
        self.turn(1, "Two ways to import, Q1 picks", questions=("Q1",))
        w.opened(page(self.kept / "index.html"), ASKER)
        w.registered(ASKER)
        self.visited()

    def turn(self, number: int, headline: str, **more) -> None:
        self.w.turn_record(self.kept, number, headline, at=self.w.clock.tick(), **more)

    def visited(self) -> None:
        self.w.clock.tick()
        self.w.hub.kept.mark("visit", {"unit": ASKER})

    def needs(self) -> tuple[int, int, bool] | None:
        """How many questions and to-dos are open, and whether a turn is unseen; None where it needs nothing."""
        needs = self.w.view(ASKER)["needs_you"]
        return needs and values(needs, "questions", "todos", "unseen")

    def status_line(self) -> str:
        return self.w.view(ASKER)["status_line"]


@pytest.fixture
def asker(w: InProcess) -> Asker:
    return Asker(w)


def test_an_idle_session_needs_the_user_for_a_question_and_a_running_or_blocked_one_does_not(asker: Asker) -> None:
    assert (asker.needs(), asker.status_line()) == ((1, 0, False), "Two ways to import, Q1 picks")
    asker.w.registered(ASKER, "busy")
    assert (state(asker.w, ASKER)[0], asker.needs()) == ("busy", None)
    asker.w.registered(ASKER, "waiting", waiting_for="permission prompt")
    assert (state(asker.w, ASKER)[0], asker.needs()) == ("waiting", None)


def test_a_turn_record_needs_the_user_until_it_is_visited_and_a_chat_turn_never_does(asker: Asker) -> None:
    asker.turn(2, "Imported the CSV files as `Q1 (a)` has it", answered={"Q1": "a"})
    assert (asker.needs(), asker.status_line()) == ((0, 0, True), "Imported the CSV files as Q1 (a) has it")
    asker.visited()
    assert asker.needs() is None
    reply = "```text\nimport running\n```\n\n## **Waiting** on [the worker](agent/show/x/report.md)\n\nI report once it lands."
    asker.w.chat_turn(asker.kept, reply, asker.w.clock.tick())
    assert (asker.needs(), asker.status_line()) == (None, "Waiting on the worker"), "its first line of prose, without its markup"


def test_a_question_or_a_to_do_stays_open_until_a_later_turn_settles_it(asker: Asker) -> None:
    asker.turn(2, "Two more calls", questions=("Q2", "Q3"), answered={"Q1": "a"})
    asker.turn(3, "Q2 settled, Q3 stands", answered={"Q2": "b"})
    asker.visited()
    assert asker.needs() == (1, 0, False), "Q3 stays open, whichever turn asked it"
    asker.turn(4, "Review devops #3", todos=("A1",))
    asker.visited()
    assert asker.needs() == (1, 1, False)
    asker.turn(5, "Reviewed", answered={"A1": "done"})
    asker.visited()
    assert asker.needs() == (1, 0, False)
    asker.turn(6, "Q3 settled, one more to do", todos=("A2",), answered={"Q3": "c"})
    asker.visited()
    assert asker.needs() == (0, 1, False), "a to-do needs the user with no question open"


def test_a_question_a_later_session_took_over_needs_the_user_there_alone(asker: Asker) -> None:
    """a-pickup-brings-what-was-left-open: one question, one state, whichever page shows it. The pickup renders both pages,
    and no record of the page before changes."""
    w = asker.w
    assert asker.needs() == (1, 0, False)
    after = asker.kept.with_name(STRANGER)
    page(after / "agent-repo", (asker.kept / "agent-repo").read_text())
    page(after / "previous", f"{ASKER}\n")
    w.turn_record(after, 0, "What was left open", questions=("Q1",), at=w.clock.tick())
    w.opened(page(after / "index.html"), STRANGER)
    w.registered(STRANGER)
    os.utime(asker.kept / "index.html", (w.clock.tick(),) * 2)
    assert asker.needs() is None
    assert w.view(STRANGER)["needs_you"]["questions"] == 1
    (after / "previous").unlink()
    assert asker.needs() == (1, 0, False), "once the successor goes, the question waits on this session again"


def test_a_session_that_comes_to_need_the_user_keeps_its_place(asker: Asker) -> None:
    w = asker.w
    asker.turn(2, "Imported", answered={"Q1": "a"})
    for session in (STRANGER, WORKER):
        w.opened(note_of(w, session), session)
        w.registered(session, "idle", w.clock.tick())
    w.registered(ASKER, "idle", w.clock.now - 1000)
    asker.visited()
    before = numbered(w)
    assert (asker.needs(), before) == (None, [(ASKER, 1), (STRANGER, 2), (WORKER, 3)])
    asker.turn(3, "One more call", questions=("Q2",))
    assert (asker.needs(), numbered(w)) == ((1, 0, True), before)
    w.registered(WORKER, "waiting", w.clock.now - 2000, waiting_for="permission prompt")
    assert numbered(w)[0] == (WORKER, 1), "one blocked in its terminal rises above it"


def test_a_record_the_reader_refuses_leaves_the_unit_needing_and_saying_nothing(asker: Asker) -> None:
    page(asker.kept / "turns/02.md", "no frontmatter\n")
    assert (asker.needs(), asker.status_line()) == (None, "")


# --- the statusline's numbers, from what the statusline keeps of each session's last render


@pytest.fixture
def drawn(w: InProcess) -> InProcess:
    """Three running sessions and two ended, none with a statusline file yet."""
    for session in (ORCHESTRATOR, WORKER, SPIKER, STRANGER, NOVICE):
        w.opened(note_of(w, session), session)
    for session in (ORCHESTRATOR, WORKER, SPIKER):
        w.registered(session)
    return w


def usage(w: InProcess) -> list[dict]:
    return w.hub.units.hub_view()["usage"]


def week(account: Path, at: float | None, used: float, resets_at: float) -> dict:
    return {"account": str(account), "at": at, "limits": [fakes.week_limit(used, resets_at)]}


def test_a_running_session_shows_its_context_use_model_and_effort(drawn: InProcess) -> None:
    assert (drawn.view(WORKER)["context"], usage(drawn)) == (None, []), "nothing without a statusline file"
    drawn.statusline(WORKER, drawn.clock.now - 30, context=(42.5, 85000), effort="high")
    drawn.statusline(ORCHESTRATOR, drawn.clock.now - 10, context=(81, 162000))
    drawn.statusline(NOVICE, drawn.clock.now, context=(90, 180000))
    assert [drawn.view(s)["context"] for s in (WORKER, ORCHESTRATOR, NOVICE)] == [
        {"used_percentage": 42.5, "total_input_tokens": 85000, "model": "Opus", "effort": "high"},
        {"used_percentage": 81, "total_input_tokens": 162000, "model": "Opus", "effort": None}, None], "an ended one none"


def test_the_weekly_usage_is_of_the_last_statusline_drawn_under_each_account(drawn: InProcess) -> None:
    """Where none says when its limits came."""
    t0, claude, work = drawn.clock.now, drawn.home / ".claude", drawn.home / ".claude-work"
    drawn.statusline(WORKER, t0 - 30, seven_day=(12, t0 + 3 * 86400))
    drawn.statusline(NOVICE, t0, seven_day=(99, t0 + 60))  # an ended session's counts too
    drawn.statusline(SPIKER, t0 - 20, f"{work}/", seven_day=(40, t0 + 86400))
    drawn.statusline(SPIKER[:-1] + "9", t0 - 40, work, seven_day=(1, t0 + 60))  # the same account, spelled without the slash
    drawn.statusline(STRANGER, t0 - 5, drawn.home / ".claude-pro", context=(20, 40000))  # an account none has limits of
    shown = [week(claude, None, 99, t0 + 60), week(work, None, 40, t0 + 86400)]
    assert usage(drawn) == shown
    drawn.statusline(STRANGER, t0 + 60)
    assert usage(drawn) == shown, "a session with no answer yet, drawn later, hides none"


def test_the_weekly_usage_is_the_newest_answers_where_statuslines_say_when_their_limits_came(drawn: InProcess) -> None:
    t0, claude = drawn.clock.now, drawn.home / ".claude"
    resets = t0 + 3 * 86400
    drawn.statusline(NOVICE, t0, seven_day=(99, t0 + 60))
    drawn.statusline(WORKER, t0 - 30, seven_day=(84, resets), limits_at=t0 - 500)
    assert usage(drawn) == [week(claude, t0 - 500, 84, resets)], "over any that do not say, however late those were drawn"
    drawn.statusline(ORCHESTRATOR, t0 - 20, seven_day=(28, resets), limits_at=t0 - 20)
    assert usage(drawn) == [week(claude, t0 - 20, 28, resets)], "a newer answer holds though it is lower"
    drawn.statusline(WORKER, t0 + 50, seven_day=(84, resets), limits_at=t0 - 500)
    assert usage(drawn) == [week(claude, t0 - 20, 28, resets)], "an idle session drawing its old ones again changes nothing"


def test_a_sessions_limits_count_for_the_account_whose_token_it_runs_on(drawn: InProcess) -> None:
    t0, claude, work = drawn.clock.now, drawn.home / ".claude", drawn.home / ".claude-work"
    work.mkdir(exist_ok=True)
    drawn.statusline(WORKER, t0 - 30, claude, seven_day=(87, t0 + 86400), limits_at=t0 - 30, token_of="work")
    drawn.statusline(SPIKER, t0 - 20, work, seven_day=(2, t0 + 6 * 86400), limits_at=t0 - 20, token_of="personal")
    assert usage(drawn) == [week(claude, t0 - 20, 2, t0 + 6 * 86400), week(work, t0 - 30, 87, t0 + 86400)]
    drawn.statusline(ORCHESTRATOR, t0, claude, seven_day=(40, t0 + 9), limits_at=t0, token_of="elsewhere")
    assert usage(drawn)[0] == week(claude, t0, 40, t0 + 9), "an account with no directory here is its session's"


def test_a_base_harness_with_no_accounts_has_a_usage_of_its_own(drawn: InProcess) -> None:
    t0, claude, mx = drawn.clock.now, drawn.home / ".claude", drawn.home / ".local/state/mx"
    gemini = lambda used: [{"id": "gemini-5h", "window": "5h", "seconds": 18000, "used": used, "resets_at": t0 + 9, "models": "gemini"}]
    for n, at, used, limits_at in ((1, t0 + 70, 8, t0 + 70), (2, t0 + 80, 60, t0 - 90)):
        fakes.kept_status(drawn.home, f"0ca5144a-6f3f-4da8-9e83-3f1b8315f06{n}", mx, at, limits=gemini(used), harness="agy", limits_at=limits_at)
    ours = {"account": str(mx), "at": t0 + 70, "limits": gemini(8)}
    assert usage(drawn) == [ours], "its newest limits by the same rule"
    drawn.statusline(ORCHESTRATOR, t0 + 99, seven_day=(29, t0 + 9), limits_at=t0 + 99)
    assert usage(drawn) == [week(claude, t0 + 99, 29, t0 + 9), ours], "neither's answer touches the other's"


def test_a_declared_profiles_account_has_its_name_and_whether_its_plan_is_shared(drawn: InProcess) -> None:
    t0, work = drawn.clock.now, drawn.home / ".claude-work"
    drawn.statusline(SPIKER, t0, work, seven_day=(40, t0 + 9))
    drawn.hub.sources.profiles_file = page(drawn.home / "profiles.json", json.dumps({"default": "team", "profiles": {"team": {"dir": str(work), "shared": True}}}))
    assert usage(drawn) == [{**week(work, None, 40, t0 + 9), "name": "team", "shared": True}]


# --- a unit's account, the config dir its session runs under, which the rail ticks on and off


def test_a_running_sessions_account_is_its_registrys_and_an_ended_ones_its_transcripts(w: InProcess) -> None:
    for session in (WORKER, NOVICE):
        w.opened(note_of(w, session), session)
    w.registered(WORKER)
    ended = transcript_of(w, NOVICE)
    ended.touch()
    transcript_of(w, WORKER, ".claude-pro").touch()
    account = lambda session: w.view(session)["account"]
    assert (account(NOVICE), account(WORKER)) == (str(w.home / ".claude"), str(w.home / ".claude"))
    ended.rename(moved := transcript_of(w, NOVICE, ".claude-work"))
    assert account(NOVICE) == str(w.home / ".claude-work"), "a transcript moved to another account moves it there"
    moved.unlink()
    assert account(NOVICE) is None
