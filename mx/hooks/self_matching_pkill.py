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

import io
import json
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "adapters"))

from base_harness import read  # noqa: E402

CONTROL = set(";&|()\n")  # what ends a command, in a word of its own or several run together, as in `;` before a newline
DESCRIPTOR = re.compile(r"(?<!\S)\d+(?=[<>])")  # taken out of the text, since shlex loses the space that tells `2>` from `8080 >`
REDIRECTS = re.compile(r"&?[<>]+[&|]?")
# pkill's options whose value is the word after them: a letter that takes one, after letters that take none; `-int` is a signal
VALUED = re.compile(r"-(?!int$)[HecfinoxLA]*[qgGOPstuUFr]|--(?:queue|signal|delimiter|pgroup|group|older|pid|parent|session|terminal|euid|uid|pidfile|"
                    "runstates|cgroup|ns|nslist|env)")
REASON = ("`pkill -f {pattern}` would kill the shell running it (exit 144), whose command line holds the pattern. "
          "Stop a background process by its handle (`job stop <name>` for one started with `job run`, `kill $pid` "
          "with the `$!` saved after `&`), or match it by "
          "name with `[c]ontainer-hub`, which as a regex still finds container-hub and not its own text.")


class Command(io.StringIO):
    """A command's text, whose comments end before their newline, which shlex would read as part of them."""

    def readline(self, *size: int) -> str:
        line = super().readline(*size)
        if line.endswith("\n"):
            self.seek(self.tell() - 1)
        return line


def arguments(words: list[str]) -> list[str]:
    """The arguments of the command whose name `words` follow, up to its end and without its redirections."""
    args: list[str] = []
    into = False  # whether the next word is the file a redirection names
    for word in words:
        if set(word) <= CONTROL:
            break
        if REDIRECTS.fullmatch(word):
            into = True
        elif into:
            into = False
        else:
            args.append(word)
    return args


def self_matches(command: str, text: str) -> str | None:
    """The first pattern of a `pkill -f` in `command` that matches `text`."""
    try:
        lexer = shlex.shlex(Command(DESCRIPTOR.sub("", command.replace("\\\n", ""))), posix=True, punctuation_chars=";<>|&()\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:  # unbalanced quotes: the shell refuses it anyway
        return None
    for i, word in enumerate(words):
        if " " in word and (hit := self_matches(word, text)):
            return hit
        if word.rsplit("/", 1)[-1] != "pkill":
            continue
        args = arguments(words[i + 1:])
        full = any(a == "--full" or a.startswith("-") and not a.startswith("--") and "f" in a for a in args)
        # The pattern is the last word that is neither an option nor the value of one.
        pattern = next((a for before, a in reversed([*zip(["pkill", *args], args)])
                        if not a.startswith("-") and not VALUED.fullmatch(before)), None)
        try:
            if full and pattern and re.search(pattern, text):
                return pattern
        except re.error:  # pkill rejects the pattern itself and touches nothing
            pass
    return None


def main() -> None:
    event = read(json.load(sys.stdin))
    for call in event.calls:
        if hit := self_matches(call.command, call.command):
            event.answer(refuse=REASON.format(pattern=hit))


if __name__ == "__main__":
    main()
