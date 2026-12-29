#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "pyyaml"]
# ///
"""Every mechanical operation on a tracker's ticket files, read and write.

A ticket is `agent/tickets/<slug>.md`, flat, with an optional `parent: <slug>`; the slug is its id.
A repo's `agent/` is a git repo of its own, the agent repo, inside the repo it plans; the tracker
is its `tickets`, read in its main checkout, which is where every ticket file is written. The
ticket's body stays prose an agent writes in the file, and `check` is what holds it to the format:
it runs over the staged files from the commit hook, and every read below refuses the same way,
naming the file and the line.

Examples:

    tracker check                        # the staged ticket files and reports: what the commit hook runs
    tracker check agent/tickets/one-flow.md
    tracker root                         # where this project's ticket files are written
    tracker repos                        # the repos its tickets land in beside the code repo
    tracker get map-columns status
    tracker data | jq -r '.tickets[] | select(.status == "open") | .slug'
    tracker context map-columns          # the context it is built and reviewed in
    tracker frontier
    tracker new map-columns --parent csv-import --priority 2 --size M
    tracker new map-columns --priority 2 --size M --title "Map the CSV's columns" --brief - < brief.md
    tracker new map-columns --status open --unchecked --priority 3 --size M --brief - < brief.md
    tracker set map-columns status=claimed --message "claim map-columns"
    tracker rule map-columns D3 "keep it in the fast suite"
    tracker import map-columns           # its worker's report off its branch, where the ticket lacks it
    tracker land map-columns             # its round whole: the report, the merge, the status, the ranges
    tracker accept map-columns           # the user's accept of a ticket ruled alone, its code merged
    tracker accept csv-import            # a parent ticket ruled whole: done on it and its children
    tracker drop map-columns --message "drop map-columns: the import covers it"
    tracker retire                       # every finished tree out, committed
    tracker retire --dry-run             # what that would take out, changing nothing
    tracker hook                         # install the hooks that run `check` and `sync`
    tracker sync                         # the agent repo pushed now, merging what the other machine pushed first
"""

from __future__ import annotations

import contextlib
import datetime
import difflib
import fcntl
import functools
import json
import re
import subprocess
import sys
import threading
import time
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Annotated, Callable, Collection, Iterable, Iterator, Literal, Sequence, TextIO, get_args

import yaml

from agent_repo import TICKETS, main_checkout, tickets_at  # beside this script
import in_step  # two main checkouts of a repo kept in step through git, beside this script
from history import Git, Merge, Repo, commit_of, merge_base, merges, reached, run_git  # beside this script

# libyaml's loader where PyYAML was built with it: the same safe subset, several times faster
SAFE_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

Status = Literal["proposed", "open", "claimed", "review", "done"]
Size = Literal["XS", "S", "M", "L", "XL"]
Priority = Literal[1, 2, 3, 4, 5]
Field = Literal["status", "parent", "blocked-by", "needs-user", "close-out", "unseen", "priority", "size", "repos", "diff", "gh", "reports"]
STATUSES, SIZES, PRIORITIES = get_args(Status), get_args(Size), get_args(Priority)
FIELDS = get_args(Field)
LIST_FIELDS = ("blocked-by", "repos", "diff", "gh", "reports")

MQ = Path(__file__).resolve().parents[1] / "mq/mq.py"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
GH_REF = re.compile(r"[\w.-]+/[\w.-]+#\d+")
REPO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
# `<repo>@<first>..<last>`, the repo `code`, `agent` or a listed one's name; a bare range is the code repo's
RANGE = re.compile(rf"(?:({REPO_NAME.pattern})@)?[0-9a-f]{{7,40}}\.\.([0-9a-f]{{7,40}})")
SHA = re.compile(r"[0-9a-f]{7,40}")
OWN_REPOS = (None, "code", "agent")  # what a range names a repo every project has by

REPO_LIST = "repos.toml"  # beside the tickets, in the agent repo
UNCHECKED = "Unchecked: a program filed this, and nobody has looked yet whether its work is finished or has a home."
LOGS = "logs"  # under the user's home: where an untracked file goes when it leaves the tree
# What `hook` installs: each hook's name, the file beside this one it is, and what it runs.
HOOKS = {"pre-commit": ("pre-commit", "tracker check"), "post-commit": ("post-commit", "tracker sync --here"),
         "post-merge": ("post-commit", "tracker sync --here")}


# ---- the commands ----------------------------------------------------------

Command = Callable[..., int]
COMMANDS: dict[str, Command] = {}


def command(name: str) -> Callable[[Command], Command]:
    """Make a function a command. `cli` hands them to tyro, which every hook that imports this module does without."""
    def add(run: Command) -> Command:
        COMMANDS[name] = run
        return run
    return add


@command(name="check")
def check(paths: Annotated[list[Path], tyro.conf.Positional] = []) -> int:
    """Refuse every ticket file that says something no reader can read, one `file:line: message` per
    finding, and every ticket file staged on a `ticket/<slug>` branch whatever it says, since a
    ticket file is written in the agent repo's main checkout and on no ticket branch. With no paths,
    the staged ticket files and the staged reports, which is what the commit hook runs; a commit in
    a repo with no tracker has nothing to check and is refused nothing.

    A report is `show/<slug>/report.md` beside the tracker, refused what `import` would refuse of
    it, so a worker's commit of one is refused at the lines the import would name.

    Args:
        paths: the ticket files to check; they are read as the tracker their directory holds.
    """
    if paths:
        files = [path.resolve() for path in paths]
        roots = {path.parent for path in files}
        if len(roots) > 1:
            raise Refused(["one tracker per run; these files are in " + ", ".join(sorted(str(one) for one in roots))])
        said = checked(tracker_of(roots.pop()), files)
    else:
        try:
            tracker = staged(staged_tracker(Path.cwd()))
        except Refused:
            return 0
        said = checked(tracker, staged_paths(tracker.root), staged_reports(tracker.root), ticket_branch_out(tracker.root))
    for line in said:
        print(line)
    return 1 if said else 0


def checked(tracker: Tracker, files: Sequence[Path], reports: Sequence[tuple[Path, str]] = (), built: str | None = None) -> list[str]:
    """What `check` says of the ticket files at `files` and the staged `reports`: a line per refusal and
    the count of the files refused, nothing where every one is taken. Ticket files staged on the ticket
    branch `built` are refused whatever they say."""
    if files and built:
        raise Refused([f"{file}:1: {built} is a ticket branch, and a ticket file is written in the agent repo's main checkout, never on one" for file in files])
    found = [refusals_of(tracker.at_path(path), tracker) for path in dict.fromkeys(files)] + [report_refusals(path, text, tracker) for path, text in reports]
    refused = [said for said in found if said]
    count = [f"{len(refused)} file{'s' if len(refused) > 1 else ''} refused"] if refused else []
    return [str(refusal) for said in refused for refusal in said] + count


@command(name="root")
def root() -> int:
    """Print the tracker this working directory plans: the `agent/tickets` of the agent repo its
    code repo holds, in that repo's main checkout. Every ticket file is written and committed
    there, and a ticket branch of either repo carries none."""
    print(tracker_root(Path.cwd()))
    return 0


@command(name="repos")
def repos() -> int:
    """Print the repos this project's tickets land in beside the code repo and the agent repo, one
    line each, tab-separated: its name, its absolute path, its trunk, its check and its setup, each of
    the last two empty where it names none. Nothing where the project lists none.

    The list is `agent/repos.toml`, one table per repo. The table's name is what a ticket's `repos:`
    and a `diff:` range (`<name>@<sha>..<sha>`) call the repo; `code` and `agent` are taken.

        [Backend]
        path = "Backend"              # from the project root, or absolute, `~` expanded
        integration = "development"   # the branch tickets merge into and are done on
        check = "make test"           # what a merge into it has to pass, one line for `sh -c`
        setup = "just install"        # what that merge's worktree is set up with before the check, one line for `sh -c`
        retro = false                 # the project's retro leaves it out; true where not written

    A repo with no `check` or no `setup` takes the default `mq merge --help` gives for it. A repo with
    no `integration` integrates on the branch its `origin/HEAD` names. A ticket's work in a listed
    repo has landed once it is in the branch the ticket's accept merges it into there: the trunk, locally or at `origin`, for a top-level ticket and any child of one. A
    list this cannot read whole is refused with the reason: TOML that does not parse, a table with
    no `path`, a path that is no git repo's root, a trunk the repo does not have."""
    tracker = tracker_of(tracker_root(Path.cwd()), {})  # its tickets are not read
    for one in [tracker.listed(name) for name in tracker.listing()]:  # all read before a line is printed
        print(f"{one.name}\t{one.path}\t{one.integration}\t{one.check}\t{one.setup}")
    return 0


@command(name="get")
def get(slug: Annotated[str, tyro.conf.Positional], field: Annotated[Field, tyro.conf.Positional]) -> int:
    """Print one frontmatter field of one ticket, as the file writes it, a list field one entry per
    line; a retired ticket is read from the commit before its removal. Exit 1 when the ticket does
    not declare it.

    Args:
        slug: the ticket.
        field: the frontmatter field.
    """
    print(field_of(here().found(slug), field))
    return 0


def field_of(ticket: Ticket, field: str) -> str:
    if field not in ticket.meta:
        raise Refused([f"{ticket.slug} declares no `{field}`"])
    value = ticket.meta[field]
    return "\n".join(rendered(one) for one in value) if isinstance(value, list) else rendered(value)


@command(name="data")
def data(source: Annotated[str, tyro.conf.Positional] = "", called: str = "") -> int:
    """The tracker as JSON: every ticket with its frontmatter, sections, questions, properties,
    acceptance criteria and assumptions. One ticket alone when given a slug, a path or `-`, which
    reads a ticket file from stdin; a slug retired is read from the commit before its removal.

    JSON schema:

        {"root": "str", "tickets": [{"slug": "str", "path": "str", "status": "str",
          "parent": "str|null", "blocked-by": ["str"], "needs-user": bool, "close-out": bool, "unseen": bool,
          "priority": int, "size": "str", "repos": ["str"], "diff": ["str"], "gh": ["str"], "reports": ["str"],
          "title": "str|null", "brief": "str",
          "sections": [{"heading": "str", "line": int, "text": "str"}],
          "questions": [{"tag": "str", "headline": "str", "detail": "str", "ruled": "str|null",
                         "answer": "str", "line": int}],
          "assumptions": [{"id": int, "path": "str", "line": int|null, "text": "str", "at": int}],
          "resolved": ["str"], "properties": [{"id": "str", "text": "str", "line": int}],
          "criteria": [{"met": bool, "text": "str", "cites": ["str"], "line": int}],
          "children": ["str"], "ancestors": ["str"]}]}

    A ticket on stdin is read alone: its own text is held to every rule, and the references it
    makes to other tickets are nobody's to resolve, since the tracker it came from is not here.

    Args:
        source: a slug, a ticket file, or `-` for one on stdin; the whole tracker when absent.
        called: what a refusal calls a ticket read from stdin, so it names the object it came from.
    """
    if source == "-" or (source and source.endswith(".md")):
        alone = source == "-"
        path = Path(called or "<stdin>") if alone else Path(source)
        text = sys.stdin.buffer.read().decode(errors="surrogateescape") if alone else text_at(path)
        ticket = read(path, text)
        # a file read by path is read in the tracker its directory holds, so its references resolve
        beside = {} if alone else {one: text_at(one) for one in sorted(path.parent.glob("*.md"))}
        tracker = Tracker(path.parent, {}, {}, {}) if alone else tracker_of(path.parent, {**beside, path: text})
        refuse(ticket.refusals if alone else refusals_of(ticket, tracker))
        printed(tracker, [ticket])
        return 0
    tracker = here()
    tickets = [tracker.found(source)] if source else list(tracker.tickets.values())
    # a retired ticket was held to every rule when it was committed, against the tracker it was in
    refuse([refusal for ticket in tickets if ticket.slug in tracker.tickets for refusal in refusals_of(ticket, tracker)])
    printed(tracker, tickets)
    return 0


