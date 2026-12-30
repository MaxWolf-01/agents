# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The write hook's properties. Run: uv run test_write_hook.py

The seam is the hook at its input: the PostToolUse JSON of a write and the session directory in,
its decision out, with `main` applying that decision the way Claude Code runs it. The oracle is
agent/tickets/turns-end-on-their-recap.md, its Property P2, over the worked example in `fixtures/`.
The transcript the hook reads lacks the call it is given, as Claude Code's does while the hook runs.
"""

import io
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from cold_stamp import marked
import blind_test
import session_page
import write_hook
from stop_hook import END
from session_checks import (
    LEFT_ALONE, LISTS_A_QUESTION, SESSION, TICKET_QUESTION_UNPARSEABLE, UNATTENDED, UNPARSEABLE, logged, project_of,
)


@pytest.fixture
def worked_example(worked_example: Path, tmp_path: Path) -> Path:
    """The worked example with the artefacts its records link in its project, since the hook sends
    back a record whose links point at nothing."""
    for link in (link for turn in session_page.read_turns(worked_example / "turns") for link in turn.links):
        (tmp_path / link.path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / link.path).write_text(marked("<p>drawn</p>", "read"))
    return worked_example


@pytest.fixture
def writing(transcript: Path, tmp_path: Path) -> Path:
    """The worked example's transcript as the write hook reads it while record 04 is being
    written: everything up to that Write call, and not the call."""
    before = tmp_path / "writing-04.jsonl"
    before.write_text("".join(line for line in transcript.read_text().splitlines(keepends=True) if "toolu_fixture_record_04" not in line))
    return before


def wrote(record: Path, transcript: Path, tool: str = "Write") -> dict:
    """The PostToolUse JSON of the turn's `tool` call on `record`, which already holds what the call
    wrote."""
    directory = record.parent.parent if record.parent.name == "turns" else record.parent
    return {
        "session_id": directory.name,
        "cwd": str(project_of(directory)),
        "transcript_path": str(transcript),
        "hook_event_name": "PostToolUse",
        "tool_name": tool,
        "tool_input": {"file_path": str(record), "content": record.read_text()},
        "tool_use_id": f"toolu_{tool}_{record.stem}",
    }


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[[dict], str]:
    """Call the hook the way Claude Code does, on the payload given, and hand back the context it
    added for the agent, empty where it added none."""

    def call(hook: dict) -> str:
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
        write_hook.main()
        out = capsys.readouterr().out
        if not out:
            return ""
        said = json.loads(out)["hookSpecificOutput"]
        assert said["hookEventName"] == "PostToolUse"
        return said["additionalContext"]

    return call


# ---- P2: a write that breaks the records goes back at once ------------------


@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit"])
@pytest.mark.parametrize("name, text, line", UNPARSEABLE.values(), ids=UNPARSEABLE)
def test_a_write_that_leaves_the_records_unparseable_is_answered_with_the_readers_error(
    name: str, text: str, line: int | None, tool: str, worked_example: Path, writing: Path,
    run: Callable[[dict], str],
) -> None:
    """turns-end-on-their-recap#P2: the reason names the file and the line the reader gave up on,
    asks the turn to end once the record is fixed, and costs no model call."""
    record = worked_example / "turns" / name
    record.write_text(text)
    said = run(wrote(record, writing, tool))
    assert said.startswith(f"{record}:{line}: " if line else f"{record}: ")
    assert "carry on" in said and END in said, "the turn goes on, and still ends as it would have"
    assert not LISTS_A_QUESTION.search(said.splitlines()[-1]), "the hook's message names the questions"


def test_a_session_record_that_does_not_parse_is_answered_on_its_edit(
    worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    session = worked_example / "session.md"
    session.write_text(session.read_text().replace("repo:", "repository:"))
    assert run(wrote(session, writing, "Edit")).startswith(f"{session}")


@pytest.mark.parametrize("broken", [False, True], ids=["a session record that parses", "one that does not"])
def test_the_first_paged_turns_session_record_is_parsed_before_any_turn_record_exists(
    broken: bool, worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """every-session-gets-a-page#P5: the reader takes a directory with no numbered record, so a
    session.md written before any turn record is parsed and answered for like any other record."""
    for record in (worked_example / "turns").iterdir():
        record.unlink()
    session = worked_example / "session.md"
    if broken:
        session.write_text(session.read_text().replace("repo:", "repository:"))
    said = run(wrote(session, writing))
    assert said.startswith(f"{session}") if broken else said == ""


def test_a_turn_record_pointing_at_another_part_of_the_page_in_words_goes_back_until_it_links_it(
    worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """A question at the top sits far from the turn whose Details it means, so a record links the
    part it points at. The send-back names the line and costs no model call; the same words in
    code, or in an older record no turn edits any more, pass."""
    older, record = worked_example / "turns" / "03.md", worked_example / "turns" / "04.md"
    older.write_text(older.read_text().rstrip("\n") + "\n\nThe two commands are listed under Details.\n")
    text = record.read_text().rstrip("\n")
    record.write_text(text + "\n\nThe four ways out are under Details.\n")
    said = run(wrote(record, writing))
    assert said.startswith(f"{record}:{text.count(chr(10)) + 3}: 'under Details' ")
    assert "(#t07)" in said and END in said
    assert not LISTS_A_QUESTION.search(said.splitlines()[-1]), "the hook's message names the questions"

    record.write_text(text + "\n\nThe four ways out are in [turn 03](#t03); `see below` is code.\n\n```\nsee below\n```\n")
    assert run(wrote(record, writing, "Edit")) == ""


TICKET_ASKING = (
    "---\nstatus: open\n---\n\n# Two main checkouts\n\n## Brief\n\nBoth checkouts stay in step.\n\n"
    "## Acceptance criteria\n\n- [ ] It holds.\n\n## Questions\n\n"
    "- [D1] **Sync on every commit?** Or on a timer.\n- [D2] **Keep the old remote?** Nothing reads it.\n"
    "  - Ruled 2026-10-20: drop it.\n\n## Comments\n\n- [D3] **Friction** the suite was slow.\n"
)
PUTS = {
    "a ticket the tracker does not hold": ("one-checkout D1", "the tracker holds no ticket one-checkout"),
    "a question its ticket does not ask": ("two-main-checkouts D4", "two-main-checkouts asks no question D4"),
    "a detail entry of its closing comment": ("two-main-checkouts D3", "two-main-checkouts asks no question D3"),
    "a question its ticket has ruled": ("two-main-checkouts D2", "was ruled 2026-10-20 (drop it.)"),
    "a question of a ticket done": ("done-checkouts D1", "done-checkouts is done"),
}


@pytest.mark.parametrize("handle, said", PUTS.values(), ids=PUTS)
def test_a_record_putting_to_the_user_a_ticket_question_its_ticket_does_not_hold_open_goes_back(
    handle: str, said: str, worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """ticket-questions-at-the-top-of-the-session-page: a ticket's question waits at the top only
    while its ticket holds it open, so one that names nothing there, or nothing open, would never
    reach the user; the send-back names the line, and one its ticket holds open passes."""
    tickets = worked_example.parents[2] / "agent" / "tickets"
    (tickets / "two-main-checkouts.md").write_text(TICKET_ASKING)
    (tickets / "done-checkouts.md").write_text(TICKET_ASKING.replace("status: open", "status: done"))
    record = worked_example / "turns" / "04.md"
    text = record.read_text().replace("*my pick*", "").replace(
        "## Questions\n\n", f"## Questions\n\n- [Q8] **Sync?**\n  - Ticket: {handle}\n  - (a) Yes\n  - (b) No\n", 1)
    assert text != record.read_text(), "record 04 asks a question of its own"
    record.write_text(text)
    answer = run(wrote(record, writing))
    assert answer.startswith(f"{record}:{text.splitlines().index(f'  - Ticket: {handle}') + 1}: ") and said in answer
    assert END in answer

    record.write_text(text.replace(handle, "two-main-checkouts D1"))
    assert run(wrote(record, writing, "Edit")) == ""


def test_a_record_linking_a_file_that_does_not_exist_goes_back_until_the_link_finds_it(
    worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """The turn waits for its artefacts, so a link to nothing is a path written wrong: here an
    artefact of the session's own work, which sits in its directory's `show/`, not the repo's. The
    send-back names the line and the file the path came to; once the file is where `show/` points,
    the record passes."""
    record = worked_example / "turns" / "04.md"
    text = record.read_text().replace("## Links\n\n", "## Links\n\n- [The rule's diff](show/rule.html): the polling rule\n", 1)
    assert text != record.read_text(), "record 04 has links"
    (worked_example.parents[2] / "show").mkdir()
    (worked_example.parents[2] / "show" / "rule.html").touch()  # the repo root's, which a show/ path is not
    record.write_text(text)
    answer = run(wrote(record, writing))
    line = text.splitlines().index("- [The rule's diff](show/rule.html): the polling rule") + 1
    assert answer.startswith(f"{record}:{line}: show/rule.html is {worked_example / 'show' / 'rule.html'}, which does not exist")
    assert END in answer

    (worked_example / "show").mkdir()
    (worked_example / "show" / "rule.html").write_text(marked("<p>The rule</p>", "read"))
    assert run(wrote(record, writing, "Edit")) == ""


PUT = {
    "under Links": "## Links\n\n- [The page]({path}): it\n",
    "under a question": "## Questions\n\n- [Q90] **Which one?**\n  - (a) One\n  - (b) Two\n  - [The page]({path}): both\n",
    "as a path in the Details": "## Details\n\nIt is `{path}`.\n\n",
}


@pytest.mark.parametrize("put", PUT.values(), ids=PUT)
def test_a_record_linking_a_page_goes_back_until_the_page_was_read_cold(
    put: str, worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """A page changed since its read counts as unread; one whose read failed says so itself and passes."""
    page = worked_example / "show" / "rule.html"
    page.parent.mkdir()
    page.write_text("<p>The rule</p>")
    record = worked_example / "turns" / "04.md"
    text = record.read_text()
    record.write_text(text.replace(put.split("\n")[0] + "\n\n", put.format(path="show/rule.html"), 1))
    assert record.read_text() != text
    for unread in ("<p>The rule</p>", marked("<p>The rule</p>", "read").replace("rule", "rules")):
        page.write_text(unread)
        answer = run(wrote(record, writing))
        assert answer.startswith(f"{record}:") and f"Run `cold-read {page}`" in answer and END in answer
    for read in (marked("<p>The rule</p>", "read"), marked("<p>The rule</p>", "unread: no network")):
        page.write_text(read)
        assert run(wrote(record, writing, "Edit")) == ""


NO_AGENTS_PAGE = {
    "a diff's page": ("agent/show/x/diff.html", lambda: (Path(session_page.__file__).parents[2] / "bin" / "diffview.html").read_text()),
    "a blind test": ("agent/show/x/blind-q7.html", lambda: blind_test.page(
        {"question": "Q7", "title": "Style", "options": {"a": "one", "b": "two"}, "pairs": [{"a": "x", "b": "y"}]}, SESSION)),
    "a page of a skill of mx's": ("mx/skills/show/examples/page.html", lambda: "<p>"),
    "a figure": ("agent/show/x/figure.svg", lambda: "<svg/>"),
}


@pytest.mark.parametrize("path, text", NO_AGENTS_PAGE.values(), ids=NO_AGENTS_PAGE)
def test_a_file_that_is_no_page_an_agent_wrote_for_the_user_needs_no_cold_read(
    path: str, text: Callable[[], str], worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    file = project_of(worked_example) / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text())
    record = worked_example / "turns" / "04.md"
    record.write_text(record.read_text().replace("## Links\n\n", f"## Links\n\n- [It]({path}): it\n", 1))
    assert run(wrote(record, writing)) == ""


SECRETS = {
    "in ~/.ssh": ".ssh/id_ed25519", "in ~/.dotfiles/secrets": ".dotfiles/secrets/api/token", "a project's .env": "repos/app/.env",
    "a .env of one stage": "repos/app/.env.local",
}
LISTED = ("## Links\n\n", "## Links\n\n- [The file]({path}): it\n")
LINKING = {
    "as a path in the Details": ("## Details\n\n", "## Details\n\nIt is in `{path}`.\n\n"),
    "as a blind question's page": ("## Questions\n\n", "## Questions\n\n- [Q90] **Which one?**\n  - Blind: {path}\n"),
}


@pytest.mark.parametrize("secret, section, linking", [
    *(pytest.param(secret, *LISTED, id=name) for name, secret in SECRETS.items()),
    *(pytest.param(".ssh/id_ed25519", *where, id=name) for name, where in LINKING.items())])
def test_a_record_linking_a_file_that_holds_a_secret_goes_back_until_it_only_names_it(
    secret: str, section: str, linking: str, worked_example: Path, writing: Path, run: Callable[[dict], str],
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """The hub is never given such a file, so the writer is told its link opens nothing; plain text is no link."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    file = tmp_path / "home" / secret
    file.parent.mkdir(parents=True)
    file.touch()
    record = worked_example / "turns" / "04.md"
    text = record.read_text()
    record.write_text(text.replace(section, linking.format(path=file), 1))
    answer = run(wrote(record, writing))
    assert answer.startswith(f"{record}:") and f"{file} holds a secret" in answer and END in answer
    record.write_text(text.replace("## Details\n\n", f"## Details\n\nIt is in {file}.\n\n", 1))
    assert run(wrote(record, writing, "Edit")) == ""


