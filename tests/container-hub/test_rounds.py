"""What a round of the disk watch reads once something changed, and that a change to each value it keeps from one round to
the next reaches the rail. test_work_containers.py holds a hub that watched drawn changes to one started anew."""

import json
import os
import queue
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

import fakes
from fakes import InProcess, page
from hub.disk_watch import RETRY_FIRST
from hub.pages import PAGES
from hub.session.ownership import FORK_RECORD

ONE = "aaaaaaaa-0000-4000-8000-000000000001"
OTHER = "bbbbbbbb-0000-4000-8000-000000000002"


@pytest.fixture
def agent(w: InProcess) -> Iterator[Path]:
    """The agent repo two running sessions work in, each with a page and a commit on a ticket of its own, the hub listening."""
    alpha = w.repo("alpha", [("map-columns", None, ONE), ("csv-import", None, OTHER), ("unrelated", None, "")])
    for session, slug in ((ONE, "map-columns"), (OTHER, "csv-import")):
        w.registered(session, cwd=alpha)
        w.statusline(session, w.clock.now, context=(10, 1000))
        page(w.home / ".claude/projects/-alpha" / f"{session}.jsonl", fakes.transcript(session, alpha))
        w.opened(page(alpha / f"agent/show/{slug}/p.html"), session)
    assert w.hub.disk.watch.start()
    settled(w)
    yield alpha / "agent"
    w.hub.disk.watch.off("the test is done")


def transcript(w: InProcess, session: str, directory: str, cwd: Path) -> Path:
    """Another transcript of the session, its newest, in a project directory of its own."""
    path = page(w.home / ".claude/projects" / directory / f"{session}.jsonl", fakes.transcript(session, cwd))
    os.utime(path, (w.clock.now,) * 2)
    return path


def settled(w: InProcess) -> None:
    """Read until a read finds nothing: what a read first listens for is read once more, and so is what an answer came in for."""
    for _ in range(10):
        w.hub.disk.behind.settled(60)
        with fakes.Reads(w.hub) as read:
            w.rail()
        if read.heard == [set()] and not w.hub.disk.behind.asking:
            return
    raise AssertionError(f"every read finds something: {read.heard}")


def units_read(w: InProcess) -> set[str]:
    with fakes.Reads(w.hub) as read:
        w.rail()
        settled(w)
    return set(read)


@pytest.mark.parametrize("late", [False, True], ids=["answered at once", "answered later"])
def test_a_ticket_written_reads_the_unit_that_shows_it_alone(w: InProcess, agent: Path, late: bool) -> None:
    w.hub.disk.behind.waits = not late
    fakes.ticket(agent, "map-columns", "review")
    assert units_read(w) == {ONE}
    assert [t["status"] for t in w.view(ONE)["tickets"]] == ["review"]


@pytest.mark.parametrize("late", [False, True], ids=["answered at once", "answered later"])
def test_a_ticket_no_unit_shows_reads_none(w: InProcess, agent: Path, late: bool) -> None:
    w.hub.disk.behind.waits = not late
    fakes.ticket(agent, "unrelated", "review")
    assert units_read(w) == set()
    fakes.ticket(agent, "unrelated", "done")
    w.hub.disk.watch.heard()  # the change asked about
    w.hub.disk.behind.settled(60)
    assert w.hub.disk.watch.heard() == set(), "and its answer, which changes no unit, has nothing read"


@pytest.mark.parametrize("late", [False, True], ids=["answered at once", "answered later"])
def test_a_commit_reads_the_unit_of_the_session_that_made_it_alone(w: InProcess, agent: Path, late: bool) -> None:
    w.hub.disk.behind.waits = not late
    w.committed(agent, "unrelated", ONE)
    assert units_read(w) == {ONE}
    assert [t["slug"] for t in w.view(ONE)["tickets"]] == ["unrelated", "map-columns"]


