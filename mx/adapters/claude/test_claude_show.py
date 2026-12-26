"""What a front end is told of Claude Code's sessions: what a transcript says as it grows, the command lines, and what a
read looked at. Run: make test, or pytest on this file. The transcript lines are in the shape Claude Code 2.1.353 writes
them."""

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

import base_harness
import front_end
import looks

ONE, TWO = "3ee16d82-d5b5-4b53-8601-7cc46fc4966f", "a1f3c9e2-4b7d-4e21-9c35-7d2e8f1b6a04"


@pytest.fixture
def account(own_home: Path) -> Path:
    (own_home / ".claude").mkdir()
    return own_home / ".claude"


def at(minute: int) -> str:
    return f"2026-12-22T10:{minute:02d}:00Z"


def epoch(minute: int) -> float:
    return datetime(2026, 12, 22, 10, minute, tzinfo=UTC).timestamp()


def wrote(home: Path, session: str, *lines: dict | str, project: str = "p") -> Path:
    path = home / "projects" / project / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.writelines((line if isinstance(line, str) else json.dumps(line, separators=(",", ":"))) + "\n" for line in lines)
    return path


def said(minute: int, text: object, **more: object) -> dict:
    return {"type": "user", "timestamp": at(minute), "message": {"content": text}, "origin": {"kind": "human"}} | more


def request(**params: object) -> dict:
    return {"type": "api-request", "params": params}


def turn_over(minute: int, **more: object) -> dict:
    return {"type": "system", "subtype": "turn_duration", "timestamp": at(minute)} | more


def read(path: Path) -> front_end.SessionState:
    found = front_end.of(path).reading(path)
    assert found is not None
    return found


def test_a_session_is_titled_by_its_user_over_the_title_made_up_for_it(account: Path) -> None:
    path = wrote(account, ONE, {"type": "ai-title", "aiTitle": "A lamp"})
    assert read(path).title == "A lamp"
    wrote(account, ONE, {"type": "custom-title", "customTitle": "Mend the lamp"}, {"type": "ai-title", "aiTitle": "Lamps"}, '{"type":"ai-title" cut')
    assert read(path).title == "Mend the lamp"


def test_a_line_caught_half_written_is_read_once_it_is_whole(account: Path) -> None:
    path = wrote(account, ONE, {"type": "custom-title", "customTitle": "A"})
    claude, line = front_end.of(path), json.dumps({"type": "custom-title", "customTitle": "B"}, separators=(",", ":")) + "\n"
    held = front_end.Indexed()
    for part, title in ((line[:20], "A"), (line[20:], "B")):
        with path.open("a") as f:
            f.write(part)
        held = claude.indexed(path, path.stat(), held)
        assert (read(path).title, held.title) == (title, title)


@pytest.mark.parametrize("line, counts", [
    (said(5, "go on"), True),
    (said(5, [{"type": "text", "text": "go on"}]), True),
    ({"type": "user", "timestamp": at(5), "message": {"content": "go on"}}, True),
    (said(5, "go on", origin={"kind": "task-notification"}), False),
    (said(5, "go on", isMeta=True), False),
    (said(5, [{"type": "tool_result", "content": "x"}]), False),
    (said(5, 7), False),
    ({"type": "user", "timestamp": at(5), "message": {"content": "<command-name>/reload-plugins</command-name>"}}, False),
    ({"type": "user", "origin": {"kind": "human"}, "message": {"content": "undated"}}, False),
    ('{"type":"user" cut', False),
    (said(5, "what was said so far", isCompactSummary=True), False),
    ({"type": "user", "timestamp": at(5), "message": {"content": "<task-notification>x</task-notification>"}}, False),
    ({"type": "user", "timestamp": at(5), "message": {"content": "<local-command-stdout>x</local-command-stdout>"}}, False),
], ids=["typed", "in blocks", "by an older Claude Code", "a notification", "a hook's", "a tool's result", "no text", "a reload", "undated", "cut",
        "a compaction's summary", "an older Claude Code's notification", "an older one's command output"])
