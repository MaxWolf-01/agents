# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Checks for `left_open.py`: what a session leaves the context that picks its handoff up. Run: uv run test_left_open.py

The seams are `left_open` with `put_on_page` and `said`, and `pickup.py --preview` and `brings`, over session directories, transcripts and job state in a scratch
home, and the session page's own reader over what they leave.
What `job` and `dispatch` answer are stand-ins in the shapes they print.
The oracle is the first two criteria of the ticket a-pickup-brings-what-was-left-open, each expected value written out by hand.
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

import pickup
import session_checks
import session_page
from left_open import left_open, put_on_page, said
from session_page import strip_tags
from session_plan import PlanStep

OLD, NEW, NEXT = (f"{n}0000000-0000-0000-0000-000000000000" for n in "123")

ASKED = """---
date: 2026-12-20
written: 2026-12-20T09:00:00+00:00
---

# Two banks

- [Q3](#q3) is the one that matters.

## Questions

- [Q3] **Which bank first?** The ledger reads one at a time.
  - (a) The old one
    - Gives: its statements are here
  - (b) The new one
  - Recap: as [turn 01](#t01) found
    - [the plan](agent/show/ledger/plan.html#banks) has both
  - [Both, rendered](show/banks.html): side by side
- [Q4] **Keep the cache?**
  - (a) yes
  - (b) no

## To do

- [A1] **Ask the bank for its statements**
- [A2] **Sign in to the new bank** only you can
"""
ASKED_LATER = "---\ndate: 2026-12-21\n---\n\n# More\n\n## Questions\n\n- [Q5] **And the third bank?**\n  - (a) yes\n  - (b) no\n"
PLAN = "done  Read the old ledger | landed 2026-12-19 10:00\n  next  Map its columns | waits Q3 | see show/banks.html\ndoing Import the statements\ndone  Pick a parser\n"


def prompt(at: str, text: str) -> dict:
    return {"type": "user", "timestamp": at, "uuid": at, "message": {"role": "user", "content": text}}


def no_runs(*command: str) -> str:
    """Of sessions that left no job and dispatched no worker."""
    assert command[:3] == ("dispatch", "ps", "--session"), f"nothing here is to be asked of {command}"
    return "HOST\tBASE\tTICKET\tLAST\tAT\n"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project with its agent repo, and the account its sessions run on, handed back."""
    (tmp_path / "lamp" / "agent" / "tickets").mkdir(parents=True)
    for variable in ("DISPATCH_WORKLOG", "CLAUDE_CODE_SESSION_ATTENDED", "ANTIGRAVITY_CONVERSATION_ID"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("JOB_STATE_DIR", str(tmp_path / "jobs"))
    return tmp_path / "claude"


Session = Callable[..., Path]


@pytest.fixture
def session(home: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    """Makes a session that has a page, of the turn records, plan and transcript given, and is the one the check runs in
    from then on; its directory."""
    def make(id: str, *turns: str, plan: str = "", said: tuple[dict, ...] = (), previous: str = "") -> Path:
        directory = home / "session-pages" / id
        (directory / "turns").mkdir(parents=True)
        (directory / "agent-repo").write_text(f"{home.parent / 'lamp' / 'agent'}\n")
        (directory / "index.html").touch()
        for number, text in enumerate(turns, start=1):
            (directory / "turns" / f"{number:02d}.md").write_text(text)
        if plan:
            (directory / "plan").write_text(plan)
        if previous:
            (directory / "previous").write_text(f"{previous}\n")
        transcript = home / "projects" / "-lamp" / f"{id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("".join(json.dumps(e) + "\n" for e in said))
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", id)
        return directory

    return make


def page_of(directory: Path) -> session_page.Session:
    return session_page.read_session(directory, directory.parents[1] / "projects" / "-lamp" / f"{directory.name}.jsonl")


def waiting(directory: Path) -> list[str]:
    """The tags of what the session's page puts to the user, as its reader has them."""
    page = page_of(directory)
    return [item.handle for _, item in [*session_page.open_questions(page), *session_page.open_todos(page)]]


