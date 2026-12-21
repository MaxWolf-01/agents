"""The boundary around each adapter: what a base harness calls things is written in its adapter alone, which nothing
but the interface imports, and the interface says which base harness a model runs on. Run: pytest test_adapters.py,
or `make check`.

A check is the one file outside an adapter that may name what the adapter holds: a hook's check hands the hook the
payload its base harness writes, as that base harness writes it.
"""

import ast
import re
import subprocess
from functools import cache
from pathlib import Path

import pytest

from base_harness import ADAPTERS, CLAIMS, NAMES, OPERATIONS, for_model

HERE = Path(__file__).resolve().parent
MX = HERE.parent

# What files outside an adapter still name of it, each with the ticket that moves it into the adapter, or why it stays.
NOT_YET_MOVED = {
    ("skills/spawn/spawn", "CLAUDE_CODE_SESSION_ATTENDED"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/spawn/spawn", "CLAUDE_CODE_SESSION_ID"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/spawn/spawn", "CLAUDE_PID"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/model-runs/model-runs", "step_index"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/model-runs/model-runs", "adapters/agy/"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/model-runs/model-runs", ".gemini"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/show/blind_test.py", "CLAUDE_CODE_SESSION_ID"): "a-run-is-asked-for-by-what-it-needs",
    ("skills/dispatch/worker-claude.sh", "CLAUDE_CONFIG_DIR"): "dispatch-asks-the-adapter-for-its-worker",
    ("skills/dispatch/dispatch-ctl", "CLAUDE_CONFIG_DIR"): "dispatch-asks-the-adapter-for-its-worker",
    ("skills/dispatch/worker-agy.sh", ".gemini"): "dispatch-asks-the-adapter-for-its-worker",
    ("skills/session-page/session_page.py", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/tracker/board.py", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/retro/auto_mode_critique.py", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/retro/retro_collect.py", "permissionDecision"): "sessions-are-read-through-the-adapter",
    ("skills/retro/retro_collect.py", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/retro/retro_run.py", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/retro/SKILL.md", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/tracker/demo_tracker.py", "CLAUDE_CONFIG_DIR"): "sessions-are-read-through-the-adapter",
    ("skills/show/PAGES.md", "CLAUDE_CODE_SESSION_ID"): "sessions-are-read-through-the-adapter",
    # An agy started in a Claude Code session inherits its variables; unset, a hook's session is agy's alone.
    ("hooks.json", "CLAUDE_CODE_SESSION_ID"): "agy's manifest keeps it",
    # The skill tells the orchestrator which models it may pick; nothing reads the pattern from there.
    ("skills/dispatch/SKILL.md", "gemini-*"): "prose naming the models, matched by nothing",
}


@cache
def tracked() -> list[Path]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=MX, capture_output=True, text=True, check=True).stdout
    return [Path(p) for p in listed.split("\0") if p and (MX / p).is_file()]


@cache
def text_of(path: Path) -> str:
    return (MX / path).read_text(errors="replace")


def is_python(path: Path) -> bool:
    """A module, or a script whose first line runs it with python or `uv run --script`."""
    first = text_of(path).partition("\n")[0]
    return path.suffix == ".py" or first.startswith("#!") and ("python" in first or "uv run --script" in first)


def is_check(path: Path) -> bool:
    """A test, a conftest, what a skill's checks share (`*_checks.py`, or a module that imports pytest), or a fixture."""
    if path.name.startswith("test_") or path.name == "conftest.py" or path.stem.endswith("_checks") or "fixtures" in path.parts:
        return True
    return path.suffix == ".py" and "pytest" in imported(path)


def is_record(path: Path) -> bool:
    """What says what was: the changelog, and a skill's corpus of past builds."""
    return path.name == "CHANGELOG.md" or "corpus" in path.parts


def imported(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(text_of(path))):
        if isinstance(node, ast.Import):
            names |= {alias.name.partition(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.partition(".")[0])
    return names


def own(name: str) -> Path:
    return Path("adapters") / name


def belongs(path: Path, name: str) -> bool:
    return path.is_relative_to(own(name)) or str(path) in ADAPTERS[name].ELSEWHERE


def held(name: str) -> tuple[str, ...]:
    """What the adapter holds: the names it lists, the models it claims, and its directory's path."""
    return (*ADAPTERS[name].HOLDS, *ADAPTERS[name].MODELS, f"{own(name)}/")


def named(text: str, word: str) -> bool:
    """Whether `text` names `word` whole: a word that ends a name, as a path's directory does not, ends where it does."""
    end = r"(?!\w)" if re.match(r"\w", word[-1]) else ""
    return word in text and re.search(rf"(?<![\w-]){re.escape(word)}{end}", text) is not None


def test_each_adapter_directory_is_one_the_interface_lists() -> None:
    assert sorted(NAMES) == sorted(d.name for d in HERE.iterdir() if (d / f"{d.name}.py").is_file())


def test_an_adapter_defines_every_function_of_each_operation_it_implements() -> None:
    """Of the claims, only where it is not the default, which is never asked to claim anything."""
    missing = {}
    for name, adapter in ADAPTERS.items():
        needed = {f for op in adapter.IMPLEMENTS for f in OPERATIONS[op][1] if name != NAMES[0] or f not in CLAIMS}
        if lacks := sorted(f for f in needed if not hasattr(adapter, f)):
            missing[name] = lacks
    assert missing == {}


def test_no_file_outside_an_adapter_but_the_interface_imports_from_it() -> None:
    modules = {path.stem: name for name in NAMES for path in (HERE / name).rglob("*.py")}
    importers = {}
    for path in (p for p in tracked() if is_python(p)):
        foreign = {m for m in imported(path) & modules.keys() if not path.is_relative_to(own(modules[m]))}
        if foreign and path != Path("adapters/base_harness.py"):
            importers[str(path)] = sorted(foreign)
    assert importers == {}


def test_no_file_outside_an_adapter_names_what_it_holds() -> None:
    """The interface included: it names no field, flag, path or variable of a base harness."""
    found = {}
    for name in NAMES:
        for path in tracked():
            if is_check(path) or is_record(path) or belongs(path, name):
                continue
            for word in held(name):
                if named(text_of(path), word) and (str(path), word) not in NOT_YET_MOVED:
                    found.setdefault(str(path), []).append(word)
    assert found == {}


def test_each_name_not_yet_moved_is_still_named_where_it_stands() -> None:
    assert [key for key in NOT_YET_MOVED if not named(text_of(Path(key[0])), key[1])] == []


@pytest.mark.parametrize("model, harness", [
    ("gemini-4-neon", "agy"), ("gemini-4-neon-low", "agy"), ("opus", "claude"), ("a-gemini-4", "claude"), ("", "claude"),
])
def test_a_model_runs_on_the_adapter_that_claims_it_and_on_claude_code_where_none_does(model: str, harness: str) -> None:
    assert for_model(model) == harness


def test_the_shell_asks_the_same_function() -> None:
    said = subprocess.run([HERE / "runs-on", "gemini-4-neon"], capture_output=True, text=True, check=True)
    assert said.stdout == "agy\n"
