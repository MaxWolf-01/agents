"""What waits on the user in the trackers: the tickets and the retro's findings the hub lists beside what its sessions ask."""

import gzip
import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from fakes import InProcess, page

ORCHESTRATOR = "abababab-0000-4000-8000-000000000001"
TICKET = """---
status: {status}
priority: {priority}
size: S
{more}---

# Retry `failed` uploads

## Brief

A failed upload is lost.

## Acceptance criteria

- [ ] It is retried.
{questions}"""
ASKED = """
## Questions

- [D1] **Tell him after three?** Or keep it in the log.
- [D2] **Which colour?** Of the button.
  - Ruled 2026-12-01: grey.
"""
REPORT = """# Workflow retro: app

Run 2026-12-25, over 2026-12-23 to 2026-12-25. ids: F9, A2

## Top recommendation

F9.

## Findings and candidates

### F9 Uploads fail **unseen**

**Problem**: three uploads were lost.

**Suggestion**: 1. Retry them.

**Non-goals**: the downloads.

#### Evidence and references

- **State**: {state}
- **History**: first seen {seen}

### A2 One retry for all

**Problem**: two kinds of retry.

#### Evidence and references

- **State**: {other}

## Dismissed

- **F3** (agents) Too many colours. "leave it" (2026-12-01)
"""


@pytest.fixture
def agent(w: InProcess) -> Path:
    """The agent repo of `app`, whose board a session's unit shows."""
    code = w.repo("app", [("one-retry", None, ORCHESTRATOR)])
    page(code / "agent/board.html")
    w.registered(ORCHESTRATOR, "idle", cwd=code)
    return code / "agent"


def filed(w: InProcess, agent: Path, slug: str, status: str = "proposed", priority: int = 2, more: str = "", questions: str = "") -> None:
    page(agent / "tickets" / f"{slug}.md", TICKET.format(status=status, priority=priority, more=more, questions=questions))


def tracked(w: InProcess) -> dict[str, dict]:
    return {item["id"]: item for item in w.hub.units.hub_view()["tracked"]["items"]}


def test_a_ticket_waits_on_him_while_it_is_proposed_or_has_a_question_nobody_ruled_on(w: InProcess, agent: Path) -> None:
    filed(w, agent, "retry-uploads")
    filed(w, agent, "asked-uploads", status="open", questions=ASKED)
    filed(w, agent, "ruled-uploads", status="open", questions=ASKED.replace("log.\n", "log.\n  - Ruled 2026-12-02: tell him.\n"))
    filed(w, agent, "waiting-uploads", status="open", more="blocked-by: [retry-uploads]\n")
    filed(w, agent, "done-uploads", status="done", questions=ASKED)
    items = tracked(w)
    assert sorted(items) == ["ticket/app:asked-uploads", "ticket/app:retry-uploads"]
    assert items["ticket/app:retry-uploads"] | {"links": [], "sig": ""} == {
        "id": "ticket/app:retry-uploads", "kind": "ticket", "of": "app", "title": "Retry failed uploads", "detail": "A failed upload is lost.",
        "says": "proposed, priority 2, size S", "options": [], "asks": [], "unblocks": "waiting-uploads waits for it", "links": [], "sig": ""}
    assert (items["ticket/app:asked-uploads"]["options"], items["ticket/app:asked-uploads"]["asks"]) == (
        ["(D1) Tell him after three? Or keep it in the log."], ["asked-uploads D1"])


def test_a_finding_waits_on_him_while_nothing_has_taken_it_up(w: InProcess, agent: Path) -> None:
    assert tracked(w) == {}
    report = page(agent / "retro/report.md", REPORT.format(state="live. New this run.", other="taken up as `one-retry` (open)", seen="2026-12-25"))
    found = tracked(w)
    assert list(found) == ["finding/app:F9"]
    assert (found["finding/app:F9"]["title"], found["finding/app:F9"]["detail"], found["finding/app:F9"]["says"]) == (
        "Uploads fail unseen", "Problem: three uploads were lost. Suggestion: 1. Retry them.", "retro finding F9, 1 of 2 in the retro's order")
    assert found["finding/app:F9"]["links"][0]["href"].endswith("/agent/retro/report.html#f9")
    page(report, REPORT.format(state="taken up as `retry-uploads`", other="back since 2026-12-24", seen="2026-12-25"))
    assert list(tracked(w)) == ["finding/app:A2"], "what was mended and is seen again waits on him again"


