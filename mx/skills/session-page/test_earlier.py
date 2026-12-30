# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The look for what another session already holds. Run: uv run test_earlier.py

The seams are `earlier.py` as the Stop hook starts it, on a session's directory and transcript, read off the page it
renders, and `session-page narrate`, over an account whose sessions each check writes. The models stand in at
`earlier.ask`; the last checks run that call against a `claude` on PATH. The oracles are the tickets
what-a-new-session-is-told-of-earlier-ones, for the earlier sessions, and a-new-session-hears-who-holds-its-subject,
for the permissions.
"""

import contextlib
import html
import json
import os
import re
import sqlite3
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import critic
import earlier
import model_call
import narrator
import session_log
import session_page
from session_checks import text_of

NEW = "5f0c7a52-3d3e-4a7e-9a52-0f3c1c2b9d10"
PUMP, LAMP, HOOVER = (f"{n}1111111-0000-4000-8000-000000000000" for n in "abc")
MESSAGE = "the pump is loud again, why?"
NOW = datetime.now().astimezone()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The project every session here works in, with a tracker of one ticket."""
    monkeypatch.setenv("HOME", str(tmp_path))  # where the look finds other base harnesses' sessions
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CONTAINER_HUB_SOCKET", str(tmp_path / "no-hub.sock"))
    monkeypatch.setattr(earlier, "LEFT_OUT", (tmp_path / "work",))  # /tmp, left out as well, is where the checks run
    tickets = tmp_path / "garden" / "agent" / "tickets"
    tickets.mkdir(parents=True)
    (tickets / "lamp-dims.md").write_text("---\nstatus: open\n---\n\n# Lamp dims\n\n## Brief\n\nThe lamp.\n")
    return tmp_path / "garden"


def transcript_of(account: Path, session: str) -> Path:
    path = account / "projects" / "-home-u-garden" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def held(project: Path, registry: Path) -> Callable[..., Path]:
    """Writes a session of the account's, and hands back its directory."""

    def write(session: str, *typed: str, records: tuple[str, ...] = (), title: str = "", ai_title: str = "", ago: timedelta = timedelta(hours=2),
              cwd: Path | None = None, entrypoint: str = "cli") -> Path:
        transcript, at = transcript_of(registry.parent, session), NOW - ago
        entries = [{"type": "user", "entrypoint": entrypoint, "cwd": str(cwd or project), "timestamp": (at - timedelta(minutes=9 - n)).isoformat(),
                    "uuid": f"{session}-{n}", "message": {"role": "user", "content": text}} for n, text in enumerate(typed)]
        entries += [{"type": "assistant", "timestamp": at.isoformat(), "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": f"The last of {session[0]}."}]}}]
        entries += [{"type": "ai-title", "aiTitle": ai_title}] if ai_title else []
        transcript.write_text("not json\n" + "".join(json.dumps(e) + "\n" for e in entries))
        os.utime(transcript, (at.timestamp(), at.timestamp()))
        directory = session_page.pages_directory(registry.parent, session)
        if records or title:
            (directory / "turns").mkdir(parents=True)
            (directory / "agent-repo").write_text(f"{project / 'agent'}\n")
            (directory / "index.html").write_text("the page")
            (directory / "session.md").write_text(f"# {title}\n")
            for n, text in enumerate(records, 1):
                (directory / "turns" / f"{n:02d}.md").write_text(text)
        return directory

    return write


def record(headline: str, body: str = "", front: str = "", written: datetime = NOW - timedelta(days=2)) -> str:
    return f"---\ndate: 2026-12-20\n{front}written: {written.isoformat()}\n---\n\n# {headline}\n{body}"


@pytest.fixture
def models(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[tuple[str, str]]]:
    """Has the two models find the things whose line or text holds a word, with its probability. Hands back their prompts."""

    def answer(**words: float) -> list[tuple[str, str]]:
        asked = []

        def ask(system: str, prompt: str, model: str, *_: object) -> tuple[dict, float]:
            asked.append((model, prompt))
            below = prompt.rpartition("\n\n# ")[2]
            if model == earlier.PICKER:
                rows = re.findall(r"^\[(\d+)\] (.*)", below, re.M)
                return {"picks": [{"n": n, "p": 50} for n, row in rows if any(w in row.lower() for w in words)] + [{"n": 99, "p": 9}]}, 0.004
            wholes = [part.split("\n", 1) for part in below.split("\n\n## ")[1:]]
            likely = {n: max(p for w, p in words.items() if w in whole.lower()) for n, whole in wholes}
            if system == earlier.WRITE_SESSIONS:  # which leaves out what it finds unlikely, as told
                kept = sorted((n for n, p in likely.items() if p >= 50), key=lambda n: -likely[n])
                return {"sessions": [{"n": int(n), "p": likely[n], "line": f"`line` {n} <b> in [a file](a.md)", "why": f"The why of {n}."} for n in kept]}, 0.07
            return {"questions": {n: {"is": "same", "p": p} for n, p in likely.items()}}, 0.009

        monkeypatch.setattr(earlier, "ask", ask)
        return asked

    return answer


