# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Checks for the tracker command. Run: pytest test_tracker.py

Two seams. The rules, asked with a project held in memory (`project_checks.Project`); and the command
line, driven in process on a project on disk, for what only it does: read the arguments and the
checkout, find the tracker, write the files, commit, and answer git's hooks. A sync's conversation
with its upstream is asked with one held in memory too, and git's part of it with two checkouts.

The oracle is `/mx:tracker` (SKILL.md: The ticket file, State, The tree, Retire) and the
worker contract (`mx/skills/dispatch/worker-prompt.md`: the questions, the assumptions, `Addressed`),
transcribed here rather than imported, so a rule the command reads differently fails.

Under "properties" sit the executable Properties of `agent/tickets/ticket-file-contract.md`, P1 to P4
and P6, and P2 and P3 of `agent/tickets/speculative-first.md`; those tickets are their oracle. Under
"listed repos" sit P2 and P6 of `agent/tickets/tickets-land-in-listed-repos.md`, and under "landing"
what a merge gives a ticket. The corpus beside this file is the board-orients feature converted to
the one-ticket model by hand: real ticket files, the shapes their writers actually wrote.
"""

import fcntl
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap
from collections.abc import Callable, Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, example, given, settings, strategies as st

import dispatch
import forked
import in_step
import ticket_files
import tracker as tr
import tracker_data
from history import InMemory, commit_of, reached
from project_checks import TODAY, Project, built, commit, merged, refused, ticket_text

CORPUS = Path(__file__).parent / "corpus"

# The transitions /mx:tracker's Ticket state defines: claim takes an open or review ticket, and a
# proposal is made open first, at a triage or on the user's word; the worker flips its claim to
# review; the accept writes done; a ruling before the build, the redo ruling and a claim whose
# session is lost write open.
DEFINED = {
    ("open", "claimed"), ("review", "claimed"),
    ("claimed", "review"), ("review", "done"), ("proposed", "open"), ("review", "open"),
    ("claimed", "open"),
}
# the frontmatter's vocabularies: the statuses from `/mx:tracker`'s State, the sizes from The ticket file
STATUSES = ("proposed", "open", "claimed", "review", "done")
SIZES = ("XS", "S", "M", "L", "XL")
PRIORITIES = (1, 2, 3, 4, 5)


@dataclass(frozen=True)
class Run:
    """One run of the command line: what it exited on, and what it said where."""

    code: int
    out: str
    err: str

    @property
    def said(self) -> str:
        return self.out + self.err


def run(at: Path, *argv: str, given: str | bytes = "") -> Run:
    """The command line, run in `at`: the tracker is found from the working directory, as it is for
    an agent typing this in the repo."""
    out, err, before, stdin = io.StringIO(), io.StringIO(), Path.cwd(), sys.stdin
    os.chdir(at)
    sys.stdin = io.TextIOWrapper(io.BytesIO(given if isinstance(given, bytes) else given.encode()))
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = tr.cli(argv)
    finally:
        os.chdir(before)
        sys.stdin = stdin
    return Run(code, out.getvalue(), err.getvalue())


def ticket(tickets: Path, slug: str, body: str = "", **meta: object) -> Path:
    """A ticket file the tracker's rules accept, on disk."""
    path = tickets / f"{slug}.md"
    path.write_text(ticket_text(slug, body, **meta))
    return path


def line_of(path: Path, words: str) -> int:
    """The line `words` sits on, as an editor counts: what a refusal has to name."""
    return next(n for n, line in enumerate(path.read_text().splitlines(), start=1) if words in line)


@pytest.fixture(autouse=True, scope="module")
def hermetic_git() -> Iterator[None]:
    """Git with no configuration of the machine's, for the commits a check makes and the ones the
    tracker makes in it: a hook or a setting of whoever runs the checks would write into the history
    the checks read. Module-wide, so the properties' examples run under it too."""
    with pytest.MonkeyPatch.context() as patch:
        for key, value in {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_COUNT": "1",
                           "GIT_CONFIG_KEY_0": "maintenance.auto", "GIT_CONFIG_VALUE_0": "false"}.items():
            patch.setenv(key, value)
        yield


def git(at: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(at), *args], capture_output=True, text=True)
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout


def initialised(at: Path) -> Path:
    """A new repo at `at`, with no commit yet."""
    at.mkdir(parents=True, exist_ok=True)
    git(at, "init", "-q", "-b", "main", ".")
    return at


@pytest.fixture
def lamp() -> Project:
    """A project held in memory: its rules are asked with values, and start nothing."""
    return Project()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """On disk, the one repo a project has before `agent/` is one of its own, with a tracker in it."""
    return Project(tmp_path, one_repo=True).on_disk()


@pytest.fixture
def tickets(repo: Path) -> Path:
    return repo / "agent" / "tickets"


@pytest.fixture
def split(tmp_path: Path) -> Path:
    """On disk, the layout a project has: a code repo, and its `agent/` a git repo of its own inside it
    that the code repo ignores. Answers the code repo's root, one commit deep in each."""
    return Project(tmp_path / "lamp").on_disk()


@pytest.fixture
def corpus() -> Project:
    """The corpus as the tracker of a project."""
    project = Project()
    project.texts = {project.tickets / path.name: path.read_text() for path in corpus_tickets()}
    return project


def corpus_tickets() -> list[Path]:
    return sorted(path for path in CORPUS.glob("*.md") if path.name != "README.md")


def without_tracker(repo: Path) -> Path:
    """A PATH holding git and nothing else, so the hook genuinely finds no tracker. The board's
    `path_with` cuts the running process's PATH down; what the hook runs in is git's own child, so
    this hands back the directory to give that child instead."""
    bin_dir = repo / "bare-path"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "git").symlink_to(subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip())
    return bin_dir


# ---- the check -------------------------------------------------------------

def test_a_ticket_the_rules_accept_is_refused_nothing(lamp: Project) -> None:
    lamp.ticket("one-flow")
    assert lamp.check("one-flow") == ""
    assert "one-flw.md" in refused(lamp.check, "one-flw"), "a path that is no ticket file is not one refused nothing"


@pytest.mark.parametrize("dropped, written, replacement", [
    ("the spec's status", {"status": "confirmed"}, "a ticket's status is one of"),
    ("a decision ticket's type", {"type": "grilling"}, "`needs-user` says whether the user is in the loop"),
    ("NN numbering", {"blocked-by": "[01]"}, "a reference names the blocking ticket's slug"),
    ("a feature/NN reference", {"blocked-by": "[csv-import/03]"}, "a feature is a ticket now, and a reference names a slug"),
])
def test_a_construct_the_one_ticket_model_drops_is_refused_with_what_replaced_it(
    lamp: Project, dropped: str, written: dict, replacement: str
) -> None:
    lamp.ticket("one-flow", **written)
    assert replacement in lamp.check("one-flow"), dropped


def test_a_ticket_numbered_the_old_way_is_refused_for_its_name(lamp: Project) -> None:
    lamp.ticket("01-one-flow")
    assert "the file is `agent/tickets/<slug>.md`" in lamp.check("01-one-flow")


def test_a_spec_is_refused_as_the_top_level_ticket_it_becomes(lamp: Project) -> None:
    assert "becomes a top-level ticket" in lamp.check(lamp.ticket("csv-import/spec"))


def test_a_ticket_in_a_feature_directory_is_refused(lamp: Project) -> None:
    """The tracker is flat (SKILL.md): a feature directory is the layout it replaced."""
    said = lamp.check(lamp.ticket("csv-import/map-columns"))
    assert "csv-import/map-columns.md:1: " in said and "flat" in said, said


def test_a_ruling_with_no_date_is_refused_rather_than_leaving_the_question_open(lamp: Project) -> None:
    """No reader takes an undated line as a ruling, so the question stays on the board for good."""
    path = lamp.ticket("one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n  - Ruled: yesterday.\n")
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, 'Ruled: yesterday')}: " in said
    assert "a ruling is `Ruled <date>: the answer`" in said


@pytest.mark.parametrize("shape, said", [
    ("  Ruled 2026-09-21: per bank.", "lazily continuing the question's own line"),
    ("\n     Ruled 2026-09-21: per bank.", "indented under it after a blank line"),
])
def test_a_ruling_that_is_no_bullet_of_its_own_is_refused_rather_than_read_as_the_detail(
    lamp: Project, shape: str, said: str
) -> None:
    """CommonMark folds a line under a bullet into that bullet, so a ruling written without its own
    `- ` lands in the question's detail: the writer sees their answer in the file and every reader
    still shows the question as open. `ticket-file-contract#P1`."""
    path = lamp.ticket("one-flow", f"## Questions\n\n- [D1] **Ask?** Its detail.\n{shape}\n")
    read = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, 'Ruled 2026-09-21')}: this ruling is no bullet of its own" in read, said
    assert "a ruling is `- Ruled <date>: the answer`, under its question" in read


@pytest.mark.parametrize("answer", ["The first.\n\nBut only on Linux.", "Both:\n- the first\n- the second", "The first.\n\n## Notes\n\nAs said."])
def test_an_answer_of_several_lines_is_read_back_whole(lamp: Project, answer: str) -> None:
    lamp.ticket("one-flow", "## Questions\n\n- [D1] **Which way?** Its detail.\n- [D2] **And then?** Its detail.\n\n## Notes\n\nKept.")
    assert lamp.rule("one-flow", "D1", answer) == ""
    after = lamp.tracker.ticket("one-flow")
    assert [(one.tag, one.answer) for one in after.questions] == [("D1", " ".join(answer.split())), ("D2", "")]
    assert [one.heading for one in after.sections] == ["Brief", "Questions", "Notes"]


def test_a_ruling_bulleted_under_its_question_answers_it(lamp: Project) -> None:
    """The shape every ticket in the tracker writes, and what `tracker rule` writes: the refusal
    above holds only for the ones that are no bullet."""
    lamp.ticket("one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n  - Ruled 2026-09-21: per bank.\n"
           "- [D2] **Ruled out is prose?** Two ways out.\n  Ruled out: a third, since the suite is slow.\n")
    assert lamp.check("one-flow") == ""
    read = {q["tag"]: q for q in lamp.data("one-flow")["questions"]}
    assert (read["D1"]["ruled"], read["D1"]["answer"]) == ("2026-09-21", "per bank.")
    assert read["D2"]["ruled"] is None and "Ruled out: a third" in read["D2"]["detail"]


@pytest.mark.parametrize("written, refused", [
    ("Addressed: D1, D2, D3", "`D1` is no comment id"),
    ("Addressed: C1, oh and C4", "`oh and C4` is no comment id"),
    ("Addressed:", "this line names no comment"),
    ("  Addressed: C1", "this line resolves nothing"),
])
def test_a_round_that_resolves_no_comment_is_refused_where_it_was_written(
    lamp: Project, written: str, refused: str
) -> None:
    """The ticket's own incident once more: `Addressed:` names the ids a review page exports, and a
    round that writes the ticket's `Dn` tags there resolves nothing. The page's own reader refuses
    it at render, which is after the commit and after the worker has gone."""
    path = lamp.ticket("one-flow", f"## Comments\n\nA closing round.\n\n{written}\n")
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, 'Addressed')}: {refused}" in said, said


def test_the_comments_a_round_resolves_are_read_as_the_review_page_exports_them(lamp: Project) -> None:
    lamp.ticket("one-flow", "## Comments\n\nA closing round.\n\nAddressed: C1, C4\n")
    assert lamp.check("one-flow") == ""
    assert lamp.data("one-flow")["resolved"] == ["C1", "C4"]


def test_a_stray_bullet_under_questions_is_refused_rather_than_swallowed(lamp: Project) -> None:
    """A bullet above the first question has no question to be read into, and is no refusal."""
    path = lamp.ticket("one-flow", "## Questions\n\n- Asked after the demo.\n- [D1] **Ask?** Its detail.\n- A note, not a question.\n")
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, 'A note, not')}: this bullet is read as part of the question above it" in said
    assert f"{path}:{lamp.line_of(path, 'Asked after')}:" not in said


def test_a_tag_runs_as_one_sequence_across_the_questions_and_the_closing_comments_details(lamp: Project) -> None:
    path = lamp.ticket("one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n## Comments\n\n- [D1] Assumptions\n")
    said = lamp.check(path)
    assert f"tag D1 is already taken, on line {lamp.line_of(path, 'Ask?')}" in said


@pytest.mark.parametrize("written, refusal", [
    ({"kind": "build"}, "`kind` is no ticket field"),
    ({"needs-user": "maybe"}, "`needs-user` is true or false"),
    ({"close-out": "maybe"}, "`close-out` is true or false"),
    ({"close-out": "true"}, "goes on a child of that parent"),
    ({"unseen": "maybe"}, "`unseen` is true or false"),
    ({"hinge": "true"}, "`hinge` is gone"),
    ({"parent": "one-flow"}, "a ticket is not its own parent ticket"),
    ({"gh": "[acme/backend]"}, "a reference is `owner/repo#number`"),
    ({"diff": "[main..feature]"}, "a round lands as `code@<sha>..<sha>`"),
    ({"reports": "[the-report]"}, "`reports: the-report`"),
])
def test_a_frontmatter_field_no_reader_can_read_is_refused(lamp: Project, written: dict, refusal: str) -> None:
    said = lamp.check(lamp.ticket("one-flow", **written))
    assert refusal in said, said


def test_a_file_name_that_is_no_slug_is_refused(lamp: Project) -> None:
    lamp.ticket("One_Flow")
    assert "is no slug" in lamp.check("One_Flow")
    assert "`Saved_Views` is no slug" in refused(tr.refuse_slug, "Saved_Views", lamp.tracker)


def test_frontmatter_that_is_no_mapping_of_fields_is_refused_at_its_first_line(lamp: Project) -> None:
    """A ticket's frontmatter declares fields (SKILL.md, The ticket file); a YAML list there is read
    as no field at all, and refused where it opens."""
    path = lamp.ticket("one-flow")
    lamp.texts[path] = "---\n- status open\n- priority 1\n---\n\n# One flow\n\n## Brief\n\nWhat one-flow is, cold.\n"
    said = lamp.check(path)
    assert f"{path}:1: " in said and "frontmatter" in said, said


def test_a_refused_field_is_named_on_its_line_past_a_list_written_as_one_item_per_line(lamp: Project) -> None:
    path = lamp.ticket("one-flow")
    lamp.texts[path] = "---\nstatus: open\nrepos:\n  - skilltree\npriority: 1\nsize: M\nparent: map-columns\n---\n\n# One flow\n\n## Brief\n\nWhat one-flow is, cold.\n"
    assert f"{path}:7: `parent: map-columns` names no ticket" in lamp.check(path)


def test_a_write_replaces_a_list_written_as_one_item_per_line_whole(lamp: Project) -> None:
    lamp.ticket("map-columns")
    lamp.ticket("parse-rows")
    path = lamp.ticket("one-flow")
    lamp.texts[path] = lamp.texts[path].replace("priority: 1\n", "blocked-by:\n  - map-columns\n  - parse-rows\n# as triaged\npriority: 1\n")
    (unblocked,) = tr.dropped(lamp.tracker.ticket("map-columns"), lamp.tracker)
    assert unblocked.refusals == [] and unblocked.blocked_by == ["parse-rows"]
    assert lamp.set("one-flow", "blocked-by=") == "" and lamp.tracker.ticket("one-flow").blocked_by == []
    assert "# as triaged\npriority: 1\n" in lamp.text("one-flow")


def test_a_date_no_calendar_has_is_refused_at_the_ticket_that_writes_it(lamp: Project) -> None:
    path = lamp.ticket("one-flow", unseen="2026-13-45")
    assert f"{path}:1: frontmatter is not YAML, month must be in 1..12" in lamp.check(path)


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_byte_that_is_no_utf_8_is_refused_at_its_line_and_survives_a_write(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    path.write_bytes(path.read_bytes() + b"A caf\xe9.\n")
    git(repo, "add", "-A")
    refusal = f"{path}:{len(path.read_bytes().splitlines())}: this line holds a byte that is no UTF-8"
    for reader, code in ((["check"], 1), (["check", str(path)], 1), (["data"], 0), (["data", str(path)], 1)):
        said = run(repo, *reader)
        assert said.code == code and refusal in said.said, said.said
    assert run(repo, "set", "one-flow", "priority=2").code == 0
    assert path.read_bytes().endswith(b"A caf\xe9.\n") and b"priority: 2" in path.read_bytes()


def test_a_byte_that_is_no_utf_8_is_refused_at_its_line(lamp: Project) -> None:
    path = lamp.ticket("one-flow")
    lamp.texts[path] += "A caf\udce9.\nAnd \udce9 again.\n"
    assert f"{path}:{lamp.line_of(path, 'A caf')}: this line holds a byte that is no UTF-8" in lamp.check(path).splitlines()


def test_a_field_written_twice_is_set_once(lamp: Project) -> None:
    """YAML reads the last of the two, which a merge of two branches that each added the field leaves."""
    path = lamp.ticket("one-flow", unseen="true")
    lamp.texts[path] = lamp.texts[path].replace("unseen: true\n", "unseen: true\npriority: 3\n")
    assert lamp.set("one-flow", "priority=2") == "" and lamp.tracker.ticket("one-flow").meta["priority"] == 2
    assert lamp.text("one-flow").count("priority:") == 1


def test_a_parent_that_closes_a_cycle_is_refused(lamp: Project) -> None:
    lamp.ticket("one-flow", parent="map-columns")
    lamp.ticket("map-columns", parent="one-flow")
    assert "closes a cycle" in lamp.check("one-flow")
    assert [one.slug for one in tr.descendants("one-flow", lamp.tracker)] == ["map-columns"], "a walk down the tree it closes ends"


def test_the_old_property_stamp_is_refused_with_the_citation_that_replaced_it(lamp: Project) -> None:
    path = lamp.ticket("one-flow", "## Acceptance criteria\n\n- [ ] Property P3, reviewed: what this slice holds.\n")
    said = lamp.check(path)
    assert "a property is stated once and cited `<slug>#P<n>`" in said


def test_a_session_turn_cited_with_its_quote_before_it_and_none_after_is_refused(lamp: Project) -> None:
    """The ticket's incident: the bullet quoted max's words from the session, then pointed at the
    turn that held the question set without quoting it, and the worker host had no copy of the turn."""
    path = lamp.ticket("one-flow", (
        "## Decisions\n\n"
        '- **A leading-words worker** (you: "these lists should be leading words"): it carries the\n'
        "  question set as max kept it (session 5309b83a, `turns/02.md`, the `(you, r2)` items).\n"
    ))
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, 'session 5309b83a')}: session 5309b83a's `turns/02.md` is cited with no quote after it" in said, said


@pytest.mark.parametrize("written, turn", [
    ("Session 5309b83a, `turns/02.md`, holds the set.", "turns/02.md"),
    ("The set is in session `5309b83a`'s `turns/02.md`.", "turns/02.md"),
    ('From session 5309b83a: `turns/02.md` says "keep both", and `turns/05.md` has the rest.', "turns/05.md"),
    ("- The set is in session 5309b83a's `turns/02.md`.\n- The flag is `--mode=\"fast\"`.", "turns/02.md"),
    ('- The set is in session 5309b83a\'s `turns/02.md`.\n- A note that quotes "something else".', "turns/02.md"),
])
def test_a_session_turn_whose_only_quote_belongs_to_something_else_is_refused(
    lamp: Project, written: str, turn: str
) -> None:
    path = lamp.ticket("one-flow", f"## Decisions\n\n{written}\n")
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, turn)}: session 5309b83a's `{turn}` is cited with no quote after it" in said, said


@pytest.mark.parametrize("written", [
    'The set is max\'s (session 5309b83a, `turns/02.md`): "which gates never change anything?"',
    "The set is max's, `agent/sessions/5309b83a-1c2d-4e5f-8a9b-0c1d2e3f4a5b/turns/02.md`:\n\n> Which gates never change anything?",
    "- The set is max's (`sessions/5309b83a/turns/02.md`):\n  - “Which gates never change anything?”",
    "The set, from session 5309b83a's `turns/02.md`:\n\n```\n3. Which gates never change anything?\n```",
])
def test_a_session_turn_cited_with_the_quote_beside_it_is_refused_nothing(lamp: Project, written: str) -> None:
    lamp.ticket("one-flow", f"## Decisions\n\n{written}\n")
    assert lamp.check("one-flow") == ""


@pytest.mark.parametrize("written", [
    "The next record's path, e.g. `next record: <directory>/turns/11.md`.",
    "```\nsessions/5309b83a/turns/02.md\n```",
])
def test_a_turn_path_that_names_no_session_or_sits_in_a_fence_is_no_citation(lamp: Project, written: str) -> None:
    lamp.ticket("one-flow", f"## Decisions\n\n{written}\n")
    assert lamp.check("one-flow") == ""


def test_files_from_two_trackers_in_one_run_are_refused(tmp_path: Path) -> None:
    for name in ("one", "other"):
        (tmp_path / name).mkdir()
    said = run(tmp_path, "check", str(ticket(tmp_path / "one", "one-flow")), str(ticket(tmp_path / "other", "map-columns")))
    assert said.code == 1 and "one tracker per run" in said.err


def test_a_question_is_read_in_every_shape_a_ticket_file_writes_one_in(lamp: Project) -> None:
    """What the prose allows and the generated check does not draw: a ruling bulleted under its
    question, a detail running over lines, and a second `## Questions` section, which is how a
    worker's questions reach a ticket that already had some."""
    lamp.ticket("one-flow", """## Questions

- [D1] **Bulleted ruling?** One line.
  - Ruled 2026-09-21: per bank.
- [D2] **A detail over two lines?** It starts here
  and carries on there.
## Comments

The build, on its branch.

## Questions

- [D3] **Appended by the worker?** Under a second heading of its own.
""")
    read = {q["tag"]: q for q in lamp.data("one-flow")["questions"]}
    assert list(read) == ["D1", "D2", "D3"]
    assert read["D1"]["ruled"] == "2026-09-21" and read["D1"]["answer"] == "per bank."
    assert read["D2"]["detail"] == "It starts here and carries on there."
    assert read["D3"]["headline"] == "Appended by the worker?"


def test_an_id_that_names_two_things_is_refused_with_the_line_that_took_it_first(lamp: Project) -> None:
    path = lamp.ticket("one-flow", "## Questions\n\n- [D1] **One?** Its detail.\n- [D1] **Two?** Its detail.\n")
    said = lamp.check("one-flow")
    assert f"{path}:{lamp.line_of(path, 'Two?')}: tag D1 is already taken, on line {lamp.line_of(path, 'One?')}" in said, said


def test_two_properties_sharing_an_id_are_refused_the_way_two_tags_are(lamp: Project) -> None:
    """An id names one thing for good, and a property is cited by its id from every descendant: two
    properties under one would make every `<slug>#P<n>` citing it ambiguous."""
    path = lamp.ticket("one-flow", "## Properties\n\n- P1 A preset reads cold.\n- P1 A second one, under the same id.\n")
    said = lamp.check("one-flow")
    assert f"{path}:{lamp.line_of(path, 'A second one')}: property P1 is already taken, on line {lamp.line_of(path, 'A preset reads cold')}" in said, said


def test_a_property_with_no_id_is_refused_at_its_line_since_nothing_could_cite_it(lamp: Project) -> None:
    """A property is `- P<n> <the property>`, cited `<slug>#P<n>` from every descendant (SKILL.md)."""
    path = lamp.ticket("one-flow", "## Properties\n\n- P1 A preset reads cold.\n- A preset never flickers.\n")
    said = lamp.check("one-flow")
    assert f"{path}:{lamp.line_of(path, 'never flickers')}: " in said and "P<n>" in said, said


@pytest.mark.starts_process
def test_the_check_reads_the_staged_text_and_not_the_worktrees(tickets: Path, repo: Path) -> None:
    """What the commit hook has to hold: the commit is made of the index, so that is what is read."""
    path = ticket(tickets, "one-flow", priority=7)
    (tickets / "csv-import").mkdir()
    ticket(tickets / "csv-import", "map-columns")
    git(repo, "add", "-A")
    path.write_text(path.read_text().replace("priority: 7", "priority: 1"))
    said = run(repo, "check")
    assert said.code == 1, "the staged copy is the one being committed"
    assert "`priority: 7` is none of 1, 2, 3, 4, 5" in said.out
    assert "csv-import/map-columns.md:1: " in said.out and "flat" in said.out, "a ticket below the flat directory"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_check_answers_for_a_staged_ticket_whose_name_is_not_ascii(tickets: Path, repo: Path) -> None:
    """Every reader refuses the whole tracker for such a file, so the commit that brings it is refused."""
    ticket(tickets, "größe")
    git(repo, "add", "-A")
    said = run(repo, "check")
    assert said.code == 1 and "`größe.md` is no slug" in said.out, said.said


@pytest.mark.starts_process
def test_the_commit_hook_blocks_a_commit_that_stages_a_ticket_no_reader_can_read(tickets: Path, repo: Path) -> None:
    assert run(repo, "hook").code == 0
    hook = repo / ".git" / "hooks" / "pre-commit"
    assert hook.exists() and os.access(hook, os.X_OK)

    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    on_path = {**os.environ, "PATH": f"{Path(tr.__file__).parents[2] / 'bin'}:{os.environ['PATH']}"}
    good = subprocess.run(["git", "-C", str(repo), "commit", "-m", "a ticket"], capture_output=True, text=True, env=on_path)
    assert good.returncode == 0, good.stderr

    path = ticket(tickets, "map-columns", "## Questions\n\n- [D1] **Ask?** Its detail.\n- [D1] **Again?** Its detail.\n")
    git(repo, "add", "-A")
    blocked = subprocess.run(["git", "-C", str(repo), "commit", "-m", "a malformed ticket"], capture_output=True, text=True, env=on_path)
    assert blocked.returncode != 0
    said = blocked.stdout + blocked.stderr  # git hands a hook's own stdout to the commit's stderr
    assert f"{path}:{line_of(path, 'Again?')}: tag D1 is already taken" in said, said


