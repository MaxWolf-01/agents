"""What fakes.InProcess answers the hub in place of a process, held to the process itself."""

import os
import subprocess
from pathlib import Path

import pytest

import fakes
from hub.disk_watch import RETRY_FIRST, RETRY_LAST

SESSIONS = [f"{n}aaaaaaa-0000-4000-8000-00000000000{n}" for n in (1, 2)]


def asked(w: fakes.World) -> dict:
    """What the hub is told of one history: a tracker's tickets, the tickets each session committed on, which files git
    tracks, a ticket's recorded range, rendered and not, and the jobs that run."""
    one, other = SESSIONS
    code = w.repo("alpha", [("map-columns", None, one), ("csv-import", "map-columns", other)])
    agent = code / "agent"
    w.committed(agent, "map-columns", other, "review")
    fakes.page(agent / "show/csv-import/plan.md", "# plan\n")
    w.commit(agent, f"a plan\n\nSession: {one}", "show/csv-import/plan.md")
    handoff, committed = fakes.page(agent / "handoffs/on.md", "# on\n"), []
    for change in (lambda: None, lambda: w.commit(agent, "hand on", "handoffs/on.md"), lambda: handoff.write_text("# edited\n")):
        change()
        committed.append(w.hub.handoff.asked_committed(agent, "handoffs/on.md") is not None)
    loose = fakes.page(code / "loose.txt", "in no commit\n")
    tracker = w.hub.sources.read_tracker(agent)
    _, by_session = w.hub.sources.read_log(agent, agent / ".git")
    ticket, tips = agent / "tickets/map-columns.md", []
    for text in ("one\n", "two\n"):
        w.commit(code, "notes", fakes.page(code / "notes.txt", text).name)
        tips.append(next((code / ".git/refs/heads").iterdir()).read_text().strip())
    written = ticket.read_text()

    def rendered(recorded: str) -> tuple[bool, int]:
        ticket.write_text(written.replace("size: S\n", f"size: S\ndiff:\n  - code@{recorded}\n"))
        found, status, _ = w.hub.serving.render_diff(agent / "tickets", "map-columns")
        return w.hub.pages.is_diffview(found), status

    own = os.getpid(), fakes.SELF_STARTED
    w.job("a-wait", one, agent=own, until_stopped=True, command="job wait b\n --deadline 5", started="2026-11-01T09:00:00+00:00")
    w.job("b-call", one, waits=False, call=True, returned=True, as_="make test", origin=other,
          command="bash -c 'make test\nwaits=2026-11-01T09:00:00Z\n'", started="2026-11-01T09:01:00+00:00")
    w.job("b-of-a-spawned-agent", other, waits=False, origin=one, origin_agent=own, started="2026-11-01T09:01:30+00:00")
    w.job("c-call-in-its-window", one, call=True)
    w.job("d-ended", one, ended=True)
    w.job("e-killed", one, pid=fakes.NO_PROCESS)
    w.job("f-ownerless", None, started="2026-11-01T09:02:00+00:00")
    fakes.page(w.home / ".local/state/jobs/g-of-an-older-job/meta", f"pid={os.getpid()}\nstarted=2026-11-01T08:00:00Z\ncwd=/\nawake=0\ncmd=true\n")

    answers = {
        "handoff": committed, "handoffs": [found and found.relative_to(w.home.resolve()) for found in map(w.hub.handoff.found_handoffs, (code, w.home))],
        "jobs": w.hub.sources.listed_jobs(),
        "root": tracker.root.relative_to(w.home.resolve()), "tickets": tracker.tickets, "log": by_session,
        "served": [w.hub.serving.serving(path) for path in (code / "notes.txt", loose)],
        "diffs": [rendered(f"{tips[0]}..{end}") for end in (tips[1], fakes.NO_COMMIT)],
    }
    (agent / "tickets/half-written.md").write_text("no frontmatter yet\n")
    torn = w.hub.sources.read_tracker(agent)
    return {**answers, "beside a torn ticket": sorted(torn.tickets), "unread": {slug: why.replace(str(w.home.resolve()), "~") for slug, why in torn.unread.items()}}


