"""When a check that calls the real Gemini skips, from what the real `agy usage --json` said (mx/adapters/agy/fixtures)."""

import json
from pathlib import Path

import pytest

import real_gemini

RECORDED = (Path(__file__).resolve().parents[1] / "mx/adapters/agy/fixtures/usage.json").read_text()


def left(**fractions: float) -> str:
    """What agy says with these shares left, by the limit's id with _ for -."""
    said = json.loads(RECORDED)
    for group in said["command"]["data"]["groups"]:
        for bucket in group["buckets"]:
            bucket["remaining_fraction"] = fractions.get(bucket["id"].replace("-", "_"), bucket["remaining_fraction"])
    return json.dumps(said)


REFUSAL = "You've reached your quota limit. Resets in 2h."  # as agy 1.6.2 holds it


@pytest.mark.parametrize("said, usage, ends", [
    (REFUSAL, left(gemini_5h=0), pytest.skip.Exception),
    (REFUSAL, left(gemini_5h=0.004), pytest.skip.Exception),
    ("rpc error: code = ResourceExhausted desc = RESOURCE_EXHAUSTED", left(gemini_weekly=0), pytest.skip.Exception),
    (REFUSAL, RECORDED, pytest.fail.Exception),
    (REFUSAL, left(gemini_5h=0.05), pytest.fail.Exception),
    (REFUSAL, left(**{"3p_5h": 0, "3p_weekly": 0}), pytest.fail.Exception),
    (REFUSAL, "", pytest.fail.Exception),
    (REFUSAL, '{"status": "ERROR"}', pytest.fail.Exception),
    ("agy: unknown flag: --model", left(gemini_weekly=0), pytest.fail.Exception),
    ("ModuleNotFoundError: No module named 'agy_run'", left(gemini_5h=0), pytest.fail.Exception),
], ids=["the five hours used up", "all but used up", "the week used up", "some left", "a twentieth left", "only the other models' used up",
        "agy says no usage", "agy's usage an error", "agy broken with the plan used up", "mx broken with the plan used up"])
def test_a_call_without_an_answer_is_excused_only_where_agy_refused_it_for_a_limit_that_is_used_up(
        said: str, usage: str, ends: type[BaseException]) -> None:
    with pytest.raises(ends) as ended:
        real_gemini.unanswered(said, lambda: usage)
    assert said in str(ended.value)
