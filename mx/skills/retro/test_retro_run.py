"""Checks for a retro's run, at the seam "The run script's commit" (retro-semi-automated):
given a scratch agent repo in which another change is staged, the commit holds the report's files
alone and the other change is still staged after it; given one mid-rebase or mid-merge, nothing
is committed and the run log says why (P9). The commit lands in the agent repo's main checkout
when the run starts from a worktree of it. The oracle is git's own record of the commit and the index.
Run: make test, or pytest on this file with tyro, pyyaml and markdown-it-py[linkify].

Each run goes through the whole command, its model runs a stub `claude` on PATH that records what
the run directory held when it started and writes what its stage owes. The same runs show that
read-fresh is given no earlier report (P6), and that the later stages read the last runs' reports
from git history.

Four checks enter elsewhere. The run's batches: given a run directory's `sessions.jsonl` and
digests, the names and contents `batches.json` gets, the oracle being the batch size's arithmetic.
A run stopped or killed: the command run as a process of its own, sent a signal while its stage's
stub runs, the oracle being whether the stub's processes still run, read from `/proc`. A resumed
run: the oracle being the stub's record of which stages it ran and the period on the commit. A run
in-process: the oracle being the signal handlers before it and after. Nothing a run writes lands
in a git repository (retro-semi-automated#P2), the oracle being that repo's status.

A repo retro runs through the same command, on a repo other than the agents repo: which stages
run, in which order, what its run directory holds and what its stages may reach, the oracle being
the stub's record and the stages' command lines; and which repos are
refused, the oracle being git's record of the agent repo and the run log. The nightly check has a section of its own.

max's take-ups (retro-take-ups-reach-a-worker-without-max) enter at the same command: a comment of
his taking an entry up, and synthesis's take-ups for it, the oracle being the ticket file the
tracker filed, the agent repo's log, the argv a stub `hv` recorded and the run log.
"""

import fnmatch
import itertools
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import retro_collect
import retro_run
from retro_checks import IDENTITY, SINCE, Transcript, commit, git, ticket

FIRST = datetime(2026, 10, 12, 2, tzinfo=UTC)
WEEK = timedelta(weeks=1)

# What each stage writes, keyed by the stage its prompt's first line names. It records its
# command line, one argument per line, the order the stages ran in, and what the run directory
# held when it started; before
# synthesis writes, it runs $STUB_BEFORE_SYNTHESIS, which stands for a session working meanwhile.
# The stage $STUB_FAILS_AT names exits 1 instead, writing nothing, as a model run that errored does.
# Synthesis writes $STUB_REPORT under the report's title, $STUB_TAKE_UPS as its take-ups, and a line of its changes
# for each open comment; with $STUB_SYNTHESIS_FAILS set, an empty report. With $STUB_HANG set it starts a child
# and waits on it instead, recording both pids, and takes a second to end on TERM, as a model run
# ending its work does; the child ends only by its own TERM. Run as `claude auto-mode config`, as
# collect runs it, it prints a config.
STUB = r"""#!/usr/bin/env bash
[ "$1" = auto-mode ] && { echo '{"allow": []}'; exit 0; }
prompt=$(cat)
stage=$(head -1 <<< "$prompt" | sed 's/.*: //')
printf '%s\n' "$@" > "$STUB_LOG/$stage.argv"
env > "$STUB_LOG/$stage.env"
echo "$stage" >> "$STUB_LOG/order"
find . -path ./prompts -prune -o -type f -print | sort > "$STUB_LOG/$stage.seen"
if [ -n "${STUB_HANG:-}" ]; then trap "sleep 1; exit 143" TERM; sleep 300 & echo "$$ $!" > "$STUB_LOG/$stage.pids.tmp" && mv "$STUB_LOG/$stage.pids.tmp" "$STUB_LOG/$stage.pids"; wait; fi
[ "$stage" = "${STUB_FAILS_AT:-}" ] && { echo "API Error: overloaded"; exit 1; }
case $stage in
    "read fresh") mkdir -p notes && echo "notes" > notes/git.md && for b in $(jq -r '.[].name' batches.json); do echo notes > "notes/$b.md"; done ;;
    "follow up") echo "follow-up" > follow-up.md ;;
    "go deep") mkdir -p deep && for f in leading-words permissions; do echo "deep" > "deep/$f.md"; done ;;
    "lens pass") mkdir -p lens-pass && for f in architecture bloat tests footguns escaped-defects; do echo "lens" > "lens-pass/$f.md"; done ;;
    synthesize) [ -n "${STUB_SYNTHESIS_FAILS:-}" ] && { : > report.md; echo '{"type": "result", "subtype": "success"}'; exit 0; }; eval "${STUB_BEFORE_SYNTHESIS:-}"; printf '# Workflow retro: %s\n\n%s\n' "$(basename "$PWD")" "${STUB_REPORT:-}" > report.md && echo "- F1 sharpened: seen again $(basename "$PWD")" > changes.md && printf '%s\n' "${STUB_TAKE_UPS:-[]}" > take-ups.json && { grep -o '^- C[0-9]*' previous/comments.md 2>/dev/null | sed 's/$/ read as context/' >> changes.md; true; } ;;
esac
# the end of a turn, as claude reports it
echo '{"type": "result", "subtype": "success"}'
"""


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log = tmp_path / "stub"
    (log / "bin").mkdir(parents=True)
    (log / "bin" / "claude").write_text(STUB)
    (log / "bin" / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{log / 'bin'}:{os.environ['PATH']}")
    for key, value in IDENTITY.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("STUB_LOG", str(log))
    monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    # the hypervisor a run tells of its take-ups: this records what it was told, and no real one is reached
    (log / "bin" / "hv").write_text('#!/usr/bin/env bash\nprintf \'%s\\n\' "$@" > "$STUB_LOG/hv.argv"\n')
    (log / "bin" / "hv").chmod(0o755)
    monkeypatch.setattr(retro_run, "HV", str(log / "bin" / "hv"))
    return log


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """The agents repo, holding the mx plugin, and its agent repo with a staged ticket and `retro/repos`."""
    repo = tmp_path / "agents"
    (repo / "mx/.claude-plugin").mkdir(parents=True)
    (repo / "mx/.claude-plugin/plugin.json").write_text('{"version": "1.0.0"}')
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "mx", when=SINCE - timedelta(days=1))
    agent = repo / "agent"
    (agent / "retro").mkdir(parents=True)
    (agent / "retro/repos").write_text(f"# the repos\n{repo}\n")
    (agent / "tickets").mkdir()
    (agent / "tickets/a.md").write_text("status: proposed\n")
    git(agent, "init", "-q")
    git(agent, "add", ".")
    git(agent, "commit", "-qm", "tracker", when=SINCE - timedelta(days=1))
    (agent / "tickets/a.md").write_text("status: proposed\n\nedited by a session\n")
    git(agent, "add", "tickets/a.md")
    return repo


def plan_quartz(tmp_path: Path, code: Path) -> Path:
    """Two repos the dotfiles' tracker plans, neither with an agent repo of its own: quartz beside
    the dotfiles, with a commit in the period, and secrets inside them, each listed by a path from
    the project root. Its tickets of each status name one of them in `repos:`, or none; one of
    quartz's has a worker report."""
    quartz, secrets = tmp_path / "quartz-knowledge-base", code / "secrets"
    for r, branch in ((quartz, "v4"), (secrets, "master")):
        r.mkdir()
        git(r, "init", "-q", "-b", branch)
    commit(quartz, {"quartz.config.ts": "1"}, "quartz: dark mode", SINCE + timedelta(days=1))
    commit(secrets, {"keys.age": "1"}, "secrets: rotate", SINCE - timedelta(days=3))
    commit(code / "agent", {"repos.toml": '[quartz]\npath = "../quartz-knowledge-base"\nintegration = "v4"\n\n'
                                          '[secrets]\npath = "secrets"\n',
                            "tickets/search-index.md": ticket("proposed", ("quartz",)),
                            "tickets/theme-toggle.md": ticket("open", ("quartz",)),
                            "tickets/graph-view.md": ticket("done", ("quartz",)),
                            "tickets/rotate-keys.md": ticket("proposed", ("secrets",)),
                            "tickets/backup-timer.md": ticket("claimed"),
                            "show/theme-toggle/report.md": "## Comments\n\nTHEME-TOGGLE-REPORT\n"},
           "plan quartz", SINCE + timedelta(days=1))
    return quartz


@pytest.fixture
def quartz(tmp_path: Path, code: Path) -> Path:
    return plan_quartz(tmp_path, code)


def retro(tmp_path: Path, repo: Path, until: datetime, since: datetime | None = None) -> Path:
    projects = tmp_path / ".claude/projects"
    Transcript(projects, str(repo), until - timedelta(days=2)).says("why is the suite so slow").answers("Looking.")
    return retro_run.run_retro(repo, tmp_path / "data", [projects.parent], since, until=until)