@pytest.mark.full_path
@pytest.mark.starts_process
def test_git_the_tracker_and_diffview_answer_the_hub_as_their_stand_ins_do(tmp_path: Path) -> None:
    told = []
    for world, name in ((fakes.InProcess, "in-process"), (fakes.World, "real")):
        with fakes.process_kept():
            (scratch := tmp_path / name).mkdir()
            told.append(asked(world(scratch=scratch)))
    stood_in, real = told
    assert stood_in == real
    assert [job["job"] for job in real["jobs"]] == ["a-wait", "b-call", "b-of-a-spawned-agent", "f-ownerless"]
    assert real["log"] == {SESSIONS[0]: ["csv-import", "map-columns"], SESSIONS[1]: ["map-columns", "csv-import"]}
    assert real["handoff"] == [False, True, False]
    assert (real["served"], real["diffs"]) == (["whole", None], [(True, 200), (False, 502)])


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_dispatched_workers_process_is_told_by_its_environment(tmp_path: Path) -> None:
    with fakes.process_kept():
        w, told = fakes.InProcess(tmp_path), []
        dispatched = fakes.load(w.clock, w.hub.kept.state).sources.dispatched
        for extra in ({}, {"DISPATCH_WORKLOG": "/w/log"}):
            process = subprocess.Popen(["cat"], env={**os.environ, **extra}, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            process.stdin.write(b"\n")
            process.stdin.flush()
            process.stdout.read(1)  # cat runs, so /proc has its environment rather than this process's
            told.append(dispatched(process.pid))
            process.communicate()
        assert (told, dispatched(fakes.NO_PROCESS)) == ([False, True], False)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_page_diffview_renders_of_tracker_files_alone_never_opens(tmp_path: Path) -> None:
    """The hub reads what a page shows off the data diffview wrote into it, which `fakes.diffview_page` copies."""
    with fakes.process_kept():
        w = fakes.World(scratch=tmp_path)
        code = w.repo("alpha", [("map-columns", None, SESSIONS[0])])
        agent, found = code / "agent", {}
        w.committed(agent, "map-columns", SESSIONS[0], "review")
        w.commit(code, "notes", fakes.page(code / "notes.txt", "one\n").name)
        for repo in (agent, code):
            rendered = agent / "diffviews" / f"{repo.name}.html"
            rendered.parent.mkdir(exist_ok=True)
            w.hub.serving.run_diffview([f"{repo}@HEAD~1..HEAD", "-o", str(rendered), "--no-auto-summary"], code)
            found[repo.name] = "skipped" in w.opened(rendered, SESSIONS[0])
        assert found == {"agent": True, "alpha": False}


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_unit_says_why_job_running_failed_or_that_it_gave_no_answer(tmp_path: Path) -> None:
    with fakes.process_kept():
        w = fakes.World(scratch=tmp_path)
        w.opened(fakes.page(w.home / "notes/scratch.html"), SESSIONS[0])
        w.registered(SESSIONS[0])
        job = fakes.Job(w.home / "failing/job")
        w.hub.sources.bin = job.calls.parent
        shown = lambda: ([r["what"] for r in w.view(SESSIONS[0])["background"]], w.view(SESSIONS[0])["jobs_unread"])
        w.job("build", SESSIONS[0], waits=False)
        job.refuses("job: broken")
        assert shown() == ([], "job: broken")
        job.refuses(None)
        job.hangs(True)
        w.hub.sources.JOBS_WAIT, allowed = 0.2, w.hub.sources.JOBS_WAIT
        w.clock.tick(RETRY_FIRST)
        assert shown() == ([], "`job running` gave no answer within 0.2 s")
        job.hangs(False)
        w.hub.sources.JOBS_WAIT = allowed
        w.clock.tick(RETRY_LAST)
        assert shown() == (["build"], None)
