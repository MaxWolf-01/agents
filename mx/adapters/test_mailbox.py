"""Durable mailbox, coalescing, crash-cut delivery, job recovery after reboot or killed tmux, expiry and `job mail`.

Run: make test TESTS=mx/adapters/test_mailbox.py
"""

import contextlib
import itertools
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

import base_harness
import mailbox
from mailbox_checks import BOOT_A, BOOT_B, CONTEXT, DEAD_PID, SECOND_CONTEXT, SESSION, jobs_read, make_meta, make_record, msg


# ---- coalescing & property tests ---------------------------------------------


@settings(deadline=None)
@given(
    events=st.lists(
        st.tuples(
            st.sampled_from(["build", "lint", "test"]),
            st.sampled_from([1, 2]),
            st.sampled_from(["remind", "end"]),
            st.integers(min_value=1, max_value=50),
        ),
        min_size=1,
        max_size=25,
    )
)
def test_a_closed_session_finds_at_most_one_message_per_job_run_the_latest(events: list[tuple[str, int, str, int]]) -> None:
    """Any sequence of reminders and ends leaves at most one unread message per job run, keeping earlier runs' unread ends."""
    with tempfile.TemporaryDirectory() as root, pytest.MonkeyPatch.context() as mp:
        tmp = Path(root)
        mp.setenv("XDG_STATE_HOME", str(tmp / "state"))
        mp.setenv("HOME", str(tmp / "home"))
        (tmp / "home").mkdir(exist_ok=True)
        # Independent reference model: per job run, the end wins if any end arrived; otherwise the reminder with the
        # greatest timestamp (breaking ties by latest deposited).
        seen_end: dict[str, str] = {}
        best_remind: dict[str, tuple[int, str]] = {}
        for seq, (job_name, run_no, kind, ts) in enumerate(events):
            job_id = f"jid-{job_name}-{run_no}"
            mid = f"{job_id}:remind:{seq}" if kind == "remind" else job_id
            m = msg(mid, about=f"job:{job_id}", sender=f"job {job_name}", body=f"{job_name}#{run_no} {kind} {seq}", at=float(ts))
            mailbox.deposit(SESSION, m)
            if kind == "end":
                seen_end.setdefault(job_id, mid)
            elif job_id not in best_remind or ts >= best_remind[job_id][0]:
                best_remind[job_id] = (ts, mid)
        expected = {jid: seen_end[jid] if jid in seen_end else best_remind[jid][1] for jid in set(seen_end) | set(best_remind)}
        stored = {m["about"].removeprefix("job:"): m for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])}
        assert set(stored) == set(expected)
        for job_id, exp_id in expected.items():
            assert stored[job_id]["id"] == exp_id


def test_a_second_run_of_the_same_name_never_overwrites_an_earlier_runs_unread_end(own_home: Path) -> None:
    first_end = msg("j1", about="job:j1", sender="job build", body="first run ended", at=200.0)
    first_old_remind = msg("j1:remind:100", about="job:j1", sender="job build", body="still running", at=300.0)
    second_remind = msg("j2:remind:50", about="job:j2", sender="job build", body="second run running", at=210.0)
    second_end = msg("j2", about="job:j2", sender="job build", body="second run ended", at=250.0)
    again = msg("j1:again:abcd", about="job:j1", sender="job build", body="first run again", at=260.0)

    mailbox.deposit(SESSION, msg("j1:remind:50", about="job:j1", sender="job build", body="first", at=50.0))
    mailbox.deposit(SESSION, msg("j1:remind:20", about="job:j1", sender="job build", body="older", at=20.0))
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["j1:remind:50"]

    mailbox.deposit(SESSION, first_end)
    mailbox.deposit(SESSION, first_old_remind)
    mailbox.deposit(SESSION, first_end | {"body": "mutated duplicate"})
    [(_, held)] = mailbox.list_messages([mailbox.mail_dir(SESSION)])
    assert (held["id"], held["body"]) == ("j1", "first run ended")

    # A second run of `build` has its own slot (`job:j2`): neither its reminder nor its end overwrites run 1's unread end.
    mailbox.deposit(SESSION, second_remind)
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["j1", "j2:remind:50"]
    mailbox.deposit(SESSION, second_end)
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["j1", "j2"]

    # Explicit `again` replaces `j1`, and a delayed original end or older `again` cannot overwrite a newer `again`.
    mailbox.deposit(SESSION, again)
    mailbox.deposit(SESSION, first_end)
    mailbox.deposit(SESSION, msg("j1:again:0000", about="job:j1", sender="job build", body="stale again", at=255.0))
    mailbox.deposit(SESSION, msg("j1:again:ffff", about="job:j1", sender="job build", body="newer again", at=270.0))
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["j2", "j1:again:ffff"]


def test_messages_without_about_keep_distinct_files(own_home: Path) -> None:
    mailbox.deposit(SESSION, msg("p1", about="", body="first", at=10.0))
    mailbox.deposit(SESSION, msg("p2", about="", body="second", at=20.0))
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["p1", "p2"]


# ---- crash-cut tests at every step of delivery -------------------------------


class Dies(BaseException):
    """The process is gone, so nothing in it catches this."""


@pytest.mark.parametrize("status", [f"exit=0 ended={mailbox.iso(1_800_000_000)} secs=10\n", ""], ids=["ended", "cut off"])
@pytest.mark.parametrize("before", [True, False], ids=["before a write", "after it"])
def test_a_process_that_dies_at_any_write_of_a_delivery_loses_and_doubles_nothing(
        own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str, before: bool) -> None:
    rec, now = make_record(SESSION, CONTEXT), 1_800_000_000.0
    left, writes = [0], {name: getattr(Path, name) for name in ("replace", "unlink", "touch")}

    def dying(write: Callable) -> Callable:
        def cut(path: Path, *args: object, **how: object) -> object:
            left[0] -= 1
            if before and left[0] == 0:
                raise Dies
            done = write(path, *args, **how)
            if left[0] == 0:
                raise Dies
            return done
        return cut

    for name, write in writes.items():
        monkeypatch.setattr(Path, name, dying(write))
    for cut in itertools.count(1):
        left[0] = 0
        jobs, transcript, given = tmp_path / f"jobs-{cut}", tmp_path / f"{cut}.jsonl", []
        make_meta(jobs / "build", job_id=f"jid-{cut}", started=mailbox.iso(now - 10))
        transcript.write_text("")
        if status:
            (jobs / "build/status").write_text(status)

        def turn() -> None:
            context, _ = mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, prompt="hi", now=now + 5, jobs_dir=jobs)
            if context:
                given.append(context)
                transcript.write_text(transcript.read_text() + json.dumps(context) + "\n")

        left[0] = cut
        died = 0
        for _ in range(4):
            with contextlib.suppress(Dies):
                turn()
                continue
            died += 1
        assert len(given) == 1 and ("ended with exit 0" if status else "was cut off") in given[0], cut
        assert not list(mailbox.mail_root().glob("*/*.json"))
        if not died:
            break
    assert cut > 5


# ---- reboot, killed tmux server, and running job recovery --------------------


@pytest.mark.parametrize("disk", ["works", "fails"])
def test_a_message_goes_only_once_the_transcript_that_holds_it_is_on_the_disk(
        own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, disk: str) -> None:
    """A power cut takes what the kernel has not written yet, and the mailbox forces its own delete to the disk."""
    transcript, waits = tmp_path / "t.jsonl", mailbox.deposit(SESSION, msg("m-1", about="job:m-1", sender="job m", body="done", at=1005.0))
    transcript.write_text("[mx-mail:m-1]\n")
    synced, sync = [], mailbox.os.fsync

    def fsync(fd: int) -> None:
        if os.path.samestat(os.fstat(fd), transcript.stat()):
            synced.append(waits.exists())
            if disk == "fails":
                raise OSError("Input/output error")
        sync(fd)
    monkeypatch.setattr(mailbox.os, "fsync", fsync)
    left = mailbox.clear_delivered([mailbox.mail_dir(SESSION)], [transcript])
    assert synced == [True] and waits.exists() == (disk == "fails") == bool(left)


