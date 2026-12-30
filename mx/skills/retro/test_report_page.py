"""Checks for the retro's page (retro-report-max-can-scan), at the seam `report_page.page_of`: given a
report, its earlier versions as committed and the comments saved beside the page, the page. The oracle is
the two versions below, written by hand: which entry is new, moved, reworked or dropped between them,
each entry's State in each, and the comments. The script itself runs once, on a report in a real repo.
Run: make test, or pytest on this file with tyro and markdown-it-py.
"""

import html
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

import browsing
import report_page
from history import InMemory
from report_page import Version

FIRST = """# Workflow retro: agents

Run 2026-10-12, over 2026-10-05 to 2026-10-12. ids: F2, A1

## Findings

### F1 The suite is slow

- **Lens**: agents
- **State**: live
- **Cause**: `mx/skills/dispatch/SKILL.md:42`

### F2 Pages lose comments

- **Lens**: max
- **State**: live

## Candidates

### A1 Fold the hub's two servers

- **Code lens**: architecture
- **Files**: `container-hub`
- **State**: live

### A2 Name the area beside every id

- **Code lens**: footguns
- **Files**: `mx/skills/tracker/board.py`, `mx/skills/dispatch/SKILL.md:3`, `mx/skills/dispatch/SKILL.md:9`
- **State**: live

## Dismissed

- **Pages that explain themselves**: dismissed by max 2026-10-10, "no".
"""

SECOND = """# Workflow retro: agents

Run 2026-10-19, over 2026-10-12 to 2026-10-19. ids: F3, A1

## Findings and candidates

### A1 Fold the hub's two servers into one

- **Code lens**: architecture
- **Files**: `container-hub`
- **State**: live

### F1 The suite is slow

- **Lens**: agents
- **State**: taken up as faster-suite
- **Cause**: `mx/skills/dispatch/SKILL.md:42`

### F3 Jarvis loses messages

- **Lens**: max
- **Area**: jarvis
- **State**: live
- **Cause**: `mx/skills/tracker/tracker.py:9`

### A2 Name the area beside every id

- **Code lens**: footguns
- **Files**: `mx/skills/tracker/board.py`, `mx/skills/dispatch/SKILL.md:3`, `mx/skills/dispatch/SKILL.md:9`
- **State**: live

## Dismissed

- **Retro comments in the board**: dismissed by max 2026-10-15, "later".
- **Pages that explain themselves**: dismissed by max 2026-10-10, "no".
"""


@dataclass
class Report:
    """A report as a run has it just before it commits: its text, the versions committed before it, and
    the comments saved on its page, which stands at /project/agent/retro/report.html."""
    text: str = SECOND
    committed: list[Version] = field(default_factory=lambda: [Version("2026-10-12", "retro: the first run", FIRST)])
    saved: dict | None = None
    charts: dict | None = None

    def commit(self, message: str = "retro: the second run", date: str = "2026-10-19") -> None:
        self.committed.append(Version(date, message, self.text))


@pytest.fixture
def report() -> Report:
    return Report()


def rendered(report: Report) -> tuple[str, dict]:
    root = Path("/project/agent")
    text = report_page.page_of(report.text, report.committed, report.saved, root, root / "retro/report.html", report.charts)
    data = re.search(r'<script type="application/json" id="data">(.*?)</script>', text, re.S).group(1)
    return text, json.loads(data.replace("<\\/", "</"))


@pytest.fixture
def agent(tmp_path: Path) -> Path:
    """An agent repo whose report was committed once, at FIRST, and is rewritten as SECOND."""
    repo, at = InMemory(), int(datetime(2026, 10, 12, 3, tzinfo=UTC).timestamp())
    repo.tips["refs/heads/main"] = repo.commit("retro: the first run", files={"retro/report.md": FIRST}, at=at)
    agent = repo.write(tmp_path / "agent")
    (agent / "retro").mkdir()
    (agent / "retro/report.md").write_text(SECOND)
    return agent


def changes(page: str) -> dict[str, list[str]]:
    """The ids each of What changed's lists names."""
    lists = dict(re.findall(r'<div class="clist" data-k="(\w+)"[^>]*>(.*?)</div>', page, re.S))
    return {k: re.findall(r'<span class="id">(\w+)</span>', v) for k, v in lists.items()}


def test_the_overview_has_one_row_per_entry_whose_element_carries_its_id(report: Report) -> None:
    page, _ = rendered(report)
    homes = re.findall(r'<a class="row" id="([^"]+)"', page)
    assert sorted(homes) == ["a1", "a2", "d-pages-that-explain-themselves", "d-retro-comments-in-the-board", "f1", "f3"]


def views(page: str) -> tuple[str, str]:
    """The grouped view and the report-order view."""
    return page[page.index('id="v-grouped"'):page.index('id="v-flat"')], page[page.index('id="v-flat"'):]


def ranked_rows(view: str) -> list[tuple[str, str]]:
    return re.findall(r'<span class="rk"[^>]*>(\d+)</span><span class="id">(\w*)</span>', view)


def section_labels(view: str) -> list[str]:
    return re.findall(r'<h2 class="sec">([^<]+?) <span class="n">', view)


