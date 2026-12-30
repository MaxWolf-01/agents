"""The Claude Code sessions on this host."""

import json
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

from base_harness import BackgroundSession, LiveSession, Session, State
from looks import globbed, looked, once

HOLDS = ("custom-title", "customTitle", "ai-title", "aiTitle", "sessionId", "procStart", "statusUpdatedAt", "waitingFor", "claude --resume", "claude agents")

# What Claude Code's registry says of a session, as 2.1.354 writes it: `shell` is a turn that is over with a shell of
# its own still running, and an entry has no status while Claude Code starts, when it loses the Enter of a prompt pasted
# into it (2.1.316). Its `kind` calls a print-mode run interactive too, which its `entrypoint` tells apart.
STATES: dict[str | None, State] = {None: "starting", "busy": "busy", "waiting": "waiting", "shell": "background"}


def recorded(home: Path) -> Iterator[Session]:
    return (Session(t.stem, home, t, resume(t.stem)) for t in sorted((home / "projects").glob("*/*.jsonl")))


def registry(home: Path) -> Path:
    """One `<pid>.json` per running process."""
    return home / "sessions"


CLEARS_ENTRY = True


def registered(home: Path) -> Iterator[LiveSession]:
    """Every entry of the registry, of a process that has ended too: one that was killed leaves its file."""
    for entry in registry_entries(home):
        session = str(entry["sessionId"])
        yield LiveSession(session, home, resume(session), pid=int(entry["pid"]), name=str(entry.get("name") or ""),
                          state=STATES.get(entry.get("status"), "idle"), updated=entry.get("updatedAt") or 0,
                          cwd=Path(entry["cwd"]) if entry.get("cwd") else None, pane=pane_of(entry),
                          changed=seconds(entry.get("statusUpdatedAt")), began=str(entry.get("procStart") or ""),
                          since=seconds(entry.get("startedAt")), interactive=entry.get("kind", "interactive") == "interactive" and entry.get("entrypoint") != "sdk-cli",
                          window=str(entry.get("tmux") or "").rpartition(".")[0], waiting_for=str(entry.get("waitingFor") or ""))


def registry_entries(home: Path) -> Iterator[dict]:
    """The registry's entries as Claude Code writes them."""
    for path in once((home, "registry"), lambda: sorted(globbed(registry(home), "*.json"))):
        if entry := once((path, "registry entry"), lambda path=path: registry_entry(path)):
            yield entry


def registry_entry(path: Path) -> dict | None:
    looked(path)
    try:
        entry = json.loads(path.read_text())
        _ = entry["sessionId"], int(entry["pid"])
    except (OSError, ValueError, KeyError, TypeError):
        return None  # half written, or gone since the glob
    return entry


def seconds(milliseconds: object) -> float | None:
    return milliseconds / 1000 if isinstance(milliseconds, (int, float)) else None


def pane_of(entry: dict) -> str | None:
    """The pane in the entry's `<session>:@<window>.%<pane>`; None where it names none: the session is
    outside tmux, or Claude Code left the pane out, as 2.1.358 does for some of many sessions started at once."""
    return m[0] if (m := re.search(r"%\d+$", entry.get("tmux") or "")) else None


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