def test_his_act_on_a_ticket_or_a_finding_holds_until_its_words_change(w: InProcess, agent: Path) -> None:
    filed(w, agent, "retry-uploads")
    report = page(agent / "retro/report.md", REPORT.format(state="live", other="taken up as `one-retry`", seen="2026-12-25"))
    ids = ["ticket/app:retry-uploads", "finding/app:F9"]
    for key in ids:
        assert w.hub.acts.act({"id": key, "act": "done", "word": "do it"})[0] == 200
    held = lambda: sorted(w.hub.acts.marks_of(w.hub.units.hub_view()))
    filed(w, agent, "retry-uploads", priority=1)
    page(report, REPORT.format(state="live", other="taken up as `one-retry`", seen="2026-12-23"))
    assert held() == sorted(ids)
    filed(w, agent, "retry-uploads", questions=ASKED)
    page(report, REPORT.format(state="live", other="taken up as `one-retry`", seen="2026-12-23").replace("three uploads", "nine uploads"))
    assert held() == []


def test_an_employers_tracker_stays_out_and_one_that_cannot_be_read_is_named(w: InProcess, agent: Path) -> None:
    def shown() -> tuple[list[str], list[str]]:
        """What is listed and what is named as unread, once nothing is being asked, by what the hub hears of alone."""
        for _ in range(5):
            w.hub.units.hub_view()
            w.hub.disk.behind.settled(60)
        waits = w.hub.units.hub_view()["tracked"]
        return [i["id"] for i in waits["items"]], [f["source"] for f in waits["failed"]]

    filed(w, agent, "retry-uploads")
    profiles = w.hub.queue.employers.PROFILES
    assert w.hub.disk.watch.start()
    try:
        assert shown() == (["ticket/app:retry-uploads"], [])
        page(profiles, json.dumps({"default": "own", "profiles": {"firm": {"dir": "~/.claude-firm", "paths": [str(agent.parent)]}}}))
        assert shown() == ([], [])
        page(profiles, "{torn")
        assert shown() == ([], ["the trackers"])
        profiles.unlink()
        assert shown() == (["ticket/app:retry-uploads"], [])
        page(profiles, "{torn")
        assert shown() == (["ticket/app:retry-uploads"], ["the trackers"]), "what was listed as his own stays"
        profiles.unlink()
        page(agent / "tickets/torn.md", "no ticket")
        assert shown() == (["ticket/app:retry-uploads"], ["the ticket torn of app"])
        (agent / "tickets/torn.md").unlink()
        page(agent / "retro/report.md").write_bytes(b"### F9 \xff")
        assert shown() == (["ticket/app:retry-uploads"], ["the retro's report of app"])
    finally:
        w.hub.disk.watch.off("the test is done")


@contextmanager
def started(w: InProcess, tracker_data: Callable[[Path], dict]) -> Iterator[Callable[[], dict | None]]:
    """The hub started anew from what the one before it kept, its trackers read by `tracker_data` behind its reads, as they are outside
    the tests; gives what it says of the trackers once a unit was read anew."""
    hub = w.loaded(w.hub.kept.state)
    hub.disk.behind.waits, hub.sources.tracker_data = False, tracker_data
    hub.units.take_up()
    assert hub.disk.watch.start()

    def said() -> dict | None:
        hub.units.read_hub()
        return hub.units.last_read()["read"][0]["tracked"]

    said.answered = lambda: hub.disk.behind.settled(60)
    try:
        yield said
    finally:
        hub.disk.behind.settled(60)
        hub.disk.watch.off("the test is done")


def ids(said: dict) -> list[str]:
    return [item["id"] for item in said["items"]]


