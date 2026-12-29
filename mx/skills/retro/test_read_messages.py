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


def model(step: rm.Step, prompt: str, because: str = "first") -> str:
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
    monkeypatch.setattr(rm, "SAMPLE", 40)
    said = [message(n, f"steer {n}" if n < 20 else f"bad {n}") for n in range(40)]
    said[0]["before"] = "Done."  # nothing to guess from
    holds(run, said)
    assert rm.write(run, reading(run)) == "read 40 messages, 0 left unread"
    drawn = json.loads((run / prompting.CHARTS).read_text())
    assert drawn["agree"] == {"of": 40, "mood": 100, "does": 100, "steer": 100, "level": 100}
    assert drawn["groups"]["annoyed"][0]["n"] == 19 and set(drawn["groups"]) == {"annoyed"}
    assert drawn["guessed"][0]["n"] == 19
    assert "it was bad, 19 messages" in (run / prompting.FOR_SYNTHESIS).read_text()


def test_a_line_that_dies_costs_no_reading_and_no_message_is_asked_about_twice(run: Path) -> None:
    """max's first run lost its line and ended with 240 of 1,739 messages as if it were done."""
    asked: list[str] = []
    waited: list[float] = []
    reasons: list[str] = []
    last = rm.shown(message(39))  # in the third batch, whichever of the three asks first

    def ask(step: rm.Step, prompt: str, because: str) -> str | None:
        if last in prompt:
            reasons.append(because)
            if len(waited) < 3:
                return None
        asked.append(step.key(prompt))
        return model(step, prompt)

    got = reading(run, ask, waited.append).answers(rm.SORT, [rm.shown(message(n)) for n in range(40)])
    assert all(got) and len(asked) == 3 == len(set(asked)), "three batches, the third after the line came back"
    assert waited == [60, 120, 300]
    assert reasons == ["first", *["cut-off"] * 4], "a batch asked for again says the call before brought no answer"
    with (run / prompting.READINGS).open("a") as kept:
        kept.write('{"key": "cut o')  # a run killed while it wrote
    more = [rm.shown(message(n)) for n in range(41)]
    assert reading(run).answers(rm.SORT, more)[:40] == got
    assert reading(run, lambda *_: pytest.fail("asked")).answers(rm.SORT, more)[:40] == got, "what was kept after the cut line too"


def test_a_call_says_what_became_of_the_last_one_on_its_messages(run: Path) -> None:
    asked: dict[str, list[str]] = {}

    def ask(step: rm.Step, prompt: str, because: str) -> str | None:
        asked.setdefault(prompt, []).append(because)
        return ["no JSON", None, model(step, prompt)][len(asked[prompt]) - 1]

    reading(run, ask, lambda _: None).answers(rm.SORT, ["fine"])
    assert asked.popitem()[1] == ["first", "checks", "cut-off"]
    waited: list[float] = []

    def dead(step: rm.Step, prompt: str, because: str) -> str | None:
        asked.setdefault(prompt, []).append(because)
        return model(step, prompt) if waited else None

    many = [rm.shown(message(n)) for n in range(rm.SORT.batch * 4 * rm.BESIDE)]
    reading(run, dead, waited.append).answers(rm.SORT, many)
    assert {tuple(reasons) for reasons in asked.values()} == {("first", "cut-off"), ("first",)}, "a batch the dead line was not asked about is asked first"


def test_a_month_with_one_message_more_keeps_the_sample_but_for_one() -> None:
    said = [message(n) for n in range(300)]
    kept = [m for m in rm.sampled([*said, message(300)]) if m in rm.sampled(said)]
    assert len(rm.sampled(said)) == 150 and len(kept) >= 149


def test_an_answer_that_skips_and_reorders_messages_gives_each_its_own(run: Path) -> None:
    calls = []

    def ask(step: rm.Step, prompt: str, because: str) -> str:
        calls.append((prompt, because))
        got = json.loads(model(step, prompt).splitlines()[1])["m"]
        return json.dumps({"m": got[::-1][:-1] if len(calls) == 1 else got})

    got = reading(run, ask).answers(rm.SORT, ["fine", "bad", "fine too", "bad too", "well"])
    assert [one["mood"] for one in got] == ["neutral", "annoyed", "neutral", "annoyed", "neutral"]
    assert calls[0][1] == "first" and calls[1] == ("### 1\nfine", "checks"), "the one left out is asked about alone, for what the first answer lacked"


def test_a_group_named_as_if_he_were_not_reading_is_named_again(run: Path) -> None:
    names = iter(("A log on his laptop", "A log on your laptop"))
    ask = lambda step, prompt, because: json.dumps({"sorted": [{"groups": [{"name": next(names), "ids": [0], "best": 0}], "no_case": []}]})
    [got] = reading(run, ask).answers(rm.grouping("supplies", 1), ["[0] here is the log"])
    assert got["groups"][0]["name"] == "A log on your laptop"


