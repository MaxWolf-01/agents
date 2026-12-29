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
    assert w.hub.sources.purposes_state() is None
    kept(w, "{torn")
    assert w.hub.sources.purposes_state() is None
    status, said = w.hub.sources.sort_purposes(never)
    assert status == 409 and "--sort-purposes" in said["error"]


def test_the_last_sorting_shows_on_a_host_that_starts_none(w: InProcess) -> None:
    kept(w, json.dumps({"result": SORTED}))
    assert w.hub.sources.purposes_state() == {"result": SORTED, "failed": None, "running": None, "can_sort": False}


def test_a_second_sorting_is_refused_while_one_runs(w: InProcess) -> None:
    w.hub.sources.sort_command = "start 'it now'"
    kept(w, json.dumps({"result": SORTED, "running": RUNS}))
    assert w.hub.sources.purposes_state() == {"result": SORTED, "failed": None, "running": RUNS, "can_sort": True}
    assert w.hub.sources.sort_purposes(never) == (409, {"error": "a sorting is under way"})


@pytest.mark.parametrize("gone", [{"started": "1"}, {"pid": fakes.NO_PROCESS}], ids=["its pid another process's", "its process gone"])
def test_a_sorting_killed_before_it_could_say_so_holds_up_no_other(w: InProcess, gone: dict) -> None:
    w.hub.sources.sort_command = "start 'it now'"
    kept(w, json.dumps({"running": RUNS | gone}))
    assert w.hub.sources.purposes_state()["running"] is None
    assert w.hub.sources.sort_purposes(ends(0)) == (200, {"ok": True})


@pytest.mark.parametrize(("run", "why"), [(ends(1, "Unit not found.\n"), "Unit not found."), (cannot, "no such command")])
def test_a_sorting_that_does_not_start_says_why(w: InProcess, run: Callable, why: str) -> None:
    w.hub.sources.sort_command = "start 'it now'"
    assert w.hub.sources.sort_purposes(run) == (502, {"error": f"the sorting did not start: {why}"})


def test_a_hub_started_anew_shows_the_sorting_of_now_beside_the_hours_the_one_before_kept(w: InProcess) -> None:
    """Until it has counted itself."""
    w.hub.sources.read_agent_hours = lambda: {"at": 1}
    kept(w, json.dumps({"running": RUNS}))
    assert w.hub.units.hub_view()["agent_hours"]["purposes"]["running"] == RUNS
    w.hub.units.keep_read(None)

    def counting() -> None:
        raise RuntimeError("not counted yet")

    def shown() -> dict:
        hub = w.loaded(w.hub.kept.state)
        hub.units.take_up()
        hub.sources.read_agent_hours = counting
        return hub.units.read_changed(None)[0]["agent_hours"]

    kept(w, json.dumps({"result": SORTED}))
    assert shown() == {"at": 1, "purposes": {"result": SORTED, "failed": None, "running": None, "can_sort": False}}
    (w.home / ".local/state/sort-purposes/state.json").unlink()
    assert shown() == {"at": 1, "purposes": None}
