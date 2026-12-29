#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""What `room over` says of the cgroup a hook runs in, as context for its agent."""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters"))

from base_harness import read  # noqa: E402

ROOM = Path(__file__).resolve().parents[1] / "bin/room"


def main() -> None:
    event = read(json.load(sys.stdin))
    if said := subprocess.run([ROOM, "over"], capture_output=True, text=True).stdout.strip():
        event.answer(context=said)


if __name__ == "__main__":  # pragma: no cover: as started
    main()