def test_findings_and_candidates_are_listed_in_one_weighing_order_and_grouped_by_kind(report: Report) -> None:
    """SECOND puts a candidate above the findings, as REPORT.md's weighing may."""
    grouped, flat = views(rendered(report)[0])
    assert ranked_rows(flat)[:4] == [("1", "A1"), ("2", "F1"), ("3", "F3"), ("4", "A2")]
    assert section_labels(flat) == ["Findings and candidates", "Dismissed"]
    assert section_labels(grouped) == ["Findings", "Candidates", "Dismissed"]
    assert grouped.index('id="f3"') < grouped.index('id="a1"')


def test_a_grouped_block_in_the_one_list_keeps_the_rank_and_takes_each_kind_from_its_id(report: Report) -> None:
    report.text = SECOND.replace("## Dismissed", """### A27, F9: unchanged, low

- **A27** Drop the board's dead flag (bloat). Still holds.
- **F9** Workers miss the worklog (agents). Seen once more.

## Dismissed""")
    page, _ = rendered(report)
    grouped, flat = views(page)
    assert ranked_rows(flat)[:6] == [("1", "A1"), ("2", "F1"), ("3", "F3"), ("4", "A2"), ("5", "A27"), ("6", "F9")]
    candidates = grouped.index('<h2 class="sec">Candidates')
    assert grouped.index('id="f9"') < candidates < grouped.index('id="a27"')
    assert 'id="full-a27"' in page and 'id="full-f9"' in page


def test_the_page_declares_every_house_token_its_stylesheet_paints_with(report: Report) -> None:
    """The tokens arrive from the house style's tokens.css when the page renders, so a page that lost
    them would paint with nothing: no ground, no accent, no scheme."""
    page, _ = rendered(report)
    style = page.split("<style>")[1].split("</style>")[0]
    used = set(re.findall(r"var\((--[\w-]+)", style))
    declared = set(re.findall(r"(--[\w-]+)\s*:", style))
    assert {"--ground", "--accent", "--muted"} <= used
    assert used - declared == set()


def test_a_report_may_quote_the_templates_own_names(report: Report) -> None:
    report.text = SECOND.replace("### F1 The suite is slow", "### F1 `__FULL__` and `__DATA__` are filled in twice")
    page, data = rendered(report)
    assert data["entries"]["f1"]["title"] == "__FULL__ and __DATA__ are filled in twice"
    assert page.count('id="data"') == 1 and page.count('"entries":') == 1 and page.count('id="full-f1"') == 1


def test_what_changed_is_derived_entry_by_entry_against_the_previous_committed_version(report: Report) -> None:
    page, data = rendered(report)
    assert changes(page) == {"new": ["F3"], "moved": ["F1"], "reworked": ["A1"], "dropped": ["F2"], "unchanged": ["A2"]}
    assert "live → taken up as faster-suite" in page
    assert data["entries"]["f2"]["kind"] == "dropped" and "Pages lose comments" in data["entries"]["f2"]["prev"]


def test_once_committed_the_page_still_compares_against_the_version_before(report: Report) -> None:
    """Rendering by hand after the run's commit: the newest committed version is the report itself."""
    report.commit()
    page, _ = rendered(report)
    assert changes(page)["new"] == ["F3"]


def test_each_sheet_carries_the_entrys_state_across_every_version(report: Report) -> None:
    _, data = rendered(report)
    assert data["entries"]["f1"]["line"] == [["2026-10-12", "live"], ["2026-10-19", "taken up as faster-suite"]]
    assert data["entries"]["f2"]["line"] == [["2026-10-12", "live"], ["2026-10-19", "not in the report"]]
    assert data["entries"]["f3"]["line"] == [["2026-10-19", "live"]]
    assert data["entries"]["a2"]["line"] == [["2026-10-12", "live"]], "a run of one state keeps its first date"


def test_an_entrys_area_is_its_area_field_or_else_read_from_the_paths_it_cites(report: Report) -> None:
    page, _ = rendered(report)
    area = dict(re.findall(r'<a class="row" id="(\w+)"[^>]*data-area="([^"]*)"', page))
    assert area == {"f1": "dispatch", "f3": "jarvis", "a1": "hub", "a2": "dispatch"}, \
        "A2 cites tracker once and dispatch twice: the commonest wins"


def test_comments_saved_beside_the_page_are_baked_into_it_and_the_answered_ones_named(report: Report) -> None:
    report.text = SECOND.replace("- **State**: live\n- **Cause**: `mx/skills/tracker",
                                                          "- **State**: live\n- **History**: answered C1 2026-10-19: kept\n- **Cause**: `mx/skills/tracker")
    saved = {"writer": "w", "savedAt": 1, "comments": [
        {"id": "C1", "entry": "F3", "at": "2026-10-13T09:00:00Z", "report": "2026-10-12", "text": "is this jarvis?"},
        {"id": "C2", "entry": "A1", "at": "2026-10-13T10:00:00Z", "report": "2026-10-12", "text": "see </script> here"}]}
    report.saved = saved
    _, data = rendered(report)
    assert data["saved"] == saved, "C2's text would end the page's data early, unescaped"
    assert data["answered"] == ["C1"]


