"""What the Python test files under tests/ share: bin_module() and checked() for each of them, the rest for the `.test`
scripts, which put this directory on sys.path themselves.

In a script, examples are checked with check() and settles(), properties registered with prop() and run by run_properties(),
and finish() ends the file. What the runner makes of the exit code and the skip lines: conftest.py.
"""

import argparse
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import NoReturn

SKIPPED = 77

OUT = sys.stdout
"""Captured at import, so a file that swallows what the code under test prints still reports here."""

failures = 0


def check(what: str, expected, actual) -> None:
    if expected == actual:
        passed(what)
    else:
        fail(what, f"expected: {expected!r}\nactual:   {actual!r}")


def settles(what: str, expected, read: Callable[[], object], within: float = 30) -> None:
    """check() on what read() returns once it equals expected, or at the deadline: for a page or a process that
    gets there a moment after the action that moves it."""
    deadline = time.monotonic() + within
    while (actual := read()) != expected and time.monotonic() < deadline:
        time.sleep(0.05)
    check(what, expected, actual)


def until(read: Callable[[], object], what: str, within: float = 30):
    """What read() returns once it is truthy; a scenario that never gets there stops, saying what it waited for."""
    deadline = time.monotonic() + within
    while not (got := read()):
        if time.monotonic() > deadline:
            raise RuntimeError(f"gave up waiting for {what}")
        time.sleep(0.05)
    return got


def passed(what: str) -> None:
    print(f"ok   {what}", file=OUT)


def fail(what: str, why: str = "") -> None:
    global failures
    failures += 1
    print(f"FAIL {what}", file=OUT)
    if why:
        print("".join(f"       {line}\n" for line in why.splitlines()), end="", file=OUT)


def skip(why: str) -> NoReturn:
    """Before any check runs: a skip after a failure would hide it."""
    print(f"skip: {why}", file=OUT)
    sys.exit(SKIPPED)


def needs(*tools: str) -> None:
    """Skips the file unless every tool named is on PATH."""
    for tool in tools:
        if not shutil.which(tool):
            skip(f"{tool} is not on PATH")


def skipped(what: str, why: str) -> None:
    """One case this host cannot check, while the rest of the file runs."""
    print(f"skip {what}: {why}", file=OUT)


def finish() -> NoReturn:
    print(file=OUT)
    if failures:
        print(f"{failures} check(s) failed", file=OUT)
        sys.exit(1)
    print("all checks passed", file=OUT)
    sys.exit(0)


# --- scenarios: what a `.test` file checks apart, each run on its own by its name (conftest.py)

SCENARIOS: dict[str, Callable[..., None]] = {}


def scenario(fn: Callable[..., None]) -> Callable[..., None]:
    SCENARIOS[fn.__name__.replace("_", "-")] = fn
    return fn


def named(argv: list[str], doc: str) -> list[str]:
    """The scenarios a command line names, or every one."""
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenarios", nargs="*", metavar="scenario", help=f"every one when none is named: {', '.join(SCENARIOS)}")
    names = parser.parse_args(argv).scenarios
    if unknown := set(names) - set(SCENARIOS):
        parser.error(f"no scenario {', '.join(sorted(unknown))}")
    return names or list(SCENARIOS)


def run_scenario(name: str, *given) -> None:
    """The scenario on what it is given; one that stops fails, and the next one runs."""
    print(f"\n== {name}", file=OUT, flush=True)
    try:
        SCENARIOS[name](*given)
    except Exception:
        fail(f"{name} stopped:", traceback.format_exc())


# --- what the code under test is reached through

BIN = Path(__file__).resolve().parents[1] / "mx" / "bin"
ROOT_BIN = Path(__file__).resolve().parents[1] / "bin"


def bin_module(name: str, module: str = "", where: Path = BIN):
    """<where>/<name> loaded as a module, registered as `module` (its name with _ for -) in sys.modules, where
    dataclasses resolve their annotations. The directory is on $PATH, so the load leaves no __pycache__ there."""
    module = module or name.replace("-", "_")
    loader = SourceFileLoader(module, str(where / name))
    loaded = sys.modules[module] = importlib.util.module_from_spec(importlib.util.spec_from_loader(module, loader))
    writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        loader.exec_module(loaded)
    finally:
        sys.dont_write_bytecode = writes
    return loaded


