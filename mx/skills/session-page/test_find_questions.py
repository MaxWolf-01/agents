"""The finder of the user's questions. The seam is `find_questions.main` as the Stop hook starts it, on a session's
directory and its transcript, with the model stood in for by what it answers to a turn's words; the oracle is what the
ticket the-session-page-keeps-his-questions-and-sorts-its-artefacts decides, read back through `questions.asked_in`.
Run: pytest test_find_questions.py"""

import json
import re
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import find_questions
import model_call
from questions import QUESTIONS_FOUND, Asked, asked_in, read
from session_page import PAGE, PREVIOUS, account, pages_directory

FIRST, SECOND = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000"
BEGAN = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)


class Context:
    """A session's directory and transcript, a turn at a time: what the user said and the lines of the record that came of it."""

    def __init__(self, session: str, day: int = 0, before: str = ""):
        self.directory = pages_directory(account(), session)
        self.transcript = account() / "projects" / "-home-u-garden" / f"{session}.jsonl"
        self.at, self.count = BEGAN + timedelta(days=day), 0
        (self.directory / "turns").mkdir(parents=True)
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        self.transcript.write_text("")
        if before:
            (self.directory / PREVIOUS).write_text(before)

    def turn(self, said: str, *lines: str) -> None:
        self.count += 1
        self.at += timedelta(minutes=10)
        ended = self.at + timedelta(minutes=5)
        if said:
            with self.transcript.open("a") as f:
                f.write(json.dumps({"type": "user", "uuid": str(self.count), "timestamp": self.at.isoformat(), "message": {"role": "user", "content": said}}) + "\n")
        (self.directory / "turns" / f"{self.count:02d}.md").write_text(
            f"---\ndate: {ended:%Y-%m-%d}\nwritten: {ended.isoformat()}\n---\n\n# Turn {self.count}\n\n## Details\n\n" + "\n".join(lines) + "\n")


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
    return {q.title: (q.answer, q.answered.turn if q.answered else "") for q in asked_in([c.directory for c in contexts])}


def test_a_question_is_kept_with_the_lines_that_answer_it_and_the_turn_it_was_asked_in(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "I looked.", "- [Q1] The bearing is worn.", "Nothing else.")
    find(here, asks("Why is the pump loud?", "bearing"))
    [q] = asked_in([here.directory])
    assert (q.title, q.words, q.answer, q.place.turn, q.answered) == ("Why is the pump loud?", "why is the pump loud?", "- Q1 The bearing is worn.", "t01", q.place)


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
    assert "Why is the lamp dim?" not in told(here) and read(here.directory).failed["t02"]["times"] == 1
    here.turn("and the heater?", "It is off.")
    find(here, asks("Why is the lamp dim?", "dimmer"), asks("Is the heater on?", "off"))
    assert told(here).keys() == {"Why is the pump loud?", "Why is the lamp dim?", "Is the heater on?"}
    assert read(here.directory).failed == {}


def test_a_missing_answer_holds_later_turns_back_until_it_failed_three_times(find: Callable) -> None:
    """What came after waits its turn, since the finder tells a later turn which questions are open; it does not wait for ever."""
    here, gone = Context(FIRST), RuntimeError("the questions's model ran past 120s")
    here.turn("why is the pump loud?", "The bearing is worn.")
    here.turn("why is the lamp dim?", "Its dimmer is low.")
    find(here, gone)
    find(here, gone)
    assert told(here) == {} and "ran past 120s" in read(here.directory).failed["t01"]["why"]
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
    asked, answers, calls = threading.Event(), threading.Event(), []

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
    second.start()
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
    answered: Asked = asked_in([before.directory, here.directory])[0]
    assert (answered.place.context, answered.answered.context) == (before.directory, here.directory)
    assert told(before)["Why is the pump loud?"] == ("", ""), "each context keeps what its own turns hold"


def test_a_turn_that_ends_while_the_finder_runs_is_left_to_the_run_its_end_starts(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "The bearing is worn.")
    here.at = datetime.now(UTC) + timedelta(minutes=1)
    here.turn("why is the lamp dim?", "half a rec")
    find(here, asks("Why is the pump loud?", "bearing"))
    assert "t02" not in read(here.directory).turns


def test_a_file_cut_short_is_found_anew(find: Callable) -> None:
    here = Context(FIRST)
    here.turn("why is the pump loud?", "The bearing is worn.")
    (here.directory / QUESTIONS_FOUND).write_text('{"turns": {"t01": {"a')
    find(here, asks("Why is the pump loud?", "bearing"))
    assert told(here).keys() == {"Why is the pump loud?"}
