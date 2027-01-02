"""The show conventions (`/mx:show`), read from git: `make check` runs it.

Two readings, one `path: message` line per violation, exit 1 when there is any:

- Every directory git tracks under `agent/show/` is in use, as `tracker retire` reads it
  (`mx/skills/tracker/directory_uses.py`). A retired ticket's show directory leaves with it.
- No render is tracked beside its source: no PNG under `agent/show/` or `docs/figures/`. The copy a
  document reads (`mx/assets/`) is tracked; the one beside the source is rendered on demand.

The checkout is the one this file is in, or the one a path names.
A checkout without its agent repo skips the readings of `agent/show/` and says so.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "mx/skills/tracker"))

from directory_uses import in_use, research_notes  # noqa: E402
from history import Git  # noqa: E402


def main(root: Path) -> int:
    agent = root / "agent"
    findings = [f"{p}: a render tracked beside its source" for p in git(root, "ls-files", "docs/figures/*.png")]
    if (agent / ".git").exists():
        findings += [f"agent/{p}: a render tracked beside its source" for p in git(agent, "ls-files", "show/**/*.png")]
        findings += [f"agent/show/{name}/: nothing uses it"
                     for name in orphans(root, agent)]
    else:
        print("show conventions: skipped the readings of agent/show/, no agent repo at agent/")
    for finding in findings:
        print(finding)
    return 1 if findings else 0


def orphans(root: Path, agent: Path) -> list[str]:
    shows = sorted({p.split("/")[1] for p in git(agent, "ls-files", "show/") if p.count("/") >= 2})
    tickets = {p.stem: p.read_text() for p in (agent / "tickets").glob("*.md")}
    used = in_use(tickets, Git(root), Git(agent), "", research_notes(agent))
    return [name for name in shows if f"show/{name}" not in used]


def git(repo: Path, *args: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return done.stdout.splitlines()


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE))
