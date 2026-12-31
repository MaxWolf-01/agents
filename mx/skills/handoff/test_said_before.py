# /// script
# requires-python = ">=3.11"
# dependencies = ["hypothesis", "pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Checks for `said_before.py`: what the user typed in the contexts before, with the turn records, as `pickup.py` prints it.
Run: uv run test_said_before.py

The seam is what `pickup.py` prints, for a handoff's `--preview` and for `--after`, over session directories and transcripts in a scratch home.
The oracle is the acceptance criteria of the ticket a-fresh-context-reads-his-own-words, each transcript entry in the shape its base harness or mx writes it.
"""

import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import example, given, strategies as st

import pickup
import said_before
from said_before import FURTHER_BACK, further_back

IDS = [f"{n}0000000-0000-0000-0000-000000000000" for n in range(1, 10)]
OLD, NEW = IDS[:2]
PEER = '<cross-session-message from-name="lead" from-mode="prompting">\nmerged, the tree is yours\n</cross-session-message>'
PICKUP = "Continue from /r/agent/handoffs/x.md: first run `/p/handoff/pickup.py /r/agent/handoffs/x.md`, which prints the handoff in full, retires it and links the session pages."


def typed(at: str, text: str) -> dict:
    return {"type": "user", "timestamp": f"2026-12-20T{at}:00+00:00", "uuid": at, "message": {"role": "user", "content": text}}


def queued(at: str, text: str, **more: object) -> dict:
    """As Claude Code keeps a message that came while a turn ran."""
    return {"type": "attachment", "timestamp": f"2026-12-20T{at}:00+00:00", "attachment": {"type": "queued_command", "prompt": text, **more}}


def replied(at: str, text: str = "ok") -> dict:
    return {"type": "assistant", "timestamp": f"2026-12-20T{at}:00+00:00", "message": {"content": [{"type": "text", "text": text}]}}


def hook_added(at: str, *texts: str) -> dict:
    return {"type": "attachment", "timestamp": f"2026-12-20T{at}:00+00:00", "attachment": {"type": "hook_additional_context", "content": list(texts)}}


def record(at: str, headline: str) -> str:
    return f"---\ndate: 2026-12-20\nwritten: 2026-12-20T{at}:00+00:00\n---\n\n# {headline}\n\n## Details\n\nAll of {headline}.\n"


Context = Callable[..., Path]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "lamp" / "agent" / "tickets").mkdir(parents=True)
    for variable in ("DISPATCH_WORKLOG", "CLAUDE_CODE_SESSION_ATTENDED", "ANTIGRAVITY_CONVERSATION_ID"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", NEW)
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.chdir(tmp_path / "lamp")
    return tmp_path / "claude"


@pytest.fixture
def context(home: Path) -> Context:
    """Makes a context of the transcript entries and the files of its page's `turns/` given; its directory."""
    def make(id: str, *entries: dict, previous: str = "", **turns: str) -> Path:
        directory = home / "session-pages" / id
        (directory / "turns").mkdir(parents=True)
        (directory / "agent-repo").write_text(f"{home.parent / 'lamp' / 'agent'}\n")
        (directory / "index.html").touch()
        for name, text in turns.items():
            (directory / "turns" / f"{name.removeprefix('t').replace('_', '-')}.md").write_text(text)
        if previous:
            (directory / "previous").write_text(f"{previous}\n")
        transcript = home / "projects" / "-lamp" / f"{id}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("".join(json.dumps(e) + "\n" for e in entries))
        return directory

    return make


@pytest.fixture
def printed(home: Path, in_process: Callable[..., subprocess.CompletedProcess]) -> Callable[..., str]:
    """What `--preview` prints of a context that ran nothing."""
    return lambda id=OLD: in_process(lambda: pickup.preview(id, lambda *command: "HEAD\n")).stdout


def spoken(text: str) -> list[str]:
    """The user's messages and the names of the records, in the order they stand."""
    return [said or file for said, file in re.findall(r'<user at="[^"]*">\n(.*?)\n</user>|<record file="([^"]*)"', text, re.S)]