def last_logged(tmp_path: Path, repo: str = "agents") -> str:
    """The message of the run log's last line, after its time and run."""
    return (tmp_path / f"data/{repo}/runs.log").read_text().splitlines()[-1].split(" ", 2)[2]


def refused(command: str, allowed: list[str], denied: list[str]) -> bool:
    """Whether a stage's Bash call is refused, as Claude Code reads its rules: `Bash(<pattern>)`, `*`
    matching any text, a deny rule winning over an allow rule, and no rule refusing with nobody to ask."""
    def matches(rules: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(command, r[len("Bash("):-1]) for r in rules if r.startswith("Bash("))
    return matches(denied) or not matches(allowed)


def alive(pid: int) -> bool:
    """Whether a process runs: it exists and is not a zombie waiting to be reaped."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError, IndexError):  # a process exiting mid-read raises the second
        return False


def eventually(check: Callable[[], bool], seconds: float = 30) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.1)
    return check()


@pytest.mark.parametrize("start", ["the main checkout", "a worktree"])
def test_the_commit_holds_the_reports_files_alone_and_another_staged_change_stays_staged(
        tmp_path: Path, stub: Path, repo: Path, start: str) -> None:
    agent = repo / "agent"
    if start == "a worktree":  # a session's ticket worktree, whose agent/ is a worktree of the agent repo
        repo, branch = tmp_path / "agents-ticket", "ticket/x"
        git(tmp_path / "agents", "worktree", "add", "-q", "-b", branch, str(repo))
        git(agent, "worktree", "add", "-q", "-b", branch, str(repo / "agent"))
        ticket_branch = git(agent, "rev-parse", branch)
    run = retro(tmp_path, repo, FIRST, SINCE)
    assert (stub / "order").read_text().split("\n")[:-1] == ["read fresh", "follow up", "go deep", "lens pass", "synthesize"]
    assert (run / "touched.md").is_file()
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == ["retro/report.html", "retro/report.md"]
    assert git(agent, "diff", "--cached", "--name-only").split() == ["tickets/a.md"], \
        "the session's staged ticket is neither committed nor unstaged"
    assert (agent / "retro/report.md").read_text() == (run / "report.md").read_text()
    assert last_logged(tmp_path, repo.name).startswith("committed ")
    body = git(agent, "log", "-1", "--format=%b")
    assert body.startswith((run / "changes.md").read_text().strip() + "\n\n"), "the why of each change is the commit's body"
    assert git(agent, "log", "-1", "--format=%(trailers:key=Retro-until,valueonly)").strip() == retro_run.stamp(FIRST)
    if start == "a worktree":
        assert git(agent, "rev-parse", branch) == ticket_branch, "the report went to the main checkout, not the ticket's branch"


def test_each_qualified_tag_on_the_committed_page_links_to_what_it_names_or_is_struck_where_that_is_gone(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`tags-linked-on-board-and-review-pages`, for the retro's page: a ticket's question it cites is
    a link to its ticket with the question as its hover words, and an entry the report no longer
    holds is struck through, in the page the commit holds."""
    agent = repo / "agent"
    (agent / "tickets/held.md").write_text("---\nstatus: open\n---\n\n# Held\n\n## Questions\n\n- [D1] **Ship it?** Or wait.\n")
    monkeypatch.setenv("STUB_REPORT", "Taken up in held D1; retro F9 dropped.")
    retro(tmp_path, repo, FIRST, SINCE)
    page = git(agent, "show", "HEAD:retro/report.html")
    links, gone = re.findall(r"<a [^>]*>held D1</a>", page), re.findall(r"<s [^>]*>retro F9</s>", page)
    assert links and all('href="../tickets/held.md"' in a and 'title="held D1 · Ship it? Or wait."' in a for a in links)
    assert gone and all("href" not in s and "no longer in the retro" in s for s in gone)
    assert "retro F9" not in re.sub(r"<s [^>]*>retro F9</s>", "", page), "every mention is struck"
    assert "held D1" not in re.sub(r"<a [^>]*>held D1</a>", "", page), "every mention is linked"


