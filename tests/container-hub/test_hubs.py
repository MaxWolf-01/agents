"""Hubs made in one process, each from settings of its own (fakes.load)."""

from pathlib import Path

import pytest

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
    other.acts.act_on({"id": "life/a", "act": "let-go"}, {"life/a": {"sig": "v1"}})
    assert (told, one.acts.marks(), set(other.acts.marks())) == ([], {}, {"life/a"})
    assert [(hub.serving.url, hub.sources.host, hub.kept.review, hub.kept.state) for hub in (one, other)] == [
        (urls[0], "one", False, states[0]), (urls[1], "oth", True, states[1])]
    assert (one.serving.serving(shown), other.serving.serving(shown)) == ("whole", None), "the page is served by the hub it was opened on"


@pytest.mark.parametrize("port, url, tailnet, origins", [
    (8377, "http://127.0.0.1:8377", "", ("http://127.0.0.1:8377", "http://localhost:8377")),
    (8377, "http://127.0.0.1:8377", "https://pc.invalid:8377", ("http://127.0.0.1:8377", "http://localhost:8377", "https://pc.invalid:8377")),
    (None, "https://laptop.invalid:8377", "", ("https://laptop.invalid:8377",)),
])
def test_a_hub_names_each_address_its_tab_may_be_at_once(w: InProcess, tmp_path: Path, port: int | None, url: str, tailnet: str,
                                                         origins: tuple[str, ...]) -> None:
    assert w.loaded(tmp_path, port=port, url=url, tailnet=tailnet).tab_origins == origins
