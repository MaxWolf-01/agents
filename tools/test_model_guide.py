"""The model guide's table says what `pick-model` answers. Run: pytest tools/test_model_guide.py, or `make check`."""

import re
from pathlib import Path

import pytest

import model_guide
from pick_model import Subscription, Window, Work, choose

GUIDE = model_guide.GUIDE.read_text()
ROWS = {cells[1].strip("`"): cells for line in GUIDE.splitlines() if line.startswith("| ")
        for cells in [[cell.strip() for cell in line.strip("|").split("|")]] if cells[1].startswith("`")}
RUN = re.compile(r"`([\w-]+)` (\w+)")
OPEN = Subscription(1, None, {"week": Window(40, 96)})
FULL = Subscription(1, None, {"week": Window(97, 96)})


def answer(kind: str, wrote: str = "claude", full: str = "") -> tuple[str, str] | None:
    """The model and effort a worker gets while the subscription `full` has nothing left; None where the work waits."""
    subscriptions = {name: FULL if name == full else OPEN for name in ("claude/personal", "agy/gemini")}
    run = choose(Work(kind, "worker", wrote), subscriptions).run
    return (run.model, run.effort) if run else None


@pytest.mark.parametrize("damage", [
    lambda guide: "".join(line for line in guide.splitlines(True) if not line.startswith("|")),
    lambda guide: guide.replace("| `ml` |", "| `ml` |\n\n|"),
    lambda guide: guide.replace("machine learning", "learning"),
], ids=["no table", "a table in two", "another kind of work"])
def test_the_check_fails_on_a_guide_whose_table_is_not_pick_models(damage, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (guide := tmp_path / "MODELS.md").write_text(damage(GUIDE))
    monkeypatch.setattr(model_guide, "GUIDE", guide)
    assert model_guide.main(model_guide.Args(check=True)) == 1


@pytest.mark.parametrize("kind", [kind for kind in ROWS if kind != "review"])
def test_a_row_names_what_pick_model_answers_and_what_it_answers_once_that_is_full(kind: str) -> None:
    default = answer(kind)
    instead = answer(kind, full="claude/personal" if default[0].startswith("claude") else "agy/gemini")
    assert RUN.findall(ROWS[kind][2]) == [run for run in (default, instead) if run]


def test_the_guide_names_the_model_that_takes_the_work_once_every_row_is_full() -> None:
    subscriptions = {"claude/personal": FULL, "agy/gemini": FULL, "agy/3p": OPEN}
    assert {f"`{choose(Work(kind, 'worker', 'claude'), subscriptions).run.model}` takes the work" in GUIDE for kind in ROWS} == {True}


def test_the_review_row_names_the_reviewer_of_each_familys_work() -> None:
    assert set(RUN.findall(ROWS["review"][2])) == {answer("review", "claude"), answer("review", "gemini")}
    assert answer("review", "claude", full="agy/gemini") == answer("review", "gemini"), "the other when that is full"
