"""Checks for the table `dispatch ps` prints and `ps --follow` redraws, and for how a worker is named.
Run: pytest test_dispatch_table.py

One seam: `dispatch_table.py`'s functions, on rows as `dispatch-ps` prints them. The oracle is what
`ps` was asked for: a host that did not answer is a row, a worker resolves exactly and a slug held
twice resolves to nothing, and what a follow draws is what ps prints at that moment.
"""

import re

import pytest

import dispatch_table
from dispatch_table import backoff, fit, fleet_change, following, last_lines, size, table, worker_named
from landing import Died

HERE, FAR = "agent@here", "agent@far"


def row(slug: str, state: str = "running", age: int | str = 60, idle: int | str = 5, host: str = HERE, base: str = "agents/master",
        pane: str = "y", detail: str = "working") -> str:
    return f"{host}\t{base}\t{slug}\t{state}\t{age}\t{idle}\tdispatch-{base.split('/')[0]}-{slug}\t{pane}\t{detail}"


def exited(slug: str, detail: str = "exit=0 report=yes", **given: object) -> str:
    return row(slug, "exited", 7200, 7200, detail=detail, **given)


def tickets(drawn: str) -> list[str]:
    return [line.split()[2] for line in drawn.splitlines()[1:-2]]


def test_the_table_names_its_columns_and_the_worker() -> None:
    header, worker, gap, tally = table([exited("hypofuzz-default")], 0, False).splitlines()
    assert header.split() == ["HOST", "BASE", "TICKET", "STATE", "AGE", "IDLE", "DETAIL"]
    assert worker.split() == [HERE, "agents/master", "hypofuzz-default", "exited", "2h", "2h", "exit=0", "report=yes"]
    assert (gap, tally) == ("", "0 running  1 exited"), "running and exited hold their places at zero"


def test_a_table_with_no_workers_says_so_and_a_narrow_one_is_cut_to_the_width() -> None:
    assert table([], 0, False) == "no workers"
    assert table([row("warm-preset")], 20, False).splitlines()[1] == f"{HERE}  agents/master"[:20]
    assert max(map(len, table([row("warm-preset", detail="x" * 200)], 90, False).splitlines())) == 90


def test_the_running_workers_come_first_and_the_exited_ones_last_with_what_was_not_read_between() -> None:
    drawn = table([row("aaa", "exited", age=0, idle=0), dispatch_table.unanswered("agent@off", 255), row("zzz", host="zz@far")], 0, False)
    assert [line.split()[3] for line in drawn.splitlines()[1:-2]] == ["running", "unreachable", "exited"]
    assert drawn.splitlines()[-1] == "1 running  1 exited  1 unreachable"


def test_within_a_state_the_youngest_worker_comes_first_then_the_least_idle() -> None:
    drawn = table([row("aaa-old", age=9000), row("bbb-quiet", idle=50), row("zzz-new"), row("ccc-unread", age="-")], 0, False)
    assert tickets(drawn) == ["ccc-unread", "zzz-new", "bbb-quiet", "aaa-old"]


@pytest.mark.parametrize("seconds, shown", [("59", "59s"), ("60", "1m"), ("3599", "59m"), ("3600", "1h"), ("86399", "23h"), ("86400", "1d"), ("-", "-")])
def test_an_age_is_shown_in_its_largest_whole_unit(seconds: str, shown: str) -> None:
    assert dispatch_table.ago(seconds) == shown


def test_a_worker_silent_for_a_quarter_hour_and_a_broken_row_are_painted_apart() -> None:
    drawn = table([row("quiet-one", idle=900), row("busy-one", idle=899), exited("old-one"), row("lost-one", "gone")], 90, True)
    lines = {re.sub(r"\x1b\[[0-9;]*m", "", line).split()[2]: line for line in drawn.splitlines()[1:-2]}
    assert "\x1b[33m15m" in lines["quiet-one"].replace(" ", "") and "\x1b[33m" not in lines["busy-one"]
    assert "\x1b[1;32mrunning" in lines["busy-one"] and "\x1b[1;31mgone" in lines["lost-one"] and lines["old-one"].startswith("\x1b[2m")
    assert drawn.startswith("\x1b[1m") and "\x1b[1;32m2 running\x1b[0m" in drawn
    assert "\x1b[" not in table([row("busy-one")], 90, False)


# ---- fitted to a screen ----------------------------------------------------------


def test_a_table_taller_than_the_screen_folds_its_exited_workers_first() -> None:
    """Ten of one base that exited cleanly, which a screen 100 wide holds in two lines under TICKET,
    below the running one, the one that failed and the one that left no report."""
    rows = [*(exited(f"ticket-{n}") for n in range(10)), exited("broke-one", "exit=1 report=yes"), exited("mute-one", "exit=0 report=no"), row("busy-one")]
    drawn = fit(table(rows, 100, False), rows, 100, 9, False).splitlines()
    assert [line.split()[2] for line in drawn[1:4]] == ["busy-one", "broke-one", "mute-one"]
    under = drawn[0].index("TICKET")
    assert drawn[4] == " " * under + "exited, each beside its IDLE"
    assert drawn[5][:under].split() == [HERE, "agents/master"] and not drawn[6][:under].strip()
    assert re.findall(r"ticket-\d 2h", drawn[5] + drawn[6]) == [f"ticket-{n} 2h" for n in range(10)]
    assert drawn[7:] == ["", "1 running  12 exited"]


