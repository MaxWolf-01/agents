#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""PostToolUse hook that gives the agent a Bash call's output past 10k characters as its head, its tail and the path
of a file holding the whole of it. A call that prints one file (`cat <file>`, `sed -n <range> <file>`) is read whole,
so it keeps Claude Code's own inline limit, 30k. Past that limit Claude Code has saved the output to a file itself,
with only a head as its preview; the hook gives those the same head and tail, from that file.

A call that exits non-zero reaches PostToolUseFailure instead, which cannot replace the output: Claude Code already
cuts its output to the first and last 5k characters, and saves no file.
"""

import json
import re
import shlex
import sys
from pathlib import Path

from long_calls import as_written

INLINE = 10_000
HEAD = TAIL = 2_000
RANGE = re.compile(r"\d+(,(\d+|\$))?p|\$p")
# A word the shell can expand to several files, or that is a flag rather than a file.
NOT_ONE_FILE = re.compile(r"^-|[*?\[{`$]")


def shortened(call: dict) -> dict | None:
    """The PostToolUse output that replaces this Bash call's output with its head, tail and file, or None to leave it
    as it is."""
    response = call["tool_response"]
    if response.get("isImage"):
        return None
    if saved := response.get("persistedOutputPath"):
        path = Path(saved)
        whole = path.read_text(errors="replace")
    else:
        stdout, stderr = response.get("stdout", ""), response.get("stderr", "")
        whole = stdout + ("\n" if stdout and stderr and not stdout.endswith("\n") else "") + stderr
        command = call.get("tool_input", {}).get("command", "")
        if len(whole) <= INLINE or prints_one_file(rewritten[1] if (rewritten := as_written(command)) else command):
            return None
        path = Path(call["transcript_path"]).with_suffix("") / "tool-results" / f"{call['tool_use_id']}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(whole)
    output = {k: v for k, v in response.items() if k not in {"persistedOutputPath", "persistedOutputSize"}}
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                   "updatedToolOutput": output | {"stdout": head_and_tail(whole, path), "stderr": ""}}}


def prints_one_file(command: str) -> bool:
    """`cat <file>` or `sed -n <range> <file>`, and nothing piped, chained, redirected or expanded to more files."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return False
    match words:
        case ["cat", file]:
            return not NOT_ONE_FILE.search(file)
        case ["sed", "-n", lines, file]:
            return bool(RANGE.fullmatch(lines)) and not NOT_ONE_FILE.search(file)
    return False


def head_and_tail(whole: str, path: Path) -> str:
    """The first and last lines of `whole`, about HEAD and TAIL characters of it, around a line naming its size and
    the file that holds it."""
    head = whole[:HEAD]
    head = head[:head.rfind("\n") + 1] or head
    before_tail = whole.find("\n", len(whole) - TAIL - 1)
    tail = whole[before_tail + 1:] if before_tail != -1 else whole[-TAIL:]
    left_out = whole[len(head):len(whole) - len(tail)]
    return (f"{head}\n[… {left_out.count(chr(10))} lines, {len(left_out):,} characters left out of "
            f"{len(whole):,}; the whole output is in {path} …]\n\n{tail}")


def main() -> None:
    if out := shortened(json.load(sys.stdin)):
        print(json.dumps(out))


if __name__ == "__main__":
    main()
