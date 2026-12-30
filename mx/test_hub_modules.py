"""The hub's modules (mx/hub): each imports only from those above it, and no module-level name is assigned once it is imported.
Run: pytest test_hub_modules.py, or `make check`."""

import ast
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path

import pytest

HUB = Path(__file__).resolve().parent / "hub"
ORDER = ("unix_http", "mx_programs", "disk_watch", "hub_state", "session.facts", "pages", "session.ownership", "other_hubs", "session.panes",
         "session.handoff", "session.start", "session.transfer", "user_queue.ranking", "units", "user_queue.actions", "session.search", "reports",
         "landscape", "file_responses", "translation", "server")
"""The modules, from the one that imports no other to the one that may import them all."""
FOLDERS = {name.rpartition(".")[0] for name in ORDER if "." in name}


def imported(name: str, tree: ast.Module) -> Iterator[str]:
    """The hub's modules the module of this name imports, at its top or in a function."""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), f"hub.{name}".rpartition(".")[0])
            if source.split(".")[0] == "hub":
                inside = source.removeprefix("hub").strip(".")
                yield from [inside] if inside and inside not in FOLDERS else [f"{inside}.{alias.name}".strip(".") for alias in node.names]
        elif isinstance(node, ast.Import):
            yield from (alias.name.removeprefix("hub.") for alias in node.names if alias.name.split(".")[0] == "hub")


def assigned_again(tree: ast.Module) -> Iterator[str]:
    """The module-level names a function assigns, those the module assigns twice, and those of another module of the hub's that this one assigns."""
    yield from (name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names)
    modules = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and (node.module or "") in {"", *FOLDERS} for alias in node.names}
    yield from (at.attr for at in ast.walk(tree) if isinstance(at, ast.Attribute) and isinstance(at.ctx, ast.Store)
                and isinstance(at.value, ast.Name) and at.value.id in modules)
    held = set()
    for name in stored(tree):
        if name in held:
            yield name
        held.add(name)


def stored(node: ast.AST) -> Iterator[str]:
    """The names assigned in this node's own scope, a block's in it included, in order."""
    for at in ast.iter_child_nodes(node):
        if isinstance(at, ast.Name) and isinstance(at.ctx, ast.Store):
            yield at.id
        elif not isinstance(at, ast.FunctionDef | ast.ClassDef | ast.Lambda | ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp):
            yield from stored(at)


def upward(name: str, tree: ast.Module) -> list[str]:
    """What the module of this name imports of the hub's that is not above it."""
    return [other for other in imported(name, tree) if other not in ORDER[:ORDER.index(name)]]


def test_every_module_has_its_place_in_the_order() -> None:
    assert sorted(".".join(path.relative_to(HUB).with_suffix("").parts) for path in HUB.rglob("*.py")) == sorted(["__init__", *ORDER])


@pytest.mark.parametrize("name", ORDER)
def test_a_module_imports_only_from_those_above_it_and_assigns_no_name_of_its_own_again(name: str) -> None:
    tree = ast.parse((HUB / f"{name.replace('.', '/')}.py").read_text())
    assert (upward(name, tree), list(assigned_again(tree))) == ([], [])


@pytest.mark.parametrize("line", ["from .units import Units", "from . import units", "import hub.units", "from hub.units import Units",
                                  "def f():\n    from .units import Units", "from .mx_programs import Programs", "from .session.start import Starts",
                                  "from .session import start", "import hub.session.start", "from hub.session import start"])
def test_an_import_of_a_module_below_or_of_itself_is_found(line: str) -> None:
    assert len(upward("mx_programs", ast.parse(line))) == 1


@pytest.mark.parametrize("line", ["from ..units import Units", "from .. import units", "from .start import Starts", "from . import start", "from ..user_queue.ranking import Queue"])
def test_a_module_in_a_folder_is_held_to_the_same_order(line: str) -> None:
    assert len(upward("session.facts", ast.parse(line))) == 1


@pytest.mark.parametrize("line", ["A = 1\nA = 2", "A = None\ndef f():\n    global A\n    A = 1", "A = 0\nA += 1", "A = 1\nif True:\n    A = 2", "A = 1\nfor A in (2, 3):\n    pass",
                                  "from . import disk_watch\ndef f():\n    disk_watch.A = 1", "from .session import start\ndef f():\n    start.A = 1"])
def test_a_name_assigned_after_its_import_is_found(line: str) -> None:
    assert list(assigned_again(ast.parse(line))) == ["A"]
