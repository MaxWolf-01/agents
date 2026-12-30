"""A tracker's ticket files as data, and the rules each is held to: what every command of `tracker.py`
reads, and `tracker_data.py`, which imports no tyro: loading it takes longer than that read does.
"""

from __future__ import annotations

import contextlib
import functools
import re
import subprocess
import sys
import threading
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Callable, Container, Iterable, Iterator, Literal, Sequence, get_args

import yaml

from agent_repo import TICKETS, tickets_at  # beside this script
from history import Git, Repo, run_git  # beside this script

# libyaml's loader where PyYAML was built with it: the same safe subset, several times faster
SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

Status = Literal["proposed", "open", "claimed", "review", "done"]
Size = Literal["XS", "S", "M", "L", "XL"]
Priority = Literal[1, 2, 3, 4, 5]
Field = Literal["status", "parent", "blocked-by", "needs-user", "close-out", "unseen", "priority", "size", "repos", "diff", "gh", "reports"]
STATUSES, SIZES, PRIORITIES = get_args(Status), get_args(Size), get_args(Priority)
FIELDS = get_args(Field)
LIST_FIELDS = ("blocked-by", "repos", "diff", "gh", "reports")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
GH_REF = re.compile(r"[\w.-]+/[\w.-]+#\d+")
REPO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
# `<repo>@<first>..<last>`, the repo `code`, `agent` or a listed one's name; a bare range is the code repo's
RANGE = re.compile(rf"(?:({REPO_NAME.pattern})@)?[0-9a-f]{{7,40}}\.\.([0-9a-f]{{7,40}})")
SHA = re.compile(r"[0-9a-f]{7,40}")
OWN_REPOS = (None, "code", "agent")  # what a range names a repo every project has by

REPO_LIST = "repos.toml"  # beside the tickets, in the agent repo


def as_data(ticket: Ticket, tracker: Tracker) -> dict:
    return {**own_data(ticket), **relatives(ticket.slug, tracker)}


def own_data(ticket: Ticket) -> dict:
    """What `data` says of a ticket that its own file decides."""
    return {
        "slug": ticket.slug, "path": str(ticket.path), "status": ticket.status,
        "parent": ticket.parent, "blocked-by": ticket.blocked_by, "needs-user": ticket.needs_user,
        "close-out": ticket.close_out, "unseen": ticket.unseen, "priority": ticket.meta.get("priority"), "size": ticket.meta.get("size"),
        "repos": ticket.repos,
        "diff": [str(one) for one in ticket.meta.get("diff") or []],
        "gh": [str(one) for one in ticket.meta.get("gh") or []],
        "reports": [str(one) for one in ticket.meta.get("reports") or []],
        "title": ticket.title, "brief": ticket.brief,
        "sections": [{"heading": s.heading, "line": s.line, "text": s.text} for s in ticket.sections],
        "questions": [asdict(one) for one in ticket.questions],
        "assumptions": [asdict(one) for one in ticket.assumptions],
        "resolved": ticket.resolved,
        "properties": [asdict(one) for one in ticket.properties],
        "criteria": [asdict(one) for one in ticket.criteria],
    }


def relatives(slug: str, tracker: Tracker) -> dict:
    """What `data` says of a ticket that the rest of the tracker decides."""
    return {"children": [child.slug for child in tracker.children(slug)],
            "ancestors": [one.slug for one in tracker.ancestors(slug)] if slug in tracker.tickets else []}


# ---- the tracker -----------------------------------------------------------


@functools.cache
def git_at(top: Path) -> Repo:
    """The repo at `top`, each commit read once in this process."""
    return Git(top, tried)


def rooted_at(path: Path) -> Repo | None:
    """The repo whose root `path` is, None where it is none's."""
    top = tried(path, "rev-parse", "--show-toplevel") if path.is_dir() else None
    return git_at(path) if top and top.returncode == 0 and Path(top.stdout.strip()).resolve() == path else None


@dataclass(frozen=True)
class Tracker:
    """Every ticket of one `agent/tickets`, by slug and by path, and the repos its work lands in, which
    every rule reads through it. `collisions` holds the slugs two files claim, which the flat layout has
    no room for."""

    root: Path
    tickets: dict[str, Ticket]
    by_path: dict[Path, Ticket]
    collisions: dict[str, list[Path]]
    # what `retired` read, by slug: a tracker is read once per command, and its history only grows
    gone: dict[str, "Ticket | None"] = field(default_factory=dict, compare=False, repr=False)
    code: Repo | None = field(default=None, compare=False, repr=False)  # the code repo, None where the project is in no git checkout
    agent: Repo | None = field(default=None, compare=False, repr=False)  # the agent repo, which is the code repo where `agent/` is not one of its own yet
    tip: str = field(default="HEAD", compare=False, repr=False)  # the commit of the agent repo in whose history `retired` looks
    repos_toml: str = field(default="", compare=False, repr=False)  # the repo list's text
    repo_at: Callable[[Path], Repo | None] = field(default=lambda path: None, compare=False, repr=False)  # the listed repo whose root a path is, None where it is none's

    @property
    def top(self) -> Path:
        """The checkout the ticket files are committed in."""
        return self.agent_repo().top

    def agent_repo(self) -> Repo:
        if self.agent is None:
            raise Refused([f"{self.root} is in no git checkout"])
        return self.agent

    def repos(self) -> list[Repo]:
        """The repos a round lands in, the code repo and the agent repo. One where the project's `agent/`
        is not one of its own yet, and then a linked worktree of it is that same repo seen from
        elsewhere, not a second one to land in."""
        agent = self.agent_repo()
        if self.code is None:
            raise Refused([f"{project_root(self.root)} is in no git checkout"])
        return [self.code, agent] if agent.top != project_root(self.root) else [self.code]

    def listing(self) -> dict[str, dict]:
        """The repo list, its tables by name. It opens no repo, so a ticket's names are checked against it
        without a git command per ticket."""
        return tables(self.root.parent / REPO_LIST, self.repos_toml)

    def listed(self, name: str) -> Listed:
        """The listed repo `name`: its absolute path, which is a git repo's root, and its trunk, which the
        repo has, locally or at `origin`."""
        listing, file = self.listing(), self.root.parent / REPO_LIST
        if name not in listing:
            raise Refused([f"`{name}` names no repo {file} lists"])
        table = listing[name]
        path = listed_path(self.root, table)
        repo = self.repo_at(path)
        if repo is None:
            raise Refused([f"{file}: `[{name}]` path {path} is no git repo's root"])
        integration = table.get("integration") or repo.origin_head()
        if not integration:
            raise Refused([f"{file}: `[{name}]` names no `integration`, and {path} has no origin/HEAD to read it from; name the branch its tickets merge into"])
        if not integration_refs(repo, integration):
            raise Refused([f"{file}: `[{name}]` integration {integration} is no branch of {path}, locally or at origin"])
        return Listed(name, path, integration, table.get("check", ""), table.get("setup", ""), repo)

    def ticket(self, slug: str) -> Ticket:
        if slug not in self.tickets:
            raise Refused([f"no ticket {slug} at {self.root / f'{slug}.md'}"])
        return self.tickets[slug]

    def retired(self, slug: str) -> Ticket | None:
        """The done ticket `tracker retire` took out under `slug`, as its file read in the commit
        before the one that removed it; None where no done ticket of that slug left. A ticket that
        stays may still wait on it, and its history is where it is read from then."""
        if slug not in self.gone:
            self.gone[slug] = self.read_retired(slug)
        return self.gone[slug]

    def read_retired(self, slug: str) -> Ticket | None:
        if self.agent is None or not SLUG.fullmatch(slug):
            return None
        path = self.root / f"{slug}.md"
        name = name_in(self.agent, path)
        removed = self.agent.wrote(self.tip, name, removed=True)
        if removed is None:
            return None
        ticket = read(path, self.agent.text(self.agent.commits(removed)[removed].parents[0], name))
        return ticket if ticket.status == "done" else None

    def found(self, slug: str) -> Ticket:
        """A ticket that stays, else one retired, read from its history (`retired`); refused where
        neither is."""
        if slug in self.tickets:
            return self.tickets[slug]
        if gone := self.retired(slug):
            return gone
        raise Refused([f"no ticket {slug} at {self.root / f'{slug}.md'}, and none retired from there"])

    def at_path(self, path: Path) -> Ticket:
        if path not in self.by_path:
            raise Refused([f"no ticket at {path}"])
        return self.by_path[path]

    def ancestors(self, slug: str) -> list[Ticket]:
        """The ticket's parent, its parent's parent, and so on: the context it is built in."""
        found, seen = [], {slug}
        parent = self.tickets[slug].parent
        while parent and parent not in seen and parent in self.tickets:
            seen.add(parent)
            found.append(self.tickets[parent])
            parent = self.tickets[parent].parent
        return found

    def children(self, slug: str) -> list[Ticket]:
        return list(self.by_parent.get(slug, ()))

    @functools.cached_property
    def by_parent(self) -> dict[str | None, list[Ticket]]:
        found: dict[str | None, list[Ticket]] = {}
        for one in self.tickets.values():
            found.setdefault(one.parent, []).append(one)
        return found

    def with_ticket(self, ticket: Ticket) -> "Tracker":
        """The tracker as one ticket's text would leave it: what a write is checked against."""
        return replace(self, tickets={**self.tickets, ticket.slug: ticket},
                       by_path={**self.by_path, ticket.path: ticket})


