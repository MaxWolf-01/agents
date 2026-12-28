# /// script
# requires-python = ">=3.14"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown", "markdown-it-py[linkify]"]  # the last four: the demo tracker and the board the shared fixtures import
# ///
"""The briefing session's schedule. Run: uv run test_briefing.py

The seam the spec names is `on_change`, a pure function of the cache file's state, the change's
time and the clock. The oracle is the Property of mx/skills/tracker/corpus/board-orients.md, in the
windows the user ruled on 2026-09-23 (ticket 16): the session is pinged once the tracker has gone
five minutes without a ticket's status moving, no sooner than ten minutes after the last briefing,
and never outlives its idle hour or its ping cap. `ping` is a second seam, which the Testing
Decisions does not name (ticket 13's D9): what the session is resumed with and what its answer does
to the cache, with `claude` stubbed.

A run of status changes and quiet ticks is drawn, driven through the schedule, and the answers are
read back against that Property. The spec's third retirement limit, the session's context, is not a
function of the cache file, so it is not checked here. Liveness is: a status change the session has
not been told about, once both windows have passed, reaches it.
"""

import json
import shlex
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from hypothesis import given, strategies as st

import briefing
from briefing import (CADENCE, EFFORT, IDLE, MODEL, PING_CAP, QUIET, UNCHANGED, Briefing, cache_path,
                      on_change, ping)

START = datetime.fromisoformat("2026-09-21T09:00:00+02:00")
# Gaps up to 18 minutes over up to 80 ticks: long enough that a session retires on the idle hour over
# a few quiet ticks, short enough and long enough a run that the drawn runs reach the ping cap, which
# wider gaps never do (they retire the session first, leaving the Property's cap clause no witness).
RUN = st.lists(st.tuples(st.integers(min_value=0, max_value=18), st.booleans()), min_size=1, max_size=80)


def fresh(at: datetime, n: int) -> Briefing:
    return Briefing("where things stand", at, f"session-{n}", at, at, 0)


def retired(session: Briefing, now: datetime) -> bool:
    return now - session.last_activity >= IDLE or session.pings >= PING_CAP


def drive(run: list[tuple[int, bool]], primed: int | None = None) -> list[tuple[str, Briefing | None, datetime, datetime]]:
    """The schedule's answer to each tick of a run, with the state it was asked about: minutes since
    the last tick, and whether a ticket's status changed at this one. A tick with no change yet asks
    nothing; the watcher has nothing to tell the session about.

    `primed` is the pings already spent by the session in the cache file the run starts from, which
    is what a watcher restarted mid-afternoon reads; None starts from no cache file at all. Without
    it a drawn run never reaches the ping cap, since it retires sessions on the idle hour long
    before, and the Property's cap clause has no witness."""
    answers, session, changed_at, now, n = [], None if primed is None else replace(fresh(START, 0), pings=primed), None, START, 0
    for minutes, changed in run:
        now += timedelta(minutes=minutes)
        if changed:
            changed_at = now
        if changed_at is None:
            continue
        verb = on_change(session, changed_at, now)
        answers.append((verb, session, changed_at, now))
        if verb == "fresh":
            n += 1
            session = fresh(now, n)
        elif verb == "ping":
            session = replace(session, last_activity=now, pings=session.pings + 1)
    return answers


@given(run=RUN, primed=st.none() | st.integers(min_value=0, max_value=PING_CAP))
def test_the_briefing_session_is_pinged_a_quiet_window_after_a_status_moves_and_never_past_its_idle_hour_or_ping_cap(
    run: list[tuple[int, bool]], primed: int | None
) -> None:
    for verb, session, changed_at, now in drive(run, primed):
        assert verb in ("ping", "wait", "fresh")
        if verb in ("ping", "fresh") and session is not None:
            assert now - changed_at >= QUIET, "a briefing written while the tracker was still moving"
        if verb == "ping":
            assert session is not None, "a ping needs a session to resume"
            assert now - session.last_activity >= CADENCE, "two briefings inside ten minutes"
            assert not retired(session, now), "a session past its idle hour or ping cap still pinged"
        if verb == "fresh":
            assert session is None or retired(session, now), "a live session replaced instead of pinged"
            assert session is None or now - session.last_activity >= CADENCE, "a briefing inside ten minutes of the last"
        if verb == "wait":
            told = session is not None and session.last_activity >= changed_at
            moving = now - changed_at < QUIET
            recent = session is not None and now - session.last_activity < CADENCE
            assert told or moving or recent, "a change waiting past both its windows"


def test_a_session_retired_with_nothing_new_to_tell_it_is_left_where_it_is() -> None:
    """The spec: the session retires after an idle hour "and the next change starts a fresh one".
    A board watching a tracker that has not moved since its last briefing has no next change, so
    the hour passing is not itself a reason to explore the repo again."""
    told = fresh(START, 1)
    assert on_change(told, START, START + IDLE + timedelta(minutes=1)) == "wait"
    assert on_change(told, START + timedelta(minutes=1), START + IDLE + timedelta(minutes=1)) == "fresh"


