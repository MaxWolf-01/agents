"""What a test starts by name is this tree's own command, on a machine that has the plugin and on one that has not."""

import shutil
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "mx/bin"


def test_each_command_found_by_name_is_this_trees() -> None:
    commands = [path.name for path in BIN.iterdir() if not path.suffix]
    assert "change-summary" in commands
    assert {name: shutil.which(name) for name in commands} == {name: str(BIN / name) for name in commands}
