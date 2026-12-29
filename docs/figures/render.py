#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright", "tyro"]
# ///
"""Render each figure the mx README embeds to PNG, both color schemes, at 2x, into mx/assets/.

`<name>.html` -> `<name>-light.png` and `<name>.png` (dark), for each `<name>` the README embeds as
`assets/<name>.png`. The scheme arrives as the emulated system preference, the way a reader's does;
the toggle button is hidden for the shot. The shot is of the body element, so the image is the
figure's own height whatever the viewport. Each PNG goes through `compress.py` once written, and
each figure's HTML is recorded beside its PNGs (`rendered_from.py`), with this script and the house
tokens it links. A run renders only the figures `due()` names, so it rewrites only those an edit
reached.

Examples:

    docs/figures/render.py
    docs/figures/render.py --check
"""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager as ContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path

import tyro

import rendered_from

RENDERER = Path(__file__)
HERE = RENDERER.parent
README = HERE.parents[1] / "mx" / "README.md"
ASSETS = README.parent / "assets"
TOKENS = README.parent / "skills" / "show" / "house-style" / "tokens.css"  # every figure here links it, and FONTS
FONTS = README.parent / "skills" / "show" / "fonts"
CHROMIUM = shutil.which("chromium")
SCHEMES = {"light": "-light.png", "dark": ".png"}


def embedded() -> list[Path]:
    """The figures here whose render the README shows."""
    names = set(re.findall(r"assets/([\w-]+?)(?:-light)?\.png", README.read_text()))
    return sorted(html for html in HERE.glob("*.html") if html.stem in names)


@dataclass
class Args:
    check: bool = False
    """Render nothing: exit 1, naming each image under mx/assets/ whose sources changed since its render or
    that has no record of them, and each figure here with one color scheme's PNG under mx/assets/ and not
    the other's."""


def check() -> list[str]:
    problems = [line for lines in rendered_from.stale().values() for line in lines]
    for html in sorted(HERE.glob("*.html")):
        light, dark = (ASSETS / (html.stem + suffix) for suffix in SCHEMES.values())
        if light.is_file() != dark.is_file():
            have, lack = (light, dark) if light.is_file() else (dark, light)
            problems.append(f"docs/figures/{html.name}: mx/assets/{have.name} is there and {lack.name} is not")
    return problems


def due() -> list[Path]:
    """The embedded figures to render: those with a PNG missing, no record, or a source moved since their render."""
    stale = rendered_from.stale()
    return [html for html in embedded()
            if html.stem in stale or not all((ASSETS / (html.stem + suffix)).is_file() for suffix in SCHEMES.values())]


Shoot = Callable[[Path, str, Path], None]  # (figure's HTML, color scheme, PNG to write)


def render(camera: Callable[[], ContextManager[Shoot]] | None = None) -> None:
    """Shoot each figure `due()` names in both schemes, then record it once its PNGs are final, so a run that
    dies partway leaves its figures due for the next one."""
    figures = due()
    if not figures:
        return
    with (camera or chromium)() as shoot:
        for html in figures:
            for scheme, suffix in SCHEMES.items():
                shoot(html, scheme, ASSETS / (html.stem + suffix))
    for html in figures:
        rendered_from.record(html.stem, RENDERER, RENDERER, html, TOKENS, *sorted(TOKENS.parent.glob("schemes/house-*.css")), *sorted(FONTS.glob("*.css")), *sorted(FONTS.glob("*.woff2")))  # an edit to this script redraws it too


@contextmanager
def chromium() -> Iterator[Shoot]:
    """Chromium shooting each figure's body, and every PNG it wrote put through `compress.py` on a clean exit."""
    from playwright.sync_api import sync_playwright

    written = []
    with sync_playwright() as p:
        # the run it belongs to, as `browsers --help` defines it
        browser = p.chromium.launch(executable_path=CHROMIUM,
                                    args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
        page = browser.new_page(viewport={"width": 1312, "height": 400}, device_scale_factor=2)

        def shoot(html: Path, scheme: str, out: Path) -> None:
            page.emulate_media(color_scheme=scheme)
            page.goto(html.resolve().as_uri())
            page.add_style_tag(content=".scheme{display:none}")
            page.wait_for_load_state("networkidle")
            page.locator("body").screenshot(path=str(out))
            written.append(str(out))

        yield shoot
        browser.close()
    subprocess.run([str(HERE / "compress.py"), *written], check=True)


def main(args: Args) -> None:
    if not args.check:
        render()
    elif problems := check():
        sys.exit("\n".join(problems))


if __name__ == "__main__":
    main(tyro.cli(Args, description=__doc__))
