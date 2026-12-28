"""A script run on a fork ends and speaks as the same script started by its path: `subprocess.run` is the oracle."""

import os
import subprocess
from pathlib import Path

import pytest

import forked

SCRIPT = """#!/usr/bin/env python3
import dataclasses, os, subprocess, sys, tempfile

@dataclasses.dataclass
class Named:
    at: "str"

if __name__ == "__main__":
    print(Named(os.getcwd()), sys.argv, os.environ.get("LAMP"), "HOME" in os.environ, tempfile.gettempdir(), sys.stdin.read())
    print("aside", file=sys.stderr)
    subprocess.run(["echo", "a child"])
    ENDS = {"runs off its end": lambda: None, "a status": lambda: sys.exit(3), "a sentence": lambda: sys.exit("no lamp"),
            "an error": lambda: 1 / 0, "a signal": lambda: os.kill(os.getpid(), 9)}
    sys.stdout.flush()
    ENDS[sys.argv[1]]()
"""


@pytest.mark.starts_process
@pytest.mark.parametrize("end", ["runs off its end", "a status", "a sentence", "an error", "a signal"])
def test_a_script_on_a_fork_says_and_exits_as_one_started_by_its_path(tmp_path: Path, end: str) -> None:
    script = tmp_path / "lamp.py"
    script.write_text(SCRIPT)
    script.chmod(0o755)
    env = {"PATH": os.environ["PATH"], "LAMP": "warm", "TMPDIR": str(tmp_path)}

    ran = forked.run([script, end], cwd=tmp_path, env=env, input="lit\n")
    started = subprocess.run([str(script), end], cwd=tmp_path, env=env, input="lit\n", capture_output=True, text=True)

    assert (ran.returncode, ran.stdout) == (started.returncode, started.stdout)
    # A traceback carries the frame of whoever ran the script above the script's own.
    assert ran.stderr.splitlines()[:1] + ran.stderr.splitlines()[-1:] == started.stderr.splitlines()[:1] + started.stderr.splitlines()[-1:]

    if started.returncode:
        with pytest.raises(subprocess.CalledProcessError) as failed:
            forked.run([script, end], cwd=tmp_path, env=env, check=True)
        assert failed.value.returncode == started.returncode


@pytest.mark.starts_process
def test_a_script_past_its_timeout_is_killed(tmp_path: Path) -> None:
    script = tmp_path / "lamp.py"
    script.write_text("import time\ntime.sleep(600)\n")
    with pytest.raises(subprocess.TimeoutExpired):
        forked.run([script], timeout=0.2)
