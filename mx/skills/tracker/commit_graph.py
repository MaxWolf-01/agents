"""The tracker's History over commit graphs held in memory, one per repo: what a check hands the
tracker's rules in place of git, so a property runs on generated graphs with no repo on disk.
`test_tracker.py` holds it to git's answers on the same graphs.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from tracker import Merge


@dataclass(frozen=True)
class Commit:
    parents: tuple[str, ...]
    subject: str
    tickets: tuple[str, ...] = ()  # its `Ticket:` trailers' values


@dataclass
class Repo:
    """One repo's commits, branches by full name (`refs/heads/main`), and the branch it has out."""

    head: str = "main"
    refs: dict[str, str] = field(default_factory=dict)
    commits: dict[str, Commit] = field(default_factory=dict)

    def commit(self, subject: str, *parents: str, tickets: tuple[str, ...] = ()) -> str:
        """A new commit, its sha drawn from what it holds as git's is."""
        made = Commit(tuple(parents), subject, tickets)
        sha = hashlib.sha1(repr((made, len(self.commits))).encode()).hexdigest()
        self.commits[sha] = made
        return sha

    def resolve(self, name: str) -> str | None:
        """The commit `name` names, as git reads a name: a ref, a branch, a remote-tracking branch,
        or a commit's sha or an unambiguous prefix of one."""
        for ref in (name, f"refs/heads/{name}", f"refs/remotes/{name}"):
            if ref in self.refs:
                return self.refs[ref]
        hits = [sha for sha in self.commits if sha.startswith(name)] if len(name) >= 4 else []
        return hits[0] if len(hits) == 1 else None

    def ancestry(self, sha: str) -> set[str]:
        """`sha` and every commit it reaches."""
        seen, todo = set(), [sha]
        while todo:
            if (one := todo.pop()) not in seen:
                seen.add(one)
                todo.extend(self.commits[one].parents)
        return seen

    def best_bases(self, commit: str, *others: str) -> set[str]:
        """Every best common ancestor of `commit` and any of `others`: git's merge-base answers
        one of them."""
        shas = [self.resolve(one) for one in (commit, *others)]
        if None in shas:
            return set()
        common = self.ancestry(shas[0]) & set().union(*(self.ancestry(one) for one in shas[1:]))
        return {one for one in common if not any(one != other and one in self.ancestry(other) for other in common)}


@dataclass
class Graphs:
    """The History of the repos at the tops `repos` maps."""

    repos: dict[Path, Repo]

    def __post_init__(self) -> None:
        self.repos = {top.resolve(): repo for top, repo in self.repos.items()}

    def at(self, top: Path) -> Repo:
        return self.repos[Path(top).resolve()]

    def head(self, top: Path) -> str:
        return self.at(top).head

    def refs(self, top: Path) -> Mapping[str, str]:
        return dict(self.at(top).refs)

    def reached(self, top: Path, commit: str, onto: str) -> bool:
        repo = self.at(top)
        one, other = repo.resolve(commit), repo.resolve(onto)
        return one is not None and other is not None and one in repo.ancestry(other)

    def merge_base(self, top: Path, commit: str, *others: str) -> str | None:
        """One of the best common ancestors, the least by sha: where there are several, as on a
        criss-cross, git picks its own, so a rule reading one answers alike only where there is one."""
        return min(self.at(top).best_bases(commit, *others), default=None)

    def merges(self, top: Path, onto: str) -> list[Merge]:
        repo, found = self.at(top), []
        sha = repo.resolve(onto)
        while sha is not None:
            made = repo.commits[sha]
            if len(made.parents) > 1:
                found.append(Merge(made.parents, made.subject, made.tickets))
            sha = made.parents[0] if made.parents else None
        return found

    def has_commit(self, top: Path, sha: str) -> bool:
        return self.at(top).resolve(sha) is not None
