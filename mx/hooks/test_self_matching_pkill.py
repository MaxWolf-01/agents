"""self_matching_pkill.py, run as Claude Code runs it before a Bash call: the hook JSON on stdin, a refusal or
nothing on stdout. The refusals are checked against a real `bash -c`, where the pattern does or does not find
the shell that holds it."""

import json
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent / "self_matching_pkill.py"


def refusal(command: str) -> str | None:
    done = subprocess.run([HOOK], input=json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                                                    "tool_input": {"command": command}}),
                          capture_output=True, text=True, check=True)
    if not done.stdout.strip():
        return None
    said = json.loads(done.stdout)["hookSpecificOutput"]
    assert said["permissionDecision"] == "deny"
    return said["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "pkill -f container-hub",
    "pgrep -f container-hub",
    "cd /tmp && pkill -f container-hub; echo done",
    "while pgrep -f 'uv run serve' >/dev/null; do sleep 1; done",
    "sudo pkill -TERM -f python.*server",
    "pgrep -af -u agent container-hub",
    "pids=$(/usr/bin/pgrep --full container-hub)",
    "pkill -HUP -f container-hub",
    "pkill -f 'a(b'",
])
def test_a_pattern_that_matches_its_own_command_line_is_refused(command: str) -> None:
    assert refusal(command) is not None


@pytest.mark.parametrize("command, suggested", [
    ("pkill -f container-hub", "pkill -f '[c]ontainer-hub'"),
    (r"pgrep -f '\d*hub.*'", r"pgrep -f '\d*[h]ub.*'"),
])
def test_the_refusal_gives_the_bracket_form(command: str, suggested: str) -> None:
    assert f"`{suggested}`" in refusal(command)


@pytest.mark.parametrize("command", [
    "pkill -f '[c]ontainer-hub'",
    "pgrep -f '[u]v run serve'",
    "pkill -x container-hub",
    "pgrep container-hub",
    "pgrep -u agent -l container-hub",
    "bash ./stop-hub.sh",
    "kill $(cat hub.pid)",
    "pkill -f \"$PATTERN\"",
    "echo pkill -f",
    "pgrep -f -u pgrep '[c]ontainer-hub'",
    "pgrep '[x]' ; true -f pgrep",
    "pkill -f '[a](b'",
])
def test_a_pattern_that_cannot_match_itself_passes(command: str) -> None:
    assert refusal(command) is None


def test_what_it_refuses_is_what_finds_its_own_shell_and_what_it_passes_is_not() -> None:
    """The oracle is pgrep itself: run each command's pattern from inside a `bash -c` holding that command."""
    for command, refused in [("pgrep -f self-match-probe-7f3a", True), ("pgrep -f '[s]elf-match-probe-7f3a'", False)]:
        found = subprocess.run(["bash", "-c", f"{command} | grep -qx $$"], capture_output=True).returncode == 0
        assert found == refused
        assert (refusal(command) is not None) == refused
