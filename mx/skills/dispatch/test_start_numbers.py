"""What `start-numbers` answers for a number, by calls, and beside the one of an mx from before `unfinished`, which knows its file alone. That it
answers as the queue's simulation has it is held by tests/test_queue_cut_off.py. Run: pytest test_start_numbers.py"""

import os
import random
import subprocess
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "start-numbers"
BEFORE_UNFINISHED = "17e0a230"  # a commit whose start-numbers keeps a file alone
loader = SourceFileLoader("start_numbers", str(SCRIPT))
numbers = module_from_spec(spec_from_loader("start_numbers", loader))
loader.exec_module(numbers)
BY, NAME = "max@laptop", "dispatch-lamp-hub"
ME, GONE = str(os.getpid()), "4194305"  # above the kernel's highest pid


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("UNFINISHED_DIR", raising=False)
    return tmp_path


@pytest.fixture
def ask(capsys: pytest.CaptureFixture):
    def asked(number: int, settled: int = 0, name: str = NAME) -> str:
        assert numbers.main("ask", BY, str(number), str(settled), name, "60") == 0
        return capsys.readouterr().out.strip().removeprefix("answer=")
    return asked


def take(number: int, settled: int = 0, by: str = ME) -> int:
    return numbers.main("take", BY, str(number), str(settled), by)


def begin(number: int) -> int:
    return numbers.main("begin", BY, str(number))


def test_a_number_is_taken_once_and_begins_once(ask, capsys: pytest.CaptureFixture) -> None:
    assert take(5) == 0 and take(5) == 1 and take(4) == 1 and "was taken here before, or given up" in capsys.readouterr().err
    assert ask(5) == "starting" and begin(5) == 0 and ask(5) == "started"
    assert begin(5) == 1 and "has begun before" in capsys.readouterr().err


def test_a_number_that_was_given_up_is_refused_from_then_on(ask) -> None:
    assert take(5, by=GONE) == 0 and ask(5) == "not" and begin(5) == 1 and take(5) == 1
    assert ask(9) == "not" and take(9) == 1 and take(10) == 0


def test_a_settled_number_is_forgotten_and_refused(home: Path) -> None:
    take(5)
    take(6, settled=6)
    assert begin(5) == 1 and take(5) == 1 and begin(6) == 0
    assert (home / ".local/state/mx/starts" / BY).read_text().splitlines()[0] == "6"


def test_the_highest_number_is_told_from_either_place_and_asking_changes_none(home: Path, capsys: pytest.CaptureFixture) -> None:
    def highest() -> str:
        assert numbers.main("highest", BY) == 0
        return capsys.readouterr().out.strip()
    file = home / ".local/state/mx/starts" / BY
    assert highest() == "answer=0" and not file.exists()
    take(5)
    assert highest() == "answer=5"
    file.write_text("9\n")  # by an mx from before `unfinished`
    assert highest() == "answer=9"
    file.unlink()
    assert highest() == "answer=5" and take(6) == 0


def test_a_start_without_a_number_is_known_by_its_log(home: Path, ask, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(numbers.time, "time", lambda: 1000.0)
    logs = home / ".local/state/dispatch/lamp-main"
    logs.mkdir(parents=True)
    (logs / f"{NAME}-{930}.log").touch()
    (logs / f"{NAME}-later-{990}.log").touch()
    assert ask(1) == "not", "that one is of an earlier round"
    (logs / f"{NAME}-{950}.log").touch()
    assert ask(2) == "started"


def test_a_start_without_a_number_is_known_by_its_spawn(ask, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(numbers, "spawns", lambda: iter([("lamp-main", "hub"), ("barn-main", "roof")]))
    assert ask(1) == "starting" and ask(2, name="dispatch-barn-roof") == "starting"
    assert ask(3, name="dispatch-barn-hub") == "not" and ask(4, name="dispatch-lamp-roof") == "not"


def test_a_spawn_is_one_of_this_users_processes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for pid, words in (("7", "bash /x/lamp-main/dispatch-ctl spawn hub opus"), ("8", "bash /x/lamp-main/dispatch-ctl cleanup sill"), ("9", "bash /x/lamp-main/dispatch-ctl resume roof opus"), ("self", "bash /x/lamp-main/dispatch-ctl spawn wall opus")):
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "cmdline").write_text("\0".join(words.split()) + "\0")
    assert sorted(numbers.spawns(tmp_path)) == [("lamp-main", "hub"), ("lamp-main", "roof")]
    monkeypatch.setattr(numbers.os, "getuid", lambda uid=os.getuid(): uid + 1)
    assert list(numbers.spawns(tmp_path)) == []


def test_a_home_that_is_locked_answers_nothing(home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setenv("HOME", str(home / "locked"))
    assert numbers.main("ask", BY, "1", "0", NAME, "60") == 1 and capsys.readouterr().out == "" and not (home / "locked").exists()


@pytest.mark.parametrize(("stored", "file", "both"), [
    ("5 5:a", "4", "5 5:a"),  # taken, and cut off before the file had it
    ("4", "5 5:a", "5 5:a"),  # taken by the other
    ("5 5:a", "5", "5"),  # given up by the other
    ("5", "5 5:a", "5"),  # given up, and cut off before the file had it
    ("5 5:a!", "5 5:a", "5 5:a!"),  # begun, and cut off before the file had it
    ("5 5:a", "5 5:a!", "5 5:a!"),  # begun by the other
    ("0", "0", "0"),
])
def test_what_either_of_the_two_places_refuses_or_has_begun_holds(stored: str, file: str, both: str) -> None:
    def known(text: str) -> dict:
        highest, *took = text.split()
        return {"highest": int(highest), "took": {one.partition(":")[0]: {"process": one.partition(":")[2].rstrip("!"), "begun": one.endswith("!")} for one in took}}
    assert numbers.merged(known(stored), known(file)) == known(both)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_one_of_an_older_mx_and_this_one_say_the_same_whichever_is_asked(home: Path) -> None:
    """A start is made by the mx of the machine it was asked for on, and asked about by the mx of the one that keeps the queue."""
    older = home / "older"
    older.write_text(subprocess.run(["git", "show", f"{BEFORE_UNFINISHED}:mx/skills/dispatch/start-numbers"], cwd=SCRIPT.parent, capture_output=True, text=True, check=True).stdout)
    draw, alone, answers = random.Random(4), home / "alone", set()
    alone.mkdir()
    last = 1
    for _ in range(80):
        what = draw.choice(("take", "take", "begin", "ask"))
        last = max(1, last + draw.randint(-2, 2))
        settled = max(0, last - draw.randint(0, 5))
        rest = {"take": [settled, draw.choice((ME, GONE))], "begin": [], "ask": [settled, "dispatch-lamp-none", 1]}[what]

        def said(command: list, at: Path, what: str = what, number: int = last, rest: list = rest) -> tuple[int, str]:
            done = subprocess.run([*command, what, BY, str(number), *map(str, rest)], env={**os.environ, "HOME": str(at)}, capture_output=True, text=True)
            return done.returncode, done.stdout
        which = draw.choice((["bash", older], [SCRIPT]))
        assert said(which, home) == said(["bash", older], alone), (which, what, last, rest)
        answers.add((what, len(which)))
    assert len(answers) == 6, "each asked both"
