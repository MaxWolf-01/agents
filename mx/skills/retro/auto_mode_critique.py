#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""Check the auto mode entries a workflow retro proposes with the base harness's own critique, and write
what it found beside them.

It reads `deep/auto-mode.json` in the run directory, the proposed entries in the shape a settings
file's `autoMode` takes (`allow`, `environment`, `soft_deny` and `hard_deny`, each a list of
entries), and writes `deep/critique.md`. The entries are judged beside the
shipped defaults alone (`base_harness.critique`). A critique that could not run, or printed none, is
written as that, and the script exits 1.

Examples:

    auto_mode_critique.py ~/.local/share/retro/agents/runs/2026-10-21
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import tyro

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters"))
import base_harness  # noqa: E402

SECTIONS = ("allow", "environment", "soft_deny", "hard_deny")
PROPOSED = Path("deep/auto-mode.json")
CRITIQUE = Path("deep/critique.md")


def critique(run: Path) -> bool:
    """Write `deep/critique.md` for the entries in `deep/auto-mode.json`; whether the critique ran
    and said something, or there was nothing to check."""
    if not (run / PROPOSED).is_file():
        return failed(run, f"no {PROPOSED} was written")
    try:
        proposed = json.loads((run / PROPOSED).read_text())
    except json.JSONDecodeError as e:
        return failed(run, f"{PROPOSED} is no JSON: {e}")
    shape = f"where autoMode takes {', '.join(SECTIONS)}, each a list of entries"
    if not isinstance(proposed, dict) or (unknown := set(proposed) - set(SECTIONS)):
        return failed(run, f"{PROPOSED} holds {sorted(unknown) if isinstance(proposed, dict) else type(proposed).__name__}, {shape}")
    if lists := [s for s, rules in proposed.items() if not (isinstance(rules, list) and all(isinstance(r, str) for r in rules))]:
        return failed(run, f"{PROPOSED} holds {', '.join(lists)} as no list of entries, {shape}")
    entries = {section: proposed[section] for section in SECTIONS if proposed.get(section)}
    if not entries:
        written(run, "No auto mode entries were proposed.")
        return True
    ran, said = base_harness.critique(entries)
    if not ran:
        return failed(run, said)
    written(run, said)
    return True


def failed(run: Path, why: str) -> bool:
    written(run, f"No critique: {why}")
    return False


def written(run: Path, body: str) -> None:
    (run / CRITIQUE).parent.mkdir(parents=True, exist_ok=True)
    (run / CRITIQUE).write_text(f"# The critique of {PROPOSED}\n\n{body}\n")


@dataclass
class Args:
    run: tyro.conf.Positional[Path]
    """The retro run's directory, which holds `deep/auto-mode.json`."""


if __name__ == "__main__":
    args = tyro.cli(Args, description=__doc__)
    ok = critique(args.run.resolve())
    print((args.run / CRITIQUE).read_text())
    sys.exit(0 if ok else 1)