def test_a_session_was_prompted_when_its_user_last_wrote(account: Path, line: dict | str, counts: bool) -> None:
    path = wrote(account, ONE, said(1, "start"), line)
    assert read(path).prompted == epoch(5 if counts else 1)


def test_a_turn_has_ended_until_the_next_one_calls_the_model(account: Path) -> None:
    path = wrote(account, ONE, request(model="x"))
    assert read(path).ended is None
    wrote(account, ONE, turn_over(3), turn_over(4, isSidechain=True))
    assert read(path).ended == epoch(3)
    wrote(account, ONE, said(5, "a local command"), '{"subtype":"turn_duration" cut', '{"subtype":"turn_duration","toolUseResult":1}')
    assert read(path).ended == epoch(3)
    wrote(account, ONE, request(model="x"))
    assert read(path).ended is None


def test_what_runs_in_the_background_is_what_no_notice_named_the_end_of(account: Path) -> None:
    call = {"type": "assistant", "timestamp": at(1), "message": {"content": ["text", {"type": "tool_use", "id": "toolu_0", "name": "Bash", "input": {"command": "ls"}}, {
        "type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {"command": "make test", "description": "the suite", "run_in_background": True}}]}}
    launched = {"type": "user", "timestamp": at(2), "toolUseResult": {"status": "async_launched", "agentId": "a1", "description": "survey"}}
    quoted = {"type": "user", "timestamp": at(2), "toolUseResult": {"stdout": '"resumedAgentId"', "resumedAgentId": ""}}
    path = wrote(account, ONE, call, launched, quoted, '{"run_in_background":true,"run_in_background":true cut', '{"resumedAgentId" cut',
                 {"type": "assistant", "input": {"resumedAgentId": "a2"}}, call | {"type": "user"})
    assert {k: (r["what"], r["command"], r["at"]) for k, r in read(path).background.items()} == {
        "toolu_1": ("the suite", "make test", epoch(1)), "a1": ("survey", "agent", epoch(2))}
    notice = "<task-notification><{0}>{1}</{0}></task-notification>"
    wrote(account, ONE, {"type": "attachment", "attachment": {"prompt": notice.format("tool-use-id", "toolu_1")}},
          said(3, notice.format("tool-use-id", "x") + notice.format("task-id", "a1")), "{<tool-use-id> cut",
          {"type": "user", "toolUseResult": "<tool-use-id>"})
    assert (read(path).background, read(path).notified) == ({}, {"toolu_1", "x", "a1"})
    wrote(account, ONE, {"type": "user", "timestamp": at(4), "toolUseResult": {"resumedAgentId": "a1"}})
    assert read(path).background["a1"]["what"] == "survey"
    assert read(wrote(account, TWO, *path.read_text().splitlines())).background == read(path).background


def test_a_transcript_names_the_session_before_it_its_handoffs_and_the_commands_refused(account: Path) -> None:
    path = wrote(account, ONE, '{"type":"derived-from" cut', '{"type":"derived-from"}', {"type": "derived-from", "sessions": [{"id": "z", "via": "fork"}, {"id": TWO, "via": "clear"}]},
                 {"type": "assistant", "input": {"file_path": "/srv/agent/handoffs/a.md"}},
                 {"type": "system", "content": "Unknown command: /wrp. Did you mean /wrap?", "timestamp": at(2)}, '{"content":"Unknown command: / cut',
                 {"type": "user", "content": "Unknown command: /quoted"}, {"type": "system", "content": "Unknown command: /wip", "timestamp": "soon"})
    found = read(path)
    assert (found.cleared_from, found.handoffs) == (TWO, ("/srv/agent/handoffs/a.md",))
    assert [(r["command"], r["at"]) for r in found.refused] == [("/wrp", epoch(2)), ("/wip", None)]


def test_a_transcript_written_anew_is_read_anew_and_one_gone_is_none(account: Path) -> None:
    path = wrote(account, ONE, {"type": "custom-title", "customTitle": "A long title, so that what replaces it is shorter"})
    assert read(path).title.startswith("A long")
    path.write_text('{"type":"ai-title","aiTitle":"B"}\n')
    assert read(path).title == "B"
    path.unlink()
    assert front_end.of(path).reading(path) is None


def test_an_index_reads_a_transcript_on_from_where_it_stopped(account: Path) -> None:
    path = wrote(account, ONE, {"type": "summary"}, '{"cwd" cut', {"type": "user", "cwd": "/srv/ledger", "entrypoint": "cli"}, {"type": "ai-title", "aiTitle": "A"})
    claude = front_end.of(path)
    first = claude.indexed(path, path.stat(), front_end.Indexed())
    assert (first.title, first.cwd, first.person, first.beside) == ("A", "/srv/ledger", True, claude.beside(path))
    wrote(account, ONE, {"type": "custom-title", "customTitle": "B"})
    assert claude.indexed(path, path.stat(), first).title == "B"
    path.write_text('{"type":"user","cwd":"/srv","entrypoint":"sdk-cli"}\n')
    worker = claude.indexed(path, path.stat(), first)
    assert (worker.title, worker.cwd, worker.person) == ("", "/srv", False)
    wrote(account, ONE, {"type": "custom-title", "customTitle": "C"})
    again = claude.indexed(path, path.stat(), worker)
    assert (again.size, again.title) == (path.stat().st_size, "")
    st = path.stat()
    path.unlink()
    assert claude.indexed(path, st, first._replace(read=0)) == first._replace(read=0)


def test_a_transcript_says_where_and_on_what_its_session_ran(account: Path) -> None:
    path = wrote(account, ONE, '{"cwd" cut', {"cwd": ""}, said(1, "go", cwd="/srv/ledger", entrypoint="cli", gitBranch="main", permissionMode="plan"),
                 request(model="claude-opus-5-6"), request(model="sonnet", betas=["context-1m-2025"]),
                 {"type": "assistant", "message": {"model": "claude-opus-5-6"}, "effort": "high"}, {"type": "assistant", "message": {"model": "<synthetic>"}},
                 {"type": "assistant", "message": {"model": "other"}, "isSidechain": True}, '["model"]', '{"model" cut', '{"gitBranch" cut')
    claude = front_end.of(path)
    assert claude.started_in(path) == ("/srv/ledger", True)
    assert claude.branch_of(path) == "main"
    assert claude.ran_with(path) == {"model": "claude-opus-5-6", "effort": "high", "mode": "plan"}
    wrote(account, TWO, request(model="opus", betas=["context-1m-2025"]), {"type": "assistant", "message": {"model": "opus"}, "effort": "none"},
          said(2, "go", permissionMode="default"))
    other = account / "projects" / "p" / f"{TWO}.jsonl"
    assert claude.ran_with(other) == {"model": "opus[1m]"}
    assert (claude.started_in(other), claude.branch_of(other), claude.started_in(other.with_name("gone.jsonl"))) == (("", False), "", ("", False))
    assert claude.turns_ended(b"".join(json.dumps(line, separators=(",", ":")).encode() + b"\n" for line in (turn_over(1), turn_over(2, isSidechain=True), turn_over(3)))) == 2


def test_a_homes_transcripts_are_the_same_until_one_comes_or_goes(account: Path) -> None:
    path, elsewhere = wrote(account, ONE, "{}"), wrote(account, ONE, "{}", project="q")
    claude = front_end.at(account)
    held = claude.transcripts(account)
    assert {s: sorted(paths) for s, paths in held.items()} == {ONE: [path, elsewhere]}
    wrote(account, ONE, "{}")
    assert claude.transcripts(account) is held
    os.utime(path.parent, ns=(1, 1))
    other = wrote(account, TWO, "{}")
    assert claude.transcripts(account)[TWO] == [other]
    assert claude.transcripts(account.with_name(".claude-none")) == {}


def test_a_session_is_picked_up_where_it_ran_on_its_account(account: Path) -> None:
    work, there = account.with_name(".claude-work"), account.parent / "a ledger"
    there.mkdir()
    wrote(work, ONE, {"cwd": str(there)})
    wrote(account, TWO, {"cwd": "/gone"})
    older = wrote(work, ONE, {"cwd": str(account)}, project="a")
    os.utime(older, (1, 1))
    assert front_end.resume_line(ONE) == f"cd '{there}' && CLAUDE_CONFIG_DIR={work} claude --resume {ONE}"
    os.utime(older, (epoch(59) * 2, epoch(59) * 2))
    assert front_end.resume_line(ONE, [older.with_name("gone.jsonl"), *front_end.written(ONE)]) == f"cd {account} && CLAUDE_CONFIG_DIR={work} claude --resume {ONE}"
    assert front_end.resume_line(TWO) == f"claude --resume {TWO}"
    assert front_end.resume_line("never-ran") == "claude --resume never-ran"
    assert front_end.resume_line(ONE, []) == f"claude --resume {ONE}"
    assert front_end.restore_line(ONE, work, "") == f"CLAUDE_CONFIG_DIR={work} claude --resume {ONE}"
    assert front_end.restore_line(ONE, account, str(there)) == f"cd '{there}' && env -u CLAUDE_CONFIG_DIR claude --resume {ONE}"


@pytest.mark.starts_process
def test_a_session_released_since_it_was_listed_is_not_restored(account: Path) -> None:
    path = wrote(account, ONE, "{}")
    (account / "sessions").mkdir()
    (account / "sessions" / f"{os.getpid()}.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": ONE}))
    command = [Path(front_end.__file__).parent / "live-sessions", "--released", ".gone.json"]
    [session] = json.loads(subprocess.run(command, capture_output=True, text=True, check=True).stdout)
    restored = lambda: subprocess.run(["sh", "-c", f"env() {{ echo restored; }}; {session['restore']}"], capture_output=True, text=True, check=False).stdout
    assert restored() == "restored\n"
    path.with_name(f"{ONE}.gone.json").touch()
    assert restored() == ""


def test_a_session_is_started_and_forked_under_an_id_given_to_it(account: Path) -> None:
    claude, picked = front_end.running("opus"), {"model": "opus", "effort": "", "mode": "plan"}
    assert claude.started(ONE, account, picked, "hi") == f"env -u CLAUDE_CONFIG_DIR claude --session-id {ONE} --model opus --permission-mode plan"
    assert claude.forked(TWO, ONE, account, {}) == f"env -u CLAUDE_CONFIG_DIR claude --session-id {TWO} --resume {ONE} --fork-session"
    assert (front_end.own_home("opus"), front_end.home_variables()) == (account, ["CLAUDE_CONFIG_DIR"])


def test_a_copied_registry_is_read_whether_or_not_its_processes_run_here(tmp_path: Path, account: Path) -> None:
    (copied := tmp_path / "copy" / ".claude-work" / "sessions").mkdir(parents=True)
    (copied / "7.json").write_text(json.dumps({"sessionId": ONE, "pid": 7, "procStart": "70", "status": "waiting", "waitingFor": "input needed"}))
    [home] = front_end.homes_in(tmp_path / "copy")
    (copied / "8.json").write_text(json.dumps({"sessionId": TWO, "pid": 8, "procStart": "80"}))
    (copied / "6.json").write_text(json.dumps({"sessionId": "taken", "pid": 6, "procStart": "60"}))
    (copied / "9.json").write_text('{"pid":')
    assert [(s.id, s.state, s.waiting_for) for s in front_end.registered(home)] == [("taken", "starting", ""), (ONE, "waiting", "input needed"), (TWO, "starting", "")]
    front_end.drop_ended(tmp_path / "copy", lambda pid, began: (pid, began) in ((7, "70"), (6, "61")))
    assert [p.name for p in copied.iterdir()] == ["7.json"]


def test_an_account_has_run_sessions_once_it_keeps_a_project(account: Path) -> None:
    claude = front_end.at(account)
    assert not claude.has_run(account)
    wrote(account, ONE, "{}")
    assert claude.has_run(account)


def test_a_transcript_brought_to_another_account_keeps_what_is_beside_it(account: Path) -> None:
    path, work = wrote(account, ONE, "{}"), account.with_name(".claude-work")
    alone = wrote(account, TWO, "{}")
    (path.with_suffix("") / "subagents").mkdir(parents=True)
    claude = front_end.of(path)
    local = claude.bring(path, work)
    claude.bring(alone, work)
    assert (local.read_text(), (local.with_suffix("") / "subagents").is_dir(), claude.home_of(local)) == ("{}\n", True, work)
    assert sorted(front_end.written(ONE)) == sorted([path, local])
    assert {claude.label(h) for h in front_end.homes_in(account.parent)} == {"claude", "work"}


def reply(minute: int, id: str, output: int, **more: object) -> dict:
    usage = {"input_tokens": 3, "cache_read_input_tokens": 700, "cache_creation_input_tokens": 50, "output_tokens": output,
             "cache_creation": {"ephemeral_1h_input_tokens": 40, "ephemeral_5m_input_tokens": 10}, "speed": "standard"}
    return {"type": "assistant", "timestamp": at(minute), "message": {"id": id, "model": "claude-opus-5-6", "usage": usage | more}}


def test_a_sessions_replies_are_its_own_and_its_subagents_each_once_with_the_tokens_of_its_last_line(account: Path) -> None:
    path = wrote(account, ONE, said(1, "go"), reply(2, "m1", 1), reply(2, "m1", 90),
                 {"type": "assistant", "timestamp": at(3), "message": {"id": "m2", "model": "<synthetic>", "usage": {"input_tokens": 0, "output_tokens": 0}}})
    beside = path.with_suffix("") / "subagents" / "of-a-run" / "agent-1.jsonl"
    beside.parent.mkdir(parents=True)
    beside.write_text("".join(json.dumps(line, separators=(",", ":")) + "\n" for line in (
        reply(2, "m1", 90), reply(4, "m3", 7, cache_creation=None, speed="fast"))))
    assert front_end.of(path).replies(path) == [
        base_harness.Reply("m1", epoch(2), "claude-opus-5-6", input=3, cache_read=700, write_5m=10, write_1h=40, output=90),
        base_harness.Reply("m3", epoch(4), "claude-opus-5-6", input=3, cache_read=700, write_5m=50, write_1h=0, output=7, fast=True)]


def test_the_plugin_each_account_and_session_has_is_read(account: Path) -> None:
    claude = front_end.at(account)
    assert (claude.plugin_installed(account), claude.plugin_loaded(account, ONE)) == (None, None)
    (account / "plugins").mkdir()
    (account / "plugins/installed_plugins.json").write_text(json.dumps({"plugins": {"mx@MaxWolf-01": [{"version": "1.0.10"}]}}))
    (account / "plugins/data/mx-MaxWolf-01/sessions").mkdir(parents=True)
    (account / f"plugins/data/mx-MaxWolf-01/sessions/{ONE}").write_text("1.0.9\n")
    assert (claude.plugin_installed(account), claude.plugin_loaded(account, ONE)) == ("1.0.10", "1.0.9")


def test_whoever_listens_hears_where_a_change_to_the_sessions_would_show(account: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = wrote(account, ONE, {"cwd": "/srv"})
    (account / "sessions").mkdir()
    (account / "sessions" / "7.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": ONE}))
    heard: set[tuple[str, str | None]] = set()
    monkeypatch.setattr(looks, "heard", lambda p, names: heard.add((str(p), names)))
    [session] = base_harness.live_sessions()
    read(path)
    front_end.at(account).transcripts(account)
    looks.stamp(path.parent)
    assert session.state == "starting"
    assert {(str(account.parent), ".claude*/sessions"), (str(account / "sessions"), "*.json"), (str(account / "sessions" / "7.json"), None),
            (str(path), None), (str(path.parent), "*.jsonl"), (str(path.parent), "*"), (str(account / "projects"), "*/")} <= heard
