"""The hub's modules (mx/hub): each imports only from those above it, and holds nothing that changes once it is imported.
Run: pytest test_hub_modules.py, or `make check`."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

HUB = Path(__file__).resolve().parent / "hub"
ORDER = ("unix_http", "loads", "disk", "kept", "sources", "pages", "owner", "peers", "panes", "handoff", "starts", "moves",
         "queue", "units", "search", "reports", "serving")
"""The modules, from the one that imports no other to the one that may import them all; the rest of the hub is its script still."""


def imported(tree: ast.Module) -> Iterator[str]:
    """The hub's modules this one imports, at its top or in a function."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").split(".")[0] == "hub"):
            inside = (node.module or "").removeprefix("hub").strip(".")
            yield from [inside] if inside else [alias.name for alias in node.names]
        elif isinstance(node, ast.Import):
            yield from (alias.name.removeprefix("hub.") for alias in node.names if alias.name.split(".")[0] == "hub")


def assigned_again(tree: ast.Module) -> Iterator[str]:
    """The module-level names a function assigns, and those the module assigns twice."""
    yield from (name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names)
    held = set()
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign | ast.AugAssign) else []
        for name in (at.id for target in targets for at in ast.walk(target) if isinstance(at, ast.Name) and isinstance(at.ctx, ast.Store)):
            if name in held:
                yield name
            held.add(name)


def upward(name: str, tree: ast.Module) -> list[str]:
    """What the module of this name imports of the hub's that is not above it."""
    return [other for other in imported(tree) if other not in ORDER[:ORDER.index(name)]]


def test_every_module_has_its_place_in_the_order() -> None:
    assert sorted(path.stem for path in HUB.glob("*.py")) == sorted(["__init__", *ORDER])


@pytest.mark.parametrize("name", ORDER)
def test_a_module_imports_only_from_those_above_it_and_assigns_no_name_of_its_own_again(name: str) -> None:
    tree = ast.parse((HUB / f"{name}.py").read_text())
    assert (upward(name, tree), list(assigned_again(tree))) == ([], [])


@pytest.mark.parametrize("line", ["from .units import Units", "from . import units", "import hub.units", "from hub.units import Units",
                                  "def f():\n    from .units import Units", "from .loads import Programs"])
def test_an_import_of_a_module_below_or_of_itself_is_found(line: str) -> None:
    assert len(upward("loads", ast.parse(line))) == 1


@pytest.mark.parametrize("line", ["A = 1\nA = 2", "A = None\ndef f():\n    global A\n    A = 1", "A = 0\nA += 1"])
def test_a_name_assigned_after_its_import_is_found(line: str) -> None:
    assert list(assigned_again(ast.parse(line))) == ["A"]
