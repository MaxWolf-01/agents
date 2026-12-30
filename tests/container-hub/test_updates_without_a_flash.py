"""What the screen shows while a page in the hub tab, and the tab itself, load anew.

A real browser window on an X server of the check's own (Xvfb), whose framebuffer is read as fast as it changes.
The oracle is the ticket pages-update-without-a-flash: no frame between the old page and the new one is empty or of another colour.
Firefox empties the tab as that reloads, having no view transition from one document to the next, so its tab is not held to it here.
"""

import json
import mmap
import os
import shutil
import signal
import struct
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

import nix_browsers
from check import free_port
from fakes import Hub, own_bin, page, request, with_trellis
from hub_checks import ORCHESTRATOR

WIDTH, HEIGHT = 1400, 900
PAGE = """<!doctype html><meta charset="utf-8"><title>notes</title>
<link rel="stylesheet" href="/static/tokens.css"><script src="/static/schemes.js"></script>
<style>body { margin: 0; padding: 1rem; background: var(--ground); color: var(--strong); }</style>
""" + "".join(f"<p>{n}: what a session wrote down in one of its turns, a line of it after another, as long as a real page's</p>\n" for n in range(6000))

# Says a line as it is ready for each update, and once that is done; the check films in between.
PROBE = r"""
import json, sys
from playwright.sync_api import sync_playwright
browser, scheme, origin, unit, width, height, profile = sys.argv[1:]
FRAMES = {"session": "document.querySelector('#session-frames .current iframe')", "desk": "document.querySelector('#work iframe')"}
SHOWN = " && ".join(f"{f}?.contentDocument?.readyState === 'complete' && {f}.contentDocument.querySelector('p')" for f in FRAMES.values())
says = lambda what: print(json.dumps(what), flush=True)
with sync_playwright() as pw:
    size = [f"--window-size={width},{height}", "--window-position=0,0"] if browser == "chromium" else []  # with a size, a Firefox on a profile never opens
    # one window: another could lie over the tab, and the film be of that
    tab = getattr(pw, browser).launch_persistent_context(profile, headless=False, args=size, no_viewport=True, color_scheme=scheme).pages[0]
    tab.goto(f"{origin}/u/{unit}")
    tab.wait_for_function(SHOWN)
    tab.wait_for_function("document.getElementById('status').textContent === 'hub: connected'")
    says("open")
    for line in sys.stdin:
        update = line.strip()
        frame = FRAMES.get({"itself": "desk"}.get(update, update))
        tab.evaluate("window.old = 1")
        if frame:
            tab.evaluate(f"{frame}.contentWindow.old = 1")
        # where it is on the screen, below the browser's own bars, and its colour
        says(tab.evaluate('''(f) => {
            const r = (f ? eval(f) : document.documentElement).getBoundingClientRect(), x = outerWidth - innerWidth, y = outerHeight - innerHeight
            const colour = getComputedStyle(document.querySelector("#session")).backgroundColor.match(/\\d+/g).map((c) => (+c).toString(16).padStart(2, "0"))
            return {box: [r.left + x, r.top + y, r.right + x, r.bottom + y].map(Math.round), ground: "#" + colour.join("")} }''', frame))
        if update == "itself":
            tab.evaluate(f"{frame}.contentWindow.location.reload()")
        tab.wait_for_function(f"!{frame}.contentWindow.old && {SHOWN}" if frame else f"!window.old && window.wc && {SHOWN}")
        tab.wait_for_timeout(1000)  # the picture in front has gone, and what comes after it is on film too
        says("done")
"""


class Screen:
    """The framebuffer of the X server that keeps it in `directory`, in the format of xwd."""

    def __init__(self, directory: Path):
        with (directory / "Xvfb_screen0").open("rb") as f:
            held = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        head = struct.unpack(">25I", held[:100])
        size, line, colours = head[0], head[12] // 4, head[19]
        self.pixels = np.frombuffer(held, np.uint32, offset=size + colours * 12, count=HEIGHT * line).reshape(HEIGHT, line)[:, :WIDTH]

    @contextmanager
    def filmed(self) -> Iterator[list[np.ndarray]]:
        """Each picture the screen shows until the block ends, the one it starts on first."""
        shots, over = [self.pixels.copy()], threading.Event()

        def film() -> None:
            while not over.wait(0.001):
                if not np.array_equal(shots[-1], now := self.pixels.copy()):
                    shots.append(now)

        filming = threading.Thread(target=film)
        filming.start()
        try:
            yield shots
        finally:
            over.set()
            filming.join()


