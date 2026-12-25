"""What the adapters' checks share: a home of the check's own, in no session."""

import os
from pathlib import Path

import pytest

import base_harness

OF_A_SESSION = {name for adapter in base_harness.ADAPTERS.values() for name in getattr(adapter, "SESSION_VARIABLES", ())}


@pytest.fixture(scope="session")
def uv_directories() -> dict[str, str]:
    """uv keeps its cache and its Pythons under HOME, and would fetch both anew for one that moved."""
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache", "uv")
    pythons = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share", "uv", "python")
    return {name: os.environ.get(name) or str(default) for name, default in (("UV_CACHE_DIR", cache), ("UV_PYTHON_INSTALL_DIR", pythons))}


@pytest.fixture
def own_home(tmp_path: Path, uv_directories: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Path:
    for variable, value in (uv_directories | {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}).items():
        monkeypatch.setenv(variable, value)
    for variable in (*OF_A_SESSION, "CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT", "MX_SPAWNED"):
        monkeypatch.delenv(variable, raising=False)
    return tmp_path
