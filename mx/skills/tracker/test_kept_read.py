"""Checks for `tracker data` over a whole tracker, read on from what the last read kept. Run: pytest
test_kept_read.py

The oracle is a read of every ticket: each ticket file parsed, held to every rule, and printed as JSON,
with nothing kept (`read_whole`).
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

import kept_read
import ticket_files
from history import commit_of
from kept_read import Kept, data_of, keep, loaded, read_again
from project_checks import Project, commit, ticket_text
from ticket_files import Refused, Tracker, as_data, refusals_of

SLUGS = ("lamp-ui", "map-columns", "one-flow", "warm-preset")


def read_whole(project: Project) -> str:
    tracker = project.tracker
    found = [refusal for ticket in tracker.tickets.values() for refusal in refusals_of(ticket, tracker)]
    if found:
        return "\n".join(map(str, found))
    return json.dumps({"root": str(tracker.root), "tickets": [as_data(one, tracker) for one in tracker.tickets.values()]}, indent=2)


def without_tickets(project: Project) -> Tracker:
    return replace(project.tracker, tickets={}, by_path={}, tip=commit_of(project.agent, "HEAD"))


def read_on(project: Project, before: Kept) -> tuple[str, Kept]:
    """What is printed or refused, and what the next read starts from."""
    try:
        now = read_again(without_tickets(project), dict(sorted(project.texts.items())), before)
    except Refused as no:
        return str(no), before
    return data_of(project.tickets, now.entries), now


# ---- what happens to a tracker between two reads ----------------------------


@st.composite
def written(draw: st.DrawFn) -> Callable[[Project], None]:
    """A ticket filed or edited, whatever it names there or not."""
    slug, other = draw(st.sampled_from(SLUGS)), st.sampled_from(SLUGS)
    meta = {"status": draw(st.sampled_from(["open", "done", "done"])), "parent": draw(st.none() | other),
            "blocked-by": f"[{', '.join(draw(st.lists(other, max_size=2)))}]"}
    body = "".join(f"- P{n} It holds.\n" for n in draw(st.sets(st.integers(1, 2))))
    cites = "".join(f"- [ ] `{one}#P1` holds.\n" for one in draw(st.lists(other, max_size=1)))
    text = ticket_text(slug, f"## Properties\n\n{body}\n## Acceptance criteria\n\n{cites}", **meta)
    return lambda project: project.texts.update({project.tickets / f"{slug}.md": text})


@st.composite
def renamed(draw: st.DrawFn) -> Callable[[Project], None]:
    old, new = draw(st.permutations(SLUGS))[:2]

    def move(project: Project) -> None:
        if (text := project.texts.pop(project.tickets / f"{old}.md", None)) is not None:
            project.texts[project.tickets / f"{new}.md"] = text
    return move


@st.composite
def removed(draw: st.DrawFn) -> Callable[[Project], None]:
    slug, also_committed = draw(st.sampled_from(SLUGS)), draw(st.booleans())

    def remove(project: Project) -> None:
        if also_committed:
            project.committed()
        project.texts.pop(project.tickets / f"{slug}.md", None)
        if also_committed:
            project.committed()
    return remove


def merged_in(project: Project) -> None:
    """What the other machine committed since the first commit, merged: `one-flow` filed there, still open
    and then taken out by hand."""
    agent, name = project.agent, "tickets/one-flow.md"
    here = project.committed()
    first = next(iter(agent.graph))
    filed = agent.commit("filed", first, files={name: ticket_text("one-flow")}, at=len(agent.graph))
    out = agent.commit("out", filed, files={name: None}, at=len(agent.graph) + 1)
    agent.tips["refs/heads/main"] = agent.commit("merge", here, out, at=len(agent.graph) + 2)


def reset(project: Project) -> None:
    """The agent repo's branch put back to its first commit."""
    project.agent.tips["refs/heads/main"] = next(iter(project.agent.graph))


HAPPENED = st.one_of(written(), written(), renamed(), removed(), removed(), st.just(Project.committed), st.just(merged_in), st.just(reset))


@given(happened=st.lists(HAPPENED, min_size=1, max_size=12))
@settings(max_examples=300, deadline=None)
def test_a_read_on_from_the_last_prints_and_refuses_what_a_read_of_every_ticket_does(happened: list[Callable[[Project], object]]) -> None:
    project, before = Project(), Kept()
    for step in happened:
        step(project)
        said, before = read_on(project, before)
        assert said == read_whole(project)


# ---- what each change has read again ----------------------------------------