def look(shot: np.ndarray, box: list[int]) -> tuple[str, float]:
    """The colour most of the box has, and how much of it has another."""
    left, top, right, bottom = box
    colours, counts = np.unique(shot[top:bottom, left:right] & 0xFFFFFF, return_counts=True)
    return f"#{colours[counts.argmax()]:06x}", 1 - counts.max() / counts.sum()


def flashes(shots: list[np.ndarray], box: list[int], ground: str) -> list[str]:
    """The pictures that are of neither page: of another colour than both, or with less on them than either, beyond a line or two."""
    looks = [look(shot, box) for shot in shots]
    (before, had), (after, has) = looks[0], looks[-1]
    assert before == after == ground and min(had, has) > 0.05, f"the film does not start and end on the page: {looks[0]}, {looks[-1]}"
    return [f"picture {n} of {len(looks)}: {colour}, {drawn:.1%} drawn, between {had:.1%} and {has:.1%} on {ground}"
            for n, (colour, drawn) in enumerate(looks) if colour != ground or drawn < 0.8 * min(had, has)]


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize("scheme", ["dark", "light"])
@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_nothing_empty_shows_between_a_page_and_the_one_that_replaces_it(browser: str, scheme: str, tmp_path: Path) -> None:
    if missing := [name for name in ("nix", "xvfb-run") if not shutil.which(name)]:
        pytest.skip(f"no {' and no '.join(missing)}")
    python, env = nix_browsers.playwright()
    port, plugin = free_port(), tmp_path / "mx"
    hub = Hub(tmp_path, "desk", "--port", str(port))
    with_trellis(hub.home)
    bin_dir = own_bin(plugin, "container-hub", "container-hub.html", "container-hub-streams.js", "container-hub-landscape.html", "diffview", "diffview.html", "job")
    hub.argv[0] = str(bin_dir / "container-hub")
    pages = {"session": page(hub.home / ".claude/session-pages" / ORCHESTRATOR / "index.html", PAGE), "desk": page(hub.home / "notes/index.html", PAGE)}
    (pages["session"].parent / "turns").mkdir()
    (tmp_path / "screen").mkdir()
    opens = lambda: request(port, "POST", "/api/open", {"target": str(pages["desk"]), "session": ORCHESTRATOR})

    def written(name: str) -> None:
        part = pages[name].with_suffix(".part")
        part.write_text(pages[name].read_text() + "<p>a turn later</p>")
        part.replace(pages[name])

    def new_code() -> None:
        tab = bin_dir / "container-hub.html"
        tab.write_text(tab.read_text() + "<!-- newer -->")

    updates = {"session": lambda: written("session"), "desk": lambda: (written("desk"), opens()), "itself": lambda: None, "tab": new_code}
    hub.start()
    session = hub.running(ORCHESTRATOR)
    probe = None
    try:
        opens()
        probe = subprocess.Popen(["xvfb-run", "-n", str(free_port()), "-s", f"-screen 0 {WIDTH}x{HEIGHT}x24 -fbdir {tmp_path / 'screen'}", *python, "-c", PROBE, browser, scheme,
                                  f"http://127.0.0.1:{port}", ORCHESTRATOR, str(WIDTH), str(HEIGHT), str(tmp_path / "profile")],
                                 env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=(tmp_path / "probe.log").open("w"), text=True, start_new_session=True)

        def said() -> str:
            line = probe.stdout.readline()
            assert line, (tmp_path / "probe.log").read_text()[-3000:]
            return line

        said()
        screen = Screen(tmp_path / "screen")
        time.sleep(1)  # the window's own first drawing, which nothing tells of
        seen = {}
        for name, update in updates.items():
            with screen.filmed() as shots:
                probe.stdin.write(name + "\n")
                probe.stdin.flush()
                where = json.loads(said())
                update()
                said()
            seen[name] = flashes(shots, **where)
        probe.stdin.close()
        probe.wait(60)
    finally:
        if probe and probe.poll() is None:
            os.killpg(probe.pid, signal.SIGKILL)
            probe.wait()
        session.kill()
        session.wait()
        hub.stop()
    if browser == "firefox":
        del seen["tab"]
    assert seen == {name: [] for name in seen}
