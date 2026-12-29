"""One repo's history and refs: the reads (`Repo`), git's answer to them (`Git`), a repo held in
memory that answers them too (`InMemory`), and the questions asked of either, as functions.

A rule takes a `Repo` and asks the functions, so a check hands it an `InMemory` one and starts no
process. `test_history.py` puts the same histories to both and to git's own commands. A check that
needs a real repo describes it as an `InMemory` one and writes it to disk (`InMemory.write`).

A name is what git takes for a commit: a branch, a remote-tracking branch or a tag, by its short or
its full name, `HEAD`, or a commit's SHA or an unambiguous prefix of one. `HEAD~2`, `a..b` and the
like are not read.
"""

from __future__ import annotations

import functools
import hashlib
import heapq
import os
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Refs:
    out: str | None  # the branch checked out, by its short name; None where HEAD is detached or its branch has no commit
    at: Mapping[str, str]  # each ref's commit, by the ref's full name, and HEAD's


@dataclass(frozen=True)
class Commit:
    parents: tuple[str, ...]
    committed: int


@dataclass(frozen=True)
class Message:
    short: str  # the commit's SHA as git abbreviates it
    authored: int
    subject: str
    tickets: tuple[str, ...]  # its `Ticket:` trailers' values


class Repo(Protocol):
    top: Path  # the checkout it is read in

    def refs(self) -> Refs:
        """Every ref as it stands at this call."""

    def commits(self, *shas: str) -> Mapping[str, Commit]:
        """At least every commit `shas` reach, by SHA."""

    def messages(self, shas: Iterable[str]) -> Mapping[str, Message]:
        """At least the message of each of `shas`."""

    def abbreviated(self, prefix: str) -> str | None:
        """The one commit whose SHA starts with `prefix`, whether or not a ref reaches it."""

    def unpicked(self, upstream: str, head: str) -> bool:
        """Whether `head` holds a commit, merges aside, whose patch no commit of `upstream` carries
        (`git cherry`). True where either names nothing."""

    def origin_url(self) -> str | None: ...

    def origin_head(self) -> str | None:
        """The branch `origin/HEAD` names, by its short name; None where it names none."""

    def text(self, commit: str, path: str) -> str | None:
        """The file at `path` in `commit`, `path` from the top; None where either is none."""

    def changed(self, one: str, other: str, under: str) -> list[str]:
        """The files at or below `under` that differ between two commits, sorted, a renamed one by both its names."""

    def wrote(self, tip: str, path: str, removed: bool = False) -> str | None:
        """The newest commit in `tip`'s history that changed the file at `path`, as `git log -- <path>`
        walks it; with `removed`, the newest on any side of any merge that took it out."""

    def removed_since(self, since: str, tip: str, under: str) -> frozenset[str] | None:
        """The files below `under` that a commit in `tip`'s history and not in `since`'s took out, as
        `wrote` finds one; None where `tip`'s history does not hold the commit `since`."""


# ---- the questions ---------------------------------------------------------

# Where git looks a short name up, in its order (gitrevisions(7)).
LOOKED_UP = ("{}", "refs/{}", "refs/tags/{}", "refs/heads/{}", "refs/remotes/{}", "refs/remotes/{}/HEAD")
SHA = re.compile(r"[0-9a-f]{40}")
PREFIX = re.compile(r"[0-9a-fA-F]{4,}")  # the shortest git takes


def commit_of(repo: Repo, name: str) -> str | None:
    """The commit `name` names; None where it names none, or is a prefix several share."""
    return commits_of(repo, name)[0]


def commits_of(repo: Repo, *names: str) -> list[str | None]:
    """Each name's commit, as `commit_of` answers it, over one reading of the refs."""
    at = {} if all(SHA.fullmatch(name) for name in names) else repo.refs().at
    return [next((at[ref] for form in LOOKED_UP if (ref := form.format(name)) in at), None) or repo.abbreviated(name) for name in names]


def reached(repo: Repo, commit: str, onto: str) -> bool:
    """Whether `commit` is in `onto`'s history; False where either names nothing."""
    one, other = commits_of(repo, commit, onto)
    return one is not None and other is not None and one in ancestry(repo, other)


