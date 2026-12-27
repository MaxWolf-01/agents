"""Hubs made in one process, each from settings of its own (fakes.load)."""

from pathlib import Path

from fakes import InProcess, page
from hub_checks import ORCHESTRATOR


def test_two_hubs_of_one_process_keep_to_their_own_settings_state_and_reads(w: InProcess, tmp_path: Path) -> None:
    states, shown = [tmp_path / name for name in ("one", "other")], page(w.home / "notes/a.html")
    urls = ["http://one.invalid", "http://other.invalid"]
    one, other = (w.loaded(state, url=url, host=url[7:10], review=state.name == "other") for state, url in zip(states, urls))
    status, opened = one.serving.open_page({"target": str(shown), "session": ORCHESTRATOR}, w.origins, from_page=False)
    assert (status, opened["unit"], other.units.unit_read(ORCHESTRATOR)) == (200, ORCHESTRATOR, None)
    told = []
    one.kept.broadcast = told.append
    other.queue.queue_mark({"id": "s/Q1", "sig": "v1", "dismissed": True})
    one.disk.PACE = 5.0
    assert (told, one.queue.queue_marks(), set(other.queue.queue_marks())) == ([], {}, {"s/Q1"})
    assert [(hub.serving.url, hub.sources.host, hub.kept.review, hub.kept.state) for hub in (one, other)] == [
        (urls[0], "one", False, states[0]), (urls[1], "oth", True, states[1])]
    assert (one.kept.token != other.kept.token, other.disk.PACE != 5.0) == (True, True)
    assert one.programs.front_end.looks is not other.programs.front_end.looks, "each hub's adapters tell its own disk watch what they look at"
