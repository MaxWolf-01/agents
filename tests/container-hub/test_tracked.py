"""What waits on the user in the trackers: the tickets and the retro's findings the hub lists beside what its sessions ask."""

import json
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
        page(agent / "tickets/torn.md", "no ticket")
        assert shown()[1] == ["the tickets of app"]
        (agent / "tickets/torn.md").unlink()
        page(agent / "retro/report.md").write_bytes(b"### F9 \xff")
        assert shown() == (["ticket/app:retry-uploads"], ["the retro's report of app"])
    finally:
        w.hub.disk.watch.off("the test is done")
