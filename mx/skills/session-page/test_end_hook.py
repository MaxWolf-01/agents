# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The SessionEnd hook's properties. Run: uv run test_end_hook.py

The seam is `end_session`, on the SessionEnd JSON and what starts the commit, and `commit_records`, over
the worked example's session directory, which names a throwaway agent repo that ignores
`sessions/` as the real one does. The oracle is agent/tickets/session-records-tracked.md, its P1
and P2 and its Decisions, agent/tickets/session-records-outside-the-checkout.md, and
agent/tickets/loose-work-retired.md, whose artefacts of work done without a ticket sit in the session's directory
and are committed as it ends, read off git's own record of the commit and of `git status`.
"""

import errno
import io
import itertools
import json
import os
import resource
import select
import shutil
import socket
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from modulefinder import ModuleFinder
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import end_hook  # which puts the adapters on the path
import base_harness
import session_log
from session_checks import project_of
from session_page import FORKED_FROM, PAGE, agent_repo_of

RECORDS = ["plan", "session.md", "turns/01.md", "turns/02.md", "turns/03.md", "turns/04.md"]  # the worked example's


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A git directory whose one commit ignores `sessions/`, and whose index holds a ticket file staged by another session."""
    repo = tmp_path_factory.mktemp("agent-repo")
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text("sessions/\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "start")
    (repo / "tickets").mkdir()
    (repo / "tickets" / "other.md").write_text("# another session's ticket\n")
    git(repo, "add", "tickets/other.md")
    return repo


@pytest.fixture
def agent(worked_example: Path, monkeypatch: pytest.MonkeyPatch, template: Path) -> Path:
    """The worked example's agent repo, ignoring `sessions/`, with a commit, a ticket file staged by
    another session, and the session's rendered page beside its records."""
    repo = agent_repo_of(worked_example)
    shutil.copytree(template, repo, dirs_exist_ok=True)
    (worked_example / PAGE).write_text("<html></html>")
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")
    return repo


def ended(directory: Path, **hook: str) -> dict:
    """The SessionEnd JSON of the session whose directory is `directory`."""
    return {"session_id": directory.name, "cwd": str(project_of(directory)), "reason": "prompt_input_exit",
            "transcript_path": "", "hook_event_name": "SessionEnd", **hook}


@pytest.fixture
def end(attended: Path) -> Callable[[dict], tuple[list[Path], dict]]:
    """End the session of the hook JSON given: the directories whose commit it started, and the line it logged."""

    def call(hook: dict) -> tuple[list[Path], dict]:
        started: list[Path] = []
        end_hook.end_session(hook, started.append)
        [line] = [json.loads(line) for line in attended.read_text().splitlines()]
        return started, line

    return call


def refusing(repo: Path) -> None:
    """Have git refuse every commit in `repo` from here on."""
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)


def committed(repo: Path) -> list[str]:
    """The paths HEAD's commit changed, as git records them."""
    return git(repo, "show", "--name-only", "--no-renames", "--format=", "HEAD").split()


def in_status(repo: Path) -> list[str]:
    return [line for line in git(repo, "status", "--porcelain", "--untracked-files=all").splitlines() if "sessions/" in line]


