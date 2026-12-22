# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown", "markdown-it-py[linkify]"]
# ///
"""Checks for the tracker command. Run: uv run test_tracker.py

One seam: the command line, driven in process, with a fixture tracker in a git repo on disk. The
oracle is `/mx:tracker` (SKILL.md: The ticket file, State, The tree, Retire) and the
worker contract (`mx/skills/dispatch/worker-prompt.md`: the questions, the assumptions, `Addressed`),
transcribed here rather than imported, so a rule the command reads differently fails.

Under "properties" at the end sit the executable Properties of
`agent/tickets/ticket-file-contract.md`, P1 to P4 and P6, and P2 and P3 of
`agent/tickets/speculative-first.md`; those tickets are their oracle. The speculative-first ones
enter at the rules the commands call, which read their branches from a commit graph in memory
(`commit_graph`, held to git's answers under "the history"), and the command line runs one case
of each on a real repo. Under "listed repos" near
the end sit P2 and P6 of `agent/tickets/tickets-land-in-listed-repos.md`, and under "landing", last,
what a merge gives a ticket through `land` and `accept`. The corpus beside this file is the
board-orients feature converted to the one-ticket model by hand: real ticket files, the shapes their
writers actually wrote.
"""

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import textwrap
from collections.abc import Callable, Iterator
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, replace
from pathlib import Path

import pytest
from hypothesis import HealthCheck, example, given, settings, strategies as st

import commit_graph
import dispatch
import in_step
import tracker as tr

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


def run(at: Path, *argv: str, given: str = "") -> Run:
    """The command line, run in `at`: the tracker is found from the working directory, as it is for
    an agent typing this in the repo."""
    out, err, before, stdin = io.StringIO(), io.StringIO(), Path.cwd(), sys.stdin
    os.chdir(at)
    sys.stdin = io.StringIO(given)
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = tr.cli(argv)
    finally:
        os.chdir(before)
        sys.stdin = stdin
    return Run(code, out.getvalue(), err.getvalue())


def ticket(tickets: Path, slug: str, body: str = "", **meta: object) -> Path:
    """A ticket file the tracker's rules accept, written as `ticket_text` has it."""
    path = tickets / f"{slug}.md"
    path.write_text(ticket_text(slug, body, **meta))
    return path


def ticket_text(slug: str, body: str = "", **meta: object) -> str:
    """A ticket file's text, with `meta` on its frontmatter and `body` under its brief. The
    frontmatter is written the way `/mx:tracker` writes one, not the way the command does."""
    declared = {"status": "open", "priority": 1, "size": "M", **meta}
    written = "---\n" + "".join(f"{key}: {value}\n" for key, value in declared.items() if value is not None) + "---\n"
    written += f"\n# {slug.replace('-', ' ').capitalize()}\n\n## Brief\n\nWhat {slug} is, cold.\n"
    return written + (f"\n{body.strip()}\n" if body.strip() else "")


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


def initialised(at: Path, branch: str = "main") -> Path:
    """A new repo at `at`, on `branch`, with no commit yet."""
    at.mkdir(parents=True, exist_ok=True)
    git(at, "init", "-q", "-b", branch, ".")
    with (at / ".git" / "config").open("a") as config:  # a check that moves HOME takes the signing key with it
        config.write("[user]\n\temail = checks@example.com\n\tname = checks\n[commit]\n\tgpgsign = false\n")
    return at


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """An empty repo with a tracker in it, one commit deep."""
    initialised(tmp_path)
    (tmp_path / "agent" / "tickets").mkdir(parents=True)
    (tmp_path / "README.md").write_text("the repo\n")
    git(tmp_path, "add", "README.md")
    git(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path


@pytest.fixture
def tickets(repo: Path) -> Path:
    return repo / "agent" / "tickets"


@pytest.fixture
def split(tmp_path: Path) -> Path:
    """The layout a project has: a code repo, and its `agent/` a git repo of its own inside it that
    the code repo ignores. Answers the code repo's root, one commit deep in each."""
    code = tmp_path / "lamp"
    (code / "agent" / "tickets").mkdir(parents=True)
    for at in (code, code / "agent"):
        initialised(at)
    (code / ".gitignore").write_text("/agent/\n")
    (code / "src.txt").write_text("the lamp\n")
    git(code, "add", "-A")
    git(code, "commit", "-q", "-m", "the lamp")
    (code / "agent" / "README.md").write_text("what this repo is planned with\n")
    git(code / "agent", "add", "-A")
    git(code / "agent", "commit", "-q", "-m", "the agent repo")
    return code


def fresh(tickets: Path) -> Path:
    """The tracker emptied: a property's fixtures are function-scoped, so one run of it would
    otherwise file every example's tickets into the same tracker."""
    for path in tickets.glob("*.md"):
        path.unlink()
    return tickets


@pytest.fixture
def corpus(repo: Path, tickets: Path) -> Path:
    """The corpus as a tracker of its own: the reads below walk a tree, which needs a tracker root."""
    for path in corpus_tickets():
        (tickets / path.name).write_text(path.read_text())
    return repo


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


def test_a_ticket_the_rules_accept_is_refused_nothing(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow")
    assert run(repo, "check", "agent/tickets/one-flow.md") == Run(0, "", "")
    mistyped = run(repo, "check", "agent/tickets/one-flw.md")
    assert mistyped.code == 1 and "one-flw.md" in mistyped.err, "a path that is no ticket file is not one refused nothing"


@pytest.mark.parametrize("dropped, written, replacement", [
    ("the spec's status", {"status": "confirmed"}, "a ticket's status is one of"),
    ("a decision ticket's type", {"type": "grilling"}, "`needs-user` says whether the user is in the loop"),
    ("NN numbering", {"blocked-by": "[01]"}, "a reference names the blocking ticket's slug"),
    ("a feature/NN reference", {"blocked-by": "[csv-import/03]"}, "a feature is a ticket now, and a reference names a slug"),
])
def test_a_construct_the_one_ticket_model_drops_is_refused_with_what_replaced_it(
    tickets: Path, repo: Path, dropped: str, written: dict, replacement: str
) -> None:
    ticket(tickets, "one-flow", **written)
    said = run(repo, "check", "agent/tickets/one-flow.md")
    assert said.code == 1, dropped
    assert replacement in said.out, said.said


def test_a_ticket_numbered_the_old_way_is_refused_for_its_name(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    path.rename(tickets / "01-one-flow.md")
    said = run(repo, "check", "agent/tickets/01-one-flow.md")
    assert said.code == 1
    assert "the file is `agent/tickets/<slug>.md`" in said.out


def test_a_spec_is_refused_as_the_top_level_ticket_it_becomes(tickets: Path, repo: Path) -> None:
    (tickets / "csv-import").mkdir()
    ticket(tickets / "csv-import", "spec")
    said = run(repo, "check", "agent/tickets/csv-import/spec.md")
    assert said.code == 1
    assert "becomes a top-level ticket" in said.out


def test_a_ticket_staged_in_a_feature_directory_is_refused_at_the_commit(tickets: Path, repo: Path) -> None:
    """The commit hook reads every ticket file the index holds under the tracker, a directory deep
    too, and the tracker is flat (SKILL.md): a feature directory is the layout it replaced."""
    (tickets / "csv-import").mkdir()
    ticket(tickets / "csv-import", "map-columns")
    git(repo, "add", "-A")
    said = run(repo, "check")
    assert said.code == 1 and "csv-import/map-columns.md:1: " in said.out and "flat" in said.out, said.said


def test_a_ruling_with_no_date_is_refused_rather_than_leaving_the_question_open(tickets: Path, repo: Path) -> None:
    """No reader takes an undated line as a ruling, so the question stays on the board for good."""
    path = ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n  - Ruled: yesterday.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, 'Ruled: yesterday')}: " in said.out
    assert "a ruling is `Ruled <date>: the answer`" in said.out


@pytest.mark.parametrize("shape, said", [
    ("  Ruled 2026-09-21: per bank.", "lazily continuing the question's own line"),
    ("\n     Ruled 2026-09-21: per bank.", "indented under it after a blank line"),
])
def test_a_ruling_that_is_no_bullet_of_its_own_is_refused_rather_than_read_as_the_detail(
    tickets: Path, repo: Path, shape: str, said: str
) -> None:
    """CommonMark folds a line under a bullet into that bullet, so a ruling written without its own
    `- ` lands in the question's detail: the writer sees their answer in the file and every reader
    still shows the question as open. `ticket-file-contract#P1`."""
    path = ticket(tickets, "one-flow", f"## Questions\n\n- [D1] **Ask?** Its detail.\n{shape}\n")
    read = run(repo, "check", str(path))
    assert read.code == 1, said
    assert f"{path}:{line_of(path, 'Ruled 2026-09-21')}: this ruling is no bullet of its own" in read.out, said
    assert "a ruling is `- Ruled <date>: the answer`, under its question" in read.out


def test_a_ruling_bulleted_under_its_question_answers_it(tickets: Path, repo: Path) -> None:
    """The shape every ticket in the tracker writes, and what `tracker rule` writes: the refusal
    above holds only for the ones that are no bullet."""
    ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n  - Ruled 2026-09-21: per bank.\n"
           "- [D2] **Ruled out is prose?** Two ways out.\n  Ruled out: a third, since the suite is slow.\n")
    assert run(repo, "check", "agent/tickets/one-flow.md") == Run(0, "", "")
    read = {q["tag"]: q for q in json.loads(run(repo, "data", "one-flow").out)["tickets"][0]["questions"]}
    assert (read["D1"]["ruled"], read["D1"]["answer"]) == ("2026-09-21", "per bank.")
    assert read["D2"]["ruled"] is None and "Ruled out: a third" in read["D2"]["detail"]


