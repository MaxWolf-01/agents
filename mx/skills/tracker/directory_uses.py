"""The directories under `agent/show/` and `agent/prototypes/`, and what uses each: `tracker retire`
leaves one in use where it is, and `tools/show_conventions.py` names one nothing uses.

A directory is written here as `show/<name>` or `prototypes/<name>`.
Only the standard library, since the check runs without the tracker's packages.
"""

import re
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

from history import Repo, merge_base

KINDS = ("show", "prototypes")
# `agent/show/<name>`, `../show/<name>` or `show/<name>`, never a session's `sessions/<id>/show/<name>`.
CITED = re.compile(r"(?<![\w/.-])(?:agent/|\.\./)?((?:show|prototypes)/[\w-]+)")


def in_use(tickets: Mapping[str, str], code: Repo | None, agent: Repo, under: str, notes: Mapping[Path, str],
           leaving: Collection[str] = ()) -> dict[str, str]:
    """Each directory something uses, with what does: a ticket of its name or one that cites it, by
    `tickets`, each one's text by its slug; a branch of its name in either repo, or one of the agent
    repo that changes it and is not merged; a research note that cites it, by `notes`, each one's text
    by its path. The branches named for the tickets `leaving` count for nothing by their name. `under`
    is the agent directory's path in `agent`, empty where it is the repo's top."""
    named = {ref.removeprefix("refs/heads/").removeprefix("ticket/"): ref.removeprefix("refs/heads/")
             for repo in (code, agent) if repo for ref in repo.refs().at if ref.startswith("refs/heads/")}
    return dict(reversed([  # the first reason given for a directory is the one kept
        *((f"{kind}/{slug}", f"the ticket {slug} is in the tracker") for slug in tickets for kind in KINDS),
        *((directory, f"the ticket {slug} cites it") for slug, text in tickets.items() for directory in CITED.findall(text)),
        *((f"{kind}/{name}", f"the branch {branch} has its name") for name, branch in named.items() if name not in leaving for kind in KINDS),
        *((directory, f"the branch {branch} changes it and is not merged") for directory, branch in unmerged(agent, under)),
        *((directory, f"the research note {path.name} cites it") for path, text in notes.items() for directory in CITED.findall(text)),
    ]))


def unmerged(agent: Repo, under: str) -> Iterator[tuple[str, str]]:
    """Each directory a branch changes past where it left the commit checked out, with the branch."""
    at = agent.refs().at
    for ref, tip in at.items():
        if not ref.startswith("refs/heads/") or not (base := merge_base(agent, tip, at["HEAD"])) or base == tip:
            continue
        for path in (path for kind in KINDS for path in agent.changed(base, tip, f"{under}{kind}")):
            kind, name, *inside = path.removeprefix(under).split("/")
            if inside:
                yield f"{kind}/{name}", ref.removeprefix("refs/heads/")


def research_notes(beside: Path) -> dict[Path, str]:
    """Each research note of the agent directory `beside`, by its path."""
    return {path: path.read_text() for path in sorted((beside / "research").rglob("*.md"))}