def test_open_comments_leave_out_the_deleted_and_the_answered_and_name_an_entry_that_left(report: Report) -> None:
    report.text = SECOND.replace("- **State**: taken up", "- **History**: answered C2 2026-10-19: taken up\n- **State**: taken up")
    comments = [{"id": "C1", "entry": "F2", "at": "2026-10-13T09:00:00Z", "report": "2026-10-12", "text": "dismiss this"},
                {"id": "C2", "entry": "F1", "at": "2026-10-13T09:00:00Z", "report": "2026-10-12", "text": "take this up"},
                {"id": "C3", "entry": "F3", "at": "2026-10-14T09:00:00Z", "report": "2026-10-19", "text": "x", "deleted": True},
                {"id": "C4", "entry": "F3", "at": "2026-10-14T10:00:00Z", "report": "2026-10-19", "text": "which repo?\nreally"},
                {"id": "C5", "entry": "D-PAGES-THAT-EXPLAIN-THEMSELVES", "at": "2026-10-14T11:00:00Z", "report": "2026-10-19", "text": "fine"}]
    text = report_page.open_comments(report.text, report.committed, {"comments": comments})
    assert "## F2 (no longer in the report)" in text and "C1, 2026-10-13T09:00:00Z, on the run of 2026-10-12: dismiss this" in text
    assert "## F3 Jarvis loses messages" in text and "which repo?\n  really" in text
    assert "C2" not in text and "C3" not in text
    assert "## D-PAGES-THAT-EXPLAIN-THEMSELVES Pages that explain themselves" in text, "a Dismissed line with no id keeps its comments"


@pytest.mark.parametrize("where", ["a History a later version drops", "the run's commit body"])
def test_a_comment_answered_once_stays_answered(report: Report, where: str) -> None:
    """C1 on F3 is answered in one run; the next version of the report no longer says so."""
    answered = SECOND.replace("- **Area**: jarvis\n", "- **Area**: jarvis\n- **History**: answered C1 2026-10-19: kept\n")
    report.text = answered if where.startswith("a History") else SECOND
    report.commit("retro: a run\n\n- F3 new; answered C1: kept" if where.endswith("body") else "retro: a run")
    report.text = SECOND.replace("Run 2026-10-19", "Run 2026-10-26")
    comment = {"id": "C1", "entry": "F3", "at": "2026-10-13T09:00:00Z", "report": "2026-10-12", "text": "is this jarvis?"}
    assert "C1" not in report_page.open_comments(report.text, report.committed, {"comments": [comment]})
    assert rendered(report)[1]["answered"] == ["C1"]


def test_a_row_names_every_state_its_state_field_names(report: Report) -> None:
    """max asked what a "+" after a state meant: the further states it hid show on the row."""
    report.text = SECOND.replace("- **State**: live\n- **Cause**: `mx/skills/tracker",
                                                          "- **State**: back since 2026-10-17, after a fix landed 1234abc\n- **Cause**: `mx/skills/tracker")
    page, _ = rendered(report)
    (state,) = re.findall(r'<a class="row" id="f3".*?(<span class="st [^"]*"[^>]*>.*?</span>(?:<span class="more">[^<]*</span>)?)', page, re.S)
    assert re.sub(r"<[^>]+>", " ", state).split() == ["back", "fix", "landed"]


def test_what_changed_prints_as_text_entry_by_entry(report: Report) -> None:
    text = report_page.changes_text(report.text, report.committed)
    assert text.splitlines() == ["Since 2026-10-12:", "- New: F3 Jarvis loses messages",
                                 "- State moved: F1 The suite is slow (live → taken up as faster-suite)",
                                 "- Reworked: A1 Fold the hub's two servers into one",
                                 "- Dropped: F2 Pages lose comments (was live)", "- Unchanged: A2 Name the area beside every id"]


def test_an_artefact_an_entry_names_is_embedded_where_it_is_an_image_or_a_page_and_linked_otherwise(report: Report) -> None:
    report.text = SECOND.replace(
        "- **Code lens**: architecture\n",
        "- **Code lens**: architecture\n- **Artefacts**: `show/hub/before-after.svg`, `show/hub/index.html`, `research/01-hub.md`, `https://example.org/a.png`\n", 1)
    _, data = rendered(report)
    assert data["entries"]["a1"]["art"] == [
        {"href": "../show/hub/before-after.svg", "name": "show/hub/before-after.svg", "how": "img"},
        {"href": "../show/hub/index.html", "name": "show/hub/index.html", "how": "frame"},
        {"href": "../research/01-hub.md", "name": "research/01-hub.md", "how": "link"},
        {"href": "https://example.org/a.png", "name": "https://example.org/a.png", "how": "img"}]


