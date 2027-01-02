"""A hub started once the one before it is gone: what it shows from the read that one kept in --state, before it has read
a unit itself."""

import gzip
import json
import os

import pytest

import fakes
from fakes import InProcess, Reads, page
from hub_checks import NOVICE, ORCHESTRATOR, SPIKER, STRANGER, WORKER, iso, line, transcript_of, written
from hub.session.ownership import RELEASE

ENDS, RESUMED, BLOCKED, STAYS, BEGINS = ORCHESTRATOR, WORKER, SPIKER, STRANGER, NOVICE


@pytest.fixture
def rail(w: InProcess) -> list[dict]:
    """The rail as the hub kept it, a minute before it went: three sessions running idle, one ended, each with a question open."""
    for session in (ENDS, RESUMED, BLOCKED, STAYS):
        asks = w.home / ".claude/session-pages" / session
        page(asks / "index.html")
        page(asks / "session.md", f"---\nsession: x\n---\n\n# {session[:4]}\n")
        w.turn_record(asks, 1, "Which way", questions=("Q1",))
        written(transcript_of(w, session), fakes.transcript(session, w.home, {**fakes.TURN_END, "timestamp": iso(1e9)}))
        w.registered(session, cwd=w.home)
    w.rail()
    w.ended(RESUMED)
    kept = w.rail()
    w.hub.units.keep_read(None)
    w.clock.tick(60)
    return kept


def started(w: InProcess):
    """The hub started anew, its units not read yet."""
    hub = w.loaded(w.hub.kept.state)
    hub.units.take_up()
    return hub


def test_the_first_rail_is_the_one_the_hub_before_kept_and_reads_no_unit(w: InProcess, rail: list[dict]) -> None:
    hub = started(w)
    with Reads(hub) as reads:
        assert hub.units.hub_view()["units"] == rail
        assert hub.units.unit_read(STAYS)["title"] == "cccc"
    assert reads == []


def test_the_first_rail_has_each_session_as_the_registry_has_it_now(w: InProcess, rail: list[dict]) -> None:
    w.ended(ENDS)
    written(transcript_of(w, RESUMED), line(type="api-request", sessionId=RESUMED, id="r", timestamp=iso(1e9 + 1), querySource="repl_main_thread"))
    w.registered(RESUMED, "busy", tmux="m:@2.%2", name="back", cwd=w.home)
    w.registered(BLOCKED, "waiting", waiting_for="permission prompt", tmux="m:@1.%1", cwd=w.home)
    w.registered(STAYS, at=w.clock.now - 60, name="moved", cwd=w.home)
    w.registered(BEGINS, cwd=w.home)
    hub = started(w)
    assert hub.units.stale, "started from the read that was kept, which it would let go of, and read everything, where it fails on one"
    # but for what only the read of its page and its transcript says of a session come back: what it asks, and what a close would cut off
    said = lambda view: {u["unit"]: {k: v for k, v in u.items() if u["unit"] != RESUMED or k not in ("asks", "runs")} for u in view["units"]}
    first = said(hub.units.hub_view())
    assert {s: first[s]["state"] for s in (ENDS, RESUMED, BLOCKED, STAYS)} == {ENDS: "ended", RESUMED: "busy", BLOCKED: "waiting", STAYS: "idle"}
    assert [bool(first[s]["asks"]) for s in (ENDS, STAYS)] == [False, True], "an ended session's question waits on no one"
    hub.units.read_anew()
    anew = said(hub.units.hub_view())
    changed = {(s, k) for s in first for k in first[s] if first[s][k] != anew[s][k]}
    assert changed == set(), "and reading each unit anew changes nothing of it"


@pytest.mark.parametrize("seen", [True, False], ids=["the hub had read it", "no hub had"])
def test_a_session_opened_after_the_read_was_kept_is_in_the_first_answer(w: InProcess, rail: list[dict], seen: bool) -> None:
    w.registered(BEGINS, cwd=w.home)
    if seen:
        w.rail()
        os.utime(w.hub.kept.state_file(BEGINS), (w.clock.now,) * 2)
    hub = started(w)
    with Reads(hub) as reads:
        _, index, _, _ = hub.units.serve_hub()
    assert ({u["unit"] for u in index["units"]}, reads) == ({u["unit"] for u in rail} | {BEGINS}, [BEGINS])


def test_a_page_opened_after_the_read_was_kept_is_in_the_first_answer(w: InProcess, rail: list[dict]) -> None:
    opened = page(w.home / "since.html")
    w.opened(opened, STAYS)
    os.utime(w.hub.kept.state_file(STAYS), (w.clock.now,) * 2)
    hub = started(w)
    with Reads(hub) as reads:
        hub.units.serve_hub()
        shown = hub.units.serve_unit(STAYS)
    assert (str(opened) in [m.get("path") for m in shown["members"]], reads) == (True, [STAYS])


