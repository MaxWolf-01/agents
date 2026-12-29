"""Each colour scheme under `mx/skills/show/house-style/schemes/` gives every colour the house style's Colour section asks of
one, readable where it is used. Run: pytest test_house_schemes.py, or `make check`.
"""

import itertools
import math
import re
from pathlib import Path

import pytest

import house_css

GROUNDS = ("ground", "ground-2", "over")
FLOORS = {"body": 7, "strong": 7} | dict.fromkeys(
    ("faint", "muted", "accent", "accent-2", "add", "del", "red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta"), 4.5)
"""The contrast each colour of text keeps on every ground."""
COLOURS = {*GROUNDS, "edge", *FLOORS}
APART = 0.08
"""How far apart, in OKLab, two neighbours of a chart's series stay for a colour-blind reader."""
SEEN_BY = {  # linear sRGB as seen with one cone missing: Machado, Oliveira and Fernandes 2009, severity 1
    "deuteranopia": ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881)),
    "protanopia": ((.152286, 1.052583, -.204868), (.114503, .786281, .099216), (-.003882, -.048116, 1.051998)),
}
SERIES = [colour for _, colour in sorted(re.findall(r"--series-(\d): var\(--([\w-]+)\);", house_css.TOKENS.read_text()))]
FILES = sorted(house_css.SCHEMES.iterdir())
SOOT = (house_css.SCHEMES / "soot.css").read_text()


def faults(css: str) -> list[str]:
    """What keeps a scheme's file from being one."""
    rule = re.fullmatch(r'\s*(?::where\(:root\), )?\[data-(day|night)="[\w-]+"\]\s*\{([^{}]*)\}\s*', re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    if not rule:
        return ['not one rule for [data-day="<name>"] or [data-night="<name>"]']
    half, declared = rule[1], dict(re.findall(r"--([\w-]+):\s*([^;]+);", rule[2]))
    colours = {name.removeprefix(f"{half}-"): value for name, value in declared.items() if name.startswith(f"{half}-")}
    wrong = [f"{name} is left out" for name in sorted(COLOURS - colours.keys())]
    wrong += [f"--{name} is none of a {half} scheme's colours" for name in declared if name.removeprefix(f"{half}-") not in COLOURS or not name.startswith(f"{half}-")]
    wrong += [f"{name} is {value}, not an opaque #rrggbb" for name, value in colours.items() if not re.fullmatch(r"#[0-9a-f]{6}", value)]
    if wrong:
        return wrong
    wrong += [f"{name} has {has:.2f}:1 on {ground}, and needs {floor}:1" for name, floor in FLOORS.items() for ground in GROUNDS
              if (has := contrast(colours[name], colours[ground])) < floor]
    wrong += [f"{a} and {b}, neighbours in a chart, are {far:.3f} apart with {eye}, and need {APART}" for eye in SEEN_BY
              for a, b in itertools.pairwise(SERIES) if (far := math.dist(oklab(colours[a], eye), oklab(colours[b], eye))) < APART]
    return wrong


def linear(colour: str) -> list[float]:
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]


def contrast(one: str, other: str) -> float:
    dark, light = sorted(math.sumprod((.2126, .7152, .0722), linear(c)) for c in (one, other))
    return (light + .05) / (dark + .05)


def oklab(colour: str, eye: str) -> list[float]:
    seen = [min(1, max(0, math.sumprod(row, linear(colour)))) for row in SEEN_BY[eye]]
    cones = [math.cbrt(math.sumprod(row, seen)) for row in (
        (.4122214708, .5363325363, .0514459929), (.2119034982, .6806995451, .1073969566), (.0883024619, .2817188376, .6299787005))]
    return [math.sumprod(row, cones) for row in (
        (.2104542553, .7936177850, -.0040720468), (1.9779984951, -2.4285922050, .4505937099), (.0259040371, .7827717662, -.8086757660))]


@pytest.mark.parametrize("scheme", FILES, ids=lambda scheme: scheme.stem)
def test_a_scheme_gives_every_colour_readable_where_it_is_used(scheme: Path) -> None:
    assert faults(scheme.read_text()) == []


@pytest.mark.parametrize(("was", "made", "fault"), [
    ("  --night-cyan: #6aa49c;\n", "", "cyan is left out"),
    ("--night-cyan", "--day-cyan", "--day-cyan is none of a night scheme's colours"),
    ("  --night-red:", "  --night-blur: #000000;\n  --night-red:", "--night-blur is none of a night scheme's colours"),
    ("--night-over: #0b0b0b", "--night-over: rgb(11 11 11 / 0.6)", "over is rgb(11 11 11 / 0.6), not an opaque #rrggbb"),
    ("--night-body: #e6dfd2", "--night-body: #8a8a8a", "body has "),
    ("--night-faint: #807e7a", "--night-faint: #7a7874", "faint has "),
    ("--night-blue: #6989aa", "--night-blue: #a88c78", "orange and blue, neighbours in a chart, are"),
    ('[data-night="soot"]', ":root", 'not one rule for [data-day="<name>"] or [data-night="<name>"]'),
])
def test_a_scheme_that_leaves_a_colour_out_or_cannot_be_read_is_refused_naming_it(was: str, made: str, fault: str) -> None:
    assert was in SOOT
    assert any(said.startswith(fault) for said in faults(SOOT.replace(was, made))), faults(SOOT.replace(was, made))


def test_a_page_that_links_tokens_css_has_every_scheme_too() -> None:
    assert re.findall(r'@import "schemes/([^"]+)";', house_css.TOKENS.read_text()) == [scheme.name for scheme in FILES]
