"""Say how to start a session: its command line, its environment, and what holds it to what it may do."""

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from base_harness import own_name, running
from operation_run import Refused

ADAPTER_DEFINES = ("interactive", "held_up", "held_by", "UNATTENDED", "accounts")
MODEL_RUNS = Path(__file__).resolve().parents[1] / "skills" / "model-runs" / "model-runs"

# What stops a session from an action nobody wants: its base harness's own judge of each call, a list of what it may
# do, a host that has nothing to lose, or nothing beyond what it was told.
Held = Literal["classifier", "gate", "isolated host", "instructions"]


@dataclass(frozen=True)
class Opening:
    """How to start a session."""

    argv: list[str]
    held: Held
    env: dict[str, str | None] = field(default_factory=dict)  # what differs from the caller's; None unsets
    warning: str = ""  # what may keep it from its first message; empty where nothing does


def interactive(name: str, directory: Path, prompt: str, model: str = "", effort: str = "", account: str = "") -> Opening:
    """An interactive session called `name`, where its base harness names sessions, in `directory`, whose first message
    is `prompt`. An empty `model`, `effort` or `account` is the one the environment has."""
    adapter = running(model)
    env = environment(adapter, account)
    return Opening(adapter.interactive(name, prompt, own_name(model), effort), adapter.held_by(alone=False), env, adapter.held_up(directory.absolute(), env))


def one_shot(model: str, effort: str = "", account: str = "", writes: str = "", commands: tuple[str, ...] = (), kind: str = "") -> Opening:
    """A `model-runs` run that answers the prompt on its stdin and ends. `writes` and `commands`, the needs of
    `model-runs`, gate it; without them it loads what the user's own sessions do. Refused where only its instructions
    would hold it, since nobody is there to be asked."""
    if bool(writes) != bool(commands):
        raise Refused("a gated one-shot takes a directory it may write in and the commands it may run")
    adapter = running(model)
    env = environment(adapter, account)
    held = "gate" if writes else adapter.held_by(alone=True)
    if held == "instructions":
        raise Refused(f"only its instructions would hold a one-shot on {model} here: it takes a gate or a host whose ~/HOST.md says isolated: true")
    if writes:
        may = ["--inherit", "nothing", "--writes", writes, *(word for pattern in commands for word in ("--command", pattern))]
    else:
        may = ["--inherit", "user", "--permissions", adapter.UNATTENDED]
    chosen = ["--model", model, *(["--effort", effort] if effort else [])]
    what_for = [*(["--kind", kind] if kind else []), "--because", "first"]
    return Opening([str(MODEL_RUNS), "run", "--site", "one-shot", *what_for, *chosen, *may], held, env)


def environment(adapter: object, account: str) -> dict[str, str | None]:
    """What starts a session of the adapter's on `account`."""
    if not account:
        return {}
    if account not in (known := adapter.accounts()):
        raise Refused(f"{adapter.name} has no account {account} on this host; it has {', '.join(known) or 'none to choose from'}")
    return known[account]


def installed(model: str) -> bool:
    """Whether the base harness `model` runs on is on PATH here."""
    return shutil.which(running(model).interactive("", "", model, "")[0]) is not None
