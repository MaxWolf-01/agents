"""A session's directory: where it sits, what in it the SessionEnd hook commits and where to, and whether anyone reads
its page.

Only the standard library, since the live hook imports this on every tool call and the SessionEnd hook has about a
second and a half.
"""

import os
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent / "tracker"), str(Path(__file__).resolve().parents[2] / "adapters")]
from agent_repo import tickets_at  # noqa: E402
from base_harness import home, print_mode  # noqa: E402

PAGES = "session-pages"  # where a session's directory sits, under `base_harness.home`
NOTES = "notes"  # in a session's directory, the agent's notes for each turn, which the narrator writes its record from
# In a session's directory, where the session forks a session pulled from another host: the
# container hub writes it as it forks, a JSON object naming that session's `host` and `session` id
# and the `page` of the copy this host keeps of it, a path, with when and where the copy was pulled
# and the fork made, which the page does not show.
FORKED_FROM = "forked-from.json"
# In a session's directory, the agent repo its records are committed into, as a path, written once
# as the directory is made. Its parent is the repo root a record's paths are from.
AGENT_REPO = "agent-repo"
SESSIONS = Path("agent/sessions")  # where the SessionEnd hook commits its records, from the repo root
# Where in a session's directory its own work's artefacts go (the artefact table in base-harness/AGENTS.md's workflow block). A record's path under it
# is from that directory, which the SessionEnd hook copies `show/` into the agent repo beside.
ARTEFACTS = "show"
# Where an agent's own pages go: its projects' agent repos, a session's `show/`, and the throwaways'.
MADE_IN = re.compile(rf"/(agent/(show|prototypes)|({PAGES}|{SESSIONS.name})/[^/]+/{ARTEFACTS}|Downloads/show)/")


def page_name(path: Path) -> str:
    """What a page of an agent's goes by, whichever worktree or account holds it: its path from the directory such pages go in.
    Empty for a file in none."""
    return str(path)[made.start() + 1:] if (made := MADE_IN.search(str(path))) else ""


def session_directory(cwd: Path, session: str) -> Path | None:
    """Where the session's records and page live, whether or not they exist yet, the same wherever
    the session works once they do. None where they do not and `cwd` is in no project with an agent
    repo."""
    directory = pages_directory(home(), session)
    return directory if directory.is_dir() or agent_repo_at(cwd) else None


def pages_directory(account: Path, session: str) -> Path:
    """Where a session whose `base_harness.home` is `account` keeps its records and page."""
    return account / PAGES / session


def agent_repo_at(cwd: Path) -> Path | None:
    """The agent repo of the project `cwd` is in, found the way `tracker root` finds the tracker, so
    every worktree of the project names the same one. None outside a project with an agent repo."""
    return tickets.parent if (tickets := tickets_at(cwd)) else None


def agent_repo_of(directory: Path) -> Path | None:
    """The agent repo a session's directory commits into: the one its `agent-repo` names, or the one
    it sits in, under `sessions/`. None for a directory with neither."""
    try:
        return Path((directory / AGENT_REPO).read_text().strip())
    except FileNotFoundError:
        return directory.parent.parent if directory.parent.name == SESSIONS.name else None


def left_alone() -> str:
    """Why nobody reads this session's page, where nobody does: a dispatched worker or a print-mode
    session. Empty for a session someone is sitting at."""
    if os.environ.get("DISPATCH_WORKLOG"):
        return "dispatched worker"
    if print_mode():
        return "print-mode session"
    return ""
