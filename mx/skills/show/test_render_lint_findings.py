"""Checks for what render-lint does with what a page measures: the widths it walks, when it reads
a page, and how its findings become output and an exit code.

Two seams, neither with a browser behind it. measure() takes the tab it reads, so a stand-in tab
plays the page: it says how tall it is, whether it is still moving, and what the in-page
measurement finds at each width. main() takes the function that measures the pages, so a stand-in
hands it findings. The oracle is render-lint's --help: the widths --narrow adds and the order it
walks them in, a finding made once, a page read at rest in a window as tall as it at the top, an
unmeasurable page, a crop per finding, and the exit codes. What the in-page measurement finds on a
real page is test_render_lint.py's, in Chromium.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import render_lint
from lint_checks import LINT
from render_lint import Args, main, measure


class Slow(Exception):
    """What the tab raises when the page outlasts the patience it was given to load."""


class Tab:
    """A tab holding a page `tall` pixels high, opened scrolled `scrolled` down, whose in-page
    measurement finds `found[width]` at each window width. At the widths in `moving` it never comes
    to rest, and at every width it moves for `settling` seconds after the window changes; a `slow`
    page never loads; a `pending` one starts a request that never finishes; what it shows is `undrawn`
    by the browser for that many real seconds, and found once drawn. Its own clock moves only
    as render-lint runs it forward, and the real one only while render-lint waits on a request or a draw."""

    def __init__(self, found: dict[int, list[dict]] | None = None, tall: int = 900, scrolled: int = 0,
                 moving: tuple[int, ...] = (), settling: float = 0, slow: bool = False, pending: bool = False,
                 undrawn: float = 0, inner: int = 0) -> None:
        self.found, self.tall, self.scrolled, self.moving = found or {}, tall, scrolled, moving
        self.slow, self.pending, self.settling, self.undrawn = slow, pending, settling, undrawn
        self.inner = inner  # how far a box on it scrolls down
        self.resized = 0.0
        self.viewport_size: dict = {}
        self.now, self.real, self.ticks = 0.0, 0.0, 0
        self.clock = PageClock(self)
        self.handlers: dict = {}
        self.url = ""
        self.read: list[tuple[int, int, int]] = []  # (width, height, scrolled) at each measurement
        self.crops: list[dict] = []

    def on(self, event: str, handler) -> None:
        self.handlers[event] = handler

    def goto(self, url: str, timeout: float) -> None:
        self.url = url
        if self.pending:
            self.handlers["request"](type("Request", (), {"resource_type": "stylesheet"})())
        if self.slow:
            raise Slow

    def set_viewport_size(self, size: dict) -> None:
        self.viewport_size, self.resized = size, self.now

    def wait_for_timeout(self, ms: float) -> None:
        self.now += ms / 1000
        self.real += ms / 1000

    def screenshot(self, path: str, full_page: bool, clip: dict) -> None:
        self.crops.append({"path": path, "clip": clip})

    def evaluate(self, script: str, arg=None):
        width, height = self.viewport_size["width"], self.viewport_size["height"]
        if script == render_lint.STILL:
            self.ticks += 1
            moves = width in self.moving or self.now - self.resized < self.settling
            return f"{width}x{height}:{self.scrolled}:{self.ticks if moves else 0}"
        if script == render_lint.FRAME:
            return None
        if script == render_lint.UNRENDERED:
            return int(self.real < self.undrawn)
        if script == render_lint.INNER:
            return self.inner
        if script == "document.documentElement.scrollWidth":
            return width
        if script == "document.documentElement.scrollHeight":
            return self.tall
        if script == "scrollX || scrollY":
            return self.scrolled
        if script.startswith("scrollTo"):
            self.scrolled = 0
            return None
        assert script == render_lint.MEASURE
        self.read.append((width, height, self.scrolled))
        return [dict(f) for f in self.found.get(width, [])] if self.real >= self.undrawn else []


class PageClock:
    """The page's own clock, as Playwright's `page.clock` runs it forward."""

    def __init__(self, tab: Tab) -> None:
        self.tab = tab

    def run_for(self, ms: float) -> None:
        self.tab.now += ms / 1000


def finding(kind: str, el: str, text: str = "Row label") -> dict:
    """A finding as the in-page measurement reports it."""
    return {"kind": kind, "where": "html", "el": el, "text": text, "by": 3, "box": {"x": 40, "y": 600, "w": 120, "h": 18}}


def lint(tab: Tab, spec: str = "page.html", before: int = 0, **flags) -> list[dict]:
    """measure() on the tab, opened as wide as --width says, the way chromium() opens it."""
    args = Args(files=[Path(spec)], **flags)
    tab.viewport_size = {"width": args.width, "height": 900}
    return measure(tab, Path(spec), args, Slow, lambda: tab.real, before)


def widths_read(tab: Tab) -> list[int]:
    return [width for width, _, _ in tab.read]


A, B, C = finding("escapes", "div#a"), finding("overlap", "div#b"), finding("escapes", "div#c")


def test_narrow_reads_the_page_at_zoom_and_at_700px_and_reports_each_finding_at_the_first_width_it_shows():
    """1400px at 150% zoom lays out 933px."""
    tab = Tab({1400: [A], 933: [A, B], 700: [A, B, C]})
    assert [(f["el"], f["width"]) for f in lint(tab, narrow=True)] == [("div#a", 1400), ("div#b", 933), ("div#c", 700)]
    assert widths_read(tab) == [1400, 933, 700]


def test_without_narrow_only_the_given_width_is_read():
    tab = Tab({1400: [A], 933: [A, B]})
    assert [(f["el"], f["width"]) for f in lint(tab)] == [("div#a", 1400)]
    assert widths_read(tab) == [1400]


def test_a_narrower_width_that_is_not_narrower_than_the_given_one_is_skipped():
    tab = Tab()
    lint(tab, width=600, narrow=True)
    assert widths_read(tab) == [600, 400]


def test_a_page_past_one_screen_fails_only_where_it_has_to_be_taken_in_at_once():
    assert [(f["kind"], f["by"]) for f in lint(Tab(tall=1300), one_screen=True, narrow=True)] == [("scrolls", 400)]
    assert [f["by"] for f in lint(Tab(inner=250), one_screen=True)] == [250]
    assert lint(Tab(tall=900), one_screen=True) == [] and lint(Tab(tall=1300)) == []


def test_a_query_and_a_fragment_go_on_the_address(tmp_path):
    tab = Tab()
    lint(tab, f"{tmp_path}/page.html?theme=night#row-3")
    assert tab.url == (tmp_path / "page.html").as_uri() + "?theme=night#row-3"
    (tmp_path / "c# or f?.html").write_text("")
    assert render_lint.address(tmp_path / "c# or f?.html") == (tmp_path / "c# or f?.html").as_uri(), "a file's own name is no query"
    assert render_lint.address("http://127.0.0.1:5199/?view=list#row-3") == "http://127.0.0.1:5199/?view=list#row-3", "an app's stands as it is"


def test_a_page_is_read_at_rest_in_a_window_as_tall_as_it_at_the_top():
    """The fragment scrolled it 600px down; at the next width the window is still the page's height."""
    tab = Tab(tall=2400, scrolled=600)
    lint(tab, narrow=True)
    assert tab.read == [(1400, 2400, 0), (933, 2400, 0), (700, 2400, 0)]


