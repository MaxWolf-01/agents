"""Checks for what `landing.py` decides a round landed as and its review page shows. Run: pytest
test_landing.py

One seam: the module's functions, over the tickets as `tracker data` prints them and a stand-in
history, `Graph`, whose commits a check names. A few checks hold `Graph` to `landing.Git` on the
same history built in real git, so what holds here holds over git. That the script runs these
decisions, writes what they decide and says what they say is test_dispatch.py's, through the
script. The oracle for a pull request is the history a check builds as GitHub would leave it: a
squash, a rebase or a merge commit on `development` at origin, after a change of somebody else's;
for a page, the page diffview renders, its sources pinned to short SHAs, and the one a session
renders by hand beside it.
"""

import io
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import landing


@dataclass
class Commit:
    parents: list[str]
    at: int
    patch: str  # what `git cherry` compares: a copy of a commit carries its patch


@dataclass
class Graph:
    """One listed repo's history: commits by name, branches by name (origin's as `origin/<name>`),
    and origin's branches as a fetch would bring them."""

    commits: dict[str, Commit] = field(default_factory=dict)
    refs: dict[str, str] = field(default_factory=dict)
    origin: dict[str, str] = field(default_factory=dict)
    url: str | None = None
    out: str = ""  # the branch the checkout has out

    def commit(self, name: str, *parents: str, at: int = 0, patch: str = "") -> str:
        self.commits[name] = Commit(list(parents), at, patch or name)
        return name

    def resolve(self, ref: str) -> str | None:
        """A commit by its name or a prefix only it has, as git takes an abbreviated SHA, or a branch."""
        if ref in self.commits:
            return ref
        if len(named := [one for one in self.commits if one.startswith(ref)]) == 1:
            return named[0]
        return self.refs.get(self.out if ref == "HEAD" else ref.removeprefix("refs/heads/"))

    def ancestry(self, commit: str) -> set[str]:
        seen, left = set(), [commit]
        while left:
            if (one := left.pop()) not in seen:
                seen.add(one)
                left += self.commits[one].parents
        return seen


class History:
    """`landing.History` over a `Graph` per repo."""

    def __init__(self, **repos: Graph) -> None:
        self.repos = repos

    def tip(self, repo: str, ref: str) -> str | None:
        return self.repos[repo].resolve(ref)

    def is_ancestor(self, repo: str, commit: str, of: str) -> bool:
        graph = self.repos[repo]
        end, start = graph.resolve(of), graph.resolve(commit)
        return end is not None and start is not None and start in graph.ancestry(end)

    def parents(self, repo: str, commit: str) -> list[str]:
        return self.repos[repo].commits[commit].parents

    def merge_base(self, repo: str, one: str, other: str) -> str | None:
        graph = self.repos[repo]
        shared = graph.ancestry(one) & graph.ancestry(other)
        best = [c for c in shared if not any(c != d and c in graph.ancestry(d) for d in shared)]
        return best[0] if best else None

    def line(self, repo: str, commit: str) -> list[str]:
        """`commit` and its first parents, newest first."""
        found = [commit]
        while parents := self.repos[repo].commits[found[-1]].parents:
            found.append(parents[0])
        return found

    def first_parent_times(self, repo: str, commit: str, count: int) -> list[int]:
        return [self.repos[repo].commits[one].at for one in reversed(self.line(repo, commit)[:count])]

    def back(self, repo: str, commit: str, count: int) -> str | None:
        line = self.line(repo, commit)
        return line[count] if count < len(line) else None

    def unpicked(self, repo: str, upstream: str, head: str) -> bool:
        graph = self.repos[repo]
        mine, theirs = graph.ancestry(graph.resolve(head)), graph.ancestry(graph.resolve(upstream))
        picked = {graph.commits[one].patch for one in theirs - mine}
        return any(graph.commits[one].patch not in picked for one in mine - theirs)

    def origin_url(self, repo: str) -> str | None:
        return self.repos[repo].url

    def checked_out(self, repo: str) -> str:
        return self.repos[repo].out

    def made(self, repo: str, tip: str, excluded: list[str]) -> list[str]:
        """Each commit's subject is its name."""
        graph = self.repos[repo]
        held = set().union(*(graph.ancestry(graph.resolve(one)) for one in excluded))
        return [f"{one} {one}" for one in reversed(graph.commits) if one in graph.ancestry(graph.resolve(tip)) - held]


class GitHub:
    """`landing.GitHub` answering `pr view` from `answers`, by `owner/repo#number`, and fetching
    origin's branches off each repo's `Graph`; every question is kept in `asked`."""

    def __init__(self, history: History, **answers: dict) -> None:
        self.history, self.answers, self.asked = history, answers, []

    def pull_request(self, repo: str, number: str) -> dict | None:
        self.asked.append(f"{repo}#{number}")
        return self.answers.get(f"{repo}#{number}")

    def fetch(self, repo: str, branch: str) -> bool:
        self.asked.append(f"fetch {repo} {branch}")
        graph = self.history.repos[repo]
        if branch not in graph.origin:
            return False
        graph.refs[f"origin/{branch}"] = graph.origin[branch]
        return True


