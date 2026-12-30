"""Which sessions the hub makes a unit of, lists in its search, and types a reload into."""

import json
import os
import subprocess
from pathlib import Path

import pytest

import fakes
from check import bin_module
from fakes import InProcess, page, recorded, served
from hub_checks import NOVICE, ORCHESTRATOR, SPIKER, TREE, WORKER, line, titled, transcript_of, values, written
from hub.session.ownership import USER

# --- every session running on the host is a unit from its start


def test_a_session_started_in_a_terminal_is_a_unit_at_once(w: InProcess) -> None:
    alpha = w.repo("alpha", TREE)
    w.registered(ORCHESTRATOR, cwd=alpha / "agent/show", kind="interactive")
    w.registered(NOVICE, cwd=w.home)
    unit = w.view(ORCHESTRATOR)
    assert unit["number"] is not None and unit["session_page"]["url"] == f"/pages/{ORCHESTRATOR}"
    assert values(unit, "tree", "state", "project") == ("map-columns", "idle", "alpha"), "under the tree of the repo it works in"
    assert values(w.view(NOVICE), "tree", "project") == (None, "home"), "in no repo with a tracker, the directory it runs in"


def test_a_dispatched_workers_session_is_no_unit_nor_is_one_nobody_types_into(w: InProcess) -> None:
    w.worker(WORKER, cwd=w.home)
    w.registered(SPIKER, cwd=w.home, kind="sdk-py")
    assert w.rail() == []


def test_an_ended_session_keeps_its_unit_only_where_its_page_was_rendered(w: InProcess) -> None:
    for session in (ORCHESTRATOR, NOVICE):
        w.registered(session, cwd=w.home)
    rendered = page(w.home / ".claude/session-pages" / NOVICE / "index.html")
    assert w.view(NOVICE)["session_page"]["url"] == served(rendered.resolve()), "it takes its stand-in's place"
    for session in (ORCHESTRATOR, NOVICE):
        w.ended(session)
    assert (w.view(ORCHESTRATOR), w.view(NOVICE)["state"]) == (None, "ended")


def test_a_killed_session_shows_when_it_died_and_of_what_until_it_is_resumed(w: InProcess) -> None:
    alpha = w.repo("alpha", TREE)
    w.registered(ORCHESTRATOR, cwd=alpha)
    assert w.view(ORCHESTRATOR)["killed"] is None
    w.ended(ORCHESTRATOR)
    assert w.view(ORCHESTRATOR) is None, "it opened no page"
    w.killed(ORCHESTRATOR, at=w.clock.now - 60, cause="the machine ran out of memory", cwd=alpha)
    unit = w.view(ORCHESTRATOR)
    assert values(unit, "state", "number", "killed") == ("ended", None, {"at": w.clock.now - 60, "cause": "the machine ran out of memory"})
    assert unit["members"][0]["tracker"] == str(alpha / "agent/tickets"), "under the tracker of the repo it worked in"
    w.killed(ORCHESTRATOR, cause="exited with error 3")
    assert w.view(ORCHESTRATOR)["killed"]["cause"] == "exited with error 3"
    w.registered(ORCHESTRATOR, cwd=alpha)  # before the service has heard of it
    assert values(w.view(ORCHESTRATOR), "state", "killed") == ("idle", None)


def test_a_session_that_closed_unexpectedly_is_an_ordinary_ended_one_once_it_is_marked_read(w: InProcess) -> None:
    w.opened(page(w.home / "show/old/index.html"), NOVICE)
    for session in (ORCHESTRATOR, NOVICE):
        w.killed(session)
    assert w.hub.panes.set_aside({"unit": NOVICE})[0] == w.hub.kept.mark("recall", {"unit": NOVICE})[0] == 200
    assert w.view(NOVICE)["killed"] and w.view(ORCHESTRATOR)["killed"], "setting one aside is no reading of it"
    for _ in range(2):  # another tab may have marked it already
        assert w.hub.sources.mark_read({"unit": NOVICE}) == (200, {"ok": True, "at": w.clock.now})
    assert values(w.view(NOVICE), "state", "killed", "dismissed") == ("ended", None, False)
    assert w.view(ORCHESTRATOR)["killed"]


def test_marking_read_takes_away_no_file_but_a_record_of_theirs(w: InProcess) -> None:
    other = page(w.home / ".local/state/mx/other.json", "{}")
    w.killed(NOVICE)
    w.hub.sources.mark_read({"unit": "../other"})
    assert other.exists()


