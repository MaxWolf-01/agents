"""The house's colours are declared in the schemes under `mx/skills/show/house-style/schemes/` alone, and every page this repo
renders takes them from there. Run: pytest test_house_tokens.py, or `make check`.

A colour written anywhere else is one no scheme reaches.
"""

import re
import subprocess
from pathlib import Path

import pytest

import house_css

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["mx/bin/container-hub.html", "mx/bin/diffview.html", "mx/skills/retro/report_page.html", "mx/skills/session-page/log.css",
         "mx/skills/session-page/log.js", "mx/skills/session-page/page.css", "mx/skills/session-page/page.js", "mx/skills/show/blind_test.py",
         "mx/skills/show/house-style/demo.html", "mx/skills/show/house-style/keys.js", "mx/skills/show/house-style/schemes.js",
         "mx/skills/show/house-style/tokens.css", "mx/skills/tracker/board_page.py", "docs/how-a-ui-behaves.html"]
COLOUR = re.compile(r"(?<![\w&])#(?:[0-9a-f]{6}|[0-9a-f]{3})\b(?!-)|\b(?:rgb|hsl|oklch|oklab)a?\([\d.]", re.I)
MASK = re.compile(r"mask-image:.*")  # what a mask is drawn in is no colour


def test_a_page_holds_no_colour_of_its_own() -> None:
    assert COLOUR.findall("a { color: #a8432a } b { color: rgb(160 60 40 / 0.09) } i { color: #c55 }") != []
    own = {page: found for page in PAGES if (found := COLOUR.findall(MASK.sub("", (ROOT / page).read_text())))}
    assert own == {}, "take a token (show/house-style/SKILL.md, Colour); a colour of the page's own stays as it is in every scheme"


@pytest.mark.starts_process
def test_only_the_schemes_declare_the_house_colours() -> None:
    declares = re.compile(r"--(?:day|night)-[\w-]+:\s*#[0-9a-f]{6};")
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0")
    copies = [name for name in tracked if name and (ROOT / name).is_file() and (ROOT / name).resolve().parent != house_css.SCHEMES
              and declares.search((ROOT / name).read_bytes().decode(errors="ignore"))]
    assert copies == [], "these copy a scheme: link or read tokens.css instead, and redeclare after it only the tokens the page changes"
