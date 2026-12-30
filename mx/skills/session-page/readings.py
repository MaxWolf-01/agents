"""What a model read in the user's words, kept so that the same words under the same prompt are read once: a JSON line each,
by a key of the caller's over the model, the prompt and the words."""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import reading_store

READINGS = Path.home() / "logs" / "session-page" / "readings.jsonl"


def kept() -> dict[str, dict]:
    try:
        lines = READINGS.read_text(errors="replace").splitlines()
    except OSError:
        return {}
    found = {}
    for line in lines:
        try:
            found[json.loads(line)["key"]] = json.loads(line)
        except (ValueError, KeyError, TypeError):  # cut short as it was written
            continue
    return found


def keep(key: str, model: str, **reading: object) -> None:
    READINGS.parent.mkdir(parents=True, exist_ok=True)
    with READINGS.open("a") as f:
        f.write(json.dumps({"key": key, "model": model, **reading}) + "\n")


def read_now(unread: dict[str, Callable[[], dict | None]], what: str) -> dict[str, dict | None]:
    """The reading of each, by a model: None where it gave none."""
    reading_store.told(f"a model reads the user's words on {len(unread)} {what}, 8 at a time; each is kept as it comes")
    with ThreadPoolExecutor(8) as beside:  # each waits on the model
        return dict(zip(unread, beside.map(lambda read: read(), unread.values()), strict=True))
