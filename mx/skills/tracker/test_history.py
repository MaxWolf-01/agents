"""Checks for `history.py`: a repo in memory and the same one in git answer alike. Run: pytest
test_history.py

One seam: the module's interface. Each example is a history drawn as an `InMemory` repo and written
to disk by it, so both hold the same commits under the same SHAs. The oracle for a read is that the
two agree; for a question asked over the reads, git's own command for it.
"""

import functools
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from hypothesis import HealthCheck, example, given, settings, strategies as st

import history
from history import Git, InMemory, run_git

REFS = ("refs/heads/main", "refs/heads/ticket/lamp", "refs/remotes/origin/main", "refs/remotes/origin/HEAD",
        "refs/tags/main", "refs/tags/v1")
NAMED = (*REFS, "main", "ticket/lamp", "origin/main", "origin", "v1", "tags/v1", "HEAD", "gone", "ab", "--all")
SUBJECTS = ("built", "Merge branch 'ticket/lamp'", "a line\u2028its editor broke")


@pytest.fixture(autouse=True, scope="module")
def hermetic_git() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        yield


@functools.cache
def twins() -> tuple[int, int]:
    """The dates of two commits, alike but for them, whose SHAs share their first four digits."""
    repo, seen = InMemory(), {}
    for at in range(5000):
        if (first := seen.setdefault(repo.commit("twin", at=at)[:4], at)) != at:
            return first, at
    raise AssertionError("no two of 5000 SHAs share four digits")


@st.composite
def repos(draw: st.DrawFn) -> InMemory:
    """Merges, octopus ones among them, criss-crosses, unrelated roots, commits no ref reaches, copies
    of a patch, dates out of order, SHAs sharing a prefix; HEAD on a branch, on one with no commit, detached."""
    repo = InMemory(url=draw(st.sampled_from([None, "git@github.com:owner/lamp.git"])))
    shas = [repo.commit("twin", at=at) for at in (twins() if draw(st.booleans()) else ())]
    for _ in range(draw(st.integers(1, 7))):
        parents = draw(st.lists(st.sampled_from(shas), max_size=3, unique=True)) if shas else []
        files = draw(st.dictionaries(st.sampled_from(["lamp", "lamp.txt", "src/lamp", "src/deep/lamp"]), st.sampled_from(["warm\n", "cool\n"]), max_size=2))
        shas.append(repo.commit(draw(st.sampled_from(SUBJECTS)), *parents, files=files, at=draw(st.integers(0, 9)), authored=draw(st.integers(0, 9)),
                                tickets=draw(st.lists(st.sampled_from(["lamp", "one-flow"]), max_size=2))))
    repo.tips = draw(st.dictionaries(st.sampled_from(REFS), st.sampled_from(shas), max_size=5))
    repo.head = draw(st.sampled_from(["main", "ticket/lamp", shas[-1]]))
    return repo


def criss_cross() -> InMemory:
    """`main` and `ticket/lamp` each merge the same two commits, so both are best common ancestors."""
    repo = InMemory()
    root = repo.commit("built")
    one, other = (repo.commit("built", root, files={"lamp": f"{at}\n"}, at=at) for at in (1, 2))
    repo.tips = {"refs/heads/main": repo.commit("merge", one, other, at=3), "refs/heads/ticket/lamp": repo.commit("merge", other, one, at=4)}
    return repo


def shared_prefix() -> InMemory:
    repo = InMemory()
    for at in twins():
        repo.tips["refs/heads/main"] = repo.commit("twin", at=at)
    return repo


@functools.cache  # each example's repo stands still
def said(at: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(at), *args], capture_output=True, text=True)


def named_by_git(at: Path, names: list[str]) -> dict[str, str | None]:
    """The commit each name names, asked of git in one process."""
    asked = "".join(f"{name}^{{commit}}\n" for name in names)
    told = subprocess.run(["git", "-C", str(at), "cat-file", "--batch-check=%(objectname)"], input=asked, capture_output=True, text=True, check=True)
    return {name: None if " " in line else line for name, line in zip(names, told.stdout.splitlines(), strict=True)}