def test_what_the_page_before_held_open_stands_on_the_new_one_under_its_numbers_and_is_printed(session: Session) -> None:
    before = session(OLD, ASKED, plan=PLAN, said=(prompt("2026-12-20T09:30:00+00:00", "Q4: a\nA1: done"),))
    new = session(NEW, previous=OLD)
    left = left_open(OLD, no_runs)
    record = put_on_page(left)
    assert waiting(new) == ["Q3", "A2"], "the user's own answer lines settled Q4 and A1"
    assert page_of(new).plan == (PlanStep("next", "Map its columns", waits=("Q3",), see=(f"{before}/show/banks.html",)), PlanStep("doing", "Import the statements"))
    printed = said(left, str(record))
    for line in ("- Q3 **Which bank first?** The ledger reads one at a time.", "- A2 **Sign in to the new bank** only you can",
                 "doing Import the statements", (before / "index.html").as_uri(), str(record)):
        assert line in printed
    for settled in ("Keep the cache", "Ask the bank", "Pick a parser", "Still running", "Not known"):
        assert settled not in printed


def test_a_carried_question_is_whole_and_its_links_lead_where_they_led(session: Session, home: Path) -> None:
    before = session(OLD, ASKED)
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    [question] = [q for _, q in session_page.open_questions(page_of(new)) if q.handle == "Q3"]
    assert [(o.letter, o.text, o.gives) for o in question.options] == [("a", "The old one", "its statements are here"), ("b", "The new one", "")]
    assert [link.path for link in question.links] == [f"{before}/show/banks.html"]
    assert f"[turn 01]({(before / 'index.html').as_uri()}#t01)" in question.recap
    assert f"[the plan]({home.parent}/lamp/agent/show/ledger/plan.html#banks)" in question.recap


def test_a_blind_question_and_one_a_ticket_holds_are_carried_too(session: Session, home: Path) -> None:
    (home.parent / "lamp" / "agent" / "tickets" / "ledger.md").write_text(
        "---\nstatus: open\n---\n\n# Ledger\n\n## Brief\n\nx\n\n## Questions\n\n- [D1] **Which bank?**\n\n## Comments\n")
    before = session(OLD, "---\ndate: 2026-12-20\n---\n\n# Two\n\n## Questions\n\n- [Q1] **Which reads better?**\n  - Blind: show/pick.html\n"
                          "- [Q2] **Which bank?**\n  - Ticket: ledger D1\n  - (a) old\n  - (b) new\n")
    (before / "show").mkdir()
    (before / "show" / "pick.html").touch()
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    assert waiting(new) == ["Q1", "Q2"]
    blind, on_ticket = [q for _, q in session_page.open_questions(page_of(new))]
    assert blind.blind == f"{before}/show/pick.html" and on_ticket.ticket == "ledger D1"


def test_a_question_a_step_waits_on_is_carried_with_what_its_ticket_says_until_the_user_answers_it(session: Session, home: Path) -> None:
    """Ruled on its ticket, which may say no more than where the question went: here to another ticket, unruled."""
    (home.parent / "lamp" / "agent" / "tickets" / "ledger.md").write_text(
        "---\nstatus: open\n---\n\n# Ledger\n\n## Brief\n\nx\n\n## Questions\n\n- [D1] **Which bank?**\n  - Ruled 2026-12-25: moved, unruled, to second-bank\n"
        "- [D2] **Which colour?**\n  - Ruled 2026-12-25: green\n\n## Comments\n")
    asked = "---\ndate: 2026-12-20\n---\n\n# Three\n\n## Questions\n\n" + "".join(
        f"- [{tag}] **{headline}**\n{ticket}  - (a) old\n  - (b) new\n" for tag, headline, ticket in (
            ("Q15", "Which bank?", "  - Ticket: ledger D1\n"), ("Q16", "Which colour?", "  - Ticket: ledger D2\n"), ("Q17", "Which parser?", "")))
    session(OLD, asked, plan="wait Map its columns | waits Q15 Q17\n", said=(prompt("2026-12-20T09:30:00+00:00", "Q17: a"),))
    second = session(NEW, previous=OLD)
    printed = said(left := left_open(OLD, no_runs), "")
    assert "- Q15 **Which bank?** (ledger D1, ruled 2026-12-25: moved, unruled, to second-bank)" in printed
    assert "Which colour" not in printed and "Which parser" not in printed, "one nothing waits on, and one the user answered"
    assert put_on_page(left) and waiting(second) == ["Q15"]
    assert "ruled 2026-12-25: moved, unruled, to second-bank" in page_of(second).turns[0].questions[0].detail
    session(NEXT, previous=NEW)
    assert "- Q15 **Which bank?**" in said(left_open(NEW, no_runs), ""), "and on to the context after"
    session(OLD.replace("1", "4"), asked, plan="wait Map its columns | waits Q15\n")
    ticket = home.parent / "lamp" / "agent" / "tickets" / "ledger.md"
    ticket.write_text("---\nstatus: done\n---\n\n# Ledger\n\n## Brief\n\nx\n\n## Questions\n\n- [D1] **Which bank?**\n\n## Comments\n")
    assert "(ledger D1, its ticket done with it unruled)" in said(left_open(OLD.replace("1", "4"), no_runs), "")
    ticket.unlink()
    assert "(ledger D1, no longer in the tracker)" in said(left_open(OLD.replace("1", "4"), no_runs), "")


