"""A session's unit as the session goes on in another context: one place on the rail, and one address, for all of them."""

import io
import json
import os
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

import left_open
from hub.server import Handler

from fakes import InProcess, page, served, ticket
from fakes import recorded as recorded_as
from hub_checks import NOVICE, ORCHESTRATOR, SPIKER, TREE, WORKER, values

SESSION = "k7m4xffffffffff2"
FIRST, SECOND, THIRD, OTHER = ORCHESTRATOR, WORKER, NOVICE, SPIKER


@pytest.fixture
def alpha(w: InProcess) -> Path:
    """The session at work in its first context, with its page, a page it opened, a commit and the user's marks on it; another
    session began before it, and one after it."""
    alpha = w.repo("alpha", TREE)
    for session, at in ((OTHER, 1), (FIRST, 2), ("f" * 8, 3)):
        w.clock.tick(at)
        w.registered(session, cwd=alpha)
        w.view(session)
    w.opened(page(alpha / "agent/show/csv-import/plan.html"), FIRST)
    rendered(w, FIRST, "Map the columns")
    w.hub.kept.mark("pin", {"unit": FIRST, "place": 2})
    w.hub.kept.under_way("draft", str, {"unit": FIRST, "draft": "half a thought"})
    recorded_as(w.home, SESSION, FIRST)
    return alpha


def rendered(w: InProcess, context: str, title: str, **turn) -> str:
    """The context's session page, and the address it is served at."""
    directory = w.home / ".claude/session-pages" / context
    page(directory / "session.md", f"---\nsession: {context}\n---\n\n# {title}\n")
    w.turn_record(directory, 1, "Which way?", **turn)
    return served(page(directory / "index.html").resolve())


def cleared(w: InProcess, before: str, after: str, *contexts: str, recorded: bool = True) -> None:
    """The process of the session goes on in another context, which its record has once the hooks have run."""
    (w.home / ".claude/sessions" / f"{before[:8]}.json").unlink()
    w.registered(after, cwd=w.home / "repos/alpha")
    if recorded:
        recorded_as(w.home, SESSION, *contexts, before, after)


def test_a_session_keeps_its_place_its_marks_and_its_pages_in_the_context_it_goes_on_in(w: InProcess, alpha: Path) -> None:
    kept = ("title", "number", "started", "pinned", "visited", "tree", "worked_on", "called")
    before = w.view(FIRST)
    cleared(w, FIRST, SECOND)
    after = w.view(SECOND)
    assert values(after, *kept) == values(before, *kept) and after["pinned"]["place"] == 2
    assert [m["title"] for m in after["members"]] == [m["title"] for m in before["members"]]
    assert (w.view(FIRST), after["contexts"], len(w.rail())) == (None, [FIRST], 3)
    assert w.hub.kept.under_way("draft", str, {"unit": SECOND}) == (200, {"draft": "half a thought"})
    cleared(w, SECOND, THIRD, FIRST)
    assert values(w.view(THIRD), *kept, "contexts") == (*values(before, *kept), [FIRST, SECOND])


def test_a_unit_shows_the_page_of_the_context_before_until_the_new_one_has_its_own(w: InProcess, alpha: Path) -> None:
    first = rendered(w, FIRST, "Map the columns", questions=("Q1",))
    cleared(w, FIRST, SECOND)
    unit = w.view(SECOND)
    assert (unit["session_page"]["url"], [a["handle"] for a in unit["asks"]]) == (first, ["Q1"])
    second = rendered(w, SECOND, "Map the columns")
    unit = w.view(SECOND)
    assert (unit["session_page"]["url"], [m["url"] for m in unit["members"] if m["kind"] == "session"]) == (second, [second])