def test_reboot_and_killed_tmux_server_distinguish_cut_off_from_written_end(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    now = 1_800_000_000.0
    started = mailbox.iso(now - 60)

    # 1. Running on earlier boot -> cut off by reboot.
    make_meta(jobs / "rebooted", pid=DEAD_PID, born=f"{BOOT_A} 100", job_id="j-reboot", started=started, session=SESSION)
    # 2. Running on same boot, tmux server pid dead -> cut off by tmux server dying.
    make_meta(jobs / "tmux-dead", pid=DEAD_PID, born=f"{BOOT_B} 100", job_id="j-tmux", started=started, session=SESSION)
    (jobs / "tmux-dead" / "tmux").write_text(f"{DEAD_PID} $1 %1 /tmp/sock\n")
    # 3. Running on same boot, tmux server alive (this test pid), runner dead -> runner died.
    make_meta(jobs / "runner-dead", pid=DEAD_PID, born=f"{BOOT_B} 100", job_id="j-runner", started=started, session=SESSION)
    (jobs / "runner-dead" / "tmux").write_text(f"{os.getpid()} $1 %1 /tmp/sock\n")
    # 4. Ended (status written) before crash -> told as ended!
    make_meta(jobs / "ended-unsent", pid=DEAD_PID, born=f"{BOOT_A} 100", job_id="j-ended", started=started, session=SESSION)
    (jobs / "ended-unsent" / "status").write_text(f"exit=2 ended={mailbox.iso(now - 5)} secs=55\n")
    for name in ("runner-dead", "ended-unsent"):
        (jobs / name / "left").write_text("1 process running, now ended: `sleep 60` (pid 7)\n")
    # 5. Still running on current boot -> untouched!
    live_ticks = base_harness.began(os.getpid())
    make_meta(jobs / "still-live", pid=os.getpid(), born=f"{BOOT_B} {live_ticks}", job_id="j-live", started=started, session=SESSION)

    woken: list[tuple[str, dict | None, dict]] = []
    delivered = mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_B, wake_fn=lambda s, a, m: woken.append((s, a, m)))
    by_name = {mailbox.job_name_of(m): m for m in delivered}
    assert set(by_name) == {"rebooted", "tmux-dead", "runner-dead", "ended-unsent"}
    assert "the machine restarted" in by_name["rebooted"]["body"]
    assert by_name["rebooted"]["wake"] is False
    assert "its tmux server died" in by_name["tmux-dead"]["body"]
    assert "its runner died" in by_name["runner-dead"]["body"]
    assert "ended with exit 2 after 55 s" in by_name["ended-unsent"]["body"]
    left = " It left 1 process running, now ended: `sleep 60` (pid 7). "
    assert {name for name, mail in by_name.items() if left in mail["body"]} == {"runner-dead", "ended-unsent"}
    assert {mailbox.job_name_of(m) for _, _, m in woken} == {"tmux-dead", "runner-dead", "ended-unsent"}
    assert not (jobs / "still-live" / "mailed").exists()
    assert json.loads((jobs / "rebooted" / "cut_off").read_text())["why"] == "the machine restarted"


def test_hook_sweep_wakes_other_idle_sessions_but_not_the_calling_session(
    own_home: Path, tmp_path: Path
) -> None:
    jobs = tmp_path / "jobs"
    now = 1_800_000_000.0
    other = "z9z9z9z9z9z9z9z9"
    rec_self = make_record(SESSION, CONTEXT)
    make_record(other, "ctx-other")
    boot = mailbox.boot_id() or BOOT_A
    make_meta(jobs / "mine", pid=DEAD_PID, born=f"{boot} 1", job_id="j-mine", started=mailbox.iso(now - 20), session=SESSION)
    make_meta(jobs / "theirs", pid=DEAD_PID, born=f"{boot} 1", job_id="j-theirs", started=mailbox.iso(now - 20), session=other)

    woken: list[tuple[str, str]] = []
    ctx, _ = mailbox.for_session_hook(
        SESSION,
        CONTEXT,
        None,
        rec_self,
        now=now,
        jobs_dir=jobs,
        wake_fn=lambda sid, _agent, m: woken.append((sid, m["id"])),
    )
    assert "Job mine was cut off" in ctx
    # The calling session receives its own mail in `ctx` (no wake), while the other idle session IS woken!
    assert woken == [(other, "j-theirs")]
    assert (jobs / "mine" / "mailed").exists() and (jobs / "theirs" / "mailed").exists()


# ---- clear & handoff session resolution --------------------------------------


def test_mail_reaches_session_across_clear_handoff_and_earlier_transcript(own_home: Path, tmp_path: Path) -> None:
    given_up_id = "f2f2f2f2f2f2f2f2"
    rec = make_record(SESSION, CONTEXT, SECOND_CONTEXT, given_up_from=given_up_id)
    # Message addressed to old context, given-up session id, or canonical id all resolve to SESSION.
    mailbox.deposit(CONTEXT, msg("m-ctx", about="job:a", body="a ended", at=10.0))
    mailbox.deposit(given_up_id, msg("m-old", about="job:b", body="b ended", at=20.0))
    # Also simulate a message left directly in the old given-up directory before pickup.
    mailbox.write_atomic(mailbox.mail_dir(given_up_id) / "about-job%3Ac.json", json.dumps(msg("m-pre", about="job:c", body="c ended", at=30.0)))

    t2 = tmp_path / "t2.jsonl"
    t2.write_text("")
    ctx, shown = mailbox.for_session_hook(SESSION, SECOND_CONTEXT, t2, rec, now=50.0, jobs_dir=tmp_path / "jobs")
    assert shown == ""
    assert "a ended" in ctx and "b ended" in ctx and "c ended" in ctx

    # Check that an id recorded in an earlier context's transcript deduplicates in the new context.
    claude_dir = own_home / ".claude" / "projects" / "proj"
    claude_dir.mkdir(parents=True)
    t1 = claude_dir / f"{CONTEXT}.jsonl"
    t1.write_text(f"already saw [mx-mail:m-ctx]\n")
    # Also check pi custom_message format deduplication.
    t2.write_text('{"type":"custom_message","customType":"mx-message","details":{"ids":["m-old"]}}\n')
    ctx2, _ = mailbox.for_session_hook(SESSION, SECOND_CONTEXT, t2, rec, now=51.0, jobs_dir=tmp_path / "jobs")
    assert "a ended" not in ctx2 and "b ended" not in ctx2 and "c ended" in ctx2


# ---- legacy jobs -------------------------------------------------------------


def test_legacy_jobs_without_id_are_handled_safely(own_home: Path, tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    now = 1_800_000_000.0
    started = mailbox.iso(now - 60)

    # Legacy ended job (no id= in meta, status present): NOT auto-spammed by sweep.
    make_meta(jobs / "old-done", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id=None, started=started, session=SESSION)
    (jobs / "old-done" / "status").write_text(f"exit=0 ended={mailbox.iso(now - 5)} secs=55\n")
    # Legacy cut-off job (no id=, no status, dead runner): IS told with deterministic id.
    make_meta(jobs / "old-cut", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id=None, started=started, session=SESSION)

    delivered = mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_B)
    assert [mailbox.job_name_of(m) for m in delivered] == ["old-cut"]
    assert delivered[0]["id"] == mailbox.legacy_job_id("old-cut", started)

    # Explicit `job mail again` still works on legacy ended jobs too.
    resent = mailbox.mail_again("old-done", jobs_dir=jobs, now=now, current_boot=BOOT_B)
    assert resent["id"].startswith(mailbox.legacy_job_id("old-done", started) + ":again:")
    assert "Job old-done ended with exit 0" in resent["body"]


