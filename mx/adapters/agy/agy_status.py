"""What agy hands its status line."""

import time
from datetime import datetime
from pathlib import Path

from agy import home
from agy_transcript import transcript_of
from base_harness import FIVE_HOURS, WEEK, Limit, Status
from transcripts import lasted

HOLDS = ("remaining_fraction", "cycle_mode")
# The models each group of limits holds for, by what the limits' ids open with, and the windows they end on.
MODEL_GROUPS = {"gemini": "gemini", "3p": "claude"}
WINDOWS = {"5h": ("5h", FIVE_HOURS), "weekly": ("week", WEEK)}


def owns_status(payload: dict) -> bool:
    return "agent_state" in payload


def status(payload: dict) -> Status:
    """Its fields: https://antigravity.google/docs/cli/statusline"""
    session, model, window = payload.get("conversation_id") or "", payload.get("model") or {}, payload.get("context_window") or {}
    log, name, effort, now = transcript_of(home(), session) if session else None, model.get("display_name") or "", model.get("effort") or "", time.time()
    prompt = window.get("current_usage") or {}
    return Status(
        session=session, home=home(), cwd=Path((payload.get("workspace") or {}).get("current_dir") or payload["cwd"]),
        model=name, effort="" if f"({effort})".lower() in name.lower() else effort, mode=payload.get("cycle_mode") or "",
        lasted=lasted(log, "created_at") if log else None, context_used=window.get("used_percentage") or 0,
        context_tokens=sum(prompt.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        or window.get("total_input_tokens") or 0,
        limits=limits([bucket | {"id": key} for key, bucket in (payload.get("quota") or {}).items()], now))


def limits(buckets: list[dict], now: float) -> tuple[Limit, ...]:
    """The limits agy says the share left of, those of one group of models together, the shortest window first."""
    said = [limit(b, now) for b in buckets if b.get("remaining_fraction") is not None and not b.get("disabled")]
    groups = list(MODEL_GROUPS.values())
    return tuple(sorted(said, key=lambda one: (groups.index(one.models) if one.models in groups else len(groups), one.models, one.seconds)))


def limit(bucket: dict, now: float) -> Limit:
    """The reset of a window nothing was used in yet is left out, or is the epoch's start."""
    group, _, name = bucket["id"].rpartition("-")
    window, seconds = WINDOWS.get(name, (name, 0))
    reset = datetime.fromisoformat(bucket["reset_time"]).timestamp() if bucket.get("reset_time") else \
        now + bucket["reset_in_seconds"] if bucket.get("reset_in_seconds") else 0
    return Limit(bucket["id"], window, seconds, round(100 * (1 - bucket["remaining_fraction"]), 2),
                 reset if reset > 0 else None, MODEL_GROUPS.get(group, group))