# Hours apart, and days before any merge, as a pull request's commits are.
AUTHORED = ("2026-10-01T09:00:00Z", "2026-10-01T11:30:00Z")
AT = (1790845200, 1790854200)


def ticket(slug: str, gh: str = "helferline/Backend#7", diff: list[str] | None = None, parent: str | None = None) -> dict:
    """A ticket as `tracker data` prints the fields landing reads."""
    return {"slug": slug, "parent": parent, "gh": [one for one in gh.split(", ") if one], "diff": diff or []}


def backend(url: str = "git@github.com:helferline/Backend.git") -> Graph:
    """`Backend` as test_dispatch.py's `on_github` builds it: `development` at `fork`, and
    `ticket/warm-preset` two commits on it, w1 and w2, authored at AUTHORED and pushed for #7; at
    origin, `development` has moved on to `theirs`, somebody else's change."""
    graph = Graph(url=url)
    graph.commit("fork")
    graph.commit("w1", "fork", at=AT[0])
    graph.commit("w2", "w1", at=AT[1])
    graph.commit("theirs", "fork", at=AT[1] + 86400)
    graph.refs.update({"development": "fork", "origin/development": "fork", "ticket/warm-preset": "w2"})
    graph.origin["development"] = "theirs"
    return graph


def merged(graph: Graph, how: str, branch: str = "ticket/warm-preset") -> tuple[str, dict]:
    """`branch`'s commits since `fork` merged onto origin's `development` as `how`: what GitHub
    answers for it, and the new tip there."""
    mine = graph.ancestry(graph.refs[branch]) - graph.ancestry("fork")
    picked = [one for one in graph.commits if one in mine]  # as `git log --reverse development..<branch>` lists them
    later = AT[1] + 2 * 86400
    if how == "squash":
        tip = graph.commit("squash", "theirs", at=later, patch="+".join(graph.commits[one].patch for one in picked))
    elif how == "rebase":
        tip = "theirs"
        for one in picked:
            tip = graph.commit(f"{one}'", tip, at=graph.commits[one].at, patch=graph.commits[one].patch)
    else:
        tip = graph.commit("merge", "theirs", graph.refs[branch], at=later)
    graph.origin["development"] = tip
    return tip, {"state": "MERGED", "baseRefName": "development", "mergeCommit": {"oid": tip},
                 "commits": [{"oid": one, "authoredDate": AUTHORED[i % 2]} for i, one in enumerate(picked)]}


OPEN = {"state": "OPEN", "baseRefName": "development", "mergeCommit": None, "commits": []}


def landed(tickets: list[dict], history: History, github: GitHub, slug: str = "warm-preset",
           unmerged: tuple[str, ...] = ("Backend",)) -> tuple[landing.Landed, list[str]]:
    said: list[str] = []
    found = landing.on_github(slug, tickets, list(history.repos), unmerged, history, github, said.append)
    return found, said


def test_a_squashed_pull_requests_commit_is_the_tickets_range_there_and_its_branch_goes() -> None:
    """The squash is one commit on `development`, and the ticket's two commits on no branch there:
    what landed is `theirs..squash`, which no branch could give it, and the branch the pull request
    carried is deleted."""
    graph = backend()
    _, said = merged(graph, "squash")
    graph.refs["warm-preset"] = "fork"  # a branch of the team's, named as a parent ticket's would be
    history = History(Backend=graph)
    found, told = landed([ticket("warm-preset")], history, GitHub(history, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["Backend@theirs..squash"]}, [("Backend", "ticket/warm-preset")])
    assert told == ["helferline/Backend#7 landed in Backend as a squash merge, theirs..squash"]


def test_every_range_a_squashed_repo_recorded_gives_way_to_the_one_that_landed() -> None:
    """Two rounds in Backend, each recorded, and the branch deleted by hand since: the squash stands
    where the first of them stood, once, and there is no branch left to delete."""
    graph = backend()
    _, said = merged(graph, "squash")
    del graph.refs["ticket/warm-preset"]
    history = History(Backend=graph)
    found, _ = landed([ticket("warm-preset", diff=["code@a..b", "Backend@fork..w1", "Backend@w1..w2"])], history,
                      GitHub(history, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["code@a..b", "Backend@theirs..squash"]})


