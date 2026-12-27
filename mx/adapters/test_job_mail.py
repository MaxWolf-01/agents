"""Fast tests for `job_mail.py` CLI, `operation_send.py` delivery/wake, and `session-message` subcommands.

Run: make test TESTS=mx/adapters/test_job_mail.py
"""

import json
import os
import runpy
import sys
from pathlib import Path

import pytest

import base_harness
import job_mail
import mailbox
import operation_send
from base_harness import NO_WAY, SENT

SESSION = "y6m6w6kymk7k779w"
CTX1 = "ctx-1"
CTX2 = "ctx-2"
DEAD_PID = 2**22 + 1


def make_job(jobs: Path, name: str, *, status: str = "", job_id: str = "jid-1", session: str = SESSION) -> Path:
    d = jobs / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "meta").write_text(
        f"pid={DEAD_PID}\nborn=boot-old 10\nid={job_id}\nstarted={mailbox.iso(1_800_000_000.0)}\n"
        f"cwd={d}\nawake=0\ntty=0\nuntil_stopped=0\nonly_failure=0\nsession={session}\n"
        f"agent={json.dumps({'base': 'claude', 'pid': DEAD_PID, 'started': '1', 'session': CTX1, 'pane': ''})}\n"
        "unknown=\norigin=\ncall=0\nas=\ncmd=echo hi\n"
    )
    if status:
        (d / "status").write_text(status)
    return d


def make_record(session_id: str, *contexts: str, harness: str = "claude", pid: int = 0) -> dict:
    held = {"pid": pid, "began": base_harness.began(pid), "pane": "%7", "context": contexts[-1], "last": 10.0} if pid else None
    rec = {
        "id": session_id, "code": session_id[:4], "names": [],
        "contexts": [{"id": c, "harness": harness, "since": 10.0, "why": "new"} for c in contexts],
        "origin": None, "held": held, "machine": {"host": base_harness.host(), "moves": 0},
        "cwd": "/tmp", "runs_on": {"model": "", "effort": ""}, "context": None,
    }
    base_harness.save(rec)
    return rec