def test_a_page_kept_in_the_agent_repo_is_read_there(session: Session, home: Path) -> None:
    """Where a session that ended before mx kept the records outside the checkout left its page."""
    before = session(OLD, ASKED)
    (before / "agent-repo").unlink()
    (home.parent / "lamp" / "agent" / "sessions").mkdir()
    shutil.move(before, home.parent / "lamp" / "agent" / "sessions" / OLD)
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    assert waiting(new) == ["Q3", "Q4", "A1", "A2"]


def test_the_first_message_of_the_new_session_stands_on_its_own_turn_and_answers_a_carried_question(session: Session) -> None:
    """The record of what was carried is no turn of the new session's, though it is written in its first one."""
    session(OLD, ASKED)
    new = session(NEW, previous=OLD, said=(prompt("2026-12-21T09:00:00+00:00", "carry on\nQ3: b"),))
    put_on_page(left_open(OLD, no_runs))
    (new / "turns" / "01.md").write_text("---\ndate: 2026-12-21\nwritten: 2026-12-21T09:10:00+00:00\nanswered:\n  Q4: a\n---\n\n# The new bank it is\n")
    page = page_of(new)
    assert [(t.number, t.messages) for t in page.turns] == [(0, ()), (1, ("carry on\nQ3: b",))]
    assert waiting(new) == ["A1", "A2"]
    assert [p.name for p in session_page.own_records(new)] == ["01.md"]
    assert (now := session_page.written_this_turn(page)) and now.number == 1
    assert [row.silence for row in session_page.view(page).rows] == ["", ""], "nor one whose message of the user's is missing"


def test_what_two_contexts_left_unsettled_reaches_the_third(session: Session) -> None:
    session(OLD, ASKED, plan=PLAN)
    second = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    (second / "turns" / "01.md").write_text("---\ndate: 2026-12-21\nwritten: 2026-12-21T09:10:00+00:00\nanswered:\n  Q3: a\n---\n\n# The old bank\n\n"
                                            "## To do\n\n- [A3] **Send the letter**\n")
    third = session(NEXT, previous=NEW)
    put_on_page(left_open(NEW, no_runs))
    assert waiting(third) == ["Q4", "A1", "A2", "A3"]
    assert [s.text for s in page_of(third).plan] == ["Map its columns", "Import the statements"]


def rails(directory: Path) -> str:
    """The question rail and the agent's steps of the session's page, as it renders now."""
    page = session_page.page(page_of(directory), datetime(2026, 12, 21))
    return "".join(session_checks.elements(page, "open-questions|right-rail").values())


