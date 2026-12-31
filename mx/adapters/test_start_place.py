"""Checks for where a session starts (`start_place.py`). Run: make test, or pytest on this file."""

from pathlib import Path

import pytest

from start_place import brought_up, machines_for_sessions


def test_a_new_session_starts_on_the_first_machine_listed_that_runs_sessions_else_here() -> None:
    listed = [{"name": "xmg19"}, {"name": "pc", "sessions": True}, {"name": "laptop", "sessions": True}]
    assert machines_for_sessions(listed, "laptop") == ["pc", "laptop"]
    assert machines_for_sessions([], "laptop") == machines_for_sessions([{"name": "xmg19"}], "laptop") == ["laptop"]


CLEAN = {"remote": (0, "origin"), "symbolic-ref": (0, "main"), "for-each-ref": (0, "origin/main origin refs/heads/main"), "fetch": (0, ""),
         "rev-list": (0, "0 2"), "merge": (0, "")}


@pytest.mark.parametrize(("git", "why"), [
    ({}, ""),
    ({"rev-list": (0, "3 0")}, ""),
    ({"remote": (128, "fatal: not a git repository (or any of the parent directories): .git")}, ""),
    ({"remote": (128, "fatal: bad config line 9")}, "git cannot read it (fatal: bad config line 9)"),
    ({"remote": (0, "")}, ""),
    ({"symbolic-ref": (1, "")}, "it is on no branch"),
    ({"for-each-ref": (0, "")}, "its branch main follows none of the remote's"),
    ({"fetch": (1, "no answer within 30 s")}, "origin could not be fetched (no answer within 30 s)"),
    ({"rev-list": (128, "bad revision")}, "how it stands against origin/main could not be read (bad revision)"),
    ({"rev-list": (0, "1 2")}, "main has 1 commit origin/main does not, and lacks 2 it has"),
    ({"merge": (1, "local changes to: lamp.py")}, "it lacks 2 commits of origin/main, and git would not merge them (local changes to: lamp.py)"),
])
def test_a_checkout_that_is_not_brought_up_to_date_says_what_kept_it_from_that(git: dict, why: str) -> None:
    said = brought_up(Path("/srv/ledger"), lambda command, *_: (CLEAN | git)[command])
    assert said == (why and f"/srv/ledger was not brought up to date with its remote: {why}")
