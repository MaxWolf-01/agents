"""The half of the interface (`base_harness.py`) that a front end reaches a base harness through: a program that shows
the sessions on this host, starts them and resumes them. What it asks for costs more than a hook may, so nothing a hook
imports imports this.

Each adapter that implements `show` has a `<name>_show.py`, which defines what `Shows` lists.
A transcript, and a home, is claimed by the adapter whose own it is (`owns_transcript`, `is_home`), and is the default's
where none claims it.
Every read reports what it looked at (`looks.py`).
"""

import importlib
import os
import shlex
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple, Protocol

import base_harness
import looks
from base_harness import ADAPTERS, NAMES, for_model, session_homes

@dataclass(frozen=True)
class Reading:
    """What a transcript says of its session's state."""

    title: str = ""
    prompted: float | None = None  # when the user last sent it a prompt
    ended: float | None = None  # when its last turn ended, where none has started since
    # what it left running in the background with no notice of its end: each id's {"what", "command", "at"}, the command
    # `agent` for an agent
    background: Mapping[str, dict] = field(default_factory=dict)
    notified: frozenset = frozenset()  # every id a notice of an end named, which may be a run of the session before it
    cleared_from: str | None = None  # the session it was started from by clearing that one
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


class Copied(NamedTuple):
    """What another host is given of the homes in a user's home directory, to read their sessions by."""

    homes: str  # their glob
    whole: tuple[str, ...]  # the directories of a home taken whole
    registry: str  # the glob of its registry's entries, one directory down


class Shows(Protocol):
    """What the `<name>_show.py` of an adapter that implements `show` defines. `home` is one of the adapter's own homes,
    `transcript` one it claims, and `picked` what the user picked of `model`, `effort` and `mode`, empty for the default."""

    NAME: str  # as the user knows it
    COPIED: "Copied | None"  # what another host is given to read its sessions by; None where they are not copied
    HOME_VARIABLES: tuple[str, ...]  # the environment variables that pick the home a session runs under
    MODELS: tuple[str, ...]  # those offered; it may take others
    EFFORTS: tuple[str, ...]
    MODES: tuple[str, ...]
    FLAGS: Mapping[str, str]  # the option each of `picked` is given by
    ACCOUNTS: bool  # whether each home is an account a session is started on
    NAMES_ITS_SESSIONS: bool  # whether it picks a session's id, at the first prompt, which `started` then hands over
    TYPED_INTO: bool  # whether a prompt can be typed into its terminal and seen to arrive
    MOVES: bool  # whether a session is brought from another host or account, and forked: `bring` and `forked`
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
    def reading(self, transcript: Path) -> "Reading | None": ...  # None where the transcript is gone.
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
    def drop_ended(self, home: Path, runs: Callable[[int, str], bool]) -> None: ...  # as `front_end.drop_ended`, of one home.

    # Command lines, for a shell. `started` runs under the id given, where the adapter does not pick its own.
    def started(self, session: str, home: Path, picked: dict[str, str], prompt: str) -> str: ...
    def resumed(self, session: str, home: Path, picked: dict[str, str]) -> str: ...
    def forked(self, session: str, source: str, home: Path, picked: dict[str, str]) -> str: ...
    def resume_in_a_shell(self, session: str, home: Path) -> str: ...  # For a person to paste.
    def unreleased(self, session: str, home: Path, released: str) -> str:
        """A test that fails once a file `<session><released>` is beside a transcript of it; empty where none is made."""

    def plugin_file(self, path: str) -> Iterator[tuple[tuple[int, ...], Path]]:
        """The file under each mx plugin it unpacked, by the plugin's version."""
    def plugin_installed(self, home: Path) -> str | None: ...  # The version of the mx plugin a session started now gets.
    def plugin_loaded(self, home: Path, session: str) -> str | None: ...  # The version the session runs.


SHOWS = tuple(name for name in (*Shows.__annotations__, *vars(Shows)) if not name.startswith("_"))
CLAIMS = ("owns_transcript", "is_home")


