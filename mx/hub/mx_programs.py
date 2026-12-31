"""The code the hub runs of the mx it ships with: the adapters and diffview's module, each hub's a set of its own, as they were
on disk when it was made, and the skills' modules, which the hubs of a process share."""

import importlib
import importlib.machinery
import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BIN = Path(__file__).resolve().parent.parent / "bin"
ADAPTERS = BIN.parent / "adapters"
SKILLS = (BIN.parent / "skills").resolve()


@dataclass(frozen=True)
class Programs:
    front_end: Any
    """mx's interface to the base harnesses."""
    page_reader: Any
    """The session page's reader, by whose rules the rail counts a question open as the page shows it."""
    handoff_hooks: Any
    """The handoff hooks, whose code finds the handoff a /clear picks up."""
    house_css: Any
    unfinished: Any
    """mx's work that a crash must not lose."""
    employers: Any
    """What is of an employer's, which the queue leaves out of what the trackers hold."""
    report_page: Any
    """The reader of a retro's report."""
    leading: Any
    """Which machine leads."""
    diffview: Any
    """diffview's own module, so a page served here saves through the same code; None where there is none beside the hub."""
    code: tuple[Path, ...]
    """The files they were read from."""


def load_programs() -> Programs | None:
    """None where the adapters do not load, said on stderr."""
    front_end, adapters = load_adapters()
    if front_end is None:
        return None
    house_css, = from_skills("show/house_css")
    page_reader, handoff_hooks = from_skills("session-page/session_page", "handoff/checkpoint")
    employers, report_page, leading = from_skills("handoff/employers", "retro/report_page", "dispatch/leading")
    return Programs(front_end, page_reader, handoff_hooks, house_css, load_unfinished(), employers, report_page, leading, load_diffview(), (BIN / "diffview", BIN.parent / "unfinished/unfinished.py", *adapters, *skill_code()))


def load_adapters() -> tuple[Any, tuple[Path, ...]]:
    """mx's interface to the base harnesses (its `front_end.py`), a set of modules of this hub's own, and their files.
    The skills' modules import a set of their own.
    None where they do not load, said on stderr."""
    code = adapter_code(ADAPTERS)
    sys.dont_write_bytecode = True  # its cache would land in mx's directory
    forget_modules(code)
    sys.path.insert(0, str(ADAPTERS))
    try:
        front_end = importlib.import_module("front_end")
        front_end.looks.heard, front_end.base_harness.statuses  # what every hub is made with: adapters that lack it do not load
        return front_end, code
    except Exception as e:
        print(f"mx's adapters in {ADAPTERS} do not load: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return None, ()
    finally:
        forget_modules(code)
        sys.path[:] = [p for p in sys.path if not Path(p).is_relative_to(ADAPTERS)]


def adapter_code(directory: Path) -> tuple[Path, ...]:
    return tuple(sorted(p for p in directory.rglob("*.py") if not p.name.startswith("test_")))


def forget_modules(files) -> None:
    for name in (p.stem for p in files):
        sys.modules.pop(name, None)


def from_skills(*names: str) -> tuple[Any, ...]:
    """These modules, each given as `<skill>/<module>`."""
    path = sys.path[:]
    sys.path[:0] = [str((SKILLS / name).parent) for name in names]
    try:
        return tuple(importlib.import_module(Path(name).name) for name in names)
    finally:
        sys.path[:] = path


def load_unfinished() -> Any:
    sys.path.insert(0, str(BIN.parent / "unfinished"))
    try:
        return importlib.import_module("unfinished")
    finally:
        sys.path.pop(0)


def skill_code() -> tuple[Path, ...]:
    """The skills' files this process has loaded: most of a skill's directory is no part of the hub."""
    return loaded_from(SKILLS)


def loaded_from(directory: Path) -> tuple[Path, ...]:
    """The files under a directory that this process has loaded modules from."""
    loaded = {m.__file__ for m in list(sys.modules.values()) if getattr(m, "__file__", None)}
    return tuple(sorted(Path(p) for p in loaded if p.startswith(f"{directory}{os.sep}")))


def load_diffview() -> Any:
    return load_command("diffview") if (BIN / "diffview").is_file() else None


def load_command(name: str) -> Any:
    """A command of mx's bin/ as a module, read anew."""
    loader = importlib.machinery.SourceFileLoader(name, str(BIN / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.dont_write_bytecode = True  # its cache would land in bin/, which is on PATH
    loader.exec_module(module)
    return module
