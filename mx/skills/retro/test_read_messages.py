"""Checks for how models sort max's messages of a month (retro-reads-how-max-prompts), at the seam `read_messages.Reading`,
whose model and pauses are handed in. The oracles are the ticket's: a reading saves as it goes, tells a failed call from
an unread message, and leaves a message that is no case out of every group.
Run: make test, or pytest on this file with tyro, pyyaml and markdown-it-py[linkify].
"""

import json
import os
import re
import runpy
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

import prompting
import read_messages as rm
from retro_checks import eventually

SID = "95b46b42-1111-2222-3333-444455556666"


def message(n: int, text: str = "") -> dict:
    return {"at": f"2026-12-{10 + n // 50}T09:{n % 50:02d}:00Z", "session": SID, "text": text or f"message {n}", "before": f"{n} " + "b" * 300, "after": ""}


@pytest.fixture
def run(tmp_path: Path) -> Path:
    (tmp_path / "prompting").mkdir()
    (tmp_path / prompting.ANSWERS).write_text("[]\n")
    holds(tmp_path, [message(n) for n in range(40)])
    return tmp_path


def holds(run: Path, said: list[dict]) -> None:
    (run / prompting.MESSAGES).write_text("".join(json.dumps(m) + "\n" for m in said))


def sort_of(text: str) -> dict:
    """How the stand-in sorts a message: annoyed, and steering, where it says so."""
    return {"does": ["corrects"], "level": "detail", "mood": "annoyed" if "bad" in text else "neutral",
            "steer": "better" if "steer" in text else "none", "again": False}


def model(step: rm.Step, prompt: str) -> str:
    """A model that answers every step as asked, in a sentence or two around its JSON."""
    asked = re.split(r"^### \d+\n", prompt, flags=re.M)[1:]
    if step.field == "sorted":
        ids = [int(i) for i in re.findall(r"^\[(\d+)\]", prompt, re.M)]
        got: list = [{"groups": [{"name": "it was bad", "ids": ids[1:], "best": ids[-1]}], "no_case": ids[:1]}]
    else:
        got = {"m": [{"n": n, **sort_of(one)} for n, one in enumerate(asked, 1)], "guess": ["Make it round."] * len(asked), "v": ["no"] * len(asked)}[step.field]
    return f"Here it is.\n{json.dumps({step.field: got})}\nDone."


def reading(run: Path, ask: rm.Ask = model, sleep: Callable[[float], None] = lambda s: pytest.fail("waited")) -> rm.Reading:
    return rm.Reading(run / prompting.READINGS, ask, sleep)


def test_every_message_is_read_a_sample_twice_and_one_that_is_no_case_is_counted_in_no_group(
        run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rm, "SAMPLE", 30)
    holds(run, [message(n, f"steer {n}" if n < 20 else f"bad {n}") for n in range(40)])
    assert rm.write(run, reading(run)) == "read 40 messages, 0 left unread"
    drawn = json.loads((run / prompting.CHARTS).read_text())
    assert drawn["agree"] == {"of": 30, "mood": 100, "does": 100, "steer": 100, "level": 100}
    assert drawn["groups"]["annoyed"][0]["n"] == 19 and set(drawn["groups"]) == {"annoyed"}
    assert drawn["guessed"][0]["n"] == sum(m["text"].startswith("steer") for m in rm.sampled([message(n, f"steer {n}" if n < 20 else f"bad {n}") for n in range(40)]))
    assert "it was bad, 19 messages" in (run / prompting.FOR_SYNTHESIS).read_text()


def test_a_line_that_dies_costs_no_reading_and_no_message_is_asked_about_twice(run: Path) -> None:
    """max's first run lost its line and ended with 240 of 1,739 messages as if it were done."""
    asked: list[str] = []
    waited: list[float] = []

    def ask(step: rm.Step, prompt: str) -> str | None:
        if len(asked) >= 2 and len(waited) < 3:
            return None
        asked.append(step.key(prompt))
        return model(step, prompt)

    got = reading(run, ask, waited.append).answers(rm.SORT, [rm.shown(message(n)) for n in range(40)])
    assert all(got) and len(asked) == 3 == len(set(asked)), "three batches, the third after the line came back"
    assert waited == [60, 120, 300]
    with (run / prompting.READINGS).open("a") as kept:
        kept.write('{"key": "cut o')  # a run killed while it wrote
    assert reading(run, lambda *_: pytest.fail("asked")).answers(rm.SORT, [rm.shown(message(n)) for n in range(40)]) == got


def test_a_line_that_stays_dead_ends_the_reading_and_says_how_much_is_left(run: Path) -> None:
    calls, waited = [], []
    with pytest.raises(rm.Dead, match="no answer for 4 hours; 400 of 400 left"):
        reading(run, lambda *_: calls.append(1), waited.append).answers(rm.SORT, [str(n) for n in range(400)])
    assert sum(waited) >= rm.GIVE_UP
    assert len(calls) < 2 * rm.BESIDE * (len(waited) + 1), "it stops asking a dead line instead of asking for every batch"


