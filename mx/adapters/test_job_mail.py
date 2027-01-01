"""Fast tests for `job_mail.py` CLI, `operation_send.py` delivery/wake, and `session-message` subcommands.

Run: make test TESTS=mx/adapters/test_job_mail.py
"""

import contextlib
import io
import json
import os
import runpy
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

import base_harness
import crossing
import job_mail
import mailbox
import operation_send
from base_harness import NO_WAY, SENT
from mailbox_checks import DEAD_PID, SESSION, make_meta, make_record

CTX1 = "ctx-1"
CTX2 = "ctx-2"


def make_job(jobs: Path, name: str, *, status: str = "", job_id: str = "jid-1", session: str = SESSION) -> Path:
    make_meta(jobs / name, born="boot-old 10", job_id=job_id, started=mailbox.iso(1_800_000_000.0), session=session, cmd="echo hi",
              agent={"base": "claude", "pid": DEAD_PID, "started": "1", "session": CTX1, "pane": ""})
    if status:
        (jobs / name / "status").write_text(status)
    return jobs / name


def held_by(pid: int, context: str) -> dict:
    return {"pid": pid, "began": base_harness.began(pid), "pane": "%7", "context": context, "last": 10.0}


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

    # `start` resumes deliveries, sweeps and wakes idle sessions without blocking on busy ones (`wait=0`).
    woken: list[tuple[str, float]] = []
    monkeypatch.setattr(operation_send, "wake_session", lambda sid, a, t, mid="", wait=35.0, **_: (woken.append((sid, wait)) or True, "ok"))
    (mailbox.mail_root() / "stray").write_text("x")
    assert job_mail.main(["start"]) == 0
    assert "deliveries started (0 swept, 1 woken)" in capsys.readouterr().out
    assert woken == [(SESSION, 0)]

    # `again` while started wakes and prints sent; unknown job exits 64, as in `job`.
    assert job_mail.main(["again", "build"]) == 0
    assert "sent build" in capsys.readouterr().out
    assert job_mail.main(["again", "missing"]) == 64
    assert "no job 'missing'" in capsys.readouterr().err
    with pytest.raises(SystemExit) as refused:
        job_mail.main(["again"])
    assert refused.value.code == 64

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
    monkeypatch.setattr(operation_send, "wake_session", lambda sid, a, t, mid="", wait=35.0, **_: (False, "closed"))
    mailbox.deposit(SESSION, {"id": "loud", "about": "", "from": "p", "subject": "s", "body": "b", "at": 2.0, "wake": True})
    assert job_mail.wake_waiting_mailboxes() == 0

    # wake_waiting_mailboxes wakes for no mail from before the process.
    proc_start = mailbox.opened(os.getpid())
    make_record(SESSION, CTX1, held=held_by(os.getpid(), CTX1))
    shutil.rmtree(mailbox.mail_root(), ignore_errors=True)
    woken_late: list[str] = []
    monkeypatch.setattr(operation_send, "wake_session", lambda sid, a, t, mid="", wait=35.0, **_: (woken_late.append(mid) or True, "ok"))
    mailbox.deposit(SESSION, {"id": "pre-proc", "about": "job:pre", "from": "job p", "subject": "s", "body": "b", "at": proc_start - 10, "wake": True})
    assert job_mail.wake_waiting_mailboxes() == 0 and woken_late == []
    mailbox.deposit(SESSION, {"id": "post-proc", "about": "job:post", "from": "job p2", "subject": "s", "body": "b", "at": proc_start + 10, "wake": True})
    assert job_mail.wake_waiting_mailboxes() == 1 and woken_late == ["post-proc"]

    # `job mail start` does not skip waking a session whose only swept mail had `wake=False` (reboot cut-off).
    woken_late.clear()
    make_job(jobs, "rebooted", job_id="jid-reb", session=SESSION)
    assert job_mail.main(["start"]) == 0
    assert "deliveries started (1 swept, 1 woken)" in capsys.readouterr().out
    assert woken_late == ["post-proc"]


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

    # Race between deposit and `told`: `told` appearing during deposit removes the deposited file and skips `mailed`.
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
    assert operation_send.deliver("still running", addr, msg_id="jid-1:remind:300", about="job:jid-1", job_dir=d, wake=False)[0] == SENT
    assert not (d / "mailed").exists()

    # Normal delivery with job_dir writes `mailed` and wakes via session record across handoff to pi!
    make_record(SESSION, CTX1, CTX2, harness="pi", held=held_by(os.getpid(), CTX2))
    assert operation_send.deliver("hi", addr, msg_id="jid-1", about="job:jid-1", job_dir=d) == (SENT, f"the mailbox of session {SESSION}")
    assert (d / "mailed").exists()
    # Second deliver on same job_dir sees `mailed` and does not wake again.
    assert operation_send.deliver("hi", addr, msg_id="jid-1", about="job:jid-1", job_dir=d) == (SENT, "already mailed")
    assert operation_send.wake_session(SESSION, {"base": "pi", "pid": os.getpid()}, "hi", "jid-1")[0] is True
    assert operation_send.wake_session("unknown-session", None, "hi") == (False, "session is closed")
    assert operation_send.wake_session("unknown-session", {"base": "unknown"}, "hi") == (False, "session is closed")
    # Record whose held harness is unknown falls back cleanly.
    make_record("f4f4f4f4f4f4f4f4", "ctx-weird", harness="unknown", held=held_by(os.getpid(), "ctx-weird"))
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