def test_every_message_of_the_context_before_stands_in_order_with_the_records_it_led_to(context: Context, printed: Callable[..., str]) -> None:
    context(OLD, typed("09:00", "two banks\n\n# please"), queued("09:05", "and a third"), replied("09:06"), queued("09:12", "wait, the old one first"),
            typed("09:30", "good. `ship` it"), typed("09:50", "one more thing"),
            t01=record("09:10", "Three banks"), t02=record("09:40", "Shipped"), chat_20261220T093500Z="---\ndate: 2026-12-20\nchat: 2026-12-20T09:35:00+00:00\n---\n\nOn it.\n",
            t00=record("08:00", "Carried over"))
    text = printed()
    assert spoken(text) == ["two banks\n\n# please", "and a third", "01.md", "wait, the old one first", "good. `ship` it", "chat-20261220T093500Z.md", "02.md", "one more thing"]
    assert "All of Three banks." in text and "On it." in text and "Carried over" not in text


NOT_THEIRS = {
    "another session, as Claude Code takes it in": [typed("09:00", f"Another Claude session sent a message:\n{PEER}")],
    "another session, mid-turn": [queued("09:00", PEER)],
    "another session, typed into the terminal": [typed("09:00", "[k3f2 (the ledger)] merged, the tree is yours"), hook_added("09:00", "mx knows this session as rt46.\n\n[mx-mail:17-ab]")],
    "a job": [typed("09:00", "Job lint ended with exit 0 after 2 min: `make`. `job log lint` shows its output.")],
    "a finished task": [queued("09:00", "<task-notification>\n<task-id>b1</task-id>\n</task-notification>", commandMode="task-notification")],
    "idle-caches": [typed("09:00", "<command-name>/mx:handoff</command-name>\n<command-args>(asked by idle-caches, not by the user) The user has been away for 3h</command-args>")],
    "the pickup line": [typed("09:00", PICKUP)],
    "a command of the base harness's": [typed("09:00", "<command-name>/clear</command-name>\n<command-args></command-args>")],
}


@pytest.mark.parametrize("entries", NOT_THEIRS.values(), ids=NOT_THEIRS)
def test_what_the_user_did_not_type_is_not_brought_as_theirs(context: Context, printed: Callable[..., str], entries: list[dict]) -> None:
    context(OLD, *entries, replied("09:01"), typed("09:02", "mine"))
    assert spoken(printed()) == ["mine"]


THEIRS = {
    "words that open on a bracket": ([typed("09:00", "[Image #1] this is ugly")], "[Image #1] this is ugly"),
    "the same with mail beside it": ([typed("09:00", "[Image #1] this is ugly"), hook_added("09:00", "[k3f2] merged\n[mx-mail:17-ab]")], "[Image #1] this is ugly"),
    "words that hold a message still in the mailbox": ([typed("09:00", "is it true that it merged?"), hook_added("09:00", "[mx-mail:17-ab]")], "is it true that it merged?"),
    "words under the pickup line": ([typed("09:00", f"{PICKUP}\n\nand look at the third bank")], "and look at the third bank"),
    "words like the pickup line's": ([typed("09:00", "Continue from where you were")], "Continue from where you were"),
    "a skill": ([typed("09:00", "<command-name>/mx:show</command-name>\n<command-args>the grid</command-args>")], "/mx:show the grid"),
}


@pytest.mark.parametrize("entries, words", THEIRS.values(), ids=THEIRS)
def test_what_looks_like_somebody_elses_and_is_the_users_is_brought(context: Context, printed: Callable[..., str], entries: list[dict], words: str) -> None:
    context(OLD, *entries, replied("09:01"))
    assert spoken(printed()) == [words]


