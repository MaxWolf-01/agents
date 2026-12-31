"""`sessions start` on another machine, over an ssh that runs what it is given here, in a home of that machine's own.

Run: make test-full-path TESTS=mx/adapters/test_start_session_full_path.py
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_command_there_is_found_in_a_login_that_lacks_it_and_its_refusal_reaches_the_one_here(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (own_home / ".local/bin").mkdir(parents=True)
    (own_home / ".local/bin/job").symlink_to(ROOT / "mx/bin/job")
    (own_home / ".profile").write_text("echo a word of the login shell\n")
    (ssh := own_home / "ssh-bin/ssh").parent.mkdir()
    ssh.write_text('#!/bin/sh\nfor line; do :; done\necho dialled >>"$HOME/dialled"\necho a word of the login\nexec sh -c "$line"\n')
    ssh.chmod(0o755)
    here = os.uname().nodename
    (listed := own_home / "machines.json").write_text(json.dumps([{"name": "away", "ssh": "max@away", "sessions": True}, {"name": here, "sessions": True}]))
    monkeypatch.setenv("MACHINES_FILE", str(listed))
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("PATH", f"{ssh.parent}:{os.environ['PATH']}")
    done = subprocess.run([ROOT / "mx/bin/sessions", "start", "--name", "board", "--dir", "/srv/no ledger", "--kind", "code"], input="draw 'the' board", capture_output=True,
                          text=True, timeout=120, check=False)
    assert (done.returncode, done.stdout, done.stderr) == (3, "", f"nothing started: /srv/no ledger is no directory on {here}\nTo start it on {here} instead, add --host {here}\n")
    assert (own_home / "dialled").read_text() == "dialled\n", "it starts where it was sent, whatever that machine is called in the list"
