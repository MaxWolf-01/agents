"""The readings mx/bin/hosts makes of a probe's answer, and where its placer puts a spawn given readings.

What an orchestrator relies on: a spawn is placed on the hosts that can take it now, best first, told apart from
one that has to wait and one no host could ever take; the memory a host offers is what its workers may really use;
and --json names each field of a reading. The whole command, driven through a stand-in ssh, is
tests/hosts/readings.test.
"""

import io
import json
import sys
import time

import pytest

from check import bin_module

hosts = bin_module("hosts")
Reading = hosts.Reading
LOCKED = Reading("agent@box", "box", None, None, "locked", None, None, [], None, None, None, [], None)


def answer(*lines: str):
    return hosts.Answer(hosts.parse("\n".join(lines)))


def entry(**said) -> dict:
    """A worker user's entry, as hosts reads it: its machine's name as `host`."""
    return {"host": "box", "user": "agent", "isolated": None, "has": ["docker"], "withholds": [], **said}


def r(target: str, *, account="personal", isolated=True, state="up", held=0, slots=6, offers=("x86_64",),
      free=8388608, most=10485760, pressure=1.0, withholds=(), placement=None, slow_line=None, room=None, runs=(), harnesses=None):
    slow = hosts.SlowLine(*slow_line) if isinstance(slow_line, tuple) else slow_line
    return Reading(target, target.split("@")[1], account, isolated, state, held, slots, list(offers), free, most,
                   pressure, list(withholds), placement, slow, list(runs), room, harnesses or {})


def keeps(*, worker=None, now=(), next=(), **said) -> dict:
    """What `room list --json` says on a machine that keeps a list, of what `hosts` reads there."""
    return {"worker": worker, "now": list(now), "next": list(next), **said}


def desk(*, until=None, runs=(), worker=None) -> Reading:
    """A machine that takes agents' work only while it is open, here until <until>."""
    return r("agent@desk", placement="last", runs=runs, room=keeps(worker=worker, by_word=True, open_until=until))


# --- what a probe that did not end well reads as


@pytest.mark.parametrize(("said", "error"), [
    (hosts.subprocess.TimeoutExpired("ssh", 30), "it did not answer the probe within 30 s"),
], ids=["never ended"])
def test_a_host_whose_probe_did_not_end_is_waited_for_not_ruled_out(monkeypatch: pytest.MonkeyPatch, said: object, error: str) -> None:
    def run(*_, timeout: float, **__):
        if isinstance(said, Exception):
            raise said
        return said

    monkeypatch.setattr(hosts.subprocess, "run", run)
    listed = entry(account="personal")
    answered = hosts.probe(listed)
    reading = hosts.reading(listed, answered)
    assert (reading.state, answered.error) == ("unreachable", error)
    assert hosts.place([reading], "personal", ()) == ([], 3)


# --- a reading, from a probe's answer


@pytest.mark.parametrize(("lines", "free_and_most"), [
    pytest.param(["memavail_kb=9000000", "arc_kb=500000", "users_max_kb=10000000", "users_used_kb=6000000"], (4000000, 10000000),
                 id="what user.slice's ceiling leaves, when that is less"),
    pytest.param(["memavail_kb=2000000", "arc_kb=500000", "users_max_kb=10000000", "users_used_kb=1000000"], (2500000, 10000000),
                 id="the ZFS ARC counts as free"),
    pytest.param(["memavail_kb=9000000", "users_max_kb=10485760", "users_used_kb=1000000", "users_reserved_kb=2097152"], (9000000, 8388608),
                 id="what max's sessions are protected up to is left out"),
])
def test_the_memory_a_host_offers_is_what_its_workers_may_use(lines: list[str], free_and_most: tuple[int, int]) -> None:
    assert hosts.memory(answer("memtotal_kb=16000000", *lines)) == free_and_most


def test_a_machine_that_keeps_a_list_is_shown_with_the_memory_it_decides_by() -> None:
    read = hosts.reading(entry(), answer("memtotal_kb=16000000", "memavail_kb=9000000", 'room={"worker": null, "free": 1.5, "most": 10}'))
    assert (read.free_kb, read.most_kb) == (1572864, 10485760)


