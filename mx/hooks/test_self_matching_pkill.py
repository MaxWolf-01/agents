"""self_matching_pkill.py, run as Claude Code runs it before a Bash call: the hook JSON on stdin, a refusal or
nothing on stdout."""

import json
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent / "self_matching_pkill.py"


def refusal(command: str) -> str | None:
    done = subprocess.run([HOOK], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                          capture_output=True, text=True, check=True)
    return json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if done.stdout.strip() else None


@pytest.mark.parametrize("command", [
    "pkill -f container-hub",
    "cd /tmp && pkill -9 -f container-hub; echo done",
    "bash -c 'pkill -f container-hub'",
    "ssh box 'pkill -f container-hub'",
])
def test_a_pattern_that_matches_its_own_command_line_is_refused_with_the_handles_and_the_bracket_form(
        command: str) -> None:
    assert all(way in refusal(command) for way in ("job stop", "$!", "run_in_background", "[c]ontainer-hub"))


@pytest.mark.parametrize("command", [
    "pkill -f '[c]ontainer-hub'",
    "pkill -x container-hub",
    "pgrep -f container-hub",
    "bash ./stop-hub.sh",
    "pkill -u agent -f '[c]ontainer-hub'; echo agent-hub",
])
def test_a_pattern_that_cannot_match_itself_passes(command: str) -> None:
    assert refusal(command) is None


@pytest.mark.parametrize("pattern, refused", [("self-match-probe-7f3a", True), ("'[s]elf-match-probe-7f3a'", False)])
def test_what_it_refuses_is_what_finds_its_own_shell(pattern: str, refused: bool) -> None:
    """The oracle is pgrep, which matches as pkill does, run from inside a `bash -c` holding the pattern."""
    found = subprocess.run(["bash", "-c", f"pgrep -f {pattern} | grep -qx $$"], capture_output=True).returncode == 0
    assert found == refused == (refusal(f"pkill -f {pattern}") is not None)