def printed(tracker: Tracker, tickets: Iterable[Ticket], **beside: object) -> None:
    """`tickets` on stdout as `data` prints them, with what a command says `beside` them."""
    print(json.dumps({"root": str(tracker.root), "tickets": [as_data(one, tracker) for one in tickets], **beside}, indent=2))


def as_data(ticket: Ticket, tracker: Tracker) -> dict:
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
        "children": [child.slug for child in tracker.children(ticket.slug)],
        "ancestors": [one.slug for one in tracker.ancestors(ticket.slug)] if ticket.slug in tracker.tickets else [],
    }


@command(name="context")
def context(slug: Annotated[str, tyro.conf.Positional]) -> int:
    """The context a ticket is built and reviewed in: its own body, then every ancestor's body,
    nearest first, and for a close-out review every other child's of its parent, the tree it reviews.
    A ticket whose parent names no ticket is refused, as any dangling reference is.

    Args:
        slug: the ticket.
    """
    print(context_of(slug, here()))
    return 0


def context_of(slug: str, tracker: Tracker) -> str:
    """What `context` prints: the one assembly every reader of a ticket's context gets, the worker's
    prompt and the reviewer's spec; refused where a ticket in it breaks the rules."""
    held = in_context(tracker.ticket(slug), tracker)
    refuse([refusal for _, one in held for refusal in refusals_of(one, tracker)])
    return "\n\n".join(f"## {heading}\n{one.body.strip()}" for heading, one in held) + "\n"


def in_context(ticket: Ticket, tracker: Tracker) -> list[tuple[str, Ticket]]:
    """Every ticket a ticket's context holds, under the heading that says whose body follows, which
    is what tells a worker its own from its context. The ticket comes first, since it is what is
    being built; its ancestors follow in the order the work widens. A close-out review's ends on
    the tree it reviews: every other child of its parent, less an earlier close-out review, whose
    range is no longer the one being reviewed."""
    held = [(ticket.slug, ticket)]
    held += [(f"parent ticket: {one.slug}", one) for one in tracker.ancestors(ticket.slug)]
    if ticket.close_out and ticket.parent:
        held += [(f"child ticket of {one.parent}: {one.slug}", one) for one in tracker.children(ticket.parent)
                 if one.slug != ticket.slug and not one.close_out]
    return held


@command(name="frontier")
def frontier() -> int:
    """What can be started right now: the unclaimed, unblocked open tickets that do not need the
    user; a proposed ticket waits for a triage to promote it to open. A blocker holds until it is
    done, or until it is a sibling in review merged into the branch of the parent ticket the two
    share: a parent ticket ruled whole lets its children build on each other unruled. Everything
    else not done follows under `waiting`, with what holds it back.
    """
    with held_still():
        for line in frontier_lines(here()):
            print(line)
    return 0


def frontier_lines(tracker: Tracker) -> list[str]:
    ready, waiting = frontier_of(tracker)
    return [*(line_of(ticket, f"parent {ticket.parent}" if ticket.parent else "") for ticket, _ in ready),
            *(["waiting"] if waiting else []), *(line_of(ticket, holding) for ticket, holding in waiting)]


def frontier_of(tracker: Tracker) -> tuple[list[tuple[Ticket, str]], list[tuple[Ticket, str]]]:
    """The tickets `frontier` lists, ready and then waiting, in its order, each with what holds it
    back; refused where a ticket breaks the rules."""
    refuse([refusal for ticket in tracker.tickets.values() for refusal in refusals_of(ticket, tracker)])
    ready, waiting = [], []
    for ticket in sorted(tracker.tickets.values(), key=lambda one: (one.meta.get("priority") or 9, one.slug)):
        if ticket.status != "done":
            (waiting if (holding := held(ticket, tracker)) else ready).append((ticket, holding))
    return ready, waiting


def held(ticket: Ticket, tracker: Tracker) -> str:
    """What holds a ticket back from being started now, or "" when nothing does."""
    if ticket.status in ("claimed", "review"):
        return f"{ticket.status}, not the frontier's"
    if ticket.status == "proposed":
        return "proposed, waiting for a triage"
    if ticket.needs_user:
        return "on the user, who is in the loop for it"
    # an edge naming no ticket that stays names one retired, which is done (reference_refusals)
    blocking = [tracker.tickets[ref] for ref in ticket.blocked_by
                if ref in tracker.tickets and not frees(tracker.tickets[ref], ticket, tracker)]
    if blocking:
        return "on " + ", ".join(f"{one.slug} ({one.status})" for one in blocking)
    return ""


def frees(blocker: Ticket, ticket: Ticket, tracker: Tracker) -> bool:
    """Whether `blocker` no longer holds `ticket` back: it is done, or it is a sibling in review
    merged into the branch of the parent ticket the two share."""
    if blocker.status == "done":
        return True
    if not ticket.parent or blocker.parent != ticket.parent:
        return False
    return merged_under_parent(blocker, tracker)


def merged_under_parent(child: Ticket, tracker: Tracker) -> bool:
    """Whether a child ticket in review has merged into its parent ticket's branch, which the code
    repo holds: its branch in every repo has reached the branch its siblings merge into there, the
    parent's branch or, in a repo holding none, the branch it has out. Every repo, since a round
    that built in one repo alone leaves its branch in the other unmoved, which reads as merged. A
    tracker or a project in no checkout has merged nothing."""
    if child.status != "review" or not child.parent or not (tracker.agent and tracker.code):
        return False
    repos = tracker.repos()
    if not parent_branch(repos[0], child.parent):
        return False
    for repo in repos:
        own = branch_of(repo, child, tracker)
        if not (own and reached(repo, own, parent_branch(repo, child.parent) or branch_out(repo))):
            return False
    return True


def line_of(ticket: Ticket, said: str) -> str:
    return f"{ticket.slug:<44}{ticket.status:<10}p{ticket.meta.get('priority')}  {str(ticket.meta.get('size')):<4}{said}".rstrip()


@command(name="new")
def new(
    slug: Annotated[str, tyro.conf.Positional],
    priority: Priority,
    size: Size,
    parent: str = "",
    blocked_by: tuple[str, ...] = (),
    repos: tuple[str, ...] = (),
    status: Literal["proposed", "open"] = "proposed",
    needs_user: bool = False,
    close_out: bool = False,
    title: str = "",
    brief: str = "",
    criteria: str = "",
    message: str = "",
    unchecked: bool = False,
) -> int:
    """File a ticket: its frontmatter and the skeleton of its body, which the filing agent writes
    into, committed. Prints the path. Refuses a slug the tracker already holds.

    Args:
        slug: the ticket's id, lower case words joined by hyphens; capitalised, it is the H1 filed (SKILL.md, The ticket file).
        priority: how soon it matters to the user, 1 now to 5 someday.
        size: the user's time on it: XS, S, M, L or XL.
        parent: the ticket this one is part of; absent on a top-level ticket.
        blocked_by: the tickets that have to be done first, by slug.
        repos: the listed repos the work lands in, by the names `tracker repos` prints.
        status: the status to file it at.
        needs_user: mark the ticket as one the user is in the loop for.
        close_out: mark the ticket as its parent's close-out review, whose context carries every
            other child of that parent.
        title: the ticket's name; the slug's words when not given.
        brief: a file holding the ticket's brief, or `-` for one on stdin; the brief is left to the
            filing agent when not given.
        criteria: a file holding the ticket's acceptance criteria, its `- [ ]` items; left to the
            filing agent when not given.
        message: the commit's message; `file <slug>` when not given.
        unchecked: end the brief on a line saying that nobody has looked yet whether the ticket should
            be there. The ticket is refused a claim until that line is out of the file.
    """
    tracker = writing()
    refuse_slug(slug, tracker)
    if brief not in ("", "-") and not Path(brief).is_file():
        raise Refused([f"{brief} is no file to read a brief from"])
    if criteria and not Path(criteria).is_file():
        raise Refused([f"{criteria} is no file to read acceptance criteria from"])
    meta = {"status": status, "parent": parent, "blocked-by": list(blocked_by), "repos": list(repos),
            "needs-user": needs_user, "close-out": close_out, "priority": priority, "size": size}
    told = sys.stdin.read() if brief == "-" else Path(brief).read_text() if brief else ""
    if unchecked:
        told = f"{told.rstrip()}\n\n{UNCHECKED}"
    ticket = filed(slug, meta, tracker, title, told, Path(criteria).read_text() if criteria else "")
    save(tracker, message or f"file {slug}", [ticket])
    print(ticket.path)
    return 0


def refuse_slug(slug: str, tracker: Tracker) -> None:
    if not SLUG.fullmatch(slug):
        raise Refused([f"`{slug}` is no slug; a slug is lower case words joined by hyphens, and the tracker is flat"])
    if slug in tracker.tickets:
        raise Refused([f"{tracker.tickets[slug].path} is already a ticket"])
    if tracker.retired(slug):
        raise Refused([f"{slug} is a retired ticket's slug, and a ticket that waits on it would wait on the new one; name this one apart"])


def filed(slug: str, meta: dict[str, object], tracker: Tracker, title: str = "", brief: str = "", criteria: str = "") -> Ticket:
    """The ticket `new` files: its frontmatter from `meta`, a field with nothing in it left out, and the
    skeleton of its body around what it was given."""
    written = "---\n" + "".join(f"{key}: {rendered(value)}\n" for key, value in meta.items() if value not in ("", [], False)) + "---\n"
    written += f"\n# {title or slug.replace('-', ' ').capitalize()}\n\n## Brief\n\n"
    written += f"{told}\n\n" if (told := brief.strip()) else ""
    written += "## Acceptance criteria\n\n" + (f"{items}\n\n" if (items := criteria.strip()) else "") + "## Comments\n"
    ticket = read(tracker.root / f"{slug}.md", written)
    refuse(refusals_of(ticket, tracker.with_ticket(ticket)))
    return ticket


def rendered(value: object) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(str(one) for one in value) + "]"
    return "true" if value is True else "false" if value is False else str(value)


# What a status change follows: where it may come from, and the rule that says so. A ticket moves
# along the tracker's transitions and nowhere else, so the rule is enforced where it is written.
INTO = {
    "claimed": (("open", "review"), "a claim is taken from the frontier, which a proposal joins only once a triage or the user's word makes it open, and a build the user sent back is claimed again"),
    "review": (("claimed",), "review is where a finished build waits for the user's ruling, and a build starts from a claim"),
    "done": (("review",), "done is the accept and nothing less, written once the user has accepted, given or standing, the ticket or the parent ticket it was ruled with"),
    "open": (("proposed", "review", "claimed"), "open is a ticket ruled and not yet built: a proposal promoted at a triage or by the user's word, the redo ruling that discards a build and keeps the ticket, or a claim released when its session is lost"),
    "proposed": ((), "proposed is where an agent files a ticket the user has not ruled on, and nothing moves back to it"),
}


@command(name="set")
def set_fields(
    slug: Annotated[str, tyro.conf.Positional],
    assignments: Annotated[tuple[str, ...], tyro.conf.Positional],
    message: str = "",
) -> int:
    """Write frontmatter fields, committed, refusing what the tracker's rules forbid and saying which
    rule. `field=value` sets one, `field+=value` appends to a list field, and `field=` drops one.

    Args:
        slug: the ticket.
        assignments: `status=claimed`, `diff+=code@4f2a91c..8b3ce07`, `repos+=Backend`,
            `blocked-by=[one, another]`.
        message: the commit's message, which carries the reason where the write has one (a
            triage's promotion); the fields written when not given.
    """
    tracker = writing()
    after, said = assigned(tracker.ticket(slug), assignments, tracker)
    save(tracker, message or said, [after])
    print(said)
    return 0


