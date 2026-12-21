"""`model-runs`' way to the adapters: start an unattended run, or read what one printed.

Usage: unattended.py start <scratch> <site> --<need>[=<value>]...
       unattended.py read <model> <output>
       unattended.py bare

start   becomes the process that runs the model, held to the needs (`model-runs --help` lists them); <scratch>/started
        is there once nothing is left to refuse. A refusal says why on stderr: 127 for a base harness that is not on
        PATH, else 1.
read    rewrites <output> as the events `model-runs` reads and prints {"exit", "says", "logged"} (base_harness.Reading).
bare    prints, one per line, the flags that make a command line of the default base harness bare.

Only the standard library, on the python3 of whatever host a run starts on.
"""

import dataclasses
import json
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path

import base_harness


def start(scratch: str, site: str, *needs: str) -> None:
    asked = ((name.removeprefix("--"), value) for name, _, value in (need.partition("=") for need in needs))
    try:
        launch = base_harness.launch(base_harness.Ask(tuple(asked), site, Path(scratch)))
    except base_harness.Refused as why:
        sys.exit(f"model-runs: {why}")
    program = shutil.which(launch.argv[0])
    if not program:
        print(f"model-runs: {launch.argv[0]} is not on PATH, so no run was started", file=sys.stderr)
        sys.exit(127)
    program = os.path.abspath(program)
    (Path(scratch) / "started").touch()
    if launch.message:
        stdin = tempfile.TemporaryFile()
        stdin.write(launch.message(sys.stdin.buffer.read().decode(errors="replace")).encode())
        stdin.seek(0)
        os.dup2(stdin.fileno(), 0)
    env = {**os.environ, **launch.env}
    if launch.cwd:
        os.chdir(launch.cwd)
        env["PWD"] = str(launch.cwd)
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):  # by python as it starts, and an exec hands that on
        signal.signal(ignored, signal.SIG_DFL)
    os.execve(program, launch.argv, {name: value for name, value in env.items() if value is not None})


def read(model: str, output: str) -> None:
    try:
        print(json.dumps(dataclasses.asdict(base_harness.read_run(model, Path(output)))))
    except (AttributeError, KeyError, TypeError) as e:
        sys.exit(f"model-runs: the run's output has a shape its adapter does not read ({e!r})")


def bare() -> None:
    print("\n".join(base_harness.bare_flags()))


if __name__ == "__main__":
    command, *given = sys.argv[1:] or ["--help"]
    commands = {"start": start, "read": read, "bare": bare}
    commands[command](*given) if command in commands else print(__doc__)