def failed(said: dict) -> list[tuple]:
    return [(f["ids"], f["read"]) for f in said["failed"]]


def refuses(_: Path) -> dict:
    raise RuntimeError("tracker data: timed out")


APP = ["ticket/app:", "finding/app:"]


@pytest.fixture
def kept(w: InProcess, agent: Path) -> float:
    """A ticket and a finding wait, as a hub that is gone now last read them, and when that was."""
    filed(w, agent, "retry-uploads")
    page(agent / "retro/report.md", REPORT.format(state="live", other="taken up as `one-retry`", seen="2026-12-25"))
    w.rail()
    w.hub.units.keep_read(None)
    read_at = w.clock.now
    w.clock.tick(60)
    return read_at


BOTH = ["ticket/app:retry-uploads", "finding/app:F9"]


def rewritten(w: InProcess, change: Callable[[dict], object]) -> None:
    file = w.hub.units.kept_read_file()
    held = json.loads(gzip.decompress(file.read_bytes()))
    change(held)
    file.write_bytes(gzip.compress(json.dumps(held).encode()))


def of_another_version(w: InProcess) -> None:
    rewritten(w, lambda held: held.update(version=0))


def of_an_older_hub(w: InProcess) -> None:
    """The kept read as a hub from before the trackers read were named has it."""
    rewritten(w, lambda held: (held.pop("stood"), held.pop("roots"), held["read"][0]["tracked"].pop("read")))


def through_a_worktree(w: InProcess) -> None:
    """The unit's pages sit in a worktree of the agent repo, which alone names the tracker once its board cannot be told."""
    agent = w.home / "repos/app/agent"
    linked = w.answers.worktree(agent, w.home / "app-fix/agent")
    (linked / "tickets").mkdir(exist_ok=True)
    state = w.hub.kept.state_file(ORCHESTRATOR)
    state.write_text(state.read_text().replace(str(agent / "tickets"), str(linked / "tickets")))


def through_a_worktree_of_one_repo(w: InProcess) -> None:
    """The same where the code repo tracks `agent/` itself."""
    (w.home / "app-fix/.git").parent.mkdir()
    page(w.home / "app-fix/.git", f"gitdir: {w.home / 'repos/app/.git'}")
    (w.home / "app-fix/agent/tickets").mkdir(parents=True)
    state = w.hub.kept.state_file(ORCHESTRATOR)
    state.write_text(state.read_text().replace(str(w.home / "repos/app/agent/tickets"), str(w.home / "app-fix/agent/tickets")))


@pytest.mark.parametrize("before", [lambda w: None, of_another_version], ids=["its own version's", "another version's"])
def test_a_hub_just_started_lists_what_the_one_before_it_read_until_the_trackers_answer(w: InProcess, agent: Path, kept: float, before) -> None:
    before(w)
    (agent / "tickets/retry-uploads.md").unlink()
    answers, real = threading.Event(), w.hub.sources.tracker_data
    with started(w, lambda at: (answers.wait(60), real(at))[1]) as said:
        try:
            for _ in range(3):
                now = said()
                assert (ids(now), now["read"], now["failed"]) == (BOTH, ["app"], []), "as it stood, with no word of a failure"
        finally:
            answers.set()
        for _ in range(4):
            said.answered()
            now = said()
        assert (ids(now), now["read"], now["failed"]) == (["finding/app:F9"], ["app"], []), "what is gone from the tracker once it was read is gone"


@pytest.mark.parametrize("before", [lambda w: None, of_an_older_hub, through_a_worktree, through_a_worktree_of_one_repo],
                         ids=["as it was", "an older hub's", "through a worktree", "through a worktree of one repo"])
def test_a_tracker_that_cannot_be_read_since_the_hub_started_keeps_its_items_and_says_since_when(w: InProcess, kept: float, before) -> None:
    before(w)
    with started(w, refuses) as said:
        for _ in range(4):
            now = said()
            said.answered()
        assert (ids(now), now["read"], failed(now)) == (BOTH, [], [(APP, kept)])
        assert now["failed"][0]["why"] == "tracker data: timed out"


