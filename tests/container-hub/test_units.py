"""The units of the hub: which one a page lands in, its title, its pages and their lanes, and what leaves.

No session here runs in a tmux pane: what the hub does in tmux, and what only its server does, is server.test's.
"""

import hashlib
import json
import os
import shutil
import sys
import urllib.parse
from pathlib import Path

import pytest

from fakes import NO_COMMIT, SELF_STARTED, InProcess, diffview_page, page, served, ticket, ticket_text
from fakes import recorded as recorded_as
from hub_checks import NOVICE, ORCHESTRATOR, SPIKER, STRANGER, TREE, WORKER, epoch, line, said, titled, transcript_of, values, written
from hub.disk_watch import RETRY_FIRST
from hub.hub_state import write_json
from hub.session.ownership import USER

RETIRER = "ffffffff-0000-4000-8000-000000000006"
LATECOMER = "cdcdcdcd-0000-4000-8000-000000000008"  # renders its session page late


@pytest.fixture
def alpha(w: InProcess) -> Path:
    return w.repo("alpha", TREE)


def lane(w: InProcess, path: Path, session: str = ORCHESTRATOR) -> str:
    return w.member_of(w.opened(path, session))["lane"]


# --- where a page lands


def test_a_page_goes_to_the_unit_of_the_session_that_opened_it(w: InProcess, alpha: Path) -> None:
    beta = w.repo("beta", [("map-columns", None, STRANGER)])
    one = w.opened(page(alpha / "agent/show/csv-import/index.html"), WORKER)
    assert (one["unit"], one["action"]) == (WORKER, "added"), "the session's unit, whatever ticket the page's path names"
    assert values(w.view(WORKER), "tree", "repo", "board") == ("map-columns", "alpha", None), "the ticket's tree beside it, and no board yet"
    other = w.opened(page(beta / "agent/show/map-columns/index.html"), WORKER)
    assert (other["unit"], len(w.view(WORKER)["members"])) == (WORKER, 2), "a session's pages in two repos are one unit"
    by_stranger = w.opened(alpha / "agent/show/csv-import/index.html", STRANGER)
    assert values(by_stranger, "unit", "id") == (STRANGER, one["id"]), "opened by another session, it is a member of that session's unit too"
    assert len(w.view(WORKER)["members"]) == 2


def test_a_second_open_of_a_page_brings_the_same_member_forward(w: InProcess, alpha: Path) -> None:
    first = w.opened(page(alpha / "agent/show/csv-import/index.html"), WORKER)
    w.hub.kept.mark("close", {"unit": WORKER, "id": first["id"]})
    assert w.member_of(first)["closed"] is True, "a closed page stays a member"
    again = w.opened(alpha / "agent/show/csv-import/index.html", WORKER)
    assert values(again, "action", "id") == ("reopened", first["id"])
    assert w.member_of(first)["closed"] is False
    relative = w.opened("agent/show/csv-import/index.html", WORKER, cwd=str(alpha))
    assert relative["id"] == first["id"], "named relative to the opener's directory, it is the page its absolute path is"
    assert len(w.view(WORKER)["members"]) == 1


def test_a_ticket_file_lands_in_the_openers_unit_as_a_page_of_that_ticket(w: InProcess, alpha: Path) -> None:
    opened = w.opened(alpha / "agent/tickets/csv-import.md", WORKER)
    assert (opened["unit"], w.member_of(opened)["ticket"]) == (WORKER, "csv-import")


@pytest.mark.parametrize("body", ["<script>const DATA = {not json</script>", '<script>const DATA = {"sources": [{"kind": "git"}]}</script>'],
                         ids=["DATA that is no JSON", "sources without files"])
def test_a_page_that_only_looks_like_a_diffview_opens_like_any_other(w: InProcess, alpha: Path, body: str) -> None:
    assert w.opened(page(alpha / "agent/show/csv-import/broken.html", body), WORKER)["unit"] == WORKER


def test_a_directory_named_like_a_page_opens(w: InProcess, alpha: Path) -> None:
    assert w.opened(page(alpha / "agent/show/csv-import/deck.html/index.html").parent, WORKER)["unit"] == WORKER


def test_a_page_under_no_ticket_is_of_the_ticket_its_session_committed_on_last(w: InProcess, alpha: Path) -> None:
    note = w.opened(page(w.home / "notes/scratch.html"), ORCHESTRATOR, cwd=str(alpha))
    assert (note["unit"], w.member_of(note)["ticket"], w.view(ORCHESTRATOR)["tree"]) == (ORCHESTRATOR, "csv-import", "map-columns")
    w.committed(alpha / "agent", "drop-zone", ORCHESTRATOR)
    later = w.opened(page(w.home / "notes/later.html"), ORCHESTRATOR, cwd=str(alpha))
    assert (later["unit"], w.member_of(later)["ticket"], w.view(ORCHESTRATOR)["tree"]) == (ORCHESTRATOR, "drop-zone", "drop-zone")
    (alpha / "agent/tickets/drop-zone.md").unlink()
    after = w.opened(page(w.home / "notes/after.html"), ORCHESTRATOR, cwd=str(alpha))
    assert w.member_of(after)["ticket"] == "csv-import", "that ticket retired, it is of the one before"