class Refused(Exception):
    """What the tracker's rules forbid, said with the rule that forbids it."""

    def __init__(self, said: Sequence[Refusal | str]) -> None:
        super().__init__("\n".join(str(line) for line in said))


def answered(command: Callable[[], int | None]) -> int:
    """The code `command` ends on, what it is refused said on stderr."""
    try:
        return command() or 0
    except OSError as missing:
        print(f"tracker: refused: {missing}", file=sys.stderr)
        return 1
    except Refused as no:
        said = str(no)
        print(f"tracker: refused:\n{said}" if "\n" in said else f"tracker: refused: {said}", file=sys.stderr)
        return 1


def tracker_root(start: Path) -> Path:
    """The tracker of the project at `start` (`tickets_at`), refused where it has none."""
    if (root := tickets_at(start)) is None:
        raise Refused([f"no tracker at {start / TICKETS} or above it"])
    return root


def project_root(root: Path) -> Path:
    """The code repo's root, from the tracker's: the directory the agent repo sits in. It is what a
    ticket's links are written from, what names the project, and what holds its code, whether or not
    `agent/` is a repo of its own yet."""
    return root.parent.parent


def tracker_of(root: Path, texts: dict[Path, str] | None = None, start: Path | None = None) -> Tracker:
    """The tracker `root` holds, or exactly the files `texts` names: the commit hook reads the
    staged text of every ticket the index has, never the worktree's. `start` is where its code repo is
    looked for (`repos_beside`), the working directory where none is given."""
    said = texts if texts is not None else {path: text_at(path) for path in sorted(root.glob("*.md"))}
    code, agent = repos_beside(root, start or Path.cwd())
    return replace(indexed(root, said), code=code, agent=agent, repos_toml=listing_text(root), repo_at=rooted_at)


def indexed(root: Path, said: dict[Path, str]) -> Tracker:
    """The tracker holding the files `said` gives, with no repo beside it."""
    by_path = {path: read(path, text) for path, text in sorted(said.items())}
    tickets: dict[str, Ticket] = {}
    collisions: dict[str, list[Path]] = {}
    for ticket in by_path.values():
        if ticket.slug in tickets:
            collisions.setdefault(ticket.slug, [tickets[ticket.slug].path]).append(ticket.path)
        else:
            tickets[ticket.slug] = ticket
    return Tracker(root, tickets, by_path, collisions)


def text_at(path: Path) -> str:
    """A ticket file's text, a byte that is no UTF-8 kept as git's output keeps one: `read` refuses it by
    its line, and a write to the ticket leaves it as it is."""
    return path.read_text(errors="surrogateescape")


def repos_beside(root: Path, start: Path) -> tuple[Repo | None, Repo | None]:
    """The code repo and the agent repo of the tracker at `root`, each None where it is in no git
    checkout. The code repo is the checkout `start` is in, where that is the code repo, since dispatch
    runs in the worktree a parent ticket is built in and the merge is there; its main checkout otherwise."""
    if not in_git(root):
        return None, None
    agent = toplevel(root)
    here_ = tried(start, "rev-parse", "--show-toplevel")
    code = Path(here_.stdout.strip()) if here_.returncode == 0 else None
    if code is None or (agent != project_root(root) and same_repo(code, agent)):
        code = project_root(root)
    return git_at(code) if in_git(code) else None, git_at(agent)


def name_in(repo: Repo, path: Path) -> str:
    """What `repo` calls the file or directory at `path`."""
    return str(path.resolve().relative_to(repo.top.resolve()))


def in_git(directory: Path) -> bool:
    return tried(directory, "rev-parse").returncode == 0


def same_repo(one: Path, other: Path) -> bool:
    """Whether two checkouts are two views of one repository: a linked worktree and the main
    checkout share a git directory and differ in path."""
    return git_common_dir(one) == git_common_dir(other)


