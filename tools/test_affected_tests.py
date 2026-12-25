"""Which `.test` files `make test-affected` runs for a change."""

import pytest

import affected_tests


def reached(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], change: str) -> list[str]:
    monkeypatch.setattr(affected_tests, "changed", lambda base: {affected_tests.ROOT / change})
    affected_tests.main()
    return [line for line in capsys.readouterr().out.splitlines() if line.endswith(".test")]


@pytest.mark.parametrize(("change", "test"), [
    ("mx/skills/session-page/session_page.py", "tests/container-hub/decisions.test"),
    ("mx/skills/show/house-style/tokens.css", "tests/ratings/ratings.test"),
    ("bin/quota-spender", "tests/quota-spender.test"),
    ("tests/check.sh", "tests/job/job.test"),
])
def test_a_change_to_code_a_script_test_runs_reaches_it(monkeypatch, capsys, change: str, test: str) -> None:
    assert test in reached(monkeypatch, capsys, change)


def test_a_change_to_one_script_test_reaches_it_alone(monkeypatch, capsys) -> None:
    assert reached(monkeypatch, capsys, "tests/hosts/unlock.test") == ["tests/hosts/unlock.test"]


def test_a_skills_prose_reaches_none(monkeypatch, capsys) -> None:
    assert reached(monkeypatch, capsys, "mx/skills/tmux/SKILL.md") == []
