"""Fast checks of trouble-bench's judging, machine-crowding detection, formatting, and limit refusal."""

import json
from pathlib import Path

import pytest

from check import bin_module

tb = bin_module("trouble-bench", "trouble_bench", Path(__file__).resolve().parent)


def test_silences_merges_unanswered_asks_and_marks_trailing_gap_only_past_limit() -> None:
    asks = [
        (0.0, 0.1, True),
        (0.3, 1.3, False),
        (1.4, 2.5, False),
        (2.6, 4.0, True),
        (4.2, 8.2, False),
    ]
    got = tb.silences(asks, most=3.0)
    assert [(round(r.start, 1), round(r.end, 1), r.done) for r in got] == [
        (0.0, 0.1, True),
        (0.3, 4.0, True),
        (4.2, 8.2, False),
    ]
    # A probe started just before the window ended is not an outage.
    boundary = tb.silences([(0.0, 0.1, True), (5.0, 5.02, False)], most=3.0)
    assert boundary[-1].done is True
    assert tb.mark(boundary, 3.0) == "held"


def test_crowded_detects_foreign_work_and_ignores_bench_own_busy_load() -> None:
    # Bench's own busy spinners saturate pinned cores: idle is 0, but foreign is ~0.
    own_load = [tb.Machine(0.0, 1.0, idle=0.0, foreign=0.1), tb.Machine(1.0, 2.0, idle=0.0, foreign=0.2)]
    assert tb.crowded(0.0, 2.0, own_load, cores=4) is False

    # Other work saturates pinned cores (> 1 of 4 cores foreign, < 1 core idle) for over half the span.
    other_work = [
        tb.Machine(0.0, 0.4, idle=2.0, foreign=0.2),
        tb.Machine(0.4, 1.6, idle=0.2, foreign=2.5),
        tb.Machine(1.6, 2.0, idle=2.0, foreign=0.2),
    ]
    assert tb.crowded(0.0, 2.0, other_work, cores=4) is True

    # Other work uses > 1 core, but pinned cores still have > 1 core idle: not crowded.
    plenty_idle = [tb.Machine(0.0, 2.0, idle=1.5, foreign=1.5)]
    assert tb.crowded(0.0, 2.0, plenty_idle, cores=4) is False

    # Low host memory also marks a span crowded so memory-pressure slowdowns are untold, not broke.
    low_mem = [tb.Machine(0.0, 2.0, idle=3.0, foreign=0.1, avail_mb=700.0)]
    assert tb.crowded(0.0, 2.0, low_mem, cores=4) is True


def test_mark_separates_held_broke_and_untold() -> None:
    assert tb.mark([tb.Reading(0, 0.4), tb.Reading(1, 1.9)], 1.0) == "held"
    assert tb.mark([tb.Reading(0, 0.4), tb.Reading(1, 2.5, crowded=False)], 1.0) == "broke"
    assert tb.mark([tb.Reading(0, 0.4), tb.Reading(1, 2.5, crowded=True)], 1.0) == "untold"
    assert tb.mark([tb.Reading(0, 10.0, done=False, crowded=False)], 1.0) == "broke"
    assert tb.mark([tb.Reading(0, 10.0, done=False, crowded=True)], 1.0) == "untold"
    # One uncrowded breach still breaks the check even if another breach was crowded.
    assert tb.mark([tb.Reading(0, 2.0, crowded=True), tb.Reading(2, 4.0, crowded=False)], 1.0) == "broke"


def test_named_filters_ordinary_and_expected_log_lines() -> None:
    log = "\n".join([
        "container-hub on /tmp/hub.sock, at http://127.0.0.1:8377/, state in /tmp/state",
        "running again: container-hub changed on disk",
        "peer far did not answer in time",
        "starting from nothing: what the hub last read is not to be read (KeyError: 'context')",
        "",
    ])
    assert tb.named(log, r"\bfar\b") == [
        "starting from nothing: what the hub last read is not to be read (KeyError: 'context')"
    ]
    assert tb.named(log, r"\bfar\b|starting from nothing") == []
    kept_short_expects = tb.TROUBLES["kept-short"].expects
    assert tb.named("letting go of kept unit abc: KeyError: 'context'\n", kept_short_expects) == []
    assert tb.named(log, kept_short_expects) == [
        "peer far did not answer in time",
        "starting from nothing: what the hub last read is not to be read (KeyError: 'context')",
    ]


