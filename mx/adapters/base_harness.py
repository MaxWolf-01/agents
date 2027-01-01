"""The one interface mx reaches a base harness through, whose adapters are the directories beside this file, one per
base harness.

Each operation of the interface is an `operation_<operation>.py` beside this file: its docstring says what it does, its
ADAPTER_DEFINES which functions an adapter that implements it defines, and everything it defines is had from here.
An adapter implements an operation by an `<adapter>_<operation>.py` in its directory.
What its operations share is in its `<adapter>.py`, with the models it runs (MODELS, as `fnmatch` patterns) and its files
that sit where the base harness looks for them, outside its directory (ELSEWHERE).
It also says by which tools of the base harness one session can message another, none where there is no such tool
(MESSAGES_BY), and in which version that was looked up (LOOKED_UP_IN). A hook of the adapter's refuses such a message
with the command of mx's that sends it (BY_TELL).
What dispatch asks of an adapter is in shell, the `<adapter>_worker.sh` its scripts source; `claude_worker.sh` says what
each function of it is for.
Each of these modules of an adapter lists the names of the base harness's own that it writes and no file outside the
adapter but a check may (HOLDS, held by `test_adapters.py`).
The operations and the adapters import from here, so import this module before any of them.
Only the standard library, since the live hook imports this on every tool call.
"""

import importlib
import sys
from fnmatch import fnmatch
from pathlib import Path
from types import ModuleType, SimpleNamespace

HERE = Path(__file__).resolve().parent
# Every adapter, by the name of its directory. The first is the default: the one for a model, a payload, a transcript
# or a process no other adapter claims. One whose calls carry no other session's variables goes last: another's beside its
# own are then of a session started from one of its calls, which is the inner one.
NAMES = ("claude", "agy", "pi")
# By which an adapter claims a payload, a transcript or a home: every adapter but the default defines them.
CLAIMS = ("owns", "owns_line", "owns_status", "owns_transcript", "is_home")


def running(model: str) -> SimpleNamespace:
    """The adapter `model` runs on: the one it names, as `agy/claude-opus-5-5` does, else the one that claims it."""
    named, own = split(model)
    return ADAPTERS[named] if named else next((adapter for adapter in ADAPTERS.values() if any(fnmatch(own, p) for p in adapter.MODELS)), ADAPTERS[NAMES[0]])


def own_name(model: str) -> str:
    """`model` as its base harness is given it."""
    return split(model)[1]


def split(model: str) -> tuple[str, str]:
    """The base harness a model's name opens with, empty where it opens with none, and the rest of the name."""
    named, slash, own = model.partition("/")
    return (named, own) if slash and named in ADAPTERS else ("", model)


def for_model(model: str) -> str:
    """The base harness `model` runs on."""
    return running(model).name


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


def defined(modules: list[ModuleType]) -> dict[str, object]:
    """What the modules hold, by name."""
    return {name: value for module in modules for name, value in vars(module).items() if not name.startswith("_")}


def adapter_of(name: str) -> SimpleNamespace:
    """The adapter in the directory `name`, its modules as one."""
    implements = tuple(op for op in OPERATIONS if (HERE / name / f"{name}_{op}.py").is_file())
    modules = [importlib.import_module(module) for module in (name, *(f"{name}_{op}" for op in implements))]
    holds = tuple(word for module in modules for word in getattr(module, "HOLDS", ()))
    return SimpleNamespace(**defined(modules) | {"name": name, "IMPLEMENTS": implements, "HOLDS": holds})


# Imported last: each operation builds on what is defined above, and each adapter on the operations.
operations = {path.stem.removeprefix("operation_"): importlib.import_module(path.stem) for path in sorted(HERE.glob("operation_*.py"))}
globals().update(defined(list(operations.values())))
OPERATIONS = {name: (module.__doc__, module.ADAPTER_DEFINES) for name, module in operations.items()}
sys.path[:0] = [str(HERE / name) for name in NAMES]
ADAPTERS = {name: adapter_of(name) for name in NAMES}
