#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""Bash hooks that move a shell call still running after 30 s to `job`, and wake the agent when it ends.

`rewrite` (PreToolUse) runs each call through long_calls_sourced.sh, which runs it with `job call` and returns within
the window. `wake` (PostToolUse, async, asyncRewake) waits on the job of a call that came back still running, and exits
2 with a message once it ends: Claude Code shows an async hook's exit-2 stderr to the agent, mid-turn at the next tool
result, or as a new turn when the agent is idle. A session with MX_SPAWNED set, and a subagent inside a session (its
calls carry an agent_id), await by blocking, since nothing wakes them once their turn ends: their calls stay as written.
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
NO_SUCH_JOB = 64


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
    """Whether the `job` on PATH has `call`: mx and the `job` a host has installed are released apart."""
    return bool(shutil.which("job")) and "job call <name>" in subprocess.run(
        ["job", "--help"], capture_output=True, text=True).stdout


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


def wake(call: dict, deadline: int) -> tuple[int, str]:
    """Waits for the job of a rewritten call to end: the hook's exit code and the message for the agent. A call that
    ended in its window left no job, so `job wait` finds none and the hook ends at once, silently."""
    if not (rewritten := as_written(call.get("tool_input", {}).get("command", ""))):
        return 0, ""
    name, command = rewritten
    shown = command if len(command) <= 200 else command[:200] + "…"
    done = subprocess.run(["job", "wait", name, "--interval", "1", "--deadline", str(deadline)],
                          capture_output=True, text=True)
    if done.returncode == NO_SUCH_JOB:
        return 0, ""
    if done.returncode == 5:
        return 2, (f"Job {name} (`{shown}`) is still running {deadline // 3600} h on, and nothing will say when it "
                   f"ends: `job wait {name} --deadline <secs>` waits on it.")
    return 2, f"Job {name} (`{shown}`) ended.\n{done.stdout.rstrip()}"


def main() -> None:
    call = json.load(sys.stdin)
    match sys.argv[1:]:
        case ["rewrite"]:
            if out := rewrite(call):
                print(json.dumps(out))
        case ["wake", "--deadline", secs]:
            code, message = wake(call, int(secs))
            if message:
                print(message, file=sys.stderr)
            sys.exit(code)
        case _:
            sys.exit("usage: long_calls.py rewrite | wake --deadline <secs>")


if __name__ == "__main__":
    main()
