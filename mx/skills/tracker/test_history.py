"""Checks for `history.py`: a repo in memory and the same one in git answer alike. Run: pytest
test_history.py

One seam: the module's interface. Each example is a history drawn as an `InMemory` repo and written
to disk by it, so both hold the same commits under the same SHAs. The oracle for a read is that the
two agree; for a question asked over the reads, git's own command for it.
"""

import functools
import shutil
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


Asked = list[tuple[str, str, str]]  # the names each question is put with


@st.composite
def repos(draw: st.DrawFn) -> tuple[InMemory, Asked]:
    """Merges, octopus ones among them, criss-crosses, unrelated roots, commits no ref reaches, copies
    of a patch, dates out of order, SHAs sharing a prefix; HEAD on a branch, on one with no commit, detached."""
    repo = InMemory(url=draw(st.sampled_from([None, "git@github.com:owner/lamp.git"])))
    shas = [repo.commit("twin", at=at) for at in (twins() if draw(st.booleans()) else ())]
    for _ in range(draw(st.integers(3, 8))):
        parents = draw(st.lists(st.sampled_from(shas), min_size=draw(st.sampled_from([0, 1, 1, 2])), max_size=3, unique=True)) if len(shas) > 1 else shas[:]
        files = draw(st.dictionaries(st.sampled_from(["lamp", "src.txt", "src/lamp", "src/deep/lamp"]), st.sampled_from(["warm\n", "cool\n", None]), max_size=2))
        shas.append(repo.commit(draw(st.sampled_from(SUBJECTS)), *parents, files=files, at=draw(st.integers(0, 9)), authored=draw(st.integers(0, 9)),
                                tickets=draw(st.lists(st.sampled_from(["lamp", "one-flow"]), max_size=2))))
    repo.tips = draw(st.dictionaries(st.sampled_from(REFS), st.sampled_from(shas), max_size=5))
    repo.head = draw(st.sampled_from(["main", "ticket/lamp", shas[-1]]))
    repo.trunk = None if "refs/remotes/origin/HEAD" in repo.tips else draw(st.sampled_from([None, "main"]))
    return repo, draw(st.lists(st.tuples(*[st.sampled_from([*NAMED, *shas])] * 3), min_size=2, max_size=2))


def criss_cross() -> tuple[InMemory, Asked]:
    """`main` and `ticket/lamp` each merge the same two commits, so both are best common ancestors.
    `main`'s merge changes a file of its own, and the tag `main` holds a copy of what else it brought
    in. `origin/main` reaches one of the two by its second parent alone."""
    repo = InMemory()
    root = repo.commit("built")
    one, other = repo.commit("one", root, files={"lamp": "warm\n"}, at=1), repo.commit("other", root, files={"src.txt": "cool\n"}, at=2)
    repo.tips = {
        "refs/heads/main": repo.commit("merge", one, other, files={"src/lamp": "warm\n"}, at=3),
        "refs/heads/ticket/lamp": repo.commit("merge", other, one, at=4),
        "refs/remotes/origin/main": repo.commit("merge", repo.commit("unrelated"), one, at=5),
        "refs/tags/main": repo.commit("copy", one, files={"src.txt": "cool\n"}, at=6),
        "refs/tags/v1": root,
    }
    main, lamp, origins, tag = ("refs/heads/main", "refs/heads/ticket/lamp", "refs/remotes/origin/main", "refs/tags/main")
    return repo, [(main, lamp, lamp), (main, "v1", "v1"), (origins, lamp, lamp), (tag, main, main)]


def shared_prefix() -> tuple[InMemory, Asked]:
    repo = InMemory()
    for at in twins():
        repo.tips["refs/heads/main"] = repo.commit("twin", at=at)
    return repo, []


