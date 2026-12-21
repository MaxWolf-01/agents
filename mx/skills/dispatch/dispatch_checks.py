"""What the checks of `dispatch` and of `dispatch-ps` both stage: the runner a host is given, and
the mx install it is pointed at."""

import shutil
from pathlib import Path

SKILL = Path(__file__).parent


def stage_runner(state: Path) -> None:
    """The shipped runner and what it reads beside itself, as `dispatch` stages them on a host."""
    for name in ("run-worker.sh", "worker-claude.sh", "worker-agy.sh", "worker-prompt.md"):
        shutil.copy(SKILL / name, state / name)
    shutil.copy(SKILL.parent / "model-runs" / "model-runs", state / "model-runs")
    shutil.copytree(SKILL.parents[1] / "adapters", state / "adapters", ignore=shutil.ignore_patterns("__pycache__", "test_*", "fixtures"))


def mx(tmp_path: Path) -> Path:
    """The mx install `dispatch-ctl` names to a runner in DISPATCH_PLUGIN_DIR: a directory made here,
    shaped like a real one, whose leaf the lines that name the install print."""
    rules = tmp_path / "mx" / "installed" / "skills" / "session-page"
    rules.mkdir(parents=True, exist_ok=True)
    shutil.copy(SKILL.parent / "session-page" / "RULES.md", rules)
    (tmp_path / "mx" / "installed" / "skills" / "dispatch").mkdir(exist_ok=True)
    shutil.copy(SKILL / "worker-skills", tmp_path / "mx" / "installed" / "skills" / "dispatch")
    return tmp_path / "mx" / "installed"