@pytest.mark.parametrize("code, state", [(0, "up"), (255, "unreachable"), (1, "unreachable")], ids=["whole", "cut off partway", "its list cannot be read"])
def test_an_answer_that_is_not_whole_is_none(monkeypatch: pytest.MonkeyPatch, code: int, state: str) -> None:
    monkeypatch.setattr(hosts.subprocess, "run", lambda *_, **__: hosts.subprocess.CompletedProcess([], code, "uptime=1d\ncores=8\n", ""))
    assert hosts.reading(entry(), hosts.probe(entry())).state == state


def test_a_host_offers_what_was_probed_and_its_entrys_has_less_its_withholds() -> None:
    assert hosts.capabilities(entry(), answer("arch=x86_64", "gpu=asleep")) == ["docker", "gpu", "x86_64"]
    assert hosts.capabilities(entry(withholds=["gpu"]), answer("arch=x86_64", "gpu=GeForce|0|460|4096")) == ["docker", "x86_64"]
    assert hosts.capabilities(entry(withholds=["ffmpeg"]), answer("arch=x86_64", "kvm=1", "command=ffmpeg", "command=nix")) == ["docker", "kvm", "nix", "x86_64"]


def test_a_locked_hosts_reading_counts_nothing_and_carries_what_its_entry_says() -> None:
    assert hosts.reading(entry(withholds=["gpu"]), answer(
        "locked=1", 'slow_line={"on":true,"phase":"holding","cap_kbit":720,"line_kbit":800}')) == Reading(
        "agent@box", "box", None, None, "locked", None, None, ["docker"], None, None, None, ["gpu"], None, None)


def test_an_up_hosts_reading_names_its_slots_capabilities_memory_and_pressure() -> None:
    up = hosts.reading(entry(isolated=True, account="personal", has=[]), answer(
        "held=1", "slots=6", "arch=x86_64", "memtotal_kb=16000000", "memavail_kb=9000000", "pressure=2.50", "gpu=GeForce|0|460|4096"))
    assert up == Reading("agent@box", "box", "personal", True, "up", 1, 6, ["gpu", "x86_64"], 9000000, 16000000, 2.5, [], None, None)


@pytest.mark.parametrize(("lines", "expected"), [
    pytest.param([], None, id="absent"),
    pytest.param(['slow_line={"on":false}'], None, id="off"),
    pytest.param(['slow_line={"on":true,"phase":"open","cap_kbit":null,"line_kbit":800}'], None, id="on without a cap"),
    pytest.param(['slow_line={"on":true,"phase":"holding","cap_kbit":720,"line_kbit":800}'], (720, 800), id="holding a cap"),
    pytest.param(['slow_line={"on":true,"phase":"draining","cap_kbit":400,"line_kbit":null}'], (400, None), id="draining before line speed is known"),
    pytest.param(['slow_line={"on":true,"phase":"fixed","cap_kbit":800,"line_kbit":950}'], (800, None), id="fixed rate ignores prior line speed"),
    pytest.param(["slow_line=not-json"], None, id="unreadable output"),
])
def test_a_reading_carries_an_active_slow_line_cap_and_ignores_off_open_or_unreadable(
        lines: list[str], expected: tuple[int, int | None] | None) -> None:
    read = hosts.reading(entry(), answer("arch=x86_64", *lines))
    want = hosts.SlowLine(*expected) if expected is not None else None
    assert read.slow_line == want


def test_json_names_each_field_of_a_reading() -> None:
    """The key names and their order, which dispatch and `clawd push` read, each value told apart from the others."""
    reading = Reading("agent@box", "box", "personal", True, "up", 1, 6, ["gpu", "x86_64"], 9000000, 16000000, 2.5,
                      ["docker"], "last", hosts.SlowLine(720, 800))
    assert json.dumps(hosts.row(reading, "A box."), separators=(",", ":")) == (
        '{"target":"agent@box","host":"box","account":"personal","isolated":true,"state":"up","slots_held":1,"slots":6,'
        '"offers":["gpu","x86_64"],"free_kb":9000000,"most_kb":16000000,"cpu_pressure":2.5,"withholds":["docker"],"placement":"last",'
        '"slow_line":{"cap_kbit":720,"line_kbit":800},"runs":[],"room":null,"harnesses":{},"description":"A box."}')


# --- placing a spawn

WAITS, NEVER = 3, 1


