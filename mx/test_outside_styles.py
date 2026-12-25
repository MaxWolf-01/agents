"""No page in this repo asks another host for a font or a stylesheet: on a connection that hangs, the browser holds back the
scripts after such a link until it answers. Run: pytest test_outside_styles.py, or `make check`.

A page is found in whatever file writes it, so every tracked file is read.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ELSEWHERE = r"""["']?(?:https?:)?//"""
ASKS = re.compile(rf"""<link\b(?=[^>]*\brel=["']?(?:stylesheet|preconnect|preload))[^>]*\bhref={ELSEWHERE}[^>]*>"""
                  rf"""|@import\s+(?:url\(\s*)?{ELSEWHERE}[^;]*|@font-face\s*\{{[^}}]*url\(\s*{ELSEWHERE}[^)]*""", re.I)


@pytest.mark.parametrize("asks", [
    '<{}link rel="stylesheet" href="https://fonts.example/css2?family=Newsreader">',
    "<{}link href='//fonts.example/a.css'\n  rel=stylesheet>",
    '<{}link rel="preconnect" href="https://fonts.example" crossorigin>',
    '@{}import url("https://fonts.example/a.css");',
    '@{}font-face {{ font-family: "N"; src: local("N"), url(https://fonts.example/n.woff2) }}',
])
def test_each_way_to_ask_another_host_is_found(asks: str) -> None:
    assert ASKS.search(asks.format(""))


@pytest.mark.starts_process
def test_no_page_asks_another_host_for_a_font_or_a_stylesheet() -> None:
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0")
    asking = {name: found for name in tracked if name and (ROOT / name).is_file()
              if (found := [m[0] for m in ASKS.finditer((ROOT / name).read_bytes().decode(errors="ignore"))])}
    assert asking == {}, "link show's fonts/fonts.css and house-style/tokens.css, or fill the page with `house-css` (show/house-style/SKILL.md)"
