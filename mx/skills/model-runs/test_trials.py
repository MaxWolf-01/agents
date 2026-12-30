# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What `trials` says of each trial, and how one is ended. Run: uv run pytest test_trials.py from the repo's root.

The seams are `main`, over what `shown` and `answers` found, `reported`, over cases, and `ended`, whose way to another machine is
stood in for. The oracle is agent/tickets/changes-to-mx-tried-by-a-coin.md.
"""

import json
import os
import subprocess
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

import trial
import trials
from answers import Answer
from shown import Round, Thing
from trial import Trial
from trials import Case, ended, logins_of, reported

DAY = date(2026, 12, 31)
REAL = trial.TRIALS


def round_(sent_back: bool = False, words: tuple[str, ...] = ("x",), remarks: int | None = 0, came_to: str = "", by: str = "", at: str = "2026-12-20T00:00:00Z") -> Round:
    return Round(at, "opus 5.6", "medium", "1.2.8", "", words, sent_back, remarks, came_to, by)


def page(name: str, became: str, side: str | None, *rounds: Round) -> Thing:
    return Thing("page", f"agent/show/{name}/index.html", "s1", became, rounds or (round_(),), (), (), {"reader": side} if side else {})


def build(name: str, became: str, side: str, *rounds: Round) -> Thing:
    return Thing("build", name, "lamp", became, rounds, (), (), {"calm": side})


def cases(side: str, *outcomes: float) -> list[Case]:
    return [Case(f"{side} {n}", side, outcome, bool(outcome)) for n, outcome in enumerate(outcomes)]


@pytest.fixture
def record(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """What is on record of what was shown, asked and run."""
    def holds(things: list[Thing] = [], answers: list[Answer] = [], runs: list[dict] = []) -> None:  # noqa: B006
        monkeypatch.setattr(trials.shown, "on_record", lambda since, read: {"things": [thing for thing in things if trials.shown.moment(thing.rounds[0].at) >= since]})
        monkeypatch.setattr(trials.shown, "run_log", lambda: runs)
        monkeypatch.setattr(trials.answers, "answers", lambda name, read: answers if name == "critic" else [])
        monkeypatch.setattr(trials, "date", type("Day", (date,), {"today": classmethod(lambda cls: DAY)}))

    return holds


def listed(capsys: pytest.CaptureFixture[str], *args: str) -> dict:
    assert trials.main([*args, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def sides(found: dict, *fields: str) -> dict:
    return {side["name"]: tuple(side[field] for field in fields) for side in found["sides"]}


def test_pages_are_counted_by_the_users_remarks_once_a_word_settled_them(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    """The remarks of two pages, 3 and 1 against 4: 2 less. A page no word settled, one never shown and one from before the trial count for no side's outcome."""
    tries("reader", outcome="remarks", starts=date(2026, 12, 10))
    about = {"tried": {"reader": "new"}, "repo": "lamp", "ticket": ""}
    record([page("a", "took", "new", round_(True, remarks=2), round_(remarks=1)), page("b", "took", "new", round_(remarks=1)), page("c", "took", "old", round_(remarks=4)),
            page("d", "lay", "old", round_(words=())), page("e", "took", None), page("f", "", "old", round_(remarks=None)), page("g", "took", "old", round_(remarks=None)),
            page("h", "took", "new", round_(at="2026-12-05T00:00:00Z"))],
           runs=[about | {"about": "/w/lamp/agent/show/a/index.html"}, about | {"about": "/w/lamp/agent/show/unseen/index.html"}, {"about": "/x"}])
    [found] = listed(capsys)["trials"]
    assert sides(found, "things", "settled", "outcome", "sent_back", "difference") == {"old": (4, 1, 4, 0, None), "new": (3, 2, 2, 0.5, -2)}
    assert found["without_outcome"] == {"the user said nothing of it": 1, "no reading of the user's words": 1, "no count of the user's remarks": 1,
                                        "not on record here as first shown to the user since it began": 1}
    assert found["state"] == "running" and {thing["side"] for thing in found["things"]} == {None}, "no side is said while it runs"
    trial.end("reader", "read", "max@desk")
    [found] = listed(capsys)["trials"]
    assert found["state"] == "ended" and found["ended"]["reason"] == "read" and {thing["side"] for thing in found["things"]} == {"old", "new"}