@pytest.mark.parametrize(("placed", "account", "needs", "readings"), [
    pytest.param(["agent@pc", "agent@xmg19"], "personal", (), [r("agent@xmg19", pressure=12.5), r("agent@pc", pressure=3.0)],
                 id="the machine whose tasks waited least for a CPU first"),
    pytest.param(["agent@xmg19"], "personal", (), [r("agent@pc", held=6, pressure=0), r("agent@xmg19", slots=8, held=7, pressure=9)],
                 id="one with every slot held is passed over"),
    pytest.param(["agent@laptop"], "personal", (),
                 [r("agent@pc", state="unreachable"), r("agent@xmg19", state="locked"), r("agent@laptop", pressure=40)],
                 id="one unreachable or locked is passed over"),
    pytest.param(["agent@xmg19"], "personal", (), [r("agent@pc", pressure=None), r("agent@xmg19", pressure=30)],
                 id="one whose pressure is unknown is passed over"),
    pytest.param(["agent-hl@pc"], "helferline", (), [r("agent@pc", pressure=0), r("agent-hl@pc", account="helferline", pressure=5)],
                 id="only the spawn's account"),
    pytest.param(["agent@xmg19"], "personal", ("gpu", "docker"),
                 [r("agent@pc", offers=["docker"], pressure=0), r("agent@xmg19", offers=["gpu", "docker", "x86_64"], pressure=5),
                  r("agent@laptop", offers=["gpu"])],
                 id="only one offering every capability the spawn needs"),
    pytest.param(["agent@pc"], "personal", (), [r("max@zephylux", slots=None, held=None, pressure=0), r("agent@pc", pressure=50)],
                 id="one with no slot count is never placed on"),
    pytest.param(["agent@xmg19", "agent@pc"], "personal", (),
                 [r("agent@pc", slots=12, held=10, pressure=2), r("agent@xmg19", slots=12, held=9, pressure=2)],
                 id="at one pressure, the one holding fewer slots first"),
    pytest.param(["agent@xmg19", "agent@pc", "max@zephylux"], "personal", (),
                 [r("max@zephylux", placement="last", pressure=0, held=0), r("agent@pc", pressure=40, held=5), r("agent@xmg19", pressure=30)],
                 id="a last-placed one after every other that can take the spawn, however idle"),
    pytest.param(["max@zephylux"], "personal", (),
                 [r("max@zephylux", placement="last", pressure=50), r("agent@pc", held=6), r("agent@xmg19", state="unreachable")],
                 id="a last-placed one takes the spawn when no other can"),
    pytest.param(["agent@xmg19", "agent@pc", "agent@laptop"], "personal", (),
                 [r("agent@laptop", slow_line=(720, 800), pressure=0, held=0), r("agent@pc", pressure=40, held=5),
                  r("agent@xmg19", pressure=30)],
                 id="a slow-line host after every other that can take the spawn, however idle"),
    pytest.param(["agent@backup", "agent@laptop"], "personal", (),
                 [r("agent@laptop", slow_line=(720, 800), pressure=0), r("agent@backup", placement="last", pressure=20)],
                 id="a slow-line host after a fast last-placed host"),
    pytest.param(["agent@laptop"], "personal", (),
                 [r("agent@laptop", slow_line=(720, 800), pressure=50), r("agent@pc", held=6), r("agent@xmg19", state="unreachable")],
                 id="a slow-line host takes the spawn when no other can"),
    pytest.param(["agent@xmg19"], "personal", (), [r("agent@pc", free=1048576, pressure=0), r("agent@xmg19", pressure=20)],
                 id="one without the memory for another worker is passed over"),
    pytest.param(["agent@pc"], "personal", (), [r("agent@pc", free=2097152)], id="one with exactly a worker's 2G free takes it"),
    pytest.param(["agent@xmg19"], "personal", ("mem=16G",),
                 [r("agent@pc", most=10485760, pressure=0), r("agent@xmg19", most=25165824, pressure=20)],
                 id="memory the spawn needs is the most the workers may use"),
    pytest.param(["agent@pc"], "personal", ("mem=16G",),
                 [r("agent@pc", most=25165824), r("me@laptop", most=31457280, pressure=0, room=keeps(most_for_one=8.0))],
                 id="or, where the machine says it, the most it gives one run"),
    pytest.param(["agent@xmg19", "agent@pc"], "personal", (),
                 [r("agent@pc", pressure=0), r("agent@xmg19", placement="first", pressure=30)],
                 id="a first-placed one before every other that can take the spawn, however busy"),
    pytest.param(["agent@xmg19"], "personal", (),
                 [r("agent@pc", room=keeps(worker="0.2G is free for it, and it needs 0.6G")),
                  r("agent@xmg19", slots=6, held=6, free=1048576, pressure=None, room=keeps())],
                 id="where a machine keeps a list, its own word and no slot, memory or pressure read beside it"),
    pytest.param([hosts.here()], "helferline", (), [r(hosts.here(), account=None)],
                 id="a record naming no account takes a spawn on any from a dispatcher on its machine"),
])
def test_a_spawn_is_placed_on_the_hosts_that_can_take_it_now(
        placed: list[str], account: str, needs: tuple[str, ...], readings: list[Reading]) -> None:
    chosen, code = hosts.place(readings, account, needs)
    assert ([target for target, _ in chosen], code) == (placed, 0)