def test_misled_flags_lost_doubled_and_wrongly_failed_prompts() -> None:
    pane = "prompt-ok\nprompt-dup\nprompt-dup\nprompt-arrived-failed\n"
    sent = {
        "prompt-ok": "ok",
        "prompt-dup": "ok",
        "prompt-arrived-failed": "failed",
        "prompt-lost": "ok",
        "prompt-honest-fail": "failed",
    }
    issues = tb.misled(sent, pane)
    assert len(issues) == 3
    assert any("prompt-dup" in s and "2 times" in s for s in issues)
    assert any("prompt-arrived-failed" in s and "failed and had arrived" in s for s in issues)
    assert any("prompt-lost" in s and "never arrived" in s for s in issues)


def test_prompt_attempt_retries_do_not_collide_in_misled() -> None:
    base = "prompt 921264-1"
    attempts = [tb.prompt_attempt(base, i) for i in (0, 1, 10)]
    sent = {attempts[0]: "failed", attempts[1]: "failed", attempts[2]: "ok"}
    assert tb.misled(sent, f"{attempts[2]}\n") == []
    assert tb.misled(sent, f"{attempts[0]}\n{attempts[2]}\n") == [
        f"{attempts[0]!r} was said to have failed and had arrived"
    ]
    for i, a in enumerate(attempts):
        for j, b in enumerate(attempts):
            if i != j:
                assert a not in b


def test_judged_and_verdicts_apply_away_slack_and_property_precedence() -> None:
    # A trouble taking the hub away gives acts +3 s (4 s total) while keeping silences at 3 s.
    away_row = tb.judged(
        tb.Row(
            name="code",
            readings={
                "fresh": [tb.Reading(0.0, 3.2)],
                "api": [tb.Reading(0.0, 2.8)],
            },
        ),
        away=True,
    )
    assert away_row.marks["fresh"] == "held"
    assert away_row.marks["api"] == "held"

    # Same 3.2 s without away breaks P1, and rest > 1% breaks P6.
    calm_row = tb.judged(
        tb.Row(
            name="calm",
            readings={"fresh": [tb.Reading(0.0, 3.2, crowded=True)], "click": [tb.Reading(0.0, 0.2)]},
            rest=0.025,
        ),
        away=False,
    )
    assert calm_row.marks["fresh"] == "untold"
    assert calm_row.marks["rest"] == "broke"
    assert tb.verdicts([away_row.marks, calm_row.marks]) == {
        "P1": "untold",
        "P3": "held",
        "P5": "held",
        "P6": "broke",
        "P7": "held",
    }


def test_table_plain_formats_marks_and_unfinished_readings() -> None:
    row = tb.judged(
        tb.Row(
            name="peer-silent",
            readings={"fresh": [tb.Reading(0.0, 10.0, done=False)], "click": [tb.Reading(0.0, 0.3)]},
            cpu=0.12,
            mb=84.4,
            log=["unexpected error"],
        ),
        away=False,
    )
    tsv = tb.table([row], plain=True).splitlines()
    assert tsv[0].split("\t")[0] == "trouble"
    cols = tsv[1].split("\t")
    assert cols[0] == "peer-silent"
    assert cols[1] == ">10.0✗"
    assert cols[3] == "0.3"
    assert cols[-1] == "1✗"


