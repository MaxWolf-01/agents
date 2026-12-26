"""What mx/bin/extract-conversation.py keeps of a Claude Code transcript: what was said, in order, and nothing of the machinery.

The transcripts are drawn as whole sessions, each entry beside what a reader of the session would call said in it, so the
extraction is checked against the conversation and not against itself.
"""

import json
import string
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from check import bin_module, checked

xc = bin_module("extract-conversation.py", "extract_conversation")

said = st.text(string.ascii_letters + " .,?é\"<>&\n\u2028\x85", min_size=1, max_size=40).map(str.strip).filter(bool)


def text(words: str) -> dict:
    return {"type": "text", "text": words}


@st.composite
def turn(draw) -> tuple[list, list[tuple[str, str]]]:
    """Some lines of a transcript and what was said in them, as (role, text)."""
    kind = draw(st.sampled_from(["typed", "blocks", "answer", "tool", "meta", "command", "question", "rejected", "other", "torn"]))
    words, more = draw(said), draw(said)
    if kind == "typed":
        return [{"type": "user", "message": {"role": "user", "content": words}}], [("user", words)]
    if kind == "blocks":  # a message with a picture between its texts
        return [{"type": "user", "message": {"content": [text(words), {"type": "image", "source": {}}, more]}}], [("user", f"{words}\n{more}")]
    if kind == "answer":
        return [{"type": "assistant", "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": more}, text(words)]}}], [("assistant", words)]
    if kind == "tool":  # a call, and what came back, an error of the tool's own among them
        error = draw(st.sampled_from(["", "<tool_use_error>", "Exit code 1\n", "Traceback (most recent call last):\n", "Sibling tool call errored"]))
        return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": words}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": bool(error), "content": error + more}]}}], []
    if kind == "meta":
        return [{"type": "user", "isMeta": True, "message": {"role": "user", "content": words}}], []
    if kind == "command":
        return [{"type": "user", "message": {"content": draw(st.sampled_from(["<command-name>/x</command-name>", "<local-command-stdout>"])) + words}}], []
    if kind == "question":
        ask = {"questions": [{"header": "Shape", "question": words, "options": [{"label": "A", "description": more}]}]}
        back = draw(st.sampled_from([more, [{"type": "image"}, text(more)]]))
        return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "q1", "name": "AskUserQuestion", "input": ask}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "q1", "content": back}]}}], \
            [("assistant", f"[Shape] {words}\n  - A: {more}"), ("user", more)]
    if kind == "rejected":  # the user's own words, given in place of a yes
        return [{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t9", "is_error": True, "content": words}]}}], \
            [("user", f"[Rejected tool call] {words}")]
    if kind == "torn":
        return [draw(st.sampled_from(['{"type": "user", "message": {"content": "cut sh', "", "  "]))], []
    return [draw(st.sampled_from([
        {"type": "file-history-snapshot", "message": {"content": words}}, {"type": "system", "content": words}, {"type": "user"},
        {"type": "user", "message": {"content": ""}}, {"type": "assistant", "message": {"content": [text(" \n")]}},
        {"type": "assistant", "message": {"content": {"type": "text", "text": words}}}]))], []


def session(tmp_path: Path, entries: list) -> Path:
    """Written as Claude Code's JSON.stringify writes it, which leaves U+2028 and U+0085 as they are."""
    path = tmp_path / "s.jsonl"
    path.write_text("".join((e if isinstance(e, str) else json.dumps(e, ensure_ascii=False)) + "\n" for e in entries))
    return path


def test_what_was_said_comes_out_in_order_and_nothing_else(tmp_path: Path):
    @checked(150)
    @given(st.lists(turn(), max_size=8))
    def holds(turns: list) -> None:
        path = session(tmp_path, [entry for entries, _ in turns for entry in entries])
        assert xc.extract_conversation(path) == [words for _, spoken in turns for words in spoken]

    holds()


@pytest.mark.parametrize("silent", [
    {"type": "system", "content": "x"}, {"type": "user"}, {"type": "user", "isMeta": True, "message": {"content": "x"}}, {"type": "user", "message": {"content": ""}},
    {"type": "assistant", "message": {"content": [{"type": "thinking", "thinking": "x"}]}}, {"type": "user", "message": {"content": "<command-name>/x</command-name>"}},
    "", '{"type": "us',
], ids=str)
def test_the_conversation_goes_on_past_an_entry_that_says_nothing(tmp_path: Path, silent: dict | str):
    before, after = ({"type": "user", "message": {"content": words}} for words in ("one", "two"))
    assert xc.extract_conversation(session(tmp_path, [before, silent, after])) == [("user", "one"), ("user", "two")]


def test_a_question_with_nothing_in_it_says_nothing(tmp_path: Path):
    asked = {"type": "tool_use", "id": "q1", "name": "AskUserQuestion", "input": {}}
    assert xc.extract_conversation(session(tmp_path, [{"type": "assistant", "message": {"content": [asked]}}])) == []


# --- the command


@pytest.fixture
def export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process):
    """The command on a session of six messages, m1 to m6, run in a project's directory: what it wrote."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    here = tmp_path / "work/proj"
    here.mkdir(parents=True)
    monkeypatch.chdir(here)
    project = tmp_path / "home/.claude/projects" / str(here).replace("/", "-")
    project.mkdir(parents=True)
    path = session(project, [{"type": ("assistant", "user")[i % 2], "message": {"content": f"m{i}"}} for i in range(1, 7)]).rename(project / "abc.jsonl")

    def run(*args: str) -> str:
        done = in_process(xc.main, *args)
        assert done.returncode == 0, done.stderr
        return done.stdout

    run.path, run.here = path, here
    return run


@pytest.mark.parametrize(("args", "kept"), [
    ("", "1-6"), ("--skip 2", "3-6"), ("--skip-last 2", "1-4"), ("--head 2", "1-2"), ("--tail 2", "5-6"), ("--skip-last 9", ""), ("--skip-last 6", ""),
    ("--skip 9", ""), ("--skip 1 --skip-last 1 --head 3 --tail 2", "3-4"),
])
def test_the_filters_apply_in_turn_and_the_export_says_which(export, args: str, kept: str):
    said = export("abc", *args.split())
    first, last = map(int, kept.split("-")) if kept else (1, 0)
    count = last - first + 1
    body = "".join(f"<{'ua'[i % 2 == 0]}>\nm{i}\n</{'ua'[i % 2 == 0]}>\n" for i in range(first, last + 1))
    filters = f' filters="{args}"' if args else ""
    whole = f'<session-export source="{export.path}" total="6" exported="{count}" roles="u=user a=assistant"{filters}>\n{body}</session-export>'
    assert (export.here / "abc.txt").read_text() == whole
    assert said == f"Exported {count}/6 messages to {export.here}/abc.txt\n  {len(whole):,} chars, ~{len(whole) // 4:,} tokens\n"


def test_a_session_is_found_by_its_path_in_this_project_or_in_any(export, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process):
    other = tmp_path / "home/.claude/projects/-other"
    other.mkdir()
    (other.parent / "a-file").write_text("")
    for place in (other, *(other.with_name(f"-copy-{n}") for n in range(6))):  # a directory lists them in no order
        place.mkdir(exist_ok=True)
        (place / "abc.jsonl").write_text("")
    (other / "far.jsonl").write_text("")
    assert xc.find_session_path("abc") == (export.path, "abc")
    assert xc.find_session_path("far") == (other / "far.jsonl", "far")
    assert xc.find_session_path(str(other / "far.jsonl")) == (other / "far.jsonl", "far")
    export(str(export.path), "out.xml")
    assert (export.here / "out.xml").read_text().startswith("<session-export ")
    gone = in_process(xc.main, "nope")
    assert (gone.returncode, gone.stderr) == (1, "Session not found: nope\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert in_process(xc.main, "abc").stderr == "Session not found: abc\n"
