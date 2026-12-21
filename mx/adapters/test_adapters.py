"""The interface the adapters sit behind: which base harness a model runs on. Run: pytest test_adapters.py, or
`make check`."""

import subprocess
from pathlib import Path

import pytest

from base_harness import for_model

HERE = Path(__file__).resolve().parent


@pytest.mark.parametrize("model, harness", [
    ("gemini-4-neon", "agy"), ("gemini-4-neon-low", "agy"), ("opus", "claude"), ("claude-fable-5-2", "claude"),
    ("sonnet", "claude"), ("a-gemini-4", "claude"), ("", "claude"),
])
def test_a_model_runs_on_the_adapter_that_claims_it_and_on_claude_code_where_none_does(model: str, harness: str) -> None:
    assert for_model(model) == harness


def test_the_shell_asks_the_same_function() -> None:
    said = subprocess.run([HERE / "runs-on", "gemini-4-neon"], capture_output=True, text=True, check=True)
    assert said.stdout == "agy\n"
