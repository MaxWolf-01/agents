"""Where a project's agent repo is, found from any directory of the project.

Only the standard library, since the SessionEnd hook imports this.
"""

from pathlib import Path

from history import run_git

TICKETS = Path("agent") / "tickets"


def tickets_at(start: Path) -> Path | None:
    """Where the project at `start` writes its ticket files: the `agent/tickets` of the agent repo
    its code repo holds, in that repo's main checkout, which is where every ticket file is
    committed. Every tool finds it, and nothing names it. None where the project has none.

    Found from the repo the working directory is in rather than by walking up from it, since a
    worktree of the code repo has no `agent/` in it at all: the code repo's main checkout holds the
    agent repo, and the agent repo's main checkout is that directory. Where git cannot say, it is the
    nearest one at or above `start`."""
    main = main_checkout(start)
    if main is not None:
        if (main / TICKETS).is_dir():  # the code repo, in any of its worktrees
            return main / TICKETS
        if main.name == TICKETS.parent.name and (main / TICKETS.name).is_dir():  # inside the agent repo
            return main / TICKETS.name
    return next((directory / TICKETS for directory in [start, *start.parents] if (directory / TICKETS).is_dir()), None)


def main_checkout(start: Path) -> Path | None:
    """The main worktree of the repo `start` is in, which is the checkout a ticket file is written
    in; None outside git. A linked worktree holds a ticket branch, and a ticket file is written on
    no ticket branch."""
    listed = run_git(start, "worktree", "list", "--porcelain")
    if listed.returncode != 0:
        return None
    return Path(listed.stdout.split("\n", 1)[0].removeprefix("worktree ").strip())