def assigned(ticket: Ticket, assignments: Sequence[str], tracker: Tracker) -> tuple[Ticket, str]:
    """The ticket as `set` leaves it, and the line saying each field's change."""
    changes, said, grown = {}, [], {}
    for assignment in assignments:
        key, appended, value = assignment.partition("+=")
        if not appended:
            key, _, value = assignment.partition("=")
        if key not in FIELDS:
            raise Refused([f"`{key}` is no ticket field; a ticket declares {', '.join(FIELDS)}"])
        if appended and key not in LIST_FIELDS:
            raise Refused([f"`{key}` holds one value, not a list; `{key}=...` sets it"])
        if appended:
            # what this write has appended so far, so two appends to one field keep both: a round
            # lands in two repos and writes a range for each
            grown.setdefault(key, [str(one) for one in ticket.meta.get(key) or []]).append(value)
        changes[key] = rendered(grown[key]) if appended else value or None  # `field=` drops the field
        now = changes[key] if changes[key] is not None else "(none)"
        said.append(f"{key}: {rendered(ticket.meta[key])} → {now}" if key in ticket.meta else f"{key}: {now}")
    return written_into(ticket, changes, tracker), f"{ticket.slug}: " + "; ".join(said)


def caused(after: Ticket, tracker: Tracker) -> list[Refusal]:
    """The refusals the write that leaves `after` caused, which is the ones the tracker's own copy did not
    already carry. A write moves the lines under it, so what stood before is read at the line it now sits
    on before the two are compared: a write answers for the breakage it makes and no other."""
    ticket = tracker.tickets[after.slug]
    at = moved_lines(ticket.text, after.text)
    stood = {moved(refusal, at) for refusal in refusals_of(ticket, tracker)}
    return [refusal for refusal in refusals_of(after, tracker.with_ticket(after)) if refusal not in stood]


def moved_lines(was: str, now: str) -> dict[int, int]:
    """Where each line the write left standing sits afterwards, by line number. A write that changes
    two places at once (a field and a section, say) moves the lines between them and the lines after
    them by different amounts, so the map is read off the two texts rather than from one offset."""
    matched = difflib.SequenceMatcher(None, was.splitlines(), now.splitlines(), autojunk=False)
    return {before + n + 1: after + n + 1 for before, after, size in matched.get_matching_blocks() for n in range(size)}


# the one refusal that names a second line, `duplicates`, which moves with the first
NAMED_LINE = re.compile(r"(?<=on line )\d+")


def moved(refusal: Refusal, at: dict[int, int]) -> Refusal:
    shifted = lambda line: at.get(line, line)  # noqa: E731  a line the write changed stays put and matches nothing
    return replace(refusal, line=shifted(refusal.line),
                   what=NAMED_LINE.sub(lambda found: str(shifted(int(found.group()))), refusal.what))


def refuse_transition(ticket: Ticket, want: str, tracker: Tracker) -> None:
    if want == ticket.status:
        return
    if want not in INTO:
        raise Refused([f"`status: {want}` is no ticket status; a ticket declares one of {', '.join(STATUSES)}"])
    allowed, rule = INTO[want]
    if ticket.status not in allowed:
        raise Refused([f"{ticket.slug} {ticket.status} → {want}: {rule}"])
    if want == "claimed" and UNCHECKED in ticket.body.splitlines():
        raise Refused([f"{ticket.slug} {ticket.status} → claimed: nobody has looked yet whether it should be there; `tracker drop` it where its work is finished or has a home, and else take the line that opens with `Unchecked:` out of {ticket.path} and commit it"])
    if want == "done":
        refuse_open(ticket)
    if want == "done" and (why := unlanded(ticket, tracker)):
        raise Refused([f"{ticket.slug} {ticket.status} → done: {why}"])


# ---- landing ---------------------------------------------------------------
# What a round gives a ticket: the report its worker committed, the merge of its agent branch, its
# status and its `diff:` ranges, decided here and written in one write.


@command(name="land")
def land(slug: Annotated[str, tyro.conf.Positional], merge: bool = False, dry_run: bool = False) -> int:
    """Take a ticket's round whole, in one write committed in the agent repo: the report its worker
    committed that the ticket lacks (as `import` brings it), the merge of its agent branch, its
    status and its ranges. The round is the ticket's `ticket/<slug>` branch in the code repo this
    runs in, in the agent repo, and in each listed repo it names in `repos:` or a `diff:` range; a
    branch deleted after its merge is read off that merge, on the branch it merged into, by its
    `Ticket: <slug>` trailer or a subject naming a branch that ends in `/<slug>`, as git's own
    `Merge branch 'ticket/<slug>'` and GitHub's `Merge pull request #7 from owner/feature/<slug>`
    do. A range the ticket records that its branch in that repo no longer holds, from a round since
    reset, is replaced by the round's own.

    The agent branch lands through `mq` on the branch the agent repo has out, as a merge commit,
    once the round's other branches have all merged and one of them carries a commit: the code
    merge is the sign the build was read. A round with no code gives no such sign, so its agent
    branch merges only with --merge, which is refused while another branch of the round has not
    merged. Once every branch has merged, the ticket gets the round's ranges and is `done`, except a child
    ticket merged into its parent's branch: that one waits in `review` for its parent's ruling. A
    `done` here is held to the rules `set` holds every `done` to, and a merged round they refuse is
    refused with the reason and nothing written; an open question refuses it before the agent
    branch merges. Unmerged, the ticket waits in `review`. A round whose branches carry no commit
    built nothing, and nothing is written.

    Prints the ticket as `data <slug>` does, as the landing left it, and the round beside it:

        {"root": "str", "tickets": [...], "merged": bool, "merging": bool,
         "round": [{"repo": "str", "tip": "str", "merged": bool, "range": "str|null"}]}

    `merging` says the landing merged the agent branch, or with --dry-run would; the round is read
    after that merge, and with --dry-run before it. A range is `<repo>@<first>..<last>`, from the
    ticket's own fork point, which a --no-ff merge keeps findable once the branch has merged
    (decisions/0001-every-merge-is-no-ff.md); none for a branch that committed nothing, nor for a
    merged tip no merge of its own brought in, which git cannot tell from one.

    Args:
        slug: the ticket.
        merge: merge the agent branch whatever the rest of the round holds, once all of it has merged.
        dry_run: print what the landing would write, refusing what it would refuse, and write nothing.
    """
    return land_round(slug, merge=merge, dry_run=dry_run)


@command(name="accept")
def accept(slug: Annotated[str, tyro.conf.Positional]) -> int:
    """The user's accept, written: `done`, with the ranges, on the ticket and on what it takes in, in
    one commit, or on none of it.

    A ticket ruled alone is landed with its agent branch merged (`land --merge`), once every other
    branch of its round has merged --no-ff, and refused where that leaves it short of `done`; a
    ticket the user is in the loop for, with no round at all, is `done` at the ruling.
    A parent ticket ruled whole is accepted on the branch above it once the parent's branch has
    merged there --no-ff: `done` on the parent and on every child of it in `review`, and the merge
    of its own `ticket/<slug>` agent branch, where it ran a round before it had children. The
    parent's branch, named by its slug alone, is read in the code repo and in each listed repo a
    ticket of the tree names in `repos:` or a `diff:` range: at least one of them holds it, and each
    that does has merged it. The parent's ranges are that branch measured against the branch above it. Where the
    rules refuse any one of them `done`, the whole is refused: a child in review that never merged
    into the parent's branch is one.

    Prints the tickets it wrote as `data` does; a ticket ruled alone, as `land` prints it.

    Args:
        slug: the ticket.
    """
    tracker = writing()
    parent = tracker.ticket(slug)
    if not tracker.children(slug):
        return land_round(slug, merge=True, accepting=True)

    taken = ruled_whole(parent, tracker, merging_own(tracker), noted)
    save(tracker, f"{slug} landed, ruled whole", taken)
    printed(here(), reversed(taken))  # read again: the merge and its sync may have changed any ticket
    return 0


def merging_own(tracker: Tracker) -> Callable[[str], Tracker]:
    """What lands a round's agent branch, given its ticket, and answers with the tracker as it then stands: what
    another session wrote while the merge ran is in it, and what the sync after it brought from the other machine."""
    def merge_own(slug: str) -> Tracker:
        merge_agent(tracker.agent, slug)
        return writing()
    return merge_own


def ruled_whole(parent: Ticket, tracker: Tracker, merge_own: Callable[[str], Tracker], say: Callable[[str], None]) -> list[Ticket]:
    """The accept of a parent ticket ruled whole: every ticket it writes, as it leaves each, the parent
    last. `merge_own` lands the agent branch of a round the parent ran before it had children, once
    nothing known holds the accept back, and answers with the tracker as it then stands."""
    taking, start = acceptance(parent, tracker), parent
    if taking.merging:
        start = taken_in(parent, tracker, say)[0]
        for one in (start, *taking.ruled):
            refuse_open(one)  # the done this merge brings would be refused, and the merge stand
        tracker = merge_own(parent.slug)
    with standing(tracker.agent if taking.merging else None, parent.slug):
        if taking.merging:
            start = taken_in(tracker.ticket(parent.slug), tracker, lambda _: None)[0]
        return accepted(start, replace(taking, ruled=[tracker.ticket(one.slug) for one in taking.ruled]), tracker)


@dataclass(frozen=True)
class Acceptance:
    """What a parent ticket's accept takes in."""

    own: list[Branch]  # the parent's branch in each repo that holds it, merged into the branch above it
    ruled: list[Ticket]  # its children in review
    merging: bool  # whether its own `ticket/<slug>` agent branch has yet to merge


def acceptance(parent: Ticket, tracker: Tracker) -> Acceptance:
    """What the accept of `parent`, ruled whole, takes in; refused while its branch is nowhere or unmerged.
    A ticket that ran a round of its own before it was cut into children holds a `ticket/<slug>` agent
    branch with that round's report, which no child's landing merges; the accept takes it in as `land`
    takes a round: its report imported, refused where it writes a ticket."""
    slug, code = parent.slug, tracker.repos()[0]
    places = [("code", code, (branch_out(code),))]
    for listed in map(tracker.listed, tree_repos(parent, tracker)):
        places.append((listed.name, listed.repo, listed_bases(listed, parent.parent)))
    own = [branch_in(repo, name, tip, bases) for name, repo, bases in places if (tip := repo.refs().at.get(f"refs/heads/{slug}"))]
    if not own:
        raise Refused([f"no branch {slug} in {' or '.join(str(repo.top) for _, repo, _ in places)}; a parent ticket's children merge into its branch, which its accept merges"])
    refuse([f"{slug} is not merged into {' or '.join(one.bases)}{'' if one.repo == 'code' else f' in {one.repo}'}; land it with `mq merge` first, on the user's accept"
            for one in own if not one.merged])
    agent, own_round = tracker.agent, f"ticket/{slug}"
    return Acceptance(own, [child for child in tracker.children(slug) if child.status == "review"],
                      f"refs/heads/{own_round}" in agent.refs().at and not reached(agent, own_round, branch_out(agent)))


def accepted(start: Ticket, taking: Acceptance, tracker: Tracker) -> list[Ticket]:
    """Every ticket the accept writes `done`, as it leaves each, `start` being the parent with its own
    round's report in it. Each is checked against the tree as the ones before it leave it, the parent
    last, as its own `done` waits on its children's."""
    taken = []
    for one, changes in [*((child, {"status": "done"}) for child in taking.ruled), (start, {"status": "done", **ranged(start, taking.own)})]:
        taken.append(written_into(one, changes, tracker))
        tracker = tracker.with_ticket(taken[-1])
    return taken


