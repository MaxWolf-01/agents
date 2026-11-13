#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# ///
"""PreToolUse hook on Bash: refuse a `pkill -f` or `pgrep -f` whose pattern matches its own command line.

The Bash tool runs a command as an argument of the shell it starts, so that shell's command line holds the
pattern too, and `-f` matches against whole command lines. A `pkill -f` then kills the shell (exit 144) and
every step chained after it; a loop waiting on `pgrep -f` never ends. A pattern that cannot match its own
text, `[c]ontainer-hub`, finds the process and not the shell.

The test is the pattern, searched in the command text as a Python regular expression, which agrees with
pgrep's POSIX one on the patterns written in practice; a pattern Python cannot compile passes, for pgrep to
report. A quoted word that is itself a command line (`bash -c '...'`, `ssh host '...'`) is read the same way.
A script file that runs `pgrep -f` passes, since its pattern is not on the shell's command line, and so does
a call with `-A`, which leaves the caller's own ancestors out of what it matches.
"""

import json
import re
import shlex
import sys

TOOLS = {"pkill", "pgrep"}
OPERATORS = {";", "&", "&&", "|", "||", "(", ")", ";;", "|&"}
# The options of pgrep and pkill (procps-ng 4) that take a value: the rest of a short option's word, or the next word.
SHORT_WITH_VALUE = set("dgGOpPqstuUFr")
LONG_WITH_VALUE = {"--delimiter", "--pgroup", "--group", "--older", "--pid", "--parent", "--queue", "--session",
                   "--terminal", "--euid", "--uid", "--pidfile", "--runstates", "--signal", "--ns", "--nslist",
                   "--env", "--cgroup"}


def full_patterns(command: str) -> list[tuple[str, str]]:
    """(tool, pattern) for each pkill or pgrep in `command` run with -f."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:  # unbalanced quotes: the shell will refuse it anyway
        return []
    found = [hit for word in words if re.search(r"\s", word) for hit in full_patterns(word)]
    for i, word in enumerate(words):
        if word.rsplit("/", 1)[-1] not in TOOLS:
            continue
        full, ancestors_out, pattern, rest = False, False, None, iter(words[i + 1:])
        for arg in rest:
            if arg in OPERATORS:
                break
            if arg.startswith("--"):
                name = arg.split("=", 1)[0]
                full |= name == "--full"
                ancestors_out |= name == "--ignore-ancestors"
                if name in LONG_WITH_VALUE and "=" not in arg:
                    next(rest, None)
            elif arg.startswith("-") and len(arg) > 1:
                letters = arg[1:]
                if letters.isdigit() or (letters.isupper() and len(letters) > 1):  # -9, -TERM: a signal
                    continue
                for j, letter in enumerate(letters):
                    full |= letter == "f"
                    ancestors_out |= letter == "A"
                    if letter in SHORT_WITH_VALUE:
                        if j == len(letters) - 1:
                            next(rest, None)
                        break
            elif pattern is None:
                pattern = arg
        if full and pattern and not ancestors_out:
            found.append((word.rsplit("/", 1)[-1], pattern))
    return found


def matches_itself(pattern: str, command: str) -> bool:
    try:
        return re.search(pattern, command) is not None
    except re.error:
        return False


def bracketed(pattern: str) -> str:
    """`pattern` with its first literal letter or digit, one not escaped, in a class or in a `{m,n}` count, put in
    a bracket class, which no longer matches its own text."""
    escaped, closing = False, None
    for i, char in enumerate(pattern):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif closing:
            closing = None if char == closing else closing
        elif char in "[{":
            closing = "]" if char == "[" else "}"
        elif char.isalnum():
            return f"{pattern[:i]}[{char}]{pattern[i + 1:]}"
    return pattern


def main() -> None:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    hits = [(tool, pattern) for tool, pattern in full_patterns(command) if matches_itself(pattern, command)]
    if not hits:
        return
    tool, pattern = hits[0]
    harm = "kill that shell (exit 144) and every step after it" if tool == "pkill" else \
        "find that shell, so a loop waiting on it never ends"
    remedy = "Act on the PID instead."
    suggested = bracketed(pattern)
    if suggested != pattern and not matches_itself(suggested, command.replace(pattern, suggested)):
        remedy = (f"Write the pattern so it cannot match its own text, `{tool} -f {shlex.quote(suggested)}`, "
                  "or act on the PID.")
    reason = (f"`{tool} -f {pattern}` matches the shell running this command, since its command line holds the "
              f"pattern, so {tool} would {harm}. {remedy}")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
