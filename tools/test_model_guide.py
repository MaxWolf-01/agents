"""The model guide's table says what `pick-model` answers. Run: pytest tools/test_model_guide.py, or `make check`."""

import re
from pathlib import Path

import pytest

import model_guide
from pick_model import Subscription, Window, Work, choose

GUIDE = model_guide.GUIDE.read_text()
ROWS = {cells[1].strip("`"): cells for line in GUIDE.splitlines() if line.startswith("| ")
        for cells in [[cell.strip() for cell in line.strip("|").split("|")]] if cells[1].startswith("`")}
RUN = re.compile(r"`([\w-]+)` at (\w+)")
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


@pytest.mark.parametrize("kind", [kind for kind in ROWS if kind not in ("review", "chore")])
def test_a_row_names_what_pick_model_answers_and_what_it_answers_once_that_is_full(kind: str) -> None:
    _, _, takes, stands_in = ROWS[kind]
    assert RUN.findall(takes) == [answer(kind)]
    better = "claude/personal" if answer(kind)[0].startswith("claude") else "agy/gemini"
    instead = answer(kind, full=better)
    assert RUN.findall(stands_in) == ([instead] if instead else []) and ("waits" in stands_in) == (instead is None)


def test_the_review_row_names_the_reviewer_of_each_familys_work() -> None:
    pairs = re.findall(RUN.pattern + r", for what (\w+) wrote", ROWS["review"][2])
    assert {wrote: (model, effort) for model, effort, wrote in pairs} == {
        "Claude": answer("review", "claude"), "Gemini": answer("review", "gemini")}
    assert ROWS["review"][3] == "the family that did"


def test_the_chore_row_names_both_models_that_may_take_it() -> None:
    assert RUN.findall(ROWS["chore"][2]) == [answer("chore", full="agy/gemini"), answer("chore", full="claude/personal")]
    assert ROWS["chore"][3] == "the other"