def git_common_dir(top: Path) -> Path:
    return Path(git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()


# ---- what the tracker's rules refuse ---------------------------------------
# Every rule a ticket file is held to, each refusal naming the rule that refused it.


def unread_in(tickets: Iterable[Ticket], tracker: Tracker) -> dict[str, list[Refusal]]:
    """Those of `tickets` that do not read, by slug, each with what it is refused for. A ticket that cites
    a property which one refused for more than its citations does not state is not refused for that: what
    that one meant to state is not known."""
    refused = [one for one in tickets if refusals_of(one, tracker)]
    broken = {one.slug for one in refused if refusals_of(one, tracker, tracker.tickets)}
    return {one.slug: said for one in refused if (said := refusals_of(one, tracker, broken))}


def as_unread(ticket: Ticket, refusals: Sequence[Refusal]) -> dict:
    """What `data` says of a ticket that does not read."""
    return {"slug": ticket.slug, "path": str(ticket.path), "parent": ticket.parent,
            "refusals": [{"line": one.line, "what": one.what} for one in refusals]}


def refusals_of(ticket: Ticket, tracker: Tracker, unstated: Container[str] = ()) -> list[Refusal]:
    """What `ticket` says that no reader can read: what its own text refuses, its frontmatter, its
    layout, and every reference in it that names no ticket or property. A property of one of the tickets
    `unstated` is taken as stated."""
    found = list(ticket.refusals)
    found += frontmatter_refusals(ticket)
    found += layout_refusals(ticket, tracker)
    found += reference_refusals(ticket, tracker, unstated)
    return sorted(found, key=lambda refusal: (str(refusal.path), refusal.line, refusal.what))


def at(ticket: Ticket, key: str) -> int:
    return ticket.at.get(key, 1)


def refs_of(ticket: Ticket) -> list[tuple[str, object]]:
    """Every (field, reference) pair the ticket declares, `parent` and `blocked-by` alike."""
    parent = ticket.meta.get("parent")
    blocking = ticket.meta.get("blocked-by")
    return ([("parent", parent)] if parent is not None else []) + [
        ("blocked-by", ref) for ref in (blocking if isinstance(blocking, list) else [])
    ]


def frontmatter_refusals(ticket: Ticket) -> list[Refusal]:
    found, meta = [], ticket.meta
    refuse = lambda key, what: found.append(Refusal(ticket.path, at(ticket, key), what))  # noqa: E731

    for key in meta:
        if key == "type":
            refuse(key, "`type` is dropped, and a ticket whose deliverable is an answer is a ticket like any other; `needs-user` says whether the user is in the loop")
        elif key == "hinge":
            refuse(key, "`hinge` is gone: no child ticket is ruled alone; a shape later children build on is settled before the cut, and a shape question a build raises is a ticket question blocking its dependents")
        elif key not in FIELDS:
            refuse(key, f"`{key}` is no ticket field; a ticket declares {', '.join(FIELDS)}")

    status = meta.get("status")
    if status in ("draft", "confirmed"):
        refuse("status", f"`status: {status}` was a spec's, and a spec is a top-level ticket now; a ticket's status is one of {', '.join(STATUSES)}")
    elif status is None:
        refuse("status", f"no `status`; a ticket declares one of {', '.join(STATUSES)}")
    elif status not in STATUSES:
        refuse("status", f"`status: {status}` is no ticket status; a ticket declares one of {', '.join(STATUSES)}")

    for key, allowed in (("priority", PRIORITIES), ("size", SIZES)):
        value = meta.get(key)
        if value is None:
            refuse(key, f"no `{key}`; whoever files a ticket fills its priority and its size (the user's time on it)")
        elif value not in allowed:
            refuse(key, f"`{key}: {value}` is none of {', '.join(str(one) for one in allowed)}")

    if "needs-user" in meta and not isinstance(meta["needs-user"], bool):
        refuse("needs-user", "`needs-user` is true or false: whether the ticket is worked with the user rather than by a worker")
    if "close-out" in meta and not isinstance(meta["close-out"], bool):
        refuse("close-out", "`close-out` is true or false: whether the ticket is its parent's close-out review")
    elif meta.get("close-out") and not meta.get("parent"):
        refuse("close-out", "`close-out` marks the review of a parent ticket's tree, so it goes on a child of that parent")

    if "unseen" in meta and not isinstance(meta["unseen"], bool):
        refuse("unseen", "`unseen` is true or false: whether the build landed without the user having looked at it")

    # a list field is checked for being a list first: a bare scalar is a string, and walking it
    # would refuse the line once per character
    for key, written in ((key, meta[key]) for key in LIST_FIELDS if meta.get(key) is not None):
        if not isinstance(written, list):
            refuse(key, f"`{key}: {written}` is one value; `{key}` is a list, written `{key}: [{written}]`")
    for key, ref in refs_of(ticket):
        if what := unreadable_ref(ref):
            refuse(key, f"`{key}: {ref}` {what}")
    if meta.get("parent") == ticket.slug:
        refuse("parent", "a ticket is not its own parent ticket")

    for ref in meta.get("diff") if isinstance(meta.get("diff"), list) else []:
        if not RANGE.fullmatch(str(ref)):
            refuse("diff", f"`diff: {ref}` is no commit range; a round lands as `code@<sha>..<sha>` and `agent@<sha>..<sha>`, one per repo, and as `<name>@<sha>..<sha>` in a repo {REPO_LIST} lists by that name, and never as a branch name, since a ticket branch is deleted once it lands")
    for ref in meta.get("gh") if isinstance(meta.get("gh"), list) else []:
        if not GH_REF.fullmatch(str(ref)):
            refuse("gh", f"`gh: {ref}` is no reference; a reference is `owner/repo#number`")
    for ref in meta.get("reports") if isinstance(meta.get("reports"), list) else []:
        if not SHA.fullmatch(str(ref)):
            refuse("reports", f"`reports: {ref}` is no commit; `reports` lists the agent repo commit each report the ticket carries came from, by its SHA")
    return found


def unreadable_ref(ref: object) -> str | None:
    """Why a `parent` or `blocked-by` entry names no ticket, or None when it names one."""
    if isinstance(ref, int) or str(ref).isdigit():
        return "is a number; `NN` numbering is dropped, and a reference names the blocking ticket's slug"
    if "/" in str(ref):
        return "is `<feature>/NN`; a feature is a ticket now, and a reference names a slug"
    if not SLUG.fullmatch(str(ref)):
        return "is no slug; a slug is lower case words joined by hyphens"
    return None


def layout_refusals(ticket: Ticket, tracker: Tracker) -> list[Refusal]:
    """The tracker is flat, and a ticket's file name is its id."""
    name = ticket.path.name
    if name == "spec.md":
        return [Refusal(ticket.path, 1, "a spec is dropped, and becomes a top-level ticket named for the work, with the tickets sliced from it as its child tickets")]
    if re.fullmatch(r"\d\d-.*\.md", name):
        return [Refusal(ticket.path, 1, f"`{name}` carries a number; `NN` numbering is dropped, and the file is `agent/tickets/<slug>.md`")]
    if not SLUG.fullmatch(ticket.slug):
        return [Refusal(ticket.path, 1, f"`{name}` is no slug; a slug is lower case words joined by hyphens")]
    if ticket.path.parent != tracker.root:
        return [Refusal(ticket.path, 1, f"`{ticket.path.parent.name}/` is a feature directory; the tracker is flat, and a feature is a top-level ticket its tickets name as their `parent`")]
    return []


def reference_refusals(ticket: Ticket, tracker: Tracker, unstated: Container[str] = ()) -> list[Refusal]:
    """Every reference in the ticket resolves: its parent, what blocks it, and every property it
    cites through its ancestry, but for one of the tickets `unstated`."""
    found = []
    for key, ref in refs_of(ticket):
        if unreadable_ref(ref) is None and str(ref) not in tracker.tickets \
                and not (key == "blocked-by" and tracker.retired(str(ref))):
            found.append(Refusal(ticket.path, at(ticket, key), f"`{key}: {ref}` names no ticket at {tracker.root / f'{ref}.md'}"))
    if ticket.parent in tracker.tickets and ticket.slug in {one.slug for one in tracker.ancestors(ticket.parent)}:
        found.append(Refusal(ticket.path, at(ticket, "parent"), f"`parent: {ticket.parent}` closes a cycle; a ticket's ancestry is a line to a top-level ticket"))
    for ref, line in ticket.cites:
        slug, _, number = ref.partition("#")
        if slug not in tracker.tickets:
            found.append(Refusal(ticket.path, line, f"`{ref}` names no ticket at {tracker.root / f'{slug}.md'}"))
        elif slug not in unstated and number not in {one.id for one in tracker.tickets[slug].properties}:
            found.append(Refusal(ticket.path, line, f"`{ref}` names no property; {slug} states {', '.join(one.id for one in tracker.tickets[slug].properties) or 'none'}"))
    found += repo_refusals(ticket, tracker)
    for slug, claimed in tracker.collisions.items():
        if ticket.path in claimed:
            found.append(Refusal(ticket.path, 1, f"two files claim the slug {slug}: {', '.join(str(one) for one in claimed)}"))
    return found


def repo_refusals(ticket: Ticket, tracker: Tracker) -> list[Refusal]:
    """Every repo the ticket names is on the repo list: each `repos:` entry, and the repo of every
    `diff:` range that names neither the code repo nor the agent repo."""
    to_name = {"repos": f"a ticket names a repo {REPO_LIST} lists",
               "diff": f"a range lands in `code`, `agent` or a repo {REPO_LIST} lists, one per repo"}
    named = [("repos", f"repos: {name}", name) for name in ticket.repos]
    named += [("diff", f"diff: {written}", name) for written, name, _ in listed_ranges(ticket)]
    if not named:
        return []
    file = tracker.root.parent / REPO_LIST
    try:
        listing = tracker.listing()
    except Refused as unread:
        return [Refusal(ticket.path, at(ticket, named[0][0]), f"{file} cannot be read, so no repo a ticket names resolves: {unread}")]
    lists = f"it lists {', '.join(listing)}" if listing else f"the project lists none at {file}"
    return [Refusal(ticket.path, at(ticket, key), f"`{written}` names no repo; {to_name[key]}, and {lists}")
            for key, written, name in named if name not in listing]


def listed_ranges(ticket: Ticket) -> list[tuple[str, str, str]]:
    """(the range as written, the listed repo it names, its last commit), for every `diff:` range
    in a listed repo."""
    return [(found.group(0), found.group(1), found.group(2)) for found in ranges(ticket) if found.group(1) not in OWN_REPOS]


def ranges(ticket: Ticket) -> list[re.Match]:
    """Every `diff:` range that reads as one, matched: its group 1 the repo it names, 2 its last commit."""
    written = ticket.meta.get("diff")
    return [found for one in (written if isinstance(written, list) else []) if (found := RANGE.fullmatch(str(one)))]


# ---- what a ticket file holds ----------------------------------------------


@dataclass(frozen=True)
class Refusal:
    """One thing a ticket file says that no reader can read, addressed the way an editor jumps to it."""

    path: Path
    line: int
    what: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.what}"


