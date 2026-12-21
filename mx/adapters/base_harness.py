"""The one interface mx reaches a base harness through, whose adapters are the directories beside this file, one per
base harness.

An adapter implements some of the OPERATIONS and says which in its IMPLEMENTS. It also says which models it runs
(MODELS, as `fnmatch` patterns), the names of the base harness's own that no file outside it but a check may write
(HOLDS, held by `test_adapters.py`), and its files that sit where the base harness looks for them, outside its
directory (ELSEWHERE). Only the standard library, since the live hook imports this on every tool call.
"""

import importlib
import os
import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from fnmatch import fnmatch
from pathlib import Path
from typing import Literal, Protocol

from transcripts import SHELLS, WRITES, from_the_end, loaded, parsed

HERE = Path(__file__).resolve().parent
# Every adapter, by the name of its directory. The first is the default: the one for a model, a payload, a transcript
# or a process no other adapter claims.
NAMES = ("claude", "agy", "pi")

# Each operation, what it does, and the functions an adapter that implements it defines; `owns` and `owns_line`, by
# which an adapter claims a payload or a transcript, every adapter but the default.
OPERATIONS = {
    "run": ("start an unattended run of a model and read what it printed", ("launch", "read_run", "SESSION_VARIABLES")),
    "hook": ("read the payload a hook is handed as an Event, answer it, and say what a process knows of its session",
             ("owns", "Event", "present", "is_it", "session_id", "print_mode", "home", "homes", "account_of", "named_account",
              "on_the_hub", "plugin_data")),
    "transcript": ("read a session's transcript as entries of the common shape (`transcripts.py`), and find it",
                   ("owns_line", "entries", "usage", "transcript_of", "homes")),
    "sessions": ("list the sessions on this host, the running and the recorded, with the command that resumes each",
                 ("owns_line", "home", "homes", "recorded", "registry", "live", "background", "title", "transcript_of", "resume")),
    "permissions": ("say what the sessions of a home may do unasked, and judge rules proposed for them",
                    ("homes", "permissions", "critique")),
    "install": ("put mx's instructions and plugin where the base harness loads them", ()),
    "send": ("give a live session a message", ("send",)),
    "open": ("start a session whose own automatic mode judges what it does, interactive or for one answer",
             ("interactive", "one_shot", "held_up")),
}
CLAIMS = ("owns", "owns_line")

# What an event is to a hook, whatever the base harness calls it. `calls done` gives calls their results; an event
# no hook tells apart by its kind has none.
Kind = Literal["session start", "prompt", "call", "calls done", "turn end", ""]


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
    reply: str  # the text the turn ended on, on a turn's end
    again: bool  # on a turn's end: a hook already sent this turn back
    calls: tuple[Call, ...]

    def answer(self, context: str = "", shown: str = "", refuse: str = "") -> None:
        """Print the hook's decision: `context` for the agent, which on a turn's end sends the turn back, `shown` for
        the user alone, or why a call is refused. Prints nothing where there is nothing to say."""


# What a running session is doing: a turn, something it started in the background with its turn over, waiting on the user
# in its terminal, or nothing.
State = Literal["busy", "background", "waiting", "idle"]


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


@dataclass(frozen=True)
class BackgroundSession:
    """A session the base harness runs with no terminal, which its registry does not list."""

    id: str
    name: str
    state: str  # in the base harness's own word
    cwd: Path | None


class Unreachable(Exception):
    """Why a session was given no message."""


class Refused(Exception):
    """Why a run cannot be started as it was asked for."""


@dataclass(frozen=True)
class Ask:
    """What an unattended run needs. `model-runs --help` says what each need is and which value it takes."""

    needs: tuple[tuple[str, str], ...]  # each as (name, value), in the order they were asked for
    site: str
    scratch: Path  # an empty directory of the run's own, removed when it ends

    def __contains__(self, name: str) -> bool:
        return any(need == name for need, _ in self.needs)

    def get(self, name: str) -> str:
        """The last value asked for; empty where the need was not asked for."""
        return next((value for need, value in reversed(self.needs) if need == name), "")

    def all(self, *names: str) -> list[tuple[str, str]]:
        return [(need, value) for need, value in self.needs if need in names]


