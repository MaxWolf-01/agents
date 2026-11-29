#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""PreToolUse hook on Bash: refuse a `pkill -f` whose pattern matches its own command line.

The Bash tool runs a command as an argument of the shell it starts, and `-f` matches whole command lines, so
a pattern written in the command also finds that shell, and `pkill -f` kills it (exit 144) with every step
chained after it. A quoted word that is itself a command line (`bash -c '...'`, `ssh host '...'`) is read
the same way, since the outer shell holds its text too. `pgrep -f` passes: finding its own shell only adds
a line to what it lists.
"""

import json
import re
import shlex
import sys
from itertools import takewhile

OPERATORS = {";", "&", "&&", "|", "||", "(", ")", ";;", "|&"}
REASON = ("`pkill -f {pattern}` would kill the shell running it (exit 144), whose command line holds the pattern. "
          "Stop a background process by its handle (`job stop <name>` for one started with `job run`, `kill $pid` "
          "with the `$!` saved after `&`, the task's own stop for a `run_in_background` one), or match it by "
          "name with `[c]ontainer-hub`, which as a regex still finds container-hub and not its own text.")


def self_matches(command: str, text: str) -> str | None:
    """The first pattern of a `pkill -f` in `command` that matches `text`."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:  # unbalanced quotes: the shell refuses it anyway
        return None
    for i, word in enumerate(words):
        if " " in word and (hit := self_matches(word, text)):
            return hit
        if word.rsplit("/", 1)[-1] != "pkill":
            continue
        args = list(takewhile(lambda arg: arg not in OPERATORS, words[i + 1:]))
        full = any(a.startswith("-") and not a.startswith("--") and "f" in a for a in args)
        # The pattern comes after the options, so it is the last word that is not one.
        pattern = next((a for a in reversed(args) if not a.startswith("-")), None)
        try:
            if full and pattern and re.search(pattern, text):
                return pattern
        except re.error:  # pkill rejects the pattern itself and touches nothing
            pass
    return None


def main() -> None:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    if hit := self_matches(command, command):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": REASON.format(pattern=hit)}}))


if __name__ == "__main__":
    main()
