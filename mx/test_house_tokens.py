"""The house's colours are declared in the schemes under `mx/skills/show/house-style/schemes/` alone, and every page this repo
renders takes them from there. Run: pytest test_house_tokens.py, or `make check`.

A colour written anywhere else is one no scheme reaches.
"""

import re
from pathlib import Path

import house_css

ROOT = Path(__file__).resolve().parent.parent
WRITTEN = {str(path.relative_to(ROOT)): path.read_bytes().decode(errors="ignore")
           for folder in ("mx", "docs", "bin") for path in (ROOT / folder).rglob("*")
           if path.suffix in {"", ".css", ".html", ".js", ".md", ".py", ".ts"} and path.is_file()
           and path.parent != house_css.SCHEMES and not path.name.startswith("test_") and not path.name.endswith(".test.ts")}
OWN = {
    "mx/bin/ratings.html": "the page white of what it frames, and a sample of the day and the night an image is judged on",
    "mx/hub/file_responses.py": "a strip in a page of any origin, which may hold no tokens",
}
COLOUR = re.compile(r"(?<![\w&])#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})\b(?!-)|\b(?:rgb|hsl|hwb|oklch|oklab)a?\([\d.]", re.I)
NO_COLOUR = re.compile(r"var\(--[\w-]+,[^()]*\)|mask(?:-image)?:.*")  # what stands in on a page with no tokens, and what a mask is drawn in


def test_a_page_that_takes_the_tokens_holds_no_colour_of_its_own() -> None:
    pages = {name: text for name, text in WRITTEN.items() if name not in OWN and not name.endswith(".md") and re.search(r"var\(--(?:ground|edge|body|accent)\b", text)}
    assert {"mx/bin/diffview.html", "mx/bin/container-hub.html", "mx/hub/page/main.ts", "mx/skills/tracker/board_page.py", "mx/skills/session-page/log.css"} <= {*pages}
    own = {name: found for name, text in pages.items() if (found := COLOUR.findall(NO_COLOUR.sub("", text)))}
    assert own == {}, "take a token (show/house-style/SKILL.md, Colour); a colour of the page's own stays as it is in every scheme"


def test_only_the_schemes_declare_the_house_colours() -> None:
    declared = {(half, colour): value.lower() for scheme in house_css.SCHEMES.glob("house-*.css")
                for half, colour, value in re.findall(r"--(day|night)-([\w-]+):\s*(#\w{6})", scheme.read_text())}
    pairs = {(value, declared["night", colour]) for (half, colour), value in declared.items() if half == "day"}
    assert len(pairs) > 10
    copies = [name for name, text in WRITTEN.items() if re.search(r"--(?:day|night)-[\w-]+:\s*#[0-9a-f]{3,8}\b", text, re.I)
              or pairs & {*re.findall(r"light-dark\(\s*(#\w{6})\s*,\s*(#\w{6})\s*\)", text.lower())}]
    assert copies == [], "these copy a scheme: link or read tokens.css instead, and redeclare after it only the tokens the page changes"