def merge_base(repo: Repo, commit: str, *others: str) -> str | None:
    """The best common ancestor of `commit` and any of `others`, the newest where there are several;
    None where they share none or one of them names nothing."""
    tip, *rest = commits_of(repo, commit, *others)
    if tip is None or None in rest:
        return None
    theirs, commits = [ancestry(repo, one) for one in rest], repo.commits(tip)
    shared, seen, todo = set(), set(), [tip]
    while todo:  # down from the tip, no further than the first shared commit on each way
        if (one := todo.pop()) in seen:
            continue
        seen.add(one)
        if any(one in held for held in theirs):
            shared.add(one)
        else:
            todo += commits[one].parents
    best = [one for one in shared if not any(one != other and one in ancestry(repo, other) for other in shared)]
    return max(best, key=lambda one: (commits[one].committed, one), default=None)


def first_parents(repo: Repo, name: str) -> list[str]:
    """The commit `name` names and its first parents, newest first; none where it names nothing."""
    line, sha = [], commit_of(repo, name)
    commits = repo.commits(sha) if sha else {}
    while sha:
        line.append(sha)
        sha = next(iter(commits[sha].parents), None)
    return line


def beyond(repo: Repo, tip: str, *excluded: str) -> list[str]:
    """The commits `tip` holds and none of `excluded` does, in `git log`'s order: newest first."""
    start, *held = commits_of(repo, tip, *excluded)
    if start is None:
        return []
    seen = set().union(*(ancestry(repo, sha) for sha in held if sha))
    commits, found, queued = repo.commits(start), [], []

    def queue(sha: str) -> None:
        if sha not in seen:
            seen.add(sha)
            heapq.heappush(queued, (-commits[sha].committed, len(seen), sha))

    queue(start)
    while queued:
        found.append(heapq.heappop(queued)[-1])
        for parent in commits[found[-1]].parents:
            queue(parent)
    return found


@dataclass(frozen=True)
class Merge:
    """A merge commit on a branch's first-parent line."""

    parents: tuple[str, ...]
    subject: str
    tickets: tuple[str, ...]


def merges(repo: Repo, onto: str) -> list[Merge]:
    """The merges on `onto`'s first-parent line, newest first; none where `onto` names nothing."""
    line = first_parents(repo, onto)
    commits = repo.commits(*line[:1])
    made = [sha for sha in line if len(commits[sha].parents) > 1]
    said = repo.messages(made)
    return [Merge(commits[sha].parents, said[sha].subject, said[sha].tickets) for sha in made]


@functools.lru_cache(maxsize=64)
def ancestry(repo: Repo, sha: str) -> frozenset[str]:
    """`sha` and every commit it reaches, which no later commit changes."""
    commits, seen, todo = repo.commits(sha), set(), [sha]
    while todo:
        if (one := todo.pop()) not in seen:
            seen.add(one)
            todo += commits[one].parents
    return frozenset(seen)


# ---- git -------------------------------------------------------------------


def run_git(top: Path, *args: str, given: str | None = None) -> subprocess.CompletedProcess:
    """Run in the repo `top` is in, whatever the environment names: git hands a hook fired in a
    linked worktree `GIT_DIR`, which would make `top` itself the work tree's top, and the commit
    hook would find no tracker in a worker's worktree. `GIT_INDEX_FILE` stays, since it is the
    index the commit is made of."""
    env = {key: value for key, value in os.environ.items() if key not in ("GIT_DIR", "GIT_WORK_TREE")}
    return subprocess.run(["git", "-C", str(top), *args], input=given, capture_output=True, text=True,
                          errors="surrogateescape", env=env)


