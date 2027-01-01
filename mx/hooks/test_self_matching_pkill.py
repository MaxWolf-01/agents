"""self_matching_pkill.py: `self_matches` on a Bash call's command, and the hook run as Claude Code runs it before the
call, its JSON on stdin and a refusal on stdout."""

import json
import subprocess

import pytest

import forked
import self_matching_pkill
from self_matching_pkill import self_matches


@pytest.mark.parametrize("command", [
    "pkill -f container-hub",
    "cd /tmp && pkill -9 -f container-hub; echo done",
    "bash -c 'pkill -f container-hub'",
    "ssh box 'pkill -f container-hub'",
    "/usr/bin/pkill -f container-hub",
    "pkill -f container-hub\nsleep 1",
    "pkill -f container-hub 2>/dev/null",
    "pkill \\\n  -f container-hub",
    "sleep 1;\npkill -f container-hub;\necho done",
    "pkill --full container-hub",
    "pkill -f container-hub -u agent",
    "pkill -HUP -f container-hub",
    "pkill -f -STOP container-hub",
    "pkill -f -uagent container-hub",
    "pkill -int -f container-hub",
    "pkill -fu agent container-hub",
    "pkill -f container-hub # the old one",
])
def test_a_pattern_that_matches_its_own_command_line_is_found(command: str) -> None:
    assert self_matches(command, command) == "container-hub"


def test_a_number_before_a_redirection_is_a_pattern_where_a_space_parts_them() -> None:
    assert self_matches("pkill -f 8080 > /dev/null", "pkill -f 8080 > /dev/null") == "8080"


@pytest.mark.parametrize("command", [
    "pkill -f '[c]ontainer-hub'",
    "pkill -x container-hub",
    "pkill --pidfile /run/hub.pid container-hub",
    "pgrep -f container-hub",
    "bash ./stop-hub.sh",
    "pkill -u agent -f '[c]ontainer-hub'; echo agent-hub",
    "pkill -f 'container-hub",
    "pkill -f '*'",
    "pkill -f '[c]ontainer-hub'\nsleep 1",
    "pkill -f '[c]ontainer-hub' # the old one\nsleep 1",
    "pkill -f '[c]ontainer-hub' 2>/dev/null",
    "pkill -f '[c]ontainer-hub' >/dev/null 2>&1 || true",
    "pkill -f '[c]ontainer-hub' &>/dev/null",
    "pkill -f '[c]ontainer-hub' -u agent",
    "pkill --full --signal KILL '[c]ontainer-hub' --euid agent",
])
def test_a_pattern_that_cannot_match_itself_passes(command: str) -> None:
    assert self_matches(command, command) is None


@pytest.mark.starts_process
@pytest.mark.parametrize("pattern, refused", [("self-match-probe-7f3a", True), ("'[s]elf-match-probe-7f3a'", False)])
def test_what_it_finds_is_what_finds_its_own_shell(pattern: str, refused: bool) -> None:
    """The oracle is pgrep, which matches as pkill does, run from inside a `bash -c` holding the pattern."""
    found = subprocess.run(["bash", "-c", f"pgrep -f {pattern} | grep -qx $$"], capture_output=True).returncode == 0
    command = f"pkill -f {pattern}"
    assert found == refused == (self_matches(command, command) is not None)


def asked(command: str) -> str:
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})


@pytest.mark.starts_process
def test_the_hook_refuses_the_call_with_the_handles_and_the_bracket_form() -> None:
    """Started by its path, as Claude Code starts it."""
    done = subprocess.run([self_matching_pkill.__file__], input=asked("pkill -f container-hub"), capture_output=True, text=True, check=True)
    said = json.loads(done.stdout)["hookSpecificOutput"]
    assert said["permissionDecision"] == "deny"
    assert all(way in said["permissionDecisionReason"] for way in ("`pkill -f container-hub` would", "job stop", "$!", "[c]ontainer-hub"))


@pytest.mark.starts_process
def test_the_hook_says_nothing_of_a_call_it_lets_through() -> None:
    assert forked.run([self_matching_pkill.__file__], input=asked("pkill -f '[c]ontainer-hub'"), check=True).stdout == ""
