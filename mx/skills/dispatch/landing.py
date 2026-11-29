#!/usr/bin/env python3
"""What a ticket's round landed as, what an accept merges, and what the review page shows,
decided over the tickets and a reading of the repos' history: `dispatch` runs the commands around
each decision, and this module makes none of them itself. Each subcommand reads a world on stdin,
`tracker data`'s output with the repos beside it: `repos`, the listed repos by name, each
`{"top": <checkout>}`; `code` and `agent`, the two checkouts; `onto`, by repo, the branches its
ticket branch merges into. It prints its decision as JSON; what it finds is said on stderr.

    landing.py github <slug> <listed repo>...

What the ticket's `gh:` pull requests landed as in the unmerged listed repos named: each ticket's
`diff:` where it changes, and the branches the pull requests carried, for `dispatch` to write and
delete; `"failed": true` for a pull request it could not read, or a branch holding commits its pull
request did not carry.

    landing.py accept <slug>

What an accept of the childless ticket merges, each `{"repo", "out"}`.

    landing.py fetch <branch>

Where a fetch of `<branch>` moves it in each repo the world's `fetching` names, each
`{"fetched", "last"}`: the host's tip and the one fetched before it. Each repo's move (`to`, from
the tip it `had`), each repo whose branch is `ahead` of the host's, and, by repo, the commits made
here a move would drop (`lost`), when nothing moves.

    landing.py specs <slug>
    landing.py page <slug>

The sources of the ticket's review page, each `{"repo", "spec"}`, from its recorded ranges and the
world's `written`, the round's; `page` adds whether the page at the world's `page` is rendered over
them (`render`: `render`, `keep` where it shows a source neither they nor the world's `shown` do,
`none` where no range carries code), and the notes it carries.

Exit 1: the world does not parse, or the decision is refused (said).
"""



from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol


class History(Protocol):
    """The reads of the repos' history the decisions here rest on, each repo by the name a range
    calls it."""

    def tip(self, repo: str, ref: str) -> str | None: ...
    def is_ancestor(self, repo: str, commit: str, of: str) -> bool: ...
    def parents(self, repo: str, commit: str) -> list[str]: ...
    def merge_base(self, repo: str, one: str, other: str) -> str | None: ...
    # The author times, oldest first, of the `count` commits on `commit`'s first-parent line ending at it.
    def first_parent_times(self, repo: str, commit: str, count: int) -> list[int]: ...
    # The commit `count` steps down `commit`'s first-parent line, None where the line is shorter.
    def back(self, repo: str, commit: str, count: int) -> str | None: ...
    # Whether `head` holds a commit no commit of `upstream` carries the patch of (`git cherry`).
    def unpicked(self, repo: str, upstream: str, head: str) -> bool: ...
    def origin_url(self, repo: str) -> str | None: ...
    # The branch the repo's checkout has out; "" on a detached HEAD.
    def checked_out(self, repo: str) -> str: ...
    # The commits `tip` holds and none of `excluded` does, newest first, each as `<short SHA> <subject>`.
    def made(self, repo: str, tip: str, excluded: Sequence[str]) -> list[str]: ...


class GitHub(Protocol):
    """What dispatch asks GitHub, and origin, about a pull request."""

    # `gh pr view`'s JSON of state, mergeCommit, commits and baseRefName; None where GitHub did not answer.
    def pull_request(self, repo: str, number: str) -> dict | None: ...
    # Brings origin's `branch` into `repo` as `origin/<branch>`; False where origin did not give it.
    def fetch(self, repo: str, branch: str) -> bool: ...


@dataclass
class Landed:
    """What the pull requests of one ticket landed as, for `dispatch` to write."""

    diffs: dict[str, list[str]] = field(default_factory=dict)  # each ticket's new `diff:`, where it changes
    drops: list[tuple[str, str]] = field(default_factory=list)  # (listed repo, branch) to delete
    failed: bool = False


def github_of(url: str) -> str | None:
    """The `owner/repo` a GitHub remote URL names, lower case: `git@github.com:o/r.git`,
    `https://github.com/o/r`, `ssh://git@github.com/o/r.git`, `ssh://git@ssh.github.com:443/o/r.git`.
    None for any other URL."""
    found = re.search(r"github\.com(?::\d+)?[:/]+([^/:]+/[^/]+?)(?:\.git)?/?$", url)
    return found[1].lower() if found else None