@pytest.mark.starts_process
def test_the_commit_hook_says_so_when_there_is_no_tracker_on_path_rather_than_passing_in_silence(tickets: Path, repo: Path) -> None:
    run(repo, "hook")
    ticket(tickets, "one-flow", priority=7)
    git(repo, "add", "-A")
    bare = {**os.environ, "PATH": str(without_tracker(repo))}
    said = subprocess.run(["git", "-C", str(repo), "commit", "-m", "unchecked"], capture_output=True, text=True, env=bare)
    assert said.returncode == 0, "a missing tool does not block the commit"
    assert "no tracker on PATH" in said.stderr


@pytest.mark.starts_process
def test_a_pre_commit_hook_this_did_not_write_is_left_standing(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\nexit 0\n")
    said = run(repo, "hook")
    assert said.code == 1
    assert "add `tracker check` to it by hand" in said.err
    assert hook.read_text() == "#!/bin/sh\nexit 0\n"


# ---- the reads -------------------------------------------------------------

@pytest.mark.starts_process
def test_one_field_is_printed_for_a_shell_to_read(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="claimed")
    assert run(repo, "get", "one-flow", "status") == Run(0, "claimed\n", "")
    said = run(repo, "get", "one-flow", "diff")
    assert said.code == 1 and "declares no `diff`" in said.err and said.out == "", said.said


@pytest.mark.starts_process
def test_a_tickets_context_is_printed_for_a_worker_to_read(tickets: Path, repo: Path) -> None:
    ticket(tickets, "lamp-ui")
    ticket(tickets, "one-flow", parent="lamp-ui")
    said = run(repo, "context", "one-flow")
    assert said.code == 0 and re.findall(r"^## (.*one-flow|.*lamp-ui)$", said.out, re.M) == ["one-flow", "parent ticket: lamp-ui"], said.said


def test_a_ticket_no_file_holds_is_refused_by_its_path(lamp: Project) -> None:
    assert f"no ticket nowhere at {lamp.tickets / 'nowhere.md'}" in lamp.set("nowhere", "priority=2")


def test_the_frontier_is_what_can_be_started_now_in_the_order_it_matters(lamp: Project) -> None:
    lamp.ticket("one-flow", status="open", priority=2)
    lamp.ticket("map-columns", status="proposed", priority=1)
    lamp.ticket("saved-views", status="open", priority=4)
    lamp.ticket("pick-a-date-library", status="open", priority=1, **{"needs-user": "true"})
    lamp.ticket("speed-up-tests", status="claimed", priority=1)
    lamp.ticket("flaky-upload", status="review", priority=1)
    lamp.ticket("retire-exporter", status="done", priority=1)
    ready, waiting = lamp.frontier()
    assert [line.split()[0] for line in ready.splitlines()] == ["one-flow", "saved-views"], "by priority"
    held = dict(line.split(maxsplit=1) for line in waiting.splitlines())
    assert held.keys() == {"map-columns", "pick-a-date-library", "speed-up-tests", "flaky-upload"}
    assert "waiting for a triage" in held["map-columns"], "a proposal is built once a triage promotes it"
    assert "on the user, who is in the loop for it" in held["pick-a-date-library"]
    assert "claimed, not the frontier's" in held["speed-up-tests"]
    assert "review, not the frontier's" in held["flaky-upload"], "a build waiting on a ruling is nobody's to take up"
    assert "retire-exporter" not in ready + waiting, "a done ticket is off the board's work"


def test_a_blocker_in_review_unblocks_nothing(lamp: Project) -> None:
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="open", **{"blocked-by": "[one-flow]"})
    ready, waiting = lamp.frontier()
    assert "map-columns" not in ready and "on one-flow (review)" in waiting, "a dependent never builds on a guess"


def test_the_tracker_as_data_carries_every_construct_a_reader_asks_for(lamp: Project) -> None:
    lamp.ticket("one-flow", """
## Properties

- P1 A ticket is read whole or refused.

## Acceptance criteria

- [x] `one-flow#P1` holds.
- [ ] The rest.
- A note on the criteria, which is none of them.

## Questions

- [D1] **Ask?** Its detail.
  - Ruled 2026-09-21: keep it.

## Comments

Addressed: C1, C4

- [D2] Assumptions
  - A1 `mx/skills/tracker/tracker.py:12`: the call and why.
""", **{"gh": "[acme/backend#317]", "diff": "[4f2a91c..8b3ce07]", "unseen": "true"})
    read = lamp.data("one-flow")
    assert read["slug"] == "one-flow" and read["status"] == "open" and read["priority"] == 1
    assert read["gh"] == ["acme/backend#317"] and read["diff"] == ["4f2a91c..8b3ce07"]
    assert read["unseen"] is True
    assert read["title"] == "One flow" and read["brief"] == "What one-flow is, cold."
    assert [p["id"] for p in read["properties"]] == ["P1"]
    assert [(c["met"], c["cites"]) for c in read["criteria"]] == [(True, ["one-flow#P1"]), (False, [])]
    assert [(q["tag"], q["ruled"], q["answer"]) for q in read["questions"]] == [("D1", "2026-09-21", "keep it.")]
    assert read["resolved"] == ["C1", "C4"]
    assert [note["text"] for note in read["assumptions"]] == ["the call and why."]
    assert [s["heading"] for s in read["sections"]] == ["Brief", "Properties", "Acceptance criteria", "Questions", "Comments"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_ticket_on_stdin_that_is_no_utf_8_is_refused_by_its_line(repo: Path) -> None:
    said = run(repo, "data", "-", "--called", "tickets/bad.md", given=b"---\nstatus: open\n---\n\xe9\n")
    assert said.code != 0 and "tickets/bad.md:4: this line holds a byte that is no UTF-8" in said.err


@pytest.mark.starts_process
def test_a_ticket_on_stdin_is_read_the_same_way_as_one_on_disk(tickets: Path, repo: Path) -> None:
    """How a review page reads a build's assumptions: the ticket's own branch has them, the
    checkout does not. A path names a file, and the file names a tracker: the ancestry is read from
    beside it."""
    ticket(tickets, "lamp-ui")
    path = ticket(tickets, "one-flow", "## Comments\n\n- [D1] Assumptions\n  - A1 `mx/x.py:1`: the call.\n", parent="lamp-ui")
    given = json.loads(run(repo, "data", "-", given=path.read_text()).out)["tickets"][0]
    assert given["assumptions"] == [{"id": 1, "path": "mx/x.py", "line": 1, "text": "the call.",
                                     "at": line_of(path, "A1 `mx/x.py:1`")}]
    for read in (("data", "one-flow"), ("data", str(path))):
        said = json.loads(run(repo, *read).out)["tickets"][0]
        assert (said["assumptions"], said["ancestors"]) == (given["assumptions"], ["lamp-ui"]), read
    whole = run(repo, "data")
    assert [one["slug"] for one in json.loads(whole.out)["tickets"]] == ["lamp-ui", "one-flow"]
    assert forked.run([tracker_data.__file__, "data"], cwd=repo, check=True).stdout == whole.out, "the hub's way to the same answer, with nothing changed since"
    missing = run(repo, "data", str(tickets / "nowhere.md"))
    assert missing.code == 1 and "nowhere.md" in missing.err and missing.out == "", missing.said


@pytest.mark.starts_process
def test_a_ticket_the_rules_refuse_is_refused_by_every_read_and_not_just_the_check(tickets: Path, repo: Path) -> None:
    """`data` over the whole tracker names it as the others do, and succeeds, for the tickets that read."""
    path = ticket(tickets, "one-flow", "## Comments\n\n- A1 no anchor here.\n")
    for *read, code in (("data", 0), ("data", "one-flow", 1), ("data", str(path), 1), ("context", "one-flow", 1), ("frontier", 1)):
        said = run(repo, *read)
        assert said.code == code, read
        assert f"one-flow.md:{line_of(path, 'A1 no anchor')}:" in said.err, (read, said.said)


# ---- the writes ------------------------------------------------------------

def test_filing_writes_the_frontmatter_and_the_skeleton_and_leaves_the_body_to_the_agent(lamp: Project) -> None:
    lamp.ticket("one-flow")
    filed = tr.filed("map-columns", {"status": "proposed", "parent": "one-flow", "blocked-by": [], "needs-user": False, "priority": 2, "size": "M"}, lamp.tracker)
    assert filed.path == lamp.tickets / "map-columns.md"
    assert filed.text.startswith("---\nstatus: proposed\nparent: one-flow\npriority: 2\nsize: M\n---\n")
    assert "## Brief" in filed.text and "## Acceptance criteria" in filed.text and "## Comments" in filed.text
    assert "is already a ticket" in refused(tr.refuse_slug, "one-flow", lamp.tracker), "a slug names one ticket"


@pytest.mark.starts_process
def test_a_ticket_filed_whole_from_the_command_line_reads_back_what_it_was_given(tickets: Path, repo: Path) -> None:
    """A script files a ticket whole, its brief and its criteria included, in the one commit that files it."""
    ticket(tickets, "one-flow")
    brief = "The importer guesses each column's type.\n\n```\n## not a heading, in a block\n```\n"
    (repo / "criteria.md").write_text("- [ ] Each column's type is shown\n- [ ] A wrong guess can be changed\n")
    said = run(repo, "new", "map-columns", "--priority", "3", "--size", "XL", "--status", "open", "--needs-user", "--blocked-by", "one-flow", "--unchecked",
               "--title", "Map the CSV's columns", "--brief", "-", "--criteria", "criteria.md", given=brief)
    assert said == Run(0, f"{tickets / 'map-columns.md'}\n", said.err), said.said
    read = json.loads(run(repo, "data", "map-columns").out)["tickets"][0]
    assert (read["status"], read["priority"], read["size"]) == ("open", 3, "XL")
    assert read["needs-user"] is True and read["blocked-by"] == ["one-flow"]
    assert read["title"] == "Map the CSV's columns"
    assert read["brief"] == " ".join([*brief.split(), tr.UNCHECKED]), "the brief, as data joins its lines"
    assert [(c["text"], c["met"]) for c in read["criteria"]] == [
        ("Each column's type is shown", False), ("A wrong guess can be changed", False)]
    filed = (tickets / "map-columns.md").read_text()
    again = run(repo, "new", "map-columns", "--priority", "2", "--size", "M")
    assert again.code == 1 and "is already a ticket" in again.err and (tickets / "map-columns.md").read_text() == filed
    for flag in ("--brief", "--criteria"):
        missing = run(repo, "new", "other-columns", "--priority", "2", "--size", "M", flag, "nowhere.md")
        assert missing.code == 1 and "nowhere.md is no file" in missing.err
    assert not (tickets / "other-columns.md").exists()


def test_filing_a_ticket_under_a_parent_that_is_no_ticket_is_refused(lamp: Project) -> None:
    said = refused(tr.filed, "map-columns", {"status": "open", "parent": "nowhere", "priority": 2, "size": "M"}, lamp.tracker)
    assert "`parent: nowhere` names no ticket" in said


def test_every_status_transition_the_tracker_defines_is_accepted_and_every_other_is_refused_with_its_rule(lamp: Project) -> None:
    """The whole space, since it is small enough to enumerate. Every ticket here has a branch merged
    into the one out, so `done` turns on the transition alone; the merge is its own rule below."""
    for before in STATUSES:
        for after in STATUSES:
            slug = f"t-{before}-{after}"
            lamp.ticket(slug, status=before)
            lamp.code.tips[f"refs/heads/ticket/{slug}"] = lamp.code.tips["refs/heads/main"]
            said = lamp.set(slug, f"status={after}")
            allowed = before == after or (before, after) in DEFINED
            assert (not said) is allowed, (before, after, said)
            if not allowed:
                rule = said.split(f"{slug} {before} → {after}: ")[1]
                assert len(rule.split()) > 6, f"the rule that forbids it is named: {said}"
            assert lamp.get(slug, "status") == (after if allowed else before)


def test_a_ticket_nobody_has_looked_at_is_on_the_frontier_and_refused_a_claim_until_its_line_is_out(lamp: Project) -> None:
    lamp.ticket("one-flow", f"## Brief\n\nThe lamp has a name.\n\n{tr.UNCHECKED}\n", status="open")
    assert "one-flow" in lamp.frontier()[0], "it is not held back"
    said = lamp.set("one-flow", "status=claimed")
    assert "nobody has looked yet" in said and "`tracker drop`" in said and lamp.get("one-flow", "status") == "open"
    assert lamp.set("one-flow", "priority=2") == ""
    lamp.ticket("one-flow", "## Brief\n\nThe lamp has a name.\n", status="open")
    assert lamp.set("one-flow", "status=claimed") == ""


def test_done_waits_for_the_merge_of_what_the_ticket_built(lamp: Project) -> None:
    lamp.ticket("map-columns", status="review")
    built(lamp.code, "ticket/map-columns", "main", "the build")
    assert "ticket/map-columns is not merged into main" in lamp.set("map-columns", "status=done")
    merged(lamp.code, "ticket/map-columns")
    assert lamp.set("map-columns", "status=done") == ""


def test_a_parent_ticket_is_done_once_every_child_ticket_is(lamp: Project) -> None:
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="done", parent="one-flow")
    lamp.ticket("saved-views", status="review", parent="one-flow")
    assert "no branch ticket/one-flow in" in lamp.set("one-flow", "status=done"), "one child still waits on a ruling"
    lamp.ticket("saved-views", status="done", parent="one-flow")
    assert lamp.set("one-flow", "status=done") == ""


@pytest.mark.starts_process
def test_a_write_the_rules_refuse_leaves_the_file_as_it_was(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    before = path.read_text()
    said = run(repo, "set", "one-flow", "priority=9")
    assert said.code == 1 and "`priority: 9`" in said.err and path.read_text() == before, said.said


def test_a_field_set_to_what_no_reader_can_read_is_refused(lamp: Project) -> None:
    lamp.ticket("one-flow")
    for written, says in (("blocked-by=[nowhere]", "names no ticket"), ("priority=9", "`priority: 9`"), ("kind=build", "`kind` is no ticket field"),
                          ("priority+=2", "`priority` holds one value"), ("needs-user", "`needs-user=` drops it"), ("status=parked", "`status: parked`")):
        assert says in lamp.set("one-flow", written), written
    bare = lamp.ticket("map-columns")
    lamp.texts[bare] = "# Map columns\n\n## Brief\n\nNo frontmatter, written by hand.\n"
    assert "frontmatter" in lamp.set("map-columns", "priority=2")


def test_a_range_is_appended_and_lands_away_from_the_status_line(lamp: Project) -> None:
    """Where `diff` goes matters: a ticket branch writes `status` too, and adjacent lines conflict."""
    lamp.ticket("one-flow")
    assert lamp.set("one-flow", "diff+=4f2a91c..8b3ce07") == lamp.set("one-flow", "diff+=aaaaaaa..bbbbbbb") == ""
    lines = lamp.text("one-flow").splitlines()
    assert "diff: [4f2a91c..8b3ce07, aaaaaaa..bbbbbbb]" in lines
    assert lines.index("diff: [4f2a91c..8b3ce07, aaaaaaa..bbbbbbb]") > lines.index("status: open") + 1


def test_a_ruling_goes_under_the_question_it_answers(lamp: Project) -> None:
    lamp.ticket("one-flow", """
## Questions

- [D1] **Retry the upload, or fake the clock?** A retry hides a real slowdown; a fake
  clock makes the test say nothing about timing.
- [D2] **Keep the test in the fast suite?** It takes four seconds either way.
""")
    assert lamp.rule("one-flow", "D1", "fake the clock") == ""
    assert [(q["tag"], q["ruled"], q["answer"]) for q in lamp.data("one-flow")["questions"]] == [("D1", TODAY, "fake the clock"), ("D2", None, "")]
    assert f"about timing.\n  - Ruled {TODAY}: fake the clock\n- [D2]" in lamp.text("one-flow")
    assert "amends that line in place" in lamp.rule("one-flow", "D1", "again"), "a ruled question is amended in place"
    assert "asks no D9" in lamp.rule("one-flow", "D9", "nothing")


# ---- the report ------------------------------------------------------------
# `ticket-file-contract#P7`: a worker writes a report, and the import is the one write that brings
# what it says into the ticket. The shapes are the ticket file's own, so the report is held to them.
# The report reaches the tracker as a commit on the agent repo's `ticket/<slug>` branch, which is
# where a worker commits one.

def reported(agent: Path, slug: str, text: str) -> str:
    """`text` committed as `show/<slug>/report.md` on `ticket/<slug>` in the agent repo at `agent`, as a
    worker commits one, the branch cut from the one out, which is out again after: the commit's SHA."""
    had = git(agent, "branch", "--show-current").strip()
    git(agent, "checkout", "-q", "-b", f"ticket/{slug}")
    staged_report(agent, slug, text)
    git(agent, "commit", "-q", "-m", "the report")
    git(agent, "checkout", "-q", had)
    return git(agent, "rev-parse", f"ticket/{slug}").strip()


REPORT = """## Comments

One preset lands, warm, on `ticket/warm-preset`, unmerged.

- [D2] **Assumptions**
  - A1 `lamp.py:41`: 2700K, since the bulb box says so.

## Questions

- [D3] **Warm at what temperature?** 2700K reads amber on the wall; 3000K is closer to the old bulb.
"""


@pytest.mark.parametrize("one_repo", [False, True])
def test_a_report_reaches_the_ticket_as_its_comment_its_questions_and_the_review_status(one_repo: bool) -> None:
    """The one write a worker's words make. Everything the report says lands where a reader of the
    ticket looks for it, the build waits in `review` from there, and the write names the commit the
    report came from; where `agent/` is no repo of its own yet, the branch is the code repo's."""
    lamp = Project(one_repo=one_repo)
    lamp.ticket("warm-preset", "## Questions\n\n- [D1] **Which socket?** Bayonet or screw.\n\n## Comments\n\nFiled off the kitchen rewire.\n", status="claimed")
    came = lamp.report("warm-preset", REPORT)
    assert tr.with_its_report(lamp.tracker.ticket("warm-preset"), lamp.tracker)[1] == "warm-preset for review"
    assert lamp.imported("warm-preset") == ""

    read = lamp.data("warm-preset")
    assert read["status"] == "review" and read["reports"] == [came]
    assert [(q["tag"], q["headline"]) for q in read["questions"]] == [
        ("D1", "Which socket?"), ("D3", "Warm at what temperature?")]
    assert [(a["id"], a["path"], a["line"]) for a in read["assumptions"]] == [(1, "lamp.py", 41)]
    written = lamp.text("warm-preset")
    assert "Filed off the kitchen rewire." in written, "the ticket's own comments stay"
    assert written.index("## Questions") < written.index("## Comments"), "the sections keep their order"
    assert written.index("2700K, since the bulb box says so") > written.index("## Comments")


def test_a_ticket_with_no_questions_section_gains_one_above_its_comments(lamp: Project) -> None:
    lamp.ticket("warm-preset", status="claimed")
    lamp.report("warm-preset", REPORT)
    assert lamp.imported("warm-preset") == ""
    read = lamp.data("warm-preset")
    assert [q["tag"] for q in read["questions"]] == ["D2"], "its D2 and D3 are the ticket's first two tags"
    assert [s["heading"] for s in read["sections"]] == ["Brief", "Questions", "Comments"]


def test_a_report_that_raises_no_question_opens_no_section_for_one(lamp: Project) -> None:
    """The ordinary landing: nothing for the user to rule on, and a heading with nothing under it
    would show on the board as a question the ticket asks."""
    lamp.ticket("warm-preset", "## Comments\n\nFiled off the kitchen rewire.\n", status="claimed")
    lamp.report("warm-preset", "## Comments\n\nIt lands, with nothing to rule on.\n")
    assert lamp.imported("warm-preset") == ""
    read = lamp.data("warm-preset")
    assert [s["heading"] for s in read["sections"]] == ["Brief", "Comments"]
    assert read["status"] == "review" and read["questions"] == []
    assert "Filed off the kitchen rewire." in lamp.text("warm-preset")


def test_each_rounds_report_reaches_the_ticket_once(lamp: Project) -> None:
    """`land-takes-a-round-whole`'s first criterion. A round sent back before its review is
    imported at the resume, so the next round's report lands beside it; a resume whose round wrote
    no report of its own, and a report committed again with the same words (a rebased branch),
    bring nothing in twice. A round's report is read at its boundary, its tip, so one it committed
    twice before then is imported once, as it stands last."""
    lamp.ticket("warm-preset", status="claimed")
    first = lamp.report("warm-preset", REPORT)
    assert lamp.imported("warm-preset") == ""
    assert "left none of its own to import" in lamp.imported("warm-preset")
    commit(lamp.agent, "unsaid", {"show/warm-preset/report.md": None}, "ticket/warm-preset")
    assert "left nothing to review" in lamp.imported("warm-preset")
    lamp.report("warm-preset", REPORT)  # the same words, in a commit of their own
    assert "left none of its own to import" in lamp.imported("warm-preset")
    assert lamp.text("warm-preset").count("One preset lands, warm") == 1

    second = lamp.report("warm-preset", "## Comments\n\nThe preset dims, too.\n\n## Questions\n\n- [D1] **Dim to what?** Ten or twenty percent.\n")
    assert tr.with_its_report(lamp.tracker.ticket("warm-preset"), lamp.tracker)[1] == f"warm-preset: the report of {second}"
    assert lamp.imported("warm-preset") == ""
    read = lamp.data("warm-preset")
    assert read["reports"] == [first, second] and read["status"] == "review"
    # the first round's D2 and D3 are the ticket's first two tags, and the second's D1 follows them
    assert [q["tag"] for q in read["questions"]] == ["D2", "D3"]
    assert lamp.text("warm-preset").count("One preset lands, warm") == 1 and lamp.text("warm-preset").count("The preset dims") == 1


def test_a_report_imported_before_reports_were_recorded_is_not_imported_again(lamp: Project) -> None:
    """A ticket whose report reached it before `reports:` was kept: its closing comment stands in
    the ticket word for word, and that is the import."""
    comment = REPORT.split("## Questions")[0].removeprefix("## Comments\n\n").strip()
    lamp.ticket("warm-preset", f"## Comments\n\n{comment}\n", status="review")
    lamp.report("warm-preset", REPORT)
    before = lamp.text("warm-preset")
    assert "already carries" in lamp.imported("warm-preset") and lamp.text("warm-preset") == before


def test_the_ids_a_report_defines_are_numbered_past_the_tickets_and_its_mentions_move_with_them(
    lamp: Project
) -> None:
    """`land-takes-a-round-whole`'s second criterion: whatever the worker numbered, every id in the
    ticket is its own. An id the report only mentions is the ticket's, and keeps its number."""
    lamp.ticket("warm-preset", """
## Questions

- [D3] **Which socket?** Bayonet or screw.

## Comments

- [D4] **Assumptions**
  - A1 `lamp.py:3`: one socket.
""", status="claimed")
    lamp.ticket("lamp-ui")
    lamp.report("warm-preset", """## Comments

Warm lands; D3 is still the user's, and D1 below asks the rest, as lamp-ui D1 did; `docs/D1.md` has it.

- [D2] **Assumptions**
  - A1 `lamp.py:41`: 2700K, as D1 assumes until ruled; A2 holds it.
  - A2 `lamp.py:42`: the fade, which A1 needs.

## Questions

- [D1] **Warm at what temperature?** 2700K reads amber.
""")
    assert lamp.imported("warm-preset") == ""
    read = lamp.data("warm-preset")
    assert [q["tag"] for q in read["questions"]] == ["D3", "D5"]
    assert [a["id"] for a in read["assumptions"]] == [1, 2, 3]
    written = lamp.text("warm-preset")
    assert "Warm lands; D3 is still the user's, and D5 below asks the rest, as lamp-ui D1 did; `docs/D1.md` has it." in written
    assert "- [D6] **Assumptions**" in written
    assert "A2 `lamp.py:41`: 2700K, as D5 assumes until ruled; A3 holds it." in written
    assert "A3 `lamp.py:42`: the fade, which A2 needs." in written
    assert lamp.check("warm-preset") == ""


# (the report, what is wrong with it, what the refusal says), one per rule a report is held to
BROKEN_REPORTS = [
    ("## Comments\n\nlanded.\n\n## Findings\n\nthree.\n", "a heading a ticket takes nothing from", "`## Findings` is no part of a report"),
    ("landed.\n", "words under no heading", "this text is under no heading"),
    ("## Questions\n\n- [D3] **Warm?** Amber.\n", "no closing comment", "no `## Comments` section"),
    ("## Comments\n\n- A1 no anchor in backticks here.\n", "an assumption the review page would drop", "this assumption has no anchor"),
    ("## Comments\n\nlanded, as #P2 asks.\n", "a citation naming no ticket", "`#P2` names no ticket"),
    ("## Comments\n\nlanded.\n\n## Questions\n\n- [D1] **A?** one.\n- [D1] **B?** two.\n",
     "two questions under one tag", "tag D1 is already taken"),
    ("## Comments\n\n- [D1] Assumptions\n  - A1 `x.py:1`: one.\n  - A1 `y.py:2`: two.\n",
     "two assumptions under one id", "assumption A1 is already taken"),
]


def refused_at(said: str, file: str) -> list[tuple[str, str]]:
    """Every (line, message) refused in the file whose path ends in `file`."""
    return re.findall(rf"\S*{re.escape(file)}:(\d+): ([^\n]*)", said)


# The commit hook holds a staged report to what the import would refuse of it, so a worker's commit
# of one is refused while the worker is still there to fix it. The import is the oracle: whatever it
# refuses of a report, the check refuses at the same line.
@pytest.mark.parametrize("broken, said, refusal", BROKEN_REPORTS)
def test_a_report_the_import_refuses_is_refused_at_the_commit_at_the_same_line(lamp: Project, broken: str, said: str, refusal: str) -> None:
    lamp.ticket("warm-preset", status="claimed")
    staged = lamp.tickets.parent / "show" / "warm-preset" / "report.md"
    at_the_commit = "\n".join(tr.checked(lamp.tracker, [], [(staged, broken)]))
    lamp.report("warm-preset", broken)
    imported = lamp.imported("warm-preset")
    assert refusal in imported and "ticket/warm-preset:show/warm-preset/report.md:" in imported, said
    assert refusal in at_the_commit, said
    assert refused_at(at_the_commit, "show/warm-preset/report.md") == refused_at(imported, "show/warm-preset/report.md"), said


def test_a_report_lands_only_on_a_build_that_is_claimed_or_in_review(lamp: Project) -> None:
    """A ticket ruled back to open, or done already, has no build waiting for a report."""
    lamp.ticket("warm-preset", status="open")
    lamp.report("warm-preset", REPORT)
    before = lamp.text("warm-preset")
    assert "warm-preset is open, so the report" in lamp.imported("warm-preset") and lamp.text("warm-preset") == before


def test_a_round_whose_agent_branch_writes_a_ticket_file_is_taken_in_nowhere(lamp: Project) -> None:
    """`ticket-file-contract#P7` where the orchestrator reads the branch: a worker that wrote a
    ticket file wrote a second copy of one, and nothing of its round reaches the tracker."""
    lamp.ticket("warm-preset", status="claimed")
    lamp.committed()
    lamp.report("warm-preset", REPORT)
    commit(lamp.agent, "a ticket file", {"tickets/warm-preset.md": lamp.text("warm-preset") + "\nWritten where no worker writes.\n"}, "ticket/warm-preset")
    before = lamp.text("warm-preset")
    for said in (lamp.imported("warm-preset"), refused(lamp.land, "warm-preset")):
        assert "writes a ticket file" in said and "tickets/warm-preset.md" in said, said
    assert lamp.text("warm-preset") == before


def staged_report(agent: Path, slug: str, text: str) -> Path:
    report = agent / "show" / slug / "report.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(text)
    git(agent, "add", str(report.relative_to(agent)))
    return report


def test_a_report_whose_tags_its_ticket_already_holds_is_taken_at_the_commit(lamp: Project) -> None:
    """The ticket the worker's index holds carries the report's D3 already: the import numbers it
    past, so the commit is refused nothing for it."""
    lamp.ticket("warm-preset", "## Questions\n\n- [D3] **Which socket?** Bayonet or screw.\n", status="claimed")
    assert tr.checked(lamp.tracker, [], [(lamp.tickets.parent / "show" / "warm-preset" / "report.md", REPORT)]) == []
    lamp.report("warm-preset", REPORT)
    assert lamp.imported("warm-preset") == ""
    assert [q["tag"] for q in lamp.data("warm-preset")["questions"]] == ["D3", "D5"]


@pytest.mark.starts_process
def test_the_commit_hook_refuses_a_workers_report_the_import_would_and_commits_one_it_takes(split: Path) -> None:
    """Both acceptance criteria of `report-checked-before-commit`, through git: the worker's own
    commit, in the agent worktree it holds on `ticket/<slug>`, under the hook the agent repo has."""
    assert run(split / "agent", "hook").code == 0
    ticket(split / "agent" / "tickets", "warm-preset", status="claimed")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "claim warm-preset")
    agent = split.parent / "lamp-warm-preset" / "agent"
    git(split / "agent", "worktree", "add", "-q", str(agent), "-b", "ticket/warm-preset")

    report = staged_report(agent, "warm-preset", "## Comments\n\nlanded, as #P2 asks.\n")
    blocked = commit_with_hooks(agent, "the report", "show")
    assert blocked.returncode != 0
    assert f"{report}:3: `#P2` names no ticket" in blocked.stdout + blocked.stderr, blocked.stderr

    staged_report(agent, "warm-preset", REPORT)
    landed = commit_with_hooks(agent, "the report", "show")
    assert landed.returncode == 0, landed.stdout + landed.stderr
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == ["show/warm-preset/report.md"]