@pytest.fixture
def opened(held, registry: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """The page of a new session whose first turn ended on `answer`, after the look; empty where the look rendered none."""

    def first_turn(*typed: str, answer: str = "I will listen to it.", cwd: Path | None = None) -> str:
        directory = held(NEW, *(typed or (MESSAGE,)), records=(record("Listening", f"\n{answer}\n"),), title="New", ago=timedelta(), cwd=cwd)
        (directory / "index.html").unlink()
        return after_look(directory)

    def after_look(directory: Path) -> str:
        monkeypatch.setattr(sys, "argv", ["earlier.py", str(directory), str(transcript_of(registry.parent, NEW))])
        earlier.main()
        page = directory / "index.html"
        return page.read_text() if page.exists() else ""

    first_turn.again = after_look
    return first_turn


def listed(page: str) -> list[str]:
    """The ids of the earlier sessions on the page, in its order."""
    return re.findall(r'<li tabindex="-1" data-id="([^"]+)"', page)


def copies(page: str) -> dict[str, str]:
    """What each copy button of the list copies."""
    return {what: html.unescape(text) for what, text in re.findall(r'data-what="([^"]+)" data-copy="([^"]*)"', page)}


def looks(name: str = "first-messages") -> list[dict]:
    log = earlier.LOGS / f"{name}.jsonl"
    return [json.loads(text) for text in log.read_text().splitlines()] if log.exists() else []


def why_none() -> str:
    return json.loads(session_log.LOG.read_text().splitlines()[-1])["why"]


# ---- the earlier sessions a page lists -----------------------------------------


def test_the_page_lists_the_earlier_sessions_on_its_subject_the_most_relevant_first(held, models, opened) -> None:
    directory = held(PUMP, "/model", "the pump rattles", "and at night?", title="Quiet pump", ago=timedelta(days=3),
                     records=(record("The pump rattles"), record("A worn bearing makes the noise", "\nIt was not replaced.\n")))
    (directory / "turns" / session_page.CARRIED).write_text(record("Carried over from the context before"))
    held(HOOVER, "the pump and the hoover", ai_title="Hoover", ago=timedelta(days=15))
    held(LAMP, "dim the lamp", title="Lamp")
    prompts = models(quiet=80, hoover=95)
    page = opened(answer="It could be the bearing.")
    assert listed(page) == [HOOVER, PUMP]
    [hoover, pump] = [text_of(li) for li in re.findall(r'<li tabindex="-1".*?</li>', page, re.S)]
    assert "3 d ago" in pump and f"{NOW - timedelta(days=3):%Y-%m-%d}" in pump and "Quiet pump" in pump and "The why of" in pump
    assert "2 wk ago" in hoover and "<b>" not in page.partition('id="earlier"')[2].partition("</ol>")[0], "a note's markup shows as text"
    assert f'href="{(directory / "index.html").as_uri()}"' in page
    assert text_of(re.search(r'id="earlier-open".*?</button>', page, re.S)[0].partition(">")[2]).strip() == "2"
    writer = prompts[-1][1]
    for part in (MESSAGE, "It could be the bearing.", "typed since: and at night?", "It was not replaced."):
        assert part in writer
    assert "Carried over" not in "".join(prompt for _, prompt in prompts), "what a session took over is no turn of its own"
    assert hoover.count("line 1") + pump.count("line 1") == 1 and '<a href="a.md"' not in page, "the entry is one link"
    assert [model for model, _ in prompts] == ["claude-haiku-5-5", "claude-sonnet-5-6"]
    [look] = looks()
    assert (look["key"], look["picked"], look["listed"]) == (NEW, [PUMP, HOOVER], [[HOOVER, 95], [PUMP, 80]])
    assert look["cost"] == pytest.approx(0.074) and look["secs"] >= 0 and MESSAGE not in json.dumps(look)


def test_what_is_copied_says_which_session_what_it_held_and_where_to_read_it(held, models, opened, registry: Path) -> None:
    directory = held(PUMP, "the pump rattles", title="Quiet pump", records=(record("Worn"),))
    held(HOOVER, "the pump and the hoover", ai_title="Hoover")
    models(quiet=80, hoover=95)
    copied = copies(opened())
    for part in ("Quiet pump", PUMP, f"{NOW - timedelta(hours=2):%Y-%m-%d}", "The why of", str(directory / "turns")):
        assert part in copied[PUMP]
    assert str(transcript_of(registry.parent, HOOVER)) in copied[HOOVER], "one with no page is read in its transcript"
    assert copied[PUMP] in copied["all"] and copied[HOOVER] in copied["all"]
    assert copied["ids"] == f"{HOOVER}\n{PUMP}"


def test_the_session_is_told_nothing(held, models, opened, registry: Path, capsys) -> None:
    """No output for a hook to hand on, the transcript as it was, and neither the narrator nor the markdown copied off the page holds a note."""
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=80)
    page = opened()
    directory, transcript = session_page.pages_directory(registry.parent, NEW), transcript_of(registry.parent, NEW)
    assert listed(page) == [PUMP] and capsys.readouterr().out == "" and "The why" not in transcript.read_text()
    assert "The why" not in re.search(r'id="sources">(.*?)</script>', page, re.S)[1]
    (directory / "notes").mkdir()
    (directory / "notes" / "02.md").write_text("- on\n")
    assert "The why" not in narrator.page_so_far(session_page.read_session(directory, transcript), directory / "notes" / "02.md", transcript)