@contextlib.contextmanager
def standing(agent: Repo | None, slug: str) -> Iterator[None]:
    """A refusal in here says that the merge of the ticket's agent branch stands, where `agent` took one."""
    try:
        yield
    except Refused as no:
        if agent is None:
            raise
        raise Refused([str(no), f"the agent branch ticket/{slug} merged into {branch_out(agent)} before that refusal, and that merge stands"])


def land_round(slug: str, merge: bool = False, dry_run: bool = False, accepting: bool = False) -> int:
    """`land`, and `accept` of a ticket ruled alone, which also refuses what leaves it short of done."""
    tracker = here() if dry_run else writing()
    ticket = tracker.ticket(slug)
    made = landing(ticket, tracker, noted, merge, accepting, None if dry_run else merging_own(tracker))
    if not dry_run:
        save(tracker, made.message, [made.after])
    # read again after a landing: its merge and the sync after that may have changed any ticket
    printed(tracker.with_ticket(made.after) if dry_run else here(), [made.after], merged=all(one.merged for one in made.branches), merging=made.merging,
            round=[{"repo": one.repo, "tip": one.tip, "merged": one.merged, "range": one.range} for one in made.branches])
    return 0


@dataclass(frozen=True)
class Landing:
    after: Ticket  # the ticket as the landing leaves it
    message: str  # its commit's
    branches: list[Branch]  # the round as it stands then
    merging: bool  # whether the landing merges the agent branch


def landing(ticket: Ticket, tracker: Tracker, say: Callable[[str], None], merge: bool = False, accepting: bool = False,
            merge_own: Callable[[str], Tracker] | None = None) -> Landing:
    """The ticket's round taken whole. `merge_own` lands its agent branch, once nothing known holds
    the ticket back, and answers with the tracker as it then stands; without one, the landing is what
    it would be with that branch as it stands."""
    start, message = taken_in(ticket, tracker, say)
    found = round_to_land(start, tracker, merge, accepting)
    branches, merges_now = found.branches, found.merging and merge_own is not None
    if merges_now:
        tracker = merge_own(start.slug)
    with standing(tracker.agent if merges_now else None, start.slug):
        if merges_now:
            start, message = taken_in(tracker.ticket(start.slug), tracker, lambda _: None)
            branches = round_of(start, tracker)
        if branches and not any(one.range for one in branches):
            say(f"no branch of {start.slug} carries a commit, so this round built nothing to review")
        after, said = landed_as(start, branches, tracker, accepting)
    return Landing(after, said or message, branches, found.merging)


@dataclass(frozen=True)
class Round:
    branches: list[Branch]  # none for a ticket accepted at the ruling, with no round to land
    merging: bool  # whether its agent branch merges now


def round_to_land(start: Ticket, tracker: Tracker, merge: bool = False, accepting: bool = False) -> Round:
    """The round `land` takes, `start` being the ticket as the import leaves it: refused where there is
    none, where `merge` would run ahead of a branch not merged, and where the merge would bring a `done`
    an open question holds."""
    branches = round_of(start, tracker)
    if not branches:
        if accepting and start.needs_user:
            # a ticket the user is in the loop for is done at the ruling (`unlanded`); any other with no
            # branch here was built on a host its round was never fetched from
            return Round([], False)
        raise Refused([f"no branch ticket/{start.slug}, and no merge of one, in {' or '.join(str(one.top) for one in tracker.repos())}; fetch it from the worker host first"])
    elsewhere = [one for one in branches if one.repo != "agent"]
    agent = next((one for one in branches if one.repo == "agent"), None)
    if merge and (waiting := [one.repo for one in elsewhere if not one.merged]):
        raise Refused([f"ticket/{start.slug} is not merged in the {', '.join(waiting)} repo; land it with `mq merge` first, and the agent branch merges after it"])
    merging = bool(agent and not agent.merged and all(one.merged for one in elsewhere)
                   and (merge or any(one.range for one in elsewhere)))
    if merging and start.parent != branch_out(tracker.repos()[0]):
        refuse_open(start)  # the done this merge brings would be refused, and the merge stand
    return Round(branches, merging)


def landed_as(start: Ticket, branches: Sequence[Branch], tracker: Tracker, accepting: bool = False) -> tuple[Ticket, str]:
    """The ticket as a round standing as `branches` leaves it, and the message of its commit, empty where
    the round wrote nothing on `start`."""
    if not branches:
        return written_into(start, {"status": "done"}, tracker), f"{start.slug} accepted, with no round to land"
    base = branch_out(tracker.repos()[0])
    changes, said = settled(start, branches, base)
    if accepting and (short := changes.get("status", start.status)) != "done":
        raise Refused([f"{start.slug} would read {short}, not done: " + (
            f"it is ruled with its parent ticket {start.parent}, whose accept takes it in" if start.parent == base
            else "its round built nothing")])
    return written_into(start, changes, tracker), said


def settled(start: Ticket, branches: Sequence[Branch], base: str) -> tuple[dict[str, str], str]:
    """What a round standing as `branches`, landed on `base`, writes on the ticket `start`, and the
    message of its commit: nothing where no branch carries a commit; once every branch has merged,
    its ranges and `done`, or `review` for a child ticket whose parent's branch is `base`, which
    waits for its parent's ruling; `review` while one has not."""
    ruled_with_parent = start.parent == base
    if not any(one.range for one in branches):
        return {}, ""
    if all(one.merged for one in branches):
        changes = ranged(start, branches)
        now = "review" if ruled_with_parent else "done"
        if start.status not in ("done", now):
            changes["status"] = now
        return changes, f"{start.slug} merged into {base}, for its ruling with it" if ruled_with_parent else f"{start.slug} landed"
    return ({"status": "review"}, f"{start.slug} for review") if start.status != "review" else ({}, "")


def merge_agent(agent: Repo, slug: str) -> None:
    """`ticket/<slug>` landed through `mq` on the branch the agent repo has out, under
    the subject git gives a merge, which names the branch for a reader of the merge once the branch is
    gone (`merged_tip`). Refused where it did not land, and where it landed and left the checkout behind."""
    onto, top = branch_out(agent), agent.top
    print(f"+ mq merge ticket/{slug} --into {onto}", file=sys.stderr, flush=True)
    done = subprocess.run([MQ, "merge", f"ticket/{slug}", "--into", onto, "--check", "true", "--json"],
                          cwd=top, input=f"Merge branch 'ticket/{slug}'\n", stdout=subprocess.PIPE, text=True)
    if done.returncode != 0:
        raise Refused([f"ticket/{slug} did not merge into {onto} in {top}, and nothing of it is written; mq says why above"])
    if json.loads(done.stdout)["left"]:
        raise Refused([f"ticket/{slug} merged into {onto} in {top}, whose checkout could not follow and is off {onto}; "
                       f"catch it up as mq says above, and land the ticket again"])


def refuse_open(ticket: Ticket) -> None:
    """A done ticket carries no open question: one the ruling leaves open is filed as a proposed
    ticket, and its ruling names that ticket."""
    if open_ := [one.tag for one in ticket.questions if not one.ruled]:
        raise Refused([f"{ticket.slug} {ticket.status} → done: {', '.join(open_)} {'is' if len(open_) == 1 else 'are'} open, and a done ticket carries no open question; `tracker rule` writes each one's answer, which for one the ruling leaves open names the proposed ticket it was filed as"])


def written_into(start: Ticket, changes: dict[str, str | None], tracker: Tracker) -> Ticket:
    """The ticket as `changes` would leave `start`, which is the tracker's own copy or that copy with a
    write already in it. Refused what every write is refused: a status the transitions do not allow, and
    breakage the write would make."""
    if "status" in changes:
        refuse_transition(start, changes["status"], tracker)
    after = read(start.path, written_with(start.text, changes))
    refuse(caused(after, tracker))
    return after


def ranged(ticket: Ticket, branches: Sequence[Branch]) -> dict[str, str]:
    """The `diff:` a ticket gets from `branches`: each range it does not record yet, after the ones it
    does that still stand; nothing where that changes nothing. A recorded range stands unless its
    last commit is on neither the round's branch in its repo nor a branch that one merges into: a
    later round that reset the branch dropped that work, and a range onto commits no branch holds
    would refuse every `done`."""
    recorded = [str(one) for one in ticket.meta.get("diff") or []]
    tips = {one.repo: one for one in branches if one.range}
    def stands(written: str) -> bool:
        found = RANGE.fullmatch(written)
        held = found and tips.get(found.group(1) or "code")
        return not held or any(reached(held.at, found.group(2), onto) for onto in (held.tip, *held.bases))
    kept = [one for one in recorded if stands(one)]
    new = [one.range for one in branches if one.range and one.range not in kept]
    return {"diff": rendered(kept + new)} if kept + new != recorded else {}


def save(tracker: Tracker, message: str, tickets: Sequence[Ticket]) -> None:
    for one in tickets:
        write(one)
    commit_tickets(tracker, message, [one.path for one in tickets])


def text_at(path: Path) -> str:
    """A ticket file's text, a byte that is no UTF-8 kept as git's output keeps one: `read` refuses it by
    its line, and a write to the ticket leaves it as it is."""
    return path.read_text(errors="surrogateescape")


def write(ticket: Ticket) -> None:
    ticket.path.write_text(ticket.text, errors="surrogateescape")


def commit_tickets(tracker: Tracker, message: str, paths: Sequence[Path]) -> None:
    """The ticket files at `paths` committed in the agent repo as they stand, a file the write made or
    removed among them, and nothing else staged there; no commit where none of them changed. While a
    merge of what the other main checkout pushed stops at a conflict (`tracker sync`), git commits no
    path alone, so the files are staged and go in with the merge's resolution."""
    top = tracker.top
    names = [str(path.relative_to(top)) for path in paths]
    if not git(top, "status", "--porcelain", "--", *names).strip():
        return
    if made := [name for name, path in zip(names, paths) if path.exists()]:  # one removed is staged by its `git rm`
        run(top, "git", "add", "--", *made, aside=True)
    if in_step.underway_in(top) == "a merge":
        print(f"tracker: a merge is underway in {top}, so {message!r} is staged and goes in with its resolution", file=sys.stderr)
        return
    run(top, "git", "commit", "-q", "-m", message, "--", *names, aside=True)


@dataclass(frozen=True)
class Branch:
    """A ticket's branch in one repo, with what its merge state gives it."""

    repo: str  # what its range calls the repo: `code`, `agent`, or a listed repo's name
    tip: str
    merged: bool  # into one of the branches it cut from and merges back into
    range: str | None  # `<repo>@<first>..<last>`; None where `branch_in` finds none
    at: Repo  # the repo it was read in
    bases: tuple[str, ...] = ()  # the branches it cut from and merges back into


def round_of(ticket: Ticket, tracker: Tracker) -> list[Branch]:
    """The ticket's round as its `ticket/<slug>` branches hold it now, in the code repo, the agent
    repo and each listed repo it names in `repos:` or a `diff:` range, where the repo has that
    branch or the merge of one (`round_tip`). In the code repo and the agent repo the branch it
    merges back into is the one each has out; in a listed repo, its parent ticket's branch there,
    or the trunk where the repo has none (`listed_bases`)."""
    places = [(name, repo, (branch_out(repo),)) for name, repo in zip(("code", "agent"), tracker.repos())]
    places += [(listed.name, listed.repo, listed_bases(listed, ticket.parent)) for listed in map(tracker.listed, named_repos(ticket))]
    return [branch_in(repo, name, tip, bases) for name, repo, bases in places if (tip := round_tip(repo, ticket.slug, bases))]


def round_tip(repo: Repo, slug: str, bases: Sequence[str]) -> str | None:
    """The tip of `ticket/<slug>` in `repo`: the branch's, or where the branch is gone, the one its
    merge into one of `bases` brought in (`merged_tip`); None where the repo has neither."""
    return repo.refs().at.get(f"refs/heads/ticket/{slug}") or merged_tip(repo, slug, bases)


