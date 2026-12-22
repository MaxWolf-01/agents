"""The half of the interface (`base_harness.py`) that a front end reaches a base harness through: a program that shows
the sessions on this host, starts them and resumes them. What it asks for costs more than a hook may, so nothing a hook
imports imports this.

Each adapter that implements `show` has a `<name>_show.py`, which defines the names in SHOWS.
A transcript, and a home, is claimed by the adapter whose own it is (`owns_transcript`, `is_home`), and is the default's
where none claims it.
Every read reports what it looked at (`looks.py`).
"""

import importlib
import shlex
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

import base_harness
import looks
from base_harness import ADAPTERS, NAMES, for_model, session_homes

SHOWS = (
    "NAME", "COPIED", "HOME_VARIABLES", "MODELS", "EFFORTS", "MODES", "ACCOUNTS", "NAMES_ITS_SESSIONS", "TYPED_INTO", "MOVES", "RELOAD",
    "owns_transcript", "is_home", "homes_in", "label", "home_of", "has_run", "transcripts", "written", "reading", "indexed", "started_in",
    "ran_with", "branch_of", "turns_ended", "bring", "drop_ended", "started", "resumed", "forked", "resume_in_a_shell", "unreleased",
    "plugin_file", "plugin_installed", "plugin_loaded",
)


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

    @property
    def title(self) -> str:
        return self.given or self.made or ""


class Copied(NamedTuple):
    """What another host is given of the homes in a user's home directory, to read their sessions by."""

    homes: str  # their glob
    whole: tuple[str, ...]  # the directories of a home taken whole
    registry: str  # the glob of its registry's entries, one directory down


SHOWN = {name: importlib.import_module(f"{name}_show") for name in NAMES if (base_harness.HERE / name / f"{name}_show.py").is_file()}


def default():
    return next(iter(SHOWN.values()))


def claiming(claims):
    """The first adapter but the default that claims what `claims` asks it of; else the default."""
    return next((adapter for adapter in SHOWN.values() if adapter is not default() and claims(adapter)), default())


def of(transcript: Path):
    return claiming(lambda adapter: adapter.owns_transcript(transcript))


def at(home: Path):
    return claiming(lambda adapter: adapter.is_home(home))


def running(model: str):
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
    if transcripts is None and not (transcripts := written(session)):
        return base_harness.resume_command(session)
    if not transcripts:
        return default().resume_in_a_shell(session, None)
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