@given(repo=repos(), data=st.data())
@example(repo=criss_cross(), data=None)
@example(repo=shared_prefix(), data=None)
@settings(max_examples=25, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_a_repo_in_memory_answers_as_git_does(tmp_path_factory: pytest.TempPathFactory, repo: InMemory, data: st.DataObject | None) -> None:
    at = repo.write(tmp_path_factory.mktemp("drawn"))
    git = Git(at, functools.cache(run_git))  # nothing moves in it, so no question is put to it twice
    assert git.refs() == repo.refs()
    assert git.origin_url() == repo.origin_url()
    assert dict(git.commits(*repo.graph)) == repo.graph
    assert dict(git.messages(repo.graph)) == repo.said

    names = [*NAMED, *repo.graph, *(sha[:4] for sha in repo.graph), *(sha[:12].upper() for sha in repo.graph), "f" * 40]
    commit = named_by_git(at, names)
    assert {name: history.commit_of(repo, name) for name in names} == commit
    for name in data.draw(st.lists(st.sampled_from(names), min_size=3, max_size=3)) if data else names:
        assert history.commit_of(git, name) == commit[name], name
    of = lambda name: commit[name] or "gone"  # noqa: E731
    pairs = data.draw(st.lists(st.tuples(*[st.sampled_from(names)] * 3), min_size=1, max_size=2)) if data else [("main", "ticket/lamp", "HEAD")]
    for one, other, third in pairs:
        for asked in (git, repo):
            assert history.reached(asked, one, other) == (said(at, "merge-base", "--is-ancestor", of(one), of(other)).returncode == 0)
            assert asked.unpicked(one, other) == unpicked_by_git(at, of(one), of(other)), (one, other)
            assert history.first_parents(asked, one) == said(at, "rev-list", "--first-parent", of(one)).stdout.split()
            best = said(at, "merge-base", "--all", of(one), of(other), of(third)).stdout.split()
            base = history.merge_base(asked, one, other, third)
            newest = max((repo.graph[sha].committed for sha in best), default=None)
            assert base in best and repo.graph[base].committed == newest if best else base is None, (one, other, third)
            if "gone" not in (of(one), of(other)):
                assert history.beyond(asked, one, other) == said(at, "rev-list", of(one), f"^{of(other)}").stdout.split(), (one, other)
            assert history.beyond(asked, "gone", other) == []
        merged = said(at, "log", "--first-parent", "--merges", "--format=%P", of(one)).stdout.splitlines()
        assert [" ".join(merge.parents) for merge in history.merges(git, one)] == merged
        assert history.merges(git, one) == history.merges(repo, one)


def unpicked_by_git(at: Path, upstream: str, head: str) -> bool:
    cherry = said(at, "cherry", upstream, head)
    return cherry.returncode != 0 or "+" in {line[0] for line in cherry.stdout.splitlines()}


def test_git_reads_a_ref_that_moved_and_a_commit_made_since_it_last_answered(tmp_path: Path) -> None:
    repo = InMemory()
    repo.tips["refs/heads/main"] = first = repo.commit("first")
    git = Git(repo.write(tmp_path))
    assert history.first_parents(git, "main") == [first]
    repo.tips["refs/heads/main"] = second = repo.commit("second", first, at=1)
    repo.write(tmp_path)
    assert history.first_parents(git, "main") == [second, first]


def test_an_annotated_tag_stands_for_the_commit_it_tags(tmp_path: Path) -> None:
    repo = InMemory()
    repo.tips["refs/heads/main"] = first = repo.commit("first")
    repo.write(tmp_path)
    assert said(tmp_path, "-c", "user.name=c", "-c", "user.email=c@example.com", "tag", "-a", "-m", "one", "v1", first).returncode == 0
    assert Git(tmp_path).refs().at["refs/tags/v1"] == first


def test_a_repo_whose_commits_a_check_named_itself_is_not_written_under_other_shas(tmp_path: Path) -> None:
    repo = InMemory()
    repo.commit("first", id="first")
    with pytest.raises(ValueError, match=re.escape("other SHAs than their ids here: ['first']")):
        repo.write(tmp_path)


def test_git_that_cannot_read_a_repo_says_so_rather_than_answer_that_it_holds_nothing(tmp_path: Path) -> None:
    with pytest.raises(OSError, match="for-each-ref failed: fatal: not a git repository"):
        Git(tmp_path).refs()