@dataclass
class Bullet:
    """One bullet of a ticket file, read whole: `head` carries the lines the writer wrapped it onto,
    joined, since a reader that took the first line alone would drop the rest."""

    line: int
    indent: int
    head: str
    last: int  # the last line of the item, the lines nested under it included
    under: list["Bullet"] = field(default_factory=list)


@dataclass(frozen=True)
class Section:
    """One `## ` section: where its heading sits, its text, and the bullets under it."""

    heading: str
    line: int
    text: str
    bullets: list[Bullet]


@dataclass(frozen=True)
class Question:
    """One `- [Dn] **headline** detail` item under `## Questions`: a call only the user can make."""

    tag: str
    headline: str
    detail: str
    ruled: str | None
    answer: str
    line: int


@dataclass(frozen=True)
class Assumption:
    """One ``- A<n> `path:line`: text`` bullet: a call the worker made alone, anchored where it landed."""

    id: int
    path: str
    line: int | None
    text: str
    at: int


@dataclass(frozen=True)
class Property:
    """One `- P<n> …` bullet under `## Properties`: what holds for this ticket and its descendants."""

    id: str
    text: str
    line: int


@dataclass(frozen=True)
class Criterion:
    """One `- [ ]` item under `## Acceptance criteria`, and the properties it cites."""

    met: bool
    text: str
    cites: list[str]
    line: int


@dataclass(frozen=True)
class Ticket:
    """A ticket file as every reader gets it: its frontmatter, its body, and the constructs in the
    body that a machine reads. `refusals` is what no reader could read, in file order."""

    slug: str
    path: Path
    meta: dict
    at: dict[str, int]  # the line each frontmatter key sits on
    title: str | None
    brief: str
    body: str
    sections: list[Section]
    questions: list[Question]
    assumptions: list[Assumption]
    resolved: list[str]
    properties: list[Property]
    criteria: list[Criterion]
    cites: list[tuple[str, int]]  # every `<slug>#P<n>` the body carries, with its line
    refusals: list[Refusal]
    text: str  # the whole file

    @property
    def status(self) -> str:
        return str(self.meta.get("status", ""))

    @property
    def parent(self) -> str | None:
        parent = self.meta.get("parent")
        return str(parent) if parent else None

    @property
    def blocked_by(self) -> list[str]:
        return [str(ref) for ref in self.meta.get("blocked-by") or []]

    @property
    def repos(self) -> list[str]:
        written = self.meta.get("repos")
        return [str(one) for one in written] if isinstance(written, list) else []

    @property
    def needs_user(self) -> bool:
        return bool(self.meta.get("needs-user"))

    @property
    def close_out(self) -> bool:
        return bool(self.meta.get("close-out"))

    @property
    def unseen(self) -> bool:
        return bool(self.meta.get("unseen"))