def test_a_symlink_to_a_secret_is_one_and_an_env_file_of_placeholders_is_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "id_ed25519").touch()
    (tmp_path / "key.txt").symlink_to(tmp_path / ".ssh" / "id_ed25519")
    (tmp_path / ".env.example").touch()
    assert session_page.holds_secret(tmp_path / "key.txt")
    assert not session_page.holds_secret(tmp_path / ".env.example")


def test_the_users_own_words_naming_a_secret_leave_the_record_alone(
    worked_example: Path, writing: Path, run: Callable[[dict], str], tmp_path: Path,
) -> None:
    """The page shows an answer in the frontmatter as the user wrote it, and links nothing in it."""
    (tmp_path / ".env").touch()
    record = worked_example / "turns" / "04.md"
    front, body = record.read_text().split("\n---\n", 1)
    answer = re.search(r"^  Q\d+: .*$", front, re.M).group()
    record.write_text(front.replace(answer, f"{answer.split(':')[0]}: 'rotated, see `{tmp_path / '.env'}`'") + "\n---\n" + body)
    assert run(wrote(record, writing)) == ""


def test_a_ticket_question_ruled_while_its_turn_runs_leaves_the_turns_later_writes_alone(
    worked_example: Path, transcript: Path, run: Callable[[dict], str],
) -> None:
    """A ticket's question can be ruled while the turn that put it to the user still runs, so only a
    write of the turn's own record checks it: record 04 put one the ticket has ruled since, and the
    turn's later write of session.md goes through."""
    ticket = worked_example.parents[2] / "agent" / "tickets" / "two-main-checkouts.md"
    ticket.write_text(TICKET_ASKING.replace("Or on a timer.\n", "Or on a timer.\n  - Ruled 2026-10-21: on every commit.\n"))
    record = worked_example / "turns" / "04.md"
    record.write_text(record.read_text().replace(
        "## Questions\n\n", "## Questions\n\n- [Q8] **Sync?**\n  - Ticket: two-main-checkouts D1\n  - (a) Yes\n  - (b) No\n", 1))
    assert run(wrote(worked_example / "session.md", transcript, "Edit")) == ""


