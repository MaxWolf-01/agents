"""The list of what files may miss in `make coverage` (tools/may_miss.py): what a change to it may not raise, what a run is
held to, and that every Python script is measured."""

import json
import subprocess
from pathlib import Path

import pytest

import may_miss

HUB, HOSTS, DISK, UNITS = "mx/bin/container-hub", "mx/bin/hosts", "mx/hub/disk_watch.py", "mx/hub/units.py"


@pytest.mark.parametrize(("base", "tree", "said"), [
    ({HUB: 90, HOSTS: 10}, {HUB: 90, HOSTS: 10}, []),
    ({HUB: 90, HOSTS: 10}, {HUB: 80}, []),
    ({HUB: 90}, {HUB: 60, DISK: 20, UNITS: 10}, []),
    ({HUB: 90}, {DISK: 60, UNITS: 30}, []),
    ({HUB: 90}, {HUB: 70, DISK: 21}, [f"the list's sum: 91, up from 90, with {DISK} new on it"]),
    ({HUB: 90}, {HUB: 90, DISK: 1}, [f"the list's sum: 91, up from 90, with {DISK} new on it"]),
    ({HUB: 90, HOSTS: 10}, {HUB: 80, HOSTS: 11}, [f"{HOSTS}: may miss 11, up from 10"]),
    ({HUB: 90}, {HUB: 91}, [f"{HUB}: may miss 91, up from 90", "the list's sum: 91, up from 90"]),
], ids=["as it was", "less", "a split file hands its number on", "a split file is gone", "a split file hands on more than it had",
        "a new name that takes from none", "one takes from another", "more"])
def test_the_sum_only_falls_and_no_file_on_the_list_may_miss_more(base: dict[str, int], tree: dict[str, int], said: list[str]) -> None:
    assert may_miss.raised(base, tree) == said


@pytest.mark.parametrize(("lines", "branches", "over", "lower"), [
    (8, 2, [], []),
    (9, 2, [f"{HUB}: misses 11 lines and branches, and may miss 10"], []),
    (8, 3, [f"{HUB}: misses 11 lines and branches, and may miss 10"], []),
    (7, 2, [], [f"{HUB}: misses 9 and may miss 10: write 9 in tools/may_miss.toml"]),
    (0, 0, [], [f"{HUB}: misses 0 and may miss 10: take it off tools/may_miss.toml"]),
], ids=["its number", "a line more", "a branch more", "a line less", "none"])
def test_a_listed_file_is_held_to_its_number(lines: int, branches: int, over: list[str], lower: list[str]) -> None:
    misses = may_miss.missed({"files": {HUB: {"summary": {"missing_lines": lines, "num_partial_branches": branches}}}})
    assert (may_miss.over({HUB: 10}, misses), may_miss.lower({HUB: 10}, misses)) == (over, lower)


def test_a_file_off_the_list_may_miss_nothing() -> None:
    assert may_miss.over({HUB: 10}, {HUB: 10, DISK: 1, UNITS: 0}) == [f"{DISK}: misses 1 lines and branches, and may miss 0"]


def test_a_script_nothing_ran_is_unmeasured_unless_it_is_left_out() -> None:
    assert may_miss.unmeasured([HUB, HOSTS, "mx/bin/tre"], {HUB: 0}, ["*/test_*.py", "mx/bin/tre"]) == {HOSTS}


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_check_reads_the_list_here_and_where_the_branch_left_its_base(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, capture_output=True, check=True)

    def write(name: str, text: str = "") -> None:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)

    def listed(misses: int, held_by: str = "tests/hub/*.test") -> None:
        write(may_miss.LIST, f'["{HUB}"]\nmisses = {misses}\nheld_by = {json.dumps([held_by] if held_by else [])}\n')

    def commit() -> None:
        git("add", ".")
        git("commit", "-qm", "x")

    def checked() -> tuple[int, list[str]]:
        return may_miss.checked(tmp_path, "trunk"), [line.partition(": ")[2] for line in capsys.readouterr().out.splitlines() if ": " in line]

    git("init", "-qb", "trunk")
    write(HUB, "#!/usr/bin/env -S uv run --script\n")
    write("mx/bin/job", "#!/usr/bin/env bash\n")
    write("tests/hub/server.test")
    commit()
    git("checkout", "-qb", "work")
    listed(10)
    commit()
    assert checked() == (0, ["nothing compared, since trunk was without the list where this branch left it"])
    git("branch", "-f", "trunk", "work")
    assert checked() == (0, [])
    git("checkout", "-q", "trunk")
    listed(9)
    commit()
    git("checkout", "-q", "work")
    assert checked() == (0, []), "a number master lowered since is none this branch raised"
    listed(11)
    assert checked() == (1, [f"{HUB}: may miss 11, up from 10", "the list's sum: 11, up from 10"]), "not committed yet"
    listed(10, held_by="")
    assert checked() == (1, [f"{HUB}: held_by names no check that holds what it misses"])
    listed(10, held_by="tests/gone.test")
    assert checked() == (1, [f"{HUB}: held_by names tests/gone.test, which is no file"])
    listed(10)
    (tmp_path / HUB).unlink()
    assert checked() == (1, [f"{HUB}: no such file"])


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_run_is_held_to_the_list_and_to_every_script(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name, text in {
        ".coveragerc": "[run]\nsource =\n    mx\n    bin\n[report]\nomit =\n    # a note\n    mx/bin/tre\n",
        may_miss.LIST: f'["{HUB}"]\nmisses = 10\nheld_by = ["x"]\n',
        HUB: "#!/usr/bin/env -S uv run --script\n", "bin/new": "#!/usr/bin/env python3\n", "mx/bin/tre": "#!/usr/bin/env python3\n", "mx/bin/job": "#!/bin/sh\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)

    def held(**misses: int) -> tuple[int, str]:
        files = {name: {"summary": {"missing_lines": n, "num_partial_branches": 0}} for name, n in misses.items()}
        return may_miss.held(tmp_path, {"files": files}), capsys.readouterr().out

    code, said = held(**{HUB: 10, "bin/new": 0})
    assert code == 0 and "1 files miss no more than the 10" in said
    code, said = held(**{HUB: 9, "bin/new": 0})
    assert code == 0 and "write 9 in" in said, "a number that could be lower fails nothing"
    assert held(**{HUB: 11, "bin/new": 0}) == (1, f"{HUB}: misses 11 lines and branches, and may miss 10\n")
    assert held(**{HUB: 10}) == (1, "bin/new: no fast test runs it, so nothing measured it\n")
    assert held(**{"bin/new": 0}) == (1, f"{HUB}: no fast test runs it, so nothing measured it\n")
