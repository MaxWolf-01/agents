"""The finder of the user's questions. The seam is `find_questions.main` as the Stop hook starts it, on a session's
directory and its transcript, with the model stood in for by what it answers to a turn's words; the oracle is what the
ticket the-session-page-keeps-his-questions-and-sorts-its-artefacts decides, read back through `questions.questions_of`.
Run: pytest test_find_questions.py"""

import fcntl
import json
import os
import re
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import find_questions
import model_call
import stop_hook
from questions import Asked, Behind, behind, questions_of, unread
from session_checks import Context, elements, text_of

FIRST, SECOND = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000"


def lines_with(prompt: str, words: str) -> list[list[int]]:
    """The range of the prompt's numbered line that holds `words`."""
    return [[int(n), int(n)] for n, line in re.findall(r"^(\d+): (.*)$", prompt, re.M) if words in line]


def asks(title: str, answer: str = "") -> Callable[[str], str]:
    """The model names one question, asked in the turn's own words, and the line that answers it."""
    def answered(prompt: str) -> str:
        said = re.search(r"<said>\n(.*?)\n</said>", prompt, re.S)[1]
        return json.dumps({"asked": [{"title": title, "words": said, "answer": lines_with(prompt, answer) if answer else []}], "answered": []})
    return answered


def settles(title: str, answer: str) -> Callable[[str], str]:
    """The model says the line with `answer` answers the open question of that title."""
    def answered(prompt: str) -> str:
        open_as = int(re.search(rf"^(\d+)\. {re.escape(title)}$", prompt, re.M)[1])
        return json.dumps({"asked": [], "answered": [{"open": open_as, "answer": lines_with(prompt, answer)}]})
    return answered


