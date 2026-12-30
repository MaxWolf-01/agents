# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""What `shown` joins, and what it says it cannot. Run: uv run test_shown.py

The seams are the parts of the join, each a call over what is on record: a session's records and transcript, the run log's
lines, a tracker's history as git prints it. The model that reads his words is stood in for at `model_call.answer`, and
the machine's own logs by the check's. The oracle is agent/tickets/what-became-of-a-page-is-on-record.md.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import model_call
import readings
import session_log
import shown
import trial
from session_checks import DRAWN
from session_page import AGENT_REPO, pages_directory
from shown import Reader, Round, Thing, builds, by, by_chance, named, page_of, steps, told, wilson, with_tickets, wrote

DAY = datetime(2026, 12, 20, tzinfo=UTC)


def at(hour: float) -> str:
    return (DAY + timedelta(hours=hour)).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(site: str, hour: float, ticket: str = "", **fields: object) -> dict:
    return {"site": site, "at": at(hour), "ticket": ticket, "repo": "lamp", "host": "pc", "model": "opus", "ran": ["claude-haiku-5-5", "claude-opus-5-6"],
            "effort": "medium", "session": None, "range": "", "duration_s": 60, **fields}


def call(hour: float, tool: str, model: str = "claude-opus-5-6", effort: str = "high", **given: str) -> dict:
    return {"type": "assistant", "timestamp": at(hour), "effort": effort,
            "message": {"model": model, "content": [{"type": "text", "text": "…"}, {"type": "tool_use", "id": "", "name": tool, "input": given}]}}


def says(hour: float, text: str) -> dict:
    return {"type": "user", "timestamp": at(hour), "message": {"role": "user", "content": text}}


