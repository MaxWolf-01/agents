"""Checks for what `landing.py` decides a round landed as and its review page shows. Run: pytest
test_landing.py

One seam: the module's functions, over the tickets as `tracker data` prints them and a repo in
memory, `Graph`, whose commits a check names; test_history.py holds that repo to git's answers.
That the script runs these decisions, writes what they decide and says what they say is
test_dispatch.py's, through the script. The oracle for a pull request is the history a check builds
as GitHub would leave it: a squash, a rebase or a merge commit on `development` at origin, after a
change of somebody else's; for a page, the page diffview renders, its sources pinned to short SHAs,
and the one a session renders by hand beside it.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import dispatch
import landing
from history import InMemory, ancestry


@dataclass(eq=False)
class Graph(InMemory):
    """One listed repo: its commits by name, and origin's branches as a fetch would bring them."""

    origin: dict[str, str] = field(default_factory=dict)

    def named(self, name: str, *parents: str, at: int = 0, files: Mapping[str, str] | None = None, authored: int | None = None) -> str:
        """A commit whose SHA and subject are its name, changing a file of that name unless `files` says which."""
        return self.commit(name, *parents, at=at, authored=authored, files=files or {name: name}, id=name)

    def changes(self, name: str) -> dict[str, str]:
        return {path: text for path, _, text in self.patch(name)}


class GitHub:
    """`landing.GitHub` answering `pr view` from `answers`, by `owner/repo#number`, and fetching
    origin's branches off each repo's `Graph`; every question is kept in `asked`."""

    def __init__(self, histories: dict[str, Graph], **answers: dict) -> None:
        self.histories, self.answers, self.asked = histories, answers, []

    def pull_request(self, repo: str, number: str) -> dict | None:
        self.asked.append(f"{repo}#{number}")
        return self.answers.get(f"{repo}#{number}")

    def fetch(self, repo: str, branch: str) -> bool:
        self.asked.append(f"fetch {repo} {branch}")
        graph = self.histories[repo]
        if branch not in graph.origin:
            return False
        graph.tips[f"refs/remotes/origin/{branch}"] = graph.origin[branch]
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
    graph.named("fork")
    graph.named("w1", "fork", at=AT[0])
    graph.named("w2", "w1", at=AT[1])
    graph.named("theirs", "fork", at=AT[1] + 86400)
    graph.tips.update({"refs/heads/development": "fork", "refs/remotes/origin/development": "fork", "refs/heads/ticket/warm-preset": "w2"})
    graph.origin["development"] = "theirs"
    return graph


def merged(graph: Graph, how: str, branch: str = "ticket/warm-preset") -> tuple[str, dict]:
    """`branch`'s commits since `fork` merged onto origin's `development` as `how`: what GitHub
    answers for it, and the new tip there."""
    tip = graph.tips[f"refs/heads/{branch}"]
    mine = ancestry(graph, tip) - ancestry(graph, "fork")
    picked = [one for one in graph.graph if one in mine]  # as `git log --reverse development..<branch>` lists them
    later = AT[1] + 2 * 86400
    if how == "squash":
        landed = graph.named("squash", "theirs", at=later, files={path: text for one in picked for path, text in graph.changes(one).items()})
    elif how == "rebase":
        landed = "theirs"
        for one in picked:
            landed = graph.named(f"{one}'", landed, at=later, authored=graph.said[one].authored, files=graph.changes(one))
    else:
        landed = graph.named("merge", "theirs", tip, at=later)
    graph.origin["development"] = landed
    return landed, {"state": "MERGED", "baseRefName": "development", "mergeCommit": {"oid": landed},
                 "commits": [{"oid": one, "authoredDate": AUTHORED[i % 2]} for i, one in enumerate(picked)]}


OPEN = {"state": "OPEN", "baseRefName": "development", "mergeCommit": None, "commits": []}


