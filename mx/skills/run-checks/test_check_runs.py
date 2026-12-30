"""Which run comes next and what the runs say together, by the ticket's rules: a test runs where its need is met, a run
says which tests went where, and it fails, naming them, where no machine has what one needs."""

import json

import pytest

from check_runs import (NO_RESULT, SILENT, Needing, Next, Run, Try, beaten, chosen, held_to, next_run, next_silence, offered, reported,
                        summary, verdict, wanted)

FORWARD, VM, SHELL = Needing("t.py::forward", ("gpu",)), Needing("t.py::vm", ("kvm",)), Needing("t.py::shell", ("claude-shell",))


def test_the_tests_a_machine_left_run_where_the_first_of_them_can_until_each_had_its_turn() -> None:
    assert next_run(["mem=8G"], []) == Next(("mem=8G",))
    first = Run("agent@pc", left=(FORWARD, VM, SHELL))
    assert next_run(["mem=8G", "nix"], [first]) == Next(("gpu", "nix"), (FORWARD, VM, SHELL)), "8G is what every test together takes"
    assert next_run(["mem=2G"], [first]).needs == ("gpu", "mem=2G")
    assert next_run(["mem=16G"], [Run("agent@pc", left=(Needing("t.py::big", ("mem=12G",)),))]).needs == ("mem=12G",)
    took_two = Run("agent@xmg19", only=(FORWARD, VM, SHELL), left=(SHELL,), ran=(FORWARD.id, VM.id))
    assert next_run([], [first, took_two]) == Next(("claude-shell",), (SHELL,))
    assert next_run([], [first, took_two, Run("", only=(SHELL,))]) is None
    assert next_run([], [first, Run("agent@xmg19", only=(FORWARD, VM), left=(FORWARD,), ran=(VM.id,))]) == Next(("claude-shell",), (SHELL,)), \
        "one its own machine left again is not sent round for good"
    pair = Needing("t.py::both", ("gpu", "kvm"))
    assert next_run([], [Run("agent@pc", left=(FORWARD, pair, VM)), Run("", only=(FORWARD, pair, VM))]) == Next(("kvm",), (VM,)), \
        "a need no machine met is waited for once"


@pytest.mark.parametrize(("runs", "exits"), [
    pytest.param([Run("a@b", here=(VM,))], 0, id="passed"),
    pytest.param([Run("a@b", 2)], 2, id="the command's own status"),
    pytest.param([Run("a@b", left=(VM,)), Run("c@d", 5, only=(VM,), ran=(VM.id,))], 5, id="a later run's status"),
    pytest.param([Run("a@b", left=(VM,)), Run("c@d", only=(VM,), ran=(VM.id,))], 0, id="a test left ran elsewhere"),
    pytest.param([Run("a@b", left=(VM,)), Run("", only=(VM,))], 1, id="a test left found no machine"),
    pytest.param([Run("a@b", left=(VM,)), Run("c@d", only=(VM,))], 1, id="a test left never ran, though its run passed"),
    pytest.param([Run("a@b", left=(VM,)), Run("c@d", only=(VM,), skipped=((VM.id, "no sign-in"),))], 0, id="a test left skipped itself elsewhere"),
    pytest.param([Run("")], NO_RESULT, id="no machine for the command"),
])
def test_a_call_exits_as_the_command_did_and_fails_where_a_test_ran_nowhere(runs: list[Run], exits: int) -> None:
    assert verdict(runs) == exits
    assert next_run([], [Run("")]) is None


def test_the_end_says_which_tests_went_where() -> None:
    runs = [Run("agent@pc", 0, "/1.log", here=(VM,), left=(FORWARD, SHELL), skipped=(("t.py::login", "no sign-in"),)),
            Run("agent@xmg19", 1, "/2.log", only=(FORWARD, SHELL), left=(SHELL,), ran=(FORWARD.id,)),
            Run("", only=(SHELL,))]
    assert summary(runs) == [
        "agent@pc ran everything but 2 tests it left and exited 0, its output in /1.log",
        "  ran there: t.py::vm (needs kvm)",
        "  skipped there: t.py::login: no sign-in",
        "agent@xmg19 ran 2 tests an earlier machine left and exited 1, its output in /2.log",
        "  ran there: t.py::forward (needs gpu)",
        "  ran nowhere: t.py::shell (needs claude-shell)"]


def test_a_gpu_is_offered_to_the_run_that_holds_its_queue_alone_and_memory_up_to_what_the_run_is_held_to() -> None:
    assert offered([], ["gpu", "kvm"], 22) == ["kvm", "mem=22G"]
    assert offered(["gpu", "mem=8G"], ["gpu", "kvm"], 22) == ["gpu", "kvm", "mem=8G"]
    assert offered([], ["kvm"], None) == ["kvm"]
    assert held_to(["mem=4G", "gpu", "mem=12G"]) == 12


def test_a_report_counts_a_test_two_pytests_of_the_command_collected_once() -> None:
    lines = [dict(test=VM.id, needs=["kvm"], here=True), dict(test=FORWARD.id, needs=["gpu"], here=False), dict(test="t.py::own", skipped="why"),
             dict(test=SHELL.id, ran=True), dict(test="t.py::other", ran=True)]
    assert reported("".join(json.dumps(line) + "\n" for line in lines * 2), [SHELL]) == dict(
        here=(VM,), left=(FORWARD,), ran=(SHELL.id,), skipped=(("t.py::own", "why"),))


# --- the machines a run is tried on


def test_another_machine_is_wanted_while_none_that_answers_runs_it_and_at_once_while_one_only_waits() -> None:
    waits, runs = Try("a", "waits"), Try("b", "runs")
    lost = Try("c", "runs", silent=0)
    assert wanted([], 0) == wanted([lost], SILENT) == "any"
    assert wanted([waits], 0) == wanted([waits, lost], SILENT) == "at once"
    assert wanted([lost], SILENT - 1) is wanted([waits, runs], 0) is wanted([waits, Try("d", "sent")], 0) is None
    assert next_silence([lost, waits], 50) == SILENT - 50 and next_silence([lost], SILENT) is next_silence([runs], 0) is None


def test_a_run_starts_on_the_best_machine_that_is_up_and_new_to_it_and_beside_a_waiting_one_only_with_room() -> None:
    down, full, free = (dict(target=name, state=state, refusal=refusal) for name, state, refusal in (("a", "unreachable", "down"), ("b", "up", "no room"), ("c", "up", None)))
    assert chosen([down, full, free], (), "any") == full and chosen([down, full, free], (), "at once") == free
    assert chosen([down, full, free], ("b", "c"), "any") is None


def test_the_start_on_a_machine_that_answers_beats_every_machine_that_has_not_started() -> None:
    waits, runs, also = Try("a", "waits"), Try("b", "runs"), Try("c", "runs", silent=0)
    assert beaten([waits, runs, also], SILENT) == [waits]
    assert beaten([waits, also], SILENT) == beaten([waits], 0) == []