@pytest.mark.parametrize(("code", "account", "needs", "readings"), [
    pytest.param(WAITS, "personal", (), [r("agent@pc", held=6), r("agent@xmg19", slots=2, held=2)], id="every machine full"),
    pytest.param(WAITS, "personal", (), [r("agent@pc", free=0)], id="its memory taken"),
    pytest.param(WAITS, "personal", (), [r("agent@pc", slots=None, held=None, room=keeps(worker="held until noon"))],
                 id="a machine that counts no slots and says it has no room now"),
    pytest.param(WAITS, "personal", ("gpu",), [r("agent@pc", state="unreachable")], id="a host down may take it once back"),
    pytest.param(NEVER, "personal", ("gpu",), [r("agent@pc", state="unreachable", withholds=["gpu"])],
                 id="a host down whose record withholds what it needs"),
    pytest.param(NEVER, "personal", ("gpu",), [r("agent@pc", offers=["docker"]), r("max@zephylux", slots=None, held=None, offers=["gpu"])],
                 id="a capability no host up offers, and none down"),
    pytest.param(NEVER, "helferline", (), [r("max@elsewhere", account=None)], id="a record naming no account, from elsewhere"),
    pytest.param(NEVER, "personal", (), [r("agent-hl@pc", account="helferline")], id="an account no record names"),
])
def test_a_spawn_no_host_takes_now_waits_or_is_never_placed(
        code: int, account: str, needs: tuple[str, ...], readings: list[Reading]) -> None:
    assert hosts.place(readings, account, needs) == ([], code)


@pytest.mark.parametrize(("reading", "needs", "why"), [
    (r("agent@pc", offers=("x86_64",)), ("x86_64", "gpu", "kvm"), "it does not offer gpu, kvm"),
    (r("agent@pc", state="unreachable", withholds=("gpu",)), ("gpu",), "it withholds gpu"),
    (r("agent@pc", state="unreachable"), ("gpu",), None),
    (r("max@desk", account=None), (), "it takes only what is asked for on it"),
    (r("agent@pc", held=None, slots=None), (), "it does not say whether it has room"),
    (r("agent@pc"), ("x86_64",), None)])
def test_a_machine_that_can_never_take_a_spawn_says_why(reading: Reading, needs: tuple[str, ...], why: str | None) -> None:
    assert hosts.never(reading, "personal", needs, "agent@pc") == why


def test_a_heavy_run_goes_where_it_starts_now_and_waits_on_the_laptop_on_battery_last() -> None:
    def says(name: str, spare: float, battery: bool = False, waits: int = 0, **said) -> Reading:
        return r(f"agent@{name}", room=keeps(worker="2 heavy runs wait here already", next=[{}] * waits) | {"spare": spare, "battery": battery}, **said)

    def order(*readings: Reading, heavy: int = 4) -> list[tuple[str, str | None]]:
        return [(one.host, why or closed) for one, why, closed in hosts.takers(list(readings), "personal", (), False, heavy)]

    laptop, down = says("laptop", 9, battery=True, pressure=0), r("agent@off", state="unreachable")
    full, fuller = says("pc", 1.5, waits=1, pressure=50), says("xmg19", 0, waits=2, pressure=0)
    free = says("tower", 4, waits=3, pressure=90)
    assert order(laptop, down, fuller, full, free) == [
        ("tower", None), ("pc", "1.5G is free for a heavy run, and it needs 4G"), ("xmg19", "0G is free for a heavy run, and it needs 4G"),
        ("laptop", "it runs on battery"), ("off", "unreachable")]
    assert hosts.place([laptop, full], "personal", (), heavy=4) == ([], WAITS)
    assert order(r("agent@old", room=keeps())) == [("old", None)], "one whose room says nothing of heavy runs is asked as for a worker"