def landed(tickets: list[dict], histories: dict[str, Graph], github: GitHub, slug: str = "warm-preset",
           unmerged: tuple[str, ...] = ("Backend",)) -> tuple[landing.Landed, list[str]]:
    said: list[str] = []
    found = landing.on_github(slug, tickets, list(histories), unmerged, histories, github, said.append)
    return found, said


def test_a_squashed_pull_requests_commit_is_the_tickets_range_there_and_its_branch_goes() -> None:
    """The squash is one commit on `development`, and the ticket's two commits on no branch there:
    what landed is `theirs..squash`, which no branch could give it, and the branch the pull request
    carried is deleted."""
    graph = backend()
    _, said = merged(graph, "squash")
    graph.tips["refs/heads/warm-preset"] = "fork"  # a branch of the team's, named as a parent ticket's would be
    histories = {"Backend": graph}
    found, told = landed([ticket("warm-preset")], histories, GitHub(histories, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["Backend@theirs..squash"]}, [("Backend", "ticket/warm-preset")])
    assert told == ["helferline/Backend#7 landed in Backend as a squash merge, theirs..squash"]


def test_every_range_a_squashed_repo_recorded_gives_way_to_the_one_that_landed() -> None:
    """Two rounds in Backend, each recorded, and the branch deleted by hand since: the squash stands
    where the first of them stood, once, and there is no branch left to delete."""
    graph = backend()
    _, said = merged(graph, "squash")
    del graph.tips["refs/heads/ticket/warm-preset"]
    histories = {"Backend": graph}
    found, _ = landed([ticket("warm-preset", diff=["code@a..b", "Backend@fork..w1", "Backend@w1..w2"])], histories,
                      GitHub(histories, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["code@a..b", "Backend@theirs..squash"]})


def test_a_rebase_merges_commits_replace_the_range_the_ticket_recorded_there() -> None:
    """A rebase merge puts the ticket's two commits on `development` as new commits: the range the
    ticket recorded in Backend is replaced where it stood by the two rebased ones, and the code
    repo's range beside it stays."""
    graph = backend()
    _, said = merged(graph, "rebase")
    histories = {"Backend": graph}
    found, told = landed([ticket("warm-preset", diff=["Backend@fork..w2", "code@a..b"])], histories,
                         GitHub(histories, **{"helferline/Backend#7": said}))
    assert found.diffs == {"warm-preset": ["Backend@theirs..w2'", "code@a..b"]}
    assert found.drops == [("Backend", "ticket/warm-preset")] and not found.failed
    assert told == ["helferline/Backend#7 landed in Backend as a rebase merge of 2 commits, theirs..w2'"]


def test_a_pull_request_merged_with_a_merge_commit_is_left_to_the_branchs_own_range() -> None:
    """A merge commit brings the ticket's own commits in as they were: nothing is rewritten or
    deleted, and origin's `development`, which now holds the branch, is fetched for the tracker to
    read the branch's range off."""
    graph = backend()
    _, said = merged(graph, "merge")
    histories = {"Backend": graph}
    github = GitHub(histories, **{"helferline/Backend#7": said})
    found, told = landed([ticket("warm-preset")], histories, github)
    assert found == landing.Landed()
    assert told == ["helferline/Backend#7 merged with a merge commit, which brought its commits in as they were"]
    assert "fetch Backend development" in github.asked and graph.tips["refs/remotes/origin/development"] == "merge"


def test_a_pull_request_from_a_branch_of_the_teams_own_with_copies_of_the_commits_lands_as_it_merged() -> None:
    """A team that opens its pull requests from `feature/<slug>`, cut afresh with the ticket's
    commits picked onto it: the merge commit brought those copies in, so what landed is the copy's
    range, and the ticket branch goes, since GitHub holds each of its patches."""
    graph = backend()
    graph.named("copy1", "fork", files={"w1": "w1"})
    graph.named("copy2", "copy1", files={"w2": "w2"})
    graph.tips["refs/heads/feature/warm-preset"] = "copy2"
    _, said = merged(graph, "merge", branch="feature/warm-preset")
    histories = {"Backend": graph}
    found, told = landed([ticket("warm-preset")], histories, GitHub(histories, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["Backend@fork..copy2"]}, [("Backend", "ticket/warm-preset")])
    assert "merged a branch other than warm-preset's with a merge commit" in told[0]