def flags(names: Mapping[str, str], picked: dict[str, str]) -> list[str]:
    """The options for what is picked, by the flag each has in `names`."""
    return [a for k, flag in names.items() if picked.get(k) for a in (flag, picked[k])]


SHOWN = {name: importlib.import_module(f"{name}_show") for name in NAMES if (base_harness.HERE / name / f"{name}_show.py").is_file()}


def default() -> Shows:
    return next(iter(SHOWN.values()))


def of(transcript: Path) -> Shows:
    return base_harness.claiming([*SHOWN.values()], lambda adapter: adapter.owns_transcript(transcript))


def at(home: Path) -> Shows:
    return base_harness.claiming([*SHOWN.values()], lambda adapter: adapter.is_home(home))


def running(model: str) -> Shows:
    """The adapter a session on `model` is started with."""
    return SHOWN.get(for_model(model), default())


def homes() -> list[Path]:
    """Every home on this host that is there."""
    found = [home for _, home in session_homes()]
    for home in found:
        looks.looked(home)
    return [home for home in found if home.is_dir()]


def own_home(model: str = "") -> Path:
    """The home a session on `model` gets where none is picked for it."""
    return ADAPTERS[for_model(model)].home()


def home_variables() -> list[str]:
    """The environment variables that pick the home a session runs under."""
    return [variable for adapter in SHOWN.values() for variable in adapter.HOME_VARIABLES]


def homes_in(root: Path) -> list[Path]:
    """The homes in a copy of a user's home directory."""
    return [home for adapter in SHOWN.values() for home in adapter.homes_in(root)]


def registered(home: Path) -> Iterator[base_harness.LiveSession]:
    """Every registry entry in a home, a copied one's included, whose processes are another host's."""
    return ADAPTERS[next(name for name, adapter in SHOWN.items() if adapter is at(home))].registered(home)


def drop_ended(root: Path, runs: Callable[[int, str], bool]) -> None:
    """Rid the copied homes in a directory of each registry entry whose process `runs` says does not: it is told the pid
    and when the entry says that process began, empty where it does not say."""
    for adapter in SHOWN.values():
        for home in adapter.homes_in(root):
            adapter.drop_ended(home, runs)


def written(session: str) -> list[Path]:
    """Every transcript of the session on this host, one per home and directory it ran in."""
    return [path for home in homes() for path in at(home).written(home, session)]


def newest(transcripts: list[Path]) -> Path:
    """The transcript written last, of one session's: the one its resume continues."""
    def when(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:  # deleted since it was found
            return 0.0
    return max(transcripts, key=when)


def resume_line(session: str, transcripts: list[Path] | None = None) -> str:
    """The command that picks the session up in the directory it ran in, for a person to paste; from anywhere where that
    directory is gone, or no transcript of it is on this host. `transcripts` are the session's, where the caller has
    found them already."""
    if transcripts is None:
        transcripts = written(session)
    if not transcripts:
        return base_harness.resume_command(session)
    last = newest(transcripts)
    cwd, _ = of(last).started_in(last)
    command = of(last).resume_in_a_shell(session, of(last).home_of(last))
    return f"cd {shlex.quote(cwd)} && {command}" if cwd and Path(cwd).is_dir() else command


def restore_line(session: str, home: Path, cwd: str, released: str = "") -> str:
    """The command that brings a session back where it ran, from a shell that may hold another account's variables. With
    `released`, it does nothing once a file `<session><released>` is beside a transcript of the session."""
    adapter = at(home)
    guard = adapter.unreleased(session, home, released) if released else ""
    return " && ".join(part for part in (f"cd {shlex.quote(cwd)}" if cwd else "", guard, adapter.resumed(session, home, {})) if part)


def plugin_file(path: str) -> Path | None:
    """A file of the newest mx plugin installed on this host, by its path in the plugin."""
    found = [versioned for adapter in SHOWN.values() for versioned in adapter.plugin_file(path)]
    return max(found, default=((), None))[1]