def test_an_entry_opens_on_its_plain_top_with_its_evidence_and_references_folded_under_it(report: Report) -> None:
    report.text = SECOND.replace(
        "### F3 Jarvis loses messages\n\n- **Lens**: max\n- **Area**: jarvis\n- **State**: live\n",
        "### F3 Jarvis loses messages\n\n**Problem**: a message sent at night never arrives.\n\n"
        "**Suggestion**: retry once.\n\n#### Evidence and references\n\n"
        "- **Lens**: max\n- **Area**: jarvis\n- **State**: taken up as jarvis-retries\n"
        "- **Artefacts**: `show/jarvis/lost.svg`\n", 1)
    page, data = rendered(report)
    entry = re.search(r'<section class="entry" id="full-f3">(.*?)</section>', page, re.S).group(1)
    top, _, folded = entry.partition('<details class="rec">')
    assert "never arrives" in top and "retry once" in top and "taken up" not in top
    assert folded.startswith("<summary>Evidence and references</summary>") and "taken up as jarvis-retries" in folded
    assert re.search(r'data-a="f3" data-area="jarvis" data-state="taken up"', page)
    assert data["entries"]["f3"]["art"][0]["name"] == "show/jarvis/lost.svg"

    report.commit()
    report.text = SECOND.split("### F3")[0]
    _, data = rendered(report)
    assert data["entries"]["f3"]["kind"] == "dropped", "a dropped entry's sheet folds its record as a standing one's does"
    assert re.search(r'never arrives.*<details class="rec">.*taken up as jarvis-retries', data["entries"]["f3"]["prev"], re.S)


def said(text: str, **more: object) -> dict:
    return {"at": "2026-10-19T09:00:00Z", "session": "95b46b42", "text": text, **more}


def lines(*counted: tuple[str, int]) -> list[dict]:
    return [{"key": key, "n": n, "example": said(f"an example of {key}") if n else None} for key, n in counted]


# As `prompting.month` returns it, of three weeks.
CHARTS = {"from": "2026-10-05", "to": "2026-10-23", "messages": 1739, "unread": 3, "weeks": ["2026-10-05", "2026-10-12", "2026-10-19"],
          "small": [{"key": "annoyed", "bars": [{"value": 5.0, "of": 40, "opens": [said("no"), said("not that")]}, {"value": 0.0, "of": 30, "opens": []},
                                                {"value": 10.0, "of": 50, "opens": [said(f"wait what {n}") for n in range(5)]}]},
                    {"key": "pleased", "bars": [{"value": 0.0, "of": 40, "opens": []}] * 3},
                    {"key": "none", "bars": [None, None, {"value": 40.0, "of": 5, "opens": [said("neither", question="Ship it?")] * 2}]}],
          "does": lines(("asks", 30), ("corrects", 15)), "steer": lines(("better", 20), ("same", 5), ("worse", 0), ("unclear", 0)),
          "level": lines(("detail", 9), ("design", 3), ("intent", 0)),
          "guessed": [{"key": "no", "n": 4, "example": said("make it <flat>", guess="Make it round.")}, *lines(("part", 1), ("same", 0))],
          "groups": {"annoyed": [{"name": "it built <something> else", "n": 7, "example": said("not that"), "fetchable": False, "cases": []}]},
          "agree": {"of": 150, "mood": 95, "does": 97, "steer": 80, "level": 76}}


def test_the_page_opens_on_a_month_of_his_messages_each_bar_with_those_behind_it(report: Report) -> None:
    report.charts = CHARTS
    page, data = rendered(report)
    part = page[page.index('id="prompting"'):page.index("</section>", page.index('id="prompting"'))]
    assert page.index('id="prompting"') < page.index('id="v-grouped"')
    assert "1,739 messages, 5 Oct to 23 Oct, 3 more could not be read." in part
    assert re.findall(r'data-chart="(\w+)" data-week="(\d)"( disabled)?><b>(\d+%?)', part) == [
        ("annoyed", "0", "", "5%"), ("annoyed", "1", " disabled", "0%"), ("annoyed", "2", "", "10%"), ("none", "2", "", "40%")], \
        "a chart in which no week has anything is left out"
    assert len(data["small"]["annoyed"]["bars"][2]["opens"]) == 5 and data["weeks"][2] == "19 Oct", "what a bar opens"
    assert "found nothing worth changing" in part


def test_a_line_opens_an_example_in_his_words_and_a_guessed_one_the_guess_beside_it(report: Report) -> None:
    report.charts = CHARTS
    page, _ = rendered(report)
    assert '<h3>What set you off <span class="n">7 messages</span></h3><details><summary class="hp-line"><span>it built &lt;something&gt; else</span>' in page
    assert "An agent guessed: Make it round.</p><blockquote>make it &lt;flat&gt;<footer>19 Oct, 95b46b42</footer>" in page
    assert '<div class="hp-line"><span>it made things worse</span>' in page, "a line that counts nothing has nothing to open"
    assert "What you had to bring" not in page
    assert "sorted 150 of them again and said the same of the mood in 95 %, of what the message does in 97 %" in page
    report.charts = CHARTS | {"agree": {}, "unread": 0}
    assert "sorted 150" not in (page := rendered(report)[0]) and "could not be read" not in page