def test_a_rebase_merges_commits_replace_the_range_the_ticket_recorded_there() -> None:
    """A rebase merge puts the ticket's two commits on `development` as new commits: the range the
    ticket recorded in Backend is replaced where it stood by the two rebased ones, and the code
    repo's range beside it stays."""
    graph = backend()
    _, said = merged(graph, "rebase")
    history = History(Backend=graph)
    found, told = landed([ticket("warm-preset", diff=["Backend@fork..w2", "code@a..b"])], history,
                         GitHub(history, **{"helferline/Backend#7": said}))
    assert found.diffs == {"warm-preset": ["Backend@theirs..w2'", "code@a..b"]}
    assert found.drops == [("Backend", "ticket/warm-preset")] and not found.failed
    assert told == ["helferline/Backend#7 landed in Backend as a rebase merge of 2 commits, theirs..w2'"]


def test_a_pull_request_merged_with_a_merge_commit_is_left_to_the_branchs_own_range() -> None:
    """A merge commit brings the ticket's own commits in as they were: nothing is rewritten or
    deleted, and origin's `development`, which now holds the branch, is fetched for the tracker to
    read the branch's range off."""
    graph = backend()
    _, said = merged(graph, "merge")
    history = History(Backend=graph)
    github = GitHub(history, **{"helferline/Backend#7": said})
    found, told = landed([ticket("warm-preset")], history, github)
    assert found == landing.Landed()
    assert told == ["helferline/Backend#7 merged with a merge commit, which brought its commits in as they were"]
    assert "fetch Backend development" in github.asked and graph.refs["origin/development"] == "merge"


def test_a_pull_request_from_a_branch_of_the_teams_own_with_copies_of_the_commits_lands_as_it_merged() -> None:
    """A team that opens its pull requests from `feature/<slug>`, cut afresh with the ticket's
    commits picked onto it: the merge commit brought those copies in, so what landed is the copy's
    range, and the ticket branch goes, since GitHub holds each of its patches."""
    graph = backend()
    graph.commit("copy1", "fork", patch="w1")
    graph.commit("copy2", "copy1", patch="w2")
    graph.refs["feature/warm-preset"] = "copy2"
    _, said = merged(graph, "merge", branch="feature/warm-preset")
    history = History(Backend=graph)
    found, told = landed([ticket("warm-preset")], history, GitHub(history, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["Backend@fork..copy2"]}, [("Backend", "ticket/warm-preset")])
    assert "merged a branch other than warm-preset's with a merge commit" in told[0]


def test_a_ticket_branch_holding_commits_its_pull_request_did_not_carry_stays() -> None:
    """A commit made on the ticket branch after its pull request merged never reached GitHub: the
    range is still the squash's, the branch stays, and the landing fails, since done waits."""
    graph = backend()
    _, said = merged(graph, "squash")
    graph.commit("w3", "w2")
    graph.refs["ticket/warm-preset"] = "w3"
    history = History(Backend=graph)
    found, told = landed([ticket("warm-preset")], history, GitHub(history, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["Backend@theirs..squash"]}, [], failed=True)
    assert told[-1] == "ticket/warm-preset in Backend holds commits its pull request did not carry, so it stays, and done waits for them"


def test_a_pull_request_not_merged_and_one_in_no_listed_repo_change_nothing_and_say_why() -> None:
    """An open pull request is every review before the team merges: Backend's record and branch
    stay. A reference to a repo the project does not list is said and asks GitHub nothing."""
    history = History(Backend=backend())
    github = GitHub(history, **{"helferline/Backend#7": OPEN})
    found, told = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Helix#3")], history, github)
    assert found == landing.Landed()
    assert told == ["helferline/Backend#7 is open and not merged, so Backend's ranges stay as recorded",
                    "helferline/Helix#3 is in no repo `tracker repos` lists, none having helferline/Helix as its origin, so nothing changes for it"]
    assert github.asked == ["helferline/Backend#7"]


def test_a_review_asks_github_nothing_once_every_listed_branch_has_merged() -> None:
    history = History(Backend=backend())
    github = GitHub(history)
    found, _ = landed([ticket("warm-preset")], history, github, unmerged=())
    assert found == landing.Landed() and github.asked == []


@pytest.mark.parametrize("url", ["git@github.com:helferline/Backend.git", "https://github.com/Helferline/backend",
                                 "ssh://git@github.com/helferline/Backend.git/", "ssh://git@ssh.github.com:443/helferline/Backend.git"])
def test_a_pull_request_is_read_in_the_repo_whose_origin_github_names_in_any_form(url: str) -> None:
    """GitHub's three forms of a repo's URL, and an owner or a repo spelled in another case than
    `gh:` spells it, all name helferline/Backend."""
    graph = backend(url)
    _, said = merged(graph, "squash")
    history = History(Backend=graph)
    found, _ = landed([ticket("warm-preset")], history, GitHub(history, **{"helferline/Backend#7": said}))
    assert found.diffs == {"warm-preset": ["Backend@theirs..squash"]}