# --- a unit's title


def test_a_session_with_no_commits_whose_pages_name_no_ticket_has_a_unit_with_no_tree(w: InProcess, alpha: Path) -> None:
    novice = w.opened(page(w.home / "notes/scratch.html"), NOVICE, cwd=str(alpha))
    assert (novice["unit"], w.view(NOVICE)["tree"]) == (NOVICE, None)


def test_a_unit_is_titled_by_its_session_id_then_its_registry_name_then_its_transcripts_title(w: InProcess, alpha: Path) -> None:
    w.opened(page(w.home / "notes/scratch.html"), NOVICE, cwd=str(alpha))
    names = lambda: values(w.view(NOVICE), "title", "short")
    assert names() == (f"session {NOVICE[:8]}", NOVICE[:8])
    w.registered(NOVICE, name="novice-name")
    assert names() == ("novice-name", "novice-name")
    transcript = transcript_of(w, NOVICE)
    written(transcript, titled("ai", "Instagram saves", NOVICE), said(0, "x"), titled("ai", "Instagram saves pass 1", NOVICE))
    assert names() == ("Instagram saves pass 1", "novice-name"), "the last of Claude Code's own titles; its name stays its short id"
    renamed = titled("custom", "saves again", NOVICE)
    written(transcript, titled("custom", "saves", NOVICE), titled("ai", "Instagram saves pass 2", NOVICE), renamed[:30])
    assert names()[0] == "saves", "the user's /rename over it, whichever came last, a line still being written not yet"
    written(transcript, renamed[30:])
    assert names()[0] == "saves again", "a title line counts once it is written whole"


def test_a_session_page_titles_its_sessions_unit_over_its_registry_name(w: InProcess, alpha: Path) -> None:
    kept = w.home / ".claude-other/session-pages" / WORKER
    assert w.opened(page(kept / "index.html"))["unit"] == WORKER, "whoever opens it, under any account"
    page(kept / "session.md", "---\nsession: x\n---\n\n# Import the CSV files\n\n## Brief\n")
    w.registered(WORKER, name="worker-name")
    assert values(w.view(WORKER), "title", "resume") == ("Import the CSV files", f"claude --resume {WORKER}")


# --- a session page, and the pages beside it


def test_a_session_page_goes_to_its_sessions_unit_under_no_ticket(w: InProcess, alpha: Path) -> None:
    kept = w.home / ".claude/session-pages" / ORCHESTRATOR
    page(kept / "agent-repo", f"{alpha / 'agent'}\n")
    member = w.member_of(opened := w.opened(page(kept / "index.html"), ORCHESTRATOR))
    assert (opened["unit"], *values(member, "ticket", "kind")) == (ORCHESTRATOR, None, "session")
    assert member["tracker"] == str(alpha / "agent/tickets"), "the tracker of the agent repo its directory names"
    assert {"map-columns", "csv-import"} <= {t["slug"] for t in w.view(ORCHESTRATOR)["tickets"]}


def test_a_session_page_under_the_account_is_read_over_one_an_older_mx_wrote_in_the_agent_repo(w: InProcess, alpha: Path) -> None:
    older, kept = alpha / f"agent/sessions/{STRANGER}", w.home / ".claude/session-pages" / STRANGER
    assert w.opened(page(older / "index.html"))["unit"] == STRANGER
    page(older / "session.md", "---\nsession: x\n---\n\n# Map the columns\n")
    assert w.view(STRANGER)["title"] == "Map the columns"
    page(kept / "session.md", "---\nsession: x\n---\n\n# Map the columns, carried on\n")
    page(kept / "agent-repo", f"{alpha / 'agent'}\n")
    page(kept / "index.html")
    assert (w.view(STRANGER)["title"], w.view(STRANGER)["session_page"]["url"]) == ("Map the columns, carried on", served(kept / "index.html"))


def test_a_session_page_under_an_account_that_is_a_link_heads_its_unit(w: InProcess, alpha: Path) -> None:
    (w.home / ".claude-linked").symlink_to(w.scratch / "accounts/linked", target_is_directory=True)
    kept = w.scratch / "accounts/linked/session-pages" / SPIKER
    page(kept / "index.html")
    page(kept / "agent-repo", f"{alpha / 'agent'}\n")
    record = page(kept / "session.md", "---\nsession: x\n---\n\n# Spike\n")
    assert w.hub.serving.servable(record), "/f/ serves what the page is rendered from, opened or not"
    opened = w.opened(w.home / ".claude-linked/session-pages" / SPIKER / "index.html")
    assert (opened["unit"], w.member_of(opened)["kind"]) == (SPIKER, "session")