@dataclass(frozen=True)
class Report:
    """What a worker hands back for its ticket, in the shapes the ticket file gives both: the
    closing comment its `## Comments` carries, and the questions its build raised. `refusals` is
    what no reader could read, in file order."""

    comment: str
    questions: str
    asked: list[Question]
    tags: list[str]  # every `[Dn]` it defines, its questions' and its details'
    assumptions: list[Assumption]
    refusals: list[Refusal]


NO_UTF8 = re.compile("[\udc80-\udcff]")  # what `surrogateescape` makes of a byte that is none
FENCED = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
BULLET = re.compile(r"^(\s*)-\s+(\S.*)$")
HEADING = re.compile(r"^##\s+(.+?)\s*$")
TITLE = re.compile(r"^#\s+(.+?)\s*$")
ASKED = re.compile(r"\[(D\d+)\]\s*(.*)", re.DOTALL)
HEADLINE = re.compile(r"\*\*(.+?)\*\*\s*(.*)", re.DOTALL)
RULED = re.compile(r"Ruled\s+(\d{4}-\d\d-\d\d)\s*:\s*(.*)", re.DOTALL)
SAYS_RULED = re.compile(r"^Ruled\b")
ASSUMED = re.compile(r"A(\d+)\s+`([^:`]+)(?::(\d+))?`:\s*(\S.*)", re.DOTALL)
SAYS_ASSUMED = re.compile(r"^A\d+\b")
ADDRESSED = re.compile(r"^Addressed:\s*(.*)$")
SAYS_ADDRESSED = re.compile(r"^\s*Addressed\b")
COMMENT = re.compile(r"C\d+")  # a comment id, as a review page exports one
PROPERTY = re.compile(r"P(\d+)\s+(\S.*)", re.DOTALL)
CRITERION = re.compile(r"\[([ xX])\]\s*(.*)", re.DOTALL)
CITED = re.compile(r"(?<![\w-])([a-z0-9][a-z0-9-]*)?#P(\d+)\b")
OLD_CLAIM = re.compile(r"^(?:\[[ xX]\]\s*)?\*{0,2}Property\b[ ]*(?:P\d+|,)")
# a session named by its id, as a path (`sessions/5309b83a-…`) or in words (`session 5309b83a`)
SESSION = re.compile(r"\bsessions?(?:/|\s+)`?([0-9a-f]{8})", re.IGNORECASE)
TURN = re.compile(r"\bturns/(\d+)\.md")
QUOTED = re.compile(r'"[^"\n]+"|“[^”\n]+”|^\s*>|^\s*(```|~~~)', re.MULTILINE)
QUOTE_BLOCK = re.compile(r"^\s*(>|```|~~~)")
CODE_SPAN = re.compile(r"`[^`\n]*`")
ANY_HEADING = re.compile(r"^#{1,6}\s")


def unfenced(text: str) -> str:
    """The text with its fenced code blanked and every offset kept: a bullet inside a fence is a
    shape the ticket quotes, not one of its own."""
    return FENCED.sub(lambda fence: re.sub(r"[^\n]", " ", fence.group()), text)


def bullets(lines: Sequence[tuple[int, str]]) -> list[Bullet]:
    """The bullet tree of a run of `(line number, text)`, each bullet read whole: a line indented
    under a bullet, and a line lazily continuing one (CommonMark), joins the bullet above it."""
    top: list[Bullet] = []
    stack: list[Bullet] = []
    blank = True
    for number, raw in lines:
        if marker := BULLET.match(raw):
            indent = len(marker.group(1))
            while stack and stack[-1].indent >= indent:
                stack.pop()
            opened = Bullet(line=number, indent=indent, head=marker.group(2).rstrip(), last=number)
            (stack[-1].under if stack else top).append(opened)
            stack.append(opened)
            for holding in stack:
                holding.last = number
            blank = False
            continue
        if not raw.strip():
            blank = True
            continue
        indent = len(raw) - len(raw.lstrip())
        if blank:
            while stack and indent <= stack[-1].indent:
                stack.pop()
        if stack:
            stack[-1].head += " " + raw.strip()
            for holding in stack:
                holding.last = number
        blank = False
    return top


def read(path: Path, text: str) -> Ticket:
    """A ticket file as data, with everything in it no reader could read collected as refusals."""
    refusals: list[Refusal] = []
    written_as, text = text, NO_UTF8.sub("\N{REPLACEMENT CHARACTER}", text)
    if text != written_as:
        refusals.append(Refusal(path, written_as[:NO_UTF8.search(written_as).start()].count("\n") + 1, "this line holds a byte that is no UTF-8"))
    meta, at, body_line, body = frontmatter(path, text, refusals)
    lines = [(body_line + n, line) for n, line in enumerate(unfenced(body).splitlines())]
    # the bullets and headings are found in the unfenced text, where a shape the ticket quotes is
    # not one of its own; a section's words are the file's own lines, fences and all
    raw = {body_line + n: line for n, line in enumerate(body.splitlines())}

    title = next((TITLE.match(line).group(1) for _, line in lines if TITLE.match(line)), None)
    if title is None:
        refusals.append(Refusal(path, body_line, "no `# ` heading; the H1 is the ticket's short name, which a board row shows"))
    written = sections(lines, raw)
    if not any(section.heading.lower() == "brief" for section in written):
        refusals.append(Refusal(path, body_line, "no `## Brief` section; the brief is what a row tells the user, reading cold"))

    questions = read_questions(path, written, dict(lines), refusals)
    assumptions = read_assumptions(path, lines, refusals)
    resolved = read_addressed(path, lines, refusals)
    properties = read_properties(path, written, refusals)
    criteria = read_criteria(path, written, refusals)
    cites = read_citations(path, lines, refusals)
    read_session_quotes(path, lines, raw, refusals)
    duplicates(path, [(q.tag, q.line) for q in questions] + detail_tags(written), "tag", refusals)
    duplicates(path, [(f"A{a.id}", a.at) for a in assumptions], "assumption", refusals)
    duplicates(path, [(p.id, p.line) for p in properties], "property", refusals)

    return Ticket(
        slug=path.stem, path=path, meta=meta, at=at, title=title,
        brief=brief_of(written), body=body, sections=written, questions=questions,
        assumptions=assumptions, resolved=resolved, properties=properties, criteria=criteria,
        cites=cites, refusals=sorted(refusals, key=lambda r: (r.line, r.what)), text=written_as,
    )