def test_the_patterns_lead_the_findings_as_a_lens_of_their_own_and_a_report_with_no_message_read_has_no_part(report: Report) -> None:
    report.text = SECOND.replace("### F3 Jarvis loses messages\n\n- **Lens**: max", "### F3 Name the word that lost you\n\n- **Lens**: prompting")
    report.charts = CHARTS
    page, _ = rendered(report)
    assert "found nothing worth changing" not in page
    assert page.index("<b>prompting</b>") < page.index('<a class="row" id="f3"') < page.index("<b>agents</b>")
    for none in (None, {"messages": 0, "weeks": [], "small": []}):
        report.charts = none
        assert 'id="prompting"' not in rendered(report)[0]


# A report in the shapes a run writes besides one `###` per entry: a top recommendation, a finding with no
# area field, grouped bullets under a heading with no single id, and Dismissed lines that carry an id.
GROUPED_FIRST = """# Workflow retro: agents

Run 2026-10-12, over 2026-10-05 to 2026-10-12. ids: A9

## Top recommendation

Name the hub's ports first (A3).

## Findings

### F7 The board drops rows

- **Lens**: max
- **State**: parked until the board moves
- **Cause and proposal**: helferline `app/board.py:12`, `:40`, and `deep/notes.md`

### F8 Nobody said

- **Lens**: agents

## Candidates

### A3, A4, A5: unchanged, low

- **A3** Name the hub's ports (bloat). Still there.
- **A4** Cut the second server, and **A5** cut its config (footguns, bloat). The second server is still
  live.
- a note that names no entry

### Taken up as tickets

- **A6** Fold the timers (architecture). **State**: taken up as fold-timers **History**: 2026-10-01 filed.

## Dismissed

- **A9** (seed), pausing workers on the usage limit (code lens: architecture). max: "no".
- **Pages that explain themselves**: dismissed by max 2026-10-10, "no".
- **Pages that explain themselves**: dismissed by max 2026-10-11, "still no".
"""

GROUPED_SECOND = GROUPED_FIRST.replace("Run 2026-10-12", "Run 2026-10-19").replace(
    "- **A3** Name the hub's ports (bloat). Still there.\n", "").replace(
    "- **A4** Cut the second server, and **A5** cut its config (footguns, bloat). The second server is still\n  live.\n",
    "- **A5** cut its config (footguns, bloat).\n").replace(
    "### Taken up as tickets\n\n", "### Taken up as tickets\n\n- **A4** Cut the second server (footguns).\n").replace(
    "- **A9** (seed), pausing workers on the usage limit (code lens: architecture). max: \"no\".\n", "")


@pytest.fixture
def grouped() -> Report:
    """A report committed at GROUPED_FIRST and rewritten as GROUPED_SECOND."""
    return Report(GROUPED_SECOND, [Version("2026-10-12", "retro: the first run", GROUPED_FIRST)])


def rows(page: str) -> dict[str, dict[str, str]]:
    """Each home row's area, state chip, title and lens, by its id."""
    out = {}
    for anchor, area, state, title, lens in re.findall(
            r'<a class="row" id="([^"]+)"[^>]*data-area="([^"]*)" data-state="([^"]*)".*?<span class="tt">(.*?)'
            r'(?:<span class="top"[^>]*>top</span>)?<span class="ln">([^<]*)</span>', page, re.S):
        out[anchor] = {"area": area, "state": state, "title": re.sub(r"<[^>]+>", "", title), "lens": lens}
    return out


def test_a_grouped_bullet_is_an_entry_per_id_it_names_under_its_headings_state(grouped: Report) -> None:
    grouped.text = GROUPED_FIRST
    page, data = rendered(grouped)
    got = rows(page)
    assert {a: (r["title"], r["state"]) for a, r in got.items() if a.startswith("a")} == {
        "a3": ("Name the hub's ports", "unchanged"), "a4": ("Cut the second server", "unchanged"),
        "a5": ("cut its config", "unchanged"), "a6": ("Fold the timers", "taken up"),
        "a9": ("pausing workers on the usage limit", "dismissed")}
    assert data["entries"]["a5"]["group"] == "A3, A4, A5: unchanged, low"
    assert '<li id="full-a4" class="entry"><span id="full-a5" data-alias="full-a4"></span>' in page, \
        "the whole report holds one item for the bullet naming two entries, reached by either"
    assert "<li><div class=\"eb\">a note that names no entry</div></li>" in page


def test_a_dismissed_line_with_no_id_is_known_by_its_words_and_a_repeat_by_its_rank(grouped: Report) -> None:
    """A9 ranks first, so the repeat is third in its section and second of its words."""
    grouped.text = GROUPED_FIRST
    page, _ = rendered(grouped)
    assert [a for a in rows(page) if a.startswith("d-")] == ["d-pages-that-explain-themselves", "d-pages-that-explain-themselves-3"]


def test_an_entry_named_in_the_top_recommendation_is_marked_on_its_row(grouped: Report) -> None:
    grouped.text = GROUPED_FIRST
    page, _ = rendered(grouped)
    assert re.findall(r'<a class="row" id="([^"]+)"[^>]*>(?:(?!</a>).)*class="top"', page, re.S) == ["a3"]
    assert '<h2 id="full-top-recommendation">Top recommendation</h2>' in page