def test_a_session_moved_to_another_profile_keeps_its_page_as_the_member_it_was(w: InProcess, alpha: Path) -> None:
    before = [m["id"] for m in w.view(FIRST)["members"]]
    was = w.home / ".claude/session-pages" / FIRST
    moved = w.home / ".claude-other/session-pages" / FIRST
    page(moved / "index.html")
    (moved / "session.md").write_text((was / "session.md").read_text())
    (w.home / ".claude-other/projects").mkdir()
    (w.home / ".claude/sessions").rename(w.home / ".claude-other/sessions")
    unit = w.view(FIRST)
    assert unit["session_page"]["url"] == served((moved / "index.html").resolve()) and [m["id"] for m in unit["members"]] == before


def test_a_session_with_no_page_yet_goes_on_under_a_stand_in_of_its_own(w: InProcess, alpha: Path) -> None:
    recorded_as(w.home, "w2f9mffffffffff2", OTHER)
    (w.home / ".claude/sessions" / f"{OTHER[:8]}.json").unlink()
    w.registered(THIRD, cwd=alpha)
    recorded_as(w.home, "w2f9mffffffffff2", OTHER, THIRD)
    unit = w.view(THIRD)
    assert [m["url"] for m in unit["members"]] == [unit["session_page"]["url"]] == [f"/pages/{THIRD}"]
    assert unit["members"][0]["tracker"] == str(alpha / "agent/tickets")


def test_a_unit_made_before_the_record_has_the_new_context_joins_the_one_it_went_on_from(w: InProcess, alpha: Path) -> None:
    started = w.view(FIRST)["started"]
    cleared(w, FIRST, SECOND, recorded=False)
    w.clock.tick(50)
    w.opened(page(alpha / "agent/show/csv-import/later.html"), SECOND)
    assert w.view(SECOND)["started"] > started and w.view(FIRST)
    recorded_as(w.home, SESSION, FIRST, SECOND)
    unit = w.view(SECOND)
    assert (unit["started"], w.view(FIRST)) == (started, None)
    assert {"plan.html", "later.html"} <= {Path(m["url"]).name for m in unit["members"]}


def test_a_record_that_comes_late_reaches_the_rail_by_the_disk_watch(w: InProcess, alpha: Path) -> None:
    assert w.hub.disk.watch.start()
    try:
        cleared(w, FIRST, SECOND, recorded=False)
        assert w.view(SECOND) and w.view(FIRST)
        recorded_as(w.home, SESSION, FIRST, SECOND)
        assert w.view(SECOND)["pinned"] and not w.view(FIRST)
    finally:
        w.hub.disk.watch.off("the test is done")


def test_a_context_that_still_runs_keeps_its_unit(w: InProcess, alpha: Path) -> None:
    w.registered(SECOND, cwd=alpha)
    recorded_as(w.home, SESSION, FIRST, SECOND)
    assert w.view(FIRST)["pinned"] and not w.view(SECOND)["pinned"]


@pytest.mark.parametrize("named", [FIRST, SECOND, THIRD, SESSION[:4], SESSION])
def test_every_name_a_session_had_leads_to_its_unit(w: InProcess, alpha: Path, named: str) -> None:
    cleared(w, FIRST, SECOND)
    w.view(SECOND)
    cleared(w, SECOND, THIRD, FIRST)
    w.view(THIRD)
    assert w.hub.unit_answer(named)[1]["unit"] == THIRD
    assert w.hub.pages.addressed({"unit": named, "text": "go"}) == {"unit": THIRD, "text": "go"}
    assert w.opened(page(alpha / "agent/show/csv-import/late.html"), named)["unit"] == THIRD, "what a context before left running opens"


def test_a_name_that_is_no_sessions_is_left_as_it_is(w: InProcess, alpha: Path) -> None:
    assert [w.hub.pages.addressed(b) for b in ({"unit": "loose"}, {"unit": "nobody"}, {"unit": None}, ["x"])] == [{"unit": "loose"}, {"unit": "nobody"}, {"unit": None}, ["x"]]
    assert w.hub.unit_answer("nobody")[0] == 404