def test_verify_limits_enforces_quota_memory_swap_and_pinning(tmp_path: Path) -> None:
    cg = tmp_path / "run.scope"
    cg.mkdir()
    (cg / "cgroup.procs").write_text("")
    (cg / "cpu.max").write_text("400000 100000\n")
    (cg / "memory.max").write_text("4294967296\n")
    (cg / "memory.swap.max").write_text("0\n")

    assert tb.verify_limits(cg, cores=4, affinity={0, 1, 2, 3}) == cg

    with pytest.raises(SystemExit, match="not pinned"):
        tb.verify_limits(cg, cores=4, affinity={0, 1, 2, 3, 4})

    (cg / "memory.swap.max").write_text("max\n")
    with pytest.raises(SystemExit, match="MemoryMax/MemorySwapMax=0"):
        tb.verify_limits(cg, cores=4, affinity={0, 1, 2, 3})
    (cg / "memory.swap.max").write_text("0\n")

    (cg / "memory.max").write_text("max\n")
    with pytest.raises(SystemExit, match="MemoryMax/MemorySwapMax=0"):
        tb.verify_limits(cg, cores=4, affinity={0, 1, 2, 3})
    (cg / "memory.max").write_text("4294967296\n")

    (cg / "cpu.max").write_text("max 100000\n")
    with pytest.raises(SystemExit, match="CPUQuota"):
        tb.verify_limits(cg, cores=4, affinity={0, 1, 2, 3})

    with pytest.raises(SystemExit, match="--cores must be at least 1"):
        tb.enter_scope(tb.Args(cores=0))


def test_memory_parsing_defaults_and_available_headroom_gate() -> None:
    assert tb.parse_bytes("4G") == 4 * 1024**3
    assert tb.parse_bytes("7G") == 7 * 1024**3
    assert tb.parse_bytes("512M") == 512 * 1024**2
    with pytest.raises(SystemExit, match="invalid --memory"):
        tb.parse_bytes("lots")

    assert tb.effective_memory(tb.Args(short=True)) == "4G"
    assert tb.effective_memory(tb.Args(short=False)) == "7G"
    assert tb.effective_memory(tb.Args(short=True, memory="2G")) == "2G"

    assert tb.effective_tabs(tb.Args(short=True)) == 4
    assert tb.effective_tabs(tb.Args(short=False)) == 10
    assert tb.effective_tabs(tb.Args(short=True, tabs=6)) == 6

    # Requires limit + 1 GB available.
    tb.check_available_memory("4G", available=5 * 1024**3)
    with pytest.raises(SystemExit, match="need 5.0 GB"):
        tb.check_available_memory("4G", available=4 * 1024**3 + 512 * 1024**2)


def test_escaped_processes_flags_any_process_outside_browser_cgroup() -> None:
    expected = "user.slice/user-1001.slice/user@1001.service/app.slice/run-1.scope/trouble-10/browser"
    contained = {
        100: ("node", expected),
        101: ("chromium", expected),
        102: ("chromium", expected + "/child"),
    }
    assert tb.escaped_processes(expected, contained) == {}

    escaped = {
        **contained,
        200: ("chromium", "user.slice/user-1001.slice/user@1001.service/app.slice/app-org.chromium.Chromium-200.scope"),
    }
    assert tb.escaped_processes(expected, escaped) == {
        200: ("chromium", "user.slice/user-1001.slice/user@1001.service/app.slice/app-org.chromium.Chromium-200.scope")
    }


def test_parse_oom_kills_and_atomic_checkpoint(tmp_path: Path) -> None:
    events = "low 0\nhigh 12\nmax 3\noom 2\noom_kill 4\noom_group_kill 0\n"
    assert tb.parse_oom_kills(events) == 4
    assert tb.parse_oom_kills("low 0\nhigh 0\n") == 0

    row = tb.judged(tb.Row(name="calm", readings={"fresh": [tb.Reading(0.0, 0.5)]}), away=False)
    out = tmp_path / "sub" / "run.json"
    tb.write_json(out, tb.payload([row], "abc1234", 12.34, stopped="", cores=4))
    assert list(out.parent.iterdir()) == [out]
    written = json.loads(out.read_text())
    assert written["commit"] == "abc1234"
    assert written["cores"] == 4
    assert written["stopped"] == ""
    assert [t["name"] for t in written["troubles"]] == ["calm"]


