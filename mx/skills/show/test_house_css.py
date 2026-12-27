"""Checks for house-css, and for the pages that take the house CSS from it or link it. Run: pytest test_house_css.py

The seams are the command line, and a page in a browser with every request that leaves this machine caught and never
answered, which is a connection that hangs.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import house_css

SHOW = Path(__file__).resolve().parent
MX = SHOW.parents[1]
FAMILIES = ["400 17px Newsreader", "600 17px Newsreader", "italic 400 17px Newsreader", "400 12px IBM Plex Mono", "500 12px IBM Plex Mono"]


def test_a_page_gets_the_house_css_where_it_linked_it_and_a_second_run_brings_it_up_to_date(tmp_path: Path) -> None:
    page = tmp_path / "index.html"
    page.write_text('<head><' 'link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Newsreader&display=swap">\n'
                    '<link rel="stylesheet" href="../fonts/fonts.css">\n<link href="tokens.css" rel="stylesheet">\n'
                    '<link rel="icon" href="a.svg"><style>:root { --page: 70rem }</style></head><script src="../house-style/schemes.js"></script><script src="../house-style/keys.js"></script><p>\\1 text')
    house_css.main((page,))
    first = page.read_text()
    assert "tokens.css\"" not in first and "fonts.css\"" not in first and '<link rel="icon" href="a.svg">' in first
    assert first.index("--ground:") < first.index("--page: 70rem"), "the page's own rules no longer win over the house's"
    assert "googleapis" not in first
    assert first.index("window.flipScheme =") < first.index("window.pageKeys ="), "the page loads a script from beside it"
    assert first.endswith("<p>\\1 text")
    assert set(re.findall(r"url\((.{5})", first)) == {"data:"}, "the page asks for a file beside it"
    page.write_text(first.replace("--ground:", "--stale:").replace("pageKeys", "staleKeys").replace("flipScheme", "staleScheme"))
    house_css.main((page,))
    assert page.read_text() == first


def test_with_a_page_that_has_no_place_for_it_no_page_is_written(tmp_path: Path) -> None:
    placed, bare = tmp_path / "placed.html", tmp_path / "bare.html"
    placed.write_text('<link rel="stylesheet" href="tokens.css">')
    bare.write_text("<style>p { margin: 0 }</style>")
    with pytest.raises(SystemExit) as refused:
        house_css.main((placed, bare))
    assert str(bare) in str(refused.value) and str(placed) not in str(refused.value)
    assert placed.read_text() == '<link rel="stylesheet" href="tokens.css">'


def test_a_page_an_earlier_house_css_wrote_its_keys_into_gets_todays(tmp_path: Path) -> None:
    page = tmp_path / "old.html"
    page.write_text("<style data-house>stale</style><script data-house>\nstale</script><p>text")
    house_css.main((page,))
    assert "window.pageKeys =" in page.read_text() and "stale" not in page.read_text() and page.read_text().endswith("<p>text")


def test_a_scheme_added_to_the_house_reaches_a_page_with_no_other_edit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    schemes = Path(shutil.copytree(house_css.SCHEMES, tmp_path / "schemes"))
    (schemes / "moss.css").write_text('[data-night="moss"] { --night-ground: black; }')
    monkeypatch.setattr(house_css, "SCHEMES", schemes)
    css = house_css.house_css()
    assert '[data-night="moss"]' in css and css.count('[data-night="soot"]') == 1 and "@import" not in css


def test_with_no_page_the_css_is_printed(capsys: pytest.CaptureFixture[str]) -> None:
    house_css.main()
    said = capsys.readouterr().out
    assert said.count("@font-face") == 4 and "--ground:" in said


PROBE = r"""
import json, os, re, shutil, sys
from playwright.sync_api import sync_playwright

url, families, (act, took) = json.loads(sys.argv[1])
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    page = browser.new_page()
    page.route(re.compile(r"^https?://(?!127\.0\.0\.1)"), lambda route: None)
    threw = []
    page.on("pageerror", lambda e: threw.append(str(e)))
    page.clock.install()
    page.goto(url, wait_until="commit")
    page.wait_for_function("document.readyState === 'complete'", timeout=60000)
    loaded = page.evaluate('''async (families) => (await Promise.all(families.map((f) => document.fonts.load(f))))
        .map((faces) => faces.map((f) => f.status))''', families)
    page.evaluate(act)
    page.clock.run_for(60_000)
    page.wait_for_function(took, timeout=30000)
    print(json.dumps({"loaded": loaded, "threw": threw}))