def test_max_s_comments_on_the_page_reach_the_next_run_unless_answered_and_are_committed_with_its_report(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """retro-report-max-can-scan: the hub saves comments beside the page, uncommitted; the next run's
    stages read the open ones, and its commit holds them with the report."""
    agent = repo / "agent"
    monkeypatch.setenv("STUB_REPORT", "## Findings\n\n### F1 The suite is slow\n\n- **State**: live\n"
                                      "- **History**: first seen 2026-10-05; answered C2 2026-10-12: kept, as he asked\n")
    retro(tmp_path, repo, FIRST, SINCE)
    saved = {"writer": "w", "savedAt": 1, "comments": [
        {"id": "C1", "entry": "F1", "at": "2026-10-14T09:00:00Z", "report": "2026-10-12", "text": "dismiss this"},
        {"id": "C2", "entry": "F1", "at": "2026-10-13T09:00:00Z", "report": "2026-10-12", "text": "keep it"},
        {"id": "C3", "entry": "F1", "at": "2026-10-13T10:00:00Z", "report": "2026-10-12", "text": "gone", "deleted": True}]}
    (agent / "retro/report.html.state.json").write_text(json.dumps(saved))
    run = retro(tmp_path, repo, FIRST + WEEK)
    comments = (run / "previous/comments.md").read_text()
    assert "C1" in comments and "dismiss this" in comments and "F1 The suite is slow" in comments
    assert "C2" not in comments and "C3" not in comments, "an answered or deleted comment is not open"
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split() == [
        "retro/report.html", "retro/report.html.state.json", "retro/report.md"]
    assert "dismiss this" in git(agent, "show", "HEAD:retro/report.html"), "the page bakes the comments in"


SLOW_SUITE = ("## Findings\n\n### F1 The suite is slow\n\n- **State**: {state}\n"
              "- **History**: first seen 2026-10-05{history}\n")


def took_up(*slugs: str, comment: str = "C1") -> str:
    """Synthesis's take-ups: one ticket per slug for max's comment on F1."""
    return json.dumps([dict(entry="F1", comment=comment, slug=slug, title="Run the suite in parallel", priority=2, size="S",
                            brief="The suite takes nine minutes.", criteria=["The suite runs in under two minutes"])
                       for slug in slugs])


@pytest.fixture
def ruled(tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A first run's report holding F1, and max's comment C1 on its page taking F1 up; the agent repo's
    tracker holds one ticket."""
    agent = repo / "agent"
    git(agent, "reset", "-q")
    commit(agent, {"tickets/a.md": ticket("proposed")}, "a ticket", SINCE)
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="live", history=""))
    retro(tmp_path, repo, FIRST, SINCE)
    (agent / "retro/report.html.state.json").write_text(json.dumps({"comments": [
        {"id": "C1", "entry": "F1", "at": "2026-10-14T09:00:00Z", "report": "2026-10-12", "text": "definitely fix this please"}]}))
    return agent


def test_a_comment_that_takes_an_entry_up_is_filed_as_an_open_ticket_the_entry_names_and_the_hypervisor_is_told(
        tmp_path: Path, stub: Path, repo: Path, ruled: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """retro-take-ups-reach-a-worker-without-max: the run that read the ruling files its ticket,
    its brief naming the entry, the report and the comment, and pings the hypervisor to delegate it."""
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="taken up as parallel-suite",
                                                        history="; taken up as parallel-suite 2026-10-19"))
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite"))
    retro(tmp_path, repo, FIRST + WEEK)
    filed = (ruled / "tickets/parallel-suite.md").read_text()
    assert filed.startswith("---\nstatus: open\n")
    assert ("From the retro's F1, `retro/report.md` of 2026-10-19, which max took up in his comment C1 on its page, "
            "2026-10-14:\n\n> definitely fix this please\n\nThe suite takes nine minutes.") in filed
    assert "## Acceptance criteria\n\n- [ ] The suite runs in under two minutes\n" in filed
    assert git(ruled, "log", "-2", "--format=%s").split("\n")[:2] == [
        "retro: the workflow retro of 2026-10-12 to 2026-10-19", "file parallel-suite: max took up the retro's F1 in C1"]
    told = (stub / "hv.argv").read_text().split("\n")
    assert told[:2] == ["tell", "--ping"] and "parallel-suite (F1, C1)" in told[2]
    assert last_logged(tmp_path) == "told the hypervisor of parallel-suite (F1, C1)"


def test_a_run_from_the_agents_repo_finds_the_hypervisor_beside_it_with_nothing_on_path(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """The nightly unit's PATH lacks `~/bin`, where max's `hv` links to this repo's; only the command is
    resolved here, since running it would ping the live hypervisor."""
    monkeypatch.setenv("PATH", "")
    assert retro_run.shutil.which(retro_run.HV) == str(Path(__file__).resolve().parents[3] / "hypervisor/hv")


@pytest.mark.parametrize("why", ["no hv on PATH", "hv tell exited 1"])
def test_a_hypervisor_that_cannot_be_told_leaves_the_ticket_filed_and_the_run_log_says_so(
        tmp_path: Path, stub: Path, repo: Path, ruled: Path, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="taken up as parallel-suite", history=""))
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite"))
    if why == "no hv on PATH":
        (stub / "bin/hv").unlink()
    else:
        (stub / "bin/hv").write_text("#!/usr/bin/env bash\necho 'HV_STORE is not set' >&2; exit 1\n")
    with pytest.raises(SystemExit) as untold:
        retro(tmp_path, repo, FIRST + WEEK)
    assert untold.value.code == retro_run.UNTOLD, "a run whose take-ups nobody heard of reads apart from one that went through"
    assert git(ruled, "log", "-1", "--format=%s").startswith("retro: "), "the report is committed"
    assert (ruled / "tickets/parallel-suite.md").is_file()
    assert last_logged(tmp_path).startswith(f"the hypervisor was not told of parallel-suite (F1, C1): {why}")


@pytest.mark.parametrize("wrong", ["the entry is not taken up as its ticket", "an entry is left to take up",
                                   "a comment the changes do not name", "take-ups that are no list of them",
                                   "a take-up answering no comment of max's"])
def test_a_synthesis_whose_take_ups_and_report_disagree_files_nothing_and_its_resume_runs_it_again(
        tmp_path: Path, stub: Path, repo: Path, ruled: Path, monkeypatch: pytest.MonkeyPatch, wrong: str) -> None:
    state, take_ups = {"the entry is not taken up as its ticket": ("live", took_up("parallel-suite")),
                       "an entry is left to take up": ("to take up, C1", "[]"),
                       "a comment the changes do not name": ("live", "[]"),
                       "take-ups that are no list of them": ("live", '[{"entry": "F1"}]'),
                       "a take-up answering no comment of max's": ("taken up as parallel-suite",
                                                                   took_up("parallel-suite", comment="C9"))}[wrong]
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state=state, history=""))
    monkeypatch.setenv("STUB_TAKE_UPS", take_ups)
    if wrong == "a comment the changes do not name":
        (stub / "bin/claude").write_text(STUB.replace("read as context", "").replace("'^- C[0-9]*'", "'^- X'"))
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST + WEEK)
    assert last_logged(tmp_path).startswith("failed: synthesize wrote what fails its check: ")
    assert not (ruled / "tickets/parallel-suite.md").exists()
    (stub / "order").unlink()
    (stub / "bin/claude").write_text(STUB)
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="taken up as parallel-suite", history=""))
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite"))
    retro_run.run_retro(repo, tmp_path / "data", [tmp_path / ".claude"],
                        resume=tmp_path / "data/agents/runs" / retro_run.dirname(FIRST + WEEK))
    assert (stub / "order").read_text().split() == ["synthesize"]
    assert (ruled / "tickets/parallel-suite.md").is_file()


@pytest.mark.parametrize("page", ["holds the comment", "lost the comment"])
def test_an_entry_an_earlier_report_left_to_take_up_is_filed_by_the_next_run(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, page: str) -> None:
    """Before runs filed take-ups, a run answered max's comment and left the entry `to take up, C1`
    for a session to file; the comment is no longer open, and the next run files it all the same,
    but never with his words missing from its brief."""
    agent = repo / "agent"
    git(agent, "reset", "-q")
    commit(agent, {"tickets/a.md": ticket("proposed")}, "a ticket", SINCE)
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="live", history=""))
    retro(tmp_path, repo, FIRST, SINCE)
    older = (agent / "retro/report.md").read_text().replace(
        "**State**: live", "**State**: to take up, C1").replace("2026-10-05\n", "2026-10-05; answered C1 2026-10-12: to take up, as he asked\n")
    commit(agent, {"retro/report.md": older}, "the report as an older run left it", FIRST)
    (agent / "retro/report.html.state.json").write_text(json.dumps({"comments": [
        {"id": "C1", "entry": "F1", "at": "2026-10-11T09:00:00Z", "report": "2026-10-05", "text": "definitely fix this please"}]}))
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="taken up as parallel-suite", history=""))
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite"))
    if page == "lost the comment":
        (agent / "retro/report.html.state.json").write_text('{"comments": []}')
        with pytest.raises(SystemExit):
            retro(tmp_path, repo, FIRST + WEEK)
        assert last_logged(tmp_path).startswith("not committed: parallel-suite takes up C1, which the page's comments do not hold")
        assert not (agent / "tickets/parallel-suite.md").exists()
        return
    retro(tmp_path, repo, FIRST + WEEK)
    assert "> definitely fix this please" in (agent / "tickets/parallel-suite.md").read_text()


def test_a_fresh_run_after_one_that_filed_and_failed_to_commit_files_no_second_ticket(
        tmp_path: Path, stub: Path, repo: Path, ruled: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The report never answered the comment, so the next run reads it again and takes up the same slug."""
    monkeypatch.setenv("STUB_REPORT", SLOW_SUITE.format(state="taken up as parallel-suite", history=""))
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite"))
    hook = ruled / ".git/hooks/pre-commit"
    hook.write_text('#!/bin/sh\ngit diff --cached --name-only | grep -q "^retro/" && exit 1; exit 0\n')
    hook.chmod(0o755)
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST + WEEK)
    assert (ruled / "tickets/parallel-suite.md").is_file()
    hook.unlink()

    retro(tmp_path, repo, FIRST + 2 * WEEK)

    assert git(ruled, "log", "--format=%s").count("file parallel-suite") == 1
    assert last_logged(tmp_path) == "told the hypervisor of parallel-suite (F1, C1)"


def test_a_take_up_the_tracker_refuses_leaves_the_report_uncommitted_and_its_resume_files_the_rest_once(
        tmp_path: Path, stub: Path, repo: Path, ruled: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_REPORT", "## Findings\n\n### F1 The suite is slow\n\n- **State**: taken up as parallel-suite, "
                                      "taken up as a\n")
    monkeypatch.setenv("STUB_TAKE_UPS", took_up("parallel-suite", "a"))
    head = git(ruled, "rev-parse", "HEAD").strip()
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST + WEEK)
    assert last_logged(tmp_path).startswith("not committed: filing a, which C1 took up, was refused: ")
    assert git(ruled, "log", "-1", "--format=%s", f"{head}..HEAD") == "file parallel-suite: max took up the retro's F1 in C1\n"
    git(ruled, "rm", "-q", "tickets/a.md")
    git(ruled, "commit", "-qm", "a goes")

    retro_run.run_retro(repo, tmp_path / "data", [tmp_path / ".claude"],
                        resume=tmp_path / "data/agents/runs" / retro_run.dirname(FIRST + WEEK))

    filings = git(ruled, "log", "--format=%s", f"{head}..HEAD").splitlines()
    assert [f for f in filings if f.startswith("file ")] == ["file a: max took up the retro's F1 in C1",
                                                             "file parallel-suite: max took up the retro's F1 in C1"]


def test_a_commit_that_fails_leaves_the_agent_repo_as_it_was_and_max_s_comments_unstaged(
        tmp_path: Path, stub: Path, repo: Path) -> None:
    agent = repo / "agent"
    (agent / "retro/report.html.state.json").write_text('{"comments": []}')
    hook = agent / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    head = git(agent, "rev-parse", "HEAD")
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST, SINCE)
    assert last_logged(tmp_path).startswith("not committed: git commit failed")
    assert git(agent, "rev-parse", "HEAD") == head
    assert not (agent / "retro/report.md").exists() and not (agent / "retro/report.html").exists()
    assert git(agent, "diff", "--cached", "--name-only").split() == ["tickets/a.md"], "the comments are not left staged"
    assert (agent / "retro/report.html.state.json").read_text() == '{"comments": []}'


@pytest.mark.parametrize("operation", ["rebase", "merge"])
def test_mid_rebase_or_merge_nothing_is_committed_and_the_run_log_says_why(
        tmp_path: Path, stub: Path, repo: Path, operation: str) -> None:
    agent = repo / "agent"
    git(agent, "commit", "-qm", "the staged ticket")
    git(agent, "checkout", "-qb", "side", "HEAD~")
    (agent / "tickets/a.md").write_text("status: done\n")
    git(agent, "commit", "-qam", "side")
    git(agent, "checkout", "-q", "-")
    assert subprocess.run(["git", "-C", agent, operation, "side"], capture_output=True).returncode != 0, "a conflict stops it"
    head = git(agent, "rev-parse", "HEAD")
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST, SINCE)
    assert git(agent, "rev-parse", "HEAD") == head
    assert not (agent / "retro/report.md").exists()
    assert last_logged(tmp_path).startswith(f"not committed: {agent} is mid-{operation}; the report stays in {tmp_path}/data/agents/runs/")