def test_of_the_contexts_further_back_the_newest_words_come_and_the_rest_is_named_by_its_path(context: Context, printed: Callable[..., str], home: Path) -> None:
    first, second, third, last = IDS[2:6]
    a = context(first, typed("06:00", "the first wish"))
    b = context(second, typed("07:00", "too long ago" + "z" * FURTHER_BACK), typed("07:10", "x" * (FURTHER_BACK // 2)), previous=first, t01=record("07:20", "Second"))
    context(third, typed("08:00", "not so long ago"), previous=second, t02=record("08:10", "Third"))
    context(last, typed("09:00", "y" * FURTHER_BACK), previous=third, t03=record("09:10", "Last"))
    text = printed(last)
    assert [words[:20] for words in spoken(text)] == ["x" * 20, "not so long ago", "y" * 20, "03.md"], "the context before is whole, whatever its length"
    assert "the 1 oldest of its 2 messages" in text and f"`{b / 'turns'}`" in text and f"`{home / 'projects' / '-lamp' / second}.jsonl`" in text
    assert f"The newest of them is {first}." in text and f"`{home / 'projects' / '-lamp' / first}.jsonl`" in text and a.is_dir()


@example([[]] * 1000)
@given(st.lists(st.lists(st.integers(1, FURTHER_BACK * 2), max_size=6), max_size=40))
def test_what_comes_of_the_contexts_further_back_has_a_bound_however_many_they_are(lengths: list[list[int]]) -> None:
    said_of = {f"c{n}": ["w" * length for length in those] for n, those in enumerate(lengths)}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(said_before, "transcript", lambda context: None)
        patch.setattr(said_before, "entries_of", lambda directory: [typed(f"{9 + n // 60:02d}:{n % 60:02d}", words) for n, words in enumerate(said_of[directory.name])])
        parts = further_back(iter([Path("/nowhere") / name for name in said_of]))
    assert sum(map(len, parts)) < FURTHER_BACK + 1000
    newest = [words for those in said_of.values() for words in reversed(those)]
    brought = spoken("\n".join(parts))[::-1]
    assert brought == newest[:len(brought)], "the newest, with none left out between"


def test_words_whose_transcript_is_elsewhere_are_said_to_be_missing(context: Context, printed: Callable[..., str], home: Path) -> None:
    context(OLD, t01=record("09:10", "Two banks"))
    (home / "projects" / "-lamp" / f"{OLD}.jsonl").unlink()
    assert spoken(text := printed()) == ["01.md"] and "what the user typed in it is missing here" in text


def test_a_record_that_does_not_parse_is_brought_as_it_stands(context: Context) -> None:
    context(OLD, typed("09:00", "two banks"), t01="# No date\n")
    assert spoken(pickup.hears(OLD)) == ["two banks", "01.md"]


def test_the_author_of_a_handoff_sees_in_the_preview_what_its_successor_gets(context: Context, printed: Callable[..., str], monkeypatch: pytest.MonkeyPatch) -> None:
    context(OLD, typed("09:00", "two banks"), t01=record("09:10", "Two banks"))
    successors = pickup.hears(OLD)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OLD)
    assert successors and successors in printed()


def test_a_context_cleared_with_no_handoff_leaves_its_words_too(context: Context, capsys: pytest.CaptureFixture) -> None:
    context(OLD, typed("09:00", "two banks"))
    context(NEW)
    pickup.go_on_after(OLD, lambda *directories: None, lambda *command: "HEAD\n")
    out = capsys.readouterr().out
    assert spoken(out) == ["two banks"] and "left nothing open.\n\n# What was said before" in out


def test_what_is_printed_opens_on_its_length_and_where_the_whole_of_it_is(context: Context, printed: Callable[..., str]) -> None:
    context(OLD, typed("09:00", "two banks"))
    first, _, rest = printed().partition("\n\n")
    assert f"all {len(rest):,} characters" in first and f"--preview {OLD}" in first


def test_words_that_cannot_be_read_hold_no_handoff_up(context: Context, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    def unreadable(directory: Path) -> list[dict]:
        raise OSError("the disk is gone")

    context(OLD, typed("09:00", "two banks"))
    monkeypatch.setattr(said_before, "entries_of", unreadable)
    assert pickup.hears(OLD) == "" and "said before: not known: OSError: the disk is gone" in capsys.readouterr().err


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
