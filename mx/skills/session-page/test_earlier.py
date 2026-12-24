# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "hypothesis", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The look for who holds a matter already. Run: uv run test_earlier.py

The seams are the first-message hook at its input, the UserPromptSubmit JSON on stdin, and `session-page narrate`,
over an account whose sessions each check writes. The models stand in at `earlier.ask`; the last checks run that call
against a `claude` on PATH. The oracle is agent/tickets/a-new-session-hears-who-holds-its-subject.md.
"""

import contextlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import base_harness
import critic
import earlier
import first_message_hook
import model_call
import narrator
import session_log
import session_page

HOOKS = Path(__file__).resolve().parents[2] / "hooks" / "hooks.json"
CHECKPOINT = Path(__file__).resolve().parents[1] / "handoff" / "checkpoint.py"
NEW = "5f0c7a52-3d3e-4a7e-9a52-0f3c1c2b9d10"
PUMP, LAMP, HOOVER = (f"{n}1111111-0000-4000-8000-000000000000" for n in "abc")
MESSAGE = "the pump is loud again, why?"
NOW = datetime.now().astimezone()


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The project every session here works in, with a tracker of two live tickets and a done one."""
    monkeypatch.setenv("HOME", str(tmp_path))  # where the look finds other base harnesses' sessions
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CONTAINER_HUB_SOCKET", str(tmp_path / "no-hub.sock"))
    monkeypatch.setenv(earlier.OFF, "on")
    monkeypatch.setattr(earlier, "LEFT_OUT", (tmp_path / "work",))  # /tmp, left out as well, is where the checks run
    tickets = tmp_path / "garden" / "agent" / "tickets"
    tickets.mkdir(parents=True)
    for slug, status in (("pump-runs-quietly", "claimed"), ("lamp-dims", "open"), ("pump-installed", "done")):
        (tickets / f"{slug}.md").write_text(f"---\nstatus: {status}\n---\n\n# {slug.replace('-', ' ').capitalize()}\n\n## Brief\n\nThe {slug}.\n")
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
        entries += [{"type": "assistant", "timestamp": at.isoformat(), "message": {"content": [{"type": "text", "text": f"The last of {session[0]}."}]}}]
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

        def ask(system: str, prompt: str, model: str) -> tuple[dict, float]:
            asked.append((model, prompt))
            top, _, below = prompt.partition("\n\n# ")
            if model == earlier.PICKER:
                rows = re.findall(r"^\[(\d+)\] (.*)", below, re.M)
                return {"picks": [{"n": n, "p": 50} for n, row in rows if any(w in row.lower() for w in words)] + [{"n": 99, "p": 9}]}, 0.004
            wholes = [part.split("\n", 1) for part in below.split("\n\n## ")[1:]]
            name = re.search(r'\{"(\w+)": \{"1"', system)[1]
            return {name: {n: {"is": "same", "p": max(p for w, p in words.items() if w in whole.lower())} for n, whole in wholes}}, 0.009

        monkeypatch.setattr(earlier, "ask", ask)
        return asked

    return answer


@pytest.fixture
def opened(project: Path, registry: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Callable[..., str]:
    """What the hook tells a session its user types `message` into, empty where nothing."""

    def type_in(message: str, session: str = NEW, cwd: Path | None = None) -> str:
        hook = {"session_id": session, "cwd": str(cwd or project), "hook_event_name": "UserPromptSubmit", "prompt": message,
                "transcript_path": str(transcript_of(registry.parent, session))}
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(hook)))
        first_message_hook.main()
        out = capsys.readouterr().out
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    return type_in


def looks(name: str = "first-messages") -> list[dict]:
    log = earlier.LOGS / f"{name}.jsonl"
    return [json.loads(text) for text in log.read_text().splitlines()] if log.exists() else []


def why_none() -> str:
    return json.loads(session_log.LOG.read_text().splitlines()[-1])["why"]


