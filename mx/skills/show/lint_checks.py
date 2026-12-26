"""What the checks of render-lint and of `browsers` both launch: the script, the page a check's
body is set in, and a page that never comes to rest."""

from pathlib import Path

LINT = Path(__file__).parent / "render_lint.py"

# A check that measures text measures it in a face it brings, never in whatever a host's generic
# families resolve to: one host's serif is DejaVu Sans and another's has Times metrics, and a
# fixture fitting one fails on the other. Newsreader is the narrow face and IBM Plex Mono the wide
# one, copied from docs/figures/story/fonts/ (fonts.css there says where they were fetched from).
# Either face missing would fall back to the host's again, which the checks that measure each
# face's own advance catch.
FONTS = Path(__file__).parent / "fonts"
NARROW, WIDE = "Newsreader", "IBM Plex Mono"

FACES = f"""
  @font-face {{ font-family: "{NARROW}"; font-weight: 200 800; font-display: block; src: url({(FONTS / "newsreader-latin-opsz-normal.woff2").as_uri()}) }}
  @font-face {{ font-family: "{WIDE}"; font-display: block; src: url({(FONTS / "ibm-plex-mono-latin-400-normal.woff2").as_uri()}) }}
"""


def page_of(body: str) -> str:
    """The page a check's body is set in, in the narrow face unless the body says otherwise."""
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{FACES}  body {{ font-family: "{NARROW}"; margin: 0 }}</style></head>
<body>{body}</body></html>
"""


# A page that never comes to rest, so there is no moment at which measuring it means anything.
RESTLESS = """
<div style="position:relative;height:200px">
  <span id="pacer" style="position:absolute;left:20px;top:10px">A label that never stops</span>
</div>
<script>let n = 0; setInterval(() => document.getElementById("pacer").style.top = (10 + (n = (n + 13) % 90)) + "px", 60)</script>
"""