@pytest.mark.starts_process
def test_a_session_that_ends_commits_its_records_and_nothing_else(
    agent: Path, worked_example: Path, attended: Path, monkeypatch: pytest.MonkeyPatch, awaited: Callable[..., None],
) -> None:
    """P1, through the hook as Claude Code runs it, the commit in a process of its own: the commit holds the session's `session.md`,
    `notes/` and `turns/` and the record of the session it forks (session-page-shows-its-fork), copied into the agent
    repo as they were, not its derived page, not a stray file
    lying in the agent repo's copy of its turns, not another session's records still in flight and not what another
    session staged, which stays staged; it names the session in a `Session:` trailer. Nothing else is left in the
    agent repo's tree (session-records-outside-the-checkout)."""
    stray = agent / "sessions" / worked_example.name / "turns" / "draft.md"
    stray.parent.mkdir(parents=True)
    stray.write_text("a draft written where the records went before\n")
    (worked_example / FORKED_FROM).write_text('{"host": "pc", "session": "7c1d4f0e", "page": "/srv/copies/7c1d4f0e"}\n')
    later = worked_example.parent / "a-later-session" / "turns" / "01.md"
    later.parent.mkdir(parents=True)
    later.write_text("in flight\n")
    (worked_example / "notes").mkdir()
    (worked_example / "notes" / "04.md").write_text("- what the turn's record was written from\n")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(ended(worked_example))))
    monkeypatch.setattr(sys, "argv", ["end_hook.py"])
    end_hook.main()
    awaited(f"{end_hook.__file__} commit")
    started, came = [json.loads(line) for line in attended.read_text().splitlines()]
    assert (started["why"], started["directory"], started["ended"]) == ("commit started", str(worked_example), "prompt_input_exit")
    assert came["session_id"] == worked_example.name and came["committed"].startswith("committed ")
    assert committed(agent) == sorted(f"sessions/{worked_example.name}/{path}" for path in [*RECORDS, "notes/04.md", FORKED_FROM])
    kept = agent / "sessions" / worked_example.name
    assert all((kept / path).read_text() == (worked_example / path).read_text() for path in RECORDS)
    assert not (kept / PAGE).exists()
    assert [p.name for p in kept.parent.iterdir()] == [worked_example.name]
    assert git(agent, "log", "-1", "--format=%(trailers:key=Session,valueonly)").strip() == worked_example.name
    assert git(agent, "status", "--porcelain").splitlines() == ["A  tickets/other.md"]


@pytest.mark.starts_process
def test_a_session_commits_its_artefacts_with_its_records_less_what_a_show_directory_ignores(
    agent: Path, worked_example: Path,
) -> None:
    """A session's own work's artefacts sit under `show/` in its directory and reach history with its
    records; what the agent repo ignores under its own `show/` (a runnable artefact's `out/`, a
    rendered PNG, whatever its name is spelt in) stays out of the commit, though the commit
    force-adds."""
    (agent / ".gitignore").write_text("sessions/\nshow/**/out/\nshow/**/*.png\n")
    show = worked_example / "show"
    for path, text in {"figure.html": "<svg/>", "abläufe.png": "png", "demo/run": "#!/bin/sh\n",
                       "demo/out/result.txt": "1"}.items():
        (show / path).parent.mkdir(parents=True, exist_ok=True)
        (show / path).write_text(text)
    end_hook.commit_records(worked_example)
    assert sorted(committed(agent)) == sorted(f"sessions/{worked_example.name}/{path}"
                                              for path in [*RECORDS, "show/demo/run", "show/figure.html"])


@pytest.mark.starts_process
def test_a_resumed_session_commits_what_changed_when_it_ends_again(agent: Path, worked_example: Path) -> None:
    """What it wrote, revised, renumbered and deleted since, an artefact of its own among them."""
    (worked_example / "show").mkdir()
    (worked_example / "show" / "figure.html").write_text("<svg/>")
    end_hook.commit_records(worked_example)
    first = git(agent, "rev-parse", "HEAD")
    assert end_hook.commit_records(worked_example) == "nothing changed since the last commit"
    assert git(agent, "rev-parse", "HEAD") == first
    (worked_example / "turns" / "05.md").write_text("the resumed session's turn\n")
    (worked_example / "turns" / "04.md").write_text("revised\n")
    (worked_example / "turns" / "03.md").rename(worked_example / "turns" / "03-renumbered.md")
    (worked_example / "show" / "figure.html").unlink()
    end_hook.commit_records(worked_example)
    kept = f"sessions/{worked_example.name}"
    changed = ["turns/03-renumbered.md", "turns/03.md", "turns/04.md", "turns/05.md"]
    assert committed(agent) == [f"{kept}/{path}" for path in ["show/figure.html", *changed]]
    assert git(agent, "ls-tree", "-r", "--name-only", "HEAD", f"{kept}/turns/", f"{kept}/show/").split() == [
        f"{kept}/turns/{name}" for name in ("01.md", "02.md", "03-renumbered.md", "04.md", "05.md")], "what is gone from the directory is gone from history"
    assert git(agent, "show", f"HEAD:{kept}/turns/04.md") == "revised\n"
    assert in_status(agent) == []


@pytest.mark.starts_process
def test_a_commit_waits_out_another_sessions_index_lock(agent: Path, worked_example: Path) -> None:
    """Several sessions share the agent repo's main checkout, so another's commit may hold the index."""
    lock = agent / ".git" / "index.lock"
    lock.write_text("")
    threading.Timer(0.5, lock.unlink).start()
    end_hook.commit_records(worked_example)
    assert committed(agent) == [f"sessions/{worked_example.name}/{path}" for path in RECORDS]


