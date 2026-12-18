"""max's standing instructions as each base harness loads them. Run: pytest tools/test_prompt_files.py, or `make check`.

Claude Code starts from `claude/CLAUDE.md`, a list of imports; agy from `agy/AGENTS.md` and the rules in `agy/rules/`,
each of which includes one file. The text they share is in `base-harness/` and in the output style, and each sentence
of it stands in one file.

agy cuts a rule file at 24,000 bytes after expanding its includes, and gives every always-on rule, a project's
AGENTS.md among them, 20,000 tokens together, past which it demotes the largest to a path the agent may open
(https://antigravity.google/docs/rules, Size limits and token budgets).
No Gemini tokenizer runs offline, so a token is counted as 3 bytes, where English prose runs near 4.
"""

import math
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME_PATH = "~/repos/github/MaxWolf-01/agents/"
CLAUDE = REPO / "claude/CLAUDE.md"
AGY = [REPO / "agy/AGENTS.md", *sorted((REPO / "agy/rules").glob("*.md"))]
OUTPUT_STYLE = REPO / "claude/output-styles/max.md"
AGY_FILE_CUT = 24_000
AGY_RULES_BUDGET = 20_000
BYTES_PER_TOKEN = 3

CLAUDE_IMPORT = re.compile(r"^@(\S+)$", re.M)
AGY_INCLUDE = re.compile(r"@\[[^\]]*\]\(([^)]+)\)")
FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


def resolve(path: str) -> Path:
    assert path.startswith(HOME_PATH), f"{path} is not under {HOME_PATH}, where every machine keeps this repo"
    return REPO / path.removeprefix(HOME_PATH)


def claude_loads(path: Path = CLAUDE) -> list[Path]:
    """The files Claude Code loads from `path`, in its order: the file whole, then each import, depth first."""
    return [path, *(p for target in CLAUDE_IMPORT.findall(path.read_text()) for p in claude_loads(resolve(target)))]


def agy_text(path: Path) -> str:
    """A rule file as agy sends it: each include spliced in place, the included file's frontmatter stripped."""
    return AGY_INCLUDE.sub(lambda m: FRONTMATTER.sub("", resolve(m.group(1)).read_text()), path.read_text())


def agy_includes() -> list[Path]:
    return [resolve(target) for path in AGY for target in AGY_INCLUDE.findall(path.read_text())]


def sentences(path: Path) -> list[str]:
    text = FRONTMATTER.sub("", path.read_text())
    lines = (line.strip().lstrip("-").strip() for line in text.splitlines())
    prose = (line for line in lines if line and not re.fullmatch(r"</?[\w-]+>|@\S+|@\[.*\]\(.*\)", line))
    return [s for line in prose for s in re.split(r"(?<=[.!?]) (?=[A-Z`])", line)]


def test_every_file_agy_loads_fits_under_its_cut():
    over = {p.relative_to(REPO): n for p in AGY if (n := len(agy_text(p).encode())) > AGY_FILE_CUT}
    assert not over, f"agy cuts these at {AGY_FILE_CUT} bytes, the rest unread: {over}"


def test_agys_rules_fit_its_budget_beside_this_repos_agents_md():
    loaded = [agy_text(p) for p in AGY] + [(REPO / "AGENTS.md").read_text()]
    tokens = sum(math.ceil(len(text.encode()) / BYTES_PER_TOKEN) for text in loaded)
    assert tokens <= AGY_RULES_BUDGET, f"agy's rules come to about {tokens} tokens, past its {AGY_RULES_BUDGET}, so it demotes some"


def test_every_shared_file_reaches_claude_code_and_agy():
    shared = set((REPO / "base-harness").glob("*.md"))
    assert shared <= set(claude_loads()), f"Claude Code loads none of {sorted(shared - set(claude_loads()))}"
    assert set(agy_includes()) == shared | {OUTPUT_STYLE}, "agy/rules/ includes other files than the shared ones"


def test_agy_loads_no_file_only_claude_code_reads():
    claude_own = {p for p in claude_loads() if p.is_relative_to(REPO / "claude")}
    assert not claude_own & set(agy_includes()), f"agy includes {sorted(claude_own & set(agy_includes()))}"


def test_no_sentence_stands_in_two_files():
    files = set(claude_loads()) | set(AGY) | {OUTPUT_STYLE}
    homes: dict[str, set[Path]] = {}
    for path in files:
        for sentence in sentences(path):
            homes.setdefault(sentence, set()).add(path.relative_to(REPO))
    twice = {s: sorted(map(str, ps)) for s, ps in homes.items() if len(ps) > 1}
    assert not twice, f"these sentences stand in two files: {twice}"
