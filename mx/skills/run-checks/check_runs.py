"""What `run-checks` decides: which run comes next, given the ones that ended, and what they say together."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

NO_RESULT = 125  # `run-checks`' exit where no run gave the command's own, as `env` and `timeout` exit for a failure of theirs


@dataclass(frozen=True)
class Needing:
    id: str
    needs: tuple[str, ...]


@dataclass(frozen=True)
class Run:
    """The command on one machine, as it ended."""

    host: str
    """Empty where no machine took it."""

    status: int = 0
    log: str = ""
    only: tuple[Needing, ...] = ()
    """The tests it was for, the first of them the one its machine was chosen for; none for the first run, which is for all."""

    here: tuple[Needing, ...] = ()
    """Those naming a need that its machine met."""

    left: tuple[Needing, ...] = ()
    """Those whose need it did not."""

    ran: tuple[str, ...] = ()
    """Which of `only` ran."""

    skipped: tuple[tuple[str, str], ...] = ()
    """The tests that skipped themselves, each with its reason."""


@dataclass(frozen=True)
class Next:
    needs: tuple[str, ...]
    only: tuple[Needing, ...] = ()


def reported(report: str, only: Sequence[Needing]) -> dict:
    """What a run's report (`check_needs.py`) says, as `Run`'s fields. A test two pytests of the command collected counts once."""
    lines = [json.loads(line) for line in report.splitlines()]
    needing = {line["test"]: line for line in lines if "needs" in line}
    return dict(here=tuple(Needing(name, tuple(line["needs"])) for name, line in needing.items() if line["here"]),
                left=tuple(Needing(name, tuple(line["needs"])) for name, line in needing.items() if not line["here"]),
                ran=tuple(dict.fromkeys(line["test"] for line in lines if "ran" in line and line["test"] in {test.id for test in only})),
                skipped=tuple(dict.fromkeys((line["test"], line["skipped"]) for line in lines if "skipped" in line)))


def next_run(needs: Sequence[str], runs: Sequence[Run]) -> Next | None:
    """The run that is still to come: the first, for the command on a machine that offers `needs`, then one for the tests
    left, on a machine that offers what the first of them needs. Each test is a run's first once, so they end; where no
    machine took a run, none is asked for what its first test needed again."""
    if not runs:
        return Next(tuple(sorted(set(needs))))
    if not runs[0].host:
        return None
    settled = {name for run in runs for name in (*run.ran, *(name for name, _ in run.skipped), *(test.id for test in run.only[:1]))}
    refused = [set(run.only[0].needs) for run in runs if not run.host]
    left = tuple(test for test in runs[0].left if test.id not in settled and not any(needs <= set(test.needs) for needs in refused))
    return Next(tuple(sorted({*needs, *left[0].needs})), left) if left else None


def offered(needs: Sequence[str], offers: Sequence[str], most_gb: int | None) -> list[str]:
    """What a run placed for `needs` is told its machine offers. A GPU only where it was placed for one, since it then
    holds the GPU's queue, and a test that uses the GPU outside it crashes whatever runs there."""
    held = held_to(needs)
    memory = [f"mem={held or most_gb}G"] if held or most_gb else []
    return [word for word in offers if word != "gpu" or "gpu" in needs] + memory


def held_to(needs: Sequence[str]) -> int:
    """The GB of memory a run placed for `needs` may use, 0 where they name none."""
    return max((int(need[4:-1]) for need in needs if need.startswith("mem=")), default=0)


def unrun(runs: Sequence[Run]) -> list[Needing]:
    """The tests no machine ran, though the command asked for them."""
    ran = {name for run in runs for name in (*run.ran, *(name for name, _ in run.skipped))}
    return [test for test in (runs[0].left if runs else ()) if test.id not in ran]


def verdict(runs: Sequence[Run]) -> int:
    if not runs or not runs[0].host:
        return NO_RESULT
    return next((run.status for run in runs if run.status), 1 if unrun(runs) else 0)


def summary(runs: Sequence[Run]) -> list[str]:
    """Which tests went where, a line each."""
    lines = []
    for run in runs:
        if not run.host:
            continue
        what = f"{counted(len(run.only))} an earlier machine left" if run.only else "everything" + (f" but {counted(len(run.left))} it left" if run.left else "")
        lines.append(f"{run.host} ran {what} and exited {run.status}, its output in {run.log}")
        skipped = {name for name, _ in run.skipped}
        ran = [test for test in run.only if test.id in run.ran] if run.only else [test for test in run.here if test.id not in skipped]
        lines += [f"  ran there: {named(test)}" for test in ran]
        lines += [f"  skipped there: {name}: {why}" for name, why in run.skipped]
    return lines + [f"  ran nowhere: {named(test)}" for test in unrun(runs)]


def counted(tests: int) -> str:
    return f"{tests} test{'s' * (tests != 1)}"


def named(test: Needing) -> str:
    return f"{test.id} (needs {', '.join(test.needs)})"
