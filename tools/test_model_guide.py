"""The model guide's table says what `pick-model` answers. Run: pytest tools/test_model_guide.py, or `make check`."""

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "mx/skills/pick-model"))
import pick_model  # noqa: E402
from pick_model import Subscription, Window, Work, choose  # noqa: E402

GUIDE = (REPO / "base-harness/MODELS.md").read_text()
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


def test_the_table_has_every_kind_in_the_order_pick_model_tries_them() -> None:
    assert list(ROWS) == list(pick_model.KINDS)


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
    assert answer("review", "claude", full="agy/gemini") == answer("review", "gemini"), "the family that did stands in"


def test_the_chore_row_names_both_models_that_may_take_it() -> None:
    assert RUN.findall(ROWS["chore"][2]) == [answer("chore", full="agy/gemini"), answer("chore", full="claude/personal")]
