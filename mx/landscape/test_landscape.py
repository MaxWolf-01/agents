"""The drawing of the landscape, on trackers and sessions made for each check.

One seam: `draw_landscape.drawing`, given what the hub asks, the last drawing and the threads' names; and the command's `main` over it.
The oracle is the command's --help and the ticket the-work-as-a-graph.
"""

import io
import json
import math
import os
import random
from argparse import Namespace
from collections.abc import Iterable
from pathlib import Path

import pytest

import draw_landscape
import employers
import ticket_files
from draw_landscape import drawing

NOW = 1_800_000_000.0
SUBJECTS = {
    "backups": "restic snapshot retention bucket encrypt restore prune repository".split(),
    "typing": "keyboard layout chord modifier latch keymap firmware debounce".split(),
    "voices": "phoneme waveform vocoder pitch speaker prosody mel spectrogram".split(),
}


class World:
    """Repos under a scratch home, the sessions open on them, and what git would say of each tracker."""

    def __init__(self, home: Path):
        self.home, self.logs, self.units, self.judged = home, {}, [], {}

    def tracker(self, repo: str) -> Path:
        agent = self.home / repo / "agent"
        if agent not in self.logs:
            (agent / "tickets").mkdir(parents=True)
            self.logs[agent] = ""
            self.units.append(unit(f"board-of-{repo}", board="/f" + str(agent / "board.html"), title=""))
        return agent

    def asked(self, agent: Path) -> tuple[ticket_files.Tracker, str]:
        tickets = agent / "tickets"
        return ticket_files.indexed(tickets, {path: path.read_text() for path in sorted(tickets.glob("*.md"))}), self.logs[agent]

    def ticket(self, repo: str, slug: str, says: str = "", days: Iterable[int] = (3,), **meta: object) -> str:
        """An unfinished ticket, committed that many days ago each; its id."""
        agent = self.tracker(repo)
        held = {"status": "open", "priority": 2, "size": "S", **meta}
        front = "".join(f"{k.replace('_', '-')}: {v}\n" for k, v in held.items())
        (agent / "tickets" / f"{slug}.md").write_text(f"---\n{front}---\n\n# About {slug}\n\n## Brief\n\n{says or slug}\n")
        self.logs[agent] += "".join(f"\x1e{NOW - day * 86400:.0f}\n\ntickets/{slug}.md\n" for day in sorted(days, reverse=True))
        return f"{repo}:{slug}"

    def session(self, key: str, plan: str = "", **has: object) -> str:
        page = self.home / "pages" / key
        page.mkdir(parents=True)
        (page / "plan").write_text(plan)
        self.units.append(unit(key, page=str(page), session=key, **has))
        return key

    def drawn(self, last: dict | None = None, names: dict | None = None) -> dict:
        # what the hub reads back is JSON, so a second drawing starts from that
        return json.loads(json.dumps(drawing({"units": self.units, "judged": self.judged}, last or {}, names or {}, NOW)))


def unit(key: str, **has: object) -> dict:
    return {"unit": key, "session": None, "title": f"Session {key}", "state": "idle", "dismissed": 0, "board": None, "page": "", "asks": [], "worked_on": [],
            "repo": "lamp", "project": "lamp", "account": "", "cwd": "", "status_line": "", "started": NOW - 5000, "last": NOW - 100, **has}


def asks(handle: str, headline: str = "Which?") -> dict:
    return {"handle": handle, "headline": headline, "detail": "", "links": []}


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path)
    monkeypatch.setattr(draw_landscape, "asked_of_git", made.asked)
    monkeypatch.setattr(employers, "PROFILES", tmp_path / "profiles.json")
    monkeypatch.setattr(employers, "WORK", tmp_path / "work")
    monkeypatch.setenv("MODEL_RUNS_LOG", str(tmp_path / "runs.jsonl"))
    return made


def by_subject(world: World, each: int = 12) -> dict[str, set[str]]:
    """`each` tickets a subject, whose texts share its words alone; the ids of each subject's."""
    rng = random.Random(7)
    return {name: {world.ticket("lamp", f"{name}-number-{n}", " ".join(rng.choices(words, k=30))) for n in range(each)} for name, words in SUBJECTS.items()}


def things(drawn: dict) -> dict[str, dict]:
    return {x["id"]: x for x in drawn["things"]}


def ties(drawn: dict, kind: str) -> set[tuple[str, str]]:
    return {(e["a"], e["b"]) for e in drawn["edges"] if e["k"] == kind}