@pytest.mark.parametrize("written, refused", [
    ("Addressed: D1, D2, D3", "`D1` is no comment id"),
    ("Addressed: C1, oh and C4", "`oh and C4` is no comment id"),
    ("Addressed:", "this line names no comment"),
    ("  Addressed: C1", "this line resolves nothing"),
])
def test_a_round_that_resolves_no_comment_is_refused_where_it_was_written(
    tickets: Path, repo: Path, written: str, refused: str
) -> None:
    """The ticket's own incident once more: `Addressed:` names the ids a review page exports, and a
    round that writes the ticket's `Dn` tags there resolves nothing. The page's own reader refuses
    it at render, which is after the commit and after the worker has gone."""
    path = ticket(tickets, "one-flow", f"## Comments\n\nA closing round.\n\n{written}\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, 'Addressed')}: {refused}" in said.out, said.out


def test_the_comments_a_round_resolves_are_read_as_the_review_page_exports_them(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", "## Comments\n\nA closing round.\n\nAddressed: C1, C4\n")
    assert run(repo, "check", str(tickets / "one-flow.md")) == Run(0, "", "")
    assert json.loads(run(repo, "data", "one-flow").out)["tickets"][0]["resolved"] == ["C1", "C4"]


def test_a_stray_bullet_under_questions_is_refused_rather_than_swallowed(tickets: Path, repo: Path) -> None:
    """A bullet above the first question has no question to be read into, and is no refusal."""
    path = ticket(tickets, "one-flow", "## Questions\n\n- Asked after the demo.\n- [D1] **Ask?** Its detail.\n- A note, not a question.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, 'A note, not')}: this bullet is read as part of the question above it" in said.out
    assert f"{path}:{line_of(path, 'Asked after')}:" not in said.out


def test_a_tag_runs_as_one_sequence_across_the_questions_and_the_closing_comments_details(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n## Comments\n\n- [D1] Assumptions\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"tag D1 is already taken, on line {line_of(path, 'Ask?')}" in said.out


@pytest.mark.parametrize("written, refused", [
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
def test_a_frontmatter_field_no_reader_can_read_is_refused(tickets: Path, repo: Path, written: dict, refused: str) -> None:
    path = ticket(tickets, "one-flow", **written)
    said = run(repo, "check", str(path))
    assert said.code == 1 and refused in said.out, said.said


def test_a_file_name_that_is_no_slug_is_refused(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    named = path.rename(tickets / "One_Flow.md")
    said = run(repo, "check", str(named))
    assert said.code == 1 and "is no slug" in said.out
    filed = run(repo, "new", "Saved_Views", "--priority", "2", "--size", "S")
    assert filed.code == 1 and "`Saved_Views` is no slug" in filed.err, filed.said
    assert not (tickets / "Saved_Views.md").exists()


def test_frontmatter_that_is_no_mapping_of_fields_is_refused_at_its_first_line(tickets: Path, repo: Path) -> None:
    """A ticket's frontmatter declares fields (SKILL.md, The ticket file); a YAML list there is read
    as no field at all, and refused where it opens."""
    path = tickets / "one-flow.md"
    path.write_text("---\n- status open\n- priority 1\n---\n\n# One flow\n\n## Brief\n\nWhat one-flow is, cold.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1 and f"{path}:1: " in said.out and "frontmatter" in said.out, said.said


def test_a_refused_field_is_named_on_its_line_past_a_list_written_as_one_item_per_line(tickets: Path, repo: Path) -> None:
    path = tickets / "one-flow.md"
    path.write_text("---\nstatus: open\nrepos:\n  - skilltree\npriority: 1\nsize: M\nparent: map-columns\n---\n\n# One flow\n\n## Brief\n\nWhat one-flow is, cold.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1 and f"{path}:7: `parent: map-columns` names no ticket" in said.out, said.said


def test_a_parent_that_closes_a_cycle_is_refused(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", parent="map-columns")
    ticket(tickets, "map-columns", parent="one-flow")
    said = run(repo, "check", str(tickets / "one-flow.md"))
    assert said.code == 1 and "closes a cycle" in said.out
    read = tr.tracker_of(tickets)
    assert [one.slug for one in tr.descendants("one-flow", read)] == ["map-columns"], "a walk down the tree it closes ends"


def test_the_old_property_stamp_is_refused_with_the_citation_that_replaced_it(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", "## Acceptance criteria\n\n- [ ] Property P3, reviewed: what this slice holds.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert "a property is stated once and cited `<slug>#P<n>`" in said.out


def test_a_session_turn_cited_with_its_quote_before_it_and_none_after_is_refused(tickets: Path, repo: Path) -> None:
    """The ticket's incident: the bullet quoted max's words from the session, then pointed at the
    turn that held the question set without quoting it, and the worker host had no copy of the turn."""
    path = ticket(tickets, "one-flow", (
        "## Decisions\n\n"
        '- **A leading-words worker** (you: "these lists should be leading words"): it carries the\n'
        "  question set as max kept it (session 5309b83a, `turns/02.md`, the `(you, r2)` items).\n"
    ))
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, 'session 5309b83a')}: session 5309b83a's `turns/02.md` is cited with no quote after it" in said.out, said.out


@pytest.mark.parametrize("written, turn", [
    ("Session 5309b83a, `turns/02.md`, holds the set.", "turns/02.md"),
    ("The set is in session `5309b83a`'s `turns/02.md`.", "turns/02.md"),
    ('From session 5309b83a: `turns/02.md` says "keep both", and `turns/05.md` has the rest.', "turns/05.md"),
    ("- The set is in session 5309b83a's `turns/02.md`.\n- The flag is `--mode=\"fast\"`.", "turns/02.md"),
    ('- The set is in session 5309b83a\'s `turns/02.md`.\n- A note that quotes "something else".', "turns/02.md"),
])
def test_a_session_turn_whose_only_quote_belongs_to_something_else_is_refused(
    tickets: Path, repo: Path, written: str, turn: str
) -> None:
    path = ticket(tickets, "one-flow", f"## Decisions\n\n{written}\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, turn)}: session 5309b83a's `{turn}` is cited with no quote after it" in said.out, said.out


@pytest.mark.parametrize("written", [
    'The set is max\'s (session 5309b83a, `turns/02.md`): "which gates never change anything?"',
    "The set is max's, `agent/sessions/5309b83a-1c2d-4e5f-8a9b-0c1d2e3f4a5b/turns/02.md`:\n\n> Which gates never change anything?",
    "- The set is max's (`sessions/5309b83a/turns/02.md`):\n  - “Which gates never change anything?”",
    "The set, from session 5309b83a's `turns/02.md`:\n\n```\n3. Which gates never change anything?\n```",
])
def test_a_session_turn_cited_with_the_quote_beside_it_is_refused_nothing(tickets: Path, repo: Path, written: str) -> None:
    ticket(tickets, "one-flow", f"## Decisions\n\n{written}\n")
    assert run(repo, "check", str(tickets / "one-flow.md")) == Run(0, "", "")


@pytest.mark.parametrize("written", [
    "The next record's path, e.g. `next record: <directory>/turns/11.md`.",
    "```\nsessions/5309b83a/turns/02.md\n```",
])
def test_a_turn_path_that_names_no_session_or_sits_in_a_fence_is_no_citation(tickets: Path, repo: Path, written: str) -> None:
    ticket(tickets, "one-flow", f"## Decisions\n\n{written}\n")
    assert run(repo, "check", str(tickets / "one-flow.md")) == Run(0, "", "")


def test_files_from_two_trackers_in_one_run_are_refused(tickets: Path, repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "elsewhere"
    other.mkdir()
    said = run(repo, "check", str(ticket(tickets, "one-flow")), str(ticket(other, "map-columns")))
    assert said.code == 1 and "one tracker per run" in said.err


def test_a_question_is_read_in_every_shape_a_ticket_file_writes_one_in(tickets: Path, repo: Path) -> None:
    """What the prose allows and the generated check does not draw: a ruling bulleted under its
    question, a detail running over lines, and a second `## Questions` section, which is how a
    worker's questions reach a ticket that already had some."""
    ticket(tickets, "one-flow", """## Questions

- [D1] **Bulleted ruling?** One line.
  - Ruled 2026-09-21: per bank.
- [D2] **A detail over two lines?** It starts here
  and carries on there.
## Comments

The build, on its branch.

## Questions

- [D3] **Appended by the worker?** Under a second heading of its own.
""")
    read = {q["tag"]: q for q in json.loads(run(repo, "data", "one-flow").out)["tickets"][0]["questions"]}
    assert list(read) == ["D1", "D2", "D3"]
    assert read["D1"]["ruled"] == "2026-09-21" and read["D1"]["answer"] == "per bank."
    assert read["D2"]["detail"] == "It starts here and carries on there."
    assert read["D3"]["headline"] == "Appended by the worker?"


def test_an_id_that_names_two_things_is_refused_with_the_line_that_took_it_first(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", "## Questions\n\n- [D1] **One?** Its detail.\n- [D1] **Two?** Its detail.\n")
    said = run(repo, "check", "agent/tickets/one-flow.md")
    assert said.code == 1
    assert f"{path}:{line_of(path, 'Two?')}: tag D1 is already taken, on line {line_of(path, 'One?')}" in said.out, said.out


def test_two_properties_sharing_an_id_are_refused_the_way_two_tags_are(tickets: Path, repo: Path) -> None:
    """An id names one thing for good, and a property is cited by its id from every descendant: two
    properties under one would make every `<slug>#P<n>` citing it ambiguous."""
    path = ticket(tickets, "one-flow", "## Properties\n\n- P1 A preset reads cold.\n- P1 A second one, under the same id.\n")
    said = run(repo, "check", "agent/tickets/one-flow.md")
    assert said.code == 1
    assert f"{path}:{line_of(path, 'A second one')}: property P1 is already taken, on line {line_of(path, 'A preset reads cold')}" in said.out, said.out


def test_a_property_with_no_id_is_refused_at_its_line_since_nothing_could_cite_it(tickets: Path, repo: Path) -> None:
    """A property is `- P<n> <the property>`, cited `<slug>#P<n>` from every descendant (SKILL.md)."""
    path = ticket(tickets, "one-flow", "## Properties\n\n- P1 A preset reads cold.\n- A preset never flickers.\n")
    said = run(repo, "check", "agent/tickets/one-flow.md")
    assert said.code == 1 and f"{path}:{line_of(path, 'never flickers')}: " in said.out and "P<n>" in said.out, said.out


def test_the_check_reads_the_staged_text_and_not_the_worktrees(tickets: Path, repo: Path) -> None:
    """What the commit hook has to hold: the commit is made of the index, so that is what is read."""
    path = ticket(tickets, "one-flow", priority=7)
    git(repo, "add", "-A")
    path.write_text(path.read_text().replace("priority: 7", "priority: 1"))
    said = run(repo, "check")
    assert said.code == 1, "the staged copy is the one being committed"
    assert "`priority: 7` is none of 1, 2, 3, 4, 5" in said.out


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


def test_the_commit_hook_says_so_when_there_is_no_tracker_on_path_rather_than_passing_in_silence(tickets: Path, repo: Path) -> None:
    run(repo, "hook")
    ticket(tickets, "one-flow", priority=7)
    git(repo, "add", "-A")
    bare = {**os.environ, "PATH": str(without_tracker(repo))}
    said = subprocess.run(["git", "-C", str(repo), "commit", "-m", "unchecked"], capture_output=True, text=True, env=bare)
    assert said.returncode == 0, "a missing tool does not block the commit"
    assert "no tracker on PATH" in said.stderr


def test_a_pre_commit_hook_this_did_not_write_is_left_standing(repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 0\n")
    said = run(repo, "hook")
    assert said.code == 1
    assert "add `tracker check` to it by hand" in said.err
    assert hook.read_text() == "#!/bin/sh\nexit 0\n"


# ---- the reads -------------------------------------------------------------


def test_one_field_is_printed_for_a_shell_to_read(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="claimed")
    assert run(repo, "get", "one-flow", "status").out == "claimed\n"
    assert run(repo, "get", "one-flow", "diff").code == 1


def test_the_frontier_is_what_can_be_started_now_in_the_order_it_matters(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="open", priority=2)
    ticket(tickets, "map-columns", status="proposed", priority=1)
    ticket(tickets, "saved-views", status="open", priority=4)
    ticket(tickets, "pick-a-date-library", status="open", priority=1, **{"needs-user": "true"})
    ticket(tickets, "speed-up-tests", status="claimed", priority=1)
    ticket(tickets, "flaky-upload", status="review", priority=1)
    ticket(tickets, "retire-exporter", status="done", priority=1)
    ready, _, waiting = run(repo, "frontier").out.partition("waiting\n")
    assert [line.split()[0] for line in ready.splitlines()] == ["one-flow", "saved-views"], "by priority"
    held = dict(line.split(maxsplit=1) for line in waiting.splitlines())
    assert held.keys() == {"map-columns", "pick-a-date-library", "speed-up-tests", "flaky-upload"}
    assert "waiting for a triage" in held["map-columns"], "a proposal is built once a triage promotes it"
    assert "on the user, who is in the loop for it" in held["pick-a-date-library"]
    assert "claimed, not the frontier's" in held["speed-up-tests"]
    assert "review, not the frontier's" in held["flaky-upload"], "a build waiting on a ruling is nobody's to take up"
    assert "retire-exporter" not in ready + waiting, "a done ticket is off the board's work"


def test_a_blocker_in_review_unblocks_nothing(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="review")
    ticket(tickets, "map-columns", status="open", **{"blocked-by": "[one-flow]"})
    ready, _, waiting = run(repo, "frontier").out.partition("waiting\n")
    assert "map-columns" not in ready and "on one-flow (review)" in waiting, "a dependent never builds on a guess"


def test_the_tracker_as_data_carries_every_construct_a_reader_asks_for(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", """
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
    read = json.loads(run(repo, "data", "one-flow").out)["tickets"][0]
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


def test_a_ticket_on_stdin_is_read_the_same_way_as_one_on_disk(tickets: Path, repo: Path) -> None:
    """How a review page reads a build's assumptions: the ticket's own branch has them, the
    checkout does not."""
    path = ticket(tickets, "one-flow", "## Comments\n\n- [D1] Assumptions\n  - A1 `mx/x.py:1`: the call.\n")
    given = json.loads(run(repo, "data", "-", given=path.read_text()).out)["tickets"][0]
    assert given["assumptions"] == [{"id": 1, "path": "mx/x.py", "line": 1, "text": "the call.",
                                    "at": line_of(path, "A1 `mx/x.py:1`")}]
    for read in (("data", "one-flow"), ("data", str(path))):
        assert json.loads(run(repo, *read).out)["tickets"][0]["assumptions"] == given["assumptions"], read


def test_a_ticket_the_rules_refuse_is_refused_by_every_read_and_not_just_the_check(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", "## Comments\n\n- A1 no anchor here.\n")
    for read in (("data",), ("data", "one-flow"), ("data", str(path)), ("context", "one-flow"), ("frontier",)):
        said = run(repo, *read)
        assert said.code == 1, read
        assert f"one-flow.md:{line_of(path, 'A1 no anchor')}:" in said.err, (read, said.said)


# ---- the writes ------------------------------------------------------------


def test_filing_writes_the_frontmatter_and_the_skeleton_and_leaves_the_body_to_the_agent(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow")
    said = run(repo, "new", "map-columns", "--parent", "one-flow", "--priority", "2", "--size", "M")
    assert said.code == 0 and said.out.strip() == str(tickets / "map-columns.md")
    filed = (tickets / "map-columns.md").read_text()
    assert filed.startswith("---\nstatus: proposed\nparent: one-flow\npriority: 2\nsize: M\n---\n")
    assert "## Brief" in filed and "## Acceptance criteria" in filed and "## Comments" in filed
    assert run(repo, "check", "agent/tickets/map-columns.md").code == 0
    assert run(repo, "new", "map-columns", "--priority", "2", "--size", "M").code == 1, "a slug names one ticket"


def test_a_ticket_filed_with_its_title_and_brief_reads_them_back(tickets: Path, repo: Path) -> None:
    brief = "The importer guesses each column's type.\n\n```\n## not a heading, in a block\n```\n"
    said = run(repo, "new", "map-columns", "--priority", "2", "--size", "M", "--title", "Map the CSV's columns",
               "--brief", "-", given=brief)
    assert said.code == 0, said.err
    read_back = json.loads(run(repo, "data", "map-columns").out)["tickets"][0]
    assert read_back["title"] == "Map the CSV's columns"
    assert read_back["brief"] == " ".join(brief.split()), "the brief, as data joins its lines"
    assert run(repo, "check", "agent/tickets/map-columns.md").code == 0
    missing = run(repo, "new", "other-columns", "--priority", "2", "--size", "M", "--brief", "nowhere.md")
    assert missing.code == 1 and "nowhere.md is no file" in missing.err
    assert not (tickets / "other-columns.md").exists()


def test_a_ticket_filed_with_its_acceptance_criteria_reads_them_back_unmet(tickets: Path, repo: Path) -> None:
    """A script files a ticket whole, its criteria included, in the one commit that files it."""
    (repo / "criteria.md").write_text("- [ ] Each column's type is shown\n- [ ] A wrong guess can be changed\n")
    said = run(repo, "new", "map-columns", "--priority", "2", "--size", "M", "--status", "open",
               "--brief", "-", "--criteria", "criteria.md", given="The importer guesses each column's type.\n")
    assert said.code == 0, said.err
    read_back = json.loads(run(repo, "data", "map-columns").out)["tickets"][0]
    assert [(c["text"], c["met"]) for c in read_back["criteria"]] == [
        ("Each column's type is shown", False), ("A wrong guess can be changed", False)]
    assert run(repo, "check", "agent/tickets/map-columns.md").code == 0
    missing = run(repo, "new", "other-columns", "--priority", "2", "--size", "M", "--criteria", "nowhere.md")
    assert missing.code == 1 and "nowhere.md is no file" in missing.err


def test_filing_a_ticket_under_a_parent_that_is_no_ticket_is_refused(tickets: Path, repo: Path) -> None:
    said = run(repo, "new", "map-columns", "--parent", "nowhere", "--priority", "2", "--size", "M")
    assert said.code == 1 and "names no ticket" in said.err
    assert not (tickets / "map-columns.md").exists()


def test_every_status_transition_the_tracker_defines_is_accepted_and_every_other_is_refused_with_its_rule(
    tickets: Path, repo: Path
) -> None:
    """The whole space, since it is small enough to enumerate. Every ticket here has a branch merged
    into this one, so `done` turns on the transition alone; the merge is its own rule below."""
    for before in STATUSES:
        for after in STATUSES:
            slug = f"t-{before}-{after}"
            path = ticket(tickets, slug, status=before)
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", slug)
            git(repo, "branch", f"ticket/{slug}")  # merged by construction: it points at this tip
            said = run(repo, "set", slug, f"status={after}")
            allowed = before == after or (before, after) in DEFINED
            assert (said.code == 0) is allowed, (before, after, said.said)
            if not allowed:
                rule = said.err.split(f"{slug} {before} → {after}: ")[1]
                assert len(rule.split()) > 6, f"the rule that forbids it is named: {said.err}"
            assert run(repo, "get", slug, "status").out.strip() == (after if allowed else before)


def test_done_waits_for_the_merge_of_what_the_ticket_built(tickets: Path, repo: Path) -> None:
    ticket(tickets, "map-columns", status="review")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "map-columns")
    git(repo, "checkout", "-q", "-b", "ticket/map-columns")
    (repo / "columns.py").write_text("built\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the build")
    git(repo, "checkout", "-q", "main")

    said = run(repo, "set", "map-columns", "status=done")
    assert said.code == 1 and "ticket/map-columns is not merged into main" in said.err
    git(repo, "merge", "-q", "--no-ff", "ticket/map-columns", "-m", "land map-columns")
    assert run(repo, "set", "map-columns", "status=done").code == 0


def test_a_parent_ticket_is_done_once_every_child_ticket_is(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="review")
    children = [ticket(tickets, "map-columns", status="done", parent="one-flow"),
                ticket(tickets, "saved-views", status="review", parent="one-flow")]
    said = run(repo, "set", "one-flow", "status=done")
    assert said.code == 1 and "no branch ticket/one-flow in" in said.err, "one child still waits on a ruling"
    for child in children:
        child.write_text(child.read_text().replace("status: review", "status: done"))
    assert run(repo, "set", "one-flow", "status=done").code == 0


def test_a_write_the_rules_refuse_leaves_the_file_as_it_was(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    before = path.read_text()
    assert run(repo, "set", "one-flow", "blocked-by=[nowhere]").code == 1
    assert run(repo, "set", "one-flow", "priority=9").code == 1
    assert run(repo, "set", "one-flow", "kind=build").code == 1
    appended = run(repo, "set", "one-flow", "priority+=2")
    assert appended.code == 1 and "`priority`" in appended.err, "priority holds one value, so there is no list to append to"
    unknown = run(repo, "set", "one-flow", "status=parked")
    assert unknown.code == 1 and "`status: parked`" in unknown.err, unknown.said
    assert path.read_text() == before
    bare = tickets / "map-columns.md"
    bare.write_text("# Map columns\n\n## Brief\n\nNo frontmatter, written by hand.\n")
    unwritable = run(repo, "set", "map-columns", "priority=2")
    assert unwritable.code == 1 and "frontmatter" in unwritable.err, unwritable.said
    assert bare.read_text() == "# Map columns\n\n## Brief\n\nNo frontmatter, written by hand.\n"


def test_a_range_is_appended_and_lands_away_from_the_status_line(tickets: Path, repo: Path) -> None:
    """Where `diff` goes matters: a ticket branch writes `status` too, and adjacent lines conflict."""
    path = ticket(tickets, "one-flow")
    run(repo, "set", "one-flow", "diff+=4f2a91c..8b3ce07")
    run(repo, "set", "one-flow", "diff+=aaaaaaa..bbbbbbb")
    lines = path.read_text().splitlines()
    assert "diff: [4f2a91c..8b3ce07, aaaaaaa..bbbbbbb]" in lines
    assert lines.index("diff: [4f2a91c..8b3ce07, aaaaaaa..bbbbbbb]") > lines.index("status: open") + 1


def test_a_ruling_goes_under_the_question_it_answers(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", """
## Questions

- [D1] **Retry the upload, or fake the clock?** A retry hides a real slowdown; a fake
  clock makes the test say nothing about timing.
- [D2] **Keep the test in the fast suite?** It takes four seconds either way.
""")
    assert run(repo, "rule", "one-flow", "D1", "fake the clock").code == 0
    read = json.loads(run(repo, "data", "one-flow").out)["tickets"][0]["questions"]
    assert [(q["tag"], q["answer"]) for q in read] == [("D1", "fake the clock"), ("D2", "")]
    assert "  - Ruled " in path.read_text()
    assert run(repo, "rule", "one-flow", "D1", "again").code == 1, "a ruled question is amended in place"
    assert run(repo, "rule", "one-flow", "D9", "nothing").code == 1


# ---- the report ------------------------------------------------------------
# `ticket-file-contract#P7`: a worker writes a report, and the import is the one write that brings
# what it says into the ticket. The shapes are the ticket file's own, so the report is held to them.
# The report reaches the tracker as a commit on the agent repo's `ticket/<slug>` branch, which is
# where a worker commits one; in the one-repo layout of `repo`, that branch is the code repo's own.

def reported(top: Path, slug: str, text: str = "") -> str:
    """`text` committed as `show/<slug>/report.md` on `ticket/<slug>` in the agent repo `top`, as a
    worker's next commit there, the branch cut from the one `top` has out where it is new, and
    nothing checked out: the commit's SHA."""
    prefix = "" if (top / "tickets").is_dir() else "agent/"
    branch = f"refs/heads/ticket/{slug}"
    on = subprocess.run(["git", "-C", str(top), "rev-parse", "-q", "--verify", branch], capture_output=True, text=True).stdout.strip()
    index = {**os.environ, "GIT_INDEX_FILE": str(top / ".git" / f"index-{slug}")}
    plumb = lambda *args, given="": subprocess.run(  # noqa: E731
        ["git", "-C", str(top), *args], input=given, capture_output=True, text=True, env=index, check=True).stdout.strip()
    plumb("read-tree", on or "HEAD")
    blob = plumb("hash-object", "-w", "--stdin", given=text or REPORT)
    plumb("update-index", "--add", "--cacheinfo", f"100644,{blob},{prefix}show/{slug}/report.md")
    commit = plumb("commit-tree", plumb("write-tree"), "-p", on or "HEAD", "-m", "the report")
    plumb("update-ref", branch, commit)
    return commit


REPORT = """## Comments

One preset lands, warm, on `ticket/warm-preset`, unmerged.

- [D2] **Assumptions**
  - A1 `lamp.py:41`: 2700K, since the bulb box says so.

## Questions

- [D3] **Warm at what temperature?** 2700K reads amber on the wall; 3000K is closer to the old bulb.
"""


def read_back(at: Path, slug: str) -> dict:
    return json.loads(run(at, "data", slug).out)["tickets"][0]


def test_a_report_reaches_the_ticket_as_its_comment_its_questions_and_the_review_status(
    tickets: Path, repo: Path
) -> None:
    """The one write a worker's words make. Everything the report says lands where a reader of the
    ticket looks for it, the build waits in `review` from there, and the write is committed with the
    commit the report came from beside it."""
    path = ticket(tickets, "warm-preset", "## Questions\n\n- [D1] **Which socket?** Bayonet or screw.\n\n## Comments\n\nFiled off the kitchen rewire.\n", status="claimed")
    came = reported(repo, "warm-preset")
    said = run(repo, "import", "warm-preset")
    assert said.code == 0, said.said

    read = read_back(repo, "warm-preset")
    assert read["status"] == "review" and read["reports"] == [came]
    assert [(q["tag"], q["headline"]) for q in read["questions"]] == [
        ("D1", "Which socket?"), ("D3", "Warm at what temperature?")]
    assert [(a["id"], a["path"], a["line"]) for a in read["assumptions"]] == [(1, "lamp.py", 41)]
    written = path.read_text()
    assert "Filed off the kitchen rewire." in written, "the ticket's own comments stay"
    assert written.index("## Questions") < written.index("## Comments"), "the sections keep their order"
    assert written.index("2700K, since the bulb box says so") > written.index("## Comments")
    assert not git(repo, "status", "--porcelain", "--", "agent/tickets"), "committed"
    assert git(repo, "log", "-1", "--format=%s") == "warm-preset for review\n"


def test_a_ticket_with_no_questions_section_gains_one_above_its_comments(tickets: Path, repo: Path) -> None:
    ticket(tickets, "warm-preset", status="claimed")
    reported(repo, "warm-preset")
    assert run(repo, "import", "warm-preset").code == 0
    read = read_back(repo, "warm-preset")
    assert [q["tag"] for q in read["questions"]] == ["D2"], "its D2 and D3 are the ticket's first two tags"
    assert [s["heading"] for s in read["sections"]] == ["Brief", "Questions", "Comments"]


def test_a_report_that_raises_no_question_opens_no_section_for_one(tickets: Path, repo: Path) -> None:
    """The ordinary landing: nothing for the user to rule on, and a heading with nothing under it
    would show on the board as a question the ticket asks."""
    path = ticket(tickets, "warm-preset", "## Comments\n\nFiled off the kitchen rewire.\n", status="claimed")
    reported(repo, "warm-preset", "## Comments\n\nIt lands, with nothing to rule on.\n")
    said = run(repo, "import", "warm-preset")
    assert said.code == 0 and "0 questions" in said.out, said.said
    read = read_back(repo, "warm-preset")
    assert [s["heading"] for s in read["sections"]] == ["Brief", "Comments"]
    assert read["status"] == "review" and read["questions"] == []
    assert "Filed off the kitchen rewire." in path.read_text()


def test_each_rounds_report_reaches_the_ticket_once(tickets: Path, repo: Path) -> None:
    """`land-takes-a-round-whole`'s first criterion. A round sent back before its review is
    imported at the resume, so the next round's report lands beside it; a resume whose round wrote
    no report of its own, and a report committed again with the same words (a rebased branch),
    bring nothing in twice. A round's report is read at its boundary, its tip, so one it committed
    twice before then is imported once, as it stands last."""
    path = ticket(tickets, "warm-preset", status="claimed")
    first = reported(repo, "warm-preset")
    assert run(repo, "import", "warm-preset").code == 0
    again = run(repo, "import", "warm-preset")
    assert again.code == 0 and "left none of its own to import" in again.err, again.said
    reported(repo, "warm-preset")  # the same words, in a commit of their own
    assert run(repo, "import", "warm-preset").code == 0
    assert path.read_text().count("One preset lands, warm") == 1

    second = reported(repo, "warm-preset", "## Comments\n\nThe preset dims, too.\n\n## Questions\n\n- [D1] **Dim to what?** Ten or twenty percent.\n")
    said = run(repo, "import", "warm-preset")
    assert said.code == 0, said.said
    read = read_back(repo, "warm-preset")
    assert read["reports"] == [first, second] and read["status"] == "review"
    # the first round's D2 and D3 are the ticket's first two tags, and the second's D1 follows them
    assert [q["tag"] for q in read["questions"]] == ["D2", "D3"]
    assert path.read_text().count("One preset lands, warm") == 1 and path.read_text().count("The preset dims") == 1


def test_a_report_imported_before_reports_were_recorded_is_not_imported_again(tickets: Path, repo: Path) -> None:
    """A ticket whose report reached it before `reports:` was kept: its closing comment stands in
    the ticket word for word, and that is the import."""
    comment = REPORT.split("## Questions")[0].removeprefix("## Comments\n\n").strip()
    path = ticket(tickets, "warm-preset", f"## Comments\n\n{comment}\n", status="review")
    reported(repo, "warm-preset")
    before = path.read_text()
    said = run(repo, "import", "warm-preset")
    assert said.code == 0 and "already carries" in said.err, said.said
    assert path.read_text() == before


def test_the_ids_a_report_defines_are_numbered_past_the_tickets_and_its_mentions_move_with_them(
    tickets: Path, repo: Path
) -> None:
    """`land-takes-a-round-whole`'s second criterion: whatever the worker numbered, every id in the
    ticket is its own. An id the report only mentions is the ticket's, and keeps its number."""
    ticket(tickets, "warm-preset", """
## Questions

- [D3] **Which socket?** Bayonet or screw.

## Comments

- [D4] **Assumptions**
  - A1 `lamp.py:3`: one socket.
""", status="claimed")
    ticket(tickets, "lamp-ui")
    reported(repo, "warm-preset", """## Comments

Warm lands; D3 is still the user's, and D1 below asks the rest, as lamp-ui D1 did; `docs/D1.md` has it.

- [D2] **Assumptions**
  - A1 `lamp.py:41`: 2700K, as D1 assumes until ruled; A2 holds it.
  - A2 `lamp.py:42`: the fade, which A1 needs.

## Questions

- [D1] **Warm at what temperature?** 2700K reads amber.
""")
    assert run(repo, "import", "warm-preset").code == 0
    read = read_back(repo, "warm-preset")
    assert [q["tag"] for q in read["questions"]] == ["D3", "D5"]
    assert [a["id"] for a in read["assumptions"]] == [1, 2, 3]
    written = (tickets / "warm-preset.md").read_text()
    assert "Warm lands; D3 is still the user's, and D5 below asks the rest, as lamp-ui D1 did; `docs/D1.md` has it." in written
    assert "- [D6] **Assumptions**" in written
    assert "A2 `lamp.py:41`: 2700K, as D5 assumes until ruled; A3 holds it." in written
    assert "A3 `lamp.py:42`: the fade, which A2 needs." in written
    assert run(repo, "check", "agent/tickets/warm-preset.md") == Run(0, "", "")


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


@pytest.mark.parametrize("broken, said, refused", BROKEN_REPORTS)
def test_a_report_saying_what_no_reader_can_read_is_refused_at_its_own_line_on_its_branch(
    tickets: Path, repo: Path, broken: str, said: str, refused: str
) -> None:
    path = ticket(tickets, "warm-preset", status="claimed")
    before = path.read_text()
    reported(repo, "warm-preset", broken)
    answer = run(repo, "import", "warm-preset")
    assert answer.code == 1, said
    assert refused in answer.said, answer.said
    assert "ticket/warm-preset:agent/show/warm-preset/report.md:" in answer.said, said
    assert path.read_text() == before, "a refused report writes nothing"


def test_a_report_lands_only_on_a_build_that_is_claimed_or_in_review(tickets: Path, repo: Path) -> None:
    """A ticket ruled back to open, or done already, has no build waiting for a report."""
    path = ticket(tickets, "warm-preset", status="open")
    reported(repo, "warm-preset")
    before = path.read_text()
    said = run(repo, "import", "warm-preset")
    assert said.code == 0 and "warm-preset is open, so the report" in said.err, said.said
    assert path.read_text() == before


def test_a_round_whose_agent_branch_writes_a_ticket_file_is_taken_in_nowhere(split: Path) -> None:
    """`ticket-file-contract#P7` where the orchestrator reads the branch: a worker that wrote a
    ticket file wrote a second copy of one, and nothing of its round reaches the tracker."""
    agent = worker_on(split, "warm-preset")
    staged_report(agent, "warm-preset", REPORT)
    (agent / "tickets" / "warm-preset.md").write_text((agent / "tickets" / "warm-preset.md").read_text() + "\nWritten where no worker writes.\n")
    git(agent, "add", "-A")
    git(agent, "commit", "-q", "--no-verify", "-m", "the report, and a ticket file")
    before = (split / "agent" / "tickets" / "warm-preset.md").read_text()
    for write in ("import", "land"):
        said = run(split, write, "warm-preset")
        assert said.code == 1 and "writes a ticket file" in said.err and "tickets/warm-preset.md" in said.err, said.said
    assert (split / "agent" / "tickets" / "warm-preset.md").read_text() == before


# ---- the report, at the worker's commit ------------------------------------
# The commit hook holds a staged report to what the import would refuse of it, so a worker's commit
# of one is refused while the worker is still there to fix it. The import is the oracle: whatever it
# refuses of a report, the check refuses at the same line.


def worker_on(split: Path, slug: str, body: str = "") -> Path:
    """The agent worktree a worker holds on `ticket/<slug>`, cut after the orchestrator claimed the
    ticket, as dispatch cuts one."""
    ticket(split / "agent" / "tickets", slug, body, status="claimed")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", f"claim {slug}")
    worktree = split.parent / f"lamp-{slug}"
    git(split, "worktree", "add", "-q", str(worktree), "-b", f"ticket/{slug}")
    git(split / "agent", "worktree", "add", "-q", str(worktree / "agent"), "-b", f"ticket/{slug}")
    return worktree / "agent"


def staged_report(agent: Path, slug: str, text: str) -> Path:
    report = agent / "show" / slug / "report.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(text)
    git(agent, "add", str(report.relative_to(agent)))
    return report


def refused_at(said: str, file: str) -> list[tuple[str, str]]:
    """Every (line, message) a run refused in the file whose path ends in `file`."""
    return re.findall(rf"\S*{re.escape(file)}:(\d+): ([^\n]*)", said)


@pytest.mark.parametrize("broken, said, refused", BROKEN_REPORTS)
def test_a_report_the_import_refuses_is_refused_at_the_commit_at_the_same_line(
    split: Path, broken: str, said: str, refused: str
) -> None:
    agent = worker_on(split, "warm-preset")
    staged_report(agent, "warm-preset", broken)
    checked = run(agent, "check")
    git(agent, "commit", "-q", "--no-verify", "-m", "the report")
    imported = run(split, "import", "warm-preset")
    assert checked.code == 1 and imported.code == 1, said
    assert refused in checked.out, checked.said
    assert refused_at(checked.out, "show/warm-preset/report.md") == refused_at(imported.err, "show/warm-preset/report.md"), said


def test_a_report_whose_tags_its_ticket_already_holds_is_taken_at_the_commit(split: Path) -> None:
    """The ticket the worker's index holds carries the report's D3 already: the import numbers it
    past, so the commit is refused nothing for it."""
    agent = worker_on(split, "warm-preset", "## Questions\n\n- [D3] **Which socket?** Bayonet or screw.\n")
    staged_report(agent, "warm-preset", REPORT)
    checked = run(agent, "check")
    assert checked == Run(0, "", ""), checked.said
    git(agent, "commit", "-q", "-m", "the report")
    assert run(split, "import", "warm-preset").code == 0
    assert [q["tag"] for q in read_back(split, "warm-preset")["questions"]] == ["D3", "D5"]


def test_the_commit_hook_refuses_a_workers_report_the_import_would_and_commits_one_it_takes(split: Path) -> None:
    """Both acceptance criteria of `report-checked-before-commit`, through git: the worker's own
    commit, in the agent worktree, under the hook the agent repo has."""
    assert run(split / "agent", "hook").code == 0
    agent = worker_on(split, "warm-preset")
    on_path = {**os.environ, "PATH": f"{Path(tr.__file__).parents[2] / 'bin'}:{os.environ['PATH']}"}
    commit = lambda: subprocess.run(["git", "-C", str(agent), "commit", "-m", "the report"],  # noqa: E731
                                    capture_output=True, text=True, env=on_path)

    report = staged_report(agent, "warm-preset", "## Comments\n\nlanded, as #P2 asks.\n")
    blocked = commit()
    assert blocked.returncode != 0
    assert f"{report}:3: `#P2` names no ticket" in blocked.stdout + blocked.stderr, blocked.stderr

    staged_report(agent, "warm-preset", REPORT)
    landed = commit()
    assert landed.returncode == 0, landed.stdout + landed.stderr
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == ["show/warm-preset/report.md"]


def test_a_report_its_ticket_already_carries_is_not_read_into_it_again(tickets: Path, repo: Path) -> None:
    """A merge of the worker's branch that stopped on a conflict is concluded by a commit, which
    runs the hook with the report staged; by then the import has put the report in its ticket, and
    reading it in a second time would say it all twice."""
    ticket(tickets, "warm-preset", status="claimed")
    reported(repo, "warm-preset")
    assert run(repo, "import", "warm-preset").code == 0
    report = repo / "agent" / "show" / "warm-preset" / "report.md"
    report.parent.mkdir(parents=True)
    report.write_text(REPORT)
    git(repo, "add", "-A")
    assert run(repo, "check") == Run(0, "", "")


# ---- the corpus ------------------------------------------------------------


def test_the_real_ticket_files_of_this_tracker_are_read_whole() -> None:
    """The board-orients feature, converted to the one-ticket model by hand. Its worker wrapped the
    assumption bullets at about a hundred columns, which is how every note on its review page came
    out cut mid-sentence: they read whole here."""
    said = run(CORPUS, "check", *[str(path) for path in corpus_tickets()])
    assert said == Run(0, "", ""), said.said

    read = json.loads(run(CORPUS, "data", str(CORPUS / "board-orients-workflow.md")).out)["tickets"][0]
    assert len(read["assumptions"]) == 12
    assert read["assumptions"][5]["text"] == (
        "a relayed question carries two numberings, the ticket's and the relaying session's, as that "
        "sentence already said before this ticket."
    ), "the note the review page cut at \"the ticket's and\""
    assert all(note["text"].endswith(".") for note in read["assumptions"])
    assert [q["tag"] for q in read["questions"]] == ["D1", "D2", "D3", "D4", "D5"]
    assert all(q["ruled"] == "2026-09-23" for q in read["questions"])


def test_the_corpus_reads_as_one_tree(corpus: Path) -> None:
    """The feature's spec became the top-level ticket and its four tickets its child tickets."""
    read = {one["slug"]: one for one in json.loads(run(corpus, "data").out)["tickets"]}
    assert read["board-orients"]["children"] == [
        "board-orients-property-checks", "board-orients-questions-and-needs-me",
        "board-orients-rows", "board-orients-workflow",
    ]
    assert read["board-orients-workflow"]["ancestors"] == ["board-orients"]
    assert read["board-orients"]["ancestors"] == [] and read["board-orients-rows"]["children"] == []
    assert [p["id"] for p in read["board-orients"]["properties"]] == [f"P{n}" for n in range(1, 12)]
    assert read["board-orients-workflow"]["criteria"][0]["cites"] == ["board-orients#P1"]


# ---- the history -----------------------------------------------------------
# The in-memory commit graphs the properties below hand the rules, held to what git answers for the
# same graph: drawn once, built as a repo with `git fast-import` and as a `commit_graph.Repo`, and
# asked every question of the tracker's History on both.

SUBJECTS = ("built", "Merge branch 'ticket/lamp'", "Merge pull request #7 from owner/feature/one-flow")
BRANCHES = ("refs/heads/main", "refs/heads/one-flow", "refs/heads/ticket/lamp", "refs/remotes/origin/main")


@dataclass(frozen=True)
class Drawn:
    """A commit graph as data: each commit's parents by index, subject and `Ticket:` trailers; the
    commit each branch points at; the branch out."""

    commits: tuple[tuple[tuple[int, ...], str, tuple[str, ...]], ...]
    refs: dict[str, int]
    head: str


@st.composite
def graphs(draw: st.DrawFn) -> Drawn:
    """Graphs with merges, octopus ones among them, unrelated roots, and branches on any commit."""
    commits = []
    for n in range(draw(st.integers(min_value=1, max_value=7))):
        root = n == 0 or draw(st.integers(min_value=0, max_value=5)) == 0
        parents = () if root else tuple(draw(st.lists(st.integers(0, n - 1), min_size=1, max_size=3, unique=True)))
        tickets = tuple(draw(st.lists(st.sampled_from(["lamp", "one-flow"]), max_size=2, unique=True)))
        commits.append((parents, draw(st.sampled_from(SUBJECTS)), tickets))
    at = st.integers(0, len(commits) - 1)
    refs = {"refs/heads/main": draw(at), **draw(st.dictionaries(st.sampled_from(BRANCHES[1:]), at))}
    head = draw(st.sampled_from(sorted(ref.removeprefix("refs/heads/") for ref in refs if ref.startswith("refs/heads/"))))
    return Drawn(tuple(commits), refs, head)


def in_git(at: Path, drawn: Drawn) -> list[str]:
    """The drawn graph as a git repo at `at`, a new one or one whose branches it replaces, and the
    drawn commits' shas in order. Every commit carries the empty tree, and sits on a ref of its own
    under `refs/drawn/`, which no question of the History reads; each is dated by its index, so two
    commits of one content are two commits, as they are in memory."""
    initialised(at)
    stream = ""
    for n, (parents, subject, tickets) in enumerate(drawn.commits):
        message = subject + ("\n\n" + "".join(f"Ticket: {one}\n" for one in tickets) if tickets else "\n")
        stream += f"commit refs/drawn/{n}\nmark :{n + 1}\ncommitter c <c@example.com> {n} +0000\n"
        stream += f"data {len(message.encode())}\n{message}\n"
        stream += "".join(f"{'from' if k == 0 else 'merge'} :{one + 1}\n" for k, one in enumerate(parents))
    for ref, n in drawn.refs.items():
        stream += f"reset {ref}\nfrom :{n + 1}\n\n"
    marks = at / "marks"
    done = subprocess.run(["git", "-C", str(at), "fast-import", "--quiet", "--force", f"--export-marks={marks}"],
                          input=stream, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    git(at, "symbolic-ref", "HEAD", f"refs/heads/{drawn.head}")
    by_mark = dict(line.split() for line in marks.read_text().splitlines())
    return [by_mark[f":{n + 1}"] for n in range(len(drawn.commits))]


def in_memory(drawn: Drawn) -> tuple[commit_graph.Repo, list[str]]:
    repo, shas = commit_graph.Repo(head=drawn.head), []
    for parents, subject, tickets in drawn.commits:
        shas.append(repo.commit(subject, *(shas[one] for one in parents), tickets=tickets))
    repo.refs = {ref: shas[n] for ref, n in drawn.refs.items()}
    return repo, shas


NAMES = st.one_of(st.integers(0, 6), st.sampled_from(["main", "one-flow", "ticket/lamp", "origin/main", "refs/heads/main", "gone"]))


# A merge whose second parent carries a merge of its own, off main's first-parent line, and an
# octopus merge: what a first-parent walk tells from a walk of every parent.
SIDE_MERGED = Drawn((((), "built", ()), ((0,), "built", ()), ((0, 1), SUBJECTS[2], ("one-flow",)),
                     ((0,), "built", ()), ((3, 2), SUBJECTS[1], ("lamp",)), ((4, 1, 3), SUBJECTS[1], ())),
                    {"refs/heads/main": 5, "refs/heads/one-flow": 2}, "main")
# A criss-cross: 3 and 4 each merge 1 and 2, so the two have two best common ancestors.
CRISS_CROSS = Drawn((((), "built", ()), ((0,), "built", ()), ((0,), "built", ()),
                     ((1, 2), SUBJECTS[1], ()), ((2, 1), SUBJECTS[2], ())),
                    {"refs/heads/main": 3, "refs/heads/one-flow": 4}, "one-flow")


@given(drawn=graphs(), pairs=st.lists(st.tuples(NAMES, NAMES), min_size=1, max_size=6),
       bases=st.lists(st.lists(NAMES, min_size=2, max_size=3), min_size=1, max_size=3))
@example(drawn=SIDE_MERGED, pairs=[(2, 5), (3, "one-flow")], bases=[["main", "one-flow"]])
@example(drawn=CRISS_CROSS, pairs=[(1, "main"), ("one-flow", "main")], bases=[["main", "one-flow"], [3, 4]])
@settings(max_examples=20, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_the_in_memory_history_answers_every_question_as_git_does(
    tmp_path_factory: pytest.TempPathFactory, drawn: Drawn, pairs: list[tuple[object, object]], bases: list[list[object]]
) -> None:
    """A name is a commit, by index, or a branch's, which may name nothing; each side is asked with
    its own sha for a commit, and its answers are read back as indices."""
    top = tmp_path_factory.mktemp("drawn")
    real, real_shas = tr.GIT, in_git(top, drawn)
    repo, shas = in_memory(drawn)
    fake = commit_graph.Graphs({top: repo})
    named = lambda one, by: by[one] if isinstance(one, int) and one < len(by) else str(one) if not isinstance(one, int) else "f" * 40  # noqa: E731
    back = {**{sha: n for n, sha in enumerate(real_shas)}, **{sha: n for n, sha in enumerate(shas)}}
    index = lambda sha: back.get(sha, sha)  # noqa: E731

    assert fake.head(top) == real.head(top)
    assert {ref: index(sha) for ref, sha in fake.refs(top).items()} == {ref: index(sha) for ref, sha in real.refs(top).items()}
    for one, other in pairs:
        assert fake.reached(top, named(one, shas), named(other, shas)) == real.reached(top, named(one, real_shas), named(other, real_shas)), (one, other)
    for asked in bases:
        said = real.merge_base(top, *(named(one, real_shas) for one in asked))
        best = repo.best_bases(*(named(one, shas) for one in asked))
        assert (index(said) if said else None) in ({index(one) for one in best} or {None}), asked
        answered = fake.merge_base(top, *(named(one, shas) for one in asked))
        assert (index(answered) if answered else None) in ({index(one) for one in best} or {None}), asked
    for name in ("main", "one-flow", "origin/main", "gone"):
        assert [([index(one) for one in merge.parents], merge.subject, merge.tickets) for merge in fake.merges(top, name)] == \
               [([index(one) for one in merge.parents], merge.subject, merge.tickets) for merge in real.merges(top, name)], name
    for n in range(len(shas)):
        assert fake.has_commit(top, shas[n][:12]) and real.has_commit(top, real_shas[n][:12])
    assert not fake.has_commit(top, "f" * 40) and not real.has_commit(top, "f" * 40)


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
@settings(max_examples=120, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p1_text_in_a_machine_read_part_is_read_whole_however_the_writer_wrapped_it(
    tickets: Path, repo: Path, asked: list, assumed: list, width: int
) -> None:
    """board-orients 10 wrapped its assumptions at about a hundred columns and every note on its
    review page came out cut mid-sentence. Whatever column the writer wrapped at, the text arrives."""
    ticket(fresh(tickets), "one-flow", saying(asking(asked), assuming(assumed), width))
    said = run(repo, "data", "one-flow")
    assert said.code == 0, said.said
    read = json.loads(said.out)["tickets"][0]
    assert [(q["headline"], q["detail"]) for q in read["questions"]] == [(f"{headline}?", f"{detail}.") for headline, detail in asked]
    assert [(a["path"], a["line"], a["text"]) for a in read["assumptions"]] == [(path, line, f"{text}.") for path, line, text in assumed]


# What a writer can leave in a machine-read part that no reader can read, with the rule the refusal
# has to name.
BREAKS = [
    ("assuming", lambda bullet: bullet.replace("`", "", 2), "the review page would drop it"),
    ("asking", lambda bullet: bullet.replace("**", ""), "a question is `- [Dn] **headline** detail`"),
]


@given(asked=ASKED, assumed=ASSUMED, width=WIDTH, breaking=st.sampled_from(BREAKS), which=st.integers(0, 9))
@settings(max_examples=80, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p1_a_machine_read_part_no_reader_can_read_is_refused_with_its_file_and_line(
    tickets: Path, repo: Path, asked: list, assumed: list, width: int, breaking: tuple, which: int
) -> None:
    """The other half of the property: what is not read whole is refused where it was written, never
    dropped in silence."""
    where, mangle, rule = breaking
    written = {"asking": asking(asked), "assuming": assuming(assumed)}
    broken = which % len(written[where])
    written[where][broken] = mangle(written[where][broken])
    path = ticket(fresh(tickets), "one-flow", saying(written["asking"], written["assuming"], width))

    opens = wrapped(written[where][broken], width).splitlines()[0]
    said = run(repo, "check", str(path))
    assert said.code == 1, (opens, said.said)
    assert f"{path}:{line_of(path, opens)}: " in said.out, (opens, said.out)
    assert rule in said.out, (opens, said.out)


@given(status=st.sampled_from(STATUSES), priority=st.sampled_from(PRIORITIES), size=st.sampled_from(SIZES))
@settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p2_every_machine_read_construct_has_one_parser_so_every_read_says_the_same(
    tickets: Path, repo: Path, status: str, priority: int, size: str
) -> None:
    """One parser means no reader can drift from another: the field a shell asks for, the constructs
    the JSON carries whichever way the ticket is handed over, and the line the frontier prints are
    one read."""
    path = ticket(fresh(tickets), "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n"
                  "## Comments\n\n- [D2] Assumptions\n  - A1 `mx/x.py:1`: the call and why.\n",
                  status=status, priority=priority, size=size)
    read = json.loads(run(repo, "data", "one-flow").out)["tickets"][0]
    assert run(repo, "get", "one-flow", "status").out.strip() == read["status"] == status
    assert run(repo, "get", "one-flow", "priority").out.strip() == str(read["priority"]) == str(priority)
    assert run(repo, "get", "one-flow", "size").out.strip() == read["size"] == size
    for handed in (("data", str(path)), ("data", "-")):
        other = json.loads(run(repo, *handed, given=path.read_text()).out)["tickets"][0]
        assert other["questions"] == read["questions"] and other["assumptions"] == read["assumptions"], handed
        assert other["title"] == read["title"] and other["brief"] == read["brief"], handed

    listed = [line.split()[:4] for line in run(repo, "frontier").out.splitlines()]
    assert (["one-flow", status, f"p{priority}", size] in listed) is (status != "done"), listed


# What a second parser of a ticket file looks like in a script: a frontmatter field matched at the
# start of a line, a `## ` heading, a `[Dn]` question, a `- A<n>` assumption, an `NN-` file name.
SECOND_PARSER = re.compile(
    r"\^(?:status|parent|blocked-by|needs-user|close-out|priority|size|diff|gh):"
    r"|\^##\\?s|\^## |\[D\\d|- A\\d|\[0-9\]\[0-9\]-|\\d\\d-"
)
PLUGIN = Path(tr.__file__).parents[2]
# The parser and what checks it; everything else under mx/ goes through the command.
OWNS_THE_PARSER = ("skills/tracker/tracker.py", "skills/tracker/test_tracker.py")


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
@settings(max_examples=60, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p3_a_reference_that_names_no_ticket_or_property_is_refused_with_its_file_and_line(
    tickets: Path, repo: Path, ref: str, naming: tuple
) -> None:
    what, meta, body, told = naming
    ticket(fresh(tickets), "on-the-tracker")
    path = ticket(tickets, "one-flow", body.replace("{slug}", ref), **meta(ref))
    said = run(repo, "check", str(path))
    assert said.code == 1, (what, said.said)
    assert f"{path}:{line_of(path, ref)}: " in said.out, (what, said.out)
    if "--" in ref:  # the one way the drawn words fail to be a slug: two hyphens join no words
        assert told(ref) in said.out, (what, said.out)

    held = ticket(tickets, "one-flow", body.replace("{slug}", "on-the-tracker"), **meta("on-the-tracker"))
    resolves = run(repo, "check", str(held))
    assert (resolves.code == 0) is (what != "a property citation"), "on-the-tracker states no P1"


@given(depth=st.integers(min_value=1, max_value=5))
@settings(max_examples=12, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p4_a_tickets_context_is_its_body_and_every_ancestors_body(
    tickets: Path, repo: Path, depth: int
) -> None:
    """One assembly, in one order: the ticket, then its ancestors as the work widens."""
    fresh(tickets)
    chain = [f"level-{n}" for n in range(depth)]
    for n, slug in enumerate(chain):
        ticket(tickets, slug, f"## Acceptance criteria\n\n- [ ] What {slug} has to hold.\n",
               parent=chain[n - 1] if n else None)
    ticket(tickets, "beside-it", "## Acceptance criteria\n\n- [ ] What beside-it has to hold.\n")

    said = run(repo, "context", chain[-1])
    assert said.code == 0, said.said
    marked = re.findall(r"^## ((?:parent ticket: )?level-\d)$", said.out, re.M)
    assert marked == [chain[-1]] + [f"parent ticket: {slug}" for slug in reversed(chain[:-1])], \
        "the marker says whose body follows, which is what tells a worker its own from its context"
    assert all(f"What {slug} has to hold." in said.out for slug in chain)
    assert "beside-it" not in said.out

    if depth > 1:
        (tickets / f"{chain[0]}.md").unlink()
        gone = run(repo, "context", chain[-1])
        assert gone.code == 1 and "names no ticket" in gone.err


def test_p4_a_close_out_reviews_context_carries_every_other_child_of_its_parent(tickets: Path, repo: Path) -> None:
    """The review one level up judges the tree whole, so its spec is the children its parent was cut
    into, as `tracker new --close-out` files it; a child built alone reads its ancestors and none of
    its siblings. An earlier close-out review is no part of the order: it names a range since
    replaced. A child no reader can read stops the context, as an ancestor does."""
    fresh(tickets)
    ticket(tickets, "lamp-ui", parent=None)
    for slug in ("warm-preset", "cold-preset"):
        ticket(tickets, slug, f"## Acceptance criteria\n\n- [ ] What {slug} has to hold.\n", parent="lamp-ui", status="done")
    ticket(tickets, "lamp-ui-first-review", parent="lamp-ui", status="done", **{"close-out": "true"})
    ticket(tickets, "beside-it")
    filed = run(repo, "new", "lamp-ui-review", "--priority", "1", "--size", "S", "--status", "open",
                "--parent", "lamp-ui", "--close-out")
    assert filed.code == 0, filed.said

    said = run(repo, "context", "lamp-ui-review")
    assert said.code == 0, said.said
    marked = re.findall(r"^## ((?:parent ticket: |child ticket of lamp-ui: )?[a-z-]+)$", said.out, re.M)
    assert marked[:2] == ["lamp-ui-review", "parent ticket: lamp-ui"]
    assert sorted(marked[2:]) == ["child ticket of lamp-ui: cold-preset", "child ticket of lamp-ui: warm-preset"]
    assert all(f"What {slug} has to hold." in said.out for slug in ("warm-preset", "cold-preset"))
    assert "beside-it" not in said.out and "lamp-ui-first-review" not in said.out

    alone = run(repo, "context", "warm-preset")
    assert "child ticket of" not in alone.out and "cold-preset" not in alone.out

    ticket(tickets, "cold-preset", parent="lamp-ui", status="done", **{"needs-user": "maybe"})
    broken = run(repo, "context", "lamp-ui-review")
    assert broken.code == 1 and "`needs-user` is true or false" in broken.out + broken.err, broken.said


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

    ticket(tickets, "one-flow", "Its prototype is agent/prototypes/one-flow/ and its reading agent/research/03-columns.md.", status="done")
    ticket(tickets, "map-columns", parent="one-flow", status="done")
    ticket(tickets, "saved-views", parent="map-columns", status="done")  # a grandchild goes too
    ticket(tickets, "speed-up-tests", **{"blocked-by": "[one-flow]"})
    ticket(tickets, "flaky-upload", "It reads agent/research/06-timing.md.")
    (repo / "agent" / "research" / "06-timing.md").write_text("what a ticket that stays still cites\n")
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
# The commands run in the checkout of main, or of the parent's branch. Beside the tree sits another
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


def tree_graph(tree: list[Leaf], up: bool, nested: bool = False, where: str = "main") -> Drawn:
    """The tree's branches, checked out at `where`. `up` is the parent's branch merged into the
    branch above it."""
    commits: list[tuple[tuple[int, ...], str, tuple[str, ...]]] = []
    def built(subject: str, *parents: int) -> int:
        commits.append((parents, subject, ()))
        return len(commits) - 1

    first = built("first")
    refs = {"refs/heads/main": first}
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
    return Drawn(tuple(commits), refs, where)


def grown(repo: Path, tickets: Path, tree: list[Leaf], parent: str, up: bool, nested: bool = False,
          where: str = "main") -> None:
    """The tree on the tracker and in git, in a repo whose tracker holds nothing yet."""
    for path, text in tree_texts(tickets, tree, parent, nested).items():
        path.write_text(text)
    in_git(repo, tree_graph(tree, up, nested, where))


def held_in_memory(repo: Path, tree: list[Leaf], parent: str, up: bool, nested: bool = False,
                   where: str = "main") -> tr.Tracker:
    """The tree as a tracker read from text, whose rules read its branches from memory. The repo
    stays the layout the rules find the code repo by, from the working directory."""
    tickets = repo / "agent" / "tickets"
    read = tr.tracker_of(tickets, tree_texts(tickets, tree, parent, nested))
    return replace(read, history=commit_graph.Graphs({repo: in_memory(tree_graph(tree, up, nested, where))[0]}))


@pytest.fixture
def in_layout(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """`repo` as the working directory, its layout held still, so a property's examples ask git
    where the repos are once. A check under it writes nothing to the repo, whose git answers
    the scope keeps from the first example to the last."""
    monkeypatch.chdir(repo)
    with tr.held_still():
        yield repo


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
@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p2_a_ticket_is_done_only_where_its_accept_merges_it(
    in_layout: Path, tree: list[Leaf], up: bool, nested: bool, where: str
) -> None:
    """`speculative-first#P2`, over the rule every write of `done` is held to. Every ticket of the
    tree waits in review. The parent is a top-level ticket or a child of `whole-flow`, and the rule
    is read from main or from the parent's own branch, which is where the orchestrator writes a
    leaf's review."""
    tracker = held_in_memory(in_layout, tree, "review", up, nested, where)
    for slug, reached in accepted(tree, up, nested, where).items():
        try:
            tr.refuse_transition(tracker.tickets[slug], "done", tracker)
            refused = ""
        except tr.Refused as no:
            refused = str(no)
        assert (not refused) is reached, (slug, refused)


@pytest.mark.parametrize(("tree", "up", "nested", "where"), [
    ([MERGED, UNMERGED], True, False, "main"),
    ([FIRST, MERGED], True, True, "one-flow"),
])
def test_p2_at_the_command_line_done_is_written_only_where_its_accept_merges_it(
    tickets: Path, repo: Path, tree: list[Leaf], up: bool, nested: bool, where: str
) -> None:
    """`speculative-first#P2` through `set` on a real repo: `done` is attempted on each ticket alone,
    the files put back between attempts. An accept may write `done` on other tickets of the tree
    too, as the parent's does on its children, but only on one whose tip has reached the branch its
    own accept merges into."""
    grown(repo, tickets, tree, "review", up, nested, where)
    written = {path: path.read_text() for path in tickets.glob("*.md")}
    reaching = accepted(tree, up, nested, where)
    assert set(reaching.values()) == {True, False}, "each case holds a ticket done and one refused"
    for slug, reached in reaching.items():
        said = run(repo, "set", slug, "status=done")
        assert (said.code == 0) is reached, (slug, said.said)
        assert run(repo, "get", slug, "status").out.strip() == ("done" if reached else "review"), slug
        done = {other for other in reaching if run(repo, "get", other, "status").out.strip() == "done"}
        assert done <= {other for other, there in reaching.items() if there}, (slug, done)
        for path, text in written.items():
            path.write_text(text)


@given(tree=leaves(("review",)), **TREES)
@example(tree=[FIRST, MERGED], up=False, nested=False, where="one-flow")
@example(tree=[FIRST, MERGED], up=True, nested=True, where="one-flow")
@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p2_a_landing_on_the_parents_branch_leaves_every_child_in_review(
    in_layout: Path, tree: list[Leaf], up: bool, nested: bool, where: str
) -> None:
    """`speculative-first#P2` for the landing, over the trees the refusal side is checked on. A leaf
    is landed from the branch it merges into, the parent's: there it waits in `review` for the
    parent's ruling, as `/mx:tracker`'s State has it, since no child is ruled alone. Merged into the
    parent's branch and seen from main, a leaf carries no merge of its own on main, so its landing
    there writes nothing."""
    tracker = held_in_memory(in_layout, tree, "review", up, nested, where)
    for leaf in tree:
        ticket = tracker.tickets[leaf.slug]
        changes, _ = tr.settled(tracker.history, ticket, tr.round_of(ticket, tracker), where)
        assert changes.get("status", ticket.status) == "review", (leaf, changes)


def test_p2_at_the_command_line_a_landing_on_the_parents_branch_leaves_every_child_in_review(tickets: Path, repo: Path) -> None:
    grown(repo, tickets, [FIRST, UNMERGED], "review", up=False, where="one-flow")
    for leaf in (FIRST, UNMERGED):
        said = run(repo, "land", leaf.slug, "--dry-run")
        assert said.code == 0, (leaf, said.said)
        assert json.loads(said.out)["tickets"][0]["status"] == "review", (leaf, said.err)


@given(tree=leaves(("open", "claimed", "review", "done")))
# a done sibling frees the leaf it blocks
@example(tree=[Leaf("one-flow-0", "done", True), Leaf("one-flow-1", "open", False, ("one-flow-0",))])
@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p3_a_leaf_builds_on_an_unruled_sibling_only_once_it_is_merged(in_layout: Path, tree: list[Leaf]) -> None:
    """`speculative-first#P3` over what the frontier holds back. The parent is being built, so it is
    claimed and off the frontier whatever its leaves say."""
    ready, _ = tr.frontier_of(held_in_memory(in_layout, tree, "claimed", up=False))
    assert {one.slug for one, _ in ready} == startable(tree), tree


def test_p3_at_the_command_line_a_leaf_builds_on_a_sibling_merged_in_review(tickets: Path, repo: Path) -> None:
    tree = [Leaf("one-flow-0", "review", True), Leaf("one-flow-1", "review", False),
            Leaf("one-flow-2", "open", False, ("one-flow-0",)), Leaf("one-flow-3", "open", False, ("one-flow-1",))]
    grown(repo, tickets, tree, "claimed", up=False)
    said = run(repo, "frontier")
    assert said.code == 0, said.said
    ready, _, _ = said.out.partition("waiting\n")
    assert {line.split()[0] for line in ready.splitlines()} == {"one-flow-2"}, said.out


def test_a_finished_tree_a_live_ticket_cites_stays_until_the_citing_one_finishes_too(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", "## Properties\n\n- P1 A ticket is read whole or refused.\n", status="done")
    ticket(tickets, "csv-import", status="done")
    path = ticket(tickets, "map-columns", "## Acceptance criteria\n\n- [ ] `one-flow#P1` holds.\n", status="review",
                  **{"needs-user": "true"})  # done on the ruling, with no branch to merge
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    said = run(repo, "retire")
    assert said.code == 0 and f"one-flow stays: cited at {path}:{line_of(path, 'one-flow#P1')}: one-flow#P1" in said.out
    assert (tickets / "one-flow.md").exists() and "retired csv-import, 1 ticket in all" in said.out

    assert run(repo, "set", "map-columns", "status=done").code == 0
    assert run(repo, "retire").code == 0
    assert not list(tickets.glob("*.md")), "the citing tree and the one it cites leave together"


def test_a_tree_that_landed_unseen_stays_with_its_show_until_the_user_has_looked(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="done", **{"unseen": "true"})
    ticket(tickets, "map-columns", parent="one-flow", status="done", **{"unseen": "true"})
    show = tickets.parent / "show" / "one-flow" / "index.html"
    show.parent.mkdir(parents=True)
    show.write_text("what was built\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    said = run(repo, "retire")
    assert said.code == 0 and "one-flow stays: the user has not looked at one-flow, map-columns" in said.out, said.said
    assert show.exists()

    assert [run(repo, "set", slug, "unseen=").code for slug in ("one-flow", "map-columns")] == [0, 0]
    assert "retired one-flow, 2 tickets in all" in run(repo, "retire").out
    assert not show.exists()


def test_a_done_subtree_leaves_an_open_umbrella_and_a_tree_with_a_ticket_not_done_stays(tickets: Path, repo: Path) -> None:
    """A done child of an umbrella still open leaves on its own, the subtree under it with it; so
    does a done child of a done parent whose other child is still live work, which keeps that
    parent and that child."""
    ticket(tickets, "one-flow", status="claimed")
    ticket(tickets, "map-columns", parent="one-flow", status="done")
    ticket(tickets, "parse-rows", parent="map-columns", status="done")
    ticket(tickets, "csv-import", status="done")
    ticket(tickets, "saved-views", parent="csv-import", status="review")
    ticket(tickets, "export-rows", parent="csv-import", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    said = run(repo, "retire")
    assert said.code == 0 and "csv-import stays: saved-views not done" in said.out, said.said
    assert "retired export-rows, map-columns, 3 tickets in all" in said.out
    assert sorted(path.stem for path in tickets.glob("*.md")) == ["csv-import", "one-flow", "saved-views"]


def test_a_retired_ticket_under_a_retired_parent_is_read_whole_from_history(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="claimed")
    ticket(tickets, "map-columns", parent="one-flow", status="done")
    ticket(tickets, "parse-rows", parent="map-columns", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    assert run(repo, "retire").code == 0
    said = run(repo, "data", "parse-rows")
    assert said.code == 0, said.said
    assert json.loads(said.out)["tickets"][0]["parent"] == "map-columns"


def test_a_done_child_stays_under_a_parent_that_closes_out(tickets: Path, repo: Path) -> None:
    """A close-out review reads every other child of the parent it reviews, and the record that it
    ran is the review ticket itself, done or not; a parent with a branch of its own is being built,
    and its close-out is yet to be filed."""
    ticket(tickets, "one-flow", status="claimed")
    ticket(tickets, "map-columns", parent="one-flow", status="done")
    ticket(tickets, "review-one-flow", parent="one-flow", status="done", **{"close-out": "true"})
    ticket(tickets, "csv-import", status="claimed")
    ticket(tickets, "saved-views", parent="csv-import", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    git(repo, "branch", "csv-import")
    said = run(repo, "retire")
    assert said.code == 0 and "no finished tree to retire" in said.out, said.said
    assert "map-columns stays: one-flow closes out with review-one-flow, which reads every child" in said.out
    assert "review-one-flow stays: one-flow closes out with review-one-flow" in said.out
    assert "saved-views stays: csv-import is being built on its branch csv-import" in said.out


def test_an_edge_reads_a_retired_ticket_only_where_it_was_done_and_only_as_a_blocker(tickets: Path, repo: Path) -> None:
    """A ticket deleted by hand while still open is no retired one, and a parent or a citation never
    names a retired ticket, since retire takes a ticket's tree and every citing tree with it."""
    ticket(tickets, "map-columns", status="done")
    ticket(tickets, "parse-rows", status="open")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    git(repo, "rm", "-q", "agent/tickets/map-columns.md", "agent/tickets/parse-rows.md")
    git(repo, "commit", "-q", "-m", "gone")
    tickets.mkdir(parents=True, exist_ok=True)  # git takes the emptied directories with the last file
    waits = ticket(tickets, "export-rows", **{"blocked-by": "[map-columns, parse-rows]"})
    also = ticket(tickets, "csv-import", **{"blocked-by": "[map-columns]"})
    under = ticket(tickets, "saved-views", parent="map-columns")
    said = run(repo, "check", str(waits), str(also), str(under))
    assert said.code == 1
    assert "`blocked-by: parse-rows` names no ticket" in said.out + said.err
    assert "`blocked-by: map-columns` names no ticket" not in said.out + said.err
    assert "`parent: map-columns` names no ticket" in said.out + said.err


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


def test_a_new_ticket_cannot_take_a_retired_ones_slug(tickets: Path, repo: Path) -> None:
    """An edge onto the retired ticket would wait on the new one."""
    ticket(tickets, "map-columns", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    assert run(repo, "retire").code == 0
    tickets.mkdir(parents=True, exist_ok=True)  # git takes the emptied directories with the last file
    said = run(repo, "new", "map-columns", "--priority", "2", "--size", "S")
    assert said.code == 1 and "retired ticket's slug" in said.out + said.err, said.said
    assert run(repo, "get", "map-columns", "status") == Run(0, "done\n", ""), "a retired ticket is read from the commit before its removal"
    nowhere = run(repo, "get", "parse-rows", "status")
    assert nowhere.code == 1 and "parse-rows" in nowhere.err and nowhere.out == "", nowhere.said


@pytest.mark.parametrize(("count", "subject"), [(3, "retire csv-import, map-columns, one-flow: finished"),
                                                (4, "retire 4 finished trees")])
def test_a_retire_names_up_to_three_trees_in_its_subject_and_counts_more(
    tickets: Path, repo: Path, count: int, subject: str,
) -> None:
    slugs = ["csv-import", "map-columns", "one-flow", "saved-views"][:count]
    for slug in slugs:
        ticket(tickets, slug, status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    assert run(repo, "retire").code == 0
    assert git(repo, "log", "-1", "--format=%s") == subject + "\n"
    if count > 3:
        assert git(repo, "log", "-1", "--format=%b").split() == slugs


@pytest.mark.parametrize("status", ["proposed", "open", "claimed", "review"])
def test_dropping_takes_a_ticket_nothing_shipped_out_and_leaves_no_edge_onto_it(
    tickets: Path, repo: Path, status: str
) -> None:
    """The reject ruling: the file goes, git history keeps it and the reason the commit gives, and
    the tickets that stay are left with no reference that names no ticket."""
    ticket(tickets, "pick-a-date-library", status=status)
    staying = ticket(tickets, "map-columns", **{"blocked-by": "[pick-a-date-library, one-flow]"})
    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")

    said = run(repo, "drop", "pick-a-date-library", "--message", "drop pick-a-date-library: the stdlib covers it")
    assert said.code == 0, said.said
    assert said.out.splitlines() == [
        "+ git rm -q agent/tickets/pick-a-date-library.md",
        "+ drop pick-a-date-library from map-columns's blocked-by",
        "+ git add agent/tickets/map-columns.md",
        "dropped pick-a-date-library",
    ], said.out
    assert not (tickets / "pick-a-date-library.md").exists()
    assert git(repo, "show", "HEAD~1:agent/tickets/pick-a-date-library.md"), "git history keeps the file"
    assert git(repo, "log", "-1", "--format=%s") == "drop pick-a-date-library: the stdlib covers it\n", "and the reason"
    assert git(repo, "show", "--name-only", "--format=", "HEAD").split() == [
        "agent/tickets/map-columns.md", "agent/tickets/pick-a-date-library.md"], "the drop and the edge, in one commit"
    assert not git(repo, "status", "--porcelain"), "and nothing left uncommitted"
    assert run(repo, "get", "map-columns", "blocked-by").out == "one-flow\n", "the edge onto it goes, the others stay"
    assert run(repo, "check", str(staying)).code == 0, "nothing is left naming no ticket"


def test_dropping_a_done_ticket_is_refused_as_retirings(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    said = run(repo, "drop", "one-flow")
    assert said.code == 1 and "`tracker retire` takes it out" in said.err
    assert (tickets / "one-flow.md").exists()


def test_dropping_is_refused_while_a_ticket_that_stays_names_it(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", "## Properties\n\n- P1 A ticket is read whole or refused.\n")
    child = ticket(tickets, "map-columns", parent="one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")

    said = run(repo, "drop", "one-flow")
    assert said.code == 1 and "map-columns names one-flow as its parent ticket" in said.err
    child.unlink()
    citing = ticket(tickets, "saved-views", "## Acceptance criteria\n\n- [ ] `one-flow#P1` holds.\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "one more")
    said = run(repo, "drop", "one-flow")
    assert said.code == 1 and f"{citing}:{line_of(citing, 'one-flow#P1')}: one-flow#P1" in said.err
    assert (tickets / "one-flow.md").exists()


def test_dropping_a_ticket_with_changes_no_commit_holds_is_refused(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    path.write_text(path.read_text() + "\nA line nothing has committed.\n")
    said = run(repo, "drop", "one-flow")
    assert said.code == 1 and "git history is what keeps a file that leaves" in said.err
    assert path.exists()


def test_retiring_a_file_with_changes_no_commit_holds_is_refused_before_anything_moves(tickets: Path, repo: Path) -> None:
    path = ticket(tickets, "one-flow", status="done")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    path.write_text(path.read_text() + "\nA line nothing has committed.\n")
    said = run(repo, "retire")
    assert said.code == 1 and "git history is what keeps a file that leaves" in said.err
    assert path.exists()


def test_a_ticket_read_by_path_is_read_in_the_tracker_its_directory_holds(corpus: Path, tickets: Path) -> None:
    """A path names a file, and the file names a tracker: the ancestry is read from beside it."""
    read = json.loads(run(corpus, "data", str(tickets / "board-orients-workflow.md")).out)["tickets"][0]
    assert read["ancestors"] == ["board-orients"] and read["parent"] == "board-orients"
    missing = run(corpus, "data", str(tickets / "board-orients-nowhere.md"))
    assert missing.code == 1 and "board-orients-nowhere.md" in missing.err and missing.out == "", missing.said


def test_a_write_in_a_project_that_is_no_git_checkout_is_refused_by_name(tmp_path: Path) -> None:
    """Every write is committed, so a project before its `git init` has nowhere to commit one; typed
    from a directory under the project, as an agent types it."""
    tickets = tmp_path / "lamp" / "agent" / "tickets"
    tickets.mkdir(parents=True)
    (deeper := tmp_path / "lamp" / "agent" / "show").mkdir()
    said = run(deeper, "new", "one-flow", "--priority", "2", "--size", "S")
    assert said.code == 1 and str(tickets) in said.err and "git" in said.err, said.said


def test_installing_the_hooks_outside_a_git_checkout_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    """There is no repository for the hooks to go into, and the directory typed in is not one."""
    said = run(tmp_path, "hook")
    assert said.code == 1 and "git" in said.err and said.out == "", said.said
    assert list(tmp_path.iterdir()) == []


def test_a_section_keeps_the_code_the_ticket_fenced_in_it(tickets: Path, repo: Path) -> None:
    """A fence holds a shape the ticket quotes, which is not one of the ticket's own bullets and is
    still the ticket's own words."""
    ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n## Comments\n\n"
                                "```markdown\n- [D1] **A shape it quotes** rather than asks.\n```\n")
    read = json.loads(run(repo, "data", "one-flow").out)["tickets"][0]
    assert [q["tag"] for q in read["questions"]] == ["D1"], "the fenced item is quoted, not asked"
    assert "- [D1] **A shape it quotes** rather than asks." in read["sections"][-1]["text"]


def test_a_citation_the_writer_wrapped_cites_what_it_cited_unwrapped(tickets: Path, repo: Path) -> None:
    """The bullet is the unit a citation is read off, so the column an editor wrapped at cannot
    change which properties a criterion names."""
    ticket(tickets, "one-flow", "## Properties\n\n- P1 One.\n- P2 Two.\n- P3 Three.\n")
    for written in ("- [ ] `one-flow#P1`, `one-flow#P2` and `one-flow#P3` hold.\n",
                    "- [ ] `one-flow#P1`, `one-flow#P2` and\n  `one-flow#P3` hold.\n"):
        path = ticket(tickets, "map-columns", f"## Acceptance criteria\n\n{written}")
        assert run(repo, "check", str(path)) == Run(0, "", ""), written
        read = json.loads(run(repo, "data", "map-columns").out)["tickets"][0]
        assert read["criteria"][0]["cites"] == ["one-flow#P1", "one-flow#P2", "one-flow#P3"], written


def test_a_citation_without_its_slug_is_refused_even_after_one_with_it(tickets: Path, repo: Path) -> None:
    """A property has one citation form, `<slug>#P<n>`: a bare `#P2` does not borrow the slug cited
    before it on the line."""
    ticket(tickets, "one-flow", "## Properties\n\n- P1 One.\n- P2 Two.\n")
    path = ticket(tickets, "map-columns", "## Acceptance criteria\n\n- [ ] `one-flow#P1` and `#P2` hold.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, '#P2')}: `#P2` names no ticket" in said.out, said.out


def test_a_question_no_reader_looks_for_is_refused_rather_than_dropped(tickets: Path, repo: Path) -> None:
    """A whole question list indented by two spaces: every reader of a question looks for it at the
    start of a line, so nothing would see these."""
    path = ticket(tickets, "one-flow", "## Questions\n\n  - [D1] **Ask?** Its detail.\n")
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert f"{path}:{line_of(path, 'Ask?')}: this question is indented" in said.out, said.out


def test_two_files_that_claim_one_slug_are_refused_by_name(tickets: Path, repo: Path) -> None:
    """What the flat layout has no room for, and what the conversion of a two-feature tracker walks
    into: two `spec.md` staged in one commit."""
    (tickets / "csv-import").mkdir()
    (tickets / "saved-views").mkdir()
    for feature in ("csv-import", "saved-views"):
        ticket(tickets / feature, "spec")
    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    said = run(repo, "check")
    assert said.code == 1
    assert said.out.count("two files claim the slug spec") == 2, said.out
    assert "one-flow.md" not in said.out, "a ticket of its own slug is no party to the claim"
    assert said.out.count("a spec is dropped") == 2, "and each is refused as the top-level ticket it becomes"


def test_a_commit_in_a_repo_with_no_tracker_is_refused_nothing(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q", "-b", "main", ".")
    assert run(tmp_path, "check") == Run(0, "", "")


def test_a_list_field_written_as_one_value_is_refused_once(tickets: Path, repo: Path) -> None:
    """A bare scalar is a string, and walking it would refuse the line once per character."""
    path = ticket(tickets, "one-flow", **{"diff": "4f2a91c..8b3ce07"})
    said = run(repo, "check", str(path))
    assert said.code == 1
    assert said.out.splitlines() == [f"{path}:5: `diff: 4f2a91c..8b3ce07` is one value; `diff` is a list, written `diff: [4f2a91c..8b3ce07]`",
                                     "1 file refused"], said.out


def test_a_write_is_not_refused_over_breakage_it_did_not_make(tickets: Path, repo: Path) -> None:
    """A write moves the lines under it, and the refusals the file already carried move with them."""
    path = ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n\n## Comments\n\n- A1 no anchor here.\n")
    assert run(repo, "check", str(path)).code == 1, "the file already says something no reader can read"
    assert run(repo, "set", "one-flow", "diff+=4f2a91c..8b3ce07").code == 0, "which is not this write's doing"
    assert run(repo, "rule", "one-flow", "D1", "keep it").code == 0
    assert "diff: [4f2a91c..8b3ce07]" in path.read_text() and "Ruled " in path.read_text()


def test_a_write_that_would_break_the_file_is_refused_with_what_it_broke(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", "## Questions\n\n- [D1] **Ask?** Its detail.\n")
    said = run(repo, "set", "one-flow", "blocked-by=[nowhere]")
    assert said.code == 1 and "names no ticket" in said.err


def test_the_tracker_is_found_from_wherever_the_command_is_typed(tickets: Path, repo: Path) -> None:
    """An agent types this in the directory it is working in, which is rarely the repo's root."""
    ticket(tickets, "one-flow", status="claimed")
    deeper = repo / "agent" / "show" / "one-flow"
    deeper.mkdir(parents=True)
    assert run(deeper, "get", "one-flow", "status").out == "claimed\n"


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
    assert run(worktree / "agent" / "show", "root").out.strip() == str(tickets), "from inside the agent repo too"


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


def test_a_worker_is_refused_a_write_from_the_worktree_it_holds(split: Path) -> None:
    """`ticket-file-contract#P7` on a local host, where a worker's worktrees are linked worktrees of
    the user's own repos and this command is on its PATH: every read answers with the main
    checkout's copy, so an unrefused write would land there, on no branch of the round and under
    whatever the next ticket commit carries."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "a ticket")
    worktree = split.parent / "lamp-one-flow"
    git(split, "worktree", "add", "-q", str(worktree), "-b", "ticket/one-flow")
    git(split / "agent", "worktree", "add", "-q", str(worktree / "agent"), "-b", "ticket/one-flow")
    report = worktree / "agent" / "show" / "one-flow" / "report.md"
    report.parent.mkdir(parents=True)
    report.write_text("## Comments\n\nit lands.\n")
    live = (tickets / "one-flow.md").read_text()

    writes = [
        ("set", "one-flow", "status=claimed"),
        ("new", "another-flow", "--priority", "2", "--size", "M"),
        ("rule", "one-flow", "D1", "keep it"),
        ("import", "one-flow"),
        ("land", "one-flow"),
        ("accept", "one-flow"),
        ("drop", "one-flow"),
        ("retire",),
    ]
    for at in (worktree, worktree / "agent", report.parent):
        for write in writes:
            said = run(at, *write)
            assert said.code == 1 and "ticket/one-flow is the branch" in said.err, (at, write, said.said)
    assert (tickets / "one-flow.md").read_text() == live, "the live tracker untouched"
    assert not (tickets / "another-flow.md").exists()
    assert run(worktree, "get", "one-flow", "status").out == "open\n", "reading it is still the worker's"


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


def test_a_sibling_built_in_the_agent_repo_alone_frees_nothing_until_it_merges_there(split: Path) -> None:
    """A research child builds in the agent repo only, so its code branch never moves off the
    parent's branch and reads as merged into it; `speculative-first#P3` still holds its dependent
    until the agent side has merged, and the parent's accept waits for it the same way."""
    tickets, agent = split / "agent" / "tickets", split / "agent"
    ticket(tickets, "one-flow", status="review")
    ticket(tickets, "ask-around", status="review", parent="one-flow")
    ticket(tickets, "map-columns", parent="one-flow", **{"blocked-by": "[ask-around]"})
    git(agent, "add", "-A")
    git(agent, "commit", "-q", "-m", "the tree")
    git(split, "branch", "one-flow")
    git(split, "branch", "ticket/ask-around", "one-flow")
    git(agent, "checkout", "-q", "-b", "ticket/ask-around")
    (agent / "research").mkdir()
    (agent / "research" / "ask-around.md").write_text("what they said\n")
    git(agent, "add", "-A")
    git(agent, "commit", "-q", "-m", "the research")
    git(agent, "checkout", "-q", "main")

    def ready() -> str:
        said = run(split, "frontier")
        assert said.code == 0, said.said
        return said.out.partition("waiting\n")[0]

    assert "map-columns" not in ready()
    assert "on ask-around (review)" in run(split, "frontier").out.partition("waiting\n")[2]
    git(split, "merge", "-q", "--no-ff", "-m", "one-flow up", "one-flow")
    assert "ask-around, map-columns neither done" in run(split, "set", "one-flow", "status=done").err
    git(agent, "merge", "-q", "--no-ff", "-m", "ask-around read", "ticket/ask-around")
    assert "map-columns" in ready()
    assert "refused: one-flow review → done: map-columns neither done" in run(split, "set", "one-flow", "status=done").err


def test_done_follows_the_ticket_branch_of_both_repos(split: Path) -> None:
    """A round lands in two repos, and `done` is the accept of the whole of it."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow", status="review")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "a ticket")
    (split / "src.txt").write_text("lit\n")
    git(split, "commit", "-q", "-am", "the code")
    for at in (split, split / "agent"):
        git(at, "checkout", "-q", "-b", "ticket/one-flow")
    (split / "src.txt").write_text("lit, warmly\n")
    git(split, "commit", "-q", "-am", "the build")
    (split / "agent" / "show" / "one-flow").mkdir(parents=True, exist_ok=True)
    (split / "agent" / "show" / "one-flow" / "report.md").write_text("## Comments\n\nit lands.\n")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "the report")
    for at in (split, split / "agent"):
        git(at, "checkout", "-q", "main")

    said = run(split, "set", "one-flow", "status=done")
    assert said.code == 1 and "is not merged into main" in said.err, said.said
    inside = run(split / "agent" / "tickets", "set", "one-flow", "status=done")
    assert inside.code == 1 and "is not merged into main" in inside.err, "the code repo is read from either"
    git(split, "merge", "-q", "--no-ff", "-m", "one-flow landed", "ticket/one-flow")
    said = run(split, "set", "one-flow", "status=done")
    assert said.code == 1 and "is not merged into main" in said.err, "the agent branch is half of it"
    git(split / "agent", "merge", "-q", "--no-ff", "-m", "one-flow landed", "ticket/one-flow")
    assert run(split, "set", "one-flow", "status=done").code == 0


def test_retiring_takes_what_the_ticket_owns_in_the_agent_repo(split: Path) -> None:
    """A ticket writes its links from the code repo's root, `agent/research/...`, and the agent repo
    is rooted one directory down: what it owns is found either way."""
    tickets = split / "agent" / "tickets"
    ticket(tickets, "one-flow", "Its detail is in `agent/research/one-flow.md`, beside `agent/research/rows.md`.", status="done")
    ticket(tickets, "csv-import", "It reads `agent/research/rows.md` too.")
    (split / "agent" / "show" / "one-flow").mkdir(parents=True)
    (split / "agent" / "show" / "one-flow" / "walkthrough").write_text("#!/bin/sh\necho one\n")
    (split / "agent" / "research").mkdir()
    (split / "agent" / "research" / "one-flow.md").write_text("what it found\n")
    (split / "agent" / "research" / "rows.md").write_text("what both read\n")
    git(split / "agent", "add", "-A")
    git(split / "agent", "commit", "-q", "-m", "one-flow, with what it owns")

    (split / "agent" / "show" / "one-flow" / "notes.md").write_text("what it turned on\n")  # untracked
    said = run(split, "retire")
    assert said.code == 0, said.said
    kept = Path.home() / "logs" / "agent" / split.name / "show" / "one-flow" / "notes.md"
    assert kept.is_file(), f"an untracked file leaves to {kept}, under the project's own name"
    kept.unlink()
    for gone in ("tickets/one-flow.md", "show/one-flow/walkthrough", "research/one-flow.md"):
        assert not (split / "agent" / gone).exists(), f"{gone} stayed"
    assert (split / "agent" / "research" / "rows.md").is_file(), "a note a ticket that stays links stays with it"
    assert sorted(git(split / "agent", "show", "--name-only", "--format=%s", "HEAD").split()) == sorted([
        "retire", "one-flow:", "finished", "research/one-flow.md", "show/one-flow/walkthrough", "tickets/one-flow.md"]), \
        "every removal in one commit of its own"


def test_a_range_names_which_of_the_two_repos_it_is_in(tickets: Path, repo: Path) -> None:
    """A round lands in the code repo and in the agent repo, so the ticket carries one range each,
    written together: two appends in one write keep both."""
    ticket(tickets, "one-flow")
    assert run(repo, "set", "one-flow", "diff+=code@4f2a91c..8b3ce07", "diff+=agent@aaaaaaa..bbbbbbb").code == 0
    assert run(repo, "get", "one-flow", "diff").out.split() == ["code@4f2a91c..8b3ce07", "agent@aaaaaaa..bbbbbbb"]
    for refused, says in (("lamp@4f2a91c..8b3ce07", "one per repo"),
                          ("code@ticket/one-flow", "never as a branch name")):
        said = run(repo, "set", "one-flow", f"diff+={refused}")
        assert said.code == 1 and says in said.said, said.said


def test_the_hook_installs_where_git_looks_for_one_from_any_worktree(repo: Path, tmp_path: Path) -> None:
    """One install covers every worktree of the repo, which is where dispatch stages its work."""
    worktree = tmp_path / "beside"
    git(repo, "worktree", "add", "-q", "--detach", str(worktree))
    (worktree / "agent" / "tickets").mkdir(parents=True)
    said = run(worktree, "hook")
    hooks = repo / ".git" / "hooks"
    assert said.out.split() == [str(hooks / name) for name in ("pre-commit", "post-commit", "post-merge")], said.said
    assert all((hooks / name).exists() for name in ("pre-commit", "post-commit", "post-merge"))


def test_every_subcommand_is_in_the_help_the_interface_is_read_from(repo: Path) -> None:
    """`--help` is the reference for the interface, so it is run as a caller runs it."""
    said = subprocess.run([str(Path(tr.__file__).parents[2] / "bin" / "tracker"), "--help"],
                          capture_output=True, text=True, cwd=repo)
    assert said.returncode == 0
    for subcommand in ("check", "get", "data", "context", "frontier", "new", "set", "land", "accept", "rule", "retire", "hook"):
        assert f"• {subcommand} " in said.stdout, subcommand
    assert "usage: tracker" in said.stdout, "the usage line names the command, not the script behind it"


def test_filing_writes_every_field_it_was_given(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow")
    run(repo, "new", "map-columns", "--priority", "3", "--size", "XL", "--status", "open",
        "--needs-user", "--blocked-by", "one-flow")
    read = json.loads(run(repo, "data", "map-columns").out)["tickets"][0]
    assert (read["status"], read["priority"], read["size"]) == ("open", 3, "XL")
    assert read["needs-user"] is True and read["blocked-by"] == ["one-flow"]


def test_a_list_field_is_printed_one_entry_per_line(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", **{"diff": "[4f2a91c..8b3ce07, aaaaaaa..bbbbbbb]"})
    assert run(repo, "get", "one-flow", "diff").out == "4f2a91c..8b3ce07\naaaaaaa..bbbbbbb\n"


def test_a_needs_user_field_is_printed_as_the_file_writes_it(tickets: Path, repo: Path) -> None:
    """A shell compares it against what it reads in the file, never against Python's spelling."""
    ticket(tickets, "one-flow", **{"needs-user": "true"})
    assert run(repo, "get", "one-flow", "needs-user").out == "true\n"


def test_the_check_says_how_many_files_it_refused(tickets: Path, repo: Path) -> None:
    ticket(tickets, "one-flow", priority=7)
    ticket(tickets, "map-columns", priority=7)
    said = run(repo, "check", str(tickets / "one-flow.md"), str(tickets / "map-columns.md"))
    assert said.out.splitlines()[-1] == "2 files refused"


def test_a_staged_deletion_is_not_read_as_a_file(tickets: Path, repo: Path) -> None:
    """Retiring stages removals, and the commit that carries them runs the hook like any other."""
    ticket(tickets, "one-flow")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the ticket")
    git(repo, "rm", "-q", "agent/tickets/one-flow.md")
    assert run(repo, "check") == Run(0, "", "")


def test_a_bullet_a_writer_wrapped_without_indenting_it_is_read_whole(tickets: Path, repo: Path) -> None:
    """CommonMark's lazy continuation: the line under a bullet continues it, indented or not."""
    path = ticket(tickets, "one-flow", "## Comments\n\n- [D1] Assumptions\n  - A1 `mx/x.py:1`: the call and\nwhy it was made.\n")
    read = json.loads(run(repo, "data", str(path)).out)["tickets"][0]
    assert [note["text"] for note in read["assumptions"]] == ["the call and why it was made."]


# ---- listed repos ----------------------------------------------------------
# A project lists the repos its tickets land in beside the code repo and the agent repo, in
# `agent/repos.toml` (`tickets-land-in-listed-repos`, Decisions). The oracle is the TOML each check
# writes and git's own answer about the toy repos it builds.


def a_repo(at: Path, branch: str = "main") -> Path:
    """A repo one commit deep at `at`, on `branch`."""
    return committed(initialised(at, branch), "first")


def committed(at: Path, what: str) -> Path:
    """`at` with one more commit, on the branch it has out."""
    (at / "work.txt").write_text(what + "\n")
    git(at, "add", "-A")
    git(at, "commit", "-q", "-m", what)
    return at


def tip(at: Path, ref: str = "HEAD") -> str:
    return git(at, "rev-parse", ref).strip()


@pytest.fixture
def listed(split: Path) -> Path:
    """The split project with two listed repos: `Backend` nested in it by a relative path and
    integrating on `development`, and `quartz` beside it by an absolute one, integrating on what its
    `origin/HEAD` names. Answers the code repo's root."""
    backend = a_repo(split / "Backend")
    git(backend, "branch", "development")
    quartz = a_repo(split.parent / "quartz")
    git(quartz, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(quartz, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    (split / "agent" / "repos.toml").write_text(
        f'[Backend]\npath = "Backend"\nintegration = "development"\n\n[quartz]\npath = "{quartz}"\n')
    return split


def test_the_repo_list_is_printed_one_repo_a_line_with_its_path_and_trunk(listed: Path) -> None:
    said = run(listed, "repos")
    assert said.code == 0, said.said
    assert said.out.splitlines() == [
        f"Backend\t{(listed / 'Backend').resolve()}\tdevelopment\t",
        f"quartz\t{(listed.parent / 'quartz').resolve()}\tmain\t",
    ], "a relative path is read from the project root, and origin/HEAD fills in the branch the file leaves out"
    assert run(listed / "agent" / "tickets", "repos").out == said.out, "read from anywhere in the project"


def test_a_repo_the_retro_leaves_out_is_listed_like_any_other(listed: Path) -> None:
    before = run(listed, "repos").out
    (listed / "agent" / "repos.toml").write_text(
        (listed / "agent" / "repos.toml").read_text().replace('integration = "development"\n', 'integration = "development"\nretro = false\n'))
    assert run(listed, "repos") == Run(0, before, "")


def test_a_listed_repos_check_is_printed_after_its_trunk(listed: Path) -> None:
    (listed / "agent" / "repos.toml").write_text(
        (listed / "agent" / "repos.toml").read_text().replace('integration = "development"\n', 'integration = "development"\ncheck = "make -C api test"\n'))
    assert run(listed, "repos").out.splitlines() == [
        f"Backend\t{(listed / 'Backend').resolve()}\tdevelopment\tmake -C api test",
        f"quartz\t{(listed.parent / 'quartz').resolve()}\tmain\t",
    ]


def test_a_project_with_no_repo_list_lists_nothing(split: Path) -> None:
    assert run(split, "repos") == Run(0, "", "")


def test_a_listed_repo_at_a_home_relative_path_is_found_there(split: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(split.parent))
    a_repo(split.parent / "jarvis")
    (split / "agent" / "repos.toml").write_text('[jarvis]\npath = "~/jarvis"\nintegration = "main"\n')
    assert run(split, "repos").out == f"jarvis\t{(split.parent / 'jarvis').resolve()}\tmain\t\n"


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
    ("[Backend]\npath = 'nowhere'\nintegration = 'main'\n", "is no git repo's root"),
    ("[Backend]\npath = 'docs'\nintegration = 'main'\n", "is no git repo's root"),
    ("[Backend]\npath = 'Backend'\nintegration = 'release'\n", "integration release is no branch of"),
    ("[Backend]\npath = 'Backend'\n", "has no origin/HEAD to read it from"),
])
def test_a_repo_list_that_cannot_be_read_whole_is_refused_with_the_reason(split: Path, written: str, reason: str) -> None:
    """`docs` is a directory of the code repo, which a git command run there would answer for."""
    a_repo(split / "Backend")
    (split / "docs").mkdir()
    (split / "agent" / "repos.toml").write_text(written)
    said = run(split, "repos")
    assert said.code == 1 and reason in said.err and said.out == "", said.said


def test_a_ticket_names_its_listed_repos_and_every_read_carries_them(listed: Path) -> None:
    tickets = listed / "agent" / "tickets"
    ticket(tickets, "one-flow")
    assert run(listed, "set", "one-flow", "repos+=Backend", "repos+=quartz").code == 0
    assert run(listed, "get", "one-flow", "repos").out.split() == ["Backend", "quartz"]
    assert json.loads(run(listed, "data", "one-flow").out)["tickets"][0]["repos"] == ["Backend", "quartz"]
    said = run(listed, "new", "map-columns", "--priority", "2", "--size", "S", "--repos", "quartz")
    assert said.code == 0, said.said
    assert run(listed, "get", "map-columns", "repos").out == "quartz\n"


def test_a_repo_a_ticket_names_that_the_list_does_not_hold_is_refused_at_its_line(listed: Path) -> None:
    tickets = listed / "agent" / "tickets"
    path = ticket(tickets, "one-flow", status="review", repos="[Backend, Helix]")
    said = run(listed, "check", str(path))
    assert said.code == 1 and f"{path}:{line_of(path, 'repos:')}: `repos: Helix` names no repo" in said.out, said.said
    assert "it lists Backend, quartz" in said.out
    before = path.read_text()
    assert run(listed, "set", "one-flow", "repos+=Unity").code == 1
    done = run(listed, "set", "one-flow", "status=done")
    assert done.code == 1 and "`Helix`" in done.err, "done reads every repo the ticket names, and Helix is none the list holds"
    assert path.read_text() == before


def test_with_no_repo_list_every_repo_a_ticket_names_is_refused(split: Path) -> None:
    path = ticket(split / "agent" / "tickets", "one-flow", repos="[Backend]")
    said = run(split, "check", str(path))
    assert said.code == 1 and "the project lists none at" in said.out, said.said


def test_a_ticket_naming_a_repo_is_refused_with_the_reason_a_broken_list_cannot_be_read(split: Path) -> None:
    (split / "agent" / "repos.toml").write_text("[Backend\n")
    path = ticket(split / "agent" / "tickets", "one-flow", repos="[Backend]")
    said = run(split, "check", str(path))
    assert said.code == 1 and "cannot be read" in said.out and "is not TOML" in said.out, said.said
    assert run(split, "check", str(ticket(split / "agent" / "tickets", "map-columns"))).code == 0, \
        "a ticket naming no listed repo never reads the list"


@given(name=st.sampled_from(["code", "agent", "Backend", "quartz"]) | st.from_regex(r"\A[A-Za-z0-9][A-Za-z0-9_-]{0,11}\Z"))
@settings(max_examples=60, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_p2_every_range_resolves_to_exactly_one_repo(listed: Path, name: str) -> None:
    """`tickets-land-in-listed-repos#P2`: a range is accepted exactly where its repo is `code`,
    `agent` or a name the list holds, and a refusal says a listed name would do."""
    path = ticket(fresh(listed / "agent" / "tickets"), "one-flow", diff=f"[{name}@4f2a91c..8b3ce07]")
    said = run(listed, "check", str(path))
    assert (said.code == 0) is (name in ("code", "agent", "Backend", "quartz")), (name, said.said)
    if said.code:
        assert "names no repo" in said.out and "a repo repos.toml lists" in said.out, said.out


def test_a_range_that_is_no_range_says_a_listed_name_may_carry_it(split: Path) -> None:
    path = ticket(split / "agent" / "tickets", "one-flow", diff="[quartz@main]")
    said = run(split, "check", str(path))
    assert said.code == 1 and "in a repo repos.toml lists by that name" in said.out and "never as a branch name" in said.out, said.said


def in_review(listed: Path, slug: str, status: str = "review", body: str = "", **meta: object) -> Path:
    """A ticket waiting in review, committed in the agent repo, as an accept finds it; or at
    `status`, as a merge finds a ticket whose worker's report was never imported."""
    path = ticket(listed / "agent" / "tickets", slug, body, status=status, **meta)
    git(listed / "agent", "add", "-A")
    git(listed / "agent", "commit", "-q", "-m", slug)
    return path


def test_p6_done_waits_for_a_ranges_last_commit_to_reach_its_repos_trunk(listed: Path) -> None:
    """The dotfiles case: the work was built in quartz on a branch since deleted, and the range is
    recorded by hand. Done is refused until the range's last commit is in quartz's trunk,
    and a merge there counts locally or at origin."""
    quartz = listed.parent / "quartz"
    first = tip(quartz)
    git(quartz, "checkout", "-q", "-b", "media")
    last = tip(committed(quartz, "content media ignored"))
    git(quartz, "checkout", "-q", "main")
    in_review(listed, "quartz-ignores-media", diff=f"[quartz@{first}..{last}]")

    said = run(listed, "set", "quartz-ignores-media", "status=done")
    assert said.code == 1 and f"{last} is not in quartz's trunk main" in said.err, said.said
    git(quartz, "update-ref", "refs/remotes/origin/main", last)
    assert run(listed, "set", "quartz-ignores-media", "status=done").code == 0, "a PR merged at origin counts"


def test_p6_a_local_merge_into_the_trunk_lands_the_range(listed: Path) -> None:
    backend = listed / "Backend"
    first = tip(backend)
    git(backend, "checkout", "-q", "-b", "nps-tests")
    last = tip(committed(backend, "nps tests"))
    git(backend, "checkout", "-q", "main")
    in_review(listed, "nps-tests", diff=f"[Backend@{first}..{last}]")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps-tests into main", "nps-tests")
    said = run(listed, "set", "nps-tests", "status=done")
    assert said.code == 1 and "trunk development" in said.err, "main is not where Backend integrates"
    git(backend, "checkout", "-q", "development")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps-tests landed", "nps-tests")
    assert run(listed, "set", "nps-tests", "status=done").code == 0


def test_p6_a_range_whose_commit_the_repo_does_not_hold_is_refused_as_unfetched(listed: Path) -> None:
    in_review(listed, "nps-tests", diff=f"[Backend@{tip(listed / 'Backend')}..{'a' * 40}]")
    said = run(listed, "set", "nps-tests", "status=done")
    assert said.code == 1 and "is no commit of Backend" in said.err and "fetch it" in said.err, said.said


@pytest.mark.parametrize("own", ["ticket/nps-tests", "nps-tests"])
def test_p6_done_waits_for_the_tickets_branch_in_each_of_its_repos(listed: Path, own: str) -> None:
    """The ticket's own branch in a repo its `repos:` names, `ticket/<slug>`, or a parent ticket's
    branch named by its slug alone, has to be in that repo's trunk."""
    backend = listed / "Backend"
    in_review(listed, "nps-tests", repos="[Backend, quartz]")
    if own == "nps-tests":
        ticket(listed / "agent" / "tickets", "nps-shape", status="done", parent="nps-tests")
    git(backend, "checkout", "-q", "-b", own, "development")
    committed(backend, "nps tests")
    git(backend, "checkout", "-q", "main")

    said = run(listed, "set", "nps-tests", "status=done")
    assert said.code == 1 and f"{own} is not merged into Backend's trunk development" in said.err, said.said
    assert str(backend.resolve()) in said.err
    git(backend, "checkout", "-q", "development")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps-tests landed", own)
    assert run(listed, "set", "nps-tests", "status=done").code == 0


def test_p6_a_child_in_a_listed_repo_waits_for_its_parents_accept_to_reach_the_trunk(listed: Path) -> None:
    """A listed repo is measured as the code repo is: a child of a top-level ticket merged into its
    parent ticket's branch there waits for the parent's accept to bring it to the trunk.
    The range is what refuses here; the ticket branch alone is the check after this one."""
    backend = listed / "Backend"
    git(backend, "branch", "nps", "development")
    git(backend, "checkout", "-q", "-b", "ticket/nps-shape", "nps")
    first, last = tip(backend), tip(committed(backend, "nps shape"))
    git(backend, "checkout", "-q", "nps")
    ticket(listed / "agent" / "tickets", "nps", status="claimed")
    in_review(listed, "nps-shape", parent="nps", repos="[Backend]", diff=f"[Backend@{first}..{last}]")

    said = run(listed, "set", "nps-shape", "status=done")
    assert said.code == 1 and "is not in Backend's trunk development" in said.err, said.said
    git(backend, "merge", "-q", "--no-ff", "-m", "nps-shape into nps", "ticket/nps-shape")
    said = run(listed, "set", "nps-shape", "status=done")
    assert said.code == 1 and "is not in Backend's trunk development" in said.err, said.said
    git(backend, "checkout", "-q", "development")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps landed", "nps")
    assert run(listed, "set", "nps-shape", "status=done").code == 0


def test_p6_a_childs_ticket_branch_alone_is_measured_against_the_branch_above_its_parent(listed: Path) -> None:
    backend = listed / "Backend"
    git(backend, "branch", "nps", "development")
    git(backend, "checkout", "-q", "-b", "ticket/nps-shape", "nps")
    committed(backend, "nps shape")
    git(backend, "checkout", "-q", "nps")
    ticket(listed / "agent" / "tickets", "nps", status="claimed")
    in_review(listed, "nps-shape", parent="nps", repos="[Backend]")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps-shape into nps", "ticket/nps-shape")
    said = run(listed, "set", "nps-shape", "status=done")
    assert said.code == 1 and "ticket/nps-shape is not merged into Backend's trunk development" in said.err, said.said
    git(backend, "checkout", "-q", "development")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps landed", "nps")
    assert run(listed, "set", "nps-shape", "status=done").code == 0


def test_p6_a_parent_waits_for_its_branch_in_a_repo_only_its_children_name(listed: Path) -> None:
    """A child merged into its parent's branch in Backend leaves that work short of Backend's trunk,
    and the parent naming no repo of its own is what carries it there."""
    backend = listed / "Backend"
    git(backend, "branch", "nps", "development")
    git(backend, "checkout", "-q", "-b", "ticket/nps-shape", "nps")
    committed(backend, "nps shape")
    git(backend, "checkout", "-q", "nps")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps-shape into nps", "ticket/nps-shape")
    in_review(listed, "nps")
    ticket(listed / "agent" / "tickets", "nps-shape", status="done", parent="nps", repos="[Backend]")
    said = run(listed, "set", "nps", "status=done")
    assert said.code == 1 and "nps is not merged into Backend's trunk development" in said.err, said.said
    git(backend, "checkout", "-q", "development")
    git(backend, "merge", "-q", "--no-ff", "-m", "nps landed", "nps")
    assert run(listed, "set", "nps", "status=done").code == 0


def test_p6_a_parent_under_a_parent_waits_for_its_branch_to_reach_the_branch_above_it_in_a_listed_repo(listed: Path) -> None:
    """A parent ticket's accept merges its branch into its own parent's branch (`accepted_into`), so
    in Backend, where the ticket above it has a branch too, that branch and not the trunk is what
    `nps` is measured against."""
    backend, tickets = listed / "Backend", listed / "agent" / "tickets"
    git(backend, "branch", "survey", "development")
    git(backend, "checkout", "-q", "-b", "nps", "survey")
    committed(backend, "nps")
    git(backend, "checkout", "-q", "survey")
    ticket(tickets, "survey", status="claimed")
    in_review(listed, "nps", parent="survey")
    ticket(tickets, "nps-shape", status="done", parent="nps", repos="[Backend]")
    said = run(listed, "set", "nps", "status=done")
    assert said.code == 1 and "nps is not merged into survey in Backend" in said.err, said.said
    git(backend, "merge", "-q", "--no-ff", "-m", "nps into survey", "nps")
    assert run(listed, "set", "nps", "status=done").code == 0, "survey reaching the trunk is survey's own accept"


def test_a_ticket_branch_in_a_repo_the_ticket_does_not_name_is_not_read(listed: Path) -> None:
    """P5's other half, read by the done check: a ticket's repos are the ones it names."""
    quartz = listed.parent / "quartz"
    git(quartz, "branch", "ticket/nps-tests")
    git(quartz, "checkout", "-q", "ticket/nps-tests")
    committed(quartz, "unrelated")
    git(quartz, "checkout", "-q", "main")
    in_review(listed, "nps-tests", repos="[Backend]")
    assert run(listed, "set", "nps-tests", "status=done").code == 0


@pytest.mark.parametrize("repos", [None, "[Backend]"])
def test_a_ticket_with_no_code_reaches_done_from_review_on_the_ruling(listed: Path, repos: str | None) -> None:
    """No range and no ticket branch in any of its repos: a decision, or a design built as its
    children, is done on the user's ruling with no `needs-user` to say so."""
    in_review(listed, "pick-a-format", repos=repos)
    said = run(listed, "set", "pick-a-format", "status=done")
    assert said.code == 0, said.said
    assert run(listed, "get", "pick-a-format", "status").out == "done\n"


def test_a_listed_range_answers_for_its_own_repo_and_not_for_a_range_in_the_code_repo(listed: Path) -> None:
    """A range recorded in the code repo with no branch there to read is refused as before, however
    far the ticket's work in a listed repo has landed."""
    quartz = listed.parent / "quartz"
    in_review(listed, "nps-tests", diff=f"[code@{'a' * 7}..{'b' * 7}, quartz@{tip(quartz)}..{tip(quartz)}]")
    said = run(listed, "set", "nps-tests", "status=done")
    assert said.code == 1 and "no branch ticket/nps-tests in" in said.err, said.said


def test_a_ticket_with_no_code_still_waits_for_its_children(listed: Path) -> None:
    in_review(listed, "one-flow")
    ticket(listed / "agent" / "tickets", "map-columns", status="review", parent="one-flow")
    said = run(listed, "set", "one-flow", "status=done")
    assert said.code == 1 and "map-columns not done" in said.err, said.said


# ---- landing ---------------------------------------------------------------
# What a merge gives a ticket, as `land` and `accept` write it. The oracle is `/mx:tracker`'s State
# (review waits for the ruling; done is the work on the branch the accept merges it into) and the
# history each check writes: a round is one commit per branch, so its range is that commit's parent
# and the commit, read with git before anything merges.


def printed(at: Path, *argv: str) -> tuple[Run, dict]:
    """`tracker <argv>` run in `at`, and the JSON it printed, empty where it printed none."""
    said = run(at, *argv)
    return said, json.loads(said.out) if said.out else {}


def built(top: Path, branch: str, start: str, what: str) -> str:
    """`branch` cut from `start` in `top` with one commit on it, `top` left on the branch it had
    out: the range that commit is, `<start's commit>..<the commit>`."""
    had = git(top, "branch", "--show-current").strip()
    git(top, "checkout", "-q", "-b", branch, start)
    (top / f"{branch.replace('/', '-')}.txt").write_text(what + "\n")  # a file of its own, so no two merges conflict
    git(top, "add", f"{branch.replace('/', '-')}.txt")
    git(top, "commit", "-q", "-m", what)
    git(top, "checkout", "-q", had)
    return f"{tip(top, f'{branch}~1')}..{tip(top, branch)}"


def merged(top: Path, branch: str) -> None:
    """`branch` merged --no-ff into the branch `top` has out, as the orchestrator merges a round, so
    the merge commit is there for `land` to find the range by."""
    git(top, "merge", "-q", "--no-ff", "-m", f"{branch} merged", branch)


def subjects(top: Path) -> list[str]:
    return git(top, "log", "--format=%s").splitlines()


def test_a_round_waits_in_review_until_every_branch_has_merged_and_then_lands_with_a_range_in_each_repo(split: Path) -> None:
    agent = split / "agent"
    path = in_review(split, "one-flow", status="claimed")
    code, notes = built(split, "ticket/one-flow", "main", "the build"), built(agent, "ticket/one-flow", "main", "the report")

    said, read = printed(split, "land", "one-flow")
    assert said.code == 0, said.said
    assert read["tickets"][0]["status"] == "review" and read["tickets"][0]["diff"] == [], "a range waits for its merge"
    assert [(one["repo"], one["merged"], one["range"]) for one in read["round"]] == [
        ("code", False, f"code@{code}"), ("agent", False, f"agent@{notes}")], "and the round says what it would be"
    assert subjects(agent)[0] == "one-flow for review"

    merged(split, "ticket/one-flow")
    before, agent_tip = path.read_text(), tip(agent)
    said, read = printed(split, "land", "one-flow", "--dry-run")
    assert read["merging"] is True and read["merged"] is False, "the code side merged, so the agent branch would follow"
    assert path.read_text() == before and tip(agent) == agent_tip, "a dry run merges nothing and writes nothing"

    said, read = printed(split, "land", "one-flow")
    assert said.code == 0, said.said
    assert read["merging"] is True and read["merged"] is True
    assert read["tickets"][0]["diff"] == [f"code@{code}", f"agent@{notes}"], "the same ranges after the merge as before it"
    assert run(split, "get", "one-flow", "status").out == "done\n"
    assert subjects(agent)[:2] == ["one-flow landed", "Merge branch 'ticket/one-flow'"], "the agent branch merged --no-ff, then the landing"
    assert git(agent, "rev-parse", "HEAD~1^2").strip() == tip(agent, "ticket/one-flow")
    assert not git(agent, "status", "--porcelain")
    printed(split, "land", "one-flow")
    assert subjects(agent)[0] == "one-flow landed" and path.read_text().count("code@") == 1, "landing again writes nothing"


def test_a_child_merged_into_its_parents_branch_waits_for_the_parents_ruling(split: Path) -> None:
    """Landed from its parent's branch, which is where the orchestrator merges a child: it keeps its
    ranges and waits for the parent's accept, since no child is ruled alone."""
    agent = split / "agent"
    in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    git(split, "checkout", "-q", "-b", "one-flow")
    code, notes = built(split, "ticket/map-columns", "one-flow", "columns"), built(agent, "ticket/map-columns", "main", "report")
    merged(split, "ticket/map-columns")
    merged(agent, "ticket/map-columns")

    said, read = printed(split, "land", "map-columns")
    assert said.code == 0, said.said
    assert read["tickets"][0]["status"] == "review"
    assert read["tickets"][0]["diff"] == [f"code@{code}", f"agent@{notes}"]
    assert subjects(agent)[0] == "map-columns merged into one-flow, for its ruling with it"


def test_a_child_landed_on_the_branch_above_its_parent_is_done_there(split: Path) -> None:
    """A parent with no branch of its own, so its child is cut from main and merged back there: that
    is the branch the accept merges it into, and nothing waits for the parent's ruling."""
    agent = split / "agent"
    in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    code, notes = built(split, "ticket/map-columns", "main", "columns"), built(agent, "ticket/map-columns", "main", "report")
    merged(split, "ticket/map-columns")
    merged(agent, "ticket/map-columns")
    said, read = printed(split, "land", "map-columns")
    assert said.code == 0, said.said
    assert (read["tickets"][0]["status"], read["tickets"][0]["diff"]) == ("done", [f"code@{code}", f"agent@{notes}"])


@pytest.mark.parametrize("held", ["a child not merged", "no report imported"])
def test_a_merged_round_the_done_rule_refuses_is_refused_with_the_reason_and_nothing_is_written(
    split: Path, held: str
) -> None:
    """Not a child waiting on its parent's ruling, so its merge asks for `done`, and what refuses that
    is a failure to read, never a build waiting in review: a ticket of its own whose child never
    merged into its branch, or a round merged before its worker's report was imported."""
    agent = split / "agent"
    in_review(split, "one-flow", status="claimed" if held == "no report imported" else "review")
    if held == "a child not merged":
        in_review(split, "map-columns", parent="one-flow")
        built(split, "ticket/map-columns", "main", "columns, never merged")
    built(split, "ticket/one-flow", "main", "the flow")
    merged(split, "ticket/one-flow")
    tree = {one.name: one.read_text() for one in (agent / "tickets").glob("*.md")}
    before = subjects(agent)

    said = run(split, "land", "one-flow")
    says = "map-columns neither done nor in review merged" if held == "a child not merged" else "claimed → done"
    assert said.code == 1 and says in said.err and said.out == "", said.said
    assert {one.name: one.read_text() for one in (agent / "tickets").glob("*.md")} == tree
    assert subjects(agent) == before


def test_a_later_round_is_recorded_beside_the_first_once_it_merges(split: Path) -> None:
    """A child sent back after its merge: the resumed worker's next round is in the round and not on
    the ticket until it merges, and then it is recorded after the first, which stays."""
    in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    git(split, "checkout", "-q", "-b", "one-flow")
    first = built(split, "ticket/map-columns", "one-flow", "columns")
    merged(split, "ticket/map-columns")
    printed(split, "land", "map-columns")
    git(split, "checkout", "-q", "ticket/map-columns")
    committed(split, "columns, amended")
    git(split, "checkout", "-q", "one-flow")
    later = f"{tip(split, 'ticket/map-columns~1')}..{tip(split, 'ticket/map-columns')}"

    said, read = printed(split, "land", "map-columns")
    assert [one["range"] for one in read["round"]] == [f"code@{later}"]
    assert read["tickets"][0]["diff"] == [f"code@{first}"]
    merged(split, "ticket/map-columns")
    said, read = printed(split, "land", "map-columns")
    assert read["tickets"][0]["diff"] == [f"code@{first}", f"code@{later}"], said.said


def test_a_round_that_built_nothing_writes_nothing(split: Path) -> None:
    """A worker that died before its first commit: both branches are the base, so there is no range,
    and the ticket keeps the claim it had."""
    agent = split / "agent"
    in_review(split, "one-flow", status="claimed")
    for top in (split, agent):
        git(top, "branch", "ticket/one-flow")
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0 and "built nothing to review" in said.err, said.said
    assert read["tickets"][0]["status"] == "claimed" and subjects(agent)[0] == "one-flow"


def test_a_ticket_merged_into_a_local_trunk_behind_origin_records_only_its_own_commits(listed: Path) -> None:
    """quartz's ticket branch is cut from origin's main, ahead of the local one, and merged into the
    local main. The range starts at the ticket's own fork point, not at the merge's first parent,
    so it holds the ticket's commit alone, before the merge and after it."""
    quartz = listed.parent / "quartz"
    git(quartz, "checkout", "-q", "-b", "upstream")
    git(quartz, "update-ref", "refs/remotes/origin/main", tip(committed(quartz, "somebody else's")))
    git(quartz, "checkout", "-q", "main")
    own = built(quartz, "ticket/nps-tests", "origin/main", "nps tests")
    in_review(listed, "nps-tests", repos="[quartz]")
    for top in (listed, listed / "agent"):
        git(top, "branch", "ticket/nps-tests")

    _, read = printed(listed, "land", "nps-tests")
    assert [one["range"] for one in read["round"] if one["repo"] == "quartz"] == [f"quartz@{own}"]
    merged(quartz, "ticket/nps-tests")
    said, read = printed(listed, "land", "nps-tests")
    assert read["tickets"][0]["diff"] == [f"quartz@{own}"] and read["tickets"][0]["status"] == "done", said.said


def test_a_parents_accept_writes_done_on_it_and_its_children_in_review_in_one_commit_or_on_none(split: Path) -> None:
    agent = split / "agent"
    in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    in_review(split, "saved-views", parent="one-flow")
    said = run(split, "accept", "one-flow")
    assert said.code == 1 and "no branch one-flow" in said.err, "the children merge into the parent's branch, and there is none yet"
    git(split, "checkout", "-q", "-b", "one-flow")
    committed(split, "the flow")
    for slug in ("map-columns", "saved-views"):
        built(split, f"ticket/{slug}", "one-flow", slug)
        merged(split, f"ticket/{slug}")
    git(split, "checkout", "-q", "main")
    own = f"{tip(split, 'main')}..{tip(split, 'one-flow')}"
    tree = {one.name: one.read_text() for one in (agent / "tickets").glob("*.md")}

    def refused(says: str) -> None:
        said = run(split, "accept", "one-flow")
        assert said.code == 1 and says in said.err, said.said
        assert {one.name: one.read_text() for one in (agent / "tickets").glob("*.md")} == tree

    refused("one-flow is not merged into main")
    merged(split, "one-flow")
    # checked after map-columns, which the rules take, so a write before the last check is seen
    in_review(split, "warm-preset", parent="one-flow")
    built(split, "ticket/warm-preset", "one-flow", "warm, never merged")
    tree = {one.name: one.read_text() for one in (agent / "tickets").glob("*.md")}
    refused("warm-preset")
    git(agent, "rm", "-q", "tickets/warm-preset.md")
    git(agent, "commit", "-q", "-m", "warm-preset dropped")

    said, read = printed(split, "accept", "one-flow")
    assert said.code == 0, said.said
    took = [one["slug"] for one in read["tickets"]]
    assert took[0] == "one-flow" and sorted(took[1:]) == ["map-columns", "saved-views"], "the parent, and the children it took in"
    assert subjects(agent)[0] == "one-flow landed, ruled whole"
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == [
        "tickets/map-columns.md", "tickets/one-flow.md", "tickets/saved-views.md"]
    for slug in ("one-flow", "map-columns", "saved-views"):
        assert run(split, "get", slug, "status").out == "done\n", slug
    assert run(split, "get", "one-flow", "diff").out == f"code@{own}\n", "its branch, against the branch above it"


def test_a_childs_branch_in_a_listed_repo_is_read_against_its_parents_branch_there(listed: Path) -> None:
    """Backend holds the parent's branch, ahead of its trunk: the child's branch there
    is cut from it and merges back into it, so that is what its range and its merge are read on."""
    backend = listed / "Backend"
    in_review(listed, "nps")
    in_review(listed, "nps-shape", parent="nps", repos="[Backend]")
    git(backend, "checkout", "-q", "-b", "nps", "development")
    committed(backend, "nps itself")
    own = built(backend, "ticket/nps-shape", "nps", "nps shape")
    git(listed, "checkout", "-q", "-b", "nps")  # landed from the parent's branch, as the orchestrator does
    for top in (listed, listed / "agent"):
        git(top, "branch", "ticket/nps-shape")
    merged(backend, "ticket/nps-shape")

    said, read = printed(listed, "land", "nps-shape")
    assert said.code == 0, said.said
    assert [(one["merged"], one["range"]) for one in read["round"] if one["repo"] == "Backend"] == [(True, f"Backend@{own}")]
    assert read["tickets"][0]["status"] == "review", "ruled with its parent, whose accept takes it to development"


def test_a_parents_accept_records_its_branch_in_a_listed_repo_a_child_of_it_names(listed: Path) -> None:
    backend = listed / "Backend"
    in_review(listed, "nps")
    in_review(listed, "nps-shape", parent="nps", repos="[Backend]")
    git(backend, "checkout", "-q", "development")
    git(backend, "branch", "nps")
    git(backend, "checkout", "-q", "nps")
    built(backend, "ticket/nps-shape", "nps", "nps shape")
    merged(backend, "ticket/nps-shape")
    git(backend, "checkout", "-q", "development")
    merged(backend, "nps")
    git(listed, "checkout", "-q", "-b", "nps")
    git(listed, "commit", "-q", "--allow-empty", "-m", "nps in the code repo")
    git(listed, "checkout", "-q", "main")
    merged(listed, "nps")
    fork = tip(backend, "development~1")

    said, read = printed(listed, "accept", "nps")
    assert said.code == 0, said.said
    assert read["tickets"][0]["diff"] == [f"code@{tip(listed, 'main~1')}..{tip(listed, 'nps')}", f"Backend@{fork}..{tip(backend, 'nps')}"]
    assert read["tickets"][1]["status"] == "done"


def test_a_parents_accept_takes_a_tree_built_only_in_listed_repos_once_every_branch_has_merged(listed: Path) -> None:
    """The dotfiles' jarvis tree of 2026-10-23: the parent and its children built in two listed
    repos, nothing in the code repo, and a child's branch deleted after its merge into the parent's,
    its range recorded by its landing, which names its repo by that range alone."""
    backend, quartz = listed / "Backend", listed.parent / "quartz"
    in_review(listed, "nps")
    in_review(listed, "nps-shape", parent="nps", repos="[Backend]")
    said = run(listed, "accept", "nps")
    assert said.code == 1 and "no branch nps in" in said.err and str(backend.resolve()) in said.err, said.said
    for top, trunk in ((backend, "development"), (quartz, "main")):
        git(top, "checkout", "-q", "-b", "nps", trunk)
    shape = built(backend, "ticket/nps-shape", "nps", "nps shape")
    merged(backend, "ticket/nps-shape")
    site = built(quartz, "ticket/nps-site", "nps", "nps site")
    merged(quartz, "ticket/nps-site")
    git(quartz, "branch", "-q", "-D", "ticket/nps-site")
    in_review(listed, "nps-shape", parent="nps", repos="[Backend]", diff=f"[Backend@{shape}]")
    in_review(listed, "nps-site", parent="nps", diff=f"[quartz@{site}]")
    git(backend, "checkout", "-q", "development")
    merged(backend, "nps")
    git(quartz, "checkout", "-q", "main")
    tree = {one.name: one.read_text() for one in (listed / "agent" / "tickets").glob("*.md")}

    said = run(listed, "accept", "nps")
    assert said.code == 1 and "nps is not merged into main or origin/main in quartz" in said.err, said.said
    assert {one.name: one.read_text() for one in (listed / "agent" / "tickets").glob("*.md")} == tree
    merged(quartz, "nps")
    said, read = printed(listed, "accept", "nps")
    assert said.code == 0, said.said
    assert {one["slug"]: one["status"] for one in read["tickets"]} == {"nps": "done", "nps-shape": "done", "nps-site": "done"}
    assert read["tickets"][0]["diff"] == [f"Backend@{tip(backend, 'development~1')}..{tip(backend, 'nps')}",
                                          f"quartz@{tip(quartz, 'main~1')}..{tip(quartz, 'nps')}"]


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
    seed = tmp_path / "seed"
    (seed / "agent" / "tickets").mkdir(parents=True)
    for at in (seed, seed / "agent"):
        initialised(at)
    (seed / ".gitignore").write_text("/agent/\n")
    (seed / "src.txt").write_text("the lamp\n")
    ticket(seed / "agent" / "tickets", "shared")
    origin = tmp_path / "origin"
    for repo, at in (("code", seed), ("agent", seed / "agent")):
        git(at, "add", "-A")
        git(at, "commit", "-q", "-m", f"the {repo} repo")
        git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin / f"{repo}.git"))
        git(at, "push", "-q", str(origin / f"{repo}.git"), "main")
    found = []
    for host in ("laptop", "pc"):
        code = tmp_path / host
        for repo, at in (("code", code), ("agent", code / "agent")):
            git(tmp_path, "clone", "-q", str(origin / f"{repo}.git"), str(at))
            git(at, "config", "user.email", f"{host}@example.com")
            git(at, "config", "user.name", host)
            git(at, "config", "commit.gpgsign", "false")
        assert run(code / "agent", "hook").code == 0
        found.append(Machine(code))
    return found[0], found[1], origin


def upstream(origin: Path, repo: str) -> str:
    return git(origin / f"{repo}.git", "rev-parse", "main").strip()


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


def test_uncommitted_changes_a_merge_would_overwrite_stop_it_before_it_starts(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, pc, origin = machines
    ticket(laptop.tickets, "shared", priority=2)
    assert commit_with_hooks(laptop.agent, "reprioritise shared").returncode == 0
    ticket(pc.tickets, "shared", priority=3)  # another session's edit, not committed
    ticket(pc.tickets, "from-pc")
    said = commit_with_hooks(pc.agent, "file from-pc", "tickets/from-pc.md")
    mine = tip(pc.agent, "main")

    assert "did not run" in said.stderr and "nothing was pushed" in said.stderr, said.stderr
    assert upstream(origin, "agent") == tip(laptop.agent, "main")
    assert tip(pc.agent, "main") == mine and "priority: 3" in (pc.tickets / "shared.md").read_text()


def test_a_ticket_committed_by_path_beside_another_sessions_edit_is_pushed_and_the_edit_kept(machines: tuple[Machine, Machine, Path]) -> None:
    """How dispatch and the tracker commit: one file named, whatever else the checkout holds."""
    laptop, pc, origin = machines
    ticket(laptop.tickets, "from-the-laptop")
    assert commit_with_hooks(laptop.agent, "file from-the-laptop").returncode == 0
    ticket(pc.tickets, "shared", body="## Comments\n\nhalf written by another session\n")
    ticket(pc.tickets, "from-pc")
    said = commit_with_hooks(pc.agent, "file from-pc", "tickets/from-pc.md")

    assert said.returncode == 0, said.stderr
    assert upstream(origin, "agent") == tip(pc.agent, "main"), said.stderr
    assert "half written by another session" in (pc.tickets / "shared.md").read_text()
    assert git(pc.agent, "status", "--porcelain").strip() == "M tickets/shared.md"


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
    git(pc.code, "commit", "-q", "-am", "a merge into the integration branch")
    assert run(pc.code, "sync").code == 0
    assert upstream(origin, "code") == pushed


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


def test_a_remote_that_refuses_the_push_is_said_and_exits_1(machines: tuple[Machine, Machine, Path]) -> None:
    laptop, _, origin = machines
    hook = origin / "agent.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'protected branch' >&2\nexit 1\n")
    hook.chmod(0o755)
    ticket(laptop.tickets, "from-the-laptop")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "commit", "-q", "-m", "file from-the-laptop")
    said = run(laptop.code, "sync")
    assert said.code == 1 and "refused" in said.err, said.said


def test_a_sync_that_cannot_read_where_its_branch_stands_says_so_and_exits_1(machines: tuple[Machine, Machine, Path]) -> None:
    """Its upstream's tracking branch is gone, so git cannot count what the push would take: the sync
    says it could not move, naming the checkout, as it says every outcome."""
    laptop, _, origin = machines
    before = upstream(origin, "agent")
    git(laptop.agent, "update-ref", "-d", "refs/remotes/origin/main")
    said = run(laptop.code, "sync")
    assert said.code == 1 and str(laptop.agent) in said.err, said.said
    assert upstream(origin, "agent") == before


def test_a_remote_that_stops_answering_after_refusing_the_push_leaves_the_commits_waiting(machines: tuple[Machine, Machine, Path]) -> None:
    """The push reaches origin and is refused for pc's push, and the fetch that would merge it gets no
    answer: as for a checkout with no network, the commit waits, and the next sync pushes it."""
    laptop, pc, origin = machines
    ticket(pc.tickets, "from-pc")
    assert commit_with_hooks(pc.agent, "file from-pc").returncode == 0
    ticket(laptop.tickets, "from-the-laptop")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "file from-the-laptop")  # no sync of its own yet
    url = git(laptop.agent, "remote", "get-url", "origin").strip()
    git(laptop.agent, "remote", "set-url", "origin", str(origin / "unplugged.git"))
    git(laptop.agent, "remote", "set-url", "--push", "origin", url)
    said = run(laptop.code, "sync")
    assert said.code == 0 and said.err, said.said
    assert upstream(origin, "agent") == tip(pc.agent, "main")

    git(laptop.agent, "remote", "set-url", "origin", url)
    assert run(laptop.code, "sync").code == 0
    assert upstream(origin, "agent") == tip(laptop.agent, "main")


def test_a_push_that_loses_the_race_every_round_gives_up_for_now_and_exits_1(machines: tuple[Machine, Machine, Path]) -> None:
    """Three pushes refused because the other checkout pushed first, before the sync gives up for
    now. The laptop fetches from a copy of origin taken before pc pushed, so every fetch says it is
    up to date and every push is refused again."""
    laptop, pc, origin = machines
    tries = laptop.code / "pushes"
    hooks = Path(git(laptop.agent, "rev-parse", "--path-format=absolute", "--git-path", "hooks").strip())
    (hooks / "pre-push").write_text(f'#!/bin/sh\necho push >> "{tries}"\n')
    (hooks / "pre-push").chmod(0o755)
    stale = origin / "stale.git"
    git(origin, "clone", "-q", "--bare", str(origin / "agent.git"), str(stale))
    ticket(pc.tickets, "from-pc")
    assert commit_with_hooks(pc.agent, "file from-pc").returncode == 0
    ticket(laptop.tickets, "from-the-laptop")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "file from-the-laptop")  # no sync of its own yet
    url = git(laptop.agent, "remote", "get-url", "origin").strip()
    git(laptop.agent, "remote", "set-url", "origin", str(stale))
    git(laptop.agent, "remote", "set-url", "--push", "origin", url)
    said = run(laptop.code, "sync")
    assert said.code == 1 and "moved on before each of" in said.err, said.said
    assert tries.read_text().splitlines() == ["push"] * 3, "a push per round, three rounds"
    assert upstream(origin, "agent") == tip(pc.agent, "main")


def test_a_remote_that_answers_nothing_is_given_up_on_and_the_commit_waits(
        machines: tuple[Machine, Machine, Path], monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None]) -> None:
    """A captive portal answers nothing rather than refusing (`in_step.NETWORK_SECONDS`): the push is
    given up on once that long has passed, and the commit waits. The ssh that never answers sleeps
    well past the second this check allows it; git is killed at the second and the sleep left behind
    holds nothing the sync waits on."""
    laptop, _, origin = machines
    before = upstream(origin, "agent")
    monkeypatch.setattr(in_step, "NETWORK_SECONDS", 1)
    git(laptop.agent, "remote", "set-url", "--push", "origin", "ssh://portal.invalid/agent.git")
    git(laptop.agent, "config", "core.sshCommand", "sleep 5; :")
    ticket(laptop.tickets, "on-the-train")
    git(laptop.agent, "add", "-A")
    git(laptop.agent, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "file on-the-train")
    said = run(laptop.code, "sync")
    assert said.code == 0 and "did not answer (no answer in 1s)" in said.err, said.said
    assert upstream(origin, "agent") == before
    awaited("portal.invalid", kill=True)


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


def test_the_sync_hook_in_a_code_repo_pushes_nothing(repo: Path, tmp_path: Path) -> None:
    """A project whose `agent/` is not a repo of its own yet commits its tickets in the code repo,
    and `tracker hook` there installs the sync hook too; only an agent repo pushes on its own."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "-u", "origin", "main")
    assert run(repo, "hook").code == 0
    before = git(origin, "rev-parse", "main").strip()
    (repo / "README.md").write_text("the repo, changed\n")
    assert commit_with_hooks(repo, "a commit on the code repo's main").returncode == 0
    assert git(origin, "rev-parse", "main").strip() == before
    (repo / "README.md").write_text("the repo, changed again\n")
    git(repo, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-am", "another, with no hook to push it")
    assert run(repo, "sync") == Run(0, "", ""), "only an agent repo is synced, from wherever the command runs"
    assert git(origin, "rev-parse", "main").strip() == before


def test_a_sync_hook_this_did_not_write_is_left_standing_and_the_rest_installed(repo: Path) -> None:
    hooks = repo / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    (hooks / "post-commit").write_text("#!/bin/sh\nexit 0\n")
    said = run(repo, "hook")
    assert said.code == 1 and "add `tracker sync --here` to it by hand" in said.err, said.said
    assert (hooks / "post-commit").read_text() == "#!/bin/sh\nexit 0\n"
    assert (hooks / "pre-commit").exists() and (hooks / "post-merge").exists()


def test_a_landing_takes_the_rounds_report_in_with_its_status_in_one_commit(split: Path) -> None:
    """The round whole: the report its worker committed reaches the ticket in the write that puts it
    in `review`, and the merge after it lands the ticket without bringing the report in again."""
    agent = split / "agent"
    path = in_review(split, "one-flow", status="claimed")
    built(split, "ticket/one-flow", "main", "the build")
    came = reported(agent, "one-flow")
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0, said.said
    assert (read["tickets"][0]["status"], read["tickets"][0]["reports"]) == ("review", [came])
    assert "One preset lands, warm" in path.read_text()
    assert subjects(agent)[0] == "one-flow for review" and not git(agent, "status", "--porcelain")

    merged(split, "ticket/one-flow")
    rule = run(split, "rule", "one-flow", "D2", "2700K")
    assert rule.code == 0, rule.said
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0 and read["tickets"][0]["status"] == "done", said.said
    assert path.read_text().count("One preset lands, warm") == 1


def test_an_open_question_holds_done_and_the_agent_branchs_merge_with_it(split: Path) -> None:
    """`land-takes-a-round-whole`'s last criterion, through every write that reaches done: the
    question is named, and nothing merges or is written until it is ruled."""
    agent = split / "agent"
    path = in_review(split, "one-flow", body="## Questions\n\n- [D1] **Warm at what temperature?** 2700K or 3000K.\n")
    built(split, "ticket/one-flow", "main", "the build")
    built(agent, "ticket/one-flow", "main", "the report")
    merged(split, "ticket/one-flow")
    before, agent_tip = path.read_text(), tip(agent)
    for write in (("land", "one-flow"), ("accept", "one-flow"), ("set", "one-flow", "status=done")):
        said = run(split, *write)
        assert said.code == 1 and "D1 is open, and a done ticket carries no open question" in said.err, (write, said.said)
        assert path.read_text() == before and tip(agent) == agent_tip, write
    assert run(split, "rule", "one-flow", "D1", "2700K").code == 0
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0 and read["tickets"][0]["status"] == "done", said.said


def test_a_round_with_no_code_merges_its_agent_branch_only_when_told(split: Path) -> None:
    """Its code branch committed nothing, so no code merge says the build was read: the agent branch
    waits for --merge, which is refused while a branch that did commit has not merged."""
    agent = split / "agent"
    in_review(split, "pick-a-format")
    git(split, "branch", "ticket/pick-a-format")
    notes = built(agent, "ticket/pick-a-format", "main", "the research")
    said, read = printed(split, "land", "pick-a-format")
    assert said.code == 0 and read["merging"] is False and read["tickets"][0]["status"] == "review", said.said

    said, read = printed(split, "land", "pick-a-format", "--merge")
    assert said.code == 0 and read["merging"] is True, said.said
    assert (read["tickets"][0]["status"], read["tickets"][0]["diff"]) == ("done", [f"agent@{notes}"])

    in_review(split, "map-columns")
    built(split, "ticket/map-columns", "main", "columns")
    built(agent, "ticket/map-columns", "main", "report")
    said = run(split, "land", "map-columns", "--merge")
    assert said.code == 1 and "not merged in the code repo" in said.err, said.said


def test_a_ticket_ruled_alone_is_accepted_in_one_command_as_a_parent_is(split: Path) -> None:
    """`land-takes-a-round-whole`'s fourth criterion: once its code has merged on the user's accept,
    `accept` merges the agent branch and writes done, and it refuses what would leave it short."""
    agent = split / "agent"
    in_review(split, "one-flow")
    code = built(split, "ticket/one-flow", "main", "the flow")
    notes = built(agent, "ticket/one-flow", "main", "the report")
    said = run(split, "accept", "one-flow")
    assert said.code == 1 and "not merged in the code repo" in said.err, said.said
    merged(split, "ticket/one-flow")
    said, read = printed(split, "accept", "one-flow")
    assert said.code == 0, said.said
    assert (read["tickets"][0]["status"], read["tickets"][0]["diff"]) == ("done", [f"code@{code}", f"agent@{notes}"])
    assert subjects(agent)[:2] == ["one-flow landed", "Merge branch 'ticket/one-flow'"]

    in_review(split, "lamp-ui")
    in_review(split, "map-columns", parent="lamp-ui")
    git(split, "checkout", "-q", "-b", "lamp-ui")
    built(split, "ticket/map-columns", "lamp-ui", "columns")
    built(agent, "ticket/map-columns", "main", "report")
    merged(split, "ticket/map-columns")
    said = run(split, "accept", "map-columns")
    assert said.code == 1 and "ruled with its parent ticket lamp-ui" in said.err, said.said


def test_a_round_whose_branches_were_deleted_after_their_merge_lands_from_the_merges(split: Path) -> None:
    """`land-takes-a-round-whole`'s fifth criterion, read where the round is: the tip each branch
    had is the second parent of the merge whose subject names it."""
    agent = split / "agent"
    in_review(split, "one-flow")
    code, notes = built(split, "ticket/one-flow", "main", "the flow"), built(agent, "ticket/one-flow", "main", "the report")
    for top in (split, agent):
        merged(top, "ticket/one-flow")
        git(top, "branch", "-q", "-D", "ticket/one-flow")
    built(split, "ticket/one-flow-two", "main", "another flow, whose slug the first's begins")
    merged(split, "ticket/one-flow-two")
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0, said.said
    assert [(one["repo"], one["merged"]) for one in read["round"]] == [("code", True), ("agent", True)]
    assert (read["tickets"][0]["status"], read["tickets"][0]["diff"]) == ("done", [f"code@{code}", f"agent@{notes}"])

    in_review(split, "map-columns")
    said = run(split, "land", "map-columns")
    assert said.code == 1 and "fetch it from the worker host first" in said.err, "a round never fetched is said so"


def test_a_parents_accept_merges_the_agent_branch_of_a_round_it_ran_before_it_had_children(split: Path) -> None:
    """A ticket built alone, then cut into a child for a second pass: its own report is on its
    `ticket/<slug>` agent branch, which no child's landing merges, and the accept takes that report
    in as `land` takes a round's."""
    agent = split / "agent"
    path = in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    reported(agent, "one-flow", "## Comments\n\nThe first round's report, from before the cut.\n")
    git(split, "checkout", "-q", "-b", "one-flow")
    built(split, "ticket/map-columns", "one-flow", "the second pass")
    merged(split, "ticket/map-columns")
    git(split, "checkout", "-q", "main")
    merged(split, "one-flow")
    said = run(split, "accept", "one-flow")
    assert said.code == 0, said.said
    assert subjects(agent)[:2] == ["one-flow landed, ruled whole", "Merge branch 'ticket/one-flow'"]
    assert run(split, "get", "map-columns", "status").out == "done\n"
    assert "The first round's report, from before the cut." in path.read_text()


def test_a_parents_accept_refuses_an_open_question_before_it_merges_its_own_agent_branch(split: Path) -> None:
    agent = split / "agent"
    in_review(split, "one-flow")
    in_review(split, "map-columns", body="## Questions\n\n- [D1] **Warm?** Or cool.\n", parent="one-flow")
    built(agent, "ticket/one-flow", "main", "the first round's report")
    git(split, "checkout", "-q", "-b", "one-flow")
    built(split, "ticket/map-columns", "one-flow", "the second pass")
    merged(split, "ticket/map-columns")
    git(split, "checkout", "-q", "main")
    merged(split, "one-flow")
    said = run(split, "accept", "one-flow")
    assert said.code == 1 and "D1 is open" in said.err, said.said
    assert not reached_in(agent, "ticket/one-flow", "main"), "the agent branch waits for an accept that holds"


def test_a_refusal_after_the_agent_branch_merged_says_that_merge_stands(split: Path) -> None:
    """The one write a refusal does not leave as it was: the agent branch merges before the ticket's
    `done` is checked against the tree, so the refusal says the merge happened, for `land` and for a
    parent's `accept` alike, and the branch is merged as it says."""
    agent = split / "agent"
    in_review(split, "one-flow", status="claimed")  # its report never imported, so done is refused
    built(split, "ticket/one-flow", "main", "the flow")
    built(agent, "ticket/one-flow", "main", "notes, and no report")
    merged(split, "ticket/one-flow")
    said = run(split, "land", "one-flow")
    assert said.code == 1 and "claimed → done" in said.err and "ticket/one-flow merged into main" in said.err, said.said
    assert reached_in(agent, "ticket/one-flow", "main")

    in_review(split, "lamp-ui")
    in_review(split, "warm-preset", parent="lamp-ui")  # in review, and never merged into lamp-ui
    built(agent, "ticket/lamp-ui", "main", "the first round's report")
    git(split, "checkout", "-q", "-b", "lamp-ui")
    committed(split, "the ui")
    built(split, "ticket/warm-preset", "lamp-ui", "warm, never merged")
    git(split, "checkout", "-q", "main")
    merged(split, "lamp-ui")
    said = run(split, "accept", "lamp-ui")
    assert said.code == 1 and "warm-preset" in said.err and "ticket/lamp-ui merged into main" in said.err, said.said
    assert reached_in(agent, "ticket/lamp-ui", "main")


def test_an_agent_branch_that_does_not_merge_is_refused_and_nothing_is_written(split: Path) -> None:
    """`merge_agent`: a merge that conflicts is refused, and the main checkout never held it."""
    agent = split / "agent"
    path = in_review(split, "one-flow")
    built(split, "ticket/one-flow", "main", "the flow")
    merged(split, "ticket/one-flow")
    git(agent, "checkout", "-q", "-b", "ticket/one-flow")
    (agent / "README.md").write_text("the worker's words\n")
    git(agent, "commit", "-q", "-am", "the worker's README")
    git(agent, "checkout", "-q", "main")
    (agent / "README.md").write_text("the main checkout's words\n")
    git(agent, "commit", "-q", "-am", "the main checkout's README")
    before, agent_tip = path.read_text(), tip(agent)

    said = run(split, "land", "one-flow")
    assert said.code == 1 and "ticket/one-flow" in said.err and said.out == "", said.said
    assert not git(agent, "status", "--porcelain") and tip(agent) == agent_tip, "the main checkout never held the merge"
    assert path.read_text() == before


def test_an_agent_branch_merged_past_an_uncommitted_change_in_the_main_checkout_is_refused_with_the_change_intact(split: Path) -> None:
    """`merge_agent`: the queue lands the merge and leaves a checkout whose uncommitted change is in its
    way off the branch, where a ticket file committed next would land on no branch; so nothing more is written."""
    agent = split / "agent"
    path = in_review(split, "one-flow")
    built(split, "ticket/one-flow", "main", "the flow")
    merged(split, "ticket/one-flow")
    git(agent, "checkout", "-q", "-b", "ticket/one-flow")
    (agent / "README.md").write_text("the worker's words\n")
    git(agent, "commit", "-q", "-am", "the worker's README")
    git(agent, "checkout", "-q", "main")
    (agent / "README.md").write_text("words nobody committed\n")
    before = path.read_text()

    said = run(split, "land", "one-flow")
    assert said.code == 1 and "could not follow" in said.err and said.out == "", said.said
    assert reached_in(agent, "ticket/one-flow", "main")
    assert (agent / "README.md").read_text() == "words nobody committed\n" and path.read_text() == before


def test_a_write_whose_commit_a_hook_refuses_is_refused_naming_the_command(split: Path) -> None:
    agent = split / "agent"
    in_review(split, "one-flow")
    hook = Path(git(agent, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit").strip())
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)

    said = run(split, "set", "one-flow", "priority=2")
    assert said.code == 1 and "git commit" in said.err and "failed" in said.err, said.said


def test_a_ticket_branch_sharing_no_history_with_the_branch_it_merges_into_is_refused(split: Path) -> None:
    """A branch fetched from another repository, or cut with --orphan, has no fork point, so no range
    can say what it built: nothing is written rather than a range that starts nowhere."""
    agent = split / "agent"
    path = in_review(split, "one-flow", status="claimed")
    git(split, "checkout", "-q", "--orphan", "ticket/one-flow")
    git(split, "commit", "-q", "-m", "a history of its own")
    orphan = tip(split)
    git(split, "checkout", "-q", "main")
    before, agent_tip = path.read_text(), tip(agent)
    said = run(split, "land", "one-flow")
    assert said.code == 1 and orphan in said.err and "main" in said.err, said.said
    assert path.read_text() == before and tip(agent) == agent_tip


def reached_in(top: Path, branch: str, onto: str) -> bool:
    return subprocess.run(["git", "-C", str(top), "merge-base", "--is-ancestor", branch, onto]).returncode == 0


def test_a_ticket_with_no_round_is_accepted_where_the_rules_let_it_be_done(split: Path) -> None:
    """A ticket the user is in the loop for, done at the ruling, with nothing built on a branch."""
    agent = split / "agent"
    in_review(split, "real-keys", **{"needs-user": "true"})
    said = run(split, "accept", "real-keys")
    assert said.code == 0, said.said
    assert run(split, "get", "real-keys", "status").out == "done\n"
    assert subjects(agent)[0] == "real-keys accepted, with no round to land"
    in_review(split, "never-fetched")
    said = run(split, "accept", "never-fetched")
    assert said.code == 1 and "fetch it from the worker host first" in said.err, "any other ticket with no round here was built elsewhere"


def test_a_range_a_later_round_reset_away_leaves_the_diff_as_that_round_lands(split: Path) -> None:
    """A child's second round reset its branch and its parent's merge of it, and built again: the
    first round's commit is on no branch, and a range onto it would refuse every done."""
    in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    git(split, "checkout", "-q", "-b", "one-flow")
    first = built(split, "ticket/map-columns", "one-flow", "the first try")
    merged(split, "ticket/map-columns")
    assert run(split, "land", "map-columns").code == 0
    assert run(split, "get", "map-columns", "diff").out == f"code@{first}\n"
    git(split, "reset", "-q", "--hard", "one-flow~1")
    git(split, "branch", "-q", "-D", "ticket/map-columns")
    second = built(split, "ticket/map-columns", "one-flow", "the second try")
    merged(split, "ticket/map-columns")
    said = run(split, "land", "map-columns")
    assert said.code == 0, said.said
    assert run(split, "get", "map-columns", "diff").out == f"code@{second}\n"


def test_a_range_already_on_the_branch_a_later_round_merges_into_stays_beside_that_round(split: Path) -> None:
    """The first round merged into the parent's branch; the second was cut from a copy that lacks
    that merge. The first round's work stands where it landed."""
    in_review(split, "one-flow")
    in_review(split, "map-columns", parent="one-flow")
    git(split, "checkout", "-q", "-b", "one-flow")
    before = tip(split)
    first = built(split, "ticket/map-columns", "one-flow", "the first round")
    merged(split, "ticket/map-columns")
    assert run(split, "land", "map-columns").code == 0
    git(split, "branch", "-q", "-D", "ticket/map-columns")
    git(split, "checkout", "-q", "-b", "ticket/map-columns", before)
    committed(split, "the second round")
    second = f"{before}..{tip(split)}"
    git(split, "checkout", "-q", "one-flow")
    merged(split, "ticket/map-columns")
    said = run(split, "land", "map-columns")
    assert said.code == 0, said.said
    assert run(split, "get", "map-columns", "diff").out == f"code@{first}\ncode@{second}\n"


def test_a_round_merged_through_a_pull_request_from_a_branch_of_the_teams_own_lands_from_its_merge(split: Path) -> None:
    """A team that opens its pull requests from `feature/<slug>`: GitHub's subject names that
    branch, which is gone once the ticket branch is deleted too."""
    agent = split / "agent"
    in_review(split, "one-flow")
    code = built(split, "ticket/one-flow", "main", "the flow")
    git(split, "merge", "-q", "--no-ff", "-m", "Merge pull request #7 from acme/feature/one-flow", "ticket/one-flow")
    git(split, "branch", "-q", "-D", "ticket/one-flow")
    built(agent, "ticket/one-flow", "main", "the report")
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0, said.said
    assert [(one["repo"], one["merged"]) for one in read["round"]] == [("code", True), ("agent", True)]
    assert read["tickets"][0]["diff"][0] == f"code@{code}"


def test_a_round_whose_merge_says_what_it_delivered_lands_from_its_ticket_trailer(split: Path) -> None:
    """A merge shaped like `9c5a0f38`: a subject saying what the branch delivered, naming no
    branch, and the ticket in a `Ticket:` trailer among the body's others, second of two tickets,
    as `f608f5ca` carries them. A newer merge whose `Ticket:` names a ticket the slug is a prefix
    of, and whose body and another trailer name the slug, is not its."""
    agent = split / "agent"
    in_review(split, "one-flow")
    code = built(split, "ticket/one-flow", "main", "the flow")

    def delivered(branch: str, trailers: str) -> None:
        message = (f"docs(flow): each step of the flow says what it does\n\nFollows one-flow.\n\n"
                   f"{trailers}\nWorkflow-stage: implement\nCo-Authored-By: Claude <noreply@anthropic.com>\n")
        git(split, "merge", "-q", "--no-ff", "-m", message, branch)
        git(split, "branch", "-q", "-D", branch)

    delivered("ticket/one-flow", "Ticket: map-columns\nTicket: one-flow")
    built(split, "ticket/one-flow-extra", "main", "the flow's sequel")
    delivered("ticket/one-flow-extra", "Ticket: one-flow-extra\nFollows: one-flow")
    built(agent, "ticket/one-flow", "main", "the report")
    said, read = printed(split, "land", "one-flow")
    assert said.code == 0, said.said
    assert [(one["repo"], one["merged"]) for one in read["round"]] == [("code", True), ("agent", True)]
    assert read["tickets"][0]["diff"][0] == f"code@{code}"


def test_an_empty_assignment_drops_the_field(tickets: Path, repo: Path) -> None:
    ticket(tickets, "lamp", status="open")
    ticket(tickets, "warm", parent="lamp", status="open")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "the tickets")
    assert run(repo, "set", "warm", "parent=").code == 0
    assert "parent" not in (tickets / "warm.md").read_text()


def test_every_write_leaves_the_ticket_it_wrote_committed(split: Path) -> None:
    """`land-takes-a-round-whole`'s third criterion: once a write exits 0, its ticket file has no
    change no commit holds, a hand edit it found there included."""
    agent = split / "agent"

    def clean(slug: str, *write: str) -> None:
        said = run(split, *write)
        assert said.code == 0, (write, said.said)
        assert not git(agent, "status", "--porcelain", "--", f"tickets/{slug}.md"), write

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
    built(split, "ticket/one-flow", "main", "the flow")
    reported(agent, "one-flow")
    clean("one-flow", "import", "one-flow")
    clean("one-flow", "land", "one-flow")
    merged(split, "ticket/one-flow")
    clean("one-flow", "rule", "one-flow", "D3", "2700K")
    clean("one-flow", "accept", "one-flow")
    clean("map-columns", "new", "map-columns", "--priority", "2", "--size", "S")
    clean("map-columns", "drop", "map-columns")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