def taken_out() -> tuple[InMemory, Asked]:
    """`lamp` leaves on one side of a merge, tagged `v1`, and comes back after it; `ticket/lamp` keeps it."""
    repo = InMemory()
    first = repo.commit("first", files={"lamp": "warm\n"})
    gone, beside = repo.commit("out", first, files={"lamp": None}, at=1), repo.commit("beside", first, files={"src.txt": "lit\n"}, at=2)
    merge = repo.commit("merge", gone, beside, files={"src.txt": "lit\n"}, at=3)
    repo.tips = {"refs/heads/main": repo.commit("back", merge, files={"lamp": "cool\n"}, at=4),
                 "refs/heads/ticket/lamp": beside, "refs/tags/v1": gone}
    return repo, [("refs/heads/main", "v1", "v1"), ("v1", "refs/heads/main", "v1"), ("refs/heads/ticket/lamp", "v1", "v1")]


def moved_away() -> tuple[InMemory, Asked]:
    """After `v1`, `src/lamp` leaves under another name, which git would call a rename. The side `origin/main` merges into it
    files `src/deep/warm` and takes it out, so both sides of that merge lack it."""
    repo = InMemory()
    repo.tips["refs/tags/v1"] = first = repo.commit("first", files={"src/lamp": "warm\n"})
    repo.tips["refs/heads/main"] = repo.commit("moved", first, files={"src/lamp": None, "src/deep/lamp": "warm\n"}, at=1)
    here, filed = repo.tips["refs/heads/main"], repo.commit("filed", first, files={"src/deep/warm": "lit\n"}, at=2)
    out = repo.commit("out", filed, files={"src/deep/warm": None}, at=3)
    repo.tips["refs/remotes/origin/main"] = repo.commit("merge", here, out, at=4)
    return repo, [("refs/heads/main", "origin/main", "v1"), ("v1", "refs/heads/main", "v1"), ("refs/heads/main", "v1", "v1")]


@functools.cache  # each example's repo stands still
def said(at: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(at), *args], capture_output=True, text=True)


def named_by_git(at: Path, names: list[str]) -> dict[str, str | None]:
    """The commit each name names, asked of git in one process."""
    asked = "".join(f"{name}^{{commit}}\n" for name in names)
    told = subprocess.run(["git", "-C", str(at), "cat-file", "--batch-check=%(objectname)"], input=asked, capture_output=True, text=True, check=True)
    return {name: None if " " in line else line for name, line in zip(names, told.stdout.splitlines(), strict=True)}


@pytest.mark.starts_process
@given(drawn=repos())
@example(drawn=criss_cross())
@example(drawn=shared_prefix())
@example(drawn=taken_out())
@example(drawn=moved_away())
@settings(max_examples=15, suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None)
def test_a_repo_in_memory_answers_as_git_does(tmp_path_factory: pytest.TempPathFactory, drawn: tuple[InMemory, Asked]) -> None:
    repo, questions = drawn
    at = repo.write(tmp_path_factory.mktemp("drawn"))
    whole = Git(at)
    assert whole.refs() == repo.refs()
    assert whole.origin_url() == repo.origin_url()
    assert whole.origin_head() == repo.origin_head()
    assert dict(whole.commits(*repo.graph)) == repo.graph
    assert dict(whole.messages(repo.graph)) == repo.said

    git = Git(at, functools.cache(run_git))  # it has read no commit yet, and is asked no ref twice, since none moves

    names = [*NAMED, *repo.graph, *(sha[:4] for sha in repo.graph), *(sha[:12].upper() for sha in repo.graph), "f" * 40]
    commit = named_by_git(at, names)
    assert {name: history.commit_of(repo, name) for name in names} == commit
    for name in {*(name for asked in questions for name in asked), *(sha[:4] for sha in repo.graph)}:
        assert history.commit_of(git, name) == commit[name], name
    of = lambda name: commit[name] or "gone"  # noqa: E731
    for one, other, third in questions:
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
        for path in ("lamp", "src/lamp"):
            assert git.text(of(one), path) == repo.text(of(one), path)
            for removed in (False, True):
                assert git.wrote(of(one), path, removed) == repo.wrote(of(one), path, removed), (one, path, removed)
        if "gone" not in (of(one), of(other)):
            assert git.changed(of(one), of(other), "src") == repo.changed(of(one), of(other), "src")
            held = said(at, "merge-base", "--is-ancestor", of(one), of(other)).returncode == 0
            new = said(at, "rev-list", "--no-merges", f"{of(one)}..{of(other)}").stdout.split()
            listed = [said(at, "diff-tree", "--root", "-r", "--no-commit-id", "--no-renames", "--name-only", "--diff-filter=D", sha, "--", "src").stdout.split() for sha in new]
            for asked in (git, repo):
                assert asked.removed_since(of(one), of(other), "src") == (frozenset(sum(listed, [])) if held else None), (one, other)