def test_what_was_left_open_stays_on_its_page_while_a_program_with_no_pages_has_the_session_and_goes_to_the_next_page(
    session: Session, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = session(OLD, ASKED)
    monkeypatch.setenv("XDG_STATE_HOME", str(home.parent / "state"))
    of_pi = home.parent / "state/mx/pi/session-pages" / NEW
    of_pi.mkdir(parents=True)
    (of_pi / "previous").write_text(f"{OLD}\n")
    with monkeypatch.context() as patch:
        patch.delenv("CLAUDE_CODE_SESSION_ID")
        for name, value in {"PI_SESSION_ID": NEW, "PI_CODING_AGENT": "true", "MX_PI_PID": str(os.getpid())}.items():
            patch.setenv(name, value)
        printed = pickup.brings(OLD, no_runs)
    assert "- Q3 **Which bank first?**" in printed and "This session's page does not hold them" in printed
    assert waiting(before) == ["Q3", "Q4", "A1", "A2"]
    later = session(NEXT, previous=NEW)
    assert put_on_page(left_open(NEW, no_runs)) is not None
    assert (waiting(later), waiting(before)) == (["Q3", "Q4", "A1", "A2"], [])
    assert re.findall(r'data-from="([^"]+)"', rails(later)) == [OLD], "what was staged there is fetched past the program with no pages"


def test_what_was_taken_over_waits_on_the_new_page_alone_and_the_page_before_says_where_it_went(session: Session) -> None:
    before = session(OLD, ASKED, plan=PLAN)
    assert "Went on" not in rails(before)
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    assert (waiting(before), waiting(new)) == ([], ["Q3", "Q4", "A1", "A2"])
    shown = rails(before)
    assert shown.count("Went on in") == 1 and 'data-act="play"' not in shown, "once, and nothing to work through"
    assert re.findall(r'href="([^"]+)" data-handle="(\w+)"', shown) == [(f"{(new / 'index.html').as_uri()}#{tag.lower()}", tag) for tag in ("Q3", "Q4", "A1", "A2")]
    assert "2 plan steps" in shown and "Import the statements" not in shown
    assert "Which bank first?" not in strip_tags(shown), "its words are the new page's to show"
    (before / "turns" / "02.md").write_text(ASKED_LATER)
    assert waiting(before) == ["Q5"], "what the session asks after that is its own"
    assert "And the third bank?" in rails(before)


def test_the_page_before_follows_a_question_to_the_page_that_holds_it_now(session: Session) -> None:
    first = session(OLD, ASKED)
    session(NEW, "---\ndate: 2026-12-21\nanswered:\n  Q4: a\n---\n\n# The old bank\n", previous=OLD)
    second = put_on_page(left_open(OLD, no_runs)).parents[1]
    third = session(NEXT, previous=NEW)
    put_on_page(left_open(NEW, no_runs))
    held = {tag: Path(at).parent.name for at, tag in re.findall(r'href="file://([^"#]+)#\w+" data-handle="(\w+)"', rails(first))}
    assert held == {"Q3": NEXT, "Q4": NEW, "A1": NEXT, "A2": NEXT}, "the second context answered Q4"
    assert (waiting(first), waiting(second), waiting(third)) == ([], [], ["Q3", "A1", "A2"])
    (first / "previous").write_text(f"{NEXT}\n")
    (first / "turns" / "00.md").write_text("---\ndate: 2026-12-22\n---\n\n# Carried over\n\n## Questions\n\n- [Q9] **And then?**\n  - (a) this\n  - (b) that\n")
    assert waiting(first) == ["Q9"], "a session resumed on the handoff of a later one is no loop"


def test_a_page_names_each_page_before_it_that_held_what_it_took_over(session: Session) -> None:
    session(OLD, ASKED)
    second = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    (second / "turns" / "01.md").write_text(ASKED_LATER)
    third = session(NEXT, previous=NEW)
    put_on_page(left_open(NEW, no_runs))
    named = {before: json.loads(html.unescape(handles)) for before, handles in re.findall(r'data-from="([^"]+)" data-handles="([^"]+)"', rails(third))}
    assert {before: sorted(handles) for before, handles in named.items()} == {
        NEW: ["A1", "A2", "Q3", "Q4", "Q5"], OLD: ["A1", "A2", "Q3", "Q4"]}, "Q5 was first asked in the second"


def test_a_second_session_on_the_same_handoff_gets_what_no_page_holds_yet(session: Session) -> None:
    before = session(OLD, ASKED, plan=PLAN)
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    (before / "turns" / "02.md").write_text(ASKED_LATER)
    third = session(NEXT, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    assert (waiting(before), waiting(new), waiting(third)) == ([], ["Q3", "Q4", "A1", "A2"], ["Q5"])
    assert not left_open(OLD, no_runs)


def test_a_plan_written_after_the_handoff_was_picked_up_is_the_sessions_own_again(session: Session) -> None:
    before = session(OLD, ASKED, plan=PLAN)
    session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    (before / "plan").write_text("doing Look at it once more\n")
    assert "Look at it once more" in rails(before) and "plan step" not in rails(before)


def test_a_page_whose_own_questions_have_the_same_tags_is_left_as_it_is(session: Session) -> None:
    """Its Q3 would be two questions."""
    session(OLD, ASKED, plan=PLAN)
    new = session(NEW, ASKED, previous=OLD)
    left = left_open(OLD, no_runs)
    assert put_on_page(left) is None
    assert [p.name for p in (new / "turns").iterdir()] == ["01.md"] and not (new / "plan").exists()
    assert "- Q3 **Which bank first?**" in (printed := said(left, "")) and "does not hold them" in printed


def test_the_plan_the_new_page_has_already_stands_before_what_is_carried(session: Session) -> None:
    """The page before may hold a plan and no record yet."""
    session(OLD, plan="next Map its columns\n", said=(prompt("2026-12-20T09:30:00+00:00", "go"),))
    new = session(NEW, previous=OLD, plan="doing Read the handoff")
    put_on_page(left_open(OLD, no_runs))
    assert [s.text for s in page_of(new).plan] == ["Read the handoff", "Map its columns"]


def test_a_page_that_continues_another_session_is_left_as_it_is(session: Session) -> None:
    session(OLD, ASKED, plan=PLAN)
    new = session(NEW, previous=NEXT)
    assert put_on_page(left_open(OLD, no_runs)) is None
    assert list((new / "turns").iterdir()) == [] and not (new / "plan").exists()


def test_numbers_and_tags_run_on_from_the_contexts_before(session: Session) -> None:
    session(OLD, ASKED, ASKED_LATER)
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_runs))
    said = session_page.where_next(new)
    assert "/turns/03.md" in said and "next question: Q6 · next to-do: A3 · 0 written" in said
    last = session(NEXT, previous=NEW)
    (new / "turns" / "03.md").write_text("---\ndate: 2026-12-22\nanswered:\n  Q5: a\n---\n\n# Third\n\n## To do\n\n- [A3] **Pay the bank**\n")
    assert "next question: Q6 · next to-do: A4" in session_page.where_next(last), "over a context that asked nothing itself"
    assert "/turns/04.md" in session_page.where_next(last)