def test_a_page_that_never_loads_is_unmeasurable():
    found = lint(Tab(slow=True), patience=2)
    assert [(f["kind"], f["width"], f["text"]) for f in found] == [("unmeasurable", 1400, "still loading after 2s")]


def test_a_page_with_a_request_that_never_finishes_is_unmeasurable_and_never_read():
    tab = Tab(pending=True)
    found = lint(tab, patience=2)
    assert [(f["kind"], f["text"]) for f in found] == [("unmeasurable", "still loading after 2s")]
    assert tab.read == []


def test_a_page_is_read_once_the_browser_has_drawn_what_is_in_view():
    assert [f["el"] for f in lint(Tab({1400: [B]}, undrawn=1))] == ["div#b"]


def test_a_page_whose_view_is_never_drawn_is_unmeasurable_and_never_read():
    tab = Tab(undrawn=100)
    found = lint(tab, patience=2)
    assert [(f["kind"], f["text"]) for f in found] == [("unmeasurable", "still loading after 2s")]
    assert tab.read == []


def test_a_page_that_never_comes_to_rest_at_a_narrower_width_keeps_what_the_wider_ones_found():
    tab = Tab({1400: [A], 933: [A, B]}, moving=(933,))
    found = lint(tab, narrow=True, patience=5)
    assert [(f["kind"], f["width"]) for f in found] == [("escapes", 1400), ("unmeasurable", 933)]
    assert found[1]["text"] == "still moving after 5s"
    assert widths_read(tab) == [1400]
    assert tab.now > 5, "it gave up before its patience ran out"


def test_each_width_gets_the_whole_patience_to_come_to_rest():
    """The page takes 4s of the 5s patience to settle at every width."""
    tab = Tab({1400: [A], 933: [B], 700: [C]}, settling=4)
    assert [(f["el"], f["width"]) for f in lint(tab, narrow=True, patience=5)] == [("div#a", 1400), ("div#b", 933), ("div#c", 700)]