def on_github(slug: str, tickets: Sequence[dict], repos: Sequence[str], unmerged: Sequence[str],
              history: History, github: GitHub, say: Callable[[str], None]) -> Landed:
    """What `slug`'s `gh:` pull requests in the listed repos `unmerged` landed as, merged by squash
    or rebase: the range of what landed in place of the ticket's range there, and the same for each
    ticket under it, whose work a parent's pull request carries; and each ticket branch the pull
    request carried, its tip or a copy of each of its commits, to delete. A pull request in a listed
    repo whose branch merged is skipped, and one in no listed repo is said and asks GitHub nothing."""
    by_slug = {one["slug"]: one for one in tickets}
    landed = Landed()
    named = {at: name for name in repos if (url := history.origin_url(name)) and (at := github_of(url))}
    reading = Reading()
    for ref in by_slug[slug]["gh"]:
        at, _, number = ref.rpartition("#")
        name = named.get(at.lower())
        if name and name not in unmerged:
            continue
        if not name:
            say(f"{ref} is in no repo `tracker repos` lists, none having {at} as its origin, so nothing changes for it")
            continue
        if not pull_landed(ref, at, number, name, slug, reading, history, github, say):
            landed.failed = True
    under = descendants(slug, tickets)
    for one in [slug, *under]:
        ranges = recorded(by_slug[one]["diff"], reading, append=one == slug)
        if ranges != by_slug[one]["diff"]:
            landed.diffs[one] = ranges
    for name in reading.order:
        if name not in reading.rewritten or name in reading.held:
            continue
        own = slug if under and history.tip(name, f"refs/heads/{slug}") else f"ticket/{slug}"
        for branch in (own, *(f"ticket/{one}" for one in under)):
            tip = history.tip(name, f"refs/heads/{branch}")
            if not tip:
                continue
            onto = reading.merged_onto.get(name)
            if tip not in reading.carried[name] and (not onto or history.unpicked(name, onto, tip)):
                say(f"{branch} in {name} holds commits its pull request did not carry, so it stays, and done waits for them")
                landed.failed = True
            else:
                landed.drops.append((name, branch))
    return landed


@dataclass
class Reading:
    """What the pull requests of one landing were read as, by listed repo."""

    order: list[str] = field(default_factory=list)  # the repos, in the order a pull request first named each
    landed_in: dict[str, list[str]] = field(default_factory=dict)  # the ranges of what landed there
    rewritten: set[str] = field(default_factory=set)  # where those ranges replace the branch's
    held: set[str] = field(default_factory=set)  # where a pull request is unmerged or unconfirmed
    carried: dict[str, set[str]] = field(default_factory=dict)  # the commits its pull requests carried
    merged_onto: dict[str, str] = field(default_factory=dict)  # origin's branch they merged into


def pull_landed(ref: str, at: str, number: str, name: str, slug: str, reading: Reading,
                history: History, github: GitHub, say: Callable[[str], None]) -> bool:
    """Reads what `ref`'s pull request landed as into `reading`: rewritten for a squash or rebase
    merge, and for a merge commit of a branch that is not `slug`'s own, since a team that opens its
    pull requests from branches of its own copies the commits. An unmerged pull request is held;
    one GitHub or origin cannot confirm is held and answers False."""
    if name not in reading.order:
        reading.order.append(name)
        reading.landed_in[name], reading.carried[name] = [], set()
    said = github.pull_request(at, number)
    if said is None:
        say(f"GitHub did not answer for {ref}, so {name}'s ranges stay as recorded")
        reading.held.add(name)
        return False
    merge = (said.get("mergeCommit") or {}).get("oid")
    if not merge:
        say(f"{ref} is {said['state'].lower()} and not merged, so {name}'s ranges stay as recorded")
        reading.held.add(name)
        return True
    onto = said["baseRefName"]
    if not (github.fetch(name, onto) and history.is_ancestor(name, merge, f"origin/{onto}")):
        say(f"{ref}'s merge {merge} is not on {onto} as origin has it in {name}, so {name}'s ranges stay as recorded")
        reading.held.add(name)
        return False
    commits = said["commits"]
    reading.carried[name] |= {one["oid"] for one in commits}
    reading.merged_onto[name] = f"origin/{onto}"
    parents = history.parents(name, merge)
    if len(parents) > 1:
        reading.landed_in[name].append(f"{name}@{history.merge_base(name, parents[0], parents[1])}..{parents[1]}")
        # A parent ticket's branch is named by its slug alone, a child's ticket/<slug>.
        mine = history.tip(name, f"refs/heads/{slug}") or history.tip(name, f"refs/heads/ticket/{slug}")
        if not mine or history.is_ancestor(name, mine, parents[1]):
            say(f"{ref} merged with a merge commit, which brought its commits in as they were")
        else:
            say(f"{ref} merged a branch other than {slug}'s with a merge commit, so what landed in {name} is {parents[0]}..{parents[1]}")
            reading.rewritten.add(name)
        return True
    # A rebase merge puts the pull request's commits on the branch one by one, each keeping the
    # date it was authored; a squash is one commit, authored as it merged.
    authored = [int(datetime.datetime.fromisoformat(one["authoredDate"]).timestamp()) for one in commits]
    start = len(commits) > 1 and history.first_parent_times(name, merge, len(commits)) == authored \
        and history.back(name, merge, len(commits))
    kind = f"a rebase merge of {len(commits)} commits" if start else "a squash merge"
    start = start or parents[0]
    say(f"{ref} landed in {name} as {kind}, {start}..{merge}")
    reading.landed_in[name].append(f"{name}@{start}..{merge}")
    reading.rewritten.add(name)
    return True


