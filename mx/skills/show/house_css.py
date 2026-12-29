#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro"]
# ///
"""The house style's CSS as one piece that loads nothing: the fonts, as data in their `@font-face` rules, then every
colour scheme, then the house tokens. About 420 KB.

With no page, it goes to stdout. Each page given has it written into its head, in place, as `<style data-house>`: where
the page links `tokens.css` or `fonts.css`, the links making way for it, or over the one an earlier run wrote, so a
second run brings a page up to date. A page that loads the house's `schemes.js` or `keys.js` gets it written
in too, as `<script data-house="schemes">`, and a link to Google's fonts goes. Everything else on the page stays as it is, its own rules
after the house's still winning over them.

Exits 1, naming the page and writing none, where one cannot be read, or has neither a link nor an earlier `<style data-house>`.

Examples:

    house-css agent/show/map-columns/index.html
    house-css > src/house.css
"""

import base64
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FACES = HERE / "fonts" / "fonts.css"
TOKENS = HERE / "house-style" / "tokens.css"
SCHEMES = HERE / "house-style" / "schemes"
SCRIPTS = {name: HERE / "house-style" / f"{name}.js" for name in ("schemes", "keys")}

PLACE = re.compile(r"""<link\b[^>]*\bhref=["']?(?:[^"'>\s]*/)?(?:tokens|fonts)\.css["']?[^>]*>|<style data-house>.*?</style>""", re.S)
SCRIPT_PLACE = re.compile(r"""<script\b[^>]*\bsrc=["']?(?:[^"'>\s]*/)?(schemes|keys)\.js["']?[^>]*></script>"""
                          r"""|<script data-house(?:="(\w+)")?>.*?</script>""", re.S)  # one with no name, from an earlier house-css, is keys.js
GOOGLES = re.compile(r"<link\b[^>]*//fonts\.(?:googleapis|gstatic)\.com[^>]*>\s*")


def main(pages: tuple[Path, ...] = (), /) -> None:
    """
    Args:
        pages: HTML pages to write the CSS into.
    """
    css = house_css()
    if not pages:
        sys.stdout.write(css)
        return
    texts = {}
    for page in pages:
        try:
            texts[page] = GOOGLES.sub("", page.read_text())
        except OSError as e:
            sys.exit(str(e))
        except UnicodeDecodeError:
            sys.exit(f"{page}: not UTF-8")
    if bare := [str(page) for page, text in texts.items() if not PLACE.search(text)]:
        sys.exit(f'{", ".join(bare)}: nowhere to write the house CSS; put <link rel="stylesheet" href="tokens.css"> '
                 "in the head, before the page's own styles")
    for page, text in texts.items():
        page.write_text(filled(text, css))


def house_css() -> str:
    def data(url: re.Match) -> str:
        return f"url(data:font/woff2;base64,{base64.b64encode((FACES.parent / url[1]).read_bytes()).decode()})"
    return re.sub(r"url\(([\w-]+\.woff2)\)", data, FACES.read_text()) + house_tokens()


def house_tokens() -> str:
    """`tokens.css` with every scheme there is in place of the ones it imports."""
    schemes = "".join(scheme.read_text() for scheme in sorted(SCHEMES.glob("*.css")))
    return schemes + re.sub(r'@import "schemes/[^"]*";\n', "", TOKENS.read_text())


def filled(page: str, css: str) -> str:
    """`page` with `css` at the first place it has for it, its other places gone, and each house script where it loads that."""
    page = SCRIPT_PLACE.sub(lambda m: f'<script data-house="{(name := m[1] or m[2] or "keys")}">\n{SCRIPTS[name].read_text()}</script>', page)
    first = PLACE.search(page)
    return page[:first.start()] + f"<style data-house>\n{css}</style>" + PLACE.sub("", page[first.end():])


if __name__ == "__main__":  # pragma: no cover: the full-path check of a page that stands alone runs the command
    import tyro  # here, for the pages that import this without it

    tyro.cli(main, description=__doc__)
