"""max's standing instructions as each base harness loads them. Run: pytest tools/test_prompt_files.py, or `make check`.

`base-harness/AGENTS.md` is the text every base harness gets: Claude Code imports it from `claude/CLAUDE.md`, pi
links it, and `agy/write-rules` writes it into agy's rules directory, split where agy's cut makes it.
agy gives every always-on rule, a project's AGENTS.md among them, 20,000 tokens together, past which it demotes the
largest to a path the agent may open (https://antigravity.google/docs/rules, Size limits and token budgets).
No Gemini tokenizer runs offline, so a token is counted as 3 bytes, where English prose runs near 4.
"""

import math
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOME_PATH = "~/repos/github/MaxWolf-01/agents/"
CORE = REPO / "base-harness/AGENTS.md"
CLAUDE = REPO / "claude/CLAUDE.md"
OUTPUT_STYLE = REPO / "claude/output-styles/max.md"
AGY_OWN = REPO / "agy/AGENTS.md"
WRITE_RULES = REPO / "agy/write-rules"
AGY_CUT = 23_992
AGY_RULES_BUDGET = 20_000
BYTES_PER_TOKEN = 3

CLAUDE_IMPORT = re.compile(r"^@(\S+)$", re.M)
FRONTMATTER = re.compile(r"\A---\n.*?\n---\n\n", re.S)


def claude_loads(path: Path = CLAUDE) -> list[Path]:
    """The files Claude Code loads from `path`, in its order: the file whole, then each import, depth first."""
    targets = CLAUDE_IMPORT.findall(path.read_text())
    assert all(t.startswith(HOME_PATH) for t in targets), f"{path} imports from outside {HOME_PATH}"
    return [path, *(p for t in targets for p in claude_loads(REPO / t.removeprefix(HOME_PATH)))]


def write_rules(out: Path, core: Path = CORE) -> subprocess.CompletedProcess:
    return subprocess.run([str(WRITE_RULES), "--out", str(out), "--core", str(core)], capture_output=True, text=True)


def bodies(out: Path) -> str:
    return "".join(FRONTMATTER.sub("", p.read_text(), count=1) for p in sorted(out.glob("mx-*.md")))


def blocks(*sizes: int) -> str:
    return "\n".join(f"<block{i}>\n" + "A sentence of the block.\n" * (size // 25) + f"</block{i}>\n" for i, size in enumerate(sizes))


def test_claude_code_loads_the_core():
    assert CORE in claude_loads()


def test_agys_rules_each_fit_under_its_cut_and_together_in_its_budget(tmp_path):
    assert write_rules(tmp_path).returncode == 0
    sizes = {p.name: len(p.read_bytes()) for p in tmp_path.glob("mx-*.md")}
    assert sizes and max(sizes.values()) <= AGY_CUT, f"agy cuts a rule after {AGY_CUT} bytes: {sizes}"
    loaded = [*tmp_path.glob("mx-*.md"), AGY_OWN, REPO / "AGENTS.md"]
    tokens = sum(math.ceil(len(p.read_bytes()) / BYTES_PER_TOKEN) for p in loaded)
    assert tokens <= AGY_RULES_BUDGET, f"agy's rules come to about {tokens} tokens, past its {AGY_RULES_BUDGET}"


def test_agys_rules_carry_the_core_and_the_output_style_whole(tmp_path):
    write_rules(tmp_path)
    assert bodies(tmp_path) == CORE.read_text() + OUTPUT_STYLE.read_text().split("---\n", 2)[2].lstrip("\n")


def test_a_core_past_the_cut_is_split_at_its_blocks(tmp_path):
    core = tmp_path / "core.md"
    core.write_text(blocks(10_000, 10_000, 10_000))
    out = tmp_path / "rules"
    assert write_rules(out, core).returncode == 0
    parts = sorted(out.glob("mx-*.md"))[:-1]
    assert len(parts) == 2 and all(len(p.read_bytes()) <= AGY_CUT for p in parts)
    assert all(FRONTMATTER.sub("", p.read_text()).startswith("<block") for p in parts)
    assert bodies(out).startswith(core.read_text())


def test_a_block_past_the_cut_is_refused(tmp_path):
    core = tmp_path / "core.md"
    core.write_text(blocks(1_000, 30_000))
    run = write_rules(tmp_path / "rules", core)
    assert run.returncode != 0 and "<block1>" in run.stderr


def test_a_run_replaces_the_rules_it_wrote_and_leaves_the_others(tmp_path):
    core = tmp_path / "core.md"
    core.write_text(blocks(10_000, 10_000, 10_000))
    out = tmp_path / "rules"
    write_rules(out, core)
    (out / "mine.md").write_text("a rule of max's own\n")
    core.write_text(blocks(1_000))
    write_rules(out, core)
    assert sorted(p.name for p in out.iterdir()) == ["mine.md", "mx-01.md", "mx-02.md"]


def sentences(path: Path) -> list[str]:
    text = FRONTMATTER.sub("", path.read_text())
    lines = (re.sub(r"^(?:[-*+>]|\d+\.)\s+", "", line.strip()) for line in text.splitlines())
    prose = (line for line in lines if line and not re.fullmatch(r"</?[\w-]+>|@\S+", line))
    return [s for line in prose for s in re.split(r"(?<=[.!?]) (?=[A-Z`])", line)]


def test_no_sentence_stands_in_two_files():
    homes: dict[str, set[str]] = {}
    for path in {*claude_loads(), OUTPUT_STYLE, AGY_OWN}:
        for sentence in sentences(path):
            homes.setdefault(sentence, set()).add(str(path.relative_to(REPO)))
    twice = {s: sorted(ps) for s, ps in homes.items() if len(ps) > 1}
    assert not twice, f"these sentences stand in two files: {twice}"
