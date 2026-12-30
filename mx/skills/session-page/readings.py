"""What a model read in the user's words, kept so that the same words under the same prompt are read once: a JSON line each,
by a key of the caller's over the model, the prompt and the words."""

import json
from pathlib import Path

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