def recorded(rounds: Sequence[str], reading: Reading, append: bool) -> list[str]:
    """A `diff:` with each rewritten repo's ranges replaced, in place, by what landed there;
    `append` also adds what landed in a repo the list has no range in yet."""
    took = lambda name: name in reading.rewritten and name not in reading.held  # noqa: E731
    ranges, placed = [], []
    for one in rounds:
        name, at, _ = one.partition("@")
        if not at or not took(name):
            ranges.append(one)
        elif name not in placed:
            ranges += reading.landed_in[name]
            placed.append(name)
    if append:
        ranges += [one for name in reading.order if took(name) and name not in placed for one in reading.landed_in[name]]
    return ranges


def descendants(slug: str, tickets: Sequence[dict]) -> list[str]:
    """Every ticket under `slug`, each before the tickets under it."""
    found = []
    for one in tickets:
        if one["parent"] == slug:
            found += [one["slug"], *descendants(one["slug"], tickets)]
    return found


def page_specs(slug: str, ticket: dict, written: Sequence[str], tops: dict[str, str]) -> list[dict]:
    """The review page's sources: each range the ticket records, then each of `written` it does not
    yet (an unmerged round), agent ranges left out, each as its repo's checkout and range."""
    specs = []
    for one in [*ticket["diff"], *(one for one in written if one not in ticket["diff"])]:
        repo, at, span = one.partition("@")
        if not at:  # a range naming no repo predates the agent repo, and is the code repo's
            repo, span = "code", one
        if repo == "agent":
            continue
        if repo not in tops:
            raise Refused(f"{slug}'s range {one} names no repo `tracker repos` lists")
        specs.append({"repo": repo, "spec": f"{tops[repo]}@{span}"})
    return specs


class Refused(Exception):
    """What the decision cannot be made over, said as `dispatch` says it."""


def covers(sources: Sequence[str], specs: Sequence[dict], history: History) -> bool:
    """Whether every source of a diffview page is one of `specs` or one a spec extends: the same
    repo and start, and an end that is the spec's or an ancestor of it (new commits on the tip). A
    page's sources carry short SHAs, specs full ones; a page with no sources is no diffview page."""
    def extends(source: str, spec: dict) -> bool:
        path, _, span = source.rpartition("@")
        start, _, end = span.partition("..") if ".." in span else (span, "", span)
        top, _, held = spec["spec"].rpartition("@")
        first, _, last = held.partition("..")
        return bool(start and end) and os.path.realpath(top) == path and first.startswith(start) \
            and (last.startswith(end) or history.is_ancestor(spec["repo"], end, last))
    return bool(sources) and all(any(extends(one, spec) for spec in specs) for one in sources)