def test_report_names_stopped_reason_and_remaining_troubles() -> None:
    done = tb.judged(tb.Row(name="calm", readings={"fresh": [tb.Reading(0.0, 0.4)]}), away=False)
    died = tb.judged(tb.Row(name="peer-silent", stopped="the work: RuntimeError: browser died (oom_kill)"), away=False)
    text = tb.report(
        [done, died],
        "abc1234",
        42.0,
        plain=True,
        stopped="machine short of memory (0.6 GB available, need 1.0 GB headroom)",
        planned=["calm", "peer-silent", "unread+code", "busy+writing"],
    )
    assert "peer-silent: the work: RuntimeError: browser died (oom_kill)" in text
    assert "stopped early: machine short of memory" in text
    assert "2 of 4 troubles run" in text
    assert "remaining: tests/container-hub/trouble-bench --only unread+code busy+writing" in text


def test_machine_full_stops_on_sustained_memory_shortage_or_foreign_crowding() -> None:
    # Healthy machine and bench's own busy spinners (idle=0, foreign ~0) never trigger.
    own_busy = [tb.Machine(i * 0.5, (i + 1) * 0.5, idle=0.0, foreign=0.1, avail_mb=2048.0) for i in range(12)]
    assert tb.machine_full(own_busy, cores=4) is None

    # A brief 2 s foreign CPU spike does not stop the run.
    brief_spike = [
        tb.Machine(0.0, 0.5, idle=2.5, foreign=0.1, avail_mb=2048.0),
        *[tb.Machine(0.5 + i * 0.5, 1.0 + i * 0.5, idle=0.1, foreign=2.8, avail_mb=2048.0) for i in range(4)],
    ]
    assert tb.machine_full(brief_spike, cores=4) is None

    # Sustained 5 s foreign crowding stops and names pinned core share.
    sustained_crowded = [
        tb.Machine(0.0, 0.5, idle=2.5, foreign=0.1, avail_mb=2048.0),
        *[tb.Machine(0.5 + i * 0.5, 1.0 + i * 0.5, idle=0.2, foreign=2.6, avail_mb=2048.0) for i in range(10)],
    ]
    reason = tb.machine_full(sustained_crowded, cores=4)
    assert reason is not None and "busy with other work" in reason and "2.6 of 4" in reason

    # A single low-memory sample does not stop; >= 1 s sustained low memory does.
    one_dip = [tb.Machine(0.0, 0.5, idle=3.0, foreign=0.1, avail_mb=2048.0), tb.Machine(0.5, 1.0, idle=3.0, foreign=0.1, avail_mb=700.0)]
    assert tb.machine_full(one_dip, cores=4) is None
    two_low = [
        tb.Machine(0.0, 0.5, idle=3.0, foreign=0.1, avail_mb=700.0),
        tb.Machine(0.5, 1.0, idle=3.0, foreign=0.1, avail_mb=614.4),
    ]
    mem_reason = tb.machine_full(two_low, cores=4)
    assert mem_reason is not None and "short of memory" in mem_reason and "0.6 GB" in mem_reason

    assert tb.memory_short_now(available_bytes=int(1.2 * 2**30)) is None
    assert tb.memory_short_now(available_bytes=int(0.8 * 2**30)) is not None

    # Machine-stopped trouble marks log untold (exit 3), not broke (exit 1), unless hub logged an error.
    stopped_clean = tb.judged(tb.Row(name="calm", stopped=mem_reason), away=False, machine_stopped=True)
    assert stopped_clean.marks["log"] == "untold"
    stopped_with_err = tb.judged(tb.Row(name="calm", stopped=mem_reason, log=["hub error"]), away=False, machine_stopped=True)
    assert stopped_with_err.marks["log"] == "broke"


def test_effective_rounds_and_detach_hardlink_protects_original(tmp_path: Path) -> None:
    assert tb.effective_rounds(tb.Args(short=True)) == 2
    assert tb.effective_rounds(tb.Args(short=False)) == 3
    assert tb.effective_rounds(tb.Args(short=True, rounds=5)) == 5

    built = tmp_path / "built.jsonl"
    staged = tmp_path / "staged.jsonl"
    built.write_text("line1\n")
    staged.hardlink_to(built)
    assert built.stat().st_nlink == 2

    tb.detach_hardlink(staged)
    with staged.open("a") as f:
        f.write("line2\n")
    assert built.read_text() == "line1\n"
    assert staged.read_text() == "line1\nline2\n"
    assert staged.stat().st_nlink == 1
