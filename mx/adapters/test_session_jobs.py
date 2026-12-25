"""Which running jobs each running session has. Run: make test, or pytest on this file."""

import pytest

from session_jobs import Held, session_jobs, watches


def job(name: str, session: str | None, pid: int = 0, started: str = "100", origin: str | None = None) -> dict:
    return {"job": name, "session": session, "origin": origin, "agent": {"pid": pid, "started": started} if pid else None}


def had(jobs: list[dict], *held: tuple[str, int, str | None]) -> dict[str, list[str]]:
    return {session: [f"{j['job']}{'' if j['tells'] else ' (untold)'}" for j in of]
            for session, of in session_jobs(jobs, [Held(*h) for h in held]).items()}


def test_a_session_has_the_jobs_it_and_the_agents_spawned_for_it_started() -> None:
    jobs = [job("build", "main", 7), job("survey", "sub", 8, origin="main"), job("other", "stranger", 9), job("shell", None)]
    assert had(jobs, ("main", 7, "100"), ("idle", 6, "100")) == {"main": ["build", "survey (untold)"]}


def test_a_cleared_session_keeps_its_jobs_under_its_new_id() -> None:
    jobs = [job("build", "old", 7), job("survey", "sub", 8, origin="old"), job("since", "new", 7)]
    assert had(jobs, ("new", 7, "100")) == {"new": ["build", "survey (untold)", "since"]}


def test_a_cleared_session_resumed_beside_its_successor_leaves_it_the_jobs_its_process_started() -> None:
    jobs = [job("before", "old", 7), job("resumed", "old", 9)]
    assert had(jobs, ("new", 7, "100"), ("old", 9, "100")) == {"new": ["before"], "old": ["resumed"]}


def test_a_session_resumed_in_another_process_has_the_jobs_of_the_one_that_ended() -> None:
    assert had([job("build", "main", 7), job("unknown", "main")], ("main", 9, "100")) == {"main": ["build", "unknown"]}


@pytest.mark.parametrize("began, sessions", [("100", ["new"]), ("999", []), (None, ["new"])], ids=["its own", "a later process's", "not known"])
def test_a_job_goes_by_its_starters_pid_only_while_that_is_the_same_process(began: str | None, sessions: list[str]) -> None:
    assert list(had([job("build", "old", 7)], ("new", 7, began))) == sessions


@pytest.mark.parametrize("command, typed, watcher", [
    ("diffview a..b --watch --open", None, True),
    ("bash -c cd x && ./bin/diffview --watch", None, True),
    ("bash -c eval 'diffview --watch'", "diffview --watch", True),
    ("bash -c eval 'bash -lc \"cd x && diffview --watch\"'", "bash -lc 'cd x && diffview --watch'", True),
    ("bash -c eval 'nix develop -c sh -c \"tsc --watch\"'", 'nix develop -c sh -c "tsc --watch"', True),
    ("bash -c eval 'bash -c \"job wait build --watch ready\"'", "bash -c 'job wait build --watch ready'", False),
    ("make test", None, False),
    ("git commit -m 'the --watch flag'", "git commit -m 'the --watch flag'", False),
    ("job wait build --watch 'FAILED|passed; done' --deadline 600", None, False),
    ("bash -c eval 'job wait build --watch=ready'", "cd x; timeout 900 mx/bin/job wait build --watch=ready", False),
    ("dispatch wait backend --watch", None, False),
    ("job wait build; diffview --watch", None, True),
    ("job wait build\ndiffview --watch", None, True),
    ("echo it's on && job wait build --watch ready", None, False),
])
def test_a_command_that_watches_until_stopped_is_a_watcher_and_a_wait_is_a_run(command: str, typed: str | None, watcher: bool) -> None:
    assert watches({"command": command, "as": typed}) is watcher
