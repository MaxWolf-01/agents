#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Put into uv's cache what this repo's Python runs on, so that everything after it can run with UV_OFFLINE=1.

Covers each uv command given, and every set of packages a tracked script names in its `# /// script` block.
Each is resolved from the cache alone first, and asks the network only where that fails, so a warm cache asks nothing.
Prints what uv said where the network did not give what the cache lacks, and exits 1 when a command given is without it.
A script's packages missing stop nothing here, since the run may start no such script.

    tools/cache_packages.py 'uv run --with pytest true' 'uvx ruff@0.17.0 --version'
"""

import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOCK = re.compile(r"^# /// script\n(?:#.*\n)+?# ///$", re.M)


def blocks() -> set[str]:
    """The distinct script blocks of the tracked scripts. A test file's is for running it alone, which no target does."""
    listed = subprocess.run(["git", "grep", "-lI", "^# /// script$", "--", ":!:*.md", ":!:test_*", ":!:**/test_*"],
                            cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    return {found[0] for name in listed if (found := BLOCK.search((ROOT / name).read_text()))}


def missing(command: str, script: str = "") -> str:
    """What uv said when it could not get what `command`, reading `script` on stdin, needs; empty once the cache holds it."""
    for offline in ("1", "0"):
        ran = subprocess.run(["sh", "-c", command], cwd=ROOT, input=script + "\n", capture_output=True, text=True,
                             env={**os.environ, "UV_OFFLINE": offline})
        if ran.returncode == 0:
            return ""
    return f"cache_packages: {command}\n{script}\n{ran.stderr}"


if __name__ == "__main__":
    if {"-h", "--help"} & set(sys.argv):
        print(__doc__)
        sys.exit()
    # uv reads a script on stdin into an environment its cache keys by the packages, resolved anew each time. One read
    # from a path keeps the environment it has, which says nothing of what the same block at a new path would need.
    needs = [(command, "") for command in sys.argv[1:]] + [("uv run --quiet -", block) for block in sorted(blocks())]
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        said = list(pool.map(lambda need: missing(*need), needs))
    print("\n".join(filter(None, said)), end="", file=sys.stderr)
    sys.exit(any(said[:len(sys.argv) - 1]))
