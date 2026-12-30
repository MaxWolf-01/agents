"""List the sessions on this host, the running and the recorded, with the command that resumes each."""

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from base_harness import claimed, holding, implementing
from operation_hook import current, proc, session_id
from operation_status import loaded_json, statuses
from transcripts import loaded

ADAPTER_DEFINES = (
    "owns_line", "home", "homes", "recorded", "registry", "CLEARS_ENTRY", "registered", "background", "title", "transcript_of", "resume",
)
# CLEARS_ENTRY says whether a process takes its entry out of the registry as it ends, so that one left behind is of a process that was killed.

# What a running session is doing: starting up, before it takes a prompt; a turn; something it started in the background
# with its turn over; waiting on the user in its terminal; or nothing. One whose registry cannot tell the second from the
# third says `busy` for both, and its transcript tells them apart (`SessionState.ended`).
State = Literal["starting", "busy", "background", "waiting", "idle"]


@dataclass(frozen=True)
class Session:
    """A session a transcript records, running or ended."""

    id: str
    home: Path  # the directory its `session-pages/` is in
    transcript: Path
    resume: str  # the command that resumes it


@dataclass(frozen=True)
class LiveSession:
    """A session a running process holds; one resumed in a second process is held twice. `transcript_of` finds its
    transcript, which takes a look into every directory of `home` that holds some."""

    id: str
    home: Path
    resume: str
    pid: int
    name: str  # its short name; empty where it has none
    state: State
    updated: float  # when its registry entry last changed, comparable within one base harness
    # Where its registry says neither, `placed` reads them off the process.
    cwd: Path | None = None
    pane: str | None = None  # its tmux pane, as `%N`; empty outside tmux
    changed: float | None = None  # when its state last did, in seconds since the epoch, where the registry says
    began: str = ""  # when its process started, as `began` gives it; empty where the registry does not say
    since: float | None = None  # the same in seconds since the epoch, where the registry says
    interactive: bool = True  # whether someone can type into it
    window: str = ""  # the tmux session and window it was started in, `<session>:@<window>`, where its registry says
    waiting_for: str = ""  # what it waits on in its terminal, in the base harness's words

    @property
    def status(self) -> dict | None:
        """Its context use and its plan's limits, as `keep_status` last kept them; None where it never did."""
        return loaded_json(statuses() / f"{self.id}.json") or None


@dataclass(frozen=True)
class BackgroundSession:
    """A session the base harness runs with no terminal, which its registry does not list."""

    id: str
    name: str
    state: str  # in the base harness's own word
    cwd: Path | None


def recorded_sessions(home: Path) -> Iterator[Session]:
    """Every session under `home`, running or ended, once per transcript it wrote."""
    return holding("sessions", home).recorded(home)


def recording_homes() -> list[Path]:
    """Every home on this host a session is recorded under."""
    return [home for _, home in session_homes() if next(recorded_sessions(home), None)]


def own_homes() -> list[Path]:
    """The home each base harness would give a session started from this process."""
    return [adapter.home() for adapter in implementing("sessions")]


def registries() -> list[Path]:
    """The directories that hold a file per running session's process, whose changes say that `live_sessions` changed,
    but for a process that died and left its file."""
    return [adapter.registry(home) for adapter, home in session_homes()]


def live_sessions() -> list[LiveSession]:
    return [session for adapter, home in session_homes() for session in adapter.registered(home) if runs(session)]


def runs(session: LiveSession) -> bool:
    """Whether the process a registry entry names runs, and is the one it was written of."""
    now = began(session.pid)
    return now is not None and session.began in ("", now)


def dispatched(pid: int) -> bool:
    """Whether the process is a dispatched worker's, as its environment says; False once it has ended."""
    try:
        return any(v.startswith(b"DISPATCH_WORKLOG=") for v in (proc(pid) / "environ").read_bytes().split(b"\0"))
    except OSError:
        return False


def background_sessions(live: list[LiveSession]) -> list[tuple[str, BackgroundSession]]:
    """The sessions the base harnesses run in the background, beside the `live` ones, each with its base harness."""
    return [(adapter.name, session) for adapter in implementing("sessions") for session in adapter.background({s.pid for s in live})]


def harness_of(session: LiveSession) -> str:
    """The base harness that runs the session, as its adapter's directory is named."""
    return holding("sessions", session.home).name


def placed(session: LiveSession) -> LiveSession:
    """The session with its directory and its tmux pane."""
    cwd, pane = session.cwd, session.pane
    if cwd and pane is not None:
        return session
    try:
        cwd = cwd or (proc(session.pid) / "cwd").readlink()
        if pane is None:
            pane = pane_started_in(session.pid)
    except OSError:  # it has ended, or is another user's
        pass
    return replace(session, cwd=cwd, pane=pane or "")


def pane_started_in(pid: int) -> str:
    """The tmux pane the process's environment names; empty outside tmux, and for a process that has ended or is another
    user's."""
    try:
        variables = dict(v.partition(b"=")[::2] for v in (proc(pid) / "environ").read_bytes().split(b"\0"))
    except OSError:
        return ""
    return variables.get(b"TMUX_PANE", b"").decode() if variables.get(b"TMUX") else ""


def began(pid: int) -> str | None:
    """When the process started, which tells it from a later one given its pid; None once it has ended."""
    try:
        return (proc(pid) / "stat").read_text(errors="replace").rpartition(")")[2].split()[19]
    except OSError:
        return None


def session_homes() -> list[tuple[object, Path]]:
    """Every home on this host whose sessions an adapter lists, each once, with that adapter."""
    return [(adapter, home) for adapter in implementing("sessions") for home in dict.fromkeys(adapter.homes())]


def title(transcript: Path, entries: list[dict]) -> str:
    """The title the base harness keeps for the session of `transcript`, whose entries these are; empty where it has
    none yet."""
    with transcript.open(errors="replace") as lines:
        first = next(loaded(lines), {})
    return claimed("sessions", lambda adapter: adapter.owns_line(first)).title(transcript, entries)


def resume_command(session: str) -> str:
    """The command that resumes a session, the default's where no adapter has a transcript of it on this host."""
    owner = current() if session == session_id() else claimed(
        "transcript", lambda adapter: any(adapter.transcript_of(home, session) for home in adapter.homes()))
    return owner.resume(session)


def origin_session() -> str:
    """The session the reader of a page made here goes back to: the one that started this subagent, else this one."""
    origin = os.environ.get("MX_ORIGIN_SESSION", "")
    if origin.startswith("{"):  # its address; an mx before it was one passes the bare id on
        origin = json.loads(origin)["session"]
    return origin or session_id()