@pytest.mark.parametrize("verdict", ["committed while the run ran", "staged"])
def test_a_verdict_written_into_the_report_is_never_overwritten(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, verdict: str) -> None:
    agent = repo / "agent"
    retro(tmp_path, repo, FIRST, SINCE)
    edit = f"echo 'F1 dismissed by max' >> {agent}/retro/report.md && git -C {agent} add retro/report.md"
    if verdict == "staged":
        subprocess.run(edit, shell=True, check=True)
    else:
        monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", f"{edit} && git -C {agent} commit -qm verdict -- retro/report.md")
    head = git(agent, "rev-parse", "HEAD")
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST + WEEK)
    assert "F1 dismissed by max" in (agent / "retro/report.md").read_text()
    assert git(agent, "rev-parse", "HEAD") == head if verdict == "staged" else git(agent, "log", "-1", "--format=%s") == "verdict\n"
    assert last_logged(tmp_path).startswith("not committed: ")


@pytest.mark.parametrize("model", ["", "claude-sonnet-5-5"])
def test_every_stage_runs_on_its_own_model_unless_the_run_names_one(
        tmp_path: Path, stub: Path, repo: Path, model: str) -> None:
    projects = tmp_path / ".claude/projects"
    Transcript(projects, str(repo), FIRST - timedelta(days=2)).says("why is the suite so slow").answers("Looking.")
    retro_run.run_retro(repo, tmp_path / "data", [projects.parent], SINCE, until=FIRST, model=model, effort="medium" if model else "")
    for stage in retro_run.WORKFLOW.stages:
        args = (stub / f"{stage.name.replace('-', ' ')}.argv").read_text().splitlines()
        assert args[args.index("--model") + 1] == (model or stage.model), stage.name
        assert args[args.index("--effort") + 1] == ("medium" if model else stage.effort), stage.name


def test_no_stage_after_collect_may_run_a_command_but_gits_reads_or_ask_anyone(tmp_path: Path, stub: Path, repo: Path) -> None:
    run = retro(tmp_path, repo, FIRST, SINCE)
    for stage in retro_run.WORKFLOW.stages[1:]:
        args = (stub / f"{stage.name.replace('-', ' ')}.argv").read_text().splitlines()
        denied = args[args.index("--disallowedTools") + 1:args.index("--allowedTools")]
        allowed = args[args.index("--allowedTools") + 1:args.index("--tools")]
        assert refused(f"rm -rf {run}", allowed, denied) and refused(f"git -C {repo} push", allowed, denied), stage.name
        assert "--restricted" in args and args[args.index("--permission-mode") + 1] == "manual", stage.name
        assert args[args.index("--permission-prompts") + 1] == "none", stage.name
        assert "Agent" in args[args.index("--tools") + 1].split(","), stage.name
        env = (stub / f"{stage.name.replace('-', ' ')}.env").read_text().splitlines()
        assert {f"CLAUDE_CODE_SUBAGENT_MODEL={stage.model}", "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0"} <= set(env), stage.name


def test_the_lens_pass_alone_may_run_the_probes_and_on_its_own_run_directory_alone(tmp_path: Path, stub: Path, repo: Path) -> None:
    run = retro(tmp_path, repo, FIRST, SINCE)
    command = f"{retro_run.PROBE} {run}"
    for stage in retro_run.WORKFLOW.stages[1:]:
        args = (stub / f"{stage.name.replace('-', ' ')}.argv").read_text().splitlines()
        denied = args[args.index("--disallowedTools") + 1:args.index("--allowedTools")]
        allowed = args[args.index("--allowedTools") + 1:args.index("--tools")]
        assert refused(command, allowed, denied) == (stage.name != "lens-pass"), stage.name
        assert refused(f"{retro_run.PROBE} {tmp_path}", allowed, denied), stage.name
        assert refused(f"{command}; rm -rf {run}", allowed, denied), stage.name
    assert command in (run / "prompts/lens-pass.md").read_text(), "its prompt names the command its rule allows"
    limit = f"BASH_DEFAULT_TIMEOUT_MS={retro_run.STAGE_TIMEOUT * 1000}"
    assert limit in (stub / "lens pass.env").read_text().splitlines(), "the probes take an hour and more, which is cut off otherwise"
    assert json.loads((run / "run.json").read_text())["code"] == {"agents": str(repo)}, "what probe.py may run"


def test_read_fresh_sees_no_earlier_report_and_the_later_stages_read_the_last_three_from_git_history(
        tmp_path: Path, stub: Path, repo: Path) -> None:
    runs = [retro(tmp_path, repo, FIRST, SINCE)] + [retro(tmp_path, repo, FIRST + n * WEEK) for n in (1, 2, 3)]
    fresh = (stub / "read fresh.seen").read_text()
    assert "sessions/" in fresh and "previous" not in fresh
    args = (stub / "read fresh.argv").read_text().splitlines()
    assert "--restricted" in args and "--add-dir" not in args and "Bash" not in args[args.index("--tools") + 1], \
        "read-fresh can reach nothing outside its run directory, an earlier report included"
    later = {Path(p).name for p in (stub / "follow up.seen").read_text().split() if "/previous/" in p}
    assert later == {"current.md", "comments.md", *(f"{retro_run.dirname(FIRST + n * WEEK)}.md" for n in (0, 1, 2))}
    assert (runs[-1] / "previous/current.md").read_text() == (runs[-2] / "report.md").read_text()
    rows = [json.loads(line) for line in (runs[-1] / "sessions.jsonl").read_text().splitlines()]
    period = [r for r in rows if r["set"] == "sessions"]
    assert period and all(r["start"] >= retro_run.stamp(FIRST + 2 * WEEK) for r in period), \
        "each period starts where the last ended"