def read_report(path: Path, text: str) -> Report:
    """A worker's report as data. It is a ticket's two report sections and no frontmatter, so it is
    held to the rules those sections carry and to nothing a ticket declares."""
    refusals: list[Refusal] = []
    lines = [(number, line) for number, line in enumerate(unfenced(text).splitlines(), start=1)]
    raw = {number: line for number, line in enumerate(text.splitlines(), start=1)}
    written = sections(lines, raw)

    for section in written:
        if section.heading.lower() not in ("comments", "questions"):
            refusals.append(Refusal(path, section.line, f"`## {section.heading}` is no part of a report, and nothing would take it into the ticket; a report writes its closing comment under `## Comments` and the calls only the user can make under `## Questions`"))
    opens = written[0].line if written else len(lines) + 1
    for number, line in lines:
        if number < opens and line.strip():
            refusals.append(Refusal(path, number, "this text is under no heading, so nothing takes it into the ticket; the closing comment goes under `## Comments`"))
            break
    said = section_named(written, "comments")
    if not said:
        refusals.append(Refusal(path, 1, "no `## Comments` section; a report is the closing comment its ticket carries, and the questions the build raised"))

    asked = read_questions(path, written, dict(lines), refusals)
    assumptions = read_assumptions(path, lines, refusals)
    read_addressed(path, lines, refusals)
    read_citations(path, lines, refusals)
    tags = [(one.tag, one.line) for one in asked] + detail_tags(written)
    duplicates(path, tags, "tag", refusals)
    duplicates(path, [(f"A{one.id}", one.at) for one in assumptions], "assumption", refusals)
    return Report(
        comment="\n\n".join(section.text for section in said),
        questions="\n\n".join(section.text for section in section_named(written, "questions")),
        asked=asked,
        tags=[tag for tag, _ in tags],
        assumptions=assumptions,
        refusals=sorted(refusals, key=lambda one: (one.line, one.what)),
    )


def frontmatter(path: Path, text: str, refusals: list[Refusal]) -> tuple[dict, dict[str, int], int, str]:
    """(the frontmatter, the line each of its keys sits on, the line the body opens on, the body)."""
    match = re.match(r"\A---\n(.*?)\n---\n?(.*)", text, re.DOTALL)
    if not match:
        refusals.append(Refusal(path, 1, "no frontmatter; a ticket opens with `---` and declares status, priority and size"))
        return {}, {}, 1, text
    block = match.group(1)
    opens = block.count("\n") + 4  # the line the body starts on, which a refusal in the body counts from
    try:
        meta = yaml.load(block, Loader=SAFE_LOADER) or {}
    except (yaml.YAMLError, ValueError) as broken:  # a date the calendar does not have is a ValueError
        refusals.append(Refusal(path, 1, f"frontmatter is not YAML, {' '.join(str(broken).split())}"))
        return {}, {}, opens, match.group(2)
    if not isinstance(meta, dict):
        refusals.append(Refusal(path, 1, "frontmatter is not a mapping of fields"))
        return {}, {}, opens, match.group(2)
    at = {}
    for number, line in enumerate(block.splitlines(), start=2):
        if key := re.match(r"([\w-]+):", line):
            at.setdefault(key.group(1), number)
    return meta, at, opens, match.group(2)


def sections(lines: Sequence[tuple[int, str]], raw: dict[int, str]) -> list[Section]:
    """The `## ` sections in file order; what stands above the first of them is no section's."""
    found: list[Section] = []
    opened: tuple[str, int, list[tuple[int, str]]] | None = None
    for number, line in lines:
        if heading := HEADING.match(line):
            if opened:
                found.append(shut(opened, raw))
            opened = (heading.group(1), number, [])
        elif opened:
            opened[2].append((number, line))
    if opened:
        found.append(shut(opened, raw))
    return found


def shut(opened: tuple[str, int, list[tuple[int, str]]], raw: dict[int, str]) -> Section:
    heading, line, lines = opened
    text = "\n".join(raw[number] for number, _ in lines).strip("\n")
    return Section(heading=heading, line=line, text=text, bullets=bullets(lines))


def section_named(written: Sequence[Section], name: str) -> list[Section]:
    return [section for section in written if section.heading.lower() == name]


def brief_of(written: Sequence[Section]) -> str:
    return " ".join(" ".join(section.text.split()) for section in section_named(written, "brief")).strip()


def read_questions(
    path: Path, written: Sequence[Section], numbered: dict[int, str], refusals: list[Refusal]
) -> list[Question]:
    """Every question the ticket asks: a top-level bullet, as every reader of one looks for. A
    top-level bullet that is not a question is refused, since a reader takes it for the detail of
    the question above it. `numbered` is the body's unfenced lines by line, which is what a ruling
    that is no bullet of its own is found in."""
    found = []
    for section in section_named(written, "questions"):
        asking = False
        for bullet in flat(section.bullets):
            if bullet.indent and ASKED.fullmatch(bullet.head):
                refusals.append(Refusal(path, bullet.line, "this question is indented, and every reader of one looks for it at the start of a line"))
        for bullet in [bullet for bullet in section.bullets if not bullet.indent]:
            item = ASKED.fullmatch(bullet.head)
            if not item:
                if asking:
                    refusals.append(Refusal(path, bullet.line, "this bullet is read as part of the question above it; a question is `- [Dn] **headline** detail`"))
                continue
            asking = True
            found.append(question(path, bullet, item, numbered, refusals))
    return found


def question(
    path: Path, bullet: Bullet, item: re.Match, numbered: dict[int, str], refusals: list[Refusal]
) -> Question:
    ruling = next((RULED.fullmatch(under.head) for under in bullet.under if RULED.fullmatch(under.head)), None)
    for under in bullet.under:
        if SAYS_RULED.match(under.head) and not RULED.fullmatch(under.head):
            refusals.append(Refusal(path, under.line, "this ruling carries no date, so no reader takes the question as answered; a ruling is `Ruled <date>: the answer`"))
    # A line under the question that is no bullet of its own continues the question (CommonMark), so
    # its words land in the detail and the question stays open with nothing saying why.
    opens = {one.line for one in flat([bullet])}
    for number in range(bullet.line, bullet.last + 1):
        if number not in opens and RULED.fullmatch(numbered.get(number, "").strip()):
            refusals.append(Refusal(path, number, "this ruling is no bullet of its own, so every reader takes it for the question's detail and the question stays open; a ruling is `- Ruled <date>: the answer`, under its question"))
    headline = HEADLINE.fullmatch(item.group(2).strip())
    if not headline:
        refusals.append(Refusal(path, bullet.line, f"{item.group(1)} has no bold headline; a question is `- [Dn] **headline** detail`"))
    return Question(
        tag=item.group(1),
        headline=" ".join((headline.group(1) if headline else item.group(2)).split()),
        detail=" ".join((headline.group(2) if headline else "").split()),
        ruled=ruling.group(1) if ruling else None,
        answer=" ".join(ruling.group(2).split()) if ruling else "",
        line=bullet.line,
    )