def merged_tip(repo: Repo, slug: str, bases: Sequence[str]) -> str | None:
    """The second parent of the newest merge on one of `bases`' first-parent lines that names the
    ticket, by a `Ticket: <slug>` trailer whatever its subject, or by a subject naming a branch
    ending in `/<slug>`, as git's own `Merge branch 'ticket/<slug>'` and GitHub's `Merge pull
    request #7 from owner/ticket/<slug>` do, and a pull request a team opened from its own
    `feature/<slug>`: the tip a deleted ticket branch had when it merged. None where no merge
    names it."""
    named = re.compile(rf"(?<=/){re.escape(slug)}(?![\w-])")
    for onto in bases:
        for merge in merges(repo, onto):
            if slug in merge.tickets or named.search(merge.subject):
                return merge.parents[1]
    return None


def listed_bases(listed: Listed, above: str | None) -> tuple[str, ...]:
    """The branches a ticket branch in a listed repo cuts from and merges back into: the branch of
    the ticket above it, `above`, where the repo has one; otherwise its trunk, its own
    and origin's, those it has, since a merge on the user's machine is local and a PR's is at origin."""
    if above and parent_branch(listed.repo, above):
        return (above,)
    return tuple(ref.removeprefix("refs/heads/").removeprefix("refs/remotes/") for ref in integration_refs(listed.repo, listed.integration))


def branch_in(repo: Repo, name: str, tip: str, bases: Sequence[str]) -> Branch:
    """The branch whose tip is `tip` in `repo`, read against `bases`: merged where one of them holds
    the tip, and its range from the ticket's own fork point, the newest point the tip shares with
    any of them. Before the merge, merge-base against them is that point. After it, merge-base
    against the base it merged into would answer the tip itself, so that base's point comes from
    the --no-ff merge that brought the tip in, whose second parent is the tip; a base the tip has
    not reached still counts. Where the merge went into a local trunk behind origin's,
    the merge's first parent is older than the fork, and origin's branch still holds the fork. A
    merged tip no merge brought in carries nothing of its own, which is what a round that touched
    one of its repos leaves in another, and has no range. SHAs on both ends, since the branch is
    deleted once the ticket is done and its commits stay."""
    on = [onto for onto in bases if reached(repo, tip, onto)]
    if not on:
        start = merge_base(repo, tip, *bases)
        if not start:
            raise Refused([f"{tip} in {repo.top} shares no commit with {' or '.join(bases)}, the branches it merges into"])
        return Branch(name, tip, False, f"{name}@{start}..{tip}", repo, tuple(bases))
    fork = None
    for onto in on:
        if merge := merge_of(repo, onto, tip):
            fork = newer(repo, fork, merge_base(repo, merge.parents[0], tip))
    if fork:
        for onto in (one for one in bases if one not in on):
            fork = newer(repo, fork, merge_base(repo, tip, onto))
    return Branch(name, tip, True, f"{name}@{fork}..{tip}" if fork else None, repo, tuple(bases))


def merge_of(repo: Repo, onto: str, tip: str) -> Merge | None:
    """The merge on `onto`'s first-parent line whose second parent is `tip`."""
    return next((merge for merge in merges(repo, onto) if merge.parents[1:2] == (tip,)), None)


def newer(repo: Repo, fork: str | None, commit: str | None) -> str | None:
    """Of two points a tip shares with its bases, the newer: `commit` where `fork` is none or its
    ancestor. Where the two have parted, neither the other's ancestor, the one seen first stays."""
    return commit if commit and (fork is None or reached(repo, fork, commit)) else fork


def unlanded(ticket: Ticket, tracker: Tracker) -> str | None:
    """Why the ticket's work has not reached the branch the user's accept merges it into
    (`accepted_into`), or None once it has, in every repo holding a branch of it, the listed repos
    among them (`unlanded_listed`). A parent ticket's own branch has reached it only with every
    child done or in review merged into that branch, since the parent's accept takes them in with
    it. A ticket with no code, no range recorded and no branch in any of its repos, is done once
    every child ticket is; a ticket the user is in the loop for is done at the ruling itself."""
    if why := unlanded_listed(ticket, tracker):
        return why
    branches = [(repo, branch_of(repo, ticket, tracker) or merged_tip(repo, ticket.slug, (branch_out(repo),))) for repo in tracker.repos()]
    coded = bool(ticket.meta.get("diff"))
    # a range in a listed repo says nothing of the code and agent repos, where only their own count
    built_here = any(found.group(1) in OWN_REPOS for found in ranges(ticket))
    built_listed = bool(listed_branches(ticket, tracker) or listed_ranges(ticket))
    if all(branch is None for _, branch in branches) and (built_here or not built_listed):
        children = tracker.children(ticket.slug)
        pending = [child.slug for child in children if child.status != "done"]
        if ticket.needs_user or (not pending and (children or not coded)):
            return None
        nowhere = f"no branch ticket/{ticket.slug} in {' or '.join(str(repo.top) for repo, _ in branches)}"
        if not coded:
            return f"{nowhere}, and {', '.join(pending)} not done; a ticket with no code of its own is done once every child ticket is"
        return f"{nowhere}; done is written where the work was built, and follows the user's accept and its merge"
    for repo, branch in branches:
        if branch is None:
            continue
        if branch_out(repo) == branch:
            return f"{branch} is the branch {repo.top} has out; done is written where the ticket branch merges into, never on the branch itself"
        onto = accepted_into(repo, ticket, tracker)
        if onto is None:
            return f"{ticket.slug} is ruled with its parent ticket {ticket.parent}, whose accept merges {ticket.parent} into the branch above it; done is written there, once it has"
        if not reached(repo, branch, onto):
            return f"{branch} is not merged into {onto} in {repo.top}; done follows the user's accept and its merge"
    if waiting := [child.slug for child in tracker.children(ticket.slug)
                   if child.status != "done" and not merged_under_parent(child, tracker)]:
        return f"{', '.join(waiting)} neither done nor in review merged into {ticket.slug}; the parent ticket's accept takes in every child, so each is merged first or ruled out of the tree"
    return None


def unlanded_listed(ticket: Ticket, tracker: Tracker) -> str | None:
    """Why the ticket's work in a listed repo has not reached the branch the user's accept merges it
    into there, or None once it has: a range `diff:` records there whose last commit that branch
    does not hold, or a branch of the ticket's in one of its `repos:` not merged into it. The branch
    is `accepted_into`'s, the repo's trunk standing in for the branch this runs on."""
    for written, name, last in listed_ranges(ticket):
        listed = tracker.listed(name)
        if not commit_of(listed.repo, last):
            return f"`{written}`'s last commit {last} is no commit of {listed.name} at {listed.path}; fetch it, or record the range the work landed as"
        if where := unreached(listed, last, ticket, tracker):
            return f"`{written}`'s last commit {last} is not in {where}, at {listed.path}; done follows its merge"
    for listed, branch in listed_branches(ticket, tracker):
        if where := unreached(listed, branch, ticket, tracker):
            return f"{branch} is not merged into {where}, at {listed.path}; done follows its merge"
    return None


def unreached(listed: Listed, tip: str, ticket: Ticket, tracker: Tracker) -> str | None:
    """The branch of `listed` the ticket's accept merges into, named for a refusal, where `tip` has
    not reached it; None where it has."""
    repo = listed.repo
    onto = accepted_into(repo, ticket, tracker, listed.integration) or listed.integration
    if onto == listed.integration:
        return None if any(reached(repo, tip, ref) for ref in integration_refs(repo, onto)) else f"{listed.name}'s trunk {onto}"
    return None if reached(repo, tip, onto) else f"{onto} in {listed.name}"


def listed_ranges(ticket: Ticket) -> list[tuple[str, str, str]]:
    """(the range as written, the listed repo it names, its last commit), for every `diff:` range
    in a listed repo."""
    return [(found.group(0), found.group(1), found.group(2)) for found in ranges(ticket) if found.group(1) not in OWN_REPOS]


def ranges(ticket: Ticket) -> list[re.Match]:
    """Every `diff:` range that reads as one, matched: its group 1 the repo it names, 2 its last commit."""
    written = ticket.meta.get("diff")
    return [found for one in (written if isinstance(written, list) else []) if (found := RANGE.fullmatch(str(one)))]


def listed_branches(ticket: Ticket, tracker: Tracker) -> list[tuple[Listed, str]]:
    """The ticket's branch in each listed repo of its tree (`tree_repos`), where that repo has one."""
    found = []
    for name in tree_repos(ticket, tracker):
        listed = tracker.listed(name)
        if branch := branch_of(listed.repo, ticket, tracker):
            found.append((listed, branch))
    return found


def tree_repos(ticket: Ticket, tracker: Tracker) -> list[str]:
    """The listed repos the ticket or a ticket under it names, in `repos:` or a `diff:` range: a
    parent ticket's own branch there carries its children's work into the trunk, whether or not
    the parent names the repo itself."""
    return list(dict.fromkeys(name for one in (ticket, *descendants(ticket.slug, tracker)) for name in named_repos(one)))


def named_repos(ticket: Ticket) -> list[str]:
    """The listed repos the ticket itself names, in `repos:` or a `diff:` range."""
    return list(dict.fromkeys([*ticket.repos, *(name for _, name, _ in listed_ranges(ticket))]))


def accepted_into(repo: Repo, ticket: Ticket, tracker: Tracker, base: str = "") -> str | None:
    """The branch the user's accept merges the ticket's work into, in `repo`. Where its parent ticket
    has a branch there: the parent's branch for a parent ticket, ruled at its close-out; for any
    other child, the branch above the parent's, which the parent's accept brings it to: the
    grandparent's branch, or the base. None where that would be the parent's branch itself. Where
    the parent has no branch, the base. The base is the branch this runs on, or the trunk
    of a listed repo, which nothing runs on."""
    base = base or branch_out(repo)
    parent = ticket.parent and parent_branch(repo, ticket.parent)
    if not parent:
        return base
    if tracker.children(ticket.slug):
        return parent
    grand = tracker.tickets[ticket.parent].parent if ticket.parent in tracker.tickets else None
    if grand and (above := parent_branch(repo, grand)):
        return above
    return None if base == parent else base


def branch_of(repo: Repo, ticket: Ticket, tracker: Tracker) -> str | None:
    """The ticket's branch in `repo`: a parent ticket's own, named by its slug alone, where it has
    children and that branch; its `ticket/<slug>` branch otherwise; None where the repo has neither."""
    return (tracker.children(ticket.slug) and parent_branch(repo, ticket.slug)) \
        or ticket_branch(repo, ticket.slug)


def parent_branch(repo: Repo, slug: str) -> str | None:
    """The branch a parent ticket's children merge into, named by its slug alone as `/mx:dispatch`
    cuts it, or None where the repo has none."""
    return slug if f"refs/heads/{slug}" in repo.refs().at else None


def branch_out(repo: Repo) -> str:
    """The branch `repo` has out, `HEAD` where it is detached."""
    refs = repo.refs()
    if "HEAD" not in refs.at:
        raise Refused([f"the branch {repo.top} has out has no commit yet"])
    return refs.out or "HEAD"