def notes_of(slug: str, ticket: dict, specs: Sequence[dict], tops: dict[str, str], listed: Sequence[str]) -> dict:
    """The diffview notes: the ticket's assumptions, each anchor cut to its path in the repo it
    falls in (the longest listed repo's place it starts with, else the code repo) and tagged with
    that repo's checkout; one in the agent repo or a repo off the page is left out. `Addressed:`
    ids become `resolved`. A worker anchors from its worktree root, where a listed repo inside the
    project sits at its place there and one outside it beside the worktree, at `../<name>-<slug>`."""
    project = os.path.realpath(os.path.dirname(tops["agent"]))
    anchors = {(os.path.relpath(tops[name], project) if tops[name].startswith(project + "/") else f"../{name}-{slug}") + "/": name
               for name in listed}
    shown = {one["repo"] for one in specs}
    notes = []
    for one in ticket["assumptions"]:
        if one["path"].startswith("agent/"):
            continue
        at = max((anchor for anchor in anchors if one["path"].startswith(anchor)), key=len, default="")
        repo = anchors.get(at, "code")
        if repo in shown:
            notes.append({"source": tops[repo], "id": one["id"], "path": one["path"][len(at):], "text": one["text"],
                          **({} if one["line"] is None else {"line": one["line"]})})
    return {"notes": notes, "resolved": ticket["resolved"]}


def page_of(slug: str, ticket: dict, written: Sequence[str], shown: Sequence[dict], sources: Sequence[str] | None,
            tops: dict[str, str], listed: Sequence[str], history: History) -> dict:
    """The review page over the ticket's ranges (`page_specs`), and whether the page there, whose
    sources are `sources` (None where there is none), is rendered over: only where those ranges,
    or `shown`, the ones a render before them would have shown, show all it shows."""
    specs = page_specs(slug, ticket, written, tops)
    render = "none" if not specs else "keep" if sources is not None and not covers(sources, [*specs, *shown], history) else "render"
    return {"specs": specs, "render": render, "notes": notes_of(slug, ticket, specs, tops, listed)}


def merges_of(slug: str, ticket: dict, listed: Sequence[str], onto: dict[str, list[str]], history: History) -> list[dict]:
    """What an accept of a childless ticket merges, each `{"repo", "out"}`: its unmerged ticket
    branch in the code repo and in each listed repo its `repos:` names, but one whose work goes
    through a pull request in its `gh:`, which merges on GitHub. Refused, before anything is merged,
    for a repo the list lacks, and, where anything is left to merge, for a ticket not in review or a
    repo with a branch out that is not one `onto` names, the branches each repo's ticket branch
    merges into."""
    pulled = {ref.rpartition("#")[0].lower() for ref in ticket["gh"]}
    repos = ["code"]
    for name in ticket["repos"]:
        if name not in listed:
            raise Refused(f"{slug}'s repos: names {name}, which `tracker repos` does not list; nothing is merged")
        if not ((url := history.origin_url(name)) and github_of(url) in pulled):
            repos.append(name)
    merges = []
    for name in repos:
        tip = history.tip(name, f"refs/heads/ticket/{slug}")
        if not tip or landed(name, tip, onto, history):
            continue
        if ticket["status"] != "review":
            raise Refused(f"{slug} is {ticket['status']}, not in review, so nothing is merged")
        if (out := history.checked_out(name)) not in onto[name]:
            raise Refused(f"{name} has {out} out, not {' '.join(onto[name])}, which ticket/{slug} merges into; nothing is merged")
        merges.append({"repo": name, "out": out})
    return merges


def landed(repo: str, tip: str, onto: dict[str, list[str]], history: History) -> bool:
    """Whether `tip` has merged into a branch it merges into or, in the code and agent repos, into
    the branch out, where a parent's accept has merged the parent's branch."""
    return any(history.is_ancestor(repo, tip, one) for one in onto[repo]) or \
        (repo in ("code", "agent") and history.is_ancestor(repo, tip, "HEAD"))


def fetch_of(branch: str, fetching: dict[str, dict], history: History) -> dict:
    """Where a fetch of `branch` from a host moves it in each repo `fetching` names, which gives the
    host's tip, `fetched`, and the one fetched before it, `last` (None for a first fetch): to the
    host's tip, rebased or not, from wherever it is here (`moves`, each with the tip it `had`),
    but in a repo where that tip is behind the branch here (`ahead`), which stays. A move that
    would drop a commit made here since the last fetch, one neither tip holds, is `lost` instead,
    those commits by repo, and then no branch moves."""
    moves, ahead, lost = {}, [], {}
    for repo, one in fetching.items():
        tip = history.tip(repo, f"refs/heads/{branch}")
        if tip and history.is_ancestor(repo, one["fetched"], tip):
            ahead += [repo] if tip != one["fetched"] else []
            continue
        moves[repo] = {"to": one["fetched"], "had": tip}
        if tip and (made := history.made(repo, tip, [one["fetched"], *filter(None, [one["last"]])])):
            lost[repo] = made
    return {"moves": {} if lost else moves, "ahead": ahead, "lost": lost}