def test_a_session_changed_while_no_hub_ran_leaves_the_kept_rail_the_first_one(w: InProcess, rail: list[dict]) -> None:
    w.registered(ENDS, "shell", cwd=w.home)
    assert w.view(ENDS)["runs"]
    w.hub.units.keep_read(None)
    w.registered(ENDS, cwd=w.home)
    w.registered(STAYS, name="moved", cwd=w.home)
    hub = started(w)
    with Reads(hub) as reads:
        shown = {u["unit"]: u for u in hub.units.hub_view()["units"]}
    assert (shown[STAYS]["short"], shown[ENDS]["runs"], reads) == ("moved", [], [])


def test_a_session_that_ends_as_the_hub_starts_is_shown_ended_from_its_first_read(w: InProcess, rail: list[dict]) -> None:
    hub = started(w)
    w.ended(BLOCKED)
    hub.units.read_hub()
    assert {u["unit"]: u["state"] for u in hub.units.hub_view()["units"]}[BLOCKED] == "ended"


def test_a_unit_marked_after_the_read_was_kept_is_the_first_read_anew(w: InProcess, rail: list[dict]) -> None:
    w.hub.kept.mark("pin", {"unit": STAYS, "place": 2})
    os.utime(w.hub.kept.state_file(STAYS), (w.clock.now,) * 2)
    assert started(w).units.unit_read(STAYS)["pinned"]["place"] == 2, "asked for alone, before that"
    hub = started(w)
    hub.units.read_hub()
    assert {u["unit"]: u for u in hub.units.hub_view()["units"]}[STAYS]["pinned"]["place"] == 2


def rewrite_kept(kept, change) -> None:
    held = json.loads(gzip.decompress(kept.read_bytes()))
    change(held)
    kept.write_bytes(gzip.compress(json.dumps(held).encode()))


def unit_of(held: dict, key: str) -> dict:
    return next(u for u in held["read"][0]["units"] if u["unit"] == key)


def replace_unit(held: dict, key: str, value: object) -> None:
    units = held["read"][0]["units"]
    units[next(i for i, u in enumerate(units) if u["unit"] == key)] = value


@pytest.mark.parametrize("damage", [lambda kept: kept.unlink(), lambda kept: kept.write_bytes(kept.read_bytes()[:-40]), lambda kept: kept.write_bytes(b""),
                                    lambda kept: rewrite_kept(kept, lambda held: held.update(version=0)),
                                    lambda kept: rewrite_kept(kept, lambda held: held["read"][0].update(units="bad"))],
                         ids=["missing", "torn", "empty", "of another version", "malformed units"])
def test_without_a_whole_read_of_its_own_version_the_hub_reads_every_unit_first(w: InProcess, rail: list[dict], damage) -> None:
    damage(w.hub.units.kept_read_file())
    hub = started(w)
    with Reads(hub) as reads:
        assert hub.units.hub_view()["units"] == rail
    assert sorted(set(reads)) == sorted(u["unit"] for u in rail)


@pytest.mark.parametrize(("damage", "named"), [
    (lambda held: unit_of(held, BLOCKED).pop("context"), BLOCKED),
    (lambda held: held["read"][1].pop(BLOCKED), BLOCKED),
    (lambda held: held["read"][1].update({BLOCKED: 123}), BLOCKED),
    (lambda held: unit_of(held, BLOCKED).update(started="yesterday"), BLOCKED),
    (lambda held: unit_of(held, BLOCKED).update(started=True), BLOCKED),
    (lambda held: unit_of(held, BLOCKED).update(pinned={"place": "1", "at": 0}), BLOCKED),
    (lambda held: unit_of(held, BLOCKED).update(pages=["not-a-page"]), BLOCKED),
    (lambda held: replace_unit(held, BLOCKED, {"unit": BLOCKED}), BLOCKED),
    (lambda held: replace_unit(held, BLOCKED, None), "#"),
    (lambda held: replace_unit(held, BLOCKED, {"unit": ""}), "#"),
], ids=["lacks context", "lacks details", "digest of another type", "started of another type", "bool as number",
        "bad pinned", "bad pages element", "cut off", "non-dict", "empty key"])
def test_one_bad_unit_in_the_kept_read_costs_only_that_unit(
        w: InProcess, rail: list[dict], capsys: pytest.CaptureFixture[str], damage, named: str) -> None:
    rewrite_kept(w.hub.units.kept_read_file(), damage)
    hub = started(w)
    err = capsys.readouterr().err
    assert "starting from nothing" not in err and named in err
    with Reads(hub) as reads:
        first = hub.units.hub_view()["units"]
    assert (first, reads) == (rail, [BLOCKED])
    with Reads(hub) as reads:
        assert hub.units.hub_view()["units"] == rail
    assert reads == []
    hub.units.read_anew()
    assert hub.units.hub_view()["units"] == rail