def detail_tags(written: Sequence[Section]) -> list[tuple[str, int]]:
    """The `[Dn]` tags the closing comment's detail entries carry: one sequence with the questions'."""
    return [
        (tag.group(1), bullet.line)
        for section in section_named(written, "comments")
        for bullet in section.bullets
        if not bullet.indent and (tag := ASKED.fullmatch(bullet.head))
    ]


def read_assumptions(path: Path, lines: Sequence[tuple[int, str]], refusals: list[Refusal]) -> list[Assumption]:
    """Every assumption bullet, wherever the closing comment puts it, read whole."""
    found = []
    for bullet in flat(bullets(lines)):
        if not SAYS_ASSUMED.match(bullet.head):
            continue
        anchored = ASSUMED.fullmatch(bullet.head)
        if not anchored:
            refusals.append(Refusal(path, bullet.line, "this assumption has no anchor, and the review page would drop it; an assumption is ``- A<n> `path:line`: the call and why``"))
            continue
        found.append(Assumption(
            id=int(anchored.group(1)), path=anchored.group(2),
            line=int(anchored.group(3)) if anchored.group(3) else None,
            text=" ".join(anchored.group(4).split()), at=bullet.line,
        ))
    return found


def flat(tree: Iterable[Bullet]) -> Iterable[Bullet]:
    for bullet in tree:
        yield bullet
        yield from flat(bullet.under)


def read_addressed(path: Path, lines: Sequence[tuple[int, str]], refusals: list[Refusal]) -> list[str]:
    """The review comments a round's closing comment resolves: `Addressed: C1, C4`, at a line's start.
    The ids are the review page's, which is the one thing they can be: the page is what shows the
    user's comments, and marking one resolved is what the line is for."""
    found = []
    for number, line in lines:
        if not SAYS_ADDRESSED.match(line):
            continue
        listed = ADDRESSED.match(line)
        if not listed:
            refusals.append(Refusal(path, number, "this line resolves nothing; a round opens `Addressed: C1, C4`, at the start of a line"))
            continue
        named = [name for name in (name.strip() for name in listed.group(1).split(",")) if name]
        if not named:
            refusals.append(Refusal(path, number, "this line names no comment; a round that answers review comments opens `Addressed: C1, C4`"))
        for name in named:
            if COMMENT.fullmatch(name):
                found.append(name)
            else:
                refusals.append(Refusal(path, number, f"`{name}` is no comment id; `Addressed:` names the review page's comments as the page shows them, `C1`, `C4`, and never a ticket's own `Dn` tag"))
    return found


def read_properties(path: Path, written: Sequence[Section], refusals: list[Refusal]) -> list[Property]:
    found = []
    for section in section_named(written, "properties"):
        for bullet in section.bullets:
            stated = PROPERTY.fullmatch(bullet.head)
            if not stated:
                refusals.append(Refusal(path, bullet.line, "this property has no id to cite it by; a property is `- P<n> what always or never holds`"))
                continue
            found.append(Property(id=f"P{int(stated.group(1))}", text=" ".join(stated.group(2).split()), line=bullet.line))
    return found


def read_criteria(path: Path, written: Sequence[Section], refusals: list[Refusal]) -> list[Criterion]:
    found = []
    for section in section_named(written, "acceptance criteria"):
        for bullet in section.bullets:
            if OLD_CLAIM.match(bullet.head):
                refusals.append(Refusal(path, bullet.line, "a criterion does not stamp a property of its own; a property is stated once and cited `<slug>#P<n>`, read through the ticket's ancestry"))
                continue
            ticked = CRITERION.fullmatch(bullet.head)
            if not ticked:
                continue
            text = " ".join(ticked.group(2).split())
            found.append(Criterion(met=ticked.group(1) in "xX", text=text, cites=[ref for ref, _ in cited(text)], line=bullet.line))
    return found


def cited(text: str) -> list[tuple[str, int]]:
    """The `<slug>#P<n>` citations one line of prose carries; a bare `#P<n>` comes back bare, for the
    reader to refuse."""
    return [(f"{citation.group(1) or ''}#P{int(citation.group(2))}", citation.start()) for citation in CITED.finditer(text)]


def read_citations(path: Path, lines: Sequence[tuple[int, str]], refusals: list[Refusal]) -> list[tuple[str, int]]:
    """Every property the body cites, read off the bullets and the lines outside them: a bullet is
    read whole, so the column its writer wrapped at cannot change what it cites."""
    tree = list(flat(bullets(lines)))
    written = [(bullet.line, bullet.head) for bullet in tree] + outside(lines, tree)
    found = []
    for number, line in sorted(written):
        for ref, _ in cited(line):
            if ref.startswith("#"):
                refusals.append(Refusal(path, number, f"`{ref}` names no ticket; a property is cited `<slug>{ref}`"))
                continue
            found.append((ref, number))
    return found


def outside(lines: Sequence[tuple[int, str]], tree: Sequence[Bullet]) -> list[tuple[int, str]]:
    """The lines no bullet of `tree` holds."""
    inside = {number for bullet in tree for number in range(bullet.line, bullet.last + 1)}
    return [(number, line) for number, line in lines if number not in inside]


def read_session_quotes(path: Path, lines: Sequence[tuple[int, str]], raw: dict[int, str], refusals: list[Refusal]) -> None:
    """Refuse every session turn the body cites with no quote after it: in the bullet or paragraph
    that cites it, the bullets nested under it, or a quote block or fence right below. A session's
    records stay out of git until it ends, so a worker host can hold no copy of the turn a ticket
    points at: what the ticket takes from it has to be in the ticket. A turn is cited where the
    bullet or paragraph names its session by id before it."""
    words, last_line = dict(lines), max(raw, default=0)
    for first, cites_to, last in units(lines):
        text = "\n".join(words[number] for number in range(first, cites_to + 1))
        own = "\n".join(raw[number] for number in range(first, cites_to + 1))
        after = "\n".join(raw.get(number, "") for number in range(cites_to + 1, last + 1))
        below = next((raw[number] for number in range(last + 1, last_line + 1) if raw[number].strip()), "")
        named = list(SESSION.finditer(text))
        for turn in TURN.finditer(text):
            session = next((one for one in reversed(named) if one.start() < turn.start()), None)
            if session is None:
                continue
            rest = CODE_SPAN.sub(lambda span: " " * len(span.group()), own[turn.end():] + "\n" + after)
            if not QUOTED.search(rest) and not QUOTE_BLOCK.match(below):
                refusals.append(Refusal(path, first + text.count("\n", 0, turn.start()), f"session {session.group(1)}'s `turns/{turn.group(1)}.md` is cited with no quote after it; a session's records stay out of git until it ends, so no worker host has the turn, and a ticket quotes what it takes from one (in quote marks, a `>` block or a fence) with the path beside the quote"))


