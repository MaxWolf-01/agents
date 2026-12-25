"""Which running jobs each running session has, from what `job running --json` lists (`job --help`).

A job names the session that started it by the id it had then, which a clear replaces while its process and its jobs run on.
So a job is had by the session its starter's process holds now, where a message of its end goes too, and by the session of that id where the process has ended.
"""

import re
import shlex
from collections.abc import Collection
from itertools import dropwhile, groupby, pairwise
from typing import NamedTuple


class Held(NamedTuple):
    """A process that holds a session."""

    session: str
    pid: int
    began: str | None  # as `base_harness.began` gives it; None where its registry does not say


def session_jobs(jobs: list[dict], processes: Collection[Held]) -> dict[str, list[dict]]:
    """The jobs of each session the processes hold, in the order given, each with `tells`: whether the session is told of its end.
    One started by an agent spawned for a session is that session's, and tells the agent alone:
    after a clear, only while a job the session itself started before it still runs, since nothing else ties the two ids."""
    by_pid = {held.pid: held for held in processes}
    live = {held.session for held in processes}
    now = {job["session"]: held.session for job in jobs if job["session"] and (held := starter(job, by_pid))}
    found: dict[str, list[dict]] = {}
    for job in jobs:
        held = starter(job, by_pid)
        own = held.session if held else job["session"]
        for session in dict.fromkeys((own, now.get(job["origin"], job["origin"]))):
            if session in live:
                found.setdefault(session, []).append({**job, "tells": session == own})
    return found


def starter(job: dict, by_pid: dict[int, Held]) -> Held | None:
    """The process that started the job, where it still holds a session: a later process may have its pid."""
    agent = job["agent"] or {}
    held = by_pid.get(agent.get("pid"))
    return held if held and held.began in (None, agent.get("started")) else None


OPERATORS = "();<>|&\n"
WAITS = {("job", "wait"), ("dispatch", "wait")}
"""The commands that end by themselves, whatever a `--watch` of theirs waits for."""
SHELL = re.compile(r"(?:.*/)?(?:ba|da|z|k)?sh")


def watches(job: dict) -> bool:
    """Whether the job runs until it is stopped, as a command with `--watch` does unless it is a wait (WAITS): by its command, or by
    the text it was started from, which a base harness wraps into its command."""
    return any(stays(words) for text in (job["command"], job["as"]) if text for words in simple_commands(text))


def stays(words: list[str]) -> bool:
    names = [word.rpartition("/")[2] for word in words]
    return any(word.split("=")[0] == "--watch" for word in words) and not WAITS & set(zip(names, names[1:]))


def simple_commands(text: str) -> list[list[str]]:
    """The words of each command in a shell's text, cut at its unquoted operators and line ends, and of each in a text it hands
    another shell with `-c`; a text whose quotes do not close is cut at every space alone."""
    cut = shlex.shlex(text, posix=True, punctuation_chars=OPERATORS)
    cut.whitespace, cut.whitespace_split, cut.commenters = " \t\r", True, ""
    try:
        words = list(cut)
    except ValueError:
        return [text.split()]
    commands = [list(of) for operator, of in groupby(words, lambda word: bool(word) and set(word) <= set(OPERATORS)) if not operator]
    return commands + [inner for command in commands for given in handed_on(command) for inner in simple_commands(given)]


def handed_on(words: list[str]) -> list[str]:
    """The text a command hands a shell with `-c`, if it does."""
    shell = dropwhile(lambda word: not SHELL.fullmatch(word), words)
    return [text for option, text in pairwise(shell) if re.fullmatch("-[a-z]*c", option)][:1]
