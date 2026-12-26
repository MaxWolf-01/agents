"""What each adapter's install shares: where this repo is on every machine, and how a file is put in place."""

import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from base_harness import state


class Failed(Exception):
    """An install that stopped, and what to do about it."""


def repo() -> Path:
    """The agents repo's checkout, where the includes of the instructions name it."""
    at = Path.home() / "repos/github/MaxWolf-01/agents"
    if not at.is_dir():
        raise Failed(f"{at} is missing: git clone https://github.com/MaxWolf-01/agents.git {at}")
    return at


def tilde(path: Path) -> str:
    """The path as a base harness expands it."""
    return f"~/{path.relative_to(Path.home())}" if path.is_relative_to(Path.home()) else str(path)


def there(files: tuple[Path, ...], is_kind: Callable[[Path], bool] = Path.is_file) -> list[Path]:
    """The paths a user gave, made absolute. One that is not there stops the install before it changes anything."""
    paths = [path.expanduser().absolute() for path in files]
    if missing := [path for path in paths if not is_kind(path)]:
        raise Failed(f"{', '.join(map(tilde, missing))}: not there")
    return paths


def with_lines(text: str, wanted: list[str]) -> str:
    """The text with each line it lacks added at its end."""
    lines = text.splitlines()
    return "".join(f"{line}\n" for line in [*lines, *(line for line in wanted if line not in lines)])


def link(at: Path, to: Path) -> None:
    """Make `at` a link to `to`. A file or directory of the user's own there is moved out of the base harness's reach."""
    import tempfile  # here, since the live hook never needs it
    if at.is_symlink() and at.readlink() == to:
        return
    if at.exists() and not at.is_symlink():
        set_aside(at)
    at.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=at.parent, prefix=".mx-") as beside:
        (new := Path(beside) / at.name).symlink_to(to)
        new.replace(at)
    say(f"{tilde(at)} -> {tilde(to)}")


def set_aside(at: Path) -> None:
    import shutil  # here, since the live hook never needs it
    kept = state() / "replaced" / datetime.now().strftime("%Y%m%d-%H%M%S-%f") / at.name
    kept.parent.mkdir(parents=True)
    shutil.move(at, kept)
    say(f"{tilde(at)} was not a link: kept as {tilde(kept)}")


def write(at: Path, text: str) -> None:
    """Replace the file whole, with the permissions it had, where its text differs."""
    import tempfile  # here, since the live hook never needs it
    if at.is_file() and not at.is_symlink() and at.read_text() == text:
        return
    at.parent.mkdir(parents=True, exist_ok=True)
    mode = at.stat().st_mode & 0o777 if at.is_file() else 0o600
    with tempfile.TemporaryDirectory(dir=at.parent, prefix=".mx-") as beside:
        (new := Path(beside) / at.name).write_text(text)
        new.chmod(mode)
        new.replace(at)
    say(f"{tilde(at)} written")


def run(*command: str | Path, env: dict[str, str] | None = None, read: bool = False) -> str:
    """Run a command, what it prints going to stderr, or returned with `read`."""
    try:
        done = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if read else sys.stderr, text=True)
    except FileNotFoundError:
        raise Failed(f"{command[0]} is not on PATH") from None
    if done.returncode:
        raise Failed(f"`{' '.join(map(str, command))}` exited {done.returncode}")
    return done.stdout or ""


def say(line: str) -> None:
    print(line, file=sys.stderr)
