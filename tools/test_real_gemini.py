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


@pytest.mark.parametrize("usage, ends", [
    (left(gemini_5h=0), pytest.skip.Exception),
    (left(gemini_5h=0.004), pytest.skip.Exception),
    (left(gemini_weekly=0), pytest.skip.Exception),
    (RECORDED, pytest.fail.Exception),
    (left(gemini_5h=0.05), pytest.fail.Exception),
    (left(**{"3p_5h": 0, "3p_weekly": 0}), pytest.fail.Exception),
    ("", pytest.fail.Exception),
    ('{"status": "ERROR"}', pytest.fail.Exception),
], ids=["the five hours used up", "all but used up", "the week used up", "some left", "a twentieth left", "only the other models' used up", "agy broken", "agy's own error"])
def test_a_call_without_an_answer_is_excused_only_by_a_limit_agy_says_is_used_up(usage: str, ends: type[BaseException]) -> None:
    with pytest.raises(ends, match="no answer came"):
        real_gemini.unanswered("no answer came", usage)