def test_a_merge_origin_does_not_hold_and_a_pull_request_github_does_not_answer_change_nothing() -> None:
    """#7 is reported merged as a commit `development` at origin does not hold, and GitHub answers
    nothing for #8: Backend's record and branch stay, each is said, and the landing fails."""
    graph = backend()
    graph.commit("nowhere", "fork")
    history = History(Backend=graph)
    github = GitHub(history, **{"helferline/Backend#7": {**OPEN, "state": "MERGED", "mergeCommit": {"oid": "nowhere"}}})
    found, told = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Backend#8")], history, github)
    assert found == landing.Landed(failed=True)
    assert told == ["helferline/Backend#7's merge nowhere is not on development as origin has it in Backend, so Backend's ranges stay as recorded",
                    "GitHub did not answer for helferline/Backend#8, so Backend's ranges stay as recorded"]


def test_a_repo_one_pull_request_still_holds_keeps_its_record_and_branch_whatever_another_landed_as() -> None:
    """#7 squashed and #8 still open, both in Backend: what landed there is not whole yet, so
    neither the record nor the branch changes until #8 merges."""
    graph = backend()
    _, seven = merged(graph, "squash")
    history = History(Backend=graph)
    found, _ = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Backend#8")], history,
                      GitHub(history, **{"helferline/Backend#7": seven, "helferline/Backend#8": OPEN}))
    assert found == landing.Landed()


def test_a_merge_commits_range_stands_beside_a_squash_in_the_same_repo() -> None:
    """Two pull requests in Backend: #7 squashed, #8 merged with a merge commit of somebody else's
    branch. Backend's record becomes both: the squash, and the commits #8's merge brought in."""
    graph = backend()
    squash, seven = merged(graph, "squash")
    graph.commit("other", squash)
    graph.commit("merge8", squash, "other")
    graph.origin["development"] = "merge8"
    eight = {"state": "MERGED", "baseRefName": "development", "mergeCommit": {"oid": "merge8"},
             "commits": [{"oid": "other", "authoredDate": AUTHORED[0]}]}
    history = History(Backend=graph)
    found, _ = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Backend#8")], history,
                      GitHub(history, **{"helferline/Backend#7": seven, "helferline/Backend#8": eight}))
    assert found.diffs == {"warm-preset": ["Backend@theirs..squash", "Backend@squash..other"]}


def test_a_parents_squashed_pull_request_lands_it_and_the_tickets_under_it() -> None:
    """lamp-ui is warm-preset's parent. warm-preset's Backend branch merged into lamp-ui's there,
    and lamp-ui's own branch, named by its slug as dispatch cuts a parent's, went to GitHub as #9
    and was squashed: both tickets record the squash, and both branches go. cool-preset, under it
    too, built nothing in Backend, so its record stays as it is."""
    graph = backend()
    graph.commit("into-ui", "fork", "w2")
    graph.refs["lamp-ui"] = "into-ui"
    _, said = merged(graph, "squash", branch="lamp-ui")
    history = History(Backend=graph)
    tickets = [ticket("lamp-ui", gh="helferline/Backend#9"),
               ticket("warm-preset", gh="", diff=["Backend@fork..w2"], parent="lamp-ui"),
               ticket("cool-preset", gh="", diff=["code@a..b"], parent="lamp-ui")]
    found, _ = landed(tickets, history, GitHub(history, **{"helferline/Backend#9": said}), slug="lamp-ui")
    assert found == landing.Landed({"lamp-ui": ["Backend@theirs..squash"], "warm-preset": ["Backend@theirs..squash"]},
                                   [("Backend", "lamp-ui"), ("Backend", "ticket/warm-preset")])


# The review page. The toy's code repo has one round, CUT..TIP, a commit on `main` off the trunk;
# a page's sources are pinned to short SHAs, as diffview pins them.

CUT, TIP, LATER, BESIDE, BEYOND = (digit * 7 + name for digit, name in zip("12345", ("cut", "tip", "later", "beside", "beyond")))
TOPS = {"code": "/p/lamp", "agent": "/p/lamp/agent"}


def lamp() -> History:
    """The code repo: TIP on CUT, LATER on TIP (the round grown), BESIDE on CUT, BEYOND on LATER."""
    graph = Graph()
    for name, parent in ((CUT, None), (TIP, CUT), (LATER, TIP), (BESIDE, CUT), (BEYOND, LATER)):
        graph.commit(name, *([parent] if parent else []))
    return History(code=graph)


def code(start: str, end: str, length: int = 7) -> str:
    return f"/p/lamp@{start[:length]}..{end[:length]}"


def rendered(sources: list[str] | None, end: str = TIP, shown: tuple[dict, ...] = ()) -> str:
    """What the review of the round CUT..`end` does with a page showing `sources`."""
    ticket = {"diff": [], "assumptions": [], "resolved": []}
    return landing.page_of("warm-preset", ticket, [f"code@{CUT}..{end}"], list(shown), sources, TOPS, [], lamp())["render"]