def test_where_nothing_is_found_the_page_shows_nothing(held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=10)
    assert opened() == "" and looks()[0]["picked"] == [PUMP] and looks()[0]["listed"] == []
    directory = session_page.pages_directory(registry.parent, NEW)
    page = session_page.render_session(directory, transcript_of(registry.parent, NEW))
    assert 'id="earlier' not in page


def agy_session(home: Path, session: str, typed: str, cwd: Path, interactive: bool = True, title: str = "") -> None:
    """A session as Antigravity and the registry its hooks keep leave it."""
    transcript = home / ".gemini" / "antigravity-cli" / "brain" / session / ".system_generated" / "logs" / "transcript_full.jsonl"
    transcript.parent.mkdir(parents=True)
    at = NOW.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [("USER_INPUT", "USER_EXPLICIT", f"<USER_REQUEST>\n{typed}\n</USER_REQUEST>"), ("PLANNER_RESPONSE", "MODEL", "The bearing is worn.")]
    transcript.write_text("".join(json.dumps({"step_index": n, "source": source, "type": kind, "status": "DONE", "created_at": at, "content": text}) + "\n"
                                  for n, (kind, source, text) in enumerate(lines)))
    about = home / "state" / "mx" / "agy-sessions" / f"{session}.json"
    about.parent.mkdir(parents=True, exist_ok=True)
    about.write_text(json.dumps({"cwd": str(cwd), "interactive": interactive}))
    with contextlib.closing(sqlite3.connect(home / ".gemini" / "antigravity-cli" / "conversation_summaries.db")) as database, database:
        database.execute("CREATE TABLE IF NOT EXISTS conversation_summaries (conversation_id TEXT, title TEXT, parent_conversation_id TEXT)")
        database.execute("INSERT INTO conversation_summaries VALUES (?, ?, '')", (session, title))


def test_a_session_on_another_base_harness_is_listed_and_a_run_nobody_sat_at_is_not(held, models, opened, project: Path, tmp_path: Path) -> None:
    held(LAMP, "the pump's lamp")
    agy_session(tmp_path, PUMP, "the pump rattles", project, title="Noise in the pump")
    agy_session(tmp_path, HOOVER, "the pump, reviewed by a program", project, interactive=False)
    prompts = models(rattles=90, pump=80)
    page = opened()
    assert listed(page) == [PUMP, LAMP]
    assert "Noise in the pump" in copies(page)[PUMP] and "transcript_full.jsonl" in copies(page)[PUMP]
    assert "its last answer ends: The bearing is worn." in prompts[-1][1]