def test_a_build_carries_what_became_of_each_round_and_by_whom(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    tries("calm", on="build", changes="effort", default={"name": "medium", "value": "medium"}, options={"low": {"share": 0.5}})
    record([build("a", "took", "low", round_(True, came_to="amended", by="user"), round_(came_to="accepted", by="user")),
            build("b", "landed", "low", round_(True, (), None, "redone", "agent"), round_(words=(), came_to="accepted", by="agent")),
            build("c", "waiting", "medium", round_(words=())), build("d", "sent back", "medium", round_(True, (), None, "amended", "agent"))],
           runs=[{"tried": {"calm": "medium"}, "repo": "lamp", "ticket": "e"}, {"tried": {"calm": "low"}, "repo": "lamp", "ticket": "a"}])
    [found] = listed(capsys)["trials"]
    assert sides(found, "things", "settled", "outcome", "ended_as") == {
        "medium": (3, 0, None, {"amended": {"agent": 1}}), "low": (2, 2, 0.5, {"amended": {"user": 1}, "accepted": {"user": 1, "agent": 1}, "redone": {"agent": 1}})}
    assert found["without_outcome"] == {"waiting for the user": 1, "sent back by an agent and not done yet": 1, "not at a review yet": 1}
    assert trials.main([]) == 0
    assert "low: amended by the user 1, accepted by the user 1, accepted by an agent 1, redone by an agent 1" in capsys.readouterr().out


def test_every_trial_has_its_things_from_its_own_first_day_on(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    tries("reader", starts=date(2026, 12, 10))
    tries("calm", on="build", changes="effort", default={"name": "medium", "value": "medium"}, options={"low": {"share": 0.5}}, starts=date(2026, 12, 18))
    record([page("a", "took", "new", round_(at="2026-12-11T00:00:00Z")), build("b", "took", "low", round_())])
    assert {found["name"]: [thing["thing"] for thing in found["things"]] for found in listed(capsys)["trials"]} == {"reader": ["agent/show/a/index.html"], "calm": ["lamp b"]}


def test_a_build_has_a_count_of_rounds_once_it_is_done(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    tries("calm", on="build", outcome="rounds", changes="effort", default={"name": "medium", "value": "medium"}, options={"low": {"share": 0.5}})
    record([build("a", "took", "low", round_(True, came_to="amended", by="user"), round_(came_to="accepted", by="user")), build("b", "sent back", "low", round_(True, came_to="amended", by="user"))])
    [found] = listed(capsys)["trials"]
    assert sides(found, "things", "settled", "outcome")["low"] == (2, 1, 2) and found["without_outcome"] == {"sent back and not done yet": 1}


def test_questions_are_counted_by_the_answers_that_take_no_option(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    tries("critic", on="question", outcome="none-taken")
    record(answers=[Answer("s", "Q1", "new", "a"), Answer("s", "Q2", "new", "other", failed=True), Answer("s", "Q3", "old", "other"), Answer("s", "Q4", "old", why="not answered")])
    [found] = listed(capsys, "view", "critic")["trials"]
    assert sides(found, "things", "outcome", "difference", "failed") == {"old": (2, 1, None, 0), "new": (2, 0.5, -0.5, 1)} and found["without_outcome"] == {"not answered": 1}
    assert trials.main(["view", "critic"]) == 0
    assert "the critic failed on 1" in capsys.readouterr().out
    assert trials.main(["view", "critc"]) == 1 and "there are critic" in capsys.readouterr().err


def test_an_option_sent_back_clearly_more_is_said_at_the_top_from_its_tenth_thing_on(tries: Callable[..., Trial]) -> None:
    """15 of 100 more is the user's own mark: 2 of 10 against 1 of 20 is that much more, and 9 things are too few to say so."""
    tried = tries("reader")
    base = cases("old", 1, *[0] * 19)
    assert reported(tried, base + cases("new", 1, 1, *[0] * 8), DAY)["warnings"] == ["new is sent back in 20% of cases, old in 5%"]
    assert reported(tried, base + cases("new", 1, *[0] * 9), DAY)["warnings"] == []
    assert reported(tried, base[:9] + cases("new", *[1] * 9), DAY)["warnings"] == []


def test_a_broken_split_a_day_that_has_come_and_a_trial_that_waits_are_said(tries: Callable[..., Trial]) -> None:
    tried, second = tries("reader"), tries("second", starts=date(2026, 12, 5))
    [warning] = reported(tried, cases("old", *[0] * 40) + cases("new", *[0] * 9), DAY)["warnings"]
    assert "the split is not what the shares say" in warning
    [due] = reported(tried, [], date(2027, 1, 30))["warnings"]
    assert "read it by its rule" in due and reported(tried, [], date(2027, 1, 30))["state"] == "running", "no trial stops by itself"
    waits = reported(second, [], DAY)
    assert waits["state"] == "waiting" and "another trial on every page is not ended" in waits["warnings"][0]
    assert reported(second, [], date(2026, 12, 2))["state"] == "planned"


def test_what_a_trial_can_show_follows_from_its_rate_so_far(tries: Callable[..., Trial]) -> None:
    """Halfway, 20 things a side, half of each sent back: 40 a side by the end, so 2.8 * 0.5 * sqrt(2 / 40) = 31 points. Before there are
    ten, the numbers from before the trial say it: 100 a month over two, 100 a side, 2.8 * 0.5 * sqrt(2 / 100) = 20."""
    tried = tries("reader", now={"a_month": 100, "share": 0.5})
    held = cases("old", *[0, 1] * 10) + cases("new", *[0, 1] * 10)
    assert reported(tried, held, DAY)["can_show"] == pytest.approx(0.313, abs=0.001)
    assert reported(tried, held[:4], DAY)["can_show"] == pytest.approx(0.198, abs=0.001)
    assert reported(tries("reader"), [], DAY)["can_show"] is None


def test_a_person_reads_it_styled_and_what_is_wrong_first(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    tries("reader", outcome="remarks")
    (trial.TRIALS / "broken.toml").write_text("on = 1")
    record([page(f"n{n}", "took", "new", round_(True, remarks=3), round_()) for n in range(10)] + [page(f"o{n}", "took", "old", round_(remarks=1)) for n in range(10)])
    assert trials.main([]) == 0
    plain = capsys.readouterr().out
    assert plain.startswith("! reader: new is sent back in 100% of cases, old in 0%\n! broken.toml: no `question`")
    row = next(line for line in plain.splitlines() if line.startswith("  new"))
    assert row.split() == ["new", "50%", "10", "10", "3.00", "100%", "+2.00", "(95%:", "+2.00", "to", "+2.00)"] and plain.endswith("\n\n1 running\n") and "\x1b" not in plain
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.delenv("NO_COLOR", raising=False)
    trials.main([])
    assert "\x1b[31m! reader" in capsys.readouterr().out
    trials.main(["--plain"])
    assert "\x1b" not in capsys.readouterr().out


def test_what_no_model_has_read_is_counted_with_the_command_that_has_it_read(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    tries("reader", outcome="remarks", starts=date(2026, 12, 10))
    unread = page("a", "", "new", round_(remarks=None))
    record([replace(unread, missing=(trials.shown.NOT_READ,)), replace(unread, name="agent/show/b/index.html", missing=(trials.shown.NO_READING,))])
    assert trials.main(["view", "reader"]) == 0
    out = capsys.readouterr().out
    assert "1 not read yet: `trials view reader --read` has" in out and "1 no reading of the user's words" in out
    assert listed(capsys, "view", "reader")["trials"][0]["without_outcome"] == {trials.answers.NOT_READ: 1, "no reading of the user's words": 1}


def test_no_trial_is_said_so(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str]) -> None:
    record()
    assert trials.main([]) == 0 and capsys.readouterr().out == "no trial\n"
    assert trials.main(["view", "x"]) == 1 and "there is none" in capsys.readouterr().err
    assert trials.main(["check"]) == 0 and capsys.readouterr().out == ""
    (trial.TRIALS / "broken.toml").write_text("on = 1")
    assert trials.main(["check"]) == 1 and capsys.readouterr().out.startswith("broken.toml: ")


# ---- ending one ---------------------------------------------------------------------


def test_a_trial_is_ended_with_a_reason_on_every_machine_that_answers(tries: Callable[..., Trial], record: Callable[..., None], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    tries("reader")
    record()
    up, homes = {"pc"}, {}

    def tell(login: str, path: str, text: str) -> bool:
        if login in up:
            homes[login] = (path, json.loads(text)["reason"])
        return login in up

    monkeypatch.setattr(trials, "logins", lambda: ["pc", "agent@xmg19"])
    monkeypatch.setattr(trials, "told_over_ssh", tell)
    assert trials.main(["end", "reader"]) == 1 and "say why it ends" in capsys.readouterr().err
    assert trials.main(["end", "raeder", "--reason", "x"]) == 1 and trial.ending("reader") is None
    capsys.readouterr()
    assert trials.main(["end", "reader", "--reason", "he dislikes it"]) == 0
    assert "Not told: agent@xmg19" in capsys.readouterr().out and homes == {"pc": (".local/state/mx/trials/reader.json", "he dislikes it")}
    [found] = listed(capsys)["trials"]
    assert "agent@xmg19 had not heard" in found["warnings"][0] and found["can_show"] is None
    trials.main([])
    assert "Ended because: he dislikes it" in capsys.readouterr().out
    up.add("agent@xmg19")
    assert ended("reader", "", ["pc", "agent@xmg19"], tell) == 0 and capsys.readouterr().out == "reader is ended: he dislikes it\n"
    assert listed(capsys)["trials"][0]["warnings"] == [] and homes["agent@xmg19"][1] == "he dislikes it"


def test_every_login_of_the_machines_but_this_one_is_told(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MACHINES_FILE", str(tmp_path / "machines.json"))
    (tmp_path / "machines.json").write_text(json.dumps([{"name": "far", "ssh": "far"}]))
    assert trials.logins() == ["far"]
    machines = [{"name": "pc", "ssh": "pc", "workers": [{"user": "agent", "isolated": True}, {"user": "agent-hl", "isolated": True}]}, {"name": "desk", "ssh": "desk", "workers": [{"user": "max"}]}]
    assert logins_of(machines, "max@desk") == ["pc", "agent@pc", "agent-hl@pc"]
    assert logins_of(machines, "agent@pc") == ["pc", "desk", "agent-hl@pc", "max@desk"]
    assert logins_of(machines, "max@pc") == ["desk", "agent@pc", "agent-hl@pc", "max@desk"]
    assert logins_of([{"name": "desk", "workers": [{"user": "max", "unlisted": True}]}], "max@desk") == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_an_ending_reaches_another_home_whole(tmp_path: Path) -> None:
    """The command by its path, an ssh that runs its line in another home, and a trial of this mx."""
    other, own, bin_dir = tmp_path / "other", tmp_path / "own", tmp_path / "bin"
    for one in (other, own, bin_dir):
        one.mkdir()
    (bin_dir / "ssh").write_text(f'#!/bin/sh\nfor line; do :; done\ncd {other} && HOME={other} exec sh -c "$line"\n')
    (bin_dir / "ssh").chmod(0o755)
    (tmp_path / "machines.json").write_text(json.dumps([{"name": "far", "ssh": "far"}]))
    env = os.environ | {"HOME": str(own), "PATH": f"{bin_dir}:{os.environ['PATH']}", "MACHINES_FILE": str(tmp_path / "machines.json")}
    if not (name := next((path.stem for path in sorted(REAL.glob("*.toml"))), "")):
        pytest.skip("this mx has no trial")
    done = subprocess.run([trial.MX / "bin" / "trials", "end", name, "--reason", "it's read"], env=env, capture_output=True, text=True, timeout=120)
    assert (done.returncode, done.stdout) == (0, f"{name} is ended: it's read\n"), done.stderr
    assert json.loads((other / trial.ENDED / f"{name}.json").read_text())["reason"] == "it's read"
    seen = subprocess.run([trial.MX / "bin" / "trials", "--json"], env=env, capture_output=True, text=True, timeout=120, check=True)
    assert {t["name"]: t["state"] for t in json.loads(seen.stdout)["trials"]}[name] == "ended"
