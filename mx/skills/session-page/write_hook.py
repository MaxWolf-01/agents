#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""PostToolUse hook: what writing a session record does while the turn still runs.

It reads the PostToolUse JSON of a Write, Edit, MultiEdit or Bash call on stdin; `decide` answers
with a Decision over the session's own directory, and `main` hands its reason to the agent as added
context. A Bash call counts as writing each turn record whose file changed since the turn began,
and the record it writes gets its write time stamped (`session_page.stamp_written`), so a record
written through the shell is checked and reviewed as one written with Write is. The agent fixes
the record before the turn ends, so the turn never ends on a report of the fix.

- A write that leaves a record of the session unparseable is sent back with the reader's error,
  every time.
- A record written in the agent repo's `sessions/<id>/`, which the page never reads, is sent back
  with the session's directory: a session running since records went there may still name it.
- A turn record whose prose points at another part of the page in words ("under Details") rather
  than linking it is sent back the same way, every time, and so is the turn's own record where it
  puts to the user a ticket's question its ticket does not hold open, or lists under its Links a
  file that does not exist.
- The first write after which the records parse, in a turn that has written its record, gets
  the turn's prose review (`turn_review`), and its findings are sent back. The review runs once
  per turn: an edit after the findings, or a record written later in the turn, is parsed and not
  reviewed again.

Claude Code writes a tool call to the transcript only after its PostToolUse hooks have run, so the
hook reads the transcript as though it ended on the call it was given; the page pairs a record with
the user's messages by that call.

It leaves alone the sessions the Stop hook does, and every write outside this session's directory,
which it tells from the path alone: it runs on every file edit of every session. It runs on every
shell command too, and leaves alone one after which no turn record is newer than both the page
and the hook's own last look after a shell command (`SEEN`), which it tells from the files' times
alone (`record_changed`). Each decision on a record is one JSON
line in `turn_review.LOG`.
"""

import json
import sys
from datetime import UTC, datetime
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_hook import PAGE, directory_of  # noqa: E402  cheap: the live hook imports on every tool call

# The other modules beside this one cost a third of a second to import, so they are imported where
# they are used, past the check in `main` that a write outside the session's directory stops at.


@dataclass(frozen=True)
class Decision:
    """What the write comes to, and what the agent is sent back with."""

    verb: Literal["send back", "allow"]
    why: str  # which path the hook took, for the log
    reason: str = ""  # what the agent reads, where it is sent back; empty otherwise


MOVED = ("{written} is in the agent repo, where session records went before mx kept them outside the checkout; "
         "the page reads them only from {directory}, which `session-page` prints. Write it again there, and carry "
         "on with the turn.")


def decide(hook: dict, directory: Path | None) -> Decision:
    """What to tell the agent after the write the hook JSON describes, over the session directory."""
    import turn_review
    from session_page import (
        SESSIONS, RecordError, agent_repo_of, changed_this_turn, check_current_forms, check_links, check_references,
        check_ticket_questions, left_alone, read_stamped, written_this_turn,
    )
    from stop_hook import END

    if unread := left_alone():
        return Decision("allow", unread)
    if directory is None:
        return Decision("allow", "no project with an agent repo")
    pending: tuple[dict, ...] = ()
    if hook["tool_name"] != "Bash":
        written = Path(hook["cwd"], hook["tool_input"]["file_path"]).resolve()
        if written.parent not in (directory.resolve(), directory.resolve() / "turns"):
            agent = agent_repo_of(directory)
            if agent and written.is_relative_to((agent / SESSIONS.name / directory.name).resolve()):
                return Decision("send back", "record written where records went before", MOVED.format(written=written, directory=directory))
            return Decision("allow", "no record of this session")
        pending = ({"type": "assistant", "timestamp": datetime.now(UTC).isoformat(),
                    "message": {"content": [{"type": "tool_use", "name": hook["tool_name"], "input": hook["tool_input"]}]}},)
    try:
        session = read_stamped(directory, Path(hook["transcript_path"]), pending)
    except RecordError as e:
        return Decision("send back", "record does not parse", f"{e}\nFix the record and carry on with the turn; then {END}, as you would have without this error.")
    changed = {written} if pending else {t.path.resolve() for t, _ in changed_this_turn(session)}
    if not changed:
        return Decision("allow", "no record changed")
    for path in sorted(changed):
        if path.parent == directory.resolve() / "turns":
            try:
                check_references(path)
            except RecordError as e:
                return Decision("send back", "reference in words", f"{e}\nFix the record and carry on with the turn; then {END}, as you would have without this error.")
    if (turn := written_this_turn(session)) is None:
        return Decision("allow", "records parse")
    if turn.path.resolve() in changed:
        try:
            check_current_forms(turn.path)
            check_ticket_questions(session.root, turn)
            check_links(session.root, session.directory, turn)
        except RecordError as e:
            return Decision("send back", "retired form, ticket question not open or link to nothing",
                            f"{e}\nFix the record and carry on with the turn; then {END}, as you would have without this error.")
    if turn_review.reviewed_since(session.id, session.began):
        return Decision("allow", "record reviewed this turn")
    if said := turn_review.feedback_on(session, turn):
        return Decision("send back", "review findings", f"{said}\nThe user does not see this review. Once the record is revised, {END}, as you would have without it.")
    return Decision("allow", "review found nothing")


# In a session's directory, touched as the hook finishes with a shell command that changed a record,
# so the commands after it, until a record changes again, stop at the files' times.
SEEN = "records-seen"


def record_changed(directory: Path) -> bool:
    """Whether a turn record in the session's directory is newer than its page, which renders as
    each turn ends, and than the hook's last look (`SEEN`)."""
    looked = max((p.stat().st_mtime for p in (directory / PAGE, directory / SEEN) if p.exists()), default=0)
    return any(record.stat().st_mtime > looked for record in (directory / "turns").glob("[0-9]*.md"))


def main() -> None:
    hook = json.load(sys.stdin)
    if hook["tool_name"] == "Bash":
        if not record_changed(directory_of(hook["session_id"])):
            return
    elif hook["session_id"] not in Path(hook["tool_input"]["file_path"]).parts:
        return
    import turn_review
    from session_page import session_directory

    directory = session_directory(Path(hook["cwd"]), hook["session_id"])
    decision = decide(hook, directory)
    turn_review.log(hook["session_id"], verb=decision.verb, why=decision.why, tool=hook["tool_name"], path=hook["tool_input"].get("file_path"))
    if hook["tool_name"] == "Bash" and directory is not None:
        (directory / SEEN).touch()
    if decision.verb == "send back":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": decision.reason}}))


if __name__ == "__main__":
    main()
