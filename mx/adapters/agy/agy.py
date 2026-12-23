"""Antigravity's adapter: what its operations, each an `agy_<operation>.py` beside this file, share."""

import json
from pathlib import Path

from base_harness import state

HOLDS = ("transcript_full.jsonl", "antigravity-cli", ".gemini", ".system_generated")
MODELS = ("gemini-*",)
# Files of agy's outside this directory, where agy looks for them.
ELSEWHERE = ("hooks.json", ".antigravity-plugin/plugin.json")
LOG = Path(".system_generated", "logs", "transcript_full.jsonl")


def home() -> Path:
    """mx's own, since agy has no profile directory naming an account."""
    return state()


def homes() -> list[Path]:
    return [home()]


def agy_directory() -> Path:
    return Path.home() / ".gemini" / "antigravity-cli"


def conversation_of(transcript: Path) -> str:
    return transcript.parents[len(LOG.parts) - 1].name


def about(home: Path, session: str) -> Path:
    """What `agy_registry.py` keeps of a session once its process has ended: whether someone ever sat at it
    (`interactive`), and its `cwd`, which agy leaves as it was when the session is resumed from another directory."""
    return home / "agy-sessions" / f"{session}.json"


def chosen(home: Path, session: str) -> Path:
    """The `model` and `effort` of a session as its status line last gave them, which hears of a `/model` before any reply
    runs on it."""
    return home / "agy-models" / f"{session}.json"


def names_effort(model: str, effort: str) -> bool:
    """Whether a model's name says its effort, as in `Gemini Neon (Low)` and `gemini-4-neon-low`."""
    return model.lower().endswith((f"({effort})", f"-{effort}"))


def loaded_json(path: Path) -> dict:
    """Empty where there is no such file, or one a power loss left cut off."""
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