@dataclass(frozen=True)
class Launch:
    """The process that answers an Ask."""

    argv: list[str]
    env: dict[str, str | None] = field(default_factory=dict)  # what differs from the caller's; None unsets
    cwd: Path | None = None  # the caller's unless named
    message: Callable[[str], str] | None = None  # the prompt as stdin has to carry it; the caller's stdin as it is unless named


@dataclass(frozen=True)
class Reading:
    """What `model-runs` cannot tell from a run's events and exit status."""

    exit: int = 0  # the status of a run the base harness ended with 0
    says: tuple[str, ...] = ()  # what the caller is told
    logged: dict = field(default_factory=dict)  # merged into the run's log line


def for_model(model: str) -> str:
    """The base harness `model` runs on."""
    return next((name for name, adapter in ADAPTERS.items() if any(fnmatch(model, p) for p in adapter.MODELS)), NAMES[0])


def implementing(operation: str) -> list:
    """The adapters that implement `operation`, the default first."""
    return [adapter for adapter in ADAPTERS.values() if operation in adapter.IMPLEMENTS]


def claimed(operation: str, claims) -> object:
    """The first adapter but the default that implements `operation` and claims what `claims` asks it of; else the
    default."""
    default, *others = implementing(operation)
    return next((adapter for adapter in others if claims(adapter)), default)


def holding(operation: str, home: Path) -> object:
    """The adapter that implements `operation` and has `home` among its homes."""
    return claimed(operation, lambda adapter: home in adapter.homes())


# ---- run ----------------------------------------------------------------------


def launch(ask: Ask) -> Launch:
    """The process that runs the model asked for, held to what was asked; Refused where its base harness cannot be."""
    if not ask.get("model"):
        raise Refused("run takes --model <model>")
    if ("bare" in ask) == ("inherit" in ask):
        raise Refused("run takes --inherit nothing, --inherit project or --bare, which says what it loads from this machine")
    if ask.get("inherit") not in ("", "nothing", "project"):
        raise Refused(f"--inherit takes nothing or project, not {ask.get('inherit')}")
    if "bare" in ask and not ask.get("system-prompt"):
        raise Refused("a --bare run takes its own --system-prompt: a base harness's default one is written for a session with tools")
    made = ADAPTERS[for_model(ask.get("model"))].launch(ask)
    if "apart" in ask:
        made.env.update(dict.fromkeys(name for adapter in implementing("run") for name in adapter.SESSION_VARIABLES))
    return made


def read_run(model: str, output: Path) -> Reading:
    """What a run of `model` printed, its events rewritten in `output` as the stream-json events `model-runs` reads."""
    return ADAPTERS[for_model(model)].read_run(output)


def bare_flags() -> list[str]:
    """The flags that make a command line of the default base harness bare."""
    return implementing("run")[0].bare_flags()


def to_fork(model: str) -> str:
    """The session this command runs in, where a run of `model` can start from a copy of it; else empty."""
    adapter = current()
    return adapter.session_id() if adapter is ADAPTERS[for_model(model)] else ""


def isolated() -> bool:
    """Whether this host isolates what runs on it, which the front matter of ~/HOST.md says."""
    host = Path.home() / "HOST.md"
    front = re.match(r"---\n(.*?)^---$", host.read_text(), re.M | re.S) if host.is_file() else None
    return bool(front and re.search(r"^isolated: *true$", front[1], re.M))


# ---- hook ---------------------------------------------------------------------


def read(hook: dict) -> Event:
    """The event of the payload a hook was handed."""
    return claimed("hook", lambda adapter: adapter.owns(hook)).Event(hook)


def current():
    """The adapter of the session this process runs in. A base harness started inside another's session passes that
    session's variables on, so with more than one set the one nearest above this process is it, and the default where
    none is found."""
    default, *_ = hooked = implementing("hook")
    present = [adapter for adapter in hooked if adapter.present()]
    if len(present) < 2:
        return present[0] if present else default
    return next((adapter for pid, argv in above() for adapter in present if adapter.is_it(pid, argv)), default)


def above() -> Iterator[tuple[int, list[str]]]:
    """Each process above this one, nearest first, with its command line."""
    pid = os.getppid()
    while pid > 1:
        try:
            yield pid, Path(f"/proc/{pid}/cmdline").read_text().split("\0")[:-1]
            pid = int(Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[1])
        except OSError:  # it has ended
            return


