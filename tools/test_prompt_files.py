"""max's standing instructions as each base harness loads them. Run: pytest tools/test_prompt_files.py, or `make check`.

`base-harness/AGENTS.md` is the text every base harness gets: Claude Code imports it from `claude/CLAUDE.md`, pi
links it, and agy includes it from `agy/AGENTS.md`, beside which `agy/answering.md` includes the output style.
`base-harness/PERMISSIONS.md`, the permission policy, reaches each the same way, on agy from `agy/permissions.md`.
`agy/tools.md` holds agy's own lines, apart from the core, which agy's cut leaves no room beside.
The model guide, `base-harness/MODELS.md`, is in none of them: the core names its path.
agy cuts a rule file after 23,992 bytes once its includes are expanded (measured on 1.5.29), and gives every
always-on rule, a project's AGENTS.md among them, 20,000 tokens together, past which it demotes the largest to a
path the agent may open (https://antigravity.google/docs/rules, Size limits and token budgets).
No Gemini tokenizer runs offline, so a token is counted as 3 bytes, where English prose runs near 4.
"""

import math
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME_PATH = "~/repos/github/MaxWolf-01/agents/"
CORE = REPO / "base-harness/AGENTS.md"
POLICY = REPO / "base-harness/PERMISSIONS.md"
MODELS = REPO / "base-harness/MODELS.md"
CLAUDE = REPO / "claude/CLAUDE.md"
OUTPUT_STYLE = REPO / "claude/output-styles/max.md"
AGY = [REPO / "agy/AGENTS.md", REPO / "agy/answering.md", REPO / "agy/permissions.md", REPO / "agy/tools.md"]
AGY_CUT = 23_992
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
    """A rule file as agy reads it: each include spliced in place, the included file's frontmatter stripped."""
    return AGY_INCLUDE.sub(lambda m: FRONTMATTER.sub("", resolve(m.group(1)).read_text()), path.read_text())


def test_claude_code_loads_the_core_and_the_permission_policy():
    assert {CORE, POLICY} <= set(claude_loads())


def test_the_core_names_the_model_guide_and_no_base_harness_loads_it():
    assert f"{HOME_PATH}{MODELS.relative_to(REPO)}" in CORE.read_text()
    assert MODELS not in claude_loads()


def test_agy_includes_the_core_the_permission_policy_and_the_output_style():
    included = {resolve(target) for path in AGY for target in AGY_INCLUDE.findall(path.read_text())}
    assert included == {CORE, POLICY, OUTPUT_STYLE}, f"agy includes {sorted(map(str, included))}"
    rules = [path.name for path in AGY[1:] if "\ntrigger: always_on\n" not in path.read_text()]
    assert not rules, f"agy loads a rule file always only where its frontmatter says so: {rules}"


def test_every_file_agy_loads_fits_under_its_cut():
    over = {p.name: n for p in AGY if (n := len(agy_text(p).encode())) > AGY_CUT}
    assert not over, f"agy cuts these after {AGY_CUT} bytes, the rest unread: {over}"


def test_agys_rules_fit_its_budget_beside_this_repos_agents_md():
    loaded = [agy_text(p) for p in AGY] + [(REPO / "AGENTS.md").read_text()]
    tokens = sum(math.ceil(len(text.encode()) / BYTES_PER_TOKEN) for text in loaded)
    assert tokens <= AGY_RULES_BUDGET, f"agy's rules come to about {tokens} tokens, past its {AGY_RULES_BUDGET}"


def sentences(path: Path) -> list[str]:
    text = FRONTMATTER.sub("", path.read_text())
    lines = (re.sub(r"^(?:[-*+>]|\d+\.)\s+", "", line.strip()) for line in text.splitlines())
    prose = (line for line in lines if line and not re.fullmatch(r"</?[\w-]+>|@\S+|@\[.*\]\(.*\)", line))
    return [s for line in prose for s in re.split(r"(?<=[.!?]) (?=[A-Z`])", line)]


def test_no_sentence_stands_in_two_files():
    homes: dict[str, set[str]] = {}
    for path in {*claude_loads(), OUTPUT_STYLE, *AGY}:
        for sentence in sentences(path):
            homes.setdefault(sentence, set()).add(str(path.relative_to(REPO)))
    twice = {s: sorted(ps) for s, ps in homes.items() if len(ps) > 1}
    assert not twice, f"these sentences stand in two files: {twice}"