def test_the_periods_sessions_are_batched_a_project_together_and_the_older_samples_in_batches_of_their_own(
        tmp_path: Path) -> None:
    run = tmp_path / "run"
    rows = []
    third = retro_run.BATCH_CHARS // 3 + 1  # two fit in a batch, three do not

    def digest(where: str, sid: str, project: str, start: str) -> None:
        (run / where).mkdir(parents=True, exist_ok=True)
        (run / where / f"{sid}.md").write_text("x" * third)
        rows.append(dict(id=sid, set=where, project=project, start=start))

    for sid, project, hour in (("b2", "b", 12), ("a1", "a", 9), ("b1", "b", 10), ("a2", "a", 11)):
        digest("sessions", sid, f"/home/u/repos/{project}", f"2026-10-06T{hour:02d}:00:00Z")
    for day in (5, 4, 3, 2, 1):
        digest("sample", f"day{day}", "/home/u/repos/a", f"2026-09-0{day}T09:00:00Z")
    (run / "sessions.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))

    retro_run.write_batches(run)

    batches = json.loads((run / "batches.json").read_text())
    assert [(b["name"], b["digests"]) for b in batches] == [
        ("batch-01", ["sessions/a1.md", "sessions/a2.md"]),
        ("batch-02", ["sessions/b1.md", "sessions/b2.md"]),
        ("sample-01", ["sample/day1.md", "sample/day2.md"]),
        ("sample-02", ["sample/day3.md", "sample/day4.md"]),
        ("sample-03", ["sample/day5.md"]),
    ]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc, and the parent-death signal is Linux's")
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL], ids=["stopped", "killed"])
def test_a_run_stopped_or_killed_ends_the_stage_it_is_in(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, sig: signal.Signals,
        awaited: Callable[..., None]) -> None:
    """Started with no --homes, it has read the sessions of the profiles under the home by then."""
    monkeypatch.setenv("STUB_HANG", "1")
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    read = Transcript(tmp_path / ".claude/projects", str(repo), SINCE + timedelta(days=1)).says("why is the suite so slow")
    pids = stub / "read fresh.pids"
    run = subprocess.Popen([sys.executable, retro_run.__file__, str(repo), "--since", SINCE.isoformat(),
                            "--data", str(tmp_path / "data")],
                           env={**os.environ, "HOME": str(tmp_path)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started: list[int] = []
    try:
        assert eventually(pids.exists), "the read-fresh stage started its model run"
        started = [int(p) for p in pids.read_text().split()]
        assert [p.stem for p in (tmp_path / "data/agents/runs").glob("*/sessions/*.md")] == [read.sid]
        run.send_signal(sig)
        run.wait(60)
        if sig == signal.SIGTERM:  # a stopped run waits for its stage, which takes a second to end
            assert not any(map(alive, started)), "the stage's model run and its child ended before the run did"
        assert eventually(lambda: not any(map(alive, started))), "the stage's model run and its child ended with the run"
        awaited("model-runs run", within=10)  # which ran between the run and the stage's model run, and ends on its own
    finally:
        run.kill()
        for pid in filter(alive, started):
            os.kill(pid, signal.SIGKILL)
    if sig == signal.SIGTERM:
        assert run.returncode == 128 + signal.SIGTERM
        assert last_logged(tmp_path).startswith("stopped: SIGTERM during read-fresh, which ended with it")


@pytest.mark.parametrize("kind", ["workflow retro", "repo retro"])
def test_a_resumed_run_keeps_its_period_and_runs_only_the_stages_that_left_out_a_file(
        tmp_path: Path, stub: Path, repo: Path, code: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    repo, name = {"workflow retro": (repo, "agents"), "repo retro": (code, "dotfiles")}[kind]
    monkeypatch.setenv("STUB_SYNTHESIS_FAILS", "1")
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST, SINCE)
    assert last_logged(tmp_path, name).startswith("failed: synthesize left out report.md")
    run = tmp_path / f"data/{name}/runs" / retro_run.dirname(FIRST)
    for argv in stub.glob("*.argv"):
        argv.unlink()
    monkeypatch.delenv("STUB_SYNTHESIS_FAILS")

    assert retro_run.run_retro(repo, tmp_path / "data", [tmp_path / ".claude"], resume=run) == run

    assert [p.stem for p in stub.glob("*.argv")] == ["synthesize"], "the stages that wrote what they owe ran once"
    agent = repo / "agent"
    assert git(agent, "show", "--name-only", "--format=", "HEAD").split()[-1] == "retro/report.md"
    message = git(agent, "log", "-1", "--format=%B")
    assert f"Retro-since: {retro_run.stamp(SINCE)}" in message and f"Retro-until: {retro_run.stamp(FIRST)}" in message
    assert last_logged(tmp_path, name).startswith("committed ")


def test_a_stage_that_outlives_its_grace_after_term_is_killed() -> None:
    """A stopped run ends its stage before it exits, also a stage that ignores TERM."""
    process = subprocess.Popen(["bash", "-c", "trap '' TERM; echo ready; exec sleep 60"], stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline() == "ready\n", "TERM is ignored from here on"

    retro_run.end(process, grace=0.2)

    assert process.returncode == -signal.SIGKILL


def test_a_run_leaves_its_callers_signal_handlers_as_it_found_them(tmp_path: Path, stub: Path, repo: Path) -> None:
    """A run in-process once left TERM ignored, and every process started after it unstoppable."""
    found = {s: signal.getsignal(s) for s in retro_run.STOP}
    retro(tmp_path, repo, FIRST, SINCE)
    assert {s: signal.getsignal(s) for s in retro_run.STOP} == found


def test_a_run_is_not_resumed_over_a_verdict_committed_since_it_began(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_SYNTHESIS_FAILS", "1")
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST, SINCE)
    monkeypatch.delenv("STUB_SYNTHESIS_FAILS")
    run = tmp_path / "data/agents/runs" / retro_run.dirname(FIRST)
    agent = repo / "agent"
    (agent / "retro/report.md").write_text("F1 dismissed by max\n")
    git(agent, "add", "retro/report.md")
    git(agent, "commit", "-qm", "verdict", "--", "retro/report.md")

    with pytest.raises(SystemExit, match="was committed to since"):
        retro_run.run_retro(repo, tmp_path / "data", [tmp_path / ".claude"], resume=run)
    assert (agent / "retro/report.md").read_text() == "F1 dismissed by max\n"
    assert git(agent, "log", "-1", "--format=%s") == "verdict\n", "nothing was committed over it"


@pytest.mark.parametrize("why", ["it is in no run's directory", "it is given its own period", "it is of another repo"])
def test_a_resume_of_a_run_it_cannot_continue_is_refused_naming_the_run_and_runs_no_stage(
        tmp_path: Path, stub: Path, repo: Path, code: Path, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
    monkeypatch.setenv("STUB_SYNTHESIS_FAILS", "1")
    with pytest.raises(SystemExit):
        retro(tmp_path, repo, FIRST, SINCE)
    monkeypatch.delenv("STUB_SYNTHESIS_FAILS")
    run = tmp_path / "data/agents/runs" / retro_run.dirname(FIRST)
    for argv in stub.glob("*.argv"):
        argv.unlink()
    resumed, since = repo, None
    if why == "it is in no run's directory":
        run = tmp_path / "data/agents/runs/by-hand"
        run.mkdir()
    elif why == "it is given its own period":
        since = SINCE - WEEK
    else:
        resumed = code

    with pytest.raises(SystemExit) as refused_:
        retro_run.run_retro(resumed, tmp_path / "data", [tmp_path / ".claude"], since, resume=run)

    assert str(run) in str(refused_.value.code)
    if why == "it is of another repo":
        assert str(repo) in str(refused_.value.code), "it names the repo the run is of"
    assert not list(stub.glob("*.argv"))
    assert not (repo / "agent/retro/report.md").exists() and not (code / "agent/retro/report.md").exists()


# ── a repo retro ─────────────────────────────────────────────────────────────


@pytest.fixture
def code(tmp_path: Path) -> Path:
    """A repo other than the agents repo, with a commit either side of the period's start, and its
    agent repo with a proposed ticket and a session page."""
    code, agent = tmp_path / ".dotfiles", tmp_path / ".dotfiles" / "agent"
    for r in (code, agent):
        r.mkdir(parents=True)
        git(r, "init", "-q", "-b", "main")
    (code / ".gitignore").write_text("agent/\n")
    commit(code, {".gitignore": "agent/\n", "old.sh": "1"}, "before the period", SINCE - timedelta(days=1))
    commit(code, {"backup.sh": "1"}, "backup: retry once", SINCE + timedelta(days=1))
    commit(agent, {"tickets/flaky-backup.md": ticket("proposed")}, "file flaky-backup", SINCE + timedelta(days=1))
    (agent / "sessions/0123abcd/turns").mkdir(parents=True)
    (agent / "sessions/0123abcd/session.md").write_text("what max was shown\n")
    return code


def test_a_repo_retro_reads_its_repos_commits_its_proposed_tickets_and_the_sessions_that_worked_in_them(
        tmp_path: Path, stub: Path, code: Path) -> None:
    projects = tmp_path / ".claude/projects"
    worked = Transcript(projects, str(code), SINCE + timedelta(days=2)).says("no, the backup must retry once only")
    Transcript(projects, str(tmp_path / "elsewhere"), SINCE + timedelta(days=2)).says("SOMEWHERE-ELSE")

    run = retro_run.run_retro(code, tmp_path / "data", [projects.parent], SINCE, until=FIRST)

    assert (stub / "order").read_text().split("\n")[:-1] == ["read fresh", "follow up", "lens pass", "synthesize"]
    assert [p.stem for p in (run / "sessions").glob("*.md")] == [worked.sid]
    assert [b["digests"] for b in json.loads((run / "batches.json").read_text())] == [[f"sessions/{worked.sid}.md"]]
    seen = (stub / "read fresh.seen").read_text()
    args = (stub / "read fresh.argv").read_text().splitlines()
    assert "sessions/" in seen and "previous" not in seen and "--add-dir" not in args and "Bash" not in args[args.index("--tools") + 1], \
        "read-fresh reads the digests in its run directory alone, before any earlier report"
    assert not (run / "permissions").exists(), "the permission data is the workflow retro's"
    assert "backup: retry once" in (run / "git/dotfiles.md").read_text()
    assert (run / "touched.md").is_file()
    assert (run / "proposed/flaky-backup.md").read_text() == ticket("proposed")
    for stage in ("follow up", "lens pass", "synthesize"):
        args = (stub / f"{stage}.argv").read_text().splitlines()
        denied = args[args.index("--disallowedTools") + 1:args.index("--allowedTools")]
        allowed = args[args.index("--allowedTools") + 1:args.index("--tools")]
        assert f"Read(/{code / 'agent/sessions'}/**)" in denied, "no stage may read the agent repo's session pages"
        page = code / "agent/sessions/0123abcd/session.md"
        assert not refused(f"git -C {code} log -p -- backup.sh", allowed, denied), "the history of the code repo is read"
        for command in (f"git -C {code} diff /dev/null {page}", f"git -C {code} diff --no-index /dev/null {page}",
                        f"git -C {code} blame --contents {page} -- backup.sh",
                        f"git -C {code / 'agent'} show HEAD:sessions/0123abcd/session.md"):
            assert refused(command, allowed, denied), f"nor a session page printed through git: {command}"
        assert [a for a in allowed if a.startswith("Edit(")] == [f"Edit(/{run}/**)"], \
            "a stage writes in its run directory alone, a proposed ticket untouched (retro-semi-automated#P5)"
    agent = code / "agent"
    assert git(agent, "show", "--name-only", "--format=%s", "HEAD").split("\n")[0] == \
        f"retro: the repo retro of {SINCE.date()} to {FIRST.date()}"
    assert (agent / "retro/report.md").is_file()


def test_a_repo_whose_agent_directory_is_no_repo_of_its_own_is_refused_with_the_reason(
        tmp_path: Path, stub: Path) -> None:
    code = tmp_path / "quartz-knowledge-base"
    code.mkdir()
    git(code, "init", "-q", "-b", "main")
    commit(code, {"agent/tickets/a.md": ticket("open"), "note.md": "1"}, "notes", SINCE + timedelta(days=1))
    head = git(code, "rev-parse", "HEAD")

    with pytest.raises(SystemExit, match=f"{code / 'agent'} is no agent repo"):
        retro_run.run_retro(code, tmp_path / "data", [tmp_path / ".claude"], SINCE, until=FIRST)

    assert git(code, "rev-parse", "HEAD") == head, "nothing was committed in the code repo"
    assert not (code / "agent/retro").exists() and not list(stub.glob("*.argv"))


def test_a_repo_retros_first_run_takes_the_eight_weeks_before_it(tmp_path: Path, stub: Path, code: Path) -> None:
    retro_run.run_retro(code, tmp_path / "data", [], until=FIRST)

    message = git(code / "agent", "log", "-1", "--format=%B")
    assert f"Retro-since: {retro_run.stamp(FIRST - timedelta(weeks=8))}" in message


@pytest.mark.parametrize("kind", ["workflow retro", "repo retro"])
def test_nothing_a_run_writes_lands_in_a_git_repository(
        tmp_path: Path, stub: Path, repo: Path, code: Path, kind: str) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    git(scratch, "init", "-q")

    with pytest.raises(SystemExit, match="inside a git work tree"):
        retro_run.run_retro(repo if kind == "workflow retro" else code, scratch / "data", [], SINCE, until=FIRST)

    assert git(scratch, "status", "--porcelain", "--untracked-files=all") == ""


def test_a_run_that_fails_before_its_stages_says_why_as_its_last_line(tmp_path: Path, stub: Path, repo: Path) -> None:
    (repo / "agent/retro/repos").write_text(f"{repo}\n{tmp_path / 'moved-away'}\n")

    with pytest.raises(SystemExit) as failed:
        retro(tmp_path, repo, FIRST, SINCE)

    assert failed.value.code == 1
    assert last_logged(tmp_path) == f"failed: the check whether it is due: {tmp_path / 'moved-away'} is no git repo"
    assert not list(stub.glob("*.argv"))


@pytest.mark.parametrize("wrong", ["the project is not there", "two seeds share a name", "a first workflow run has no --since",
                                   "the workflow retro's repo list is missing", "a repo retro's repo list has a repo with no path"])
def test_a_run_refused_before_its_stages_names_what_is_wrong_and_runs_none(
        tmp_path: Path, stub: Path, repo: Path, code: Path, wrong: str) -> None:
    since, seed, project = SINCE, [], repo
    if wrong == "the project is not there":
        project = names = tmp_path / "moved-away"
    elif wrong == "two seeds share a name":
        seed = [tmp_path / d / "REPORT.md" for d in ("retro-2026-09", "retro-2026-10")]
        for p in seed:
            p.parent.mkdir()
            p.write_text("an earlier report\n")
        names = "seed"
    elif wrong == "a first workflow run has no --since":
        since, names = None, "--since"
    elif wrong == "the workflow retro's repo list is missing":
        (repo / "agent/retro/repos").unlink()
        names = repo / "agent/retro/repos"
    else:
        project, names = code, "[quartz]"
        commit(code / "agent", {"repos.toml": '[quartz]\nintegration = "v4"\n'}, "list quartz", SINCE)

    with pytest.raises(SystemExit) as refused_:
        retro_run.run_retro(project, tmp_path / "data", [tmp_path / ".claude"], since, seed=seed, until=FIRST)

    assert str(names) in str(refused_.value.code)
    if wrong == "a repo retro's repo list has a repo with no path":
        assert "`path`" in str(refused_.value.code)
    if wrong == "the project is not there":
        assert f"{project}/agent" not in str(refused_.value.code), "the project is named missing, not its agent repo"
    assert not list(stub.glob("*.argv"))
    assert not (repo / "agent/retro/report.md").exists() and not (code / "agent/retro/report.md").exists()


def test_a_stage_that_fails_ends_the_run_there_and_the_run_log_names_it(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_FAILS_AT", "follow up")

    with pytest.raises(SystemExit) as failed:
        retro(tmp_path, repo, FIRST, SINCE)

    assert failed.value.code == 1
    assert (stub / "order").read_text().split() == ["read", "fresh", "follow", "up"], "no stage after it ran"
    assert last_logged(tmp_path).startswith("failed: follow-up exited 1"), "a stage that failed reads apart from one that left out a file"
    assert not (repo / "agent/retro/report.md").exists()


def test_a_run_that_fails_on_an_error_nobody_foresaw_says_what_it_was_as_its_last_line(
        tmp_path: Path, stub: Path, repo: Path) -> None:
    seed = tmp_path / "retro-2026-10" / "REPORT.md"  # never written: a typo in --seed
    projects = tmp_path / ".claude/projects"
    Transcript(projects, str(repo), FIRST - timedelta(days=2)).says("why is the suite so slow")

    with pytest.raises(OSError):
        retro_run.run_retro(repo, tmp_path / "data", [projects.parent], SINCE, seed=[seed], until=FIRST)

    assert last_logged(tmp_path).startswith("failed: follow-up") and str(seed) in last_logged(tmp_path)


def test_the_later_stages_read_the_seed_as_earlier_reports_and_read_fresh_does_not(
        tmp_path: Path, stub: Path, repo: Path) -> None:
    seed = tmp_path / "retro-2026-10" / "REPORT.md"
    seed.parent.mkdir()
    seed.write_text("# An earlier retro, from before the report was in git\n")
    projects = tmp_path / ".claude/projects"
    Transcript(projects, str(repo), FIRST - timedelta(days=2)).says("why is the suite so slow")

    run = retro_run.run_retro(repo, tmp_path / "data", [projects.parent], SINCE, seed=[seed], until=FIRST)

    assert "./previous/seed/REPORT.md" in (stub / "follow up.seen").read_text().split()
    assert (run / "previous/seed/REPORT.md").read_text() == seed.read_text()
    assert "seed" not in (stub / "read fresh.seen").read_text()


@pytest.mark.parametrize("report", ["a first report", "a later report"])
def test_a_commit_another_git_process_holds_the_index_for_leaves_the_agent_repo_as_it_was(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch, report: str) -> None:
    agent = repo / "agent"
    if report == "a later report":
        retro(tmp_path, repo, FIRST, SINCE)
    until = FIRST + WEEK if report == "a later report" else FIRST
    head = git(agent, "rev-parse", "HEAD")
    monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", f"touch {agent}/.git/index.lock")

    with pytest.raises(SystemExit) as failed:
        retro(tmp_path, repo, until, None if report == "a later report" else SINCE)

    (agent / ".git/index.lock").unlink()
    assert failed.value.code == 1
    assert git(agent, "rev-parse", "HEAD") == head
    assert git(agent, "status", "--porcelain", "--untracked-files=all") == "M  tickets/a.md\n", \
        "the report's files are as HEAD has them, and the session's staged ticket still staged"
    run = tmp_path / "data/agents/runs" / retro_run.dirname(until)
    said = (tmp_path / "data/agents/runs.log").read_text().split(f" {run.name} not committed: ", 1)  # git's message spans lines
    assert len(said) == 2 and "index.lock" in said[1] and str(run) in said[1], "the run log says why, and where the report is"
    assert (run / "report.md").is_file(), "the report stays in the run directory"


def test_a_commit_git_cannot_make_logs_the_command_and_what_git_printed_and_the_report_stays(
        tmp_path: Path, stub: Path, repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agent = repo / "agent"
    head = git(agent, "rev-parse", "HEAD")
    monkeypatch.setenv("STUB_BEFORE_SYNTHESIS", f"echo corrupt > {agent}/.git/index")

    with pytest.raises(subprocess.CalledProcessError):
        retro(tmp_path, repo, FIRST, SINCE)

    run = tmp_path / "data/agents/runs" / retro_run.dirname(FIRST)
    logged = (tmp_path / "data/agents/runs.log").read_text()
    assert f"failed: the commit: git -C {agent} status" in logged, logged
    assert "index" in logged and logged.rstrip("\n").endswith(f"; the report stays in {run}"), "git's own message, and where the report is"
    assert git(agent, "rev-parse", "HEAD") == head
    assert (run / "report.md").is_file()


# ── the repos a tracker plans ────────────────────────────────────────────────


def tickets(run: Path, kind: str) -> list[str]:
    """The slugs a run collected as `proposed` or `in-flight`, as its list names them and its directory holds them."""
    named = [line[2:].split(":")[0] for line in (run / f"{kind}.md").read_text().splitlines() if line.startswith("- ")]
    assert named == sorted(p.stem for p in (run / kind).glob("*.md"))
    return named


def test_a_repo_retro_reads_every_repo_its_tracker_plans_and_keeps_one_report(
        tmp_path: Path, stub: Path, code: Path, quartz: Path) -> None:
    agent = code / "agent"
    (agent / "tickets/backup-timer.md").write_text(ticket("review"))  # a session's edit, staged
    git(agent, "add", "tickets/backup-timer.md")

    run = retro_run.run_retro(code, tmp_path / "data", [], SINCE, until=FIRST)

    assert tickets(run, "proposed") == ["flaky-backup", "rotate-keys", "search-index"]
    assert tickets(run, "in-flight") == ["backup-timer", "theme-toggle"]
    assert sorted(p.name for p in (run / "git").glob("*.md")) == ["dotfiles.md", "quartz-knowledge-base.md", "secrets.md"]
    assert "quartz: dark mode" in (run / "git/quartz-knowledge-base.md").read_text()
    assert "THEME-TOGGLE-REPORT" in (run / "git/dotfiles.md").read_text(), "the tracker's worker reports are read"
    assert "- 1 quartz.config.ts" in (run / "touched.md").read_text().split(f"## {quartz}")[1]
    assert f"- {quartz}" in (run / "prompts/lens-pass.md").read_text().split("## Steps")[0], "the lens pass reads quartz's code"
    assert json.loads((run / "run.json").read_text())["code"] == {
        "dotfiles": str(code), "quartz-knowledge-base": str(quartz), "secrets": str(code / "secrets")}, "each named as in git/"
    args = (stub / "lens pass.argv").read_text().splitlines()
    denied = args[args.index("--disallowedTools") + 1:args.index("--allowedTools")]
    allowed = args[args.index("--allowedTools") + 1:args.index("--tools")]
    assert str(quartz) in args[args.index("--add-dir") + 1:args.index("--disallowedTools")]
    assert not refused(f"git -C {quartz} log -p -- quartz.config.ts", allowed, denied), "the listed repo's history is read"
    subject, _, *files = git(agent, "show", "--name-only", "--format=%s", "HEAD").split("\n")
    assert subject == f"retro: the repo retro of {SINCE.date()} to {FIRST.date()}"
    assert [f for f in files if f] == ["retro/report.html", "retro/report.md"]
    assert git(agent, "diff", "--cached", "--name-only").split() == ["tickets/backup-timer.md"], \
        "nothing else is committed in the agent repo, nor unstaged"
    assert not (quartz / "agent").exists()


@pytest.mark.parametrize("why", ["it has an agent repo of its own", "its table says retro = false",
                                 "its table says retro = false, and it sits inside the project's repo"])
def test_a_repo_retro_leaves_out_a_listed_repo_its_own_tracker_reads_or_its_table_leaves_out(
        tmp_path: Path, stub: Path, code: Path, quartz: Path, why: str) -> None:
    """The dotfiles' list names jarvis, whose own tracker's retro reads it, the knowledge base max
    writes himself, or the secrets inside the dotfiles, which `retro = false` leaves out: neither
    its code and git, nor the sessions that worked in it alone, are this retro's."""
    agent = code / "agent"
    listing = (agent / "repos.toml").read_text()
    if why.endswith("inside the project's repo"):
        other = code / "secrets"
        listing = listing.replace('path = "secrets"\n', 'path = "secrets"\nretro = false\n')
    else:
        other = tmp_path / ("jarvis" if why.startswith("it has") else "kb")
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        if why.startswith("it has"):
            (other / "agent").mkdir()
            git(other / "agent", "init", "-q", "-b", "main")
            commit(other / "agent", {"tickets/x.md": ticket("proposed")}, "file x", SINCE + timedelta(days=1))
        listing += f'\n[{other.name}]\npath = "../{other.name}"\n' + ("" if why.startswith("it has") else "retro = false\n")
    commit(other, {"main.py": "1"}, "OTHER-REPO-COMMIT", SINCE + timedelta(days=1))
    commit(agent, {"repos.toml": listing}, f"list {other.name}", SINCE + timedelta(days=1))
    projects = tmp_path / ".claude/projects"
    in_quartz = Transcript(projects, str(quartz), SINCE + timedelta(days=2)).says("the graph is wrong")
    Transcript(projects, str(other), SINCE + timedelta(days=2)).says("OTHER-REPO-SESSION")

    run = retro_run.run_retro(code, tmp_path / "data", [projects.parent], SINCE, until=FIRST)

    read = {"dotfiles.md", "quartz-knowledge-base.md", "secrets.md"} - {f"{other.name}.md"}
    assert {p.name for p in (run / "git").glob("*.md")} == read
    assert f"## {other}" not in (run / "touched.md").read_text()
    assert f"- {other}\n" not in (run / "prompts/lens-pass.md").read_text()
    assert [p.stem for p in (run / "sessions").glob("*.md")] == [in_quartz.sid]
    assert not any("OTHER-REPO" in p.read_text() for p in run.rglob("*.md"))


def test_a_repo_retro_whose_tracker_lists_a_repo_that_is_not_there_says_why(tmp_path: Path, stub: Path, code: Path) -> None:
    commit(code / "agent", {"repos.toml": '[gone]\npath = "../moved-away"\n'}, "list a repo", SINCE)

    with pytest.raises(SystemExit) as failed:
        retro_run.run_retro(code, tmp_path / "data", [], SINCE, until=FIRST)

    assert failed.value.code == 1
    assert last_logged(tmp_path, "dotfiles") == f"failed: the check whether it is due: {tmp_path / 'moved-away'} is no git repo"
    assert not list(stub.glob("*.argv"))


# ── the nightly check ────────────────────────────────────────────────────────
# The ticket's rule (retro-runs-after-ten-merges) holds on the gate's own inputs: the count of
# merges, the starts of earlier runs and the newest commit. What feeds it is read from scratch
# repos: the merges each trunk took, the newest commit, and the starts in a run log. A gated run
# through the whole command shows the three reach the gate, read from the run log and from which
# stages ran.

DAY = timedelta(days=1)
BRANCHES = itertools.count()
A_COMMIT = f"a commit at {retro_run.stamp(FIRST)} in /repo (0123abc)"


@pytest.fixture
def east(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A host ten hours east of UTC, whose day starts at 14:00 UTC: a gated run's days are the
    host's calendar days. A POSIX zone string, which needs no zone database."""
    monkeypatch.setenv("TZ", "EAST-10")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_gated_run_waits_for_its_number_of_merges() -> None:
    assert retro_run.gate(10, 9, FIRST, FIRST + DAY, [], A_COMMIT) == ("", (
        f"9 of 10 merges into its trunks since {retro_run.stamp(FIRST)}, "
        f"and its 14-day backstop falls due at {retro_run.stamp(FIRST + 14 * DAY)}"))
    assert retro_run.gate(10, 10, FIRST, FIRST + DAY, [], A_COMMIT) == (
        f"10 merges into its trunks since {retro_run.stamp(FIRST)}", "")


def test_a_day_with_many_merges_starts_one_run(east: None) -> None:
    ran = [FIRST + DAY]  # 12:00 on the host
    assert retro_run.gate(10, 20, FIRST + DAY, FIRST + DAY + timedelta(hours=11), ran, A_COMMIT) == ("", (
        f"due (20 merges into its trunks since {retro_run.stamp(FIRST + DAY)}), "
        f"but 1 run started today, the most it takes")), "13:00 UTC is the same host day as 02:00 UTC, 12:00 and 23:00 there"
    assert retro_run.gate(10, 20, FIRST + DAY, FIRST + DAY + timedelta(hours=13), ran, A_COMMIT)[0], \
        "15:00 UTC is the next host day, though the same UTC day"


def test_no_more_than_three_gated_runs_start_in_any_seven_days() -> None:
    starts, ran = [], []
    for day in range(1, 9):
        now = FIRST + day * DAY
        due, held = retro_run.gate(1, 1, now - DAY, now, starts, A_COMMIT)
        if due:
            ran.append(day)
            starts.append(now)
        else:
            last_held = held

    assert ran == [1, 2, 3, 8], "day 8's seven days hold days 2 and 3 alone"
    assert last_held.endswith("but 3 runs started in the 7 days to today, the most it takes")


def test_a_gated_run_with_a_commit_and_too_few_merges_is_due_fourteen_days_after_its_last_and_with_no_commit_never() -> None:
    assert retro_run.gate(10, 0, FIRST, FIRST + 13 * DAY, [], A_COMMIT)[0] == ""
    assert retro_run.gate(10, 0, FIRST, FIRST + 14 * DAY, [], A_COMMIT) == (f"the 14-day backstop, with {A_COMMIT}", "")
    assert retro_run.gate(10, 0, FIRST, FIRST + 60 * DAY, [], "") == ("", (
        f"0 of 10 merges into its trunks since {retro_run.stamp(FIRST)}, and with no commit since then, no backstop either"))


def test_the_starts_a_run_log_holds_are_its_started_lines_alone_whatever_a_message_runs_over(tmp_path: Path) -> None:
    log = tmp_path / "runs.log"
    retro_run.Log(log, FIRST.strftime(retro_run.RUN_NAME))("started: WORKFLOW of /repo, a to b")
    with log.open("a") as f:
        f.write("2026-10-13T00:00:00Z 2026-10-13T000000Z failed: collect: git log exited 128: fatal: x\n"
                "hint:\n\nhint: see git help\n")

    assert retro_run.started(log) == [FIRST]
    assert retro_run.started(tmp_path / "never-written.log") == []


def merge(repo: Path, when: datetime, n: int = 1, trunk: str = "main", commits: int = 1, catch_up: bool = False) -> None:
    """`n` branches of `commits` commits each, every one merged into `trunk` with a merge commit, at
    `when`; with `catch_up`, each first merges in a commit landed on the trunk after it branched."""
    for _ in range(n):
        branch = f"work-{next(BRANCHES)}"
        git(repo, "checkout", "-qb", branch, trunk)
        for i in range(commits):
            commit(repo, {f"{branch}-{i}": "1"}, f"{branch}: step {i}", when)
        if catch_up:
            git(repo, "checkout", "-q", trunk)
            commit(repo, {f"{branch}-trunk": "1"}, f"{trunk} moves on", when)
            git(repo, "checkout", "-q", branch)
            git(repo, "merge", "-q", "--no-ff", "-m", f"Merge {trunk} into {branch}", trunk, when=when)
        git(repo, "checkout", "-q", trunk)
        git(repo, "merge", "-q", "--no-ff", "-m", f"Merge branch '{branch}'", branch, when=when)


def test_the_merges_counted_are_those_each_trunk_took_since_the_period_began_and_a_branchs_commits_count_for_none(
        code: Path, quartz: Path) -> None:
    merge(code, SINCE - DAY)
    merge(code, SINCE + DAY, n=2, commits=2, catch_up=True)
    commit(code, {"direct.sh": "1"}, "a commit on the trunk itself", SINCE + DAY)
    git(code, "checkout", "-qb", "unmerged")
    merge(code, SINCE + DAY, trunk="unmerged")
    git(code, "checkout", "-q", "main")
    merge(quartz, SINCE + DAY, trunk="v4")
    git(quartz, "checkout", "-qb", "draft")
    merge(quartz, SINCE + DAY, trunk="draft")

    assert retro_collect.merges([code, quartz], SINCE, {quartz.resolve(): "v4"}) == 3


def test_a_merge_that_landed_at_origin_alone_counts_and_origin_head_names_the_trunk(tmp_path: Path, code: Path) -> None:
    """A pull request's merge is at origin until max pulls; a trunk that is neither main nor master
    is the one origin/HEAD names."""
    git(code, "branch", "-qm", "main", "trunk")
    origin, other = tmp_path / "origin.git", tmp_path / "other"
    git(tmp_path, "clone", "-q", "--bare", str(code), str(origin))
    git(code, "remote", "add", "origin", str(origin))
    git(code, "fetch", "-q", "origin")
    git(code, "remote", "set-head", "origin", "trunk")
    git(tmp_path, "clone", "-q", str(origin), str(other))
    merge(code, SINCE + DAY, trunk="trunk")
    merge(other, SINCE + DAY, trunk="trunk")
    git(other, "push", "-q", "origin", "trunk")
    git(code, "fetch", "-q", "origin")

    assert retro_collect.merges([code], SINCE, {}) == 2


def test_the_newest_commit_since_the_period_began_is_on_any_branch_of_any_repo(code: Path, quartz: Path) -> None:
    git(code, "checkout", "-qb", "worker")
    commit(code, {"wip.sh": "1"}, "on a branch", SINCE + 2 * DAY)
    sha = git(code, "rev-parse", "HEAD").strip()
    git(code, "checkout", "-q", "main")

    assert retro_collect.latest_commit([quartz, code], SINCE) == (
        f"a commit at {retro_run.stamp(SINCE + 2 * DAY)} in {code.resolve()} ({sha[:7]})")
    assert retro_collect.latest_commit([code, quartz], SINCE + 3 * DAY) == ""


def last_started(tmp_path: Path, repo: str) -> str:
    return next(line for line in reversed((tmp_path / f"data/{repo}/runs.log").read_text().splitlines()) if " started: " in line)


def gated(tmp_path: Path, project: Path, until: datetime, needed: int = 10, since: datetime | None = None) -> int:
    """The exit status of a gated run of `project`'s retro at `until`: 0 where it ran and committed."""
    try:
        retro_run.run_retro(project, tmp_path / "data", [], since, until=until, after_merges=needed)
    except SystemExit as e:
        return e.code
    return 0


def test_a_gated_repo_retro_counts_the_merges_into_the_trunk_of_every_repo_its_tracker_plans_and_its_runs_hold_it(
        tmp_path: Path, stub: Path, code: Path, quartz: Path, east: None) -> None:
    merge(code, SINCE + DAY)
    merge(quartz, SINCE + DAY, trunk="v4")
    git(quartz, "checkout", "-qb", "draft")
    merge(quartz, SINCE + DAY, trunk="draft")

    assert gated(tmp_path, code, FIRST, needed=3, since=SINCE) == retro_run.SKIPPED, \
        "a merge into another branch than its trunk counts for none"
    assert last_logged(tmp_path, "dotfiles") == (
        f"skipped: 2 of 3 merges into its trunks since {retro_run.stamp(SINCE)}, "
        f"and its 14-day backstop falls due at {retro_run.stamp(SINCE + 14 * DAY)}")
    assert not list(stub.glob("*.argv"))

    merge(quartz, SINCE + DAY, trunk="v4")
    assert gated(tmp_path, code, FIRST, needed=3, since=SINCE) == 0
    assert last_started(tmp_path, "dotfiles").endswith(f"; due: 3 merges into its trunks since {retro_run.stamp(SINCE)}")

    merge(code, FIRST + timedelta(hours=1))
    assert gated(tmp_path, code, FIRST + timedelta(hours=2), needed=1) == retro_run.SKIPPED
    assert last_logged(tmp_path, "dotfiles").endswith("but 1 run started today, the most it takes")


def test_a_gated_workflow_retro_counts_the_merges_into_the_agents_repos_trunk_alone(
        tmp_path: Path, stub: Path, repo: Path, code: Path) -> None:
    """The repos `retro/repos` lists are read for their git, and their merges count for none."""
    (repo / "agent/retro/repos").write_text(f"{repo}\n{code}\n")
    merge(code, SINCE + DAY)
    trunk = git(repo, "branch", "--show-current").strip()
    merge(repo, SINCE + DAY, n=2, trunk=trunk)
    with pytest.raises(SystemExit):
        retro_run.run_retro(repo, tmp_path / "data", [], SINCE, until=FIRST - DAY, after_merges=3)
    assert last_logged(tmp_path).startswith("skipped: 2 of 3 merges")

    merge(repo, SINCE + DAY, trunk=trunk)
    retro_run.run_retro(repo, tmp_path / "data", [], SINCE, until=FIRST, after_merges=3)

    assert last_started(tmp_path, "agents").endswith(f"; due: 3 merges into its trunks since {retro_run.stamp(SINCE)}")
    [run] = (tmp_path / "data/agents/runs").iterdir()
    assert json.loads((run / "run.json").read_text())["code"] == {"agents": str(repo)}, "probe.py runs the code the lens pass reads alone"
    assert last_logged(tmp_path).startswith("committed ")


def test_a_gated_run_on_a_repo_with_no_trunk_fails_naming_it(tmp_path: Path, stub: Path, code: Path) -> None:
    git(code, "branch", "-qm", "main", "work")

    assert gated(tmp_path, code, FIRST) == 1
    assert last_logged(tmp_path, "dotfiles").startswith(
        f"failed: the check whether it is due: {code} has no trunk to count merges on")
    assert not list(stub.glob("*.argv"))