def test_a_host_that_has_a_unit_for_what_records_the_killed_and_does_not_run_it_says_so(w: InProcess) -> None:
    missed = lambda: w.hub.units.hub_view()["kills_missed"]
    keeps = w.home / ".local/state/mx/watched-sessions.json"
    assert missed() is False, "no unit is installed"
    page(w.home / ".config/systemd/user/killed-sessions.service", "[Service]\n")
    assert missed() is True
    page(keeps, json.dumps({"pid": os.getpid(), "started": fakes.started()}))
    assert missed() is False
    page(keeps, json.dumps({"pid": fakes.NO_PROCESS, "started": "1"}))
    assert missed() is True


def test_a_killed_session_of_a_base_harness_the_hub_does_not_show_is_no_unit(w: InProcess) -> None:
    w.killed(NOVICE, harness="pi")
    assert w.rail() == []


# --- a session that a window has is gone to, not opened a second time


@pytest.fixture
def windows(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The panes a tmux client was put on, on a server where this test's process runs in %7. Nothing is started."""
    went: list[str] = []

    def tmux(command: str, *args: str) -> subprocess.CompletedProcess:
        if command == "switch-client":
            went.append(args[-1])
        said = {"list-clients": "9\t/dev/pts/1\t%1", "display-message": str(os.getpid())}.get(command, "")
        return subprocess.CompletedProcess(command, 0, said, "")

    monkeypatch.setattr(w.hub.panes, "tmux", tmux)
    monkeypatch.setattr(w.hub.starts, "launch", lambda *_: pytest.fail("a second window was opened"))
    written(transcript_of(w, NOVICE), line(type="user", cwd=str(w.home), sessionId=NOVICE, entrypoint="cli"))
    (w.home / ".claude-other/projects").mkdir(parents=True)
    return went


def opens(w: InProcess, session: str) -> dict[str, tuple[int, dict]]:
    """What each way of opening an ended context in a window answers."""
    return {"resumed": w.hub.moves.resume({"unit": session}), "moved to a profile": w.hub.moves.move_profile({"unit": session, "to": str(w.home / ".claude-other")}),
            "moved to a host": w.hub.moves.release({"unit": session, "to": "pc"}, w.hub.units.units_as)}


@pytest.mark.parametrize("harness", ["claude", "agy", "pi"])
def test_a_session_that_a_window_has_in_a_later_context_is_gone_to_whatever_program_runs_it(w: InProcess, windows: list[str], harness: str) -> None:
    recorded(w.home, "k7m4xffffffffff2", NOVICE, WORKER, harness=harness, pid=os.getpid(), pane="%7")
    for way, (_, answer) in opens(w, NOVICE).items():
        assert answer.get("went") == {"host": w.hub.sources.host, "unit": WORKER} and "tmux pane %7" in answer["open"], (way, answer)
        assert "ok" not in answer, "the status says it, which the tab would read from here instead"
    assert windows == ["%7"] * 3
    w.opened(page(w.home / "show/old/index.html", "<h1>old</h1>"), NOVICE)
    every = w.hub.moves.release({"to": "pc"}, w.hub.units.units_as)[1]["refused"]
    assert [r["error"] for r in every if r["unit"] == NOVICE] == [f"its session is open in a later context, {WORKER[:8]}"], every


def test_a_session_open_outside_tmux_is_shown_by_its_unit_or_said_to_be_there(w: InProcess, windows: list[str]) -> None:
    recorded(w.home, "k7m4xffffffffff2", NOVICE, WORKER, harness="pi", pid=os.getpid())
    for way, (status, answer) in opens(w, NOVICE).items():
        assert status == 409 and "open in another window" in answer["error"], (way, answer)
    w.registered(WORKER, cwd=w.home)
    recorded(w.home, "k7m4xffffffffff2", NOVICE, WORKER, pid=os.getpid())
    w.rail()
    assert {way: answer.get("went", {}).get("unit") for way, (_, answer) in opens(w, NOVICE).items()} == dict.fromkeys(opens(w, NOVICE), WORKER)
    assert windows == []


def test_a_session_that_went_on_on_another_host_is_shown_there_where_that_host_answers(w: InProcess, windows: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    copy = w.home / ".local/share/session-copies/pc" / USER
    recorded(w.home, "k7m4xffffffffff2", NOVICE)
    recorded(copy, "k7m4xffffffffff2", NOVICE, WORKER, moved_to="pc")
    pulled = copy.with_name(f"{USER}.pulled.json")
    page(pulled, json.dumps({"at": w.clock.now, "home": "/home/max"}))
    for way, (_, answer) in opens(w, NOVICE).items():
        assert answer.get("went") == {"host": "pc", "unit": WORKER}, (way, answer)
    w.opened(page(w.home / "show/old/index.html", "<h1>old</h1>"), NOVICE)
    assert [r["error"] for r in w.hub.moves.release({"to": "tower"}, w.hub.units.units_as)[1]["refused"]] == ["its session went on on pc"]
    page(pulled, json.dumps({"at": w.clock.now - 3600, "home": "/home/max"}))
    monkeypatch.setattr(w.hub.starts, "launch", lambda session, *_: (200, {"pane": f"a new one, on {session}"}))
    assert w.hub.moves.resume({"unit": NOVICE})[1]["pane"] == f"a new one, on {NOVICE}", "it goes on here"
    assert windows == []


def test_a_context_released_here_after_its_session_went_on_here_takes_nothing_from_the_session(w: InProcess, windows: list[str]) -> None:
    copy = w.home / ".local/share/session-copies/lamp" / USER
    transcript_of(w, NOVICE).unlink()
    released = page(copy / ".claude/projects/-alpha" / f"{NOVICE}.jsonl", line(type="user", cwd=str(w.home), sessionId=NOVICE, entrypoint="cli"))
    page(released.with_name(f"{NOVICE}.release.json"), json.dumps({"to": w.hub.sources.host, "at": w.clock.now, "from": "lamp", "unit": None}))
    page(copy.with_name(f"{USER}.pulled.json"), json.dumps({"at": w.clock.now, "home": "/home/max"}))
    recorded(copy, "k7m4xffffffffff2", NOVICE)
    recorded(w.home, "k7m4xffffffffff2", NOVICE, WORKER, pid=os.getpid(), pane="%7", moved_to="laptop")
    assert w.hub.moves.resume({"unit": NOVICE})[1].get("went") == {"host": w.hub.sources.host, "unit": WORKER}
    assert transcript_of(w, NOVICE, project="-alpha").exists(), "the context is here all the same"
    assert windows == ["%7"]


def test_a_tmux_that_does_not_answer_is_said_in_the_answer(w: InProcess, windows: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    recorded(w.home, "k7m4xffffffffff2", NOVICE, WORKER, pid=os.getpid(), pane="%7")
    monkeypatch.setattr(w.hub.panes, "tmux", lambda *_: (_ for _ in ()).throw(subprocess.TimeoutExpired("tmux", 10)))
    for way, (status, answer) in opens(w, NOVICE).items():
        assert status == 409 and "tmux: " in answer["error"], (way, answer)


# --- which sessions the hub types /reload-plugins into


class Reloads:
    """An interactive session, idle, under an account with no mx installed yet."""

    def __init__(self, w: InProcess):
        self.w, self.plugins = w, w.home / ".claude/plugins"
        w.registered(ORCHESTRATOR)

    def installed(self, version: str) -> None:
        page(self.plugins / "installed_plugins.json", json.dumps({"version": 2, "plugins": {"mx@MaxWolf-01": [{"scope": "user", "version": version}]}}))

    def runs(self, version: str) -> None:
        page(self.plugins / "data/mx-MaxWolf-01/sessions" / ORCHESTRATOR, version + "\n")

    def due(self, session: str = ORCHESTRATOR) -> str | None:
        return self.w.hub.handoff.reload_due(session, self.w.hub.sources.registry()[session])


@pytest.fixture
def reloads(w: InProcess) -> Reloads:
    return Reloads(w)


def test_a_session_is_due_a_reload_while_it_runs_an_older_mx_than_is_installed(reloads: Reloads) -> None:
    assert reloads.due() is None, "no mx is installed"
    reloads.installed("1.0.55")
    assert reloads.due() == "1.0.55", "a session that recorded no version is due"
    reloads.runs("1.0.54")
    assert reloads.due() == "1.0.55"
    reloads.installed("1.0.100")
    assert reloads.due() == "1.0.100", "versions compared as numbers"
    reloads.runs("1.0.100")
    assert reloads.due() is None


def test_a_session_is_due_a_version_once(reloads: Reloads) -> None:
    reloads.installed("1.0.55")
    reloads.runs("1.0.54")
    reloads.w.hub.handoff.reloaded[ORCHESTRATOR] = "1.0.55"
    assert reloads.due() is None
    reloads.installed("1.0.56")
    assert reloads.due() == "1.0.56"
    reloads.w.hub.handoff.reloaded[ORCHESTRATOR] = "1.0.56"
    page(reloads.w.home / ".claude/sessions" / f"{ORCHESTRATOR[:8]}.json", "")  # as Claude Code's in-place rewrite leaves it
    reloads.w.hub.handoff.reload_round()
    reloads.w.registered(ORCHESTRATOR)
    assert (reloads.w.hub.handoff.reloaded.get(ORCHESTRATOR), reloads.due()) == ("1.0.56", None), "kept through a registry file read mid-write"


@pytest.mark.parametrize(("registered", "due"), [
    ({"status": "busy"}, None), ({"status": "waiting"}, None), ({"status": "shell"}, "1.0.55"), ({"kind": "sdk-cli"}, None),
], ids=["busy", "waiting", "idle with a background shell", "no interactive session"])
def test_only_an_idle_interactive_session_is_due_one(reloads: Reloads, registered: dict, due: str | None) -> None:
    reloads.installed("1.0.55")
    reloads.w.registered(ORCHESTRATOR, **registered)
    assert reloads.due() == due


def test_a_dispatched_worker_is_due_none(reloads: Reloads) -> None:
    reloads.installed("1.0.55")
    reloads.w.worker(WORKER)
    assert reloads.due(WORKER) is None


def test_the_hub_types_into_tmuxs_default_server_on_its_default_state_alone(w: InProcess) -> None:
    default, other, named = (w.home / ".local/state/container-hub").resolve(), w.scratch / "preview-state", Path("/s")
    assert [bin_module("container-hub").tmux_server(state, socket) for state in (default, other) for socket in (None, named)] == [
        None, named, other / "tmux.sock", named]


# --- the search: what it lists of a host, read from its transcripts as Claude Code writes them


class Search:
    """alpha's sessions, each titled by Claude Code after its name here."""

    NAMES = ["renamed", "worker", "released", "paged", "committed", "helferline", "fork source", "growing"]

    def __init__(self, w: InProcess):
        self.w, alpha = w, w.repo("alpha", [])
        self.ids = {name: f"{n:08x}-0000-4000-8000-0000000000{n:02x}" for n, name in enumerate(self.NAMES, 0x51)}
        self.transcripts = {}
        for name, session in self.ids.items():
            self.transcripts[name] = transcript_of(w, session, ".claude-helferline" if name == "helferline" else ".claude")
            written(self.transcripts[name], self.first_line(session, alpha, "sdk-cli" if name == "worker" else "cli"),
                    titled("ai", f"the {name} one", session))
        renamed, paged = self.ids["renamed"], w.home / ".claude/session-pages" / self.ids["paged"]
        written(self.transcripts["renamed"], titled("custom", "renamed by the user", renamed), titled("ai", "the AI's later title", renamed))
        page(self.transcripts["released"].with_name(f"{self.ids['released']}.release.json"), json.dumps({"to": "elsewhere", "at": 1, "from": "here"}))
        page(paged / "session.md", "---\ndate: 2026-10-23\n---\n\n# Its session page's heading\n")
        self.page = page(paged / "index.html", "<!doctype html><h1>Its session page's heading</h1>")
        page(alpha / "agent/sessions" / self.ids["committed"] / "session.md", "# Committed into the agent repo\n")
        page(w.hub.kept.state / "fork-sources.json", json.dumps({self.ids["fork source"]: "pc"}))
        w.hub.search.SEARCH_READ = 60.0

    @staticmethod
    def first_line(session: str, cwd: Path, entry: str = "cli") -> str:
        return line(type="user", sessionId=session, cwd=str(cwd), entrypoint=entry, message={"content": "go"})

    def listed(self, hub=None) -> dict[str, str]:
        return {session: title for session, title, *_ in (hub or self.w.hub).search.own_sessions()["sessions"]}

    def restarted(self, reads_for: float):
        hub = self.w.loaded(self.w.hub.kept.state)
        hub.search.SEARCH_READ = reads_for
        return hub


@pytest.fixture
def search(w: InProcess) -> Search:
    return Search(w)


def test_the_search_lists_every_session_a_person_started_titled_as_its_unit_would_be(search: Search) -> None:
    """Of every account; a dispatched worker's left out, a session released to another host, and the copy a fork started
    from."""
    index = search.w.hub.search.own_sessions()
    claude, helferline = (str((search.w.home / account).resolve()) for account in (".claude", ".claude-helferline"))
    assert {s[0]: (s[1], index["accounts"][s[2]]) for s in index["sessions"]} == {
        search.ids["renamed"]: ("renamed by the user", claude), search.ids["paged"]: ("Its session page's heading", claude),
        search.ids["committed"]: ("Committed into the agent repo", claude), search.ids["helferline"]: ("the helferline one", helferline),
        search.ids["growing"]: ("the growing one", claude)}
    assert index["unread"] == 0


def test_a_session_is_called_by_the_start_of_its_id_in_every_context_and_found_by_what_it_was(search: Search) -> None:
    paged, renamed = search.ids["paged"], search.ids["renamed"]
    recorded(search.w.home, "k7m4xffffffffff2", paged, renamed, names=("Two banks", "Ledger import"), given_up="w2f9mffffffffff2")
    of_it = {"called": "k7m4", "names": ["Two banks", "Ledger import"], "ids": ["k7m4xffffffffff2", "k7m4", "w2f9mffffffffff2", "w2f9", paged, renamed]}
    assert search.w.hub.search.own_sessions()["records"] == {paged: of_it, renamed: of_it}
    assert [search.w.hub.units.unit_read(search.ids[name])["called"] for name in ("paged", "renamed", "growing")] == ["k7m4", "k7m4", ""]


def test_a_unit_names_the_session_that_started_its_own(search: Search) -> None:
    recorded(search.w.home, "h2p9xffffffffff2", "hypervisor-1", names=("hypervisor",))
    recorded(search.w.home, "k7m4xffffffffff2", search.ids["paged"], started_by="h2p9xffffffffff2")
    recorded(search.w.home, "w2f9mffffffffff2", search.ids["renamed"], started_by="gone")
    assert [search.w.hub.units.unit_read(search.ids[name])["started_by"] for name in ("paged", "renamed", "growing")] == ["h2p9 (hypervisor)", "gone", ""]


def test_a_context_that_a_fork_shares_with_its_session_is_called_alike_on_the_rail_and_in_the_search(search: Search) -> None:
    context = search.ids["paged"]
    recorded(search.w.home, "w2f9mffffffffff2", context)  # the fork made here while the session was away
    recorded(search.w.home, "k7m4xffffffffff2", context)  # the session, moved back
    assert (search.w.hub.units.unit_read(context)["called"], search.w.hub.search.own_sessions()["records"][context]["called"]) == ("k7m4", "k7m4")


def test_a_read_of_the_index_that_runs_out_of_time_says_how_many_it_did_not_read(search: Search) -> None:
    search.w.hub.search.SEARCH_READ = 0
    assert values(search.w.hub.search.own_sessions(), "sessions", "unread") == ([], 6)


def test_a_hub_started_anew_reads_only_what_was_written_since_it_kept_the_index(search: Search) -> None:
    growing, transcript = search.ids["growing"], search.transcripts["growing"]
    assert search.listed()[growing] == "the growing one"
    again = titled("custom", "grown again", growing)
    written(transcript, titled("custom", "grown since", growing), again[:30])
    out_of_time = search.restarted(reads_for=0)
    assert (len(search.listed(out_of_time)), out_of_time.search.own_sessions()["unread"], search.listed(out_of_time)[growing]) == (5, 1, "the growing one")
    hub = search.restarted(reads_for=60)
    assert search.listed(hub)[growing] == "grown since", "a line still being written not yet"
    written(transcript, again[30:])
    assert search.listed(hub)[growing] == "grown again"


def test_a_read_of_the_index_while_another_runs_gets_the_last_listing(search: Search) -> None:
    before, new = search.listed(), "99999999-0000-4000-8000-000000000099"
    written(transcript_of(search.w, new), search.first_line(new, search.w.home))
    with search.w.hub.search.index_lock:  # as two tabs, or a tab and a peer's relay, ask at once
        assert search.listed() == before
    assert search.listed().keys() == before.keys() | {new}


def test_an_index_kept_in_another_shape_is_read_again_from_scratch(search: Search) -> None:
    search.listed()
    kept = json.loads(search.w.hub.search.index_file().read_text())
    older = {**kept, "version": 0, "transcripts": {path: held[:3] for path, held in kept["transcripts"].items()}}
    search.w.hub.search.index_file().write_text(json.dumps(older))
    assert search.restarted(reads_for=0).search.own_sessions()["unread"] == 6


def test_a_session_the_search_lists_is_shown_as_the_unit_it_would_be_and_kept_nowhere(search: Search) -> None:
    hub, renamed = search.w.hub, search.ids["renamed"]
    unit = hub.units.unit_read(renamed)
    assert (*values(unit, "state", "title"), unit["session_page"]["url"]) == ("ended", "renamed by the user", f"/pages/{renamed}")
    assert renamed in unit["resume"] and b"renamed by the user" in hub.serving.stand_in_page(unit)
    assert hub.units.unit_read(search.ids["paged"])["session_page"]["url"] == served(search.page.resolve())
    assert [hub.units.unit_read(search.ids[name]) for name in ("worker", "released", "fork source")] == [None] * 3
    assert (search.w.rail(), list((hub.kept.state / "units").glob("*.json"))) == ([], [])
    search.w.clicked(search.page, search.ids["paged"])
    assert [u["unit"] for u in search.w.rail()] == [search.ids["paged"]], "a page opened in it makes it a unit"


# --- a session another host's copy holds


@pytest.fixture
def moving(w: InProcess) -> str:
    """A session pc released to this host, as this host's copy of pc has it, which mx calls k7m4."""
    copy, session = w.hub.owner.copies / "pc" / USER, "77777777-0000-4000-8000-000000000077"
    beside = copy / ".claude/projects/-ledger"
    page(beside / f"{session}.jsonl", Search.first_line(session, w.home) + titled("ai", "the moving one", session))
    page(beside / f"{session}.release.json", json.dumps({"to": w.hub.sources.host, "at": 2, "from": "pc", "unit": None}))
    page(copy.with_name(f"{USER}.pulled.json"), json.dumps({"at": 3, "home": "/home/max"}))
    recorded(copy, "k7m4xffffffffff2", session, names=("the moving one",))
    (w.home / ".claude/projects").mkdir(parents=True, exist_ok=True)
    return session


def test_a_session_of_a_host_that_does_not_answer_is_called_what_it_is_called_there(w: InProcess, moving: str) -> None:
    (w.hub.owner.copies / "pc" / USER / f".claude/projects/-ledger/{moving}.release.json").unlink()
    assert w.hub.search.copied_sessions(w.hub.owner.copy_of("pc"))["records"][moving]["called"] == "k7m4"
    assert w.hub.units.with_copies("pc", None, f"/api/u/{moving}")["called"] == "k7m4"


def test_a_session_moved_here_is_called_what_it_was_and_is_moved_without_its_record_where_that_fails(w: InProcess, moving: str) -> None:
    page(records := w.home / ".local/state/mx/sessions", "no directory")
    assert (w.hub.moves.take_over(moving), w.hub.units.unit_read(moving)["called"]) == ("pc", "")
    records.unlink()
    transcript_of(w, moving, project="-ledger").unlink()
    w.hub.sources.transcripts.clear()
    assert (w.hub.moves.take_over(moving), w.hub.units.unit_read(moving)["called"]) == ("pc", "k7m4")


def test_a_session_moved_here_is_claimed_from_the_host_it_ran_on(w: InProcess, moving: str) -> None:
    w.hub.moves.take_over(moving)
    mx = w.hub.moves.front_end.base_harness
    assert mx.is_here("k7m4xffffffffff2")
    assert [(claim.session, claim.to) for claim in mx.claims()] == [("k7m4xffffffffff2", f"{USER}@pc")]
    assert w.linked == [("keep", f"{USER}@pc")]


def test_a_take_over_broken_off_before_the_session_is_here_is_finished_at_the_next(w: InProcess, moving: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def dies(*_: object) -> None:
        raise KeyboardInterrupt  # the hub is killed there

    mx = w.hub.moves.front_end.base_harness
    adapter = w.hub.moves.front_end.of(w.hub.owner.released_here(moving)[0]["transcript"])
    for broken, what in ((mx, "arrived"), (adapter, "bring")):
        with monkeypatch.context() as cut, pytest.raises(KeyboardInterrupt):
            cut.setattr(broken, what, dies)
            w.hub.moves.take_over(moving)
        w.hub.sources.transcripts.clear()
    assert w.hub.moves.take_over(moving) == "pc"
    assert mx.is_here("k7m4xffffffffff2")
