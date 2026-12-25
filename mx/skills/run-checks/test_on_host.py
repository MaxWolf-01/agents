"""A wait for a run on another machine, given what answers and the clock. That a repo and a run get there and back is
the checks of those who send them: test_placed.py, test_run_checks.py and test_dispatch.py."""

from collections.abc import Callable

import on_host


def test_a_wait_outlasts_a_connection_that_drops_after_hours_and_ends_after_an_hour_of_silence() -> None:
    now, tries = [0.0], []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    def ask(*seconds: float, then: str | None) -> Callable[[], str | None]:
        """Each connection holds so many seconds and drops; after those, every try has `then` for an answer."""
        held = iter(seconds)

        def one() -> str | None:
            tries.append(now[0])
            if (took := next(held, None)) is None:
                return then
            now[0] += took
            return None
        return one

    assert on_host.answer_of(ask(7200, 5, 7200, then="done\n0\n"), sleep, lambda: now[0]) == "done\n0\n"
    assert len(tries) == 4
    started = now[0]
    assert on_host.answer_of(ask(7200, then=None), sleep, lambda: now[0]) is None
    assert 3600 <= now[0] - started - 7200 <= 3720, "counted from when the connection dropped"