class Git:
    """History read with git, in the checkouts `tops` names by repo."""

    def __init__(self, tops: dict[str, str]) -> None:
        self.tops = tops

    def read(self, repo: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", self.tops[repo], *args], capture_output=True, text=True)

    def tip(self, repo: str, ref: str) -> str | None:
        return self.read(repo, "rev-parse", "-q", "--verify", ref).stdout.strip() or None

    def is_ancestor(self, repo: str, commit: str, of: str) -> bool:
        return self.read(repo, "merge-base", "--is-ancestor", commit, of).returncode == 0

    def parents(self, repo: str, commit: str) -> list[str]:
        return self.read(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split()[1:]

    def merge_base(self, repo: str, one: str, other: str) -> str | None:
        return self.read(repo, "merge-base", one, other).stdout.strip() or None

    def first_parent_times(self, repo: str, commit: str, count: int) -> list[int]:
        said = self.read(repo, "log", "--first-parent", "--format=%at", "-n", str(count), commit).stdout
        return [int(one) for one in reversed(said.split())]

    def back(self, repo: str, commit: str, count: int) -> str | None:
        return self.tip(repo, f"{commit}~{count}")

    def unpicked(self, repo: str, upstream: str, head: str) -> bool:
        return any(line.startswith("+") for line in self.read(repo, "cherry", upstream, head).stdout.splitlines())

    def origin_url(self, repo: str) -> str | None:
        return self.read(repo, "config", "--get", "remote.origin.url").stdout.strip() or None

    def checked_out(self, repo: str) -> str:
        return self.read(repo, "branch", "--show-current").stdout.strip()

    def made(self, repo: str, tip: str, excluded: Sequence[str]) -> list[str]:
        return self.read(repo, "log", "--format=%h %s", tip, *(f"^{one}" for one in excluded)).stdout.splitlines()


class Gh:
    """GitHub through `gh`, and origin through git, each command said on stderr before it runs."""

    def __init__(self, git: Git) -> None:
        self.git = git

    def pull_request(self, repo: str, number: str) -> dict | None:
        said = ran(["gh", "pr", "view", number, "--repo", repo, "--json", "state,mergeCommit,commits,baseRefName"])
        return json.loads(said.stdout) if said.returncode == 0 else None

    def fetch(self, repo: str, branch: str) -> bool:
        command = ["git", "-C", self.git.tops[repo], "fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"]
        return ran(command).returncode == 0


def ran(command: list[str]) -> subprocess.CompletedProcess:
    print("+ " + " ".join(command), file=sys.stderr)
    return subprocess.run(command, stdout=subprocess.PIPE, text=True)


def say(line: str) -> None:
    print(f"dispatch: {line}", file=sys.stderr)


def sources_of(page: str) -> list[str] | None:
    """The sources diffview reads off the page at `page`; None where there is no page."""
    if not os.path.exists(page):
        return None
    said = subprocess.run(["diffview", "--sources-of", page], stdout=subprocess.PIPE, text=True)
    return said.stdout.split() if said.returncode == 0 else []


def main(argv: Sequence[str]) -> int:
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    if len(argv) < 2 or argv[0] not in ("github", "specs", "page", "accept", "fetch"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    world = json.load(sys.stdin)
    listed = {name: one["top"] for name, one in world["repos"].items()}
    tops = {"code": world["code"], "agent": world["agent"], **listed}
    git, slug = Git(tops), argv[1]
    if argv[0] == "fetch":
        print(json.dumps(fetch_of(argv[1], world["fetching"], git)))
        return 0
    ticket = next(one for one in world["tickets"] if one["slug"] == slug)
    try:
        if argv[0] == "github":
            landed = on_github(slug, world["tickets"], list(listed), argv[2:], git, Gh(git), say)
            said = {"diffs": landed.diffs, "drops": landed.drops, "failed": landed.failed}
        elif argv[0] == "accept":
            said = merges_of(slug, ticket, list(listed), world["onto"], git)
        elif argv[0] == "specs":
            said = page_specs(slug, ticket, world["written"], tops)
        else:
            said = page_of(slug, ticket, world["written"], world["shown"], sources_of(world["page"]), tops, list(listed), git)
    except Refused as refused:
        say(str(refused))
        return 1
    print(json.dumps(said))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