def test_a_ticket_branch_holding_commits_its_pull_request_did_not_carry_stays() -> None:
    """A commit made on the ticket branch after its pull request merged never reached GitHub: the
    range is still the squash's, the branch stays, and the landing fails, since done waits."""
    graph = backend()
    _, said = merged(graph, "squash")
    graph.named("w3", "w2")
    graph.tips["refs/heads/ticket/warm-preset"] = "w3"
    histories = {"Backend": graph}
    found, told = landed([ticket("warm-preset")], histories, GitHub(histories, **{"helferline/Backend#7": said}))
    assert found == landing.Landed({"warm-preset": ["Backend@theirs..squash"]}, [], failed=True)
    assert told[-1] == "ticket/warm-preset in Backend holds commits its pull request did not carry, so it stays, and done waits for them"


def test_a_pull_request_not_merged_and_one_in_no_listed_repo_change_nothing_and_say_why() -> None:
    """An open pull request is every review before the team merges: Backend's record and branch
    stay. A reference to a repo the project does not list is said and asks GitHub nothing."""
    histories = {"Backend": backend()}
    github = GitHub(histories, **{"helferline/Backend#7": OPEN})
    found, told = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Helix#3")], histories, github)
    assert found == landing.Landed()
    assert told == ["helferline/Backend#7 is open and not merged, so Backend's ranges stay as recorded",
                    "helferline/Helix#3 is in no repo `tracker repos` lists, none having helferline/Helix as its origin, so nothing changes for it"]
    assert github.asked == ["helferline/Backend#7"]


def test_a_review_asks_github_nothing_once_every_listed_branch_has_merged() -> None:
    histories = {"Backend": backend()}
    github = GitHub(histories)
    found, _ = landed([ticket("warm-preset")], histories, github, unmerged=())
    assert found == landing.Landed() and github.asked == []


@pytest.mark.parametrize("url", ["git@github.com:helferline/Backend.git", "https://github.com/Helferline/backend",
                                 "ssh://git@github.com/helferline/Backend.git/", "ssh://git@ssh.github.com:443/helferline/Backend.git"])
def test_a_pull_request_is_read_in_the_repo_whose_origin_github_names_in_any_form(url: str) -> None:
    """GitHub's three forms of a repo's URL, and an owner or a repo spelled in another case than
    `gh:` spells it, all name helferline/Backend."""
    graph = backend(url)
    _, said = merged(graph, "squash")
    histories = {"Backend": graph}
    found, _ = landed([ticket("warm-preset")], histories, GitHub(histories, **{"helferline/Backend#7": said}))
    assert found.diffs == {"warm-preset": ["Backend@theirs..squash"]}


def test_a_merge_origin_does_not_hold_and_a_pull_request_github_does_not_answer_change_nothing() -> None:
    """#7 is reported merged as a commit `development` at origin does not hold, and GitHub answers
    nothing for #8: Backend's record and branch stay, each is said, and the landing fails."""
    graph = backend()
    graph.named("nowhere", "fork")
    histories = {"Backend": graph}
    github = GitHub(histories, **{"helferline/Backend#7": {**OPEN, "state": "MERGED", "mergeCommit": {"oid": "nowhere"}}})
    found, told = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Backend#8")], histories, github)
    assert found == landing.Landed(failed=True)
    assert told == ["helferline/Backend#7's merge nowhere is not on development as origin has it in Backend, so Backend's ranges stay as recorded",
                    "GitHub did not answer for helferline/Backend#8, so Backend's ranges stay as recorded"]