def test_a_state_that_names_no_known_state_shows_its_own_first_words(grouped: Report) -> None:
    page, _ = rendered(grouped)
    assert (rows(page)["f7"]["state"], rows(page)["f8"]["state"]) == ("parked until", "no state")


def test_a_grouped_bullet_with_no_state_of_its_own_moves_by_its_headings_state_or_else_its_words(grouped: Report) -> None:
    """A4 was live in its words under a heading naming no state, then taken up under its heading's; A5
    names no state in either and is reworked; A3 and A9 left."""
    page, data = rendered(grouped)
    assert changes(page) == {"new": [], "moved": ["A4"], "reworked": ["A5"], "dropped": ["A3", "A9"],
                             "unchanged": ["F7", "F8", "A6"]}
    assert "live → taken up" in page
    shown = {a: html.unescape(re.sub(r"<[^>]+>", "", data["entries"][a]["prev"])) for a in ("a3", "a9")}
    assert shown == {"a3": "A3 Name the hub's ports (bloat). Still there.",
                     "a9": 'A9 (seed), pausing workers on the usage limit (code lens: architecture). max: "no".'}


@pytest.mark.parametrize("cited, areas", [
    ("helferline `app/board.py:12`, `:40`", ["helferline", "helferline"]),
    ("dotfiles `nix/home/tmux-save.sh:76` and dotfiles `bin/container-hub:167`", ["dotfiles", "hub"]),
    ("`dispatch/SKILL.md:3` and `tracker.py`", ["dispatch", "tracker"]),
    ("`mx/services/workflow-retro:12`, `mx/bin/job:3` and `job.test`", ["workflow-retro", "job", "job"]),
    ("`mx/hub/units.py:599` and `mx/bin/container-hub`", ["hub", "hub"]),
    ("`deep/notes.md`, `/etc/hosts`, `README.md`", []),
    ("`elsewhere/notes.txt` `:3` and `:4`", []),
    ("`dispatch/SKILL.md:3`, `make`, `:9`", ["dispatch", "dispatch"]),
])
def test_a_cited_path_maps_to_its_area_and_a_bare_line_counts_toward_the_path_before_it(cited: str, areas: list[str]) -> None:
    assert report_page.areas_cited(cited) == areas


def test_a_findings_area_is_read_from_its_cause_and_proposal(grouped: Report) -> None:
    page, _ = rendered(grouped)
    assert rows(page)["f7"]["area"] == "helferline"
    assert 'title="Area, read from the paths it cites: helferline ×2"' in page


def test_a_report_with_no_committed_version_renders_with_no_changes_and_says_so_as_text() -> None:
    """A retro's first run: the report has nothing to compare against, and nothing dismissed."""
    first = Report(SECOND.split("## Dismissed")[0], [])
    page, data = rendered(first)
    assert 'class="changes"' not in page and '<h2 class="sec">Dismissed' not in page and data["entries"]["f1"]["line"] == [["2026-10-19", "taken up as faster-suite"]]
    assert report_page.changes_text(first.text, []) == "No earlier committed version of the report differs from it.\n"


@pytest.mark.starts_process
def test_a_report_in_no_git_repo_renders_with_no_changes_and_says_so_as_text(tmp_path: Path, monkeypatch) -> None:
    """Outside git the report has no version, and an artefact's path starts at its directory's parent."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    report = tmp_path / "retro/report.md"
    report.parent.mkdir()
    assert report_page.versions(report) == [] and report_page.repo_root(report) == tmp_path


@pytest.mark.starts_process
def test_the_script_prints_what_changed_or_given_a_page_writes_it(agent: Path) -> None:
    """The page's own comments and artefacts are read from beside it and from the repo's root."""
    (agent / "retro/page.html.state.json").write_text('{"comments": [{"id": "C7", "entry": "F3", "text": "SAVED"}]}')
    (agent / "retro/report.md").write_text(SECOND.replace("- **Area**: jarvis\n", "- **Area**: jarvis\n- **Artefacts**: `show/a.svg`\n"))
    (agent / "retro/prompting.json").write_text(json.dumps(CHARTS))
    script = Path(report_page.__file__)
    printed = subprocess.run([str(script), str(agent / "retro/report.md")], capture_output=True, text=True, timeout=120)
    assert printed.returncode == 0 and printed.stdout.startswith("Since 2026-10-12:\n- New: F3")
    page = agent / "retro/page.html"
    wrote = subprocess.run([str(script), str(agent / "retro/report.md"), str(page)], capture_output=True, text=True, timeout=120)
    assert wrote.returncode == 0 and '<a class="row" id="f3"' in page.read_text() and 'id="prompting"' in page.read_text()
    assert "SAVED" in page.read_text() and '"../show/a.svg"' in page.read_text()


# The page as the container hub serves it: `/.health` says it saves, and a POST to `<page>.state.json` writes that file.
HUB = r"""
import json, os, shutil, sys, threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright

root, page_path = Path(sys.argv[1]), sys.argv[2]