def test_a_commit_reaches_the_rail_though_the_worktree_the_log_was_read_through_is_gone(w: InProcess) -> None:
    alpha = w.repo("alpha", [("map-columns", None, ONE), ("unrelated", None, "")])
    worktree = w.answers.worktree(alpha / "agent", w.home / "wt/agent")
    w.opened(page(worktree / "show/map-columns/p.html"), OTHER)
    assert w.hub.disk.watch.start()
    try:
        settled(w)  # the log read through the worktree, before the other unit asks for it
        w.opened(page(alpha / "agent/show/map-columns/p.html"), ONE)
        settled(w)
        shutil.rmtree(worktree.parent)
        settled(w)
        w.committed(alpha / "agent", "unrelated", ONE)
        settled(w)
        assert [t["slug"] for t in w.view(ONE)["tickets"]] == ["unrelated", "map-columns"]
    finally:
        w.hub.disk.watch.off("the test is done")


def test_a_transcript_that_comes_or_goes_reads_the_unit_of_its_session_alone(w: InProcess, agent: Path) -> None:
    moved = transcript(w, ONE, "-elsewhere", agent)
    assert units_read(w) == {ONE}
    assert w.view(ONE)["resume"].startswith(f"cd {agent} && ")
    os.utime(w.home / ".claude/projects/-alpha" / f"{ONE}.jsonl", (w.clock.tick(),) * 2)  # the session goes on where it was
    assert units_read(w) == {ONE}
    assert w.view(ONE)["resume"].startswith(f"cd {agent.parent} && ")
    os.utime(moved, (w.clock.tick(),) * 2)
    assert units_read(w) == {ONE}
    assert w.view(ONE)["resume"].startswith(f"cd {agent} && ")
    moved.unlink()
    assert units_read(w) == {ONE}
    assert w.view(ONE)["resume"].startswith(f"cd {agent.parent} && ")


def test_a_transcript_written_before_its_directory_was_listened_to_is_found(w: InProcess, agent: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add = w.hub.disk.watch.notices.add

    def late(directory: str, *mask: int) -> int:
        if directory.endswith("-elsewhere"):
            transcript(w, OTHER, "-elsewhere", agent)
        return add(directory, *mask)

    monkeypatch.setattr(w.hub.disk.watch.notices, "add", late)
    transcript(w, ONE, "-elsewhere", agent)
    assert units_read(w) == {ONE, OTHER}
    assert w.view(OTHER)["resume"].startswith(f"cd {agent} && ")


@pytest.mark.parametrize("change", ["statusline", "state"])
def test_a_round_opens_the_file_that_changed_and_no_other_sessions(w: InProcess, agent: Path, change: str, monkeypatch: pytest.MonkeyPatch) -> None:
    kept = {"statusline": w.home / ".local/state/mx/status" / f"{ONE}.json", "state": w.home / ".claude/sessions" / f"{ONE[:8]}.json"}[change]
    if change == "statusline":
        w.statusline(ONE, w.clock.now, context=(43, 86000))
    else:
        w.registered(ONE, "busy", cwd=agent.parent)
    opened, read_text = [], Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda path, *a, **k: (opened.append(path), read_text(path, *a, **k))[1])
    assert units_read(w) == {ONE}
    monkeypatch.undo()
    assert [p for p in opened if p.parent == kept.parent] == [kept]
    assert (w.view(ONE)["context"]["used_percentage"] == 43) if change == "statusline" else (w.view(ONE)["state"] == "busy")


def test_what_a_write_leaves_as_it_was_reads_no_unit(w: InProcess, agent: Path) -> None:
    status = w.home / ".local/state/mx/status" / f"{ONE}.json"
    page(status, json.dumps(json.loads(status.read_text()), indent=1))
    assert units_read(w) == set()


