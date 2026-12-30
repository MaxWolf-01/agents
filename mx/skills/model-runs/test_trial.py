# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis"]
# ///
"""What every trial on the user shares. Run: uv run pytest test_trial.py from the repo's root, whose conftest.py writes the trials.

The seams are `toss` and `for_worker`, what code asks for, `read` and `checked`, what refuses a file, and `end`. The oracles are
agent/tickets/changes-to-mx-tried-by-a-coin.md, the coin the two first trials began with, and the textbook intervals.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import date, datetime
from math import sqrt
from pathlib import Path

import pytest

import trial
from trial import Toss, Trial, Worked, apart, by_luck, toss

REAL = trial.TRIALS
BUILDS = {"on": "build", "changes": "effort", "default": {"name": "medium", "value": "medium"}, "options": {"low": {"share": 0.5}}}
LATER = {"starts": date(2027, 3, 1), "ends": date(2027, 5, 30)}


@pytest.mark.parametrize("name, before", [one for one in (("critic", ""), ("page-reader", "page-reader ")) if (REAL / f"{one[0]}.toml").exists()])
def test_what_the_first_two_trials_tossed_keeps_its_side(name: str, before: str) -> None:
    """Their coin was heads, the option, where the first byte of the thing's hash is even."""
    began = trial.read(REAL / f"{name}.toml")
    for n in range(500):
        heads = hashlib.sha256(f"{before}thing {n}".encode()).digest()[0] % 2 == 0
        assert (began.side_for(f"thing {n}") != began.default) == heads


def test_a_coin_gives_each_side_its_share(tries: Callable[..., Trial]) -> None:
    tried = tries("three", options={"b": {"share": 0.2}, "c": {"share": 0.1}})
    fell = [tried.side_for(str(n)).name for n in range(4000)]
    assert [round(fell.count(side) / 4000, 1) for side in ("old", "b", "c")] == [0.7, 0.2, 0.1]
    assert fell != [tries("other", options={"b": {"share": 0.2}, "c": {"share": 0.1}}).side_for(str(n)).name for n in range(4000)], "each trial has its own"


