#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""Run a hook where Antigravity's event is the one the hook is for.

    agy_when.py context-new HOOK     on SessionStart and PreInvocation: the session starts, or was just compacted
    agy_when.py turn-end HOOK        on PostInvocation: the model's reply ended the session's turn

Antigravity runs the hooks of PreInvocation and PostInvocation around every call of the model, and a hook that reads
the session page takes a fifth of a second to say it has nothing to do.
"""

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import base_harness  # noqa: E402

Event = base_harness.ADAPTERS["agy"].Event

WHEN = {
    "context-new": lambda event: not event.subagent and (event.kind == "session start" or event.compacted),
    "turn-end": lambda event: event.kind == "turn end",
}


def main() -> None:
    when, *hook = sys.argv[1:]
    payload = sys.stdin.read()
    if WHEN[when](Event(json.loads(payload))):
        sys.exit(subprocess.run(hook, input=payload, text=True).returncode)


if __name__ == "__main__":
    main()