def test_each_finding_gets_a_crop_of_its_box_with_a_margin_around_it(tmp_path):
    lower = B | {"box": {"x": 600, "y": 1400, "w": 80, "h": 18}}
    tab = Tab({1400: [A, lower]}, tall=1500)
    found = lint(tab, crops=tmp_path)
    assert [f["crop"] for f in found] == [c["path"] for c in tab.crops]
    assert len({f["crop"] for f in found}) == 2 and all(Path(f["crop"]).parent == tmp_path for f in found)
    for f, crop in zip(found, tab.crops, strict=True):
        clip, box = crop["clip"], f["box"]
        assert clip["x"] < box["x"] and clip["y"] < box["y"]
        assert clip["x"] + clip["width"] > box["x"] + box["w"] and clip["y"] + clip["height"] > box["y"] + box["h"]


def test_pages_of_one_name_get_crops_of_their_own(tmp_path):
    first = lint(Tab({1400: [A, B]}), "a/index.html", crops=tmp_path)
    second = lint(Tab({1400: [A]}), "b/index.html", before=len(first), crops=tmp_path)
    assert len({f["crop"] for f in first + second}) == 3


def test_a_crop_is_named_after_its_page_whatever_the_name_holds(tmp_path):
    (page := tmp_path / "a#1" / "draft?.html").parent.mkdir()
    page.touch()
    (crop,) = [Path(f["crop"]).name for f in lint(Tab({1400: [A]}), str(page), crops=tmp_path)]
    assert crop.startswith("draft?-01-")


def test_a_finding_past_the_pages_edge_is_reported_without_a_crop(tmp_path):
    """The browser refuses a picture of nothing, and the page's other findings are not lost with it."""
    past = [A | {"el": side, "box": A["box"] | at} for side, at in
            {"right": {"x": 3000}, "left": {"x": -500}, "below": {"y": 2000}, "above": {"y": -300}}.items()]
    tab = Tab({1400: [*past, B]})
    assert [(f["el"], bool(f.get("crop"))) for f in lint(tab, crops=tmp_path)] == [
        ("right", False), ("left", False), ("below", False), ("above", False), ("div#b", True)]
    assert len(tab.crops) == 1


def found_in(*kinds: str) -> list[dict]:
    """The findings of one page, with what chromium() adds to each."""
    return [{"file": "page.html", "width": 1400, "crop": None} | finding(kind, f"span#{n}") for n, kind in enumerate(kinds)]


@pytest.mark.parametrize("kinds, code", [
    ((), 0),
    (("tight", "clipped"), 0),
    (("escapes",), 1),
    (("scrolls",), 1),
    (("clipped", "overlap"), 1),
    (("overlap", "unmeasurable"), 2),
], ids=["nothing found", "only soft findings", "an escape", "a page past its one screen", "an overlap", "a page that could not be measured outranks a finding"])
def test_the_exit_code_says_the_worst_of_what_was_found(kinds, code):
    assert main(Args(files=[Path("page.html")]), lambda args: found_in(*kinds)) == code


def test_every_finding_is_printed_with_where_it_was_found_and_the_tally_names_the_fatal_ones(capsys):
    findings = found_in("tight", "escapes")
    assert main(Args(files=[Path("page.html")]), lambda args: findings) == 1
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert len(lines) == 2
    for line, f in zip(lines, findings):
        assert all(part in line for part in ("page.html", "1400px", f["kind"], f["el"], f["text"]))
    assert "2 findings, 1 fatal" in err


def test_json_emits_the_findings_as_an_array_and_still_exits_by_them(capsys):
    findings = found_in("overlap", "clipped")
    assert main(Args(files=[Path("page.html")], json=True), lambda args: findings) == 1
    assert json.loads(capsys.readouterr().out) == findings


def run(*args: str) -> subprocess.CompletedProcess:
    """render-lint run as a caller runs it, by a Python that has its dependencies."""
    return subprocess.run([sys.executable, str(LINT), *args], capture_output=True, text=True, timeout=120)


@pytest.mark.starts_process
@pytest.mark.parametrize("args, code", [((), 3), (("--help",), 0)], ids=["no page", "help"])
def test_a_usage_error_is_the_run_failing_and_help_is_not(args, code):
    assert run(*args).returncode == code


@pytest.mark.starts_process
def test_a_run_that_fails_exits_3_saying_why(tmp_path):
    """The crops directory cannot be made under a file."""
    (tmp_path / "file").write_text("")
    done = run(str(tmp_path / "page.html"), "--crops", str(tmp_path / "file" / "crops"))
    assert done.returncode == 3
    assert "NotADirectoryError" in done.stderr


def test_the_browser_is_the_chromium_on_path_and_none_without_one(tmp_path, monkeypatch):
    chromium = tmp_path / "chromium"
    chromium.write_text("#!/bin/sh\n")
    chromium.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert render_lint.browser_path() == str(chromium)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert render_lint.browser_path() is None