@pytest.mark.parametrize("sources, end, says", [
    (None, TIP, "render"),  # no page there
    ([code(CUT, TIP)], TIP, "render"),  # the page an earlier review rendered
    ([code(CUT, TIP, 9)], TIP, "render"),  # pinned to SHAs of another length than diffview's
    ([code(CUT, TIP)], LATER, "render"),  # the round grown since, so nothing on the page is lost
    ([], TIP, "keep"),  # no diffview page at all: a note written by hand
    (["/elsewhere/Backend@1234567..89abcde"], TIP, "keep"),
    ([code(CUT, TIP).replace("/p/lamp", "/p/elsewhere")], TIP, "keep"),  # the review's range, in another repo
    ([code(CUT, TIP), "/elsewhere/Backend@1234567..89abcde"], TIP, "keep"),  # a session's, over the round and more
    ([code(CUT, BESIDE)], TIP, "keep"),  # an end off the ticket's branch
    ([code(CUT, BEYOND)], TIP, "keep"),  # an end past the tip, which a render would cut short
    ([code(TIP, LATER)], LATER, "keep"),  # another start
])
def test_a_page_is_rendered_over_only_where_the_review_shows_all_it_shows(sources: list[str] | None, end: str, says: str) -> None:
    """`tickets-land-in-listed-repos#P3`: a page at the ticket's path that shows a source this
    review does not render is a session's, rendered by hand, and stays; one over the review's own
    sources, or sources its ranges extend, is rendered over."""
    assert rendered(sources, end) == says


def test_a_review_over_what_landed_renders_over_the_page_it_rendered_before() -> None:
    """Once a pull request lands, the page shows what landed; the one before it showed the branch,
    which the review that read the landing hands on as `shown`, so that page is rendered over and a
    page neither shows stays."""
    before = ({"repo": "code", "spec": f"/p/lamp@{CUT}..{BESIDE}"},)
    assert rendered([code(CUT, BESIDE)], shown=before) == "render"
    assert rendered(["/elsewhere@1234567..89abcde"], shown=before) == "keep"


def test_a_round_with_no_code_gets_no_page_whatever_page_is_there() -> None:
    ticket = {"diff": ["agent@a..b"], "assumptions": [], "resolved": []}
    assert landing.page_of("warm-preset", ticket, ["agent@b..c"], [], [], TOPS, [], lamp())["render"] == "none"


def test_a_page_shows_the_recorded_ranges_then_the_rounds_it_does_not_record_yet() -> None:
    """Each range the ticket records, then each of the round's it does not yet, once; agent ranges
    are left out, and a range naming no repo, which predates the agent repo, is the code repo's."""
    tops = {**TOPS, "Backend": "/p/lamp/Backend"}
    ticket = {"diff": ["code@a..b", "Backend@c..d", "agent@e..f", "0a..0b"]}
    specs = landing.page_specs("warm-preset", ticket, ["Backend@c..d", "Backend@d..g", "agent@f..h"], tops)
    assert specs == [{"repo": "code", "spec": "/p/lamp@a..b"}, {"repo": "Backend", "spec": "/p/lamp/Backend@c..d"},
                     {"repo": "code", "spec": "/p/lamp@0a..0b"}, {"repo": "Backend", "spec": "/p/lamp/Backend@d..g"}]
    with pytest.raises(landing.Refused, match="warm-preset's range Helix@a..b names no repo `tracker repos` lists"):
        landing.page_specs("warm-preset", {"diff": ["Helix@a..b"]}, [], tops)


def test_an_assumption_in_a_listed_repo_is_noted_on_its_file_in_that_repos_section() -> None:
    """`assumption-notes-reach-listed-repos`: a worker anchors from its worktree root, where nested
    `Backend` sits at its place and `jarvis` beside it as `../jarvis-<slug>`, and each note reaches
    the page under the path its repo's own tree has, naming its repo as its source. A note in a
    listed repo with no section on the page stays on the ticket, as an agent one does. A file of
    `Vendor`, nested in Backend, is Vendor's. The round's `Addressed:` ids are the page's resolved."""
    tops = {**TOPS, "Backend": "/p/lamp/Backend", "Helix": "/p/lamp/Helix", "jarvis": "/p/jarvis",
            "Vendor": "/p/lamp/Backend/vendor"}
    anchored = [("warm.txt", 1), ("Backend/warm.py", 1), ("../jarvis-warm-preset/warm.rs", 1), ("Backend/shared.txt", 1),
                ("agent/show/warm-preset/report.md", 1), ("Backend/README", None), ("../jarvis-warm-preset/README", 1),
                ("Helix/README", 1), ("Backend/vendor/warm.c", 1)]
    ticket = {"assumptions": [{"id": i, "path": path, "line": line, "text": f"A{i}"} for i, (path, line) in enumerate(anchored, 1)],
              "resolved": ["C1", "C4"]}
    specs = [{"repo": repo, "spec": f"{tops[repo]}@a..b"} for repo in ("code", "Backend", "jarvis", "Vendor")]
    said = landing.notes_of("warm-preset", ticket, specs, tops, ["Backend", "Helix", "jarvis", "Vendor"])
    assert [(one["id"], one["path"], one.get("line", "no line"), one["source"]) for one in said["notes"]] == [
        (1, "warm.txt", 1, "/p/lamp"), (2, "warm.py", 1, "/p/lamp/Backend"), (3, "warm.rs", 1, "/p/jarvis"),
        (4, "shared.txt", 1, "/p/lamp/Backend"), (6, "README", "no line", "/p/lamp/Backend"), (7, "README", 1, "/p/jarvis"),
        (9, "warm.c", 1, "/p/lamp/Backend/vendor")]
    assert said["resolved"] == ["C1", "C4"]


