"""The PreToolUse hook of an agy run that `model-runs run --writes` started: it refuses every call
but a read, a write under one directory and a listed command. agy's own rules cannot say this: an
`ask` or `deny` rule for everything beats any `allow`, and without one an unlisted command runs.

Usage: agy_gate.py <rules.json>, the hook's payload on stdin, its decision on stdout.
The rules: {"writes": <directory>, "commands": ["git log", "git log *", ...],
"cwd": <where commands run>, "home": <their HOME>}.
"""

import json
import shlex
import sys
from pathlib import Path

SHELL = {"|", "||", "&&", ";", "&", ">", ">>", "<", "2>&1", "2>/dev/null", ">/dev/null"}


def judge(payload: dict, rules: dict) -> dict:
    name, args = payload["toolCall"]["name"], payload["toolCall"].get("args", {})
    if name in ("read_file", "manage_task"):
        return {"decision": "allow"}
    if name in ("write_file", "edit_file"):
        path, allowed = Path(payload["cwd"], args["Path"]).resolve(), Path(rules["writes"]).resolve()
        return {"decision": "allow"} if path.is_relative_to(allowed) else deny(f"this run writes only under {allowed}")
    if name == "run_command":
        return command(args["CommandLine"], rules)
    return deny(f"this run has no use for {name}")


def command(line: str, rules: dict) -> dict:
    try:
        # Read with its quotes on, where a quoted operator is a word to search for.
        operators = SHELL & set(shlex.split(line, posix=False))
        argv = shlex.split(line)
    except ValueError as error:
        return deny(f"the command does not parse: {error}")
    # Quoted below, `git ls-files | grep x` would print nothing and exit 0, as a search that found nothing does.
    if operators:
        return deny("one command per call, with no pipe, chain or redirection")
    if not any(listed(argv, pattern) for pattern in rules["commands"]):
        return deny("not one of the commands this run may use")
    if option := writes_or_runs(argv):
        return deny(f"{option} could write or start a program")
    # Every word quoted, so the shell that runs it expands, redirects and chains nothing.
    # Out of agy's sandbox, which reaches only the run's own empty directory.
    return {"decision": "allow", "overwrite": {
        "CommandLine": f"cd {shlex.quote(rules['cwd'])} && HOME={shlex.quote(rules['home'])} {shlex.join(argv)}", "BypassSandbox": True}}


def listed(argv: list[str], pattern: str) -> bool:
    words = pattern.split()
    if words[-1] == "*":
        return len(argv) >= len(words) and argv[:len(words) - 1] == words[:-1]
    return argv == words


def writes_or_runs(argv: list[str]) -> str | None:
    """The option that makes a git command which reads write something or start a program. git takes an
    unambiguous abbreviation of a long option, and a `--` ends no options where the one before it takes
    a value (`git grep -e -- -Ox` runs x)."""
    if argv[0] != "git":
        return None
    for arg in argv[2:]:
        short = arg[:1] == "-" and arg[:2] != "--"
        if (arg.startswith("--output")
                or argv[1] == "grep" and (arg.startswith("--op") or short and "O" in arg)
                or argv[1] == "branch" and arg.startswith("--no-l")):
            return arg
    return None


def deny(reason: str) -> dict:
    return {"decision": "deny", "reason": reason}


if __name__ == "__main__":
    with open(sys.argv[1]) as file:
        print(json.dumps(judge(json.load(sys.stdin), json.load(file))))
