#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""PreToolUse hook on Bash: refuse a `pkill -f` or `pgrep -f` whose pattern matches its own command line.

The Bash tool runs a command as an argument of the shell it starts, and `-f` matches whole command lines, so
a pattern written in the command also finds that shell: `pkill -f` kills it (exit 144) with every step
chained after it, and a loop waiting on `pgrep -f` never ends. A quoted word that is itself a command line
(`bash -c '...'`, `ssh host '...'`) is read the same way, since the outer shell holds its text too.
"""

import json
import re
import shlex
import sys

OPERATORS = {";", "&", "&&", "|", "||", "(", ")", ";;", "|&"}
REASON = ("`{tool} -f {pattern}` matches the shell running this command, whose command line holds the pattern, "
          "so it would find that shell: pkill kills it (exit 144), and a loop on pgrep never ends. Act on the PID, "
          "or write the pattern so it cannot match its own text, the way `[c]ontainer-hub` finds container-hub.")


def self_matches(command: str, text: str) -> tuple[str, str] | None:
    """The first (tool, pattern) of a pkill or pgrep -f in `command` whose pattern matches `text`."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:  # unbalanced quotes: the shell refuses it anyway
        return None
    for i, word in enumerate(words):
        if " " in word and (hit := self_matches(word, text)):
            return hit
        tool = word.rsplit("/", 1)[-1]
        if tool not in ("pkill", "pgrep"):
            continue
        args = []
        for arg in words[i + 1:]:
            if arg in OPERATORS:
                break
            args.append(arg)
        full = any(a.startswith("-") and not a.startswith("--") and "f" in a for a in args)
        # The pattern comes after the options, so it is the last word that is not one.
        pattern = next((a for a in reversed(args) if not a.startswith("-")), None)
        try:
            if full and pattern and re.search(pattern, text):
                return tool, pattern
        except re.error:  # pgrep rejects the pattern itself and touches nothing
            pass
    return None


def main() -> None:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    if hit := self_matches(command, command):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": REASON.format(tool=hit[0], pattern=hit[1])}}))


if __name__ == "__main__":
    main()