class Hub(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path == "/.health":
            body = b'{"saves": true}'
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
        else:
            super().do_GET()
    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        (root / self.path.lstrip("/")).write_bytes(data)
        self.send_response(200); self.end_headers()

server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Hub, directory=str(root)))
threading.Thread(target=server.serve_forever, daemon=True).start()
"""
# The page in headless Chromium. It prints what each step saw.
PROBE = HUB + r"""
seen = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    page = browser.new_page(viewport={"width": 1400, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"http://127.0.0.1:{server.server_port}/{page_path}")
    page.wait_for_selector(".row")
    page.keyboard.press("j")
    levels = lambda: [page.locator("body.open").count(), page.locator("#sh-body details[open]").count()]
    seen["levels"] = [levels()]
    for key in "oOOoO":
        page.keyboard.press(key)
        seen["levels"].append(levels())
    seen["shut, in hand"] = page.locator("#v-grouped .row.sel").count()
    page.keyboard.press("j")
    seen["on from it"] = page.inner_text("#pos")
    page.keyboard.press("Escape")
    page.keyboard.press("o")
    folds = page.locator(".wrap details")
    seen["more areas"] = page.get_attribute("#more", "aria-expanded")
    seen["whole page"] = [levels()[0], folds.count() > 0 and folds.count() == page.locator(".wrap details[open]").count()]
    page.keyboard.press("O")
    seen["whole page"].append(page.locator(".wrap details[open]").count())
    page.keyboard.press("j")
    seen["pos"] = page.inner_text("#pos")
    seen["timeline"] = page.inner_text("#sh-body .tl")
    page.keyboard.press("j")
    page.keyboard.press("j")
    seen["third"] = page.inner_text("#pos")
    seen["images"] = page.eval_on_selector_all("#sh-body .art img", "els => els.map(e => e.getAttribute('src'))")
    page.wait_for_selector("#cm .new textarea")
    page.keyboard.press("m")
    seen["m focuses"] = page.evaluate("document.activeElement.matches('#cm .new textarea')")
    page.keyboard.type("which repo is this?")
    page.keyboard.press("Control+Enter")
    page.wait_for_function("document.querySelector('#cm .cmt') !== null")
    page.keyboard.press("Escape")
    text = lambda: page.inner_text("#cm .cmt .txt")
    page.keyboard.press("e")
    page.keyboard.type("no, ")
    page.keyboard.press("Escape")
    seen["edit left"] = [text(), page.locator("body.open").count()]
    page.keyboard.press("e")
    page.keyboard.press("Control+a")
    page.keyboard.type("which tracker?")
    page.keyboard.press("Control+Enter")
    seen["edit saved"] = text()
    page.wait_for_load_state("networkidle")
    page.keyboard.down("Control")
    page.wait_for_selector(".key-layer:popover-open")
    seen["held"] = page.eval_on_selector_all(".key-layer kbd", "els => els.map(e => e.textContent)")
    page.keyboard.up("Control")
    seen["let go"] = page.locator(".key-layer:popover-open").count()
    seen["title for the hub"] = json.loads(page.locator("#page-keys").text_content())["title"]
    page.keyboard.press("?")
    page.wait_for_selector(".page-card[open]")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    areas = lambda: page.locator("#areas .pill[data-area]:visible").count()
    seen["areas"] = [areas()]
    page.click("#more")
    seen["areas"].append(areas())
    page.locator("#areas .more-filters .pill").first.click()
    page.click("#more")
    seen["areas"].append(areas())
    page.locator("#areas .pill.on").click()
    page.keyboard.press("g")
    seen["by weight"] = [page.locator("#v-flat").is_visible(), page.inner_text("#view .on")]
    page.keyboard.press("g")
    page.keyboard.press("p")
    page.keyboard.press("Enter")
    seen["bar of messages"] = [page.inner_text("#pos"), page.inner_text("#sh-body h3"), page.locator("#sh-body .said").count()]
    page.keyboard.press("Escape")
    page.keyboard.press("p")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Enter")
    seen["bar"] = [page.inner_text("#pos"), page.inner_text("#sh-body h3"), page.locator("#sh-body .said").count()]
    page.keyboard.press("O")
    page.keyboard.press("o")
    seen["bar again"] = page.inner_text("#pos")
    page.keyboard.press("Escape")
    seen["bar closed"] = page.locator("body.open").count()
    seen["rulings"] = page.locator(".page-card details").count()
    seen["errors"] = errors
    browser.close()
server.shutdown()
print(json.dumps(seen))
"""


# Adds a comment to the first entry, and waits for the page to say that it does not save, or for the file to hold it.
ADDING = HUB + r"""
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    page = browser.new_page()
    page.goto(f"http://127.0.0.1:{server.server_port}/{page_path}")
    page.wait_for_selector(".row")
    page.keyboard.press("j")
    page.wait_for_selector("#cm .new textarea")
    page.keyboard.press("m")
    page.keyboard.type("one more")
    page.keyboard.press("Control+Enter")
    page.wait_for_function("document.querySelector('#toast') || !localStorage.length")
    print(json.dumps(page.locator("#toast").all_text_contents()))
    browser.close()
server.shutdown()
"""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_comment_is_saved_however_much_the_file_holds(agent: Path) -> None:
    """A browser sends no more than 64 KiB of a request that is to outlive its page, and a save holds every comment."""
    for tool in ("uv", "chromium"):
        if not shutil.which(tool):
            pytest.skip(f"no {tool} to drive the page with")
    (agent / "retro/report.md").write_text(SECOND)
    report_page.render(agent / "retro/report.md", agent / "retro/report.html")
    held, state = [{"id": f"C{n}", "entry": "F1", "at": "2026-10-12T02:00:00Z", "report": "2026-10-12", "text": "x" * 700}
                   for n in range(1, 101)], agent / "retro/report.html.state.json"
    state.write_text(json.dumps({"writer": "w", "savedAt": 1, "since": None, "comments": held}))
    done = browsing.run(["probe", agent, "retro/report.html"], code=ADDING)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == []
    assert [c["text"] for c in json.loads(state.read_text())["comments"][100:]] == ["one more"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_page_in_a_browser_opens_entries_shows_their_timeline_and_artefacts_and_reaches_everything_by_key(
        agent: Path) -> None:
    """Acceptance criteria 2 and 4: j opens the first entry, its area beside its id, its timeline in its
    sheet; the candidate's image shows in its; m opens a comment that the hub saves; Ctrl held shows
    the keys and letting go hides them; ? opens the card, the rulings the run read in it."""
    for tool in ("uv", "chromium"):
        if not shutil.which(tool):
            pytest.skip(f"no {tool} to drive the page with")
    (agent / "show/hub").mkdir(parents=True)
    (agent / "show/hub/before-after.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    (agent / "retro/report.md").write_text(SECOND.replace(
        "- **Code lens**: architecture\n", "- **Code lens**: architecture\n- **Artefacts**: `show/hub/before-after.svg`\n", 1).replace(
        "- **Cause**: `mx/skills/dispatch/SKILL.md:42`\n", "- **Cause**: `mx/skills/dispatch/SKILL.md:42`\n\n#### Evidence and references\n\n- twelve runs\n", 1))
    (agent / "retro/prompting.json").write_text(json.dumps(CHARTS))
    report_page.render(agent / "retro/report.md", agent / "retro/report.html")
    done = browsing.run(["probe", agent, "retro/report.html"], code=PROBE)
    assert done.returncode == 0, done.stderr[-2000:]
    seen = json.loads(done.stdout)
    assert seen["levels"] == [[1, 0], [1, 1], [1, 0], [0, 0], [1, 0], [0, 0]], "the entry, then its evidence, and back"
    assert seen["shut, in hand"] == 1 and seen["on from it"].startswith("F3")
    assert seen["more areas"] == "true"
    assert seen["whole page"] == [0, True, 0]
    assert seen["pos"].startswith("F1 · dispatch")
    assert seen["timeline"] == "2026-10-12 live → 2026-10-19 taken up as faster-suite"
    assert seen["third"].startswith("A1 · hub") and seen["images"] == ["../show/hub/before-after.svg"]
    assert seen["m focuses"]
    saved = json.loads((agent / "retro/report.html.state.json").read_text())
    assert [(c["id"], c["entry"], c["text"]) for c in saved["comments"]] == [("C1", "A1", "which tracker?")]
    assert seen["edit left"] == ["which repo is this?", 1]
    assert seen["edit saved"] == "which tracker?"
    assert seen["title for the hub"] == "Workflow retro: agents"
    assert {"j", "k", "/", "g", "c", "y", "f", "?", "1", "a", "s", "i", "m", "e", "d", "esc"} <= set(seen["held"]), seen["held"]
    assert seen["let go"] == 0
    assert seen["rulings"] == 1
    alone, every, picked = seen["areas"]
    assert alone < every and picked == alone + 1, "a chosen area stays in sight once the rest fold away"
    assert seen["by weight"] == [True, "by weight"]
    assert seen["bar of messages"] == ["week of 5 Oct", "Annoyed or angry", 2]
    assert seen["bar"] == ["week of 19 Oct", "Annoyed or angry", 5] and seen["bar again"] == "week of 19 Oct" and seen["bar closed"] == 0
    assert seen["errors"] == []


def test_an_area_of_one_entry_stands_behind_one_control() -> None:
    shown, _, folded = report_page.area_filters(Counter({"hub": 1, "dispatch": 3, "no area": 2, "tests": 1})).partition('<span class="more-filters">')
    areas = lambda part: re.findall(r'data-area="([^"]*)"', part)
    assert (areas(shown), areas(folded)) == (["dispatch", "no area"], ["hub", "tests"]) and ">2 more<" in folded
    assert "more" not in report_page.area_filters(Counter({"dispatch": 3}))


def test_the_rendered_page_holds_no_em_dash(report: Report) -> None:
    """max: "no em dashes in the copy". The fixture's report holds none, so any the page shows are its own."""
    report.saved = {"comments": []}
    page, _ = rendered(report)
    assert "—" not in page and "&mdash;" not in page and "\\u2014" not in page
