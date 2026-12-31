# /// script
# requires-python = ">=3.14"
# dependencies = ["hypothesis", "pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""Checks for `thread_reader.py` and for the pickup that starts it. Run: uv run test_thread_reader.py

The seams are `read_and_file`, `touched` and `theirs` for the property over what a tool call can hold, `quoted` for the one over
what a user typed, and `pickup.read_for_threads`, over a session's directory and transcript in a scratch home, and
the page of the session that picked the handoff up. git, the model and `tracker` stand in at `subprocess.run`; the last check
runs all of it, with a `claude` on PATH that answers at once.
The oracle is the acceptance criteria of the ticket a-reader-files-threads-without-a-home.
"""

import json
import os
import re
import runpy
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import example, given, strategies as st

import agent_repo
import base_harness
import employers
import found_threads
import pickup
import session_page
import thread_reader as reader
from session_checks import elements, text_of

OLD, NEW, THIRD = (f"{n}0000000-0000-0000-0000-000000000000" for n in "123")
AT = 1_798_000_000
LAMP = """---
status: open
---

# Lamp dims

## Brief

The lamp dims
at dusk.
"""
THREAD = {"thread": "The user wants the lamp to answer to its name.", "words": "what if the lamp had a name", "why": "never answered", "employers_work": "no", "nearest": "lamp-dims",
          "why_not": "it is about dusk", "tracker": "lamp", "title": "The lamp's name", "priority": 3, "why_priority": "a happy aside", "size": "S"}


class Machine:
    """What git, `model-runs` and `tracker` answer, as `subprocess.run` hands it on."""

    def __init__(self) -> None:
        self.held = {"tickets/lamp-dims.md": LAMP, "tickets/no-brief.md": "---\nstatus: claimed\n---\n\n# Fix it\n\nIt hums.", "decisions/0001-one-lamp.md": "# One lamp", "research/deep/er/x.md": "# No"}
        self.theirs: dict[str, str] = {}  # what the shop's tracker holds, where it is not the same
        self.answer: dict = {"threads": [THREAD]}
        self.model: Callable[[], tuple[int, str, str]] = lambda: (0, json.dumps({"structured_output": self.answer, "total_cost_usd": 0.2}), "")
        self.names = ""  # what the handoff says beside
        self.handoffs: list[tuple[str, str]] = []  # which one each commit wrote, the newest first
        self.older: dict[str, str] = {}  # each as a commit holds it
        self.refuses = ""
        self.later: float | None = None  # when a commit that takes lamp-dims out was made
        self.refused = ""  # the name of a project whose agent repo git does not read
        self.empty = ""  # the name of a project whose tracker has no commit
        self.given = self.system = ""
        self.schema: dict = {}
        self.filed: list[tuple[Path, list[str], str]] = []

    def run(self, argv: list[str], input: str | bytes = "", cwd: Path | None = None, errors: str = "strict", **_: object) -> subprocess.CompletedProcess:
        def done(out: str = "", code: int = 0, err: str = "") -> subprocess.CompletedProcess:
            return subprocess.CompletedProcess(argv, code, out, err)
        program, *args = argv
        if program == str(reader.TRACKER):
            self.filed.append((cwd, args, input))
            return done("", 1, self.refuses) if self.refuses else done(f"{cwd}/agent/tickets/{args[1]}.md\n")
        if program == str(reader.MODEL_RUNS):
            self.given, self.schema, self.system = input.encode(errors=errors).decode(), json.loads(args[args.index("--schema") + 1]), args[args.index("--system-prompt") + 1]
            asked = self.schema["properties"]["threads"]["items"]
            for thread in self.answer["threads"]:
                assert thread.keys() == set(asked["required"]) and thread["employers_work"] in asked["properties"]["employers_work"]["enum"]
            code, out, err = self.model()
            return done(out, code, err)
        assert program == "git", f"nothing here is to run {argv}"
        if self.refused and f"/{self.refused}/" in args[1]:
            return done("", 128, "fatal: detected dubious ownership")
        held = self.theirs if self.theirs and "/shop/" in args[1] else self.held
        match args[2:]:
            case ["show", "beef:handoffs/2026-12-23-lamp.md" | "beef:handoffs/2026-12-23-acme-till.md"]:
                return done("The dimmer is next. \"Paint it red\", he said." + self.names)
            case ["show", older] if older in self.older:
                return done(self.older[older])
            case ["log", "c0ffee", "--diff-filter=AM", "--format=%H", *_]:
                return done("".join(f"{commit}\n\nhandoffs/{name}\n" for commit, name in self.handoffs))
            case ["rev-list", "-1", before, "HEAD"]:
                gone = self.later and int(before.removeprefix("--before=")) >= self.later
                return done("" if self.empty and f"/{self.empty}/" in args[1] else "beefed\n" if gone else "c0ffee\n")
            case ["ls-tree", *_, commit, "--", "tickets", "decisions", "research"]:
                return done("\n".join(name for name in held if commit == "c0ffee" or name != "tickets/lamp-dims.md"))
            case ["log", *_]:
                return done("tickets/old-till.md\n" if held is self.theirs else "tickets/old-lamp.md\ntickets/lamp-dims.md\n")
            case ["cat-file", *_]:
                texts = [held[name.partition(":")[2]].encode() for name in input.decode().splitlines()]
                return subprocess.CompletedProcess(argv, 0, b"".join(b"sha blob %d\n%s\n" % (len(t), t) for t in texts), b"")
        return done("", 128, "fatal: no such path")


@pytest.fixture
def machine(monkeypatch: pytest.MonkeyPatch) -> Machine:
    machine = Machine()
    monkeypatch.setattr(subprocess, "run", machine.run)
    monkeypatch.setattr(agent_repo, "main_checkout", lambda start: None)
    monkeypatch.setattr(reader.time, "time", lambda: AT + 20000.0)
    return machine


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The account the sessions run on, beside two projects; NEW picked up OLD's handoff and is the one the check runs in."""
    for project in ("lamp", "kettle", "work/shop"):
        (tmp_path / project / "agent" / "tickets").mkdir(parents=True)
    for variable in ("DISPATCH_WORKLOG", "CLAUDE_CODE_SESSION_ATTENDED", "ANTIGRAVITY_CONVERSATION_ID", "MX_THREAD_READER"):
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", NEW)
    monkeypatch.setenv("JOB_STATE_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(employers, "WORK", tmp_path / "work")
    monkeypatch.setattr(employers, "PROFILES", tmp_path / "profiles.json")
    for session, before in ((OLD, ""), (NEW, OLD), (THIRD, OLD)):
        directory = tmp_path / "claude" / "session-pages" / session
        (directory / "turns").mkdir(parents=True)
        (directory / "agent-repo").write_text(f"{tmp_path / 'lamp' / 'agent'}\n")
        transcript = tmp_path / "claude" / "projects" / "-lamp" / f"{session}.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text("")
        if before:
            (directory / "previous").write_text(f"{before}\n")
    for session in (OLD, NEW):
        (tmp_path / "claude" / "session-pages" / session / "index.html").write_text("the page as it opened")
    return tmp_path / "claude"


def said(home: Path, *entries: tuple, at: str = "lamp") -> None:
    """Writes OLD's transcript: (minute, "user" or "assistant", text or content blocks), each made in the project `at`, or in one it names after these."""
    lines = [{"type": who, "timestamp": f"2026-12-23T08:{minute:02d}:00+00:00", "uuid": str(minute), "cwd": "" if who == "assistant" else str(home.parent / (where or [at])[0]),
              "message": {"role": who, "content": text if who == "user" or isinstance(text, list) else [{"type": "text", "text": text}]}} for minute, who, text, *where in entries]
    (home / "projects" / "-lamp" / f"{OLD}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


HANDOFF = ("beef", "handoffs/2026-12-23-lamp.md")


def read(home: Path) -> str:
    return reader.read_and_file(home / "session-pages" / OLD, home.parent / "lamp" / "agent", *HANDOFF)


def threads(home: Path, session: str = NEW) -> str:
    """The right rail of the session's page, which holds the threads found at the handoff, drawn anew."""
    page = session_page.render_session(home / "session-pages" / session, home / "projects" / "-lamp" / f"{session}.jsonl")
    return elements(page, "right-rail")["right-rail"]


LAMP_TALK = ((1, "user", "Fix the dimmer. Oh, and what if the lamp had a name?"), (2, "assistant", "I will look."), (3, "assistant", "The dimmer works."), (4, "user", "good"))


# ---- what the model is given --------------------------------------------------------


def test_the_model_reads_the_users_messages_each_reply_before_one_the_handoff_and_the_trackers_the_session_touched(home: Path, machine: Machine) -> None:
    command = [{"type": "tool_use", "name": "Bash", "input": {"command": f"cat $HOME/kettle/src/boil.py ~/nowhere ~nobody-here/x /{'x' * 5000}"}}]
    said(home, (0, "user", "Continue from /x/agent/handoffs/a.md: first run `pickup.py`"), (0, "user", "/model opus"), *LAMP_TALK, (5, "assistant", command),
         (6, "assistant", "z" * 5000))
    read(home)
    talk = re.search(r"<messages>\n(.*)\n</messages>", machine.given, re.S)[1].split("\n\n")
    assert talk[:3] == ["[2026-12-23T08:01] USER: Fix the dimmer. Oh, and what if the lamp had a name?", "[2026-12-23T08:03] AGENT: The dimmer works.",
                        "[2026-12-23T08:04] USER: good"]
    assert len(talk) == 4 and talk[3].endswith("zzz […]") and len(talk[3]) < 1300, "the last thing the agent wrote, cut short"
    assert "The dimmer is next." in machine.given
    assert re.findall(r'<tracker name="(\w+)">', machine.given) == ["lamp", "kettle"] == machine.schema["properties"]["threads"]["items"]["properties"]["tracker"]["enum"]
    assert "- lamp-dims (open): The lamp dims at dusk." in machine.given and "\n- no-brief (claimed): Fix it. It hums.\n" in machine.given
    assert "\nold-lamp\n" in machine.given, "a ticket that left, and not one that is back"
    assert "- decisions/0001-one-lamp.md: One lamp" in machine.given and "research/deep" not in machine.given
    assert machine.system == reader.INSTRUCTIONS.read_text()


def test_a_session_is_read_as_it_and_its_trackers_stood_at_the_time_asked_about(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK)
    third_minute = 1_798_012_980.0  # 2026-12-23T08:03:00Z
    found = reader.read_session_of(OLD, reader.handoff_at(home.parent / "lamp" / "agent", *HANDOFF), third_minute)
    assert [text for _, text in found.typed] == [LAMP_TALK[0][2]]
    assert "- lamp-dims (open)" in machine.given
    machine.later = third_minute + 60
    reader.read_session_of(OLD, reader.handoff_at(home.parent / "lamp" / "agent", *HANDOFF), third_minute)
    assert "- lamp-dims (open)" in machine.given, "a later commit took it out"
    read(home)
    assert "- lamp-dims (open)" not in machine.given


PAGE = """---
date: 2026-12-23
written: 2026-12-23T08:02:00+00:00
---

# The dimmer works

## Questions

- [Q7] **Does the lamp get a name?** it would answer to it
  - (a) Now
  - (b) After the winter
- [Q8] **Which colour?**
  - (a) Red
  - (b) Blue

## To do

- [A3] **Screw the lamp on** only you can reach it
"""


def recorded(home: Path, name: str, text: str, minute: int = 2, at: str = "claude/session-pages") -> None:
    path = home.parent / at / OLD / "turns" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (stood := datetime.fromisoformat(f"2026-12-23T08:{minute:02d}:00+00:00").timestamp(), stood))


@pytest.mark.parametrize("at", ["claude/session-pages", "lamp/agent/sessions"], ids=["with the account", "in the agent repo"])
def test_the_model_reads_each_answer_line_over_the_question_it_answers_and_the_records_where_they_came(home: Path, machine: Machine, at: str) -> None:
    said(home, (1, "user", "What if the lamp had a name?\nA3: a third wish"), (4, "user", "Q7: b, but not before Easter\nand dim it\nQ8: green, please\nA3: done\nQ9: a"))
    recorded(home, "01.md", PAGE, minute=50, at=at)
    machine.answer["threads"] = [THREAD | {"words": "After the winter"}]
    read(home)
    first, record, answers = re.search(r"<messages>\n(.*)\n</messages>", machine.given, re.S)[1].partition('<record turn="01"')
    assert first.strip().endswith("A3: a third wish"), "nothing had asked A3 yet"
    assert "(b) After the winter" in answers.partition("</record>")[0], "the questions whole"
    assert answers.partition("</record>")[2].strip().splitlines() == [
        "[2026-12-23T08:04] USER: Q7: b, but not before Easter", "  [Q7 is: Does the lamp get a name? it would answer to it (b) After the winter]", "and dim it",
        "Q8: green, please", "  [Q8 is: Which colour? (a) Red (b) Blue]", "A3: done", "  [A3 is: Screw the lamp on only you can reach it]", "Q9: a"]
    assert machine.filed == [], "the page's words are not the user's"


def test_a_record_counts_from_when_it_was_written_and_one_that_does_not_parse_is_read_as_text(home: Path, machine: Machine) -> None:
    writes = [{"type": "tool_use", "name": "Write", "input": {"file_path": str(home / "session-pages" / OLD / "turns" / name)}} for name in ("01.md", "02.md")]
    said(home, *LAMP_TALK, (3, "assistant", writes))
    unstamped = PAGE.replace("written: 2026-12-23T08:02:00+00:00\n", "")
    recorded(home, "01.md", "no headline, a kettle", minute=50)
    recorded(home, "02.md", unstamped.replace("dimmer works", "second page"), minute=50)
    recorded(home, "03.md", unstamped.replace("dimmer works", "third page"), minute=50)
    reader.read_session_of(OLD, reader.handoff_at(home.parent / "lamp" / "agent", *HANDOFF), datetime.fromisoformat("2026-12-23T08:10:00+00:00").timestamp())
    assert "a kettle" in machine.given and "The second page" in machine.given and "The third page" not in machine.given


ANYTHING = st.recursive(st.none() | st.integers() | st.text(), lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(), inner, max_size=3))
PATHS = st.sampled_from(["~nobody-here/x", "~", "/" + "x" * 5000, "/etc/shadow/x", "~root/.ssh/id", "//", "~\ud800/x", "/root/x", "/dev/null/x", "/x\0y"])