def test_only_sessions_a_person_had_lately_are_looked_through(held, models, opened, tmp_path: Path) -> None:
    held(PUMP, "the pump, a month and more ago", ago=timedelta(days=31))
    held(LAMP, "the pump, started by a program", entrypoint="sdk-cli")
    held(HOOVER, "the pump, at work", cwd=tmp_path / "work" / "pumps")
    held("d1111111-0000-4000-8000-000000000000", "/clear")
    models(**{"pump": 90, "/clear": 90})
    assert opened() == "" and looks()[0]["picked"] == []


@pytest.mark.parametrize("message", ["ask garden-46 about the pump", "what came of the quiet pump at night?", f"what did {PUMP} find on the pump?", "go on with a11111"])
def test_a_session_the_message_names_is_not_listed_and_another_is(message: str, held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="The quiet pump")
    held(LAMP, "the pump by the lamp", title="Lamp")
    (registry / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": PUMP, "name": "garden-46"}))
    models(pump=80)
    assert listed(opened(message)) == [LAMP]


def test_an_id_that_is_no_sessions_names_none(held, models, opened) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(pump=80)
    assert listed(opened("the pump's container 3f2b9c1e-0000-4000-8000-000000000000 rattles again")) == [PUMP]


@pytest.mark.parametrize("how", ["picked up", "---\nsession: {}\npurpose: fork\n---\n\n# Pump\n", "1\t---\n2\tsession: {}\n3\tpurpose: fork\n",
                                 "1: ---\n2: session: {}\n3: purpose: fork\n"],
                         ids=["picked up", "printed", "read in Claude Code", "read in Antigravity"])
def test_the_session_whose_handoff_this_one_came_from_is_not_listed(how: str, held, models, opened, registry: Path) -> None:
    """`pickup.py` links the page of a session that picked up a handoff to its writer's; a fork's handoff links nothing, and is known by what the agent read."""
    held(PUMP, "the pump rattles", title="Quiet pump")
    held(LAMP, "the pump by the lamp", title="Lamp")
    models(pump=80)
    directory = held(NEW, "Continue from agent/handoffs/pump.md", records=(record("On it"),), title="New", ago=timedelta())
    if how == "picked up":
        (directory / "previous").write_text(PUMP)
    else:
        read = {"type": "user", "message": {"content": [{"type": "tool_result", "content": how.format(PUMP)}]}}
        with transcript_of(registry.parent, NEW).open("a") as f:
            f.write(json.dumps(read) + "\n")
    assert listed(opened.again(directory)) == [LAMP]


@pytest.mark.parametrize("home", ["mx", "mx/pi"], ids=["Antigravity", "pi, which draws no page"])
def test_a_session_before_the_one_before_is_not_listed_whichever_base_harness_it_ran_on(
    home: str, held, models, opened, project: Path, tmp_path: Path) -> None:
    held(LAMP, "the pump by the lamp", title="Lamp")
    held(HOOVER, "the pump rattles", title="Quiet pump")
    agy_session(tmp_path, PUMP, "the pump, continued", project)
    between = session_page.pages_directory(tmp_path / "state" / home, PUMP)
    between.mkdir(parents=True)
    if home == "mx":
        (between / "index.html").touch()
    (between / "previous").write_text(HOOVER)
    models(pump=80)
    directory = held(NEW, "Continue from agent/handoffs/pump.md", records=(record("On it"),), title="New", ago=timedelta())
    (directory / "previous").write_text(PUMP)
    assert listed(opened.again(directory)) == [LAMP]


def test_an_antigravity_session_has_its_list_too(held, models, project: Path, tmp_path: Path, monkeypatch) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    agy_session(tmp_path, NEW, MESSAGE, project)
    [transcript] = (tmp_path / ".gemini").rglob("transcript_full.jsonl")
    directory = session_page.pages_directory(tmp_path / "state" / "mx", NEW)
    (directory / "turns").mkdir(parents=True)
    (directory / "agent-repo").write_text(f"{project / 'agent'}\n")
    (directory / "turns" / "01.md").write_text(record("Listening"))
    prompts = models(quiet=80)
    monkeypatch.setattr(sys, "argv", ["earlier.py", str(directory), str(transcript)])
    earlier.main()
    assert listed((directory / "index.html").read_text()) == [PUMP]
    assert MESSAGE in prompts[-1][1] and "Listening" in prompts[-1][1]


def test_a_session_gets_one_look(held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=10)
    opened()
    opened.again(session_page.pages_directory(registry.parent, NEW))
    assert len(looks()) == 1


def test_a_session_that_opens_with_answered_turns_gets_none(held, opened, registry: Path) -> None:
    """A fork, whose transcript opens with another session's turns."""
    held(PUMP, "the pump rattles")
    directory = held(NEW, "fix the fence", records=(record("On it"),), title="New", ago=timedelta(hours=1))
    with transcript_of(registry.parent, NEW).open("a") as f:
        f.write(json.dumps({"type": "user", "timestamp": NOW.isoformat(), "uuid": "u", "message": {"role": "user", "content": "the pump next"}}) + "\n")
    opened.again(directory)
    assert why_none() == "not its first turn" and looks() == []


def test_a_message_sent_as_the_first_turn_ended_does_not_cost_the_list(held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    prompts = models(quiet=80)
    directory = held(NEW, MESSAGE, records=(record("On it"),), title="New", ago=timedelta(seconds=5))
    carried = directory / "turns" / session_page.CARRIED  # written at the pickup, before the first answer, and none of the agent's words
    carried.write_text(record("Carried over from the context before"))
    os.utime(carried, ((NOW - timedelta(hours=1)).timestamp(),) * 2)
    os.utime(directory / "turns" / "01.md", ((NOW - timedelta(seconds=2)).timestamp(),) * 2)
    with transcript_of(registry.parent, NEW).open("a") as f:
        f.write(json.dumps({"type": "user", "timestamp": NOW.isoformat(), "uuid": "u", "message": {"role": "user", "content": "paint the fence"}}) + "\n")
    assert listed(opened.again(directory)) == [PUMP] and "fence" not in prompts[0][1] and "Carried over" not in prompts[0][1]


def test_a_directory_with_work_in_its_name_is_not_one_of_works(held, models, opened, project: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", cwd=project / "pick-model-by-the-work-")
    models(pump=80)
    assert listed(opened(cwd=project / "where-work-goes")) == [PUMP]


def test_a_command_claude_code_ran_itself_opens_no_session(held, models, opened, registry: Path) -> None:
    held(PUMP, "/help", "the pump rattles")
    ran = {"type": "system", "subtype": "local_command", "parentUuid": f"{PUMP}-0"}
    path = transcript_of(registry.parent, PUMP)
    lines = path.read_text().splitlines()
    path.write_text("\n".join([*lines[:2], json.dumps(ran), *lines[2:]]) + "\n")
    prompts = models(rattles=80)
    assert listed(opened()) == [PUMP] and "/help" not in prompts[0][1]


def test_a_session_at_work_one_nobody_typed_in_and_a_switched_off_look_get_none(held, opened, tmp_path: Path, monkeypatch, registry: Path) -> None:
    held(PUMP, "the pump rattles")
    opened(cwd=tmp_path / "work" / "pumps")
    assert why_none() == "a session of ~/work or /tmp"
    directory = session_page.pages_directory(registry.parent, NEW)
    (directory / "earlier.json").unlink()
    transcript_of(registry.parent, NEW).write_text("")
    opened.again(directory)
    assert why_none() == "the user typed nothing"
    (directory / "earlier.json").unlink()
    monkeypatch.setenv(earlier.OFF, "off")
    opened.again(directory)
    assert why_none() == "switched off" and looks() == []


@pytest.fixture
def down(monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Has every call to a model fail."""

    def ask(*_: object) -> tuple[dict, float]:
        raise RuntimeError("no network")

    return lambda: monkeypatch.setattr(earlier, "ask", ask)


def test_a_look_that_fails_leaves_the_page_as_it_was(held, down, opened) -> None:
    held(PUMP, "the pump rattles")
    down()
    assert opened() == "" and "no network" in looks()[0]["failed"]


def test_a_transcript_no_reader_can_read_is_logged_and_keeps_the_other_sessions_found(
    held, models, opened, project: Path, registry: Path, tmp_path: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    transcript_of(registry.parent, HOOVER).write_text('{"type": "user", "cwd": "/srv/pump"}\n[1]\n')
    agy_session(tmp_path, LAMP, "the pump", project)
    [of_agy] = (tmp_path / ".gemini").rglob("transcript_full.jsonl")
    of_agy.write_text('{"step_index": 0, "type": "USER_INPUT"}\n')
    models(pump=80)
    assert listed(opened()) == [PUMP] and "failed" not in looks()[0]
    assert {e["session_id"] for e in session_log.entries() if e.get("look") == "left out"} == {HOOVER, LAMP}


def test_a_look_that_fails_on_its_second_call_logs_what_the_first_cost(held, models, opened, monkeypatch) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=80)
    answers = earlier.ask

    def ask(system: str, *rest: object) -> tuple[dict, float]:
        if system == earlier.WRITE_SESSIONS:
            raise RuntimeError("timed out")
        return answers(system, *rest)

    monkeypatch.setattr(earlier, "ask", ask)
    assert opened() == ""
    [look] = looks()
    assert (look["cost"], look["picked"], look["listed"]) == (0.004, [PUMP], []) and "timed out" in look["failed"]


def test_a_log_that_cannot_be_written_costs_the_page_nothing(held, models, opened, monkeypatch, tmp_path: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=80)
    (tmp_path / "file").touch()
    monkeypatch.setattr(earlier, "LOGS", tmp_path / "file" / "logs")
    assert listed(opened()) == [PUMP]


def test_a_record_being_written_as_the_look_ends_keeps_the_list_for_the_next_render(held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=80)
    directory = held(NEW, MESSAGE, records=(record("On it"), "half a rec"), title="New", ago=timedelta())
    assert opened.again(directory) == "the page"
    (directory / "turns" / "02.md").unlink()
    assert listed(session_page.render_session(directory, transcript_of(registry.parent, NEW))) == [PUMP]


# ---- a permission ----------------------------------------------------------------

ASKED = """
## Questions

- [Q1] **Reboot the pump's controller?** It has run for a year.
  - (a) Reboot it now
  - (b) Leave it
  - Recap: a new kernel waits
"""
NOTES = "- the kernel is old\n\n## Questions\n\n- [Q4] may I reboot the pump's controller\n  - Kind: permission\n  - Matters: yes, the pump stops\n  - (a) now\n  - (b) never\n  - Why: none, the hour is the user's to know\n"


@pytest.fixture
def narrated(held, project: Path, registry: Path, monkeypatch, capsys) -> Callable[..., str]:
    """What `session-page narrate` prints below the record for notes, the narrator standing in unless `how` is empty."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", NEW)
    monkeypatch.chdir(project)
    own = held(NEW, "look after the garden", title="Garden", ago=timedelta())
    monkeypatch.setattr(sys, "argv", ["session-page", "narrate"])

    def narrate(notes: str = NOTES, how: str = "written", status: int = 0) -> str:
        path = own / "notes" / "01.md"
        path.parent.mkdir(exist_ok=True)
        path.write_text(notes)
        if how:
            monkeypatch.setattr(narrator, "narrate", lambda *_: narrator.Narration(how, path, own / "turns" / "01.md", "THE RECORD"))
        with pytest.raises(SystemExit) as ended:
            session_page.main()
        assert ended.value.code == status
        out = capsys.readouterr().out
        return out.partition("THE RECORD")[2].strip() if how else out

    return narrate


def answered(value: str) -> str:
    return record("Later", front=f"answered:\n  Q1: {value}\n")


@pytest.mark.parametrize(("later", "became"), [
    ((), "It still waits for their answer"), ((answered("a"),), "They answered: a (Reboot it now)"), ((answered("only by /srv/Pump/OFF"),), "They answered: only by /srv/Pump/OFF"),
])
def test_a_permission_another_session_asked_for_is_named_before_it_is_asked(later: tuple[str, ...], became: str, held, models, narrated, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED), *later))
    prompts = models(reboot=75)
    told = narrated()
    assert "Q4 asks for a permission another session asked for already" in told
    for part in ('Q1 of "Quiet pump"', "ended", "Reboot the pump's controller?", str(transcript_of(registry.parent, PUMP))):
        assert part in told
    assert became in told and "read each one named here" in told
    assert "recap: a new kernel waits" in prompts[1][1]
    assert [(look["key"], look["picks"]) for look in looks("permissions")] == [(f"{NEW} Q4", [[f"{PUMP} Q1", 75, "same"]])]


def test_a_question_a_later_context_took_over_is_named_once_with_what_became_of_it_there(held, models, narrated) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),), ago=timedelta(hours=9))
    later = held(LAMP, "carry on", title="Pump, second context", records=(answered("a"),))
    (later / "previous").write_text(f"{PUMP}\n")
    (later / "turns" / session_page.CARRIED).write_text(record("Carried over", ASKED))
    models(reboot=75)
    told = narrated()
    assert 'Q1 of "Pump, second context"' in told and "They answered: a" in told
    assert "Quiet pump" not in told