def test_a_report_its_ticket_already_carries_is_not_read_into_it_again(lamp: Project) -> None:
    """A merge of the worker's branch that stopped on a conflict is concluded by a commit, which
    runs the hook with the report staged; by then the import has put the report in its ticket, and
    reading it in a second time would say it all twice."""
    lamp.ticket("warm-preset", status="claimed")
    lamp.report("warm-preset", REPORT)
    assert lamp.imported("warm-preset") == ""
    assert tr.checked(lamp.tracker, [], [(lamp.tickets.parent / "show" / "warm-preset" / "report.md", REPORT)]) == []

# ---- the corpus ------------------------------------------------------------


def test_the_real_ticket_files_of_this_tracker_are_read_whole(corpus: Project) -> None:
    """The board-orients feature, converted to the one-ticket model by hand. Its worker wrapped the
    assumption bullets at about a hundred columns, which is how every note on its review page came
    out cut mid-sentence: they read whole here."""
    assert corpus.check(*corpus.texts) == ""
    read = corpus.data("board-orients-workflow")
    assert len(read["assumptions"]) == 12
    assert read["assumptions"][5]["text"] == (
        "a relayed question carries two numberings, the ticket's and the relaying session's, as that "
        "sentence already said before this ticket."
    ), "the note the review page cut at \"the ticket's and\""
    assert all(note["text"].endswith(".") for note in read["assumptions"])
    assert [q["tag"] for q in read["questions"]] == ["D1", "D2", "D3", "D4", "D5"]
    assert all(q["ruled"] == "2026-09-23" for q in read["questions"])


def test_the_corpus_reads_as_one_tree(corpus: Project) -> None:
    """The feature's spec became the top-level ticket and its four tickets its child tickets."""
    read = {slug: corpus.data(slug) for slug in corpus.tracker.tickets}
    assert read["board-orients"]["children"] == [
        "board-orients-property-checks", "board-orients-questions-and-needs-me",
        "board-orients-rows", "board-orients-workflow",
    ]
    assert read["board-orients-workflow"]["ancestors"] == ["board-orients"]
    assert read["board-orients"]["ancestors"] == [] and read["board-orients-rows"]["children"] == []
    assert [p["id"] for p in read["board-orients"]["properties"]] == [f"P{n}" for n in range(1, 12)]
    assert read["board-orients-workflow"]["criteria"][0]["cites"] == ["board-orients#P1"]

# ---- properties ------------------------------------------------------------
# The executable Properties of agent/tickets/ticket-file-contract.md, at the one seam that ticket
# names: the command line. P5 is reviewed, not executable, and is not here. P7's flow half is at
# the dispatch seam (mx/skills/dispatch/test_dispatch.py); its source half is below.


WORDS = st.lists(
    st.sampled_from("retry the clock suite upload mapping bank payee ledger board window column".split()),
    min_size=4, max_size=25,
).map(" ".join)
WIDTH = st.integers(min_value=26, max_value=140)  # the column a writer's editor wraps at
ANCHOR = st.sampled_from(["mx/skills/tracker/tracker.py", "agent/tickets/one-flow.md", "Makefile"])
ASKED = st.lists(st.tuples(WORDS, WORDS), min_size=1, max_size=5)
ASSUMED = st.lists(st.tuples(ANCHOR, st.one_of(st.none(), st.integers(1, 900)), WORDS), min_size=1, max_size=6)


def wrapped(line: str, width: int) -> str:
    """One bullet as a writer's editor leaves it: wrapped at `width`, its later lines indented under
    the first. A path in backticks is one word and is never broken."""
    indent = " " * (len(line) - len(line.lstrip()) + 2)
    return textwrap.fill(line, width=max(width, 20), subsequent_indent=indent, break_long_words=False, break_on_hyphens=False)


def asking(asked: list) -> list[str]:
    return [f"- [D{n}] **{headline}?** {detail}." for n, (headline, detail) in enumerate(asked, start=1)]


def assuming(assumed: list) -> list[str]:
    return [f"  - A{n} `{path}{f':{line}' if line else ''}`: {text}."
            for n, (path, line, text) in enumerate(assumed, start=1)]


def saying(questions: list[str], notes: list[str], width: int) -> str:
    """A ticket body carrying those bullets, each wrapped where the writer's editor would wrap it."""
    asked = "\n".join(wrapped(bullet, width) for bullet in questions)
    assumed = "\n".join(wrapped(bullet, width) for bullet in notes)
    return f"## Questions\n\n{asked}\n\n## Comments\n\n- [D{len(questions) + 1}] Assumptions\n{assumed}\n"


@given(asked=ASKED, assumed=ASSUMED, width=WIDTH)
@settings(max_examples=120, deadline=None)
def test_p1_text_in_a_machine_read_part_is_read_whole_however_the_writer_wrapped_it(asked: list, assumed: list, width: int) -> None:
    """board-orients 10 wrapped its assumptions at about a hundred columns and every note on its
    review page came out cut mid-sentence. Whatever column the writer wrapped at, the text arrives."""
    lamp = Project()
    lamp.ticket("one-flow", saying(asking(asked), assuming(assumed), width))
    assert lamp.check("one-flow") == ""
    read = lamp.data("one-flow")
    assert [(q["headline"], q["detail"]) for q in read["questions"]] == [(f"{headline}?", f"{detail}.") for headline, detail in asked]
    assert [(a["path"], a["line"], a["text"]) for a in read["assumptions"]] == [(path, line, f"{text}.") for path, line, text in assumed]


# What a writer can leave in a machine-read part that no reader can read, with the rule the refusal
# has to name.
BREAKS = [
    ("assuming", lambda bullet: bullet.replace("`", "", 2), "the review page would drop it"),
    ("asking", lambda bullet: bullet.replace("**", ""), "a question is `- [Dn] **headline** detail`"),
]


@given(asked=ASKED, assumed=ASSUMED, width=WIDTH, breaking=st.sampled_from(BREAKS), which=st.integers(0, 9))
@settings(max_examples=80, deadline=None)
def test_p1_a_machine_read_part_no_reader_can_read_is_refused_with_its_file_and_line(
    asked: list, assumed: list, width: int, breaking: tuple, which: int
) -> None:
    """The other half of the property: what is not read whole is refused where it was written, never
    dropped in silence."""
    where, mangle, rule = breaking
    written = {"asking": asking(asked), "assuming": assuming(assumed)}
    broken = which % len(written[where])
    written[where][broken] = mangle(written[where][broken])
    lamp = Project()
    path = lamp.ticket("one-flow", saying(written["asking"], written["assuming"], width))

    opens = wrapped(written[where][broken], width).splitlines()[0]
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, opens)}: " in said and rule in said, (opens, said)


@given(status=st.sampled_from(STATUSES), priority=st.sampled_from(PRIORITIES), size=st.sampled_from(SIZES))
@settings(max_examples=40, deadline=None)
def test_p2_every_machine_read_construct_has_one_parser_so_every_read_says_the_same(status: str, priority: int, size: str) -> None:
    """One parser means no reader can drift from another: the field a shell asks for, the constructs
    the JSON carries, and the line the frontier prints are one read."""
    lamp = Project()
    lamp.ticket("one-flow", status=status, priority=priority, size=size)
    read = lamp.data("one-flow")
    assert (read["status"], read["priority"], read["size"]) == (status, priority, size)
    assert [lamp.get("one-flow", field) for field in ("status", "priority", "size")] == [status, str(priority), size]
    listed = [line.split()[:4] for line in "".join(lamp.frontier()).splitlines()]
    assert (["one-flow", status, f"p{priority}", size] in listed) is (status != "done"), listed


# What a second parser of a ticket file looks like in a script: a frontmatter field matched at the
# start of a line, a `## ` heading, a `[Dn]` question, a `- A<n>` assumption, an `NN-` file name.
SECOND_PARSER = re.compile(
    r"\^(?:status|parent|blocked-by|needs-user|close-out|priority|size|diff|gh):"
    r"|\^##\\?s|\^## |\[D\\d|- A\\d|\[0-9\]\[0-9\]-|\\d\\d-"
)
PLUGIN = Path(tr.__file__).parents[2]
# The parser and what checks it; everything else under mx/ goes through the command.
OWNS_THE_PARSER = ("skills/tracker/ticket_files.py", "skills/tracker/test_tracker.py")


@pytest.mark.starts_process
def test_p2_no_script_under_the_plugin_parses_a_ticket_file_itself(repo: Path) -> None:
    """`ticket-file-contract#P2`'s other half, at the only seam it has: the source. Every machine-read
    construct has one parser, so a script that touches a ticket carries no frontmatter, heading,
    question or assumption pattern of its own, and one that grows one back fails here."""
    touching = [
        path for path in sorted(PLUGIN.rglob("*"))
        if path.is_file() and path.suffix in ("", ".py", ".sh")
        and not any(str(path).endswith(owned) for owned in OWNS_THE_PARSER)
        and "agent/tickets" in path.read_text(errors="replace")
    ]
    assert touching, f"no script under {PLUGIN} mentions the tracker; the check reads nothing"
    found = {
        str(path.relative_to(PLUGIN)): [line for line in path.read_text().splitlines() if SECOND_PARSER.search(line)]
        for path in touching
    }
    assert not any(found.values()), "a second parser of a ticket file: " + json.dumps(
        {name: lines for name, lines in found.items() if lines}, indent=2
    )


def test_p7_no_file_a_worker_host_holds_reads_or_writes_a_ticket(tmp_path: Path) -> None:
    """`ticket-file-contract#P7` at the source: a worker is handed its ticket's context in its
    prompt, so nothing `dispatch` stages on a worker host invokes the one command that reads a
    ticket file, nor is that command among them. The tracker's commit hook travels too, as the
    worktree's guard against a ticket file committed there; it runs only a tracker the host has
    installed, and none is staged."""
    listed = dispatch.staged_files(tmp_path)
    with tarfile.open(tmp_path / "adapters.tar") as adapters:
        adapters.extractall(tmp_path / "unpacked", filter="data")
    staged = [*(path for path in listed if path.name != "adapters.tar"),
              *(path for path in (tmp_path / "unpacked").rglob("*") if path.is_file())]
    assert {"dispatch-ctl", "run-worker.sh", "worker-prompt.md", "claude_worker.sh", "agy_worker.sh"} <= {path.name for path in staged}, staged
    invokes = re.compile(r"\$\{?tracker\b|tracker\.py")
    holding = {path.name: invokes.findall(path.read_text()) for path in staged if path.name != "pre-commit"}
    assert not any(holding.values()), f"a reader of a ticket file on a worker host: {holding}"
    assert "tracker.py" not in {path.name for path in staged}, "the parser travels to the host again"


# Each naming, with what its reader is told of a reference that is no slug: a field holds a slug
# (`parent: <slug>`), so it is told the reference is none; a citation is `<slug>#P<n>`, read as
# citing the ticket its words before `#` name, so it is told no file holds that ticket.
DANGLING = [
    ("parent", lambda slug: {"parent": slug}, "", lambda ref: "no slug"),
    ("blocked-by", lambda slug: {"blocked-by": f"[{slug}]"}, "", lambda ref: "no slug"),
    ("a property citation", lambda slug: {}, "## Acceptance criteria\n\n- [ ] `{slug}#P1` holds.\n", lambda ref: f"/{ref}.md"),
]


@given(ref=st.from_regex(r"\A[a-z][a-z-]{2,20}[a-z]\Z"), naming=st.sampled_from(DANGLING))
# a reference that is no slug at all: two hyphens join no words
@example(ref="one--flow", naming=DANGLING[0])
@example(ref="one--flow", naming=DANGLING[1])
@example(ref="one--flow", naming=DANGLING[2])
@settings(max_examples=60, deadline=None)
def test_p3_a_reference_that_names_no_ticket_or_property_is_refused_with_its_file_and_line(ref: str, naming: tuple) -> None:
    what, meta, body, told = naming
    lamp = Project()
    lamp.ticket("on-the-tracker")
    path = lamp.ticket("one-flow", body.replace("{slug}", ref), **meta(ref))
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, ref)}: " in said, (what, said)
    if "--" in ref:  # the one way the drawn words fail to be a slug: two hyphens join no words
        assert told(ref) in said, (what, said)

    lamp.ticket("one-flow", body.replace("{slug}", "on-the-tracker"), **meta("on-the-tracker"))
    assert (lamp.check(path) == "") is (what != "a property citation"), "on-the-tracker states no P1"


@given(depth=st.integers(min_value=1, max_value=5))
@settings(max_examples=12, deadline=None)
def test_p4_a_tickets_context_is_its_body_and_every_ancestors_body(depth: int) -> None:
    """One assembly, in one order: the ticket, then its ancestors as the work widens."""
    lamp, chain = Project(), [f"level-{n}" for n in range(depth)]
    for n, slug in enumerate(chain):
        lamp.ticket(slug, f"## Acceptance criteria\n\n- [ ] What {slug} has to hold.\n", parent=chain[n - 1] if n else None)
    lamp.ticket("beside-it", "## Acceptance criteria\n\n- [ ] What beside-it has to hold.\n")

    said = tr.context_of(chain[-1], lamp.tracker)
    marked = re.findall(r"^## ((?:parent ticket: )?level-\d)$", said, re.M)
    assert marked == [chain[-1]] + [f"parent ticket: {slug}" for slug in reversed(chain[:-1])], \
        "the marker says whose body follows, which is what tells a worker its own from its context"
    assert all(f"What {slug} has to hold." in said for slug in chain)
    assert "beside-it" not in said

    if depth > 1:
        del lamp.texts[lamp.tickets / f"{chain[0]}.md"]
        assert "names no ticket" in refused(tr.context_of, chain[-1], lamp.tracker)


def test_p4_a_close_out_reviews_context_carries_every_other_child_of_its_parent(lamp: Project) -> None:
    """The review one level up judges the tree whole, so its spec is the children its parent was cut
    into; a child built alone reads its ancestors and none of its siblings. An earlier close-out
    review is no part of the order: it names a range since replaced. A child no reader can read stops
    the context, as an ancestor does."""
    lamp.ticket("lamp-ui")
    for slug in ("warm-preset", "cold-preset"):
        lamp.ticket(slug, f"## Acceptance criteria\n\n- [ ] What {slug} has to hold.\n", parent="lamp-ui", status="done")
    lamp.ticket("lamp-ui-first-review", parent="lamp-ui", status="done", **{"close-out": "true"})
    lamp.ticket("lamp-ui-review", parent="lamp-ui", **{"close-out": "true"})
    lamp.ticket("beside-it")

    said = tr.context_of("lamp-ui-review", lamp.tracker)
    marked = re.findall(r"^## ((?:parent ticket: |child ticket of lamp-ui: )?[a-z-]+)$", said, re.M)
    assert marked[:2] == ["lamp-ui-review", "parent ticket: lamp-ui"]
    assert sorted(marked[2:]) == ["child ticket of lamp-ui: cold-preset", "child ticket of lamp-ui: warm-preset"]
    assert all(f"What {slug} has to hold." in said for slug in ("warm-preset", "cold-preset"))
    assert "beside-it" not in said and "lamp-ui-first-review" not in said

    alone = tr.context_of("warm-preset", lamp.tracker)
    assert "child ticket of" not in alone and "cold-preset" not in alone

    lamp.ticket("cold-preset", parent="lamp-ui", status="done", **{"needs-user": "maybe"})
    assert "`needs-user` is true or false" in refused(tr.context_of, "lamp-ui-review", lamp.tracker)


