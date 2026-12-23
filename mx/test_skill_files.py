"""Every SKILL.md reads the same to Claude Code and to Antigravity. Run: pytest test_skill_files.py, or `make check`.

Antigravity runs none of Claude Code's `!` lines, so its reader would get the raw line where Claude Code pastes
a command's output; it ignores `allowed-tools`; and it loads only the first 24,000 bytes of a skill's body
(https://antigravity.google/docs/skills, Size limits and token budgets).
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent / "skills"
SKILLS = sorted(ROOT.rglob("SKILL.md"))
INJECTION = re.compile(r"(?<![\w`])!`([^`\n]+)`|^ *```!\n(.*?)^ *```", re.M | re.S)
ANTIGRAVITY_BODY_LIMIT = 24_000


def named(skill: Path) -> str:
    return str(skill.parent.relative_to(ROOT))


def injected(text: str) -> list[str]:
    return [line or block for line, block in INJECTION.findall(text)]


def test_the_injection_pattern_finds_a_line_and_skips_a_code_span():
    assert injected("- Branch: !`git branch --show-current` today") == ["git branch --show-current"]
    assert injected("!`job --help`") == ["job --help"]
    assert injected("text\n```!\ngit status\n```\n") == ["git status\n"]
    assert injected("1. Look:\n   ```!\n   git status\n   ```\n") == ["   git status\n"]
    assert injected("written as ``!`cmd` `` in a code span") == []


@pytest.mark.parametrize("skill", SKILLS, ids=named)
def test_a_skill_holds_no_injected_command(skill: Path):
    assert not injected(skill.read_text()), "say to run the command's --help before its first use instead"


@pytest.mark.parametrize("skill", SKILLS, ids=named)
def test_a_skill_carries_no_allowed_tools(skill: Path):
    front = skill.read_text().split("---\n", 2)[1]
    assert not re.search(r"^allowed-tools:", front, re.M)


@pytest.mark.parametrize("skill", SKILLS, ids=named)
def test_a_skill_loads_whole_in_antigravity(skill: Path):
    size = len(skill.read_bytes())
    assert size < ANTIGRAVITY_BODY_LIMIT, f"{size} bytes: move a section a reader needs only sometimes into a file beside it"