def test_the_other_session_is_named_as_it_runs_and_read_in_its_transcript_where_it_has_no_page(held, models, narrated, registry: Path) -> None:
    (held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),)) / session_page.PAGE).unlink()
    (registry / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": PUMP, "name": "garden-46"}))
    models(reboot=75)
    told = narrated()
    assert "open as garden-46" in told
    assert f"It has no page; transcript: {transcript_of(registry.parent, PUMP)}" in told


@pytest.mark.parametrize(("p", "wording"), [(60, "asks for a permission"), (59, "may ask for a permission"), (30, "may ask for a permission"), (29, "")])
def test_how_sure_the_look_was_sets_its_wording(p: float, wording: str, held, models, narrated) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    models(reboot=p)
    told = narrated()
    assert ("Quiet pump" in told) == bool(wording) and (f"Q4 {wording}" in told if wording else told == "")
    assert looks("permissions")[0]["picks"] == [[f"{PUMP} Q1", p, "same"]], "what was too unsure to tell is logged all the same"


def test_the_likeliest_question_is_first(held, models, narrated) -> None:
    for session, word, hours in ((PUMP, "kernel", 9), (LAMP, "fan", 3)):
        held(session, f"the {word}", title=f"The {word}", ago=timedelta(hours=hours), records=(record("Asks", ASKED.replace("a new kernel", f"a new {word}")),))
    models(kernel=90, fan=70)
    told = narrated()
    assert told.index('"The kernel"') < told.index('"The fan"')


def test_a_ticket_question_an_older_record_cites_is_left_to_its_ticket(held, models, narrated) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", "\n## Questions\n\n- [lamp-dims D1]\n"),))
    models(reboot=75, lamp=75)
    assert narrated() == "" and looks("permissions")[0]["picks"] == []


def test_a_question_is_looked_for_once_in_the_same_words(held, models, narrated) -> None:
    """The notes are narrated again once a wrong fact is put right, or the question is kept after its look."""
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    models(reboot=75)
    assert narrated() and narrated() == ""
    assert narrated(NOTES.replace("may I", "tonight, may I"))


def test_a_question_whose_look_failed_is_looked_for_again(held, models, down, narrated) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    down()
    assert narrated() == "" and "no network" in looks("permissions")[0]["failed"]
    models(reboot=75)
    assert "Q4 asks for a permission" in narrated()


def test_the_look_is_told_where_the_narrator_asks_too(held, models, narrated) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    models(reboot=75)
    assert "Q4 asks for a permission" in narrated(how="asked", status=3)


def test_the_turn_waits_for_the_critic_and_the_look_at_once(held, models, narrated, monkeypatch) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    models(reboot=75)
    reads, met = earlier.ask, []
    under_way = threading.Barrier(3, action=lambda: met.append(True))  # the critic, the narrator and the look's first call

    def look(*prompts: str) -> tuple[dict, float]:
        if not met:
            under_way.wait(timeout=120)
        return reads(*prompts)

    def answer(system: str, prompt: str, *, site: str, **call: object) -> str:
        under_way.wait(timeout=120)
        return "- a third way\n" if site == "critic" else "ASK\n- which kernel?"

    monkeypatch.setattr(earlier, "ask", look)
    monkeypatch.setattr(model_call, "answer", answer)
    monkeypatch.setattr(critic, "tossed", lambda session, tag, where: critic.trial.Toss(True, {"critic": "with"}))
    told = narrated(NOTES + "- [Q5] where the pump stands\n  - Kind: design\n  - Matters: little\n  - (a) in the shed\n  - (b) outside\n  - Why: none, the ground is the user's to know\n", how="", status=3)
    for part in ("a third way", "which kernel?", "Q4 asks for a permission"):
        assert part in told


@pytest.mark.parametrize("kind", ["design", "fact"])
def test_a_question_that_asks_for_no_permission_starts_no_look(kind: str, held, narrated) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    assert narrated(NOTES.replace("Kind: permission", f"Kind: {kind}")) == "" and looks("permissions") == []


@pytest.mark.parametrize("became", ["replaced", "done", "does not parse", "unreadable session"])
def test_a_question_that_stands_no_more_is_not_named(became: str, held, models, narrated) -> None:
    later = {"replaced": record("Later", "\n## Questions\n\n- [Q2] **Paint it?** Now.\n  - (a) Yes\n  - (b) No\n", "superseded:\n  Q1: Q2\n"),
             "unreadable session": record("Later", front="answered:\n  Q9: a\n")}.get(became)
    first = record("A new kernel", ASKED.replace("- [Q1]", "- [Q1") if became == "does not parse" else ASKED)
    directory = held(PUMP, "the pump rattles", title="Quiet pump", records=(first, later) if later else (first,))
    if became == "done":
        (directory / "plan").write_text("done Reboot it | settles Q1\n")
    models(reboot=75)
    assert narrated() == "" and looks("permissions")[0]["picks"] == []


@pytest.mark.parametrize(("ruled", "became"), [("  - Ruled 2026-12-21: a, at night\n", "They answered on its ticket"), ("", "It still waits")])
def test_a_ticket_question_is_answered_where_its_ticket_says(ruled: str, became: str, held, models, narrated, project: Path) -> None:
    ticket = project / "agent" / "tickets" / "lamp-dims.md"
    ticket.write_text(ticket.read_text() + f"\n## Questions\n\n- [D1] **Reboot?** The controller.\n{ruled}")
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED + "  - Ticket: lamp-dims D1\n"),))
    models(reboot=75)
    assert became in narrated()


