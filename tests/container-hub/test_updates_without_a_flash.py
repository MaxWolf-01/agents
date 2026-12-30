"""What the screen shows while a page in the hub tab, and the tab itself, load anew.

A real browser window on an X server of the check's own (Xvfb), whose framebuffer is read as fast as it changes.
The oracle is the ticket pages-update-without-a-flash: no frame between the old page and the new one is empty or of another colour.
Firefox draws the tab bare first as that reloads, having no view transition from one document to the next, so there it is held to the colour alone.
"""

import json
import mmap
import os
import shutil
import signal
import struct
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest

import nix_browsers
from check import free_port, until
from fakes import Hub, own_bin, page, request, with_trellis
from hub_checks import ORCHESTRATOR

WIDTH, HEIGHT = 1400, 900
PAGE = """<!doctype html><meta charset="utf-8"><title>notes</title>
<link rel="stylesheet" href="/static/tokens.css"><script src="/static/schemes.js"></script>
<style>body { margin: 0; padding: 1rem; background: var(--ground); color: var(--strong); }</style>
""" + "".join(f"<p>{n}: what a session wrote down in one of its turns, a line of it after another, as long as a real page's</p>\n" for n in range(6000))

# Says where things are once the tab is open, then a line as each update may start, and what the pages kept once it is on the screen; the check films in between.
PROBE = r"""
import json, sys
from playwright.sync_api import sync_playwright
browser, scheme, origin, unit, width, height, profile = sys.argv[1:]
FRAMES = {"session": "document.querySelector('#session-frames .current iframe')", "desk": "document.querySelector('#work iframe')"}
SHOWN = " && ".join(f"{f}?.contentDocument?.readyState === 'complete' && {f}.contentDocument.querySelector('p')" for f in FRAMES.values())
RENEWS = {"session": ["session"], "desk": ["desk"], "itself": ["desk"], "both": ["session", "desk"], "tab": []}
says = lambda what: print(json.dumps(what), flush=True)
with sync_playwright() as pw:
    size = [f"--window-size={width},{height}", "--window-position=0,0"] if browser == "chromium" else []  # with a size, a Firefox on a profile never opens
    # one window: another could lie over the tab, and the film be of that
    tab = getattr(pw, browser).launch_persistent_context(profile, headless=False, args=size, no_viewport=True, color_scheme=scheme).pages[0]
    tab.goto(f"{origin}/u/{unit}")
    tab.wait_for_function(SHOWN)
    tab.wait_for_function("document.getElementById('status').textContent === 'hub: connected'")
    for frame in FRAMES.values():
        tab.evaluate(f"{frame}.contentWindow.scrollTo(0, 5000)")
    # each on the screen, below the browser's own bars, and the colour of a page
    says(tab.evaluate('''([session, desk]) => {
        const x = outerWidth - innerWidth, y = outerHeight - innerHeight
        const box = (el) => { const r = el.getBoundingClientRect(); return [r.left + x, r.top + y, r.right + x, r.bottom + y].map(Math.round) }
        const colour = getComputedStyle(document.querySelector("#session")).backgroundColor.match(/\d+/g).map((c) => (+c).toString(16).padStart(2, "0"))
        return { ground: "#" + colour.join(""), boxes: { session: box(eval(session)), desk: box(eval(desk)), tab: box(document.documentElement) } } }''', [*FRAMES.values()]))
    for line in sys.stdin:
        update = line.strip()
        frames = [FRAMES[name] for name in RENEWS[update]]
        for window in [f"{frame}.contentWindow" for frame in frames] or ["window"]:
            tab.evaluate(f"{window}.old = 1")
        says("ready")
        if update == "itself":
            tab.evaluate(f"{FRAMES['desk']}.contentWindow.location.reload()")
        tab.wait_for_function(" && ".join([SHOWN, *(f"!{frame}.contentWindow.old" for frame in frames)]) if frames else f"!window.old && window.wc && {SHOWN}")
        # let go before the second and a half it lasts at most
        tab.wait_for_function("!document.getAnimations().some((a) => a.effect.pseudoElement?.startsWith('::view-transition'))", timeout=1200)
        tab.evaluate("(async () => { for (let n = 0; n < 10; n++) await new Promise(requestAnimationFrame) })()")
        says([tab.evaluate(f"{frame}.contentWindow.scrollY") for frame in frames])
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


def flashes(shots: list[np.ndarray], boxes: dict[str, list[int]], ground: str) -> list[str]:
    """The pictures in which a page, or the tab whole, is of another colour than its ground, or has less on it than the old and the new, beyond a line or two."""
    found = []
    for name, box in boxes.items():
        looks = [look(shot, box) for shot in shots]
        drawn = min(looks[0][1], looks[-1][1])
        assert looks[0][0] == looks[-1][0] == ground and drawn > 0.05, f"the film does not start and end on the {name}: {looks[0]}, {looks[-1]}"
        found += [f"{name}, picture {n} of {len(looks)}: {colour}, {has:.1%} drawn, where {drawn:.1%} on {ground} is" for n, (colour, has) in enumerate(looks)
                  if colour != ground or has < 0.8 * drawn]
    return found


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

    band = lambda n: f"position: fixed; inset: 0 {n * 12}% auto 0; height: 2rem; background: var(--accent)"  # shorter with each, so that a picture tells whose it is

    def written(name: str, n: int) -> None:
        part = pages[name].with_suffix(".part")
        part.write_text(f'{PAGE}<div style="{band(n)}"></div>')
        part.replace(pages[name])

    def new_code(n: int) -> None:
        tab = bin_dir / "container-hub.html"
        tab.write_text(f"{tab.read_text()}<style>#rail::before {{ content: ''; {band(n)} }}</style>")

    updates = {"session": lambda n: written("session", n), "desk": lambda n: (written("desk", n), opens()), "itself": lambda n: None,
               "both": lambda n: (written("session", n), written("desk", n), opens()), "tab": new_code}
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

        where = json.loads(said())
        screen = Screen(tmp_path / "screen")
        until(lambda: all(look(screen.pixels, box)[0] == where["ground"] and look(screen.pixels, box)[1] > 0.05 for box in where["boxes"].values()), "the tab on the screen")
        seen, kept = {}, {}
        for n, (name, update) in enumerate(updates.items()):
            if name == "itself":
                written("desk", n)
            with screen.filmed() as shots:
                probe.stdin.write(name + "\n")
                probe.stdin.flush()
                said()
                update(n)
                kept[name] = json.loads(said())
            seen[name] = flashes(shots, **where)
            assert not np.array_equal(shots[0], shots[-1]), f"{name}: the new page is not on the screen"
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
        seen["tab"] = [one for one in seen["tab"] if where["ground"] not in one.split(",")[1]]
    assert seen == {name: [] for name in updates}
    assert kept == {"session": [5000], "desk": [5000], "itself": [5000], "both": [5000, 5000], "tab": []}, "each page is where it was scrolled to"