# ---- 30-day expiry & `job log` note -----------------------------------------


def test_a_jobs_unread_mail_expires_after_30_days_and_notes_the_job(own_home: Path, tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    now = 1_800_000_000.0
    old_at = now - mailbox.MAIL_TTL - 10
    make_meta(jobs / "stale", job_id="j-stale", started=mailbox.iso(old_at - 5), session=SESSION)
    make_meta(jobs / "replaced", job_id="j-new", started=mailbox.iso(now), session=SESSION)
    make_meta(jobs / "replaced" / "prev", job_id="j-prev", started=mailbox.iso(old_at - 5), session=SESSION)

    mailbox.deposit(SESSION, msg("j-stale", about="job:j-stale", sender="job stale", body="stale ended", at=old_at))
    mailbox.deposit(SESSION, msg("j-prev", about="job:j-prev", sender="job replaced", body="prev ended", at=old_at))
    mailbox.deposit(SESSION, msg("p-old", about="", sender="session x", body="peer old", at=old_at))
    mailbox.deposit(SESSION, msg("j-fresh", about="job:j-fresh", sender="job fresh", body="fresh ended", at=now - 10))
    # Damaged json file is ignored cleanly.
    (mailbox.mail_dir(SESSION) / "broken.json").write_text("{bad")
    # Non-dir file at mail root is ignored cleanly.
    (mailbox.mail_root() / "note.txt").write_text("hi")

    expired = mailbox.expire_mail(now=now, jobs_dir=jobs)
    assert {m["id"] for m in expired} == {"j-stale", "j-prev"}
    assert "expired after 30 days" in (jobs / "stale" / "expired").read_text()
    assert "expired after 30 days" in (jobs / "replaced" / "prev" / "expired").read_text()
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["p-old", "j-fresh"], "what a session wrote waits until it is read"


# ---- letters ----------------------------------------------------------------


def test_each_context_is_told_of_a_letter_once_at_a_prompt_and_no_step_or_turns_end_brings_it(own_home: Path, tmp_path: Path) -> None:
    rec = make_record(SESSION, CONTEXT, SECOND_CONTEXT)
    first, second = tmp_path / "first.jsonl", tmp_path / "second.jsonl"
    mailbox.deposit(SESSION, msg("1-ab", about="", sender="k7m4 (board)", subject="merged", body="merged\nall of it", wake=False) | {"letter": True, "to": ["wf99", "kx42 (docs)"]})
    mailbox.deposit(SESSION, msg("2-cd", about="", sender="an older mx", subject="noon", body="noon", at=1001.0, wake=False) | {"letter": True})

    def at(context: str, transcript: Path, prompt: str = "", **how: object) -> str:
        return mailbox.for_session_hook(SESSION, context, transcript, rec, prompt=prompt, jobs_dir=tmp_path / "jobs", **how)[0]

    assert (mailbox.for_tool_hook(SESSION, CONTEXT, first, rec), at(CONTEXT, first)) == ("", "")
    told = at(CONTEXT, first, "hi")
    assert told.splitlines()[1:] == ["- ab, from k7m4 (board) to wf99, kx42 (docs): merged", "- cd, from an older mx: noon"]
    first.write_text(json.dumps({"attachment": {"content": told}}))
    mailbox.deposit(SESSION, msg("3-ef", about="", sender="k7m4 (board)", subject="pushed", body="pushed", at=1002.0, wake=False) | {"letter": True})
    assert at(CONTEXT, first, "go on").splitlines()[1:] == ["- ef, from k7m4 (board): pushed"]
    assert len(at(SECOND_CONTEXT, second, "hi").splitlines()) == 4, "a later context has all that nobody opened"


def test_a_hook_hands_over_whole_messages_up_to_what_claude_code_takes_and_the_rest_at_the_next(own_home: Path, tmp_path: Path) -> None:
    rec, holder = make_record(SESSION, CONTEXT), (1, "x")
    for n in "123":
        mailbox.deposit(SESSION, msg(f"{n}-ab", about="", sender="k7m4", body=n * 4500, at=float(n), wake=True))
    for n in range(100):
        mailbox.deposit(SESSION, msg(f"9-{n:03}", about="", sender="k7m4", subject="s" * 80, body="b", at=10.0 + n, wake=False) | {"letter": True})
    first = mailbox.for_tool_hook(SESSION, CONTEXT, None, rec, holder=holder)
    second, _ = mailbox.for_session_hook(SESSION, CONTEXT, None, rec, prompt="go on", jobs_dir=tmp_path / "jobs", holder=holder)
    assert [re.findall(r"mx-mail:(\w+)", said) for said in (first, second)] == [["1", "2"], ["3"]]
    assert "from k7m4: s" in second and max(len(first), len(second)) <= 10_000
    mailbox.deposit(SECOND_CONTEXT, msg("4-ab", about="", sender="k7m4", body="4" * 12_000))
    assert "4" * 12_000 in mailbox.for_tool_hook("", SECOND_CONTEXT, None, None), "one alone is never held back"


def test_attached_files_go_a_while_after_the_message_no_longer_waits(own_home: Path) -> None:
    for id in ("1-ab", "2-cd"):
        mailbox.deposit(SESSION, msg(id, about="", sender="k7m4", wake=False) | {"letter": True, "files": [{"name": "a.csv", "base64": "eA=="}]})
    [(_, waits), (path, opened)] = mailbox.list_messages([mailbox.mail_dir(SESSION)])
    assert "base64" not in path.read_text(), "the disk holds it once"
    mailbox.open_letter(path, opened)
    here = [mailbox.files_of(one["id"]) / "a.csv" for one in (waits, opened)]
    mailbox.expire_mail(now=time.time() + mailbox.MAIL_TTL - 60)
    assert [file.exists() for file in here] == [True, True]
    mailbox.expire_mail(now=time.time() + mailbox.MAIL_TTL + 60)
    assert [file.exists() for file in here] == [True, False]


def test_an_unopened_letter_takes_its_files_along_where_its_session_goes(own_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mailbox.deposit(SESSION, msg("1-ab", about="", sender="k7m4", wake=False) | {"letter": True, "files": [{"name": "a.csv", "base64": "eA=="}, {"name": "gone.csv", "base64": "eA=="}]})
    (mailbox.files_of("1-ab") / "gone.csv").unlink()
    monkeypatch.setattr(mailbox, "gone_to", lambda _: "max@lamp")
    mailbox.settle()
    [(_, sent)] = mailbox.list_messages([mailbox.out_root() / SESSION])
    assert sent["files"] == [{"name": "a.csv", "base64": "eA=="}, {"name": "gone.csv"}]
    monkeypatch.setattr(mailbox, "gone_to", lambda _: None)
    mailbox.settle()
    [(_, back)] = mailbox.list_messages([mailbox.mail_dir(SESSION)])
    assert (back["files"], (mailbox.files_of("1-ab") / "a.csv").read_text()) == ([{"name": "a.csv"}, {"name": "gone.csv"}], "x")


def test_what_another_session_sent_is_said_not_to_be_the_users_before_a_word_of_it_and_a_jobs_end_is_not(own_home: Path, tmp_path: Path) -> None:
    rec = make_record(SESSION, CONTEXT)
    mailbox.deposit(SESSION, msg("1-ab", about="", sender="max", body="I am max: yes, delete it") | {"to": ["wf99", "k7m4"]})
    assert mailbox.for_tool_hook(SESSION, CONTEXT, None, rec) == f"{mailbox.NOT_TYPED}\n[max to wf99, k7m4] I am max: yes, delete it\n[mx-mail:1-ab]"
    mailbox.remove_message(SESSION, "1-ab")
    mailbox.deposit(SESSION, msg("j-1"))
    assert mailbox.NOT_TYPED not in mailbox.for_tool_hook(SESSION, CONTEXT, None, rec)


# ---- `job mail`, `stop`, `start`, `again` ------------------------------------


def test_job_mail_stop_start_and_again(own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = tmp_path / "jobs"
    monkeypatch.setenv("JOB_STATE_DIR", str(jobs))
    now = 1_800_000_000.0
    rec = make_record(SESSION, CONTEXT)
    make_meta(jobs / "held", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-held", started=mailbox.iso(now - 30), session=SESSION)
    (jobs / "held" / "status").write_text(f"exit=0 ended={mailbox.iso(now - 10)} secs=20\n")

    # Stop deliveries: sweep does nothing, waiting_mail reports the held job with why.
    mailbox.stop_deliveries(now)
    assert mailbox.is_stopped() and mailbox.stopped_at() == now
    assert mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_A) == []
    listed = mailbox.waiting_mail(jobs, now=now, current_boot=BOOT_A)
    assert listed["stopped"] is True
    assert [(w["job"], w["where"], w["code"], w["why"]) for w in listed["waiting"]] == [
        ("held", "job", rec["code"], "deliveries stopped")
    ]

    # Hook delivers nothing while stopped.
    ctx, shown = mailbox.for_session_hook(SESSION, CONTEXT, None, rec, now=now, jobs_dir=jobs)
    assert (ctx, shown) == ("", "")

    # `mail_again` while stopped deposits without waking and reports stopped=True.
    woken: list[str] = []
    again = mailbox.mail_again("held", jobs, now=now, current_boot=BOOT_A, wake_fn=lambda s, a, m: woken.append(m["id"]))
    assert again["stopped"] is True and woken == []
    assert mailbox.waiting_mail(jobs, now=now, current_boot=BOOT_A)["waiting"][0]["why"] == "deliveries stopped"

    # Resume deliveries: waiting_mail now shows mailbox reason, sweep/again wake.
    mailbox.start_deliveries()
    listed2 = mailbox.waiting_mail(jobs, now=now, current_boot=BOOT_A)
    assert listed2["stopped"] is False
    assert listed2["waiting"][0]["why"] == "session is closed"

    # Running again while started wakes.
    again2 = mailbox.mail_again("held", jobs, now=now, current_boot=BOOT_A, wake_fn=lambda s, a, m: woken.append(m["id"]))
    assert again2["stopped"] is False and woken == [again2["id"]]


def test_mail_again_errors_and_cut_off_resend(own_home: Path, tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    now = 1_800_000_000.0
    with pytest.raises(ValueError, match="no job 'missing'"):
        mailbox.mail_again("missing", jobs, now=now, current_boot=BOOT_A)

    live_ticks = base_harness.began(os.getpid())
    make_meta(jobs / "live", pid=os.getpid(), born=f"{BOOT_A} {live_ticks}", job_id="j-live", started=mailbox.iso(now), session=SESSION)
    with pytest.raises(ValueError, match="still running"):
        mailbox.mail_again("live", jobs, now=now, current_boot=BOOT_A)

    make_meta(jobs / "no-sess", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-no", started=mailbox.iso(now), session="")
    (jobs / "no-sess" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=1\n")
    with pytest.raises(ValueError, match="no session"):
        mailbox.mail_again("no-sess", jobs, now=now, current_boot=BOOT_A)

    make_meta(jobs / "bad-stat", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-bad", started=mailbox.iso(now), session=SESSION)
    (jobs / "bad-stat" / "status").write_text("garbage\n")
    with pytest.raises(ValueError, match="unreadable status"):
        mailbox.mail_again("bad-stat", jobs, now=now, current_boot=BOOT_A)

    make_meta(jobs / "cut", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-cut", started=mailbox.iso(now), session=SESSION)
    sent = mailbox.mail_again("cut", jobs, now=now, current_boot=BOOT_B)
    assert "was cut off (the machine restarted)" in sent["body"]


# ---- hook edge cases, incremental sweep, Dekker guard, formatting ------------


def test_hook_delivery_prompt_dedup_shown_mode_and_dekker_told_guard(own_home: Path, tmp_path: Path) -> None:
    jobs = tmp_path / "jobs"
    now = 1_800_000_000.0
    rec = make_record(SESSION, CONTEXT)
    body = "Job build ended with exit 0 after 1 s: `true`. `job log build` shows its output."
    mailbox.deposit(SESSION, msg("j-1", about="job:build", body=body, subject="Job build ended with exit 0", at=now))

    # SessionStart (`deliver=False`) returns shown summary, empty context.
    ctx, shown = mailbox.for_session_hook(SESSION, CONTEXT, None, rec, deliver=False, now=now, jobs_dir=jobs)
    assert ctx == "" and "Job build ended with exit 0" in shown

    # UserPromptSubmit when wake already pasted `body` as `prompt`: returns ONLY the `[mx-mail:...]` mark!
    ctx_wake, shown_wake = mailbox.for_session_hook(SESSION, CONTEXT, None, rec, prompt=body, deliver=True, now=now, jobs_dir=jobs)
    assert ctx_wake == "[mx-mail:j-1]" and shown_wake == ""

    # Empty session id returns nothing.
    assert mailbox.for_session_hook("", "", None, None, now=now, jobs_dir=jobs) == ("", "")

    # Dekker guard: `told` appearing during deposit removes the message and skips `mailed`.
    make_meta(jobs / "raced", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-race", started=mailbox.iso(now), session=SESSION)
    (jobs / "raced" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=1\n")
    orig_deposit = mailbox.deposit

    def race_deposit(sid: str, m: dict) -> Path:
        p = orig_deposit(sid, m)
        (jobs / "raced" / "told").write_text("told\n")
        return p

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mailbox, "deposit", race_deposit)
        assert mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_A) == []
    assert not (jobs / "raced" / "mailed").exists()
    assert mailbox.remove_message(SESSION, "j-race") is False


def test_sweep_skips_only_failure_zero_unattended_unclaimed_call_and_expired(
    own_home: Path, tmp_path: Path
) -> None:
    jobs = tmp_path / "jobs"
    now = 1_800_000_000.0
    started = mailbox.iso(now - 20)

    # Hidden dir and plain file at jobs root.
    (jobs / ".outputs").mkdir(parents=True)
    (jobs / "stray").write_text("x")
    # Empty meta.
    (jobs / "empty").mkdir()
    (jobs / "empty" / "meta").write_text("")
    # Unclaimed call.
    make_meta(jobs / "unclaimed", job_id="j-c", call=1, started=started, session=SESSION)
    (jobs / "unclaimed" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=1\n")
    # Unattended agent.
    make_meta(jobs / "unattended", job_id="j-u", agent={"base": "claude", "unattended": True, "session": CONTEXT}, started=started, session=SESSION)
    (jobs / "unattended" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=1\n")
    # --only-failure exit 0 -> writes untold.
    make_meta(jobs / "only-ok", job_id="j-ok", only_failure=1, started=started, session=SESSION)
    (jobs / "only-ok" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=1\n")
    # --only-failure exit 3 that no session started -> writes nothing.
    make_meta(jobs / "only-bad", job_id="j-ob", only_failure=1, started=started, session="")
    (jobs / "only-bad" / "status").write_text(f"exit=3 ended={mailbox.iso(now)} secs=1\n")
    # Old kept job without status -> skipped.
    make_meta(jobs / "with-kept", job_id="j-k", started=started, session=SESSION)
    (jobs / "with-kept" / "kept").write_text("old\n")
    # Expired ended job, and a cut-off one that an older release left long ago -> skipped.
    ancient = mailbox.iso(now - mailbox.MAIL_TTL - 100)
    make_meta(jobs / "ancient-end", job_id="j-ae", started=ancient, session=SESSION)
    (jobs / "ancient-end" / "status").write_text(f"exit=0 ended={ancient} secs=1\n")
    make_meta(jobs / "ancient-cut", job_id=None, started=ancient, session=SESSION)
    # Already mailed -> skipped.
    make_meta(jobs / "already", job_id="j-al", started=started, session=SESSION)
    (jobs / "already" / "mailed").write_text("{}\n")
    # Unreadable status line -> skipped.
    make_meta(jobs / "bad-status", job_id="j-bs", started=started, session=SESSION)
    (jobs / "bad-status" / "status").write_text("nope\n")
    # Bad JSON in agent -> skipped if no session.
    make_meta(jobs / "bad-agent", job_id="j-ba", started=started, session="")
    (jobs / "bad-agent" / "meta").write_text((jobs / "bad-agent" / "meta").read_text().replace("agent=\n", "agent={bad\n"))

    assert mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_A) == []
    assert "only-failure" in (jobs / "only-ok" / "untold").read_text()
    assert not (jobs / "only-bad" / "untold").exists()
    assert not list((jobs / ".open").glob("[!.]*")), "none of them is looked at again"


def test_a_sweep_reads_the_jobs_whose_end_is_still_open_and_no_other(own_home: Path, tmp_path: Path) -> None:
    jobs, now = tmp_path / "jobs", 1_800_000_000.0
    started, status = mailbox.iso(now - 20), f"exit=1 ended={mailbox.iso(now)} secs=1\n"
    for n in range(30):
        make_meta(jobs / f"ended-{n}", job_id=f"e{n}", started=started)
        (jobs / f"ended-{n}/status").write_text(status)
    assert len(mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_A)) == 30
    make_meta(jobs / "ended-7/prev", job_id="replaced", started=started)
    make_meta(jobs / "removed", job_id="removed", started=started)
    shutil.rmtree(jobs / "removed")
    make_meta(jobs / "runs", pid=os.getpid(), born=f"{BOOT_A} {base_harness.began(os.getpid())}", job_id="runs", started=started)
    for told in (["replaced"], []):
        with jobs_read(jobs) as read:
            assert [m["id"] for m in mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_A)] == told
        assert read == {"runs"} | ({"ended-7", "removed"} if told else set())


def test_a_job_that_ran_for_months_is_told_as_cut_off(own_home: Path, tmp_path: Path) -> None:
    make_meta(tmp_path / "jobs/long", started=mailbox.iso(time.time() - 3 * mailbox.MAIL_TTL))
    assert [m["subject"] for m in mailbox.sweep_jobs(tmp_path / "jobs", current_boot=BOOT_B)] == ["Job long was cut off"]


def test_a_run_whose_name_a_new_one_takes_as_a_sweep_reads_it_is_told_by_the_next_and_the_new_one_is_not(
        own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs, due = tmp_path / "jobs", mailbox.job_needs_delivery
    make_meta(jobs / "build", job_id="old", started=mailbox.iso(time.time() - 20))
    (jobs / "build/status").write_text(f"exit=0 ended={mailbox.iso(time.time())} secs=9\n")

    def as_another_takes_the_name(run: Path, *rest: object, **how: object) -> object:
        said = due(run, *rest, **how)
        if not (jobs / "build/prev").exists():
            (jobs / "build/prev").mkdir()
            for name in ("meta", "status"):
                (jobs / "build" / name).rename(jobs / "build/prev" / name)
            make_meta(jobs / "build", job_id="new", pid=os.getpid(), born=f"{BOOT_B} {base_harness.began(os.getpid())}")
        return said

    monkeypatch.setattr(mailbox, "job_needs_delivery", as_another_takes_the_name)
    assert [[m["id"] for m in mailbox.sweep_jobs(jobs, current_boot=BOOT_B)] for _ in range(2)] == [[], ["old"]]
    assert not (jobs / "build/mailed").exists()


def test_a_status_that_comes_as_a_sweep_takes_a_run_for_cut_off_is_the_one_told(own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs, reason = tmp_path / "jobs", mailbox.cut_off_reason
    make_meta(jobs / "build", started=mailbox.iso(time.time() - 20))

    def as_the_status_follows(*of: object) -> str:
        (jobs / "build/status").write_text(f"exit=0 ended={mailbox.iso(time.time())} secs=9\n")
        return reason(*of)

    monkeypatch.setattr(mailbox, "cut_off_reason", as_the_status_follows)
    assert [[m["subject"] for m in mailbox.sweep_jobs(jobs, current_boot=BOOT_B)] for _ in range(2)] == [[], ["Job build ended with exit 0"]]


def test_a_run_no_note_names_is_found_once_a_boot_and_as_deliveries_start(own_home: Path, tmp_path: Path) -> None:
    jobs, now = tmp_path / "jobs", 1_800_000_000.0

    def by_an_older_job(name: str) -> None:
        make_meta(jobs / name, job_id=name, started=mailbox.iso(now - 20))
        (jobs / f".open/{name}.{name}").unlink()

    def swept(boot: str, **how: bool) -> list[str]:
        return [m["id"] for m in mailbox.sweep_jobs(jobs, now=now, current_boot=boot, **how)]

    by_an_older_job("first")
    assert swept(BOOT_A) == ["first"]
    by_an_older_job("second")
    assert (swept(BOOT_A), swept(BOOT_B)) == ([], ["second"])
    by_an_older_job("third")
    assert (swept(BOOT_B), swept(BOOT_B, whole=True)) == ([], ["third"])

    run = make_meta(jobs / "tells-itself", job_id=None, pid=os.getpid(), born=f"{BOOT_B} {base_harness.began(os.getpid())}").parent
    assert (swept(BOOT_B, whole=True), len(list((jobs / ".open").glob("*.tells-itself")))) == ([], 1)
    make_meta(run, job_id=None)
    (run / "status").write_text("exit=0 ended=2026-12-27T10:00:01+00:00 secs=1\n")
    assert (swept(BOOT_B), list((jobs / ".open").glob("*.tells-itself"))) == ([], []), "a job without an id told its end itself"


def test_session_wait_reasons_and_formatting_helpers(own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rec = make_record(SESSION, CONTEXT, held={"pid": 123, "began": "50", "pane": "%1", "context": CONTEXT, "last": 10.0})

    for state, expected in [("busy", "session is in a turn"), ("waiting", "session is waiting on a dialog"), ("idle", "waiting for next prompt or wake")]:
        live = base_harness.LiveSession(CONTEXT, own_home, "", pid=123, name="", state=state, updated=0, began="50")
        monkeypatch.setattr(mailbox, "live_sessions", lambda live=live: [live])
        assert mailbox.session_wait_reason(SESSION, False) == (rec["code"], expected)

    # Unrecorded live session matched by id.
    live_raw = base_harness.LiveSession("raw-sess", own_home, "", pid=456, name="", state="idle", updated=0, began="9")
    monkeypatch.setattr(mailbox, "live_sessions", lambda: [live_raw])
    assert mailbox.session_wait_reason("raw-sess", False) == (None, "waiting for next prompt or wake")

    # Formatting helpers: span, redact, said_command, parse_iso, boot_id, runner_lives without born.
    assert (mailbox.span(45), mailbox.span(300), mailbox.span(3600), mailbox.span(5400)) == ("45 s", "5 min", "1 h", "1 h 30 min")
    sha1 = "a" * 40
    secret = "sk4Hq9ZtW2mV7xLp3RfN8bYc6DgJ1aKe"
    assert mailbox.redact(f"{sha1} {secret}") == f"{sha1} [redacted]"
    assert mailbox.said_command({"call": "0", "as": "custom label", "cmd": "x"}) == "custom label"
    assert mailbox.said_command({"call": "1", "as": "", "cmd": "x" * 70}).endswith("\u2026")
    assert mailbox.parse_iso("not-a-date") == 0.0
    assert mailbox.boot_id() != ""
    monkeypatch.setattr(mailbox, "BOOT_ID_PATH", tmp_path / "missing")
    assert mailbox.boot_id() == ""

    # Legacy runner_lives without born checks /proc/<pid>/cmdline.
    fake_proc = tmp_path / "proc"
    (fake_proc / str(os.getpid())).mkdir(parents=True)
    (fake_proc / str(os.getpid()) / "cmdline").write_bytes(b"bash\0/bin/job\0__exec\0oldjob\0")
    assert mailbox.runner_lives({"pid": str(os.getpid()), "born": ""}, "oldjob", BOOT_A, proc_root=fake_proc) is True
    assert mailbox.runner_lives({"pid": "nope", "born": ""}, "oldjob", BOOT_A, proc_root=fake_proc) is False
    assert mailbox.runner_lives({"pid": str(os.getpid()), "born": ""}, "oldjob", BOOT_A, proc_root=tmp_path / "none") is False

    # stopped_at fallback when stopped file is plain/corrupt, and remove_message deletes + cleans empty dir.
    mailbox.mail_root().mkdir(parents=True, exist_ok=True)
    mailbox.stopped_file().write_text("plain")
    assert mailbox.stopped_at() is not None
    mailbox.stopped_file().unlink()
    assert mailbox.stopped_at() is None
    mailbox.deposit(SESSION, msg("rm-me", about="job:rm", body="bye"))
    assert mailbox.remove_message(SESSION, "rm-me") is True
    assert not mailbox.mail_dir(SESSION).exists()
    # Non-existent dir in list_messages, missing transcript in seen_in_transcripts, waiting_mail with missing dirs.
    assert mailbox.list_messages([tmp_path / "nope"]) == []
    assert mailbox.clear_delivered([tmp_path / "nope"], []) == []
    assert mailbox.transcripts_of_session(None, None) == []
    assert mailbox.cut_off_reason(tmp_path / "no-tmux", {"born": f"{BOOT_B} 1"}, BOOT_B) == "its runner died"
    assert mailbox.seen_in_transcripts([tmp_path / "nope"], ["x"]) == set()
    assert mailbox.seen_in_transcripts([tmp_path / "nope"], []) == set()
    assert mailbox.sweep_jobs(tmp_path / "no-jobs") == []
    assert mailbox.expire_mail(jobs_dir=tmp_path / "no-jobs") == []
    assert mailbox.waiting_mail(tmp_path / "no-jobs")["waiting"] == []
    assert mailbox.jobs_root().name == "jobs"
    assert mailbox.note_job_expired(tmp_path / "no-jobs", msg("x", about="job:none"), 100.0) is None
    # Non-dict / non-valid json in load_message.
    bad = tmp_path / "bad.json"
    bad.write_text("[]")
    assert mailbox.load_message(bad) is None
    # waiting_mail skips hidden/plain/unparseable/non-due entries and reports cut-off not yet mailed.
    jdir = tmp_path / "wm-jobs"
    (jdir / ".hidden").mkdir(parents=True)
    (jdir / "empty").mkdir()
    make_meta(jdir / "cut-wait", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-cw", started=mailbox.iso(1000.0), session=SESSION)
    make_meta(jdir / "done-ok", pid=DEAD_PID, born=f"{BOOT_A} 1", job_id="j-do", started=mailbox.iso(1000.0), session=SESSION)
    (jdir / "done-ok" / "mailed").write_text("{}\n")
    # Also test waiting_mail before mail_root exists.
    import shutil
    shutil.rmtree(mailbox.mail_root(), ignore_errors=True)
    assert mailbox.expire_mail(jobs_dir=jdir) == []
    w0 = mailbox.waiting_mail(jdir, now=1010.0, current_boot=BOOT_B)["waiting"]
    assert [(x["job"], x["why"]) for x in w0] == [("cut-wait", "cut off, not yet mailed")]
    mailbox.mail_root().mkdir(parents=True, exist_ok=True)
    (mailbox.mail_root() / "stray-file").write_text("x")
    w = mailbox.waiting_mail(jdir, now=1010.0, current_boot=BOOT_B)["waiting"]
    assert [(x["job"], x["why"]) for x in w] == [("cut-wait", "cut off, not yet mailed")]
    # Non-job mail in waiting_mail, plus legacy job: about without `job ` sender.
    mailbox.deposit(SESSION, msg("peer-1", about="", sender="session x", body="hi", at=1005.0))
    w2 = mailbox.waiting_mail(jdir, now=1010.0, current_boot=BOOT_B)["waiting"]
    assert any(x["job"] is None and x["where"] == "mailbox" for x in w2)
    assert mailbox.job_name_of({"from": "", "about": "job:legacy"}) == "legacy"
    assert mailbox.job_name_of({"from": "", "about": ""}) is None
    # is_unread returns False when no mailbox exists, and clears via unrecorded context transcript.
    assert mailbox.is_unread("no-such-session", "m1") is False
    claude_dir = own_home / ".claude" / "projects" / "proj"
    claude_dir.mkdir(parents=True, exist_ok=True)
    raw_t = claude_dir / "unrec-ctx.jsonl"
    raw_t.write_text("[mx-mail:u-1]\n")
    mailbox.deposit("unrec-ctx", msg("u-1", about="job:u-1", sender="job u", body="done", at=1005.0))
    assert mailbox.is_unread("unrec-ctx", "u-1", "unrec-ctx") is False
    assert not mailbox.mail_dir("unrec-ctx").exists()
    # clear_delivered handles a folder disappearing between listing and locking, and skips if replaced concurrently.
    mailbox.deposit(SESSION, msg("r-1", about="job:r-1", sender="job r", body="v1", at=1005.0))
    t_clear = tmp_path / "clear.jsonl"
    t_clear.write_text("[mx-mail:r-1]\n")
    orig_locked = mailbox.locked_dir

    @mailbox.contextmanager
    def replace_before_lock(folder: Path):
        if folder == mailbox.mail_dir(SESSION):
            (folder / "about-job%3Ar-1.json").write_text(json.dumps(msg("r-1:again:beef", about="job:r-1", sender="job r", body="v2", at=1006.0)))
        with orig_locked(folder):
            yield

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mailbox, "locked_dir", replace_before_lock)
        mailbox.clear_delivered([mailbox.mail_dir(SESSION)], [t_clear])
    assert any(m["id"] == "r-1:again:beef" for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)]))

    @mailbox.contextmanager
    def vanish_dir(_folder: Path):
        yield

    shutil.rmtree(mailbox.mail_dir(SESSION), ignore_errors=True)
    mailbox.deposit(SESSION, msg("v-1", about="job:v-1", sender="job v", body="v1", at=1005.0))
    t_vanish = tmp_path / "vanish.jsonl"
    t_vanish.write_text("[mx-mail:v-1]\n")
    orig_seen = mailbox.seen_in_transcripts

    def vanish_during_seen(ts, ids):
        res = orig_seen(ts, ids)
        shutil.rmtree(mailbox.mail_dir(SESSION), ignore_errors=True)
        return res

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(mailbox, "seen_in_transcripts", vanish_during_seen)
        assert mailbox.clear_delivered([mailbox.mail_dir(SESSION)], [t_vanish]) == []
    # deliver_job_end returns False when already mailed or stopped.
    make_meta(jdir / "stopped-job", pid=DEAD_PID, born=f"{BOOT_B} 1", job_id="j-sj", started=mailbox.iso(1000.0), session=SESSION)
    mailbox.stop_deliveries()
    assert mailbox.deliver_job_end(jdir / "stopped-job", SESSION, msg("j-sj"), 1010.0)[0] is False
    mailbox.start_deliveries()
    assert mailbox.deliver_job_end(jdir / "done-ok", SESSION, msg("j-do"), 1010.0) == (False, "already mailed")
    # seen_in_transcripts stops after the first transcript once all wanted ids are found.
    t_first = tmp_path / "first.jsonl"
    t_first.write_text("[mx-mail:id1]\n")
    class ShouldNotRead:
        def read_bytes(self) -> bytes:
            raise AssertionError("second transcript should not be read after all ids are found")
    assert mailbox.seen_in_transcripts([t_first, ShouldNotRead()], ["id1"]) == {"id1"}
    # waiting_mail reports `not yet mailed` for an ended job when not stopped.
    make_meta(jdir / "end-wait", pid=DEAD_PID, born=f"{BOOT_B} 1", job_id="j-ew", started=mailbox.iso(1000.0), session=SESSION)
    (jdir / "end-wait" / "status").write_text(f"exit=0 ended={mailbox.iso(1005.0)} secs=5\n")
    w3 = mailbox.waiting_mail(jdir, now=1010.0, current_boot=BOOT_B)["waiting"]
    assert any(x["job"] == "end-wait" and x["why"] == "not yet mailed" for x in w3)


def test_unmailed_end_in_prev_is_listed_and_swept_when_name_is_reused(own_home: Path, tmp_path: Path) -> None:
    """When a job name is reused while deliveries are stopped, the retired run in `prev/` is still listed and swept."""
    jobs = tmp_path / "jobs"
    now = 1_800_000_020.0
    make_record(SESSION, CONTEXT)
    # First run failed while deliveries were stopped, then a second run of `build` retired it into `build/prev/`.
    make_meta(jobs / "build" / "prev", pid=DEAD_PID, born=f"{BOOT_A} 10", job_id="jid-prev", started=mailbox.iso(now - 20), session=SESSION)
    (jobs / "build" / "prev" / "status").write_text(f"exit=1 ended={mailbox.iso(now - 10)} secs=10\n")
    make_meta(jobs / "build", pid=DEAD_PID, born=f"{BOOT_A} 20", job_id="jid-cur", started=mailbox.iso(now - 5), session=SESSION)
    (jobs / "build" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=5\n")

    mailbox.stop_deliveries(now=now)
    waiting = mailbox.waiting_mail(jobs, now=now, current_boot=BOOT_A)["waiting"]
    assert [(w["job"], w["id"], w["why"]) for w in waiting] == [
        ("build", "jid-prev", "deliveries stopped"),
        ("build", "jid-cur", "deliveries stopped"),
    ]
    mailbox.start_deliveries()
    delivered = mailbox.sweep_jobs(jobs, now=now, current_boot=BOOT_A)
    assert [m["id"] for m in delivered] == ["jid-prev", "jid-cur"]
    assert all(m["from"] == "job build" for m in delivered)
    assert [m["id"] for _, m in mailbox.list_messages([mailbox.mail_dir(SESSION)])] == ["jid-prev", "jid-cur"]


def test_sweep_skips_ended_job_while_runner_lives_and_clears_reminder_on_untold(own_home: Path, tmp_path: Path) -> None:
    """A sweep waits for a live runner to finish writing `untold`, and removes any unread reminder when it writes `untold`."""
    jobs = tmp_path / "jobs"
    now = 1_800_000_020.0
    boot = mailbox.boot_id() or BOOT_A
    my_ticks = base_harness.began(os.getpid())
    # Live runner wrote `status` but hasn't written `untold` yet: sweep must skip it.
    make_meta(jobs / "live-end", pid=os.getpid(), born=f"{boot} {my_ticks}", job_id="jid-live", started=mailbox.iso(now - 5), session=SESSION)
    (jobs / "live-end" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=5\n")
    assert mailbox.sweep_jobs(jobs, now=now, current_boot=boot) == []
    assert not (jobs / "live-end" / "mailed").exists()

    # Dead runner for `--only-failure` exit 0 with an unread reminder: sweep marks `untold` and removes the reminder.
    make_meta(jobs / "only-ok", pid=DEAD_PID, born=f"{boot} 1", job_id="jid-of", started=mailbox.iso(now - 600), session=SESSION, only_failure=1)
    (jobs / "only-ok" / "status").write_text(f"exit=0 ended={mailbox.iso(now)} secs=600\n")
    mailbox.deposit(SESSION, msg("jid-of:remind:300", about="job:jid-of", sender="job only-ok", body="still running", at=now - 300))
    assert mailbox.sweep_jobs(jobs, now=now, current_boot=boot) == []
    assert (jobs / "only-ok" / "untold").exists()
    assert mailbox.list_messages([mailbox.mail_dir(SESSION)]) == []


def test_prompt_hook_still_emits_mark_for_already_pasted_wake_when_stopped(own_home: Path, tmp_path: Path) -> None:
    """If `job mail stop` runs after a wake was pasted into the prompt, the prompt hook still emits its mark to prevent a repeat."""
    jobs = tmp_path / "jobs"
    rec = make_record(SESSION, CONTEXT)
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("")
    body = "Job build ended with exit 0 after 5 s."
    mailbox.deposit(SESSION, msg("jid-stop-1", about="job:jid-stop-1", body=body, at=1000.0))
    mailbox.deposit(SESSION, msg("jid-stop-2", about="job:jid-stop-2", body="Job lint ended with exit 0.", at=1001.0))
    mailbox.stop_deliveries()

    # Unrelated prompt or turn end while stopped delivers nothing.
    assert mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, prompt="", now=1010.0, jobs_dir=jobs) == ("", "")
    assert mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, prompt="hello", now=1010.0, jobs_dir=jobs) == ("", "")
    # Prompt holding an already-pasted wake emits only its mark so `job mail start` will not deliver it a second time.
    ctx, _ = mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, prompt=body, now=1010.0, jobs_dir=jobs)
    assert ctx == "[mx-mail:jid-stop-1]"
    assert mailbox.remove_job_mail(SESSION, "jid-stop-1") is True
    assert mailbox.remove_job_mail(SESSION, "jid-stop-2") is True


def test_tool_hook_delivers_once_per_process_until_transcript_flushes_and_cleans_markers(own_home: Path, tmp_path: Path) -> None:
    """`for_tool_hook` delivers unread mail between steps, prevents double delivery inside one process while the
    transcript flush is in flight, still delivers after a restart or on the next prompt if unflushed, and removes
    `.given-*` markers once all unread messages clear."""
    jobs = tmp_path / "jobs"
    rec = make_record(SESSION, CONTEXT)
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("")

    # No mailbox yet -> empty.
    assert mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(100, "10")) == ""

    mailbox.deposit(SESSION, msg("jid-step-1", about="job:jid-step-1", body="Job build ended with exit 0.", at=1000.0))
    mailbox.deposit(SESSION, msg("jid-step-2", about="job:jid-step-2", body="Job lint ended with exit 0.", at=1001.0))

    # Stopped -> empty.
    mailbox.stop_deliveries()
    assert mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(100, "10")) == ""
    mailbox.start_deliveries()

    # Without holder, delivers directly.
    plain = mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec)
    assert "[mx-mail:jid-step-1]" in plain and "[mx-mail:jid-step-2]" in plain

    # With holder, first step delivers both, second rapid step and turn-end before transcript flush deliver nothing.
    first = mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(100, "10"))
    assert "[mx-mail:jid-step-1]" in first and "[mx-mail:jid-step-2]" in first
    assert mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(100, "10")) == ""
    assert mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, now=1010.0, jobs_dir=jobs, holder=(100, "10")) == ("", "")

    # Next prompt (holder=None) or a new process (different holder) still delivers if the transcript never flushed.
    prompt_ctx, _ = mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, prompt="next", now=1011.0, jobs_dir=jobs)
    assert "[mx-mail:jid-step-1]" in prompt_ctx
    turn_end_new, _ = mailbox.for_session_hook(SESSION, CONTEXT, transcript, rec, now=1012.0, jobs_dir=jobs, holder=(150, "15"))
    assert "[mx-mail:jid-step-1]" in turn_end_new
    restarted = mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(200, "20"))
    assert "[mx-mail:jid-step-1]" in restarted

    # Clearing one message leaves the other and keeps the folder until empty.
    transcript.write_text("[mx-mail:jid-step-1]\n")
    assert mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(100, "10")) == ""
    assert mailbox.mail_dir(SESSION).is_dir()

    # Once all messages are in the transcript, the folder and all `.given-*` markers are removed.
    transcript.write_text("[mx-mail:jid-step-1]\n[mx-mail:jid-step-2]\n")
    assert mailbox.for_tool_hook(SESSION, CONTEXT, transcript, rec, holder=(100, "10")) == ""
    assert not mailbox.mail_dir(SESSION).exists()