def test_code_gets_the_default_where_its_trial_does_not_run(tries: Callable[..., Trial], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def gets(name: str = "reader") -> Toss:
        return toss(name, "a page", "strike", tmp_path)

    assert gets() == Toss("strike", {}), "no file"
    tries("reader", options={"new": {"share": 0.999999, "value": 7}})
    assert gets() == Toss(7, {"reader": "new"})
    tries("reader", options={"new": {"share": 0.000001, "value": 7}})
    assert gets() == Toss("strike", {"reader": "old"})
    tries("second", starts=date(2026, 12, 2))
    assert gets("second") == Toss("strike", {}), "one at a time on every page"
    trial.end("reader", "enough", "max@desk")
    assert gets() == Toss("strike", {}) and gets("second").tried
    (trial.TRIALS / "second.toml").write_text("not a trial")
    assert gets("second") == Toss("strike", {})
    tries("late", starts=date.max.replace(month=1), ends=date.max, expects=60, now={"a_month": 100, "share": 0.5})
    assert gets("late") == Toss("strike", {})


def test_an_employers_work_is_tossed_for_nowhere(tries: Callable[..., Trial], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tries("reader")
    tries("calm", **BUILDS)
    picked = {"model": "opus", "effort": "medium"}
    assert toss("reader", "x", "strike", tmp_path).tried and trial.for_worker("lamp x", picked, tmp_path)
    monkeypatch.setattr(trial.employers, "WORK", tmp_path / "work")
    assert toss("reader", "x", "strike", tmp_path / "work" / "app") == Toss("strike") and trial.for_worker("app x", picked, tmp_path / "work" / "app") is None
    monkeypatch.setattr(trial, "host_account", lambda: "helferline")
    assert toss("reader", "x", "strike", tmp_path) == Toss("strike")
    monkeypatch.setattr(trial, "host_account", lambda: "personal")
    monkeypatch.setattr(trial.employers, "PROFILES", tmp_path / "profiles.json")
    (tmp_path / "profiles.json").write_text("{")
    assert toss("reader", "x", "strike", tmp_path) == Toss("strike"), "whose work it is cannot be told"


def test_a_worker_users_record_names_the_account_its_work_is_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    monkeypatch.setenv("HOME", str(tmp_path))
    assert trial.host_account() == "personal"
    (tmp_path / "HOST.md").write_text("---\nhost: pc\naccount: helferline\n---\n\naccount: other\n")
    assert trial.host_account() == "helferline"


def test_a_worker_is_under_the_trial_only_where_it_was_to_get_the_default(tries: Callable[..., Trial], tmp_path: Path) -> None:
    def given(effort: str = "high", model: str = "claude-opus-5-6") -> Worked | None:
        return trial.for_worker("lamp x", {"model": model, "effort": effort}, tmp_path)

    assert given("medium") is None, "no trial on builds"
    tries("calm", **BUILDS | {"options": {"low": {"share": 0.999999}}})
    assert given("medium") == Worked("calm", "low", "effort", "low") and given("high") is None
    tries("calm", **BUILDS | {"options": {"low": {"share": 0.000001}}})
    assert given("medium") == Worked("calm", "medium", "effort", None)
    (trial.TRIALS / "calm.toml").unlink()
    tries("small", **BUILDS | {"changes": "model", "default": {"name": "opus", "value": "claude-opus-5-6"}, "options": {"gemini": {"share": 0.999999, "value": "gemini-4-neon"}}})
    assert given() == Worked("small", "gemini", "model", "gemini-4-neon") and given(model="opus") is None, "an alias may name another model tomorrow"


# ---- what is refused ------------------------------------------------------------


REFUSED = {
    "no question": ({"question": None}, "no `question`"), "no unit": ({"on": None}, "no `on`"), "no default": ({"default": None}, "no `default`"),
    "no options": ({"options": {}}, "no `options`"), "no outcome": ({"outcome": None}, "no `outcome`"), "no rule": ({"rule": None}, "no `rule`"),
    "no end": ({"ends": None}, "no `ends`"), "an end that is no day": ({"ends": "soon"}, "`ends` is not a date"), "a day with a time": ({"starts": datetime(2026, 12, 1)}, "`starts` is not a date"), "a field nobody reads": ({"until": "x"}, "`until` is nothing"),
    "an option with no share": ({"options": {"new": {}}}, "takes a `share`"), "shares that leave nothing": ({"options": {"a": {"share": 0.5}, "b": {"share": 0.5}}}, "leave the default nothing"),
    "a default that is an option": ({"default": {"name": "new"}}, "no option has"), "an end before the start": ({"ends": date(2026, 11, 1)}, "`ends` is not after"),
    "what reaches other people": ({"on": "mail"}, "nothing else is the user's alone"), "a deploy": ({"on": "deploy"}, "nothing else is the user's alone"),
    "an outcome of another kind": ({"outcome": "none-taken"}, "a page is judged by sent-back or remarks"), "a page that changes a model": ({"changes": "model"}, "is a build's"),
    "a model nobody subscribes to": (BUILDS | {"changes": "model", "default": {"name": "opus", "value": "claude-opus-5-6"}, "options": {"gpt": {"share": 0.3}}}, "'gpt' is no model"),
    "an effort there is none of": (BUILDS | {"options": {"huge": {"share": 0.3}}}, "'huge' is no effort"),
    "a build that changes nothing": (BUILDS | {"changes": None}, "`changes` of a build is"), "a script as a skill's text": (BUILDS | {"changes": "bin/job"}, "`changes` of a build is"),
    "a skill no worker loads": (BUILDS | {"changes": "skills/grilling/SKILL.md"}, "no worker loads the skill grilling"),
    "a text that is not there": (BUILDS | {"changes": "skills/testing/SKILL.md"}, "no text at"),
    "no numbers to judge it by": (LATER, "nothing says whether it could"),
    "a difference too small to show": (LATER | {"expects": 8, "now": {"a_month": 122, "share": 0.46}, "options": {"new": {"share": 0.3}}},
                                       "it can show a difference of 16 points or more, and it expects 8 points"),
    "nothing to compare": (LATER | {"expects": 8, "now": {"a_month": 0, "share": 0.46}}, "leaves nothing to compare"),
    "a mean with no spread": (LATER | {"outcome": "remarks", "expects": 1, "now": {"a_month": 122, "mean": 2.6}}, "no `expects`, or no a_month, mean, spread"),
}


@pytest.mark.parametrize("fields, why", REFUSED.values(), ids=REFUSED)
def test_a_trial_that_cannot_be_tried_by_is_refused_saying_why(fields: dict, why: str, tries: Callable[..., Trial]) -> None:
    """The floor's own figures: 122 pages a month, 46% sent back and 30% on the option show 16 points in three months
    (agent/show/changes-to-mx-tried-by-a-coin/floor/)."""
    with pytest.raises(ValueError) as refused:
        tries("new", **fields)
    assert why in str(refused.value)
    [line] = trial.checked()
    assert line.startswith("new.toml: ") and why in line


def test_a_trial_whose_numbers_can_show_what_it_expects_is_taken(tries: Callable[..., Trial]) -> None:
    tries("big", **LATER, expects=17, now={"a_month": 122, "share": 0.46}, options={"new": {"share": 0.3}})
    tries("long", **LATER | {"starts": date(2027, 5, 30), "ends": date(2027, 9, 1)}, outcome="remarks", expects=1.0, now={"a_month": 122, "mean": 2.6, "spread": 2.0})
    (trial.TRIALS / "short.md").write_text("Test less.")
    tries("text", **BUILDS | {"changes": "skills/testing/SKILL.md", "default": {"name": "long"}, "options": {"short": {"share": 0.5, "value": "short.md"}}})
    assert trial.checked() == []


def test_two_trials_on_one_kind_of_thing_at_once_are_refused(tries: Callable[..., Trial]) -> None:
    tries("first")
    tries("builds", **BUILDS)
    tries("next", starts=date(2026, 12, 29))
    [line] = trial.checked()
    assert line.startswith("next.toml: first is tried on every page until 2027-01-30")


# ---- the end of one ---------------------------------------------------------------


def test_the_first_ending_stands_wherever_it_was_made(tries: Callable[..., Trial], tmp_path: Path) -> None:
    """One made on another machine is in the copy of its home, as session-copies pulls it."""
    tries("reader")
    assert trial.ending("reader") is None
    mine = trial.end("reader", "he likes it", "max@desk")
    assert trial.end("reader", "again", "agent@pc") == mine == trial.ending("reader")
    copy = tmp_path / "home" / ".local" / "share" / "session-copies" / "pc" / "agent"
    (copy / trial.ENDED).mkdir(parents=True)
    (copy.parent / "agent.pulled.json").write_text("{}")
    (copy / trial.ENDED / "reader.json").write_text(json.dumps({"at": "2026-12-01T00:00:00+00:00", "reason": "earlier", "by": "agent@pc"}))
    assert trial.ending("reader").reason == "earlier"
    (tmp_path / "home" / trial.ENDED / "other.json").write_text("{")
    assert trial.ending("other").reason == "its record cannot be read", "somebody ended it"


# ---- two sides --------------------------------------------------------------------


def test_a_difference_of_shares_has_the_interval_of_two_proportions() -> None:
    """30 of 100 against 50 of 100: 20 points less, give or take 1.96 standard errors."""
    margin = 1.96 * sqrt(0.3 * 0.7 / 100 + 0.5 * 0.5 / 100)
    a, b = [True] * 30 + [False] * 70, [True] * 50 + [False] * 50
    difference, interval = apart(a, b)
    assert difference == pytest.approx(-0.2) and interval == pytest.approx((-0.2 - margin, -0.2 + margin))
    assert apart([], b) == (None, None)
    assert apart([1], [4, 2]) == (-2, None)


def test_a_split_far_off_its_shares_is_no_fair_coins() -> None:
    """60 heads of 100 are two standard errors off, which a fair coin is in 4.6% of cases."""
    assert by_luck({"a": 60, "b": 40}, {"a": 0.5, "b": 0.5}) == pytest.approx(0.0455, abs=0.0001)
    assert by_luck({"a": 70, "b": 30}, {"a": 0.7, "b": 0.3}) == pytest.approx(1) and by_luck({"a": 0, "b": 0}, {"a": 0.5, "b": 0.5}) == 1