def units(lines: Sequence[tuple[int, str]]) -> list[tuple[int, int, int]]:
    """The body's bullets and paragraphs as `(first line, last line of its own words, last line)`:
    a bullet's own words stop where the first bullet nested under it starts, and its last line is
    that of the last bullet nested under it."""
    tree = list(flat(bullets(lines)))
    found = [(bullet.line, bullet.under[0].line - 1 if bullet.under else bullet.last, bullet.last) for bullet in tree]
    loose = dict(outside(lines, tree))
    run: list[int] = []
    for number, _ in [*lines, (None, "")]:
        if number in loose and loose[number].strip() and not ANY_HEADING.match(loose[number]):
            run.append(number)
        elif run:
            found.append((run[0], run[-1], run[-1]))
            run = []
    return found


def duplicates(path: Path, ids: Sequence[tuple[str, int]], what: str, refusals: list[Refusal]) -> None:
    seen: dict[str, int] = {}
    for name, line in ids:
        if name in seen:
            refusals.append(Refusal(path, line, f"{what} {name} is already taken, on line {seen[name]}; an id names one thing for good"))
        else:
            seen[name] = line


# ---- the repo list ---------------------------------------------------------
# The repos a project's tickets land in beside the code repo and the agent repo, `agent/repos.toml`.
# `tracker repos` is its one reader for every other tool; `--help` there says what it holds.


@dataclass(frozen=True)
class Listed:
    """One repo on the repo list."""

    name: str
    path: Path
    integration: str  # the branch its tickets merge into and are done on
    check: str  # what a merge into it has to pass; empty where the list names none
    setup: str  # what sets that merge's worktree up before the check; empty where the list names none
    repo: Repo


def repo_list(root: Path) -> dict[str, dict]:
    """The repo list beside the tracker at `root`, its tables by name, in the file's order; empty
    where the project has none."""
    return tables(root.parent / REPO_LIST, listing_text(root))


def listing_text(root: Path) -> str:
    path = root.parent / REPO_LIST
    return path.read_text() if path.is_file() else ""


@functools.cache
def tables(path: Path, text: str) -> dict[str, dict]:
    """The repo list's text read and held to its keys, once per text: a read of the whole tracker
    checks every ticket against it."""
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as broken:
        raise Refused([f"{path} is not TOML: {broken}"])
    said = []
    for name, table in parsed.items():
        if not isinstance(table, dict):
            said.append(f"{path}: `{name}` is no table; a listed repo is `[{name}]` with its `path` under it")
        elif not REPO_NAME.fullmatch(name):
            said.append(f"{path}: `[{name}]` is no name a range can carry; a listed repo's name is letters, digits, `-` and `_`")
        elif name in OWN_REPOS:
            said.append(f"{path}: `[{name}]` is what a range calls the project's {name} repo; a listed repo takes another name")
        elif not isinstance(table.get("path"), str) or not table["path"]:
            said.append(f"{path}: `[{name}]` has no `path`; it says where the repo is, from the project root or absolute")
        elif extra := sorted(set(table) - {"path", "integration", "check", "setup", "retro"}):
            said.append(f"{path}: `[{name}]` declares {', '.join(extra)}; a listed repo declares `path`, `integration`, `check`, `setup` and `retro`")
        elif not isinstance(table.get("integration", ""), str):
            said.append(f"{path}: `[{name}]` integration is no branch name")
        elif bad := [key for key in ("check", "setup") if not is_command_line(table.get(key, "-"))]:
            said.append(f"{path}: `[{name}]` {bad[0]} is no command line; it is one line with no tab, which `sh -c` runs on a merge into the repo")
        elif not isinstance(table.get("retro", True), bool):
            said.append(f"{path}: `[{name}]` retro is no boolean; it is `retro = false` to leave the repo out of the project's retro")
    refuse(said)
    return parsed


def is_command_line(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value.splitlines()) == 1 and "\t" not in value


def listed_path(root: Path, table: dict) -> Path:
    """The absolute path a table of the repo list names, opening nothing: `~` expanded, a relative
    path read from the project root."""
    path = Path(table["path"]).expanduser()
    return (path if path.is_absolute() else project_root(root) / path).resolve()


def integration_refs(repo: Repo, branch: str) -> list[str]:
    """Where `repo` holds its trunk: the local branch and `origin`'s, those it has. A
    merge counts in either, since a merge on the user's machine is local and a PR's is at origin."""
    held = repo.refs().at
    return [ref for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}") if ref in held]


def refuse(found: Sequence[Refusal | str]) -> None:
    if found:
        raise Refused(found)


# ---- git -------------------------------------------------------------------


def git(root: Path, *args: str) -> str:
    done = tried(root, *args)
    if done.returncode != 0:
        raise Refused([f"git {' '.join(args)} failed in {root}: {done.stderr.strip()}"])
    return done.stdout


def tried(root: Path, *args: str) -> subprocess.CompletedProcess:
    """A git command whose failing is an answer rather than a refusal: whether a branch is there,
    whether a tip has landed. Inside `held_still`, a read asked before is answered from then."""
    reads = getattr(HELD, "reads", None)
    if reads is None or not args or args[0] not in READS_ONLY:
        return run_git(root, *args)
    key = (str(root), args)
    if key not in reads:
        reads[key] = run_git(root, *args)
    return reads[key]


# The git subcommands that only ever read, which `held_still` answers a second time from its first answer.
READS_ONLY = frozenset({"rev-parse", "for-each-ref", "symbolic-ref", "log", "show", "cat-file"})
HELD = threading.local()  # `reads`, the answers of the scope this thread is in, where it is in one


@contextlib.contextmanager
def held_still() -> Iterator[None]:
    """A scope in which every repo is taken to stand still for this thread, so a read asked twice
    is answered from its first run: a reader that asks one question per ticket (the board, the
    frontier) forks git once per distinct question, not once per ticket. What this process writes
    inside the scope, and what another process writes while it is open, is not seen until it ends.
    Cut 2,240 git processes to about 240 in one board render of 488 tickets."""
    outer = getattr(HELD, "reads", None)
    HELD.reads = {} if outer is None else outer
    try:
        yield
    finally:
        HELD.reads = outer


def toplevel(start: Path) -> Path:
    done = tried(start, "rev-parse", "--show-toplevel")
    if done.returncode != 0:
        raise Refused([f"{start} is in no git checkout"])
    return Path(done.stdout.strip())