@pytest.fixture
def find(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """Run the finder on a context as its turn ends, the model answering each call by the next of `answers`: a text, what makes
    one of the prompt, or an error it raises. What it was asked, in order."""
    monkeypatch.delenv("MX_QUESTION_FINDER")

    def run(context: Context, *answers: str | Exception | Callable[[str], str]) -> list[str]:
        left, prompts = list(answers), []

        def stand_in(system: str, prompt: str, **how: object) -> str:
            assert how["site"] == "questions" and how["effort"] == "low"
            prompts.append(prompt)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer(prompt) if callable(answer) else answer

        monkeypatch.setattr(model_call, "answer", stand_in)
        monkeypatch.setattr(sys, "argv", ["find_questions.py", str(context.directory), str(context.transcript)])
        find_questions.main()
        assert not left, "every answer was asked for"
        return prompts
    return run


def told(*contexts: Context) -> dict[str, tuple[str, str]]:
    """Each question by its title: its answer, and the turn that gave it."""
    return {q.title: (q.answer, q.answered.turn if q.answered else "") for q in questions_of([c.directory for c in contexts])}


def test_a_question_is_kept_with_the_lines_that_answer_it_and_the_turn_it_was_asked_in(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "I looked.", "- [Q1] The bearing is worn.", "Nothing else.")
    page = here.render()
    find(here, asks("Why is the pump loud?", "bearing"))
    assert "Why is the pump loud?" in text_of(elements(page.read_text(), "asks")["asks"]), "on the page, with no turn ending"
    [q] = questions_of([here.directory])
    assert (q.title, q.words, q.answer, q.place.turn, q.answered) == ("Why is the pump loud?", "why is the pump loud?", "- Q1 The bearing is worn.", "t01", q.place)
    assert find(here) == [], "a turn read already is not read again"


def test_a_later_turn_answers_a_question_left_open_even_one_the_user_said_nothing_in(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "I will look into it.")
    find(here, asks("Why is the pump loud?"))
    assert told(here) == {"Why is the pump loud?": ("", "")}
    here.turn("", "The bearing is worn.")
    find(here, settles("Why is the pump loud?", "bearing"))
    assert told(here) == {"Why is the pump loud?": ("The bearing is worn.", "t02")}


def test_a_turn_with_no_words_of_the_users_and_nothing_open_costs_no_call(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("", "A job ended.")
    here.turn("Job pump ended with exit 0 after 3 s", "It did.")
    assert find(here) == []
    here.turn("thanks", "Welcome.")
    assert len(find(here, '{"asked": [], "answered": []}')) == 1, "a turn read already is not read again"


@pytest.mark.parametrize("wrong", [
    "I found no questions.", '{"asked": [{"title": "Why', '{"questions": []}', '{"asked": [{"title": "", "words": "why?"}]}', '{"asked": [{"title": "Why?", "words": "why?", "answer": [["a"]]}]}',
    '{"asked": "none"}', '{"asked": [], "answered": [{"answer": [[1, 2]]}]}'])
def test_a_malformed_answer_is_asked_for_again_and_the_next_turn_catches_up_what_stays_malformed(find: Callable, wrong: str) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "The bearing is worn.")
    find(here, wrong, asks("Why is the pump loud?", "bearing"))
    assert told(here) == {"Why is the pump loud?": ("The bearing is worn.", "t01")}
    here.turn("and the lamp, why is it dim?", "Its dimmer is low.")
    find(here, wrong, wrong)
    assert "Why is the lamp dim?" not in told(here) and [place.turn for place in behind([here.directory]).failed] == ["t02"]
    here.turn("and the heater?", "It is off.")
    find(here, asks("Why is the lamp dim?", "dimmer"), asks("Is the heater on?", "off"))
    assert told(here).keys() == {"Why is the pump loud?", "Why is the lamp dim?", "Is the heater on?"}
    assert behind([here.directory]) == Behind()


def test_a_missing_answer_holds_later_turns_back_until_it_failed_three_times(find: Callable) -> None:
    """What came after waits its turn, since the finder tells a later turn which questions are open; it does not wait for ever."""
    here, gone = Context(FIRST), RuntimeError("the questions's model ran past 120s")
    here.turn("why is the pump loud?", "The bearing is worn.")
    here.turn("why is the lamp dim?", "Its dimmer is low.")
    find(here, gone)
    find(here, gone)
    assert told(here) == {} and [place.turn for place in behind([here.directory]).failed] == ["t01"]
    find(here, gone, asks("Why is the lamp dim?", "dimmer"))
    assert told(here).keys() == {"Why is the lamp dim?"}
    find(here, asks("Why is the pump loud?", "bearing"))
    assert list(told(here)) == ["Why is the pump loud?", "Why is the lamp dim?"], "in the order asked, whenever each was found"


def test_a_finder_that_ended_before_it_wrote_leaves_its_turn_to_the_next(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "The bearing is worn.")
    with pytest.raises(KeyboardInterrupt):
        find(here, lambda prompt: (_ for _ in ()).throw(KeyboardInterrupt()))
    find(here, asks("Why is the pump loud?", "bearing"))
    assert told(here).keys() == {"Why is the pump loud?"}


def test_two_finders_at_once_read_each_turn_once_and_keep_what_both_found(find: Callable, monkeypatch: pytest.MonkeyPatch) -> None:
    """A slow answer on turn 1 is still awaited as turn 2 ends and starts a finder of its own."""
    here = Context(FIRST)
    here.turn("why is the pump loud?", "The bearing is worn.")
    asked, waits, answers, calls = threading.Event(), threading.Event(), threading.Event(), []

    def stand_in(system: str, prompt: str, **how: object) -> str:
        calls.append(prompt)
        if "pump" in prompt.partition("<said>")[2]:
            asked.set()
            assert answers.wait(20)
            return asks("Why is the pump loud?", "bearing")(prompt)
        return asks("Why is the lamp dim?", "dimmer")(prompt)

    monkeypatch.setattr(model_call, "answer", stand_in)
    monkeypatch.setattr(sys, "argv", ["find_questions.py", str(here.directory), str(here.transcript)])
    failures: list[BaseException] = []

    def finder() -> None:
        try:
            find_questions.main()
        except BaseException as e:
            failures.append(e)

    first, second = threading.Thread(target=finder), threading.Thread(target=finder)
    first.start()
    assert asked.wait(20)
    here.turn("why is the lamp dim?", "Its dimmer is low.")
    flock = fcntl.flock
    monkeypatch.setattr(find_questions.fcntl, "flock", lambda *how: (waits.set(), flock(*how)))
    second.start()
    assert waits.wait(20)
    answers.set()
    first.join(20)
    second.join(20)
    assert failures == [] and len(calls) == 2
    assert told(here).keys() == {"Why is the pump loud?", "Why is the lamp dim?"}


def test_a_session_picked_up_again_has_the_questions_of_the_contexts_before_it_found_and_answers_them(find: Callable) -> None:
    before = Context(FIRST)
    before.turn("why is the pump loud?", "I will look into it.")
    before.turn("why is the lamp dim?", "Its dimmer is low.")
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("go on", "The bearing is worn.")
    find(here, asks("Why is the pump loud?"), asks("Why is the lamp dim?", "dimmer"), settles("Why is the pump loud?", "bearing"))
    assert told(before, here) == {"Why is the pump loud?": ("The bearing is worn.", "t01"), "Why is the lamp dim?": ("Its dimmer is low.", "t02")}
    answered: Asked = questions_of([before.directory, here.directory])[0]
    assert (answered.place.context, answered.answered.context) == (before.directory, here.directory)
    assert told(before)["Why is the pump loud?"] == ("", ""), "each context keeps what its own turns hold"


def test_a_turn_that_ends_while_the_finder_runs_is_left_to_the_run_its_end_starts(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "The bearing is worn.")
    here.at = datetime.now(UTC) + timedelta(minutes=1)
    here.turn("why is the lamp dim?", "half a rec")
    find(here, asks("Why is the pump loud?", "bearing"))
    assert unread(here.directory) == ["t02"]


def test_an_answer_in_two_places_is_two_passages(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is it loud?", "The bearing is worn.", "So it hums.", "", "Lunch was good.", "", "It scrapes the housing.")
    find(here, lambda prompt: json.dumps({"asked": [{"title": "Why is it loud?", "words": "why is it loud?", "answer":
                                                    lines_with(prompt, "scrapes") + lines_with(prompt, "hums") + lines_with(prompt, "worn")}], "answered": []}))
    assert told(here) == {"Why is it loud?": ("The bearing is worn.\nSo it hums.\n\nIt scrapes the housing.", "t01")}


def test_a_context_before_whose_transcript_is_gone_says_so_and_holds_nothing_up(find: Callable) -> None:
    before = Context(FIRST)
    before.turn("why is it loud?", "x")
    before.transcript.unlink()
    here = Context(SECOND, day=1, before=FIRST)
    here.turn("who pays?", "The city pays.")
    find(here, asks("Who pays?", "city"))
    assert told(before, here) == {"Who pays?": ("The city pays.", "t01")}
    assert behind([before.directory, here.directory]) == Behind(lost=(before.directory,))


def test_a_record_half_written_as_the_finder_starts_counts_against_no_turn(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is it loud?", "The bearing is worn.")
    record = here.directory / "turns" / "02.md"
    record.write_text("---\ndate: ")
    assert find(here) == [] and behind([here.directory]).failed == ()
    record.unlink()
    find(here, asks("Why is it loud?", "worn"))
    assert told(here) == {"Why is it loud?": ("The bearing is worn.", "t01")}


def test_a_question_of_a_chat_turn_is_found_as_one_of_a_numbered_turn(find: Callable) -> None:
    here = Context(FIRST)
    chat = here.chat("why is it loud?", "The bearing is worn.")
    find(here, asks("Why is it loud?", "worn"))
    assert told(here) == {"Why is it loud?": ("The bearing is worn.", chat)}


def test_a_record_half_written_as_the_finder_ends_leaves_the_page_and_keeps_what_was_found(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is it loud?", "The bearing is worn.")
    page = here.render()
    was = page.read_text()

    def answered(prompt: str) -> str:
        (here.directory / "turns" / "02.md").write_text("---\ndate: ")
        return asks("Why is it loud?", "worn")(prompt)

    find(here, answered)
    assert page.read_text() == was and told(here) == {"Why is it loud?": ("The bearing is worn.", "t01")}


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_stop_hook_starts_it_in_a_process_of_its_own_and_its_call_leaves_no_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    here, where = Context(FIRST), tmp_path / "bin"
    here.turn("why is it loud?", "The bearing is worn.")
    where.mkdir()
    found = {"asked": [{"title": "Why is it loud?", "words": "why is it loud?", "answer": [[1, 9]]}], "answered": []}
    (where / "answer").write_text(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": json.dumps(found), "total_cost_usd": 0.007}))
    (where / "claude").write_text(f"#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > {where}/argv\ncat > /dev/null\ncat {where}/answer\n")
    (where / "claude").chmod(0o755)
    monkeypatch.delenv("MX_QUESTION_FINDER")
    for name, value in {"PATH": f"{where}{os.pathsep}{os.environ['PATH']}", "MODEL_RUNS_LOG": str(where / "runs.jsonl"), "XDG_STATE_HOME": str(where / "state")}.items():
        monkeypatch.setenv(name, value)
    assert stop_hook.find_questions(here.directory, here.transcript).wait(timeout=120) == 0
    assert "Why is it loud?" in text_of(elements((here.directory / "index.html").read_text(), "asks")["asks"])
    [run] = [json.loads(line) for line in (where / "runs.jsonl").read_text().splitlines()]
    assert run["site"] == "questions" and "--no-session-persistence" in (where / "argv").read_text().splitlines()