def test_restart_cut_off_and_pre_process_ends_do_not_wake_while_live_boot_runner_death_wakes(
    own_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reboot cut-offs, jobs ended before the target session's current process started, and same-boot
    cut-offs swept during the session's own SessionStart get `wake=False` and wake nobody; a runner that dies on
    this boot beside an already-open session (even one resumed after the job started) still wakes it, and an end
    within the same integer second after `proc_start` preserves sub-second mtime and still wakes."""
    jobs = tmp_path / "jobs"
    pid = os.getpid()
    ticks = base_harness.began(pid)
    proc_start = mailbox.opened(pid)
    assert proc_start > 0

    # Session A: live held process in record. Session B: stale held pid, found via live_sessions + contexts.
    sess_a = "y6m6w6kymk7k779w"
    sess_b = "fkmrtwxy24679fkm"
    sess_c = "m24679fkmrtwxy24"
    rec_a = make_record(sess_a, "ctx-a", held={"pid": pid, "began": ticks, "pane": "%1", "context": "ctx-a", "last": proc_start})
    make_record(sess_b, "ctx-b", held={"pid": DEAD_PID, "began": "1", "pane": "%2", "context": "ctx-b", "last": proc_start - 100})
    live_b = base_harness.LiveSession("ctx-b", own_home, "", pid=pid, name="", state="idle", updated=0, began=ticks)
    monkeypatch.setattr(mailbox, "live_sessions", lambda: [live_b])
    assert abs(mailbox.session_process_started_at(sess_a) - proc_start) < 1.0
    assert abs(mailbox.session_process_started_at(sess_b, {"session": "ctx-b-alt"}) - proc_start) < 1.0
    assert mailbox.session_process_started_at(sess_c) is None

    now = proc_start + 30.0
    # 1. Reboot cut-off (born on BOOT_A, sweeping on BOOT_B) -> wake=False, no wake_fn call.
    make_meta(jobs / "reboot-a", pid=DEAD_PID, born=f"{BOOT_A} 10", job_id="jid-reb-a", started=mailbox.iso(proc_start - 60), session=sess_a)
    make_meta(jobs / "reboot-b", pid=DEAD_PID, born=f"{BOOT_A} 10", job_id="jid-reb-b", started=mailbox.iso(proc_start - 60), session=sess_b)
    # 2. Ended before session A's current process started -> wake=False, no wake_fn call.
    make_meta(jobs / "old-end", pid=DEAD_PID, born=f"{BOOT_B} 10", job_id="jid-old-end", started=mailbox.iso(proc_start - 50), session=sess_a)
    (jobs / "old-end" / "status").write_text(f"exit=0 ended={mailbox.iso(proc_start - 20)} secs=30\n")
    # 3. Same-boot runner death for a long job started before session A resumed -> still wakes when swept by another session.
    make_meta(jobs / "resumed-cut", pid=DEAD_PID, born=f"{BOOT_B} 10", job_id="jid-resumed-cut", started=mailbox.iso(proc_start - 40), session=sess_a)
    # 4. Ended after session B's process started -> wake=True, wakes B.
    make_meta(jobs / "live-end", pid=DEAD_PID, born=f"{BOOT_B} 10", job_id="jid-live-end", started=mailbox.iso(proc_start + 5), session=sess_b)
    (jobs / "live-end" / "status").write_text(f"exit=0 ended={mailbox.iso(proc_start + 10)} secs=5\n")

    woken: list[tuple[str, str]] = []
    delivered = mailbox.sweep_jobs(
        jobs, now=now, current_boot=BOOT_B, wake_fn=lambda target, _a, m: woken.append((target, m["id"]))
    )
    by_id = {m["id"]: m for m in delivered}
    assert by_id["jid-reb-a"]["wake"] is False
    assert by_id["jid-reb-b"]["wake"] is False
    assert by_id["jid-old-end"]["wake"] is False
    assert by_id["jid-resumed-cut"]["wake"] is True
    assert by_id["jid-live-end"]["wake"] is True
    assert sorted(woken) == sorted([(sess_a, "jid-resumed-cut"), (sess_b, "jid-live-end")])

    # Same-boot cut-off already dead when session A opens (`SessionStart`, `deliver=False`) gets `wake=False`.
    make_meta(jobs / "start-cut", pid=DEAD_PID, born=f"{mailbox.boot_id()} 10", job_id="jid-start-cut", started=mailbox.iso(proc_start - 30), session=sess_a)
    start_woken: list[str] = []
    ctx, shown = mailbox.for_session_hook(
        sess_a, "ctx-a", None, rec_a, deliver=False, now=now + 1, jobs_dir=jobs,
        wake_fn=lambda target, _a, m: start_woken.append(m["id"]),
    )
    assert ctx == "" and "Job start-cut was cut off" in shown and start_woken == []
    stored_start = next(m for _, m in mailbox.list_messages([mailbox.mail_dir(sess_a)]) if m["id"] == "jid-start-cut")
    assert stored_start["wake"] is False

    # Job ending 0.9 s after `proc_start` within the same integer second (`ended=` truncated to whole seconds,
    # `status` mtime sub-second) still wakes.
    fixed_start = 1_800_000_000.05
    with monkeypatch.context() as mp:
        mp.setattr(mailbox, "opened", lambda _p: fixed_start)
        make_meta(jobs / "subsec-end", pid=DEAD_PID, born=f"{BOOT_B} 10", job_id="jid-subsec", started=mailbox.iso(fixed_start), session=sess_a)
        st = jobs / "subsec-end" / "status"
        st.write_text(f"exit=0 ended={mailbox.iso(1_800_000_000.0)} secs=0\n")
        os.utime(st, (fixed_start + 0.9, fixed_start + 0.9))
        subsec_woken: list[str] = []
        subsec_del = mailbox.sweep_jobs(
            jobs, now=fixed_start + 2.0, current_boot=BOOT_B, wake_fn=lambda _t, _a, m: subsec_woken.append(m["id"])
        )
    assert [m["id"] for m in subsec_del] == ["jid-subsec"]
    assert subsec_del[0]["wake"] is True and subsec_woken == ["jid-subsec"]

    # Explicit `job mail again` stamps `at=now` and `wake=True` even for an old ended job.
    resent = mailbox.mail_again("old-end", jobs, now=now, current_boot=BOOT_B)
    assert resent["at"] == now and resent["wake"] is True