def test_what_is_staged_on_the_page_before_can_still_be_staged_and_taken_from_there(w: InProcess, alpha: Path) -> None:
    cleared(w, FIRST, SECOND)
    w.view(SECOND)
    stage = lambda **body: w.hub.staged({"unit": FIRST, **body})
    assert (stage()[1], stage(staged={"staged": {"Q1": {"pick": "a"}}})[0], stage()[1]) == ({"staged": None}, 200, {"staged": {"staged": {"Q1": {"pick": "a"}}}})
    assert w.hub.staged({"unit": SECOND}) == (200, {"staged": None})
    assert w.hub.staged({"unit": "nobody"})[0] == 404


def test_a_session_that_ended_is_found_by_an_earlier_context_in_its_latest(w: InProcess, alpha: Path) -> None:
    recorded_as(w.home, SESSION, FIRST, SECOND)
    for context in (FIRST, SECOND):
        page(w.home / ".claude/projects/-alpha" / f"{context}.jsonl", json.dumps({"type": "user", "sessionId": context, "cwd": str(alpha), "entrypoint": "cli", "message": {"content": "go"}}) + "\n")
    w.hub.kept.state_file(FIRST).unlink()
    assert w.hub.unit_answer(FIRST)[1]["unit"] == SECOND


@pytest.mark.parametrize("carried", [False, True], ids=["on the page before", "once the new page has taken it over"])
def test_a_question_put_off_stays_so_in_the_context_the_session_goes_on_in(
        w: InProcess, alpha: Path, monkeypatch: pytest.MonkeyPatch, carried: bool) -> None:
    rendered(w, FIRST, "Map the columns", questions=("Q1",))
    asked = w.view(FIRST)["asks"][0]
    assert w.hub.acts.act({"act": "later", "id": f"{FIRST}/Q1", "until": "an hour"})[0] == 200
    cleared(w, FIRST, SECOND)
    if carried:
        pages = w.home / ".claude/session-pages"
        rendered(w, SECOND, "Map the columns")
        (pages / SECOND / "previous").write_text(f"{FIRST}\n")
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(w.home / ".claude"))
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SECOND)
        assert left_open.put_on_page(left_open.left_open(FIRST, lambda *_: "HOST\tBASE\tTICKET\tLAST\tAT\n"))
        os.utime(pages / SECOND / "turns/00.md", (w.clock.now + 60,) * 2)
    [now] = w.view(SECOND)["asks"]
    assert values(now, "handle", "written") == values(asked, "handle", "written")
    assert [(key, mark["act"]) for key, mark in w.hub.acts.marks_of(w.hub.units.hub_view()).items()] == [(f"{SECOND}/Q1", "later")]


def test_the_words_in_the_box_of_both_contexts_are_kept(w: InProcess, alpha: Path) -> None:
    cleared(w, FIRST, SECOND, recorded=False)
    w.view(SECOND)
    w.hub.kept.under_way("draft", str, {"unit": SECOND, "draft": "and the other half"})
    recorded_as(w.home, SESSION, FIRST, SECOND)
    w.view(SECOND)
    assert w.hub.kept.under_way("draft", str, {"unit": SECOND}) == (200, {"draft": "half a thought\n\nand the other half"})


def test_what_a_tab_posts_under_an_earlier_name_reaches_the_unit_as_it_is_now(w: InProcess, alpha: Path) -> None:
    cleared(w, FIRST, SECOND)
    w.view(SECOND)

    def posts(path: str, body: bytes) -> Handler:
        request = Handler.__new__(Handler)
        request.server, request.path, request.rfile = SimpleNamespace(hub=w.hub), path, io.BytesIO(body)
        request.headers = Message()
        request.headers["Content-Length"] = str(len(body))
        return request

    said = json.dumps({"unit": FIRST, "text": "go"}).encode()
    assert (posts("/api/type", said).json()["unit"], posts("/api/staged", said).json(as_posted=True)["unit"]) == (SECOND, FIRST)
    status, answer = posts(f"/api/drop?unit={FIRST}&name=plot.png", b"png").drop()
    assert (status, Path(answer["path"]).parent.name, Path(answer["path"]).read_bytes()) == (200, SECOND, b"png")
