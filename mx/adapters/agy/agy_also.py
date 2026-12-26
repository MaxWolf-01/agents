#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""Give the model an instruction file of the user's: a hook, run through `agy_when.py context-new`.

    agy_also.py FILE
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import base_harness  # noqa: E402


def main() -> None:
    file = Path(sys.argv[1])
    event = base_harness.ADAPTERS["agy"].Event(json.load(sys.stdin))
    event.answer(context=f"The user's standing instructions, from {file}:\n\n{file.read_text()}")


if __name__ == "__main__":
    main()