# What an accept merges. The toy's code repo has `main` out, and the ticket's branch on it; Backend has
# `development` out.


def accepting(**refs: str) -> History:
    """The code repo and Backend, each with `ticket/warm-preset` one commit on its trunk unless
    `refs` moves a branch: `<repo>_<branch>` names the commit it points at."""
    repos = {}
    for name, trunk in (("code", "main"), ("Backend", "development")):
        graph = Graph(out=trunk)
        graph.commit("fork")
        graph.commit("built", "fork")
        graph.commit("merged", "fork", "built")
        graph.refs.update({trunk: "fork", "ticket/warm-preset": "built"})
        for key, at in refs.items():
            repo, _, branch = key.partition("_")
            if repo == name:
                graph.refs[branch] = at
        repos[name] = graph
    return History(**repos)


ONTO = {"code": ["main"], "agent": ["main"], "Backend": ["development", "origin/development"]}


def accept(history: History, status: str = "review", repos: tuple[str, ...] = ("Backend",), gh: str = "") -> list[dict]:
    ticket = {"status": status, "repos": list(repos), "gh": [one for one in gh.split(", ") if one]}
    return landing.merges_of("warm-preset", ticket, ["Backend"], ONTO, history)


def test_an_accept_merges_each_unmerged_ticket_branch_into_the_branch_out() -> None:
    assert accept(accepting()) == [{"repo": "code", "out": "main"}, {"repo": "Backend", "out": "development"}]


def test_an_accept_leaves_to_github_a_listed_repo_whose_work_is_a_pull_request() -> None:
    history = accepting()
    history.repos["Backend"].url = "git@github.com:Helferline/backend.git"
    assert accept(history, gh="helferline/Backend#7") == [{"repo": "code", "out": "main"}]
    assert accept(history, gh="helferline/Helix#7") == [{"repo": "code", "out": "main"}, {"repo": "Backend", "out": "development"}]


def test_an_accept_merges_nothing_already_merged_into_a_branch_it_merges_into() -> None:
    """Into the trunk here, and in Backend into origin's, where a pull request merges."""
    assert accept(accepting(code_main="merged", **{"Backend_origin/development": "merged"})) == []


def test_an_accept_merges_nothing_a_parents_accept_merged_into_the_branch_out() -> None:
    history = accepting(**{"code_lamp-ui": "merged"})
    history.repos["code"].out = "lamp-ui"
    assert accept(history, repos=()) == []


def test_a_merge_with_nothing_left_to_merge_asks_no_review_of_the_ticket() -> None:
    """`review --merge` on a round whose code merged already, or that has none, goes on to the
    landing, which says what the ticket's status allows."""
    assert accept(accepting(code_main="merged", Backend_development="merged"), status="claimed") == []


def test_an_accept_merges_nothing_in_a_repo_with_no_ticket_branch() -> None:
    history = accepting()
    del history.repos["Backend"].refs["ticket/warm-preset"]
    assert accept(history) == [{"repo": "code", "out": "main"}]


@pytest.mark.parametrize("status, repos, out, says", [
    ("claimed", ("Backend",), "development", "warm-preset is claimed, not in review, so nothing is merged"),
    ("review", ("Backend", "Helix"), "development", "warm-preset's repos: names Helix, which `tracker repos` does not list; nothing is merged"),
    ("review", ("Backend",), "elsewhere", "Backend has elsewhere out, not development origin/development, which ticket/warm-preset merges into; nothing is merged"),
])
def test_an_accept_that_cannot_merge_every_repo_merges_none(status: str, repos: tuple[str, ...], out: str, says: str) -> None:
    """The branch out counts as merged into only in the code and agent repos: in Backend, `elsewhere`
    holding the ticket's tip is no branch it merges into."""
    history = accepting(Backend_elsewhere="merged")
    history.repos["Backend"].out = out
    with pytest.raises(landing.Refused, match=re.escape(says)):
        accept(history, status, repos)


