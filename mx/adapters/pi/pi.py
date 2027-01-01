"""pi's adapter: what its operations, each a `pi_<operation>.py` beside this file, share."""

from pathlib import Path

from base_harness import state

MESSAGES_BY: tuple[str, ...] = ()
LOOKED_UP_IN = "1.12.0"
MODELS: tuple[str, ...] = ()
ELSEWHERE: tuple[str, ...] = ()


def home() -> Path:
    """mx's own, since pi has no profile directory naming an account. No other base harness shares it, since a home says
    whose a session is."""
    return state() / "pi"


def homes() -> list[Path]:
    return [home()]


def resume(session: str) -> str:
    return f"pi --session {session}"
