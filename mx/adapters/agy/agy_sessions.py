"""The Antigravity sessions on this host."""

import contextlib
from collections.abc import Iterator
from pathlib import Path

from agy import LOG, about, agy_directory, conversation_of, loaded_json
from base_harness import BackgroundSession, LiveSession, Session
from looks import globbed, looked

HOLDS = ("conversation_summaries", "--conversation", "agent_state", "fullyIdle")


def registry(home: Path) -> Path:
    """One `<pid>.json` per running agy, which `agy_registry.py` writes."""
    return home / "agy-running"


def recorded(home: Path) -> Iterator[Session]:
    subagents = {session for session, parent in summaries("parent_conversation_id") if parent}
    for transcript in sorted((agy_directory() / "brain").glob(f"*/{LOG}")):
        if (session := conversation_of(transcript)) not in subagents:
            yield Session(session, home, transcript, resume(session))


def registered(home: Path) -> Iterator[LiveSession]:
    for path in sorted(globbed(registry(home), "*.json")):
        looked(path)
        if not (entry := loaded_json(path)):
            continue
        session = entry["session"]
        looked(about(home, session))
        known = loaded_json(about(home, session))
        yield LiveSession(session, home, resume(session), pid=int(path.stem), name="", state=entry["state"], updated=entry["updated"],
                          cwd=Path(known["cwd"]) if known.get("cwd") else None, changed=entry.get("changed"), began=entry["began"],
                          interactive=entry.get("interactive", True))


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


def resume(session: str) -> str:
    return f"agy --conversation {session}"
