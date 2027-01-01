#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Keep mx's record of the session a hook's event happens in (`operation_record.py`), from its first prompt on.

It reads the hook's JSON on stdin: a prompt, a step between tool calls, a turn's end, and a session's start, whatever it follows.
With `--mail-only`, it checks only the session's mailbox between steps without touching the record or sweeping jobs.
A session is told its id where that is new to its context.
The user who opens a session that is open in another window is told so at once, and a prompt in a process that does not go on with the session is refused.

Whatever fails here, the session goes on without its record, and the user is told once.
A file `off` beside the records stops all of it.
Only the standard library, since every prompt waits for it.
"""

import json
import os
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters"))

from base_harness import (  # noqa: E402
    TookTooLong, began, by_context, compacted, harness_process, off, prompted, read, resumed, turn_ended, went_over, within,
)
import crossing  # noqa: E402
import mailbox  # noqa: E402

DEADLINE = 4  # seconds a prompt waits for the record, as for a lock whose holder hangs
TOLD = ("mx knows this session as {code}, the start of its id {id}. It keeps the id through every handoff, /clear, compaction, rename, "
        "move and resume, and the user may name the session by either. `sessions records {code}` prints its record.")


def main(deadline: float = DEADLINE, mail_only: bool = False) -> None:
    event = read(json.load(sys.stdin))
    try:
        with within(deadline):
            said = mail_only_check(event) if mail_only else kept(event)
    except Exception as why:  # whatever it is, it must not keep the user from their work
        said = {} if mail_only else ({"shown": f"mx keeps no record of this session for now, and it goes on without: {type(why).__name__}: {why}"} if first_time(event.session) else {})
    if said:
        event.answer(**said)
        sys.stdout.flush()
        with suppress(Exception):
            mailbox.handed_over()


def _holder(pid: int) -> tuple[int, str] | None:
    ticks = began(pid) if pid else None
    return (pid, ticks) if ticks else None


def mail_only_check(event) -> dict[str, str]:
    """Deliver unread mail between steps of a turn without updating the session record or sweeping jobs."""
    if event.subagent:
        return {}
    adapter, pid = harness_process()
    if pid and (shown := adapter.open_in(pid)) and event.session not in shown:
        return {}
    record = by_context(event.session)
    session_id = record["id"] if record else event.session
    ctx = mailbox.for_tool_hook(session_id, event.session, event.transcript, record, holder=_holder(pid))
    return {"context": ctx} if ctx else {}


@contextmanager
def alone() -> Iterator[None]:
    """What fails in here keeps nothing after it from running, unless it is the time that is over."""
    try:
        yield
    except TookTooLong:
        raise
    except Exception:
        pass


def wake_other(session_id: str, agent: dict | None, msg: dict) -> None:
    """In a process of its own, since typing into a session can take longer than a prompt may wait."""
    with alone():
        crossing.started("wake", session_id, msg["id"], json.dumps(agent))


def kept(event) -> dict[str, str]:
    """Keep the record by an event, check the session's mailbox, and say what to answer it."""
    adapter, pid = harness_process()
    if event.subagent or not pid:
        return {}
    if event.kind != "session start" and (shown := adapter.open_in(pid)) and event.session not in shown:
        return {}  # a conversation the process left still takes a turn when a command it left running ends
    now, told, called, session, record = time.time(), "", "", None, None
    records_on = not off()
    if records_on:
        if event.kind == "prompt":
            done = prompted(adapter, event, pid, now)
            called = done.record["code"]
            if done.refused:
                return {"refuse": done.refused, "called": called}
            told, record = done.told, done.record
            session = done.record if done.new else None
        elif event.kind == "turn end":
            turn_ended(adapter, event, pid, now)
            record = by_context(event.session)
        elif event.why == "resume":
            record, told = resumed(adapter, event, pid, now)
            called = record["code"] if record else ""
        elif event.why in ("clear", "fork"):
            session = record = went_over(adapter, event, pid, now)
        if event.why == "compact":  # after the prompt, which agy sends as the same event and which may be refused
            session = compacted(adapter, event, pid, now) or session
            record = session or record
        if record is None:
            record = by_context(event.session)
    mail_ctx, mail_shown = "", ""
    if event.kind == "step":
        session_id = record["id"] if record else event.session
        with suppress(Exception):
            mail_ctx = mailbox.for_tool_hook(session_id, event.session, event.transcript, record, holder=_holder(pid))
    elif event.kind in ("session start", "prompt", "turn end"):
        session_id = record["id"] if record else event.session
        with suppress(TookTooLong):
            with alone():
                crossing.settle_shown(session_id, _holder(pid) if event.kind == "turn end" else None, event.transcript)
            with alone():
                if adapter.name == "pi":
                    # pi's extension watches the mailbox directly; this hook still sweeps cut-off jobs and expires old mail.
                    canonical = mailbox.resolve_session(session_id)
                    if not mailbox.is_stopped():
                        mailbox.sweep_jobs(
                            now=now,
                            wake_fn=lambda target, agent, msg: wake_other(target, agent, msg) if target != canonical else None,
                            quiet_sessions={canonical} if event.kind == "session start" else (),
                        )
                    mailbox.expire_mail(now=now)
                else:
                    mail_ctx, mail_shown = mailbox.for_session_hook(
                        session_id,
                        event.session,
                        event.transcript,
                        record,
                        prompt=event.prompt if event.kind == "prompt" else "",
                        deliver=event.kind != "session start",
                        now=now,
                        wake_fn=wake_other,
                        holder=_holder(pid) if event.kind == "turn end" else None,
                    )
            with alone():  # after a restart, nothing else goes on with what is owed to other machines
                crossing.start_links(unheld=True)
    known = TOLD.format(**session) if session else ""
    shown_out = "\n".join(filter(None, (told, mail_shown)))
    if event.kind == "session start" and event.why == "resume":
        return {"shown": shown_out, "called": called}
    context = "\n\n".join(filter(None, (" ".join(filter(None, (told, known))), mail_ctx)))
    return {"context": context, "shown": shown_out, "called": called}


def first_time(session: str) -> bool:
    """Whether the user has not been told of this session, noted away from the records, which may be what fails."""
    said = Path(tempfile.gettempdir()) / f"mx-no-record-{os.getuid()}-{session}"
    if said.exists():
        return False
    with suppress(OSError):
        said.touch()
    return True


if __name__ == "__main__":
    main(mail_only="--mail-only" in sys.argv[1:])