@given(calls=st.lists(PATHS | ANYTHING | st.dictionaries(st.sampled_from(["file_path", "path", "command", "cwd"]), PATHS | ANYTHING), max_size=6), cwd=PATHS | ANYTHING)
@example(calls=[], cwd="/x\0y")
def test_no_path_a_tool_call_names_costs_the_reading(tmp_path_factory: pytest.TempPathFactory, calls: list, cwd: object) -> None:
    """pathlib raises for `~name/x` where no such user is, which stopped readings on a user's machine."""
    lamp = tmp_path_factory.getbasetemp() / "a-lamp"
    (lamp / "agent" / "tickets").mkdir(parents=True, exist_ok=True)
    blocks = [{"type": "tool_use", "name": "Bash", "input": call} for call in calls]
    entries = [{"type": "assistant", "cwd": cwd, "message": {"content": blocks + calls}}, {"type": "assistant", "cwd": str(lamp)}]
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(agent_repo, "main_checkout", lambda start: None)
        assert reader.touched(entries) == [lamp / "agent"], "each of the other paths is in no project"
        assert reader.theirs([], lamp, entries) == "", "nor an employer's"


def test_a_character_cut_in_half_costs_no_reading(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK, (5, "user", "the lamp \ud83d"))
    read(home)
    assert "USER: the lamp \ufffd" in machine.given and len(machine.filed) == 1


