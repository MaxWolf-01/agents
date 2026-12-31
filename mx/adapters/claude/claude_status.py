"""What Claude Code hands its status line."""

from pathlib import Path

from base_harness import WEEK, Limit, Status
from claude import home
from transcripts import lasted

HOLDS = ("rate_limits", "seven_day", "total_api_duration_ms")


def status(payload: dict) -> Status:
    """Its fields: https://code.claude.com/docs/en/statusline"""
    window, week = payload.get("context_window") or {}, (payload.get("rate_limits") or {}).get("seven_day") or {}
    return Status(
        session=payload.get("session_id") or "", home=home(), cwd=Path(payload["workspace"]["current_dir"]),
        model=payload["model"]["display_name"], effort=(payload.get("effort") or {}).get("level") or "", mode="",
        lasted=lasted(Path(payload.get("transcript_path") or ""), "timestamp"),
        context_used=window.get("used_percentage") or 0, context_tokens=window.get("total_input_tokens") or 0,
        context_window=window.get("context_window_size") or 0,
        limits=(Limit("seven_day", "week", WEEK, week["used_percentage"], week.get("resets_at")),)
        if week.get("used_percentage") is not None else (),
        answer_mark=(payload.get("cost") or {}).get("total_api_duration_ms") or 0)


def plan_of_limit(limit: Limit, account: str) -> str:
    """The `Plan.account` the limit is of; empty where the account has no name."""
    return account
