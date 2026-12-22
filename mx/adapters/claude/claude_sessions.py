"""The Claude Code sessions on this host."""

import json
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

from base_harness import BackgroundSession, LiveSession, Session, State, began

HOLDS = ("custom-title", "customTitle", "ai-title", "aiTitle", "sessionId", "procStart", "claude --resume", "claude agents")

# What Claude Code's registry says of a session, as 2.1.354 writes it: `shell` is a turn that is over with a shell of
# its own still running.
STATES: dict[str, State] = {"busy": "busy", "waiting": "waiting", "shell": "background"}


def recorded(home: Path) -> Iterator[Session]:
    return (Session(t.stem, home, t, resume(t.stem)) for t in sorted((home / "projects").glob("*/*.jsonl")))


def registry(home: Path) -> Path:
    """One `<pid>.json` per running process."""
    return home / "sessions"


def live(home: Path) -> Iterator[LiveSession]:
    for entry in registered(home):
        session = str(entry["sessionId"])
        yield LiveSession(session, home, resume(session), pid=int(entry["pid"]), name=str(entry.get("name") or ""),
                          state=STATES.get(entry.get("status"), "idle"), updated=entry.get("updatedAt") or 0,
                          cwd=Path(entry["cwd"]) if entry.get("cwd") else None, pane=pane_of(entry))


def registered(home: Path) -> Iterator[dict]:
    """The registry's entry of each process that runs."""
    for path in sorted(registry(home).glob("*.json")):
        try:
            entry = json.loads(path.read_text())
            str(entry["sessionId"])
            now = began(int(entry["pid"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue  # half written, or gone since the glob
        if now is not None and str(entry.get("procStart") or now) == now:
            yield entry


def pane_of(entry: dict) -> str:
    """The pane in the entry's `<session>:@<window>.%<pane>`."""
    return m[0] if (m := re.search(r"%\d+$", entry.get("tmux") or "")) else ""


def background(live: set[int]) -> list[BackgroundSession]:
    """What `claude agents` lists beside the processes in `live`."""
    try:
        listed = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:  # not installed here
        return []
    return [BackgroundSession(id=str(a.get("id") or a.get("sessionId") or ""), name=a.get("name") or "",
                              state=a.get("state") or a.get("status") or "", cwd=Path(a["cwd"]) if a.get("cwd") else None)
            for a in json.loads(listed.strip() or "[]") if a.get("pid") not in live]


def title(transcript: Path, entries: list[dict]) -> str:
    """The last title a `/rename` gave the session, else the last one Claude Code generated."""
    return next((titles[-1] for key in ("customTitle", "aiTitle") if (titles := [str(e[key]) for e in entries if e.get(key)])), "")


def resume(session: str) -> str:
    return f"claude --resume {session}"
