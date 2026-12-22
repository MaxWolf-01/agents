"""What the checks of `dispatch` and of `dispatch-ps` both stage: the runner a host is given, the
mx install it is pointed at, and the clock they set."""

import shutil
import time
from pathlib import Path

SKILL = Path(__file__).parent


def stage_runner(state: Path) -> None:
    """The shipped runner and what it reads beside itself, as `dispatch` stages them on a host."""
    for name in ("run-worker.sh", "worker-prompt.md"):
        shutil.copy(SKILL / name, state / name)
    shutil.copy(SKILL.parent / "model-runs" / "model-runs", state / "model-runs")
    shutil.make_archive(str(state / "adapters"), "tar", SKILL.parents[1], "adapters")


def mx(tmp_path: Path) -> Path:
    """The mx install `dispatch-ctl` names to a runner in DISPATCH_PLUGIN_DIR: a directory made here,
    shaped like a real one, whose leaf the lines that name the install print."""
    rules = tmp_path / "mx" / "installed" / "skills" / "session-page"
    rules.mkdir(parents=True, exist_ok=True)
    shutil.copy(SKILL.parent / "session-page" / "RULES.md", rules)
    (tmp_path / "mx" / "installed" / "skills" / "dispatch").mkdir(exist_ok=True)
    shutil.copy(SKILL / "worker-skills", tmp_path / "mx" / "installed" / "skills" / "dispatch")
    return tmp_path / "mx" / "installed"


class Clock:
    """dispatch's stand-in clock (`dispatch.FileClock`): the file DISPATCH_CLOCK names, holding the
    epoch second it is, which moves only when the check moves it."""

    def __init__(self, path: Path):
        self.path = path
        self.now = int(time.time())
        self.path.write_text(f"{self.now}\n")

    def waits(self, what: str) -> list[int]:
        """The second each wait for <what> on the clock has waited for, in the order they began."""
        waits = Path(f"{self.path}.waits")
        lines = waits.read_text().splitlines() if waits.exists() else []
        return [int(line.split("\t")[0]) for line in lines if line.split("\t")[1] == what]

    def advance(self, seconds: int) -> None:
        self.now += seconds
        # Whole or not at all, for a reader in the middle of it.
        self.path.with_suffix(".next").write_text(f"{self.now}\n")
        self.path.with_suffix(".next").replace(self.path)
