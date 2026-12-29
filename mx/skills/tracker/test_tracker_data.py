"""Checks for `tracker data` over a whole tracker, read on from what the last read kept. Run: pytest test_tracker_data.py

The oracle is a read of every ticket (`read_whole`): each file parsed, held to every rule and printed as JSON, with nothing kept.
"""

import json
import subprocess
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import example, given, settings, strategies as st

import tracker_data
import ticket_files
from history import commit_of
from tracker_data import Kept, data_of, keep, loaded, read_again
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


def held(project: Project) -> list[str]:
    return [path.stem for path in sorted(project.texts)]


def file(project: Project, slug: str) -> Path:
    return project.tickets / f"{slug}.md"


@st.composite
def written(draw: st.DrawFn) -> Callable[[Project], None]:
    """A ticket filed or edited, which names tickets the tracker holds or has retired, and now and then one it never held."""
    slug, status = draw(st.sampled_from(SLUGS)), draw(st.sampled_from(["open", "claimed"]))
    parent, blocker, cited = (draw(st.none() | st.integers(0, 11)) for _ in range(3))
    stated, dangling = draw(st.sets(st.integers(1, 2))), draw(st.integers(0, 9)) == 0

    def write(project: Project) -> None:
        def one_of(names: Iterable[str], n: int | None) -> str | None:
            others = [name for name in names if name != slug]
            return None if n is None else "nowhere" if dangling else others[n % len(others)] if others else None

        here = held(project)
        gone = [name for name in SLUGS if name not in here and project.tracker.retired(name)]
        blocking, citing = one_of(gone or here, blocker), one_of([name for name in here if "- P1 " in project.text(name)], cited)
        project.ticket(slug, "## Properties\n\n" + "".join(f"- P{n} It holds.\n" for n in stated)
                       + (f"\n## Acceptance criteria\n\n- [ ] `{citing}#P1` holds.\n" if citing else ""),
                       status=status, parent=one_of(here, parent), **{"blocked-by": blocking and f"[{blocking}]"})
    return write


@st.composite
def renamed(draw: st.DrawFn) -> Callable[[Project], None]:
    old, new = draw(st.permutations(SLUGS))[:2]

    def move(project: Project) -> None:
        if file(project, old) in project.texts:
            project.texts[file(project, new)] = project.texts.pop(file(project, old))
    return move


@st.composite
def removed(draw: st.DrawFn) -> Callable[[Project], None]:
    """A ticket's file deleted, and by one draw in two in a commit, after one that held it: as done, retired."""
    slug, status, also_committed = draw(st.sampled_from(SLUGS)), draw(st.sampled_from(["open", "done", "done"])), draw(st.booleans())

    def remove(project: Project) -> None:
        if also_committed:
            project.ticket(slug, status=status)
            project.committed()
        project.texts.pop(file(project, slug), None)
        if also_committed:
            project.committed()
    return remove


def merged_in(project: Project) -> None:
    """What the other machine committed since the first commit, merged: `one-flow` filed there, and taken out by hand while open."""
    agent, name = project.agent, "tickets/one-flow.md"
    here = project.committed()
    first = next(iter(agent.graph))
    filed = agent.commit("filed", first, files={name: ticket_text("one-flow")}, at=len(agent.graph))
    out = agent.commit("out", filed, files={name: None}, at=len(agent.graph) + 1)
    agent.tips["refs/heads/main"] = agent.commit("merge", here, out, at=len(agent.graph) + 2)


def brought_in(project: Project) -> None:
    """What the other machine committed, merged into the checkout: `lamp-ui` claimed there."""
    agent, text = project.agent, ticket_text("lamp-ui", "## Properties\n\n- P1 It holds.\n", status="claimed")
    here = project.committed()
    theirs = agent.commit("claimed", next(iter(agent.graph)), files={"tickets/lamp-ui.md": text}, at=len(agent.graph))
    agent.tips["refs/heads/main"] = agent.commit("merge", here, theirs, files={"tickets/lamp-ui.md": text}, at=len(agent.graph))
    project.texts[file(project, "lamp-ui")] = text


def reset(project: Project) -> None:
    """The agent repo's branch put back to its first commit."""
    project.agent.tips["refs/heads/main"] = next(iter(project.agent.graph))


def retired_in_another_history(project: Project) -> None:
    """The agent repo's branch rewritten, `map-columns` filed and retired in it by other commits."""
    reset(project)
    commit(project.agent, "filed there", {"tickets/map-columns.md": ticket_text("map-columns", status="done")})
    commit(project.agent, "retired there", {"tickets/map-columns.md": None})


HAPPENED = st.one_of(written(), written(), renamed(), removed(), removed(), st.just(Project.committed), st.just(merged_in), st.just(brought_in), st.just(reset))


@given(happened=st.lists(HAPPENED, min_size=1, max_size=12))
@settings(max_examples=300, deadline=None)
@example(happened=[Project.committed])
@example(happened=[lambda lamp: lamp.ticket("lamp-ui"), lambda lamp: lamp.ticket("one-flow", parent="lamp-ui"),
                   lambda lamp: lamp.ticket("lamp-ui", parent="one-flow")]).via("a cycle, closed by one edit")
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
    lamp.ticket("warm-preset", "Größe\u2028\U0001f4a1")
    return lamp, read_on(lamp, Kept())[1]


