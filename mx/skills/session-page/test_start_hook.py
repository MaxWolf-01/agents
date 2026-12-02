# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The SessionStart hook's properties. Run: uv run test_start_hook.py

The seam is the hook at its input: the SessionStart JSON on stdin of the script in a process of its
own, as the plugin's hooks.json has Claude Code run it, and the context it answers with. The oracle
is agent/tickets/session-rules-load-where-a-page-is-read.md, its Properties: an attended session in
a project the page serves starts with RULES.md whole, from every start Claude Code gives it; a
session nobody reads as a page gets none of it; RULES.md is the one home of its rules. The size
limit is Claude Code's documented cap on a hook's context (`start_hook.CAP`).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import start_hook
from session_checks import LEFT_ALONE, project_of

HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"
CLAUDE = Path(__file__).resolve().parents[3] / "claude"
NEW = "5f0c7a52-3d3e-4a7e-9a52-0f3c1c2b9d10"  # a session with no directory yet


def started(cwd: Path, session: str, source: str = "startup") -> str:
    """The context the hook gives the session, empty where it gives none."""
    hook = {"session_id": session, "cwd": str(cwd), "hook_event_name": "SessionStart", "source": source}
    done = subprocess.run([sys.executable, start_hook.__file__], input=json.dumps(hook), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] if done.stdout else ""


def test_an_attended_session_starts_with_the_rules_whole(worked_example: Path) -> None:
    assert started(project_of(worked_example), worked_example.name) == start_hook.RULES.read_text()


def test_a_new_session_in_a_project_with_an_agent_repo_starts_with_the_rules(tmp_path: Path) -> None:
    (tmp_path / "agent" / "tickets").mkdir(parents=True)
    assert started(tmp_path, NEW) == start_hook.RULES.read_text()


def test_a_session_outside_any_agent_repo_gets_no_rules(tmp_path: Path) -> None:
    (tmp_path / "elsewhere").mkdir()
    assert started(tmp_path / "elsewhere", NEW) == ""


@pytest.mark.parametrize("marker", LEFT_ALONE.values(), ids=LEFT_ALONE.keys())
def test_a_session_nobody_reads_as_a_page_gets_no_rules(
    worked_example: Path, monkeypatch: pytest.MonkeyPatch, marker: tuple[str, str],
) -> None:
    monkeypatch.setenv(*marker)
    assert started(project_of(worked_example), worked_example.name) == ""


def test_the_rules_are_given_at_every_start_and_to_no_subagent() -> None:
    """SessionStart with no matcher fires on startup, resume, fork, `/clear` and compaction; a
    subagent starts with SubagentStart, which the hook is not under."""
    hooks = json.loads(HOOKS.read_text())["hooks"]
    under = {(event, group.get("matcher")) for event, groups in hooks.items() for group in groups
             for hook in group["hooks"] if hook["command"].endswith("/skills/session-page/start_hook.py")}
    assert under == {("SessionStart", None)}


def test_the_rules_fit_under_claude_codes_cap_on_hook_context() -> None:
    assert len(start_hook.RULES.read_text()) <= start_hook.CAP


@pytest.mark.parametrize("path", ["CLAUDE.md", "output-styles/max.md"])
def test_the_user_config_restates_none_of_the_rules(path: str) -> None:
    """A restatement names the rules' own subject, the turn record; an import names their file."""
    text = (CLAUDE / path).read_text()
    assert "RULES.md" not in text
    assert "turn record" not in text


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
