"""The index mx/bin/session-index keeps of the sessions under ~/.claude/projects: which sessions it takes up, the row each gets,
and what a search finds. The model is a stand-in for the call to model-runs; how that call is made is session-index.test's.
"""

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from check import bin_module, checked

si = bin_module("session-index")

HOUR = 3600
SID = "{:08d}-0000-4000-8000-000000000000".format


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(si, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(si, "INDEX_PATH", tmp_path / "session-index.tsv")
    monkeypatch.setattr(si.shutil, "which", lambda tool: tool)
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield tmp_path
    monkeypatch.undo()
    time.tzset()


SENT: list[str] = []


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the model answers, one answer a call, the last one again once they run out. Each transcript it was sent is in SENT."""
    answers = ["backup-fix\ninfra,debug\n"]

    def run(cmd: list[str], input: str, **_) -> subprocess.CompletedProcess:
        SENT.append(input)
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        return subprocess.CompletedProcess(cmd, int(answer.startswith("!")), answer, "")

    SENT.clear()
    monkeypatch.setattr(si.subprocess, "run", run)
    return answers


def entry(role: str, words: str, at: str = "2026-03-01T10:00:00Z", **more) -> dict:
    return {"type": role, "timestamp": at, "message": {"role": role, "content": words}, **more}


SAID = [entry("user", "Fix the backup timer"), entry("assistant", "Fixed.", "2026-03-01T10:07:40Z")]


def session(home: Path, n: int, entries: list = SAID, project: str = "-home-x", hours: float = 48, name: str = "") -> Path:
    path = home / "projects" / project / f"{name or SID(n)}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    os.utime(path, (time.time() - hours * HOUR,) * 2)
    return path


# --- a row


def test_a_session_gets_a_row_of_what_was_said_when_and_under_what_name(home: Path, model: list[str], capsys: pytest.CaptureFixture):
    session(home, 1, [{"type": "file-history-snapshot", "snapshot": {"timestamp": "2020-01-01T00:00:00Z"}}, *SAID,
                      entry("user", "exactly fifteen"), entry("user", "sixteen letters!", "2026-03-01T11:30:29Z", slug="calm-fox")])
    before = datetime.now().replace(microsecond=0)
    si.main(si.Args())
    row = si.load_index()[SID(1)]
    assert before <= datetime.fromisoformat(row.pop("indexed_at")) <= datetime.now()
    (sent,) = SENT
    assert row == {"session_id": SID(1), "project": "-home-x", "date": "2026-03-01", "n_msgs": "4", "n_subst": "2", "chars": str(len(sent)),
                   "duration_min": "90", "slug": "calm-fox", "tags": "infra,debug", "name": "backup-fix"}
    assert "Fix the backup timer" in sent and "sixteen letters!" in sent
    assert "Indexed 1 (0 re-indexed), 0 ineligible, 0 failed." in capsys.readouterr().out


def test_a_long_transcript_reaches_the_model_as_its_two_ends(home: Path, model: list[str]):
    session(home, 1, [entry("user", "START " + "x" * si.CAP_CHARS), entry("assistant", "END")])
    si.main(si.Args())
    (sent,) = SENT
    head, tail = sent.split("\n\n[... middle truncated ...]\n\n")
    assert len(head) == len(tail) == si.CAP_CHARS // 2
    assert "START" in head and "END" in tail and int(si.load_index()[SID(1)]["chars"]) > si.CAP_CHARS


def test_a_session_with_no_timestamp_is_dated_by_its_file(home: Path, model: list[str]):
    path = session(home, 1, [{"type": "user", "message": {"content": "hi"}}, {"timestamp": "soon"}, {"timestamp": None}, {"timestamp": 5}])
    os.utime(path, (0, 86400 * 365))
    assert (si.scan_meta(path), si.session_date(None, path)) == ((None, None, ""), "1971-01-01")
    session(home, 2, [{"type": role, "message": {"content": "hi"}} for role in ("user", "assistant")], hours=48)
    si.main(si.Args(reindex=SID(2)))
    assert si.load_index()[SID(2)]["duration_min"] == "0"


@pytest.mark.parametrize(("answers", "name", "tags"), [
    (["`Backup Timer: fixed!`\nInfra , DEBUG, nonsense"], "backup-timer-fixed", "infra,debug"), (["a  -- b\n"], "a-b", "other"),
    (["\n\n name \n\n junk \n"], "name", "junk"), (["so-" * 40, "short-one\nqa"], "short-one", "qa"), (["x" * 100 + "\nqa"], "x" * 100, "qa"),
    (["wordy-" * 20 + "\nqa"], "-".join(["wordy"] * 16), "qa"), (["y" * 120 + "\nqa"], "y" * 100, "qa"),
])
def test_an_answer_becomes_a_dashed_name_and_known_tags(home: Path, model: list[str], answers: list[str], name: str, tags: str):
    model[:] = answers
    assert si.generate_name_and_tags("said", "sonnet") == (name, tags)
    assert len(SENT) == (2 if len(answers[0].split("\n")[0]) > 100 else 1)


@pytest.mark.parametrize("answer", ["", "!limit reached", "???\nqa"], ids=["nothing", "a failed call", "no letters"])
def test_an_answer_with_no_name_in_it_is_a_failure_and_no_row(home: Path, model: list[str], capsys: pytest.CaptureFixture, answer: str):
    model[:] = [answer]
    session(home, 1)
    si.main(si.Args())
    assert "0 ineligible, 1 failed." in capsys.readouterr().out and si.load_index() == {}


# --- which sessions


def test_a_session_is_taken_up_once_it_settles_and_again_once_it_goes_on(home: Path, model: list[str], capsys: pytest.CaptureFixture):
    path = session(home, 1, hours=23)
    session(home, 2, [SAID[0]])
    session(home, 3, [SAID[1]])

    def ran(**args) -> list[str]:
        si.main(si.Args(**args))
        return [line for line in capsys.readouterr().out.splitlines() if line.startswith(("Indexed", "0 to", "1 to", "2 to", "3 to"))]

    assert ran() == ["2 to index (0 up to date, 1 deferred by --settle-hours)", "Indexed 0 (0 re-indexed), 2 ineligible, 0 failed."]
    assert ran(settle_hours=22) == ["3 to index (0 up to date, 0 deferred by --settle-hours)", "Indexed 1 (0 re-indexed), 2 ineligible, 0 failed."]
    assert ran(settle_hours=22, days=1) == ["0 to index (1 up to date, 0 deferred by --settle-hours)"]
    os.utime(path, (time.time() + 90,) * 2)
    model[:] = ["later-name\nqa"]
    assert ran(settle_hours=-1, days=1) == ["1 to index (0 up to date, 0 deferred by --settle-hours)", "Indexed 1 (1 re-indexed), 0 ineligible, 0 failed."]
    assert [(r["name"], r["tags"]) for r in si.load_index().values()] == [("later-name", "qa")]
    model[:] = ["asked-for\nqa"]
    assert ran(reindex=SID(1)) == ["1 to index (0 up to date, 0 deferred by --settle-hours)", "Indexed 1 (1 re-indexed), 0 ineligible, 0 failed."]
    assert [r["name"] for r in si.load_index().values()] == ["asked-for"] and len(si.INDEX_PATH.read_text().splitlines()) == 2
    with pytest.raises(SystemExit) as ended:
        ran(reindex=SID(9))
    assert ended.value.code == 1


def test_a_session_that_waits_or_is_up_to_date_holds_up_none_after_it(home: Path, model: list[str]):
    for n in range(1, 7):  # taken in the order of their projects: every other one still settling
        session(home, n, project=f"-p{n}", hours=(48, 1)[n % 2])
    si.main(si.Args())
    assert set(si.load_index()) == {SID(2), SID(4), SID(6)}
    si.main(si.Args(settle_hours=0))
    assert set(si.load_index()) == {SID(n) for n in range(1, 7)}
    assert len(SENT) == 6


def test_only_sessions_max_ran_are_found_each_once_in_its_newest_copy(home: Path):
    assert si.discover_sessions(None, None) == []
    session(home, 1, project="-a", hours=5)
    newest = session(home, 1, project="-z", hours=3)
    session(home, 1, project="-c", hours=4)
    old = session(home, 2, project="-z", hours=49)
    session(home, 3, project="-z", name="notes")
    session(home, 4, project="-z", name="agent-" + SID(4))
    session(home, 5, project=si.BARE_SITES + "namer")
    (home / "projects/+first").write_text("")
    found = lambda *args: sorted(si.discover_sessions(*args))  # noqa: E731
    assert found(None, None) == [(SID(1), "-z", newest), (SID(2), "-z", old)]
    assert found(2, None) == [(SID(1), "-z", newest)]
    assert found(3, "z") == found(None, None)
    assert [proj for _, proj, _ in found(None, "a")] == ["-a"]


def test_a_dry_run_lists_what_it_would_index_and_asks_nothing(home: Path, model: list[str], capsys: pytest.CaptureFixture):
    session(home, 1)
    session(home, 2, [SAID[1]])
    session(home, 3, [SAID[0]])
    si.main(si.Args(dry_run=True))
    out = capsys.readouterr().out
    line = next(line for line in out.splitlines() if SID(1) in line)
    assert line.split()[1:4] == ["-home-x", "2026-03-01", "2msgs"] and line.endswith("new")
    assert "1 would be indexed, 2 ineligible" in out and SENT == [] and not si.INDEX_PATH.exists()
    si.main(si.Args())
    capsys.readouterr()
    si.main(si.Args(dry_run=True, reindex=SID(1)))
    assert "  re-index\n" in capsys.readouterr().out


def test_without_model_runs_nothing_is_started(home: Path, model: list[str], monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(si.shutil, "which", lambda tool: None)
    session(home, 1)
    with pytest.raises(SystemExit, match="model-runs, from the mx plugin's bin/, is not on PATH"):
        si.main(si.Args())
    assert SENT == []


def test_one_broken_session_leaves_the_others_indexed(home: Path, model: list[str], capsys: pytest.CaptureFixture):
    session(home, 1).write_bytes(b"\xff\xfe broken")
    os.utime(home / "projects/-home-x" / f"{SID(1)}.jsonl", (0, 0))
    session(home, 2)
    si.main(si.Args())
    out = capsys.readouterr().out
    assert "Indexed 1 (0 re-indexed), 0 ineligible, 1 failed." in out and "failed: UnicodeDecodeError" in out
    assert list(si.load_index()) == [SID(2)]


# --- the index itself

cell = st.text(st.characters(codec="utf-8", exclude_categories=["C", "Z"]), max_size=8)
row = st.fixed_dictionaries({column: cell for column in si.COLUMNS})


def test_the_index_holds_the_last_row_saved_for_each_session(home: Path):
    @checked(60)
    @given(st.lists(st.tuples(st.integers(1, 4).map(SID), row | st.none()), max_size=10))
    def holds(steps: list) -> None:
        si.INDEX_PATH.unlink(missing_ok=True)
        held: dict[str, dict] = {}
        for sid, new in steps:
            si.remove_entry(sid)
            held.pop(sid, None)
            if new:
                held[sid] = new | {"session_id": sid}
                si.save_entry(held[sid])
            assert si.load_index() == held

    holds()


def test_a_row_cut_short_is_passed_over(home: Path):
    blank = dict.fromkeys(si.COLUMNS, "")
    si.save_entry(blank | {"session_id": SID(1)})
    with si.INDEX_PATH.open("a") as index:
        index.write(f"{SID(2)}\t-home-x\n")
    si.save_entry(blank | {"session_id": SID(3)})
    assert list(si.load_index()) == [SID(1), SID(3)]


def test_an_index_of_another_format_is_put_aside(home: Path):
    si.INDEX_PATH.write_text("id\tname\nold\trow\n")
    assert si.load_index() == {} and not si.INDEX_PATH.exists()
    assert (home / "session-index.tsv.bak").read_text() == "id\tname\nold\trow\n"


@pytest.mark.parametrize(("args", "found"), [
    ({"grep": "Backup TIMER"}, [1]), ({"grep": "fox"}, [2]), ({"grep": "infra"}, [1, 2]), ({"grep": "timer fox"}, []), ({"tag": "infra"}, [1, 2]),
    ({"tag": "inf"}, []), ({"tag": "qa"}, [3]), ({"tag": "infra", "grep": "timer"}, [1]), ({"tag": "infra", "project": "dots"}, [2]), ({"grep": "e", "project": "x"}, [1, 3]),
])
def test_a_search_finds_the_sessions_holding_every_word_and_the_tag(home: Path, capsys: pytest.CaptureFixture, args: dict, found: list[int]):
    blank = dict.fromkeys(si.COLUMNS, "")
    for n, more in ((1, {"name": "backup-timer", "tags": "infra,debug", "project": "-x"}),
                    (2, {"name": "backup", "tags": "infra", "slug": "calm-fox", "project": "-dots"}), (3, {"name": "tree-talk", "tags": "qa", "project": "-x"})):
        si.save_entry(blank | more | {"session_id": SID(n)})
    si.main(si.Args(**args))
    out, err = capsys.readouterr()
    assert [line.split()[0] for line in out.splitlines()[1:]] == [SID(n) for n in found]
    assert ("(no matches)" in err) == (not found)
    assert ["(slug: calm-fox)" in line for line in out.splitlines()[1:]] == ["(slug:" in line for line in out.splitlines()[1:]] == [n == 2 for n in found]


def test_a_search_before_any_index_says_to_build_one(home: Path, capsys: pytest.CaptureFixture):
    with pytest.raises(SystemExit) as ended:
        si.main(si.Args(grep="x"))
    assert ended.value.code == 1 and "No index found" in capsys.readouterr().err
