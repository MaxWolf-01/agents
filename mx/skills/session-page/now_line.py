#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""The line at the top of the session page's tasks that says what the agent is working on: `now_line.py <session
directory>`, which the live hook starts as a call begins and nothing waits for. A model reads what the user said,
the turn's steps so far and what the agent said between them, and its line goes into the live file (`LIVE`).

It is written only into the turn it was asked about, and only while nobody has said anything since: `heard` is what
tells one turn from the next. How long a line then stands is the page's to say (log.js), as is what stands in its
place where none came. Why a call gave no line is a line of `session_log.LOG`; what each cost is `model-runs report
--site now-line`.

Claude Code withholds an account token from its hooks, so a session started on one gets no line from the model: its log
says "Not logged in", and the page says the newest step."""

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import model_call  # noqa: E402
import session_log  # noqa: E402
from live_hook import LIVE, NOW_LINE_EVERY_S, locked, read, write  # noqa: E402

SITE = "now-line"
CALL_S = 45
assert CALL_S + model_call.GRACE_S < NOW_LINE_EVERY_S, "a call has ended before the next may start, so one runs at a time"

STEPS = 80  # the newest steps the model reads

SYSTEM = """You tell a person at a glance what a coding agent is doing for them right now. You see what they said and the agent's steps so far, newest last, among them what the agent said as it worked.
Answer with one line and nothing else: five to nine words, a whole phrase, starting with a verb in -ing. It names the one goal the newest steps serve, not the last command.
The person has not seen the code and runs several agents: say it in everyday words, as you would to a friend. Where they or the steps use a ticket's, a file's, a function's or a tool's name, say what the thing is instead.
Good: Making a stopped upload carry on where it left off"""

# asked again after the steps, since a model keeps to what it read last
ASK = "What are the newest steps for? One phrase of five to nine everyday words, one goal, for someone who knows none of the names above."


def main() -> None:
    directory = Path(sys.argv[1])
    asked = datetime.now(UTC)
    if (live := read(directory / LIVE)) is None:
        return
    try:
        line = one_line(model_call.answer(SYSTEM, prompt_of(title_of(directory), live), site=SITE, effort="low", timeout_s=CALL_S))
    except model_call.FAILED as e:
        return session_log.log(directory.name, verb=SITE, why=str(e))
    if not line:
        return session_log.log(directory.name, verb=SITE, why="the model answered with nothing")
    with locked(directory):
        now = read(directory / LIVE)
        if now and now.get("heard") == live["heard"]:
            write(directory / LIVE, now | {"now": {"line": line, "asked": asked.isoformat()}})


def title_of(directory: Path) -> str:
    try:
        text = (directory / "session.md").read_text()
    except FileNotFoundError:
        return ""
    return next((line[2:].strip() for line in text.splitlines() if line.startswith("# ")), "")


def prompt_of(title: str, live: dict) -> str:
    heard = "\n\n".join(f"{'They said' if h['user'] else 'Another session or a background job reported'}:\n{h['text']}" for h in live["heard"])
    return "\n\n".join(filter(None, [
        title and f"The session: {title}",
        heard,
        "The agent's steps:\n" + "\n".join(step_line(s) for s in live["steps"][-STEPS:]),
        ASK,
    ]))


def step_line(step: dict) -> str:
    """A call by its start; a text by its end, where the agent says what it does next."""
    return f"- {step['verb']}: {step['subject'][-400:] if step['kind'] == 'said' else step['subject'][:200]}"


def one_line(answer: str) -> str:
    """The model's first line, without the quotes it may wrap it in; the page cuts it to its longest."""
    line = next((line.strip() for line in answer.splitlines() if line.strip()), "")
    return line.strip('"*`').rstrip(".")


if __name__ == "__main__":
    main()
