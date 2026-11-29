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
    "pgrep -f container-hub",
    "while pgrep -f 'uv run serve' >/dev/null; do sleep 1; done",
    "bash -c 'pkill -f container-hub'",
    "ssh box 'pgrep -af container-hub'",
])
def test_a_pattern_that_matches_its_own_command_line_is_refused_with_the_bracket_form(command: str) -> None:
    assert "[c]ontainer-hub" in refusal(command)


@pytest.mark.parametrize("command", [
    "pkill -f '[c]ontainer-hub'",
    "pkill -x container-hub",
    "bash ./stop-hub.sh",
    "pgrep -u agent -f '[c]ontainer-hub'; echo done",
])
def test_a_pattern_that_cannot_match_itself_passes(command: str) -> None:
    assert refusal(command) is None


@pytest.mark.parametrize("command, refused", [
    ("pgrep -f self-match-probe-7f3a", True),
    ("pgrep -f '[s]elf-match-probe-7f3a'", False),
])
def test_what_it_refuses_is_what_finds_its_own_shell(command: str, refused: bool) -> None:
    """The oracle is pgrep itself, run from inside a `bash -c` holding the command."""
    found = subprocess.run(["bash", "-c", f"{command} | grep -qx $$"], capture_output=True).returncode == 0
    assert found == refused == (refusal(command) is not None)