def far(a: dict, b: dict) -> float:
    return math.dist(a["at"], b["at"])


def test_every_unfinished_ticket_and_open_session_is_on_it_and_nothing_else(world: World) -> None:
    kept = {world.ticket("lamp", "still-to-do", priority=1, size="L"), world.ticket("desk", "being-built", status="review"),
            world.ticket("desk", "an-idea-of-it", status="proposed"), world.session("s1", title="fix-the-db")}
    world.ticket("lamp", "long-since-done", status="done")
    world.session("ended", state="ended")
    world.session("aside", dismissed=NOW)
    world.session("nameless", title="lamp-the-bulb-3f")
    world.session("1a2b3c4d-5e6f", title="session 1a2b3c4d")
    drawn = world.drawn()
    assert set(things(drawn)) == kept
    assert not {e[end] for e in drawn["edges"] for end in "ab"} - kept
    told = {id: (x["p"], x["size"], x["yours"], x["state"]) for id, x in things(drawn).items() if x["kind"] == "ticket"}
    assert told["lamp:still-to-do"] == (1, "L", False, "open") and told["desk:being-built"] == (2, "S", True, "review")


@pytest.mark.parametrize(("has", "yours"), [({}, False), ({"state": "waiting"}, True), ({"asks": [asks("Q1")]}, True)])
def test_a_session_waits_on_the_user_where_it_asked_or_is_blocked_at_a_prompt(world: World, has: dict, yours: bool) -> None:
    world.session("s1", **has)
    assert things(world.drawn())["s1"]["yours"] is yours


def test_what_is_an_employers_is_not_on_it(world: World) -> None:
    (world.home / "profiles.json").write_text(json.dumps({"default": "me", "profiles": {
        "me": {"dir": str(world.home / ".me")}, "acme": {"dir": str(world.home / ".acme"), "paths": [str(world.home / "theirs")]}}}))
    world.ticket("theirs", "their-secret-thing")
    world.session("s1", repo="theirs", project="theirs")
    world.session("s2", title="Slides for Acme")
    world.session("on-their-account", repo="", project="shop", account=str(world.home / ".acme"))
    world.session("in-their-directory", repo="", project="shop", cwd=str(world.home / "theirs/shop"))
    kept = {world.ticket("lamp", "still-to-do"), world.session("s3")}
    assert set(things(world.drawn())) == kept


def test_tickets_are_tied_by_what_waits_what_is_part_and_what_a_text_names(world: World) -> None:
    first, whole = world.ticket("lamp", "lay-the-first-wire"), world.ticket("lamp", "the-whole-lamp")
    second = world.ticket("lamp", "screw-in-the-bulb", "After lay-the-first-wire, as fit-the-desk-leg has it.", blocked_by="[lay-the-first-wire]", parent="the-whole-lamp")
    named = world.ticket("desk", "fit-the-desk-leg")
    drawn = world.drawn()
    assert (ties(drawn, "waits"), ties(drawn, "part"), ties(drawn, "names")) == ({(first, second)}, {(whole, second)}, {(first, second), (named, second)})


def test_a_question_holds_up_the_steps_and_tickets_that_wait_on_it_and_lends_them_its_urgency(world: World) -> None:
    held, free = world.ticket("lamp", "screw-in-the-bulb"), world.ticket("lamp", "paint-the-lamp-red")
    plan = "wait Buy a bulb | waits Q1\nwait Build screw-in-the-bulb | waits Q1\ndone Ask around | waits Q1\nnext Tidy up\n"
    world.session("s1", plan, asks=[asks("Q1", "Warm or cold light?"), asks("paint-the-lamp-red D1")], worked_on=["paint-the-lamp-red"])
    world.judged["s1/Q1"] = {"urgent": 3, "why": "the shop closes"}
    drawn, on_it = world.drawn(), "s1/paint-the-lamp-red D1"
    on = things(drawn)
    assert (ties(drawn, "asks"), ties(drawn, "holds")) == ({("s1", "s1/Q1"), ("s1", on_it)}, {("s1", free)})
    assert ties(drawn, "waits") == {("s1/Q1", "s1#0"), ("s1/Q1", held), (on_it, free)}, "a question on a ticket names it in its handle"
    assert set(on) == {held, free, "s1", "s1/Q1", on_it, "s1#0"}, "a step that waits on nothing asked is not on it"
    assert (on["s1#0"]["t"], on["s1/Q1"]["why"]) == ("Buy a bulb", "the shop closes")
    assert (on[held]["u"], on[free]["u"], on["s1"]["u"]) == (3, None, 3)


