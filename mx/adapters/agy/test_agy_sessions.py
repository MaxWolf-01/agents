"""agy's sessions as the interface gives them: which run and what each is doing, which are recorded, and the command
that resumes one. Each check runs what agy runs, the commands of `mx/hooks.json` and the status line, under a process
that agy's name was given, on payloads in the shape agy 1.6.2 writes them. Run: make test, or pytest on this file."""

import json
import os
import signal
import sqlite3
import subprocess
from collections.abc import Callable, Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

import base_harness
import front_end
import looks
import retro_collect

HERE = Path(__file__).resolve().parent
MX = HERE.parents[1]
STATUS_LINE = MX.parent / "agy" / "statusline.sh"
FIRST, SECOND = "0ca5144a-6f3f-4da8-9e83-3f1b8315f066", "0fd436d6-d7ee-4a64-859a-902f4293631d"
# Runs each command line it is given, as agy runs a hook, and says when it is over.
RUNS_HOOKS = 'exec -a agy bash -c \'while IFS= read -r line; do sh -c "$line"; echo over; done\' agy "$@"'


class Agy:
    """A running agy, which hands its hooks and its status line what they are for."""

    def __init__(self, cwd: Path, *args: str, holds: tuple[int, ...] = ()):
        self.cwd, self.payload = cwd, cwd.parent / f"payload-{os.urandom(4).hex()}"
        self.process = subprocess.Popen(["bash", "-c", RUNS_HOOKS, "bash", *args], cwd=MX, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                        pass_fds=holds)

    def runs(self, command: str, given: dict) -> list[str]:
        """What it printed, line by line."""
        self.payload.write_text(json.dumps(given))
        self.process.stdin.write(f"{command} <{self.payload}\n")
        self.process.stdin.flush()
        printed = []
        while (said := self.process.stdout.readline()) != "over\n":
            assert self.process.poll() is None
            printed.append(said)
        return printed

    def hook(self, event: str, session: str = FIRST, conversation: str = "", **fields: object) -> None:
        [command] = [h["command"] for h in json.loads((MX / "hooks.json").read_text())["sessions"][event]]
        self.runs(command, {"hookEventName": event, "conversationId": conversation or session, "rootConversationId": session,
                            "cwd": str(self.cwd), "transcriptPath": "", "invocationNum": 0, **fields})

    def status(self, state: str, session: str = FIRST, **fields: object) -> list[str]:
        return self.runs(str(STATUS_LINE), {"conversation_id": session, "cwd": str(self.cwd), "agent_state": state, **fields})

    def killed(self) -> None:
        self.process.send_signal(signal.SIGKILL)
        self.process.communicate()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True, check=True).stdout.strip()
    monkeypatch.setenv("UV_CACHE_DIR", cache)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    for variable in ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
        monkeypatch.delenv(variable, raising=False)
    (tmp_path / "lamp").mkdir()
    return tmp_path


@pytest.fixture
def start(home: Path) -> Iterator[Callable[..., Agy]]:
    started: list[Agy] = []

    def one(*args: str, holds: tuple[int, ...] = ()) -> Agy:
        started.append(Agy(home / "lamp", *args, holds=holds))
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


def test_a_session_runs_from_its_first_prompt_until_its_process_ends(home: Path, start: Callable[..., Agy]) -> None:
    agy, other = start(), start()
    agy.status("idle", session="")
    assert states() == {}
    agy.hook("PreInvocation")
    other.hook("PreInvocation", SECOND)
    assert {(s.id, s.home, s.pid, s.resume) for s in base_harness.live_sessions()} == {
        (FIRST, home / "state" / "mx", agy.process.pid, f"agy --conversation {FIRST}"),
        (SECOND, home / "state" / "mx", other.process.pid, f"agy --conversation {SECOND}")}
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


def test_the_status_line_draws_the_session_and_reports_its_context_with_it(start: Callable[..., Agy]) -> None:
    agy = start()
    agy.hook("PreInvocation")
    who, use = agy.status("idle", context_window={"used_percentage": 40, "total_input_tokens": 9000})
    assert (FIRST in who, "ctx" in use) == (True, True)
    [live] = base_harness.live_sessions()
    assert (live.id, live.status["harness"], live.status["context"]) == (FIRST, "agy", {"used": 40, "tokens": 9000})


def test_a_session_left_by_a_clear_no_longer_runs(start: Callable[..., Agy]) -> None:
    agy = start()
    agy.hook("PreInvocation")
    agy.status("idle", SECOND)
    assert states() == {SECOND: "idle"}


def test_a_session_left_by_a_clear_stays_left_when_a_command_it_started_ends(home: Path, start: Callable[..., Agy]) -> None:
    """agy gives the left conversation a turn then, whose hooks run as any turn's; the process has the new one's lock open."""
    presence = home / ".gemini" / "antigravity-cli" / "presence"
    presence.mkdir(parents=True)
    with (presence / f"{SECOND}.lock").open("w") as lock:
        agy = start(holds=(lock.fileno(),))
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


def test_the_registry_holds_no_file_of_a_process_that_ended_once_another_starts(start: Callable[..., Agy]) -> None:
    gone, agy = start(), start()
    gone.hook("PreInvocation")
    gone.killed()
    agy.hook("PreInvocation", SECOND)
    [registry] = [r for r in base_harness.registries() if r.is_dir()]
    assert [path.name for path in registry.iterdir()] == [f"{agy.process.pid}.json"]


