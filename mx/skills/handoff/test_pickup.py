# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Checks for `pickup.py`, the handoff skill's pickup command. Run: uv run test_pickup.py

The seam is the command: the handoff's path as its argument, the session id and Claude Code's config directory in the
environment, in a throwaway project whose code repo holds its agent repo.
The oracle is the ticket handoff-pickup-command's Decisions: the handoff is printed in full, its removal is committed
alone in the agent repo, and `previous` is written where another session wrote it; and the first criterion of
a-pickup-brings-what-was-left-open: what the session before left open is printed, and nothing where there is none.
What counts as left open, and how the new page holds it, is `test_left_open.py`'s.
How the pages then link is the session page's checks (`../session-page/test_stop_hook.py`, under pages across handoffs).
"""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import pickup

HANDOFF = "---\nsession: old-1\n---\n\n# Where things stand\n\nThe ledger's second bank is next.\n"


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An agent repo with one handoff committed in it."""
    agent = tmp_path_factory.mktemp("agent-repo")
    (agent / "tickets").mkdir()
    (agent / "handoffs").mkdir()
    (agent / "handoffs" / "2026-10-06-ledger.md").write_text(HANDOFF)
    (agent / "tickets" / "ledger.md").write_text("# Ledger\n")
    git(agent, "init", "-q")
    git(agent, "add", ".")
    git(agent, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "hand off")
    return agent


