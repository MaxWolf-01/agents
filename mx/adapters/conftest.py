"""What the adapters' checks share: a home of the check's own, in no session."""

import subprocess
from pathlib import Path

import pytest

import base_harness

OF_A_SESSION = {name for adapter in base_harness.ADAPTERS.values() for name in getattr(adapter, "SESSION_VARIABLES", ())}


@pytest.fixture(scope="session")
def uv_directories() -> dict[str, str]:
    """uv keeps its cache and its Pythons under HOME, and would fetch both anew for one that moved."""
    return {variable: subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip()
            for variable, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python"))}


@pytest.fixture
def own_home(tmp_path: Path, uv_directories: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Path:
    for variable, value in (uv_directories | {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}).items():
        monkeypatch.setenv(variable, value)
    for variable in (*OF_A_SESSION, "CLAUDE_CONFIG_DIR", "CLAUDE_ACCOUNT"):
        monkeypatch.delenv(variable, raising=False)
    return tmp_path
