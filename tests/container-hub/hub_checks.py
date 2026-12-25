"""What the hub's Python tests share beside their fixtures: the sessions of a world, and the lines Claude Code writes in
a transcript."""

import json
from datetime import UTC, datetime
from pathlib import Path

from fakes import World, page

ORCHESTRATOR = "aaaaaaaa-0000-4000-8000-000000000001"
WORKER = "bbbbbbbb-0000-4000-8000-000000000002"
STRANGER = "cccccccc-0000-4000-8000-000000000003"
SPIKER = "dddddddd-0000-4000-8000-000000000004"
NOVICE = "eeeeeeee-0000-4000-8000-000000000005"  # commits on nothing

TREE = [("map-columns", None, ORCHESTRATOR), ("csv-import", "map-columns", ORCHESTRATOR)]
"""alpha's tickets: csv-import under map-columns, both committed by the orchestrator."""


def values(held: dict, *keys: str) -> tuple:
    return tuple(held[key] for key in keys)


def note_of(w: World, session: str) -> Path:
    """A page under no ticket, for the session to open."""
    return page(w.home / "notes" / f"{session[:8]}.html")


def transcript_of(w: World, session: str, account: str = ".claude", project: str = "-home-repos-alpha") -> Path:
    path = w.home / account / "projects" / project / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def written(path: Path, *lines: str) -> None:
    with path.open("a") as f:
        f.writelines(lines)


def line(**entry) -> str:
    return json.dumps(entry, separators=(",", ":")) + "\n"


def iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def epoch(at: str) -> float:
    return datetime.fromisoformat(at).timestamp()


def said(at: float, content: object, **more) -> str:
    """A line of the user's, or one Claude Code writes as the user's."""
    return line(type="user", timestamp=iso(at), message={"role": "user", "content": content}, **more)


def prompted(at: float, content: str) -> str:
    """A prompt the user typed."""
    return said(at, content, promptSource="typed", origin={"kind": "human"})


def titled(kind: str, text: str, session: str) -> str:
    """A title as Claude Code 2.1.289 keeps it: its own (`ai`) or the user's from /rename (`custom`)."""
    return line(type=f"{kind}-title", **{f"{kind}Title": text}, sessionId=session)


def notice(call: str, task: str = "b1") -> str:
    """The end of a background command or agent, as Claude Code notifies the session of it."""
    return (f"<task-notification>\n<task-id>{task}</task-id>\n<tool-use-id>{call}</tool-use-id>\n"
            "<status>completed</status>\n</task-notification>")
