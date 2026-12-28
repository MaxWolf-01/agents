"""What the hub says of the ranking of what waits on the user, and when it asks for one."""

import json
import os
import subprocess
from collections.abc import Callable

import pytest

import fakes
from fakes import InProcess, page

KEPT = {"pid": os.getpid(), "started": fakes.started(), "last": 1000, "next": 4000, "running": False, "every": 3000}
"""How the ranking stands, as what ranks keeps it: this test's own process."""


@pytest.fixture
def ranks(w: InProcess) -> InProcess:
    """A hub that reads judgments and can have what waits ranked."""
    w.hub.queue.judgments_file, w.hub.queue.rank_command = w.home / "hv/judgments.json", "rank 'it now'"
    return w


def kept(w: InProcess, text: str) -> None:
    page(w.home / "hv/ranking.json", text)


def never(*_, **__) -> None:
    raise AssertionError("a ranking was asked for")


def ends(status: int, stderr: str = "") -> Callable:
    """A run of the command that ends so, once it was asked for as the option names it."""
    def run(args: list[str], **_) -> subprocess.CompletedProcess:
        assert args == ["rank", "it now"]
        return subprocess.CompletedProcess(args, status, "", stderr)
    return run


def cannot(*_, **__) -> None:
    raise FileNotFoundError("no such command")


@pytest.mark.parametrize("lacks", ["rank_command", "judgments_file"])
def test_a_hub_that_can_ask_for_no_ranking_says_nothing_of_one(ranks: InProcess, lacks: str) -> None:
    kept(ranks, json.dumps(KEPT))
    setattr(ranks.hub.queue, lacks, None)
    assert ranks.hub.units.hub_view()["ranking"] is None
    status, said = ranks.hub.queue.rank(never)
    assert status == 409 and "--rank" in said["error"]


def test_the_ranking_shows_as_what_ranks_keeps_it_and_a_second_is_refused_while_one_runs(ranks: InProcess) -> None:
    kept(ranks, json.dumps(KEPT))
    shown = {k: v for k, v in KEPT.items() if k != "started"} | {"on": True}
    assert ranks.hub.units.hub_view()["ranking"] == shown
    assert ranks.hub.queue.rank(ends(0)) == (200, {"ok": True})
    kept(ranks, json.dumps(KEPT | {"running": True}))
    assert ranks.hub.queue.ranking() == shown | {"running": True}
    assert ranks.hub.queue.rank(never) == (409, {"error": "a ranking is under way"})


@pytest.mark.parametrize("text", [json.dumps(KEPT | {"running": True, "started": "1"}), json.dumps(KEPT | {"running": True, "pid": fakes.NO_PROCESS}), "{torn", None],
                         ids=["its pid another process's", "its process gone", "a torn file", "no file yet"])
def test_what_ranks_is_off_once_its_process_is_gone_and_a_press_starts_it(ranks: InProcess, text: str | None) -> None:
    if text is not None:
        kept(ranks, text)
    ranking = ranks.hub.queue.ranking()
    assert (ranking["on"], ranking["running"]) == (False, False)
    assert ranks.hub.queue.rank(ends(0)) == (200, {"ok": True})


@pytest.mark.parametrize(("run", "why"), [(ends(1, "hv: no tmux server\n"), "hv: no tmux server"), (cannot, "no such command")])
def test_a_ranking_that_cannot_be_asked_for_says_why(ranks: InProcess, run: Callable, why: str) -> None:
    assert ranks.hub.queue.rank(run) == (502, {"error": why})
