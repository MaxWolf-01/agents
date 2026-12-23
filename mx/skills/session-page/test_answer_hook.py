"""The answer hook: the page rendered as an answer comes in. The seam is the hook as Claude Code calls
it, a UserPromptSubmit payload on stdin, and the oracle the page it leaves, with a transcript that does
not hold the prompt yet. Run: pytest test_answer_hook.py"""

import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

import answer_hook
from session_checks import elements, payload, text_of
from session_page import PAGE


def answered(page: Path) -> list[str]:
    """The tags of the items the page lists as answered."""
    return re.findall(r'class="t-row past" data-handle="(\w+)"[^>]*(?<! hidden)>', page.read_text())


def test_an_answer_is_on_the_page_before_the_turn_that_takes_it_ends(worked_example: Path, transcript: Path) -> None:
    """answered-questions-stay-browsable: Q7, the one question open, is among the answered with the user's words as
    soon as they are sent, however they were sent. The script runs in a process of its own, as hooks.json has it run."""
    page = worked_example / PAGE
    page.write_text("the page the turn before rendered")
    hook = payload(worked_example, transcript, hook_event_name="UserPromptSubmit", prompt="Q7: neither, a linter\nand go on")
    done = subprocess.run([sys.executable, answer_hook.__file__], input=json.dumps(hook), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert "Q7" in answered(page)
    assert "neither, a linter" in text_of(elements(page.read_text(), "q7")["q7"])


@pytest.mark.parametrize("case", ["no answer line", "a record that does not parse", "no page yet"])
def test_a_prompt_the_page_cannot_take_an_answer_from_leaves_it(
    case: str, worked_example: Path, transcript: Path, monkeypatch: pytest.MonkeyPatch, stale_page: str
) -> None:
    page = worked_example / PAGE
    if case != "no page yet":
        page.write_text(stale_page)
    if case == "a record that does not parse":
        (worked_example / "turns" / "04.md").write_text("no frontmatter")
    prompt = "Is Q7: a the right one?" if case == "no answer line" else "Q7: a"
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload(worked_example, transcript, prompt=prompt))))
    answer_hook.main()
    assert (page.read_text() if page.exists() else None) == (None if case == "no page yet" else stale_page)
