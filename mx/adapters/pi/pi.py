"""pi's adapter: what its operations, each a `pi_<operation>.py` beside this file, share."""

from pathlib import Path

from base_harness import state

MODELS: tuple[str, ...] = ()
ELSEWHERE: tuple[str, ...] = ()


def home() -> Path:
    """mx's own, since pi has no profile directory naming an account."""
    return state()


def homes() -> list[Path]:
    return [home()]


def resume(session: str) -> str:
    return f"pi --session {session}"
