"""agy's sessions as the interface gives them: which run and what each is doing, which are recorded, and the command
that resumes one. Each check hands `agy_registry.note` payloads in the shape agy 1.6.2 writes them, as from a process
that runs; one runs what agy runs, the commands of `mx/hooks.json` and the status line, under a process that agy's name
was given. Run: make test, or pytest on this file."""

import io
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import base_harness
import forked
import agy_registry
import front_end
import looks
import retro_collect
from base_harness import read_transcript
from session_page import turn_starts
from steps import Step, spent_of, steps_of

HERE = Path(__file__).resolve().parent
MX = HERE.parents[1]
STATUS_LINE = MX.parent / "agy" / "statusline.sh"
FIRST, SECOND = "0ca5144a-6f3f-4da8-9e83-3f1b8315f066", "0fd436d6-d7ee-4a64-859a-902f4293631d"


class Agy:
    """A running agy, which says of its sessions what it does. It is the check's own process, or one `apart`, which can end."""

    def __init__(self, cwd: Path, *args: str, apart: bool = False):
        self.cwd, self.argv = cwd, ["agy", *args]
        self.process = subprocess.Popen(["sleep", "infinity"], cwd=cwd) if apart else None
        self.pid = self.process.pid if apart else os.getpid()

    def hook(self, event: str, session: str = FIRST, conversation: str = "", **fields: object) -> None:
        agy_registry.note({"hookEventName": event, "conversationId": conversation or session, "rootConversationId": session,
                           "cwd": str(self.cwd), "transcriptPath": "", "invocationNum": 0, **fields}, self.pid, self.argv)

    def status(self, state: str, session: str = FIRST, **fields: object) -> None:
        """Its status line ran, which notes what the session does and keeps what the line says."""
        given = {"conversation_id": session, "cwd": str(self.cwd), "agent_state": state, **fields}
        agy_registry.note(given, self.pid, self.argv)
        base_harness.keep_status(*base_harness.read_status(given), time.time())

    def killed(self) -> None:
        if self.process:
            self.process.kill()
            self.process.wait()


@pytest.fixture
def home(own_home: Path) -> Path:
    (own_home / "lamp").mkdir()
    return own_home


@pytest.fixture
def start(home: Path) -> Iterator[Callable[..., Agy]]:
    started: list[Agy] = []

    def one(*args: str, apart: bool = False) -> Agy:
        started.append(Agy(home / "lamp", *args, apart=apart))
        return started[-1]
    yield one
    for agy in started:
        agy.killed()


def conversation(home: Path, session: str, title: str = "", parent: str = "") -> Path:
    """The transcript and the row agy keeps of a conversation."""
    own = home / ".gemini" / "antigravity-cli"
    transcript = own / "brain" / session / ".system_generated" / "logs" / "transcript_full.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text((HERE / "fixtures" / "transcript.jsonl").read_text())
    with closing(sqlite3.connect(own / "conversation_summaries.db")) as database, database:
        database.execute("CREATE TABLE IF NOT EXISTS conversation_summaries (conversation_id text, title text, parent_conversation_id text)")
        database.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?)", (session, title, parent))
    return transcript


def states() -> dict[str, str]:
    return {s.id: s.state for s in base_harness.live_sessions()}


@pytest.mark.starts_process
def test_a_session_runs_from_its_first_prompt_until_its_process_ends(home: Path, start: Callable[..., Agy]) -> None:
    agy, other = start(apart=True), start()
    agy.status("idle", session="")
    assert states() == {}
    agy.hook("PreInvocation")
    other.hook("PreInvocation", SECOND)
    assert {(s.id, s.home, s.pid, s.resume) for s in base_harness.live_sessions()} == {
        (FIRST, home / "state" / "mx", agy.pid, f"agy --conversation {FIRST}"),
        (SECOND, home / "state" / "mx", other.pid, f"agy --conversation {SECOND}")}
    agy.killed()
    assert states() == {SECOND: "busy"}


def test_a_turn_that_ends_leaves_the_session_idle_or_with_its_tasks_running(start: Callable[..., Agy]) -> None:
    agy = start()
    agy.hook("PreInvocation")
    agy.hook("Stop", fullyIdle=False)
    assert states() == {FIRST: "background"}
    agy.hook("PreInvocation")
    assert states() == {FIRST: "busy"}
    agy.hook("Stop", fullyIdle=True)
    assert states() == {FIRST: "idle"}


@pytest.mark.parametrize("said, state", [
    ({"state": "tool_use"}, "waiting"), ({"state": "working", "task_count": 1}, "busy"),
    ({"state": "reviewing"}, "busy"), ({"state": "idle"}, "idle"), ({"state": "idle", "task_count": 1}, "background"),
], ids=["a permission or a question is asked", "a tool runs", "agy judges a command", "the turn was cancelled", "a task goes on"])
def test_the_status_line_says_what_no_hook_does(start: Callable[..., Agy], said: dict, state: str) -> None:
    agy = start()
    agy.hook("PreInvocation")
    agy.status(**said)
    assert states() == {FIRST: state}