# ---- a first message ----------------------------------------------------------


def test_a_first_message_hears_which_session_and_ticket_hold_its_subject(held, models, opened, project: Path, registry: Path) -> None:
    directory = held(PUMP, "/model", "the pump rattles", "and at night?", title="Quiet pump", records=(record("The pump rattles"), record("A worn bearing makes the noise")))
    held(LAMP, "dim the lamp", title="Lamp")
    (registry / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": PUMP, "name": "garden-46"}))
    (registry / "2.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": LAMP}))  # running, and not named yet
    prompts = models(pump=80)
    told = opened(MESSAGE)
    assert "held already" in told and "same area" not in told and "read each one named here" in told
    for part in ('"Quiet pump"', "open as garden-46", f"{NOW - timedelta(hours=2):%Y-%m-%d %H:%M}", "A worn bearing makes the noise", str(directory / "index.html")):
        assert part in told
    assert str(project / "agent/tickets/pump-runs-quietly.md") in told
    assert "Lamp" not in told and "lamp-dims" not in told and "pump-installed" not in told
    assert any("typed since: and at night?" in prompt and "its last answer ends: The last of a." in prompt for _, prompt in prompts)
    [look] = looks()
    assert (look["key"], look["picks"], look["tickets"]) == (NEW, [[PUMP, 80, "same"]], [["pump-runs-quietly", 80, "same"]])
    assert abs(datetime.fromisoformat(look["at"]) - datetime.now().astimezone()) < timedelta(minutes=5)
    assert look["cost"] == pytest.approx(0.026) and look["secs"] >= 0 and MESSAGE not in json.dumps(look)


@pytest.mark.parametrize(("p", "wording"), [(60, "held already"), (59, "same area"), (30, "same area"), (29, "")])
def test_how_sure_the_look_was_sets_its_wording(p: float, wording: str, held, models, opened) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(quiet=p)
    told = opened(MESSAGE)
    assert ("Quiet pump" in told) == bool(wording) and wording in told
    assert looks()[0]["picks"] == [[PUMP, p, "same"]], "what was too unsure to tell is logged all the same"


def test_the_likeliest_is_first_and_each_stands_in_its_own_band(held, models, opened) -> None:
    for session, word, hours in ((PUMP, "bearing", 9), (LAMP, "hose", 5), (HOOVER, "valve", 3), ("d1111111-0000-4000-8000-000000000000", "seal", 12)):
        held(session, f"the pump's {word}", title=f"The {word}", ago=timedelta(hours=hours))
    models(bearing=80, hose=20, valve=40, seal=99)
    sure, _, unsure = opened(MESSAGE).partition("same area")
    assert '"The bearing"' in sure and '"The valve"' in unsure
    assert [(session, p) for session, p, _ in looks()[0]["picks"]] == [(PUMP, 80), (HOOVER, 40), (LAMP, 20)], "three are read, the latest picked first"