"""


@pytest.fixture
def board(tmp_path: Path) -> str:
    subprocess.run([str(SHOW.parent / "tracker/demo_tracker.py"), str(tmp_path / "demo")], check=True, capture_output=True, timeout=120)
    tickets = tmp_path / "demo/agent/tickets"
    bin_dir = tmp_path / "bin"  # no model writes this board's briefing, and GitHub is not asked
    bin_dir.mkdir()
    for tool in ("claude", "gh"):
        (bin_dir / tool).write_text("#!/bin/sh\nexit 1\n")
        (bin_dir / tool).chmod(0o755)
    subprocess.run([str(MX / "bin/board"), str(tickets), "--no-watch", "--no-open"], check=True, capture_output=True, timeout=120,
                   env=os.environ | {"PATH": f"{bin_dir}:{os.environ['PATH']}"})
    return (tickets.parent / "board.html").as_uri()


@pytest.fixture
def blind_test(tmp_path: Path) -> str:
    pairs = tmp_path / "blind.json"
    pairs.write_text(json.dumps({"question": "Q1", "title": "t", "options": {"a": "x", "b": "y"}, "pairs": [{"a": "one", "b": "two"}]}))
    subprocess.run([str(SHOW / "blind_test.py"), str(pairs)], check=True, capture_output=True, timeout=120)
    return pairs.with_suffix(".html").as_uri()


@pytest.fixture
def demo() -> str:
    return (SHOW / "house-style/demo.html").as_uri()


@pytest.fixture
def demo_alone(tmp_path: Path) -> str:
    """The demo copied out of the plugin and filled by the command, as an agent makes a page that stands alone."""
    page = tmp_path / "alone.html"
    page.write_text((SHOW / "house-style/demo.html").read_text())
    subprocess.run([str(MX / "bin/house-css"), str(page)], check=True, capture_output=True, timeout=120)
    return page.as_uri()


# What a reader does first on each page, and what shows that it took, a minute later by the page's clock.
SWITCHES = ("window.was = document.documentElement.dataset.theme; dispatchEvent(new KeyboardEvent('keydown', { key: 'i' }))", "document.documentElement.dataset.theme !== was")
WORKS = {
    "board": ("document.querySelector('#modes [data-gmode=all]').click()", "document.getElementById('gunloaded').checkVisibility()"),
    "blind_test": ("document.getElementById('reveal-button').click()", "document.getElementById('answer').textContent.startsWith('Q1 blind')"),
    "demo": SWITCHES,
    "demo_alone": SWITCHES,
}


def test_a_page_that_is_not_utf_8_is_named_and_none_is_written(tmp_path: Path) -> None:
    link = '<link rel="stylesheet" href="tokens.css">'
    (tmp_path / "good.html").write_text(link)
    (tmp_path / "latin.html").write_bytes(link.encode() + b"caf\xe9")
    with pytest.raises(SystemExit, match="latin.html: not UTF-8"):
        house_css.main((tmp_path / "good.html", tmp_path / "latin.html"))
    assert (tmp_path / "good.html").read_text() == link


def test_a_page_that_is_not_there_is_named(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="gone.html"):
        house_css.main((tmp_path / "gone.html",))


@pytest.mark.starts_process
@pytest.mark.full_path
@pytest.mark.parametrize("name", WORKS)
def test_a_page_completes_and_works_in_its_own_fonts_with_every_outside_request_unanswered(name: str, request: pytest.FixtureRequest) -> None:
    for tool in ("uv", "chromium"):
        if not shutil.which(tool):
            pytest.skip(f"no {tool} to drive the page with")
    done = subprocess.run(["uv", "run", "--quiet", "--with", "playwright", "python", "-", json.dumps([request.getfixturevalue(name), FAMILIES, WORKS[name]])],
                          input=PROBE, capture_output=True, text=True, timeout=180, env=os.environ)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == {"loaded": [["loaded"]] * len(FAMILIES), "threw": []}
