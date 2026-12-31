"""Read the payload a hook is handed as an Event, answer it, and say what a process knows of its session."""

import contextlib
import os
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from base_harness import claimed, holding, implementing
from transcripts import SHELLS, WRITES, whole

ADAPTER_DEFINES = (
    "owns", "Event", "present", "is_it", "session_id", "print_mode", "home", "homes", "account_of", "named_account",
    "on_the_hub", "plugin_data", "SESSION_VARIABLES",
)

PROC = Path("/proc")

# What an event is to a hook, whatever the base harness calls it. `calls done` gives calls their results; an event
# no hook tells apart by its kind has none.
Kind = Literal["session start", "prompt", "step", "call", "calls done", "turn end", ""]


@dataclass(frozen=True)
class Call:
    """A tool call an event names."""

    id: str
    tool: str
    input: dict
    output: object = None  # its result, as `steps.result_text` reads one, or its error; None while it runs
    failed: bool = False

    @property
    def command(self) -> str:
        """What a shell call runs; empty for any other."""
        return str(self.input.get(SHELLS.get(self.tool, ""), ""))

    @property
    def writes(self) -> str:
        """The path the call writes, as it names it; empty for a call that writes no file."""
        return str(self.input.get(WRITES.get(self.tool, ""), ""))


class Event(Protocol):
    """What a hook runs on. Each field is read from the payload as it is asked for, so one the base harness always
    sends and did not raises a KeyError naming it."""

    kind: Kind
    session: str
    cwd: Path
    transcript: Path
    subagent: str  # the subagent it happened in; empty in the session itself
    why: str | None  # what started the session, or ended it, as the base harness says it
    prompt: str  # the user's message, on a prompt
    from_session: bool  # on a prompt: another session or a subagent sent it, not the user
    reply: str  # the text the turn ended on, on a turn's end
    again: bool  # on a turn's end: a hook already sent this turn back
    calls: tuple[Call, ...]

    def answer(self, context: str = "", shown: str = "", refuse: str = "", called: str = "") -> None:
        """Print the hook's decision: `context` for the agent, which on a turn's end sends the turn back, `shown` for
        the user alone, or why a call or a prompt is refused; and `called`, what the session is called by, for a base
        harness whose own footer has room for it. Prints nothing where there is nothing to say."""


def read(hook: dict) -> Event:
    """The event of the payload a hook was handed."""
    return claimed("hook", lambda adapter: adapter.owns(hook)).Event(whole(hook))


def current():
    """The adapter of the session this process runs in. Where none of those present is above it, as for a command that
    detached itself, the first present in NAMES decides."""
    default, *_ = hooked = implementing("hook")
    present = [adapter for adapter in hooked if adapter.present()]
    return nearest(present, above()) or next(iter(present), default)


def nearest(present: list, processes: Iterable[tuple[int, list[str]]]) -> object | None:
    """The adapter of the session a command runs in, of those `present`, whose sessions' variables are set. A base harness
    started inside another's session passes that session's variables on. So with more than one present, the first of
    `processes` that is one's base harness decides; they are those above the command, the nearest first."""
    if len(present) < 2:
        return present[0] if present else None
    return next((adapter for pid, argv in processes for adapter in present if adapter.is_it(pid, argv)), None)


def proc(pid: int | str) -> Path:
    """Where Linux tells of a process."""
    return PROC / str(pid)


def above() -> Iterator[tuple[int, list[str]]]:
    """Each process this command runs under, nearest first, with its command line. For one under `job` they are those above
    the caller of that job, some of which may have ended, and not the tmux server its runner is in. `MX_ABOVE` names those
    of the command that this one asks for."""
    named = os.environ.get("MX_ABOVE")
    yield from climbed(map(int, named.split()) if named else parents(os.getpid()))


def climbed(processes: Iterable[int]) -> Iterator[tuple[int, list[str]]]:
    for over in processes:
        try:
            argv = command_line(over)
        except OSError:  # it has ended
            continue
        yield over, argv
        if argv[2:3] == ["__exec"] and len(argv) > 3 and Path(argv[1]).name == "job":
            yield from climbed(callers(over, argv[3]))
            return


def parents(pid: int) -> Iterator[int]:
    """The processes above one, nearest first, a job's runner and its tmux server among them. Neither a process's words nor
    its name, which the kernel cuts to 15 bytes, has to be UTF-8."""
    with contextlib.suppress(OSError):  # it has ended
        while (pid := int((proc(pid) / "stat").read_text(errors="replace").rpartition(")")[2].split()[1])) > 1:
            yield pid


def callers(runner: int, job: str) -> list[int]:
    """The processes above the one that started a job (`job --help`, State: `above`)."""
    try:
        given = dict(line.partition("=")[::2] for line in (proc(runner) / "environ").read_text(errors="replace").split("\0"))
    except OSError:  # it has ended
        return []
    if not (jobs := given.get("JOB_STATE_DIR")):
        return []
    kept = Path(jobs) / job / "above"
    # The caller writes them down as the command starts, and ends no sooner.
    return pids(kept) or [*parents(int(given.get("JOB_CALLER") or 0))] or pids(kept)


def pids(file: Path) -> list[int]:
    try:
        return [int(pid) for pid in file.read_text().split()]
    except OSError:
        return []


def command_line(pid: int | str) -> list[str]:
    return (proc(pid) / "cmdline").read_text(errors="replace").split("\0")[:-1]


def state() -> Path:
    """Where mx keeps files of its own between runs."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mx"


def session_id() -> str:
    """The session this command runs in, a subagent's being the one that started it; empty outside one."""
    return current().session_id()


def print_mode() -> bool:
    """Whether the session answers one prompt with nobody sitting at it."""
    return current().print_mode()


def home() -> Path:
    """The directory the session's `session-pages/` is in."""
    return current().home()


def homes() -> list[Path]:
    """Every directory the `session-pages/` of a session on this host may be in, this session's first: a handoff picked
    up under another account or another base harness continues there."""
    return [home(), *(place for adapter in implementing("hook") for place in adapter.homes())]


def account_of(home: Path) -> str:
    """The account whose sessions `home` holds, as the user names it; empty where it names none."""
    return holding("hook", home).account_of(home)


def named_account() -> str:
    """The account whatever started the session names; empty where nothing says."""
    return current().named_account()


def session_account() -> str:
    """The account the session this process runs in is on, named or by its home; empty where neither says."""
    session = current()
    return session.named_account() or session.account_of(session.home())


def on_the_hub() -> bool:
    """Whether the container hub has a tab for the session."""
    return current().on_the_hub()


def hub_runs() -> bool:
    """Whether a container hub listens on this host, on the socket `container-hub --help` names."""
    import socket  # here, since the live hook never needs it

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as hub:
        hub.settimeout(1)
        try:
            hub.connect(os.path.expanduser(os.environ.get("CONTAINER_HUB_SOCKET") or "~/.local/state/container-hub/hub.sock"))
        except OSError:
            return False
    return True


def plugin_data() -> Path | None:
    """Where the plugin keeps files of its own between sessions, where a base harness names a place."""
    return next((data for adapter in implementing("hook") if (data := adapter.plugin_data())), None)
