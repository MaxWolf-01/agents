"""The boundary around each adapter: what a base harness calls things is written in its adapter alone, which nothing
but the interface imports, and the interface says which base harness a model runs on. Run: pytest test_adapters.py,
or `make check`.

A check is the one file outside an adapter that may name what the adapter holds: a hook's check hands the hook the
payload its base harness writes, as that base harness writes it.
"""

import ast
import re
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

from base_harness import ADAPTERS, CLAIMS, NAMES, OPERATIONS, for_model
import front_end

HERE = Path(__file__).resolve().parent
MX = HERE.parent

# What files outside an adapter still name of it, each with the ticket that moves it into the adapter, or why it stays.
NOT_YET_MOVED = {
    ("skills/retro/PERMISSIONS.md", "~/.claude"): "prose on where Claude Code reads auto mode rules from, matched by nothing",
    ("README.md", "--plugin-dir"): "the command line a developer of mx types, matched by nothing",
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
    """A test, a conftest, what a skill's checks share (`*_checks.py`, or a module that imports pytest), or a fixture,
    the demo tracker the board's checks render among them."""
    if path.name.startswith("test_") or path.name in ("conftest.py", "demo_tracker.py") or path.stem.endswith("_checks") or "fixtures" in path.parts:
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


def clashing(modules: list[str], names: set[str] | None = None) -> dict[str, list[str]]:
    """Each of `names`, or of every name, that the modules give to different things, with the modules that do."""
    meant: dict[str, list[tuple[str, object]]] = {}
    for module in modules:
        for name, value in vars(sys.modules[module]).items():
            others = meant.setdefault(name, [])
            if all(value != other for _, other in others):
                others.append((module, value))
    return {name: [module for module, _ in those] for name, those in meant.items()
            if len(those) > 1 and not name.startswith("_") and name not in ("HOLDS", "ADAPTER_DEFINES") and (names is None or name in names)}


def test_no_two_operations_give_one_name_to_two_things() -> None:
    """Callers have every operation's names from the interface, where the second would replace the first."""
    assert clashing([f"operation_{op}" for op in OPERATIONS]) == {}


@pytest.mark.parametrize("name", NAMES)
def test_no_two_modules_of_an_adapter_give_a_name_the_interface_asks_for_to_two_things(name: str) -> None:
    """Any other name is the module's own, so tickets that build two operations may each use it."""
    implemented = ADAPTERS[name].IMPLEMENTS
    asked = {f for op in implemented for f in OPERATIONS[op][1]} | {"MODELS", "ELSEWHERE"}
    assert clashing([name, *(f"{name}_{op}" for op in implemented)], asked) == {}


def test_what_an_adapter_shows_defines_every_name_a_front_end_asks_for() -> None:
    lacks = {name: [n for n in front_end.SHOWS if not hasattr(shown, n) and (shown is not front_end.default() or n not in front_end.CLAIMS)]
             for name, shown in front_end.SHOWN.items()}
    assert lacks == {name: [] for name in front_end.SHOWN}


def test_no_file_outside_an_adapter_but_the_interface_imports_from_it() -> None:
    modules = {path.stem: name for name in NAMES for path in (HERE / name).rglob("*.py")}
    importers = {}
    for path in (p for p in tracked() if is_python(p)):
        foreign = {m for m in imported(path) & modules.keys() if not path.is_relative_to(own(modules[m]))}
        if foreign and path not in (Path("adapters/base_harness.py"), Path("adapters/front_end.py")):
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


def test_the_hypervisors_extension_names_nothing_of_claude_codes() -> None:
    """No path, command or flag of it, beside the credentials the explorer denies reading."""
    directory = r"\.claude\b(?!\.json)"
    words = re.compile("|".join([directory, *(re.escape(word) for word in ADAPTERS["claude"].HOLDS), "--permission-mode", r"[\"'`]claude\b"]))
    source = MX.parent / "hypervisor" / "extension" / "src"
    assert {path.name: found for path in source.glob("*.ts") if (found := set(words.findall(path.read_text())))} == {"explore.ts": {".claude"}}


def test_dispatchs_scripts_on_a_worker_host_name_no_base_harness() -> None:
    """Its command, a variable of it, or a permission mode of Claude Code's."""
    words = re.compile(rf"\b({'|'.join(NAMES)}|gemini|antigravity)\b|CLAUDE_|bypassPermissions", re.I)
    scripts = [MX / "skills" / "dispatch" / name for name in ("dispatch-ctl", "run-worker.sh")]
    assert {path.name: found for path in scripts if (found := sorted({m[0] for m in words.finditer(path.read_text())}))} == {}


def test_every_adapter_with_a_worker_defines_each_function_dispatch_calls() -> None:
    called = {name for script in ("dispatch-ctl", "run-worker.sh")
              for name in re.findall(r"\bharness_\w+", (MX / "skills" / "dispatch" / script).read_text())}
    sides = {path.parent.name: set(re.findall(r"^(harness_\w+)\(\)", path.read_text(), re.M)) for path in HERE.glob("*/*_worker.sh")}
    assert sides.keys() == {name for name in NAMES if name == NAMES[0] or ADAPTERS[name].MODELS}
    assert {name: missing for name, defined in sides.items() if (missing := called - defined)} == {}


def test_each_name_not_yet_moved_is_still_named_where_it_stands() -> None:
    assert [key for key in NOT_YET_MOVED if not named(text_of(Path(key[0])), key[1])] == []


def test_each_name_not_yet_moved_is_one_an_adapter_holds() -> None:
    assert [word for _, word in NOT_YET_MOVED if not any(word in held(name) for name in NAMES)] == []


@pytest.mark.parametrize("model, harness", [
    ("gemini-4-neon", "agy"), ("gemini-4-neon-low", "agy"), ("opus", "claude"), ("a-gemini-4", "claude"), ("", "claude"),
])
def test_a_model_runs_on_the_adapter_that_claims_it_and_on_claude_code_where_none_does(model: str, harness: str) -> None:
    assert for_model(model) == harness


def test_the_shell_asks_the_same_function() -> None:
    said = subprocess.run([HERE / "runs-on", "gemini-4-neon"], capture_output=True, text=True, check=True)
    assert said.stdout == "agy\n"