@pytest.mark.starts_process
def test_a_commit_that_fails_leaves_nothing_staged_for_another_sessions_commit(agent: Path, worked_example: Path) -> None:
    """P1 holds for the next commit too: the index is shared, so records left staged would land in it."""
    refusing(agent)
    assert end_hook.commit_records(worked_example).endswith("; unstaged")
    assert git(agent, "status", "--porcelain").splitlines() == ["A  tickets/other.md"]
    assert [p for p in (agent / "sessions").rglob("*") if p.is_file()] == [], "nothing the commit did not hold stays in the checkout"


@pytest.mark.starts_process
def test_a_failed_commit_puts_the_records_it_held_back_as_they_were(agent: Path, worked_example: Path) -> None:
    """A session that ends again after a resume and fails to commit leaves the agent repo's copy as
    its history last had it: the edited record as committed, the removed one back."""
    end_hook.commit_records(worked_example)
    refusing(agent)
    (worked_example / "turns" / "04.md").write_text("revised\n")
    (worked_example / "turns" / "03.md").unlink()
    (worked_example / "turns" / "05.md").write_text("a new turn\n")
    assert end_hook.commit_records(worked_example).endswith("; unstaged")
    assert in_status(agent) == []
    kept = agent / "sessions" / worked_example.name / "turns"
    assert sorted(p.name for p in kept.iterdir()) == ["01.md", "02.md", "03.md", "04.md"]
    assert (kept / "04.md").read_text() != "revised\n"


@pytest.mark.starts_process
def test_a_failed_commit_puts_back_records_the_agent_repo_held_untracked(agent: Path, worked_example: Path) -> None:
    """A session running since records went in the agent repo has them there, never committed: a
    failed commit leaves them as they were, not as the session's directory has them now."""
    kept = agent / "sessions" / worked_example.name / "turns" / "04.md"
    kept.parent.mkdir(parents=True)
    kept.write_text("as an older mx left it\n")
    refusing(agent)
    assert end_hook.commit_records(worked_example).endswith("; unstaged")
    assert [p.name for p in kept.parent.iterdir()] == ["04.md"] and kept.read_text() == "as an older mx left it\n"


def test_a_directory_that_names_no_agent_repo_commits_nothing(worked_example: Path) -> None:
    (worked_example / "agent-repo").unlink()
    assert end_hook.commit_records(worked_example) == f"{worked_example} names no agent repo"


@pytest.mark.starts_process
def test_an_agent_directory_inside_the_code_repo_gets_no_commit(worked_example: Path) -> None:
    """The records are the agent repo's history; where the agent directory is no repo of its own, a
    commit would land on the code repo's checked-out branch and reach its remote."""
    project = project_of(worked_example)
    git(project, "init", "-q")
    git(project, "commit", "-q", "--allow-empty", "-m", "start")
    assert end_hook.commit_records(worked_example) == "the agent directory is not a repo of its own"
    assert git(project, "rev-list", "--count", "HEAD").strip() == "1"
    assert git(project, "diff", "--cached", "--name-only") == ""


@pytest.mark.starts_process
def test_a_session_that_ends_in_no_project_commits_nothing(tmp_path_factory: pytest.TempPathFactory, worked_example: Path,
                                                           end: Callable) -> None:
    """SessionEnd fires in every session, wherever it ran: one in no project with an agent repo, and
    with no directory of its own, ends with no commit and no directory resolved."""
    started, entry = end(ended(worked_example, session_id="0f0e0d0c-0000-0000-0000-000000000000", cwd=str(tmp_path_factory.mktemp("loose"))))
    assert (started, entry["directory"], entry["why"]) == ([], None, "no project with an agent repo")


