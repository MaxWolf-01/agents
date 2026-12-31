"""The check of the thread reader against verdicts given by hand. Run: pytest tools/test_thread_reader_check.py, or `make check`.

git, the model and the pairing stand in at `subprocess.run`.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import agent_repo
import employers
import thread_reader_check as checking

ONE, TWO = "1aaaaaaa-0000-0000-0000-000000000000", "2bbbbbbb-0000-0000-0000-000000000000"
VERDICTS = [{"session": "1aaaaaaa", "thread": thread, "verdict": verdict, "evidence": "", "trial": raised} for thread, verdict, raised in (
    ("A name for the lamp", "lost or carried in the study", 2), ("A lamp that sings", "lost or carried in the study", 1),
    ("A dimmer", "at home or finished then", 1), ("A joke", "no thread", 0), ("A hunch", "unclear", 0))]


def thread(title: str, words: str = "what if the lamp had a name") -> dict:
    return {"thread": f"The user wants it: {title}", "words": words, "why": "never answered", "employers_work": "no", "nearest": None, "why_not": "", "tracker": "lamp",
            "title": title, "priority": 3, "why_priority": "an aside", "size": "S"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An account with two sessions in the lamp project; the first alone wrote handoffs, the one committed last at the time 300."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setattr(checking.reader, "homes", lambda: [tmp_path / "claude"])
    monkeypatch.setattr(employers, "PROFILES", tmp_path / "profiles.json")
    monkeypatch.setattr(agent_repo, "main_checkout", lambda start: None)
    (tmp_path / "lamp" / "agent" / "tickets").mkdir(parents=True)
    for session in (ONE, TWO):
        transcript = tmp_path / "claude" / "projects" / "-lamp" / f"{session}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("".join(json.dumps({"type": "user", "timestamp": at, "uuid": at, "cwd": str(tmp_path / "lamp"), "message": {"role": "user", "content": text}}) + "\n"
                                      for at, text in (("1970-01-01T00:04:00+00:00", "what if the, um, lamp had a name"), ("1970-01-01T00:06:00+00:00", "later than the handoff"))))
    return tmp_path


@pytest.fixture
def given(home: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the two models are given, the reader first; it raises a name, a dimmer, a hunch and one with no verdict."""
    given = []
    clock = [0]
    monkeypatch.setattr(checking.time, "monotonic", lambda: clock[0])
    # the pairing answers for a thread that is not there, and with a verdict that is not
    pairs = [{"raised": 0, "judged": 0}, {"raised": 1, "judged": 2}, {"raised": 2, "judged": 4}, {"raised": 3, "judged": 9}, {"raised": 7, "judged": 1}]
    answers = [{"threads": [thread("Name"), thread("Dimmer") | {"employers_work": "unsure"}, thread("Hunch"), thread("Kettle", "The kettle still sings.")]}, {"pairs": pairs}]

    def run(argv: list[str], input: str = "", **_: object) -> subprocess.CompletedProcess:
        def done(out: str) -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess(argv, 0, out, "")
        if argv[0] != "git":
            given.append(input)
            clock[0] += 25 * len(given)  # the pairing, which comes second, is not the reader's time
            return done(json.dumps({"structured_output": answers[len(given) - 1], "total_cost_usd": 0.2}))
        if argv[2].endswith("/kettle/agent"):
            return subprocess.CompletedProcess(argv, 128, "", "fatal: detected dubious ownership")
        match argv[3:]:
            case ["log", searched, *_] if searched.startswith("-S"):
                return done("\nhandoffs/first.md\n\nhandoffs/last.md\nhandoffs/quotes-it.md\n" if ONE in searched else "")
            case ["rev-list", *_]:
                return done("c2\n")
            case ["log", "c2", "--diff-filter=AM", *_]:
                return done("c1\n\nhandoffs/first.md\n")
            case ["log", *_, "handoffs/first.md"]:
                return done("c1 200\n")
            case ["log", *_, "handoffs/last.md"]:
                return done("c3 400\nc2 300\n")
            case ["log", *_, "handoffs/quotes-it.md"]:
                return done("c4 500\n")
            case ["show", "c2:handoffs/last.md" | "c1:handoffs/first.md" as named]:
                return done(f"---\nsession: {ONE}\n---\n\nhandoff {named}, after first.md\n" if named.startswith("c2") else f"---\nsession: {ONE}\n---\n\nThe kettle still sings.\n")
            case ["show", "c3:handoffs/last.md"]:
                return done(f"---\nsession: {TWO}\n---\n\nIts words were taken up by another session.\n")
            case ["show", _]:
                return done(f"---\nsession: other\n---\n\nIt says session: {ONE}\n")
        return done("")
    monkeypatch.setattr(subprocess, "run", run)
    return given


