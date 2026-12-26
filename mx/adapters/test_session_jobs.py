"""Which running jobs each running session has. Run: make test, or pytest on this file."""

import pytest

from session_jobs import Held, session_jobs


def address(session: str, pid: int, started: str = "100") -> dict:
    return {"session": session, "pid": pid, "started": started}


def job(name: str, session: str | None, pid: int = 0, origin: dict | None = None) -> dict:
    return {"job": name, "session": session, "origin": origin, "agent": address(session, pid) if session and pid else None}


def had(jobs: list[dict], *held: tuple[str, int, str | None]) -> dict[str, list[str]]:
    return {session: [f"{j['job']}{'' if j['tells'] else ' (untold)'}" for j in of]
            for session, of in session_jobs(jobs, [Held(*h) for h in held]).items()}


def test_a_session_has_the_jobs_it_and_the_agents_spawned_for_it_started() -> None:
    jobs = [job("build", "main", 7), job("survey", "sub", 8, origin=address("main", 7)), job("other", "stranger", 9), job("shell", None)]
    found = had(jobs, ("main", 7, "100"), ("idle", 6, "100"))
    assert (found["main"], "idle" in found) == (["build", "survey (untold)"], False)


def test_a_cleared_session_keeps_its_jobs_under_its_new_id() -> None:
    jobs = [job("build", "old", 7), job("survey", "sub", 8, origin=address("old", 7)), job("since", "new", 7)]
    assert had(jobs, ("new", 7, "100")) == {"new": ["build", "survey (untold)", "since"], "sub": ["survey"]}


def test_a_cleared_session_keeps_the_job_of_an_agent_spawned_before_with_none_of_its_own_running() -> None:
    survey = job("survey", "sub", 8, origin=address("old", 7))
    assert had([survey], ("new", 7, "100"))["new"] == ["survey (untold)"]
    assert "new" not in had([survey], ("new", 7, "999")), "a later process with its pid"


def test_an_ended_session_has_its_jobs_that_run_on_and_those_of_an_agent_whose_spawner_is_known_by_id_alone() -> None:
    assert had([job("build", "ended", 7), job("survey", "sub", 8, origin={"session": "ended"})])["ended"] == ["build", "survey (untold)"]


def test_a_cleared_session_resumed_beside_its_successor_leaves_it_the_jobs_its_process_started() -> None:
    jobs = [job("before", "old", 7), job("resumed", "old", 9)]
    assert had(jobs, ("new", 7, "100"), ("old", 9, "100")) == {"new": ["before"], "old": ["resumed"]}


def test_a_session_resumed_in_another_process_has_the_jobs_of_the_one_that_ended() -> None:
    assert had([job("build", "main", 7), job("unknown", "main")], ("main", 9, "100")) == {"main": ["build", "unknown"]}


@pytest.mark.parametrize("began, sessions", [("100", ["new"]), ("999", ["old"]), (None, ["new"])], ids=["its own", "a later process's", "not known"])
def test_a_job_goes_by_its_starters_pid_only_while_that_is_the_same_process(began: str | None, sessions: list[str]) -> None:
    assert list(had([job("build", "old", 7)], ("new", 7, began))) == sessions