# A fetch of a ticket's branch from its host. The code repo's history: the worker's first round,
# `round`, fetched here last time; since, the worker rebased it as `rebased` on the host.


def fetching(here: str | None, also: tuple[str, ...] = ()) -> History:
    """The code repo with `ticket/warm-preset` at `here` (none where None); `also` are commits made
    here on `round`, one on the other."""
    graph = Graph()
    graph.commit("fork")
    graph.commit("round", "fork")
    graph.commit("rebased", "fork")
    graph.commit("more", "round")  # the worker's next commit, on the host
    parent = "round"
    for one in also:
        parent = graph.commit(one, parent)
    if here:
        graph.refs["ticket/warm-preset"] = here
    return History(code=graph)


def fetched(history: History, to: str, last: str | None = "round") -> dict:
    return landing.fetch_of("ticket/warm-preset", {"code": {"fetched": to, "last": last}}, history)


@pytest.mark.parametrize("here, to, moves", [
    (None, "round", {"code": {"to": "round", "had": None}}),  # the first fetch here
    ("round", "rebased", {"code": {"to": "rebased", "had": "round"}}),  # the worker's rebase comes through
    ("round", "more", {"code": {"to": "more", "had": "round"}}),
    ("round", "round", {}),  # nothing new on the host
])
def test_a_fetch_moves_the_branch_here_to_the_hosts_tip_wherever_nothing_was_committed_here(
        here: str | None, to: str, moves: dict) -> None:
    assert fetched(fetching(here), to) == {"moves": moves, "ahead": [], "lost": {}}


def test_a_branch_here_the_hosts_tip_is_behind_stays_and_is_said() -> None:
    assert fetched(fetching("mine", also=("mine",)), "round") == {"moves": {}, "ahead": ["code"], "lost": {}}


def test_a_fetch_that_would_drop_a_commit_made_here_names_it_and_moves_no_branch_anywhere() -> None:
    """The retro's A28: the worker rebased, and a commit was made here since the last fetch. The
    fetch names that commit and none of the host's own it rebased away, and the agent repo, which
    would move cleanly, does not move either."""
    history = fetching("theirs", also=("mine", "theirs"))
    history.repos["agent"] = fetching("round").repos["code"]
    said = landing.fetch_of("ticket/warm-preset", {"code": {"fetched": "rebased", "last": "round"},
                                                   "agent": {"fetched": "rebased", "last": "round"}}, history)
    assert said == {"moves": {}, "ahead": [], "lost": {"code": ["theirs theirs", "mine mine"]}}


def test_on_a_first_fetch_every_commit_here_the_host_lacks_is_one_made_here() -> None:
    assert fetched(fetching("mine", also=("mine",)), "rebased", last=None)["lost"] == {"code": ["mine mine", "round round"]}


# The command line, whose wiring into `dispatch` test_dispatch.py runs.


def test_the_help_states_every_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    assert landing.main(["--help"]) == 0
    said = capsys.readouterr().out
    assert all(f"landing.py {one} <slug>" in said for one in ("github", "accept", "specs", "page"))
    assert landing.main(["merge", "warm-preset"]) == 2


def test_a_refused_decision_is_said_and_exits_1(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    world = {"tickets": [{"slug": "warm-preset", "status": "review", "repos": ["Helix"], "gh": []}],
             "repos": {}, "code": "/p/lamp", "agent": "/p/lamp/agent", "onto": {}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(world)))
    assert landing.main(["accept", "warm-preset"]) == 1
    assert capsys.readouterr().err == "dispatch: warm-preset's repos: names Helix, which `tracker repos` does not list; nothing is merged\n"


# The adapters to what dispatch asks outside itself, each refusing as its command does.


def failing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *commands: str) -> None:
    """`commands` on PATH, each failing partway, as a command cut off before its answer is whole."""
    for one in commands:
        (tmp_path / one).write_text("#!/bin/sh\necho '{\"state\":'\necho 'cut off' >&2\nexit 1\n")
        (tmp_path / one).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")


def test_github_that_does_not_answer_and_origin_that_gives_nothing_are_answers_not_crashes(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    failing(tmp_path, monkeypatch, "gh", "git")
    github = landing.Gh(landing.Git({"Backend": str(tmp_path)}))
    assert github.pull_request("helferline/Backend", "7") is None
    assert github.fetch("Backend", "development") is False


def test_a_page_diffview_cannot_read_shows_no_sources_and_no_page_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    failing(tmp_path, monkeypatch, "diffview")
    (tmp_path / "page.html").write_text("a note\n")
    assert landing.sources_of(str(tmp_path / "page.html")) == []
    assert landing.sources_of(str(tmp_path / "gone.html")) is None


def test_a_fetch_is_decided_over_the_repos_git_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    git(tmp_path, "init", "-q", "-b", "main", str(tmp_path / "lamp"))
    git(tmp_path / "lamp", "commit", "-q", "--allow-empty", "-m", "the round, on the host")
    tip = git(tmp_path / "lamp", "rev-parse", "HEAD").strip()
    world = {"repos": {}, "code": str(tmp_path / "lamp"), "agent": str(tmp_path / "agent"),
             "fetching": {"code": {"fetched": tip, "last": None}}}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(world)))
    assert landing.main(["fetch", "ticket/warm-preset"]) == 0
    assert json.loads(capsys.readouterr().out) == {"moves": {"code": {"to": tip, "had": None}}, "ahead": [], "lost": {}}


