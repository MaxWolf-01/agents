"""Tell from a session's calls whether its prompt cache lives, what its calls cost, and how to renew it. A base harness without this
operation has no cache whose lifetime can be set, so its sessions are left alone. Antigravity is one: Gemini's cache ends within 24 hours,
and mostly earlier, at a time nobody is told.
https://docs.cloud.google.com/vertex-ai/generative-ai/docs/context-cache/context-cache-overview"""

from dataclasses import dataclass

ADAPTER_DEFINES = ("calls", "renewal", "price", "HANDS_OFF")
# HANDS_OFF is the size, in tokens, from which a context that nobody goes on with hands off before its cache ends.


@dataclass(frozen=True)
class CachedCall:
    """One call of the model, by what its base harness wrote down of it."""

    at: float  # when its answer was whole, in seconds since the epoch
    model: str
    read: int  # tokens of its prompt that came from the cache
    wrote: int  # tokens it wrote to the cache
    size: int  # tokens of its whole prompt
    output: int  # tokens of its answer
    lives: int  # seconds that what it wrote lives unread; 0 where it wrote nothing
    cost: float | None  # in dollars at list prices; None where the adapter knows no price for it


def cold(read: int, wrote: int) -> bool:
    """Whether a call that read and wrote so many tokens of cache found it gone, and wrote most of its prompt anew."""
    return wrote > read