@pytest.mark.starts_process
def test_p6_retiring_loses_nothing_git_history_or_the_logs_does_not_keep(
    tickets: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fixture tracker holding one of each kind of file a ticket owns, with the route each takes
    printed as it runs: git history, ~/logs, or deletion for a render its tracked source redraws."""
    home = repo / "home"
    monkeypatch.setenv("HOME", str(home))
    show = repo / "agent" / "show"
    for directory in ("one-flow", "map-columns/out", "saved-views/out"):
        (show / directory).mkdir(parents=True)
    (repo / "agent" / "research").mkdir()
    (repo / "agent" / "prototypes" / "one-flow").mkdir(parents=True)

    kept = {  # tracked: git history holds it after the git rm
        show / "one-flow" / "flow.mmd": "flowchart\n",
        show / "map-columns" / "walkthrough": "#!/bin/sh\necho the two imports\n",
        repo / "agent" / "prototypes" / "one-flow" / "board.py": "the prototype\n",
    }
    deleted = {  # untracked renders, each beside the tracked source that redraws it
        show / "one-flow" / "flow.svg": "<svg/>\n",
        show / "map-columns" / "out" / "transcript.txt": "what the run printed\n",
    }
    moved = {  # untracked, with no source to redraw them: they leave for ~/logs
        show / "one-flow" / "by-hand.txt": "written by hand\n",
        show / "saved-views" / "out" / "gathered.txt": "no source beside it redraws this\n",
        repo / "agent" / "research" / "03-columns.md": "what the reading found\n",
    }
    for path, text in {**kept, **deleted, **moved}.items():
        path.write_text(text)

    ticket(tickets, "one-flow", "Its prototype is agent/prototypes/one-flow/, after agent/prototypes/timing/, and its reading agent/research/03-columns.md.", status="done")
    ticket(tickets, "map-columns", parent="one-flow", status="done")
    ticket(tickets, "saved-views", parent="map-columns", status="done")  # a grandchild goes too
    ticket(tickets, "speed-up-tests", **{"blocked-by": "[one-flow]"})
    ticket(tickets, "flaky-upload", "It reads agent/research/06-timing.md.")
    (repo / "agent" / "research" / "06-timing.md").write_text("what a ticket that stays still cites, read off agent/prototypes/timing/\n")
    timing = repo / "agent" / "prototypes" / "timing" / "replay"
    timing.parent.mkdir()
    timing.write_text("what a note that stays cites\n")
    git(repo, "add", "agent/tickets", *[str(path) for path in kept])
    git(repo, "commit", "-q", "-m", "the work")

    untouched = git(repo, "status", "--porcelain")
    dry = run(repo, "retire", "--dry-run")
    assert dry.code == 0 and "would retire one-flow with map-columns, saved-views" in dry.out, dry.said
    assert "agent/prototypes/one-flow/board.py" in dry.out
    assert all(path.exists() for path in {**kept, **deleted, **moved}), "a dry run moves nothing"
    assert git(repo, "status", "--porcelain") == untouched and "one-flow" in run(repo, "get", "speed-up-tests", "blocked-by").out

    said = run(repo, "retire")
    assert said.code == 0, said.said
    assert "retired one-flow, 3 tickets in all" in said.out
    assert "agent/prototypes/one-flow/ goes whole" in said.out
    assert "agent/prototypes/timing/ stays: the research note 06-timing.md cites it" in said.out and timing.exists()
    assert git(repo, "log", "-1", "--format=%s") == "retire one-flow: finished\n"
    assert not git(repo, "status", "--short", "--", "agent/tickets"), "the commit carries every ticket it touched"

    for path, text in kept.items():
        assert not path.exists(), path
        assert git(repo, "show", f"HEAD~1:{path.relative_to(repo)}") == text, "git history keeps it"
        assert str(path.relative_to(repo)) in said.out, "the run says where it went"
    for path in deleted:
        assert not path.exists() and not (home / "logs").joinpath(path.relative_to(repo)).exists()
        assert f"rm {path.relative_to(repo)}" in said.out
        source = next(one for one in kept if one.parent in (path.parent, path.parent.parent))
        assert git(repo, "show", f"HEAD~1:{source.relative_to(repo)}"), \
            f"{path} is deleted only because the source beside it, {source}, is tracked"
    for path, text in moved.items():
        assert not path.exists(), path
        assert (home / "logs" / "agent" / repo.name / path.relative_to(repo)).read_text() == text
    assert (repo / "agent" / "research" / "06-timing.md").exists(), "a note a ticket that stays cites stays"
    assert sorted(path.name for path in tickets.glob("*.md")) == ["flaky-upload.md", "speed-up-tests.md"]
    assert "status: done" in git(repo, "show", "HEAD~1:agent/tickets/one-flow.md"), "and history holds the done ticket"
    assert not (show / "one-flow").exists() and not (show / "map-columns").exists(), "and the emptied directories go"

    assert run(repo, "get", "speed-up-tests", "blocked-by").out == "one-flow\n", "the edge onto a retired ticket stays"
    assert run(repo, "get", "one-flow", "status").out == "done\n", "and the ticket it names is read from history"
    assert run(repo, "check", str(tickets / "speed-up-tests.md")).code == 0
    assert "one-flow" not in run(repo, "frontier").out, "a retired blocker is done, so it holds nothing back"


# The executable Properties of agent/tickets/speculative-first.md, P2 and P3, over one parent ticket
# ruled whole: `one-flow`, whose branch is cut from the branch above it, and its leaf children, each
# cut from the parent's branch and merged back into it or not. A parent's branch is named by its slug
# alone and a leaf's `ticket/<slug>`, as `/mx:dispatch` cuts them. The branch above the parent is
# main, or, where `one-flow` is itself a child, its own parent `whole-flow`'s branch, cut from main.
# The commands run in the checkout of main, or of the parent's branch. HeldUpstream the tree sits another
# feature's leaf, `other-flow-0`, in review and merged into its own parent's branch: a blocker that
# is no sibling.

@dataclass(frozen=True)
class Leaf:
    """A leaf child of `one-flow`, as far as the whole-parent rules read one."""

    slug: str
    status: str
    merged: bool  # its ticket branch merged into the parent's branch
    blocked_by: tuple[str, ...] = ()


@st.composite
def leaves(draw: st.DrawFn, statuses: tuple[str, ...]) -> list[Leaf]:
    """A parent's leaves, each blocked by siblings drawn before it, so the edges never close a
    cycle, or by `other-flow-0`. A leaf has a branch once it is claimed; it is merged into the
    parent's branch only once it passed the orchestrator's read (`review`) or was accepted (`done`)."""
    drawn: list[Leaf] = []
    for n in range(draw(st.integers(min_value=1, max_value=4))):
        status = draw(st.sampled_from(statuses))
        merged = status == "done" or (status == "review" and draw(st.booleans()))
        before = tuple(sorted(draw(st.sets(st.sampled_from(["other-flow-0", *(leaf.slug for leaf in drawn)])))))
        drawn.append(Leaf(f"one-flow-{n}", status, merged, before))
    return drawn


def tree_texts(tickets: Path, tree: list[Leaf], parent: str, nested: bool = False) -> dict[Path, str]:
    """The tree's ticket files and `other-flow`'s, by path: the parent `one-flow` at status
    `parent`, a child of `whole-flow` where `nested`."""
    texts = {tickets / "other-flow.md": ticket_text("other-flow", status="claimed"),
             tickets / "other-flow-0.md": ticket_text("other-flow-0", status="review", parent="other-flow")}
    if nested:
        texts[tickets / "whole-flow.md"] = ticket_text("whole-flow", status="claimed")
    texts[tickets / "one-flow.md"] = ticket_text("one-flow", status=parent, parent="whole-flow" if nested else None)
    for leaf in tree:
        texts[tickets / f"{leaf.slug}.md"] = ticket_text(
            leaf.slug, status=leaf.status, parent="one-flow",
            **{"blocked-by": f"[{', '.join(leaf.blocked_by)}]" if leaf.blocked_by else None})
    return texts


def tree_graph(tree: list[Leaf], up: bool, nested: bool = False, where: str = "main") -> InMemory:
    """The tree's branches, checked out at `where`. `up` is the parent's branch merged into the
    branch above it."""
    repo = InMemory(head=where)
    built, refs = repo.commit, repo.tips
    refs["refs/heads/main"] = first = built("first")
    other = built("other-flow: built", first)
    refs["refs/heads/ticket/other-flow-0"] = beside = built("other-flow-0: built", other)
    refs["refs/heads/other-flow"] = built("other-flow: other-flow-0 merged", other, beside)
    above, base = ("whole-flow", built("whole-flow: built", first)) if nested else ("main", first)
    refs[f"refs/heads/{above}"] = base
    cut = tip = built("one-flow: built", base)
    for leaf in (leaf for leaf in tree if leaf.status != "open"):
        refs[f"refs/heads/ticket/{leaf.slug}"] = own = built(f"{leaf.slug}: built", cut)
        if leaf.merged:
            tip = built(f"one-flow: {leaf.slug} merged", tip, own)
    refs["refs/heads/one-flow"] = tip
    if up:
        refs[f"refs/heads/{above}"] = built(f"{above}: one-flow merged", base, tip)
    return repo


def grown(repo: Path, tickets: Path, tree: list[Leaf], parent: str, up: bool, nested: bool = False,
          where: str = "main") -> None:
    """The tree on the tracker and in git, in a repo whose tracker holds nothing yet."""
    for path, text in tree_texts(tickets, tree, parent, nested).items():
        path.write_text(text)
    tree_graph(tree, up, nested, where).write(repo)


def held_in_memory(tree: list[Leaf], parent: str, up: bool, nested: bool = False, where: str = "main") -> Project:
    """The tree in a project whose `agent/` is no repo of its own, so a ticket's round is its one branch."""
    lamp = Project(one_repo=True)
    lamp.texts = tree_texts(lamp.tickets, tree, parent, nested)
    lamp.code = lamp.agent = tree_graph(tree, up, nested, where)
    lamp.code.top = lamp.root
    return lamp


def accepted(tree: list[Leaf], up: bool, nested: bool = False, where: str = "main") -> dict[str, bool]:
    """`speculative-first#P2`'s rule, from The states: `done` is accepted exactly where the ticket's
    tip has reached the branch its accept merges into. A leaf's is the branch above the parent,
    which it reached once merged into the parent's branch and that branch merged up; the parent's
    is the branch above.
    The parent is done only once every child is, which its accept makes of each child `done` or
    merged into its branch; a child in `review` not merged is one the orchestrator has not passed,
    and it refuses the parent's accept while it stands.

    `done` is written where the accept merges into, never on the branch merged. Run on the parent's
    branch, that is no branch above it, except the one a parent that is itself a child names by
    its own parent's slug: there a leaf that has reached `whole-flow` is done."""
    whole = all(leaf.status == "done" or leaf.merged for leaf in tree)
    above_known = nested or where != "one-flow"
    return {
        "one-flow": up and whole and where != "one-flow",
        **{leaf.slug: leaf.merged and up and above_known for leaf in tree},
    }


def startable(tree: list[Leaf]) -> set[str]:
    """`speculative-first#P3`'s rule: a blocker holds unless it is `done`, or it is a sibling in
    `review` that is already merged into the parent's branch they share. Every
    leaf of the tree shares `one-flow`; `other-flow-0` shares no parent with any of them."""
    by_slug = {leaf.slug: leaf for leaf in tree}
    frees = lambda one: one.status == "done" or (one.status == "review" and one.merged)  # noqa: E731
    return {leaf.slug for leaf in tree
            if leaf.status == "open" and all(ref in by_slug and frees(by_slug[ref]) for ref in leaf.blocked_by)}


FIRST, MERGED, UNMERGED = (Leaf("one-flow-0", "review", True), Leaf("one-flow-1", "review", True),
                           Leaf("one-flow-2", "review", False))


TREES = dict(up=st.booleans(), nested=st.booleans(), where=st.sampled_from(["main", "one-flow"]))


@given(tree=leaves(("review",)), **TREES)
# merged leaves wait on the parent's branch going up
@example(tree=[FIRST, MERGED], up=False, nested=False, where="main")
# every child merged and the parent's branch gone up: the whole tree is done
@example(tree=[FIRST, MERGED], up=True, nested=False, where="main")
# a child in review and not merged refuses the parent's accept, and leaves its merged sibling's alone
@example(tree=[MERGED, UNMERGED], up=True, nested=False, where="main")
# on the parent's own branch the branch above is unknown: no leaf is done
@example(tree=[FIRST, MERGED], up=True, nested=False, where="one-flow")
# a parent under whole-flow names the branch above, so a leaf that reached it is done there
@example(tree=[FIRST, MERGED], up=True, nested=True, where="one-flow")
@settings(max_examples=200, deadline=None)
def test_p2_a_ticket_is_done_only_where_its_accept_merges_it(tree: list[Leaf], up: bool, nested: bool, where: str) -> None:
    """`speculative-first#P2`, over the rule every write of `done` is held to. Every ticket of the
    tree waits in review. The parent is a top-level ticket or a child of `whole-flow`, and the rule
    is read from main or from the parent's own branch, which is where the orchestrator writes a
    leaf's review."""
    for slug, there in accepted(tree, up, nested, where).items():
        said = held_in_memory(tree, "review", up, nested, where).set(slug, "status=done")
        assert (not said) is there, (slug, said)


@given(tree=leaves(("review",)), **TREES)
@example(tree=[FIRST, MERGED], up=False, nested=False, where="one-flow")
@example(tree=[FIRST, MERGED], up=True, nested=True, where="one-flow")
@settings(max_examples=200, deadline=None)
def test_p2_a_landing_on_the_parents_branch_leaves_every_child_in_review(tree: list[Leaf], up: bool, nested: bool, where: str) -> None:
    """`speculative-first#P2` for the landing, over the trees the refusal side is checked on. A leaf
    is landed from the branch it merges into, the parent's: there it waits in `review` for the
    parent's ruling, as `/mx:tracker`'s State has it, since no child is ruled alone. Merged into the
    parent's branch and seen from main, a leaf carries no merge of its own on main, so its landing
    there writes nothing."""
    lamp = held_in_memory(tree, "review", up, nested, where)
    for leaf in tree:
        assert lamp.land(leaf.slug).after.status == "review", leaf


@given(tree=leaves(("open", "claimed", "review", "done")))
# a done sibling frees the leaf it blocks
@example(tree=[Leaf("one-flow-0", "done", True), Leaf("one-flow-1", "open", False, ("one-flow-0",))])
@settings(max_examples=200, deadline=None)
def test_p3_a_leaf_builds_on_an_unruled_sibling_only_once_it_is_merged(tree: list[Leaf]) -> None:
    """`speculative-first#P3` over what the frontier holds back. The parent is being built, so it is
    claimed and off the frontier whatever its leaves say."""
    ready, _ = held_in_memory(tree, "claimed", up=False).frontier()
    assert {line.split()[0] for line in ready.splitlines()} == startable(tree), tree


@pytest.mark.starts_process
def test_p3_at_the_command_line_a_leaf_builds_on_a_sibling_merged_in_review(tickets: Path, repo: Path) -> None:
    tree = [Leaf("one-flow-0", "review", True), Leaf("one-flow-1", "review", False),
            Leaf("one-flow-2", "open", False, ("one-flow-0",)), Leaf("one-flow-3", "open", False, ("one-flow-1",))]
    grown(repo, tickets, tree, "claimed", up=False)
    said = run(repo, "frontier")
    assert said.code == 0, said.said
    ready, _, _ = said.out.partition("waiting\n")
    assert {line.split()[0] for line in ready.splitlines()} == {"one-flow-2"}, said.out


def test_a_round_is_read_off_a_detached_checkout_and_refused_on_a_branch_with_no_commit() -> None:
    """A round merges into what the checkout has out: at a commit, that commit holds what merged."""
    lamp = held_in_memory([FIRST], "review", up=True)
    lamp.code.head = lamp.code.tips["refs/heads/main"]
    (built,) = lamp.land("one-flow-0", dry_run=True).branches
    assert (built.merged, built.bases) == (True, ("HEAD",))
    lamp.code.head = "unborn"
    assert f"the branch {lamp.root} has out has no commit yet" in refused(lamp.land, "one-flow-0")


@pytest.mark.starts_process
def test_a_tracker_beside_code_that_is_in_no_git_repo_lists_its_frontier(tmp_path: Path) -> None:
    tickets = initialised(tmp_path / "agent") / "tickets"
    tickets.mkdir()
    ticket(tickets, "one-flow", status="claimed")
    ticket(tickets, "one-flow-0", status="review", parent="one-flow")
    ticket(tickets, "one-flow-1", parent="one-flow", **{"blocked-by": "[one-flow-0]"})
    ticket(tickets, "one-flow-2", status="done", parent="one-flow")
    said = run(tmp_path, "frontier")
    assert said.code == 0 and "one-flow-1" in said.out.partition("waiting\n")[2], said.said
    said = run(tmp_path, "set", "one-flow-0", "status=done")
    assert said.code == 1 and f"{tmp_path} is in no git checkout" in said.err, said.said
    assert run(tmp_path, "retire", "--dry-run").code == 0


def test_a_finished_tree_a_live_ticket_cites_stays_until_the_citing_one_finishes_too(lamp: Project) -> None:
    lamp.ticket("one-flow", "## Properties\n\n- P1 A ticket is read whole or refused.\n", status="done")
    lamp.ticket("csv-import", status="done")
    path = lamp.ticket("map-columns", "## Acceptance criteria\n\n- [ ] `one-flow#P1` holds.\n", status="review", **{"needs-user": "true"})
    cited = lamp.line_of(path, "one-flow#P1")
    assert lamp.retire() == ({"csv-import": ["csv-import"]}, {"one-flow": f"cited at {path}:{cited}: one-flow#P1"})
    assert lamp.set("map-columns", "status=done") == ""  # on the ruling, with no branch to merge
    assert lamp.retire() == ({"one-flow": ["one-flow"], "map-columns": ["map-columns"]}, {}), "the citing tree and the one it cites leave together"


def test_a_tree_that_landed_unseen_stays_until_the_user_has_looked(lamp: Project) -> None:
    lamp.ticket("one-flow", status="done", **{"unseen": "true"})
    lamp.ticket("map-columns", parent="one-flow", status="done", **{"unseen": "true"})
    trees, held = lamp.retire()
    assert trees == {} and "the user has not looked at one-flow, map-columns" in held["one-flow"]
    assert lamp.set("one-flow", "unseen=") == lamp.set("map-columns", "unseen=") == ""
    assert lamp.retire() == ({"one-flow": ["one-flow", "map-columns"]}, {})


def test_a_done_subtree_leaves_an_open_umbrella_and_a_tree_with_a_ticket_not_done_stays(lamp: Project) -> None:
    """A done child of an umbrella still open leaves on its own, the subtree under it with it; so
    does a done child of a done parent whose other child is still live work, which keeps that
    parent and that child."""
    lamp.ticket("one-flow", status="claimed")
    lamp.ticket("map-columns", parent="one-flow", status="done")
    lamp.ticket("parse-rows", parent="map-columns", status="done")
    lamp.ticket("csv-import", status="done")
    lamp.ticket("saved-views", parent="csv-import", status="review")
    lamp.ticket("export-rows", parent="csv-import", status="done")
    assert lamp.retire() == ({"export-rows": ["export-rows"], "map-columns": ["map-columns", "parse-rows"]},
                             {"csv-import": "saved-views not done"})


def test_a_retired_ticket_under_a_retired_parent_is_read_whole_from_history(lamp: Project) -> None:
    lamp.ticket("one-flow", status="claimed")
    lamp.ticket("map-columns", parent="one-flow", status="done")
    lamp.ticket("parse-rows", parent="map-columns", status="done")
    lamp.committed()
    lamp.retire()
    assert lamp.data("parse-rows")["parent"] == "map-columns"


def test_a_done_child_stays_under_a_parent_that_closes_out(lamp: Project) -> None:
    """A close-out review reads every other child of the parent it reviews, and the record that it
    ran is the review ticket itself, done or not; a parent with a branch of its own is being built,
    and its close-out is yet to be filed."""
    lamp.ticket("one-flow", status="claimed")
    lamp.ticket("map-columns", parent="one-flow", status="done")
    lamp.ticket("review-one-flow", parent="one-flow", status="done", **{"close-out": "true"})
    lamp.ticket("csv-import", status="claimed")
    lamp.ticket("saved-views", parent="csv-import", status="done")
    built(lamp.code, "csv-import", "main", "the import")
    reads = "one-flow closes out with review-one-flow, which reads every child"
    assert lamp.retire() == ({}, {"map-columns": reads, "review-one-flow": reads,
                                  "saved-views": "csv-import is being built on its branch csv-import, and its close-out reads every child"})


def test_an_edge_reads_a_ticket_the_other_machine_filed_and_retired_before_a_sync_merged_it_in(lamp: Project) -> None:
    """Neither side of that merge holds the file, so the side this checkout was on tells nothing of it."""
    lamp.committed()
    lamp.agent.tips["refs/heads/laptop"] = lamp.agent.tips["refs/heads/main"]
    path = lamp.ticket("map-columns", status="done")
    commit(lamp.agent, "file map-columns", {"tickets/map-columns.md": lamp.texts.pop(path)}, "laptop")
    commit(lamp.agent, "retire map-columns", {"tickets/map-columns.md": None}, "laptop")
    lamp.ticket("one-flow")
    lamp.committed("this machine's own")
    merged(lamp.agent, "laptop")
    assert lamp.check(lamp.ticket("export-rows", **{"blocked-by": "[map-columns]"})) == ""


def test_an_edge_reads_a_retired_ticket_only_where_it_was_done_and_only_as_a_blocker(lamp: Project) -> None:
    """A ticket deleted by hand while still open is no retired one, and a parent or a citation never
    names a retired ticket, since retire takes a ticket's tree and every citing tree with it."""
    lamp.ticket("map-columns", status="done")
    lamp.ticket("parse-rows", status="open")
    lamp.committed()
    lamp.texts.clear()
    lamp.committed("gone")
    said = lamp.check(lamp.ticket("export-rows", **{"blocked-by": "[map-columns, parse-rows]"}),
                      lamp.ticket("csv-import", **{"blocked-by": "[map-columns]"}), lamp.ticket("saved-views", parent="map-columns"))
    assert "`blocked-by: parse-rows` names no ticket" in said
    assert "`blocked-by: map-columns` names no ticket" not in said
    assert "`parent: map-columns` names no ticket" in said


@pytest.mark.starts_process
def test_a_finished_tree_never_committed_leaves_with_no_commit(tickets: Path, repo: Path) -> None:
    """Its files are in no commit, so their removal is none either, and whatever else is staged stays staged."""
    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    ticket(tickets, "map-columns", status="done")
    (repo / "staged.txt").write_text("someone else's\n")
    git(repo, "add", "staged.txt")
    said = run(repo, "retire")
    assert said.code == 0 and "retired map-columns, 1 ticket in all" in said.out, said.said
    assert not (tickets / "map-columns.md").exists()
    assert git(repo, "log", "--format=%s").split("\n")[0] == "the tickets"
    assert git(repo, "diff", "--cached", "--name-only").split() == ["staged.txt"]
    ticket(tickets, "csv-import", status="done", unseen="true")
    said = run(repo, "retire")
    assert said.code == 0 and "csv-import stays: the user has not looked at csv-import" in said.out, said.said
    assert said.out.endswith("no finished tree to retire\n") and (tickets / "csv-import.md").exists()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_retire_removes_a_tracked_file_of_any_name_by_git(tickets: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Git keeps a tracked file, so it goes in the commit and none is taken for an untracked one, which
    is moved to ~/logs, or deleted where a tracked source of its name redraws it."""
    monkeypatch.setenv("HOME", str(repo / "home"))
    ticket(tickets, "one-flow", status="done")
    show = repo / "agent" / "show" / "one-flow"
    show.mkdir(parents=True)
    for name in ("größe.svg", "größe.mmd", "two words.txt"):
        (show / name).write_text(name)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    said = run(repo, "retire")
    assert said.code == 0 and not show.exists() and not (repo / "home").exists(), said.said
    assert git(repo, "status", "--porcelain") == "", "every removal is in the commit"
    assert git(repo, "show", "HEAD~1:agent/show/one-flow/größe.svg") == "größe.svg"


def test_a_retire_is_refused_while_an_operation_is_underway(lamp: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    lamp.ticket("one-flow", status="done")
    monkeypatch.setattr(tr, "writing", lambda: lamp.tracker)
    monkeypatch.setattr(in_step, "underway_in", {lamp.tracker.top: "a merge"}.get)
    monkeypatch.setattr(tr, "git", None)  # nothing is asked of git after it
    assert refused(tr.retire) == f"a merge is underway in {lamp.tracker.top}; nothing was retired, so retire once it is over"


@pytest.mark.parametrize("held", [3, 10_000], ids=["ends", "goes on"])
def test_a_write_waits_for_the_one_before_it_says_so_once_and_gives_up_in_the_end(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, held: float) -> None:
    clock, other = [0.0], (tmp_path / "tracker.lock").open("w")
    fcntl.flock(other, fcntl.LOCK_EX)

    def sleep(seconds: float) -> None:
        clock[0] += seconds
        if clock[0] >= held:
            other.close()
    monkeypatch.setattr(tr, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr(tr, "tried", lambda *_: subprocess.CompletedProcess([], 0, f"{tmp_path}\n", ""))
    monkeypatch.setattr(tr, "TURNS", {})
    if held < tr.WAITED:
        tr.take_turn(Path("/lamp"))
        with (tmp_path / "tracker.lock").open("w") as third:
            with pytest.raises(BlockingIOError):
                fcntl.flock(third, fcntl.LOCK_EX | fcntl.LOCK_NB)
            tr.end_turns()
            fcntl.flock(third, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        assert refused(tr.take_turn, Path("/lamp")) == "another tracker command has been writing in /lamp for 120 s"
        assert clock[0] == pytest.approx(120, abs=0.2) and not tr.TURNS
        other.close()
    assert capsys.readouterr().err.count("waiting for another tracker command's write in /lamp") == 1


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_retire_during_a_merge_takes_nothing_out(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="done")

    def commit(said: str) -> None:
        (repo / "notes.txt").write_text(said)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", said)
    commit("the tickets")
    git(repo, "switch", "-q", "-c", "other")
    commit("theirs")
    git(repo, "switch", "-q", "-")
    commit("ours")
    subprocess.run(["git", "merge", "-q", "other"], cwd=repo, capture_output=True)
    said = run(repo, "retire")
    assert said.code == 1 and "a merge is underway" in said.err, said.said
    assert git(repo, "status", "--porcelain").split() == ["UU", "notes.txt"]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_two_answers_recorded_at_once_are_both_kept(tickets: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second command starts while the first stands between its read and its write, and is given the
    time to finish there, which it uses only where nothing keeps it out."""
    path = ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Which way?** Its detail.\n- [D2] **And then?** Its detail.\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    second, save = [], tr.save

    def meanwhile(*given: object) -> None:
        second.append(subprocess.Popen([sys.executable, tr.__file__, "rule", "one-flow", "D2", "The second."], cwd=repo, stderr=subprocess.PIPE, text=True))
        for line in second[0].stderr:
            if "waiting for another tracker command" in line or "git commit" in line:
                break
        save(*given)
    monkeypatch.setattr(tr, "save", meanwhile)
    said = run(repo, "rule", "one-flow", "D1", "The first.")
    second[0].communicate(timeout=120)
    assert (said.code, second[0].returncode) == (0, 0), said.said
    assert [one.answer for one in tr.read(path, path.read_text()).questions] == ["The first.", "The second."]
    assert git(repo, "status", "--porcelain") == ""


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_ruling_that_meets_a_plain_commit_lands_after_it(tickets: Path, repo: Path, tmp_path: Path) -> None:
    """The plain commit holds git's index lock while its editor is open, which is until the ruling says it waits."""
    path = ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Which way?** Its detail.\n")
    (repo / "notes.txt").write_text("before")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    (repo / "notes.txt").write_text("after")
    opened, close = tmp_path / "opened", tmp_path / "close"
    os.mkfifo(opened)
    os.mkfifo(close)
    editor = f"sh -c 'echo > {opened}; read _ < {close}; echo plain > \"$1\"' editor"
    plain = subprocess.Popen(["git", "-C", str(repo), "commit", "-q", "--", "notes.txt"], env={**os.environ, "GIT_EDITOR": editor})
    opened.read_text()
    ruling = subprocess.Popen([sys.executable, tr.__file__, "rule", "one-flow", "D1", "This way."], cwd=repo, stderr=subprocess.PIPE, text=True)
    said = []
    for line in ruling.stderr:
        said.append(line)
        if "waiting for another git" in line:
            break
    close.write_text("\n")
    said.append(ruling.communicate(timeout=60)[1])
    assert (plain.wait(60), ruling.returncode) == (0, 0), said
    assert git(repo, "log", "-2", "--format=%s").splitlines() == ["one-flow: D1 ruled", "plain"]
    assert git(repo, "status", "--porcelain") == "" and "This way." in path.read_text()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_lock_a_killed_git_left_is_named_with_the_command_that_commits_the_ruling(tickets: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tr, "LOCK_WAIT", 0)
    ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Which way?** Its detail.\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    lock = repo / ".git" / "index.lock"
    lock.touch()
    said = run(repo, "rule", "one-flow", "D1", "This way.")
    assert said.code == 1 and f"{lock} was in the way" in said.err and "remove it" in said.err, said.said
    lock.unlink()
    subprocess.run(said.err.rpartition("run: ")[2], shell=True, check=True)
    assert git(repo, "log", "-1", "--format=%s") == "one-flow: D1 ruled\n" and git(repo, "status", "--porcelain") == ""


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("command", [("rule", "one-flow", "D1", "This way."), ("retire",)], ids=["a ruling", "a retire"])
def test_a_change_another_commit_took_in_has_landed(tickets: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, command: tuple[str, ...]) -> None:
    """A `git commit -a` just before the command's own commit leaves that nothing to commit."""
    ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Which way?** Its detail.\n", status="review")
    ticket(tickets, "map-columns", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    step = tr.run

    def meanwhile(cwd: Path, *args: str, **how: bool) -> None:
        if args[1] == "commit":
            git(repo, "commit", "-q", "-a", "-m", "plain")
        step(cwd, *args, **how)
    monkeypatch.setattr(tr, "run", meanwhile)
    said = run(repo, *command)
    assert said.code == 0 and f"another commit in {repo} took in agent/tickets/" in said.err, said.said
    assert git(repo, "status", "--porcelain") == "" and git(repo, "log", "-1", "--format=%s") == "plain\n"


ADD, COMMIT = "git -C /lamp/agent add -- tickets/one-flow.md", "git -C /lamp/agent commit -q -m 'one-flow: D1 ruled' -- tickets/one-flow.md"


@pytest.mark.parametrize("left, underway, by_hand", [
    ("", None, ""),
    (" M tickets/one-flow.md\n", None, f"{ADD} && {COMMIT}"),
    (" M tickets/one-flow.md\n", "a merge", ADD),
], ids=["another commit took it in", "uncommitted", "uncommitted during a merge, when git commits no path alone"])
def test_a_commit_that_fails_is_refused_with_what_is_left_to_run_while_anything_is(
        monkeypatch: pytest.MonkeyPatch, left: str, underway: str | None, by_hand: str) -> None:
    def run(*args: object, **how: bool) -> None:
        raise tr.Refused(["git add failed"])
    monkeypatch.setattr(tr, "git", lambda *args: left)
    monkeypatch.setattr(tr, "run", run)
    monkeypatch.setattr(in_step, "underway_in", lambda top: underway)
    said = refused(tr.commit_alone, Path("/lamp/agent"), ["-m", "one-flow: D1 ruled"], ["tickets/one-flow.md"], ["tickets/one-flow.md"])
    assert said.rpartition("run: ")[2] == by_hand and said.startswith("git add failed" if by_hand else "")


# What git 2.56.1 says where another git is in the way of a commit.
INDEX_HELD = """fatal: Unable to create '/lamp/agent/.git/index.lock': File exists.

Another git process seems to be running in this repository, or the lock file may be stale
"""
REF_HELD = INDEX_HELD.replace("fatal: ", "fatal: cannot lock ref 'HEAD': ").replace("index.lock", "refs/heads/main.lock")
OVERTAKEN = "fatal: cannot lock ref 'HEAD': is at a4e8cb388c40 but expected cdce090e4f0c\n"


def test_a_command_a_lock_kept_out_names_the_file_to_remove(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tr, "past_locks", lambda attempt: subprocess.CompletedProcess([], 128, "", INDEX_HELD))
    assert refused(tr.run, Path("/lamp/agent"), "git", "add", "--", "tickets/one-flow.md") == (
        "git add -- tickets/one-flow.md failed: /lamp/agent/.git/index.lock was in the way for 10 s. "
        "If no git is running in /lamp/agent, a killed git left that file: remove it.")


@pytest.mark.parametrize("answers, ends, waited", [
    ([INDEX_HELD, REF_HELD, OVERTAKEN, ""], 0, range(0, 10)),
    (["one-flow.md:3: no reader can read this\n"], 1, range(0, 1)),
    ([INDEX_HELD] * 999, 1, range(10, 12)),
], ids=["another git ends", "a refusal of its own", "a lock left behind"])
def test_a_git_command_waits_ten_seconds_for_another_git_and_for_nothing_else(
        answers: list[str], ends: int, waited: range, capsys: pytest.CaptureFixture[str]) -> None:
    now, left = [0.0], iter(answers)

    def attempt() -> subprocess.CompletedProcess:
        said = next(left)
        return subprocess.CompletedProcess([], 1 if said else 0, "", said)

    def pause(seconds: float) -> None:
        now[0] += seconds
    done = tr.past_locks(attempt, lambda: now[0], pause)
    assert done.returncode == ends and int(now[0]) in waited
    assert capsys.readouterr().err.count("waiting for another git, which holds /lamp/agent/.git/index.lock") == (INDEX_HELD in answers)


def test_a_new_ticket_cannot_take_a_retired_ones_slug(lamp: Project) -> None:
    """An edge onto the retired ticket would wait on the new one."""
    lamp.ticket("map-columns", status="done")
    lamp.committed()
    lamp.retire()
    assert "retired ticket's slug" in refused(tr.refuse_slug, "map-columns", lamp.tracker)
    assert lamp.get("map-columns", "status") == "done", "a retired ticket is read from the commit before its removal"
    assert "parse-rows" in refused(lamp.tracker.found, "parse-rows")
    assert "no ticket ../../notes at" in refused(lamp.tracker.found, "../../notes"), "no slug, so no path outside the agent repo is asked of it"


def test_a_retire_names_up_to_three_trees_in_its_subject_and_counts_more() -> None:
    assert tr.retire_message(["csv-import", "map-columns", "one-flow"]) == ["-m", "retire csv-import, map-columns, one-flow: finished"]
    assert tr.retire_message(["csv-import", "map-columns", "one-flow", "saved-views"]) == [
        "-m", "retire 4 finished trees", "-m", "csv-import\nmap-columns\none-flow\nsaved-views"]


@pytest.mark.starts_process
def test_dropping_takes_a_ticket_nothing_shipped_out_and_leaves_no_edge_onto_it(tickets: Path, repo: Path) -> None:
    """The reject ruling: the file goes, git history keeps it and the reason the commit gives, and
    the tickets that stay are left with no reference that names no ticket."""
    ticket(tickets, "pick-a-date-library", status="review")
    staying = ticket(tickets, "map-columns", **{"blocked-by": "[pick-a-date-library, one-flow]"})
    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")

    said = run(repo, "drop", "pick-a-date-library", "--message", "drop pick-a-date-library: the stdlib covers it")
    assert said.code == 0, said.said
    assert said.out.splitlines() == [
        "+ git rm -q agent/tickets/pick-a-date-library.md",
        "+ drop pick-a-date-library from map-columns's blocked-by",
        "dropped pick-a-date-library",
    ], said.out
    assert not (tickets / "pick-a-date-library.md").exists()
    assert git(repo, "show", "HEAD~1:agent/tickets/pick-a-date-library.md"), "git history keeps the file"
    assert git(repo, "log", "-1", "--format=%s") == "drop pick-a-date-library: the stdlib covers it\n", "and the reason"
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == [
        "agent/tickets/map-columns.md", "agent/tickets/pick-a-date-library.md"], "the drop and the edge, in one commit"
    assert not git(repo, "status", "--porcelain"), "and nothing left uncommitted"
    assert "blocked-by: [one-flow]" in staying.read_text(), "the edge onto it goes, the others stay"


def test_a_ticket_dropped_leaves_every_ticket_that_waited_on_it_readable(lamp: Project) -> None:
    lamp.ticket("pick-a-date-library")
    lamp.ticket("map-columns", **{"blocked-by": "[pick-a-date-library]"})
    lamp.ticket("one-flow")
    (unblocked,) = tr.dropped(lamp.tracker.ticket("pick-a-date-library"), lamp.tracker)
    assert (unblocked.slug, unblocked.meta.get("blocked-by")) == ("map-columns", None)


def test_dropping_a_done_ticket_is_refused_as_retirings(lamp: Project) -> None:
    lamp.ticket("one-flow", status="done")
    assert "`tracker retire` takes it out" in refused(tr.dropped, lamp.tracker.ticket("one-flow"), lamp.tracker)


def test_dropping_is_refused_while_a_ticket_that_stays_names_it(lamp: Project) -> None:
    lamp.ticket("one-flow", "## Properties\n\n- P1 A ticket is read whole or refused.\n")
    child = lamp.ticket("map-columns", parent="one-flow")
    assert "map-columns names one-flow as its parent ticket" in refused(tr.dropped, lamp.tracker.ticket("one-flow"), lamp.tracker)
    del lamp.texts[child]
    citing = lamp.ticket("saved-views", "## Acceptance criteria\n\n- [ ] `one-flow#P1` holds.\n")
    said = refused(tr.dropped, lamp.tracker.ticket("one-flow"), lamp.tracker)
    assert f"{citing}:{lamp.line_of(citing, 'one-flow#P1')}: one-flow#P1" in said


@pytest.mark.starts_process
def test_dropping_a_ticket_with_changes_no_commit_holds_is_refused(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    path.write_text(path.read_text() + "\nA line nothing has committed.\n")
    said = run(repo, "drop", "one-flow")
    assert said.code == 1 and "git history is what keeps a file that leaves" in said.err
    assert path.exists()


@pytest.mark.starts_process
def test_retiring_a_file_with_changes_no_commit_holds_is_refused_before_anything_moves(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    path.write_text(path.read_text() + "\nA line nothing has committed.\n")
    said = run(repo, "retire")
    assert said.code == 1 and "git history is what keeps a file that leaves" in said.err
    assert path.exists()


@pytest.mark.starts_process
def test_a_write_in_a_project_that_is_no_git_checkout_is_refused_by_name(tmp_path: Path) -> None:
    """Every write is committed, so a project before its `git init` has nowhere to commit one; typed
    from a directory under the project, as an agent types it."""
    tickets = tmp_path / "lamp" / "agent" / "tickets"
    tickets.mkdir(parents=True)
    (deeper := tmp_path / "lamp" / "agent" / "show").mkdir()
    said = run(deeper, "new", "one-flow", "--priority", "2", "--size", "S")
    assert said.code == 1 and str(tickets) in said.err and "git" in said.err, said.said


@pytest.mark.starts_process
def test_installing_the_hooks_outside_a_git_checkout_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    """There is no repository for the hooks to go into, and the directory typed in is not one."""
    said = run(tmp_path, "hook")
    assert said.code == 1 and "git" in said.err and said.out == "", said.said
    assert list(tmp_path.iterdir()) == []


@pytest.mark.starts_process
def test_a_sync_outside_a_git_checkout_is_refused_by_name(tmp_path: Path) -> None:
    said = run(tmp_path, "sync", "--here")
    assert (said.code, said.out) == (1, "") and f"{tmp_path} is in no git checkout" in said.err, said.said


def test_a_section_keeps_the_code_the_ticket_fenced_in_it(lamp: Project) -> None:
    """A fence holds a shape the ticket quotes, which is not one of the ticket's own bullets and is
    still the ticket's own words."""
    lamp.ticket("one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n## Comments\n\n"
                                "```markdown\n- [D1] **A shape it quotes** rather than asks.\n```\n")
    read = lamp.data("one-flow")
    assert [q["tag"] for q in read["questions"]] == ["D1"], "the fenced item is quoted, not asked"
    assert "- [D1] **A shape it quotes** rather than asks." in read["sections"][-1]["text"]


def test_a_citation_the_writer_wrapped_cites_what_it_cited_unwrapped(lamp: Project) -> None:
    """The bullet is the unit a citation is read off, so the column an editor wrapped at cannot
    change which properties a criterion names."""
    lamp.ticket("one-flow", "## Properties\n\n- P1 One.\n- P2 Two.\n- P3 Three.\n")
    for written in ("- [ ] `one-flow#P1`, `one-flow#P2` and `one-flow#P3` hold.\n",
                    "- [ ] `one-flow#P1`, `one-flow#P2` and\n  `one-flow#P3` hold.\n"):
        lamp.ticket("map-columns", f"## Acceptance criteria\n\n{written}")
        assert lamp.check("map-columns") == "", written
        assert lamp.data("map-columns")["criteria"][0]["cites"] == ["one-flow#P1", "one-flow#P2", "one-flow#P3"], written


def test_a_citation_without_its_slug_is_refused_even_after_one_with_it(lamp: Project) -> None:
    """A property has one citation form, `<slug>#P<n>`: a bare `#P2` does not borrow the slug cited
    before it on the line."""
    lamp.ticket("one-flow", "## Properties\n\n- P1 One.\n- P2 Two.\n")
    path = lamp.ticket("map-columns", "## Acceptance criteria\n\n- [ ] `one-flow#P1` and `#P2` hold.\n")
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, '#P2')}: `#P2` names no ticket" in said, said


def test_a_question_no_reader_looks_for_is_refused_rather_than_dropped(lamp: Project) -> None:
    """A whole question list indented by two spaces: every reader of a question looks for it at the
    start of a line, so nothing would see these."""
    path = lamp.ticket("one-flow", "## Questions\n\n  - [D1] **Ask?** Its detail.\n")
    said = lamp.check(path)
    assert f"{path}:{lamp.line_of(path, 'Ask?')}: this question is indented" in said, said


def test_two_files_that_claim_one_slug_are_refused_by_name(lamp: Project) -> None:
    """What the flat layout has no room for, and what the conversion of a two-feature tracker walks
    into: two `spec.md` staged in one commit."""
    said = lamp.check(lamp.ticket("csv-import/spec"), lamp.ticket("saved-views/spec"), lamp.ticket("one-flow"))
    assert said.count("two files claim the slug spec") == 2, said
    assert "one-flow.md" not in said, "a ticket of its own slug is no party to the claim"
    assert said.count("a spec is dropped") == 2, "and each is refused as the top-level ticket it becomes"


@pytest.mark.starts_process
def test_a_commit_in_a_repo_with_no_tracker_is_refused_nothing(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main", ".")
    assert run(tmp_path, "check") == Run(0, "", "")


def test_a_list_field_written_as_one_value_is_refused_once(lamp: Project) -> None:
    """A bare scalar is a string, and walking it would refuse the line once per character."""
    path = lamp.ticket("one-flow", diff="4f2a91c..8b3ce07")
    assert lamp.check(path).splitlines() == [
        f"{path}:5: `diff: 4f2a91c..8b3ce07` is one value; `diff` is a list, written `diff: [4f2a91c..8b3ce07]`", "1 file refused"]


def test_a_write_is_not_refused_over_breakage_it_did_not_make(lamp: Project) -> None:
    """A write moves the lines under it, and the refusals the file already carried move with them."""
    lamp.ticket("one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n## Comments\n\n- A1 no anchor here.\n")
    assert lamp.check("one-flow") != "", "the file already says something no reader can read"
    assert lamp.set("one-flow", "diff+=4f2a91c..8b3ce07") == "", "which is not this write's doing"
    assert lamp.rule("one-flow", "D1", "keep it") == ""
    assert "diff: [4f2a91c..8b3ce07]" in lamp.text("one-flow") and "Ruled " in lamp.text("one-flow")


@pytest.mark.starts_process
def test_the_tracker_is_found_from_wherever_the_command_is_typed(tickets: Path, repo: Path) -> None:
    """An agent types this in the directory it is working in, which is rarely the repo's root."""
    ticket(tickets, "one-flow", status="claimed")
    deeper = repo / "agent" / "show" / "one-flow"
    deeper.mkdir(parents=True)
    assert run(deeper, "get", "one-flow", "status").out == "claimed\n"


@pytest.mark.starts_process
def test_the_tracker_is_the_agent_repos_main_checkout_wherever_the_command_runs(split: Path) -> None:
    """A worker holds both repos on `ticket/<slug>` branches, the agent repo's worktree inside the
    code repo's, and writes a ticket file on neither: every read and write is the main checkout's
    copy, which is the one a ticket change is committed in."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "a ticket")
    worktree = split.parent / "lamp-one-flow"
    git(split, "worktree", "add", "-q", str(worktree), "-b", "ticket/one-flow")
    git(split / "agent", "worktree", "add", "-q", str(worktree / "agent"), "-b", "ticket/one-flow")
    theirs = worktree / "agent" / "tickets" / "one-flow.md"
    theirs.write_text(theirs.read_text().replace("status: open", "status: claimed"))

    assert run(worktree, "root").out.strip() == str(tickets)
    assert run(worktree, "get", "one-flow", "status").out == "open\n", "the main checkout's copy"
    (worktree / "agent" / "show").mkdir(parents=True)
    for inside in (worktree / "agent" / "show", split / "agent"):
        assert run(inside, "root").out.strip() == str(tickets), "from inside the agent repo too"


@pytest.mark.starts_process
def test_a_ticket_branch_is_refused_the_ticket_file_it_staged(split: Path) -> None:
    """`ticket-file-contract#P7` where the commit hook runs it: a worker's copy of the agent repo is
    on a ticket branch, and a ticket file written there would be a second copy of one."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "a ticket")
    worktree = split.parent / "lamp-one-flow"
    git(split, "worktree", "add", "-q", str(worktree), "-b", "ticket/one-flow")
    git(split / "agent", "worktree", "add", "-q", str(worktree / "agent"), "-b", "ticket/one-flow")

    theirs = worktree / "agent" / "tickets" / "one-flow.md"
    theirs.write_text(theirs.read_text().replace("status: open", "status: review"))
    git(worktree / "agent", "add", "agent/tickets/one-flow.md".removeprefix("agent/"))
    said = run(worktree / "agent", "check")
    assert said.code == 1 and "is a ticket branch" in said.err, said.said

    (worktree / "agent" / "show").mkdir(parents=True, exist_ok=True)
    (worktree / "agent" / "show" / "report.md").write_text("## Comments\n\nit lands.\n")
    git(worktree / "agent", "reset", "-q")
    git(worktree / "agent", "add", "show")
    assert run(worktree / "agent", "check") == Run(0, "", ""), "what a worker does commit there"


@pytest.mark.starts_process
def test_a_worker_is_refused_a_write_from_the_worktree_it_holds(split: Path) -> None:
    """`ticket-file-contract#P7` on a local host, where a worker's worktrees are linked worktrees of
    the user's own repos and this command is on its PATH: every read answers with the main
    checkout's copy, so an unrefused write would land there, on no branch of the round and under
    whatever the next ticket commit carries."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow")
    worktree = split.parent / "lamp-one-flow"
    git(split, "worktree", "add", "-q", str(worktree), "-b", "ticket/one-flow")
    git(split / "agent", "worktree", "add", "-q", str(worktree / "agent"), "-b", "ticket/one-flow")
    (deeper := worktree / "agent" / "show" / "one-flow").mkdir(parents=True)
    live = (tickets / "one-flow.md").read_text()

    a_write = ("set", "one-flow", "status=claimed")
    writes = [
        a_write,
        ("new", "another-flow", "--priority", "2", "--size", "M"),
        ("rule", "one-flow", "D1", "keep it"),
        ("import", "one-flow"),
        ("land", "one-flow"),
        ("accept", "one-flow"),
        ("drop", "one-flow"),
        ("retire",),
    ]
    for at, write in [*((worktree, write) for write in writes), (worktree / "agent", a_write), (deeper, a_write)]:
        said = run(at, *write)
        assert said.code == 1 and "ticket/one-flow is the branch" in said.err, (at, write, said.said)
    assert (tickets / "one-flow.md").read_text() == live, "the live tracker untouched"
    assert not (tickets / "another-flow.md").exists()
    assert run(worktree, "get", "one-flow", "status").out == "open\n", "reading it is still the worker's"


@pytest.mark.starts_process
def test_the_commit_hook_answers_for_the_repo_the_commit_is_made_in(split: Path) -> None:
    """A commit is made of one repo's staged files: the hook in the code repo answers for nothing
    under `agent/`, which is the agent repo's to check, and the agent repo's own refuses there."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow", status="nonsense")
    git(split / "agent", "add", "-A")
    (split / "src.txt").write_text("the lamp, rewired\n")
    git(split, "add", "-A")

    assert run(split, "check") == Run(0, "", ""), "the code repo's commit carries no ticket file"
    said = run(split / "agent", "check")
    assert said.code == 1 and "is no ticket status" in said.out, said.said


@pytest.mark.starts_process
def test_one_repo_seen_from_a_worktree_is_still_one_repo(tickets: Path, repo: Path, tmp_path: Path) -> None:
    """A project whose `agent/` is not a repo of its own yet has one repo, whatever path it is read
    from: dispatch runs in the worktree a parent ticket is built in, and the merge `done` follows is
    the one there."""
    ticket(tickets, "one-flow", status="review")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a ticket")
    worktree = tmp_path.parent / "beside"
    git(repo, "worktree", "add", "-q", str(worktree), "-b", "lamp-ui")
    git(worktree, "checkout", "-q", "-b", "ticket/one-flow")
    (worktree / "src.txt").write_text("lit\n")
    git(worktree, "add", "-A")
    git(worktree, "commit", "-q", "-m", "the work")
    git(worktree, "checkout", "-q", "lamp-ui")
    git(worktree, "merge", "-q", "--no-ff", "-m", "one-flow: landed", "ticket/one-flow")

    said = run(worktree, "set", "one-flow", "status=done")
    assert said.code == 0, said.said
    assert run(repo, "get", "one-flow", "status").out == "done\n"


def test_a_sibling_built_in_the_agent_repo_alone_frees_nothing_until_it_merges_there(lamp: Project) -> None:
    """A research child builds in the agent repo only, so its code branch never moves off the
    parent's branch and reads as merged into it; `speculative-first#P3` still holds its dependent
    until the agent side has merged, and the parent's accept waits for it the same way."""
    lamp.ticket("one-flow", status="review")
    lamp.ticket("ask-around", status="review", parent="one-flow")
    lamp.ticket("map-columns", parent="one-flow", **{"blocked-by": "[ask-around]"})
    refs = lamp.code.tips
    refs["refs/heads/one-flow"] = refs["refs/heads/ticket/ask-around"] = refs["refs/heads/main"]
    built(lamp.agent, "ticket/ask-around", "main", "the research")

    ready, waiting = lamp.frontier()
    assert "map-columns" not in ready and "on ask-around (review)" in waiting
    assert "ask-around, map-columns neither done" in lamp.set("one-flow", "status=done")
    merged(lamp.agent, "ticket/ask-around")
    assert "map-columns" in lamp.frontier()[0]
    assert "one-flow review → done: map-columns neither done" in lamp.set("one-flow", "status=done")


def test_done_follows_the_ticket_branch_of_both_repos(lamp: Project) -> None:
    """A round lands in two repos, and `done` is the accept of the whole of it."""
    lamp.ticket("one-flow", status="review")
    for repo, what in ((lamp.code, "the build"), (lamp.agent, "the report")):
        built(repo, "ticket/one-flow", "main", what)
    for repo in (lamp.code, lamp.agent):
        assert f"is not merged into main in {repo.top};" in lamp.set("one-flow", "status=done")
        merged(repo, "ticket/one-flow")
    assert lamp.set("one-flow", "status=done") == ""


def test_retiring_takes_what_the_ticket_owns_in_the_agent_repo(lamp: Project) -> None:
    """A ticket writes its links from the code repo's root, `agent/research/...`: the notes it links and
    its show directory leave with it, but for a note a ticket that stays links too."""
    own = lamp.ticket("one-flow", "Its detail is in `agent/research/one-flow.md`, beside `agent/research/rows.md`.", status="done")
    lamp.ticket("csv-import", "It reads `agent/research/rows.md` too.")
    note, both, show, other = (lamp.root / "agent" / name for name in (
        "research/one-flow.md", "research/rows.md", "show/one-flow/out/walkthrough", "show/csv-import/walkthrough"))
    assert taken(lamp, {note, both, show, other})[0] == {own, note, show}


def taken(lamp: Project, files: set[Path], notes: dict[Path, str] = {}) -> tuple[set[Path], dict[str, str]]:
    """What retiring `one-flow` takes of `files`, and its directories with what else uses each."""
    return tr.owned([lamp.tracker.ticket("one-flow")], lamp.tracker, files, notes)


CITES = "Its page is `agent/show/triage/2026-12-11.md`, its replay `agent/prototypes/a-month/ANSWER.md`, its script `agent/prototypes/dashes.py`."


def beside(lamp: Project, *names: str) -> set[Path]:
    return {lamp.root / "agent" / name for name in names}


def test_retiring_takes_a_directory_whole_where_the_ticket_cites_single_files_of_it(lamp: Project) -> None:
    """A prototype that is a single file, `dashes.py`, goes alone, and not the directory `dashes/`."""
    own = lamp.ticket("one-flow", CITES, status="done")
    cited = beside(lamp, "show/triage/2026-12-11.md", "prototypes/a-month/ANSWER.md", "prototypes/a-month/out/timeline.svg", "prototypes/dashes.py")
    files, directories = taken(lamp, cited | beside(lamp, "show/a-page-nobody-cites/index.html", "prototypes/dashes/index.html"))
    assert files == {own} | cited
    assert directories == {"show/triage": "", "prototypes/a-month": ""}


def a_ticket_cites_it(lamp: Project) -> None:
    lamp.ticket("csv-import", "Its rules come from `./agent/prototypes/a-month/`.")


def a_ticket_has_its_name(lamp: Project) -> None:
    lamp.ticket("a-month")


def a_branch_has_its_name(lamp: Project) -> None:
    built(lamp.code, "ticket/a-month", "main", "the build")


def a_branch_changes_it(lamp: Project) -> None:
    lamp.agent.tips["refs/heads/ticket/csv-import"] = commit_of(lamp.agent, "HEAD")
    under = "" if lamp.agent is not lamp.code else "agent/"
    commit(lamp.agent, "the replay again", {f"{under}prototypes/a-month/replay": "again"}, "ticket/csv-import")
    commit(lamp.agent, "a page the branch was cut before", {f"{under}show/triage/2026-12-11.md": "the calls"})


@pytest.mark.parametrize("use, why, one_repo", [
    (a_ticket_cites_it, "the ticket csv-import cites it", False),
    (a_ticket_has_its_name, "the ticket a-month is in the tracker", False),
    (a_branch_has_its_name, "the branch ticket/a-month has its name", False),
    (a_branch_changes_it, "the branch ticket/csv-import changes it and is not merged", False),
    (a_branch_changes_it, "the branch ticket/csv-import changes it and is not merged", True),
])
def test_a_directory_something_else_uses_stays_whole_and_says_what_does(use: Callable[[Project], None], why: str, one_repo: bool) -> None:
    lamp = Project(one_repo=one_repo)
    own = lamp.ticket("one-flow", CITES, status="done")
    use(lamp)
    page = beside(lamp, "show/triage/2026-12-11.md")
    files, directories = taken(lamp, page | beside(lamp, "prototypes/a-month/ANSWER.md", "prototypes/a-month/replay"))
    assert files == {own} | page
    assert directories == {"prototypes/a-month": why, "show/triage": ""}


def test_a_research_note_keeps_a_directory_it_cites_unless_it_leaves_too(lamp: Project) -> None:
    own = lamp.ticket("one-flow", f"{CITES} Its reading is `agent/research/03-rows.md`.", status="done")
    replay, leaves, stays = (beside(lamp, name) for name in ("prototypes/a-month/ANSWER.md", "research/03-rows.md", "research/04-columns.md"))
    cites = "Read off [the replay](../../prototypes/a-month/ANSWER.md)."
    assert taken(lamp, replay | leaves, {min(leaves): cites}) == ({own} | replay | leaves, {"prototypes/a-month": ""})
    assert taken(lamp, replay | leaves | stays, {min(stays): cites}) == (
        {own} | leaves, {"prototypes/a-month": "the research note 04-columns.md cites it"})


def test_a_retired_tickets_own_branch_does_not_keep_its_show_directory(lamp: Project) -> None:
    own, show = lamp.ticket("one-flow", status="done"), beside(lamp, "show/one-flow/index.html")
    built(lamp.code, "ticket/one-flow", "main", "the build")
    assert taken(lamp, show) == ({own} | show, {"show/one-flow": ""})


def test_a_range_names_which_of_the_two_repos_it_is_in(lamp: Project) -> None:
    """A round lands in the code repo and in the agent repo, so the ticket carries one range each,
    written together: two appends in one write keep both."""
    lamp.ticket("one-flow")
    assert lamp.set("one-flow", "diff+=code@4f2a91c..8b3ce07", "diff+=agent@aaaaaaa..bbbbbbb") == ""
    assert lamp.get("one-flow", "diff").split() == ["code@4f2a91c..8b3ce07", "agent@aaaaaaa..bbbbbbb"]
    for written, says in (("lamp@4f2a91c..8b3ce07", "one per repo"), ("code@ticket/one-flow", "never as a branch name")):
        assert says in lamp.set("one-flow", f"diff+={written}")


@pytest.mark.starts_process
def test_the_hook_installs_where_git_looks_for_one_from_any_worktree(repo: Path, tmp_path: Path) -> None:
    """One install covers every worktree of the repo, which is where dispatch stages its work."""
    worktree = tmp_path / "beside"
    git(repo, "worktree", "add", "-q", "--detach", str(worktree))
    (worktree / "agent" / "tickets").mkdir(parents=True)
    said = run(worktree, "hook")
    hooks = repo / ".git" / "hooks"
    assert said.out.split() == [str(hooks / name) for name in ("pre-commit", "post-commit", "post-merge")], said.said
    assert all((hooks / name).exists() for name in ("pre-commit", "post-commit", "post-merge"))


@pytest.mark.starts_process
def test_every_subcommand_is_in_the_help_the_interface_is_read_from(repo: Path) -> None:
    """`--help` is the reference for the interface, so it is run as a caller runs it."""
    said = subprocess.run([str(Path(tr.__file__).parents[2] / "bin" / "tracker"), "--help"],
                          capture_output=True, text=True, cwd=repo)
    assert said.returncode == 0
    for subcommand in ("check", "get", "data", "context", "frontier", "new", "set", "land", "accept", "rule", "retire", "hook"):
        assert f"• {subcommand} " in said.stdout, subcommand
    assert "usage: tracker" in said.stdout, "the usage line names the command, not the script behind it"


@pytest.mark.starts_process
def test_a_close_out_review_filed_from_the_command_line_says_it_is_one(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow")
    said = run(repo, "new", "one-flow-review", "--priority", "1", "--size", "S", "--parent", "one-flow", "--close-out")
    assert said.code == 0, said.said
    read = json.loads(run(repo, "data", "one-flow-review").out)["tickets"][0]
    assert (read["status"], read["parent"], read["close-out"]) == ("proposed", "one-flow", True)


def test_a_list_field_is_printed_one_entry_per_line(lamp: Project) -> None:
    lamp.ticket("one-flow", diff="[4f2a91c..8b3ce07, aaaaaaa..bbbbbbb]")
    assert lamp.get("one-flow", "diff") == "4f2a91c..8b3ce07\naaaaaaa..bbbbbbb"


def test_a_needs_user_field_is_printed_as_the_file_writes_it(lamp: Project) -> None:
    """A shell compares it against what it reads in the file, never against Python's spelling."""
    lamp.ticket("one-flow", **{"needs-user": "true"})
    assert lamp.get("one-flow", "needs-user") == "true"


def test_the_check_says_how_many_files_it_refused(lamp: Project) -> None:
    assert lamp.check(lamp.ticket("one-flow", priority=7), lamp.ticket("map-columns", priority=7)).splitlines()[-1] == "2 files refused"
    assert lamp.check("one-flow", "one-flow").splitlines()[1:] == ["1 file refused"], "named twice, refused once"


@pytest.mark.starts_process
def test_a_staged_deletion_is_not_read_as_a_file(tickets: Path, repo: Path) -> None:
    """Retiring stages removals, and the commit that carries them runs the hook like any other."""
    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    git(repo, "rm", "-q", "agent/tickets/one-flow.md")
    assert run(repo, "check") == Run(0, "", "")


def test_a_bullet_a_writer_wrapped_without_indenting_it_is_read_whole(lamp: Project) -> None:
    """CommonMark's lazy continuation: the line under a bullet continues it, indented or not."""
    lamp.ticket("one-flow", "## Comments\n\n- [D1] Assumptions\n  - A1 `mx/x.py:1`: the call and\nwhy it was made.\n")
    assert [note["text"] for note in lamp.data("one-flow")["assumptions"]] == ["the call and why it was made."]


# ---- listed repos ----------------------------------------------------------
# A project lists the repos its tickets land in beside the code repo and the agent repo, in
# `agent/repos.toml` (`tickets-land-in-listed-repos`, Decisions). The oracle is the list each check
# writes and the histories it builds.

@pytest.fixture
def listed(lamp: Project) -> Project:
    """The project with two listed repos: `Backend` nested in it by a relative path and integrating on
    `development`, and `quartz` beside it by an absolute one, integrating on what its `origin/HEAD` names."""
    backend, quartz = lamp.lists("Backend", "Backend", "development"), lamp.lists("quartz", "/quartz")
    backend.tips["refs/heads/development"] = backend.tips["refs/heads/main"]
    quartz.tips["refs/remotes/origin/main"], quartz.trunk = quartz.tips["refs/heads/main"], "main"
    return lamp


def development(listed: Project) -> InMemory:
    """`Backend` with its trunk out, which is where a merge into it is made."""
    backend = listed.listed[listed.root / "Backend"]
    backend.head = "development"
    return backend


def quartz_of(listed: Project) -> InMemory:
    return listed.listed[Path("/quartz")]


@pytest.mark.starts_process
def test_the_repo_list_is_printed_one_repo_a_line_with_its_path_trunk_and_check(tmp_path: Path) -> None:
    """The dotfiles' list: a repo's `retro` says nothing here, and a project with no list prints nothing."""
    project = Project(tmp_path / "lamp")
    backend, quartz = project.lists("Backend", "Backend", "development"), project.lists("quartz", str(tmp_path / "quartz"))
    backend.tips["refs/heads/development"] = backend.tips["refs/heads/main"]
    quartz.tips["refs/remotes/origin/main"], quartz.trunk = quartz.tips["refs/heads/main"], "main"
    root = project.on_disk()
    assert run(root, "repos") == Run(0, "", "")
    (root / "agent" / "repos.toml").write_text(
        project.repos_toml.replace('integration = "development"\n', 'integration = "development"\nsetup = "just install"\ncheck = "make -C api test"\nretro = false\n'))
    said = run(root, "repos")
    assert said == Run(0, f"Backend\t{root / 'Backend'}\tdevelopment\tmake -C api test\tjust install\nquartz\t{tmp_path / 'quartz'}\tmain\t\t\n", ""), \
        "a relative path is read from the project root, and origin/HEAD fills in the branch the file leaves out"
    assert run(root / "agent" / "tickets", "repos") == said, "read from anywhere in the project"

    (root / "docs").mkdir()  # a directory of the code repo, which a git command run there would answer for
    (root / "agent" / "repos.toml").write_text(project.repos_toml + '[docs]\npath = "docs"\nintegration = "main"\n')
    said = run(root, "repos")
    assert said.code == 1 and "`[docs]` path" in said.err and "is no git repo's root" in said.err and said.out == "", said.said


def test_a_listed_repo_at_a_home_relative_path_is_found_there() -> None:
    assert ticket_files.listed_path(Path("/lamp/agent/tickets"), {"path": "~/jarvis"}) == (Path.home() / "jarvis").resolve()


@pytest.mark.parametrize("written, reason", [
    ("[Backend\npath = 'Backend'\n", "is not TOML"),
    ("[Backend]\nintegration = 'development'\n", "`[Backend]` has no `path`"),
    ("Backend = 'Backend'\n", "`Backend` is no table"),
    ("[Backend]\npath = 'Backend'\nbranch = 'development'\n", "declares branch"),
    ("[code]\npath = 'Backend'\n", "`[code]` is what a range calls the project's code repo"),
    ('["a b"]\npath = "Backend"\n', "is no name a range can carry"),
    ("[Backend]\npath = 'Backend'\nintegration = 3\n", "integration is no branch name"),
    ("[Backend]\npath = 'Backend'\nretro = 'no'\n", "retro is no boolean"),
    ("[Backend]\npath = 'Backend'\ncheck = ['make', 'test']\n", "check is no command line"),
    ("[Backend]\npath = 'Backend'\ncheck = \"make\\ttest\"\n", "check is no command line"),
    ("[Backend]\npath = 'Backend'\ncheck = ''\n", "check is no command line"),
    ("[Backend]\npath = 'Backend'\nsetup = \"just\\tinstall\"\n", "setup is no command line"),
    ("[Backend]\npath = 'nowhere'\nintegration = 'main'\n", "is no git repo's root"),
    ("[Backend]\npath = 'Backend'\nintegration = 'release'\n", "integration release is no branch of"),
    ("[Backend]\npath = 'Backend'\n", "has no origin/HEAD to read it from"),
])
def test_a_repo_list_that_cannot_be_read_whole_is_refused_with_the_reason(lamp: Project, written: str, reason: str) -> None:
    lamp.lists("Backend", "Backend")
    lamp.repos_toml = written
    tracker = lamp.tracker
    assert reason in refused(lambda: [tracker.listed(name) for name in tracker.listing()])


def test_a_ticket_names_its_listed_repos_and_every_read_carries_them(listed: Project) -> None:
    listed.ticket("one-flow")
    assert listed.set("one-flow", "repos+=Backend", "repos+=quartz") == ""
    assert listed.get("one-flow", "repos").split() == listed.data("one-flow")["repos"] == ["Backend", "quartz"]
    assert tr.filed("map-columns", {"status": "open", "repos": ["quartz"], "priority": 2, "size": "S"}, listed.tracker).repos == ["quartz"]


def test_a_repo_a_ticket_names_that_the_list_does_not_hold_is_refused_at_its_line(listed: Project) -> None:
    path = listed.ticket("one-flow", status="review", repos="[Backend, Helix]")
    said = listed.check(path)
    assert f"{path}:{listed.line_of(path, 'repos:')}: `repos: Helix` names no repo" in said and "it lists Backend, quartz" in said, said
    assert "`repos: Unity` names no repo" in listed.set("one-flow", "repos+=Unity")
    assert "`Helix`" in listed.set("one-flow", "status=done"), "done reads every repo the ticket names, and Helix is none the list holds"


def test_with_no_repo_list_every_repo_a_ticket_names_is_refused(lamp: Project) -> None:
    assert "the project lists none at" in lamp.check(lamp.ticket("one-flow", repos="[Backend]"))


def test_a_ticket_naming_a_repo_is_refused_with_the_reason_a_broken_list_cannot_be_read(lamp: Project) -> None:
    lamp.repos_toml = "[Backend\n"
    said = lamp.check(lamp.ticket("one-flow", repos="[Backend]"))
    assert "cannot be read" in said and "is not TOML" in said, said
    assert lamp.check(lamp.ticket("map-columns")) == "", "a ticket naming no listed repo never reads the list"


@given(name=st.sampled_from(["code", "agent", "Backend", "quartz"]) | st.from_regex(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,11}\Z"))
@settings(max_examples=60, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p2_every_range_resolves_to_exactly_one_repo(listed: Project, name: str) -> None:
    """`tickets-land-in-listed-repos#P2`: a range is accepted exactly where its repo is `code`,
    `agent` or a name the list holds, and a refusal says a listed name would do."""
    said = listed.check(listed.ticket("one-flow", diff=f"[{name}@4f2a91c..8b3ce07]"))
    assert (said == "") is (name in ("code", "agent", "Backend", "quartz")), (name, said)
    assert said == "" or ("names no repo" in said and "a repo repos.toml lists" in said), said


def test_a_range_that_is_no_range_says_a_listed_name_may_carry_it(lamp: Project) -> None:
    said = lamp.check(lamp.ticket("one-flow", diff="[quartz@main]"))
    assert "in a repo repos.toml lists by that name" in said and "never as a branch name" in said, said


def test_p6_done_waits_for_a_ranges_last_commit_to_reach_its_repos_trunk(listed: Project) -> None:
    """The dotfiles case: the work was built in quartz on a branch since deleted, and the range is
    recorded by hand. Done is refused until the range's last commit is in quartz's trunk,
    and a merge there counts locally or at origin."""
    quartz = quartz_of(listed)
    media = built(quartz, "media", "main", "content media ignored")
    last = quartz.tips.pop("refs/heads/media")
    listed.ticket("quartz-ignores-media", status="review", diff=f"[quartz@{media}]")
    assert f"{last} is not in quartz's trunk main" in listed.set("quartz-ignores-media", "status=done")
    quartz.tips["refs/remotes/origin/main"] = last
    assert listed.set("quartz-ignores-media", "status=done") == "", "a PR merged at origin counts"
    listed.ticket("quartz-shows-media", status="review", diff=f"[quartz@{built(quartz, 'shown', 'main', 'media shown')}]")
    assert listed.set("quartz-shows-media", f"diff=[quartz@{media}]", "status=done") == "", "judged by the range written with it"


def test_p6_a_local_merge_into_the_trunk_lands_the_range(listed: Project) -> None:
    backend = listed.listed[listed.root / "Backend"]
    listed.ticket("nps-tests", status="review", diff=f"[Backend@{built(backend, 'nps-tests', 'main', 'nps tests')}]")
    merged(backend, "nps-tests")
    assert "trunk development" in listed.set("nps-tests", "status=done"), "main is not where Backend integrates"
    merged(development(listed), "nps-tests")
    assert listed.set("nps-tests", "status=done") == ""


def test_p6_a_range_whose_commit_the_repo_does_not_hold_is_refused_as_unfetched(listed: Project) -> None:
    listed.ticket("nps-tests", status="review", diff=f"[Backend@{'b' * 40}..{'a' * 40}]")
    said = listed.set("nps-tests", "status=done")
    assert "is no commit of Backend" in said and "fetch it" in said, said


@pytest.mark.parametrize("own", ["ticket/nps-tests", "nps-tests"])
def test_p6_done_waits_for_the_tickets_branch_in_each_of_its_repos(listed: Project, own: str) -> None:
    """The ticket's own branch in a repo its `repos:` names, `ticket/<slug>`, or a parent ticket's
    branch named by its slug alone, has to be in that repo's trunk."""
    backend = development(listed)
    listed.ticket("nps-tests", status="review", repos="[Backend, quartz]")
    if own == "nps-tests":
        listed.ticket("nps-shape", status="done", parent="nps-tests")
    built(backend, own, "development", "nps tests")
    said = listed.set("nps-tests", "status=done")
    assert f"{own} is not merged into Backend's trunk development, at {backend.top}" in said, said
    merged(backend, own)
    assert listed.set("nps-tests", "status=done") == ""


@pytest.mark.parametrize("recorded", [True, False])
def test_p6_a_child_in_a_listed_repo_waits_for_its_parents_accept_to_reach_the_trunk(listed: Project, recorded: bool) -> None:
    """A listed repo is measured as the code repo is: a child of a top-level ticket merged into its
    parent ticket's branch there waits for the parent's accept to bring it to the trunk, by its range
    where it records one and by its ticket branch alone where it does not."""
    backend = development(listed)
    built(backend, "nps", "development", "nps itself")
    shape = built(backend, "ticket/nps-shape", "nps", "nps shape")
    listed.ticket("nps", status="claimed")
    listed.ticket("nps-shape", status="review", parent="nps", repos="[Backend]", diff=f"[Backend@{shape}]" if recorded else None)
    says = "is not in Backend's trunk development" if recorded else "ticket/nps-shape is not merged into Backend's trunk development"
    assert says in listed.set("nps-shape", "status=done")
    backend.head = "nps"
    merged(backend, "ticket/nps-shape")
    assert says in listed.set("nps-shape", "status=done")
    merged(development(listed), "nps")
    assert listed.set("nps-shape", "status=done") == ""


def test_p6_a_parent_waits_for_its_branch_in_a_repo_only_its_children_name(listed: Project) -> None:
    """A child merged into its parent's branch in Backend leaves that work short of Backend's trunk,
    and the parent naming no repo of its own is what carries it there."""
    backend = development(listed)
    built(backend, "nps", "development", "nps shape, merged")
    listed.ticket("nps", status="review")
    listed.ticket("nps-shape", status="done", parent="nps", repos="[Backend]")
    assert "nps is not merged into Backend's trunk development" in listed.set("nps", "status=done")
    merged(backend, "nps")
    assert listed.set("nps", "status=done") == ""


def test_p6_a_parent_under_a_parent_waits_for_its_branch_to_reach_the_branch_above_it_in_a_listed_repo(listed: Project) -> None:
    """A parent ticket's accept merges its branch into its own parent's branch (`accepted_into`), so
    in Backend, where the ticket above it has a branch too, that branch and not the trunk is what
    `nps` is measured against."""
    backend = development(listed)
    built(backend, "survey", "development", "the survey")
    built(backend, "nps", "survey", "nps")
    listed.ticket("survey", status="claimed")
    listed.ticket("nps", status="review", parent="survey")
    listed.ticket("nps-shape", status="done", parent="nps", repos="[Backend]")
    assert "nps is not merged into survey in Backend" in listed.set("nps", "status=done")
    backend.head = "survey"
    merged(backend, "nps")
    assert listed.set("nps", "status=done") == "", "survey reaching the trunk is survey's own accept"


def test_a_ticket_branch_in_a_repo_the_ticket_does_not_name_is_not_read(listed: Project) -> None:
    """P5's other half, read by the done check: a ticket's repos are the ones it names."""
    built(quartz_of(listed), "ticket/nps-tests", "main", "unrelated")
    listed.ticket("nps-tests", status="review", repos="[Backend]")
    assert listed.set("nps-tests", "status=done") == ""


@pytest.mark.parametrize("repos", [None, "[Backend]"])
def test_a_ticket_with_no_code_reaches_done_from_review_on_the_ruling(listed: Project, repos: str | None) -> None:
    """No range and no ticket branch in any of its repos: a decision, or a design built as its
    children, is done on the user's ruling with no `needs-user` to say so."""
    listed.ticket("pick-a-format", status="review", repos=repos)
    assert listed.set("pick-a-format", "status=done") == ""


def test_a_listed_range_answers_for_its_own_repo_and_not_for_a_range_in_the_code_repo(listed: Project) -> None:
    """A range recorded in the code repo with no branch there to read is refused as before, however
    far the ticket's work in a listed repo has landed."""
    tip = quartz_of(listed).tips["refs/heads/main"]
    listed.ticket("nps-tests", status="review", diff=f"[code@{'a' * 7}..{'b' * 7}, quartz@{tip}..{tip}]")
    assert "no branch ticket/nps-tests in" in listed.set("nps-tests", "status=done")


def test_a_ticket_with_no_code_still_waits_for_its_children(lamp: Project) -> None:
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="review", parent="one-flow")
    assert "map-columns not done" in lamp.set("one-flow", "status=done")


# ---- landing ---------------------------------------------------------------
# What a merge gives a ticket, as `land` and `accept` write it. The oracle is `/mx:tracker`'s State
# (review waits for the ruling; done is the work on the branch the accept merges it into) and the
# history each check writes: a round is one commit per branch, so its range is that commit's parent
# and the commit.

def subjects(top: Path) -> list[str]:
    return git(top, "log", "--format=%s").splitlines()


def round_told(made: tr.Landing) -> list[tuple[str, bool, str | None]]:
    return [(one.repo, one.merged, one.range) for one in made.branches]


def status_and_ranges(ticket: tr.Ticket) -> tuple[str, list[str]]:
    """Its status, and the ranges it records."""
    return ticket.status, ticket.meta.get("diff", [])


@pytest.mark.starts_process
def test_a_round_waits_in_review_until_every_branch_has_merged_and_then_lands_with_a_range_in_each_repo(tmp_path: Path) -> None:
    """The landing in git and at the command line, its report among it; a merge in the code repo brings the agent branch's."""
    project = Project(tmp_path / "lamp")
    path = project.ticket("one-flow", status="claimed")
    code = built(project.code, "ticket/one-flow", "main", "the build")
    came = project.report("one-flow", REPORT.split("## Questions")[0])
    notes = f"agent@{project.agent.tips['refs/heads/main']}..{came}"
    at, agent = project.on_disk(), project.agent.top

    def land(*flags: str) -> dict:
        said = run(at, "land", "one-flow", *flags)
        assert said.code == 0, said.said
        return json.loads(said.out)

    read = land()
    assert (read["tickets"][0]["status"], read["tickets"][0]["reports"], read["tickets"][0]["diff"]) == ("review", [came], []), "a range waits for its merge"
    assert [(one["repo"], one["merged"], one["range"]) for one in read["round"]] == [
        ("code", False, f"code@{code}"), ("agent", False, notes)], "and the round says what it would be"
    assert subjects(agent)[0] == "one-flow for review" and "One preset lands, warm" in path.read_text()

    git(at, "merge", "-q", "--no-ff", "-m", "the build merged", "ticket/one-flow")
    before, tip = path.read_text(), git(agent, "rev-parse", "HEAD")
    read = land("--dry-run")
    assert read["merging"] is True and read["merged"] is False, "the code side merged, so the agent branch would follow"
    assert path.read_text() == before and git(agent, "rev-parse", "HEAD") == tip, "a dry run merges nothing and writes nothing"

    read = land()
    assert read["merging"] is True and read["merged"] is True
    assert (read["tickets"][0]["status"], read["tickets"][0]["diff"]) == ("done", [f"code@{code}", notes]), "the same ranges after the merge as before it"
    assert subjects(agent)[:2] == ["one-flow landed", "Merge branch 'ticket/one-flow'"], "the agent branch merged --no-ff, then the landing"
    assert git(agent, "rev-parse", "HEAD~1^2").strip() == came and not git(agent, "status", "--porcelain")
    land()
    assert subjects(agent)[0] == "one-flow landed" and path.read_text().count("code@") == 1, "landing again writes nothing"
    assert path.read_text().count("One preset lands, warm") == 1


def test_a_child_merged_into_its_parents_branch_waits_for_the_parents_ruling(lamp: Project) -> None:
    """Landed from its parent's branch, which is where the orchestrator merges a child: it keeps its
    ranges and waits for the parent's accept, since no child is ruled alone."""
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="review", parent="one-flow")
    built(lamp.code, "one-flow", "main", "the flow")
    lamp.code.head = "one-flow"
    ranges = [f"{name}@{built(repo, 'ticket/map-columns', repo.head, 'columns')}" for name, repo in (("code", lamp.code), ("agent", lamp.agent))]
    for repo in (lamp.code, lamp.agent):
        merged(repo, "ticket/map-columns")
    made = lamp.land("map-columns")
    assert status_and_ranges(made.after) == ("review", ranges)
    assert made.message == "map-columns merged into one-flow, for its ruling with it"


def test_a_child_landed_on_the_branch_above_its_parent_is_done_there(lamp: Project) -> None:
    """A parent with no branch of its own, so its child is cut from main and merged back there: that
    is the branch the accept merges it into, and nothing waits for the parent's ruling."""
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="review", parent="one-flow")
    code = built(lamp.code, "ticket/map-columns", "main", "columns")
    merged(lamp.code, "ticket/map-columns")
    assert status_and_ranges(lamp.land("map-columns").after) == ("done", [f"code@{code}"])


@pytest.mark.parametrize("held", ["a child not merged", "no report imported"])
def test_a_merged_round_the_done_rule_refuses_is_refused_with_the_reason(lamp: Project, held: str) -> None:
    """Not a child waiting on its parent's ruling, so its merge asks for `done`, and what refuses that
    is a failure to read, never a build waiting in review: a ticket of its own whose child never
    merged into its branch, or a round merged before its worker's report was imported."""
    lamp.ticket("one-flow", status="claimed" if held == "no report imported" else "review")
    if held == "a child not merged":
        lamp.ticket("map-columns", status="review", parent="one-flow")
        built(lamp.code, "ticket/map-columns", "main", "columns, never merged")
    built(lamp.code, "ticket/one-flow", "main", "the flow")
    merged(lamp.code, "ticket/one-flow")
    says = "map-columns neither done nor in review merged" if held == "a child not merged" else "claimed → done"
    assert says in refused(lamp.land, "one-flow")


def test_a_later_round_is_recorded_beside_the_first_once_it_merges(lamp: Project) -> None:
    """A child sent back after its merge: the resumed worker's next round is in the round and not on
    the ticket until it merges, and then it is recorded after the first, which stays."""
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="review", parent="one-flow")
    built(lamp.code, "one-flow", "main", "the flow")
    lamp.code.head = "one-flow"
    first = built(lamp.code, "ticket/map-columns", "one-flow", "columns")
    merged(lamp.code, "ticket/map-columns")
    lamp.land("map-columns")
    later = f"{first.partition('..')[2]}..{commit(lamp.code, 'columns, amended', branch='ticket/map-columns')}"

    made = lamp.land("map-columns")
    assert round_told(made) == [("code", False, f"code@{later}")] and status_and_ranges(made.after) == ("review", [f"code@{first}"])
    merged(lamp.code, "ticket/map-columns")
    assert status_and_ranges(lamp.land("map-columns").after) == ("review", [f"code@{first}", f"code@{later}"])


def test_a_round_that_built_nothing_writes_nothing(lamp: Project) -> None:
    """A worker that died before its first commit: both branches are the base, so there is no range,
    and the ticket keeps the claim it had."""
    lamp.ticket("one-flow", status="claimed")
    for repo in (lamp.code, lamp.agent):
        repo.tips["refs/heads/ticket/one-flow"] = repo.tips["refs/heads/main"]
    before = lamp.text("one-flow")
    lamp.land("one-flow")
    assert lamp.text("one-flow") == before and "built nothing to review" in lamp.told[-1]


def test_a_ticket_merged_into_a_local_trunk_behind_origin_records_only_its_own_commits(listed: Project) -> None:
    """quartz's ticket branch is cut from origin's main, ahead of the local one, and merged into the
    local main. The range starts at the ticket's own fork point, not at the merge's first parent,
    so it holds the ticket's commit alone, before the merge and after it."""
    quartz = quartz_of(listed)
    built(quartz, "upstream", "main", "somebody else's")
    quartz.tips["refs/remotes/origin/main"] = quartz.tips.pop("refs/heads/upstream")
    own = f"quartz@{built(quartz, 'ticket/nps-tests', 'origin/main', 'nps tests')}"
    listed.ticket("nps-tests", status="review", repos="[quartz]")
    assert round_told(listed.land("nps-tests")) == [("quartz", False, own)]
    merged(quartz, "ticket/nps-tests")
    assert status_and_ranges(listed.land("nps-tests").after) == ("done", [own])


def test_a_parents_accept_takes_in_its_children_in_review_or_none_of_them(lamp: Project) -> None:
    lamp.ticket("one-flow", status="review")
    for slug in ("map-columns", "saved-views"):
        lamp.ticket(slug, status="review", parent="one-flow")
    assert "no branch one-flow" in refused(lamp.accept, "one-flow"), "the children merge into the parent's branch, and there is none yet"
    first = lamp.code.tips["refs/heads/main"]
    built(lamp.code, "one-flow", "main", "the flow")
    lamp.code.head = "one-flow"
    for slug in ("map-columns", "saved-views"):
        built(lamp.code, f"ticket/{slug}", "one-flow", slug)
        merged(lamp.code, f"ticket/{slug}")
    lamp.code.head = "main"
    assert "one-flow is not merged into main" in refused(lamp.accept, "one-flow")
    merged(lamp.code, "one-flow")
    late = lamp.ticket("warm-preset", status="review", parent="one-flow")
    built(lamp.code, "ticket/warm-preset", "one-flow", "warm, never merged")
    assert "warm-preset" in refused(lamp.accept, "one-flow")
    del lamp.texts[late]

    *children, parent = lamp.accept("one-flow")
    assert [(one.slug, one.status) for one in children] == [("map-columns", "done"), ("saved-views", "done")]
    assert (parent.slug, *status_and_ranges(parent)) == ("one-flow", "done", [f"code@{first}..{lamp.code.tips['refs/heads/one-flow']}"]), "its branch, against the branch above it"


def test_a_childs_branch_in_a_listed_repo_is_read_against_its_parents_branch_there(listed: Project) -> None:
    """Backend holds the parent's branch, ahead of its trunk: the child's branch there
    is cut from it and merges back into it, so that is what its range and its merge are read on."""
    backend = development(listed)
    listed.ticket("nps", status="review")
    listed.ticket("nps-shape", status="review", parent="nps", repos="[Backend]")
    built(backend, "nps", "development", "nps itself")
    own = built(backend, "ticket/nps-shape", "nps", "nps shape")
    built(listed.code, "nps", "main", "nps in the code repo")
    listed.code.head = backend.head = "nps"  # landed from the parent's branch, as the orchestrator does
    merged(backend, "ticket/nps-shape")
    made = listed.land("nps-shape")
    assert round_told(made) == [("Backend", True, f"Backend@{own}")]
    assert made.after.status == "review", "ruled with its parent, whose accept takes it to development"


def test_a_parents_accept_records_its_branch_in_a_listed_repo_a_child_of_it_names(listed: Project) -> None:
    backend = development(listed)
    listed.ticket("nps", status="review")
    listed.ticket("nps-shape", status="review", parent="nps", repos="[Backend]")
    there = built(backend, "nps", "development", "nps itself")
    built(backend, "ticket/nps-shape", "nps", "nps shape")
    backend.head = "nps"
    merged(backend, "ticket/nps-shape")
    merged(development(listed), "nps")
    here = built(listed.code, "nps", "main", "nps in the code repo")
    merged(listed.code, "nps")
    child, parent = listed.accept("nps")
    assert child.status == "done"
    assert status_and_ranges(parent) == ("done", [f"code@{here}", f"Backend@{there.partition('..')[0]}..{backend.tips['refs/heads/nps']}"])


def test_a_parents_accept_takes_a_tree_built_only_in_listed_repos_once_every_branch_has_merged(listed: Project) -> None:
    """The dotfiles' jarvis tree of 2026-10-23: the parent and its children built in two listed
    repos, nothing in the code repo, and a child's branch deleted after its merge into the parent's,
    its range recorded by its landing, which names its repo by that range alone."""
    backend, quartz = development(listed), quartz_of(listed)
    listed.ticket("nps", status="review")
    listed.ticket("nps-shape", status="review", parent="nps", repos="[Backend]")
    said = refused(listed.accept, "nps")
    assert "no branch nps in" in said and str(backend.top) in said, said
    forks = [repo.tips["refs/heads/main"] for repo in (backend, quartz)]
    ranges = {}
    for repo, trunk, slug in ((backend, "development", "nps-shape"), (quartz, "main", "nps-site")):
        repo.tips["refs/heads/nps"], repo.head = repo.tips[f"refs/heads/{trunk}"], "nps"
        ranges[slug] = built(repo, f"ticket/{slug}", "nps", slug)
        merged(repo, f"ticket/{slug}")
        repo.head = trunk
    del quartz.tips["refs/heads/ticket/nps-site"]
    listed.ticket("nps-shape", status="review", parent="nps", repos="[Backend]", diff=f"[Backend@{ranges['nps-shape']}]")
    listed.ticket("nps-site", status="review", parent="nps", diff=f"[quartz@{ranges['nps-site']}]")
    merged(backend, "nps")
    assert "nps is not merged into main or origin/main in quartz" in refused(listed.accept, "nps")
    merged(quartz, "nps")
    taken = {one.slug: status_and_ranges(one) for one in listed.accept("nps")}
    assert {slug: status for slug, (status, _) in taken.items()} == {"nps": "done", "nps-shape": "done", "nps-site": "done"}
    assert taken["nps"][1] == [f"Backend@{forks[0]}..{backend.tips['refs/heads/nps']}", f"quartz@{forks[1]}..{quartz.tips['refs/heads/nps']}"]

# ---- two main checkouts ----------------------------------------------------
# The oracle is `two-main-checkouts-synced-by-git` in the dotfiles tracker and its parent's ruling of
# 2026-10-23: two clones of one project, each writing tickets, end with the same tracker with no
# write lost; every commit in the agent repo is pushed at once, and a refused push merges what the
# other machine pushed and pushes again; a conflict on one ticket stops there, says which file and
# pushes nothing, leaving the merge to resolve; a clone with no network commits as today and pushes
# once the network is back. Nothing pulls before a ticket write, and no integration branch is
# pushed on its own.


@dataclass(frozen=True)
class Machine:
    """One machine's main checkouts of a project: its code repo, with the agent repo inside it."""

    code: Path

    @property
    def agent(self) -> Path:
        return self.code / "agent"

    @property
    def tickets(self) -> Path:
        return self.agent / "tickets"


def with_tracker() -> dict[str, str]:
    """The environment a commit runs its hooks in, with `tracker` on PATH as a session has it."""
    return {**os.environ, "PATH": f"{Path(tr.__file__).parents[2] / 'bin'}:{os.environ['PATH']}"}


def commit_with_hooks(at: Path, message: str, *paths: str) -> subprocess.CompletedProcess:
    """`paths` committed as dispatch commits a ticket, or everything in `at` as an agent commits it,
    its hooks run."""
    git(at, "add", *(paths or ["-A"]))
    return subprocess.run(["git", "-C", str(at), "commit", "-q", "-m", message, "--", *paths], capture_output=True, text=True, env=with_tracker())


@pytest.fixture
def machines(tmp_path: Path) -> tuple[Machine, Machine, Path]:
    """The laptop's and pc's main checkouts of one project, cloned from one origin, each agent repo
    with the tracker's hooks installed as project setup installs them. Answers both, and the
    directory holding origin's repos."""
    origin, project = tmp_path / "origin", Project(tmp_path / "laptop")
    project.ticket("shared")
    project.committed("the agent repo")
    for name, repo in (("code", project.code), ("agent", project.agent)):
        repo.tips["refs/remotes/origin/main"], repo.url = repo.tips["refs/heads/main"], str(origin / f"{name}.git")
    project.on_disk()
    for name, repo in (("code", project.code), ("agent", project.agent)):
        with open(repo.top / ".git" / "config", "a") as config:
            config.write('[remote "origin"]\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n[branch "main"]\n\tremote = origin\n\tmerge = refs/heads/main\n')
        shutil.copytree(repo.top / ".git", origin / f"{name}.git")
        (origin / f"{name}.git" / "config").write_text("[core]\n\tbare = true\n")
    assert run(project.agent.top, "hook").code == 0
    shutil.copytree(project.root, tmp_path / "pc")
    return Machine(project.root), Machine(tmp_path / "pc"), origin


def tip(at: Path, ref: str = "HEAD") -> str:
    return git(at, "rev-parse", ref).strip()


def upstream(origin: Path, repo: str) -> str:
    return git(origin / f"{repo}.git", "rev-parse", "main").strip()


@pytest.mark.starts_process
def test_two_main_checkouts_writing_tickets_end_in_step_with_no_write_lost(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, pc, origin = machines
    ticket(laptop.tickets, "from-the-laptop")
    assert commit_with_hooks(laptop.agent, "file from-the-laptop").returncode == 0
    ticket(pc.tickets, "from-pc")
    said = commit_with_hooks(pc.agent, "file from-pc")  # refused, then merged with the laptop's, then pushed
    assert said.returncode == 0 and "after merging 1 commit(s)" in said.stderr, said.stderr
    assert run(laptop.code, "sync").code == 0

    assert tip(laptop.agent, "main") == tip(pc.agent, "main") == upstream(origin, "agent")
    assert {path.name for path in laptop.tickets.glob("*.md")} == {"shared.md", "from-the-laptop.md", "from-pc.md"}
    assert len(git(pc.agent, "rev-list", "--parents", "-n", "1", "main").split()) == 3, "a merge, not a rebase"


@pytest.mark.starts_process
def test_a_push_refused_because_the_other_machine_pushed_first_merges_its_commits_and_pushes_again(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, pc, origin = machines
    ticket(laptop.tickets, "from-the-laptop")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "commit", "-q", "-m", "file from-the-laptop")  # no hooks: it waits to race pc's push
    # pc's first push finds the laptop's push landing while it is under way
    once = pc.code / "raced"
    hooks = Path(git(pc.agent, "rev-parse", "--path-format=absolute", "--git-path", "hooks").strip())
    (hooks / "pre-push").write_text(f'#!/bin/sh\n[ -e "{once}" ] && exit 0\ntouch "{once}"\ngit -C "{laptop.agent}" push -q origin main\n')
    (hooks / "pre-push").chmod(0o755)
    ticket(pc.tickets, "from-pc")
    said = commit_with_hooks(pc.agent, "file from-pc")

    assert said.returncode == 0 and once.exists(), said.stderr
    assert "after merging 1 commit(s)" in said.stderr, said.stderr
    assert upstream(origin, "agent") == tip(pc.agent, "main")
    assert {"file from-the-laptop", "file from-pc"} <= set(git(pc.agent, "log", "--format=%s").splitlines())


@pytest.mark.starts_process
def test_a_ticket_changed_on_both_machines_stops_the_merge_naming_it_and_pushes_nothing_until_it_is_resolved(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, pc, origin = machines
    ticket(laptop.tickets, "shared", status="claimed")
    assert commit_with_hooks(laptop.agent, "claim shared").returncode == 0
    pushed = upstream(origin, "agent")
    ticket(pc.tickets, "shared", priority=3)
    said = commit_with_hooks(pc.agent, "reprioritise shared")

    assert said.returncode == 0, "the commit stands; it is the push that waits"
    assert "tickets/shared.md" in said.stderr and "nothing was pushed" in said.stderr, said.stderr
    assert upstream(origin, "agent") == pushed
    assert "<<<<<<<" in (pc.tickets / "shared.md").read_text(), "the merge is left stopped at the conflict"
    again = run(pc.code, "sync")
    assert again.code == 1 and "a merge is underway" in again.err, again.said
    assert run(pc.agent, "sync", "--here") == Run(0, "", ""), "the hook, fired inside it, leaves the saying to git's own output"
    ticket(pc.tickets, "while-merging")
    waits = run(pc.code, "set", "while-merging", "priority=2")
    assert waits.code == 0, "the tracker refuses no write meanwhile"
    assert "goes in with its resolution" in waits.err and "<<<<<<<" in (pc.tickets / "shared.md").read_text(), "its commit waits"

    ticket(pc.tickets, "shared", status="claimed", priority=3)  # the resolution, committed as a merge is
    git(pc.agent, "add", "tickets/shared.md")
    resolved = subprocess.run(["git", "-C", str(pc.agent), "commit", "-q", "--no-edit"], capture_output=True, text=True, env=with_tracker())
    assert resolved.returncode == 0, resolved.stderr
    assert upstream(origin, "agent") == tip(pc.agent, "main"), "committing the resolution pushes it"
    assert "while-merging.md" in git(pc.agent, "show", "--name-only", "--format=", "main"), "the write that waited goes in with it"


@dataclass
class HeldUpstream:
    """An upstream held in memory, as the commits each side has: `here`, `there`, and what the last fetch
    `saw` of it. Each step a check names in `answers` answers that instead of moving anything, once a
    round for as many as it names."""

    here: set[str]
    there: set[str]
    saw: set[str]
    answers: dict[str, list[subprocess.CompletedProcess]] = field(default_factory=dict)
    pushes: int = 0
    top: Path = Path("/lamp/agent")
    branch: str = "main"
    remote: str = "origin"

    def ahead(self) -> int:
        return len(self.here - self.saw)

    def behind(self) -> int:
        return len(self.saw - self.here)

    def answer(self, step: str, moves: Callable[[], None]) -> subprocess.CompletedProcess:
        if self.answers.get(step):
            return self.answers[step].pop(0)
        moves()
        return subprocess.CompletedProcess([step], 0, "", "")

    def push(self) -> subprocess.CompletedProcess:
        self.pushes += 1
        if not self.answers.get("push") and self.there - self.here:
            return RACED

        def moves() -> None:
            self.there, self.saw = set(self.here), set(self.here)
        return self.answer("push", moves)

    def fetch(self) -> subprocess.CompletedProcess:
        return self.answer("fetch", lambda: setattr(self, "saw", set(self.there)))

    def merge(self) -> subprocess.CompletedProcess:
        return self.answer("merge", lambda: self.here.update(self.saw, {"a merge"} if self.here - self.saw else ()))

    def conflicting(self) -> list[str]:
        return []


RACED = subprocess.CompletedProcess(["push"], 1, "To origin\n!\tHEAD:refs/heads/main\t[rejected] (fetch first)\nDone\n", "")
NO_ANSWER = subprocess.CompletedProcess(["fetch"], 128, "", "fatal: Could not read from remote repository.")
COMMITS = st.sets(st.sampled_from("abcd"))


@given(here=COMMITS, there=COMMITS)
def test_a_sync_the_remote_answers_leaves_both_sides_with_every_commit(here: set[str], there: set[str]) -> None:
    shared = {"first"}
    up = HeldUpstream(here | shared, there | shared, set(shared))
    done = in_step.in_step(up)
    assert up.here == up.there == up.saw and here | there <= up.here
    assert done.outcome == ("pushed" if here - there or (here and here == there) else "pulled" if there else "current")


def test_uncommitted_changes_a_merge_would_overwrite_stop_it_before_it_starts() -> None:
    up = HeldUpstream({"mine"}, {"theirs"}, set(), {"merge": [subprocess.CompletedProcess(["merge"], 1, "", "error: Your local changes would be overwritten by merge.")]})
    done = in_step.in_step(up)
    assert done.outcome == "refused" and "did not run (error: Your local changes" in done.said and "nothing was pushed" in done.said
    assert (up.here, up.there) == ({"mine"}, {"theirs"})


@pytest.mark.starts_process
def test_a_ticket_committed_by_path_beside_another_sessions_edit_is_pushed_and_the_edit_kept(machines: tuple[Machine, Machine, Path]) -> None:
    """How dispatch and the tracker commit: one file named, whatever else the checkout holds."""
    laptop, pc, origin = machines
    ticket(laptop.tickets, "from-the-laptop")
    assert commit_with_hooks(laptop.agent, "file from-the-laptop").returncode == 0
    ticket(pc.tickets, "shared", "## Comments\n\nhalf written by another session\n")
    ticket(pc.tickets, "from-pc")
    said = commit_with_hooks(pc.agent, "file from-pc", "tickets/from-pc.md")

    assert said.returncode == 0, said.stderr
    assert upstream(origin, "agent") == tip(pc.agent, "main"), said.stderr
    assert "half written by another session" in (pc.tickets / "shared.md").read_text()
    assert git(pc.agent, "status", "--porcelain").strip() == "M tickets/shared.md"


@pytest.mark.starts_process
def test_a_merge_in_the_agent_repo_is_pushed_as_it_is_made(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, _, origin = machines
    git(laptop.agent, "checkout", "-q", "-b", "ticket/lamp")
    (laptop.agent / "show").mkdir()
    (laptop.agent / "show" / "report.md").write_text("## Comments\n\nlanded\n")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "commit", "-q", "-m", "report")
    git(laptop.agent, "checkout", "-q", "main")
    merged = subprocess.run(["git", "-C", str(laptop.agent), "merge", "-q", "--no-ff", "-m", "merge lamp", "ticket/lamp"],
                            capture_output=True, text=True, env=with_tracker())
    assert merged.returncode == 0, merged.stderr
    assert upstream(origin, "agent") == tip(laptop.agent, "main"), merged.stderr


@pytest.mark.starts_process
def test_a_ticket_write_pulls_nothing_and_no_integration_branch_is_pushed(
        machines: tuple[Machine, Machine, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    """A tracker write commits on the tip it found, pulling nothing first; its commit's push is what
    merges the other machine's, as for any commit."""
    laptop, pc, origin = machines
    monkeypatch.setenv("PATH", with_tracker()["PATH"])
    ticket(laptop.tickets, "from-the-laptop")
    assert commit_with_hooks(laptop.agent, "file from-the-laptop").returncode == 0
    before = tip(pc.agent, "main")
    assert run(pc.code, "set", "shared", "size=L").code == 0
    (written,) = git(pc.agent, "log", "--format=%H", "--grep=^shared: size", "main").split()
    assert git(pc.agent, "rev-parse", f"{written}^").strip() == before, "the write commits on the tip it found"
    assert "from-the-laptop.md" not in git(pc.agent, "ls-tree", "-r", "--name-only", written), "the write pulled nothing"
    assert upstream(origin, "agent") == tip(pc.agent, "main"), "its commit's push merged the laptop's, and pushed"

    pushed = upstream(origin, "code")
    (pc.code / "src.txt").write_text("the lamp, merged\n")
    git(pc.code, "add", "src.txt")
    git(pc.code, "commit", "-q", "-m", "a merge into the integration branch")
    assert run(pc.code, "sync").code == 0
    assert upstream(origin, "code") == pushed


@pytest.mark.starts_process
def test_a_checkout_with_no_network_commits_as_today_and_pushes_once_it_is_back(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, _, origin = machines
    before = upstream(origin, "agent")
    away = origin.with_name("unplugged")
    origin.rename(away)
    ticket(laptop.tickets, "on-the-train")
    said = commit_with_hooks(laptop.agent, "file on-the-train")
    assert said.returncode == 0 and "did not answer" in said.stderr, said.stderr
    assert git(away / "agent.git", "rev-parse", "main").strip() == before

    away.rename(origin)
    assert run(laptop.code, "sync").code == 0
    assert upstream(origin, "agent") == tip(laptop.agent, "main")


@pytest.mark.starts_process
def test_a_remote_that_refuses_the_push_is_said_and_exits_1(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, _, origin = machines
    hook = origin / "agent.git" / "hooks" / "pre-receive"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\necho 'protected branch' >&2\nexit 1\n")
    hook.chmod(0o755)
    ticket(laptop.tickets, "from-the-laptop")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "commit", "-q", "-m", "file from-the-laptop")
    said = run(laptop.code, "sync")
    assert said.code == 1 and "refused" in said.err, said.said


@pytest.mark.starts_process
def test_a_sync_that_cannot_read_where_its_branch_stands_says_so_and_exits_1(machines: tuple[Machine, Machine, Path]) -> None:
    """Its upstream's tracking branch is gone, so git cannot count what the push would take: the sync
    says it could not move, naming the checkout, as it says every outcome."""
    laptop, _, origin = machines
    before = upstream(origin, "agent")
    git(laptop.agent, "update-ref", "-d", "refs/remotes/origin/main")
    said = run(laptop.code, "sync")
    assert said.code == 1 and str(laptop.agent) in said.err, said.said
    assert upstream(origin, "agent") == before


def test_a_remote_that_stops_answering_after_refusing_the_push_leaves_the_commits_waiting() -> None:
    up = HeldUpstream({"mine"}, {"theirs"}, set(), {"fetch": [NO_ANSWER]})
    done = in_step.in_step(up)
    assert done.outcome == "offline" and "1 commit(s) of main wait here" in done.said
    assert (up.here, up.there) == ({"mine"}, {"theirs"})
    assert in_step.in_step(up).outcome == "pushed" and up.there >= {"mine", "theirs"}


def test_a_checkout_with_nothing_to_push_says_only_that_the_remote_did_not_answer() -> None:
    done = in_step.in_step(HeldUpstream(set(), set(), set(), {"fetch": [NO_ANSWER]}))
    assert done.outcome == "offline" and done.said.endswith("did not answer (fatal: Could not read from remote repository.)")


def test_a_push_that_loses_the_race_every_round_gives_up_for_now() -> None:
    """Three pushes refused because the other checkout pushed first, each to a remote whose fetch then
    shows nothing new, as one that has yet to catch up with itself does."""
    up = HeldUpstream({"mine"}, set(), set(), {"push": [RACED] * 9})
    done = in_step.in_step(up)
    assert done.outcome in in_step.FAILS and "moved on before each of" in done.said
    assert up.pushes == 3


@pytest.mark.starts_process
def test_a_remote_that_answers_nothing_is_given_up_on_and_the_commit_waits(
        machines: tuple[Machine, Machine, Path], monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> None:
    """A captive portal answers nothing rather than refusing (`in_step.NETWORK_SECONDS`): the push,
    or the fetch where nothing waits, is given up on once that long has passed, with the ssh under
    git and what that ssh started, git itself having ended before it or not."""
    laptop, pc, origin = machines
    before = upstream(origin, "agent")
    monkeypatch.setattr(in_step, "NETWORK_SECONDS", 1)
    for machine in (laptop, pc):
        git(machine.agent, "remote", "set-url", "origin", "ssh://portal.invalid/agent.git")
    ticket(laptop.tickets, "on-the-train")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "file on-the-train")
    for machine, ssh, waits in ((laptop, "sleep 600; :", True), (pc, "sleep 600; :", False), (pc, "sleep 600 >/dev/null & exit 1; :", False)):
        git(machine.agent, "config", "core.sshCommand", ssh)
        said = run(machine.code, "sync")
        assert said.code == 0 and "did not answer (no answer in 1s)" in said.err, said.said
        assert ("1 commit(s) of main wait here" in said.err) == waits, said.said
        awaited("sleep 600")
    assert upstream(origin, "agent") == before


@dataclass(frozen=True)
class SlowLine:
    """The laptop's agent repo behind an ssh that reaches origin at once and holds what git sends until
    the gate opens, keeping a copy of what each connection carried."""

    agent: Path
    gate: Path
    carried: Path

    def committed(self, name: str, size: int) -> None:
        (self.agent / name).write_bytes(random.Random(0).randbytes(size))
        git(self.agent, "add", "-A")
        git(self.agent, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", name)

    def sizes(self) -> list[int]:
        return sorted(path.stat().st_size for path in self.carried.iterdir())

    def opens(self) -> None:
        with open(self.gate, "w"):  # returns once a held connection reads it
            self.gate.unlink()


@pytest.fixture
def slow(machines: tuple[Machine, Machine, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SlowLine:
    laptop, _, origin = machines
    monkeypatch.setattr(in_step, "NETWORK_SECONDS", 1)
    line, ssh = SlowLine(laptop.agent, tmp_path / "gate", tmp_path / "carried"), tmp_path / "ssh"
    os.mkfifo(line.gate)
    line.carried.mkdir()
    ssh.write_text(f'#!/bin/sh\nfor last; do :; done\nout=$(mktemp {line.carried}/XXXXXX)\n{{ [ -p {line.gate} ] && cat {line.gate}; tee "$out"; }} | sh -c "$last"\n')
    ssh.chmod(0o755)
    git(line.agent, "push", "-q", "origin", "main:scratch")
    git(line.agent, "branch", "-q", "--track", "scratch", "origin/scratch")
    git(line.agent, "remote", "set-url", "origin", f"ssh://slow.invalid{origin}/agent.git")
    git(line.agent, "config", "core.sshCommand", str(ssh))
    git(line.agent, "config", "ssh.variant", "simple")
    return line


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_push_still_sending_goes_on_alone_and_takes_what_is_committed_meanwhile(
        machines: tuple[Machine, Machine, Path], slow: SlowLine, awaited: Callable[..., None]) -> None:
    laptop, _, origin = machines
    slow.committed("large", 1_000_000)
    for name in ("second", "third"):
        said = run(laptop.code, "sync")
        assert said.code == 0 and "still being sent" in said.err, said.said
        assert len(slow.sizes()) == 1, "one push at a time"
        slow.committed(name, 100)
    slow.opens()
    awaited("in_step.py")
    assert upstream(origin, "agent") == tip(laptop.agent, "main")
    small, large = slow.sizes()
    assert small < 10_000 and large > 1_000_000
    assert run(laptop.code, "sync") == Run(0, "", "")


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_branch_checked_out_while_another_is_being_sent_is_pushed_beside_it(
        machines: tuple[Machine, Machine, Path], slow: SlowLine, awaited: Callable[..., None]) -> None:
    laptop, _, origin = machines
    slow.committed("large", 1_000_000)
    run(laptop.code, "sync")
    git(laptop.agent, "checkout", "-q", "scratch")
    slow.committed("small", 100)
    run(laptop.code, "sync")
    slow.opens()
    awaited("in_step.py")
    for branch in ("main", "scratch"):
        assert git(origin / "agent.git", "rev-parse", branch).strip() == tip(laptop.agent, branch)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_push_whose_sync_was_stopped_goes_on(machines: tuple[Machine, Machine, Path], slow: SlowLine, awaited: Callable[..., None]) -> None:
    """Ctrl-C ends the sync, whose end of the pusher's output closes before the pusher answers."""
    laptop, _, origin = machines
    slow.committed("large", 1_000_000)
    pusher = subprocess.Popen([sys.executable, in_step.__file__, str(laptop.agent), "main", "origin", "refs/heads/main", "0.5"], stdout=subprocess.PIPE)
    pusher.stdout.close()
    with pytest.raises(subprocess.TimeoutExpired):  # past the moment it answers
        pusher.wait(2)
    slow.opens()
    assert pusher.wait(60) == 0
    awaited()
    assert upstream(origin, "agent") == tip(laptop.agent, "main")


def test_a_sync_whose_push_goes_on_says_so_and_how_the_one_before_it_failed() -> None:
    for before in ("", "remote: too large"):
        done = in_step.in_step(HeldUpstream({"mine"}, set(), set(), {"push": [in_step.Sending(before)]}))
        assert done.outcome == "sending" and done.outcome not in in_step.FAILS
        assert "still being sent to origin" in done.said and (before in done.said) and ("failed" in done.said) == bool(before)


@dataclass
class Line:
    """What a push says and when, on a clock of its own: (second, text) in order, then silence until `ends`."""

    says: list[tuple[float, bytes]]
    ends: float
    now: float = 0
    went_on: list[float] = field(default_factory=list)

    def read(self, seconds: float) -> bytes | None:
        at, text = self.says[0] if self.says else (self.ends, b"")
        if at > self.now + seconds:
            self.now += seconds
            return None
        self.now = max(self.now, at)
        return self.says.pop(0)[1] if self.says else text

    def attended(self) -> str:
        return in_step.attended(self.read, lambda: self.now, 30, lambda: self.went_on.append(self.now))[1]


WRITES = b"Writing objects:  1% (1/100)\r"


@pytest.mark.parametrize("says, ends, given_up, at, went_on", [
    ([(1, WRITES)], 5, "", 5, []),
    ([], 9999, "no answer in 30s", 30, []),
    ([(second, b"waiting for the portal") for second in range(1, 99)], 9999, "no answer in 30s", 30, []),
    ([(second, WRITES) for second in range(1, 3000, 100)], 3100, "", 3100, [30]),
    ([(1, WRITES), (100, WRITES)], 9999, "nothing moved in 300s", 400, [30]),
])
def test_a_push_goes_on_past_its_30_seconds_only_while_it_sends(says: list, ends: float, given_up: str, at: float, went_on: list) -> None:
    line = Line(says, ends)
    assert (line.attended(), line.now, line.went_on) == (given_up, at, went_on)


@dataclass
class HeldPush:
    """A checkout as its pusher asks it: each push answers the next of `pushes`, going on first where
    that says so, and `ahead` the next count of what waits."""

    top: Path
    pushes: list[tuple[bool, int, str]]
    counts: list[int] = field(default_factory=list)
    branch: str = "ticket/lamp"

    def send(self, seconds: float, goes_on: Callable[[], None]) -> subprocess.CompletedProcess:
        slow, code, stderr = self.pushes.pop(0)
        if slow:
            goes_on()
        return subprocess.CompletedProcess(["push"], code, "", stderr)

    def ahead(self) -> int:
        with in_step.pushing(self.top, self.branch) as held:
            assert held, "a commit that found the lock held after this count would wait for nobody"
        return self.counts.pop(0)


def test_a_pusher_that_goes_on_pushes_until_nothing_waits_and_leaves_its_failure_to_the_next(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(in_step, "common_dir", lambda top: top)

    def told(*pushes: tuple[bool, int, str], counts: tuple[int, ...] = ()) -> list:
        up, answers = HeldPush(tmp_path, list(pushes), list(counts)), []
        in_step.pusher(up, 30, answers.append)
        assert not up.pushes and not up.counts
        return answers

    (quick,) = told((False, 0, ""))
    assert quick.returncode == 0
    assert told((True, 0, ""), (True, 0, ""), (False, 0, ""), counts=(2, 1, 0)) == [in_step.Sending()]
    assert told((True, 1, "remote: too large")) == [in_step.Sending()]
    assert told((True, 0, ""), counts=(0,)) == [in_step.Sending("remote: too large")]
    assert told((True, 0, ""), counts=(0,)) == [in_step.Sending()], "a failure is said once"
    with in_step.pushing(tmp_path, HeldPush.branch):
        assert told() == [in_step.Sending()], "another pusher is at it"


def test_a_sync_waits_for_no_pusher_that_goes_on_and_says_why_one_died(monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in's output has closed, and it has nothing else to wait on."""
    def pushed(output: str) -> object:
        monkeypatch.setattr(in_step.subprocess, "Popen", lambda *_, **__: SimpleNamespace(stdout=io.StringIO(output)))
        return in_step.Checkout(Path("/lamp/agent"), "main", "origin", "refs/heads/main").push()

    assert pushed('{"before": "late"}') == in_step.Sending("late")
    for left, why in (("", "it was killed"), ("Traceback:\nOSError: no space\n", "OSError: no space")):
        with pytest.raises(in_step.Failed, match=why):
            pushed(left)


@pytest.mark.starts_process
@pytest.mark.parametrize("branch, linked", [("scratch", True), ("ticket/lamp", False)])
def test_the_hook_pushes_only_the_main_checkout_on_a_branch_other_than_a_ticket_branch(
        machines: tuple[Machine, Machine, Path], tmp_path: Path, branch: str, linked: bool) -> None:
    laptop, _, origin = machines
    at = tmp_path / "beside" if linked else laptop.agent
    if linked:
        git(laptop.agent, "worktree", "add", "-q", "-b", branch, str(at))
    else:
        git(at, "checkout", "-q", "-b", branch)
    git(at, "push", "-q", "-u", "origin", branch)  # tracking a branch, as one pushed once does
    pushed = git(origin / "agent.git", "rev-parse", branch).strip()
    (at / "show").mkdir()
    (at / "show" / "report.md").write_text("## Comments\n\nlanded\n")
    assert commit_with_hooks(at, "report").returncode == 0
    assert git(origin / "agent.git", "rev-parse", branch).strip() == pushed


@pytest.mark.starts_process
def test_an_agent_repo_whose_branch_has_no_upstream_pushes_nothing_and_says_nothing(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, _, origin = machines
    git(laptop.agent, "branch", "--unset-upstream")
    before = upstream(origin, "agent")
    ticket(laptop.tickets, "from-the-laptop")
    said = commit_with_hooks(laptop.agent, "file from-the-laptop")
    assert said.returncode == 0 and said.stderr == "", said.stderr
    assert run(laptop.code, "sync") == Run(0, "", "")
    assert upstream(origin, "agent") == before
    ticket(laptop.tickets, "from-a-bare-shell")
    git(laptop.agent, "add", "-A")
    bare = subprocess.run(["git", "-C", str(laptop.agent), "commit", "-q", "-m", "file from-a-bare-shell"], capture_output=True,
                          text=True, env={**os.environ, "PATH": str(without_tracker(laptop.code))})
    assert bare.returncode == 0 and "post-commit" not in bare.stderr, "no tracker on PATH, and still nothing to say"


@pytest.mark.starts_process
def test_the_sync_hook_in_a_code_repo_pushes_nothing(repo: Path, tmp_path: Path) -> None:
    """A project whose `agent/` is not a repo of its own yet commits its tickets in the code repo,
    and `tracker hook` there installs the sync hook too; only an agent repo pushes on its own."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "main")
    assert run(repo, "hook").code == 0
    before = git(origin, "rev-parse", "main").strip()
    (repo / "README.md").write_text("the repo\n")
    assert commit_with_hooks(repo, "a commit on the code repo's main", "README.md").returncode == 0
    assert git(origin, "rev-parse", "main").strip() == before
    assert run(repo, "sync") == Run(0, "", ""), "only an agent repo is synced, from wherever the command runs"
    assert git(origin, "rev-parse", "main").strip() == before


@pytest.mark.starts_process
def test_a_sync_hook_this_did_not_write_is_left_standing_and_the_rest_installed(repo: Path) -> None:
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    (hooks / "post-commit").write_text("#!/bin/sh\nexit 0\n")
    said = run(repo, "hook")
    assert said.code == 1 and "add `tracker sync --here` to it by hand" in said.err, said.said
    assert (hooks / "post-commit").read_text() == "#!/bin/sh\nexit 0\n"
    assert (hooks / "pre-commit").exists() and (hooks / "post-merge").exists()


def test_an_open_question_holds_done_and_the_agent_branchs_merge_with_it(lamp: Project) -> None:
    """`land-takes-a-round-whole`'s last criterion, through every write that reaches done: the
    question is named, and nothing merges until it is ruled."""
    lamp.ticket("one-flow", "## Questions\n\n- [D1] **Warm at what temperature?** 2700K or 3000K.\n", status="review")
    built(lamp.code, "ticket/one-flow", "main", "the build")
    built(lamp.agent, "ticket/one-flow", "main", "the report")
    merged(lamp.code, "ticket/one-flow")
    for said in (refused(lamp.land, "one-flow"), refused(lamp.land, "one-flow", True, True), lamp.set("one-flow", "status=done")):
        assert "D1 is open, and a done ticket carries no open question" in said, said
        assert not reached(lamp.agent, "ticket/one-flow", "main")
    assert lamp.rule("one-flow", "D1", "2700K") == ""
    assert lamp.land("one-flow").after.status == "done"


def test_a_landing_keeps_what_changed_on_the_ticket_while_its_agent_branch_merged(lamp: Project) -> None:
    """The sync after that merge brings in what the other machine pushed, this ticket's own file among it."""
    path = lamp.ticket("pick-a-format", status="review")
    lamp.code.tips["refs/heads/ticket/pick-a-format"] = lamp.code.tips["refs/heads/main"]
    lamp.report("pick-a-format", "## Comments\n\nTOML it is.\n")
    moved = lambda: lamp.texts.update({path: lamp.texts[path].replace("priority: 1", "priority: 4")})  # noqa: E731
    made = lamp.land("pick-a-format", merge=True, meanwhile=moved)
    assert (made.merging, made.after.status, made.after.meta["priority"]) == (True, "done", 4)
    assert "TOML it is." in lamp.text("pick-a-format")


def test_a_round_with_no_code_merges_its_agent_branch_only_when_told(lamp: Project) -> None:
    """Its code branch committed nothing, so no code merge says the build was read: the agent branch
    waits for --merge, which is refused while a branch that did commit has not merged."""
    lamp.ticket("pick-a-format", status="review")
    lamp.code.tips["refs/heads/ticket/pick-a-format"] = lamp.code.tips["refs/heads/main"]
    notes = built(lamp.agent, "ticket/pick-a-format", "main", "the research")
    made = lamp.land("pick-a-format")
    assert (made.merging, made.after.status) == (False, "review")
    made = lamp.land("pick-a-format", merge=True)
    assert (made.merging, *status_and_ranges(made.after)) == (True, "done", [f"agent@{notes}"])

    lamp.ticket("map-columns", status="review")
    built(lamp.code, "ticket/map-columns", "main", "columns")
    built(lamp.agent, "ticket/map-columns", "main", "report")
    assert "not merged in the code repo" in refused(lamp.land, "map-columns", True)


def test_a_ticket_ruled_alone_is_accepted_in_one_command_as_a_parent_is(lamp: Project) -> None:
    """`land-takes-a-round-whole`'s fourth criterion: once its code has merged on the user's accept,
    `accept` merges the agent branch and writes done, and it refuses what would leave it short."""
    lamp.ticket("one-flow", status="review")
    ranges = [f"{name}@{built(repo, 'ticket/one-flow', 'main', name)}" for name, repo in (("code", lamp.code), ("agent", lamp.agent))]
    assert "not merged in the code repo" in refused(lamp.land, "one-flow", True, True)
    merged(lamp.code, "ticket/one-flow")
    made = lamp.land("one-flow", merge=True, accepting=True)
    assert (made.message, *status_and_ranges(made.after)) == ("one-flow landed", "done", ranges)

    lamp.ticket("lamp-ui", status="review")
    lamp.ticket("map-columns", status="review", parent="lamp-ui")
    built(lamp.code, "lamp-ui", "main", "the ui")
    lamp.code.head = "lamp-ui"
    built(lamp.code, "ticket/map-columns", "lamp-ui", "columns")
    merged(lamp.code, "ticket/map-columns")
    assert "ruled with its parent ticket lamp-ui" in refused(lamp.land, "map-columns", True, True)

    lamp.ticket("dark-mode", status="review")
    for repo in (lamp.code, lamp.agent):
        repo.tips["refs/heads/ticket/dark-mode"] = repo.tips["refs/heads/main"]
    assert "its round built nothing" in refused(lamp.land, "dark-mode", True, True)


def test_a_round_whose_branches_were_deleted_after_their_merge_lands_from_the_merges(lamp: Project) -> None:
    """`land-takes-a-round-whole`'s fifth criterion, read where the round is: the tip each branch
    had is the second parent of the merge whose subject names it."""
    lamp.ticket("one-flow", status="review")
    ranges = []
    for name, repo in (("code", lamp.code), ("agent", lamp.agent)):
        ranges.append(f"{name}@{built(repo, 'ticket/one-flow', 'main', name)}")
        merged(repo, "ticket/one-flow")
        del repo.tips["refs/heads/ticket/one-flow"]
    built(lamp.code, "ticket/one-flow-two", "main", "another flow, whose slug the first's begins")
    merged(lamp.code, "ticket/one-flow-two")
    made = lamp.land("one-flow")
    assert round_told(made) == [("code", True, ranges[0]), ("agent", True, ranges[1])]
    assert status_and_ranges(made.after) == ("done", ranges)

    lamp.ticket("map-columns", status="review")
    assert "fetch it from the worker host first" in refused(lamp.land, "map-columns"), "a round never fetched is said so"


@pytest.mark.starts_process
def test_a_parents_accept_merges_the_agent_branch_of_a_round_it_ran_before_it_had_children(tmp_path: Path) -> None:
    """The accept in git and at the command line. A ticket built alone, then cut into a child for a second
    pass: its own report is on its `ticket/<slug>` agent branch, which no child's landing merges, and the
    accept takes that report in as `land` takes a round's, and writes both tickets in one commit."""
    project = Project(tmp_path / "lamp")
    path = project.ticket("one-flow", status="review")
    project.ticket("map-columns", status="review", parent="one-flow")
    project.report("one-flow", "## Comments\n\nThe first round's report, from before the cut.\n")
    built(project.code, "one-flow", "main", "the flow")
    project.code.head = "one-flow"
    built(project.code, "ticket/map-columns", "one-flow", "the second pass")
    merged(project.code, "ticket/map-columns")
    project.code.head = "main"
    merged(project.code, "one-flow")
    said = run(project.on_disk(), "accept", "one-flow")
    assert said.code == 0, said.said
    assert [(one["slug"], one["status"]) for one in json.loads(said.out)["tickets"]] == [("one-flow", "done"), ("map-columns", "done")]
    agent = project.agent.top
    assert subjects(agent)[:2] == ["one-flow landed, ruled whole", "Merge branch 'ticket/one-flow'"]
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == ["tickets/map-columns.md", "tickets/one-flow.md"]
    assert "The first round's report, from before the cut." in path.read_text()


def test_what_another_session_writes_on_a_child_while_the_parents_agent_branch_merges_is_kept(lamp: Project) -> None:
    lamp.ticket("one-flow", status="review")
    child = lamp.ticket("map-columns", status="review", parent="one-flow")
    built(lamp.agent, "ticket/one-flow", "main", "the first round's notes")
    built(lamp.code, "one-flow", "main", "the flow")
    built(lamp.code, "ticket/map-columns", "one-flow", "the second pass")
    lamp.code.head = "one-flow"
    merged(lamp.code, "ticket/map-columns")
    lamp.code.head = "main"
    merged(lamp.code, "one-flow")
    commented = lamp.texts[child] + "\n## Comments\n\nWritten meanwhile.\n"
    lamp.accept("one-flow", meanwhile=lambda: lamp.texts.update({child: commented}))
    assert lamp.get("map-columns", "status") == "done" and "Written meanwhile." in lamp.text("map-columns")


def test_a_parents_accept_refuses_an_open_question_before_it_merges_its_own_agent_branch(lamp: Project) -> None:
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", "## Questions\n\n- [D1] **Warm?** Or cool.\n", status="review", parent="one-flow")
    built(lamp.agent, "ticket/one-flow", "main", "the first round's notes")
    built(lamp.code, "one-flow", "main", "the flow")
    built(lamp.code, "ticket/map-columns", "one-flow", "the second pass")
    lamp.code.head = "one-flow"
    merged(lamp.code, "ticket/map-columns")
    lamp.code.head = "main"
    merged(lamp.code, "one-flow")
    assert "D1 is open" in refused(lamp.accept, "one-flow")
    assert not reached(lamp.agent, "ticket/one-flow", "main"), "the agent branch waits for an accept that holds"


def test_a_refusal_after_the_agent_branch_merged_says_that_merge_stands(lamp: Project) -> None:
    """The one write a refusal does not leave as it was: the agent branch merges before the ticket's
    `done` is checked against the tree, so the refusal says the merge happened, for `land` and for a
    parent's `accept` alike, and the branch is merged as it says."""
    lamp.ticket("one-flow", status="claimed")  # its report never imported, so done is refused
    built(lamp.code, "ticket/one-flow", "main", "the flow")
    built(lamp.agent, "ticket/one-flow", "main", "notes, and no report")
    merged(lamp.code, "ticket/one-flow")
    said = refused(lamp.land, "one-flow")
    assert "claimed → done" in said and "ticket/one-flow merged into main" in said, said
    assert reached(lamp.agent, "ticket/one-flow", "main")

    lamp.ticket("lamp-ui", status="review")
    lamp.ticket("warm-preset", status="review", parent="lamp-ui")  # in review, and never merged into lamp-ui
    built(lamp.agent, "ticket/lamp-ui", "main", "the first round's notes")
    built(lamp.code, "lamp-ui", "main", "the ui")
    built(lamp.code, "ticket/warm-preset", "lamp-ui", "warm, never merged")
    merged(lamp.code, "lamp-ui")
    said = refused(lamp.accept, "lamp-ui")
    assert "warm-preset" in said and "ticket/lamp-ui merged into main" in said, said
    assert reached(lamp.agent, "ticket/lamp-ui", "main")


def merged_code(tmp_path: Path) -> Project:
    """A round whose code has merged and whose agent branch writes a file, so its landing merges that branch."""
    project = Project(tmp_path / "lamp")
    project.ticket("one-flow", status="review")
    built(project.code, "ticket/one-flow", "main", "the flow")
    merged(project.code, "ticket/one-flow")
    built(project.agent, "ticket/one-flow", "main", "a README", {"README.md": "the worker's words\n"})
    return project


@pytest.mark.starts_process
def test_an_agent_branch_that_does_not_merge_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    """`merge_agent`: a merge that conflicts is refused, and the main checkout never held it."""
    project = merged_code(tmp_path)
    tip = commit(project.agent, "another README", {"README.md": "the main checkout's words\n"})
    said, agent = run(project.on_disk(), "land", "one-flow"), project.agent.top
    assert said.code == 1 and "ticket/one-flow" in said.err and said.out == "", said.said
    assert git(agent, "rev-parse", "HEAD").strip() == tip and not git(agent, "status", "--porcelain", "--untracked-files=no")
    assert (project.tickets / "one-flow.md").read_text() == project.text("one-flow")


@pytest.mark.starts_process
def test_an_agent_branch_merged_past_an_uncommitted_change_in_the_main_checkout_is_refused_with_the_change_intact(tmp_path: Path) -> None:
    """`merge_agent`: the queue lands the merge and leaves a checkout whose uncommitted change is in its
    way off the branch, where a ticket file committed next would land on no branch; so nothing more is written."""
    project = merged_code(tmp_path)
    at, agent = project.on_disk(), project.agent.top
    (agent / "README.md").write_text("words nobody committed\n")
    said = run(at, "land", "one-flow")
    assert said.code == 1 and "could not follow" in said.err and said.out == "", said.said
    assert git(agent, "merge-base", "ticket/one-flow", "main") == git(agent, "rev-parse", "ticket/one-flow")
    assert (agent / "README.md").read_text() == "words nobody committed\n"
    assert (project.tickets / "one-flow.md").read_text() == project.text("one-flow")


@pytest.mark.starts_process
def test_a_write_whose_commit_a_hook_refuses_is_refused_naming_the_command(split: Path) -> None:
    ticket(split / "agent" / "tickets", "one-flow")
    hook = split / "agent" / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    said = run(split, "set", "one-flow", "priority=2")
    assert said.code == 1 and "git commit" in said.err and "failed" in said.err, said.said


def test_a_ticket_branch_sharing_no_history_with_the_branch_it_merges_into_is_refused(lamp: Project) -> None:
    """A branch fetched from another repository, or cut with --orphan, has no fork point, so no range
    can say what it built: nothing is written rather than a range that starts nowhere."""
    lamp.ticket("one-flow", status="claimed")
    orphan = commit(lamp.code, "a history of its own", branch="ticket/one-flow")
    said = refused(lamp.land, "one-flow")
    assert f"{orphan} in {lamp.root} shares no commit with main" in said, said


def test_a_ticket_with_no_round_is_accepted_where_the_rules_let_it_be_done(lamp: Project) -> None:
    """A ticket the user is in the loop for, done at the ruling, with nothing built on a branch."""
    lamp.ticket("real-keys", status="review", **{"needs-user": "true"})
    made = lamp.land("real-keys", merge=True, accepting=True)
    assert (made.after.status, made.message) == ("done", "real-keys accepted, with no round to land")
    lamp.ticket("never-fetched", status="review")
    assert "fetch it from the worker host first" in refused(lamp.land, "never-fetched", True, True), "any other ticket with no round here was built elsewhere"


@pytest.mark.parametrize("reset", [True, False])
def test_a_first_rounds_range_stays_beside_a_later_rounds_only_while_a_branch_holds_it(lamp: Project, reset: bool) -> None:
    """A child's second round, cut from before the first one's merge. Where the parent's branch was
    reset to there too, the first round's commit is on no branch, and a range onto it would refuse
    every done; where it was not, the first round's work stands where it landed."""
    lamp.ticket("one-flow", status="review")
    lamp.ticket("map-columns", status="review", parent="one-flow")
    before = built(lamp.code, "one-flow", "main", "the flow").partition("..")[2]
    lamp.code.head = "one-flow"
    first = built(lamp.code, "ticket/map-columns", "one-flow", "the first round")
    merged(lamp.code, "ticket/map-columns")
    assert status_and_ranges(lamp.land("map-columns").after) == ("review", [f"code@{first}"])
    if reset:
        lamp.code.tips["refs/heads/one-flow"] = before
    second = built(lamp.code, "ticket/map-columns", before, "the second round")
    merged(lamp.code, "ticket/map-columns")
    assert status_and_ranges(lamp.land("map-columns").after) == ("review", [f"code@{second}"] if reset else [f"code@{first}", f"code@{second}"])


@pytest.mark.parametrize("subject, tickets", [
    ("Merge pull request #7 from acme/feature/one-flow", ()),
    ("docs(flow): each step of the flow says what it does", ("map-columns", "one-flow")),
])
def test_a_round_lands_from_the_merge_that_names_it_once_its_branch_is_gone(lamp: Project, subject: str, tickets: tuple[str, ...]) -> None:
    """A team that opens its pull requests from `feature/<slug>`, whose merge GitHub's subject names; and a
    merge shaped like `9c5a0f38`, its subject saying what the branch delivered and its ticket the second of
    two in the trailers, as `f608f5ca` carries them. A newer merge naming a ticket the slug begins is not its."""
    lamp.ticket("one-flow", status="review")
    code = built(lamp.code, "ticket/one-flow", "main", "the flow")
    merged(lamp.code, "ticket/one-flow", subject, tickets)
    built(lamp.code, "ticket/one-flow-extra", "main", "the flow's sequel")
    merged(lamp.code, "ticket/one-flow-extra", "docs(flow): the sequel to one-flow", ["one-flow-extra"])
    for slug in ("one-flow", "one-flow-extra"):
        del lamp.code.tips[f"refs/heads/ticket/{slug}"]
    made = lamp.land("one-flow")
    assert round_told(made) == [("code", True, f"code@{code}")] and status_and_ranges(made.after) == ("done", [f"code@{code}"])


def test_an_empty_assignment_drops_the_field(lamp: Project) -> None:
    lamp.ticket("lamp")
    lamp.ticket("warm", parent="lamp")
    assert lamp.set("warm", "parent=") == "" and "parent" not in lamp.text("warm")


@pytest.mark.starts_process
def test_every_write_leaves_the_ticket_it_wrote_committed(tmp_path: Path) -> None:
    """`land-takes-a-round-whole`'s third criterion: once a write exits 0, its ticket file has no
    change no commit holds, a hand edit it found there included."""
    project = Project(tmp_path / "lamp")
    built(project.code, "ticket/one-flow", "main", "the flow")
    split, agent = project.on_disk(), project.agent.top

    def clean(slug: str, *write: str) -> str:
        said = run(split, *write)
        assert said.code == 0, (write, said.said)
        assert not git(agent, "status", "--porcelain", "--", f"tickets/{slug}.md"), write
        return said.out

    clean("one-flow", "new", "one-flow", "--priority", "2", "--size", "M", "--status", "open")
    path = agent / "tickets" / "one-flow.md"
    path.write_text(path.read_text() + "\n## Questions\n\n- [D1] **Warm?** Or cool.\n")
    (agent / "notes.txt").write_text("somebody else's, staged\n")
    git(agent, "add", "notes.txt")
    clean("one-flow", "set", "one-flow", "status=claimed", "--message", "claim one-flow")
    assert subjects(agent)[0] == "claim one-flow" and "[D1]" in git(agent, "show", "HEAD:tickets/one-flow.md")
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == ["tickets/one-flow.md"]
    assert git(agent, "status", "--porcelain", "--", "notes.txt") == "A  notes.txt\n", "what else was staged stays staged"
    git(agent, "rm", "-q", "--cached", "notes.txt")  # a merge, which `accept` makes below, takes a clean index
    clean("one-flow", "rule", "one-flow", "D1", "warm")
    came = reported(agent, "one-flow", REPORT)
    assert clean("one-flow", "import", "one-flow") == f"one-flow: the report of {came}, its closing comment and 1 question; status: claimed → review\n"
    clean("one-flow", "import", "one-flow")  # which brings nothing in twice
    clean("one-flow", "set", "one-flow", "priority=2")  # as it reads already
    assert f"reports: [{came}]" in path.read_text()
    clean("one-flow", "land", "one-flow")
    git(split, "merge", "-q", "--no-ff", "-m", "the flow merged", "ticket/one-flow")
    clean("one-flow", "rule", "one-flow", "D3", "2700K")
    clean("one-flow", "accept", "one-flow")
    clean("map-columns", "new", "map-columns", "--priority", "2", "--size", "S")
    clean("map-columns", "drop", "map-columns")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