def test_a_tracker_that_failed_is_asked_again_once_its_retry_comes_with_nothing_written(w: InProcess, agent: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuses(_: Path) -> dict:
        raise RuntimeError("a ticket caught mid-write")
    with monkeypatch.context() as broken:
        broken.setattr(w.hub.sources, "tracker_data", refuses)
        fakes.ticket(agent, "map-columns", "review")
        assert units_read(w) == set()
    assert units_read(w) == set()
    w.clock.tick(RETRY_FIRST)
    assert units_read(w) == {ONE}
    assert [t["status"] for t in w.view(ONE)["tickets"]] == ["review"]


def test_a_transcript_that_grows_builds_its_unit_again_only_where_it_says_something_new(w: InProcess, agent: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built, unit_view = [], w.hub.units.unit_view
    monkeypatch.setattr(w.hub.units, "unit_view", lambda key, *rest: (built.append(key), unit_view(key, *rest))[1])
    transcript = w.home / ".claude/projects/-alpha" / f"{ONE}.jsonl"

    def grows(line: dict) -> None:
        with transcript.open("a") as f:
            f.write(json.dumps(line, separators=(",", ":")) + "\n")

    grows({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "a step"}]}})
    settled(w)
    assert built == []
    grows({"type": "ai-title", "aiTitle": "The columns"})
    settled(w)
    assert built == [ONE]
    assert w.view(ONE)["title"] == "The columns"


def test_a_session_that_starts_or_ends_reaches_the_rail_with_its_context_use(w: InProcess, agent: Path) -> None:
    third = "cccccccc-0000-4000-8000-000000000003"
    w.registered(third, cwd=agent.parent)
    w.statusline(third, w.clock.now, context=(77, 154000))
    assert units_read(w) == {third}
    assert w.view(third)["context"]["used_percentage"] == 77
    (w.home / ".claude/sessions" / f"{ONE[:8]}.json").unlink()
    assert units_read(w) == {ONE}
    assert (w.view(ONE)["state"], w.view(ONE)["context"]) == ("ended", None)


