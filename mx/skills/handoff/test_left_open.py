# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Checks for `left_open.py`: what a session leaves the context that picks its handoff up. Run: uv run test_left_open.py

The seams are `answer_of`, `left_open` with `put_on_page` and `said`, and `pickup.py --preview` and `brings`, over session directories, transcripts and job state in a scratch
home, and the session page's own reader over what they leave.
What `job` answers is a stand-in in the shape it prints; the workers stand in a table `dispatch ps` itself draws.
The oracle is the first two criteria of the ticket a-pickup-brings-what-was-left-open, each expected value written out by hand.
"""

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import dispatch_table
import pickup
import session_page
from left_open import answer_of, left_open, put_on_page, said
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
PLAN = "done  Read the old ledger | landed 2026-12-19 10:00\n  next  Map its columns | waits Q3 | see show/banks.html\ndoing Import the statements\ndone  Pick a parser\n"


def prompt(at: str, text: str) -> dict:
    return {"type": "user", "timestamp": at, "uuid": at, "message": {"role": "user", "content": text}}


def shell(command: str) -> dict:
    return {"type": "assistant", "timestamp": "2026-12-20T08:30:00+00:00",
            "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": command}}]}}


def no_answer(*command: str) -> str:
    raise AssertionError(f"nothing here is to be asked of {command}")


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
    left = left_open(OLD, no_answer)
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
    put_on_page(left_open(OLD, no_answer))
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
    put_on_page(left_open(OLD, no_answer))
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
    printed = said(left := left_open(OLD, no_answer), "")
    assert "- Q15 **Which bank?** (ledger D1, ruled 2026-12-25: moved, unruled, to second-bank)" in printed
    assert "Which colour" not in printed and "Which parser" not in printed, "one nothing waits on, and one the user answered"
    assert put_on_page(left) and waiting(second) == ["Q15"]
    assert "ruled 2026-12-25: moved, unruled, to second-bank" in page_of(second).turns[0].questions[0].detail
    session(NEXT, previous=NEW)
    assert "- Q15 **Which bank?**" in said(left_open(NEW, no_answer), ""), "and on to the context after"
    session(OLD.replace("1", "4"), asked, plan="wait Map its columns | waits Q15\n")
    ticket = home.parent / "lamp" / "agent" / "tickets" / "ledger.md"
    ticket.write_text("---\nstatus: done\n---\n\n# Ledger\n\n## Brief\n\nx\n\n## Questions\n\n- [D1] **Which bank?**\n\n## Comments\n")
    assert "(ledger D1, its ticket done with it unruled)" in said(left_open(OLD.replace("1", "4"), no_answer), "")
    ticket.unlink()
    assert "(ledger D1, no longer in the tracker)" in said(left_open(OLD.replace("1", "4"), no_answer), "")


def test_a_page_kept_in_the_agent_repo_is_read_there(session: Session, home: Path) -> None:
    """Where a session that ended before mx kept the records outside the checkout left its page."""
    before = session(OLD, ASKED)
    (before / "agent-repo").unlink()
    (home.parent / "lamp" / "agent" / "sessions").mkdir()
    shutil.move(before, home.parent / "lamp" / "agent" / "sessions" / OLD)
    new = session(NEW, previous=OLD)
    put_on_page(left_open(OLD, no_answer))
    assert waiting(new) == ["Q3", "Q4", "A1", "A2"]


def test_the_first_message_of_the_new_session_stands_on_its_own_turn_and_answers_a_carried_question(session: Session) -> None:
    """The record of what was carried is no turn of the new session's, though it is written in its first one."""
    session(OLD, ASKED)
    new = session(NEW, previous=OLD, said=(prompt("2026-12-21T09:00:00+00:00", "carry on\nQ3: b"),))
    put_on_page(left_open(OLD, no_answer))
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
    put_on_page(left_open(OLD, no_answer))
    (second / "turns" / "01.md").write_text("---\ndate: 2026-12-21\nwritten: 2026-12-21T09:10:00+00:00\nanswered:\n  Q3: a\n---\n\n# The old bank\n\n"
                                            "## To do\n\n- [A3] **Send the letter**\n")
    third = session(NEXT, previous=NEW)
    put_on_page(left_open(NEW, no_answer))
    assert waiting(third) == ["Q4", "A1", "A2", "A3"]
    assert [s.text for s in page_of(third).plan] == ["Map its columns", "Import the statements"]


