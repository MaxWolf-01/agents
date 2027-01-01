"""What the form that starts a session offers, and which base harness a start goes to."""

import json
import subprocess
from pathlib import Path

import pytest

from fakes import InProcess, page
from hub.session import transfer

TO_HIGH = ["low", "medium", "high"]


@pytest.fixture
def launched(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """Each start that got as far as tmux, which takes it: its base harness, its command, and the prompt to type once it is idle."""
    starts = []

    def launch(session: str, project: Path, adapter, command: str, prompt: str, ask: str, prompted: bool) -> tuple[int, dict]:
        starts.append((adapter.name, command, "" if prompted else prompt))
        return 200, {"unit": session, "pane": "%1"}
    monkeypatch.setattr(w.hub.starts, "launch", launch)
    monkeypatch.setattr(w.hub.starts.front_end.start_place, "brought_up", lambda _: "")
    return starts


def test_the_form_offers_each_base_harness_with_what_it_takes(w: InProcess) -> None:
    claude, agy = json.loads(json.dumps(w.hub.starts.start_form()))["harnesses"]
    assert [(h["id"], h["name"], h["accounts"]) for h in (claude, agy)] == [
        ("claude", "Claude Code", True), ("agy", "Antigravity", False)]
    assert claude["models"] == [{"name": m, "efforts": [*TO_HIGH, "xhigh", "max"]} for m in ("fable", "opus", "sonnet", "haiku")]
    # as `agy models` of agy 1.6.2 lists them
    assert {m["name"]: m["efforts"] for m in agy["models"]} == {
        "gemini-4-neon": [*TO_HIGH, "xhigh"], "gemini-4-carbon": TO_HIGH, "claude-opus-5-5": TO_HIGH, "claude-sonnet-5-5": TO_HIGH}
    assert (agy["efforts"], agy["modes"]) == ([*TO_HIGH, "xhigh"], ["accept-edits", "auto", "plan"])


@pytest.mark.parametrize("picked, command", [
    ({"harness": "agy", "model": "claude-opus-5-5", "effort": "high"}, "agy --model claude-opus-5-5 --effort high --prompt-interactive go"),
    ({"harness": "agy", "model": "named-by-hand"}, "agy --model named-by-hand --prompt-interactive go"),
    ({"harness": "agy"}, "agy --prompt-interactive go"),
    ({"model": "gemini-4-neon"}, "agy --model gemini-4-neon --prompt-interactive go"),
    ({"harness": "claude", "model": "gemini-4-neon"}, "claude --model gemini-4-neon"),
    ({"model": "claude-opus-5-5", "effort": "max"}, "claude --model claude-opus-5-5 --effort max"),
])
def test_a_start_goes_to_the_base_harness_picked_else_to_the_one_its_model_runs_on(
        w: InProcess, launched: list[tuple], picked: dict, command: str) -> None:
    code, answer = w.hub.starts.start({"project": str(w.home), "prompt": "go", **picked})
    assert code == 200, answer
    [(harness, ran, typed)] = launched
    assert (harness, typed) == (("agy", "") if command.startswith("agy") else ("claude", "go"))
    assert ran.replace(f" --session-id {answer['unit']}", "").removeprefix("env -u CLAUDE_CONFIG_DIR ") == command


def test_a_start_says_what_kept_its_checkout_behind_whether_it_started_or_not(w: InProcess, launched: list[tuple], monkeypatch: pytest.MonkeyPatch) -> None:
    before = []
    monkeypatch.setattr(w.hub.starts.front_end.start_place, "brought_up", lambda project: before.append(list(launched)) or f"{project} is behind")
    said = f"{w.home} is behind"
    assert w.hub.starts.start({"project": str(w.home), "prompt": "go"})[1]["said"] == said
    assert before == [[]] and launched, "before its window opens"
    monkeypatch.setattr(w.hub.starts, "launch", lambda *_, **__: (409, {"error": "no tmux server runs"}))
    assert w.hub.starts.start({"project": str(w.home), "prompt": "go"})[1] == {"error": f"no tmux server runs; {said}", "said": said}


@pytest.mark.parametrize("listed, peers, first", [
    ([], ["laptop"], "HERE"),
    ([{"name": "xmg19"}, {"name": "laptop", "sessions": True}, {"name": "HERE", "sessions": True}], ["laptop"], "laptop"),
    ([{"name": "laptop", "sessions": True}, {"name": "HERE", "sessions": True}], [], "HERE"),  # this hub cannot reach it
])
def test_the_form_says_which_host_a_start_goes_to_where_none_is_picked(w: InProcess, monkeypatch: pytest.MonkeyPatch, listed: list[dict], peers: list[str], first: str) -> None:
    here = w.hub.sources.host
    monkeypatch.setattr(w.hub.starts, "machines", lambda: [one | {"name": one["name"].replace("HERE", here)} for one in listed])
    monkeypatch.setattr(w.hub.starts, "peers", peers)
    assert w.hub.starts.start_form()["starts_on"] == first.replace("HERE", here)


def test_a_start_is_remembered_with_its_base_harness_for_the_host_and_the_project(w: InProcess, launched: list[tuple]) -> None:
    w.hub.starts.start({"project": str(w.home), "harness": "agy", "model": "claude-opus-5-5", "effort": "low", "mode": "plan", "prompt": "go"})
    form = w.hub.starts.start_form()
    picked = {"harness": "agy", "account": str(w.home / ".local/state/mx"), "model": "claude-opus-5-5", "effort": "low", "mode": "plan"}
    assert form["last"] == picked
    assert [{**p["last"], "at": None} for p in form["projects"]] == [{**picked, "at": None}]


@pytest.mark.parametrize("model, harness", [("gemini-4-neon", "agy"), ("opus", "claude"), ("", "claude")])
def test_a_start_remembered_without_a_base_harness_ran_on_the_one_of_its_model(w: InProcess, model: str, harness: str) -> None:
    kept = {"account": "/a", "model": model, "effort": "", "mode": ""}
    page(w.hub.kept.state / "last-start.json", json.dumps(kept))
    page(w.hub.kept.state / "project-starts.json", json.dumps({str(w.home): {**kept, "at": 1}}))
    form = w.hub.starts.start_form()
    assert [form["last"]["harness"], form["projects"][0]["last"]["harness"]] == [harness] * 2


@pytest.mark.parametrize("picked, why", [
    ({"harness": "vi"}, "'vi' is no base harness the hub starts"),
    ({"harness": "agy", "model": "claude-opus-5-5", "effort": "xhigh"}, "'xhigh' is no effort Antigravity takes on claude-opus-5-5"),
    ({"harness": "agy", "effort": "max"}, "'max' is no effort Antigravity takes"),
    ({"harness": "agy", "mode": "dontAsk"}, "'dontAsk' is no mode Antigravity takes"),
    ({"harness": "agy", "model": "claude-opus-5-5", "prompt": ""}, "Antigravity makes a session at its first prompt, so a start on it takes one"),
])
def test_a_start_its_base_harness_does_not_take_is_refused(w: InProcess, launched: list[tuple], picked: dict, why: str) -> None:
    assert w.hub.starts.start({"project": str(w.home), "prompt": "go", **picked}) == (400, {"error": why})
    assert launched == []


def test_a_host_names_its_free_slots_only_while_its_workers_take_them(w: InProcess, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ROOM_DIR", str(tmp_path))
    monkeypatch.setattr(transfer.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(command, 0, "2 6\n"))
    assert w.hub.moves.targets()["slots"] == {"held": 2, "slots": 6}
    (tmp_path / "lock").touch()  # the machine keeps the list of heavy runs
    assert w.hub.moves.targets()["slots"] is None, "its workers ask for room instead, and none holds a slot"