def test_a_page_in_a_sessions_own_show_is_a_page_of_the_unit_like_any_other(w: InProcess, alpha: Path) -> None:
    kept = w.home / ".claude/session-pages" / ORCHESTRATOR
    shown = w.opened(page(kept / "show/proxy/index.html"), ORCHESTRATOR)
    assert (shown["unit"], *values(w.member_of(shown), "kind", "lane", "title")) == (ORCHESTRATOR, "show", "concept", "proxy/index.html")
    assert w.clicked(kept / "show/proxy/index.html", WORKER)["unit"] == WORKER, "clicked in another unit's page, it joins that unit"
    committed = w.opened(page(alpha / f"agent/sessions/{STRANGER}/show/figure.html"), STRANGER)
    assert values(w.member_of(committed), "kind", "title") == ("show", "figure.html"), "one committed into the agent repo too"
    filed = w.hub.kept.load(ORCHESTRATOR)
    next(m for m in filed["members"] if m["id"] == shown["id"]).update(kind="session", title="session x")
    w.hub.kept.save(filed)
    w.opened(kept / "show/proxy/index.html", ORCHESTRATOR)
    assert values(w.member_of(shown), "kind", "title") == ("show", "proxy/index.html"), "one an older hub filed as the session page, once opened"


def test_a_units_session_page_lists_every_page_of_the_unit(w: InProcess, alpha: Path) -> None:
    """The property one-hub-tab#P2, a minimized page included."""
    shown = page(alpha / "agent/show/csv-import/index.html")
    figure = page(alpha / "agent/show/csv-import/flow.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
    w.opened(shown, STRANGER)
    # The column as the mx renderer writes it: each link carries the absolute path of the file it opens, or the URL as
    # written. A link elsewhere on the page (a turn's chip) repeats one of the column's.
    session_page = page(alpha / f"agent/sessions/{STRANGER}/index.html", f"""<!doctype html><main>
      <details class="turn"><summary>turn 2 <span class="chip"><a href="#" data-artefact="{shown}">csv</a></span></summary></details>
      <aside class="column" id="artefacts"><section class="group" id="a02"><ol>
        <li><kbd class="n">1</kbd><a class="artefact" href="#" data-artefact="{figure}">flow</a></li>
        <li><kbd class="n">2</kbd><a class="artefact" href="#" data-artefact="{shown}">csv</a></li>
      </ol></section><section class="group" id="a01"><ol>
        <li><kbd class="n">1</kbd><a class="artefact" href="#" data-artefact="{figure}">flow again</a></li>
        <li><kbd class="n">2</kbd><a class="artefact" href="#" data-artefact="https://example.invalid/app?x=1&amp;y=2">app</a></li>
      </ol></section></aside></main>""")
    w.opened(session_page, STRANGER)
    stray = w.opened(stray_path := page(w.home / "notes/stray.html"), STRANGER)
    w.hub.kept.mark("close", {"unit": STRANGER, "id": stray["id"]})
    w.clock.tick()
    aside = w.opened(aside_path := page(w.home / "notes/aside.html"), STRANGER)  # opened after stray, though named before it
    pages, app = w.view(STRANGER)["pages"], "https://example.invalid/app?x=1&y=2"
    assert [values(p, "url", "artefact", "linked") for p in pages] == [
        (served(figure), str(figure), True), (served(shown), str(shown), True), (app, app, True),
        (served(stray_path), str(stray_path), False), (served(aside_path), str(aside_path), False),
    ], "its column's links in their order, once each, then the pages no turn links, as opened; the list itself not on it"
    assert [p["id"] for p in pages[-2:]] == [stray["id"], aside["id"]], "each by the id it has as a member"


def test_a_member_no_turn_links_is_in_its_units_pages_as_it_was_opened(w: InProcess, alpha: Path) -> None:
    note = page(w.home / "notes/scratch.html")
    member = w.member_of(w.opened(note, ORCHESTRATOR, cwd=str(alpha)))
    assert w.view(ORCHESTRATOR)["pages"] == [{"url": member["url"], "id": member["id"], "artefact": str(note.resolve()), "linked": False,
                                              "ticket": "csv-import", "kind": "page", "title": "scratch.html", "lane": "output"}]


# --- where no session page lists a unit's pages, a stand-in in the session lane does, until one exists


def test_a_page_no_session_opened_lands_with_the_loose_pages(w: InProcess, alpha: Path) -> None:
    loose = w.opened(page(w.home / "notes/unclaimed.html"))
    unit = w.view(loose["unit"])
    assert (loose["unit"], w.number("loose"), *values(unit, "title", "resume", "state", "account")) == ("loose", None, "loose pages", "", None, None)
    assert unit["session_page"]["url"] == "/pages/loose"
    assert 'id="artefacts"' in w.hub.serving.stand_in_page(unit).decode(), "with the column the hub tab fills"
    eta = w.repo("eta", [("lonely", None, STRANGER)])
    w.opened(page(eta / "agent/show/lonely/index.html"))
    w.view("loose")
    (eta / "agent/tickets/lonely.md").unlink()
    assert loose["id"] in [m["id"] for m in w.view("loose")["members"]], "a tree retired takes no loose page of no tree"


def test_a_unit_has_a_stand_in_until_its_session_page_is_rendered(w: InProcess, alpha: Path) -> None:
    late = w.opened(page(alpha / "agent/show/csv-import/late.html"), LATECOMER)
    stand_in = w.view(LATECOMER)["session_page"]["url"]
    assert stand_in == f"/pages/{LATECOMER}"
    w.clicked(stand_in, LATECOMER)
    unit = w.view(LATECOMER)
    assert [values(m, "kind", "lane") for m in unit["members"] if m["url"] == stand_in] == [("session", "session")]
    assert [p["id"] for p in unit["pages"]] == [late["id"]], "it lists the unit's pages but itself"
    real = served(page(alpha / f"agent/sessions/{LATECOMER}/index.html").resolve())
    unit = w.view(LATECOMER)
    assert (unit["session_page"]["url"], [m["url"] for m in unit["members"] if m["kind"] == "session"]) == (real, [real])


# --- the board: the rail's, opened over the hub tab, never a page of a unit


def test_a_board_opens_over_the_hub_tab_and_joins_no_unit(w: InProcess, alpha: Path) -> None:
    shown = page(alpha / "agent/show/csv-import/index.html")
    session_page = alpha / f"agent/sessions/{ORCHESTRATOR}/index.html"
    w.opened(shown, STRANGER)
    w.opened(page(session_page), ORCHESTRATOR)
    board = page(alpha / "agent/board.html", "<!doctype html><h1>board</h1>")
    members = lambda: {u["unit"]: [m["id"] for m in u["members"]] for u in w.rail()}
    before = members()
    for answer in (w.opened(board, ORCHESTRATOR), w.clicked(served(board), STRANGER)):
        assert (answer["board"], answer.get("unit"), members()) == (served(board), None, before)
    page(session_page, f"""<!doctype html><aside class="column" id="artefacts"><ol>
      <li><a class="artefact" href="#" data-artefact="{board}">board</a></li>
      <li><a class="artefact" href="#" data-artefact="{shown}">csv</a></li></ol></aside>""")
    assert [p["url"] for p in w.view(ORCHESTRATOR)["pages"] if p["linked"]] == [served(shown)], "linked by a session page, it is none of its pages"


def test_a_units_board_is_its_trees_marking_the_tickets_its_session_works_on(w: InProcess, alpha: Path) -> None:
    agent = alpha / "agent"
    w.opened(page(agent / "show/csv-import/index.html"), WORKER)
    w.opened(page(agent / f"sessions/{ORCHESTRATOR}/index.html"), ORCHESTRATOR)
    w.committed(agent, "drop-zone", ORCHESTRATOR)
    board = served(page(agent / "board.html"))
    worked_on = lambda session: (w.view(session)["board"], sorted(w.view(session)["worked_on"]))
    assert worked_on(ORCHESTRATOR) == (board, ["csv-import", "drop-zone", "map-columns"])
    ticket(agent, "drop-zone", "done")
    assert worked_on(ORCHESTRATOR) == (board, ["csv-import", "map-columns"]), "a done ticket is worked on no more"
    assert worked_on(WORKER) == (board, []), "a session that committed on none there works on none, whatever its pages name"


# --- what never opens, and a page's lane, from what it is


def test_what_is_for_agents_never_opens(w: InProcess, alpha: Path) -> None:
    agent = alpha / "agent"
    report = w.opened(page(agent / "show/csv-import/report.md", "## Comments\n"), WORKER)
    assert ("skipped" in report, report["open"]) == (True, None)
    assert "not opened" in report["say"] and "report" in report["say"], "the line the caller prints says why"
    assert "skipped" in w.opened(page(agent / "diffviews/tracker.html", diffview_page(agent, "tickets/csv-import.md")), ORCHESTRATOR)


@pytest.mark.parametrize(("path", "body"), [
    ("prototypes/csv-import/report.md", "# what the prototype showed\n"),
    ("diffviews/mixed.html", ("tickets/csv-import.md", "show/csv-import/plan.md")),
], ids=["a report beside a prototype", "a diffview of a ticket and a show file"])
def test_what_is_for_the_user_too_opens(w: InProcess, alpha: Path, path: str, body: str | tuple[str, ...]) -> None:
    agent = alpha / "agent"
    assert w.opened(page(agent / path, body if isinstance(body, str) else diffview_page(agent, *body)), WORKER)["unit"] == WORKER


def test_a_pages_lane_follows_from_what_it_is(w: InProcess, alpha: Path) -> None:
    show, notes = alpha / "agent/show/csv-import", w.home / "notes"
    code = diffview_page(alpha, "notes.txt")
    assert {
        "a session page": lane(w, page(alpha / f"agent/sessions/{ORCHESTRATOR}/index.html")),
        "a diffview": lane(w, page(alpha / "agent/diffviews/csv-import.html", code)),
        "a diffview written elsewhere": lane(w, page(notes / "review.html", code)),
        "a page that only looks like one": lane(w, page(show / "broken.html", "<script>const DATA = {not json</script>")),
        "a show's image": lane(w, page(show / "figures/plot.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')),
        "a show's other pages": lane(w, page(show / "notes.md", "# notes\n")),
        "an image elsewhere": lane(w, page(notes / "sketch.png", "png")),
        "a page elsewhere": lane(w, page(notes / "scratch.html")),
        "a prototype": lane(w, page(alpha / "agent/prototypes/csv-import/index.html")),
    } == {
        "a session page": "session", "a diffview": "code", "a diffview written elsewhere": "code", "a page that only looks like one": "concept",
        "a show's image": "concept", "a show's other pages": "concept", "an image elsewhere": "concept", "a page elsewhere": "output",
        "a prototype": "output"}


def test_an_agents_lane_overrides_it_until_an_agent_names_another(w: InProcess) -> None:
    note = page(w.home / "notes/scratch.html")
    opened = w.opened(note, ORCHESTRATOR, lane="concept")
    assert opened["say"].endswith(", lane concept")
    assert lane(w, note) == "concept", "a page opened again without a lane keeps the one it had"
    assert [p["lane"] for p in w.view(ORCHESTRATOR)["pages"]] == ["concept"]
    w.opened(note, ORCHESTRATOR, lane="output")
    assert w.member_of(opened)["lane"] == "output"


def test_a_lane_there_is_none_of_is_refused_naming_the_lanes(w: InProcess) -> None:
    body = {"target": str(page(w.home / "notes/scratch.html")), "session": ORCHESTRATOR, "lane": "diff"}
    status, answer = w.hub.serving.open_page(body, w.origins, from_page=False)
    assert status == 400 and "session, concept, output, code" in answer["error"]


# --- the tracker drives the hub tab


def test_a_tickets_status_in_the_tracker_is_the_hub_tabs(w: InProcess, alpha: Path) -> None:
    w.opened(page(w.home / "notes/scratch.html"), ORCHESTRATOR, cwd=str(alpha))
    ticket(alpha / "agent", "csv-import", "done", "map-columns")
    assert {t["slug"]: t["status"] for t in w.view(ORCHESTRATOR)["tickets"]}["csv-import"] == "done"


def test_a_unit_whose_ticket_left_the_tracker_before_it_was_read_has_no_tree(w: InProcess, alpha: Path) -> None:
    ticket(alpha / "agent", "spike", "open", "map-columns")
    w.opened(page(alpha / "agent/show/spike/index.html"), SPIKER)
    (alpha / "agent/tickets/spike.md").unlink()
    gone = {"slug": "spike", "status": "gone", "title": "spike", "diff": []}
    assert values(w.view(SPIKER), "tree", "visited", "tickets") == (None, 0, [gone])


def recorded(agent: Path, slug: str, *ranges: str) -> None:
    """The ticket, with these ranges in its `diff:`."""
    page(agent / f"tickets/{slug}.md", ticket_text(slug).replace("size: S\n", "size: S\ndiff:\n" + "".join(f"  - {r}\n" for r in ranges)))


def test_a_tickets_recorded_code_ranges_render_when_opened_without_its_agent_ranges(w: InProcess, alpha: Path) -> None:
    agent = (alpha / "agent").resolve()
    recorded(agent, "map-columns", "code@1a1a1a1..2b2b2b2", "agent@3c3c3c3..4d4d4d4")
    # what the hub cached before it left agent ranges out: one page of both ranges, keyed by both
    old = hashlib.sha1(f"{alpha}@1a1a1a1..2b2b2b2 {agent}@3c3c3c3..4d4d4d4".encode()).hexdigest()[:8]
    page(w.hub.kept.state / "diffs" / f"map-columns-{old}.html", "stale render")
    rendered, status, _ = w.hub.serving.render_diff(agent / "tickets", "map-columns")
    assert (status, w.renders) == (200, [[f"{alpha.resolve()}@1a1a1a1..2b2b2b2"]])
    assert "stale render" not in rendered.read_text()
    assert w.hub.serving.render_diff(agent / "tickets", "map-columns")[0] == rendered and len(w.renders) == 1, "a range is rendered once"


def test_a_ticket_with_no_code_range_recorded_has_no_diff_to_render(w: InProcess, alpha: Path) -> None:
    agent = alpha / "agent"
    recorded(agent, "drop-zone", "agent@3c3c3c3..4d4d4d4")
    assert [w.hub.serving.render_diff(agent / "tickets", slug)[1] for slug in ("drop-zone", "csv-import")] == [404, 404]


def test_a_recorded_range_diffview_cannot_render_answers_why(w: InProcess, alpha: Path) -> None:
    recorded(alpha / "agent", "map-columns", f"code@1a1a1a1..{NO_COMMIT}")
    rendered, status, why = w.hub.serving.render_diff(alpha / "agent/tickets", "map-columns")
    assert (rendered, status) == (None, 502) and NO_COMMIT in why


def test_a_recorded_range_clicked_in_the_hub_tab_becomes_a_member_of_its_unit(w: InProcess, alpha: Path) -> None:
    recorded(alpha / "agent", "map-columns", "code@1a1a1a1..2b2b2b2")
    url = "/diff?" + urllib.parse.urlencode({"tracker": str((alpha / "agent/tickets").resolve()), "ticket": "map-columns"})
    clicked = w.clicked(url, ORCHESTRATOR, title="diff · code@1a1a1a1..2b2b2b2")
    assert (clicked["unit"], *values(w.member_of(clicked), "kind", "ticket", "title", "by")) == (
        ORCHESTRATOR, "diff", "map-columns", "diff · code@1a1a1a1..2b2b2b2", "user")


# --- the jobs a session waits on, as `job running` lists them. Which session a job is: mx/adapters/test_session_jobs.py


def waits(w: InProcess, session: str) -> list[tuple[str, str, bool]]:
    return [values(r, "what", "command", "watcher") for r in w.view(session)["background"]]


@pytest.fixture
def waiting(w: InProcess) -> InProcess:
    """NOVICE's session, idle, with three jobs of its own that run, and one of an agent spawned for it."""
    w.opened(page(w.home / "notes/scratch.html"), NOVICE)
    w.registered(NOVICE)
    w.job("backend-wait", NOVICE, waits=False, command="gh pr checks --watch", agent=(os.getpid(), SELF_STARTED), started="2026-10-12T15:25:00+02:00")
    w.job("review-watch", NOVICE, waits=False, command="diffview a..b --watch --open", until_stopped=True, started="2026-10-12T13:27:00+00:00")
    w.job("make-1a2b3c", NOVICE, waits=False, command="bash -c 'eval make test'", as_="make test", call=True, returned=True,
          started="2026-10-12T13:26:00+00:00")
    w.job("docs-survey", "5ba5ba5b-0000-4000-8000-00000000000a", waits=False, origin=NOVICE, origin_agent=(os.getpid(), SELF_STARTED), command="make docs", as_="subagent docs",
          started="2026-10-12T13:28:00+00:00")
    return w


RUNNING = [("backend-wait", "gh pr checks --watch", False), ("make-1a2b3c", "make test", False),
           ("review-watch", "diffview a..b --watch --open", True), ("docs-survey", "subagent docs", False)]
"""The oldest first, each as --as names it."""


def test_an_idle_session_waits_on_each_of_its_jobs_that_still_run(waiting: InProcess) -> None:
    waiting.job("ls-4d5e6f", NOVICE, waits=False, command="ls", call=True)  # which has not returned
    waiting.job("old-build", NOVICE, waits=False, command="make old", ended=True)
    waiting.job("strangers", STRANGER, waits=False, command="make strange")
    written(transcript_of(waiting, NOVICE), line(type="assistant", timestamp="2026-10-12T13:20:00.000Z", message={"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_bg", "name": "Bash", "input": {"command": "make test", "run_in_background": True}}]}))
    assert (waiting.view(NOVICE)["state"], waits(waiting, NOVICE)) == ("idle", RUNNING)
    assert waiting.view(NOVICE)["background"][0]["at"] == epoch("2026-10-12T13:25:00+00:00")
    waiting.job("make-1a2b3c", NOVICE, waits=False, ended=True)
    assert waits(waiting, NOVICE) == [RUNNING[0], *RUNNING[2:]]


def test_a_unit_says_why_its_sessions_jobs_could_not_be_read_over_those_last_read(waiting: InProcess) -> None:
    hub = waiting.hub
    assert waits(waiting, NOVICE) == RUNNING

    def refused() -> list[dict]:
        raise ChildProcessError("job: running: sed and perl have to be on PATH")

    lists, hub.sources.listed_jobs = hub.sources.listed_jobs, refused
    waiting.job("late-build", NOVICE, waits=False, command="make late", started="2026-10-12T13:29:00+00:00")
    assert (waits(waiting, NOVICE), waiting.view(NOVICE)["jobs_unread"]) == (RUNNING, "job: running: sed and perl have to be on PATH")
    hub.sources.listed_jobs = lists
    waiting.clock.tick(RETRY_FIRST)
    assert (waits(waiting, NOVICE), waiting.view(NOVICE)["jobs_unread"]) == ([*RUNNING, ("late-build", "make late", False)], None)


def test_a_job_listed_by_a_job_command_that_says_tty_and_not_waits_runs_unmarked(waiting: InProcess) -> None:
    sources = waiting.hub.sources
    lists = sources.listed_jobs
    sources.listed_jobs = lambda: [{**{key: value for key, value in j.items() if key != "waits"}, "tty": True} for j in lists()]
    waiting.job("late-build", NOVICE, waits=True, command="make late", started="2026-10-12T13:29:00+00:00")
    assert (waits(waiting, NOVICE), waiting.view(NOVICE)["tty_job"]) == ([*RUNNING, ("late-build", "make late", False)], None)


def test_a_cleared_session_waits_on_the_jobs_its_process_started_and_on_those_of_an_agent_spawned_for_it(waiting: InProcess) -> None:
    cleared = "c1ea4ed0-0000-4000-8000-00000000000b"
    waiting.opened(page(waiting.home / "notes/cleared.html"), cleared)
    waiting.registered(cleared, file=NOVICE[:8])  # the same process, the registry naming its new id
    assert waits(waiting, cleared) == [RUNNING[0], RUNNING[3]]


def releasable(w: InProcess, session: str) -> Path:
    """The session with a transcript of this host's own; where a release of it is written."""
    written(path := transcript_of(w, session), line(type="user", sessionId=session))
    return path.with_name(f"{session}.release.json")


def test_a_session_moves_to_another_host_while_its_jobs_go_on_here(waiting: InProcess) -> None:
    hub, release, mx = waiting.hub, releasable(waiting, NOVICE), waiting.hub.moves.front_end.base_harness
    recorded_as(waiting.home, "k7m4xffffffffff2", NOVICE)
    waiting.ended(NOVICE)
    status, answer = hub.moves.release({"to": "laptop", "unit": NOVICE}, hub.units.units_as)
    assert (status, [r["unit"] for r in answer["released"]], json.loads(release.read_text())["to"]) == (200, [NOVICE], "laptop")
    assert {job for job, _, _ in RUNNING} <= {each["job"] for each in hub.sources.running_jobs(wait=True)}
    assert mx.gone_to("k7m4xffffffffff2").at == f"{USER}@laptop"
    assert ("keep", f"{USER}@laptop") in waiting.linked


def test_a_move_whose_release_cannot_be_written_leaves_the_session_here(waiting: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    hub, release, mx = waiting.hub, releasable(waiting, NOVICE), waiting.hub.moves.front_end.base_harness
    recorded_as(waiting.home, "k7m4xffffffffff2", NOVICE)
    waiting.ended(NOVICE)
    second = page(waiting.home / ".claude/projects/-second" / f"{NOVICE}.jsonl", release.with_name(f"{NOVICE}.jsonl").read_text())
    writes = iter([write_json])

    def write(path: Path, what: object) -> None:
        next(writes, no_space)(path, what)

    def no_space(*_: object) -> None:
        raise OSError("No space left on device")

    with monkeypatch.context() as broken, pytest.raises(OSError):
        broken.setattr(sys.modules[type(hub.moves).__module__], "write_json", write)
        hub.moves.release({"to": "laptop", "unit": NOVICE}, hub.units.units_as)
    assert mx.is_here("k7m4xffffffffff2")
    assert not release.exists() and not second.with_name(release.name).exists()


def test_a_move_broken_off_before_its_release_was_written_leaves_the_session_here_once_it_is_resumed(
        waiting: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    hub, release, mx = waiting.hub, releasable(waiting, NOVICE), waiting.hub.moves.front_end.base_harness
    recorded_as(waiting.home, "k7m4xffffffffff2", NOVICE)
    waiting.ended(NOVICE)
    with monkeypatch.context() as broken, pytest.raises(KeyboardInterrupt):  # the hub is killed there
        broken.setattr(sys.modules[type(hub.moves).__module__], "write_json", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt))
        hub.moves.release({"to": "laptop", "unit": NOVICE}, hub.units.units_as)
    assert (mx.is_here("k7m4xffffffffff2"), release.exists()) == (False, False)
    hub.moves.resumed(NOVICE)
    assert mx.is_here("k7m4xffffffffff2")


def test_a_session_mx_has_no_record_of_moves_only_once_its_jobs_have_ended(waiting: InProcess) -> None:
    hub, release = waiting.hub, releasable(waiting, NOVICE)
    status, answer = hub.moves.release({"to": "laptop", "unit": NOVICE}, hub.units.units_as)
    assert (status, answer["error"], release.exists()) == (409, "jobs of its own still run on this host, and mx has no record of the session by which "
        "its end would follow: backend-wait, make-1a2b3c, review-watch (runs until it is stopped), docs-survey", False)
    waiting.ended(NOVICE)
    for name in ("backend-wait", "make-1a2b3c", "docs-survey"):
        waiting.job(name, NOVICE, waits=False, ended=True)
    status, answer = hub.moves.release({"to": "laptop", "unit": NOVICE}, hub.units.units_as)
    assert (status, answer["error"], release.exists()) == (409, "a job of its own still runs on this host, and mx has no record of the session by which "
        "its end would follow: review-watch (runs until it is stopped)", False), "one that ended too"
    waiting.job("review-watch", NOVICE, waits=False, ended=True)
    status, answer = hub.moves.release({"to": "laptop", "unit": NOVICE}, hub.units.units_as)
    assert (status, [r["unit"] for r in answer["released"]], json.loads(release.read_text())["to"]) == (200, [NOVICE], "laptop")


def test_a_session_mx_has_no_record_of_whose_jobs_cannot_be_read_moves_nowhere(waiting: InProcess) -> None:
    def refused() -> list[dict]:
        raise ChildProcessError("job: broken")

    release, waiting.hub.sources.listed_jobs = releasable(waiting, NOVICE), refused
    status, answer = waiting.hub.moves.release({"to": "laptop", "unit": NOVICE}, waiting.hub.units.units_as)
    assert (status, answer["error"], release.exists()) == (409, "whether a job of its own still runs could not be read: job: broken", False)


# --- a file pasted or dropped into a unit's box


def test_a_file_dropped_into_a_units_box_is_saved_where_its_session_can_read_it(w: InProcess) -> None:
    w.opened(page(w.home / "notes/answering.html"), WORKER)
    screenshot = b"\x89PNG\r\n\x1a\n not really a png"
    status, answer = w.hub.panes.drop(WORKER, "Screenshot from today.png", screenshot)
    saved = Path(answer["path"])
    assert (status, saved.parent, saved.read_bytes()) == (200, w.home / ".cache/container-hub/drops" / WORKER, screenshot)
    assert saved.name.endswith("-Screenshot-from-today.png"), "under its own name, typed bare"
    assert w.hub.panes.drop(WORKER, "Screenshot from today.png", screenshot)[1]["path"] != str(saved), "a second of the name is kept beside it"


def test_a_file_dropped_for_a_unit_there_is_none_of_is_refused(w: InProcess) -> None:
    assert [w.hub.panes.drop(key, "x.png", b"x")[0] for key in ("no-such-unit", "..")] == [404, 404]
    assert not list((w.home / ".cache").rglob("*x.png"))


# --- links clicked in the hub tab


def test_a_link_to_what_the_hub_does_not_serve_gives_its_path_to_copy(w: InProcess, alpha: Path) -> None:
    shown = w.opened(page(alpha / "agent/show/csv-import/index.html"), WORKER)
    note = page(w.home / "notes/scratch.html")
    w.opened(note, ORCHESTRATOR, cwd=str(alpha))
    secret = page(w.home / ".ssh/id_ed25519", "not a page")
    assert w.clicked(secret, WORKER)["copy"] == str(secret), "a file no agent opened, outside every agent directory"
    assert w.clicked(note.parent, WORKER)["copy"] == str(note.parent), "a directory"
    copies = lambda *targets: w.hub.serving.copying({"targets": list(targets)}, w.origins)
    assert copies(f"file://{note.parent}", str(secret), w.member_of(shown)["url"], str(w.home / "gone")) == (
        200, {"copies": [f"file://{note.parent}", str(secret)]}), "the hub tab hears so beforehand"
    beside = [str(page(note.parent / name, "x")) for name in ("other.html", "notes.md", "chart.png", "data.json", ".env", "style.css")]
    assert copies(*beside) == (200, {"copies": beside[3:]}), "beside an opened page, a page or an image opens"


def test_a_click_on_another_sessions_page_goes_to_that_sessions_unit(w: InProcess, alpha: Path) -> None:
    beta = w.repo("beta", [("map-columns", None, STRANGER)])
    w.opened(page(alpha / "agent/show/csv-import/index.html"), WORKER)
    theirs = page(alpha / f"agent/sessions/{ORCHESTRATOR}/index.html")
    w.opened(theirs, ORCHESTRATOR)
    followed = w.clicked(served(theirs.resolve()), WORKER)
    assert followed["unit"] == ORCHESTRATOR
    assert followed["id"] not in [m["id"] for m in w.view(WORKER)["members"]]
    w.opened(page(beta / "agent/show/map-columns/retiring.html"), RETIRER)
    w.view(RETIRER)
    (beta / "agent/tickets/map-columns.md").unlink()
    assert w.view(RETIRER) is None
    revived = w.clicked(served(page(beta / f"agent/sessions/{RETIRER}/index.html").resolve()), WORKER)
    assert (revived["unit"], w.view(RETIRER)["session_page"]["id"]) == (RETIRER, revived["id"]), "a unit again, once gone with its tree"


# --- what leaves


def test_a_member_whose_file_is_deleted_leaves_its_unit(w: InProcess, alpha: Path) -> None:
    w.opened(page(alpha / f"agent/sessions/{ORCHESTRATOR}/index.html"), ORCHESTRATOR)
    gone = page(alpha / "agent/prototypes/csv-import/index.html")
    member = w.opened(gone, ORCHESTRATOR)["id"]
    gone.unlink()
    assert member not in [m["id"] for m in w.view(ORCHESTRATOR)["members"]]


def test_a_tree_retired_takes_the_units_in_it_and_no_other(w: InProcess, alpha: Path) -> None:
    beta = w.repo("beta", [("map-columns", None, STRANGER)])
    w.opened(page(beta / "agent/show/map-columns/index.html"), WORKER)
    os.utime(page(alpha / "agent/show/csv-import/index.html"), (w.clock.now, w.clock.now))  # so WORKER's unit sits in alpha's tree
    w.opened(alpha / "agent/show/csv-import/index.html", WORKER)
    retiring = page(beta / "agent/show/map-columns/retiring.html")
    w.opened(retiring, RETIRER)
    assert w.view(RETIRER)["tree"] == "map-columns"
    (beta / "agent/tickets/map-columns.md").unlink()
    assert w.view(RETIRER) is None and retiring.exists()
    assert w.view(WORKER) is not None, "a unit of another tree that holds a page of that one"


def test_a_unit_whose_tracker_refuses_its_tickets_for_now_stays(w: InProcess) -> None:
    zeta = w.repo("zeta", [("whole", None, STRANGER)])
    opened = w.opened(page(zeta / "agent/show/whole/index.html"), STRANGER)
    page(zeta / "agent/tickets/half-written.md", "no frontmatter yet\n")
    for _ in range(2):  # the second before the refusal's retry is due
        assert [m["id"] for m in w.view(STRANGER)["members"]] == [opened["id"]]


@pytest.mark.parametrize("gone", ["agent/tickets", ""], ids=["its pages still there", "its pages gone too"])
def test_a_unit_whose_tracker_is_gone_is_gone(w: InProcess, gone: str) -> None:
    delta = w.repo("delta", [("lone", None, STRANGER)])
    w.opened(page(delta / "agent/show/lone/index.html"), STRANGER)
    shutil.rmtree(delta / gone)
    assert w.rail() == []


def test_a_unit_with_no_tree_goes_once_every_page_of_it_is_deleted(w: InProcess) -> None:
    fleeting = page(w.home / "notes/fleeting.html")
    assert w.opened(fleeting, STRANGER)["unit"] == STRANGER
    fleeting.unlink()
    assert w.view(STRANGER) is None