def test_a_line_that_stays_dead_ends_the_reading_and_says_how_much_is_left(run: Path) -> None:
    calls, waited = [], []
    with pytest.raises(SystemExit, match="no answer for 4 hours; 400 of 400 left"):
        reading(run, lambda *_: calls.append(1), waited.append).answers(rm.SORT, [str(n) for n in range(400)])
    assert sum(waited) >= rm.GIVE_UP
    assert len(calls) < 2 * rm.BESIDE * (len(waited) + 1), "it stops asking a dead line instead of asking for every batch"


@pytest.mark.parametrize("answer", ["no JSON", '{"m": 3}', '{"other": []}', '{"m": [{"does": ["asks"]}]}', '{"m": [{"n": 1, "does": [["asks"]]}]}'])
def test_a_message_whose_answers_cannot_be_used_is_unread_after_three_and_too_many_fail_the_reading(run: Path, answer: str) -> None:
    calls = []
    with pytest.raises(SystemExit) as ended:
        reading(run, lambda *_: calls.append(1) or answer).answers(rm.SORT, ["one", "two"])
    assert str(ended.value.code) == "2 of 2 stayed unread after 3 answers each" and len(calls) == 3


@pytest.mark.parametrize(("mumbled", "passes"), [(2, True), (3, False)])
def test_a_few_messages_may_stay_unread_and_the_page_is_told_and_more_fail_the_reading(run: Path, mumbled: int, passes: bool) -> None:
    holds(run, [message(n, f"mumble {n}" if n < mumbled else "") for n in range(41)])

    def ask(step: rm.Step, prompt: str, because: str) -> str:
        got = json.loads(model(step, prompt).splitlines()[1])
        for one, text in zip(got["m"], re.split(r"^### \d+\n", prompt, flags=re.M)[1:]):
            one["does"] = ["sings"] if "mumble" in text else one["does"]
        return json.dumps(got)

    if passes:
        rm.write(run, reading(run, ask))
        drawn = json.loads((run / prompting.CHARTS).read_text())
        assert (drawn["messages"], drawn["unread"]) == (39, 2)
    else:
        with pytest.raises(SystemExit, match="3 of 41 stayed unread"):
            rm.write(run, reading(run, ask))


@pytest.mark.parametrize(("got", "right"), [
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 1}], "no_case": [2]}, True),
    ({"groups": [], "no_case": [0, 1, 2]}, True),
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 2}], "no_case": [2]}, False),
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 1}], "no_case": [1, 2]}, False),
    ({"groups": [{"name": "a", "ids": [0, 1], "best": 1}], "no_case": []}, False),
    ({"groups": [{"name": "a", "ids": [0, 1, 2, 3], "best": 1}], "no_case": []}, False),
    ({"groups": [{"name": " ", "ids": [0, 1, 2], "best": 1}], "no_case": []}, False),
    *(({"groups": [{"name": name, "ids": [0, 1, 2], "best": 1}], "no_case": []}, True)
      for name in ("This is what you heard", "Agents ignored rules you gave them", "Broke the user interface")),
    *(({"groups": [{"name": name, "ids": [0, 1, 2], "best": 1}], "no_case": []}, False) for name in ("A file on his laptop", "It misread him", "What he saw", "His plans", "What the user saw")),
    (None, False)])
def test_a_grouping_has_each_message_in_one_place_and_names_that_speak_to_him(got: object, right: bool) -> None:
    assert rm.groups_right(got, 3) == right


@pytest.mark.parametrize(("status", "answer"), [(0, "{}"), (1, None)])
def test_a_model_run_that_failed_is_no_answer_and_says_why(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], status: int, answer: str | None) -> None:
    ran = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: ran.append(command) or SimpleNamespace(communicate=lambda prompt: ("{}", "overloaded\n"), returncode=status))
    assert rm.ask_model(rm.SORT, "prompt", "checks") == answer
    assert "--kind understand --because checks" in " ".join(ran[0])
    assert capsys.readouterr().err == ("" if answer else "no answer: overloaded\n")


def test_the_command_reads_nothing_where_he_wrote_nothing(
        run: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    holds(run, [])
    monkeypatch.setattr(sys, "argv", ["read_messages.py", str(run)])
    runpy.run_path(rm.__file__, run_name="__main__")
    assert capsys.readouterr().out == "read 0 messages, 0 left unread\n" and (run / prompting.FOR_SYNTHESIS).is_file()


def test_the_command_ends_on_a_dead_line_and_draws_nothing(run: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["read_messages.py", str(run)])
    monkeypatch.setattr(rm, "GIVE_UP", 0)
    monkeypatch.setattr(subprocess, "Popen", lambda command, **_: SimpleNamespace(communicate=lambda prompt: ("", "no network"), returncode=1))
    with pytest.raises(SystemExit, match="40 of 40 left"):
        rm.main()
    assert not (run / prompting.CHARTS).exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_command_has_the_models_sort_and_writes_the_part(run: Path, stub: Path) -> None:
    """The stand-in `claude` of a whole retro sorts every message alike."""
    done = subprocess.run([rm.__file__, str(run)], capture_output=True, text=True, timeout=120)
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
