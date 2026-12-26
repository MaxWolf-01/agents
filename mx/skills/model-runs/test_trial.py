# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""What every trial on the user shares. Run: uv run test_trial.py

The seam is trial.py's functions. The oracle of the comparison is the textbook interval of a difference of two proportions.
"""

import sys
from math import sqrt

import pytest

from trial import apart, heads, told


def test_the_coin_falls_the_same_for_the_same_thing_and_half_and_half_over_many() -> None:
    """Another coin would move what a running trial has on record to the other side."""
    assert [heads(f"page {n}") for n in range(8)] == [True, True, True, True, True, True, True, True]
    assert 440 < sum(heads(f"page {n}") for n in range(1000)) < 560


def test_a_difference_of_shares_has_the_interval_of_two_proportions() -> None:
    """30 of 100 against 50 of 100: 20 points less, give or take 1.96 standard errors."""
    margin = 1.96 * sqrt(0.3 * 0.7 / 100 + 0.5 * 0.5 / 100)
    a, b = [True] * 30 + [False] * 70, [True] * 50 + [False] * 50
    difference, interval = apart(a, b)
    assert difference == pytest.approx(-0.2) and interval == pytest.approx((-0.2 - margin, -0.2 + margin))
    assert told(a, b, points=True) == "-20 points, 95% interval -33 to -7"
    assert told([1, 3], [4, 4]) == "-2.00, 95% interval -3.39 to -0.61"
    assert apart([], b) == (None, None) and told(a, []) == ""
    assert apart([1], [4, 2]) == (-2, None) and told([1], [4, 2]) == "-2.00, too few for an interval"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