class Git:
    """The repo at `top` as git answers for it. What a SHA names never changes, so each commit and
    message is read once in this object's life, a repo's whole graph in one call; what can move (a
    ref, a prefix) is asked through `run` at every question."""

    def __init__(self, top: Path | str, run: Callable[..., subprocess.CompletedProcess] = run_git) -> None:
        self.top, self.run = Path(top), run
        self.graph: dict[str, Commit] = {}
        self.said: dict[str, Message] = {}

    def refs(self) -> Refs:
        # An annotated tag stands for the commit it tags.
        shape = "%(HEAD)%(refname) %(if)%(*objectname)%(then)%(*objectname)%(else)%(objectname)%(end)"
        out, at = None, {}
        for line in must(self.run(self.top, "for-each-ref", f"--format={shape}")).splitlines():
            ref, sha = line[1:].split(" ")
            at[ref] = sha
            if line[0] == "*":
                out, at["HEAD"] = ref.removeprefix("refs/heads/"), sha
        if out is None and (detached := self.run(self.top, "rev-parse", "-q", "--verify", "HEAD").stdout.strip()):
            at["HEAD"] = detached
        return Refs(out, at)

    def commits(self, *shas: str) -> Mapping[str, Commit]:
        if new := [sha for sha in shas if sha not in self.graph]:
            said = must(run_git(self.top, "rev-list", "--no-commit-header", "--format=%H %ct %P", "--all", *new))
            found = {}
            for line in said.splitlines():
                sha, committed, *parents = line.split()
                found[sha] = Commit(tuple(parents), int(committed))
            self.graph.update(found)  # at once, so a thread that finds a commit here finds its ancestors too
        return self.graph

    def messages(self, shas: Iterable[str]) -> Mapping[str, Message]:
        if new := [sha for sha in shas if sha not in self.said]:
            shape = "--format=%H%x1f%h%x1f%at%x1f%s%x1f%(trailers:key=Ticket,valueonly,unfold,separator=%x1f)"
            said = must(run_git(self.top, "rev-list", "--no-commit-header", "--no-walk", shape, "--stdin", given="\n".join(new)))
            for line in said.removesuffix("\n").split("\n"):
                sha, short, authored, subject, *tickets = line.split("\x1f")
                self.said[sha] = Message(short, int(authored), subject, tuple(one for one in tickets if one))
        return self.said

    def abbreviated(self, prefix: str) -> str | None:
        if prefix in self.graph:
            return prefix
        if not PREFIX.fullmatch(prefix):
            return None
        return self.run(self.top, "rev-parse", "-q", "--verify", f"{prefix}^{{commit}}").stdout.strip() or None

    def unpicked(self, upstream: str, head: str) -> bool:
        said = self.run(self.top, "cherry", upstream, head)
        return said.returncode != 0 or any(line.startswith("+") for line in said.stdout.splitlines())

    def origin_url(self) -> str | None:
        return self.run(self.top, "config", "--get", "remote.origin.url").stdout.strip() or None

    def origin_head(self) -> str | None:
        said = self.run(self.top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD").stdout.strip()
        return said.removeprefix("origin/") or None

    def text(self, commit: str, path: str) -> str | None:
        said = self.run(self.top, "cat-file", "blob", f"{commit}:{path}")
        return said.stdout if said.returncode == 0 else None

    def changed(self, one: str, other: str, under: str) -> list[str]:
        return must(self.run(self.top, "diff", "--name-only", "--no-renames", one, other, "--", under)).splitlines()

    def wrote(self, tip: str, path: str, removed: bool = False) -> str | None:
        # without --full-history git follows one side alone of a merge whose sides agree on the file, both lacking it
        only = ("--full-history", "--diff-filter=D") if removed else ()
        return self.run(self.top, "log", "-1", *only, "--format=%H", tip, "--", path).stdout.strip() or None

    def removed_since(self, since: str, tip: str, under: str) -> frozenset[str] | None:
        if since == tip:
            return frozenset()
        if self.run(self.top, "merge-base", "--is-ancestor", since, tip).returncode != 0:
            return None
        # a file renamed is one taken out, as where `wrote` asks for it alone
        said = must(self.run(self.top, "log", "--full-history", "--diff-filter=D", "--no-renames", "--format=", "--name-only", "-z", f"{since}..{tip}", "--", under))
        return frozenset(name for name in said.split("\0") if name)


def must(done: subprocess.CompletedProcess) -> str:
    if done.returncode != 0:
        raise OSError(f"{' '.join(done.args[:4])} failed: {done.stderr.strip()}")
    return done.stdout


# ---- in memory -------------------------------------------------------------


@dataclass(eq=False)
class InMemory:
    """A repo as data, which a check builds and changes as it likes. A commit's SHA is the one git
    gives it, unless the check calls it by an `id` of its own."""

    head: str = "main"  # the branch checked out, by its short name, or the commit where HEAD is detached
    tips: dict[str, str] = field(default_factory=dict)  # each ref's commit, by the ref's full name
    url: str | None = None  # origin's
    trunk: str | None = None  # the branch `origin/HEAD` names, where it names one
    top: Path = Path()
    graph: dict[str, Commit] = field(default_factory=dict)
    said: dict[str, Message] = field(default_factory=dict)
    trees: dict[str, dict[str, str]] = field(default_factory=dict)  # each commit's files, text by path

    def commit(self, subject: str, *parents: str, files: Mapping[str, str | None] | None = None, at: int = 0,
               authored: int | None = None, tickets: Sequence[str] = (), id: str | None = None) -> str:
        """A new commit, reached by no ref yet: its first parent's files with `files` written over them,
        one that is None taken out."""
        authored = at if authored is None else authored
        tree = {**(self.trees[parents[0]] if parents else {}), **(files or {})}
        tree = {path: text for path, text in tree.items() if text is not None}
        lines = [f"tree {tree_id(tree)}", *(f"parent {one}" for one in parents), f"author {WHO} {authored} +0000",
                 f"committer {WHO} {at} +0000", "", message(subject, tickets)]
        sha = id or object_id("commit", "\n".join(lines).encode())
        self.graph[sha], self.trees[sha] = Commit(parents, at), tree
        self.said[sha] = Message(sha[:7], authored, subject, tuple(tickets))
        return sha

    def refs(self) -> Refs:
        branch, at = f"refs/heads/{self.head}", dict(self.tips)
        if named := self.tips.get(f"refs/remotes/origin/{self.trunk}"):
            at["refs/remotes/origin/HEAD"] = named
        if branch in self.tips:
            return Refs(self.head, {**at, "HEAD": self.tips[branch]})
        return Refs(None, {**at, "HEAD": self.head} if self.head in self.graph else at)

    def commits(self, *shas: str) -> Mapping[str, Commit]:
        return self.graph

    def messages(self, shas: Iterable[str]) -> Mapping[str, Message]:
        return self.said

    def abbreviated(self, prefix: str) -> str | None:
        if prefix in self.graph:
            return prefix
        found = [sha for sha in self.graph if sha.startswith(prefix.lower())] if PREFIX.fullmatch(prefix) else []
        return found[0] if len(found) == 1 else None

    def unpicked(self, upstream: str, head: str) -> bool:
        if not (commit_of(self, upstream) and commit_of(self, head)):
            return True
        theirs, mine = ({self.patch(sha) for sha in beyond(self, one, other) if len(self.graph[sha].parents) < 2}
                        for one, other in ((upstream, head), (head, upstream)))
        return bool(mine - theirs)

    def origin_url(self) -> str | None:
        return self.url

    def origin_head(self) -> str | None:
        return self.trunk

    def text(self, commit: str, path: str) -> str | None:
        return self.trees.get(commit_of(self, commit), {}).get(path)

    def changed(self, one: str, other: str, under: str) -> list[str]:
        before, after = (self.trees[commit_of(self, name)] for name in (one, other))
        return sorted(path for path in before.keys() | after.keys()
                      if before.get(path) != after.get(path) and (path == under or path.startswith(f"{under}/")))

    def wrote(self, tip: str, path: str, removed: bool = False) -> str | None:
        start = commit_of(self, tip)
        queued, seen = [(0, 0, start)] if start else [], {start}
        while queued:
            sha = heapq.heappop(queued)[-1]
            text, parents = self.trees[sha].get(path), self.graph[sha].parents
            alike = [one for one in parents if self.trees[one].get(path) == text][:1]
            if not alike and (parents or text is not None) and (not removed or (text is None and len(parents) == 1)):
                return sha
            for one in parents if removed else alike or parents:  # git follows one parent that has the file as it is
                if one not in seen:
                    seen.add(one)
                    heapq.heappush(queued, (-self.graph[one].committed, len(seen), one))
        return None

    def removed_since(self, since: str, tip: str, under: str) -> frozenset[str] | None:
        if not reached(self, since, tip):
            return None
        new = [sha for sha in beyond(self, tip, since) if len(self.graph[sha].parents) == 1]
        return frozenset(path for sha in new for path, _, after in self.patch(sha) if after is None and path.startswith(f"{under}/"))

    def patch(self, sha: str) -> frozenset[tuple[str, str | None, str | None]]:
        """What the commit changes from its first parent: each path, its text before and its text after."""
        before, after = self.trees[self.graph[sha].parents[0]] if self.graph[sha].parents else {}, self.trees[sha]
        return frozenset((path, before.get(path), after.get(path)) for path in before.keys() | after.keys() if before.get(path) != after.get(path))

    def write(self, at: Path) -> Path:
        """This repo in git at `at`, by one `git fast-import`: its commits, those no ref reaches among
        them, its refs, HEAD and origin's URL. A repo already there keeps its commits and any ref this one
        lacks. No file is checked out."""
        for below in ("objects", "refs"):
            (at / ".git" / below).mkdir(parents=True, exist_ok=True)
        (at / ".git" / "HEAD").write_text(f"{self.head if self.head in self.graph else f'ref: refs/heads/{self.head}'}\n")
        if self.url:
            with open(at / ".git" / "config", "a") as config:
                config.write(f'[remote "origin"]\n\turl = {self.url}\n')
        if self.trunk:
            named = at / ".git" / "refs" / "remotes" / "origin" / "HEAD"
            named.parent.mkdir(parents=True, exist_ok=True)
            named.write_text(f"ref: refs/remotes/origin/{self.trunk}\n")
        mark = {sha: f":{n}" for n, sha in enumerate(self.graph, start=1)}
        stream = []
        for sha, one in self.graph.items():
            said = self.said[sha]
            stream += [f"reset {SCRATCH}", "", f"commit {SCRATCH}", f"mark {mark[sha]}", f"author {WHO} {said.authored} +0000",
                       f"committer {WHO} {one.committed} +0000", data(message(said.subject, said.tickets)),
                       *(f"{'merge' if n else 'from'} {mark[parent]}" for n, parent in enumerate(one.parents)),
                       *(f"D {path}" if text is None else f"M 100644 inline {path}\n{data(text)}"
                         for path, _, text in sorted(self.patch(sha), key=lambda change: (change[2] is not None, change[0]))),
                       "", f"get-mark {mark[sha]}"]
        stream += [f"reset {SCRATCH}", ""]  # a branch reset to nothing is not written
        for ref, sha in self.tips.items():
            stream += [f"reset {ref}", f"from {mark[sha]}", ""]
        made = must(run_git(at, "-c", "fastimport.unpackLimit=0", "fast-import", "--quiet", "--force", given="\n".join(stream) + "\n"))
        assert made.split() == list(self.graph), "git gives a commit another SHA than its id here"
        return at


WHO = "checks <checks@example.com>"
SCRATCH = "refs/scratch"


def message(subject: str, tickets: Sequence[str]) -> str:
    return subject + "\n" + ("\n" + "".join(f"Ticket: {one}\n" for one in tickets) if tickets else "")


def data(text: str) -> str:
    return f"data {len(text.encode())}\n{text}"


def object_id(kind: str, content: bytes) -> str:
    return hashlib.sha1(f"{kind} {len(content)}\0".encode() + content).hexdigest()


def tree_id(files: Mapping[str, str]) -> str:
    """The SHA git gives a tree of these files, which sorts a directory as if its name ended in `/`."""
    entries, below = [], {}
    for path, text in files.items():
        name, inside, rest = path.partition("/")
        if inside:
            below.setdefault(name, {})[rest] = text
        else:
            entries.append((name.encode(), b"100644 " + name.encode(), object_id("blob", text.encode())))
    entries += [(f"{name}/".encode(), b"40000 " + name.encode(), tree_id(held)) for name, held in below.items()]
    return object_id("tree", b"".join(entry + b"\0" + bytes.fromhex(sha) for _, entry, sha in sorted(entries)))
