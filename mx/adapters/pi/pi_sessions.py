"""The running pi sessions on this host. Nothing in mx reads pi's transcripts, so it lists none that a transcript records."""

from collections.abc import Iterator
from pathlib import Path

from base_harness import BackgroundSession, LiveSession, Session, loaded_json
from looks import globbed, looked
from pi import resume


def owns_line(line: dict) -> bool:
    return False


def recorded(home: Path) -> Iterator[Session]:
    return iter(())


def transcript_of(home: Path, session: str) -> Path | None:
    return None


def title(transcript: Path, entries: list[dict]) -> str:
    return ""


def registry(home: Path) -> Path:
    """One `<pid>.json` per running pi, which `session.ts` writes."""
    return home / "running"


CLEARS_ENTRY = True  # whether a process takes its entry away as it ends, so that one left behind is of a process that was killed


def registered(home: Path) -> Iterator[LiveSession]:
    for path in sorted(globbed(registry(home), "*.json")):
        looked(path)
        if entry := loaded_json(path):
            yield LiveSession(entry["session"], home, resume(entry["session"]), pid=int(path.stem), name="", state=entry["state"],
                              updated=entry["changed"], cwd=Path(entry["cwd"]), changed=entry["changed"], began=entry["began"],
                              interactive=entry["mode"] == "tui")


def background(live: set[int]) -> list[BackgroundSession]:
    """None: every pi session is a process its registry lists."""
    return []
