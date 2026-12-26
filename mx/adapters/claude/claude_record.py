"""What Claude Code says of a session for mx's record of it."""

from collections.abc import Callable
from pathlib import Path

from base_harness import kept_status
from claude import homes
from claude_sessions import registry_entries
from claude_show import derived_from, reading

HOLDS = ("derived-from",)
REGISTRY = ".claude*/sessions/*.json"
KEPT = "Your message is back in the input box."
CAME = {"clear": "clear", "fork": "fork", "branch": "fork"}  # its word for each; it says a /resume in a running process too

runs_on = kept_status


def came_from(event, left: Callable[[], str]) -> tuple[str, str]:
    """As the last `derived-from` line of its transcript says, the nearest session last. Claude Code 2.1.358 writes it at
    once for a /clear and a /branch, and with the first reply for a `--fork-session`."""
    said = [(CAME[via], session) for via, session in derived_from(lines_of(event.transcript)) if via in CAME]
    return said[-1] if said else ("", "")


def lines_of(transcript: Path) -> bytes:
    try:
        return transcript.read_bytes()
    except OSError:
        return b""


def open_in(pid: int) -> list[str]:
    """The session its registry says the process has open."""
    return [str(entry["sessionId"]) for home in homes() for entry in registry_entries(home) if int(entry["pid"]) == pid]


def titled(event) -> str:
    return said.title if (said := reading(event.transcript)) else ""
