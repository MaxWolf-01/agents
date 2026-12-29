"""The Antigravity sessions on this host."""

import contextlib
import re
import shlex
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from agy import LOG, about, agy_directory, conversation_of, home
from agy_transcript import transcript_of
from base_harness import BackgroundSession, LiveSession, Session, flags, loaded_json, statuses
from looks import globbed, looked
from transcripts import from_the_end

HOLDS = ("conversation_summaries", "--conversation", "agent_state", "fullyIdle")
EFFORTS = ("low", "medium", "high", "xhigh")
PICK_FLAGS = {"model": "--model", "effort": "--effort", "mode": "--mode"}


def registry(home: Path) -> Path:
    """One `<pid>.json` per running agy, which `agy_registry.py` writes."""
    return home / "agy-running"


def recorded(home: Path) -> Iterator[Session]:
    subagents = {session for session, parent in summaries("parent_conversation_id") if parent}
    for transcript in sorted((agy_directory() / "brain").glob(f"*/{LOG}")):
        if (session := conversation_of(transcript)) not in subagents:
            yield Session(session, home, transcript, resume(session))


CLEARS_ENTRY = False  # whether a process takes its entry away as it ends, so that one left behind is of a process that was killed


def registered(home: Path) -> Iterator[LiveSession]:
    for path in sorted(globbed(registry(home), "*.json")):
        looked(path)
        if not (entry := loaded_json(path)):
            continue
        session = entry["session"]
        looked(about(home, session))
        known = loaded_json(about(home, session))
        yield LiveSession(session, home, resume(session), pid=int(path.stem), name="", state=entry["state"], updated=entry["updated"],
                          cwd=Path(known["cwd"]) if known.get("cwd") else None, changed=entry["changed"], began=entry["began"],
                          interactive=entry["interactive"])


def background(live: set[int]) -> list[BackgroundSession]:
    """None: every agy session is a process its registry lists."""
    return []


def title(transcript: Path, entries: list[dict]) -> str:
    """The one agy generated."""
    return dict(summaries("title")).get(conversation_of(transcript)) or ""


def summaries(column: str) -> list[tuple[str, str]]:
    """Each conversation's id and `column`, from the database agy lists its conversations from; none where it cannot
    be read."""
    return summaries_read(column) or []


def summaries_read(column: str) -> list[tuple[str, str]] | None:
    """The same, but None where the database cannot be read."""
    import sqlite3  # here, since the live hook never needs it
    try:
        with contextlib.closing(sqlite3.connect(f"file:{agy_directory()}/conversation_summaries.db?mode=ro", uri=True)) as database:
            return database.execute(f"SELECT conversation_id, {column} FROM conversation_summaries").fetchall()
    except sqlite3.Error:
        return None


def resume(session: str, picked: dict[str, str] = {}) -> str:
    """On what is picked, else on the model and effort the session last ran on: agy resumes one on those of its own settings.
    agy 1.6.2 refuses an effort beside a model whose name says one."""
    on = picked if picked.get("model") or picked.get("effort") else picked | ran_on(session)
    if effort_in(on.get("model", "")):
        on = on | {"effort": ""}
    return " ".join([f"agy --conversation {session}", *map(shlex.quote, flags(PICK_FLAGS, on))])


def ran_on(session: str) -> dict[str, str]:
    """The later of the last reply's word and the status line's, which hears of a `/model` before any reply runs on it and never of a run in print mode."""
    looked(kept := statuses() / f"{session}.json")
    status, transcript = loaded_json(kept), transcript_of(home(), session)
    reply = next((line for line in from_the_end(transcript) if line.get("model")), None) if transcript else None
    last = reply if reply and datetime.fromisoformat(reply["created_at"]).timestamp() > status.get("at", 0) else status
    model = last.get("model", "")
    return {k: v for k, v in {"model": model, "effort": last.get("effort") or effort_in(model)}.items() if v}


def effort_in(model: str) -> str:
    """The effort a model's name says, as `Gemini Neon (Low)` and `gemini-4-neon-low` do; empty where it says none."""
    last = re.split(r"[-(]", model.lower().rstrip(")"))[-1]
    return last if last in EFFORTS else ""
