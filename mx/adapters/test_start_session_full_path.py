"""`sessions start` on another machine, over an ssh that runs what it is given here, in a home of that machine's own.

Run: make test-full-path TESTS=mx/adapters/test_start_session_full_path.py
"""

import json
import os
import signal
import subprocess
import time
from functools import partial
from pathlib import Path

import pytest

import base_harness
import operation_send
import other_machines
import start_session

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_start_hears_at_once_of_a_session_that_ends_before_its_first_prompt(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    process, select = subprocess.Popen(["sleep", "600"]), operation_send.select.select

    def ends(*args: object) -> tuple:
        process.kill()
        process.wait()
        return select(*args)
    monkeypatch.setattr(operation_send.select, "select", ends)
    began = time.monotonic()
    assert base_harness.first_prompted(process.pid, 300) is None
    assert time.monotonic() - began < 150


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


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_start_there_gets_the_message_whole_and_its_answer_comes_back_without_the_logins_words(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (mx := own_home / "mx-bin").mkdir()
    (own_home / ".local/bin").mkdir(parents=True)
    (own_home / ".local/bin/job").symlink_to(mx / "job")
    (own_home / ".profile").write_text("echo a word of the login shell\necho another >&2\n")
    (ssh := own_home / "ssh").write_text('#!/bin/sh\nfor line; do :; done\nsleep 600 >&2 &\necho $! >"$HOME/proxy"\nexec sh -c "$line"\n')
    (mx / "job").write_text("#!/bin/sh\n")
    (mx / "sessions").write_text('#!/bin/sh\ncat >"$HOME/heard"\necho "Started $*"\n')
    for script in (ssh, mx / "job", mx / "sessions"):
        script.chmod(0o755)
    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("PATH", f"{own_home}/.local/bin:{os.environ['PATH']}")
    monkeypatch.setattr(other_machines, "SSH", [str(ssh)])
    try:
        assert start_session.start_on("away", "max@away", ["--dir=/srv/no ledger"], "draw 'the' board\n") == "Started start --dir=/srv/no ledger"
    finally:
        os.kill(int((own_home / "proxy").read_text()), signal.SIGKILL)  # which outlives ssh, as a proxy it started can
    assert (own_home / "heard").read_text() == "draw 'the' board\n"


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_session_no_copy_holds_is_found_on_the_machine_that_has_it_and_one_that_hangs_is_not_waited_for(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    away = own_home / "away/max"
    (away / ".local/bin").mkdir(parents=True)
    (away / ".local/bin/job").symlink_to(ROOT / "mx/bin/job")
    (away / ".profile").write_text("echo a word of the login shell\n")
    (kept := away / base_harness.IN_A_HOME).mkdir(parents=True)
    id, host = "k7m4xfrtwy246792", os.uname().nodename
    (kept / f"{id}.json").write_text(json.dumps({"id": id, "code": "k7m4", "names": ["board"], "contexts": [{"id": "c-1", "harness": "agy", "since": 1.0, "why": "new"}],
                                                "machine": {"host": host, "moves": 0}}))
    (ssh := own_home / "ssh-bin/ssh").parent.mkdir()
    ssh.write_text(f'#!/bin/sh\nfor line; do :; done\nunset XDG_STATE_HOME\nexport HOME={away}\nexec sh -c "$line"\n')
    ssh.chmod(0o755)
    (listed := own_home / "machines.json").write_text(json.dumps([{"name": "away", "ssh": "max@away", "sessions": True}]))
    for name, value in (("MACHINES_FILE", str(listed)), ("SHELL", "/bin/sh"), ("PATH", f"{ssh.parent}:{os.environ['PATH']}")):
        monkeypatch.setenv(name, value)
    done = subprocess.run([ROOT / "mx/bin/sessions", "records", "board"], capture_output=True, text=True, timeout=120, check=False)
    assert done.stderr == ""
    assert [(one["id"], one["login"]) for one in json.loads(done.stdout)["sessions"]] == [(id, f"max@{host}")]
    ssh.write_text("#!/bin/sh\nexec sleep 600\n")
    machines = json.loads(listed.read_text())
    assert other_machines.asked("board", machines, partial(other_machines.over_ssh, within=0.1)) == ([], ["away"])