def test_a_table_the_fold_leaves_too_tall_is_cut_between_its_header_and_tally() -> None:
    rows = [row(f"ticket-{n}") for n in range(10)]
    whole = table(rows, 0, False)
    assert fit(whole, rows, 0, 13, False) == whole and fit(whole, rows, 0, 4, False) == whole, "it fits, or no cut would"
    lines = whole.splitlines()
    assert fit(whole, rows, 0, 8, False).splitlines() == [*lines[:5], "(6 more rows than the screen holds)", *lines[-2:]]


@pytest.mark.parametrize("terminal, env, cut_to", [
    ((80, 24), {"COLUMNS": "90"}, (80, 24)), (None, {"COLUMNS": "90", "LINES": "9"}, (90, 9)), (None, {"COLUMNS": "wide"}, (0, 0))])
def test_a_table_is_cut_to_the_terminal_else_to_what_watch_says(terminal: tuple[int, int] | None, env: dict[str, str], cut_to: tuple[int, int]) -> None:
    assert size(terminal, env) == cut_to


# ---- following ---------------------------------------------------------------------


def test_a_frames_ages_count_on_until_the_next_and_a_host_with_none_is_connecting() -> None:
    frames = {HERE: (1000, [row("busy-one", age=35, idle="-"), dispatch_table.unanswered(HERE, 1)])}
    drawn = following(["the register's row"], [HERE, FAR], frames, 1025)
    assert drawn == ["the register's row", row("busy-one", age=60, idle="-"), dispatch_table.unanswered(HERE, 1),
                     dispatch_table.host_row(FAR, "connecting", "no answer yet")]


def test_a_host_leaves_a_follow_with_the_register_and_none_does_while_the_register_fails() -> None:
    assert fleet_change([], [HERE, "agent@new"], [HERE, FAR]) == ([FAR], ["agent@new"])
    assert fleet_change(["incomplete"], [HERE, "agent@new"], [HERE, FAR]) == ([], ["agent@new"])


@pytest.mark.parametrize(("delay", "held", "then"), [
    (None, 0, 2), (2, 0, 4), (4, 59, 8), (16, 3, 32), (32, 3, 60), (60, 3, 60), (60, 60, 2),
])
def test_the_backoff_doubles_up_to_a_minute_and_starts_over_after_a_connection_that_held_one(delay: int | None, held: int, then: int) -> None:
    assert backoff(delay, held) == then


# ---- naming a worker -----------------------------------------------------------------


NAMED = [row("hypofuzz-default"), row("01", base="jarvis/main"), dispatch_table.unanswered("agent@off", 255)]


@pytest.mark.parametrize("asked", ["hypofuzz-default", "dispatch-agents-hypofuzz-default", f"{HERE}/hypofuzz-default",
                                   f"{HERE}/dispatch-agents-hypofuzz-default"])
def test_every_way_of_naming_one_worker(asked: str) -> None:
    assert "\t".join(worker_named(asked, "peek", NAMED, [])) == NAMED[0]


@pytest.mark.parametrize("asked", ["hypofuzz", "hypofuzz-defaul", "dispatch-agents-hypofuzz", "agents/master/hypofuzz-default", "1", "-"])
def test_a_fragment_of_a_worker_names_none(asked: str) -> None:
    with pytest.raises(Died) as said:
        worker_named(asked, "peek", NAMED, [])
    assert str(said.value) == f"no worker called `{asked}`; `dispatch ps` lists them"
    with pytest.raises(Died, match="on the hosts that answered; agent@off did not"):
        worker_named(asked, "peek", NAMED, ["agent@off"])


def test_a_slug_held_twice_lists_the_form_that_names_each_alone() -> None:
    twice = [row("light"), row("light", host=FAR), row("light", host=FAR, base="jarvis/main")]
    with pytest.raises(Died) as said:
        worker_named("light", "attach", twice, [])
    assert str(said.value).splitlines() == [
        "`light` is 3 workers; name the one you mean:",
        f"  {HERE}  agents/master  dispatch attach {HERE}/light",
        f"  {FAR}  agents/master  dispatch attach {FAR}/dispatch-agents-light",
        f"  {FAR}  jarvis/main  dispatch attach {FAR}/dispatch-jarvis-light"]


def test_a_worker_whose_session_is_gone_is_not_attached_to() -> None:
    with pytest.raises(Died, match=f"light on {HERE} is exited and its tmux session is gone"):
        worker_named("light", "attach", [row("light", "exited", pane="n")], [])


@pytest.mark.parametrize("pane, count, lines", [
    ("1\n2\n3\n\n\n", 2, ["2", "3"]), ("1\n\n3\n\n", 2, ["", "3"]), ("1\n", 9, ["1"]), ("\n\n", 3, []), ("1\n2\n", 0, [])])
def test_the_last_lines_of_a_pane_are_the_last_written_whatever_blank_rows_the_screen_ends_in(pane: str, count: int, lines: list[str]) -> None:
    assert last_lines(pane, count) == lines


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
