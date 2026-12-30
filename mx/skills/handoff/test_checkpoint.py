# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest"]
# ///
"""Checks for the context hooks in `checkpoint.py`. Run: uv run test_checkpoint.py

The seam is what each hook decides, from the tokens and marks and from a handoffs directory, and the script's `main` on
the event's JSON, with the state directory and the marks in the environment.
The oracle is the ticket [A long session hears where its context stands](../../../agent/tickets/context-checkpoints.md):
a session a hub shows is told at its start that it may hand off; one crossing a mark is told once per mark, by the mechanism and not by a rule it remembers;
a print-mode session and a subagent are told nothing; a dispatched worker is told once, at its own
mark, which its contract acts on (`agent/tickets/tickets-cut-by-independent-context.md`: a long
build hands off at 400k tokens instead of compacting); after /clear a fresh
session in a project whose agent repo holds a continuation the cleared session wrote is handed the
handoff skill's pickup line, and one with no such handoff goes on from the cleared session's page, where it has one.
"""

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import checkpoint
from base_harness import context_tokens

SKILL = Path(__file__).resolve().parent / "SKILL.md"
HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"
WORKER_CONTRACT = Path(__file__).resolve().parents[1] / "dispatch" / "worker-prompt.md"


def turn(kind: str, **usage: int) -> str:
    """One transcript line, as Claude Code writes them: the usage is the request's own."""
    if kind == "assistant":
        return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}],
                                                           "usage": {"input_tokens": 3, "output_tokens": 9, **usage}}}) + "\n"
    return json.dumps({"type": kind, "message": {"role": "user", "content": [{"type": "tool_result", "content": "x" * 50}]}}) + "\n"


