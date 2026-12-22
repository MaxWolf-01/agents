#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["tyro"]
# ///
"""Write the table of the model guide, base-harness/MODELS.md, from mx/skills/pick-model/kinds.toml.

The table is the guide's one block of lines that start with `|`; the rest of the guide is left as it is.
Exit status: 1 where the guide has no such block or several, or, with --check, where the table is not what kinds.toml says.

Examples:

    tools/model_guide.py
    tools/model_guide.py --check
"""

import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import tyro

REPO = Path(__file__).resolve().parent.parent
GUIDE = REPO / "base-harness/MODELS.md"
KINDS = REPO / "mx/skills/pick-model/kinds.toml"
FAMILIES = ("claude", "gemini")
TABLE = re.compile(r"(?:^\|.*\n)+", re.M)


@dataclass
class Args:
    check: bool = False
    """Write nothing, and say whether the table is up to date."""


def main(args: Args) -> int:
    guide = GUIDE.read_text()
    if (tables := len(TABLE.findall(guide))) != 1:
        print(f"{GUIDE}: {tables} blocks of lines that start with `|`, where the table is the only one", file=sys.stderr)
        return 1
    written = with_table(guide, tomllib.loads(KINDS.read_text())["kinds"])
    if not args.check:
        GUIDE.write_text(written)
    elif written != guide:
        print(f"{GUIDE}: its table is not what {KINDS} says; run tools/model_guide.py", file=sys.stderr)
        return 1
    return 0


def with_table(guide: str, kinds: dict[str, dict]) -> str:
    rows = [("Work", "Kind", "Model and effort", "Stands in"), ("---",) * 4, *(row(name, kind) for name, kind in kinds.items())]
    table = "".join(f"| {' | '.join(cells)} |\n" for cells in rows)
    return TABLE.sub(lambda _: table, guide)


def row(name: str, kind: dict) -> tuple[str, str, str, str]:
    runs = {family: f"`{kind[family]['model']}` at {kind[family]['effort']}" for family in FAMILIES}
    match kind.get("fit"):
        case None:
            takes, other = f"{' or '.join(runs.values())}: the one with more of its week left for the time to its reset", "the other"
        case "other":
            takes = f"the family that did not write it: {runs['gemini']}, for what Claude wrote; {runs['claude']}, for what Gemini wrote"
            other = "the family that did"
        case fit:
            takes, other = runs[fit], next(run for family, run in runs.items() if family != fit)
    return kind["says"], f"`{name}`", takes, other if kind["stand_in"] else "none: the work waits"


if __name__ == "__main__":
    sys.exit(main(tyro.cli(Args, description=__doc__)))