def test_a_ticket_shows_its_own_grade_and_why_or_the_urgency_of_a_question_that_presses_more(world: World) -> None:
    quiet, held = world.ticket("lamp", "paint-the-lamp-red", status="proposed"), world.ticket("lamp", "screw-in-the-bulb")
    world.session("s1", asks=[asks("screw-in-the-bulb D1")])
    world.judged |= {f"ticket/{quiet}": {"urgent": 0, "important": 1, "why": "nobody sees it"}, f"ticket/{held}": {"urgent": 1, "important": 2, "why": "it is dark"},
                     "s1/screw-in-the-bulb D1": {"urgent": 3, "important": 3, "why": "the shop closes"}}
    on = things(world.drawn())
    assert [(on[t]["u"], on[t]["i"], on[t]["why"]) for t in (quiet, held)] == [(0, 1, "nobody sees it"), (3, 2, "it is dark")]


def test_a_question_links_the_files_it_names_that_are_there(world: World) -> None:
    there = world.home / "a lamp.html"
    there.write_text("")
    links = [{"text": "it", "href": there.as_uri()}, {"text": "gone", "href": f"{there.as_uri()}.gone"}, {"text": "web", "href": "https://example.org"}]
    world.session("s1", asks=[{**asks("Q1"), "links": links}])
    assert things(world.drawn())["s1/Q1"]["links"] == [["it", "/f" + str(there).replace(" ", "%20")]]


def test_a_ticket_tells_when_it_was_worked_on_and_what_its_runs_took(world: World) -> None:
    one = world.ticket("lamp", "screw-in-the-bulb", days=(9, 2))
    world.logs[world.tracker("lamp")] += f"\x1e{NOW - 86400:.0f}\n\n" + "".join(f"tickets/{n}.md\n" for n in ["screw-in-the-bulb", *range(20)])  # a sweep
    ran = {"repo": "lamp", "ticket": "screw-in-the-bulb", "at": "2027-01-15T05:30:00Z", "duration_s": 5400, "cost_usd": 2.5}  # its start; it ended an hour before NOW
    (world.home / "runs.jsonl").write_text("".join(json.dumps(run) + "\n" for run in (ran, {**ran, "ticket": ""}, {**ran, "ticket": None}, {**ran, "ticket": "another-one-entirely"})) + json.dumps(ran)[:40] + "\n")  # and one a kill cut off
    x = things(world.drawn())[one]
    assert (x["born"], x["touched"], x["hours"], x["usd"], x["ran"]) == (NOW - 9 * 86400, NOW - 3600, 1.5, 2.5, [[6, 1.5]])
    assert x["acts"] == [*range(6, 16), 2 * 144, 9 * 144], "ten-minute stretches: the run's, and the two commits' that swept nothing"


def test_a_ticket_holds_its_open_questions_and_links_what_was_made_of_it(world: World) -> None:
    one = world.ticket("lamp", "screw-in-the-bulb", "A bulb.\n\n## Questions\n\n- [D1] **Warm or cold?** Either fits.", status="review")
    agent = world.tracker("lamp")
    made = [agent / "show/screw-in-the-bulb/index.html", agent / "diffviews/screw-in-the-bulb.html"]
    for path in made:
        path.parent.mkdir(parents=True)
        path.write_text("")
    x = things(world.drawn())[one]
    assert x["q"] == ["Warm or cold?"]
    assert x["links"] == [["what it made", f"/f{made[0]}"], ["the code", f"/f{made[1]}"], ["the ticket", f"/f{agent}/tickets/screw-in-the-bulb.md"]]


def test_a_session_tells_when_it_answered(world: World) -> None:
    turn = world.home / "pages" / world.session("s1") / "turns" / "1.md"
    turn.parent.mkdir()
    turn.write_text("")
    os.utime(turn, (NOW - 1300, NOW - 1300))
    assert things(world.drawn())["s1"]["acts"] == [2]


def test_what_is_about_the_same_lies_together_and_no_two_lie_on_one_another(world: World) -> None:
    subjects = by_subject(world)
    drawn = world.drawn()
    on = things(drawn)
    threads = [{on[id]["thread"] for id in ids} for ids in subjects.values()]
    assert [len(t) for t in threads] == [1, 1, 1] and len(set.union(*threads)) == 3
    for name, ids in subjects.items():
        k = on[min(ids)]["thread"]
        assert set(drawn["threads"][k].split(", ")) <= set(SUBJECTS[name]) and k in drawn["unnamed"]
    nearest = {id: min((far(on[id], on[other]), other) for other in on if other != id) for id in on}
    assert min(d for d, _ in nearest.values()) > 10
    assert all(any({id, other} <= ids for ids in subjects.values()) for id, (_, other) in nearest.items())