def test_a_session_with_no_page_is_named_by_claude_codes_title_and_its_opening(held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", ai_title="Noise in the pump")
    held(LAMP, "a pump for the lamp?")
    models(pump=70)
    told = opened(MESSAGE)
    assert '"Noise in the pump", ended' in told and "it opened with: the pump rattles" in told
    assert f"claude --resume {PUMP}" in told and str(transcript_of(registry.parent, PUMP)) in told
    assert f'"session {LAMP[:8]}"' in told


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


def test_a_session_on_another_base_harness_is_found_and_a_run_nobody_sat_at_is_not(held, models, opened, project: Path, tmp_path: Path) -> None:
    held(LAMP, "the pump's lamp")
    agy_session(tmp_path, PUMP, "the pump rattles", project, title="Noise in the pump")
    running = tmp_path / "state" / "mx" / "agy-running" / f"{os.getpid()}.json"
    running.parent.mkdir()
    running.write_text(json.dumps({"session": PUMP, "began": base_harness.began(os.getpid()), "state": "idle", "updated": 1, "changed": 1, "interactive": True}))
    agy_session(tmp_path, HOOVER, "the pump, reviewed by a program", project, interactive=False)
    prompts = models(pump=80)
    told = opened(MESSAGE)
    assert '"Noise in the pump", open, last active' in told and "it opened with: the pump rattles" in told and f"agy --conversation {PUMP}" in told and f"claude --resume {LAMP}" in told
    assert {session for session, *_ in looks()[0]["picks"]} == {PUMP, LAMP}
    assert any("its last answer ends: The bearing is worn." in prompt for _, prompt in prompts)


def test_only_sessions_a_person_had_lately_are_looked_through(held, models, opened, tmp_path: Path) -> None:
    held(PUMP, "the pump, a month and more ago", ago=timedelta(days=31))
    held(LAMP, "the pump, started by a program", entrypoint="sdk-cli")
    held(HOOVER, "the pump, at work", cwd=tmp_path / "work" / "pumps")
    held(NEW, MESSAGE)
    held("d1111111-0000-4000-8000-000000000000", "/clear")
    models(**{"pump,": 90, "again,": 90, "/clear": 90})
    assert opened(MESSAGE) == "" and looks()[0]["picks"] == []


def test_outside_a_project_the_sessions_alone_are_looked_through(held, models, opened, project: Path, tmp_path: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    (project / "agent").rename(tmp_path / "gone")
    models(pump=80)
    assert "Quiet pump" in opened(MESSAGE) and looks()[0]["tickets"] == []


def test_a_directory_with_work_in_its_name_is_not_one_of_works(held, models, opened, project: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump", cwd=project / "pick-model-by-the-work-")
    models(pump=80)
    assert "Quiet pump" in opened(MESSAGE, cwd=project / "where-work-goes")


def test_a_ticket_the_message_names_is_no_news(held, models, opened) -> None:
    models(pump=80)
    assert opened("work the ticket pump-runs-quietly") == ""


@pytest.mark.parametrize("message", [
    "Continue from /home/u/garden/agent/handoffs/2026-12-20-pump.md: first run it", "/mx:pickup the pump", "read handoffs/pump.md and go on",
    "see session a11111 on the pump",
])
def test_a_first_message_that_names_a_handoff_or_a_session_starts_no_look(message: str, held, opened) -> None:
    held(PUMP, "the pump rattles")
    assert opened(message) == "" and why_none() == "it names a handoff or a session" and looks() == []


@pytest.mark.parametrize("message", ["ask garden-46 about the pump", "what came of the quiet pump at night?", f"what did {PUMP} find?", "go on with a11111"])
def test_a_session_named_by_its_title_short_name_or_id_is_not_looked_for(message: str, held, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="The quiet pump")
    (registry / "1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": PUMP, "name": "garden-46"}))
    assert opened(message) == "" and looks()[0]["named"] == [PUMP]


def test_an_id_that_is_no_sessions_names_none(held, models, opened) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(pump=80)
    assert "Quiet pump" in opened("the pump's container 3f2b9c1e-0000-4000-8000-000000000000 rattles again")


@pytest.mark.parametrize("message", ["?", "continue please", "https://example.org/pump", "/mx:retro", "[Image #1] what is this", "ok 12"])
def test_a_first_message_that_names_no_subject_starts_no_look(message: str, held, opened) -> None:
    held(PUMP, "the pump rattles")
    assert opened(message) == "" and why_none() == "it names no subject"


@pytest.mark.parametrize(("variable", "value", "why"), [
    ("DISPATCH_WORKLOG", "/w", "dispatched worker"), ("CLAUDE_CODE_SESSION_ATTENDED", "0", "print-mode session"), (earlier.OFF, "off", "switched off"), (earlier.OFF, "", "switched off"),
])
def test_a_worker_a_run_nobody_attends_and_a_switched_off_look_start_none(variable: str, value: str, why: str, held, opened, monkeypatch) -> None:
    held(PUMP, "the pump rattles")
    monkeypatch.setenv(variable, value)
    assert opened(MESSAGE) == "" and why_none() == why


def test_only_the_first_message_starts_a_look(held, models, opened) -> None:
    """Claude Code's own commands and what another session or a finished task sends are not it."""
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(pump=80)
    assert opened("/model opus") == "" and opened("<task-notification>done</task-notification>") == "" and looks() == []
    assert opened('<cross-session-message from-name="x">the pump</cross-session-message>') == "" and looks() == []
    assert opened(MESSAGE) and len(looks()) == 1
    assert opened("the pump again") == "" and len(looks()) == 1


def test_a_session_that_ran_before_the_hook_did_and_a_fork_start_none(held, opened) -> None:
    held(NEW, "fix the fence", "the pump next")
    assert opened("the pump next") == "" and why_none() == "not its first message"


def test_a_command_claude_code_ran_itself_is_no_first_message(held, models, opened, registry: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    held(NEW, "/help")
    ran = {"type": "system", "subtype": "local_command", "parentUuid": f"{NEW}-0"}
    path = transcript_of(registry.parent, NEW)
    path.write_text(path.read_text().replace('{"type": "assistant"', json.dumps(ran) + '\n{"type": "assistant"'))
    models(pump=80)
    assert "Quiet pump" in opened(MESSAGE)


def test_a_session_at_work_starts_none(opened, tmp_path: Path) -> None:
    assert opened(MESSAGE, cwd=tmp_path / "work" / "pumps") == "" and why_none() == "a session of ~/work or /tmp"


def test_a_session_a_clear_hands_a_handoff_to_starts_none(project: Path, opened, tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(project)], check=True)
    handoff = project / "agent" / "handoffs" / "pump.md"
    handoff.parent.mkdir()
    handoff.write_text(f"---\nsession: {PUMP}\npurpose: continuation\n---\n\n# Pump\n")
    for mode, session in (("ended", PUMP), ("started", NEW)):
        done = subprocess.run([sys.executable, CHECKPOINT, mode, "77"], input=json.dumps({"session_id": session, "cwd": str(project)}),
                              capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
    assert "pump.md" in done.stdout
    assert opened(MESSAGE) == "" and looks() == []


@pytest.fixture
def down(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Has the call to a model fail where the system prompt is one of `prompts`, or always."""

    def fail(*prompts: str) -> None:
        answers = earlier.ask

        def ask(system: str, prompt: str, model: str) -> tuple[dict, float]:
            if not prompts or system in prompts:
                raise RuntimeError("no network")
            return answers(system, prompt, model)

        monkeypatch.setattr(earlier, "ask", ask)

    return fail


def test_a_look_that_fails_tells_the_session_nothing(held, down, opened) -> None:
    held(PUMP, "the pump rattles")
    down()
    assert opened(MESSAGE) == "" and "no network" in looks()[0]["failed"]


def test_a_look_through_the_tickets_that_fails_keeps_the_sessions_found(held, models, down, opened) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(pump=80)
    down(earlier.PICK_TICKETS)
    assert "Quiet pump" in opened(MESSAGE)
    [look] = looks()
    assert look["picks"] and "failed" not in look and "no network" in look["tickets_failed"]


def test_a_transcript_no_reader_can_read_is_logged_and_keeps_the_other_sessions_found(
    held, models, opened, project: Path, registry: Path, tmp_path: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    transcript_of(registry.parent, HOOVER).write_text('{"type": "user", "cwd": "/srv/pump"}\n[1]\n')
    agy_session(tmp_path, LAMP, "the pump", project)
    [of_agy] = (tmp_path / ".gemini").rglob("transcript_full.jsonl")
    of_agy.write_text('{"step_index": 0, "type": "USER_INPUT"}\n')
    models(pump=80)
    assert "Quiet pump" in opened(MESSAGE) and "failed" not in looks()[0]
    assert {e["session_id"] for e in session_log.entries() if e.get("look") == "left out"} == {HOOVER, LAMP}


def test_a_look_that_cannot_start_tells_the_session_nothing_and_says_why(held, opened) -> None:
    directory = held(PUMP, "the pump rattles", title="Quiet pump")
    (directory / "session.md").write_bytes(b"# Quiet \xff pump\n")
    assert opened(MESSAGE) == "" and "UnicodeDecodeError" in looks()[0]["failed"]


def test_a_log_that_cannot_be_written_costs_the_session_nothing(held, models, opened, monkeypatch, tmp_path: Path) -> None:
    held(PUMP, "the pump rattles", title="Quiet pump")
    models(pump=80)
    (tmp_path / "file").touch()
    monkeypatch.setattr(earlier, "LOGS", tmp_path / "file" / "logs")
    assert "Quiet pump" in opened(MESSAGE)


def test_the_hook_runs_beside_the_turn_and_as_claude_code_starts_it(project: Path, tmp_path: Path) -> None:
    under = [hook for group in json.loads(HOOKS.read_text())["hooks"]["UserPromptSubmit"] for hook in group["hooks"]
             if hook["command"].endswith("/skills/session-page/first_message_hook.py")]
    assert [hook["async"] for hook in under] == [True]
    hook = {"session_id": NEW, "cwd": str(project), "prompt": "go on", "transcript_path": str(tmp_path / "none.jsonl")}
    done = subprocess.run([sys.executable, first_message_hook.__file__], input=json.dumps(hook), capture_output=True, text=True,
                          timeout=60, env={**os.environ, "HOME": str(tmp_path)})
    assert (done.returncode, done.stdout) == (0, ""), done.stderr
    assert '"look": "none"' in (tmp_path / "logs" / "session-page" / "log.jsonl").read_text()


# ---- a permission ----------------------------------------------------------------

ASKED = """
## Questions

- [Q1] **Reboot the pump's controller?** It has run for a year.
  - (a) Reboot it now
  - (b) Leave it
  - Recap: a new kernel waits
"""
NOTES = "- the kernel is old\n\n## Questions\n\n- [Q4] may I reboot the pump's controller\n  - Kind: permission\n  - (a) now\n  - (b) never\n"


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
            under_way.wait(timeout=30)
        return reads(*prompts)

    def answer(system: str, prompt: str, *, site: str, **call: object) -> str:
        under_way.wait(timeout=30)
        return "- a third way\n" if site == "critic" else "ASK\n- which kernel?"

    monkeypatch.setattr(earlier, "ask", look)
    monkeypatch.setattr(model_call, "answer", answer)
    monkeypatch.setattr(critic, "tossed", lambda session, tag: True)
    told = narrated(NOTES + "- [Q5] where the pump stands\n  - Kind: design\n  - (a) in the shed\n  - (b) outside\n", how="", status=3)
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


def test_a_model_is_asked_and_answers_with_an_object_and_its_cost(claude, tmp_path: Path) -> None:
    result = {"type": "result", "subtype": "success", "result": 'Here: {"picks": []}', "total_cost_usd": 0.004, "session_id": "s"}
    claude(f"echo '{json.dumps(result)}'")
    assert REAL_ASK("the system", "the prompt", earlier.PICKER) == ({"picks": []}, 0.004)
    argv = (tmp_path / "argv").read_text().splitlines()
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5" and argv[argv.index("--system-prompt") + 1] == "the system"
    assert "--no-session-persistence" in argv, "a look leaves no session behind"
    assert (tmp_path / "stdin").read_text() == "the prompt"


def test_a_model_that_gives_no_answer_is_a_failure(claude) -> None:
    claude("echo 'no network' >&2; exit 3")
    with pytest.raises(RuntimeError, match="no network"):
        REAL_ASK("system", "prompt", earlier.READER)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider", *sys.argv[1:]]))
