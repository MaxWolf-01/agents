"""Start an unattended run of a model and read what it printed."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from base_harness import for_model, implementing, own_name, running
from operation_hook import current

ADAPTER_DEFINES = ("launch", "read_run")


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
    refused: str = ""  # why a hook kept its prompt from the model
    says: tuple[str, ...] = ()  # what the caller is told
    logged: dict = field(default_factory=dict)  # merged into the run's log line
    events: str | None = None  # what it printed as the stream-json events `model-runs` reads; as it was unless given


def launch(ask: Ask) -> Launch:
    """The process that runs the model asked for, held to what was asked; Refused where its base harness cannot be."""
    if not ask.get("model"):
        raise Refused("run takes --model <model>")
    if ("bare" in ask) == ("inherit" in ask):
        raise Refused("run takes --inherit nothing, project or user, or --bare, which says what it loads from this machine")
    if ask.get("inherit") not in ("", "nothing", "project", "user"):
        raise Refused(f"--inherit takes nothing, project or user, not {ask.get('inherit')}")
    if "bare" in ask and not ask.get("system-prompt"):
        raise Refused("a --bare run takes its own --system-prompt: a base harness's default one is written for a session with tools")
    if "run" not in running(ask.get("model")).IMPLEMENTS:
        raise Refused(f"{for_model(ask.get('model'))} has no unattended run")
    named = replace(ask, needs=tuple((need, own_name(value) if need == "model" else value) for need, value in ask.needs))
    made = running(ask.get("model")).launch(named)
    if "apart" in ask:
        made.env.update(dict.fromkeys(name for adapter in implementing("hook") for name in adapter.SESSION_VARIABLES))
    return made


def read_run(model: str, stdout: str) -> Reading:
    """What a run of `model` printed."""
    return running(model).read_run(stdout)


def bare_flags() -> list[str]:
    """The flags that make a command line of the default base harness bare."""
    return implementing("run")[0].bare_flags()


def to_fork(model: str) -> str:
    """The session this command runs in, where a run of `model` can start from a copy of it; else empty."""
    adapter = current()
    return adapter.session_id() if adapter is running(model) else ""


def isolated() -> bool:
    """Whether this host isolates what runs on it, which the front matter of ~/HOST.md says."""
    host = Path.home() / "HOST.md"
    front = re.match(r"---\n(.*?)^---$", host.read_text(), re.M | re.S) if host.is_file() else None
    return bool(front and re.search(r"^isolated: *true$", front[1], re.M))
