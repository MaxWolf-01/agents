"""The house tokens are declared in one file, `mx/skills/show/house-style/tokens.css`, which every page
this repo renders reads. Run: pytest test_house_tokens.py, or `make check`.

A copy of the tokens drifts from them, whole or in part. A colour token is a light-dark() pair of
values, and a pair of the house's own anywhere else is a copy of that token, however it is spaced
or minified; an override that changes either value is the page's own colour.
"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOKENS = Path("mx/skills/show/house-style/tokens.css")
PAIR = re.compile(r"light-dark\(((?:[^()]|\([^()]*\))*)\)")


def pairs(css: str) -> set[str]:
    return {re.sub(r"\b0\.", ".", re.sub(r"\s+", "", pair)).lower() for pair in PAIR.findall(css) if "," in pair}


@pytest.mark.starts_process
def test_only_tokens_css_declares_the_house_tokens() -> None:
    house = pairs((ROOT / TOKENS).read_text())
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True,
                             check=True).stdout.split("\0")
    copies = {name: sorted(found) for name in tracked if name and Path(name) != TOKENS and (ROOT / name).is_file()
              if (found := house & pairs((ROOT / name).read_bytes().decode(errors="ignore")))}
    assert copies == {}, ("these copy the house tokens: link or read tokens.css instead, and redeclare after it only "
                          "the tokens the page changes (show/house-style/SKILL.md)")