@pytest.mark.starts_process
def test_what_agy_runs_keeps_its_session_and_draws_its_line(home: Path) -> None:
    """The hooks' commands and the status line's, as agy runs them: by a shell of its own, each with its payload on stdin."""
    hooks = json.loads((MX / "hooks.json").read_text())["sessions"]
    [prompted], [ended] = ([hook["command"] for hook in hooks[event]] for event in ("PreInvocation", "Stop"))
    hook = {"conversationId": FIRST, "rootConversationId": FIRST, "cwd": str(home / "lamp"), "transcriptPath": "", "invocationNum": 0}
    status = {"conversation_id": FIRST, "cwd": str(home / "lamp"), "agent_state": "tool_use",
              "context_window": {"used_percentage": 40, "total_input_tokens": 9000}}
    runs = {"busy": (prompted, hook | {"hookEventName": "PreInvocation"}), "background": (ended, hook | {"hookEventName": "Stop", "fullyIdle": False}),
            "waiting": (str(STATUS_LINE), status)}
    script = "".join(f"sh -c {shlex.quote(command)} <<'END'\n{json.dumps(given)}\nEND\necho over; read -r _\n" for command, given in runs.values())
    agy = subprocess.Popen(["bash", "-c", 'exec -a agy bash -c "$0"', script], cwd=MX, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    for state in runs:
        said = list(iter(agy.stdout.readline, "over\n"))
        [live] = base_harness.live_sessions()
        assert (live.id, live.pid, live.state, live.interactive, live.cwd) == (FIRST, agy.pid, state, True, home / "lamp")
        agy.stdin.write("\n")
        agy.stdin.flush()
    agy.communicate()
    who, use = said
    assert (FIRST in who, "ctx" in use) == (True, True)
    assert (live.status["harness"], live.status["context"]) == ("agy", {"used": 40, "tokens": 9000})
    assert states() == {}, "agy has ended"


def test_a_session_left_by_a_clear_no_longer_runs(start: Callable[..., Agy]) -> None:
    agy = start()
    agy.hook("PreInvocation")
    agy.status("idle", SECOND)
    assert states() == {SECOND: "idle"}


def test_a_session_left_by_a_clear_stays_left_when_a_command_it_started_ends(home: Path, start: Callable[..., Agy]) -> None:
    """agy gives the left conversation a turn then, whose hooks run as any turn's; the process has the new one's lock open."""
    presence = home / ".gemini" / "antigravity-cli" / "presence"
    presence.mkdir(parents=True)
    agy = start()
    with (presence / f"{SECOND}.lock").open("w"):
        agy.status("idle", SECOND)
        agy.hook("PreInvocation")
        agy.hook("Stop", fullyIdle=True)
        assert states() == {SECOND: "idle"}
        agy.hook("PreInvocation", SECOND)
    assert states() == {SECOND: "busy"}


def test_a_subagents_turn_is_not_the_sessions(start: Callable[..., Agy]) -> None:
    agy = start()
    agy.hook("PreInvocation")
    agy.hook("Stop", conversation=SECOND, fullyIdle=True)
    assert states() == {FIRST: "busy"}


@pytest.mark.starts_process
def test_the_registry_holds_no_file_of_a_process_that_ended_once_another_starts(start: Callable[..., Agy]) -> None:
    gone, agy = start(apart=True), start()
    gone.hook("PreInvocation")
    gone.killed()
    agy.hook("PreInvocation", SECOND)
    [registry] = [r for r in base_harness.registries() if r.is_dir()]
    assert [path.name for path in registry.iterdir()] == [f"{agy.pid}.json"]


@pytest.mark.starts_process
def test_a_pid_another_process_was_given_since_is_no_session(start: Callable[..., Agy]) -> None:
    agy = start(apart=True)
    agy.hook("PreInvocation")
    [registry] = [r for r in base_harness.registries() if r.is_dir()]
    (registry / f"{agy.pid}.json").rename(registry / f"{os.getpid()}.json")
    assert states() == {}


def test_every_conversation_but_a_subagents_is_recorded_with_its_title(home: Path) -> None:
    transcript = conversation(home, FIRST, "Mend the lamp")
    conversation(home, SECOND, parent=FIRST)
    [place] = base_harness.recording_homes()
    [session] = base_harness.recorded_sessions(place)
    assert (session.id, session.home, session.transcript, session.resume) == (FIRST, home / "state" / "mx", transcript, f"agy --conversation {FIRST} --model gemini-4-neon-low")
    assert base_harness.title(transcript, base_harness.read_transcript(transcript)) == "Mend the lamp"
    assert base_harness.resume_command(FIRST) == session.resume


def test_sessions_are_still_recorded_where_agys_database_cannot_be_read(home: Path) -> None:
    transcript = conversation(home, FIRST, "Mend the lamp")
    (home / ".gemini" / "antigravity-cli" / "conversation_summaries.db").write_text("not a database, whatever its name says")
    assert [s.id for s in base_harness.recorded_sessions(base_harness.recording_homes()[0])] == [FIRST]
    assert base_harness.title(transcript, []) == ""


@pytest.mark.starts_process
@pytest.mark.parametrize("args, read", [((), True), (("-p", "hi"), False)], ids=["interactive", "one prompt"])
def test_a_retro_reads_a_session_someone_sat_at_while_it_runs_and_after_it_ended(home: Path, start: Callable[..., Agy], args: tuple, read: bool) -> None:
    transcript = conversation(home, FIRST, "Mend the lamp")
    agy = start(*args, apart=True)
    agy.hook("PreInvocation")
    agy.hook("Stop", fullyIdle=True)
    [session] = base_harness.recorded_sessions(base_harness.recording_homes()[0])
    running = retro_collect.digest(session, [])
    agy.killed()
    ended = retro_collect.digest(session, [])
    assert running == ended
    assert (ended.interactive, ended.cwd) == (read, str(home / "lamp"))
    assert ("title: Mend the lamp" in ended.text) is read
    assert {e["cwd"] for e in base_harness.read_transcript(transcript)} == {str(home / "lamp")}


@pytest.mark.parametrize("runs", [((), ("-p", "hi")), (("-p", "hi"), ())], ids=["sat at first", "sat at later"])
def test_a_session_someone_sat_at_once_is_one_whatever_else_is_run_on_it(home: Path, start: Callable[..., Agy], runs: tuple) -> None:
    transcript = conversation(home, FIRST)
    for args in runs:
        start(*args).hook("PreInvocation")
    assert {e["entrypoint"] for e in base_harness.read_transcript(transcript)} == {"cli"}


def test_a_session_resumed_from_another_directory_still_runs_in_its_own(home: Path, start: Callable[..., Agy]) -> None:
    """agy hands its hooks the conversation's directory and its status line the terminal's."""
    transcript = conversation(home, FIRST)
    agy = start()
    agy.hook("PreInvocation")
    agy.status("idle", cwd=str(home / "bank"))
    assert {e["cwd"] for e in base_harness.read_transcript(transcript)} == {str(home / "lamp")}


def test_a_payload_no_agy_hands_over_starts_no_session(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {"conversation_id": FIRST, "cwd": str(home / "lamp"), "agent_state": "working"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    agy_registry.main()
    assert states() == {}
    assert not list(agy_registry.agy.registry(agy_registry.agy.home()).glob("*"))


@pytest.mark.starts_process
def test_a_session_is_listed_beside_a_claude_code_one_and_takes_no_message(
        home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """Its tmux pane is read off its process, which agy's registry leaves out."""
    registry = home / ".claude" / "sessions"
    registry.mkdir(parents=True)
    outside = subprocess.Popen(["cat"], stdin=subprocess.PIPE, env={"PATH": os.environ["PATH"]})
    request.addfinalizer(lambda: outside.communicate())
    (registry / f"{outside.pid}.json").write_text(json.dumps({"pid": outside.pid, "sessionId": SECOND, "name": "agents-46", "status": "idle", "cwd": "/srv/ledger"}))
    monkeypatch.setenv("TMUX", "/tmp/tmux,1,0")
    monkeypatch.setenv("TMUX_PANE", "%21")
    agy = start(apart=True)
    agy.hook("PreInvocation")
    sessions = HERE.parent / "sessions"
    claude, other = json.loads(forked.run([sessions, "list"], check=True).stdout)
    assert (claude["harness"], claude["id"], claude["pane"]) == ("claude", SECOND, None)
    assert other == {"session": None, "code": None, "names": [], "ids": [], "harness": "agy", "id": FIRST, "name": "", "state": "busy", "cwd": str(home / "lamp"), "pid": agy.pid, "pane": "%21", "background": False, "status": None}
    told = forked.run([sessions, "tell", "--pid", str(agy.pid), "--sender", "hypervisor"], input="hi")
    assert (told.returncode, told.stderr) == (1, f"{FIRST} cannot be messaged: agy tells the way in to the session's own commands alone\n")


def test_a_session_starts_on_its_model_with_the_prompt_as_its_first_message(home: Path) -> None:
    opening = base_harness.interactive("board-fix", home / "lamp", "--help; $(x)", "gemini-4-neon", "high")
    assert opening.argv == ["agy", "--model", "gemini-4-neon", "--effort", "high", "--prompt-interactive", "--help; $(x)"]
    assert opening.held == "instructions"
    (home / "HOST.md").write_text("---\nisolated: true\n---\n")
    plain = base_harness.interactive("board-fix", home / "lamp", "hello", "gemini-4-neon")
    assert (plain.argv, plain.held) == (["agy", "--model", "gemini-4-neon", "--prompt-interactive", "hello"], "isolated host")


@pytest.mark.parametrize("settings, warned", [
    (None, True), ("{", True), ('{"trustedWorkspaces": ["HOME"]}', True), ('{"trustedWorkspaces": ["HOME/lamp"]}', False)])
def test_a_directory_agy_was_never_trusted_in_may_hold_the_prompt(home: Path, settings: str | None, warned: bool) -> None:
    """Trust in the directory above does not reach it, as agy 1.6.2 has it."""
    own = home / ".gemini" / "antigravity-cli"
    own.mkdir(parents=True)
    if settings:
        (own / "settings.json").write_text(settings.replace("HOME", str(home)))
    assert ("trust dialog" in base_harness.interactive("x", home / "lamp", "", "gemini-4-neon").warning) == warned


@pytest.mark.starts_process
def test_a_running_session_says_where_it_runs_and_whether_someone_sits_at_it(home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMUX", "/tmp/tmux,1,0")
    monkeypatch.setenv("TMUX_PANE", "%7")
    sat_at, printed = start(apart=True), start("-p", "hi", apart=True)
    sat_at.hook("PreInvocation")
    printed.hook("PreInvocation", SECOND)
    found = {s.id: s for s in map(base_harness.placed, base_harness.live_sessions())}
    assert {i: (s.pane, s.cwd, s.interactive) for i, s in found.items()} == {
        FIRST: ("%7", home / "lamp", True), SECOND: ("%7", home / "lamp", False)}


@pytest.mark.starts_process
def test_a_run_of_one_prompt_on_a_session_someone_sat_at_is_not_one_to_type_into(start: Callable[..., Agy]) -> None:
    sat_at = start(apart=True)
    sat_at.hook("PreInvocation")
    sat_at.killed()
    start("-p", "hi").hook("PreInvocation")
    assert [s.interactive for s in base_harness.live_sessions()] == [False]


def test_a_session_says_since_when_it_has_been_doing_what_it_does(start: Callable[..., Agy]) -> None:
    changed = lambda: base_harness.live_sessions()[0].changed
    agy = start()
    agy.hook("PreInvocation")
    working = changed()
    agy.status("idle")
    rested = changed()
    agy.status("idle")
    assert working < rested == changed()


def test_an_entry_cut_off_hides_no_other_session(start: Callable[..., Agy]) -> None:
    start().hook("PreInvocation")
    [registry] = [r for r in base_harness.registries() if r.is_dir()]
    (registry / "1.json").write_text('{"session": "')
    assert states() == {FIRST: "busy"}


def test_a_front_end_finds_every_session_but_a_subagents(home: Path) -> None:
    agy = front_end.SHOWN["agy"]
    assert not agy.has_run(home / "state" / "mx")
    transcript = conversation(home, FIRST)
    conversation(home, SECOND, parent=FIRST)
    place = front_end.of(transcript).home_of(transcript)
    assert agy.has_run(place)
    place.mkdir(parents=True)
    assert [h for h in front_end.homes() if agy is front_end.at(h)] == [place]
    assert agy.transcripts(place) == {FIRST: [transcript]}
    assert agy.transcripts(place) is agy.transcripts(place)
    assert front_end.written(FIRST) == [transcript]


def test_a_sessions_replies_are_its_own_and_its_subagents_by_the_name_of_the_model(home: Path) -> None:
    transcript, beside, under = conversation(home, FIRST), conversation(home, SECOND, parent=FIRST), conversation(home, "third", parent=SECOND)
    said = lambda step, **more: json.dumps({"step_index": step, "type": "PLANNER_RESPONSE", "created_at": "2026-12-18T09:53:31Z",
                                            "model": "gemini-4-neon-low", **more}) + "\n"
    transcript.write_text(said(2, input_tokens=15655, cache_read_tokens=0, output_tokens=359) + said(4, content="no tokens told"))
    beside.write_text(said(1, model="gemini-4-carbon", input_tokens=10, cache_read_tokens=20, output_tokens=30))
    under.write_text(said(3, input_tokens=1, output_tokens=2))
    at = 1797587611  # 2026-12-18T09:53:31Z
    own, theirs = [(f"{SECOND}/1", at, "gemini-4-carbon", 10, 20, 30)], [("third/3", at, "gemini-4-neon", 1, 0, 2)]
    of = lambda path: [(r.id, round(r.at), r.model, r.input, r.cache_read, r.output) for r in front_end.of(path).replies(path)]
    assert of(transcript) == [(f"{FIRST}/2", at, "gemini-4-neon", 15655, 0, 359), *own, *theirs]
    assert of(beside) == [*own, *theirs]


def test_a_front_end_is_told_when_a_session_was_last_prompted(home: Path) -> None:
    transcript = conversation(home, FIRST)
    prompted = lambda: front_end.of(transcript).reading(transcript).prompted
    asked = [json.loads(line)["created_at"] for line in transcript.read_text().splitlines() if '"USER_INPUT"' in line]
    assert prompted() == datetime.fromisoformat(asked[-1]).timestamp()
    with transcript.open("a") as f:
        f.write(json.dumps({"type": "USER_INPUT", "created_at": "2036-01-01T00:00:00Z"}) + "\n" + '{"type": "GENERIC", "content": "USER_INPUT"}\n{"type": "USER_INPUT", "cre')
    assert prompted() == datetime(2036, 1, 1, tzinfo=UTC).timestamp()
    transcript.write_text("")
    assert prompted() is None
    transcript.unlink()
    assert front_end.of(transcript).reading(transcript) is None


def test_an_index_holds_a_sessions_title_and_where_it_ran(home: Path, start: Callable[..., Agy]) -> None:
    transcript = conversation(home, FIRST, "Mend the lamp")
    agy = front_end.of(transcript)
    unknown = agy.beside(transcript)
    start().hook("PreInvocation")
    listed = agy.indexed(transcript, transcript.stat(), front_end.Indexed())
    assert (listed.title, listed.cwd, listed.person) == ("Mend the lamp", str(home / "lamp"), True)
    assert unknown != listed.beside == agy.beside(transcript)
    entitle("Mend the other one", home)
    assert agy.beside(transcript) != listed.beside


def test_the_line_a_person_pastes_resumes_the_session_where_it_ran(home: Path, start: Callable[..., Agy]) -> None:
    conversation(home, FIRST)
    start().hook("PreInvocation")
    assert front_end.resume_line(FIRST) == f"cd {home / 'lamp'} && agy --conversation {FIRST} --model gemini-4-neon-low"


def entitle(title: str, home: Path) -> None:
    with closing(sqlite3.connect(home / ".gemini/antigravity-cli/conversation_summaries.db")) as database, database:
        database.execute("UPDATE conversation_summaries SET title = ?", (title,))


def test_a_title_agy_gives_later_is_read(home: Path) -> None:
    """agy keeps its database open, so what it writes stays in the write-ahead log."""
    transcript = conversation(home, FIRST)
    title = lambda: front_end.of(transcript).reading(transcript).title
    with closing(sqlite3.connect(home / ".gemini/antigravity-cli/conversation_summaries.db")) as agy:
        agy.execute("PRAGMA journal_mode=WAL")
        agy.execute("SELECT * FROM conversation_summaries").fetchall()
        assert title() == ""
        database = (home / ".gemini/antigravity-cli/conversation_summaries.db").read_bytes()
        entitle("Mend the lamp, and then the other one", home)
        assert (home / ".gemini/antigravity-cli/conversation_summaries.db").read_bytes() == database
        assert title() == "Mend the lamp, and then the other one"


def test_whoever_listens_hears_where_a_change_to_the_sessions_would_show(home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch) -> None:
    transcript = conversation(home, FIRST)
    running = start()
    running.hook("PreInvocation")
    heard: set[tuple[str, str | None]] = set()
    monkeypatch.setattr(looks, "heard", lambda path, names: heard.add((str(path), names)))
    base_harness.live_sessions()
    agy = front_end.of(transcript)
    agy.reading(transcript)
    agy.transcripts(agy.home_of(transcript))
    registry, database = home / "state/mx/agy-running", home / ".gemini/antigravity-cli/conversation_summaries.db"
    assert {(str(registry), "*.json"), (str(registry / f"{running.pid}.json"), None), (str(transcript), None),
            (str(home / ".gemini/antigravity-cli/brain"), "*/"), (str(database), None), (f"{database}-wal", None)} <= heard


def test_a_new_title_is_read_once_agy_lets_go_of_its_database(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *args, **kwargs: connect(*args, **{**kwargs, "timeout": 0}))
    transcript = conversation(home, FIRST, "Mend the lamp")
    title = lambda: front_end.of(transcript).reading(transcript).title
    assert title() == "Mend the lamp"
    entitle("Mend the lamp, and then the other one", home)
    with closing(sqlite3.connect(home / ".gemini/antigravity-cli/conversation_summaries.db")) as agy:
        agy.execute("BEGIN EXCLUSIVE")
        assert title() == "Mend the lamp"
    assert title() == "Mend the lamp, and then the other one"


def test_a_session_is_started_with_its_first_prompt_and_resumed_on_what_is_picked(home: Path) -> None:
    agy, place = front_end.running("gemini-4-neon"), home / "state" / "mx"
    picked = {"model": "gemini-4-neon", "effort": "", "mode": "plan"}
    assert agy.started("", place, picked, "mend 'it'") == "agy --model gemini-4-neon --mode plan --prompt-interactive 'mend '\"'\"'it'\"'\"''"
    assert agy.resumed(FIRST, place, picked) == f"agy --conversation {FIRST} --model gemini-4-neon --mode plan"
    assert agy.home() == place
    place.mkdir(parents=True)
    assert front_end.restore_line(FIRST, place, "/srv", ".gone.json") == f"cd /srv && agy --conversation {FIRST}"


def replied(transcript: Path, model: str, at: datetime) -> None:
    with transcript.open("a") as lines:
        lines.write(json.dumps({"step_index": 99, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
                                "created_at": at.isoformat(), "model": model, "content": "fig"}) + "\n")


def test_a_session_resumes_on_the_model_of_its_last_reply(home: Path) -> None:
    transcript = conversation(home, FIRST)
    replied(transcript, "gemini-4-carbon-high", datetime(2026, 12, 19, tzinfo=UTC))
    agy = front_end.of(transcript)
    assert agy.ran_with(transcript) == {"model": "gemini-4-carbon-high", "effort": "high"}
    [recorded] = base_harness.recorded_sessions(base_harness.recording_homes()[0])
    assert {recorded.resume, base_harness.resume_command(FIRST), front_end.resume_line(FIRST), front_end.restore_line(FIRST, recorded.home, ""),
            agy.resumed(FIRST, recorded.home, agy.ran_with(transcript))} == {f"agy --conversation {FIRST} --model gemini-4-carbon-high"}


def test_a_session_resumes_on_the_model_chosen_in_it_since_its_last_reply(home: Path, start: Callable[..., Agy]) -> None:
    transcript = conversation(home, FIRST)
    running = start()
    running.hook("PreInvocation")
    resumes = lambda: [s.resume for s in base_harness.live_sessions()]
    running.status("idle", model={"display_name": "Gemini Neon", "effort": "medium"})
    assert resumes() == [f"agy --conversation {FIRST} --model 'Gemini Neon' --effort medium"]
    running.status("idle", model={"display_name": "Gemini Carbon (High)", "effort": "high"})
    on_carbon = f"agy --conversation {FIRST} --model 'Gemini Carbon (High)'"
    assert resumes() == [on_carbon]
    running.killed()
    agy, place = front_end.of(transcript), home / "state" / "mx"
    assert agy.ran_with(transcript) == {"model": "Gemini Carbon (High)", "effort": "high"}
    assert front_end.resume_line(FIRST) == front_end.restore_line(FIRST, place, str(home / "lamp")) == f"cd {home / 'lamp'} && {on_carbon}"
    assert agy.resumed(FIRST, place, {"mode": "plan"}) == f"{on_carbon} --mode plan"
    assert agy.resumed(FIRST, place, {"model": "gemini-4-neon", "effort": "low"}) == f"agy --conversation {FIRST} --model gemini-4-neon --effort low"
    replied(transcript, "gemini-4-neon-medium", datetime.now(UTC) + timedelta(hours=1))  # in print mode, which has no status line
    assert front_end.restore_line(FIRST, place, "") == f"agy --conversation {FIRST} --model gemini-4-neon-medium"


def test_what_agy_has_none_of_is_shown_as_none_and_never_done(home: Path) -> None:
    transcript = conversation(home, FIRST)
    agy = front_end.of(transcript)
    place = agy.home_of(transcript)
    assert (agy.label(place), agy.homes_in(home), agy.branch_of(transcript), agy.turns_ended(transcript.read_bytes())) == ("agy", [], "", 0)
    assert (agy.plugin_installed(place), agy.plugin_loaded(place, FIRST)) == (None, None)
    for undone in (lambda: agy.bring(transcript, place), lambda: agy.forked(SECOND, FIRST, place, {})):
        with pytest.raises(NotImplementedError):
            undone()


@pytest.mark.starts_process
def test_the_running_sessions_are_listed_for_a_program_with_the_command_that_restores_each(home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch) -> None:
    agy = start()
    agy.hook("PreInvocation")
    listed = lambda *args: json.loads(subprocess.run([MX / "adapters" / "live-sessions", *args], capture_output=True, text=True, check=True).stdout)
    [session] = listed()
    assert {k: session[k] for k in ("id", "pid", "state", "restore")} == {
        "id": FIRST, "pid": agy.pid, "state": "busy", "restore": f"cd {home / 'lamp'} && agy --conversation {FIRST}"}
    assert listed("--here") == []
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", SECOND)
    assert listed("--here") == [{"id": SECOND}]
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", FIRST)
    assert listed("--here") == [session]


# ---- what is sent into a session --------------------------------------------


TASK, HELPER = f"{FIRST}/task-20", SECOND
RUNNING = f"Tool is running as a background task with task id: {TASK}\nTask Description: make"
STARTED = f'Created the following subagent:\n{{\n  "conversationId":  "{HELPER}"\n}}'


def said_at(second: int, kind: str, content: str = "", source: str = "MODEL", **fields: object) -> dict:
    return {"source": source, "type": kind, "status": "DONE", "created_at": f"2026-12-18T10:00:{second:02d}Z", "content": content, **fields}


def message(content: str, sender: str, second: int) -> dict:
    """A message's line, in the wrapper agy 1.5.29 gives one (`fixtures/subagent.jsonl`)."""
    return said_at(second, "SYSTEM_MESSAGE", "The following is a <SYSTEM_MESSAGE> not actually sent by the user. It is provided by the system as important information to pay attention to.\n\n"
                   f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-18T10:00:00Z sender={sender} priority=MESSAGE_PRIORITY_HIGH content={content}\n</SYSTEM_MESSAGE>", "SYSTEM")


def finished(printed: str, code: int = 0) -> str:
    return f'Task id "{TASK}" finished with result:\nDuration: 12s\nCommand exited with code {code}.\n\nCommand output:\n{printed}'


def at_work(tmp_path: Path, *lines: dict, helpers: str = STARTED) -> Path:
    """A conversation whose one prompt had it start a slow command and a subagent, and then `lines`."""
    calls = [{"name": "run_command", "args": {"CommandLine": "make"}}, {"name": "invoke_subagent", "args": {"Role": "Reader", "Prompt": "read a.txt"}}]
    whole = [said_at(0, "USER_INPUT", "<USER_REQUEST>\ngo\n</USER_REQUEST>"), said_at(1, "PLANNER_RESPONSE", tool_calls=calls),
             said_at(2, "GENERIC", f"Created At: 2026-12-18T10:00:02Z\n{RUNNING}", status="RUNNING"),
             said_at(3, "GENERIC", f"Created At: 2026-12-18T10:00:03Z\nCompleted At: 2026-12-18T10:00:04Z\n{helpers}"), *lines]
    held = tmp_path / "transcript_full.jsonl"
    held.write_text("".join(json.dumps({"step_index": n, **line}) + "\n" for n, line in enumerate(whole)))
    return held


def calls_of(transcript: Path) -> dict[str, Step]:
    return {step.tool: step for step in steps_of(read_transcript(transcript)) if step.tool}


def took(step: Step) -> int:
    return round((step.done - step.at).total_seconds())


def sent_into(transcript: Path) -> list[list[dict]]:
    """What woke the session, a list for each turn it started."""
    return [entry["peers"] for entry in read_transcript(transcript) if "peers" in entry]


def test_a_finished_background_task_and_a_subagents_answer_are_read_without_agys_wrapper() -> None:
    [[task]] = sent_into(HERE / "fixtures" / "transcript.jsonl")
    assert (task["name"], task["session"]) == ("background task", False)
    assert task["text"].startswith("Duration: 12s\nCommand exited with code 0.")
    assert task["text"].endswith("/tasks/task-20.log")
    assert sent_into(HERE / "fixtures" / "subagent.jsonl") == [[
        {"name": "subagent", "text": "/tmp/agy/proj/a.txt holds: one", "session": False, "failed": False}]]


def test_messages_that_wake_a_session_together_are_all_on_the_turn_they_start(tmp_path: Path) -> None:
    ended = "Job build ended with exit 0 after 2m: `make`. `job log build` shows its output."
    quoting = "It writes:\n</SYSTEM_MESSAGE>\nand stops."
    held = at_work(tmp_path, said_at(5, "PLANNER_RESPONSE", "Waiting."), message(ended, FIRST, 6), message(quoting, "a-stranger", 6), message(finished("woke"), TASK, 6))
    assert [[(m["name"], m["text"], m["session"]) for m in woke] for woke in sent_into(held)] == [
        [("job build", ended, False), ("", quoting, True), ("background task", finished("woke").split("result:\n")[1], False)]]
    assert len(turn_starts(read_transcript(held))) == 2


@pytest.mark.parametrize("resting", [False, True], ids=["mid-turn", "between turns"])
def test_a_slow_command_and_a_subagent_show_what_came_of_them_and_when(tmp_path: Path, resting: bool) -> None:
    """Each is its own call's result, wherever its message lands, and a failed command is a failed call."""
    held = at_work(tmp_path, *[said_at(5, "PLANNER_RESPONSE", "Waiting.")] * resting, message(finished("no rule", 2), TASK, 14), message("a.txt holds: one", HELPER, 23))
    made, helped = calls_of(held)["Bash"], calls_of(held)["Agent"]
    assert (made.output, made.failed, took(made)) == ("Duration: 12s\nCommand exited with code 2.\n\nCommand output:\nno rule", True, 12)
    assert (helped.output, helped.failed, took(helped)) == ("a.txt holds: one", False, 20)
    assert [len(woke) for woke in sent_into(held)] == [2] * resting, "on the page only where they woke the session"


def test_a_call_still_running_keeps_what_it_said_as_it_started(tmp_path: Path) -> None:
    held = at_work(tmp_path, message("Task is still printing", TASK, 9))
    assert (calls_of(held)["Bash"].output, calls_of(held)["Agent"].output) == (RUNNING, STARTED)
    assert [[m["text"] for m in sent] for sent in sent_into(held)] == [["Task is still printing"]], "a word before its end is no result, and is not lost"


def test_all_a_subagent_says_is_in_its_calls_result(tmp_path: Path) -> None:
    held = at_work(tmp_path, message("Which a.txt?", HELPER, 9), message("It holds: one", HELPER, 23))
    assert (calls_of(held)["Agent"].output, took(calls_of(held)["Agent"])) == ("Which a.txt?\n\nIt holds: one", 20)


def test_subagents_one_call_started_all_answer_into_its_result(tmp_path: Path) -> None:
    other = "7c1f3a52-0d1e-4a53-9d5b-3a1f0f3c8e11"
    held = at_work(tmp_path, message("a.txt holds: one", HELPER, 9), message("b.txt holds: two", other, 23), helpers=f"{STARTED}\n{STARTED.replace(HELPER, other)}")
    assert calls_of(held)["Agent"].output == "a.txt holds: one\n\nb.txt holds: two"


@pytest.mark.parametrize("code", [0, 2])
def test_a_command_failed_by_its_own_exit_code_whatever_it_printed(tmp_path: Path, code: int) -> None:
    printed = f'Command exited with code {2 - code}.\nTask id "x" finished with result:\nend'
    held = at_work(tmp_path, said_at(5, "PLANNER_RESPONSE", "Waiting."), message(finished(printed, code), TASK, 14))
    [[told]] = sent_into(held)
    assert calls_of(held)["Bash"].failed is told["failed"] is bool(code)
    assert calls_of(held)["Bash"].output.endswith(printed) and told["text"].endswith(printed)


def test_what_lands_mid_turn_and_is_no_calls_result_joins_the_turn(tmp_path: Path) -> None:
    ended = "Job build ended with exit 0 after 2m: `make`."
    held = at_work(tmp_path, message(ended, FIRST, 9), message("Is the base right?", "a-stranger", 10), said_at(12, "PLANNER_RESPONSE", "Done."))
    assert [(m["name"], m["text"]) for sent in sent_into(held) for m in sent] == [("job build", ended), ("", "Is the base right?")]
    assert len(turn_starts(read_transcript(held))) == 1


def test_a_task_that_ends_as_the_user_types_is_on_no_turn_of_theirs(tmp_path: Path) -> None:
    """What agy still had queued comes under the prompt that wakes the session."""
    held = at_work(tmp_path, said_at(5, "PLANNER_RESPONSE", "Waiting."), said_at(20, "USER_INPUT", "<USER_REQUEST>\nand?\n</USER_REQUEST>"), message(finished("woke"), TASK, 20))
    assert sent_into(held) == [] and took(calls_of(held)["Bash"]) == 18
    assert len(turn_starts(read_transcript(held))) == 2


def test_a_message_that_wakes_the_session_is_read_once(tmp_path: Path) -> None:
    """Its text is what the model took in, whether or not it is a call's result too."""
    text = "x" * 5000
    held = at_work(tmp_path, said_at(5, "PLANNER_RESPONSE", "Waiting."), message(finished(text), TASK, 14))
    woken = [s.consumed_bytes for s in spent_of(read_transcript(held)) if s.at.second == 14]
    assert 5000 < sum(woken) < 6000


def test_each_message_of_a_subagent_is_read_once(tmp_path: Path) -> None:
    held = at_work(tmp_path, message("x" * 5000, HELPER, 14), message("y" * 5000, HELPER, 23))
    assert 10000 <= sum(s.consumed_bytes for s in spent_of(read_transcript(held)) if s.at.second in (14, 23)) < 10500


def test_a_message_in_a_wrapper_this_reader_does_not_know_is_shown_whole_as_agys_own(tmp_path: Path) -> None:
    lines = (HERE / "fixtures" / "subagent.jsonl").read_text().replace("[Message] timestamp=", "[Note] at=")
    (tmp_path / "t.jsonl").write_text(lines)
    [[told]] = sent_into(tmp_path / "t.jsonl")
    assert (told["name"], told["session"]) == ("Antigravity", False) and "a.txt holds: one" in told["text"]
