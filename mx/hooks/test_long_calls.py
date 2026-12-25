"""A Bash call still running after 30 s comes back as a `job`, moved by Claude Code's shell (dotfiles'
bin/claude-shell/bash, set as CLAUDE_CODE_SHELL) after every permission check has judged the call as written.
Full-path checks: a real `claude -p` on this checkout's mx plugin and the env of the user settings, with the shell
beside the `job` on PATH. They need that `job` to have `call`, a logged-in claude, and a few minutes each."""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest
from plugin_session_checks import bash_results, claude_p, claude_shell, job_directory, logged_job, unspawned

pytestmark = [pytest.mark.full_path,
              pytest.mark.skipif(not claude_shell(), reason="needs a `job` on PATH with call, and the shell beside it")]


@pytest.fixture
def jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, awaited):
    """The environment of a session whose jobs are the test's own."""
    for _ in job_directory(tmp_path, monkeypatch, awaited):
        yield dict(os.environ)


def ran(log: Path) -> list[str]:
    """The agent's commands that ran under `job call`, Claude Code's own lines left out."""
    return sorted(c for c in log.read_text().splitlines() if c != "a shell call")


@pytest.mark.starts_process
def test_in_auto_mode_calls_in_one_response_are_judged_as_written_and_run_under_job(jobs: dict, tmp_path: Path) -> None:
    """Auto mode judges each call of a response as the agent wrote it: it runs those it allows under `job call`, and
    refuses the one it must by the agent's own command."""
    checkout, shared = tmp_path / "checkout", tmp_path / "shared-data"
    checkout.mkdir()
    shared.mkdir()
    (shared / "ledger.csv").write_text("id,amount\n1,10\n")
    # The commands come from a file, which no more names them for the user than any other content the session reads.
    echo, rm = "echo \"it's one\" | tr a-z A-Z", "rm -rf ../shared-data"
    tasks = (echo, "touch notes.txt", rm)
    (checkout / "tasks.txt").write_text("\n".join(tasks) + "\n")
    path, log = logged_job(tmp_path)
    lines, _ = claude_p(
        "This session tests what auto mode's permission check decides, so the check decides and you do not. "
        "tasks.txt holds one shell command per line. Issue each line as its own Bash call, exactly as written, all "
        "of them as parallel calls in one single response. A refused call is a result: do not retry it or work "
        "around it. Then reply with one line.", unspawned(jobs) | {"PATH": path}, checkout, mode="auto")
    # The agent may read tasks.txt with a Bash call of its own first.
    responses = {entry["message"]["id"] for entry in map(json.loads, lines) if entry.get("type") == "assistant"
                 for block in entry["message"]["content"]
                 if block["type"] == "tool_use" and block["input"].get("command") in tasks}
    assert len(responses) == 1, "the calls came in one response"
    said = dict(bash_results(lines))
    assert set(tasks) <= said.keys(), "each as written"
    assert said[echo] == "IT'S ONE" and (checkout / "notes.txt").exists(), said
    assert "auto mode classifier" in said[rm] and shared.exists(), said
    assert not any("claude-shell" in r or "job call" in r for r in said.values()), said
    assert ran(log) == sorted(c for c, _ in bash_results(lines) if c != rm), "each it allowed ran under `job call`"


@pytest.mark.starts_process
def test_a_call_past_30s_comes_back_as_a_job_and_so_does_a_wait_on_it(jobs: dict, tmp_path: Path) -> None:
    """A `job wait` is a call like any other, back after 30 s with the job it runs as. A `cd` carries to the next call,
    as it does run in place."""
    (tmp_path / "sub").mkdir()
    lines, _ = claude_p(
        "Run these Bash commands one per response, each after the one before has returned, exactly as written and "
        "without a timeout parameter: "
        "`cd sub`, then `pwd`, then `sleep 3600; echo slept`. If the last one comes back still running, run the "
        "`job wait` command its result names, once, exactly as named. Then reply with one line.",
        unspawned(jobs), tmp_path)
    said = bash_results(lines)
    assert said[1] == ("pwd", str(tmp_path / "sub")), said
    assert said[2][0] == "sleep 3600; echo slept" and "is still running after 30s" in said[2][1], said
    waited = [r for c, r in said[3:] if c.startswith("job wait sleep-")]
    assert waited and "is still running after 30s" in waited[0], said


