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
    "pkill -uagent -f container-hub",
    "bash -c 'pkill -f container-hub'",
    "ssh box 'pgrep -f container-hub'",
])
def test_a_pattern_that_matches_its_own_command_line_is_refused(command: str) -> None:
    assert refusal(command) is not None


@pytest.mark.parametrize("command, suggested", [
    ("pkill -f container-hub", "pkill -f '[c]ontainer-hub'"),
    (r"pgrep -f '\d*hub.*'", r"pgrep -f '\d*[h]ub.*'"),
    (r"pgrep -f '.*[0-9]?hub'", r"pgrep -f '.*[0-9]?[h]ub'"),
    (r"pgrep -f '.{2}hub'", r"pgrep -f '.{2}[h]ub'"),
])
def test_the_refusal_gives_the_bracket_form(command: str, suggested: str) -> None:
    assert f"`{suggested}`" in refusal(command)


def test_a_bracket_form_that_would_still_match_the_command_is_not_suggested() -> None:
    """Another word of the same command holds `agents-pkill`, so `[a]gents-pkill` and any bracketing of it
    still find the shell."""
    said = refusal("pgrep -f '[a]gents-pkill' && job log agents-pkill-suite")
    assert "PID" in said and "Write the pattern" not in said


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
    "pkill -f --signal KILL '[c]ontainer-hub'",
    "pgrep -fu agent '[c]ontainer-hub'",
    "pgrep -O 60 -f '[c]ontainer-hub'",
    "pgrep -uf '[c]ontainer-hub'",
    "pgrep hub-x&&pkill -f '[c]ontainer-hub'",
    "pkill -fA container-hub",
    "pgrep -f 'a(b'",
])
def test_a_pattern_that_cannot_match_itself_passes(command: str) -> None:
    assert refusal(command) is None


@pytest.mark.parametrize("command, refused", [
    ("pgrep -f self-match-probe-7f3a", True),
    ("pgrep -f '[s]elf-match-probe-7f3a'", False),
    ("pgrep -fA self-match-probe-7f3a", False),
])
def test_what_it_refuses_is_what_finds_its_own_shell_and_what_it_passes_is_not(command: str, refused: bool) -> None:
    """The oracle is pgrep itself: run the command from inside a `bash -c` holding it."""
    found = subprocess.run(["bash", "-c", f"{command} | grep -qx $$"], capture_output=True).returncode == 0
    assert found == refused
    assert (refusal(command) is not None) == refused