def uv_homes() -> dict[str, str]:
    """uv's cache and Python installs where they are now, for an environment that moves $XDG_DATA_HOME or $HOME:
    without them, uv run downloads a Python into the scratch home before every script starts, or, offline, finds none
    where uv is told to use only the Pythons it installed."""
    return {k: subprocess.run(["uv", *a], capture_output=True, text=True, check=True).stdout.strip()
            for k, a in (("UV_CACHE_DIR", ("cache", "dir")), ("UV_PYTHON_INSTALL_DIR", ("python", "dir")))}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def chromium(playwright, **launch):
    """A headless Chromium launched through Playwright: $CHROMIUM, else `chromium` on PATH, else Playwright's own.
    Raises Skip when there is none of them."""
    from playwright.sync_api import Error

    exe = os.environ.get("CHROMIUM") or shutil.which("chromium")
    try:
        return playwright.chromium.launch(executable_path=exe, **launch)
    except Error as e:
        if exe or "Executable doesn't exist" not in str(e):
            raise
        raise Skip("no Chromium: `playwright install chromium-headless-shell` fetches Playwright's, $CHROMIUM names one, or one is on PATH") from None


def nix(*args: str) -> str:
    """What nix prints, from what this host already holds; only where that fails, with the network."""
    held = subprocess.run(["nix", "--offline", *args, "--max-jobs", "0"], capture_output=True, text=True)
    return (held if held.returncode == 0 else subprocess.run(["nix", *args], stdout=subprocess.PIPE, text=True, check=True)).stdout.strip()


def under_nix_browsers(*packages: str) -> None:
    """Runs the script anew, on its own command line, with the browsers nixpkgs builds for Playwright, the Playwright of the same
    version and `packages`, unless $PLAYWRIGHT_BROWSERS_PATH names browsers already."""
    if "PLAYWRIGHT_BROWSERS_PATH" in os.environ:
        return
    needs("nix")
    browsers, version = nix("build", "--no-link", "--print-out-paths", "nixpkgs#playwright-driver.browsers"), \
        nix("eval", "--raw", "nixpkgs#playwright-driver.version")
    python = ["uv", "run", "--quiet", "--no-project", *(arg for one in (f"playwright=={version}", *packages) for arg in ("--with", one)), "python"]
    if subprocess.run([*python, "-c", ""], env={**os.environ, "UV_OFFLINE": "1"}, capture_output=True).returncode:
        subprocess.run([*python, "-c", ""], env={**os.environ, "UV_OFFLINE": "0"}, check=True)
    os.execvpe("uv", [*python, *sys.argv], {**os.environ, "PLAYWRIGHT_BROWSERS_PATH": browsers})


# --- properties


class Counterexample(AssertionError):
    """A property that does not hold, its message saying why; reported without a traceback."""


def expect(holds: bool, what: str) -> None:
    if not holds:
        raise Counterexample(what)


class Skip(Exception):
    """A property this host cannot check; the others still run."""


@dataclass(frozen=True)
class Property:
    says: str
    check: Callable[..., None]


PROPERTIES: list[Property] = []


def prop(says: str):
    def register(check):
        PROPERTIES.append(Property(says, check))
        return check

    return register


def run_properties(run: Callable[[Callable[..., None]], None] = lambda check: check(), only: Iterable[str] = ()) -> None:
    """Every registered property whose statement holds one of the only words (all of them when there are none),
    each handed to run, which calls it with what it takes and raises what it adds."""
    only = list(only)
    for p in PROPERTIES:
        if only and not any(word in p.says for word in only):
            continue
        try:
            run(p.check)
        except Skip as e:
            skipped(p.says, str(e))
        except Counterexample as e:
            fail(p.says, str(e))
        except Exception:
            fail(p.says, traceback.format_exc())
        else:
            passed(p.says)


def checked(examples: int):
    """Hypothesis settings for a property: examples cases, no deadline, and the failing ones kept beside this file
    for the next run to try first."""
    from hypothesis import HealthCheck, settings
    from hypothesis.database import DirectoryBasedExampleDatabase

    return settings(
        max_examples=examples,
        deadline=None,
        report_multiple_bugs=False,
        database=DirectoryBasedExampleDatabase(Path(__file__).resolve().parent / ".hypothesis"),
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    )
