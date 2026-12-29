"""Claude Code's prompt cache, as its transcript has it: https://platform.claude.com/docs/en/build-with-claude/prompt-caching"""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from base_harness import CachedCall
from transcripts import from_the_end

HOLDS = ("dontAsk",)
LIVES = {"ephemeral_1h_input_tokens": 3600, "ephemeral_5m_input_tokens": 300}


def calls(transcript: Path) -> Iterator[CachedCall]:
    """The session's own calls, the last first, back to where its context was last compacted: what was cached before that is
    no prompt of its any more."""
    seen = set()
    for line in from_the_end(transcript):
        if line.get("subtype") == "compact_boundary":
            return
        message = line.get("message") or {}
        if line.get("type") != "assistant" or line.get("isSidechain") or not message.get("usage") or message["model"] == "<synthetic>" or message["id"] in seen:
            continue  # a call has a line for each block of its answer, and the last says when it was whole
        seen.add(message["id"])
        yield call(message, datetime.fromisoformat(line["timestamp"]).timestamp())


def call(message: dict, at: float) -> CachedCall:
    usage = message["usage"]
    read, wrote = (usage.get(f"cache_{did}_input_tokens") or 0 for did in ("read", "creation"))
    written = usage.get("cache_creation") or {}
    return CachedCall(at, message["model"], read, wrote, read + wrote + (usage.get("input_tokens") or 0),
                      next((seconds for kind, seconds in LIVES.items() if written.get(kind)), 0))


def renewal(session: str) -> list[str]:
    """What `model-runs run` is asked for a fork that reads all of the session's prompt and leaves nothing behind. Whatever
    changes the prompt's start, the tools on offer or the plugins among them, would miss the cache, so it loads what the
    session did and is held by its permission mode."""
    return ["--fork", session, "--inherit", "user", "--permissions", "dontAsk", "--no-hooks", "--unsaved", "--apart"]