def test_a_commit_that_raises_says_so_in_the_log(worked_example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The detached commit's stderr goes nowhere, so the log is where a failure shows: here what names
    the session's agent repo is no file."""
    (worked_example / "agent-repo").unlink()
    (worked_example / "agent-repo").mkdir()
    monkeypatch.setattr(session_log, "LOG", session_log.LOG)  # the commit is told its log, and sets it
    monkeypatch.setattr(sys, "argv", ["end_hook.py", "commit", str(worked_example), str(tmp_path / "log.jsonl")])
    end_hook.main()
    entry = json.loads((tmp_path / "log.jsonl").read_text())
    assert entry["session_id"] == worked_example.name
    assert "Is a directory" in entry["committed"], "the log carries the error, in the words the OS gave it"


@pytest.mark.starts_process
def test_records_are_committed_without_the_artefacts_where_git_cannot_say_which_it_ignores(
    agent: Path, worked_example: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The records still go; the artefacts wait for the next end, and the result carries git's own
    words on why."""
    (worked_example / "show").mkdir()
    (worked_example / "show" / "figure.html").write_text("<svg/>")
    real = shutil.which("git")
    stand_in = tmp_path / "bin" / "git"
    stand_in.parent.mkdir()
    stand_in.write_text(f'#!/bin/sh\n[ "$3" = check-ignore ] && {{ echo "fatal: the ignore rules are unreadable" >&2; exit 128; }}\nexec {real} "$@"\n')
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{stand_in.parent}:{os.environ['PATH']}")
    said = end_hook.commit_records(worked_example)
    assert "the ignore rules are unreadable" in said
    assert committed(agent) == [f"sessions/{worked_example.name}/{path}" for path in RECORDS]


UNREAD = {"a dispatched worker": ("DISPATCH_WORKLOG", "/tmp/worklog", "dispatched worker"),
          "a print-mode session": ("CLAUDE_CODE_SESSION_ATTENDED", "0", "print-mode session")}


@pytest.mark.parametrize("variable, value, why", UNREAD.values(), ids=UNREAD)
def test_a_session_left_alone_commits_nothing(
    variable: str, value: str, why: str, worked_example: Path, end: Callable, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(variable, value)
    started, entry = end(ended(worked_example))
    assert (started, entry["why"]) == ([], why)


@pytest.mark.parametrize("forked", [False, True], ids=["a session", "a fork"])
def test_a_session_with_no_records_commits_nothing(worked_example: Path, end: Callable, forked: bool) -> None:
    """A session that never wrote a record: its directory holds at most the page, and for a fork opened and quit before
    any turn the hub's record of the session it forks."""
    (worked_example / "session.md").unlink()
    (worked_example / "plan").unlink()
    shutil.rmtree(worked_example / "turns")
    if forked:
        (worked_example / FORKED_FROM).write_text('{"host": "pc", "session": "7c1d4f0e", "page": "/srv/copies/7c1d4f0e"}\n')
    started, entry = end(ended(worked_example))
    assert (started, entry["why"]) == ([], "no records")


@pytest.mark.starts_process
@pytest.mark.parametrize("forked", [False, True], ids=["a session", "a fork"])
def test_a_session_whose_turns_directory_is_empty_commits_nothing_and_leaves_what_another_session_staged(
    agent: Path, worked_example: Path, forked: bool,
) -> None:
    """A `turns/` with its records deleted still stands, so the hook starts the commit; with no
    record to name, the commit would take the whole index, another session's staged ticket with it.
    The agent repo holds an earlier session's records, as it does once any session has ended. A
    fork's directory holds the hub's record of the session it forks besides, which is no record of
    its own."""
    if forked:
        (worked_example / FORKED_FROM).write_text('{"host": "pc", "session": "7c1d4f0e", "page": "/srv/copies/7c1d4f0e"}\n')
    (agent / "sessions" / "an-earlier-session").mkdir(parents=True)
    (worked_example / "session.md").unlink()
    (worked_example / "plan").unlink()
    for record in (worked_example / "turns").iterdir():
        record.unlink()
    head = git(agent, "rev-parse", "HEAD")
    end_hook.commit_records(worked_example)
    assert git(agent, "rev-parse", "HEAD") == head
    assert git(agent, "status", "--porcelain").splitlines() == ["A  tickets/other.md"]


@pytest.fixture
def unanswered() -> Iterator[str]:
    """A proxy that takes every connection and never answers, as a captive portal can. A connection made to it fails
    the check: a hook that asks, gives up and carries on has waited too."""
    with socket.create_server(("127.0.0.1", 0), backlog=64) as server:
        yield f"http://127.0.0.1:{server.getsockname()[1]}"
        assert not select.select([server], [], [], 0)[0], "the network was asked"


def run_as_claude_code(hook_script: Path, worked_example: Path, proxy: str, cache: Path) -> subprocess.CompletedProcess:
    """Run the hook by its shebang, as `hooks.json` names it, with every request going to `proxy`, until it exits."""
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(worked_example.parent / "home"), "UV_CACHE_DIR": str(cache),
           **{name: proxy for name in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"]}}
    for name in ["UV_OFFLINE", "NO_PROXY", "no_proxy"]:
        env.pop(name, None)
    try:
        return subprocess.run([str(hook_script)], input=json.dumps(ended(worked_example)), env=env, capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired as late:
        pytest.fail(f"the hook had not exited after {late.timeout:.0f} s")


def own_copy(tmp_path: Path) -> Path:
    """The hook at a path uv has no environment for, as on the first session to end on a new mx version."""
    skills = tmp_path / "mx-version" / "skills"
    shutil.copytree(Path(__file__).parents[1], skills, ignore=shutil.ignore_patterns("__pycache__", "fixtures", "node_modules"))
    shutil.copytree(Path(__file__).parents[2] / "adapters", skills.parent / "adapters", ignore=shutil.ignore_patterns("__pycache__", "fixtures"))
    return skills / "session-page" / "end_hook.py"


@pytest.fixture
def let_commit(agent: Path) -> Iterator[Callable[[], None]]:
    """Holds every commit in the agent repo at its pre-commit hook until called."""
    gate = agent / ".git" / "gate"
    os.mkfifo(gate)
    hook = agent / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\nread -r _ <'{gate}'\n")
    hook.chmod(0o755)
    opened = os.open(gate, os.O_RDWR)  # both ends, so opening it waits for no reader
    yield lambda: os.write(opened, b"\n")
    os.close(opened)


def test_the_hook_imports_the_standard_library_alone() -> None:
    """Whatever it imports is found among mx's own files or in the standard library. `base_harness` imports its
    operations and its adapters' modules by names it puts together, so those are asked for by name."""
    skills, adapters = Path(__file__).parents[1], Path(__file__).parents[2] / "adapters"
    own = [adapters / name for name in base_harness.NAMES]
    finder = ModuleFinder([str(p) for p in (*own, skills / "session-page", skills / "tracker", adapters)])
    finder.run_script(end_hook.__file__)
    adapted = [(name, f"{name}_{operation}") for name in base_harness.NAMES for operation in base_harness.ADAPTERS[name].IMPLEMENTS]
    for module in {*(f"operation_{name}" for name in base_harness.OPERATIONS), *itertools.chain(*adapted)}:
        finder.import_hook(module)
    assert {"session_dir", "agent_repo", "claude_hook"} <= finder.modules.keys()
    assert {name.partition(".")[0] for name in finder.badmodules} - sys.stdlib_module_names == set()


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_session_that_ends_without_the_network_waits_on_neither_it_nor_the_commit(
        agent: Path, worked_example: Path, tmp_path: Path, unanswered: str,
        let_commit: Callable[[], None], awaited: Callable[..., None]) -> None:
    """With nothing in uv's cache, so a dependency the hook declared would have to be asked for."""
    ran = run_as_claude_code(own_copy(tmp_path), worked_example, unanswered, tmp_path / "empty-cache")
    assert ran.returncode == 0, ran.stderr
    log = worked_example.parent / "home" / "logs" / "session-page" / "log.jsonl"
    assert {"session_id": worked_example.name, "why": "commit started"}.items() <= next(
        entry for entry in map(json.loads, log.read_text().splitlines()) if "why" in entry).items()
    let_commit()
    awaited("end_hook.py commit")
    assert committed(agent) == [f"sessions/{worked_example.name}/{path}" for path in RECORDS]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_clone_under_show_keeps_no_record_from_history(agent: Path, worked_example: Path) -> None:
    """git adds no path that holds a `.git`, and refuses every other path named beside it."""
    clone = worked_example / "show" / "demo"
    clone.mkdir(parents=True)
    git(clone, "init", "-q")
    (clone / "index.html").write_text("a demo\n")
    said = end_hook.commit_records(worked_example)
    assert said.startswith("committed "), said
    assert committed(agent) == [f"sessions/{worked_example.name}/{path}" for path in sorted([*RECORDS, "show/demo/index.html"])]


@pytest.mark.starts_process
@pytest.mark.full_path
def test_an_artefact_whose_name_is_no_utf_8_is_committed_with_the_rest(agent: Path, worked_example: Path) -> None:
    (worked_example / "show").mkdir()
    (worked_example / "show" / os.fsdecode(b"caf\xe9.html")).write_text("latin 1\n")
    for _ in range(2):  # the second time git names the file back
        said = end_hook.commit_records(worked_example)
        assert said.startswith(("committed ", "nothing changed")), said
    assert "show/caf\\351.html" in git(agent, "show", "--name-only", "--format=", "HEAD")
    assert in_status(agent) == []


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("before, after", [("demo", "demo/index.html"), ("demo/index.html", "demo")])
def test_an_artefact_that_became_a_directory_or_was_one_is_committed_as_it_is(
    agent: Path, worked_example: Path, before: str, after: str,
) -> None:
    show, kept = worked_example / "show", agent / "sessions" / worked_example.name / "show"

    def make(path: str) -> None:
        shutil.rmtree(show, ignore_errors=True)
        (show / path).parent.mkdir(parents=True)
        (show / path).write_text(f"{path}\n")
        said = end_hook.commit_records(worked_example)
        assert said.startswith("committed "), said

    make(before)
    make(after)
    assert [path.relative_to(kept).as_posix() for path in kept.rglob("*") if path.is_file()] == [after]
    assert git(agent, "ls-files", f"sessions/{worked_example.name}/show").split() == [f"sessions/{worked_example.name}/show/{after}"]
    refusing(agent)
    (worked_example / "show" / after).unlink()
    if "/" in after:
        (show / "demo").rmdir()
    (show / before).parent.mkdir(exist_ok=True)
    (show / before).write_text("refused\n")
    assert "failed" in end_hook.commit_records(worked_example)
    assert (kept / after).read_text() == f"{after}\n" and in_status(agent) == [], "a refused commit puts the copy back"


@pytest.mark.starts_process
@pytest.mark.full_path
def test_more_artefacts_than_a_command_line_takes_are_committed(agent: Path, worked_example: Path, request: pytest.FixtureRequest) -> None:
    """Linux takes a quarter of the stack's limit, which is lowered here so that few files pass it."""
    stack = resource.getrlimit(resource.RLIMIT_STACK)
    request.addfinalizer(lambda: resource.setrlimit(resource.RLIMIT_STACK, stack))
    resource.setrlimit(resource.RLIMIT_STACK, (1 << 19, stack[1]))
    deep = worked_example / "show" / ("a" * 240) / ("b" * 240) / ("c" * 240)
    deep.mkdir(parents=True)
    many = os.sysconf("SC_ARG_MAX") // len(str(deep.relative_to(worked_example))) + 1
    for number in range(many):
        (deep / f"{number}.svg").touch()
    said = end_hook.commit_records(worked_example)
    assert said.startswith("committed "), said[:300]
    assert len(committed(agent)) == len(RECORDS) + many
    assert end_hook.commit_records(worked_example).startswith("nothing changed")


@pytest.mark.starts_process
@pytest.mark.full_path
def test_a_copy_cut_short_leaves_nothing_in_the_checkout(agent: Path, worked_example: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A disk that fills as the second end of a session copies: one record changed, one new, and the copy of the last stops."""
    assert end_hook.commit_records(worked_example).startswith("committed ")
    (worked_example / RECORDS[0]).write_text("changed\n")
    (worked_example / "show").mkdir()
    for name in ("a.html", "b.html"):
        (worked_example / "show" / name).write_text("new\n")
    whole = shutil.copy2

    def fills_up(src: Path, to: Path) -> None:
        whole(src, to)
        if src.name == "b.html":
            to.write_text("n")
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(shutil, "copy2", fills_up)
    with pytest.raises(OSError):
        end_hook.commit_records(worked_example)
    assert in_status(agent) == []


def test_a_copy_cut_short_takes_back_what_it_wrote_before_any_commit(worked_example: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """By calls, git stood in for: it holds none of the records, and is asked for nothing that would stage one."""
    agent, whole, asked = agent_repo_of(worked_example), shutil.copy2, []

    def answers(command: list[str], **_: object) -> subprocess.CompletedProcess:
        asked.append(command[3])
        return subprocess.CompletedProcess(command, 0, f"{agent.resolve()}\n" if command[3] == "rev-parse" else "", "")

    def fills_up(src: Path, to: Path) -> None:
        whole(src, to)
        if src.name == "04.md":
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(subprocess, "run", answers)
    monkeypatch.setattr(shutil, "copy2", fills_up)
    with pytest.raises(OSError, match="No space left"):
        end_hook.commit_records(worked_example)
    assert [path for path in (agent / "sessions").rglob("*") if path.is_file()] == [] and "add" not in asked


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
