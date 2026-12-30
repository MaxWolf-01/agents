"""A transcript cut down to what says who made a page, what the user said and when each turn ran, kept (`reading_store.py`) and
read on from where the last reading ended. One of hundreds of MB comes to some hundred KB."""

import json
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "adapters")]

import reading_store  # noqa: E402
from base_harness import entries_between, reads_on, recorded_sessions  # noqa: E402
import transcripts  # noqa: E402
from transcripts import SHELLS, WRITES, flat  # noqa: E402

MX_NAMED = re.compile(r"/mx/(\d+\.\d+\.\d+)/")
KIND = "transcripts cut down"
ADAPTERS = Path(transcripts.__file__).parent
CODE = reading_store.code(__file__, transcripts.__file__, *sorted(ADAPTERS.glob("*/*_transcript.py")))


def newest(homes: Iterable[Path]) -> dict[tuple[Path, str], Path]:
    """Every transcript under those homes by its home and session; of a session with several, as one resumed in another
    directory has, the newest."""
    found: dict[tuple[Path, str], Path] = {}
    for home in homes:
        for one in recorded_sessions(home):
            other = found.get((home, one.id))
            if other is None or other.stat().st_mtime < one.transcript.stat().st_mtime:
                found[home, one.id] = one.transcript
    return found


def cut_down(transcript: Path) -> list[dict]:
    """The transcript's entries that `read_session`, `said` and `calls_in` read, cut to what those read of them; and between
    them one with `mx` for each version of mx the transcript names after another."""
    def add(start: int, end: int, before: list) -> list:
        known = next((one["mx"] for one in reversed(before) if "mx" in one), "")
        return before + list(needed(entries_between(transcript, start, end), known, any("cwd" in one for one in before)))

    return reading_store.grown(KIND, transcript, CODE, add, reads_on(transcript))


def needed(entries: Iterable[dict], mx: str = "", placed: bool = False) -> Iterator[dict]:
    """`mx` is the last version named before these, `placed` whether an entry before them says where the session runs."""
    for entry in entries:
        if not placed and isinstance(entry.get("cwd"), str) and entry["cwd"]:
            placed = True
            yield {"cwd": entry["cwd"]}
        if "timestamp" in entry and (found := MX_NAMED.search(json.dumps(entry))) and found[1] != mx:
            mx = found[1]
            yield {"timestamp": entry["timestamp"], "mx": mx}
        if one := cut(entry):
            yield one


def cut(entry: dict) -> dict | None:
    kind, rest = entry.get("type"), {key: value for key, value in entry.items() if key not in ("message", "toolUseResult", "cwd")}
    if kind == "assistant":
        message = entry.get("message") or {}
        blocks = [block for one in message.get("content") or [] if isinstance(one, dict) and one.get("type") == "tool_use" and (block := cut_call(one))]
        return {"type": kind, **{key: entry[key] for key in ("timestamp", "effort") if key in entry},
                "message": {"model": message.get("model"), "content": blocks}} if blocks else None
    if kind == "user":
        text = flat((entry.get("message") or {}).get("content"))
        return rest | {"message": {"content": text}} if text or "peers" in entry else None
    if kind == "attachment" and (entry.get("attachment") or {}).get("type") == "queued_command":
        queued = entry["attachment"]
        return rest | {"attachment": queued | {"prompt": flat(queued.get("prompt"))}}
    return rest if kind == "system" and entry.get("subtype") in ("local_command", "turn_duration") or "titled" in entry else None


def cut_call(block: dict) -> dict | None:
    """A call that writes a file or whose command names a page, and of what it was given only what tells that."""
    tool, given = block.get("name"), block.get("input") or {}
    if tool in WRITES:
        text = str(given.get("content", ""))
        kept_of = {WRITES[tool]: given.get(WRITES[tool], "")} | ({"content": text} if ".html" in text else {})
    elif ".html" in (command := str(given.get(SHELLS.get(tool, ""), ""))):
        kept_of = {SHELLS[tool]: command}
    else:
        return None
    return {"type": "tool_use", "name": tool, "input": kept_of}
