"""Say what a front end shows of a session, and the command lines it starts and resumes one with (`front_end.py`)."""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple, Protocol


@dataclass(frozen=True)
class SessionState:
    """What a transcript says of its session's state."""

    title: str = ""
    prompted: float | None = None  # when the user last sent it a prompt
    ended: float | None = None  # when its last turn ended, where none has started since
    handoffs: tuple[str, ...] = ()  # every file in a `handoffs/` directory a tool call of its named
    refused: tuple[dict, ...] = ()  # the latest slash commands no turn was started for: {"command", "says", "at"}


class Indexed(NamedTuple):
    """What an index of every session holds of one transcript, read on from where it last stopped."""

    size: int = 0
    mtime_ns: int = 0
    read: int = 0  # how far it was read, to the end of its last whole line
    given: str | None = None  # the title the user gave the session
    made: str | None = None  # the one the base harness made up
    cwd: str | None = None  # None until it is known
    person: bool = False  # whether a person started it
    beside: str = ""  # `Shows.beside` then

    @property
    def title(self) -> str:
        return self.given or self.made or ""


class Reply(NamedTuple):
    """One reply of a model, and the tokens its request took, each counted under one of them."""

    id: str  # the same in every transcript that holds it, as a fork's holds those before the fork
    at: float
    model: str  # by the name its maker lists it under
    input: int
    cache_read: int
    write_5m: int  # to the cache, to be kept for 5 minutes
    write_1h: int  # for an hour
    output: int
    fast: bool = False  # whether it was asked for at the maker's faster, dearer speed


class Copied(NamedTuple):
    """What another host is given of a user's sessions, to read them by.
    Every path is from the user's home directory."""

    ran: str  # the glob of a directory that is in every home where a session ran
    parts: tuple[str, ...]  # what is copied, as rsync's patterns: `***` is a directory's whole tree


class Shows(Protocol):
    """What the `<name>_show.py` of an adapter that implements `show` defines. `home` is one of the adapter's own homes,
    `transcript` one it claims, and `picked` what the user picked of `model`, `effort` and `mode`, empty for the default."""

    NAME: str  # as the user knows it
    COPIED: Copied  # what another host is given to read its sessions by
    HOME_VARIABLES: tuple[str, ...]  # the environment variables that pick the home a session runs under
    OFFERED: Mapping[str, tuple[str, ...]]  # its models a front end offers, each with the efforts it takes; it may take others
    EFFORTS: tuple[str, ...]  # those of its default model and of one not in OFFERED
    MODES: tuple[str, ...]
    PICK_FLAGS: Mapping[str, str]  # the option each of `picked` is given by
    ACCOUNTS: bool  # whether each home is an account a session is started on
    NAMES_ITS_SESSIONS: bool  # whether it picks a session's id, at the first prompt, which `started` then hands over
    MOVES: bool  # whether a session is brought from another host or account, and forked: `bring` and `forked`
    CLEAR_CARRIES: bool  # whether the session a clear starts is told how what the one before it left running ended
    QUEUES: bool  # whether what is typed into a session at work waits its turn there, interrupting nothing
    RELOAD: str  # the command that has a running session load its plugins anew; empty where it has none

    # The claims, which the default adapter is never asked for.
    def owns_transcript(self, path: Path) -> bool: ...
    def is_home(self, home: Path) -> bool: ...

    def homes_in(self, root: Path) -> list[Path]: ...  # The homes in a copy of a user's home directory.
    def label(self, home: Path) -> str: ...  # A short name for the home.
    def home_of(self, transcript: Path) -> Path: ...
    def has_run(self, home: Path) -> bool: ...  # Whether a session ever ran under it.
    def transcripts(self, home: Path) -> dict[str, list[Path]]:
        """Every transcript by its session: the same object until one comes or goes, so a caller compares by identity."""
    def written(self, home: Path, session: str) -> list[Path]: ...  # The session's, looked for anew.
    def reading(self, transcript: Path) -> "SessionState | None": ...  # None where the transcript is gone.
    def replies(self, transcript: Path) -> list[Reply]: ...  # Its session's, each once, its subagents' among them.
    def indexed(self, transcript: Path, st: os.stat_result, held: "Indexed") -> "Indexed":
        """`held` read on to what the file holds at `st`."""
    def beside(self, transcript: Path) -> str:
        """What `reading`, `indexed` and `started_in` take from outside the transcript, as text that changes when it does."""
    def started_in(self, transcript: Path) -> tuple[str, bool]:
        """The directory the session ran in, empty where that is not known, and whether a person started it."""
    def ran_with(self, transcript: Path) -> dict[str, str]: ...  # What it last ran on, in the shape of `picked`.
    def branch_of(self, transcript: Path) -> str: ...  # The git branch it last ran on; empty where that is not recorded.
    def turns_ended(self, lines: bytes) -> int: ...  # How many turns ended in these lines of a transcript.
    def bring(self, transcript: Path, home: Path) -> Path: ...  # Copy a session's transcript, another host's, into a home.

    # Command lines, for a shell. `started` runs under the id given, where the adapter does not pick its own.
    def started(self, session: str, home: Path, picked: dict[str, str], prompt: str) -> str: ...
    def resumed(self, session: str, home: Path, picked: dict[str, str]) -> str: ...
    def forked(self, session: str, source: str, home: Path, picked: dict[str, str]) -> str: ...
    def resume_in_a_shell(self, session: str, home: Path) -> str: ...  # For a person to paste.
    def unreleased(self, session: str, home: Path, released: str) -> str:
        """A test that fails once a file `<session><released>` is beside a transcript of it; empty where none is made."""

    def plugin_installed(self, home: Path) -> str | None: ...  # The version of the mx plugin a session started now gets.
    def plugin_loaded(self, home: Path, session: str) -> str | None: ...  # The version the session runs.


ADAPTER_DEFINES = tuple(name for name in (*Shows.__annotations__, *vars(Shows)) if not name.startswith("_"))


def flags(names: Mapping[str, str], picked: dict[str, str]) -> list[str]:
    """The options for what is picked, by the flag each has in `names`."""
    return [a for k, flag in names.items() if picked.get(k) for a in (flag, picked[k])]