def test_a_tag_of_an_earlier_context_is_no_new_questions_even_once_settled(session: Session) -> None:
    session(OLD, ASKED, "---\ndate: 2026-12-21\nanswered:\n  Q3: a\n---\n\n# Settled\n")
    new = session(NEW, previous=OLD)

    def asks(tag: str) -> None:
        (new / "turns" / "03.md").write_text(f"---\ndate: 2026-12-22\n---\n\n# Third\n\n## Questions\n\n- [{tag}] **Which file?**\n  - (a) one\n  - (b) two\n")
        page = page_of(new)
        session_page.check_written(page, {new / "turns" / "03.md"}, page.turns[-1])

    with pytest.raises(session_page.RecordError, match="Q3 is a question of an earlier context of this session; the next free tag is Q5"):
        asks("Q3")
    asks("Q5")


def test_a_second_handoff_of_the_same_session_brings_nothing_twice(session: Session) -> None:
    session(OLD, ASKED, plan=PLAN)
    new = session(NEW, previous=OLD)
    left = left_open(OLD, no_runs)
    assert put_on_page(left) == put_on_page(left)
    assert [s.text for s in page_of(new).plan] == ["Map its columns", "Import the statements"]


def test_a_session_that_left_nothing_open_gives_nothing(session: Session) -> None:
    session(OLD, "---\ndate: 2026-12-20\n---\n\n# All done\n", plan="done  Pick a parser\n")
    new = session(NEW, previous=OLD)
    left = left_open(OLD, no_runs)
    assert (put_on_page(left), said(left, "")) == (None, "")
    assert list((new / "turns").iterdir()) == []


# ---- what still runs ---------------------------------------------------------------