def test_a_thing_tied_to_others_lies_by_them_whatever_its_words(world: World) -> None:
    subjects = by_subject(world)
    alone = world.ticket("lamp", "zebra-quagga-okapi", "zebra quagga okapi", blocked_by=f"[{', '.join(sorted(id.partition(':')[2] for id in subjects['typing'])[:4])}]")
    on = things(world.drawn())
    mean = {name: sum(far(on[alone], on[id]) for id in ids) / len(ids) for name, ids in subjects.items()}
    assert min(mean, key=mean.__getitem__) == "typing"


def test_a_drawing_after_another_leaves_things_where_they_were(world: World) -> None:
    subjects = by_subject(world)
    first = world.drawn()
    new = [world.ticket("lamp", f"voices-that-are-new-{n}", " ".join(SUBJECTS["voices"] * 3)) for n in range(3)]
    before, after = things(first), things(world.drawn(last=first))
    wide = max(far(a, b) for a in before.values() for b in before.values())
    assert max(far(before[id], after[id]) for id in before) < wide / 10
    apart = {name: sum(far(after[a], after[b]) for a in new for b in ids) for name, ids in subjects.items()}
    assert min(apart, key=apart.__getitem__) == "voices", "a new thing lies among what it is about"


@pytest.mark.parametrize("last", [{"at": 1, "things": [{"id": "lamp:one-of-them", "at": [0, 0], "thread": 0}]}, {"threads": ["Light"], "things": [{"id": "lamp:one-of-them", "at": "0,0", "thread": 0}]},
                                  {"threads": ["Light"], "things": [{"id": "lamp:one-of-them", "at": [0, 0], "thread": 4}]}])
def test_a_last_drawing_of_another_shape_counts_as_none(world: World, last: dict) -> None:
    world.ticket("lamp", "one-of-them")
    assert world.drawn(last) == world.drawn()


def test_a_thread_has_the_name_given_to_its_members_and_keeps_it_as_they_change(world: World) -> None:
    subjects = by_subject(world)
    names = {"Speech": sorted(subjects["voices"]), "Of nothing here": ["lamp:gone-since-long"]}
    first = world.drawn(names=names)
    k = things(first)[min(subjects["voices"])]["thread"]
    assert first["threads"][k] == "Speech" and k not in first["unnamed"] and "Of nothing here" not in first["threads"]
    # the file still lists the ones it was given, and the thread has since moved past them
    for id in sorted(subjects["voices"])[:9]:
        (world.tracker("lamp") / "tickets" / f"{id.partition(':')[2]}.md").unlink()
    for n in range(4):
        world.ticket("lamp", f"voices-that-are-new-{n}", " ".join(SUBJECTS["voices"] * 3))
    left = world.drawn(last={**first, "things": [x for x in first["things"] if x["id"] not in sorted(subjects["voices"])[:9]]}, names=names)
    assert left["threads"][things(left)["lamp:voices-that-are-new-1"]["thread"]] == "Speech"


def test_a_tracker_no_reader_takes_is_told_and_the_others_are_drawn(world: World) -> None:
    kept = world.ticket("lamp", "still-to-do")
    world.ticket("desk", "being-built", colour="red")
    drawn = world.drawn()
    assert (set(things(drawn)), [*drawn["unread"]], "`colour` is no ticket field" in drawn["unread"]["desk"]) == ({kept}, ["desk"], True)


def test_with_nothing_under_way_there_is_an_empty_drawing(world: World) -> None:
    assert world.drawn() == {"at": NOW, "things": [], "edges": [], "threads": [], "unnamed": [], "unread": {}}


def test_the_command_draws_what_it_is_handed_from_the_last_drawing_and_the_names(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    one = world.ticket("lamp", "screw-in-the-bulb")
    (last := world.home / "last.json").write_text(json.dumps({"threads": ["Light"], "things": [{"id": one, "at": [900, 0], "thread": 0}]}))
    (names := world.home / "names.json").write_text(json.dumps({"Light": ["lamp:done-since"]}))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"units": world.units, "judged": {}})))
    draw_landscape.main(Namespace(last=last, names=names), map)
    assert json.loads(capsys.readouterr().out)["threads"] == ["Light"], "the file names the thread, and the last drawing says who is in it now"