@pytest.mark.parametrize("answer", ["no JSON", '{"m": 3}', '{"other": []}', '{"m": [{"does": ["asks"]}]}', '{"m": [{"n": 1, "does": [["asks"]]}]}'])
def test_a_message_whose_answers_cannot_be_used_is_unread_after_three_and_too_many_fail_the_reading(run: Path, answer: str) -> None:
    calls = []
    with pytest.raises(SystemExit) as ended:
        reading(run, lambda *_: calls.append(1) or answer).answers(rm.SORT, ["one", "two"])
    assert str(ended.value.code) == "2 of 2 stayed unread after 3 answers each" and len(calls) == 3


def test_a_few_unread_messages_are_said_on_the_page_and_the_rest_are_kept(run: Path) -> None:
    def ask(step: rm.Step, prompt: str) -> str:
        return model(step, prompt).replace('"does": ["corrects"]', '"does": ["sings"]', 1) if "message 7\n" in prompt and prompt.index("MAX:") == prompt.index("MAX: message 7\n") else model(step, prompt)
    holds(run, [message(7), *(message(n) for n in range(8, 48))])
    assert rm.write(run, reading(run, ask)) == "read 40 messages, 1 left unread"


@pytest.mark.parametrize(("got", "right"), [
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 1}], "no_case": [2]}, True),
    ({"groups": [], "no_case": [0, 1, 2]}, True),
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 2}], "no_case": [2]}, False),
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 1}], "no_case": [1, 2]}, False),
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 1}], "no_case": []}, False),
    ({"groups": [{"name": "a", "ids": [0, 1, 2, 3], "best": 1}], "no_case": []}, False),
    ({"groups": [{"name": " ", "ids": [0, 1, 2], "best": 1}], "no_case": []}, False),
    ({"groups": [{"name": "This is what you heard", "ids": [0, 1, 2], "best": 1}], "no_case": []}, True),
    *(({"groups": [{"name": name, "ids": [0, 1, 2], "best": 1}], "no_case": []}, False) for name in ("A file on his laptop", "It misread him", "What he saw", "His plans")),
    (None, False)])
def test_a_grouping_has_each_message_in_one_place_and_names_that_speak_to_him(got: object, right: bool) -> None:
    assert rm.groups_right(got, 3) == right


@pytest.mark.parametrize(("status", "answer"), [(0, "{}"), (1, None)])
def test_a_model_run_that_failed_is_no_answer(monkeypatch: pytest.MonkeyPatch, status: int, answer: str | None) -> None:
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: SimpleNamespace(communicate=lambda prompt: ("{}", None), returncode=status))
    assert rm.ask_model(rm.SORT, "prompt") == answer


def test_the_command_reads_nothing_where_he_wrote_nothing_and_a_dead_line_is_its_exit(
        run: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    holds(run, [])
    monkeypatch.setattr(sys, "argv", ["read_messages.py", str(run)])
    runpy.run_path(rm.__file__, run_name="__main__")
    assert capsys.readouterr().out == "read 0 messages, 0 left unread\n" and (run / prompting.FOR_SYNTHESIS).is_file()

    def dead(*_: object) -> str:
        raise rm.Dead("no answer for 4 hours")
    monkeypatch.setattr(rm, "write", dead)
    with pytest.raises(SystemExit) as ended:
        rm.main()
    assert ended.value.code == "no answer for 4 hours"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_command_has_the_models_sort_and_writes_the_part(run: Path, stub: Path) -> None:
    """The stand-in `claude` of a whole retro sorts every message alike."""
    done = subprocess.run([rm.__file__, str(run)], capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout) == (0, "read 40 messages, 0 left unread\n"), done.stderr
    assert json.loads((run / prompting.CHARTS).read_text())["does"][0]["n"] == 40


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_reading_that_is_stopped_ends_its_model_runs(run: Path, stub: Path) -> None:
    (stub / "bin/claude").write_text('#!/usr/bin/env bash\necho $$ >> "$STUB_LOG/pids"\nexec sleep 300\n')
    script = subprocess.Popen([rm.__file__, str(run)], start_new_session=True)
    pids: list[int] = []
    try:
        assert eventually(lambda: (stub / "pids").exists() and len((stub / "pids").read_text().split()) >= 3), "its model runs started"
        script.terminate()
        script.wait(30)
        pids = [int(p) for p in (stub / "pids").read_text().split()]
        assert eventually(lambda: not any(Path(f"/proc/{p}").exists() for p in pids)), "each model run ended with it"
    finally:
        script.kill()
        for pid in (p for p in pids if Path(f"/proc/{p}").exists()):
            os.kill(pid, signal.SIGKILL)