def unpicked_by_git(at: Path, upstream: str, head: str) -> bool:
    cherry = said(at, "cherry", upstream, head)
    return cherry.returncode != 0 or "+" in {line[0] for line in cherry.stdout.splitlines()}


@pytest.mark.starts_process
def test_git_reads_a_ref_that_moved_and_a_commit_made_since_it_last_answered(tmp_path: Path) -> None:
    repo = InMemory()
    repo.tips["refs/heads/main"] = first = repo.commit("first")
    git = Git(repo.write(tmp_path))
    assert history.first_parents(git, "main") == [first]
    repo.tips["refs/heads/main"] = second = repo.commit("second", first, at=1)
    repo.write(tmp_path)
    assert history.first_parents(git, "main") == [second, first]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_git_finds_the_commit_that_removed_a_file_on_the_other_side_of_a_merge_that_never_held_it(tmp_path: Path) -> None:
    repo = InMemory()
    first = repo.commit("first", files={"src.txt": "a\n"})
    filed = repo.commit("filed", first, files={"lamp": "warm\n"}, at=1)
    retired = repo.commit("retired", filed, files={"lamp": None}, at=2)
    here = repo.commit("here", first, files={"src.txt": "b\n"}, at=3)
    repo.tips["refs/heads/main"] = repo.commit("merge", here, retired, files={"src.txt": "b\n"}, at=4)
    assert Git(repo.write(tmp_path)).wrote("main", "lamp", removed=True) == retired


@pytest.mark.starts_process
def test_an_annotated_tag_stands_for_the_commit_it_tags(tmp_path: Path) -> None:
    repo = InMemory()
    repo.tips["refs/heads/main"] = first = repo.commit("first")
    repo.write(tmp_path)
    assert said(tmp_path, "-c", "user.name=c", "-c", "user.email=c@example.com", "tag", "-a", "-m", "one", "v1", first).returncode == 0
    assert Git(tmp_path).refs().at["refs/tags/v1"] == first


@pytest.mark.starts_process
def test_git_goes_on_answering_once_a_commit_it_read_is_pruned(tmp_path: Path) -> None:
    """The board's watcher asks one `Git` for as long as it runs, and a ticket branch goes meanwhile."""
    repo = InMemory()
    first = repo.commit("first")
    repo.tips = {"refs/heads/main": first, "refs/heads/ticket/lamp": repo.commit("lamp", first)}
    git = Git(repo.write(tmp_path / "lamp"))
    assert history.reached(git, "main", "ticket/lamp")
    shutil.rmtree(tmp_path / "lamp")
    later = InMemory()
    later.tips["refs/heads/main"] = second = later.commit("second", later.commit("first"))
    later.write(tmp_path / "lamp")
    assert history.first_parents(git, "main") == [second, first]


@pytest.mark.starts_process
def test_git_that_cannot_read_a_repo_says_so_rather_than_answer_that_it_holds_nothing(tmp_path: Path) -> None:
    with pytest.raises(OSError, match="for-each-ref failed: fatal: not a git repository"):
        Git(tmp_path).refs()
