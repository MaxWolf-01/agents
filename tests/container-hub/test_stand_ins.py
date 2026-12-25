"""What fakes.InProcess answers the hub in place of a process, held to the process itself."""

import os
import subprocess
from pathlib import Path

import pytest

import fakes

SESSIONS = [f"{n}aaaaaaa-0000-4000-8000-00000000000{n}" for n in (1, 2)]


def asked(w: fakes.World) -> dict:
    """What the hub is told of one history: a tracker's tickets, the tickets each session committed on, which files git
    tracks, and a ticket's recorded range, rendered and not."""
    one, other = SESSIONS
    code = w.repo("alpha", [("map-columns", None, one), ("csv-import", "map-columns", other)])
    agent = code / "agent"
    w.committed(agent, "map-columns", other, "review")
    fakes.page(agent / "show/csv-import/plan.md", "# plan\n")
    w.commit(agent, f"a plan\n\nSession: {one}", "show/csv-import/plan.md")
    loose = fakes.page(code / "loose.txt", "in no commit\n")
    tracker = w.hub.read_tracker(agent)
    _, by_session = w.hub.read_log(agent, agent / ".git")
    ticket, tips = agent / "tickets/map-columns.md", []
    for text in ("one\n", "two\n"):
        w.commit(code, "notes", fakes.page(code / "notes.txt", text).name)
        tips.append(next((code / ".git/refs/heads").iterdir()).read_text().strip())
    written = ticket.read_text()

    def rendered(recorded: str) -> tuple[bool, int]:
        ticket.write_text(written.replace("size: S\n", f"size: S\ndiff:\n  - code@{recorded}\n"))
        found, status, _ = w.hub.render_diff(agent / "tickets", "map-columns")
        return w.hub.is_diffview(found), status

    answers = {
        "root": tracker.root.relative_to(w.home.resolve()), "tickets": tracker.tickets, "log": by_session,
        "served": [w.hub.serving(path) for path in (code / "notes.txt", loose)],
        "diffs": [rendered(f"{tips[0]}..{end}") for end in (tips[1], fakes.NO_COMMIT)],
    }
    (agent / "tickets/half-written.md").write_text("no frontmatter yet\n")
    with pytest.raises(Exception, match="half-written"):
        w.hub.read_tracker(agent)
    return answers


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
    assert real["log"] == {SESSIONS[0]: ["csv-import", "map-columns"], SESSIONS[1]: ["map-columns", "csv-import"]}
    assert (real["served"], real["diffs"]) == (["whole", None], [(True, 200), (False, 502)])


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_dispatched_workers_process_is_told_by_its_environment(tmp_path: Path) -> None:
    with fakes.process_kept():
        w, told = fakes.InProcess(tmp_path), []
        dispatched = fakes.load(w.clock, w.hub.STATE).dispatched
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
            w.hub.run_diffview([f"{repo}@HEAD~1..HEAD", "-o", str(rendered), "--no-auto-summary"], code)
            found[repo.name] = "skipped" in w.opened(rendered, SESSIONS[0])
        assert found == {"agent": True, "alpha": False}
