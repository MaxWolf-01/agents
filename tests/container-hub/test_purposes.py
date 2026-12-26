"""What the hub says of the last sorting of the agents' hours by purpose, and when it starts one."""

import json
import os
import subprocess
from collections.abc import Callable

import pytest

import fakes
from fakes import InProcess, page

RUNS = {"pid": os.getpid(), "started": fakes.started(), "at": 1}
"""A sorting under way, as its state file has it: this test's own process."""
SORTED = {"at": 1, "runs": {"worker": 2, "session": 1}}


def kept(w: InProcess, text: str) -> None:
    page(w.home / ".local/state/sort-purposes/state.json", text)


def never(*_, **__) -> None:
    raise AssertionError("a sorting was started")


def ends(status: int, stderr: str = "") -> Callable:
    """A run of the command that ends so, once it was asked for as the option names it."""
    def run(args: list[str], **_) -> subprocess.CompletedProcess:
        assert args == ["start", "it now"]
        return subprocess.CompletedProcess(args, status, "", stderr)
    return run


def cannot(*_, **__) -> None:
    raise FileNotFoundError("no such command")


def test_a_host_that_never_sorted_and_starts_no_sorting_says_nothing_of_one(w: InProcess) -> None:
    assert w.hub.purposes_state() is None
    kept(w, "{torn")
    assert w.hub.purposes_state() is None
    status, said = w.hub.sort_purposes(never)
    assert status == 409 and "--sort-purposes" in said["error"]


def test_the_last_sorting_shows_on_a_host_that_starts_none(w: InProcess) -> None:
    kept(w, json.dumps({"result": SORTED}))
    assert w.hub.purposes_state() == {"result": SORTED, "failed": None, "running": None, "can_sort": False}


def test_a_second_sorting_is_refused_while_one_runs(w: InProcess) -> None:
    w.hub.SORT_PURPOSES = "start 'it now'"
    kept(w, json.dumps({"result": SORTED, "running": RUNS}))
    assert w.hub.purposes_state() == {"result": SORTED, "failed": None, "running": RUNS, "can_sort": True}
    assert w.hub.sort_purposes(never) == (409, {"error": "a sorting is under way"})


@pytest.mark.parametrize("gone", [{"started": "1"}, {"pid": fakes.NO_PROCESS}], ids=["its pid another process's", "its process gone"])
def test_a_sorting_killed_before_it_could_say_so_holds_up_no_other(w: InProcess, gone: dict) -> None:
    w.hub.SORT_PURPOSES = "start 'it now'"
    kept(w, json.dumps({"running": RUNS | gone}))
    assert w.hub.purposes_state()["running"] is None
    assert w.hub.sort_purposes(ends(0)) == (200, {"ok": True})


@pytest.mark.parametrize(("run", "why"), [(ends(1, "Unit not found.\n"), "Unit not found."), (cannot, "no such command")])
def test_a_sorting_that_does_not_start_says_why(w: InProcess, run: Callable, why: str) -> None:
    w.hub.SORT_PURPOSES = "start 'it now'"
    assert w.hub.sort_purposes(run) == (502, {"error": f"the sorting did not start: {why}"})


def test_the_rail_has_the_agent_hours_with_what_they_were_for(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    """The hub before kept a sorting under way with its hours, which this one, on a host that sorts none now, no longer shows."""
    counted = {"at": 1, "purposes": {"running": RUNS}}
    monkeypatch.setattr(w.hub, "agent_hours", lambda: counted)
    assert w.hub.hub_view()["agent_hours"] == {"at": 1, "purposes": None}
    kept(w, json.dumps({"result": SORTED}))
    assert w.hub.read_changed(None)[0]["agent_hours"]["purposes"]["result"] == SORTED