def began(pid: int) -> str | None:
    """When the process started, which tells it from a later one given its pid; None once it has ended."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[19]
    except OSError:
        return None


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


def on_the_hub() -> bool:
    """Whether the container hub has a tab for the session."""
    return current().on_the_hub()


def plugin_data() -> Path | None:
    """Where the plugin keeps files of its own between sessions, where a base harness names a place."""
    return next((data for adapter in implementing("hook") if (data := adapter.plugin_data())), None)


# ---- transcript ---------------------------------------------------------------


def read_transcript(transcript: Path) -> list[dict]:
    """The transcript's entries, in the common shape."""
    lines = parsed(transcript.read_text(errors="replace").splitlines())
    return claimed("transcript", lambda adapter: bool(lines) and adapter.owns_line(lines[0])).entries(lines, transcript)


def context_tokens(transcript: Path) -> int | None:
    """What the last request sent as its prompt, everything read from and written to the cache included; None where
    the transcript holds no request."""
    for line in from_the_end(transcript):
        if usage := claimed("transcript", lambda adapter: adapter.owns_line(line)).usage(line):
            return sum(usage.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return None


def transcript_of(home: Path, session: str) -> Path | None:
    """The transcript of a session whose `session-pages/` is in `home`; None where there is none."""
    return holding("transcript", home).transcript_of(home, session)


# ---- sessions -----------------------------------------------------------------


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
    return [session for adapter, home in session_homes() for session in adapter.live(home)]


def background_sessions(live: list[LiveSession]) -> list[tuple[str, BackgroundSession]]:
    """The sessions the base harnesses run in the background, beside the `live` ones, each with its base harness."""
    return [(adapter.__name__, session) for adapter in implementing("sessions") for session in adapter.background({s.pid for s in live})]


def harness_of(session: LiveSession) -> str:
    """The base harness that runs the session, as its adapter's directory is named."""
    return holding("sessions", session.home).__name__


def placed(session: LiveSession) -> LiveSession:
    """The session with its directory and its tmux pane."""
    cwd, pane = session.cwd, session.pane
    try:
        cwd = cwd or Path(f"/proc/{session.pid}/cwd").readlink()
        if pane is None:
            variables = Path(f"/proc/{session.pid}/environ").read_bytes().split(b"\0")
            pane = next((v.removeprefix(b"TMUX_PANE=").decode() for v in variables if v.startswith(b"TMUX_PANE=")), "")
    except OSError:  # it has ended, or is another user's
        pass
    return replace(session, cwd=cwd, pane=pane or "")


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
    return os.environ.get("MX_ORIGIN_SESSION") or session_id()


# ---- send ---------------------------------------------------------------------


def send(session: LiveSession, text: str, sender: str) -> None:
    """Give the session `text` as a message from `sender`; raises Unreachable where it took none."""
    adapter = holding("sessions", session.home)
    if "send" not in adapter.IMPLEMENTS:
        raise Unreachable(f"{adapter.__name__} sessions take no message from outside")
    adapter.send(session, text, sender)


# ---- open ---------------------------------------------------------------------


def interactive(name: str, prompt: str) -> list[str]:
    """The command line of an interactive session called `name` whose first message is `prompt`."""
    return implementing("open")[0].interactive(name, prompt)


def one_shot(prompt: str) -> list[str]:
    """The command line of a session that prints its answer to `prompt` and ends."""
    return implementing("open")[0].one_shot(prompt)


def held_up(directory: Path) -> str:
    """What may keep an interactive session started in `directory` from its first message; empty where nothing does."""
    return implementing("open")[0].held_up(directory)


# ---- permissions --------------------------------------------------------------


def permissions(home: Path, cwd: Path) -> dict[str, str]:
    """What the sessions of `home` may do unasked, as files, each by its name; none where its base harness says nothing.
    `cwd` is a directory of no project."""
    adapter = holding("hook", home)
    return adapter.permissions(home, cwd) if "permissions" in adapter.IMPLEMENTS else {}


def critique(proposed: dict[str, list[str]]) -> tuple[bool, str]:
    """What the base harness finds of the rules proposed for its automatic classifier, by section; or False, and why it
    found nothing."""
    return implementing("permissions")[0].critique(proposed)


# Imported last: each adapter builds on what is defined above.
sys.path[:0] = [str(HERE / name) for name in NAMES]
ADAPTERS = {name: importlib.import_module(name) for name in NAMES}
