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
pgrep's POSIX one on the patterns written in practice. A pattern Python cannot compile is refused unless it
holds a bracket class. A script file that runs `pgrep -f`
passes: its pattern is not on the shell's command line.
"""

import json
import re
import shlex
import sys

TOOLS = {"pkill", "pgrep"}
OPERATORS = {";", "&", "&&", "|", "||", "(", ")", ";;", "|&"}
SHORT_WITH_VALUE = set("dgGPstuUFr")  # short options of pgrep and pkill that take the next word as their value
LONG_WITH_VALUE = {"--delimiter", "--pgroup", "--group", "--parent", "--session", "--terminal", "--euid", "--uid",
                   "--pidfile", "--runstates", "--signal", "--ns", "--nslist", "--env", "--cgroup"}


def full_patterns(command: str) -> list[tuple[str, str]]:
    """(tool, pattern) for each pkill or pgrep in `command` run with -f."""
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:  # unbalanced quotes: the shell will refuse it anyway
        return []
    found = []
    for i, word in enumerate(words):
        if word.rsplit("/", 1)[-1] not in TOOLS:
            continue
        full, pattern, rest = False, None, iter(words[i + 1:])
        for arg in rest:
            if arg in OPERATORS:
                break
            if arg == "--full":
                full = True
            elif arg.startswith("--"):
                if arg in LONG_WITH_VALUE:
                    next(rest, None)
            elif arg.startswith("-") and len(arg) > 1:
                letters = arg[1:]
                if not letters.isdigit() and not (letters.isupper() and len(letters) > 1):  # -9, -TERM: signals
                    full |= "f" in letters
                    if letters[-1] in SHORT_WITH_VALUE:
                        next(rest, None)
            elif pattern is None:
                pattern = arg
        if full and pattern:
            found.append((word.rsplit("/", 1)[-1], pattern))
    return found


def matches_itself(pattern: str, command: str) -> bool:
    try:
        return re.search(pattern, command) is not None
    except re.error:
        return not re.search(r"\[[^]]+\]", pattern)


def bracketed(pattern: str) -> str:
    """`pattern` with its first literal letter or digit, one neither escaped nor in a class already, in a bracket
    class, which no longer matches its own text."""
    escaped = in_class = False
    for i, char in enumerate(pattern):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif in_class:
            in_class = char != "]"
        elif char == "[":
            in_class = True
        elif char.isalnum():
            return f"{pattern[:i]}[{char}]{pattern[i + 1:]}"
    return pattern


def main() -> None:
    command = json.load(sys.stdin).get("tool_input", {}).get("command", "")
    hits = [(tool, pattern) for tool, pattern in full_patterns(command) if matches_itself(pattern, command)]
    if not hits:
        return
    tool, pattern = hits[0]
    reason = (f"`{tool} -f {pattern}` matches the shell running this command, since its command line holds the "
              f"pattern: {tool} would {'kill that shell (exit 144) and every step after it' if tool == 'pkill' else 'find that shell, and a loop waiting on it never ends'}. "
              f"Write the pattern so it cannot match its own text, `{tool} -f {shlex.quote(bracketed(pattern))}`, "
              "or act on the PID.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))


if __name__ == "__main__":
    main()
