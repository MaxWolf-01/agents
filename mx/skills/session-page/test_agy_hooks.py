"""The session page's hooks, the checkpoint and the pickup under an Antigravity session: each is run as agy runs it, its
payload on stdin, over a transcript written line by line as agy writes one. The oracle is what a Claude Code session
gets from the same hooks, told in the answers agy reads. Run: pytest test_agy_hooks.py"""

import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest

import critic
import end_hook
import live_hook
import model_call
import session_page
import start_hook
import stop_hook
import write_hook
from session_checks import ACCOUNT_VARIABLE, logged

SESSION = "a97e55e5-0000-4000-8000-000000000000"
BEFORE = "bef0e000-0000-4000-8000-000000000000"
HANDOFF = Path(__file__).resolve().parents[1] / "handoff"
RECORD = "---\ndate: {day}\n---\n\n# The second bank is in\n\n## Questions\n\n- [Q1] **Keep the old bank?** It holds last year's entries.\n  - (a) Keep it.\n  - (b) Drop it.\n\n## Details\n\nBoth banks load.\n"

NOTES = "- both banks load, checked once\n\n## Questions\n\n- [Q1] whether the old bank stays; it holds last year's entries\n  - Kind: design\n  - (a) keep it\n  - (b) drop it\n"


class Agy:
    """An interactive agy session in a project with an agent repo, as its hooks meet it."""

    def __init__(self, home: Path, project: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch, session: str = SESSION):
        self.project, self.capsys, self.monkeypatch, self.session = project, capsys, monkeypatch, session
        self.transcript = home / ".gemini" / "antigravity-cli" / "brain" / session / ".system_generated" / "logs" / "transcript_full.jsonl"
        self.transcript.parent.mkdir(parents=True)
        self.transcript.touch()
        self.directory = home / ".local" / "state" / "mx" / "session-pages" / session
        self.at = int(datetime.now(UTC).timestamp()) - 60

    def wrote(self, kind: str, source: str = "MODEL", **fields: object) -> None:
        """agy added a line to the transcript, a second after the one before."""
        self.at += 1
        step = len(self.transcript.read_text().splitlines())
        line = {"step_index": step, "source": source, "type": kind, "status": "DONE",
                "created_at": datetime.fromtimestamp(self.at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), **fields}
        with self.transcript.open("a") as f:
            f.write(json.dumps(line) + "\n")

    def prompted(self, text: str) -> None:
        self.wrote("USER_INPUT", "USER_EXPLICIT", content=f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n</ADDITIONAL_METADATA>")

    def replied(self, text: str = "", *calls: dict) -> None:
        self.wrote("PLANNER_RESPONSE", content=text, input_tokens=2000, cache_read_tokens=9000, output_tokens=50,
                   **({"tool_calls": [{"name": c["name"], "args": c["args"]} for c in calls]} if calls else {}))

    def run(self, hook: Callable[[], None], event: str, **fields: object) -> dict:
        """What the hook answers on the event; empty where it prints nothing."""
        given = {"hookEventName": event, "conversationId": self.session, "rootConversationId": self.session, "cwd": str(self.project),
                 "transcriptPath": str(self.transcript), "lastUserInput": "the prompt", "invocationNum": 0, **fields}
        self.monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(given)))
        self.capsys.readouterr()
        hook()
        return json.loads(self.capsys.readouterr().out or "{}")

    def turn_ended(self) -> dict:
        return self.run(stop_hook.main, "PostInvocation")

    def write(self, path: Path, text: str) -> dict:
        """The agent wrote a file with its own tool; what comes back with the call's result."""
        call = {"id": "call_1", "name": "write_file", "args": {"Path": str(path), "Content": text, "Overwrite": True}}
        self.replied("", call)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        said = self.run(write_hook.main, "PostToolUse", toolCall=call, result="Created file.", error="")
        self.wrote("GENERIC", content="Created At: 2026-12-18T09:59:09+01:00\nCreated file.")
        return said


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry: Path, attended: Path) -> Path:
    """A home directory of the check's own, in the environment agy gives a hook and a command. uv keeps the machine's
    cache and Pythons, so a script started under it fetches nothing."""
    for variable, what in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python")):
        monkeypatch.setenv(variable, subprocess.run(["uv", what, "dir"], capture_output=True, text=True, check=True).stdout.strip())
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)  # no signing key under this HOME
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("ANTIGRAVITY_CONVERSATION_ID", SESSION)
    monkeypatch.setattr(stop_hook, "open_in_browser", lambda target: f"would open {target}")
    monkeypatch.setenv("CONTAINER_HUB_SOCKET", str(tmp_path / "no-hub.sock"))
    return tmp_path


