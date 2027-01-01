"""Claude Code's transcripts, which are the common shape (`transcripts.py`) but for the keys an adapter adds."""

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from transcripts import BY_MX, MAIL_CAME, flat

HOLDS = ("cross-session-message", "agent-message")

# How a prompt another session or a subagent sent opens: under a line of Claude Code's where it starts a turn, bare
# where it was queued mid-turn.
SENT = re.compile(r"\s*(?:Another Claude session sent a message:\s*)?<(?:cross-session|agent)-message\b")
# One message in such a prompt, which can carry several: its attributes, its text.
PEER = re.compile(r"<cross-session-message\b([^>]*)>\n?(.*?)(?:\n?</cross-session-message>|$)", re.S)
FROM_NAME = re.compile(r'\bfrom-name="([^"]+)"')


LINE_BY_LINE = True
MARKS = (400_000, 500_000, 600_000)


def entries(lines: Iterable[dict], transcript: Path) -> Iterator[dict]:
    return (line | keys if (keys := added(line)) else line for line in lines)


def added(line: dict) -> dict:
    """The keys of the common shape a line's own wording amounts to."""
    kind, queued, decision = line.get("type"), line.get("attachment") or {}, line.get("permissionDecision")
    prompt = flat(line.get("message", {}).get("content")) if kind == "user" else flat(queued.get("prompt")) if kind == "attachment" else ""
    keys: dict = {}
    if SENT.match(prompt):
        keys["peers"] = [{"name": m[1] if (m := FROM_NAME.search(own)) else "", "text": text, "session": True, "failed": False} for own, text in PEER.findall(prompt)]
    if prompt.strip() == MAIL_CAME:
        keys |= BY_MX
    if isinstance(decision, dict) and decision.get("decision") == "accept" and decision.get("reasonType") == "classifier":
        keys["classifier_allowed"] = True
    if line.get("customTitle") or line.get("aiTitle"):
        keys["titled"] = True
    return keys


def usage(line: dict) -> dict | None:
    return line.get("message", {}).get("usage") if line.get("type") == "assistant" else None


def transcript_of(home: Path, session: str) -> Path | None:
    """The newest, since a session resumed in another directory writes a second one."""
    return max((home / "projects").glob(f"*/{session}.jsonl"), key=lambda t: t.stat().st_mtime, default=None)