def job(home: Path, name: str, session: str, ended: bool = False, day: int = 20) -> None:
    directory = home.parent / "jobs" / name
    directory.mkdir(parents=True)
    (directory / "meta").write_text(f"pid=1\nstarted=2026-12-{day}T08:00:00+00:00\nsession={session}\nagent=x\ncmd=make {name}\nsession={OLD}\n")
    if ended:
        (directory / "status").write_text("exit=0\n")


def answers(command: str, *args: str) -> str:
    """What `job log` prints of a job, of which `died` lost its runner, and `dispatch ps` of sessions with no run."""
    if command == "dispatch":
        return "HOST\tBASE\tTICKET\tLAST\tAT\n"
    assert (command, args[0]) == ("job", "log") and args[1] != "theirs", "a job of another session's is not asked about"
    return f"{args[1]} {'gone' if args[1] == 'died' else 'running'}  make {args[1]}\n-- log, last 0 of 1 lines\n"


def test_the_jobs_of_the_session_and_of_those_before_it_that_still_run_are_named(session: Session, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import base_harness

    monkeypatch.setenv("XDG_STATE_HOME", str(home.parent / "state"))
    lasting = "y6m6w6kymk7k779w"
    base_harness.lead(NEW, lasting)
    session(OLD, ASKED)
    session(NEW, "---\ndate: 2026-12-21\n---\n\n# On\n", previous=OLD)
    for name, starter in {"build": NEW, "died": NEW, "earlier": OLD, "lasting": lasting, "theirs": NEXT}.items():
        job(home, name, starter, day=19 if name == "earlier" else 20)
    job(home, "over", NEW, ended=True)
    (home.parent / "jobs" / ".outputs").mkdir()
    third = session(NEXT, previous=NEW)
    left = left_open(NEW, answers)
    assert left.running == (
        "job `build` since 2026-12-20T08:00:00+00:00: `make build`",
        "job `earlier` since 2026-12-19T08:00:00+00:00: `make earlier`",
        "job `lasting` since 2026-12-20T08:00:00+00:00: `make lasting`",
    )
    put_on_page(left)
    assert page_of(third).turns[0].lead.splitlines() == [f"- Still running: {line}" for line in left.running]


def test_a_job_of_a_session_with_no_page_is_named_and_shown_as_well(session: Session, home: Path) -> None:
    before = session(OLD, said=(prompt("2026-12-20T09:30:00+00:00", "go"),))
    (before / "index.html").unlink()
    job(home, "build", OLD)
    new = session(NEW, previous=OLD)
    left = left_open(OLD, lambda *command: answers(*command).replace("make build", "make " + "x" * 200))
    [line] = left.running
    assert line.endswith("x…`") and len(line) < 200, "a long command is cut"
    assert put_on_page(left) and line in page_of(new).turns[0].lead
    assert line in (printed := said(left, "")) and "ask again" not in printed and "page they stood on" not in printed


def test_the_workers_no_context_saw_end_are_named_with_what_is_known_of_them_here(session: Session) -> None:
    session(OLD, ASKED)
    session(NEW, "---\ndate: 2026-12-21\n---\n\n# On\n", previous=OLD)
    register = {("dispatch", "ps", "--session", NEW, OLD): "HOST\tBASE\tTICKET\tLAST\tAT\n" + "".join(
        f"agent@pc\tmaster\t{slug}\t{last}\t2026-12-20T0{hour}:00:00+00:00\n"
        for slug, last, hour in [("map-columns", "waited", 9), ("second-bank", "ended", 8), ("csv-import", "started", 7)])}
    left = left_open(NEW, lambda *command: register[command])
    assert left.running == ("worker `map-columns` on agent@pc, cut from master: last waited on 2026-12-20T09:00:00+00:00, its end not seen from here",
                            "worker `csv-import` on agent@pc, cut from master: started 2026-12-20T07:00:00+00:00, its end not seen from here")


def test_a_command_that_does_not_answer_in_time_is_said_and_holds_up_nothing_else(session: Session, home: Path) -> None:
    def silent(*command: str) -> str:
        both.wait()
        raise subprocess.TimeoutExpired(command, 5)

    session(OLD, ASKED)
    job(home, "build", OLD)
    new = session(NEW, previous=OLD)
    both = threading.Barrier(2, timeout=120)  # which neither passes unless they are asked at once
    left = left_open(OLD, silent)
    assert left.unknown == ("whether job `build` still runs: `job` gave no answer (TimeoutExpired)",
                            "which workers still run: `dispatch ps --session` gave no answer (TimeoutExpired)")
    put_on_page(left)
    assert waiting(new) == ["Q3", "Q4", "A1", "A2"]
    assert all(line in said(left, "") for line in left.unknown)


# ---- as pickup.py says it ----------------------------------------------------------


def test_a_preview_prints_what_a_pickup_would_and_changes_nothing(session: Session, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    session(OLD, ASKED)
    new = session(NEW, previous=OLD)
    done = in_process(lambda: pickup.preview(OLD, no_runs))
    assert done.returncode == 0 and "- Q3 **Which bank first?**" in done.stdout
    assert list((new / "turns").iterdir()) == [] and not (new / "plan").exists()


@pytest.mark.parametrize("before, why", [(NEW, "left nothing open"), (NEXT, "no page of session")], ids=["nothing left open", "no page here"])
def test_a_preview_with_nothing_left_open_says_why(session: Session, in_process: Callable[..., subprocess.CompletedProcess], before: str, why: str) -> None:
    session(NEW, "---\ndate: 2026-12-20\n---\n\n# All done\n")
    done = in_process(lambda: pickup.preview(before, no_runs))
    assert done.returncode == 0 and "Left open" not in done.stdout and why in done.stderr


def test_a_context_cleared_with_no_handoff_is_gone_on_from(session: Session, home: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(home.parent / "lamp")
    before = session(OLD, ASKED)
    (before / "session.md").write_text("# The ledger\n")
    new = session(NEW)
    rendered: list[Path] = []
    pickup.go_on_after(OLD, lambda *directories: rendered.extend(directories), no_runs)
    assert "- A1 **Ask the bank for its statements**" in capsys.readouterr().out and waiting(new) == ["Q3", "Q4", "A1", "A2"]
    assert [(new / name).read_text() for name in ("previous", "session.md")] == [f"{OLD}\n", "# The ledger\n"] and not (new / "handoff.md").exists()
    assert rendered == [new, before]


def test_what_is_taken_over_twice_keeps_when_it_was_first_asked(session: Session) -> None:
    asked = session(OLD, ASKED, ASKED_LATER) / "turns"
    os.utime(asked / "01.md", (1000, 1000))
    os.utime(asked / "02.md", (2000, 2000))
    for id, previous in ((NEW, OLD), (NEXT, NEW)):
        put = session(id, previous=previous)
        put_on_page(left_open(previous, no_runs))
    assert {handle: at.timestamp() for handle, at in page_of(put).turns[0].since.items()} == {"Q3": 1000, "Q4": 1000, "A1": 1000, "A2": 1000, "Q5": 2000}


def test_a_session_told_to_go_on_after_itself_is_brought_nothing(
        session: Session, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    session(NEW, ASKED)
    assert in_process(pickup.main, "--after", NEW).stdout == f"The context before, {NEW}, left nothing open.\n"


def test_a_page_before_that_does_not_parse_holds_no_handoff_up(
        session: Session, in_process: Callable[..., subprocess.CompletedProcess], capsys: pytest.CaptureFixture[str]) -> None:
    (session(OLD, ASKED) / "session.md").write_text("# The ledger\n\n## No such section\n")
    session(NEW, previous=OLD)
    assert pickup.brings(OLD, no_runs) == ""
    assert "left open: not known" in capsys.readouterr().err
    assert "does not parse" in in_process(lambda: pickup.preview(OLD, no_runs)).stderr


def test_a_fork_brings_nothing(session: Session) -> None:
    """Its side-quest is out of the scope of what that page holds."""
    session(OLD, ASKED)
    session(NEW)
    assert pickup.brings(pickup.continues(f"---\nsession: {OLD}\npurpose: fork\n---\n\n# Aside\n"), no_runs) == ""


def test_a_command_with_neither_a_handoff_nor_a_session_to_preview_is_refused(in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    done = in_process(pickup.main)
    assert done.returncode == 1 and "takes a handoff, or --preview or --after" in done.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