# `Graph` held to git: the same history built in a real repo, and each read asked of both.


def git(at: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(at), "-c", "user.email=toy@toy", "-c", "user.name=toy",
                           "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                          capture_output=True, text=True, env={"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                                                                "PATH": "/run/current-system/sw/bin:/usr/bin:/bin"})
    assert done.returncode == 0, f"git {' '.join(args)}: {done.stderr}"
    return done.stdout


def built(at: Path, graph: Graph) -> dict[str, str]:
    """`graph`'s commits and branches made in a repo at `at`, each part of a commit's patch a file
    of that name, so a copy carries the patch its original does: the SHA of each commit by its name.
    Every graph here names a commit after its parents."""
    git(at.parent, "init", "-q", "-b", "scratch", str(at))
    sha: dict[str, str] = {}
    for name, one in graph.commits.items():
        if one.parents:
            git(at, "checkout", "-q", "--detach", sha[one.parents[0]])
        for other in one.parents[1:]:
            git(at, "merge", "-q", "--no-commit", "--no-ff", sha[other])
        for part in one.patch.split("+"):
            (at / part).write_text(f"{part}\n")
        git(at, "add", "-A")
        git(at, "commit", "-q", "-m", name, f"--date=@{one.at} +0000")
        sha[name] = git(at, "rev-parse", "HEAD").strip()
    for ref, name in graph.refs.items():
        git(at, "update-ref", f"refs/remotes/{ref}" if ref.startswith("origin/") else f"refs/heads/{ref}", sha[name])
    return sha


def test_the_stand_in_history_answers_every_read_as_git_does(tmp_path: Path) -> None:
    graph = backend()
    merged(graph, "squash")
    graph.commit("merge8", "squash", "w2")
    graph.commit("w3", "w2")
    graph.refs["origin/development"] = "merge8"
    sha = built(tmp_path / "Backend", graph)
    git(tmp_path / "Backend", "checkout", "-q", "development")
    git(tmp_path / "Backend", "remote", "add", "origin", graph.url)
    graph.out = "development"
    name = {one: two for two, one in sha.items()}
    real, stand_in = landing.Git({"Backend": str(tmp_path / "Backend")}), History(Backend=graph)
    named = lambda found: None if found is None else name[found]  # noqa: E731
    for one in ("fork", "squash", "merge8", "w2"):
        assert [name[p] for p in real.parents("Backend", sha[one])] == stand_in.parents("Backend", one)
        assert real.first_parent_times("Backend", sha[one], 2) == stand_in.first_parent_times("Backend", one, 2)
        for count in (1, 3):
            assert named(real.back("Backend", sha[one], count)) == stand_in.back("Backend", one, count)
        for other in ("fork", "w2", "squash", "merge8", "w3"):
            assert real.is_ancestor("Backend", sha[one], sha[other]) == stand_in.is_ancestor("Backend", one, other)
            assert named(real.merge_base("Backend", sha[one], sha[other])) == stand_in.merge_base("Backend", one, other)
    assert real.checked_out("Backend") == stand_in.checked_out("Backend")
    for tip, excluded in (("w3", ["squash"]), ("w3", ["theirs", "w1"]), ("w2", ["w2"])):
        assert [name[real.tip("Backend", line.split()[0])] for line in real.made("Backend", sha[tip], [sha[one] for one in excluded])] == \
            [line.split()[0] for line in stand_in.made("Backend", tip, excluded)], (tip, excluded)
    assert real.origin_url("Backend") == stand_in.origin_url("Backend")
    assert named(real.tip("Backend", sha["squash"][:7])) == stand_in.tip("Backend", "squa") == "squash"
    for ref in ("refs/heads/ticket/warm-preset", "origin/development", "refs/heads/gone", "HEAD"):
        assert named(real.tip("Backend", ref)) == stand_in.tip("Backend", ref)
    for upstream, head in (("squash", "w2"), ("squash", "w3"), ("merge8", "w2"), ("w2", "w1"), ("theirs", "w2")):
        assert real.unpicked("Backend", sha[upstream], sha[head]) == stand_in.unpicked("Backend", upstream, head), (upstream, head)
