#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""A PreToolUse hook that moves a shell call still running after 30 s to `job`.

`rewrite` runs each call through long_calls_sourced.sh, which runs it with `job call` and returns within the window;
the job's runner types a message into the agent's pane when it ends (`job --help`, Messages). A session with
MX_SPAWNED set, and a subagent inside a session (its calls carry an agent_id), await by blocking, since nothing
reaches them once their turn ends: their calls stay as written.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

SOURCED = Path(__file__).resolve().parent / "long_calls_sourced.sh"
# The window plus the job's start and its output, so the tool's own timeout never cuts the call off inside it.
LEAST_TIMEOUT_MS = 60_000


def rewrite(call: dict) -> dict | None:
    """The PreToolUse output that runs this Bash call under `job call`, or None to leave it as written."""
    tool_input = call.get("tool_input", {})
    if os.environ.get("MX_SPAWNED") or call.get("agent_id") or not has_call():
        return None
    command = tool_input.get("command", "")
    name = job_name(command, call.get("tool_use_id", ""))
    updated = tool_input | {"command": f". {shlex.quote(str(SOURCED))} {name} {shlex.quote(command)}"}
    if "timeout" in tool_input:
        updated["timeout"] = max(tool_input["timeout"], LEAST_TIMEOUT_MS)
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": updated}}


def has_call() -> bool:
    """Whether the `job` on PATH has `call` and messages its agent, through the `claude-pane` it runs from beside
    itself: mx and the `job` a host has installed are released apart."""
    job = shutil.which("job")
    return bool(job) and (Path(job).parent / "claude-pane").exists() and \
        "job call <name> [--within SECS] [--as TEXT]" in subprocess.run([job, "--help"], capture_output=True,
                                                                         text=True).stdout


def job_name(command: str, tool_use_id: str) -> str:
    """`<the command's first word>-<the end of the tool call's id>`, e.g. `make-mGnoVr`: readable in `tmux ls`, and
    unique to the call. The first word is the one after a leading `cd <dir> &&` and variable assignments."""
    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    if words[:1] == ["cd"] and "&&" in words:
        words = words[words.index("&&") + 1:]
    first = next((w for w in words if "=" not in w), "")
    first = re.sub(r"[^a-z0-9]+", "-", first.rsplit("/", 1)[-1].lower()).strip("-")[:16] or "call"
    return f"{first}-{re.sub(r'[^A-Za-z0-9]', '', tool_use_id)[-6:]}"


def as_written(command: str) -> tuple[str, str] | None:
    """The job name and the command as the agent wrote it, of a command `rewrite` made; None for any other."""
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if len(words) != 4 or words[:2] != [".", str(SOURCED)]:
        return None
    return words[2], words[3]


def main() -> None:
    call = json.load(sys.stdin)
    match sys.argv[1:]:
        case ["rewrite"]:
            if out := rewrite(call):
                print(json.dumps(out))
        case _:
            sys.exit("usage: long_calls.py rewrite")


if __name__ == "__main__":
    main()
