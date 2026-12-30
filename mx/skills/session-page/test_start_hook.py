# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The SessionStart hook's properties. Run: uv run test_start_hook.py

The seam is the hook at its input: the SessionStart JSON on stdin, `main` run the way Claude Code
runs it, and the context it answers with, under the hooks.json registration it runs by. The oracle
is agent/tickets/session-rules-load-where-a-page-is-read.md, its Properties: an attended session in
a project the page serves starts with RULES.md whole, and has it again after a `/clear` or a
compaction, where its context does not already hold it; a session nobody reads as a page gets none of it; no user config imports RULES.md (a reworded
restatement is the reviewer's to catch). The size limit is Claude Code's documented cap on a hook's
context (`CAP`).
"""

import io
import json
import os
import re
import runpy
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import start_hook
from session_checks import LEFT_ALONE, project_of

HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"
CLAUDE = Path(__file__).resolve().parents[3] / "claude"
NEW = "5f0c7a52-3d3e-4a7e-9a52-0f3c1c2b9d10"  # a session with no directory yet
# Claude Code saves a hook's additionalContext past this many characters to a file and gives the
# session its path and the first 2,000 characters alone: https://code.claude.com/docs/en/hooks#json-output
CAP = 10_000


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[[Path, str], str]:
    """The context the hook gives a session started in `cwd`, empty where it gives none."""

    def start(cwd: Path, session: str) -> str:
        hook = {"session_id": session, "cwd": str(cwd), "hook_event_name": "SessionStart", "source": "startup"}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
        runpy.run_path(start_hook.__file__, run_name="__main__")
        out = capsys.readouterr().out
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    return start


@pytest.mark.starts_process
def test_an_attended_session_in_a_project_with_an_agent_repo_starts_with_the_rules_whole(tmp_path: Path, started) -> None:
    (tmp_path / "agent" / "tickets").mkdir(parents=True)
    assert started(tmp_path, NEW) == start_hook.RULES.read_text()


@pytest.mark.starts_process
def test_the_hook_as_claude_code_runs_it_gives_the_rules(tmp_path: Path) -> None:
    """The script itself, in a process of its own with the SessionStart JSON on stdin, as the
    plugin's hooks.json has Claude Code run it; its home is the check's, so its log is too."""
    (tmp_path / "agent" / "tickets").mkdir(parents=True)
    hook = {"session_id": NEW, "cwd": str(tmp_path), "hook_event_name": "SessionStart", "source": "compact"}
    done = subprocess.run([sys.executable, "-S", start_hook.__file__], input=json.dumps(hook), capture_output=True, text=True,
                          timeout=120, env={**os.environ, "HOME": str(tmp_path)})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"] == start_hook.RULES.read_text()


@pytest.mark.starts_process
def test_outside_any_agent_repo_only_a_session_with_a_page_gets_the_rules(
    tmp_path_factory: pytest.TempPathFactory, worked_example: Path, started,
) -> None:
    """A session resumed or compacted after it moved out of the project keeps its page, and its rules."""
    elsewhere = tmp_path_factory.mktemp("elsewhere")  # beside the worked example's project, not inside it
    assert started(elsewhere, NEW) == ""
    assert started(elsewhere, worked_example.name) == start_hook.RULES.read_text()


@pytest.mark.parametrize("marker", LEFT_ALONE.values(), ids=LEFT_ALONE.keys())
def test_a_session_nobody_reads_as_a_page_gets_no_rules(
    worked_example: Path, monkeypatch: pytest.MonkeyPatch, marker: tuple[str, str], started,
) -> None:
    monkeypatch.setenv(*marker)
    assert started(project_of(worked_example), worked_example.name) == ""


def test_the_rules_are_given_where_the_context_lacks_them_and_to_no_subagent() -> None:
    """A resumed or forked session carries the rules in the transcript it continues, so only a new
    session, a `/clear` and a compaction get them; a subagent starts with SubagentStart, which the hook
    is not under. The matcher is read as Claude Code reads a list of exact strings."""
    hooks = json.loads(HOOKS.read_text())["hooks"]
    under = {(event, frozenset(re.split(r"\s*[|,]\s*", group.get("matcher") or "*"))) for event, groups in hooks.items()
             for group in groups for hook in group["hooks"] if hook["command"].endswith("/skills/session-page/start_hook.py")}
    assert under == {("SessionStart", frozenset({"startup", "clear", "compact"}))}


def test_the_rules_fit_under_claude_codes_cap_on_hook_context() -> None:
    assert len(start_hook.RULES.read_text()) <= CAP


@pytest.mark.parametrize("path", ["CLAUDE.md", "output-styles/max.md"])
def test_no_user_config_imports_the_rules(path: str) -> None:
    assert "RULES.md" not in (CLAUDE / path).read_text()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