def test_a_hub_that_no_other_was_before_lists_no_trackers_until_they_answered(w: InProcess, kept: float) -> None:
    w.hub.units.kept_read_file().unlink()
    answers, real = threading.Event(), w.hub.sources.tracker_data
    with started(w, lambda at: (answers.wait(60), real(at))[1]) as said:
        try:
            assert said() is None, "an empty list would say that nothing waits there"
        finally:
            answers.set()
        for _ in range(4):
            said.answered()
            now = said()
        assert (ids(now), now["read"]) == (BOTH, ["app"])
    with started(w, refuses) as said:
        for _ in range(4):
            now = said()
            said.answered()
        assert (ids(now), now["read"], failed(now)) == ([], [], [(APP, None)]), "one that fails keeps no other off the list"


def test_a_ticket_that_does_not_read_is_named_in_one_line_and_hides_no_other(w: InProcess, agent: Path) -> None:
    said = lambda: w.hub.units.hub_view()["tracked"]
    for slug in ("retry-uploads", "retry-uploads-twice", "ask-him"):
        filed(w, agent, slug)
    said()
    since = w.clock.now
    filed(w, agent, "retry-uploads", status="opne")
    filed(w, agent, "lamp-ui", status="done", more="parent: jarvis-architecture-review\n")
    filed(w, agent, "a-child", more="parent: lamp-ui\n")
    filed(w, agent, "a-grandchild", more="parent: a-child\nblocked-by: [retry-uploads]\n")
    (agent / "tickets/retry-uploads-twice.md").unlink()
    now = said()
    w.clock.tick(60)
    [one] = said()["failed"]
    assert (one["source"], one["ids"], one["read"]) == ("the tickets lamp-ui, retry-uploads of app", ["ticket/app:lamp-ui", "ticket/app:retry-uploads"], since)
    assert [line.partition(" ")[0] for line in one["why"].splitlines()] == [f"{agent}/tickets/lamp-ui.md:5:", f"{agent}/tickets/retry-uploads.md:2:"]
    assert (sorted(ids(now)), now["read"]) == (["ticket/app:a-child", "ticket/app:a-grandchild", "ticket/app:ask-him", "ticket/app:retry-uploads"], ["app"]), (
        "the one that was listed stays as it was, and one that is gone goes")
    says = {item["id"]: item["says"].partition("size S")[2] for item in now["items"]}
    assert (says["ticket/app:a-child"], says["ticket/app:ask-him"]) == (", hangs on lamp-ui, which cannot be read", "")
    assert says["ticket/app:a-grandchild"] == ", hangs on lamp-ui, retry-uploads, which cannot be read"
    filed(w, agent, "retry-uploads", status="claimed")
    assert [(f["ids"], f["read"]) for f in said()["failed"]] == [(["ticket/app:lamp-ui"], None)], "it was never listed"
    (agent / "tickets/lamp-ui.md").unlink()
    for slug in ("a-child", "a-grandchild"):
        (agent / f"tickets/{slug}.md").unlink()
    assert (ids(said()), said()["failed"]) == (["ticket/app:ask-him"], [])


def test_a_unit_stays_on_its_tree_while_the_ticket_does_not_read(w: InProcess, agent: Path) -> None:
    tree = lambda: [(u["tree"], [t["status"] for t in u["tickets"]]) for u in w.rail()]
    before = tree()
    assert before[0][0] == "one-retry"
    filed(w, agent, "retries")
    filed(w, agent, "one-retry", status="opne", more="parent: retries\n")
    assert tree() == [("retries", ["unread"])], "its parent's, which its file still names"


