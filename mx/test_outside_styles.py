"""No page in this repo asks another host for a font or a stylesheet: on a connection that hangs, the browser holds back the
scripts after such a link until it answers. Run: pytest test_outside_styles.py, or `make check`.

A page is found in whatever file writes it, so every text file is read, but those a tool installed or built.
A link a script puts together as it runs is not seen here.
"""

import functools
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILT = {"node_modules", "__pycache__", "site"}  # site: docs/figures/story/build.py's output
ELSEWHERE = r"""["']?(?:https?:)?//(?!127\.0\.0\.1)"""
ASKS = re.compile(rf"""<link\b(?=[^>]*\brel\s*=[^>]*(?:stylesheet|preconnect|preload))[^>]*\bhref\s*=\s*{ELSEWHERE}[^>]*>"""
                  rf"""|@import\s+(?:url\(\s*)?{ELSEWHERE}[^;]*|@font-face\s*\{{[^}}]*url\(\s*{ELSEWHERE}[^)]*""", re.I)


@pytest.mark.parametrize("asks", [
    '<{}link rel="stylesheet" href="https://fonts.example/css2?family=Newsreader">',
    "<{}link href = '//fonts.example/a.css'\n  rel='alternate stylesheet'>",
    '<{}link rel="preconnect" href="https://fonts.example" crossorigin>',
    '@{}import url("https://fonts.example/a.css");',
    '@{}font-face {{ font-family: "N"; src: local("N"), url(https://fonts.example/n.woff2) }}',
])
def test_each_way_to_ask_another_host_is_found(asks: str) -> None:
    assert ASKS.search(asks.format(""))


def test_no_page_asks_another_host_for_a_font_or_a_stylesheet() -> None:
    asking = {name: found for name, text in written().items() if (found := [m[0] for m in ASKS.finditer(text)])}
    assert asking == {}, "link show's fonts/fonts.css and house-style/tokens.css, or fill the page with `house-css` (show/house-style/SKILL.md)"


def test_the_fonts_are_named_in_one_file() -> None:
    assert [name for name, text in written().items() if re.search(r"@font-face\s*\{", text)] == ["mx/skills/show/fonts/fonts.css"]


@functools.cache
def written() -> dict[str, str]:
    """Each text file here a page may be written from, by its path."""
    files = [f for top in ("base-harness", "bin", "claude", "docs", "hypervisor", "mx", "tests", "tools") for f in (ROOT / top).rglob("*")
             if f.is_file() and BUILT.isdisjoint(f.relative_to(ROOT).parts)]
    return {str(f.relative_to(ROOT)): f.read_bytes().decode(errors="ignore") for f in files}