def test_a_repo_one_pull_request_still_holds_keeps_its_record_and_branch_whatever_another_landed_as() -> None:
    """#7 squashed and #8 still open, both in Backend: what landed there is not whole yet, so
    neither the record nor the branch changes until #8 merges."""
    graph = backend()
    _, seven = merged(graph, "squash")
    histories = {"Backend": graph}
    found, _ = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Backend#8")], histories,
                      GitHub(histories, **{"helferline/Backend#7": seven, "helferline/Backend#8": OPEN}))
    assert found == landing.Landed()


def test_a_merge_commits_range_stands_beside_a_squash_in_the_same_repo() -> None:
    """Two pull requests in Backend: #7 squashed, #8 merged with a merge commit of somebody else's
    branch. Backend's record becomes both: the squash, and the commits #8's merge brought in."""
    graph = backend()
    squash, seven = merged(graph, "squash")
    graph.named("other", squash)
    graph.named("merge8", squash, "other")
    graph.origin["development"] = "merge8"
    eight = {"state": "MERGED", "baseRefName": "development", "mergeCommit": {"oid": "merge8"},
             "commits": [{"oid": "other", "authoredDate": AUTHORED[0]}]}
    histories = {"Backend": graph}
    found, _ = landed([ticket("warm-preset", gh="helferline/Backend#7, helferline/Backend#8")], histories,
                      GitHub(histories, **{"helferline/Backend#7": seven, "helferline/Backend#8": eight}))
    assert found.diffs == {"warm-preset": ["Backend@theirs..squash", "Backend@squash..other"]}


def test_a_parents_squashed_pull_request_lands_it_and_the_tickets_under_it() -> None:
    """lamp-ui is warm-preset's parent. warm-preset's Backend branch merged into lamp-ui's there,
    and lamp-ui's own branch, named by its slug as dispatch cuts a parent's, went to GitHub as #9
    and was squashed: both tickets record the squash, and both branches go. cool-preset, under it
    too, built nothing in Backend, so its record stays as it is."""
    graph = backend()
    graph.named("into-ui", "fork", "w2")
    graph.tips["refs/heads/lamp-ui"] = "into-ui"
    _, said = merged(graph, "squash", branch="lamp-ui")
    histories = {"Backend": graph}
    tickets = [ticket("lamp-ui", gh="helferline/Backend#9"),
               ticket("warm-preset", gh="", diff=["Backend@fork..w2"], parent="lamp-ui"),
               ticket("cool-preset", gh="", diff=["code@a..b"], parent="lamp-ui")]
    found, _ = landed(tickets, histories, GitHub(histories, **{"helferline/Backend#9": said}), slug="lamp-ui")
    assert found == landing.Landed({"lamp-ui": ["Backend@theirs..squash"], "warm-preset": ["Backend@theirs..squash"]},
                                   [("Backend", "lamp-ui"), ("Backend", "ticket/warm-preset")])


# The review page. The toy's code repo has one round, CUT..TIP, a commit on `main` off the trunk;
# a page's sources are pinned to short SHAs, as diffview pins them.

CUT, TIP, LATER, BESIDE, BEYOND = (digit * 7 + name for digit, name in zip("12345", ("cut", "tip", "later", "beside", "beyond")))
TOPS = {"code": "/p/lamp", "agent": "/p/lamp/agent"}


def lamp() -> dict[str, Graph]:
    """The code repo: TIP on CUT, LATER on TIP (the round grown), BESIDE on CUT, BEYOND on LATER."""
    graph = Graph()
    for name, parent in ((CUT, None), (TIP, CUT), (LATER, TIP), (BESIDE, CUT), (BEYOND, LATER)):
        graph.named(name, *([parent] if parent else []))
    return {"code": graph}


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


# What an accept merges: the ticket's branch in the code repo into `main`, and in Backend into `development`.