@pytest.fixture
def lamp() -> Project:
    return Project()


def read_again_after(change: Callable[[Project], object], project: Project, before: Kept, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The tickets whose files are read once `change` is made."""
    change(project)
    files: list[str] = []
    monkeypatch.setattr(tracker_data, "read", lambda path, text: files.append(path.stem) or ticket_files.read(path, text))
    read_on(project, before)
    return files


@pytest.mark.parametrize("change, files", [
    (lambda lamp: None, []),
    (lambda lamp: lamp.ticket("warm-preset", status="claimed"), ["warm-preset"]),
    (lambda lamp: lamp.committed("a commit that takes nothing out"), []),
    (lambda lamp: lamp.ticket("lamp-ui", "## Properties\n\n- P1 It holds.\n", status="claimed"), ["lamp-ui"]),
    (lambda lamp: lamp.ticket("lamp-ui", "## Properties\n\n- P1 It holds.\n- P2 It holds.\n"), ["lamp-ui", "one-flow"]),
    (merged_in, []),
    (brought_in, ["lamp-ui"]),
    (retired_in_another_history, ["one-flow"]),
], ids=["nothing", "a ticket", "a commit", "a cited ticket", "a cited property", "a merge that leaves every ticket as it was", "a ticket a merge brought", "history rewritten"])
def test_only_what_changed_and_what_rests_on_it_is_read_again(waiting: tuple[Project, Kept], change: Callable, files: list[str], monkeypatch) -> None:
    assert sorted(read_again_after(change, *waiting, monkeypatch)) == files


def test_a_blocker_taken_out_again_while_open_is_no_retired_one_any_more(waiting: tuple[Project, Kept]) -> None:
    """The other machine files the retired ticket's slug anew and drops it, and a sync merges both commits."""
    lamp, before = waiting
    commit(lamp.agent, "filed anew", {"tickets/map-columns.md": ticket_text("map-columns")})
    commit(lamp.agent, "dropped", {"tickets/map-columns.md": None})
    assert "`blocked-by: map-columns` names no ticket" in read_on(lamp, before)[0]


# ---- the file ---------------------------------------------------------------


def test_a_read_kept_in_a_file_comes_back_for_the_same_reader_alone(waiting: tuple[Project, Kept], tmp_path: Path) -> None:
    lamp, kept = waiting
    at, by = tmp_path / "tracker-data", tracker_data.reader(lamp.tracker)
    assert loaded(at, by) == Kept(), "nothing was kept yet"
    keep(at, by, kept)
    assert data_of(lamp.tickets, loaded(at, by).entries) == read_whole(lamp) and loaded(at, by) == kept
    assert loaded(at, tracker_data.reader(replace(lamp.tracker, root=Path("/elsewhere")))) == Kept(), "another tracker"
    lamp.lists("Backend", "../backend")
    assert loaded(at, tracker_data.reader(lamp.tracker)) == Kept(), "another repo list"
    whole = at.read_text()
    for cut in (whole[:-1], whole[:20], ""):
        at.write_text(cut)
        assert loaded(at, by) == Kept(), "a file cut short"
    assert list(tmp_path.iterdir()) == [at]


def test_a_directory_that_takes_no_file_leaves_the_read_without_one(waiting: tuple[Project, Kept], tmp_path: Path) -> None:
    (tmp_path / "tracker-data").mkdir()
    keep(tmp_path / "tracker-data", "this reader", waiting[1])
    keep(tmp_path / "nowhere" / "tracker-data", "this reader", waiting[1])
    assert [path.name for path in tmp_path.iterdir()] == ["tracker-data"]


# ---- the script -------------------------------------------------------------


def test_the_script_takes_one_word_and_says_so_to_any_other(capsys: pytest.CaptureFixture[str]) -> None:
    assert (tracker_data.main(["--help"]), tracker_data.main([])) == (0, 2)
    assert capsys.readouterr().out.count("tracker_data.py data") == 2


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_script_prints_what_tracker_data_does_and_reads_a_ticket_changed_since(tmp_path: Path) -> None:
    here, lamp = Path(tracker_data.__file__).parent, Project(tmp_path / "lamp")
    lamp.ticket("one-flow")
    at = lamp.on_disk()

    def said(*command: str) -> str:
        return subprocess.run([here / command[0], *command[1:]], cwd=at, capture_output=True, text=True, check=True).stdout

    assert said("tracker_data.py", "data") == said("tracker.py", "data") == read_whole(lamp) + "\n"
    assert (at / "agent" / ".git" / "tracker-data").is_file()
    path = lamp.ticket("one-flow", status="claimed")
    path.write_text(lamp.texts[path])
    assert said("tracker_data.py", "data") == said("tracker.py", "data") == read_whole(lamp) + "\n"
    assert "tracker_data.py data" in said("tracker_data.py", "--help")