def test_a_pid_another_process_was_given_since_is_no_session(start: Callable[..., Agy]) -> None:
    agy = start()
    agy.hook("PreInvocation")
    [registry] = [r for r in base_harness.registries() if r.is_dir()]
    (registry / f"{agy.process.pid}.json").rename(registry / f"{os.getpid()}.json")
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


@pytest.mark.parametrize("args, read", [((), True), (("-p", "hi"), False)], ids=["interactive", "one prompt"])
def test_a_retro_reads_a_session_someone_sat_at_while_it_runs_and_after_it_ended(home: Path, start: Callable[..., Agy], args: tuple, read: bool) -> None:
    transcript = conversation(home, FIRST, "Mend the lamp")
    agy = start(*args)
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
    agy.runs(str(STATUS_LINE), {"conversation_id": FIRST, "cwd": str(home / "bank"), "agent_state": "idle"})
    assert {e["cwd"] for e in base_harness.read_transcript(transcript)} == {str(home / "lamp")}


def test_a_payload_no_agy_hands_over_starts_no_session(home: Path) -> None:
    payload = {"conversation_id": FIRST, "cwd": str(home / "lamp"), "agent_state": "working"}
    subprocess.run([HERE / "agy_registry.py"], input=json.dumps(payload), text=True, check=True)
    assert states() == {}


def test_a_session_is_listed_beside_a_claude_code_one_and_takes_no_message(home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch) -> None:
    """Its tmux pane is read off its process, which agy's registry leaves out."""
    registry = home / ".claude" / "sessions"
    registry.mkdir(parents=True)
    (registry / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": SECOND, "name": "agents-46", "status": "idle", "cwd": "/srv/ledger"}))
    monkeypatch.setenv("TMUX_PANE", "%21")
    agy = start()
    agy.hook("PreInvocation")
    sessions = HERE.parent / "sessions"
    claude, other = json.loads(subprocess.run([sessions, "list"], capture_output=True, text=True, check=True).stdout)
    assert (claude["harness"], claude["id"], claude["pane"]) == ("claude", SECOND, None)
    assert other == {"harness": "agy", "id": FIRST, "name": "", "state": "busy", "cwd": str(home / "lamp"), "pid": agy.process.pid, "pane": "%21", "background": False, "status": None}
    told = subprocess.run([sessions, "tell", "--pid", str(agy.process.pid), "--sender", "hypervisor"], input="hi", capture_output=True, text=True)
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


def test_a_running_session_says_where_it_runs_and_whether_someone_sits_at_it(home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TMUX_PANE", "%7")
    sat_at, printed = start(), start("-p", "hi")
    sat_at.hook("PreInvocation")
    printed.hook("PreInvocation", SECOND)
    found = {s.id: s for s in map(base_harness.placed, base_harness.live_sessions())}
    assert {i: (s.pane, s.cwd, s.interactive) for i, s in found.items()} == {
        FIRST: ("%7", home / "lamp", True), SECOND: ("%7", home / "lamp", False)}


def test_a_run_of_one_prompt_on_a_session_someone_sat_at_is_not_one_to_type_into(start: Callable[..., Agy]) -> None:
    sat_at = start()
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


def test_a_session_an_earlier_mx_registered_is_listed_and_registered_again(start: Callable[..., Agy]) -> None:
    """One that runs on while mx is updated: its entry then held neither when its state changed nor who sits at it."""
    agy = start()
    agy.hook("PreInvocation")
    [entry] = [e for r in base_harness.registries() for e in r.glob("*.json")]
    entry.write_text(json.dumps({k: v for k, v in json.loads(entry.read_text()).items() if k in ("session", "began", "state", "updated")}))
    [live] = base_harness.live_sessions()
    assert (live.id, live.state, live.changed, live.interactive) == (FIRST, "busy", None, True)
    agy.status("working")
    assert base_harness.live_sessions()[0].changed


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
    assert {(str(registry), "*.json"), (str(registry / f"{running.process.pid}.json"), None), (str(transcript), None),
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
    assert front_end.own_home("gemini-4-neon") == place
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
    for undone in (lambda: agy.bring(transcript, place), lambda: agy.forked(SECOND, FIRST, place, {}), lambda: agy.drop_ended(place, lambda pid, began: False)):
        with pytest.raises(NotImplementedError):
            undone()


def test_the_running_sessions_are_listed_for_a_program_with_the_command_that_restores_each(home: Path, start: Callable[..., Agy], monkeypatch: pytest.MonkeyPatch) -> None:
    agy = start()
    agy.hook("PreInvocation")
    listed = lambda *args: json.loads(subprocess.run([MX / "adapters" / "live-sessions", *args], capture_output=True, text=True, check=True).stdout)
    [session] = listed()
    assert {k: session[k] for k in ("id", "pid", "state", "restore")} == {
        "id": FIRST, "pid": agy.process.pid, "state": "busy", "restore": f"cd {home / 'lamp'} && agy --conversation {FIRST}"}
    assert listed("--here") == []
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", SECOND)
    assert listed("--here") == [{"id": SECOND}]
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", FIRST)
    assert listed("--here") == [session]
