#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""A PreToolUse hook that moves a shell call still running after 30 s to `job`. It leaves the call's input as the
agent wrote it: auto mode denies, with no verdict, a call a hook changed after its review
(code.claude.com/docs/en/hooks, PreToolUse updatedInput in auto mode), and judges a changed one by the change.

`mark` leaves a mark naming the job for long_calls_prefix.sh, Claude Code's CLAUDE_CODE_SHELL_PREFIX, which runs a
marked call with `job call` and returns within the window; the job's runner types a message into the agent's pane
when it ends (`job --help`, Messages). A session with MX_SPAWNED set, and a subagent inside a session (its calls carry
an agent_id), await by blocking, since nothing reaches them once their turn ends, and a call whose own timeout falls
inside the window gets what it asked for: these run in place, and take away the marks their command has, which a
call refused after its hook ran leaves behind.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

PREFIX = Path(__file__).resolve().parent / "long_calls_prefix.sh"
# The window plus the job's start and its output.
LEAST_TIMEOUT_MS = 60_000


def mark(call: dict) -> None:
    """Mark this Bash call for long_calls_prefix.sh to run under `job call`, unless it is to run in place."""
    agent = os.environ.get("CLAUDE_PID")
    if not agent or not prefixed():
        return
    tool_input = call.get("tool_input", {})
    command = tool_input.get("command", "")
    marked = marks(agent) / hashlib.sha256(command.encode()).hexdigest()
    if os.environ.get("MX_SPAWNED") or call.get("agent_id") or \
            tool_input.get("timeout", LEAST_TIMEOUT_MS) < LEAST_TIMEOUT_MS or not has_call():
        shutil.rmtree(marked, ignore_errors=True)
        return
    marked.mkdir(parents=True, exist_ok=True)
    (marked / call["tool_use_id"]).write_text(job_name(command, call["tool_use_id"]))


def marks(agent: str) -> Path:
    """Where the marks of the Claude Code process `agent` wait for the prefix, one directory per command and one mark
    per call in it, found by the same names. A process keeps its pid across a /clear, which gives it a new session."""
    return Path(os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("TMPDIR") or "/tmp") / "mx-long-calls" / agent


def prefixed() -> bool:
    """Whether Claude Code runs shell commands through long_calls_prefix.sh, which alone takes a mark."""
    return Path(os.environ.get("CLAUDE_CODE_SHELL_PREFIX", "")).name == PREFIX.name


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


def main() -> None:
    call = json.load(sys.stdin)
    match sys.argv[1:]:
        case ["mark"]:
            mark(call)
        case _:
            sys.exit("usage: long_calls.py mark")


if __name__ == "__main__":
    main()