def test_a_tracker_that_cannot_be_read_is_said_and_costs_no_other(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK, (5, "assistant", [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{home.parent}/kettle/boil.py"}}]))
    machine.refused = "kettle"
    printed = read(home)
    assert re.findall(r'<tracker name="(\w+)">', machine.given) == ["lamp"] and len(machine.filed) == 1
    assert "kettle" in printed and "dubious ownership" in printed


def test_two_projects_of_one_name_are_told_apart_and_a_tracker_with_no_commit_is_read_as_empty(home: Path, machine: Machine) -> None:
    other = home.parent / "attic" / "lamp"
    (other / "agent" / "tickets").mkdir(parents=True)
    said(home, *LAMP_TALK, (5, "assistant", [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{other}/wick.py"}}]))
    machine.empty = "attic"
    machine.answer["threads"] = [THREAD | {"tracker": str(other)}]
    read(home)
    assert [project for project, *_ in machine.filed] == [other]
    assert f'<tracker name="{other}">\n## Tickets\n## Tickets finished' in machine.given and "- lamp-dims (open)" in machine.given


# ---- what becomes of a thread --------------------------------------------------------


def test_a_thread_is_filed_open_in_its_project_with_the_users_words_and_a_priority_with_its_reason(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK)
    printed = read(home)
    [(project, args, brief)] = machine.filed
    assert project == home.parent / "lamp"
    assert args == ["new", "the-lamps-name", "--status", "open", "--unchecked", "--priority", "3", "--size", "S", "--title", "The lamp's name", "--brief", "-"]
    assert 'The user, 2026-12-23, context 10000000: "what if the lamp had a name?"' in brief
    assert "Priority 3: a happy aside" in brief and "`lamp-dims`: it is about dusk" in brief
    assert f"- the-lamps-name, in {project}\n" in printed and "tracker drop" in printed and "`Unchecked:`" in printed


def test_a_context_is_named_by_the_code_of_its_session_too_where_that_has_one(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK)
    base_harness.save(base_harness.DEFAULTS | {"id": "k7m4xffffffffff2", "code": "k7m4", "contexts": [{"id": OLD, "harness": "claude", "since": 0, "why": "new"}]})
    read(home)
    assert 'The user, 2026-12-23, session k7m4, context 10000000: "what if' in machine.filed[0][2]


def test_the_new_page_shows_what_was_filed_and_what_was_dropped_with_the_reason(home: Path, machine: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    said(home, *LAMP_TALK)
    machine.answer["threads"] = [THREAD, THREAD | {"title": "Red lamp", "words": "Paint red", "nearest": None}, THREAD | {"title": "Made up", "words": "sing to me"},
                                 THREAD | {"title": "The agent's", "words": "The dimmer is next"}, THREAD | {"title": "None", "words": "…"}]
    printed = read(home)
    assert "Red lamp" not in printed and '- Made up: "sing to me"' in printed, "the words stand in the handoff for one, and nowhere for the other"
    assert len(machine.filed) == 2, "neither the agent's own words nor none are the user's"
    assert "The nearest ticket" not in machine.filed[1][2] and 'The user, context 10000000: "Paint it red"' in machine.filed[1][2]
    assert "found at the handoff" in (home / "session-pages" / NEW / "index.html").read_text(), "a page that is there is drawn again"
    assert not (home / "session-pages" / THIRD / "index.html").exists(), "one that is not comes with its first turn"
    tickets = home.parent / "lamp" / "agent" / "tickets"
    (tickets / "the-lamps-name.md").write_text(LAMP)
    monkeypatch.setattr(subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 0, "drop red-lamp: it is\nred already\n\nSession: 1\n", ""))
    for session in (NEW, THIRD):
        shown = threads(home, session)
        assert "5 threads found at the handoff, 1 became a ticket" in text_of(shown)
        filed, dropped = shown.split("no ticket, and why")
        assert f'<a href="{(tickets / "the-lamps-name.md").as_uri()}" target="_blank" rel="noopener">' in filed and "what if the lamp had a name" in filed and "priority 3: a happy aside" in filed
        assert "Paint it red" in dropped and "<span>it is red already</span>" in dropped and "typed no such words" in dropped


ACME = {"dir": "acme-account", "paths": ["till-shop"]}
COYOTE = ACME | {"words": ["Coyote"]}


def declared(home: Path, **profiles: dict) -> None:
    """Writes the profiles, the paths in them those of directories beside the projects."""
    beside = {name: p | {"dir": str(home.parent / p["dir"]), "paths": [str(home.parent / path) for path in p["paths"]]} for name, p in profiles.items()}
    employers.PROFILES.write_text(json.dumps({"default": "own", "profiles": {"own": {"dir": str(home)}, **beside}}))


THEIR_ACCOUNT = ACME | {"dir": "claude"}  # the account the sessions here run on


@pytest.mark.parametrize("profile", [ACME, THEIR_ACCOUNT], ids=["on the user's account", "on the employer's account"])
@pytest.mark.parametrize("at", ["till-shop/till", "work/shop"], ids=["in a directory of the profile", "under work"])
def test_a_session_that_ran_at_an_employers_is_filed_in_the_employers_projects_alone(home: Path, machine: Machine, profile: dict, at: str) -> None:
    (home.parent / "till-shop" / "till" / "agent" / "tickets").mkdir(parents=True)
    declared(home, acme=profile)
    said(home, *LAMP_TALK, (5, "assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": f"cat {home.parent}/till-shop/till/a.py {home.parent}/work/shop/b.py"}}]), at=at)
    machine.answer["threads"] = [THREAD, THREAD | {"tracker": "till"}, THREAD | {"tracker": "shop"}]
    printed = read(home)
    assert [project for project, *_ in machine.filed] == [home.parent / "till-shop" / "till", home.parent / "work" / "shop"]
    assert f"its session ran in {home.parent / at})" in printed and "goes into no other tracker" in printed and "goes into no other tracker" in threads(home)


def test_a_thread_on_the_users_own_work_is_filed_though_the_session_ran_on_an_employers_account(home: Path, machine: Machine) -> None:
    declared(home, acme=THEIR_ACCOUNT)
    said(home, *LAMP_TALK)
    machine.answer["threads"] = [THREAD, THREAD | {"title": "Hers", "employers_work": "yes"}, THREAD | {"title": "Acme's"}]
    printed = read(home)
    assert [args[1] for _, args, _ in machine.filed] == ["the-lamps-name"]
    assert "the model takes it for that" in printed and 'it says "acme"' in printed


@pytest.mark.parametrize("project", ["shop", "untracked"])
def test_a_session_in_a_worktree_of_an_employers_project_ran_at_the_employers(home: Path, machine: Machine, monkeypatch: pytest.MonkeyPatch, project: str) -> None:
    (home.parent / "till-fix").mkdir()
    (home.parent / "till-fix" / ".git").touch()
    monkeypatch.setattr(agent_repo, "main_checkout", lambda start: home.parent / "work" / project if start.name == "till-fix" else None)
    said(home, *LAMP_TALK, at="till-fix")
    assert "its session ran in " in read(home) and machine.filed == []


@pytest.mark.parametrize("profile, filed", [(THEIR_ACCOUNT, 0), (ACME, 1)], ids=["on the employer's account", "on the user's account"])
def test_a_session_in_a_directory_that_is_gone_is_judged_by_its_account(home: Path, machine: Machine, profile: dict, filed: int) -> None:
    """A worktree is removed once its branch has landed, and nothing then says what it was of."""
    declared(home, acme=profile)
    said(home, *LAMP_TALK, (5, "user", "go on", "lamp"), at="removed-worktree")
    assert ("its session ran on the employer's account" in read(home)) == (not filed) and len(machine.filed) == filed


@pytest.mark.parametrize("then, filed", [("work/shop", 0), ("kettle", 1), ("attic", 1)], ids=["an employer's", "the user's own", "none"])
def test_a_session_that_opened_in_no_project_is_judged_by_the_first_it_went_to(home: Path, machine: Machine, then: str, filed: int) -> None:
    (home.parent / "attic").mkdir()
    declared(home, acme=THEIR_ACCOUNT)
    said(home, *LAMP_TALK, (5, "user", "go on", then), (6, "assistant", [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{home.parent}/lamp/wick.py"}}]), at="attic")
    read(home)
    assert len(machine.filed) == filed


def test_a_session_that_only_mentions_an_employer_is_filed(home: Path, machine: Machine) -> None:
    """The user's sessions on their own tools name the employer, its paths and its projects all the time."""
    declared(home, acme=ACME)
    said(home, *LAMP_TALK, (5, "user", "acme has its profile in ~/till-shop"), (6, "assistant", [{"type": "tool_use", "name": "Bash", "input": {"command": f"cd {home.parent}/work/shop"}}]),
         (6, "user", "go on", "work/shop"),
         (7, "assistant", "Acme's profile is read."))
    printed = read(home)
    assert [project for project, *_ in machine.filed] == [home.parent / "lamp"] and "not filed" not in printed


HELD = {
    "the title": ({"title": "The ACMEs again"}, ACME, 'it says "acme"'), "the thread": ({"thread": "A lamp for Acme"}, ACME, 'it says "acme"'),
    "the user's words": ({"words": "the acme lamp"}, ACME, 'it says "acme"'), "why it is one": ({"why": "acme asked"}, ACME, 'it says "acme"'),
    "the nearest ticket": ({"nearest": "acme-till"}, ACME, 'it says "acme"'), "why that is not its home": ({"why_not": "for acme"}, ACME, 'it says "acme"'),
    "why its priority": ({"why_priority": "acme waits"}, ACME, 'it says "acme"'), "a word of the profile": ({"why": "wile-coyote"}, COYOTE, 'it says "Coyote"'),
    "a path of the profile": ({"why": "it is in ~/till-shop/x.py"}, ACME, "it names "), "a directory that ends a sentence": ({"why": "it is in ~/till-shop."}, ACME, "it names "), "a path by $HOME": ({"why": 'in "$HOME/till-shop/x.py"'}, ACME, "it names "),
    "a path by ${HOME}": ({"why": "in ${HOME}/till-shop/x.py"}, ACME, "it names "), "a path under work": ({"why": "in ~/work/x.py"}, ACME, "it names "),
    "a ticket of the employer's": ({"nearest": "till-dims"}, ACME, "its nearest ticket is the employer's"),
    "one of theirs that is finished": ({"nearest": "old-till"}, ACME, "its nearest ticket is the employer's"),
    "the model says so": ({"employers_work": "yes"}, ACME, "the model takes it for that"), "the model is in doubt": ({"employers_work": "unsure"}, ACME, "the model is in doubt")}


@pytest.mark.parametrize("holds, profile, why", HELD.values(), ids=HELD)
def test_a_thread_about_an_employers_work_is_held_from_other_trackers_and_listed(home: Path, machine: Machine, holds: dict, profile: dict, why: str) -> None:
    machine.theirs = {"tickets/till-dims.md": LAMP}
    machine.held["tickets/lamp-dims.md"] = LAMP.replace("at dusk.", "at dusk, as till-dims does.")
    declared(home, acme=profile)
    said(home, *LAMP_TALK, (5, "user", "the acme lamp"), (6, "assistant", [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{home.parent}/work/shop/till.py"}}]))
    machine.answer["threads"] = [THREAD | holds, THREAD | holds | {"tracker": "shop"}, THREAD]
    printed = read(home)
    assert [project.name for project, *_ in machine.filed] == ["shop", "lamp"], "its own tracker takes it, and the thread beside it is filed"
    assert why in printed and "goes into no other tracker" in printed and "goes into no other tracker" in threads(home)


def test_what_is_checked_is_the_ticket_as_it_is_written(home: Path, machine: Machine) -> None:
    """The brief names the handoff, which is no word of the model's."""
    declared(home, acme=ACME)
    said(home, *LAMP_TALK)
    printed = reader.read_and_file(home / "session-pages" / OLD, home.parent / "lamp" / "agent", "beef", "handoffs/2026-12-23-acme-till.md")
    assert machine.filed == [] and 'it says "acme"' in printed


def test_a_nearest_ticket_that_both_an_employer_and_the_user_have_is_the_users(home: Path, machine: Machine) -> None:
    machine.theirs = {"tickets/lamp-dims.md": LAMP}
    said(home, *LAMP_TALK, (5, "assistant", [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{home.parent}/work/shop/till.py"}}]))
    read(home)
    assert len(machine.filed) == 1


@pytest.mark.parametrize("why, profile", [("a macmeister", ACME), ("acme", COYOTE), ("acme", ACME | {"paths": []}), ("in ~/till-shopping/x", ACME)],
                         ids=["inside another word", "the name, where words are listed", "a profile that owns no directory", "a directory of another name"])
def test_a_thread_nothing_says_is_an_employers_is_filed(home: Path, machine: Machine, why: str, profile: dict) -> None:
    declared(home, acme=profile)
    said(home, *LAMP_TALK)
    machine.answer["threads"] = [THREAD | {"why": why}]
    read(home)
    assert len(machine.filed) == 1


def test_the_default_profile_is_the_users_own_whatever_it_owns(home: Path, machine: Machine) -> None:
    declared(home, own={"dir": "claude", "paths": ["attic"]}, acme=ACME)
    said(home, *LAMP_TALK)
    read(home)
    assert len(machine.filed) == 1


@pytest.mark.parametrize("profiles", ["{", "[]", '{"profiles": {"acme": {"paths": ["x"]}}}'])
def test_profiles_that_cannot_be_read_file_nothing_and_that_is_said(home: Path, machine: Machine, profiles: str) -> None:
    said(home, *LAMP_TALK)
    employers.PROFILES.write_text(profiles)
    with pytest.raises(SystemExit, match="does not say which profiles are an employer's"):
        read(home)
    assert machine.filed == [] and "does not say which" in threads(home)


# ---- the older handoffs it names ------------------------------------------------------

OLDER = f"---\nsession: {THIRD}\n---\n\n- The hall lamp, um, sings: not begun.\n- He said \"a lamp for the cat\" and \"Paint it red\".\n- Boil: ~/kettle/src/boil.py\n- The rest: handoffs/2026-12-01-first.md\n"
SINGS = THREAD | {"title": "The hall lamp sings", "words": "The hall lamp sings: not begun"}


@pytest.fixture
def pointed(home: Path, machine: Machine) -> Machine:
    """A handoff that leaves threads in one already picked up, which itself names a still older one."""
    said(home, *LAMP_TALK)
    machine.names = "\nThe rest: `git -C agent show dead^:handoffs/2026-12-20-hall.md`; 2026-12-22-shade.md waits. How: notes.md, 2026-12-23-lamp.md."
    machine.handoffs = [("f00d", "2026-12-22-shade.md"), ("cafe", "2026-12-22-shade.md"), ("babe", "2026-12-20-hall.md"), ("beef", "2026-12-23-lamp.md"), ("aced", "2026-12-01-first.md")]
    machine.older = {"babe:handoffs/2026-12-20-hall.md": OLDER, "f00d:handoffs/2026-12-22-shade.md": "The shade is torn."}
    return machine


def test_the_older_handoffs_the_handoff_names_are_read_as_git_had_them_last_and_none_that_those_name(home: Path, pointed: Machine) -> None:
    read(home)
    assert re.findall(r'<older-handoff name="(.+?)">\n(.+?)\n</older-handoff>', pointed.given, re.S) == [
        ("2026-12-20-hall.md", OLDER.strip()), ("2026-12-22-shade.md", "The shade is torn.")]
    assert re.findall(r'<tracker name="(\w+)">', pointed.given) == ["lamp", "kettle"], "and the tracker a thread of theirs may have its home in"


def test_a_thread_that_only_an_older_handoff_says_is_filed_in_its_words_and_as_its_words(home: Path, pointed: Machine) -> None:
    pointed.answer["threads"] = [SINGS, THREAD | {"title": "A cat lamp", "words": "a lamp for the cat"}, THREAD | {"title": "A red lamp", "words": "Paint it red"},
                                 THREAD | {"title": "A made-up lamp", "words": "a lamp for the dog"}, SINGS | {"title": "Held", "employers_work": "unsure"}]
    for slug in ("the-hall-lamp-sings", "a-cat-lamp", "a-red-lamp"):
        (home.parent / "lamp" / "agent" / "tickets" / f"{slug}.md").touch()
    printed = read(home)
    [(_, _, sings), (_, _, cat), (_, _, red)] = pointed.filed
    assert 'The older handoff `2026-12-20-hall`: "The hall lamp, um, sings: not begun."' in sings and "The user, " not in sings
    assert 'The user, in the older handoff `2026-12-20-hall`: "a lamp for the cat"' in cat
    assert 'The user, context 10000000: "Paint it red"' in red, "the newer handoff has it too"
    assert threads(home).count("The older handoff `2026-12-20-hall` says it so") == 2, "of the filed one and of the one held back"
    assert "lamp for the dog" in printed.partition("not filed")[2]


@pytest.mark.parametrize("profile, project, repo, reads", [(ACME, "work/shop", "lamp", False), (THEIR_ACCOUNT, "lamp", "lamp", True), (ACME, "work/shop", "work/shop", True)],
                         ids=["at an employer's", "at the user's own, on the employer's account", "at an employer's, whose repo has it"])
def test_an_older_handoff_whose_context_ran_at_an_employers_is_not_read_and_that_is_said(home: Path, pointed: Machine, profile: dict, project: str, repo: str, reads: bool) -> None:
    declared(home, acme=profile)
    ran = {"type": "user", "timestamp": "2026-12-20T08:00:00+00:00", "uuid": "1", "cwd": str(home.parent / project), "message": {"role": "user", "content": "go"}}
    (home / "projects" / "-lamp" / f"{THIRD}.jsonl").write_text(json.dumps(ran) + "\n")
    printed = reader.read_and_file(home / "session-pages" / OLD, home.parent / repo / "agent", *HANDOFF)
    assert ("The hall lamp" in pointed.given) == reads and "The shade is torn." in pointed.given
    assert ("2026-12-20-hall.md: its session ran in " in printed) == (not reads)


DICTATED = "Good. Um, so I I was thinking, like, you know, what if the the lamp could, um, dim itself at night when, like, nobody is in the room? The kettle hums. The switch by the door is loose, and the bulb in the hall is dead again. Oh, so the hall lamp, um, like, you know, gets a name of its own!"


@pytest.mark.parametrize("copied, typed", [
    ("I was thinking what if the lamp could dim itself at night when nobody is in the room", "I was thinking, like, you know, what if the the lamp could, um, dim itself at night when, like, nobody is in the room?"),
    ("the lamp could, um, dim itself at night", "the lamp could, um, dim itself at night"),
    ("the lamp could dim itself at night when nobody", "the lamp could, um, dim itself at night when, like, nobody"),
    ("so the hall lamp gets a name of its own", "so the hall lamp, um, like, you know, gets a name of its own!"), ("WHAT IF THE THE LAMP", "what if the the lamp")],
                         ids=["without the filling words", "whole", "a stretch from within", "four left out in one place", "in other letters"])
def test_what_the_user_dictated_is_quoted_as_they_typed_it_though_the_model_left_words_out(home: Path, machine: Machine, copied: str, typed: str) -> None:
    said(home, (1, "user", DICTATED))
    machine.answer["threads"] = [THREAD | {"words": copied}]
    read(home)
    [(_, _, brief)] = machine.filed
    assert f'The user, 2026-12-23, context 10000000: "{typed}"' in brief and typed in text_of(threads(home))


@pytest.mark.parametrize("made_up", [
    "what if the kitchen lamp could dim itself at night", "what if the lamp could dim itself at noon", "what if the lamp could itself dim at night",
    "the lamp is dead again", "what if the the lamp could um dim nobody is in the room", "lamp dim", "the lamp could dim itself at nigh"],
                         ids=["a word put in", "a word changed", "another order", "far apart", "a clause left out of a long one", "picked words", "a word cut short"])
def test_words_the_user_did_not_say_are_refused_though_they_said_most_of_them(home: Path, machine: Machine, made_up: str) -> None:
    said(home, (1, "user", DICTATED))
    machine.answer["threads"] = [THREAD | {"words": made_up}]
    assert "typed no such words" in read(home) and machine.filed == []


def test_words_two_messages_hold_between_them_are_not_the_users(home: Path, machine: Machine) -> None:
    said(home, (1, "user", "what if the lamp"), (2, "user", "had a name"))
    assert "typed no such words" in read(home) and machine.filed == []


def test_the_message_that_holds_the_words_whole_is_quoted_before_one_that_holds_more_between(home: Path, machine: Machine) -> None:
    said(home, (1, "user", "what if the um lamp had a name"), (2, "user", "I mean: what if the lamp had a name!"))
    read(home)
    assert '"what if the lamp had a name!"' in machine.filed[0][2]


def test_a_word_of_an_employers_that_the_model_left_out_of_the_quote_holds_the_thread_back(home: Path, machine: Machine) -> None:
    declared(home, acme=ACME)
    said(home, (1, "user", "what if the acme lamp had a name"), (2, "user", "~/till-shop/x needs a lamp"))
    machine.answer["threads"] = [THREAD, THREAD | {"words": "till-shop/x needs a lamp"}]
    printed = read(home)
    assert machine.filed == [] and 'it says "acme"' in printed and "it names " in printed


def test_what_the_user_typed_is_quoted_before_the_handoffs_tidied_copy_of_it(home: Path, machine: Machine) -> None:
    said(home, (1, "user", "Paint it, um, red"))
    machine.answer["threads"] = [THREAD | {"words": "Paint it red"}]
    read(home)
    assert 'The user, 2026-12-23, context 10000000: "Paint it, um, red"' in machine.filed[0][2]


@st.composite
def copies(draw: st.DrawFn) -> tuple[list[str], list[str]]:
    """What a user typed, and a copy of a stretch of it with words left out, or words of any other order."""
    typed = draw(st.lists(st.sampled_from("abcdefgh"), min_size=1, max_size=30))
    begin = draw(st.integers(0, len(typed) - 1))
    stretch = typed[begin:begin + draw(st.integers(1, 22))]
    left_out = draw(st.sets(st.integers(1, len(stretch)), max_size=len(stretch) // 3 + 1))
    return typed, draw(st.just([w for n, w in enumerate(stretch) if n not in left_out]) | st.lists(st.sampled_from("abcdefgh"), min_size=1, max_size=8))


@given(copies())
def test_a_quote_is_the_users_where_few_words_are_left_out_in_one_place_and_in_all(drawn: tuple[list[str], list[str]]) -> None:
    typed, kept = drawn
    spans = [(i, i + n) for n in range(len(kept), len(kept) + len(kept) // 2 + 1) for i in range(len(typed) - n + 1)]
    holds = [typed[i:j] for i, j in spans if re.fullmatch(r"(?: \w){0,4} ".join(kept), " ".join(typed[i:j]))]
    found = SimpleNamespace(typed=[(datetime.now(), " ".join(typed))], handoff=SimpleNamespace(text=""), older=[], called="")
    quote = reader.quoted(" ".join(kept), found)[0].split()
    assert quote in holds and len(quote) == len(holds[0]) if holds else quote == []


def test_a_ticket_the_tracker_refuses_is_said_with_its_words(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK)
    machine.refuses = "the-lamps-name.md is already a ticket"
    assert '"what if the lamp had a name?"' in (printed := read(home)) and "is already a ticket" in printed
    assert "is already a ticket" in threads(home)


@pytest.mark.parametrize("message", ["retire the-lamps-name: finished\n", "retire 4 finished trees\n\nthe-lamps-name\n"])
def test_a_ticket_that_was_built_and_retired_is_shown_as_finished_and_not_as_dropped(home: Path, machine: Machine, monkeypatch, message: str) -> None:
    said(home, *LAMP_TALK)
    read(home)
    monkeypatch.setattr(subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 0, message, ""))
    shown = text_of(threads(home))
    assert "1 thread found at the handoff, 1 became a ticket" in shown and "no ticket" not in shown and "finished" in shown


def test_a_ticket_taken_out_with_no_commit_has_no_reason(home: Path, machine: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
    said(home, *LAMP_TALK)
    read(home)
    monkeypatch.setattr(subprocess, "run", lambda argv, **_: subprocess.CompletedProcess(argv, 0, "", ""))
    assert "<span>no reason given</span>" in threads(home)


def test_nothing_found_is_said_and_shows_nothing(home: Path, machine: Machine, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    said(home, *LAMP_TALK)
    machine.answer["threads"] = []
    monkeypatch.setattr(sys, "argv", ["thread_reader.py", str(home / "session-pages" / OLD), str(home.parent / "lamp" / "agent"), *HANDOFF])
    runpy.run_path(reader.__file__, run_name="__main__")
    assert "left no thread" in capsys.readouterr().out and "threads" not in text_of(threads(home))


# ---- a reading that fails, and a second one ------------------------------------------

FAILURES = {"the model's run fails": ((3, "", "no network"), "no network"),
            "the model answers in another shape": ((0, json.dumps({"result": "I cannot"}), ""), "I cannot")}


@pytest.mark.parametrize("answers, why", FAILURES.values(), ids=FAILURES)
def test_a_reading_that_fails_is_said_and_can_be_run_again(home: Path, machine: Machine, answers: tuple[int, str, str], why: str) -> None:
    said(home, *LAMP_TALK)
    well, machine.model = machine.model, lambda: answers
    with pytest.raises(SystemExit, match=why):
        read(home)
    assert why in threads(home) and machine.filed == []
    machine.model = well
    read(home)
    assert len(machine.filed) == 1
    with pytest.raises(SystemExit, match="was read already"):
        read(home)


def test_a_session_with_no_transcript_is_said(home: Path, machine: Machine) -> None:
    (home / "projects" / "-lamp" / f"{OLD}.jsonl").unlink()
    with pytest.raises(SystemExit, match="no transcript"):
        read(home)


def test_a_handoff_the_commit_does_not_hold_is_said_on_the_page(home: Path, machine: Machine) -> None:
    said(home, *LAMP_TALK)
    with pytest.raises(SystemExit, match="no such path"):
        reader.read_and_file(home / "session-pages" / OLD, home.parent / "lamp" / "agent", "beef", "handoffs/x.md")
    assert "no such path" in threads(home)


# ---- the pickup ----------------------------------------------------------------------


class Jobs:
    """Stands in for `pickup.start_job`, and keeps the commands it was given; a job starts unless `why` says why not."""

    def __init__(self) -> None:
        self.commands, self.why = [], ""

    def __call__(self, name: str, *command: str) -> str:
        self.commands.append((name, *command))
        return self.why


@pytest.fixture
def jobs() -> Jobs:
    return Jobs()


def test_a_context_is_read_once_whichever_of_its_handoffs_is_picked_up_first(home: Path, machine: Machine, jobs: Jobs, monkeypatch, capsys) -> None:
    one = home.parent / "lamp" / "agent" / "handoffs" / "one.md"
    told = pickup.read_for_threads(one, "beef", OLD, jobs)
    assert jobs.commands == [("threads-of-10000000", str(pickup.READER), str(home / "session-pages" / OLD), str(one.parents[1]), "beef", "handoffs/one.md")]
    assert "`job log threads-of-10000000 all`" in told and "is being read for threads of yours that no ticket holds" in threads(home)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", THIRD)
    assert pickup.read_for_threads(one.with_name("two.md"), "beef", OLD, jobs) == "" and len(jobs.commands) == 1
    assert "looked for already" in capsys.readouterr().err


def test_a_reader_that_does_not_start_is_said_and_the_handoff_stands(home: Path, machine: Machine, jobs: Jobs, monkeypatch, capsys) -> None:
    handoff = home.parent / "lamp" / "agent" / "handoffs" / "one.md"
    handoff.parent.mkdir()
    handoff.write_text(f"---\nsession: {OLD}\n---\n\nThe dimmer is next.\n")
    asked: list[str] = []
    monkeypatch.setattr(pickup, "git", lambda _, verb, *args: asked.append(verb) or subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(pickup, "brings", lambda text: "")
    jobs.why, drawn = "no tmux", []
    assert not pickup.pick_up(handoff, lambda *pages: drawn.append(threads(home)), lambda *job: asked.append("the reader") or jobs(*job))
    assert asked.index("commit") < asked.index("the reader"), "which commits in the same repo, and git refuses one of two at once"
    out, err = capsys.readouterr()
    assert out == handoff.read_text(), "all of it, and nothing of a reader"
    assert "no tmux" in err and "no tmux" in drawn[0]


@pytest.mark.parametrize("before, off", [("", ""), (THIRD, ""), (OLD, "off")], ids=["it names no session", "this session continues another", "switched off"])
def test_nothing_is_read(home: Path, jobs: Jobs, monkeypatch, capsys, before: str, off: str) -> None:
    monkeypatch.setenv("MX_THREAD_READER", off)
    assert pickup.read_for_threads(home / "one.md", "beef", before, jobs) == "" and jobs.commands == []
    assert bool(capsys.readouterr().err) == bool(off), "that it is switched off is said"


def test_a_context_with_no_page_here_is_not_read_and_that_is_said(home: Path, jobs: Jobs, monkeypatch, capsys) -> None:
    (home / "session-pages" / NEW / "previous").write_text("elsewhere\n")
    assert pickup.read_for_threads(home / "one.md", "beef", "elsewhere", jobs) == ""
    assert "has no page here" in capsys.readouterr().err


@pytest.mark.parametrize("code, why", [(0, ""), (1, "failed: no tmux"), (None, "did not return")], ids=["started", "refused", "no answer in time"])
def test_the_pickup_says_why_a_job_did_not_start(monkeypatch, code: int | None, why: str) -> None:
    def run(argv: list[str], timeout: float, **_: object) -> subprocess.CompletedProcess:
        if code is None:
            raise subprocess.TimeoutExpired(argv, timeout)
        return subprocess.CompletedProcess(argv, code, "", "no tmux" if code else "")
    monkeypatch.setattr(subprocess, "run", run)
    came = pickup.start_job("threads-of-1", "true")
    assert why in came and bool(came) == bool(why)


# ---- all of it -----------------------------------------------------------------------


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_pickup_files_the_thread_and_the_new_page_has_it(home: Path, tmp_path: Path, awaited: Callable[..., None], monkeypatch: pytest.MonkeyPatch) -> None:
    """The scripts themselves, with a `claude` that answers at once and a `session-message` that writes down what it is sent, up to the ticket's commit and the reason it is dropped for."""
    said(home, *LAMP_TALK)
    agent, project = tmp_path / "lamp" / "agent", tmp_path / "lamp"
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@t")
    (agent / "handoffs").mkdir()
    older = f"---\nsession: {THIRD}\n---\n\n{'The hall lamp sings, and nobody has looked at it. ' * 5}\n"
    (agent / "handoffs" / "hall.md").write_text(older)
    (agent / "tickets" / "lamp-dims.md").write_text(LAMP.replace("status: open", "status: open\npriority: 2\nsize: S") + "\n## Acceptance criteria\n\n## Comments\n")
    for args in (["init", "-q", str(project)], ["init", "-q", str(agent)], ["-C", str(agent), "add", "."], ["-C", str(agent), "commit", "-q", "-m", "hand off"]):
        subprocess.run(["git", *args], check=True)
    (agent / "handoffs" / "hall.md").rename(agent / "handoffs" / "lamp.md")
    (agent / "handoffs" / "lamp.md").write_text(older.replace(THIRD, OLD) + "\nThe rest: hall.md. The dimmer is next.\n")
    for args in (["add", "-A"], ["commit", "-q", "-m", "hand off again"]):
        subprocess.run(["git", "-C", str(agent), *args], check=True)
    result = {"type": "result", "subtype": "success", "result": "", "structured_output": {"threads": [THREAD | {"title": "The lamp has a name"}]},
              "total_cost_usd": 0.2, "session_id": "s"}
    (tmp_path / "result.json").write_text(json.dumps(result))
    (tmp_path / "bin").mkdir()
    stand_ins = {"claude": f"cat >>{tmp_path}/given; cat {tmp_path}/result.json",
                 "session-message": f"case $1 in address) printf '%s\\n' an-id an-address;; is) exit 1;; send) echo \"$2\" >>{tmp_path}/heard;; esac"}
    for program, does in stand_ins.items():
        (tmp_path / "bin" / program).write_text(f"#!/bin/sh\n{does}\n")
        (tmp_path / "bin" / program).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.setenv("JOB_TMUX_SOCKET", str(tmp_path / "tmux.sock"))
    monkeypatch.chdir(project)
    done = subprocess.run([pickup.__file__, "agent/handoffs/lamp.md"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0 and "job `threads-of-10000000`" in done.stdout and done.stdout.endswith("The dimmer is next.\n"), done.stderr
    job = str(pickup.BIN / "job")
    waited = subprocess.run([job, "wait", "threads-of-10000000", "--deadline", "100"], capture_output=True, text=True, timeout=120)
    assert waited.returncode == 0, waited.stdout + waited.stderr + (home / "session-pages" / OLD / found_threads.THREADS).read_text()
    assert f'<older-handoff name="hall.md">\n{older.strip()}' in (tmp_path / "given").read_text()
    ticket = agent / "tickets" / "the-lamp-has-a-name.md"
    assert "- the-lamp-has-a-name, in " in subprocess.run([job, "log", "threads-of-10000000", "all"], capture_output=True, text=True).stdout
    assert "status: open\npriority: 3" in ticket.read_text() and "\nUnchecked: " in ticket.read_text()
    assert "1 became a ticket" in text_of(threads(home))
    subprocess.run([str(reader.TRACKER), "drop", ticket.stem, "--message", f"drop {ticket.stem}: it is called Lucy"], check=True, capture_output=True)
    assert "it is called Lucy" in text_of(threads(home))
    awaited("__exec")
    assert "Job threads-of-10000000 ended with exit 0" in (tmp_path / "heard").read_text()
    awaited("tmux", kill=True)
    awaited()


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
