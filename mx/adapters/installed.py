"""Which mx a run or a session worked by: its version, and its skills' text, which a checkout changes between two versions.

Only the standard library, since `dispatch` stages the adapters on a host by themselves.
"""

import hashlib
import json
from pathlib import Path

OWN = Path(__file__).resolve().parent.parent
MANIFEST = Path(".claude-plugin") / "plugin.json"


def mx_at(install: Path = OWN) -> dict | None:
    """{"version", "skills"} of the mx at `install`, `skills` the first 12 digits of a hash over every markdown file of
    its skills. None where no mx is there, as beside adapters staged on a host."""
    try:
        # A worker's view of an install links its manifest and leaves skills out, so the install is found from the manifest.
        manifest = (install / MANIFEST).resolve(strict=True)
        version = json.loads(manifest.read_text())["version"]
        skills = manifest.parent.parent / "skills"
        text = hashlib.sha256()
        for path in sorted(skills.rglob("*.md")):
            text.update(f"{path.relative_to(skills)}\0".encode() + path.read_bytes() + b"\0")
    except (OSError, ValueError, KeyError):
        return None
    return {"version": version, "skills": text.hexdigest()[:12]}