@pytest.fixture
def waiting(lamp: Project) -> tuple[Project, Kept]:
    """`one-flow` waits on `map-columns`, retired, and cites a property of `lamp-ui`."""
    lamp.ticket("map-columns", status="done")
    lamp.committed()
    lamp.retire()
    lamp.ticket("lamp-ui", "## Properties\n\n- P1 It holds.\n")
    lamp.ticket("one-flow", "## Acceptance criteria\n\n- [ ] `lamp-ui#P1` holds.\n", **{"blocked-by": "[map-columns]"})
    lamp.ticket("warm-preset")
    return lamp, read_on(lamp, Kept())[1]


@pytest.fixture
def lamp() -> Project:
    return Project()


def read_again_after(change: Callable[[Project], object], project: Project, before: Kept, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The tickets whose files are read once `change` is made."""
    change(project)
    files: list[str] = []
    monkeypatch.setattr(kept_read, "read", lambda path, text: files.append(path.stem) or ticket_files.read(path, text))
    read_on(project, before)
    return files


@pytest.mark.parametrize("change, files", [
    (lambda lamp: None, []),
    (lambda lamp: lamp.ticket("warm-preset", status="claimed"), ["warm-preset"]),
    (lambda lamp: lamp.committed("a commit that takes nothing out"), []),
    (lambda lamp: lamp.ticket("lamp-ui", "## Properties\n\n- P1 It holds.\n", status="claimed"), ["lamp-ui"]),
    (lambda lamp: lamp.ticket("lamp-ui", "## Properties\n\n- P2 It holds.\n"), ["lamp-ui", "one-flow"]),
    (merged_in, []),
    (reset, ["one-flow"]),
], ids=["nothing", "a ticket", "a commit", "a cited ticket", "a cited property", "a merge", "a reset"])
def test_only_what_changed_and_what_rests_on_it_is_read_again(waiting: tuple[Project, Kept], change: Callable, files: list[str], monkeypatch) -> None:
    assert read_again_after(change, *waiting, monkeypatch) == files


def test_a_blocker_taken_out_again_while_open_is_no_retired_one_any_more(waiting: tuple[Project, Kept]) -> None:
    """The other machine files the retired ticket's slug anew and drops it, and a sync merges both commits."""
    lamp, before = waiting
    commit(lamp.agent, "filed anew", {"tickets/map-columns.md": ticket_text("map-columns")})
    commit(lamp.agent, "dropped", {"tickets/map-columns.md": None})
    assert "`blocked-by: map-columns` names no ticket" in read_on(lamp, before)[0]


# ---- the file ---------------------------------------------------------------


def test_a_read_kept_in_a_file_comes_back_for_the_same_reader_alone(waiting: tuple[Project, Kept], tmp_path: Path) -> None:
    lamp, kept = waiting
    file, by = tmp_path / "tracker-data", kept_read.reader(lamp.tracker)
    assert loaded(file, by) == Kept(), "nothing was kept yet"
    keep(file, by, kept)
    assert data_of(lamp.tickets, loaded(file, by).entries) == read_whole(lamp) and loaded(file, by) == kept
    lamp.lists("Backend", "../backend")
    assert loaded(file, kept_read.reader(lamp.tracker)) == Kept(), "another repo list"
    whole = file.read_text()
    for cut in (whole[:-1], whole[:20], ""):
        file.write_text(cut)
        assert loaded(file, by) == Kept(), "a file cut short"
    assert list(tmp_path.iterdir()) == [file]


def test_a_directory_that_takes_no_file_leaves_the_read_without_one(waiting: tuple[Project, Kept], tmp_path: Path) -> None:
    (tmp_path / "tracker-data").mkdir()
    keep(tmp_path / "tracker-data", "this reader", waiting[1])
    keep(tmp_path / "nowhere" / "tracker-data", "this reader", waiting[1])
    assert [path.name for path in tmp_path.iterdir()] == ["tracker-data"]


def test_a_tracker_with_no_ticket_prints_an_empty_list(lamp: Project) -> None:
    assert read_on(lamp, Kept())[0] == read_whole(lamp)


# ---- the script -------------------------------------------------------------


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_script_prints_what_tracker_data_does_and_reads_a_ticket_changed_since(tmp_path: Path) -> None:
    here, lamp = Path(kept_read.__file__).parent, Project(tmp_path / "lamp")
    lamp.ticket("one-flow")
    at = lamp.on_disk()

    def said(*command: str) -> str:
        return subprocess.run([here / command[0], *command[1:]], cwd=at, capture_output=True, text=True, check=True).stdout

    assert said("kept_read.py", "data") == said("tracker.py", "data") == read_whole(lamp) + "\n"
    assert (at / "agent" / ".git" / "tracker-data").is_file()
    path = lamp.ticket("one-flow", status="claimed")
    path.write_text(lamp.texts[path])
    assert said("kept_read.py", "data") == said("tracker.py", "data") == read_whole(lamp) + "\n"
    assert "kept_read.py data" in said("kept_read.py", "--help")