@pytest.fixture
def agy(home: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> Agy:
    project = home / "lamp"
    (project / "agent" / "tickets").mkdir(parents=True)
    return Agy(home, project, capsys, monkeypatch)


def told(answer: dict, kind: str = "systemMessage", field: str = "systemMessage") -> str:
    """What the answer's one step says."""
    [step] = answer["injectSteps"]
    return step[kind][field]


def test_a_session_starts_with_the_session_pages_rules_and_hears_them_again_after_a_compaction(agy: Agy) -> None:
    agy.prompted("go")
    assert told(agy.run(start_hook.main, "SessionStart")) == start_hook.RULES.read_text()
    agy.wrote("CHECKPOINT", "SYSTEM", content="# Resuming from a compaction")
    assert told(agy.run(start_hook.main, "PreInvocation")) == start_hook.RULES.read_text()


def test_a_turn_that_ends_on_a_reply_is_on_the_page_with_its_message_steps_and_tokens(
    agy: Agy, attended: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ACCOUNT_VARIABLE, "other")
    agy.prompted("load the second bank")
    agy.replied("", {"name": "run_command", "args": {"CommandLine": "make load", "toolSummary": "Load the bank"}})
    agy.wrote("GENERIC", content="Created At: 2026-12-18T09:59:09+01:00\nCompleted At: 2026-12-18T09:59:10+01:00\n2 banks")
    agy.replied("Both banks load.")
    assert agy.turn_ended() == {}
    assert session_page.account_name(agy.directory) == "", "the account of the claude that started agy is not agy's"
    page = (agy.directory / "index.html").read_text()
    assert "load the second bank" in page and "Both banks load." in page
    assert "cached input: 18,000 tokens\nuncached input: 4,000 tokens" in page and "output: 100 tokens" in page
    assert all(text in (agy.directory / session_page.LOG).read_text() for text in ("Load the bank", "make load", "2 banks"))
    assert logged(attended, "opened")[-1]["opened"] == f"would open {agy.directory / 'index.html'}"


def test_a_turn_that_ends_links_the_sessions_tab_where_the_hub_answers(agy: Agy, attended: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stop_hook, "hub_unit", lambda session: f"http://hub/u/{session}")
    agy.prompted("load the second bank")
    agy.replied("Both banks load.")
    agy.turn_ended()
    assert logged(attended, "opened")[-1]["opened"] == "not opened: the hub shows it"


def test_a_record_with_an_error_comes_back_with_the_writes_result(agy: Agy) -> None:
    agy.prompted("load the second bank")
    said = agy.write(agy.directory / "turns" / "01.md", "no frontmatter\n")["overwriteResult"]
    assert said.startswith("Created file.\n\n") and str(agy.directory / "turns" / "01.md") in said
    assert agy.run(write_hook.main, "PostToolUse", result=None, error="disk full", toolCall={
        "id": "2", "name": "write_file", "args": {"Path": str(agy.directory / "turns" / "01.md"), "Content": ""}}) == {}, "a write that failed wrote nothing"


def test_a_turn_that_ends_with_a_record_that_does_not_parse_goes_on_with_the_reason(agy: Agy) -> None:
    agy.prompted("load the second bank")
    agy.write(agy.directory / "turns" / "01.md", "no frontmatter\n")
    agy.replied("Done.")
    said = agy.turn_ended()
    assert said["terminationBehavior"] == "force_continue"
    assert "01.md" in told(said)
    assert not (agy.directory / "index.html").exists()


def test_a_turn_that_wrote_a_record_shows_the_user_its_headline_the_page_and_what_waits(agy: Agy) -> None:
    (agy.directory).mkdir(parents=True)
    (agy.directory / session_page.AGENT_REPO).write_text(f"{agy.project / 'agent'}\n")
    agy.prompted("load the second bank")
    assert agy.write(agy.directory / "turns" / "01.md", RECORD.format(day=datetime.now().date())) == {}
    agy.replied(".")
    said = agy.turn_ended()
    assert "terminationBehavior" not in said, "the turn ends"
    assert told(said, "errorMessage", "userMessage").splitlines() == [
        "The second bank is in", f"session page · waiting on you · {(agy.directory / 'index.html').as_uri()}", "Q1 new · Keep the old bank?"]


def test_notes_become_the_turns_record_and_the_user_is_shown_it(agy: Agy, monkeypatch: pytest.MonkeyPatch) -> None:
    notes = agy.directory / "notes" / "01.md"
    agy.prompted("load the second bank")
    assert agy.write(notes, NOTES) == {}
    agy.replied(".")
    said = agy.turn_ended()
    assert said["terminationBehavior"] == "force_continue" and str(notes) in told(said) and "session-page narrate" in told(said)
    agy.wrote("SYSTEM_MESSAGE", "SYSTEM_SDK", content=f"The following system message was injected by a PostInvocation hook:\n{told(said)}")
    prompts: list[str] = []
    monkeypatch.setattr(model_call, "answer", lambda system, prompt, **call: prompts.append(prompt) or RECORD.partition("---\n\n")[2])
    monkeypatch.setattr(sys, "argv", ["session-page", "narrate"])
    monkeypatch.chdir(agy.project)
    with pytest.raises(SystemExit) as ended:
        session_page.main()
    assert ended.value.code == 0
    assert "<user>\nload the second bank\n</user>" in prompts[0] and prompts[0].endswith(f"{NOTES.strip()}\n</notes>")
    agy.replied(".")
    said = agy.turn_ended()
    assert "terminationBehavior" not in said and told(said, "errorMessage", "userMessage").startswith("The second bank is in\n")
    assert "both banks load, checked once" in (agy.directory / "index.html").read_text(), "the notes stay on the page"


def test_a_design_question_gets_the_critics_round_before_its_record(agy: Agy, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    notes = agy.directory / "notes" / "01.md"
    agy.prompted("load the second bank")
    agy.write(notes, NOTES)
    sites: list[str] = []
    monkeypatch.setattr(critic, "tossed", lambda session, tag: True)
    monkeypatch.setattr(model_call, "answer", lambda system, prompt, *, site, **call: sites.append(site) or (
        "- Merge the banks." if site == "critic" else RECORD.partition("---\n\n")[2]))
    monkeypatch.setattr(sys, "argv", ["session-page", "narrate"])
    monkeypatch.chdir(agy.project)
    with pytest.raises(SystemExit) as ended:
        session_page.main()
    assert ended.value.code == 3 and sorted(sites) == ["critic", "narrator"]
    assert "- Merge the banks." in notes.read_text() and critic.TO_WEIGH in capsys.readouterr().out
    agy.write(notes, notes.read_text().replace(critic.WEIGHED, f"{critic.WEIGHED} it stands, the banks differ in shape"))
    with pytest.raises(SystemExit) as ended:
        session_page.main()
    assert ended.value.code == 0 and sites.count("critic") == 1
    agy.replied(".")
    assert told(agy.turn_ended(), "errorMessage", "userMessage").startswith("The second bank is in\n")


def test_notes_nobody_narrated_send_a_turn_back_once(agy: Agy) -> None:
    agy.prompted("load the second bank")
    agy.write(agy.directory / "notes" / "01.md", NOTES)
    agy.replied(".")
    said = agy.turn_ended()
    assert said["terminationBehavior"] == "force_continue"
    agy.wrote("SYSTEM_MESSAGE", "SYSTEM_SDK", content=f"The following system message was injected by a PostInvocation hook:\n{told(said)}")
    agy.replied("The narrator is out of reach.")
    assert agy.turn_ended() == {}
    assert "The narrator is out of reach." in (agy.directory / "index.html").read_text()


def test_the_turn_under_way_shows_its_calls_until_it_ends(agy: Agy) -> None:
    agy.directory.mkdir(parents=True)
    live = lambda: json.loads((agy.directory / live_hook.LIVE).read_text().removeprefix(live_hook.PREFIX))
    agy.prompted("the prompt")
    agy.run(live_hook.main, "PreInvocation")
    call = {"id": "call_1", "name": "run_command", "args": {"CommandLine": "false", "toolSummary": "Fail"}}
    assert agy.run(live_hook.main, "PreToolUse", toolCall=call) == {}
    agy.run(live_hook.main, "PreInvocation", invocationNum=1)
    assert live()["prompt"] == "the prompt" and [(s["verb"], s["subject"], s["done"]) for s in live()["steps"]] == [("ran", "Fail", None)]
    agy.run(live_hook.main, "PostToolUse", toolCall=call, result="", error="exit 1")
    assert [(s["failed"], s["output"]) for s in live()["steps"]] == [(True, "exit 1")]
    agy.replied("It failed.")
    agy.turn_ended()
    assert live() is None


def test_the_records_are_committed_as_a_turn_ends(agy: Agy, monkeypatch: pytest.MonkeyPatch) -> None:
    agy.prompted("hm")
    agy.replied("Yes.")
    agy.turn_ended()
    agent = agy.project / "agent"
    subprocess.run(["git", "init", "-q", str(agent)], check=True)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@t")
    children, popen = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: children.append(popen(*a, **kw)) or children[-1])
    agy.run(end_hook.main, "Stop", terminationReason="NO_TOOL_CALL")
    children[-1].wait(60)  # the commit runs on in a child
    monkeypatch.undo()
    [chat] = (agy.directory / "turns").iterdir()
    committed = subprocess.run(["git", "-C", str(agent), "show", "--format=", "--name-only", "HEAD"], capture_output=True, text=True, check=True).stdout
    assert committed.split() == [f"sessions/{SESSION}/turns/{chat.name}"]


def test_a_context_past_its_mark_is_said_before_the_model_is_called(agy: Agy, home: Path) -> None:
    agy.prompted("go")
    agy.replied("", {"name": "run_command", "args": {}})
    given = {"hookEventName": "PreInvocation", "conversationId": SESSION, "rootConversationId": SESSION, "cwd": str(agy.project),
             "transcriptPath": str(agy.transcript), "lastUserInput": "go", "invocationNum": 1}
    done = subprocess.run([str(HANDOFF / "checkpoint.py"), "checkpoint"], input=json.dumps(given), capture_output=True, text=True, check=True,
                          env={**os.environ, "MX_CONTEXT_CHECKPOINTS": "10000"})
    assert "stands at 11k tokens" in told(json.loads(done.stdout))


def test_a_fresh_session_after_a_clear_is_handed_the_handoff_the_last_one_wrote(agy: Agy) -> None:
    """agy starts a new conversation on /clear, in the same process, and says nothing of the old one's end."""
    handoff = agy.project / "agent" / "handoffs" / "2026-12-18-bank.md"
    handoff.parent.mkdir()
    handoff.write_text(f"---\nsession: {SESSION}\npurpose: continuation\n---\n\nThe second bank is next.\n")
    answers = []
    for mode, event, session in (("started", "SessionStart", SESSION), ("ended", "Stop", SESSION), ("started", "SessionStart", BEFORE)):
        given = {"hookEventName": event, "conversationId": session, "rootConversationId": session, "cwd": str(agy.project), "transcriptPath": "/none"}
        answers.append(subprocess.run([str(HANDOFF / "checkpoint.py"), mode, "4242"], input=json.dumps(given), capture_output=True, text=True, check=True).stdout)
    assert answers[:2] == ["", ""]
    assert f"Continue from {handoff}" in told(json.loads(answers[2]))


def test_an_agy_session_and_the_session_it_continues_link_each_other(agy: Agy, home: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    """The handoff's page is drawn again from that session's own transcript, agy's or Claude Code's."""
    before = Agy(home, agy.project, capsys, monkeypatch, BEFORE)
    before.prompted("hm")
    before.replied("Yes.")
    before.turn_ended()
    assert "rendered again" in picked_up(agy, BEFORE)
    assert (agy.directory / session_page.PREVIOUS).read_text() == f"{BEFORE}\n"
    agy.prompted("go on")
    agy.replied("On it.")
    agy.turn_ended()
    assert (before.directory / "index.html").as_uri() in (agy.directory / "index.html").read_text()


def test_a_page_whose_agy_transcript_is_gone_is_linked_to_and_left_as_it_was(
    agy: Agy, home: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    before = Agy(home, agy.project, capsys, monkeypatch, BEFORE)
    before.prompted("hm")
    before.replied("Yes.")
    before.turn_ended()
    before.transcript.unlink()
    assert "no transcript" in picked_up(agy, BEFORE)
    assert (agy.directory / session_page.PREVIOUS).read_text() == f"{BEFORE}\n"


def picked_up(agy: Agy, before: str) -> str:
    """What `pickup.py` says of its work, run in `agy`'s session on a continuation `before` wrote."""
    agent = agy.project / "agent"
    (agent / "handoffs").mkdir()
    handoff = agent / "handoffs" / "bank.md"
    handoff.write_text(f"---\nsession: {before}\npurpose: continuation\n---\n\nGo on.\n")
    git = ["git", "-C", str(agent), "-c", "user.name=t", "-c", "user.email=t@t"]
    for command in (["init", "-q"], ["add", "handoffs"], ["commit", "-qm", "hand off"]):
        subprocess.run([*git, *command], check=True)
    identity = {f"GIT_{who}_{what}": "t" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
    done = subprocess.run([str(HANDOFF / "pickup.py"), str(handoff)], cwd=agy.project, capture_output=True, text=True, env={**os.environ, **identity})
    assert (done.returncode, done.stdout) == (0, "---\nsession: " + before + "\npurpose: continuation\n---\n\nGo on.\n"), done.stderr
    return done.stderr


def test_a_claude_session_finds_the_page_of_the_agy_session_it_continues(agy: Agy, registry: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    agy.prompted("hm")
    agy.replied("Yes.")
    agy.turn_ended()
    monkeypatch.delenv("ANTIGRAVITY_CONVERSATION_ID")
    monkeypatch.chdir(agy.project)
    own = session_page.make_session_directory(agy.project, BEFORE)
    assert own is not None and own.parents[1] == registry.parent
    assert session_page.located(own, SESSION) == agy.directory


def test_the_session_page_command_makes_an_agy_sessions_directory_under_mxs_state(
    agy: Agy, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(agy.project)
    monkeypatch.setattr(sys, "argv", ["session-page"])
    session_page.main()
    assert capsys.readouterr().out.splitlines()[0] == str(agy.directory)
    assert agy.directory.is_dir()


def test_the_session_page_command_names_the_session_alone_and_makes_nothing(
    agy: Agy, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["session-page", "--id"])
    session_page.main()
    assert capsys.readouterr().out == f"{SESSION}\n"
    assert not agy.directory.exists()


def test_a_page_made_in_an_agy_session_is_given_the_command_that_resumes_it(
    agy: Agy, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["session-page", "--resume"])
    session_page.main()
    assert f"agy --conversation {SESSION}" in capsys.readouterr().out
