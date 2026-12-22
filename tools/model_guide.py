#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["tyro"]
# ///
"""Write the table of the model guide, base-harness/MODELS.md, from mx/skills/pick-model/kinds.toml.

The table is the guide's lines that start with `|`; the rest of the guide is left as it is.
Exit status with --check: 1 where the table is not what kinds.toml says.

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
FAMILIES = {"claude": "Claude", "gemini": "Gemini"}


@dataclass
class Args:
    check: bool = False
    """Write nothing, and say whether the table is up to date."""


def main(args: Args) -> int:
    guide = GUIDE.read_text()
    written = with_table(guide, tomllib.loads(KINDS.read_text())["kinds"])
    if not args.check:
        GUIDE.write_text(written)
    elif written != guide:
        print(f"{GUIDE.relative_to(REPO)}: its table is not what {KINDS.relative_to(REPO)} says; run tools/model_guide.py", file=sys.stderr)
        return 1
    return 0


def with_table(guide: str, kinds: dict[str, dict]) -> str:
    rows = [("Work", "Kind", "Model and effort", "Stands in"), ("---",) * 4, *(row(name, kind) for name, kind in kinds.items())]
    table = "".join(f"| {' | '.join(cells)} |\n" for cells in rows)
    return re.sub(r"(?:^\|.*\n)+", lambda _: table, guide, count=1, flags=re.M)


def row(name: str, kind: dict) -> tuple[str, str, str, str]:
    runs = {family: f"`{kind[family]['model']}` at {kind[family]['effort']}" for family in FAMILIES}
    match kind.get("fit"):
        case None:
            takes, other = f"{' or '.join(runs.values())}: the one with more of its week left for the time to its reset", "the other"
        case "other":
            takes = "the family that did not write it: " + "; ".join(
                f"{runs[reads]}, for what {FAMILIES[wrote]} wrote" for reads, wrote in zip(reversed(FAMILIES), FAMILIES))
            other = "the family that did"
        case fit:
            takes, other = runs[fit], next(run for family, run in runs.items() if family != fit)
    return kind["says"], f"`{name}`", takes, other if kind["stand_in"] else "none: the work waits"


if __name__ == "__main__":
    sys.exit(main(tyro.cli(Args, description=__doc__)))