def test_a_board_with_no_briefing_at_all_writes_one_without_waiting_out_a_window() -> None:
    """The board a returning user opens: the tracker has not moved precisely because they were away,
    and the two windows are about a tracker in motion (09's D3)."""
    assert on_change(None, START, START) == "fresh"


def test_the_two_windows_hold_a_briefing_back_and_then_let_it_through() -> None:
    """The worked example under the property above: a status moves, the tracker keeps moving, and
    the ping goes out once it has been quiet for five minutes and the last briefing is ten old."""
    wrote = fresh(START, 1)
    assert on_change(wrote, START + timedelta(minutes=1), START + timedelta(minutes=3)) == "wait", "the tracker is still moving"
    assert on_change(wrote, START + timedelta(minutes=1), START + timedelta(minutes=8)) == "wait", "a briefing eight minutes after the last"
    assert on_change(wrote, START + timedelta(minutes=1), START + timedelta(minutes=11)) == "ping"
    # and the quiet window is measured from the last status to move, not the first
    assert on_change(wrote, START + timedelta(minutes=9), START + timedelta(minutes=11)) == "wait"
    assert on_change(wrote, START + timedelta(minutes=9), START + timedelta(minutes=14)) == "ping"


def test_a_session_at_its_ping_cap_is_replaced_by_a_fresh_one_and_no_sooner_than_the_cadence() -> None:
    """The cap's own worked example, which the drawn runs above reach only now and then: a session
    that has spent its pings is replaced rather than pinged, and the ten-minute floor governs that
    replacement too, since a fresh exploration is the dearer of the two runs."""
    spent = replace(fresh(START, 1), pings=PING_CAP)
    assert on_change(spent, START + timedelta(minutes=1), START + timedelta(minutes=8)) == "wait", \
        "a briefing written eight minutes after the last one"
    assert on_change(spent, START + timedelta(minutes=1), START + timedelta(minutes=11)) == "fresh"
    assert on_change(replace(spent, pings=PING_CAP - 1), START + timedelta(minutes=1), START + timedelta(minutes=11)) == "ping", \
        "a session with a ping left explored the repo again instead of being told"


def test_the_schedule_and_the_launch_are_the_ones_the_spec_decides() -> None:
    """The property above reads its windows off the module, so the numbers themselves are checked
    here against the spec's Decisions under "The board briefing": five quiet minutes, a briefing
    every ten at most, the idle hour, and the model and effort a run is launched on.

    The spec gives no number for the ping cap, only that there is one, so what is checked is that a
    cap the schedule can reach: one it cannot leaves the Property's own clause unfalsifiable, which
    is what a cap raised "just for now" leaves behind. What a launch really carries to the API, this
    model included, was read off the wire by board-orients 16's demo, retired with that feature (git log --diff-filter=D finds it)."""
    assert QUIET == timedelta(minutes=5)
    assert CADENCE == timedelta(minutes=10)
    assert IDLE == timedelta(hours=1)
    assert CADENCE < IDLE, "a session retires before it can be pinged, so the cap is unreachable"
    assert (MODEL, EFFORT) == ("opus", "medium")


def answered(said: str) -> str:
    """What `claude -p --output-format stream-json` prints for an answer, which `model-runs` reads."""
    return "printf '%s\\n' " + shlex.quote(json.dumps(
        {"type": "result", "subtype": "success", "is_error": False, "session_id": "def-456", "result": said}))


