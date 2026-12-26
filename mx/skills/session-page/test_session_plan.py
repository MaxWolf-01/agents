"""The plan file read back: the steps and what each names, as the page draws them. The oracle is
the grammar session_plan.py's docstring and RULES.md give, written out by hand."""

from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import given, strategies as st

from session_plan import PLAN, STATES, PlanStep, plan_text, read_plan, undone, walk


def test_a_plan_reads_as_steps_nested_by_indent_with_what_each_names(tmp_path: Path) -> None:
    (tmp_path / PLAN).write_text(
        "# the plan of a session\n"
        "done  Merge the heavy-work line | settles Q14 | see agent/diffviews/heavy.html | landed 2026-12-22 14:05\n"
        "  wait  Enforce placement beyond it? | waits Q27\n"
        "    next  Write the hook\n"
        "doing Collect the denials | job a local subagent\n"
        "\n"
        "Rename the status, a line with no state | owner max\n")
    assert read_plan(tmp_path) == (
        PlanStep("done", "Merge the heavy-work line", settles=("Q14",), see=("agent/diffviews/heavy.html",), landed="2026-12-22 14:05", under=(
            PlanStep("wait", "Enforce placement beyond it?", ("Q27",), under=(PlanStep("next", "Write the hook"),)),)),
        PlanStep("doing", "Collect the denials", jobs=("a local subagent",)),
        PlanStep("next", "Rename the status, a line with no state | owner max"),
    )


def test_a_line_indented_past_the_one_above_is_one_level_under_it(tmp_path: Path) -> None:
    """An indent jump of two levels is read as one, so no step is lost to a slip of the agent's."""
    (tmp_path / PLAN).write_text("doing A\n      next B\n  next C\n")
    assert read_plan(tmp_path) == (PlanStep("doing", "A", under=(PlanStep("next", "B"), PlanStep("next", "C"))),)


TEXT = st.from_regex(r"[A-Z][a-z]{0,6}( [a-z]{1,6}){0,3}", fullmatch=True)
TAGS = st.lists(st.from_regex(r"[QA][1-9][0-9]?", fullmatch=True), max_size=2).map(tuple)
PLANS = st.recursive(st.just(()), lambda under: st.lists(st.builds(
    PlanStep, st.sampled_from(STATES), TEXT, TAGS, TAGS, st.lists(st.sampled_from(["show/a.html", "/b.md"]), max_size=2).map(tuple),
    st.lists(TEXT, max_size=2).map(tuple), st.sampled_from(["", "2026-12-22 14:05"]), under), max_size=3).map(tuple), max_leaves=8)


@given(PLANS)
def test_a_plan_written_out_reads_back_as_it_was(plan: tuple[PlanStep, ...]) -> None:
    with TemporaryDirectory() as directory:
        (Path(directory) / PLAN).write_text(plan_text(plan))
        assert read_plan(Path(directory)) == plan


@given(PLANS)
def test_the_undone_steps_are_every_step_not_done_in_the_plans_order(plan: tuple[PlanStep, ...]) -> None:
    assert [(s.state, s.text) for s in walk(undone(plan))] == [(s.state, s.text) for s in walk(plan) if s.state != "done"]


def test_a_step_under_a_done_one_stands_in_its_place_and_not_under_the_step_before() -> None:
    before, under = PlanStep("doing", "A"), PlanStep("next", "C")
    assert undone((before, PlanStep("done", "B", under=(under,)))) == (before, under)