def test_each_bad_unit_is_named_in_the_log_and_read_before_the_first_answer(
        w: InProcess, rail: list[dict], capsys: pytest.CaptureFixture[str]) -> None:
    w.hub.kept.mark("pin", {"unit": STAYS, "place": 2})
    w.rail()
    w.hub.units.keep_read(None)
    w.clock.tick(60)
    w.ended(ENDS)
    rewrite_kept(w.hub.units.kept_read_file(), lambda held: (unit_of(held, ENDS).pop("context"), unit_of(held, BLOCKED).update(visited="never")))
    hub = started(w)
    err = capsys.readouterr().err
    assert "starting from nothing" not in err and ENDS in err and BLOCKED in err
    with Reads(hub) as reads:
        first = {u["unit"]: u for u in hub.units.hub_view()["units"]}
    assert (set(first), sorted(reads)) == ({ENDS, RESUMED, BLOCKED, STAYS}, sorted([ENDS, BLOCKED]))
    assert (first[STAYS]["pinned"]["place"], first[ENDS]["state"], first[BLOCKED]["title"]) == (2, "ended", "dddd")
    with Reads(hub) as reads:
        assert {u["unit"] for u in hub.units.hub_view()["units"]} == {ENDS, RESUMED, BLOCKED, STAYS}
    assert reads == []


def test_every_unit_bad_in_the_kept_read_reads_every_unit_first(
        w: InProcess, rail: list[dict], capsys: pytest.CaptureFixture[str]) -> None:
    rewrite_kept(w.hub.units.kept_read_file(), lambda held: [u.pop("context") for u in held["read"][0]["units"]])
    hub = started(w)
    err = capsys.readouterr().err
    assert "starting from nothing" not in err and all(u["unit"] in err for u in rail)
    with Reads(hub) as reads:
        assert hub.units.hub_view()["units"] == rail
    assert sorted(set(reads)) == sorted(u["unit"] for u in rail)


def test_a_read_is_written_once_for_each_change(w: InProcess, rail: list[dict]) -> None:
    file, hub = w.hub.units.kept_read_file(), w.hub
    kept = hub.units.keep_read(None)
    file.unlink()
    w.rail()
    assert hub.units.keep_read(kept) is kept and not file.exists(), "read again, and nothing changed"
    w.ended(STAYS)
    w.rail()
    assert (after := hub.units.keep_read(kept)) is not kept and file.exists()
    hub.queue.life.update(items=[{"id": "calendar:one"}])
    hub.units.keep_read(after)
    assert started(w).queue.life["items"] == [{"id": "calendar:one"}]


def test_the_life_items_outlive_a_kept_read_of_another_version(w: InProcess, rail: list[dict]) -> None:
    life = {"items": [{"id": "followup:Pay the rent"}], "failed": [], "at": 5}
    w.hub.queue.life.update(life)
    w.hub.units.keep_read(None)
    rewrite_kept(w.hub.units.kept_read_file(), lambda held: held.update(version=0))
    hub = started(w)
    assert (hub.units.last, hub.queue.life) == (None, life)


def test_a_release_of_every_session_goes_by_what_is_released_now(w: InProcess, rail: list[dict]) -> None:
    for session in (ENDS, BLOCKED, STAYS):
        w.ended(session)
    (w.home / ".claude/session-pages" / BLOCKED / "index.html").unlink()  # with no page, its unit goes with its session
    path = transcript_of(w, ENDS)
    page(path.with_name(f"{ENDS}{RELEASE}"), json.dumps({"to": "elsewhere", "at": w.clock.now, "from": w.hub.sources.host}))
    hub = started(w)
    status, said = hub.moves.release({"to": "laptop"}, hub.units.units_as)
    assert (status, {r["unit"] for r in said["released"]}, said["refused"]) == (200, {RESUMED, STAYS}, [])


def test_what_was_only_kept_is_not_kept_again(w: InProcess, rail: list[dict]) -> None:
    hub = started(w)
    hub.units.kept_read_file().unlink()
    assert hub.units.keep_read(None) is None and not hub.units.kept_read_file().exists()
    hub.units.read_anew()
    assert hub.units.keep_read(None) is not None and hub.units.kept_read_file().exists()


def test_a_unit_whose_state_went_while_no_hub_ran_is_not_shown(w: InProcess, rail: list[dict]) -> None:
    w.hub.kept.state_file(ENDS).unlink()
    assert ENDS not in {u["unit"] for u in started(w).units.hub_view()["units"]}