@pytest.fixture
def machine(registry: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A machine with nothing on record yet, its projects and logs under `tmp_path`. Handed back: the directory of one
    session, in the project `lamp`."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for name, where in (("RUNS", "runs.jsonl"), ("WORKLOGS", "dispatch"), ("COPIES", "copies")):
        monkeypatch.setattr(shown, name, tmp_path / where)
    monkeypatch.setattr(readings, "READINGS", tmp_path / "logs" / "readings.jsonl")
    monkeypatch.setattr(shown, "git", lambda agent, *args, given="": "")
    monkeypatch.setattr(shown, "ProcessPoolExecutor", lambda *_: nullcontext())
    (tmp_path / "lamp" / "agent" / "tickets").mkdir(parents=True)
    directory = pages_directory(registry.parent, DRAWN)
    (directory / "turns").mkdir(parents=True)
    (directory / AGENT_REPO).write_text(f"{tmp_path / 'lamp' / 'agent'}\n")
    return directory


def write_session(directory: Path, turns: dict[int, tuple[float, str]], *entries: dict) -> None:
    """The session's records, each written at an hour and linking what it is given, and its transcript."""
    for number, (hour, links) in turns.items():
        (directory / "turns" / f"{number:02d}.md").write_text(f"---\ndate: 2026-12-20\nwritten: {at(hour)}\n---\n\n# Turn {number}\n\n{links}\n")
    transcript = directory.parents[1] / "projects" / "-lamp" / f"{directory.name}.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text("".join(json.dumps(e) + "\n" for e in entries))


def answering(monkeypatch: pytest.MonkeyPatch, reply: str) -> list[str]:
    asked: list[str] = []
    monkeypatch.setattr(model_call, "answer", lambda system, prompt, **how: asked.append(prompt) or f"So: {reply}")
    return asked


def printed_by_git(history: str) -> Callable[..., str]:
    """What git prints of a tracker with this history, for each command `steps_of` gives it; the n-th commit is `c<n>`."""
    commits = {f"c{n}": commit for n, commit in enumerate(history.split("\x01")[1:], 1)}

    def git(agent: Path, *args: str, given: str = "") -> str:
        if "rev-parse" in args:
            return f"{[*commits][-1]}\n"
        return "".join(f"\x01{name} {commits[name]}" for name in given.split()) if "--stdin" in args else "\n".join(commits)

    return git


def the(kind: str, record: dict) -> list[Thing]:
    return [t for t in record["things"] if t.kind == kind]


# ---- pages ------------------------------------------------------------------


def test_a_pages_rounds_carry_what_made_each_and_his_words_on_it(machine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page shown, sent back, changed and taken, and in between linked once more as it was, which is no round of its own."""
    asked = answering(monkeypatch, '{"remarks": [2, 0], "sent_back": [1], "became": "took"}')
    page, link = str(machine / "show" / "plan.html"), "[The plan](show/plan.html)"
    write_session(
        machine, {1: (2, link), 2: (4, link), 3: (6, link), 4: (8, "Merged.")},
        says(1, "draw the plan"), {"type": "user", "isMeta": True, "timestamp": at(1), "message": {"content": "Base directory: /p/mx/1.2.5/skills/show"}},
        call(1.5, "Write", "claude-opus-5-5", "medium", file_path=page), says(3, "too crammed"), says(3.1, "Job lint ended with exit 0 after 20 s: `x`."),
        says(3.2, "Job lint lost its runner after 20 s, so nothing will tell how it ends: `x`."),
        says(5, "and the colours?"), call(5.5, "Bash", command=f"sed -i s/a/b/ {page} && cold-read {page}"), says(7, "yes, that one"))
    (tmp_path / "runs.jsonl").write_text(json.dumps(run("cold-read", 5.51, about=page)) + "\nnot json\n{\"id\"{}\n")
    record = shown.joined(DAY, read=True)
    (thing,) = the("page", record)
    assert (thing.name, thing.where, thing.became, thing.missing) == (f"session-pages/{DRAWN}/show/plan.html", DRAWN, "took", ())
    assert thing.rounds == (Round(at(2), "opus 5.5", "medium", "1.2.5", "", ("too crammed", "and the colours?"), True, 2),
                            Round(at(6), "opus 5.6", "high", "1.2.5", "", ("yes, that one",), False, 0))
    assert thing.readers == (Reader("cold-read", "opus 5.6", "medium"),)
    assert "too crammed" in asked[0] and "Turn 3" in asked[0]
    assert shown.joined(DAY, read=True)["things"] == record["things"] and len(asked) == 1, "the same words are read once"


def test_the_log_says_whether_a_page_shown_again_had_changed_and_by_what_it_was_made(machine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The hook's line is content and version as they were, where the transcript only hints at them."""
    answering(monkeypatch, '{"remarks": [0, 0], "sent_back": [], "became": "took"}')
    page, link = str(machine / "show" / "plan.html"), "[The plan](show/plan.html)"
    write_session(machine, {1: (2, link), 2: (4, link), 3: (6, link)}, call(1, "Write", file_path=page), call(3, "Edit", file_path=page),
                  call(5, "Read", file_path="/p/mx/1.2.5/skills/show/SKILL.md"), says(7, "fine"))
    for turn, digest in ((1, "a"), (2, "a"), (3, "b")):
        session_log.log(DRAWN, shown=[{"path": page, "digest": digest}], turn=turn, mx={"version": "1.2.7", "skills": "abc"})
    (thing,) = the("page", shown.joined(DAY, read=True))
    assert [(r.at, r.mx, r.skills) for r in thing.rounds] == [(at(2), "1.2.7", "abc"), (at(6), "1.2.7", "abc")]


def test_pages_of_two_projects_at_one_path_are_two(machine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One is linked from its project's own checkout, then from a worktree of it; the other project's is another page."""
    answering(monkeypatch, '{"remarks": [0, 0], "sent_back": [], "became": "took"}')
    other = machine.parent / "0b0b0b0b-0000-4000-8000-000000000000"
    (other / "turns").mkdir(parents=True)
    (tmp_path / "desk" / "agent" / "tickets").mkdir(parents=True)
    (other / AGENT_REPO).write_text(f"{tmp_path / 'desk' / 'agent'}\n")
    made = [call(hour, "Write", file_path=str(tmp_path / where / "agent/show/x/index.html")) for hour, where in ((1, "lamp"), (3, "lamp-x"), (5, "desk"))]
    write_session(machine, {1: (2, "[S](agent/show/x/index.html)"), 2: (4, f"[S]({tmp_path}/lamp-x/agent/show/x/index.html)")}, *made[:2], says(4.5, "yes"))
    write_session(other, {1: (6, "[S](agent/show/x/index.html)")}, made[2], says(7, "good"))
    (tmp_path / "runs.jsonl").write_text(json.dumps(run("cold-read", 5, about=f"{tmp_path}/desk/agent/show/x/index.html")) + "\n")
    assert [([r.words for r in t.rounds], len(t.readers)) for t in the("page", shown.joined(DAY, read=True))] == [([(), ("yes",)], 0), ([("good",)], 1)]


def test_a_page_in_a_tickets_directory_is_its_workers(machine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The session that links it did not make it; the last worker that ran before it was shown did."""
    answering(monkeypatch, '{"remarks": [0, 0], "sent_back": [], "became": "lay"}')
    write_session(machine, {1: (4, "[Shapes](agent/prototypes/shapes/index.html)"), 2: (8, "[Shapes](agent/prototypes/shapes/index.html)")}, says(9, "next"))
    lines = [run("worker", 1, "shapes", effort="low"), run("worker", 3, "shapes", mx={"version": "1.2.7", "skills": "abc"}), run("worker", 6, "shapes"),
             run("worker", 3.5, "shapes", repo="other", effort="max"), run("worker", 9, "shapes"), run("cold-read", 3, "shapes", about="/w/lamp-shapes/agent/prototypes/shapes/index.html")]
    (tmp_path / "runs.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))
    (thing,) = the("prototype", shown.joined(DAY, read=True))
    assert [(r.model, r.effort, r.mx) for r in thing.rounds] == [("opus 5.6", "medium", "1.2.7"), ("opus 5.6", "medium", "")]
    assert thing.missing == (shown.NO_MX,) and thing.readers == (Reader("cold-read", "opus 5.6", "medium"),)


def test_each_round_is_its_last_makers(machine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page its session drew, a worker redid, and the session then put right."""
    link, page = "[S](agent/prototypes/shapes/index.html)", str(tmp_path / "lamp/agent/prototypes/shapes/index.html")
    write_session(machine, {1: (2, link), 2: (6, link), 3: (9, link)}, call(1, "Write", file_path=page), call(8, "Edit", file_path=page))
    (tmp_path / "runs.jsonl").write_text("".join(json.dumps(run("worker", hour, "shapes", effort="low")) + "\n" for hour in (4, 7)))
    (thing,) = the("prototype", shown.joined(DAY, read=True))
    assert [r.effort for r in thing.rounds] == ["high", "low", "high"]


def test_a_page_a_subagent_drew_is_its_models(machine: Path) -> None:
    page = str(machine / "show" / "plan.html")
    write_session(machine, {1: (4, "[The plan](show/plan.html)")}, call(1, "Agent", prompt=f"draw {page}"), call(3, "Bash", command=f"render-lint {page}"))
    for name, drew in (("a", page), ("b", "/w/notes.md")):
        transcript = machine.parents[1] / "projects" / "-lamp" / DRAWN / "subagents" / f"agent-{name}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(json.dumps(call(2, "Write", "claude-sonnet-5-6", "low", file_path=drew)) + "\n")
    (thing,) = the("page", shown.joined(DAY, read=True))
    assert (thing.rounds[0].model, thing.rounds[0].effort) == ("sonnet 5.6", "low")


def test_an_accounts_words_are_read_by_a_run_under_it_alone(machine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another account's session is joined all the same, and what a run under that account read is there for every other."""
    asked = answering(monkeypatch, '{"remarks": [0], "sent_back": [], "became": "took"}')
    write_session(machine, {1: (2, "[A](show/a.html)")}, says(3, "good"))
    own = machine.parents[1]
    monkeypatch.setattr(shown, "home", lambda: own.parent / "another")
    (thing,) = the("page", shown.joined(DAY, read=True))
    assert (thing.became, thing.rounds[0].words, asked) == ("", ("good",), []) and shown.OTHERS_WORDS in thing.missing
    monkeypatch.setattr(shown, "home", lambda: own)
    shown.joined(DAY, read=True)
    monkeypatch.setattr(shown, "home", lambda: own.parent / "another")
    assert the("page", shown.joined(DAY, read=True))[0].became == "took" and len(asked) == 1


def test_what_cannot_be_joined_is_said_with_why(machine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page no call of the session wrote; and a session whose transcript or records cannot be read."""
    asked = answering(monkeypatch, "no idea")
    write_session(machine, {1: (2, "[A](show/a.html)"), 2: (4, "[B](show/b.html)"), 3: (5, "Nothing more.")}, says(3, "hm"), call(3.5, "Bash", command="cold-read show/b.html"))
    (machine / "turns" / "04.md").write_text("---\ndate: 2026-12-20\n---\n\n# Undated\n\n[C](show/c.html)\n")
    for name, text in (("gone", "---\ndate: 2026-12-20\n---\n\n# T\n"), ("odd", "no frontmatter")):
        (machine.parent / name / "turns").mkdir(parents=True)
        (machine.parent / name / "turns" / "01.md").write_text(text)
    (machine.parents[1] / "projects" / "-lamp" / "odd.jsonl").write_text("")
    record = shown.joined(DAY, read=True)
    a, b = the("page", record)
    assert (a.became, a.missing) == ("", (shown.NO_READING, shown.NO_MAKER, shown.NO_MX, shown.NO_READER))
    assert b.became == "lay" and len(asked) == 1, "silence needs no model"
    assert record["unread_sessions"] == {"its transcript is not on this machine": 1, "a record of it does not parse": 1}
    answering(monkeypatch, '{"sent_back": [], "became": "liked", "remarks": [0]}')
    assert the("page", shown.joined(DAY, read=True))[0].became == "", "an outcome that is none is no reading"
    answering(monkeypatch, '{"remarks": [1, 1], "sent_back": [], "became": "took"}')
    assert the("page", shown.joined(DAY, read=True))[0].became == "", "nor is a count of remarks for another number of rounds"
    answering(monkeypatch, '{"sent_back": [], "became": "took"}')
    assert the("page", shown.joined(DAY, read=True))[0].became == "", "nor one with no count, which is not a count of none"


@pytest.mark.parametrize("path, page", [
    ("/w/agents-x/agent/show/x/round-2/spec.html", "agent/show/x/round-2/spec.html"), ("/w/agent/show/x/spec.svg", ""), ("/w/docs/a.html", "")])
def test_a_page_is_the_same_from_every_worktree(path: str, page: str) -> None:
    assert page_of(Path(path)) == page


def test_a_page_a_command_of_mxs_rendered_is_none(tmp_path: Path) -> None:
    diff = tmp_path / "agent" / "show" / "x" / "diff.html"
    diff.parent.mkdir(parents=True)
    diff.write_text('<meta name="diffview-code" content="x">')
    assert page_of(diff) == ""


@pytest.mark.parametrize("command, did", [
    ("cat > show/a.html <<'E'", True), ("cat show/a.html", False), ("python3 build.py show/a.html", True), ("render-lint show/a.html", False),
    ("cd x && sed -i s/a/b/ show/a.html && cold-read show/a.html | head", True), ("ls show", False),
    ("sed -n 1,40p show/a.html", False), ("cp show/a.html /tmp/x.html", False), ("cp /tmp/x.html $D/a.html", True), ("cp /tmp/a.html agent/show/", True),
    ("cat > show/b/a.html <<'E'\n<p>\nE", False), ("cat > turns/02.md <<'E'\n- see [it](show/a.html)\nE", False), ("git show x:a.html > show/a.html", True),
    ("python3 - $D/a.html <<'E'\nPath(sys.argv[1]).write_text(s)\nE", True), ("python3 - $D/a.html <<'E'\nprint(1)\nE", False),
    ("python3 -c \"open('show/a.html', 'w')\"", True), ("uv run --with playwright python shot.py file:///w/show/a.html", False), ("render-lint b-a.html", False)])
def test_a_shell_command_wrote_a_page_only_where_it_writes_that_one(command: str, did: bool) -> None:
    assert wrote(shown.Call(DAY, "", "", "Bash", {"command": command}), "agent/show/a.html") == did


def test_a_script_that_writes_a_page_is_its_maker() -> None:
    script = {"file_path": "/w/show/build.py", "content": 'Path("a.html").write_text(page)'}
    assert wrote(shown.Call(DAY, "", "", "Write", script), "agent/show/a.html")
    assert not wrote(shown.Call(DAY, "", "", "Write", script | {"file_path": "/w/turns/01.md"}), "agent/show/a.html")


# ---- builds -----------------------------------------------------------------


def commit(hour: float, slug: str, *lines: str, gone: bool = False) -> str:
    stamp = int((DAY + timedelta(hours=hour)).timestamp())
    head = "deleted file mode 100644\n" if gone else ""
    return f"\x01{stamp}\n\ndiff --git a/tickets/{slug}.md b/tickets/{slug}.md\n{head}--- a/x\n+++ b/x\n@@ -1 +1 @@\n" + "".join(f"{line}\n" for line in lines)


HISTORY = "".join([
    commit(0, "warm-preset", "+status: open"), commit(1, "warm-preset", "-status: open", "+status: claimed"),
    commit(3, "warm-preset", "-status: claimed", "+status: review", "+**The worker's closing comment**"),
    commit(4, "warm-preset", "+**2026-12-20 12:00, max**", "+", "+the knob sticks", "+", "+> badly", "+", "+What it asks for, the agent's reading"), commit(5, "warm-preset", "-status: review", "+status: claimed"),
    commit(7, "warm-preset", "-status: claimed", "+status: review"),
    commit(8, "warm-preset", "-status: review", "+status: done", "+  - Ruled 2026-12-20: keep it"), commit(9, "warm-preset", "-status: done", gone=True),
    commit(2, "quiet", "+status: claimed"), commit(6, "quiet", "-status: claimed", "+status: done", "+**2026-12-20, the orchestrator's design after max's answers**"),
    commit(6, "in-line", "+status: review"), commit(6, "idle", "+status: open"),
    commit(6, "bad-idea", "+status: review"), commit(7, "bad-idea", "-status: review", gone=True),
    commit(6, "again", "+status: review"), commit(7, "again", "-status: review", "+status: open"),
    commit(6, "reopened", "+status: review"), commit(7, "reopened", "-status: review", "+status: done"),
    commit(8, "reopened", "-status: done", "+status: open", "+", "+**2026-12-20 12:00, max**: it still sticks"), commit(9, "reopened", "-status: open", "+status: review"),
    commit(6, "quoting", "+status: open"), commit(7, "quoting", "+status: done").replace("@@ -1 +1 @@", "@@ -40,0 +41 @@"),
    "\x011\n\ndiff --git a/README.md b/README.md\n+status: done\n",
])


def test_a_builds_rounds_are_its_reviews_and_its_outcome_its_tickets() -> None:
    runs = [run("worker", 1, "warm-preset", mx={"version": "1.2.6", "skills": "abc"}, tried={"calm": "low"}), run("worker", 2, "warm-preset", repo="other"),
            run("worker", 6, "warm-preset", effort="high"), run("review", 2, "warm-preset", model="gemini-4-neon", ran=["gemini-4-neon"], effort="low")]
    worklogs = shown.started_in(f"{at(5.9)} runner: started warm-preset on claude-opus-5-6 at high effort with claude 2.1 and mx 1.2.7 (dispatch-1)\n"
                                f"{at(5)} runner: started quiet on claude-opus-5-5 at low effort with claude 2.1 and mx 1.2.5 (dispatch-2)\n")
    things = {t.name: t for t in builds("lamp", steps(HISTORY), runs, worklogs)}
    assert {name: t.became for name, t in things.items()} == {
        "warm-preset": "took", "quiet": "landed", "in-line": "waiting", "bad-idea": "dropped", "again": "sent back", "reopened": "waiting"}
    assert [r.sent_back for r in things["reopened"].rounds] == [True, False]
    warm = things["warm-preset"]
    assert warm.rounds == (
        Round(at(3), "opus 5.6", "medium", "1.2.6", "abc", ("**2026-12-20 12:00, max**\n\nthe knob sticks\n\n> badly",), True, came_to="amended", by="user"),
        Round(at(7), "opus 5.6", "high", "1.2.7", "", ("- Ruled 2026-12-20: keep it",), False, came_to="accepted", by="user"))
    assert {name: [(r.came_to, r.by) for r in things[name].rounds] for name in ("quiet", "in-line", "bad-idea", "again", "reopened")} == {
        "quiet": [("accepted", "agent")], "in-line": [("", "")], "bad-idea": [("dropped", "agent")], "again": [("redone", "agent")], "reopened": [("redone", "user"), ("", "")]}
    assert warm.tried == {"calm": "low"}, "every round of a ticket is on one side"
    assert warm.readers == (Reader("review", "gemini 4 neon", "low"),) and warm.missing == ()
    assert (things["quiet"].rounds[0].model, things["quiet"].rounds[0].mx) == ("opus 5.5", "1.2.5"), "a run the log lost, by its worklog"
    assert things["in-line"].missing == (shown.NO_WORKER, shown.NO_MX, shown.NO_READER)


def test_a_review_that_named_no_ticket_is_its_worktrees_or_its_siblings() -> None:
    runs = [run("worker", 1, "preset"), run("worker", 1, "warm-preset"), run("review", 2, session="s1", range="a..b"),
            run("review", 2, session="s2", range="a..b"), run("review", 2, session="s3"), run("cold-read", 2, session="s1")]
    directories = {"s1": "-home-agent-lamp-warm-preset", "s2": "-state-lamp-a--b-checkout", "s3": "-home-max-lamp"}
    assert [r["ticket"] for r in with_tickets(runs, directories)] == ["preset", "warm-preset", "warm-preset", "warm-preset", "", ""]


def test_a_machines_trackers_and_worker_transcripts_are_found(machine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_session(machine, {1: (2, "Nothing shown.")})
    monkeypatch.setattr(shown, "git", printed_by_git(HISTORY))
    copy = tmp_path / "copies" / "pc" / "agent" / ".claude" / "projects" / "-lamp-warm-preset" / "w1.jsonl"
    copy.parent.mkdir(parents=True)
    copy.write_text('{}\n{"timestamp": "2026-12-20T00:00:00Z", "text": "/p/mx/1.2.4/skills"}\n{"timestamp": "2026-12-20T00:00:01Z", "text": "/p/mx/1.2.6/skills"}\n')
    (tmp_path / "runs.jsonl").write_text(json.dumps(run("worker", 1, "warm-preset", session="w1")) + "\n")
    (tmp_path / "dispatch" / "lamp-main").mkdir(parents=True)
    (tmp_path / "dispatch" / "lamp-main" / "a.log").write_text(f"{at(6)} runner: started warm-preset on opus at high effort with claude 2.1 and mx 1.2.7 (d)\n")
    warm = next(t for t in the("build", shown.joined(DAY, read=True)) if t.name == "warm-preset")
    assert [(r.mx, r.effort) for r in warm.rounds] == [("1.2.4", "medium"), ("1.2.7", "high")] and warm.where == "lamp"
    assert the("build", shown.joined(DAY + timedelta(days=1))) == []


def test_a_trackers_commit_is_read_once_and_each_is_in_the_historys_order(machine: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A commit that lands by a merge may stand before those read already."""
    first, second, third = (f"\x01{int(DAY.timestamp()) + n * 3600}\n\ndiff --git a/tickets/t.md b/tickets/t.md\n@@ -1 +1 @@\n+status: {status}\n" for n, status in enumerate(("open", "review", "done")))
    asked: list[str] = []

    def git(history: dict[str, str]) -> Callable[..., str]:
        def answer(agent: Path, *args: str, given: str = "") -> str:
            asked.extend(given.split())
            return ",".join(history) if "rev-parse" in args else "".join(f"\x01{name} {history[name][1:]}" for name in given.split() if name != "merge") if "--stdin" in args else "\n".join(history)
        return answer

    for history in ({"a": first, "c": third}, {"a": first, "b": second, "merge": "", "c": third}, {"a": first, "b": second, "merge": "", "c": third}):
        monkeypatch.setattr(shown, "git", git(history))
        found = [step.status for step in shown.steps_of(tmp_path / "lamp" / "agent")]
    assert found == ["open", "review", "done"] and asked == ["a", "c", "b", "merge"]


def test_what_is_kept_is_what_was_read_and_a_session_that_went_on_is_read_on(machine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page, link = str(machine / "show" / "plan.html"), "[The plan](show/plan.html) and [the site](/w/lamp/site.html)"
    said = [call(1, "Write", file_path=page), says(3, "too crammed")]
    write_session(machine, {1: (2, link)}, *said)
    before = shown.joined(DAY)
    with monkeypatch.context() as cut_off:
        cut_off.setattr(shown, "read_session", None)
        assert shown.joined(DAY) == before, "a session as it was is not read again"
    write_session(machine, {2: (4, link)}, *said, call(3.5, "Edit", file_path=page), says(5, "yes, that one"))
    (thing,) = the("page", shown.joined(DAY))
    assert [r.words for r in thing.rounds] == [("too crammed",), ("yes, that one",)]


def test_words_no_model_has_read_are_said_to_wait_for_it(machine: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """No model is asked until --read."""
    asked = answering(monkeypatch, '{"remarks": [1], "sent_back": [1], "became": "sent back"}')
    write_session(machine, {1: (2, "[A](show/a.html)")}, says(3, "crammed"))

    def printed(*flags: str) -> str:
        monkeypatch.setattr(sys, "argv", ["shown", "--since", "2026-12-20", *flags])
        shown.main()
        return capsys.readouterr().out

    out = printed()
    assert f"1 with {shown.NOT_READ}" in out and "1 not read yet: `shown --read --since 2026-12-20` has" in out and asked == []
    assert json.loads(printed("--json"))["things"][0]["missing"][0] == shown.NOT_READ
    assert "1 sent back" in printed("--read") and "not read yet" not in printed() and len(asked) == 1


# ---- what it adds up to -----------------------------------------------------


@pytest.mark.parametrize("given, ran, name", [
    ("opus", ["claude-haiku-5-5", "claude-opus-5-6"], "opus 5.6"), ("Opus 5.6", [], "opus 5.6"), ("claude-opus-5-6[1m]", [], "opus 5.6"), ("gemini-4-neon", ["gemini-4-neon-low"], "gemini 4 neon"),
    ("gemini-4-neon", ["gemini-4-neon"], "gemini 4 neon"), ("opus", [None], "opus"), ("", [], "")])
def test_a_model_has_one_name(given: str, ran: list[str], name: str) -> None:
    assert named(given, ran) == name


def test_a_share_and_a_difference_say_how_sure_few_cases_allow() -> None:
    """Wilson's interval of 1 in 10 is a textbook's; every split of 0 0 0 and 1 1 1 as uneven as theirs is 2 of 20."""
    assert wilson(1, 10) == pytest.approx((0.018, 0.404), abs=0.001)
    assert wilson(0, 5)[0] == 0 and wilson(5, 5)[1] == 1
    assert by_chance([0, 0, 0], [1, 1, 1]) == pytest.approx(0.1, abs=0.01) and by_chance([1, 2], [2, 1]) == 1


def thing(became: str = "took", rounds: int = 1, kind: str = "page", model: str = "opus 5.6", readers: tuple = (), words: tuple = ("x",)) -> Thing:
    made = [Round(at(n), model, "medium", "1.2.6", "", words, n < rounds - 1) for n in range(rounds)]
    return Thing(kind, "p", "s", became, tuple(made), readers, ())


def test_only_what_his_word_or_a_landing_settled_is_compared() -> None:
    held = [thing(rounds=3), thing("landed", rounds=2, model="opus 5.5", words=()), thing("lay"), thing("waiting"), thing("waiting", rounds=2), thing("dropped", model=""),
            thing("waiting", rounds=2, words=(), kind="build")]
    assert {name: len(of) for name, of in by(held, "model").items()} == {"opus 5.6": 2, "opus 5.5": 1, "not on record": 1}
    readers = [thing(readers=(Reader("review", "opus 5.6", "high"),)), thing(kind="build")]
    assert list(by(readers, "reader")) == ["opus 5.6 high", "nobody"] and list(by(readers, "kind")) == ["page", "build"]
    lines = told(held, "model").splitlines()
    assert lines[1].split() == ["opus", "5.6", "2", "2.50", "-", "100%", "34%-100%", "50%"]
    assert lines[2].split()[5] == "0%", "a build an agent sent back is not one he did"
    assert "by chance alone" in lines[-1] and "by chance" not in told([thing()], "model")


def test_a_page_is_on_the_side_its_reads_name_which_nobody_is_told_while_the_trial_runs(
    machine: Path, tmp_path: Path, tries: Callable[..., trial.Trial], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """A read that failed names it too; one from before the trial names none."""
    tries("page-reader")
    write_session(machine, {1: (2, "[a](show/a.html) [b](show/b.html)")})
    reads = (run("cold-read", 1, about=str(machine / "show" / "a.html"), exit="timeout", tried={"page-reader": "new"}), run("cold-read", 1, about=str(machine / "show" / "b.html"), tried=None))
    (tmp_path / "runs.jsonl").write_text("".join(json.dumps(one) + "\n" for one in reads))
    assert {t.name[-6]: t.tried for t in the("page", shown.joined(DAY, read=True))} == {"a": {"page-reader": "new"}, "b": {}}

    def printed() -> list[dict]:
        monkeypatch.setattr(sys, "argv", ["shown", "--since", "2026-12-20", "--json"])
        shown.main()
        return [one["tried"] for one in json.loads(capsys.readouterr().out)["things"]]

    assert printed() == [{}, {}]
    trial.end("page-reader", "read", "max@desk")
    assert printed() == [{"page-reader": "new"}, {}]


def test_the_command_prints_the_counts_a_comparison_or_the_whole_record(machine: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_session(machine, {1: (2, "[A](show/a.html)")})

    def printed(*flags: str) -> str:
        monkeypatch.setattr(sys, "argv", ["shown", *flags])
        shown.main()
        return capsys.readouterr().out

    since = ("--since", "2026-12-20")
    assert "1 pages: 1 lay" in printed(*since) and f"1 with {shown.NO_READER}" in printed(*since)
    assert printed(*since, "--by", "model").startswith("made by model")
    record = json.loads(printed(*since, "--json"))
    assert record["since"] == at(0) and record["unjoined"]["page"][shown.NO_READER] == 1 and record["things"][0]["rounds"][0]["at"] == at(2)
    assert json.loads(printed("--kind", "build", "--json"))["things"] == []


@pytest.mark.starts_process
@pytest.mark.full_path
def test_the_command_reads_a_machines_sessions_and_a_trackers_history_as_git_prints_it(tmp_path: Path) -> None:
    agent = tmp_path / "lamp" / "agent"
    ticket = agent / "tickets" / "warm-preset.md"
    ticket.parent.mkdir(parents=True)
    for status in ("open", "review", "done"):
        ticket.write_text(f"---\nstatus: {status}\n---\n" + "\n**2026-12-20 12:00, max**: good\n" * (status == "done"))
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", status]):
            subprocess.run(["git", "-C", str(agent), *args], check=True)
    directory = pages_directory(tmp_path / ".claude", DRAWN)
    (directory / "turns").mkdir(parents=True)
    (directory / AGENT_REPO).write_text(f"{tmp_path / 'lamp' / 'agent'}\n")
    page = directory / "show" / "plan.html"
    write_session(directory, {1: (2, "[The plan](show/plan.html)")}, call(1, "Write", file_path=str(page)))
    command = Path(shown.__file__).parents[2] / "bin" / "shown"
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "MODEL_RUNS_LOG")} | {
        "HOME": str(tmp_path), "XDG_CACHE_HOME": str(tmp_path / "cache"), "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", str(Path.home() / ".cache" / "uv"))}
    done = subprocess.run([command, "--since", "2026-12-20", "--json"], env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert {t["kind"]: (t["became"], t["rounds"][0]["model"]) for t in json.loads(done.stdout)["things"]} == {"page": ("lay", "opus 5.6"), "build": ("took", "")}


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