@pytest.fixture
def agent(tmp_path: Path, template: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The agent repo of the project a fresh Claude Code session, `new-1`, works in."""
    shutil.copytree(template, tmp_path / "lamp" / "agent")
    monkeypatch.chdir(tmp_path / "lamp")
    for variable in ("DISPATCH_WORKLOG", "CLAUDE_CODE_SESSION_ATTENDED", "ANTIGRAVITY_CONVERSATION_ID"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-config"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "new-1")
    monkeypatch.setenv("JOB_STATE_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("MX_THREAD_READER", "off")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@t")
    return tmp_path / "lamp" / "agent"


@pytest.fixture
def handoff(agent: Path) -> Path:
    return agent / "handoffs" / "2026-10-06-ledger.md"


@pytest.fixture
def pages(tmp_path: Path) -> Path:
    """Where the sessions of the check's account keep their pages."""
    return tmp_path / "claude-config" / "session-pages"


def no_job(name: str, *command: str) -> str:
    pytest.fail(f"nothing here is to start a job: {name}")


@pytest.fixture
def picked_up(in_process: Callable[..., subprocess.CompletedProcess]) -> Callable[[Path], subprocess.CompletedProcess]:
    return lambda path: in_process(lambda: sys.exit(1 if pickup.pick_up(path, lambda *pages: None, no_job) else 0))


@pytest.mark.starts_process
def test_a_pickup_prints_the_handoff_and_commits_its_removal_alone(
        agent: Path, handoff: Path, pages: Path, tmp_path: Path, awaited: Callable[..., None], monkeypatch: pytest.MonkeyPatch) -> None:
    """The script itself, run as the agent runs it."""
    before = pages / "old-1"
    (before / "turns").mkdir(parents=True)
    (before / "agent-repo").write_text(f"{agent}\n")
    (before / "index.html").touch()
    (before / "turns" / "01.md").write_text("---\ndate: 2026-10-05\n---\n\n# Two banks\n\n## To do\n\n- [A3] **Ask the bank for its statements**\n")
    (before / "session.md").write_text("---\nsession: old-1\n---\n\n# The ledger\n")
    first = pages / "old-0"  # whose to-do the session before took over, and left open too
    (first / "turns").mkdir(parents=True)
    (first / "agent-repo").write_text(f"{agent}\n")
    (first / "index.html").touch()
    (first / "turns" / "01.md").write_text("---\ndate: 2026-10-04\n---\n\n# One bank\n\n## To do\n\n- [A1] **Open an account**\n")
    (before / "turns" / "00.md").write_text("---\ndate: 2026-10-04\n---\n\n# Carried over\n\n## To do\n\n- [A1] **Open an account**\n")
    (before / "previous").write_text("old-0\n")
    # a job whose runner is this check's process, told by the boot and the tick it started at, as `job` records one
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    born = Path("/proc/self/stat").read_text().rpartition(")")[2].split()[19]
    meta = Path(os.environ["JOB_STATE_DIR"]) / "ledger-import" / "meta"
    meta.parent.mkdir(parents=True)
    meta.write_text(f"pid={os.getpid()}\nborn={boot} {born}\nstarted=2026-10-05T08:00:00+00:00\nsession=old-1\ncmd=make ledger\n")
    transcript = tmp_path / "claude-config" / "projects" / "-lamp" / "old-1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("")
    for other in ("old-0", "new-1"):
        transcript.with_name(f"{other}.jsonl").write_text("")
    monkeypatch.setenv("HOME", str(tmp_path))
    register = tmp_path / ".local" / "state" / "dispatch" / "sessions"
    register.parent.mkdir(parents=True)
    register.write_text("old-1\tresumed\t2026-10-05T09:00:00+00:00\tagent@off\t/w/lamp/.git/dispatch\tmaster\tsecond-bank\n")
    (agent / "tickets" / "ledger.md").write_text("# Ledger, staged by someone else\n")
    git(agent, "add", "tickets/ledger.md")
    done = subprocess.run([pickup.__file__, "agent/handoffs/2026-10-06-ledger.md"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and done.stdout.endswith(f"\n{HANDOFF}"), done.stderr
    assert "- A3 **Ask the bank for its statements**" in done.stdout.removesuffix(HANDOFF)
    assert "- job `ledger-import` since 2026-10-05T08:00:00+00:00: `make ledger`" in done.stdout
    assert "- worker `second-bank` on agent@off, cut from master: resumed 2026-10-05T09:00:00+00:00, its end not seen from here" in done.stdout
    assert "[A3]" in (pages / "new-1" / "turns" / "00.md").read_text(), "and the new page holds it"
    assert not handoff.exists()
    assert git(agent, "show", "--name-status", "--format=%s", "HEAD").split() == ["pick", "up", "handoff", "2026-10-06-ledger",
                                                                                 "D", "handoffs/2026-10-06-ledger.md"]
    assert git(agent, "status", "--porcelain", "--untracked-files=no").splitlines() == ["M  tickets/ledger.md"], "what was staged stays staged"
    assert (pages / "new-1" / "previous").read_text() == "old-1\n"
    assert (pages / "new-1" / "handoff.md").read_text() == HANDOFF, "which the page links once it is retired"
    assert (pages / "new-1" / "session.md").read_text() == "# The ledger\n"
    awaited("pickup.py render")
    assert re.search(r'data-to="new-1">Went on in .*>A1</a>, .*>A3</a>', (before / "index.html").read_text()), "the page before says where its to-do went"
    assert re.search(r'data-to="new-1">Went on in .*>A1</a>', (first / "index.html").read_text()), "and the one before it, where its own is now"
    assert "Ask the bank for its statements" in (pages / "new-1" / "index.html").read_text(), "and the new one is there with it"
    previewed = subprocess.run([pickup.__file__, "--preview", "old-1"], capture_output=True, text=True, timeout=120).stdout
    assert "ledger-import" in previewed and "second-bank" in previewed and "A3" not in previewed, "the new page has the to-do, the rest still runs"
    [again] = re.findall(r"read it again with `(.+?)`", done.stderr)
    assert subprocess.run(again, shell=True, capture_output=True, text=True).stdout == HANDOFF, "git still has what the Bash tool may have cut short"


@pytest.mark.starts_process
def test_a_context_cleared_with_no_handoff_is_gone_on_from(agent: Path, pages: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(agent.parent))
    before = pages / "old-1"
    (before / "turns").mkdir(parents=True)
    (before / "index.html").touch()
    (before / "session.md").write_text("# The ledger\n")
    (before / "turns" / "07.md").write_text("---\ndate: 2026-10-05\n---\n\n# Two banks\n\n## To do\n\n- [A3] **Ask the bank for its statements**\n")
    rendered: list[Path] = []
    pickup.go_on_after("old-1", lambda *directories: rendered.extend(directories))
    new = pages / "new-1"
    assert "- A3 **Ask the bank for its statements**" in capsys.readouterr().out and "[A3]" in (new / "turns" / "00.md").read_text()
    assert [(new / name).read_text() for name in ("previous", "session.md")] == ["old-1\n", "# The ledger\n"] and not (new / "handoff.md").exists()
    assert rendered == [new, before]


@pytest.mark.starts_process
@pytest.mark.parametrize("marker, value", [("DISPATCH_WORKLOG", "/tmp/log"), ("CLAUDE_CODE_SESSION_ATTENDED", "0"),
                                           ("CLAUDE_CODE_SESSION_ID", "")], ids=["a worker", "a print-mode session", "no session"])
def test_a_worker_a_print_mode_session_or_no_session_links_nothing(agent: Path, pages: Path, monkeypatch: pytest.MonkeyPatch, marker: str, value: str) -> None:
    """every-session-gets-a-page#P4: neither a worker nor a print-mode session gets a page, so
    neither gets a session directory; nor does a pickup run outside any Claude Code session, which
    has no session id to name one by."""
    monkeypatch.setenv(marker, value)
    said, page = pickup.link("old-1")
    assert said.startswith("nothing: ") and page is None
    assert not pages.exists()


@pytest.mark.starts_process
def test_a_pickup_from_outside_any_project_prints_and_retires_the_handoff_and_links_nothing(
        handoff: Path, pages: Path, tmp_path: Path, picked_up: Callable[[Path], subprocess.CompletedProcess], monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh session may start anywhere; the handoff it is pointed at is still read and retired,
    and with no agent repo at its working directory it has no session directory to link from."""
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.chdir(tmp_path / "elsewhere")
    done = picked_up(handoff)
    assert (done.returncode, done.stdout) == (0, HANDOFF), done.stderr
    assert not handoff.exists()
    assert not pages.exists()


@pytest.mark.starts_process
def test_a_page_before_that_cannot_be_rendered_is_linked_to_and_left_as_it_was(agent: Path, pages: Path, tmp_path: Path) -> None:
    """The page of the session that wrote the handoff is rendered again so it links forward; a
    record of that session's that does not parse leaves that page as it was and says why."""
    before = pages / "old-1"
    before.mkdir(parents=True)
    (before / "index.html").write_text("the page as it was")
    (before / "session.md").write_text("# The ledger\n\n## No such section\n")
    transcript = tmp_path / "claude-config" / "projects" / "-lamp" / "old-1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text("")
    assert pickup.link("old-1")[1] == before
    assert f"not rendered: {before / 'session.md'}" in pickup.render(before)
    assert (before / "index.html").read_text() == "the page as it was"
    assert (pages / "new-1" / "previous").read_text() == "old-1\n"


@pytest.mark.starts_process
@pytest.mark.parametrize("path", ["tickets/ledger.md", "handoffs/none.md"], ids=["a file outside a handoffs directory", "no file"])
def test_what_is_no_handoff_is_refused_untouched(agent: Path, picked_up: Callable[[Path], subprocess.CompletedProcess], path: str) -> None:
    there = (agent / path).exists()
    done = picked_up(agent / path)
    assert done.returncode == 1 and "no file directly under an agent/handoffs/" in done.stderr
    assert done.stdout == "" and (agent / path).exists() == there


def never_committed(handoff: Path) -> Path:
    draft = handoff.with_name("2026-10-07-draft.md")
    draft.write_text(HANDOFF)
    return draft


def edited_since(handoff: Path) -> Path:
    handoff.write_text(HANDOFF + "\nA correction the user made.\n")
    return handoff


REFUSED = {"a handoff never committed": (never_committed, "was never committed in"),
           "a handoff edited since it was committed": (edited_since, "has changes not committed in")}


@pytest.mark.starts_process
@pytest.mark.parametrize("change, why", REFUSED.values(), ids=REFUSED)
def test_a_handoff_git_would_refuse_to_remove_is_refused_before_anything_is_done(
        agent: Path, handoff: Path, pages: Path, picked_up: Callable[[Path], subprocess.CompletedProcess], change: Callable[[Path], Path], why: str) -> None:
    """Refused before it is printed or linked, so a pickup run again once it is committed is clean."""
    path = change(handoff)
    done = picked_up(path)
    assert done.returncode == 1 and f"nothing done: {path} {why}" in done.stderr
    assert done.stdout == "" and path.exists()
    assert not pages.exists()
    assert git(agent, "log", "--format=%s").splitlines() == ["hand off"]


@pytest.mark.starts_process
def test_a_commit_git_refuses_anyway_fails_after_the_handoff_is_printed_and_linked(
        agent: Path, handoff: Path, pages: Path, picked_up: Callable[[Path], subprocess.CompletedProcess]) -> None:
    """A pre-commit hook that says no: the session has read the handoff all the same."""
    hook = agent / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho no commits today >&2\nexit 1\n")
    hook.chmod(0o755)
    done = picked_up(handoff)
    assert done.returncode == 1 and "git commit" in done.stderr and "no commits today" in done.stderr
    assert done.stdout == HANDOFF
    assert (pages / "new-1" / "previous").read_text() == "old-1\n"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