@pytest.mark.starts_process
def test_a_ping_the_session_answers_unchanged_keeps_the_briefing_and_spends_a_ping(
    tmp_path: Path, path_with: Callable[..., Path]
) -> None:
    """The answer the prompt asks for where nothing it was told changes what it wrote. The briefing
    and the time it was written stay as they are, so the column does not claim to be newer than it
    is, and the ping is spent either way: it is what the session's retirement is counted in."""
    claude = path_with("claude", answered(f"`{UNCHANGED}`."))
    cached = Briefing("where things stand", START, "abc-123", START, START, 3)
    now = START + timedelta(minutes=20)
    said = ping(cached, "new: agent/tickets/a-chore.md", tmp_path, now)
    assert said and (said.text, said.written) == (cached.text, cached.written), "it rewrote a briefing it left standing"
    assert (said.session, said.last_activity, said.pings) == ("def-456", now, 4)
    run = claude.read_text()
    assert f"--resume {cached.session}" in run, "the ping started a session of its own instead of resuming"
    assert ("--tools Read,Grep,Glob,Bash --permission-mode manual "
            "--allowedTools Read Grep Glob Bash(git log:*) Bash(git show:*) Bash(git diff:*) --verbose") in run, "the unattended run could write"
    # `unattended-launch`: the ruling of 2026-09-26, that the briefing gets none of the machine's
    # settings, CLAUDE.md, output style, hooks, MCP servers, skills or memory. The stub records its
    # arguments joined by spaces, so the empty value of --setting-sources is the doubled space.
    assert "--setting-sources  --strict-mcp-config --disable-slash-commands" in run, "it inherits the machine's settings"
    assert '--settings {"autoMemoryEnabled": false} ' in run, "it reads and writes the user's auto memory"
    assert f"--model {MODEL} --effort {EFFORT}" in run, "the briefing ran on whatever this machine defaults to"
    (logged,) = [json.loads(line) for line in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert (logged["site"], logged["session"], logged["end"]) == ("briefing", "def-456", "success"), "the run left no line in the run log"


@pytest.mark.starts_process
def test_a_ping_the_session_answers_with_a_rewrite_replaces_the_briefing(
    tmp_path: Path, path_with: Callable[..., Path]
) -> None:
    path_with("claude", answered("Two builds wait on your ruling.\n\n## next\n\n- **A chore**: it is quick."))
    cached = Briefing("where things stand", START, "abc-123", START, START, 3)
    now = START + timedelta(minutes=20)
    said = ping(cached, "new: agent/tickets/a-chore.md", tmp_path, now)
    assert said and said.text.startswith("Two builds wait on your ruling.")
    assert (said.written, said.pings) == (now, 4), "a rewritten briefing is one written now"


@pytest.mark.starts_process
@pytest.mark.parametrize("answer, words", [
    ("echo '{\"type\": \"result\", \"is_error\": true}'", None),  # an error that gives no words of its own
    ("echo 'Invalid API key · Please run /login' >&2; exit 1", "Invalid API key"),  # a login that lapsed prints no JSON at all
    ("""echo '{"type": "system", "prompt_submit_outcome": {"kind": "blocked_by_hook", "reason": "session k7m4x is open"}}'
        echo '{"type": "result", "session_id": "abc-123", "is_error": false, "result": "blocked by hook", "prompt_ending": {"kind": "blocked_by_hook"}}'""",
     "session k7m4x is open"),  # its prompt was refused, which claude ends as a success
])
def test_a_ping_the_session_does_not_answer_leaves_the_cache_where_it_is(
    tmp_path: Path, path_with: Callable[..., Path], answer: str, words: str | None
) -> None:
    path_with("claude", answer)
    cached = Briefing("where things stand", START, "abc-123", START, START, 3)
    assert ping(cached, "new: agent/tickets/a-chore.md", tmp_path, START + timedelta(minutes=20)) is None
    assert briefing.SILENT, "a run that answered nothing said nothing of itself"
    assert words is None or words in briefing.SILENT, "the page does not say it in the words the run used"


@pytest.mark.starts_process
def test_a_run_that_cannot_start_writes_no_briefing_and_says_why_in_its_own_words(
    tmp_path: Path, path_with: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`ask`: the board renders without the model, and why it did not answer is the page's to say."""
    path_with("claude", answered("Two builds wait on your ruling."))
    monkeypatch.setattr(briefing, "MODEL_RUNS", tmp_path / "no-model-runs")
    assert briefing.first("where things stand", tmp_path, START) is None
    assert "No such file or directory" in briefing.SILENT, "the page does not say it in the words the failure used"


@pytest.mark.starts_process
@pytest.mark.parametrize("run", ["first", "ping"])
def test_a_tracker_state_or_change_note_past_the_argument_limit_reaches_the_model_whole(
    run: str, tmp_path: Path, path_with: Callable[..., Path]
) -> None:
    """Each line differs, so a prompt cut short or reordered on the way does not read back equal."""
    received = tmp_path / "stdin"
    path_with("claude", f"cat > {received}\n" + answered("Two builds wait on your ruling."))
    told = "".join(f"- agent/tickets/ticket-{i}.md: status ready, blocked by nothing\n" for i in range(4000))
    assert len(told.encode()) > 128 * 1024
    if run == "first":
        said = briefing.first(told, tmp_path, START)
    else:
        said = ping(Briefing("where things stand", START, "abc-123", START, START, 3), told, tmp_path, START + timedelta(minutes=20))
    assert said and said.text == "Two builds wait on your ruling.", briefing.SILENT
    assert told in received.read_text()
    logged = json.loads((tmp_path / "runs.jsonl").read_text())
    assert (logged["kind"], logged["because"]) == ("pass-on", "first" if run == "first" else None)


def test_the_cache_file_reads_back_what_it_was_written_with(tmp_path: Path) -> None:
    briefing = Briefing("two builds wait on you", START, "abc-123", START, START + IDLE, 3)
    path = cache_path(tmp_path / "board.html")
    briefing.write(path)
    assert Briefing.read(path) == briefing
    assert Briefing.read(tmp_path / "nothing.json") is None


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