def test_a_heavy_run_goes_to_an_open_machine_beside_its_worker_and_to_a_closed_one_last() -> None:
    def desk(until: int | None) -> Reading:
        return r("agent@desk", runs=("dispatch-lamp-a",), room=keeps(worker=None, by_word=True, open_until=until, spare=8, battery=False))
    full = r("agent@pc", room=keeps(next=[{}]) | {"spare": 0, "battery": False})

    def order(*readings: Reading) -> list[tuple[str, str | None, str | None]]:
        return [(one.host, why, closed) for one, why, closed in hosts.takers(list(readings), "personal", (), False, 4)]
    assert order(full, desk(UNTIL)) == [("desk", None, None), ("pc", "0G is free for a heavy run, and it needs 4G", None)]
    (_, first, _), (host, why, closed) = order(desk(None), full)
    assert first and (host, why) == ("desk", None) and closed.startswith("closed for work while") and hosts.place([desk(None), full], "personal", (), heavy=4) == ([], WAITS)


FULL = keeps(worker="2 heavy runs wait here already")
UNTIL = 1798664400


@pytest.mark.parametrize(("placed", "asks", "readings"), [
    pytest.param([], "max@desk", [desk(), r("agent@pc", state="locked"), r("agent@xmg19", state="unreachable")], id="closed, while one other is locked"),
    pytest.param([], "max@desk", [desk(), r("agent@pc", state="unreachable"), r("agent@xmg19", room=FULL)], id="closed, while one other answers"),
    pytest.param([], "max@desk", [desk(), r("agent-hl@pc", account="helferline")], id="closed, while one answers that never could"),
    pytest.param(["agent@desk"], "max@desk", [desk(), r("agent@pc", state="unreachable"), r("agent@xmg19", state="unreachable")], id="closed, once none answers"),
    pytest.param([], "max@pc", [desk(), r("agent@pc", state="unreachable")], id="closed, asked from a machine that so answers itself"),
    pytest.param(["agent@desk"], "max@desk", [desk(until=UNTIL), r("agent@pc", room=FULL)], id="open, while the others are full"),
    pytest.param(["agent@pc", "agent@desk"], "max@desk", [desk(until=UNTIL), r("agent@pc", room=keeps())], id="open, after one that has room"),
    pytest.param([], "max@desk", [desk(until=UNTIL), r("other@desk", account="x", runs=("dispatch-lamp-a",)), r("agent@pc", room=FULL)], id="open, with its one worker, another user's"),
    pytest.param(["agent@desk"], "max@desk", [desk(until=UNTIL, runs=("dispatch-lamp-a",)), r("agent@pc", state="unreachable")], id="open, with one worker, once none answers"),
    pytest.param([], "max@desk", [desk(until=UNTIL, worker="it runs on battery"), r("agent@pc", room=FULL)], id="open, without room"),
])
def test_a_machine_that_takes_work_by_word_takes_a_worker_while_open_or_while_no_other_answers(
        monkeypatch: pytest.MonkeyPatch, placed: list[str], asks: str, readings: list[Reading]) -> None:
    monkeypatch.setattr(hosts, "here", lambda: asks)
    chosen, code = hosts.place(readings, "personal", ())
    assert ([target for target, _ in chosen], code) == (placed, 0 if placed else WAITS)


def test_opening_a_machine_runs_its_own_room_there_and_none_the_list_does_not_hold(
        tmp_path, monkeypatch: pytest.MonkeyPatch, in_process) -> None:
    (tmp_path / "machines.json").write_text(json.dumps([{"name": "desk", "workers": [{"user": "max"}, {"user": "agent"}]}, {"name": "pc", "workers": [{"user": "agent"}]}]))
    monkeypatch.setattr(hosts, "MACHINES", tmp_path / "machines.json")
    ran = []
    monkeypatch.setattr(hosts.subprocess, "run", lambda command, **_: ran.append(command) or hosts.subprocess.CompletedProcess(command, 3))
    monkeypatch.setattr(hosts, "here", lambda: "max@pc")
    assert in_process(hosts.main, "open", "desk", "--until", "22:00").returncode == 3
    monkeypatch.setattr(hosts, "here", lambda: "max@desk")
    assert in_process(hosts.main, "close", "desk").returncode == 3
    assert ran == [["ssh", *hosts.SSH_OPTS, "max@desk", "room", "open", "--until", "22:00"], ["room", "close"]]
    refused = in_process(hosts.main, "open", "barn", "--until", "22:00")
    assert refused.returncode == 2 and "no such host: barn (have: desk pc)" in refused.stderr and len(ran) == 2