def test_a_page_whose_own_questions_have_the_same_tags_is_left_as_it_is(session: Session) -> None:
    """Its Q3 would be two questions."""
    session(OLD, ASKED, plan=PLAN)
    new = session(NEW, ASKED, previous=OLD)
    left = left_open(OLD, no_answer)
    assert put_on_page(left) is None
    assert [p.name for p in (new / "turns").iterdir()] == ["01.md"] and not (new / "plan").exists()
    assert "- Q3 **Which bank first?**" in (printed := said(left, "")) and "does not hold them" in printed


def test_the_plan_the_new_page_has_already_stands_before_what_is_carried(session: Session) -> None:
    """The page before may hold a plan and no record yet."""
    session(OLD, plan="next Map its columns\n", said=(prompt("2026-12-20T09:30:00+00:00", "go"),))
    new = session(NEW, previous=OLD, plan="doing Read the handoff")
    put_on_page(left_open(OLD, no_answer))
    assert [s.text for s in page_of(new).plan] == ["Read the handoff", "Map its columns"]


def test_a_page_that_continues_another_session_is_left_as_it_is(session: Session) -> None:
    session(OLD, ASKED, plan=PLAN)
    new = session(NEW, previous=NEXT)
    assert put_on_page(left_open(OLD, no_answer)) is None
    assert list((new / "turns").iterdir()) == [] and not (new / "plan").exists()


def test_a_second_handoff_of_the_same_session_brings_nothing_twice(session: Session) -> None:
    session(OLD, ASKED, plan=PLAN)
    new = session(NEW, previous=OLD)
    left = left_open(OLD, no_answer)
    assert put_on_page(left) == put_on_page(left)
    assert [s.text for s in page_of(new).plan] == ["Map its columns", "Import the statements"]


def test_a_session_that_left_nothing_open_gives_nothing(session: Session) -> None:
    session(OLD, "---\ndate: 2026-12-20\n---\n\n# All done\n", plan="done  Pick a parser\n", said=(shell("ls"),))
    new = session(NEW, previous=OLD)
    left = left_open(OLD, no_answer)
    assert (put_on_page(left), said(left, "")) == (None, "")
    assert list((new / "turns").iterdir()) == []


# ---- what still runs ---------------------------------------------------------------


def job(home: Path, name: str, session: str, ended: bool = False) -> None:
    directory = home.parent / "jobs" / name
    directory.mkdir(parents=True)
    (directory / "meta").write_text(f"pid=1\nsession={session}\nagent=x\ncmd=make {name}\nsession={OLD}\n")
    if ended:
        (directory / "status").write_text("exit=0\n")


def job_says(command: str, *args: str) -> str:
    if (command, *args) == ("job", "probe"):
        return ("build running  since 2026-12-20T08:00:00+00:00  log: 1\ndied gone  (runner died without a status line)\n"
                "earlier running  since 2026-12-19T08:00:00+00:00  log: -\ntheirs running  since 2026-12-20T08:00:00+00:00  log: -\n")
    assert (command, args[0]) == ("job", "log")
    return f"{args[1]} running  make {args[1]}\n-- log, last 0 of 1 lines\n"


def test_the_jobs_of_the_session_and_of_those_before_it_that_still_run_are_named(session: Session, home: Path) -> None:
    session(OLD, ASKED)
    session(NEW, "---\ndate: 2026-12-21\n---\n\n# On\n", previous=OLD)
    for name, starter in {"build": NEW, "died": NEW, "earlier": OLD, "theirs": NEXT}.items():
        job(home, name, starter)
    job(home, "over", NEW, ended=True)
    third = session(NEXT, previous=NEW)
    left = left_open(NEW, job_says)
    assert left.running == ("job `build` since 2026-12-20T08:00:00+00:00: `make build`", "job `earlier` since 2026-12-19T08:00:00+00:00: `make earlier`")
    put_on_page(left)
    assert page_of(third).turns[0].lead.splitlines() == [f"- Still running: {line}" for line in left.running]


def test_a_job_of_a_session_with_no_page_is_named_and_shown_as_well(session: Session, home: Path) -> None:
    before = session(OLD, said=(prompt("2026-12-20T09:30:00+00:00", "go"),))
    (before / "index.html").unlink()
    job(home, "build", OLD)
    new = session(NEW, previous=OLD)
    left = left_open(OLD, lambda *command: job_says(*command).replace("make build", "make " + "x" * 200))
    [line] = left.running
    assert line.endswith("x…`") and len(line) < 200, "a long command is cut"
    assert put_on_page(left) and line in page_of(new).turns[0].lead
    assert line in (printed := said(left, "")) and "ask again" not in printed and "page they stood on" not in printed