@pytest.fixture
def hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_process: Callable[..., subprocess.CompletedProcess]) -> Callable[..., dict]:
    """Run a hook on an event, with a state directory of the check's own: the hook's output, empty where it says nothing.
    What it put on stderr is `hook.stderr`."""
    for variable in ("DISPATCH_WORKLOG", "CLAUDE_CODE_SESSION_ATTENDED", "MX_CONTEXT_MARK"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    def run(mode: str, event: dict, *args: str) -> dict:
        done = in_process(checkpoint.main, mode, *args, stdin=json.dumps(event))
        run.stderr = done.stderr
        return json.loads(done.stdout or "{}").get("hookSpecificOutput", {})

    return run


def context(said: dict) -> str:
    return said.get("additionalContext", "")


def logged(tmp_path: Path) -> list[dict]:
    path = tmp_path / "state" / "mx" / "hooks.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def event(transcript: Path, session: str = "s1", name: str = "PostToolBatch") -> dict:
    return {"session_id": session, "transcript_path": str(transcript), "hook_event_name": name, "cwd": str(transcript.parent)}


# Each is the mark a session was told of (0 for none), the tokens its context stands at, the mark it stands told of from
# then on, and the one it is told of now.
MARKS = [500_000, 600_000]
HEARD = {
    "under every mark": (0, 150_000, 0, None),
    "one token under the mark": (0, 499_999, 0, None),
    "at the mark": (0, 500_000, 500_000, 500_000),
    "the same mark again": (500_000, 500_001, 500_000, None),
    "between the marks": (500_000, 550_000, 500_000, None),
    "past the second": (500_000, 610_000, 600_000, 600_000),
    "past both at once": (0, 610_000, 600_000, 600_000),
    "past the last, told of it": (600_000, 900_000, 600_000, None),
    "fallen back under every mark": (600_000, 30_000, 0, None),
    "fallen back between the marks": (600_000, 550_000, 500_000, None),
}


@pytest.mark.parametrize("told, tokens, stands, says", HEARD.values(), ids=HEARD)
def test_a_session_hears_each_mark_once_and_again_after_its_context_fell_back(told: int, tokens: int, stands: int, says: int | None) -> None:
    """A compaction keeps the session id and drops the context; the marks above what is left are unsaid again."""
    assert checkpoint.heard(tokens, told, MARKS) == (stands, says)


def test_the_notes_leave_the_judgment_to_the_session_until_the_last_which_says_it_is_due() -> None:
    marks = [400_000, 500_000, 600_000]
    first, again, due = (checkpoint.note(mark + 1000, mark, marks, worker=False) for mark in marks)
    assert "stands at 401k tokens. Judge whether to hand off" in first and "asked again at 500k; at 600k it is due" in first
    assert "stands at 501k tokens. Judge again" in again and "at 600k it is due" in again
    assert "stands at 601k tokens, and its hand-off is due" in due and "end this turn" in due


def test_a_workers_note_points_at_a_section_its_contract_has() -> None:
    note = checkpoint.note(401_000, 400_000, [400_000], worker=True)
    assert note.startswith("Context checkpoint: this worker's context stands at 401k tokens, past its mark (400k)."), note
    pointed = note.split("under ")[-1].strip('".')
    assert f"**{pointed}**" in WORKER_CONTRACT.read_text(), f"the note points at {pointed!r}, which the contract does not name"


def test_a_session_is_told_of_a_mark_once_and_another_on_its_own_account(tmp_path: Path, hook: Callable[..., dict]) -> None:
    transcript = tmp_path / "s1.jsonl"

    def hears(tokens: int, session: str = "s1") -> str:
        transcript.write_text(turn("assistant", cache_read_input_tokens=tokens - 3) + turn("user"))
        return context(hook("checkpoint", event(transcript, session)))

    assert hears(399_999) == "", "one token under the mark is under it"
    assert "Judge whether" in hears(400_000)
    assert [hears(499_999), hears(500_000) != "", hears(599_999), "is due. Write" in hears(600_000), hears(900_000)] == ["", True, "", True, ""]
    assert hears(30_000) == "" and "Judge whether" in hears(410_000), "a compaction, and the way back up"
    other = hook("checkpoint", event(transcript, session="s2", name="UserPromptSubmit"))
    assert other["hookEventName"] == "UserPromptSubmit" and "Judge whether" in context(other)
    assert [l["session_id"] for l in logged(tmp_path) if l["decision"] == "said"] == ["s1"] * 4 + ["s2"]


def test_a_record_no_reading_can_trust_counts_as_never_told(tmp_path: Path, hook: Callable[..., dict]) -> None:
    transcript = tmp_path / "s1.jsonl"
    transcript.write_text(turn("assistant", cache_read_input_tokens=550_000))
    (tmp_path / "state" / "mx" / "checkpoints").mkdir(parents=True)
    (tmp_path / "state" / "mx" / "checkpoints" / "s1").write_text("garbage")
    assert "Judge again" in context(hook("checkpoint", event(transcript)))
    assert (tmp_path / "state" / "mx" / "checkpoints" / "s1").read_text() == "500000"


def test_the_mark_comes_from_the_environment_so_a_demo_can_cross_it(tmp_path: Path, hook: Callable[..., dict], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MX_CONTEXT_MARK", "20000")
    transcript = tmp_path / "s1.jsonl"
    transcript.write_text(turn("assistant", cache_read_input_tokens=21_000))
    assert "again at 25k; at 30k it is due" in context(hook("checkpoint", event(transcript)))
    monkeypatch.setenv("DISPATCH_WORKLOG", str(tmp_path / "log"))
    assert "past its mark (20k)" in context(hook("checkpoint", event(transcript, session="s2")))


def test_the_last_assistant_message_is_found_behind_a_line_longer_than_the_read_block(tmp_path: Path) -> None:
    transcript = tmp_path / "s1.jsonl"
    transcript.write_text(turn("assistant", cache_read_input_tokens=550_000)
                          + json.dumps({"type": "user", "message": {"content": "y" * 200_000}}) + "\n"
                          + json.dumps({"type": "system", "content": "z" * 100_000}) + "\n")
    assert context_tokens(transcript) == 550_003


def test_a_line_naming_an_assistant_message_that_is_not_one_is_read_past(tmp_path: Path) -> None:
    """Claude Code writes `api-request-blob` lines after a turn, carrying a request whose messages name the
    assistant role; only an assistant message's usage is what the last request sent."""
    transcript = tmp_path / "s1.jsonl"
    blob = {"type": "api-request-blob", "message": {"role": "assistant", "content": [], "usage": {"cache_read_input_tokens": 900_000}}}
    transcript.write_text(turn("assistant", cache_read_input_tokens=550_000) + json.dumps(blob) + "\n")
    assert context_tokens(transcript) == 550_003


# Where in the assistant line the block boundary falls, as how much of the line the last block
# holds: its second half, or all but its first characters, which holds its "assistant" too.
CUTS = {"mid-line": lambda line: len(line) // 2, "just past its start": lambda line: len(line) - 5}


@pytest.mark.parametrize("cut", CUTS.values(), ids=CUTS)
def test_an_assistant_line_cut_by_a_read_block_boundary_is_read_whole(tmp_path: Path, cut) -> None:
    """The file is read from its end in 64 KiB blocks; the line a block boundary falls inside is
    completed by the next block, not dropped."""
    block = 64 * 1024
    assistant = turn("assistant", cache_read_input_tokens=550_000)
    held = cut(assistant)
    trailer = json.dumps({"type": "system", "content": "z" * (block - held - 40)}) + "\n"
    trailer = trailer + "\n" * (block - held - len(trailer))  # the boundary lands inside the line
    transcript = tmp_path / "s1.jsonl"
    transcript.write_text(turn("user") + assistant + trailer)
    size = transcript.stat().st_size
    assert len(turn("user")) < size - block < len(turn("user")) + len(assistant), "the boundary is inside the assistant line"
    assert context_tokens(transcript) == 550_003


def test_a_print_mode_session_and_a_subagent_hear_nothing(tmp_path: Path, hook: Callable[..., dict], monkeypatch: pytest.MonkeyPatch) -> None:
    transcript = tmp_path / "s1.jsonl"
    transcript.write_text(turn("assistant", cache_read_input_tokens=650_000))
    assert hook("checkpoint", {**event(transcript), "agent_id": "a1", "agent_type": "Explore"}) == {}
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ATTENDED", "0")
    assert hook("checkpoint", event(transcript)) == {}
    assert not (tmp_path / "state" / "mx" / "checkpoints").exists(), "nothing was recorded for a session that was not told"
    assert [l["why"] for l in logged(tmp_path)] == ["subagent", "unattended session"]


def test_a_worker_is_told_once_at_its_own_mark(tmp_path: Path, hook: Callable[..., dict], monkeypatch: pytest.MonkeyPatch) -> None:
    """A worker runs in print mode, so the worklog its runner sets is what tells it from an
    unattended session."""
    monkeypatch.setenv("DISPATCH_WORKLOG", str(tmp_path / "log"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ATTENDED", "0")
    transcript = tmp_path / "s1.jsonl"
    said = []
    for tokens in (399_000, 401_000, 650_000):
        transcript.write_text(turn("assistant", cache_read_input_tokens=tokens))
        said.append("past its mark (400k)" in context(hook("checkpoint", event(transcript))))
    assert said == [False, True, False]


@pytest.fixture
def hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Something listens where the container hub does."""
    with tempfile.TemporaryDirectory(prefix="hub-") as there, socket.socket(socket.AF_UNIX) as listening:
        listening.bind(f"{there}/hub.sock")
        listening.listen()
        monkeypatch.setenv("CONTAINER_HUB_SOCKET", f"{there}/hub.sock")
        monkeypatch.setattr(checkpoint, "session_directory", lambda cwd, session: tmp_path / session if (cwd / "agent").is_dir() else None)  # which asks git
        yield


def starts(where: Path) -> dict:
    return {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup", "cwd": str(where)}


def test_a_session_the_hub_shows_starts_with_one_sentence_that_it_may_hand_off(hub: None, repo: Path, hook: Callable[..., dict]) -> None:
    said = context(hook("start", starts(repo)))
    assert said == checkpoint.MAY and said.count(". ") == 0 and "the mx handoff skill" in said


@pytest.mark.parametrize("why", ["a dispatched worker", "a print-mode session", "no agent repo", "no hub"])
def test_a_session_nobody_hands_off_starts_without_it(hub: None, repo: Path, tmp_path: Path, hook: Callable[..., dict], monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    where = repo
    if why == "no agent repo":
        (where := tmp_path / "elsewhere").mkdir()
    else:
        monkeypatch.setenv(*{"a dispatched worker": ("DISPATCH_WORKLOG", "/w/log"), "a print-mode session": ("CLAUDE_CODE_SESSION_ATTENDED", "0"),
                             "no hub": ("CONTAINER_HUB_SOCKET", str(tmp_path / "none.sock"))}[why])
    assert hook("start", starts(where)) == {}


@pytest.mark.parametrize("says, goes_on", [("goes-on: here", True), ("", False), ("title: goes-on: here", False)])
def test_a_handoff_says_in_its_frontmatter_that_the_session_goes_on_from_it(says: str, goes_on: bool) -> None:
    text = f"---\nsession: s1\n{says}\n---\n\n# Next\n\ngoes-on: here\n"
    assert (checkpoint.goes_on_here(text), checkpoint.continuation_of(text, "s1")) == (goes_on, True)


def test_the_skill_shows_the_line_the_hub_reads() -> None:
    [shown] = re.findall(r"```markdown\n(---\n.*?---\n)```", SKILL.read_text(), re.S)
    assert checkpoint.goes_on_here(shown)


def test_a_transcript_with_no_assistant_message_or_none_at_all_says_nothing(tmp_path: Path, hook: Callable[..., dict]) -> None:
    transcript = tmp_path / "s1.jsonl"
    transcript.write_text(turn("user"))
    assert hook("checkpoint", event(transcript)) == hook("checkpoint", event(tmp_path / "missing.jsonl")) == {}
    assert [l["why"] for l in logged(tmp_path)] == ["no assistant message in the transcript"] * 2


def test_an_event_missing_what_claude_code_always_sends_fails_loudly(hook: Callable[..., dict]) -> None:
    with pytest.raises(KeyError, match="transcript_path"):
        hook("checkpoint", {"session_id": "s1"})
    hook("ended", {"session_id": "s1", "reason": "clear"})
    assert "ended <pid>" in hook.stderr


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A project holding its agent repo at agent/, with a handoffs directory."""
    (tmp_path / "lamp" / "agent" / "tickets").mkdir(parents=True)
    (tmp_path / "lamp" / "agent" / "handoffs").mkdir()
    return tmp_path / "lamp"


def handoff(repo: Path, name: str, session: str, said: str = "") -> Path:
    """`said` is a line that older handoffs carried in their frontmatter."""
    path = repo / "agent" / "handoffs" / name
    path.write_text(f"---\nsession: {session}\n{said}---\n\n# Where things stand\n")
    return path


def pickup_line(path: Path) -> str:
    """The line the handoff skill has the user type, with the path filled in: what the hook says."""
    line = next(l for l in SKILL.read_text().splitlines() if l.startswith("Continue from <absolute path>:"))
    return line.replace("<base directory>", str(Path(checkpoint.__file__).parent)).replace("<absolute path>", str(path))


def test_the_handoff_a_session_left_is_the_last_it_wrote_and_no_other_sessions(repo: Path) -> None:
    handoffs = repo / "agent" / "handoffs"
    handoff(repo, "2026-09-26-other.md", "someone-else")
    handoff(repo, "2026-09-26-prefix.md", "old-10")
    cites = handoff(repo, "2026-09-26-cites.md", "someone-else")
    cites.write_text(cites.read_text() + "\nContinues from session: old-1, whose handoff this cites.\n")
    # no frontmatter, so the session it names in its text is no claim to have written it
    (handoffs / "notes.md").write_text("Notes on old-1.\nsession: old-1\n")
    fork = handoff(repo, "2026-09-27-flaky-e2e.md", "old-1", "purpose: fork\n")
    assert checkpoint.continuation(handoffs, "old-1") is None
    older = handoff(repo, "2026-09-26-older.md", "old-1", "purpose: continuation\n")
    assert checkpoint.continuation(handoffs, "old-1") == older.resolve()
    mine = handoff(repo, "2026-09-20-effort.md", "old-1")  # the newest written, whatever its name says
    now = mine.stat().st_mtime
    os.utime(older, (now - 100, now - 100))
    os.utime(fork, (now + 100, now + 100))
    assert checkpoint.continuation(handoffs, "old-1") == mine.resolve()


@pytest.mark.starts_process
def test_after_clear_the_fresh_session_of_the_same_process_is_handed_the_pickup_line_once(repo: Path, tmp_path: Path, hook: Callable[..., dict]) -> None:
    mine = handoff(repo, "2026-09-26-effort.md", "old-1")
    assert hook("ended", {"session_id": "old-1", "reason": "clear"}, "4242") == {}
    fresh = {"session_id": "new-1", "source": "clear", "cwd": str(repo)}
    assert hook("started", fresh, "4243") == {}, "another Claude Code process's /clear"
    said = hook("started", fresh, "4242")
    assert (said["hookEventName"], context(said)) == ("SessionStart", pickup_line(mine.resolve())), "the pickup is the skill's own line"
    assert hook("started", fresh, "4242") == {}, "the record is consumed by the pickup"
    assert context(hook("after", fresh, "old-1")) == pickup_line(mine.resolve()), "where the session it was cleared from is named, as pi does"
    assert [(l["hook"], l["decision"]) for l in logged(tmp_path)] == [("ended", "recorded"), ("started", "quiet"), ("started", "said"), ("started", "quiet"), ("after", "said")]


@pytest.mark.starts_process
def test_the_plugin_registers_the_three_hooks_and_hands_the_pair_one_pid(tmp_path: Path, repo: Path) -> None:
    """What hooks.json says, and what its commands do run from one shell, which is what Claude
    Code is to the two /clear hooks: the pid they pass is the same, so the pair meets."""
    hooks = json.loads(HOOKS.read_text())
    commands = {event: [(group.get("matcher"), h["command"]) for group in hooks["hooks"].get(event, []) for h in group["hooks"]]
                for event in ("PostToolBatch", "UserPromptSubmit", "SessionEnd", "SessionStart")}
    tail = "/skills/handoff/checkpoint.py"
    registered = {event: [(matcher, command.partition(tail)[2]) for matcher, command in said if tail in command]
                  for event, said in commands.items()}
    assert registered == {"PostToolBatch": [(None, " checkpoint")], "UserPromptSubmit": [(None, " checkpoint")],
                          "SessionEnd": [("clear", " ended $PPID")], "SessionStart": [("clear", " started $PPID"), ("startup|clear|compact", " start")]}

    mine = handoff(repo, "2026-09-26-effort.md", "old-1")
    ended = next(c for _, c in commands["SessionEnd"] if tail in c)
    started = next(c for _, c in commands["SessionStart"] if tail + " started" in c)
    script = (f"printf '%s' '{json.dumps({"session_id": "old-1", "reason": "clear"})}' | {ended}\n"
              f"printf '%s' '{json.dumps({"session_id": "new-1", "source": "clear", "cwd": str(repo)})}' | {started}\n")
    done = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=120,
                          env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(HOOKS.parents[1]), "XDG_STATE_HOME": str(tmp_path / "state")})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] == pickup_line(mine.resolve())


@pytest.mark.starts_process
def test_a_clear_with_no_continuation_or_no_project_hands_the_fresh_session_nothing(
        repo: Path, tmp_path: Path, hook: Callable[..., dict], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    handoff(repo, "2026-09-26-other.md", "someone-else")
    (tmp_path / "bare" / "agent" / "tickets").mkdir(parents=True)  # an agent repo that never held a handoff
    for cwd in (repo, tmp_path / "bare", tmp_path):
        hook("ended", {"session_id": "old-1", "reason": "clear"}, "4242")
        assert hook("started", {"session_id": "new-1", "source": "clear", "cwd": str(cwd)}, "4242") == {}
    assert [l["why"] for l in logged(tmp_path) if l["hook"] == "started"] == ["no handoff or page of the ended session"] * 2 + ["no agent repo"]
    assert f"no agent repo found from {tmp_path}" in hook.stderr


def test_a_session_cleared_with_no_handoff_goes_on_from_its_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    assert checkpoint.goes_on("old-1", None) == ""
    (tmp_path / "claude" / "session-pages" / "old-1" / "turns").mkdir(parents=True)
    assert "/pickup.py --after old-1`" in checkpoint.goes_on("old-1", None)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
