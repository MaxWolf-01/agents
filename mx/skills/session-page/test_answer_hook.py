"""The answer hook: the page rendered as an answer comes in. The seam is the hook as Claude Code calls
it, a UserPromptSubmit payload on stdin, and the oracle the page it leaves, with a transcript that does
not hold the prompt yet. Run: pytest test_answer_hook.py"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import answer_hook
from session_checks import answered_rows, elements, payload, text_of
from session_page import PAGE


PLUGIN = Path(__file__).resolve().parents[2]
# the hook's home is the check's, so its log is too, while its script's environment comes from the real cache
UV_CACHE = os.environ.get("UV_CACHE_DIR") or str(Path.home() / ".cache" / "uv")


def tags(page: Path) -> list[str]:
    return [text_of(row).split()[0] for row in answered_rows(page.read_text())]


@pytest.mark.starts_process
def test_an_answer_is_on_the_page_before_the_turn_that_takes_it_ends(worked_example: Path, transcript: Path, tmp_path: Path) -> None:
    """answered-questions-stay-browsable: Q7, the one question open, is among the answered with the user's words as
    soon as they are sent, however they were sent. The hook runs as hooks.json has Claude Code run it."""
    registered = [h["command"] for group in json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]["UserPromptSubmit"] for h in group["hooks"]]
    [command] = [c for c in registered if "answer_hook" in c]
    page = worked_example / PAGE
    page.write_text("the page the turn before rendered")
    hook = payload(worked_example, transcript, hook_event_name="UserPromptSubmit", prompt="Q7: neither, a linter\nand go on")
    done = subprocess.run(command.replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)), shell=True, input=json.dumps(hook), capture_output=True, text=True,
                          timeout=120, env={**os.environ, "HOME": str(tmp_path), "UV_CACHE_DIR": UV_CACHE})
    assert done.returncode == 0, done.stderr
    assert "Q7" in tags(page)
    assert "neither, a linter" in text_of(elements(page.read_text(), "q7")["q7"])


@pytest.mark.parametrize("case", ["no answer line", "another session's message", "a subagent's hand-back", "a record that does not parse", "no page yet"])
def test_a_prompt_the_page_cannot_take_an_answer_from_leaves_it(
    case: str, worked_example: Path, transcript: Path, monkeypatch: pytest.MonkeyPatch, stale_page: str
) -> None:
    page = worked_example / PAGE
    if case != "no page yet":
        page.write_text(stale_page)
    if case == "a record that does not parse":
        (worked_example / "turns" / "04.md").write_text("no frontmatter")
    prompt = {"no answer line": "Is Q7: a the right one?",
              "another session's message": 'Another Claude session sent a message:\n<cross-session-message from-name="lead">\nQ7: a\n</cross-session-message>',
              "a subagent's hand-back": 'Another Claude session sent a message:\n<agent-message from="a1">\nQ7: a\n</agent-message>',
              }.get(case, "Q7: a")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload(worked_example, transcript, prompt=prompt))))
    answer_hook.main()
    assert (page.read_text() if page.exists() else None) == (None if case == "no page yet" else stale_page)