def ticket_branch_out(root: Path) -> str | None:
    """The `ticket/<slug>` branch this checkout of the tracker has out, where it has one: what a
    worker's copy of the agent repo is on, and what nothing writes a ticket file on."""
    said = tried(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    return said if said.startswith("ticket/") else None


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


def in_git(directory: Path) -> bool:
    return tried(directory, "rev-parse").returncode == 0


def same_repo(one: Path, other: Path) -> bool:
    """Whether two checkouts are two views of one repository: a linked worktree and the main
    checkout share a git directory and differ in path."""
    return git_common_dir(one) == git_common_dir(other)


def git_common_dir(top: Path) -> Path:
    return Path(git(top, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).resolve()


def ticket_branch(repo: Repo, slug: str) -> str | None:
    """The ticket's own branch, by the slug it ends in, or None where the repo has none."""
    branches = sorted(ref.removeprefix("refs/heads/") for ref in repo.refs().at if ref.startswith("refs/heads/ticket/"))
    return next((branch for branch in branches if branch.rsplit("/", 1)[-1] == slug), None)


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


def written_with(text: str, changes: dict[str, str | None]) -> str:
    """The file with its frontmatter carrying `changes`, a None dropping a field. A field it does not
    have yet goes in as the last frontmatter line, away from `status`, which a ticket branch writes
    too: adjacent lines would make the merge conflict."""
    opening = re.match(r"\A---\n(.*?\n)---\n", text, re.DOTALL)
    if not opening:
        raise Refused(["no frontmatter to write into"])
    lines, left, replaced = [], dict(changes), False
    for line in opening.group(1).splitlines():
        if key := re.match(r"([\w-]+):", line):
            replaced = key.group(1) in changes
            if replaced and (value := left.pop(key.group(1), None)) is not None:
                lines.append(f"{key.group(1)}: {value}")
        # the lines under a replaced key are its old value's, a list written one item per line
        if not replaced or line.startswith("#"):
            lines.append(line)
    lines += [f"{key}: {value}" for key, value in left.items() if value is not None]
    return "---\n" + "\n".join(lines) + "\n---\n" + text[opening.end():]


@command(name="rule")
def rule(
    slug: Annotated[str, tyro.conf.Positional],
    tag: Annotated[str, tyro.conf.Positional],
    answer: Annotated[str, tyro.conf.Positional],
) -> int:
    """Write the user's answer under the question it answers, in the tracker's own copy of the
    ticket, committed. Refuses a tag the ticket does not ask, and one already ruled.

    Args:
        slug: the ticket.
        tag: the question's tag, D1 onward.
        answer: what the user ruled, in their words.
    """
    tracker, today = writing(), datetime.date.today().isoformat()
    save(tracker, f"{slug}: {tag} ruled", [ruled(tracker.ticket(slug), tag, answer, today, tracker)])
    print(f"{slug}: {tag} ruled {today}")
    return 0


def ruled(ticket: Ticket, tag: str, answer: str, today: str, tracker: Tracker) -> Ticket:
    slug = ticket.slug
    asked = next((question for question in ticket.questions if question.tag == tag), None)
    if not asked:
        raise Refused([f"{slug} asks no {tag}; it asks {', '.join(q.tag for q in ticket.questions) or 'nothing'}"])
    if asked.ruled:
        raise Refused([f"{slug} {tag} was ruled {asked.ruled}: {asked.answer}; a later decision amends that line in place, marked `(amended <date>, was …)`"])
    item = next(bullet for section in ticket.sections for bullet in section.bullets if bullet.line == asked.line)
    lines = ticket.text.splitlines()
    # on one line, as every reader takes the answer: a line of its own would end the bullet, or open one
    lines.insert(item.last, f"{' ' * (item.indent + 2)}- Ruled {today}: {' '.join(answer.split())}")
    after = read(ticket.path, "\n".join(lines) + "\n")
    refuse(caused(after, tracker))
    return after


@command(name="import")
def import_report(slug: Annotated[str, tyro.conf.Positional]) -> int:
    """Bring the report a ticket's worker committed into the ticket, where the ticket lacks it,
    committed: the closing comment under `## Comments`, the questions it raised under
    `## Questions`, the commit it came from under `reports:`, and the `review` status the finished
    build waits in. The assumptions the comment anchors are the review page's notes from there.
    `land` imports the same way as the first part of a round; this is the import alone, which a
    resume runs before its worker can write over the report.

    The report is `show/<slug>/report.md` on the agent repo's `ticket/<slug>` branch, or on the tip
    the merge of that branch brought in where the branch is gone. The ticket lacks it unless
    `reports:` names the commit that last wrote it, or one that wrote the same text; a ticket with
    no `reports:` lacks it unless its closing comment stands in the ticket word for word. A ticket
    neither claimed nor in review takes none in, and says so.

    Each id the report defines, a `[Dn]` tag or an `An` assumption, is numbered past the highest of
    its kind the ticket carries, in the report's own order, and each mention of it in the report
    moves with it; an id the report only mentions is the ticket's and keeps its number. A report
    says nothing else: a heading that is neither section is refused rather than dropped, and so is
    what the ticket's own rules refuse once the two are one file, and a round whose agent branch
    writes a ticket file, which no ticket branch writes.

    Args:
        slug: the ticket the report is of.
    """
    tracker = writing()
    ticket = tracker.ticket(slug)
    after, message = taken_in(ticket, tracker, noted)
    if after == ticket:
        return 0
    save(tracker, message, [after])
    asked = len(after.questions) - len(ticket.questions)
    print(f"{slug}: the report of {after.meta['reports'][-1]}, its closing comment and {asked} question{'s' if asked != 1 else ''}; status: {ticket.status} → review")
    return 0


def taken_in(ticket: Ticket, tracker: Tracker, say: Callable[[str], None]) -> tuple[Ticket, str]:
    """`with_its_report`, saying why where there is none to bring."""
    after, message, why = with_its_report(ticket, tracker)
    if why:
        say(why)
    return after, message


def noted(line: str) -> None:
    print(f"tracker: {line}", file=sys.stderr)


def with_its_report(ticket: Ticket, tracker: Tracker) -> tuple[Ticket, str, str]:
    """The ticket with the report its round carries and it lacks, the commit that came from under
    `reports:` and `review` as its status, and the message its commit carries; or the ticket as it was,
    no message, and why there is none to bring."""
    repo = tracker.agent_repo()
    tip = round_tip(repo, ticket.slug, (branch_out(repo),))
    if tip and (wrote := tickets_written(repo, tracker, tip)):
        raise Refused([f"ticket/{ticket.slug} writes a ticket file, which is nobody's to write on a ticket branch, so nothing of its round is taken in: {', '.join(wrote)}"])
    found, why = pending_report(ticket, tracker, repo, tip)
    if found is None:
        return ticket, "", why
    commit, text, called = found
    if ticket.status not in ("claimed", "review"):
        return ticket, "", f"{ticket.slug} is {ticket.status}, so the report on {called} was not imported; a report lands on a build that is claimed or in review"
    after, broken = with_report_in(ticket, text, called, tracker)
    refuse(broken)
    recorded = [str(one) for one in ticket.meta.get("reports") or []]
    message = f"{ticket.slug} for review" if ticket.status != "review" else f"{ticket.slug}: the report of {commit}"
    return read(ticket.path, written_with(after.text, {"reports": rendered([*recorded, commit]), "status": "review"})), message, ""


def pending_report(ticket: Ticket, tracker: Tracker, repo: Repo, tip: str | None) -> tuple[tuple[str, str, Path] | None, str]:
    """The report on `tip` the ticket lacks, as (the commit that last wrote it, its text, what a
    refusal calls it), or None and why there is none."""
    path = str((tracker.root.parent / "show" / ticket.slug / "report.md").relative_to(repo.top))
    if not tip:
        return None, f"no branch ticket/{ticket.slug} in {repo.top}, and no merge of one, so no report to import"
    commit, text = repo.wrote(tip, path), repo.text(tip, path)
    if commit is None or text is None:
        return None, f"no {path} on ticket/{ticket.slug}; the run left nothing to review"
    recorded = [str(one) for one in ticket.meta.get("reports") or []]
    comment = read_report(Path(path), text).comment.strip()
    if any(commit.startswith(one) or repo.text(one, path) == text for one in recorded) \
            or (not recorded and comment and comment in ticket.body):
        return None, f"the report on ticket/{ticket.slug} is one {ticket.slug} already carries, so this round left none of its own to import"
    return (commit, text, Path(f"ticket/{ticket.slug}:{path}")), ""


def tickets_written(repo: Repo, tracker: Tracker, tip: str) -> list[str]:
    """The ticket files the agent branch at `tip` writes since it cut from the branch `repo` has out,
    while it has not merged there: what no ticket branch writes. Nothing once it has merged, which
    its import came before."""
    fork = merge_base(repo, branch_out(repo), tip)
    return repo.changed(fork, tip, str(tracker.root.relative_to(repo.top))) if fork and fork != tip else []


def with_report_in(ticket: Ticket, text: str, path: Path, tracker: Tracker) -> tuple[Ticket, list[Refusal | str]]:
    """The ticket with the report `text` in it, its ids numbered past the ticket's
    (`renumbered`), and what the report says that no reader can read, at its own lines, or else what
    the ticket would then say that no reader can read and did not before, at the ticket's lines,
    under a line naming the report they came from."""
    report = read_report(path, text)
    if report.refusals:
        return ticket, list(report.refusals)
    after = read(ticket.path, with_report(ticket.text, ticket, read_report(path, renumbered(text, report, ticket, tracker.tickets))))
    broken = caused(after, tracker)
    return after, [f"{path}: this report would leave the ticket saying what no reader can read, at the lines it lands on:", *broken] if broken else []


# an id a report defines, `D3` or `A12`, wherever it is mentioned, and never inside a word or a path;
# group 1 is the word before it, which names another ticket in a handle, `lamp-ui D3`
OWN_ID = re.compile(r"(?:([a-z0-9][a-z0-9-]*) )?(?<![\w/#-])([DA])(\d+)(?!\w)")


def renumbered(text: str, report: Report, ticket: Ticket, slugs: Iterable[str] = ()) -> str:
    """The report's text with each id it defines numbered past the highest of its kind the ticket
    carries, in numeric order, and each mention of one moved with it, but for a handle naming one of
    `slugs`, another ticket's id. The tags and the assumptions run as two sequences, each of them
    the ticket's for good."""
    highest = {"D": max((int(tag[1:]) for tag, _ in tags_of(ticket)), default=0),
               "A": max((one.id for one in ticket.assumptions), default=0)}
    defined = {"D": sorted({int(tag[1:]) for tag in report.tags}), "A": sorted({one.id for one in report.assumptions})}
    moved = {(kind, old): str(highest[kind] + n) for kind, ids in defined.items() for n, old in enumerate(ids, start=1)}
    others = set(slugs) - {ticket.slug}

    def move(found: re.Match) -> str:
        before = f"{found[1]} " if found[1] else ""
        if found[1] in others:
            return found[0]
        return before + found[2] + moved.get((found[2], int(found[3])), found[3])

    return OWN_ID.sub(move, text)


def tags_of(ticket: Ticket) -> list[tuple[str, int]]:
    """Every `[Dn]` tag the ticket carries, its questions' and its closing comments' details', with its line."""
    return [(one.tag, one.line) for one in ticket.questions] + detail_tags(ticket.sections)


def report_refusals(path: Path, text: str, tracker: Tracker) -> list[Refusal | str]:
    """What `import` would refuse of the staged report at `path` before it writes a word, for the
    ticket its show directory names: what the report says that no reader can read, and then what it
    would leave that ticket saying. The second is read only while the ticket is `claimed`, the build
    an import takes to review; a ticket past that already carries a report, and one short of it
    is refused by status, which is the orchestrator's to change and no fault of the report.

    The ticket is the one this commit's index holds, which on a worker's branch is the ticket as the
    branch was cut: what the orchestrator wrote into it since, a round imported before a resume
    among it, the import reads and this does not. The ids a report defines are numbered past the
    ticket's either way, so neither reading refuses one as taken."""
    read_back = read_report(path, text)
    ticket = tracker.tickets.get(path.parent.name)
    if read_back.refusals or ticket is None or ticket.status != "claimed":
        return list(read_back.refusals)
    return with_report_in(ticket, text, path, tracker)[1]


def with_report(text: str, ticket: Ticket, report: Report) -> str:
    """The ticket file with the report's sections at the end of its own. The comment goes in first
    and the file is read again before the questions follow, since the first write moves the lines
    the second is placed by."""
    written = added_to(text, ticket, "Comments", report.comment)
    return added_to(written, read(ticket.path, written), "Questions", report.questions) if report.questions else written


def added_to(text: str, ticket: Ticket, heading: str, block: str) -> str:
    """The file with `block` at the end of its `## <heading>` section, the section opened where the
    ticket has none: the questions above the comments, as the ticket's own order writes them."""
    lines = text.splitlines()
    named = next(iter(section_named(ticket.sections, heading.lower())), None)
    comments = next(iter(section_named(ticket.sections, "comments")), None)
    if named is not None:
        following = [one.line for one in ticket.sections if one.line > named.line]
        at = following[0] - 1 if following else len(lines)
        opening = []
    else:
        at = len(lines) if comments is None else comments.line - 1
        opening = [f"## {heading}", ""]
    above = lines[:at]
    while above and not above[-1].strip():
        above.pop()
    below = ([""] + lines[at:]) if lines[at:] else []
    return "\n".join(above + [""] + opening + [block.strip("\n")] + below) + "\n"


# ---- retiring --------------------------------------------------------------
# Nothing leaves irrecoverably: a tracked file leaves by `git rm`, so history keeps it; an untracked
# one is moved to ~/logs, unless it is a render whose generating source is tracked, which alone is
# deleted. Every step is printed as it runs.

LINKED = re.compile(r"agent/(?:prototypes|research)/[\w./-]*[\w-]")


@command(name="retire")
def retire(dry_run: bool = False) -> int:
    """Take every finished tree out of the live tracker, with the show directories, prototypes and
    research notes its tickets own, and commit the removal.

    A tree is finished when a ticket and every ticket under it are done. It leaves as a whole: as
    a top-level ticket's tree, or as a subtree of a parent whose own tree is not finished. A
    subtree leaves only an umbrella, a parent with no branch of its own in the code repo and no
    close-out review, since its children are ruled alone; under a parent being built, a done child
    waits for the parent's close-out, which reads every child. A tree stays while a ticket that
    stays cites one of its properties, and while a ticket of it is `unseen`, whose show the user has
    yet to look at.

    A ticket that stays and waits on one retired keeps the edge: `get`, `data` and every check read
    the retired ticket from the commit before its removal, as done, and a new ticket cannot take
    its slug. Prints every step it runs, and each done tree it leaves with what holds it. Run it
    once a `done` is committed; it retires nothing where no tree is finished.

    Args:
        dry_run: print each finished tree and every file it would take out, and change nothing.
    """
    tracker = here() if dry_run else writing()
    top = tracker.top
    trees, held = finished(tracker)
    for slug, why in held.items():
        print(f"{slug} stays: {why}")
    if not trees:
        print("no finished tree to retire")
        return 0
    retiring = [one for tree in trees.values() for one in tree]
    leaving = sorted(owned(retiring, tracker, files_beside(tracker.root)))
    if dry_run:
        for slug, tree in trees.items():
            print(f"would retire {slug}" + (f" with {', '.join(one.slug for one in tree[1:])}" if tree[1:] else ""))
        for path in leaving:
            print(f"  {path.relative_to(top)}")
        return 0

    if doing := in_step.underway_in(top):  # before anything goes: git would refuse the commit of these files alone
        raise Refused([f"{doing} is underway in {top}; nothing was retired, so retire once it is over"])
    away = sorted_out(leaving, {top / name for name in named(git(top, "ls-files", "-z"))})
    refuse_uncommitted(away.tracked, top)
    if away.tracked:
        run(top, "git", "rm", "-q", *[str(path.relative_to(top)) for path in away.tracked])
    for path in away.renders:
        run(top, "rm", str(path.relative_to(top)))
    for path in away.kept:
        kept = Path.home() / LOGS / "agent" / project_root(tracker.root).name / path.relative_to(top)
        kept.parent.mkdir(parents=True, exist_ok=True)
        run(top, "mv", str(path.relative_to(top)), str(kept))
    for directory in sorted({path.parent for path in leaving if path.parent != tracker.root}, reverse=True):
        if directory.is_dir() and not any(directory.iterdir()):
            run(top, "rmdir", str(directory.relative_to(top)))
    # an edge onto a retired ticket stays, read from its history as done (Tracker.retired)
    if away.tracked:  # a commit with no path would take whatever else is staged
        run(top, "git", "commit", "-q", *retire_message(list(trees)), "--", *[str(path.relative_to(top)) for path in away.tracked])
    print(f"retired {', '.join(trees)}, {len(retiring)} ticket{'s' * (len(retiring) > 1)} in all")
    return 0


@dataclass(frozen=True)
class Leaving:
    """The files a retire takes out, by where each goes."""

    tracked: list[Path]  # git history keeps it
    renders: list[Path]  # deleted, since its tracked source redraws it
    kept: list[Path]  # moved to ~/logs


def sorted_out(leaving: Iterable[Path], known: Collection[Path]) -> Leaving:
    """`leaving` by where each goes, `known` being every file git tracks."""
    away = Leaving([], [], [])
    for path in leaving:
        (away.tracked if path in known else away.renders if renders(path, known) else away.kept).append(path)
    return away


def retire_message(trees: Sequence[str]) -> list[str]:
    """What the retire's commit says, as git takes it: a subject names a few trees; past that it counts
    them, and the body names each."""
    if len(trees) <= 3:
        return ["-m", f"retire {', '.join(trees)}: finished"]
    return ["-m", f"retire {len(trees)} finished trees", "-m", "\n".join(trees)]


def files_beside(root: Path) -> set[Path]:
    """Every file a ticket of the tracker at `root` can own but its own: what `owned` picks from."""
    return {path for name in ("show", "prototypes", "research") for path in (root.parent / name).rglob("*") if path.is_file()}


def finished(tracker: Tracker) -> tuple[dict[str, list[Ticket]], dict[str, str]]:
    """Every finished tree as `retire --help` defines one, its tickets keyed by its root's slug,
    and each done ticket that stays at the root of one with what holds it."""
    def whole(slug: str) -> list[Ticket]:
        return [tracker.tickets[slug], *descendants(slug, tracker)]

    def done(slug: str) -> bool:
        return all(one.status == "done" for one in whole(slug))

    trees, held = {}, {}
    for root in (one for one in tracker.tickets.values() if one.status == "done"):
        up = root.parent if root.parent in tracker.tickets else None
        if up and done(up):
            continue  # it leaves in its parent's tree
        if standing := [one.slug for one in whole(root.slug) if one.status != "done"]:
            held[root.slug] = f"{', '.join(standing)} not done"
        elif unseen := [one.slug for one in whole(root.slug) if one.unseen]:
            held[root.slug] = f"the user has not looked at {', '.join(unseen)}; `tracker set <slug> unseen=` once they have"
        elif up and (reviews := [one.slug for one in tracker.children(up) if one.close_out]):
            held[root.slug] = f"{up} closes out with {', '.join(reviews)}, which reads every child"
        elif up and tracker.code and parent_branch(tracker.code, up):
            held[root.slug] = f"{up} is being built on its branch {up}, and its close-out reads every child"
        else:
            trees[root.slug] = whole(root.slug)
    while citing := cites_into([one for tree in trees.values() for one in tree], tracker):
        for slug, tree in list(trees.items()):
            if hits := [line for line, cited in citing if cited in {one.slug for one in tree}]:
                held[slug] = f"cited at {hits[0]}"
                del trees[slug]
    return trees, held


@command(name="drop")
def drop(slug: Annotated[str, tyro.conf.Positional], message: str = "") -> int:
    """Take a ticket that was never done out of the tracker: the reject ruling, and a proposal withdrawn.
    `git rm`s the file and drops the blocking edges onto it from the tickets that stay, printing each
    step, and commits both. Refuses a `done` ticket, which is `retire`'s, and refuses while a ticket
    that stays names it as its parent or cites one of its properties.

    Args:
        slug: the ticket to drop.
        message: the commit's message, which carries the reason for the drop, since git history is
            where the file and that reason are found afterwards; `drop <slug>` when not given.
    """
    tracker = writing()
    top, dropping = tracker.top, tracker.ticket(slug)
    unblocked = dropped(dropping, tracker)
    refuse_uncommitted([dropping.path, *[one.path for one in unblocked]], top)
    run(top, "git", "rm", "-q", str(dropping.path.relative_to(top)))
    for ticket in unblocked:
        print(f"+ drop {slug} from {ticket.slug}'s blocked-by", flush=True)
        write(ticket)
        run(top, "git", "add", str(ticket.path.relative_to(top)))
    commit_tickets(tracker, message or f"drop {slug}", [dropping.path, *[one.path for one in unblocked]])
    print(f"dropped {slug}")
    return 0


def dropped(dropping: Ticket, tracker: Tracker) -> list[Ticket]:
    """The tickets that stay and wait on the one dropped, as they stand without that edge: a dropped
    ticket was never done, and an edge naming no ticket is refused by every reader. Refused where the
    ticket is `retire`'s, or one that stays still names it."""
    slug = dropping.slug
    if dropping.status == "done":
        raise Refused([f"{slug} is done; `tracker retire` takes it out once its tree is finished, with the show directory and the notes it owns"])
    if children := tracker.children(slug):
        raise Refused([f"{', '.join(one.slug for one in children)} names {slug} as its parent ticket; a child ticket goes before the ticket it is part of"])
    if citing := cites_into([dropping], tracker):
        raise Refused(["a ticket that stays cites a property of the one dropping, and every reader refuses a citation that names no ticket:",
                       *[where for where, _ in citing]])
    left = [(one, [ref for ref in one.blocked_by if ref != slug]) for one in tracker.tickets.values() if slug in one.blocked_by and one != dropping]
    return [read(one.path, written_with(one.text, {"blocked-by": rendered(refs) if refs else None})) for one, refs in left]


def refuse_uncommitted(paths: Sequence[Path], top: Path) -> None:
    """A file leaves by `git rm`, so what no commit holds would leave with no way back."""
    edited = [path for path in paths if git(top, "status", "--porcelain", "--", str(path.relative_to(top))).strip()]
    if edited:
        raise Refused([f"{', '.join(str(path.relative_to(top)) for path in edited)} has changes no commit holds; git history is what keeps a file that leaves, so commit them first"])


def descendants(slug: str, tracker: Tracker, seen: frozenset[str] = frozenset()) -> list[Ticket]:
    found = []
    for child in tracker.children(slug):
        if child.slug not in seen | {slug}:
            found += [child, *descendants(child.slug, tracker, seen | {slug})]
    return found


def cites_into(retiring: Sequence[Ticket], tracker: Tracker) -> list[tuple[str, str]]:
    """Where a ticket that stays cites a property of one that is leaving, which no reader could read
    once the file is gone: `<path>:<line>: <citation>`, with the slug it cites."""
    leaving = {one.slug for one in retiring}
    return [(f"{ticket.path}:{line}: {ref}", ref.partition("#")[0]) for ticket in tracker.tickets.values()
            if ticket.slug not in leaving
            for ref, line in ticket.cites if ref.partition("#")[0] in leaving]


def owned(retiring: Sequence[Ticket], tracker: Tracker, files: Collection[Path]) -> set[Path]:
    """Every file the retired tickets take with them: their own, and of `files` those in their show
    directories and the prototypes and research notes they link that no surviving ticket links too. A
    ticket writes those links from the code repo's root, which is the directory the agent repo sits in."""
    retired = {one.slug for one in retiring}
    kept = "\n".join(one.body for one in tracker.tickets.values() if one.slug not in retired)
    linked = {project_root(tracker.root) / link for one in retiring for link in LINKED.findall(one.body) if link not in kept}
    own = linked | {tracker.root.parent / "show" / slug for slug in retired}
    return {one.path for one in retiring} | {path for path in files if path in own or own.intersection(path.parents)}


def renders(path: Path, known: Collection[Path]) -> bool:
    """Whether an untracked file is a render its tracked source regenerates: the SVG beside its
    `.mmd`, the PNG beside the page that draws it, what a tracked runnable artifact wrote into `out/`."""
    if path.parent.name == "out":
        return any(source.parent == path.parent.parent for source in known)
    return any(source.parent == path.parent and source.stem == path.stem for source in known)


def run(cwd: Path, *args: str, aside: bool = False) -> None:
    """`args` run in `cwd`, said first. `aside` says both on stderr, for a command whose stdout is data."""
    print("+ " + " ".join(args), file=sys.stderr if aside else sys.stdout, flush=True)
    # fd 2, not sys.stderr, which a caller running this in process may have swapped for a stream with no file
    done = subprocess.run(args, cwd=cwd, stdout=2 if aside else None)
    if done.returncode != 0:
        raise Refused([f"{' '.join(args)} failed"])


# ---- the commit hook -------------------------------------------------------


@command(name="hook")
def hook() -> int:
    """Install the tracker's hooks into the repository the working directory is in, from any
    worktree of it: the pre-commit hook that runs `tracker check` over the staged ticket files and
    reports, and the sync hook, as post-commit and post-merge, that runs `tracker sync --here`.
    Prints the path of each hook it wrote. Leaves a hook this did not write standing, and says so.

    It is the agent repo that wants them, since that is where every ticket file and report is
    written. The hooks are the `pre-commit` and `post-commit` files beside this one; dispatch
    installs the first alone in a worker host's agent repo, where nothing is pushed.
    """
    here_ = Path(__file__).resolve().parent
    hooks = Path(git(Path.cwd(), "rev-parse", "--path-format=absolute", "--git-path", "hooks").strip())
    standing = []
    for name, (source, runs) in HOOKS.items():
        script, into = (here_ / source).read_text(), hooks / name
        if into.exists() and into.read_text() != script:
            standing.append(f"{into} is a {name} hook this did not write; add `{runs}` to it by hand")
            continue
        into.parent.mkdir(parents=True, exist_ok=True)
        into.write_text(script)
        into.chmod(0o755)
        print(into)
    refuse(standing)
    return 0


# ---- two main checkouts ---------------------------------------------------


@command(name="sync")
def sync_checkouts(here: bool = False) -> int:
    """Push the agent repo's main checkout to its branch's upstream, which keeps the main checkouts
    of a project worked from two machines in step. A push refused because the other machine pushed
    first merges what it pushed and pushes again; with nothing to push, what the upstream has is
    merged in. Says a line where the checkout moved, or could not. An agent repo whose branch has no
    upstream pushes nothing, and nothing is said.

    The sync hook (`tracker hook`) runs this after every commit and merge in that checkout, so a
    commit there is pushed as it is made. Only the agent repo is synced: the trunk is pushed by
    whoever merges into it, and a ticket branch never is. A remote that does not answer
    leaves the commits waiting for the next sync. A push still sending after 30 s goes on in the
    background, and what is committed meanwhile follows it. A conflict, the two machines having changed the
    same lines, leaves the merge stopped for whoever resolves it; committing the resolution pushes
    it. The tracker refuses no write meanwhile: git takes no commit of single files during a
    merge, so a ticket write, the tracker's or dispatch's, is staged and goes in with the
    resolution.
    Exit 1: a conflict, a merge or rebase underway, or a remote that refused the push; the line says
    which file or why.

    Args:
        here: only the checkout the working directory is in, and only where it is an agent repo's
            main checkout on a branch other than a ticket branch: what the sync hook runs, so the
            hook in a code repo pushes nothing.
    """
    if here:
        top = toplevel(Path.cwd())
        is_agent_repo = top.name == TICKETS.parent.name and (top / TICKETS.name).is_dir()
        if not is_agent_repo or top != main_checkout(top) or ticket_branch_out(top):
            return 0
    else:
        root = tracker_root(Path.cwd())
        top = toplevel(root)
        if top == project_root(root) or ticket_branch_out(top):
            return 0
    synced = in_step.sync(top)
    if here and synced.outcome == "underway":  # the hook fires inside a rebase or cherry-pick, whose own output says it is underway
        return 0
    if synced.said:
        print(synced.said, file=sys.stderr)
    return 1 if synced.outcome in in_step.FAILS else 0


# ---- what the tracker's rules refuse ---------------------------------------
# Every rule a ticket file is held to, each refusal naming the rule that refused it.


def refusals_of(ticket: Ticket, tracker: Tracker) -> list[Refusal]:
    """What `ticket` says that no reader can read: what its own text refuses, its frontmatter, its
    layout, and every reference in it that names no ticket or property."""
    found = list(ticket.refusals)
    found += frontmatter_refusals(ticket)
    found += layout_refusals(ticket, tracker)
    found += reference_refusals(ticket, tracker)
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


def reference_refusals(ticket: Ticket, tracker: Tracker) -> list[Refusal]:
    """Every reference in the ticket resolves: its parent, what blocks it, and every property it
    cites through its ancestry."""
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
        elif number not in {one.id for one in tracker.tickets[slug].properties}:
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
        name = str(path.resolve().relative_to(self.agent.top.resolve()))
        removed = self.agent.wrote("HEAD", name, removed=True)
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
        return [one for one in self.tickets.values() if one.parent == slug]

    def with_ticket(self, ticket: Ticket) -> "Tracker":
        """The tracker as one ticket's text would leave it: what a write is checked against."""
        return replace(self, tickets={**self.tickets, ticket.slug: ticket},
                       by_path={**self.by_path, ticket.path: ticket})


class Refused(Exception):
    """What the tracker's rules forbid, said with the rule that forbids it."""

    def __init__(self, said: Sequence[Refusal | str]) -> None:
        super().__init__("\n".join(str(line) for line in said))


def staged_tracker(start: Path) -> Path:
    """The tracker a commit made at `start` is of, which is the one in the repo being committed in:
    the agent repo's `tickets`, or the `agent/tickets` a project whose agent directory is not a repo
    of its own yet keeps. A repo with neither holds no ticket file to refuse.

    The repo's own rather than the project's, since a commit is made of one repo's staged files: the
    hook in a code repo answers for nothing under `agent/`, which is another repo's to check."""
    top = toplevel(start)
    here_ = [top / TICKETS, top / TICKETS.name] if top.name == TICKETS.parent.name else [top / TICKETS]
    for candidate in here_:
        # the directory has to be this repo's: the agent directory of a project that has been split
        # is another repo's, and its index is not what this commit is made of
        if candidate.is_dir() and toplevel(candidate) == top:
            return candidate
    raise Refused([f"no tracker of {top}'s own"])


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


def here() -> Tracker:
    return tracker_of(tracker_root(Path.cwd()))


def writing() -> Tracker:
    """The tracker a write lands in, refused from a ticket branch. A worker holds both repos on
    `ticket/<slug>` branches, and this command answers from either with the orchestrator's main
    checkout, which is on no branch of the round: a write typed there would land in the live
    tracker, off every branch and swept into whatever the next ticket commit carries."""
    for top in checkouts_at(Path.cwd()):
        if built := ticket_branch_out(top):
            raise Refused([f"{built} is the branch {top} has out, and a ticket file is written in the agent repo's main checkout, never from a ticket branch"])
    take_turn(tracker_root(Path.cwd()))
    tracker = here()
    tracker.agent_repo()  # every write is committed, so a tracker in no git checkout is refused here
    return tracker


TURNS: dict[Path, TextIO] = {}  # the agent repos whose turn to write this command has, each by its open lock file
WAITED = 120  # seconds a write waits for another's end


def take_turn(root: Path) -> None:
    """Wait until no other command writes the tracker at `root`, and keep the others out until this one
    ends (`cli`): a write goes from the text it reads here to its commit, and two at once would each
    write the ticket without the other's change, or meet at git's index lock."""
    found = tried(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if found.returncode != 0 or (lock := Path(found.stdout.strip()) / "tracker.lock") in TURNS:
        return
    held = lock.open("w")
    until, said = time.monotonic() + WAITED, False
    while True:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() > until:
                held.close()
                raise Refused([f"another tracker command has been writing in {root} for {WAITED} s"])
            if not said:
                said = True
                noted(f"waiting for another tracker command's write in {root}")
            time.sleep(0.05)
    TURNS[lock] = held


def end_turns() -> None:
    while TURNS:
        TURNS.popitem()[1].close()


def checkouts_at(start: Path) -> list[Path]:
    """The checkouts a command typed at `start` is in: the working directory's own, and the agent
    repo's beside it where that directory is a code repo holding one. Both, since a worker is given
    a worktree of each."""
    here_ = tried(start, "rev-parse", "--show-toplevel")
    if here_.returncode != 0:
        return []
    top = Path(here_.stdout.strip())
    beside = tried(top / TICKETS.parent, "rev-parse", "--show-toplevel")
    agent = Path(beside.stdout.strip()) if beside.returncode == 0 else top
    return [top] if agent == top else [top, agent]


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


def named(listed: str) -> list[str]:
    """The paths a git command given `-z` lists. Without it git quotes and escapes a name that is not
    ASCII, and what it prints is no path."""
    return [name for name in listed.split("\0") if name]


def toplevel(start: Path) -> Path:
    done = tried(start, "rev-parse", "--show-toplevel")
    if done.returncode != 0:
        raise Refused([f"{start} is in no git checkout"])
    return Path(done.stdout.strip())


def staged(root: Path) -> Tracker:
    """The tracker as the commit being made will leave it: every ticket file the index holds, read
    from the index, since the commit is made of that and not of the worktree."""
    top = toplevel(root)
    listed = named(git(top, "ls-files", "-z", "--", str(root.relative_to(top))))
    return tracker_of(root, {top / name: git(top, "show", f":{name}") for name in listed if name.endswith(".md")})


def staged_reports(root: Path) -> list[tuple[Path, str]]:
    """The reports this commit writes, `show/<slug>/report.md` beside the tracker, each with the
    text the index holds."""
    top = toplevel(root)
    show = (root.parent / "show").relative_to(top)
    listed = named(git(top, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR", "--", str(show)))
    return [(top / name, git(top, "show", f":{name}")) for name in listed
            if Path(name).parent.parent == show and Path(name).name == "report.md"]


def staged_paths(root: Path) -> list[Path]:
    """The ticket files this commit writes: what the hook has to answer for."""
    top = toplevel(root)
    listed = named(git(top, "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR", "--", str(root.relative_to(top))))
    return [top / name for name in listed if name.endswith(".md")]


# ---- the command line ------------------------------------------------------


def cli(argv: Sequence[str]) -> int:
    """The command line as a call: what `main` runs, answering with the code it would exit on."""
    global tyro  # the commands' annotations, strings until tyro reads them, name it
    import tyro
    from tyro.extras import SubcommandApp

    app = SubcommandApp()
    for name, run in COMMANDS.items():
        app.command(name=name)(run)
    try:
        return app.cli(prog="tracker", args=list(argv), description=__doc__, config=(tyro.conf.OmitArgPrefixes,)) or 0
    except OSError as missing:
        print(f"tracker: refused: {missing}", file=sys.stderr)
        return 1
    except Refused as no:
        said = str(no)
        print(f"tracker: refused:\n{said}" if "\n" in said else f"tracker: refused: {said}", file=sys.stderr)
        return 1
    finally:
        end_turns()


def main() -> None:
    sys.exit(cli(sys.argv[1:]))


if __name__ == "__main__":
    main()
