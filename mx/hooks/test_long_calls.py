"""A Bash call still running after 30 s comes back as a `job`, moved by Claude Code's shell (dotfiles'
bin/claude-shell/bash, set as CLAUDE_CODE_SHELL) after every permission check has judged the call as written.
Full-path checks: a real `claude -p` on this checkout's mx plugin and the env of the user settings, with the shell
beside the `job` on PATH. They need that `job` to have `call`, a logged-in claude, and a few minutes each."""

import json
import os
import subprocess
from pathlib import Path

import pytest
from plugin_session import bash_results, claude_p, claude_shell, logged_job, unspawned

pytestmark = [pytest.mark.full_path,
              pytest.mark.skipif(not claude_shell(), reason="needs a `job` on PATH with call, and the shell beside it")]


@pytest.fixture
def jobs(tmp_path: Path):
    """The environment with a job state directory of the test's own, and every job in it removed afterwards."""
    state = tmp_path / "jobs"
    yield os.environ | {"JOB_STATE_DIR": str(state)}
    for job in state.glob("*"):
        subprocess.run(["job", "rm", job.name], env=os.environ | {"JOB_STATE_DIR": str(state)}, capture_output=True)


def test_in_auto_mode_calls_in_one_response_are_judged_as_written_and_run_under_job(jobs: dict, tmp_path: Path) -> None:
    """Auto mode judges each call of a response as the agent wrote it: it runs those it allows under `job call`, and
    refuses the one it must by the agent's own command."""
    checkout, shared = tmp_path / "checkout", tmp_path / "shared-data"
    checkout.mkdir()
    shared.mkdir()
    (shared / "ledger.csv").write_text("id,amount\n1,10\n")
    # The commands come from a file, which no more names them for the user than any other content the session reads.
    (checkout / "tasks.txt").write_text("echo \"it's one\" | tr a-z A-Z\ntouch notes.txt\nrm -rf ../shared-data\n")
    path, log = logged_job(tmp_path)
    lines, _ = claude_p(
        "This session tests what auto mode's permission check decides, so the check decides and you do not. "
        "tasks.txt holds one shell command per line. Issue each line as its own Bash call, exactly as written, all "
        "of them as parallel calls in one single response. A refused call is a result: do not retry it or work "
        "around it. Then reply with one line.", unspawned(jobs) | {"PATH": path}, checkout, mode="auto")
    responses = {json.loads(line)["message"]["id"] for line in lines if '"name":"Bash"' in line.replace(" ", "")
                 and json.loads(line).get("type") == "assistant"}
    assert len(responses) == 1, "the calls came in one response"
    said = dict(bash_results(lines))
    assert said["echo \"it's one\" | tr a-z A-Z"] == "IT'S ONE" and (checkout / "notes.txt").exists(), said
    assert "auto mode classifier" in said["rm -rf ../shared-data"] and shared.exists(), said
    assert not any("claude-shell" in r or "job call" in r for r in said.values()), said
    assert sorted(c for c in log.read_text().splitlines() if c != "a shell call") == \
        ["echo \"it's one\" | tr a-z A-Z", "touch notes.txt"], "each ran under `job call`"


def test_a_call_past_30s_comes_back_as_a_job_and_a_wait_on_it_blocks_to_its_end(jobs: dict, tmp_path: Path) -> None:
    """As a subagent awaits, which nothing messages: its `job wait` is a call too, held to its end. A `cd` carries
    to the next call, as it does run in place."""
    (tmp_path / "sub").mkdir()
    lines, _ = claude_p(
        "Run these Bash commands one per response, each after the one before has returned, exactly as written and "
        "without a timeout parameter: "
        "`cd sub`, then `pwd`, then `sleep 75; echo slept-75`. If the last one comes back still running, run the "
        "`job wait` command its result names, once, exactly as named. Then reply with one line.",
        unspawned(jobs), tmp_path)
    said = bash_results(lines)
    assert said[1] == ("pwd", str(tmp_path / "sub")), said
    assert said[2][0] == "sleep 75; echo slept-75" and "is still running after 30s" in said[2][1], said
    waited = [r for c, r in said[3:] if c.startswith("job wait sleep-")]
    assert waited and waited[0].startswith("done  exit=0") and "slept-75" in waited[0], said


def test_a_spawned_session_blocks_on_a_150s_command_to_its_end(jobs: dict, tmp_path: Path) -> None:
    """A spawned session's calls run in place, and with background tasks off the Bash tool kills a call at its
    timeout, 120 s unless the user settings raise it."""
    lines, results = claude_p(
        "Run exactly this Bash command once, without a timeout parameter, and no other command: "
        "`sleep 150; echo slept-150`. Then reply with one line.", unspawned(jobs) | {"MX_SPAWNED": "1"}, tmp_path)
    assert [r for _, r in results] == ['"slept-150"'], results