RETIRED = {
    "two options marked as the agent's pick": (
        "- [Q8] **Sync?**\n  - (a) Yes *my pick*\n  - (b) No *my pick*\n", 3, "a second *my pick*"),
    "a ticket's question put as its bare handle": (
        "- [two-main-checkouts D1]\n", 1, "`- Ticket: <slug> D3` sub-item"),
    "a question sending the user to a turn for what it leans on": (
        "- [Q8] **Cut [these lines](#t03)?**\n  - (a) Yes\n  - (b) No\n", 1, "carries everything it leans on"),
}
CURRENT = "- [Q8] **Cut these lines?**\n  - (a) Yes *my pick*\n  - (b) No\n  - Recap: the lines\n    - one\n    - two\n"


@pytest.mark.parametrize("asked, line, said", RETIRED.values(), ids=RETIRED)
def test_a_record_written_in_a_retired_form_goes_back_with_what_replaced_it(
    asked: str, line: int, said: str, worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """what-waits-on-you-rethought: everything put to the user
    is a session Qn, and a card carries what it leans on. A question marks one pick at most
    (a-question-holds-only-what-decides-it D1). Older records keep reading, so only the record the turn writes is checked; the same question in
    the current form passes."""
    tickets = worked_example.parents[2] / "agent" / "tickets"
    (tickets / "two-main-checkouts.md").write_text(TICKET_ASKING)
    record = worked_example / "turns" / "04.md"
    text = record.read_text().replace("*my pick*", "")
    at = text.splitlines().index("## Questions") + 2
    record.write_text(text.replace("## Questions\n\n", f"## Questions\n\n{asked}", 1))
    answer = run(wrote(record, writing))
    assert answer.startswith(f"{record}:{at + line}: ") and said in answer and END in answer

    record.write_text(text.replace("## Questions\n\n", f"## Questions\n\n{CURRENT}", 1))
    assert run(wrote(record, writing, "Edit")) == ""


@pytest.mark.parametrize("text, line, said", TICKET_QUESTION_UNPARSEABLE.values(), ids=TICKET_QUESTION_UNPARSEABLE)
def test_a_ticket_question_written_like_the_sessions_own_goes_back_saying_it_lives_in_its_ticket(
    text: str, line: int, said: str, worked_example: Path, writing: Path, run: Callable[[dict], str],
) -> None:
    """Its words, its options and its ruling live in its ticket, and the send-back says so, at the
    line the reader gave up on."""
    record = worked_example / "turns" / "04.md"
    record.write_text(text)
    answer = run(wrote(record, writing))
    assert answer.startswith(f"{record}:{line}: ") and said in answer


# ---- what it leaves alone ---------------------------------------------------


@pytest.mark.starts_process
def test_a_write_that_is_no_record_of_this_session_is_let_through(
    worked_example: Path, writing: Path, tmp_path: Path, run: Callable[[dict], str],
 attended: Path, tmp_path_factory: pytest.TempPathFactory,
) -> None:
    """The hook runs on every file edit of every session: a file elsewhere in the project, a record
    of another session, or a file in this session's directory that is no record of it, is no
    business of this one, broken records or not; nor is a file whose path carries the id of a session
    that has no directory and works in no project, such as one in its scratchpad."""
    (worked_example / "turns" / "04.md").write_text("no frontmatter\n")
    code = project_of(worked_example) / "src" / "ledger.py"
    code.parent.mkdir()
    code.write_text("")
    other = worked_example.parent / "8e0f1c22-0000-0000-0000-000000000000" / "turns" / "01.md"
    other.parent.mkdir(parents=True)
    other.write_text("no frontmatter\n")
    inside = worked_example / "drafts" / "notes.md"
    inside.parent.mkdir()
    inside.write_text("")
    for path in (code, other, inside):
        assert run(wrote(worked_example / "turns" / "04.md", writing) | {"tool_input": {"file_path": str(path)}}) == ""
    assert [entry["why"] for entry in logged(attended, "verb")] == ["no record of this session"], "only the path in its directory is read past the path"
    loose = "0f0e0d0c-0000-0000-0000-000000000000"  # a session with no directory
    scratch = tmp_path_factory.mktemp("loose") / loose / "scratchpad" / "notes.md"
    scratch.parent.mkdir(parents=True)
    scratch.write_text("")
    outside = wrote(worked_example / "turns" / "04.md", writing) | {"session_id": loose, "cwd": str(scratch.parent)}
    assert run(outside | {"tool_input": {"file_path": str(scratch)}}) == ""


# What a session writes first in each place: a turn record, and the session record.
WRITTEN = {"turns/05.md": "---\ndate: 2026-09-23\n---\n\n# Round 4\n\n## Details\n\nThe second bank.\n",
           "session.md": f"---\nsession: {SESSION}\nrepo: /srv/ledger\n---\n\n# Ledger: the second bank\n"}


@pytest.mark.parametrize("record, content", WRITTEN.items(), ids=WRITTEN)
def test_a_record_written_in_the_agent_repos_sessions_goes_back_naming_the_sessions_directory(
    record: str, content: str, worked_example: Path, writing: Path, run: Callable[[dict], str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A session that read its directory from `session-page` while records still went in the agent
    repo has that directory in its context: a record written there is one the page never reads, so
    the agent hears where to write it."""
    old = project_of(worked_example) / "agent" / "sessions" / worked_example.name / record
    old.parent.mkdir(parents=True)
    old.write_text(content)
    said = run(wrote(worked_example / "turns" / "04.md", writing) | {"tool_input": {"file_path": str(old), "content": content}})
    assert str(old) in said and str(worked_example) in said


@pytest.mark.parametrize("marker, value", LEFT_ALONE.values(), ids=LEFT_ALONE)
def test_a_session_nobody_reads_the_page_of_is_left_alone(
    marker: str, value: str, worked_example: Path, writing: Path, run: Callable[[dict], str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(marker, value)
    record = worked_example / "turns" / "04.md"
    assert run(wrote(record, writing)) == ""
    record.write_text("no frontmatter\n")
    assert run(wrote(record, writing, "Edit")) == ""


# ---- how it runs ------------------------------------------------------------


def test_the_plugin_runs_the_hook_after_every_tool_that_writes_a_file() -> None:
    """The hooks.json entry is what puts P2 in a session: its matcher takes each tool whose call the page counts as a
    write."""
    hooks = json.loads((Path(__file__).parents[2] / "hooks" / "hooks.json").read_text())["hooks"]["PostToolUse"]
    (entry,) = [e for e in hooks if any(h["command"].endswith("/skills/session-page/write_hook.py") for h in e["hooks"])]
    assert all(re.fullmatch(entry["matcher"], tool) for tool in session_page.WRITES)
    assert not re.fullmatch(entry["matcher"], "Bash"), "session-page-hooks-skip-bash-calls#P1"


@pytest.mark.starts_process
def test_the_hook_as_claude_code_runs_it_answers_a_broken_record(worked_example: Path, writing: Path, tmp_path: Path) -> None:
    """The script itself, in a process of its own with the hook JSON on stdin, which is where its
    deferred imports run."""
    record = worked_example / "turns" / "04.md"
    record.write_text("no frontmatter\n")
    hook = Path(__file__).parent / "write_hook.py"
    env = {k: v for k, v in os.environ.items() if k not in UNATTENDED} | {"HOME": str(tmp_path)}
    done = subprocess.run([sys.executable, hook], input=json.dumps(wrote(record, writing)), capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"].startswith(f"{record}:")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