def accepting(**refs: str) -> dict[str, Graph]:
    """The code repo and Backend, each with `ticket/warm-preset` one commit on its trunk unless
    `refs` moves a branch: `<repo>_<branch>` names the commit it points at."""
    repos = {}
    for name, trunk in (("code", "main"), ("Backend", "development")):
        graph = Graph(head=trunk)
        graph.named("fork")
        graph.named("built", "fork")
        graph.named("merged", "fork", "built")
        graph.tips.update({f"refs/heads/{trunk}": "fork", "refs/heads/ticket/warm-preset": "built"})
        for key, at in refs.items():
            repo, _, branch = key.partition("_")
            if repo == name:
                graph.tips[f"refs/remotes/{branch}" if branch.startswith("origin/") else f"refs/heads/{branch}"] = at
        repos[name] = graph
    return repos


@dataclass(frozen=True)
class Base:
    onto: tuple[str, ...]
    into: str


BASES = {"code": Base(("main",), "main"), "Backend": Base(("development", "origin/development"), "development")}


def accept(histories: dict[str, Graph], status: str = "review", repos: tuple[str, ...] = ("Backend",), gh: str = "") -> list[str]:
    ticket = {"status": status, "repos": list(repos), "gh": [one for one in gh.split(", ") if one]}
    return landing.merges_of("warm-preset", ticket, ["Backend"], BASES, histories)


def test_an_accept_merges_each_unmerged_ticket_branch_whatever_a_listed_repo_has_out() -> None:
    histories = accepting(Backend_elsewhere="merged")
    histories["Backend"].head = "elsewhere"
    assert accept(histories) == ["code", "Backend"]


def test_an_accept_leaves_to_github_a_listed_repo_whose_work_is_a_pull_request() -> None:
    histories = accepting()
    histories["Backend"].url = "git@github.com:Helferline/backend.git"
    assert accept(histories, gh="helferline/Backend#7") == ["code"]
    assert accept(histories, gh="helferline/Helix#7") == ["code", "Backend"]


def test_an_accept_merges_nothing_already_merged_into_a_branch_it_merges_into() -> None:
    """Into the trunk here, and in Backend into origin's, where a pull request merges."""
    assert accept(accepting(code_main="merged", **{"Backend_origin/development": "merged"})) == []


def test_an_accept_merges_nothing_a_parents_accept_merged_into_the_branch_out() -> None:
    histories = accepting(**{"code_lamp-ui": "merged"})
    histories["code"].head = "lamp-ui"
    assert accept(histories, repos=()) == []


def test_a_merge_with_nothing_left_to_merge_asks_no_review_of_the_ticket() -> None:
    """`review --merge` on a round whose code merged already, or that has none, goes on to the
    landing, which says what the ticket's status allows."""
    assert accept(accepting(code_main="merged", Backend_development="merged"), status="claimed") == []


def test_an_accept_merges_nothing_in_a_repo_with_no_ticket_branch() -> None:
    histories = accepting()
    del histories["Backend"].tips["refs/heads/ticket/warm-preset"]
    assert accept(histories) == ["code"]


@pytest.mark.parametrize("status, repos, trunk, says", [
    ("claimed", ("Backend",), "refs/heads/development", "warm-preset is claimed, not in review, so nothing is merged"),
    ("review", ("Backend", "Helix"), "refs/heads/development", "warm-preset's repos: names Helix, which `tracker repos` does not list; nothing is merged"),
    ("review", ("Backend",), "refs/remotes/origin/development", "Backend has no branch development of its own, which ticket/warm-preset merges into, origin's being merged into on GitHub; nothing is merged"),
])
def test_an_accept_that_cannot_merge_every_repo_merges_none(status: str, repos: tuple[str, ...], trunk: str, says: str) -> None:
    histories = accepting()
    tips = histories["Backend"].tips
    tips[trunk] = tips.pop("refs/heads/development")
    with pytest.raises(landing.Refused, match=re.escape(says)):
        accept(histories, status, repos)


# A fetch of a ticket's branch from its host. The code repo's history: the worker's first round,
# `round`, fetched here last time; since, the worker rebased it as `rebased` on the host.