def test_a_tracker_failing_while_the_hub_runs_says_the_time_it_was_last_read_and_only_its_own_items_stay(
    w: InProcess, agent: Path, kept: float, monkeypatch: pytest.MonkeyPatch) -> None:
    said = lambda: w.hub.units.hub_view()["tracked"]
    assert (ids(said()), said()["read"], said()["failed"]) == (BOTH, ["app"], [])
    real = w.hub.sources.tracker_data
    monkeypatch.setattr(w.hub.sources, "tracker_data", refuses)
    changed = page(agent / "tickets/changed.md", TICKET.format(status="open", priority=2, more="", questions=""))
    since = w.clock.now
    assert (ids(said()), said()["read"], failed(said())) == (BOTH, [], [(["ticket/app:"], since)])
    w.clock.tick(60)
    page(agent / "retro/report.md").write_bytes(b"### F9 \xff")
    assert (ids(said()), failed(said())) == (BOTH, [(["ticket/app:"], since), (["finding/app:"], w.clock.now)])
    monkeypatch.setattr(w.hub.sources, "tracker_data", real)
    changed.unlink()
    (agent / "tickets/retry-uploads.md").unlink()
    (agent / "retro/report.md").unlink()
    assert (said()["items"], said()["read"], said()["failed"]) == ([], ["app"], [])


def test_another_failure_over_one_moves_no_time_it_was_last_read_nor_does_a_start(w: InProcess, agent: Path, kept: float) -> None:
    said = lambda: failed(w.hub.units.hub_view()["tracked"])
    page(agent / "retro/report.md").write_bytes(b"### F9 \xff")
    since = w.clock.now
    assert said() == [(["finding/app:"], since)]
    w.clock.tick(60)
    page(w.hub.queue.employers.PROFILES, "{torn")
    assert said() == [(sorted(APP), since)]
    w.clock.tick(60)
    w.hub.queue.employers.PROFILES.unlink()
    assert said() == [(["finding/app:"], since)]
    w.hub.units.keep_read(None)
    w.clock.tick(60)
    with started(w, refuses) as started_said:
        for _ in range(4):
            now = started_said()
            started_said.answered()
        assert failed(now) == [(APP, since)]


def torn_state(w: InProcess, session: str = ORCHESTRATOR) -> None:
    state = w.hub.kept.state_file(session)
    held = json.loads(state.read_text())
    state.write_text(json.dumps({**held, "members": [*held["members"], 3]}))


def test_a_unit_that_cannot_be_listed_takes_no_tracker_with_it(w: InProcess, kept: float) -> None:
    w.rail()
    torn_state(w)
    assert (w.rail(), ids(w.hub.units.hub_view()["tracked"])) == ([], BOTH)
    with started(w, w.hub.sources.tracker_data) as said:
        for _ in range(4):
            now = said()
            said.answered()
        assert (ids(now), now["failed"][0]["ids"]) == (BOTH, sorted(APP)), "nor in a hub that starts with it"


def test_a_ticket_that_does_not_read_is_named_once_and_goes_once_mended_while_another_unit_cannot_be_listed(w: InProcess, agent: Path) -> None:
    other = "cdcdcdcd-0000-4000-8000-000000000002"
    code = w.repo("other", [("some-ticket", None, other)])
    page(code / "agent/board.html")
    w.registered(other, "idle", cwd=code)
    filed(w, agent, "retry-uploads")
    w.rail()
    said = lambda: w.hub.units.hub_view()["tracked"]
    said()
    torn_state(w, other)
    filed(w, agent, "retry-uploads", status="opne")
    said()
    w.rail()
    assert [f["source"] for f in said()["failed"] if "ticket/app:retry-uploads" in f["ids"]] == ["the ticket retry-uploads of app"]
    filed(w, agent, "retry-uploads", status="claimed")
    said()
    now = said()
    assert "ticket/app:retry-uploads" not in [*ids(now), *(start for f in now["failed"] for start in f["ids"])]
    assert [f["source"] for f in now["failed"]] == ["what a session that cannot be listed shows"]


def test_a_tracker_that_is_no_ones_any_more_goes_with_its_items(w: InProcess, kept: float) -> None:
    w.rail()
    w.ended(ORCHESTRATOR)
    w.hub.kept.state_file(ORCHESTRATOR).unlink()
    now = w.hub.units.hub_view()["tracked"]
    assert (now["items"], now["read"], now["failed"]) == ([], [], [])