def test_a_question_whose_ticket_holds_it_no_more_is_not_named(held, models, narrated, project: Path) -> None:
    ticket = project / "agent" / "tickets" / "lamp-dims.md"
    ticket.write_text(ticket.read_text().replace("status: open", "status: done") + "\n## Questions\n\n- [D1] **Reboot?** The controller.\n")
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED + "  - Ticket: lamp-dims D1\n"),))
    models(reboot=75)
    assert narrated() == ""


def test_what_the_session_this_one_continues_had_asked_is_its_own(held, models, narrated, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    (session_page.pages_directory(registry.parent, NEW) / "previous").write_text(PUMP)
    models(reboot=75)
    assert narrated() == ""


def test_notes_that_ask_nothing_and_a_switched_off_look_reach_no_model(held, narrated, monkeypatch) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", records=(record("A new kernel", ASKED),))
    assert narrated("- the kernel is old\n") == ""
    monkeypatch.setenv(earlier.OFF, "off")
    assert narrated() == "" and looks("permissions") == []


# ---- the call that reaches a model ----------------------------------------------

REAL_ASK = earlier.ask  # as imported, before the suite's stand-in


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Puts a `claude` on PATH that runs a line of shell."""

    def put(script: str) -> None:
        stub = tmp_path / "bin" / "claude"
        stub.parent.mkdir(exist_ok=True)
        stub.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >{tmp_path}/argv\ncat >{tmp_path}/stdin\n{script}\n")
        stub.chmod(0o755)
        monkeypatch.setenv("PATH", f"{stub.parent}:{os.environ['PATH']}")
        monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    return put


@pytest.mark.starts_process
def test_a_model_is_asked_and_answers_with_an_object_and_its_cost(claude, tmp_path: Path) -> None:
    result = {"type": "result", "subtype": "success", "result": 'Here: {"picks": []}', "total_cost_usd": 0.004, "session_id": "s"}
    claude(f"echo '{json.dumps(result)}'")
    assert REAL_ASK("the system", "the prompt", earlier.PICKER, "medium") == ({"picks": []}, 0.004)
    argv = (tmp_path / "argv").read_text().splitlines()
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5" and argv[argv.index("--system-prompt") + 1] == "the system"
    assert "--no-session-persistence" in argv, "a look leaves no session behind"
    assert argv[argv.index("--effort") + 1] == "medium" and (tmp_path / "stdin").read_text() == "the prompt"
    logged = json.loads((tmp_path / "runs.jsonl").read_text())
    assert (logged["site"], logged["kind"], logged["because"]) == ("earlier-sessions", "understand", "first")


@pytest.mark.starts_process
def test_a_model_that_gives_no_answer_is_a_failure(claude) -> None:
    claude("echo 'no network' >&2; exit 3")
    with pytest.raises(RuntimeError, match="no network"):
        REAL_ASK("system", "prompt", earlier.READER)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