def fetching(here: str | None, also: tuple[str, ...] = ()) -> dict[str, Graph]:
    """The code repo with `ticket/warm-preset` at `here` (none where None); `also` are commits made
    here on `round`, one on the other."""
    graph = Graph()
    graph.named("fork")
    graph.named("round", "fork")
    graph.named("rebased", "fork")
    graph.named("more", "round")  # the worker's next commit, on the host
    parent = "round"
    for one in also:
        parent = graph.named(one, parent)
    if here:
        graph.tips["refs/heads/ticket/warm-preset"] = here
    return {"code": graph}


def fetched(histories: dict[str, Graph], to: str, last: str | None = "round") -> dict:
    return landing.fetch_of("ticket/warm-preset", {"code": {"fetched": to, "last": last}}, histories)


@pytest.mark.parametrize("here, to, moves", [
    (None, "round", {"code": {"to": "round", "had": None}}),  # no branch here yet
    ("round", "rebased", {"code": {"to": "rebased", "had": "round"}}),  # the worker's rebase comes through
    ("round", "more", {"code": {"to": "more", "had": "round"}}),
    ("round", "round", {}),  # nothing new on the host
])
def test_a_fetch_moves_the_branch_here_to_the_hosts_tip_wherever_nothing_was_committed_here(
        here: str | None, to: str, moves: dict) -> None:
    assert fetched(fetching(here), to) == {"moves": moves, "ahead": [], "lost": {}}


def test_a_branch_here_the_hosts_tip_is_behind_stays_and_is_said_while_another_repos_moves() -> None:
    histories = fetching("mine", also=("mine",))
    histories["agent"] = fetching("round")["code"]
    said = landing.fetch_of("ticket/warm-preset", {"code": {"fetched": "round", "last": "round"},
                                                   "agent": {"fetched": "more", "last": "round"}}, histories)
    assert said == {"moves": {"agent": {"to": "more", "had": "round"}}, "ahead": ["code"], "lost": {}}


def test_a_fetch_that_would_drop_a_commit_made_here_names_it_and_moves_no_branch_anywhere() -> None:
    """The retro's A28: the worker rebased, and a commit was made here since the last fetch. The
    fetch names that commit and none of the host's own it rebased away, and the agent repo, which
    would move cleanly, does not move either."""
    histories = fetching("theirs", also=("mine", "theirs"))
    histories["agent"] = fetching("round")["code"]
    said = landing.fetch_of("ticket/warm-preset", {"code": {"fetched": "rebased", "last": "round"},
                                                   "agent": {"fetched": "rebased", "last": "round"}}, histories)
    assert said == {"moves": {}, "ahead": [], "lost": {"code": ["theirs theirs", "mine mine"]}}


def test_on_a_first_fetch_every_commit_here_the_host_lacks_is_one_made_here() -> None:
    assert fetched(fetching("mine", also=("mine",)), "rebased", last=None)["lost"] == {"code": ["mine mine", "round round"]}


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
    github = landing.Gh({"Backend": str(tmp_path)})
    assert github.pull_request("helferline/Backend", "7") is None
    assert github.fetch("Backend", "development") is False


def test_a_page_diffview_cannot_read_shows_no_sources_and_no_page_is_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    failing(tmp_path, monkeypatch, "diffview")
    (tmp_path / "page.html").write_text("a note\n")
    assert landing.sources_of(str(tmp_path / "page.html")) == []
    assert landing.sources_of(str(tmp_path / "gone.html")) is None


def test_a_landing_goes_on_without_the_commands_mx_does_not_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`diffview` renders the page after the ticket is written, so one that is missing costs the page
    and never the retiring after it."""
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "page.html").write_text("a note\n")
    assert landing.sources_of(str(tmp_path / "page.html")) == []
    assert landing.Gh({"Backend": str(tmp_path)}).pull_request("helferline/Backend", "7") is None
    assert dispatch.run("diffview", "--serve", str(tmp_path)).returncode == 127