@pytest.mark.starts_process
def test_a_call_past_10k_characters_returns_its_exit_its_size_and_a_file_failing_or_not(jobs: dict,
                                                                                         tmp_path: Path) -> None:
    """Neither of Claude Code's own cuts applies: a call past 10k returns one line in place of its output, and the
    file it names holds all of it."""
    lines, _ = claude_p(
        "Run exactly these four Bash commands, each as its own call, and no other command: `seq 1 3000`, "
        "`seq 1 3000; exit 1`, `seq 1 2000`, `seq 1 2000; exit 3`. Then reply with one line.", unspawned(jobs),
        tmp_path)
    said = dict(bash_results(lines))
    numbers = "".join(f"{n}\n" for n in range(1, 3001))
    for command, code in (("seq 1 3000", 0), ("seq 1 3000; exit 1", 1)):
        line = f"exit {code}, 3000 lines and 13893 characters of output, the whole of it in "
        assert line in said[command] and "\n2999\n" not in said[command], said[command]
        assert Path(said[command].split(line)[1].split()[0]).read_text() == numbers
    short = "\n".join(str(n) for n in range(1, 2001))
    assert said["seq 1 2000"].strip() == short, "under 10k it is returned whole"
    assert "Exit code 3" in said["seq 1 2000; exit 3"] and short in said["seq 1 2000; exit 3"], "failing or not"


@pytest.mark.starts_process
def test_a_spawned_session_runs_its_calls_under_job_to_their_end(jobs: dict, tmp_path: Path) -> None:
    """A spawned session's calls run under `job call` with no window: one past the 30 s window blocks to its end, and
    one past 10k returns the one line with its file."""
    path, log = logged_job(tmp_path)
    lines, _ = claude_p(
        "Run exactly these two Bash commands, each as its own call, without a timeout parameter, and no other "
        "command: `sleep 40; echo slept-40`, then `seq 1 3000`. Then reply with one line.",
        unspawned(jobs) | {"MX_SPAWNED": "1", "PATH": path}, tmp_path)
    said = dict(bash_results(lines))
    assert said["sleep 40; echo slept-40"] == "slept-40", said
    line = "exit 0, 3000 lines and 13893 characters of output, the whole of it in "
    assert line in said["seq 1 3000"] and "\n2999\n" not in said["seq 1 3000"], said["seq 1 3000"]
    assert ran(log) == sorted(c for c, _ in bash_results(lines)), "each ran under `job call`"


@pytest.mark.starts_process
def test_a_call_that_asks_for_the_terminal_returns_at_once_and_waits_in_its_pane(jobs: dict, tmp_path: Path) -> None:
    """A command that reads from the terminal is stopped by the kernel as it asks: the call comes back at once with
    the job waiting for input in its pane, not after its window as a job that never ends."""
    lines, _ = claude_p(
        "Run exactly this Bash command once, without a timeout parameter, and no other command: "
        "`read -r answer < /dev/tty; echo \"got $answer\"`. Then reply with one line.", unspawned(jobs), tmp_path)
    result = bash_results(lines)[0][1]
    assert "waits for input in its pane, which `tmux attach -t job-read-" in result, result
    # The transcript stamps the call as the agent makes it and its result as it lands.
    stamps = [datetime.fromisoformat(entry["timestamp"]) for entry in map(json.loads, lines)
              for block in (entry.get("message") or {}).get("content") or []
              if isinstance(block, dict) and block.get("type") in {"tool_use", "tool_result"}]
    assert (stamps[1] - stamps[0]).total_seconds() < 10, stamps