def test_a_session_is_read_as_it_stood_at_its_last_handoff_and_each_thread_is_judged(given: list[str]) -> None:
    checked = checking.check("1a", [*VERDICTS, VERDICTS[0] | {"session": "2bbbbbbb"}])
    assert not checked["failed"], checked
    assert checked["session"] == ONE
    assert "handoff c2:handoffs/last.md" in given[0] and "what if the, um, lamp" in given[0] and "later than" not in given[0]
    assert [(t["is"], t["verdict"], t["users_words"]) for t in checked["raised"]] == [
        ("known", "A name for the lamp", True), ("for nothing", "A dimmer", True), ("other", "A hunch", True), ("new", None, False)]
    assert checked["missed"] == ["A lamp that sings"] and checked["ran_at"] == "" and checked["trackers"] == ["lamp"]


def test_a_tracker_that_cannot_be_read_is_said_and_costs_no_other(home: Path, given: list[str], monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    (home / "kettle" / "agent" / "tickets").mkdir(parents=True)
    with (home / "claude" / "projects" / "-lamp" / f"{ONE}.jsonl").open("a") as transcript:
        transcript.write(json.dumps({"type": "assistant", "cwd": str(home / "kettle"), "message": {"content": []}}) + "\n")
    monkeypatch.setattr(sys, "argv", ["thread_reader_check.py", ONE])
    checking.main()
    out = capsys.readouterr().out
    assert "no tracker   kettle: " in out and "dubious ownership" in out and "1 readings of 1 sessions, 0 not read" in out


def test_what_is_raised_in_a_session_with_no_verdicts_is_new(given: list[str]) -> None:
    assert [t["is"] for t in checking.check(ONE, [])["raised"]] == ["new"] * 4 and len(given) == 1


@pytest.mark.parametrize("session, why", [("3", "no session on this host"), ("", "2 sessions on this host"), (TWO, "ever held a handoff of it")])
def test_a_session_that_cannot_be_read_says_why(given: list[str], session: str, why: str) -> None:
    assert why in checking.check(session, [])["failed"]


def test_a_pairing_that_fails_is_said(given: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 3, "", "no network"))
    with pytest.raises(RuntimeError, match="no network"):
        checking.pair([thread("Name")], VERDICTS)


def test_the_command_prints_what_was_found_missed_and_raised_for_nothing(given: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    rows = [",".join(VERDICTS[0]), *(",".join(str(cell) for cell in v.values()) for v in [*VERDICTS, VERDICTS[0] | {"session": "3ccccccc"}])]
    (tmp_path / "verdicts.csv").write_text("\n".join(rows) + "\n")
    monkeypatch.setattr(sys, "argv", ["thread_reader_check.py", "--verdicts", str(tmp_path / "verdicts.csv"), "--trial", "trial"])
    checking.main()
    out = " ".join(capsys.readouterr().out.split())
    assert "1 readings of 1 sessions, 1 not read" in out and "$0.20, 25 s in the median" in out and "not read no session on this host" in out
    assert "known threads found 1 of 2; the trial found 1.5 of them" in out and "missed A lamp that sings" in out
    assert "raised for nothing 1; the trial raised 0.5" in out and "other judged threads 1" in out
    assert "new, to be judged 1" in out and '"The kettle still sings."' in out and "NOT THE WORDS OF THE USER" in out and "words not the user's 1" in out
    assert "HELD BACK: the model is in doubt" in out and "held back as employer's 1" in out and "sessions at employer's 0" in out
    (tmp_path / "profiles.json").write_text(json.dumps({"profiles": {"acme": {"dir": str(tmp_path / "claude"), "paths": [str(tmp_path / "till-shop")]}}}))
    transcript = tmp_path / "claude" / "projects" / "-lamp" / f"{ONE}.jsonl"
    transcript.write_text(transcript.read_text().replace(json.dumps(str(tmp_path / "lamp")), json.dumps(str(tmp_path / "till-shop")), 1))
    del given[:]
    checking.main()
    out = " ".join(capsys.readouterr().out.split())
    assert "its session ran in " in out and "sessions at employer's 1" in out and "held back as employer's 4" in out


def test_the_command_without_verdicts_compares_with_nothing(given: list[str], monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["thread_reader_check.py", ONE])
    checking.main()
    assert "the trial" not in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["thread_reader_check.py"])
    with pytest.raises(SystemExit, match="name a session"):
        checking.main()


def test_json_is_the_readings(given: list[str], monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["thread_reader_check.py", ONE, "--json"])
    checking.main()
    [checked] = json.loads(capsys.readouterr().out)
    assert checked["session"] == ONE and checked["cost_usd"] == 0.2