def test_job_mail_cli_list_stop_start_again_and_formats(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    make_record(SESSION, CTX1)

    # Empty list.
    assert job_mail.main([]) == 0
    assert capsys.readouterr().out.strip() == "no mail waiting"

    # Stop deliveries, create ended job, inspect plain + JSON + TTY color output.
    assert job_mail.main(["stop"]) == 0
    assert "deliveries stopped" in capsys.readouterr().out
    make_job(jobs, "build", status=f"exit=0 ended={mailbox.iso(1_800_000_005.0)} secs=5\n")

    assert job_mail.main(["--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["stopped"] is True and data["waiting"][0]["job"] == "build"

    assert job_mail.main(["--plain"]) == 0
    out = capsys.readouterr().out
    assert "deliveries stopped since" in out and "build\ty6m6\tjob\t" in out

    # Styled TTY output branch.
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert job_mail.main([]) == 0
    styled = capsys.readouterr().out
    assert job_mail.ACCENT in styled and job_mail.WARN in styled

    # `again` while stopped queues without waking.
    assert job_mail.main(["again", "build"]) == 0
    assert "queued build" in capsys.readouterr().out

    # `start` resumes deliveries, sweeps and wakes idle sessions.
    woken: list[str] = []
    monkeypatch.setattr(base_harness, "wake_session", lambda sid, a, t, mid="": (woken.append(sid) or True, "ok"))
    (mailbox.mail_root() / "stray").write_text("x")
    assert job_mail.main(["start"]) == 0
    assert "deliveries started (0 swept, 1 woken)" in capsys.readouterr().out
    assert woken == [SESSION]

    # `again` while started wakes and prints sent; unknown job exits 1.
    assert job_mail.main(["again", "build"]) == 0
    assert "sent build" in capsys.readouterr().out
    assert job_mail.main(["again", "missing"]) == 1
    assert "no job 'missing'" in capsys.readouterr().err

    # Stop with nothing waiting shows banner only.
    mailbox.remove_message(SESSION, mailbox.list_messages([mailbox.mail_dir(SESSION)])[0][1]["id"])
    job_mail.main(["stop"])
    capsys.readouterr()
    job_mail.main(["--plain"])
    assert capsys.readouterr().out.strip().startswith("deliveries stopped since")

    # wake_waiting_mailboxes when mail_root missing and when non-waking mail exists.
    import shutil
    shutil.rmtree(mailbox.mail_root(), ignore_errors=True)
    assert job_mail.wake_waiting_mailboxes() == 0
    mailbox.deposit(SESSION, {"id": "quiet", "about": "", "from": "p", "subject": "s", "body": "b", "at": 1.0, "wake": False})
    assert job_mail.wake_waiting_mailboxes() == 0
    # wake_fn helper exercises base_harness.wake_session.
    job_mail.wake_fn(SESSION, None, {"body": "hi", "id": "m1"})
    # wake_waiting_mailboxes when wake returns False.
    monkeypatch.setattr(base_harness, "wake_session", lambda sid, a, t, mid="": (False, "closed"))
    mailbox.deposit(SESSION, {"id": "loud", "about": "", "from": "p", "subject": "s", "body": "b", "at": 2.0, "wake": True})
    assert job_mail.wake_waiting_mailboxes() == 0


def test_operation_send_deliver_dekker_stopped_and_wake_via_record(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "jobs"
    d = make_job(jobs, "build", status=f"exit=0 ended={mailbox.iso(1_800_000_005.0)} secs=5\n")
    addr = json.dumps({"base": "claude", "pid": DEAD_PID, "started": "1", "session": CTX1, "pane": ""})

    # Empty session rejected.
    assert operation_send.deliver("hi", json.dumps({"base": "claude", "session": ""}))[0] == NO_WAY

    # Already told -> skips deposit.
    (d / "told").write_text("told\n")
    assert operation_send.deliver("hi", addr, msg_id="jid-1", job_dir=d) == (SENT, "already shown")
    (d / "told").unlink()

    # Stopped deliveries hold end in job dir (no mailed, no mailbox).
    mailbox.stop_deliveries()
    assert operation_send.deliver("hi", addr, msg_id="jid-1", job_dir=d) == (SENT, "deliveries stopped; end kept in job directory")
    assert not (d / "mailed").exists()
    mailbox.start_deliveries()

    # Dekker guard: `told` appears during deposit -> removed, no `mailed`.
    orig_deposit = mailbox.deposit
    def racing(sid: str, m: dict) -> Path:
        p = orig_deposit(sid, m)
        (d / "told").write_text("told\n")
        return p
    monkeypatch.setattr(mailbox, "deposit", racing)
    assert operation_send.deliver("hi", addr, msg_id="jid-1", job_dir=d) == (SENT, "already shown")
    assert not (d / "mailed").exists() and not mailbox.mail_dir(CTX1).exists()
    monkeypatch.setattr(mailbox, "deposit", orig_deposit)
    (d / "told").unlink()

    # Reminder with job_dir deposits without writing `mailed`, and wake=False skips waking.
    assert operation_send.deliver("still running", addr, msg_id="jid-1:remind:300", about="job:build", job_dir=d, wake=False)[0] == SENT
    assert not (d / "mailed").exists()

    # Normal delivery with job_dir writes `mailed` and wakes via session record across handoff to pi!
    make_record(SESSION, CTX1, CTX2, harness="pi", pid=os.getpid())
    assert operation_send.deliver("hi", addr, msg_id="jid-1", about="job:build", job_dir=d) == (SENT, f"the mailbox of session {SESSION}")
    assert (d / "mailed").exists()
    assert operation_send.wake_session(SESSION, {"base": "pi", "pid": os.getpid()}, "hi", "jid-1")[0] is True
    assert operation_send.wake_session("unknown-session", None, "hi") == (False, "session is closed")
    assert operation_send.wake_session("unknown-session", {"base": "unknown"}, "hi") == (False, "session is closed")
    # Record whose held harness is unknown falls back cleanly.
    make_record("f4f4f4f4f4f4f4f4", "ctx-weird", harness="unknown", pid=os.getpid())
    assert operation_send.wake_session("f4f4f4f4f4f4f4f4", None, "hi") == (False, "session is closed")

    # Entry points of job_mail.py and session-message in-process.
    monkeypatch.setattr(sys, "argv", ["job_mail.py"])
    with pytest.raises(SystemExit) as exited:
        runpy.run_path(str(Path(__file__).with_name("job_mail.py")), run_name="__main__")
    assert exited.value.code == 0
    monkeypatch.setattr(sys, "argv", ["session-message", "address"])
    with pytest.raises(SystemExit) as exited2:
        runpy.run_path(str(Path(__file__).with_name("session-message")), run_name="__main__")
    assert exited2.value.code == 0


def test_is_at_matches_same_lasting_session_across_clear_and_handoff(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_record(SESSION, CTX1, CTX2)
    mine = json.dumps({"base": "agy", "pid": 99, "started": "200", "session": CTX2})
    theirs = json.dumps({"base": "claude", "pid": 11, "started": "100", "session": CTX1})
    monkeypatch.setattr(operation_send, "address", lambda: mine)
    assert base_harness.is_at(theirs) is True


def test_session_message_script_shown_and_sweep(own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    mod = runpy.run_path(str(Path(__file__).with_name("session-message")))
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    d = make_job(jobs, "build", status=f"exit=0 ended={mailbox.iso(1_800_000_005.0)} secs=5\n")
    addr = json.dumps({"base": "claude", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": CTX1, "pane": ""})
    mailbox.deposit(CTX1, {"id": "jid-1", "about": "job:build", "from": "job build", "subject": "s", "body": "b", "at": 1.0, "wake": True})

    # `shown` returns 1 when not same session, 1 when meta missing, 0 when same session (writes `told` and removes mail).
    monkeypatch.setattr(base_harness, "is_at", lambda to: False)
    assert mod["mark_shown"](d, addr, "jid-1", False) == 1
    monkeypatch.setattr(base_harness, "is_at", lambda to: True)
    assert mod["mark_shown"](tmp_path / "missing", addr, "jid-1", False) == 1
    monkeypatch.setattr(sys, "argv", ["session-message", "shown", str(d), "--to", addr, "--id", "jid-1"])
    with pytest.raises(SystemExit) as exited3:
        runpy.run_path(str(Path(__file__).with_name("session-message")), run_name="__main__")
    assert exited3.value.code == 0
    assert (d / "told").exists() and not mailbox.mail_dir(CTX1).exists()

    # `sweep` delivers unmailed jobs.
    make_job(jobs, "lint", status=f"exit=1 ended={mailbox.iso(1_800_000_005.0)} secs=5\n", job_id="jid-lint")
    monkeypatch.setattr(base_harness, "wake_session", lambda *a: (False, "closed"))
    assert mod["run_sweep"]() == 0
    assert "swept 1" in capsys.readouterr().out
