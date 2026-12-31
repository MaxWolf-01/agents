"""The acts on what waits on the user: skip, later, done with a word, let go, a place in the matrix, and taking any of them
back, as POST /api/queue answers them. A session's pane is stood in for where the hub would paste into it; view.test types
into a real one."""

import json
import os
import queue
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import unfinished
from check import bin_module
from fakes import InProcess, load, page
from hub.hub_state import write_json
from hub.server import ROUTES
from hub.session.ownership import USER
from hub.units import disk_event
from hub.user_queue import actions
from hub.user_queue.ranking import signed, with_set_aside
from unfinished import Unfinished

command = bin_module("container-hub")

ASKER = "efefefef-0000-4000-8000-000000000009"
QUESTION, TODO, LANDLORD = f"{ASKER}/Q1", f"{ASKER}/A1", "life/followup:Reply to the landlord"
RECORD = """---
date: 2026-12-17
---

# Two layouts

## Questions

- [Q1] **Which layout does the picker take?** Both are drawn.
  - (a) A list
  - (b) A grid

## To do

- [A1] **{todo}**
"""
NOON = datetime(2026, 12, 17, 11, tzinfo=UTC).timestamp()
"""Noon of the user's."""
HOUR, DAY = 3600, 86400


@pytest.fixture(autouse=True)
def vienna(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The names of the times mean the user's own evening and morning."""
    monkeypatch.setenv("TZ", "Europe/Vienna")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture
def typed(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A session that asks a question and a to-do, and a reminder due tomorrow; what the hub types into the session."""
    w.clock.now = NOON
    asks(w)
    w.registered(ASKER, "idle")
    w.hub.queue.life.update(items=w.hub.queue.life_items("followup", [{"title": "Reply to the landlord", "due": NOON + DAY}]))
    said: list[str] = []
    monkeypatch.setattr(w.hub.panes, "pane_of", lambda key: ({"session": key}, "%1", ""))
    monkeypatch.setattr(w.hub.panes, "paste", lambda entry, pane, text: said.append(text) or "")
    return said


def asks(w: InProcess, todo: str = "Upload the raw logs") -> None:
    pages = w.home / ".claude/session-pages" / ASKER
    record = page(pages / "turns/01.md", RECORD.format(todo=todo))
    os.utime(record, (w.clock.now - 50,) * 2)
    w.opened(page(pages / "index.html"), ASKER)


def act(w: InProcess, key: str, name: str, **more) -> tuple[int, dict]:
    return w.hub.acts.act({"id": key, "act": name, **more})


def index(w: InProcess) -> dict:
    view = w.hub.units.hub_view()
    return {**view, "life": with_set_aside(w.hub.queue.life_answer(), view)}


def marks(w: InProcess) -> dict[str, dict]:
    """The marks as GET /api/hub hands them on, but for what each is kept with."""
    return {key: {k: v for k, v in mark.items() if k not in ("sig", "at")}
            for key, mark in w.hub.acts.marks_of(index(w)).items()}


def local(at: float) -> str:
    return f"{datetime.fromtimestamp(at):%d %H:%M}"


@pytest.mark.parametrize("key", [QUESTION, TODO, LANDLORD])
def test_a_question_a_to_do_and_a_thing_of_his_life_take_each_act_and_give_it_back(w: InProcess, typed: list[str], key: str) -> None:
    for name, more in (("skip", {}), ("later", {"until": "an hour"}), ("done", {"word": "by phone"}), ("let-go", {})):
        assert (act(w, key, name, **more)[0], marks(w)[key]["act"]) == (200, name)
        assert (act(w, key, "take-back")[0], marks(w)) == (200, {})


@pytest.mark.parametrize(("now", "expected"), [
    ("2026-12-17 12:00", {"an hour": "17 13:00", "tonight": "17 20:00", "tomorrow": "18 09:00", "three days": "20 09:00", "a week": "24 09:00"}),
    ("2026-12-17 21:30", {"an hour": "17 22:30", "tonight": None, "tomorrow": "18 09:00", "three days": "20 09:00", "a week": "24 09:00"}),
    ("2026-12-18 02:30", {"an hour": "18 03:30", "tonight": None, "tomorrow": "18 09:00", "three days": "20 09:00", "a week": "24 09:00"}),
    ("2027-03-27 12:00", {"an hour": "27 13:00", "tonight": "27 20:00", "tomorrow": "28 09:00", "three days": "30 09:00", "a week": "03 09:00"}),
], ids=["at noon", "in the evening", "up past midnight", "before the clocks change"])
def test_the_named_times_are_his_day(w: InProcess, now: str, expected: dict) -> None:
    times = actions.later_times(datetime.fromisoformat(now).timestamp())
    assert {name: at and local(at) for name, at in times.items()} == expected


def test_what_is_put_off_is_back_at_its_time(w: InProcess, typed: list[str]) -> None:
    act(w, TODO, "later", until="tomorrow")
    w.clock.now = datetime(2026, 12, 18, 8, 59).timestamp()
    assert marks(w) == {TODO: {"act": "later", "until": datetime(2026, 12, 18, 9).timestamp()}}
    w.clock.tick(60)
    assert marks(w) == {}


def test_what_is_put_off_is_back_once_it_changes(w: InProcess, typed: list[str]) -> None:
    act(w, TODO, "later", until="a week")
    act(w, LANDLORD, "later", until="tonight")
    asks(w, todo="Upload the raw logs, all of them")
    w.hub.queue.life.update(items=w.hub.queue.life_items("followup", [{"title": "Reply to the landlord", "due": NOON + 2 * DAY}]))
    assert marks(w) == {}


@pytest.mark.parametrize("until", [NOON + 5 * HOUR, "2026-12-17T17:00", "2026-12-17T16:00:00Z"], ids=["epoch", "his time", "a zone's"])
def test_any_time_can_be_given(w: InProcess, typed: list[str], until: float | str) -> None:
    act(w, TODO, "later", until=until)
    assert marks(w)[TODO]["until"] == NOON + 5 * HOUR


@pytest.mark.parametrize("until", [None, "soon", NOON - 1, float("nan"), 1e300, [1], "2026-12-17T11:00"])
def test_no_time_and_one_that_has_passed_put_nothing_off(w: InProcess, typed: list[str], until: object) -> None:
    assert (act(w, TODO, "later", until=until)[0], marks(w)) == (400, {})


def test_tonight_puts_nothing_off_once_it_has_begun(w: InProcess, typed: list[str]) -> None:
    w.clock.now = NOON + 9 * HOUR
    assert (act(w, TODO, "later", until="tonight"), marks(w)) == ((400, {"error": "tonight has begun; give a time"}), {})


def test_a_time_past_the_deadline_is_said_before_it_is_taken(w: InProcess, typed: list[str]) -> None:
    status, said = act(w, LANDLORD, "later", until="three days")
    assert (status, said["error"], said["past_deadline"], marks(w)) == (409, "Sun 20 Dec 09:00 is after its deadline, Fri 18 Dec 12:00", NOON + DAY, {})
    assert act(w, LANDLORD, "later", until="tonight")[0] == 200
    assert act(w, LANDLORD, "later", until="three days", past_deadline=True)[0] == 200
    w.clock.now = NOON + 4 * DAY  # overdue: there is no deadline left to miss
    assert act(w, LANDLORD, "later", until="tomorrow")[0] == 200


def test_done_reaches_the_session_that_asked_with_its_word_and_so_does_taking_it_back(w: InProcess, typed: list[str]) -> None:
    act(w, QUESTION, "done", word=" I changed the second number ")
    act(w, TODO, "done")
    act(w, TODO, "take-back")
    act(w, LANDLORD, "done", word="by phone")
    assert typed == ["Q1: done, I changed the second number", "A1: done", "A1: not done after all, I take that back"]
    assert marks(w) == {QUESTION: {"act": "done", "word": "I changed the second number"}, LANDLORD: {"act": "done", "word": "by phone"}}


def test_no_other_act_says_anything_to_the_session(w: InProcess, typed: list[str]) -> None:
    for name, more in (("skip", {}), ("later", {"until": "tonight"}), ("let-go", {}), ("place", {"place": [1, 0]}), ("take-back", {})):
        act(w, TODO, name, **more)
    assert typed == []


def test_done_that_did_not_reach_its_session_leaves_the_item_waiting(w: InProcess, typed: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w.hub.panes, "pane_of", lambda key: ({}, None, "the session is blocked in its terminal"))
    status, said = act(w, TODO, "done", word="sent")
    assert (status, said["error"], marks(w)) == (409, "its session was not told: the session is blocked in its terminal", {})


def test_done_twice_is_told_once(w: InProcess, typed: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    again: list[int] = []
    paste = w.hub.panes.paste
    monkeypatch.setattr(w.hub.panes, "paste", lambda *a: again.append(act(w, TODO, "done")[0]) or paste(*a))  # while it is typed
    act(w, TODO, "done")
    assert (again, act(w, TODO, "done")[0], typed) == ([409], 409, ["A1: done"])


def test_an_item_is_under_one_act_and_keeps_its_place(w: InProcess, typed: list[str]) -> None:
    act(w, TODO, "place", place=[0, 1])
    act(w, TODO, "skip")
    act(w, TODO, "later", until="tonight")
    assert marks(w)[TODO] == {"act": "later", "until": NOON + 8 * HOUR, "place": [0, 1]}
    act(w, TODO, "place", place=None)
    assert marks(w)[TODO] == {"act": "later", "until": NOON + 8 * HOUR}


def test_a_skip_holds_for_the_sitting(w: InProcess, typed: list[str]) -> None:
    act(w, TODO, "place", place=[1, 1])
    act(w, TODO, "skip")
    w.clock.tick(actions.SKIP_HOLDS)
    assert marks(w) == {TODO: {"place": [1, 1]}}


@pytest.mark.parametrize(("body", "status"), [
    ({"id": TODO, "act": "forget"}, 400), ({"id": TODO}, 400), ({"id": TODO, "act": "place", "place": [2, 0]}, 400),
    ({"id": TODO, "act": "place", "place": [1]}, 400), ({"id": TODO, "act": "done", "word": 3}, 400), ({"id": TODO, "act": "take-back"}, 409),
    ({"id": TODO, "act": "skip", "sig": "as it was"}, 409), ({"id": [], "act": "skip"}, 404), ({"act": "skip"}, 404)])
def test_what_is_no_act_on_what_waits_is_refused_and_leaves_no_mark(w: InProcess, typed: list[str], body: dict, status: int) -> None:
    assert (w.hub.acts.act(body)[0], marks(w), typed) == (status, {}, [])


def test_an_id_nothing_has_is_answered_with_what_waits(w: InProcess, typed: list[str]) -> None:
    status, said = act(w, f"{ASKER}/Q9", "skip")
    assert (status, said["waits"]) == (404, {QUESTION: "Which layout does the picker take?", TODO: "Upload the raw logs", LANDLORD: "Reply to the landlord"})


def test_every_hub_tab_is_told_and_a_hub_started_anew_still_knows(w: InProcess, typed: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    told: list[dict] = []
    monkeypatch.setattr(w.hub.kept, "broadcast", told.append)
    act(w, TODO, "let-go")
    assert (told, load(w.clock, w.hub.kept.state).acts.marks()[TODO]["act"]) == ([{"type": "queue"}], "let-go")


def test_the_hub_tabs_are_told_when_an_item_is_back(w: InProcess, typed: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    timers: list[tuple[float, Callable]] = []

    class Timer:
        def __init__(self, seconds: float, then: Callable, args: list):
            timers.append((seconds, lambda: then(*args)))

        start = cancel = lambda self: None

    monkeypatch.setattr(actions.threading, "Timer", Timer)
    told: list[dict] = []
    act(w, TODO, "later", until=NOON + 700)
    monkeypatch.setattr(w.hub.kept, "broadcast", told.append)
    for expected in ([], [{"type": "queue"}]):
        seconds, then = timers[-1]
        w.clock.tick(seconds)
        then()
        assert told == expected
    assert len(timers) == 2  # with nothing left to come, none is set


def test_marks_from_before_the_acts_had_names_still_hold(w: InProcess, typed: list[str]) -> None:
    sig = actions.waiting(index(w))[TODO]["sig"]
    write_json(w.hub.kept.marks_file(), {TODO: {"sig": sig, "at": NOON, "dismissed": True, "place": [1, 1]}})
    assert marks(w) == {TODO: {"act": "let-go", "place": [1, 1]}}


def test_an_item_is_signed_as_the_hub_tab_signed_it(w: InProcess) -> None:
    assert signed("Käse “b”", ["a", "b"], 1798100000.0) == '["Käse “b”",["a","b"],1798100000]'
    assert signed("Käse", None, 1798100000.25) == '["Käse",null,1798100000.25]'


def test_marks_are_let_go_long_after_the_act_and_the_time_put_off_to(w: InProcess, typed: list[str]) -> None:
    act(w, TODO, "later", until=NOON + 50 * DAY)
    act(w, QUESTION, "let-go")
    w.clock.now = NOON + 70 * DAY
    act(w, LANDLORD, "skip")
    assert set(w.hub.acts.marks()) == {TODO, LANDLORD}


THEIRS = "aaaaaaaa-0000-4000-8000-000000000001"


@pytest.fixture
def laptop(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> dict:
    """What a peer was last read to hold: a session with one question, and its marks."""
    index = {"units": [{"unit": THEIRS, "session": THEIRS, "asks": [{"handle": "Q2", "headline": "Theirs?", "sig": "s"}]}], "queue": {}}
    monkeypatch.setitem(w.hub.peers.sockets, "laptop", w.home / "laptop.sock")
    monkeypatch.setattr(w.hub.peers, "last_reads", lambda host: {"/api/hub": {"body": index}})
    return index


def test_an_act_by_id_alone_finds_the_peer_the_item_waits_on(w: InProcess, typed: list[str], laptop: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple] = []
    tokens = iter(["old", "older", "new"])  # the peer started anew since its token was read

    def request(host, method, target, headers, body, timeout):
        if target == "/api/token":
            return 200, None, json.dumps({"token": next(tokens)}).encode()
        if target == "/api/hub":
            return 503, {}, b""
        asked.append((host, method, target, headers["X-Hub-Token"], json.loads(body)))
        return (200, None, b'{"ok": true}') if headers["X-Hub-Token"] == "new" else (403, None, b"{}")

    monkeypatch.setattr(w.hub.peers, "peer_request", request)
    body = {"id": f"{THEIRS}/Q2", "act": "later", "until": "tonight"}
    assert w.hub.acts.act(body)[0] == 403, "one that refuses the token it gave anew is not asked a third time"
    assert w.hub.acts.act(body) == (200, {"ok": True})
    assert asked == [("laptop", "POST", "/api/queue", token, body) for token in ("old", "older", "older", "new")]
    assert act(w, "nobody/Q1", "skip")[1]["waits"][f"{THEIRS}/Q2"] == "Theirs?"

    def silent(*_):
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(w.hub.peers, "peer_request", silent)
    assert w.hub.acts.act(body)[0] == 502


def test_nothing_is_typed_into_a_peers_session_that_was_forked_here(w: InProcess, typed: list[str], laptop: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w.hub.owner, "forks", lambda: {("laptop", THEIRS): {"fork": "bbbbbbbb-1"}})
    refused = lambda name: w.hub.acts.on_peer("laptop", {"id": f"{THEIRS}/Q2", "act": name})[0] == 409
    assert [refused(name) for name in ("done", "skip", "take-back")] == [True, False, False]
    assert act(w, f"{THEIRS}/Q2", "done")[0] == 409
    laptop["queue"] = {f"{THEIRS}/Q2": {"act": "done", "sig": "s"}}
    assert refused("take-back"), "which would tell it that it is not done"


def test_a_review_hub_keeps_every_act_to_itself(w: InProcess, typed: list[str], laptop: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w.hub.kept, "review", True)
    assert act(w, TODO, "done")[0] == 403
    status, said = act(w, f"{THEIRS}/Q2", "skip")
    assert (status, said["mark"]["act"], w.hub.acts.review_marks("laptop", laptop)) == (200, "skip", {f"{THEIRS}/Q2": said["mark"]})
    assert (typed, marks(w)) == ([], {})
    assert (act(w, TODO, "skip")[0], typed) == (200, [])


def test_the_command_says_where_no_hub_answers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(command, "SOCKET", tmp_path / "hub.sock")
    assert command.act_from_shell(command.Act(TODO, "skip")) == 1
    assert capsys.readouterr().err == f"container-hub act: no container hub answers at {tmp_path}/hub.sock\n"


@pytest.fixture
def shell(w: InProcess, typed: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Callable[..., tuple]:
    """`container-hub act` as a shell runs it, the hub's socket stood in for by its answer to the request."""
    def ask(method, target, body=None, timeout=8, headers=None) -> tuple[int, bytes]:
        if target == "/api/token":
            return 200, b'{"token": "t0ken"}'
        assert (method, target, headers) == ("POST", "/api/queue", {"X-Hub-Token": "t0ken"})
        status, said = w.hub.acts.act(body)
        return status, json.dumps(said).encode()

    monkeypatch.setattr(command, "hub_ask", ask)

    def run(*args: str) -> tuple[int, str, str]:
        code = command.act_from_shell(command.tyro.cli(command.Act, args=args))
        return code, *capsys.readouterr()

    return run


def test_the_command_does_each_act_and_says_what_became_of_the_item(w: InProcess, typed: list[str], shell: Callable) -> None:
    assert shell(TODO, "later", "--until", "tomorrow") == (0, f"{TODO}: later until Fri 18 Dec 09:00\n", "")
    mark = json.loads(shell(TODO, "done", "--word", "by phone", "--json")[1])
    assert (mark["act"], mark["word"]) == ("done", "by phone")
    assert shell(TODO, "take-back") == (0, f"{TODO}: on the list again\n", "")
    assert typed == ["A1: done, by phone", "A1: not done after all, I take that back"]
    assert shell(LANDLORD, "later", "--until", "a week")[0] == 1
    assert shell(LANDLORD, "later", "--until", "a week", "--past-deadline")[0] == 0


def test_the_command_says_why_it_was_refused_and_what_waits(w: InProcess, shell: Callable) -> None:
    code, out, err = shell("nobody/Q1", "skip")
    assert (code, out) == (1, "")
    assert err.splitlines() == ["container-hub act: nothing with the id 'nobody/Q1' waits", f"  {QUESTION}  Which layout does the picker take?",
                                f"  {TODO}  Upload the raw logs", f"  {LANDLORD}  Reply to the landlord"]


MOVES = st.lists(st.tuples(st.sampled_from([TODO, LANDLORD]), st.sampled_from([
    {"act": "skip"}, {"act": "let-go"}, {"act": "done"}, {"act": "take-back"}, {"act": "later", "until": "an hour"},
    {"act": "later", "until": "a week", "past_deadline": True}]), st.sampled_from([0, HOUR, 13 * HOUR])), max_size=12)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(moves=MOVES)
def test_after_any_acts_the_session_knows_done_from_not_done(w: InProcess, typed: list[str], moves: list) -> None:
    """What the session was last told of its to-do is what the hub holds of it, and nothing it was told twice."""
    w.clock.now = NOON
    write_json(w.hub.kept.marks_file(), {})
    typed.clear()
    for key, body, later in moves:
        w.clock.tick(later)
        w.hub.acts.act({"id": key, **body})
    assert (typed[-1:] == ["A1: done"]) == (marks(w).get(TODO, {}).get("act") == "done")
    assert all(told != before for before, told in zip(typed, typed[1:]))


def failed_five_times(unfinished: Unfinished, name: str) -> None:
    unfinished.put(name, go=["job-end", "go"])
    for _ in range(5):
        unfinished.go(name, run=lambda work, fd: (1, "no pane takes it"))


def test_work_set_aside_waits_on_him_from_this_machine_and_from_a_workers_until_he_takes_it_up(w: InProcess, typed: list[str]) -> None:
    here, copied = Unfinished(w.home / unfinished.IN_A_HOME), w.home / ".local/share/session-copies/lamp"
    there = Unfinished(w.home / "worker")
    for name in ("a-worker", USER):
        (copied / name / unfinished.IN_A_HOME).mkdir(parents=True)
        (copied / f"{name}.pulled.json").write_text("{}")
    failed_five_times(here, "job:build")
    failed_five_times(there, "hv:wait")
    there.store.copy(copied / "a-worker" / unfinished.IN_A_HOME / unfinished.COPY)
    there.store.copy(copied / USER / unfinished.IN_A_HOME / unfinished.COPY)  # his own there, which the hub there lists
    here.put("job:running", go=["job-end", "go"])

    def listed() -> dict[str, dict]:
        return {i["title"]: i for i in index(w)["life"]["items"] if i["source"] == "unfinished"}
    assert listed().keys() == {"job:build", "hv:wait"}
    assert "no pane takes it" in listed()["job:build"]["detail"] and "`unfinished resume job:build`" in listed()["job:build"]["detail"]
    assert "as a-worker on lamp" in listed()["hv:wait"]["detail"]

    key = f"life/{listed()['job:build']['id']}"
    assert (act(w, key, "let-go")[0], marks(w)[key]["act"]) == (200, "let-go")
    here.resume("job:build")
    assert listed().keys() == {"hv:wait"} and marks(w) == {}
    w.clock.tick(60)
    failed_five_times(here, "job:build")
    assert listed().keys() == {"job:build", "hv:wait"} and marks(w) == {}, "what was let go is not what failed anew"


def with_a_record_of_another_shape(at: Path) -> None:
    other = unfinished.Store(at.parent / "other")
    other.using(lambda db: unfinished.write(db, "work", "job:a", {}), alone=True)
    other.copy(at)


@pytest.mark.parametrize("spoil", [lambda at: at.write_text("no database"), with_a_record_of_another_shape], ids=["no database", "another shape"])
def test_a_copy_of_unfinished_work_that_cannot_be_read_is_named_and_the_rest_still_listed(w: InProcess, typed: list[str], spoil: Callable) -> None:
    at = w.home / ".local/share/session-copies/lamp/a-worker" / unfinished.IN_A_HOME / unfinished.COPY
    at.parent.mkdir(parents=True)
    spoil(at)
    (w.home / ".local/share/session-copies/lamp/a-worker.pulled.json").write_text("{}")
    failed_five_times(Unfinished(w.home / unfinished.IN_A_HOME), "job:build")
    life = index(w)["life"]
    assert "job:build" in [i["title"] for i in life["items"]]
    assert [(f["source"], f["of"]) for f in life["failed"]] == [("unfinished", "a-worker@lamp")]


def test_a_tab_is_told_once_work_is_set_aside(w: InProcess, typed: list[str]) -> None:
    work = Unfinished(w.home / unfinished.IN_A_HOME)
    work.put("job:build", go=["job-end", "go"])
    assert w.hub.disk.watch.start()  # as in a hub that runs, which reads again only what the kernel says has changed
    before = w.hub.units.view_digest()
    work.put("job:other", go=["job-end", "go"])
    assert disk_event([before], w.hub.units.view_digest()) is None, "work that goes on is no news"
    failed_five_times(work, "job:build")
    after = w.hub.units.view_digest()
    assert disk_event([before], after)["type"] == "disk" and disk_event([after], w.hub.units.view_digest()) is None
    work.store.copy()
    work.store.number_file().write_bytes(b"")
    work.show("job:build")
    assert disk_event([after], w.hub.units.view_digest())["type"] == "disk", "a database that was damaged is another file from then on"


def test_how_a_list_shown_by_the_address_was_closed_is_told_to_what_follows_the_pages_events(w: InProcess) -> None:
    follower: queue.Queue = queue.Queue()
    w.hub.kept.page_listeners.append(follower)
    route = next(r for r in ROUTES if r.address == "/api/queue/away")
    for back in (True, False):
        route.answer(SimpleNamespace(hub=w.hub, json=lambda: {"back": back}))
    assert [follower.get_nowait() for _ in range(2)] == [{"type": "queue-away", "back": True}, {"type": "queue-away", "back": False}]