def worker(slug: str, state: str, base: str = "lamp/master") -> str:
    return f"agent@pc\t{base}\t{slug}\t{state}\t120\t60\tdispatch-lamp-{slug}\ty\treading"


WORKERS = dispatch_table.table([worker("map-columns", "running"), worker("map", "running"), worker("second-bank", "exited"), worker("csv-import", "running"),
                                dispatch_table.unanswered("agent@xmg19", 255)], 0, False)


def test_the_workers_the_session_dispatched_that_still_run_are_named_and_so_is_a_host_that_did_not_say(session: Session) -> None:
    session(OLD, ASKED, said=(shell("for s in map-columns second-bank; do\n  dispatch ctl --account work spawn $s opus --effort high\ndone"),
                              shell("job run wait-csv -- dispatch wait csv-import --deadline 3600"), shell("tracker get map")))
    left = left_open(OLD, lambda *command: {("dispatch", "ps"): WORKERS}[command])
    assert sorted(left.running) == ["worker `csv-import` on agent@pc, cut from lamp/master", "worker `map-columns` on agent@pc, cut from lamp/master"]
    assert left.unknown == ("whether a worker runs on agent@xmg19, which did not answer",)


def test_a_failed_command_is_no_answer_unless_it_printed_one() -> None:
    """`dispatch ps` exits 1 beside its table where one host did not answer."""
    assert answer_of(subprocess.CompletedProcess(["dispatch", "ps"], 1, WORKERS)) == WORKERS
    assert answer_of(subprocess.CompletedProcess(["job", "probe"], 0, "")) == ""
    with pytest.raises(subprocess.CalledProcessError):
        answer_of(subprocess.CompletedProcess(["dispatch", "ps"], 1, ""))


def test_a_command_that_does_not_answer_in_time_is_said_and_holds_up_nothing_else(session: Session, home: Path) -> None:
    def silent(*command: str) -> str:
        raise subprocess.TimeoutExpired(command, 20)

    session(OLD, ASKED, said=(shell("dispatch ctl resume map-columns opus"),))
    job(home, "build", OLD)
    new = session(NEW, previous=OLD)
    left = left_open(OLD, silent)
    assert left.unknown == ("whether job `build` still runs: `job` gave no answer (TimeoutExpired)",
                            "which workers still run: `dispatch ps` gave no answer (TimeoutExpired)")
    put_on_page(left)
    assert waiting(new) == ["Q3", "Q4", "A1", "A2"]
    assert all(line in said(left, "") for line in left.unknown)


# ---- as pickup.py says it ----------------------------------------------------------


def test_a_preview_prints_what_a_pickup_would_and_changes_nothing(session: Session, in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    session(OLD, ASKED)
    new = session(NEW, previous=OLD)
    done = in_process(pickup.main, "--preview", OLD)
    assert done.returncode == 0 and "- Q3 **Which bank first?**" in done.stdout
    assert list((new / "turns").iterdir()) == [] and not (new / "plan").exists()


@pytest.mark.parametrize("before, why", [(NEW, "left nothing open"), (NEXT, "no page of session")], ids=["nothing left open", "no page here"])
def test_a_preview_with_nothing_to_print_says_why(session: Session, in_process: Callable[..., subprocess.CompletedProcess], before: str, why: str) -> None:
    session(NEW, "---\ndate: 2026-12-20\n---\n\n# All done\n")
    done = in_process(pickup.main, "--preview", before)
    assert (done.returncode, done.stdout) == (0, "") and why in done.stderr


def test_a_page_before_that_does_not_parse_holds_no_handoff_up(
        session: Session, in_process: Callable[..., subprocess.CompletedProcess], capsys: pytest.CaptureFixture[str]) -> None:
    (session(OLD, ASKED) / "session.md").write_text("# The ledger\n\n## No such section\n")
    session(NEW, previous=OLD)
    assert pickup.brings(f"---\nsession: {OLD}\npurpose: continuation\n---\n\n# Next\n") == ""
    assert "left open: not known" in capsys.readouterr().err
    assert "does not parse" in in_process(pickup.main, "--preview", OLD).stderr


def test_a_fork_brings_nothing(session: Session) -> None:
    """Its side-quest is out of the scope of what that page holds."""
    session(OLD, ASKED)
    session(NEW)
    assert pickup.brings(f"---\nsession: {OLD}\npurpose: fork\n---\n\n# Aside\n") == ""


def test_a_command_with_neither_a_handoff_nor_a_session_to_preview_is_refused(in_process: Callable[..., subprocess.CompletedProcess]) -> None:
    done = in_process(pickup.main)
    assert done.returncode == 1 and "takes a handoff, or --preview" in done.stderr


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