def test_a_tab_that_opens_while_a_round_reads_hears_what_the_round_found(w: InProcess, agent: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w.hub.kept.listeners.append(queue.Queue())
    w.hub.watch_round(frozenset())
    fakes.ticket(agent, "map-columns", "review")
    late, read = queue.Queue(), w.hub.units.view_digest

    def joined_meanwhile() -> dict:
        w.hub.kept.seen_by[late] = [w.hub.units.last_digest]
        digest = read()
        w.hub.kept.join(late)
        return digest
    monkeypatch.setattr(w.hub.units, "view_digest", joined_meanwhile)
    w.hub.watch_round(frozenset())
    assert late.get_nowait()["type"] == "disk"


@pytest.mark.parametrize("read", [True, False], ids=["read meanwhile", "read by no tab"])
@pytest.mark.parametrize("what", ["state", "ticket", "context"])
def test_a_change_undone_before_the_round_is_told_to_the_tab_that_read_it(w: InProcess, agent: Path, what: str, read: bool) -> None:
    change, undo, event = {
        "state": (lambda: w.registered(ONE, "busy", cwd=agent.parent), lambda: w.registered(ONE, cwd=agent.parent),
                  {"type": "disk", "units": []}),
        "ticket": (lambda: fakes.ticket(agent, "map-columns", "review"), lambda: fakes.ticket(agent, "map-columns", "open"),
                   {"type": "disk", "units": [ONE]}),
        "context": (lambda: w.statusline(ONE, w.clock.now, context=(43, 86000)), lambda: w.statusline(ONE, w.clock.now, context=(10, 1000)),
                    {"type": "numbers"}),
    }[what]
    undo()
    told = queue.Queue()
    w.hub.kept.listeners.append(told)
    state = w.hub.watch_round(frozenset())
    assert told.get_nowait()["type"] == "disk"
    change()
    if read:
        w.rail()
    undo()
    late = queue.Queue()
    w.hub.kept.seen_by[late] = [w.hub.units.view_digest()]
    w.hub.kept.join(late)
    w.hub.watch_round(state)
    assert late.empty(), "one that listens since has seen it as it is"
    if not read:
        assert told.empty(), "nothing changed that a tab has seen"
        return
    said = told.get_nowait()
    assert event.items() <= said.items()
    if what == "context":
        assert said["rows"][ONE]["context"]["used_percentage"] == 10


def test_a_fork_made_of_a_session_shows_on_its_unit(w: InProcess, agent: Path) -> None:
    fork = "dddddddd-0000-4000-8000-000000000004"
    page(w.home / ".claude" / PAGES / fork / FORK_RECORD, json.dumps(
        {"host": w.hub.sources.host, "session": ONE, "on": "laptop", "at": w.clock.now, "pulled": w.clock.now, "point": 0}))
    settled(w)
    assert (w.view(ONE)["forked"]["session"], w.view(OTHER)["forked"]) == (fork, None)


def test_a_unit_whose_state_file_breaks_leaves_the_others_and_comes_back_once_it_reads(w: InProcess, agent: Path) -> None:
    state = w.hub.kept.state_file(ONE)
    kept = state.read_text()
    state.write_text(json.dumps({"key": ONE, "session": ONE}))  # without its members
    assert {u["unit"] for u in w.rail()} == {OTHER}
    fakes.ticket(agent, "csv-import", "review")
    assert [[t["status"] for t in u["tickets"]] for u in w.rail()] == [["review"]]
    state.write_text(kept)
    settled(w)
    assert {u["unit"] for u in w.rail()} == {ONE, OTHER}


def test_a_hub_started_anew_shows_each_units_tickets_as_kept_until_their_tracker_answers(w: InProcess, agent: Path) -> None:
    w.hub.units.keep_read(None)
    fakes.ticket(agent, "map-columns", "review")
    fakes.ticket(agent, "csv-import", "review")
    hub, answers = w.loaded(w.hub.kept.state), threading.Event()
    tracker_data = hub.sources.tracker_data
    hub.disk.behind.waits, hub.sources.tracker_data = False, lambda at: (answers.wait(60), tracker_data(at))[1]
    hub.units.take_up()
    assert hub.disk.watch.start()
    tickets = lambda: {u["unit"]: [t["status"] for t in u["tickets"]] for u in hub.units.last_read()["read"][0]["units"]}
    try:
        for _ in range(6):  # each reads one of the two anew
            hub.units.read_hub()
            assert tickets() == {ONE: ["open"], OTHER: ["open"]}
        answers.set()
        for _ in range(10):
            hub.disk.behind.settled(60)
            hub.units.read_hub()
        assert not hub.units.stale, f"units still to be read anew: {hub.units.stale}"
        assert tickets() == {ONE: ["review"], OTHER: ["review"]}
    finally:
        answers.set()
        hub.disk.behind.settled(60)
        hub.disk.watch.off("the test is done")


def test_a_job_list_that_fails_again_for_the_same_reason_is_asked_again_at_its_next_retry(w: InProcess, agent: Path) -> None:
    def refuses() -> list[dict]:
        raise ChildProcessError("job: broken")

    lists, w.hub.sources.listed_jobs = w.hub.sources.listed_jobs, refuses
    w.job("late-build", ONE, waits=False, command="make late")
    settled(w)
    w.clock.tick(RETRY_FIRST)
    settled(w)
    assert (w.view(ONE)["jobs_unread"], w.view(ONE)["background"]) == ("job: broken", [])
    w.hub.sources.listed_jobs = lists
    settled(w)
    assert w.view(ONE)["jobs_unread"] == "job: broken", "asked again before its retry came"
    w.clock.tick(2 * RETRY_FIRST)
    settled(w)
    assert (w.view(ONE)["jobs_unread"], [j["command"] for j in w.view(ONE)["background"]]) == (None, ["make late"])


def test_a_log_that_failed_is_asked_again_once_its_retry_comes_with_nothing_written(w: InProcess, agent: Path) -> None:
    def refuses(*_: Path) -> tuple:
        raise RuntimeError("git log failed")

    reads, w.hub.sources.read_log = w.hub.sources.read_log, refuses
    w.commit(agent, f"note\n\nSession: {ONE}", "tickets/unrelated.md")
    assert units_read(w) == set()
    w.hub.sources.read_log = reads
    assert units_read(w) == set()
    w.clock.tick(RETRY_FIRST)
    assert units_read(w) == {ONE}
    assert [t["slug"] for t in w.view(ONE)["tickets"]] == ["unrelated", "map-columns"]


def test_the_command_that_resumes_an_antigravity_session_follows_what_its_status_line_says_it_runs_on(w: InProcess, agent: Path) -> None:
    """Such a command names the effort, which no transcript tells of before a reply ran on it."""
    session = "eeeeeeee-0000-4000-8000-000000000005"
    runs_on = lambda effort: fakes.kept_status(w.home, session, w.home / ".local/state/mx", w.clock.tick(), harness="agy", effort=effort)
    page(w.home / ".gemini/antigravity-cli/brain" / session / ".system_generated/logs/transcript_full.jsonl",
         json.dumps({"type": "USER_INPUT", "created_at": "2026-10-12T13:20:00+00:00"}) + "\n")
    w.opened(page(w.home / "notes/scratch.html"), session)
    for effort in ("low", "high"):
        runs_on(effort)
        settled(w)
        assert w.view(session)["resume"].endswith(f"--effort {effort}")


def test_a_first_read_checks_each_sessions_previous_a_fixed_number_of_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """a-first-read-grows-with-the-sessions-not-their-square: reading N sessions on a fresh hub
    checks each session's `previous` a fixed number of times, not N times per session."""
    def count_first_read(n: int) -> tuple[int, dict[str, dict]]:
        base = tmp_path / f"n{n}"
        base.mkdir()
        with fakes.process_kept():
            w = InProcess(base)
            monkeypatch.setenv("HOME", str(w.home))
            alpha = w.repo("alpha", [("map-columns", None, ONE)])
            sids = [f"{i:08x}-0000-4000-8000-{i:012x}" for i in range(1, n + 1)]
            for i, sid in enumerate(sids):
                d = w.home / ".claude" / PAGES / sid
                page(d / "agent-repo", f"{alpha / 'agent'}\n")
                page(d / "session.md", f"---\nsession: {sid}\n---\n\n# Session {i}\n")
                if i == 0:
                    w.turn_record(d, 1, "Which way", questions=("Q1",), at=w.clock.tick())
                elif i == 1:
                    page(d / "previous", f"{sids[0]}\n")
                    w.turn_record(d, 0, "Carried", questions=("Q1",), at=w.clock.tick())
                else:
                    w.turn_record(d, 1, f"Turn {i}", at=w.clock.tick())
                w.opened(page(d / "index.html"), sid)
                w.registered(sid, cwd=alpha)
            hub = w.loaded(w.hub.kept.state)
            assert hub.disk.watch.start()
            try:
                calls: list = []
                real_predecessor = hub.units.page_reader.predecessor
                monkeypatch.setattr(hub.units.page_reader, "predecessor", lambda d: (calls.append(d), real_predecessor(d))[1])
                view, _ = hub.units.hub_read()
                by_unit = {u["unit"]: u for u in view["units"]}
                return len(calls), by_unit
            finally:
                hub.disk.watch.off("the test is done")

    small_n, large_n = 10, 40
    small_calls, small_units = count_first_read(small_n)
    large_calls, large_units = count_first_read(large_n)
    first_id = f"{1:08x}-0000-4000-8000-{1:012x}"
    second_id = f"{2:08x}-0000-4000-8000-{2:012x}"
    assert small_units[first_id]["needs_you"]["questions"] == 0 and small_units[second_id]["needs_you"]["questions"] == 1
    assert large_units[first_id]["needs_you"]["questions"] == 0 and large_units[second_id]["needs_you"]["questions"] == 1
    assert small_calls == small_n and large_calls == large_n


def test_a_session_shows_a_successor_coming_and_going(w: InProcess, agent: Path) -> None:
    """A session that gets a successor, and one whose successor goes, show it without re-reading unrelated units."""
    for sid, headline, questions in ((ONE, "Open question", ("Q1",)), (OTHER, "Other work", ())):
        d = w.home / ".claude" / PAGES / sid
        page(d / "agent-repo", f"{agent}\n")
        page(d / "session.md", f"---\nsession: {sid}\n---\n\n# {headline}\n")
        w.turn_record(d, 1, headline, questions=questions, at=w.clock.tick())
        w.opened(page(d / "index.html"), sid)
    w.hub.kept.mark("visit", {"unit": ONE})
    w.clock.tick()
    settled(w)
    assert w.view(ONE)["needs_you"] == {"questions": 1, "todos": 0, "unseen": False}
    [ask] = w.view(ONE)["asks"]
    assert ([(o["letter"], o["pick"]) for o in ask["options"]], "I would take a: it is shorter" in ask["pick"]) == ([("a", True), ("b", False)], True)

    succ_id = "cccccccc-0000-4000-8000-000000000003"
    succ = w.home / ".claude" / PAGES / succ_id
    page(succ / "agent-repo", f"{agent}\n")
    page(succ / "previous", f"{ONE}\n")
    w.turn_record(succ, 0, "Carried", questions=("Q1",), at=w.clock.tick())
    page(succ / "index.html")
    assert units_read(w) == {ONE}
    assert w.view(ONE)["needs_you"] is None and w.view(ONE)["asks"] == []

    shutil.rmtree(succ)
    assert units_read(w) == {ONE}
    assert w.view(ONE)["needs_you"] == {"questions": 1, "todos": 0, "unseen": False}

    other_dir = w.home / ".claude" / PAGES / OTHER
    page(other_dir / "previous", f"{ONE}\n")
    w.turn_record(other_dir, 0, "Carried", questions=("Q1",), at=w.clock.tick())
    assert ONE in units_read(w)
    assert w.view(ONE)["needs_you"] is None

    (other_dir / "previous").unlink()
    assert units_read(w) == {ONE, OTHER}
    assert w.view(ONE)["needs_you"] == {"questions": 1, "todos": 0, "unseen": False}

    assert str(other_dir) in w.hub.disk.watch.wds
    (w.home / ".claude/sessions" / f"{OTHER[:8]}.json").unlink()
    w.hub.kept.state_file(OTHER).unlink()
    settled(w)
    assert str(other_dir) not in w.hub.disk.watch.wds


def test_a_successor_in_a_new_profile_directory_updates_the_session_it_followed(w: InProcess, agent: Path) -> None:
    """A successor appearing under a newly created profile directory dirties the session it followed."""
    for sid, headline, questions in ((ONE, "First unit", ()), (OTHER, "Open question", ("Q1",))):
        d = w.home / ".claude" / PAGES / sid
        page(d / "agent-repo", f"{agent}\n")
        page(d / "session.md", f"---\nsession: {sid}\n---\n\n# {headline}\n")
        w.turn_record(d, 1, headline, questions=questions, at=w.clock.tick())
        w.opened(page(d / "index.html"), sid)
    w.hub.kept.mark("visit", {"unit": OTHER})
    w.clock.tick()
    settled(w)
    assert w.view(OTHER)["needs_you"] == {"questions": 1, "todos": 0, "unseen": False}

    work = w.home / ".claude-work"
    succ = work / PAGES / "cccccccc-0000-4000-8000-000000000004"
    page(succ / "agent-repo", f"{agent}\n")
    page(succ / "previous", f"{OTHER}\n")
    w.turn_record(succ, 0, "Carried", questions=("Q1",), at=w.clock.tick())
    page(succ / "index.html")
    (work / "sessions").mkdir(parents=True)
    assert units_read(w) == {OTHER}
    assert w.view(OTHER)["needs_you"] is None


def test_a_first_read_shares_citations_per_repo_and_never_rereads_the_registry_per_page(
    w: InProcess, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """a-first-read-grows-with-the-sessions-not-their-square: reading many sessions with open
    questions in one agent repo builds `qualified.cites` once per repo and never calls
    `registered_names` per page."""
    alpha = w.repo("alpha", [("map-columns", None, ONE)])
    sids = [f"{i:08x}-0000-4000-8000-{i:012x}" for i in range(1, 7)]
    for i, sid in enumerate(sids):
        d = w.home / ".claude" / PAGES / sid
        page(d / "agent-repo", f"{alpha / 'agent'}\n")
        page(d / "session.md", f"---\nsession: {sid}\n---\n\n# Session {i}\n")
        w.turn_record(d, 1, f"About map-columns D1 in session {i}", questions=("Q1",), at=w.clock.tick())
        w.opened(page(d / "index.html"), sid)
        w.registered(sid, cwd=alpha)
    hub = w.loaded(w.hub.kept.state)
    cites_calls, reg_calls = [], []
    real_cites = hub.units.page_reader.qualified.cites
    real_reg = hub.units.page_reader.registered_names
    monkeypatch.setattr(hub.units.page_reader.qualified, "cites", lambda a: (cites_calls.append(a), real_cites(a))[1])
    monkeypatch.setattr(hub.units.page_reader, "registered_names", lambda: (reg_calls.append(None), real_reg())[1])
    view, _ = hub.units.hub_read()
    assert len(view["units"]) == len(sids)
    assert all(len(u["asks"]) == 1 for u in view["units"])
    assert (len(cites_calls), len(reg_calls)) == (1, 0)


def test_an_ended_sessions_open_cards_render_only_once_it_resumes(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ended sessions show no `asks`, so their cards are not rendered until the session runs again."""
    alpha = w.repo("alpha", [("map-columns", None, ONE)])
    d = w.home / ".claude" / PAGES / ONE
    page(d / "agent-repo", f"{alpha / 'agent'}\n")
    page(d / "session.md", f"---\nsession: {ONE}\n---\n\n# Ended\n")
    w.turn_record(d, 1, "Waiting on Q1", questions=("Q1",), at=w.clock.tick())
    w.opened(page(d / "index.html"), ONE)
    asks_calls = []
    real_asks = w.hub.units.asks
    monkeypatch.setattr(w.hub.units, "asks", lambda *a, **k: (asks_calls.append(None), real_asks(*a, **k))[1])
    assert w.view(ONE)["asks"] == [] and not asks_calls
    w.registered(ONE, cwd=alpha)
    assert len(w.view(ONE)["asks"]) == 1 and len(asks_calls) == 1


def test_view_digest_reads_when_a_kept_entry_was_dropped(w: InProcess) -> None:
    """When take_up drops a malformed kept unit, last is None while stale is non-empty;
    the first watch_round before any request must read rather than unpack None."""
    import gzip
    w.opened(page(w.home / "one.html"), ONE)
    w.opened(page(w.home / "other.html"), OTHER)
    w.hub.units.hub_read()
    w.hub.units.keep_read(None)
    kept_file = w.hub.units.kept_read_file()
    saved = json.loads(gzip.decompress(kept_file.read_bytes()))
    saved["read"][0]["units"][0]["members"] = "not-a-list"  # forces take_up to drop this entry, leaving last=None
    kept_file.write_bytes(gzip.compress(json.dumps(saved).encode()))

    hub = w.loaded(w.hub.kept.state)
    hub.units.take_up()
    assert hub.units.stale and hub.units.last is None
    digest = hub.units.view_digest()
    assert ONE in digest["units"] and OTHER in digest["units"]
    assert hub.units.last is not None