def test_with_no_machines_list_a_spawn_goes_to_this_machine_while_it_has_the_memory_and_what_is_asked() -> None:
    def alone(**said) -> Reading:
        return r(hosts.here(), account=None, isolated=None, held=None, slots=None, pressure=None, **said)

    assert hosts.place([alone()], "helferline", (), unlisted=True) == ([(hosts.here(), False)], 0)
    assert hosts.place([alone(free=0)], "helferline", (), unlisted=True) == ([], WAITS)
    assert hosts.place([alone()], "helferline", ("gpu",), unlisted=True) == ([], NEVER)


def test_with_no_machines_list_the_list_is_this_machine_unless_one_was_named(
        tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(hosts, "MACHINES", tmp_path / "machines.json")
    monkeypatch.delenv("MACHINES_FILE", raising=False)
    assert [hosts.target(entry) for entry in hosts.worker_entries()] == [hosts.here()]
    monkeypatch.setenv("MACHINES_FILE", str(tmp_path / "machines.json"))
    with pytest.raises(SystemExit):
        hosts.worker_entries()
    assert f"no machines list at {tmp_path / 'machines.json'}" in capsys.readouterr().err


SIGNED_OUT = "agy is not signed in"


def test_a_spawn_goes_only_where_its_base_harness_can_run_and_waits_for_one_nobody_can_ask() -> None:
    cannot, can = r("agent@xmg19", harnesses={"agy": SIGNED_OUT, "claude": None}), r("agent@pc", pressure=9, harnesses={"agy": None, "claude": None})
    assert hosts.place([cannot, can], "personal", (), "agy") == ([("agent@pc", True)], 0)
    assert [target for target, _ in hosts.place([cannot, can], "personal", (), "claude")[0]] == ["agent@xmg19", "agent@pc"]
    assert [hosts.place([cannot, r("agent@pc", state=state)], "personal", (), "agy") for state in ("unreachable", "locked")] == [([], WAITS)] * 2
    slow = r("agent@pc", harnesses={"agy": hosts.UNSAID})
    assert hosts.place([cannot, slow], "personal", (), "agy") == ([], WAITS), "a slow answer is no refusal"
    assert hosts.place([cannot], "personal", (), "agy") == ([], NEVER) == hosts.place([can], "personal", (), "pi")


def test_what_each_base_harness_lacks_there_is_read_of_a_host_that_is_up() -> None:
    lines = ("arch=x86_64", f"harness=agy|{SIGNED_OUT}", "harness=claude|")
    assert hosts.reading(entry(), answer(*lines)).harnesses == {"agy": SIGNED_OUT, "claude": None}
    assert hosts.reading(entry(), answer("locked=1", *lines)).harnesses == {}


def test_place_refuses_an_account_no_entry_names_and_says_what_no_host_can_run(tmp_path, monkeypatch: pytest.MonkeyPatch, in_process) -> None:
    listed = [{"name": "pc", "workers": [{"user": "agent", "account": "personal"}, {"user": "hl", "account": "helferline"}]},
              {"name": "desk", "workers": [{"user": "max", "account": None}]}]
    (tmp_path / "machines.json").write_text(json.dumps(listed))
    monkeypatch.setattr(hosts, "MACHINES", tmp_path / "machines.json")
    monkeypatch.setattr(hosts, "here", lambda: "max@desk")
    monkeypatch.setattr(hosts, "probe", lambda *_: pytest.fail("asked a machine"))
    refused = in_process(hosts.main, "place", "work")
    assert (refused.returncode, refused.stdout, refused.stderr) == (1, "", "hosts: no machine runs workers on account work (have: helferline personal)\n")
    monkeypatch.setattr(hosts, "probe", lambda *_: answer("held=0", "slots=6", f"harness=agy|{SIGNED_OUT}"))
    nowhere = in_process(hosts.main, "place", "personal", "--harness", "agy")
    assert f"0 of 6 slots held on pc   cpu -% waiting   - free for workers   offers -   no worker on agy: {SIGNED_OUT}\n" in nowhere.stderr
    assert nowhere.returncode == 1 and nowhere.stderr.endswith(
        f"no host on account personal can run a worker on agy: agent@pc: {SIGNED_OUT}; max@desk: {SIGNED_OUT}\n")
    (tmp_path / "machines.json").write_text(json.dumps(listed[1:]))
    assert "no machine runs workers on account" not in in_process(hosts.main, "place", "work").stderr, "a list that names no account has none to hold a spawn to"


def test_each_host_comes_with_whether_it_is_isolated_and_one_whose_entry_does_not_say_is_not() -> None:
    readings = [r("agent@pc"), r("max@zephylux", isolated=False, pressure=9), r("agent@box", isolated=None, pressure=10)]
    assert hosts.place(readings, "personal", ()) == ([("agent@pc", True), ("max@zephylux", False), ("agent@box", False)], 0)


def test_placer_readings_name_a_slow_line_cap_when_on_and_omit_it_otherwise() -> None:
    shown = hosts.show([
        r("agent@pc"),
        r("agent@laptop", slow_line=(720, 800)),
        r("agent@fixed", slow_line=(800, None)),
    ]).splitlines()
    assert "slow line" not in shown[0]
    assert "slow line (cap 720 kbit/s of 800)" in shown[1]
    assert shown[2].endswith("slow line (cap 800 kbit/s)")


@pytest.mark.parametrize(("reading", "says"), [
    pytest.param(r("agent@pc", held=2), "2 of 6 slots held on pc", id="slots, where it keeps no list"),
    pytest.param(r("agent@pc", held=None, slots=None), "pc has no slot count", id="neither"),
    pytest.param(r("agent@pc", held=2, room=keeps()), "pc has room for a worker", id="room"),
    pytest.param(r("agent@pc", held=2, room=keeps(worker="2 heavy runs wait here already")),
                 "pc takes no worker: 2 heavy runs wait here already", id="no room"),
    pytest.param(desk(), "desk has room for a worker; closed for work while another machine answers", id="closed"),
    pytest.param(desk(until=UNTIL), "desk has room for a worker; open for work until 21:00", id="open"),
    pytest.param(r("agent@pc", state="unreachable"), "-", id="unreachable"),
])
def test_the_placer_says_of_each_machine_whether_it_takes_a_worker(monkeypatch: pytest.MonkeyPatch, reading: Reading, says: str) -> None:
    monkeypatch.setattr(hosts.time, "localtime", time.gmtime)
    assert f"   {says}   cpu " in hosts.show([reading]).replace("unreachable ", "unreachable   ")


# --- what a person reads


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(("no_color", "drawn"), [("", "\033[33m{}\033[0m"), ("1", "{}")], ids=["in yellow", "plain with NO_COLOR set"])
def test_a_locked_home_is_drawn_on_a_terminal(monkeypatch: pytest.MonkeyPatch, no_color: str, drawn: str) -> None:
    monkeypatch.setenv("NO_COLOR", no_color)
    monkeypatch.setattr(sys, "stdout", Terminal())
    said = hosts.render(LOCKED, {"host": "box", "user": "agent"}, answer("locked=1"))
    assert drawn.format("  /home locked: no worker can run until `hosts unlock box`") in said
    assert not no_color or "\033" not in said


# --- what `hosts place` and `hosts offers` print, given what the machines answer

UP = ["held=1", "slots=6", "arch=x86_64", "memtotal_kb=16777216", "memavail_kb=9000000", "pressure=2.50"]


def test_a_placement_prints_the_hosts_that_take_the_spawn_or_why_none_does(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(hosts, "worker_entries", lambda: [entry(account="personal", isolated=True), entry(user="work", account="work")])
    monkeypatch.setattr(hosts, "probe", lambda said, path="", needs=(), workers=True: answer(*UP, *(f"command={need}" for need in needs if need == "nix")))

    def placed(*needs: str, account: str = "personal", as_json: bool = False) -> tuple[int, str, str]:
        with pytest.raises(SystemExit) as done:
            hosts.Place(account, needs, as_json=as_json).run()
        return done.value.code, *capsys.readouterr()

    assert placed("nix")[:2] == (0, "agent@box\tisolated\n")
    code, out, _ = placed("nix", as_json=True)
    assert code == 0 and [(one["target"], one["offers"], one["refusal"], one["closed"], one["never"]) for one in json.loads(out)] == [
        ("agent@box", ["docker", "nix", "x86_64"], None, None, None), ("work@box", ["docker", "nix", "x86_64"], None, None, "it is on account work")]
    code, out, said = placed("notify-send")
    assert (code, out) == (1, "") and "no host on account personal that offers notify-send" in said
    assert placed("a b")[0] == 2
    monkeypatch.setattr(hosts, "probe", lambda said, *_: answer("held=6", *UP[1:]))
    code, _, said = placed()
    assert code == 3 and "no host on account personal can take a worker now" in said


def test_a_machine_offers_what_is_read_off_it_and_what_its_entry_says(tmp_path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    monkeypatch.setattr(hosts, "here", lambda: "agent@box")
    monkeypatch.setattr(hosts, "worker_entries", lambda: [entry(withholds=["kvm"])])
    monkeypatch.setattr(hosts, "probe", lambda said, needs, workers: answer(*UP, "kvm=1", *(f"command={need}" for need in needs), *room))
    (tmp_path / "list.json").touch()
    laptop = 'room={"worker": null, "free": 12.5, "most": 30.1, "most_for_one": 8.0}'
    for listed, room, offered in (("list.json", [], "docker nix x86_64 mem=16G"), ("none.json", [], "kvm nix x86_64 mem=16G"), ("list.json", [laptop], "docker nix x86_64 mem=8G")):
        monkeypatch.setattr(hosts, "MACHINES", tmp_path / listed)
        hosts.Offers(("nix",)).run()
        assert capsys.readouterr().out.split() == offered.split()


def test_this_machine_is_asked_without_ssh_and_only_words_are_looked_up_as_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []
    monkeypatch.setattr(hosts, "here", lambda: "agent@box")
    monkeypatch.setattr(hosts.subprocess, "run", lambda command, **_: asked.append(command) or hosts.subprocess.CompletedProcess(command, 0, "arch=x86_64\n", "said"))
    assert [read.get("arch") for read in hosts.probe_all([entry(), entry(host="far")], needs=("nix", "mem=4G"))] == ["x86_64", "x86_64"]
    here, far = sorted(asked, key=lambda command: command[0])
    assert here[-4:] == far[-4:] == ["bash", "-s", "--", "nix"]
    assert (here[0], far[0], far[-5]) == ("env", "ssh", "agent@far")


@pytest.mark.parametrize(("slow", "no_color", "expected"), [
    pytest.param((720, 800), "", "\033[33m  slow line: cap 720 kbit/s of 800\033[0m", id="holding cap in yellow"),
    pytest.param((800, None), "1", "  slow line: cap 800 kbit/s", id="fixed cap without line speed"),
    pytest.param(None, "1", None, id="omitted when off"),
])
def test_a_slow_line_is_drawn_on_an_up_host_and_omitted_when_off(
        monkeypatch: pytest.MonkeyPatch, slow: tuple[int, int | None] | None, no_color: str, expected: str | None) -> None:
    monkeypatch.setenv("NO_COLOR", no_color)
    monkeypatch.setattr(sys, "stdout", Terminal())
    probe = answer("uptime=1d 2h", "cores=8", "cpu=AMD Ryzen", "df=/|50G|100G", "running=0")
    said = hosts.render(r("agent@laptop", slow_line=slow), {"host": "laptop", "user": "agent"}, probe)
    if expected is None:
        assert "slow line" not in said
    else:
        assert f"\n{expected}\n" in said
    assert not no_color or "\033" not in said


def test_a_machine_that_keeps_a_list_shows_what_runs_heavy_and_what_comes_next(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hosts.time, "time", lambda: 6000)
    room = keeps(now=[{"label": "make test", "project": "lamp", "of": "dispatch-lamp-hub", "since": 5400, "holds": 3.0}],
                 next=[{"label": "docker build .", "project": "barn", "of": None, "since": 5820, "why": "it needs 6G"}])
    said = hosts.render(r("agent@pc", room=room), {"host": "pc", "user": "agent"}, answer("uptime=1d 2h")).splitlines()
    assert "  heavy now: make test of lamp-hub, for 10 min, 3G held" in said
    assert "  heavy next: docker build . of barn, for 3 min: it needs 6G" in said
    assert "  workers: 0 running here; pc has room for a worker" in said