def test_an_extension_leaves_a_message_and_says_which_its_session_read(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_record(SESSION, CTX1)

    def script(*args: str, given: str = "") -> None:
        monkeypatch.setattr(sys, "argv", ["session-message", *args])
        monkeypatch.setattr(sys, "stdin", io.StringIO(given))
        with pytest.raises(SystemExit) as ended:
            runpy.run_path(str(Path(__file__).with_name("session-message")), run_name="__main__")
        assert not ended.value.code
    for id in ("-m:1", "m2"):
        script("leave", CTX1, given=json.dumps({"id": id, "body": "said"}))
    script("took", "--keep", "--", "-m:1", "nobody has it")
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["m2"] and mailbox.kept_letter(SESSION, "-m:1").exists()


def test_session_message_script_shown(own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mod = runpy.run_path(str(Path(__file__).with_name("session-message")))
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    d = make_job(jobs, "build", status=f"exit=0 ended={mailbox.iso(1_800_000_005.0)} secs=5\n")
    addr = json.dumps({"base": "claude", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": CTX1, "pane": ""})
    # Deposit a reminder for this job run; `shown` must clear reminders too, not just the end id.
    mailbox.deposit(CTX1, {"id": "jid-1:remind:300", "about": "job:jid-1", "from": "job build", "subject": "Job build is still running", "body": "still running", "at": 1.0, "wake": True})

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

    # `--untold` requires `untold` on disk and clears unread reminders without writing `told`.
    d2 = make_job(jobs, "quiet", job_id="jid-2")
    mailbox.deposit(CTX1, {"id": "jid-2:remind:300", "about": "job:jid-2", "from": "job quiet", "subject": "still running", "body": "still running", "at": 2.0, "wake": True})
    assert mod["mark_shown"](d2, addr, "jid-2", False, True) == 1
    (d2 / "untold").write_text("exited 0 with --only-failure\n")
    assert mod["mark_shown"](d2, addr, "jid-2", False, True) == 0
    assert not (d2 / "told").exists() and not mailbox.mail_dir(CTX1).exists()


def test_a_job_asked_for_from_another_machine_has_the_address_it_was_given(
        own_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    asked = json.dumps({"base": "claude", "unattended": False, "session": SESSION, "machine": "max@lap", "moves": 2})
    monkeypatch.setenv("MX_ASKED_BY", asked)
    script = runpy.run_path(str(Path(__file__).with_name("session-message")))
    mine = json.dumps({"base": "claude", "session": CTX1})
    monkeypatch.setattr(base_harness, "session_id", lambda: CTX1)
    for here, says in ((mine, [CTX1, mine]), ("", [SESSION, asked])):
        monkeypatch.setattr(base_harness, "address", lambda here=here: here)
        script["address"]()
        assert capsys.readouterr().out.splitlines() == says
        assert (base_harness.gone_to(SESSION) is None) == bool(here)
    assert base_harness.gone_to(SESSION).at == "max@lap"


def test_the_ends_job_prints_of_other_machines_are_shown_to_the_session_that_reads_them(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    line = "build done on agent@pc  exit=3 ended=2026-12-29T17:04:00+01:00 secs=9\n"
    monkeypatch.setenv("MX_MACHINE", "max@lap")
    monkeypatch.setattr(base_harness, "session_id", lambda: SESSION)
    monkeypatch.setattr(sys, "argv", ["session-message", "shown-away", "--reads-stdout"])
    for address, reads, code in (("", True, 1), ("{}", False, 1), ("{}", True, 0)):
        assert crossing.marks() == []
        monkeypatch.setattr(base_harness, "address", lambda address=address: address)
        monkeypatch.setattr(base_harness, "reads", lambda _, reads=reads: reads)
        monkeypatch.setattr(sys, "stdin", io.StringIO(line))
        with pytest.raises(SystemExit) as ended:
            runpy.run_path(str(Path(__file__).with_name("session-message")), run_name="__main__")
        assert ended.value.code == code
    assert [(end["session"], end["machine"], "build" in end["jobs"]) for end in crossing.marks()] == [(SESSION, "agent@pc", True)]


def test_old_release_sends_coalesce_and_clear_on_shown(own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Jobs started by the previous release (no `--id`, `--about`, or `id=` in `meta`) coalesce reminders and clear on `shown`."""
    mod = runpy.run_path(str(Path(__file__).with_name("session-message")))
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    d = jobs / "legacy-build"
    d.mkdir(parents=True)
    (d / "meta").write_text(
        f"pid={DEAD_PID}\nborn=boot-old 10\nstarted={mailbox.iso(1_800_000_000.0)}\n"
        f"cwd={d}\nawake=0\nwaits=\nasks=\ntty=0\nuntil_stopped=0\nonly_failure=0\nsession={CTX1}\nagent=\nunknown=\norigin=\ncall=0\nas=\ncmd=make\n"
    )
    addr = json.dumps({"base": "claude", "pid": DEAD_PID, "started": "1", "session": CTX1, "pane": ""})
    # Two old-style reminders followed by the end coalesce to one message, the end.
    assert operation_send.deliver("Job legacy-build is still running, 10 min", addr, "job legacy-build", "Job legacy-build is still running")[0] == SENT
    assert operation_send.deliver("Job legacy-build is still running, 1 h", addr, "job legacy-build", "Job legacy-build is still running")[0] == SENT
    assert operation_send.deliver("Job legacy-build ended with exit 0", addr, "job legacy-build", "Job legacy-build ended with exit 0")[0] == SENT
    msgs = [m for _, m in mailbox.list_messages([mailbox.mail_dir(CTX1)])]
    assert [m["body"] for m in msgs] == ["Job legacy-build ended with exit 0"]

    (d / "status").write_text(f"exit=0 ended={mailbox.iso(1_800_000_005.0)} secs=5\n")
    # `shown` removes that legacy end using the derived `legacy-<hash>` id.
    monkeypatch.setattr(base_harness, "is_at", lambda to: True)
    assert mod["mark_shown"](d, addr, "", False) == 0
    assert mailbox.list_messages([mailbox.mail_dir(CTX1)]) == []

    # Without a job directory on disk, old-style reminders still coalesce into one slot per job name.
    assert operation_send.deliver("Job stray is still running, 10 min", addr, "job stray", "Job stray is still running")[0] == SENT
    assert operation_send.deliver("Job stray ended with exit 0", addr, "job stray", "Job stray ended with exit 0")[0] == SENT
    assert [m["body"] for _, m in mailbox.list_messages([mailbox.mail_dir(CTX1)])] == ["Job stray ended with exit 0"]


@pytest.mark.parametrize(
    "order",
    [
        "runner_then_sweep",
        "sweep_then_runner",
        "runner_then_hook_before_wake",
        "hook_between_deposit_and_sweep",
        "self_hook_before_runner",
        "runner_before_self_hook",
    ],
)
def test_sweep_runner_and_session_hook_race_never_doubles_wake_or_delivery(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    """Whichever of the job runner, a sweep, and the session's own hook arrives first, the session hears the end once."""
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    rec = make_record(SESSION, CTX1, harness="claude", held=held_by(os.getpid(), CTX1))
    claude_dir = own_home / ".claude" / "projects" / "proj"
    claude_dir.mkdir(parents=True)
    transcript = claude_dir / f"{CTX1}.jsonl"
    transcript.write_text("")
    now = 1_800_000_005.0
    status_line = f"exit=0 ended={mailbox.iso(now)} secs=5\n"
    d = make_job(jobs, "build", status=status_line, job_id="jid-race", session=SESSION)
    addr = json.dumps({"base": "claude", "pid": os.getpid(), "started": base_harness.began(os.getpid()), "session": CTX1, "pane": "%7"})
    body = "Job build ended with exit 0 after 5 s: `echo hi`. `job log build` shows its output."

    wakes: list[str] = []
    deliveries: list[str] = []

    claude_adapter = next(a for a in base_harness.implementing("send") if a.name == "claude")
    monkeypatch.setattr(claude_adapter, "wake", lambda text, _addr, mid="", **_: (wakes.append(mid) or True, "%7"))

    def run_hook(prompt: str = "hi") -> None:
        ctx, _ = mailbox.for_session_hook(
            SESSION, CTX1, transcript, rec, prompt=prompt, now=now + 1, jobs_dir=jobs,
            wake_fn=lambda sid, ag, m: operation_send.wake_session(sid, ag, m["body"], m["id"]),
        )
        if ctx:
            deliveries.append(ctx)
            with transcript.open("a") as f:
                f.write(json.dumps({"content": ctx}) + "\n")
        # Turn end clears delivered mail.
        ctx_end, _ = mailbox.for_session_hook(SESSION, CTX1, transcript, rec, now=now + 2, jobs_dir=jobs)
        assert ctx_end == ""

    def run_sweep() -> None:
        mailbox.sweep_jobs(
            jobs, now=now, current_boot="boot-old",
            wake_fn=lambda sid, ag, m: operation_send.wake_session(sid, ag, m["body"], m["id"]),
        )

    def run_runner() -> None:
        operation_send.deliver(body, addr, sender="job build", subject="Job build ended with exit 0", msg_id="jid-race", about="job:jid-race", job_dir=d)

    if order == "runner_then_sweep":
        run_runner()
        run_sweep()
        assert wakes == ["jid-race"]
        run_hook(prompt=body)
        assert len(deliveries) == 1 and deliveries[0] == "[mx-mail:jid-race]"
        run_hook("next")
        assert len(deliveries) == 1

    elif order == "sweep_then_runner":
        run_sweep()
        run_runner()
        assert wakes == ["jid-race"]
        run_hook(prompt=body)
        assert len(deliveries) == 1 and deliveries[0] == "[mx-mail:jid-race]"

    elif order == "runner_then_hook_before_wake":
        # Runner claims `mailed`, then session's hook reads + records it in transcript BEFORE runner reaches wake_session.
        m = mailbox.job_end_message("build", mailbox.parse_meta(d / "meta"), status_line, "jid-race", now, "")
        assert mailbox.deliver_job_end(d, SESSION, m, now)[0] is True
        run_hook("user typed first")
        assert len(deliveries) == 1 and "Job build ended with exit 0" in deliveries[0]
        # Delayed wake from runner now sees the message already delivered and does NOT wake the idle session!
        assert operation_send.wake_session(SESSION, json.loads(addr), body, "jid-race") == (False, "already delivered")
        assert wakes == []

    elif order == "hook_between_deposit_and_sweep":
        # Runner deposits and dies before `mailed`; session reads & records it in transcript (without sweeping `jobs`),
        # then sweep runs later: sweep writes `mailed`, sees transcript already holds id, and suppresses any wake!
        m = mailbox.job_end_message("build", mailbox.parse_meta(d / "meta"), status_line, "jid-race", now, "")
        mailbox.deposit(SESSION, m)
        ctx = mailbox.format_mail([m])
        deliveries.append(ctx)
        transcript.write_text(json.dumps({"content": ctx}) + "\n")
        mailbox.clear_delivered([mailbox.mail_dir(SESSION)], [transcript])
        assert not (d / "mailed").exists()
        run_sweep()
        assert (d / "mailed").exists()
        assert wakes == []  # transcript already holds jid-race, so wake_session suppresses the wake and clears the file
        assert list(mailbox.mail_dir(SESSION).glob("*.json")) == []

    elif order == "self_hook_before_runner":
        # Session's own hook sweeps and delivers directly; runner runs right after and sees `mailed`.
        run_hook("user typed")
        assert len(deliveries) == 1 and "Job build ended with exit 0" in deliveries[0]
        run_runner()
        assert wakes == []

    elif order == "runner_before_self_hook":
        # Runner wakes idle session; session processes wake prompt (hook sees body in prompt, emits mark only) and clears mail;
        # a subsequent sweep or late wake does nothing.
        run_runner()
        assert wakes == ["jid-race"]
        run_hook(prompt=body)
        run_sweep()
        assert wakes == ["jid-race"]
        assert len(deliveries) == 1


def _write_claude_reg(home: Path, pid: int, ctx: str, status: str | None) -> Path:
    reg_dir = home / ".claude" / "sessions"
    reg_dir.mkdir(parents=True, exist_ok=True)
    entry: dict[str, object] = {"pid": pid, "sessionId": ctx, "tmux": "work:@0.%7", "entrypoint": "cli"}
    if status is not None:
        entry["status"] = status
    path = reg_dir / f"{pid}.json"
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(entry))
    tmp.replace(path)
    return path


@contextlib.contextmanager
def _sync_select(monkeypatch: pytest.MonkeyPatch) -> Iterator[threading.Event]:
    entered = threading.Event()
    real_select = operation_send.select.select

    def watching(*args: object) -> object:
        entered.set()
        return real_select(*args)

    with monkeypatch.context() as mp:
        mp.setattr(operation_send.select, "select", watching)
        yield entered


def test_wake_in_turn_end_gap_waits_on_event_for_idle_or_read(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A message arriving while a session is busy or starting waits on kernel events until idle, read, stopped, dialog, or deadline."""
    import subprocess
    import operation_type

    pid = os.getpid()
    started = base_harness.began(pid)
    make_record(SESSION, CTX1, harness="claude", held=held_by(pid, CTX1))
    claude_dir = own_home / ".claude" / "projects" / "proj"
    claude_dir.mkdir(parents=True)
    transcript = claude_dir / f"{CTX1}.jsonl"
    transcript.write_text("")
    addr = {"base": "claude", "pid": pid, "started": started, "session": CTX1, "pane": "%7"}
    sent: list[str] = []
    box = {"text": ""}

    def fake_tmux(cmd: str, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
        if cmd == "list-panes":
            return subprocess.CompletedProcess([], 0, "%7\n", "")
        if cmd == "display-message":
            return subprocess.CompletedProcess([], 0, str(pid) if args[-1] == "#{pane_pid}" else "0", "")
        if cmd == "capture-pane":
            rule = "─" * 40
            return subprocess.CompletedProcess([], 0, f"❯ /model\n\n{rule}\n❯ {box['text']}\n{rule}\n  footer\n", "")
        if cmd == "load-buffer":
            box["text"] = given or ""
        elif cmd == "send-keys" and args[-1] == "Enter":
            sent.append(box["text"])
            box["text"] = ""
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(operation_type, "LOCK", own_home / "type.lock")
    monkeypatch.setattr(operation_type, "TAKEN_WAIT", 0.06)
    # Use the real Claude adapter's `wake` with the stand-in tmux so its exact status checks are exercised.
    claude_adapter = next(a for a in base_harness.implementing("send") if a.name == "claude")
    real_wake = claude_adapter.wake
    monkeypatch.setattr(claude_adapter, "wake", lambda text, target_addr, mid="", **_: real_wake(text, target_addr, mid, tmux=fake_tmux))

    # 1. Turn-end gap: session is `busy` (turn-end hook already looked), then flips to `idle` -> wakes on inotify.
    mailbox.deposit(SESSION, {"id": "m-gap", "about": "job:m-gap", "from": "job b", "subject": "s", "body": "ended-gap", "at": 1.0, "wake": True})
    _write_claude_reg(own_home, pid, CTX1, "busy")
    with _sync_select(monkeypatch) as entered:
        t = threading.Thread(target=lambda: (entered.wait(15), _write_claude_reg(own_home, pid, CTX1, "idle")))
        t.start()
        try:
            assert operation_send.wake_session(SESSION, addr, "ended-gap", "m-gap", wait=15.0) == (True, "%7")
        finally:
            entered.set()
            t.join(15)
    assert sent == ["ended-gap"]

    # 2a. Mailbox file removed while busy -> stops waiting immediately on mailbox inotify without waking.
    mailbox.deposit(SESSION, {"id": "m-cleared", "about": "job:m-cleared", "from": "job b", "subject": "s", "body": "ended", "at": 2.0, "wake": True})
    _write_claude_reg(own_home, pid, CTX1, "busy")
    with _sync_select(monkeypatch) as entered:
        t = threading.Thread(target=lambda: (entered.wait(15), mailbox.remove_message(SESSION, "m-cleared", CTX1)))
        t.start()
        try:
            assert operation_send.wake_session(SESSION, addr, "ended", "m-cleared", wait=15.0) == (False, "already delivered")
        finally:
            entered.set()
            t.join(15)
    assert sent == ["ended-gap"]

    # 2b. Turn-end hook writes `[mx-mail:m-read]` to transcript while busy, then session goes idle -> one transcript
    # check before waking clears the file and suppresses the wake.
    mailbox.deposit(SESSION, {"id": "m-read", "about": "job:m-read", "from": "job b", "subject": "s", "body": "ended", "at": 2.5, "wake": True})
    _write_claude_reg(own_home, pid, CTX1, "busy")
    with _sync_select(monkeypatch) as entered:
        def deliver_and_idle() -> None:
            if entered.wait(15):
                with transcript.open("a") as f:
                    f.write(json.dumps({"content": "[mx-mail:m-read]"}) + "\n")
                _write_claude_reg(own_home, pid, CTX1, "idle")
        t = threading.Thread(target=deliver_and_idle)
        t.start()
        try:
            assert operation_send.wake_session(SESSION, addr, "ended", "m-read", wait=15.0) == (False, "already delivered")
        finally:
            entered.set()
            t.join(15)
    assert sent == ["ended-gap"]
    assert mailbox.has_message(SESSION, "m-read", CTX1) is False

    # 2c. `job mail stop` while waiting stops the wait immediately without waking.
    mailbox.deposit(SESSION, {"id": "m-stop", "about": "job:m-stop", "from": "job b", "subject": "s", "body": "ended", "at": 2.8, "wake": True})
    _write_claude_reg(own_home, pid, CTX1, "busy")
    with _sync_select(monkeypatch) as entered:
        t = threading.Thread(target=lambda: (entered.wait(15), mailbox.stop_deliveries()))
        t.start()
        try:
            assert operation_send.wake_session(SESSION, addr, "ended", "m-stop", wait=15.0) == (False, "deliveries stopped")
        finally:
            entered.set()
            t.join(15)
            mailbox.start_deliveries()
    assert sent == ["ended-gap"]

    # 3. Starting session (registry entry without `status` -> `is starting`) transitions to `idle` -> wakes on inotify.
    _write_claude_reg(own_home, pid, CTX1, None)
    mailbox.deposit(SESSION, {"id": "m-start", "about": "job:m-start", "from": "job b", "subject": "s", "body": "ended-start", "at": 3.0, "wake": True})
    with _sync_select(monkeypatch) as entered:
        t = threading.Thread(target=lambda: (entered.wait(15), _write_claude_reg(own_home, pid, CTX1, "idle")))
        t.start()
        try:
            assert operation_send.wake_session(SESSION, addr, "ended-start", "m-start", wait=15.0) == (True, "%7")
        finally:
            entered.set()
            t.join(15)
    assert sent == ["ended-gap", "ended-start"]

    # 4. Session moves from `busy` to `waiting` (dialog) -> stops immediately without waiting for deadline.
    mailbox.deposit(SESSION, {"id": "m-dlg", "about": "job:m-dlg", "from": "job b", "subject": "s", "body": "ended", "at": 4.0, "wake": True})
    _write_claude_reg(own_home, pid, CTX1, "busy")
    with _sync_select(monkeypatch) as entered:
        t = threading.Thread(target=lambda: (entered.wait(15), _write_claude_reg(own_home, pid, CTX1, "waiting")))
        t.start()
        try:
            assert operation_send.wake_session(SESSION, addr, "ended", "m-dlg", wait=15.0) == (False, "session is waiting")
        finally:
            entered.set()
            t.join(15)

    # 5. Session stays `busy` past deadline -> times out cleanly and keeps unread message in mailbox.
    _write_claude_reg(own_home, pid, CTX1, "busy")
    ok, why = operation_send.wake_session(SESSION, addr, "ended", "m-dlg", wait=0.05)
    assert ok is False and "busy" in why
    assert mailbox.is_unread(SESSION, "m-dlg", CTX1) is True

    # 6. `wait=0` does not wait; non-busy failure (waiting) and missing live entry do not wait.
    assert operation_send.wake_session(SESSION, addr, "ended", "m-dlg", wait=0) == (False, "the session in tmux pane %7 is busy")
    _write_claude_reg(own_home, pid, CTX1, "waiting")
    assert operation_send.wake_session(SESSION, addr, "ended", "m-dlg", wait=5.0) == (False, "the session in tmux pane %7 is waiting")
    dead_addr = {"base": "claude", "pid": DEAD_PID, "started": "1", "session": "no-live-ctx", "pane": "%9"}
    assert operation_send.wake_session("no-live-sess", dead_addr, "ended", "", wait=5.0)[0] is False

    # 7. Session flips from `busy` to `idle` between `adapter.wake` failing and `_live_entry` -> still wakes once!
    mailbox.deposit(SESSION, {"id": "m-flip", "about": "job:m-flip", "from": "job b", "subject": "s", "body": "ended-flip", "at": 5.0, "wake": True})
    _write_claude_reg(own_home, pid, CTX1, "busy")
    flip_calls = {"n": 0}
    def flip_on_first_wake(text: str, target_addr: dict, mid: str = "", **_: object) -> tuple[bool, str]:
        flip_calls["n"] += 1
        res = real_wake(text, target_addr, mid, tmux=fake_tmux)
        if flip_calls["n"] == 1:
            _write_claude_reg(own_home, pid, CTX1, "idle")
        return res
    monkeypatch.setattr(claude_adapter, "wake", flip_on_first_wake)
    assert operation_send.wake_session(SESSION, addr, "ended-flip", "m-flip", wait=5.0) == (True, "%7")
    assert flip_calls["n"] == 2 and sent[-1] == "ended-flip"


def test_typing_blocks_termination_and_alarm_signals_while_pasting(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Holding `Typing` masks SIGTERM, SIGHUP, and SIGALRM so a paste is never cut off before its Enter."""
    import signal
    import operation_type

    monkeypatch.setattr(operation_type, "LOCK", own_home / "sig.lock")
    before = signal.pthread_sigmask(signal.SIG_BLOCK, set())
    with operation_type.Typing():
        inside = signal.pthread_sigmask(signal.SIG_BLOCK, set())
        assert {signal.SIGTERM, signal.SIGHUP, signal.SIGALRM} <= inside
    assert signal.pthread_sigmask(signal.SIG_BLOCK, set()) == before


def test_record_hook_propagates_timeout_and_isolates_mail_errors(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`wake_other` lets the hook's time limit through, and a mail failure does not drop the session record."""
    import record_hook

    monkeypatch.setattr(record_hook.crossing, "started", lambda *a, **kw: (_ for _ in ()).throw(base_harness.TookTooLong("deadline")))
    with pytest.raises(base_harness.TookTooLong):
        record_hook.wake_other(SESSION, None, {"body": "hi", "id": "m1"})
    monkeypatch.setattr(record_hook.crossing, "started", lambda *a, **kw: (_ for _ in ()).throw(OSError("broken")))
    record_hook.wake_other(SESSION, None, {"body": "hi", "id": "m1"})

    # A mail error inside `kept` still returns the session's id announcement without failing the record.
    monkeypatch.setattr(record_hook, "harness_process", lambda: (next(a for a in base_harness.implementing("send") if a.name == "claude"), os.getpid()))
    monkeypatch.setattr(mailbox, "for_session_hook", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("mail broke")))
    event = base_harness.read({
        "hook_event_name": "UserPromptSubmit", "session_id": CTX1, "prompt": "hello",
        "transcript_path": str(own_home / "t.jsonl"), "cwd": str(own_home),
    })
    said = record_hook.kept(event)
    assert "mx knows this session as" in said["context"] and "mx keeps no record" not in said["shown"]

    # Once the time is over, nothing more is begun, and the turn is still answered.
    started = []
    monkeypatch.setattr(record_hook.crossing, "start_links", lambda **_: started.append("links"))
    assert (bool(record_hook.kept(event)), started) == (True, ["links"])
    monkeypatch.setattr(mailbox, "for_session_hook", lambda *a, **kw: (_ for _ in ()).throw(base_harness.TookTooLong("deadline")))
    assert (record_hook.kept(event)["called"], started) == (record_hook.by_context(CTX1)["code"], ["links"])


def test_wait_and_wake_edge_cases(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Covers inotify failure, closed/missing target during wait, dead pid fallback, and zero-remaining deadline."""
    pid = os.getpid()
    started = base_harness.began(pid)
    addr = {"base": "claude", "pid": pid, "started": started, "session": CTX1, "pane": "%7"}
    _write_claude_reg(own_home, pid, CTX1, "busy")

    # inotify unavailable + no pid -> fds empty -> returns last_why immediately.
    with monkeypatch.context() as mp:
        mp.setattr(operation_send, "_inotify_init", lambda _libc: -1)
        assert operation_send._wait_and_wake(SESSION, addr, CTX1, "hi", "", 0, "busy", 1.0) == (False, "busy")

    # Target disappears while waiting (no record, no fallback).
    assert operation_send._wait_and_wake("missing-session", None, "", "hi", "", pid, "busy", 1.0) == (False, "session is closed")

    # Session closes (no registry entry, dead pid) before select -> returns last_why immediately.
    dead_addr = {"base": "claude", "pid": DEAD_PID, "started": "1", "session": "other-ctx", "pane": "%7"}
    assert operation_send._wait_and_wake("missing-session", dead_addr, "other-ctx", "hi", "", DEAD_PID, "was busy", 1.0) == (False, "was busy")

    # Immediate deadline exhaustion (`wait=0` inside `_wait_and_wake`).
    assert operation_send._wait_and_wake(SESSION, addr, CTX1, "hi", "", pid, "still busy", 0.0) == (False, "still busy")

    # Unrecorded fallback by context id in `_live_entry` and `inotify` not in `ready` (e.g. pidfd readable).
    assert operation_send._live_entry({"pid": DEAD_PID, "started": "1", "session": CTX1}) is not None
    monkeypatch.setattr(operation_send.select, "select", lambda fds, *_: ([fds[-1]], [], []))
    calls = {"n": 0}
    real_monotonic = operation_send.time.monotonic
    def step_clock() -> float:
        calls["n"] += 1
        return real_monotonic() + (10.0 if calls["n"] > 2 else 0.0)
    monkeypatch.setattr(operation_send.time, "monotonic", step_clock)
    assert operation_send._wait_and_wake(SESSION, addr, CTX1, "hi", "", pid, "still busy", 1.0) == (False, "still busy")


def test_record_hook_mail_only_and_agy_step_deliver_between_steps(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """`record_hook.main(mail_only=True)` delivers Claude Code tool-hook mail once per process, and `kept` delivers
    mail on Antigravity `PreInvocation` steps (`invocationNum > 0`)."""

    import record_hook

    pid = os.getpid()
    make_record(SESSION, CTX1, held=held_by(pid, CTX1))
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("")
    mailbox.deposit(SESSION, {"id": "jid-mid", "about": "job:jid-mid", "from": "job b", "subject": "done", "body": "Job b ended.", "at": 10.0, "wake": True})

    claude = next(a for a in base_harness.implementing("send") if a.name == "claude")
    monkeypatch.setattr(record_hook, "harness_process", lambda: (claude, pid))

    # Subagent PostToolUse gets nothing; abandoned context after `/clear` (`open_in` shows another context) gets nothing.
    sub_payload = {"hook_event_name": "PostToolUse", "session_id": CTX1, "agent_id": "sub-1", "transcript_path": str(transcript), "cwd": str(own_home)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(sub_payload)))
    record_hook.main(mail_only=True)
    assert capsys.readouterr().out == ""

    payload = {"hook_event_name": "PostToolUse", "session_id": CTX1, "transcript_path": str(transcript), "cwd": str(own_home)}
    with monkeypatch.context() as mp:
        mp.setattr(claude, "open_in", lambda _p: [CTX2])
        mp.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
        record_hook.main(mail_only=True)
    assert capsys.readouterr().out == ""

    # Main session PostToolUse delivers `additionalContext`, and a rapid second call before transcript flush does not double it.
    monkeypatch.setattr(claude, "open_in", lambda _p: [CTX1])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    with monkeypatch.context() as ended:  # as each hook has by the time of the next
        ended.setattr(mailbox, "this_hook", lambda: f"{DEAD_PID} 1")
        record_hook.main(mail_only=True)
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert "[mx-mail:jid-mid]" in out["hookSpecificOutput"]["additionalContext"]

    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    record_hook.main(mail_only=True)
    assert capsys.readouterr().out == ""

    # Error inside mail_only stays silent (never emits "mx keeps no record").
    with monkeypatch.context() as mp:
        mp.setattr(mailbox, "for_tool_hook", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom")))
        mp.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
        record_hook.main(mail_only=True)
    assert capsys.readouterr().out == ""

    # Antigravity PreInvocation with invocationNum=1 maps to kind="step" and delivers unread mail via `injectSteps`.
    agy = next(a for a in base_harness.implementing("send") if a.name == "agy")
    monkeypatch.setattr(record_hook, "harness_process", lambda: (agy, pid))
    monkeypatch.setattr(agy, "open_in", lambda _p: {CTX2})
    agy_session = "fkmrtwxy24679fkm"
    make_record(agy_session, CTX2, harness="agy", held=held_by(pid, CTX2))
    mailbox.deposit(agy_session, {"id": "jid-agy", "about": "job:jid-agy", "from": "job a", "subject": "done", "body": "Job a ended.", "at": 11.0, "wake": True})
    agy_t = tmp_path / "agy.jsonl"
    agy_t.write_text(json.dumps({"type": "PLANNER_RESPONSE", "content": "done"}) + "\n")
    step_ev = base_harness.read({
        "hookEventName": "PreInvocation", "conversationId": CTX2, "rootConversationId": CTX2,
        "cwd": str(own_home), "transcriptPath": str(agy_t), "lastUserInput": "hi", "invocationNum": 1,
    })
    assert step_ev.kind == "step"
    said = record_hook.kept(step_ev)
    assert "[mx-mail:jid-agy]" in said["context"]
    step_ev.answer(**said)
    injected = json.loads(capsys.readouterr().out)
    assert "[mx-mail:jid-agy]" in injected["injectSteps"][0]["systemMessage"]["systemMessage"]

    # Immediate PostInvocation turn end in the same process before transcript flush does not double it.
    end_ev = base_harness.read({
        "hookEventName": "PostInvocation", "conversationId": CTX2, "rootConversationId": CTX2,
        "cwd": str(own_home), "transcriptPath": str(agy_t), "lastUserInput": "hi", "modelName": "gemini-4-neon",
    })
    assert record_hook.kept(end_ev)["context"] == ""



def test_the_end_says_what_the_command_left_running_and_not_that_output_is_missing(tmp_path: Path) -> None:
    (tmp_path / "left").write_text("1 process running, now ended: `sleep 60` (pid 7)\n")
    status = "exit=0 ended=2026-12-29T17:05:00+00:00 secs=3 left=1"
    left = mailbox.left_by(tmp_path)
    for said, lost in ((status, ""), (f"{status} output missing: No space left on device", ", output missing: No space left on device")):
        message = mailbox.job_end_message("build", {"cmd": "make"}, said, "jid", 0, left)
        assert message and message["body"] == (
            f"Job build ended with exit 0 after 3 s{lost}: `make`. It left 1 process running, now ended: `sleep 60` (pid 7). `job log build` shows its output.")
    assert " It left 1 process running, " in mailbox.job_cut_off_message("build", {"cmd": "make"}, "reboot", "jid", 0, left)["body"]
    assert mailbox.left_by(tmp_path / "left nothing") == ""
