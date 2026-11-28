"""The house tokens are declared in one file, `mx/skills/house-style/tokens.css`, which every page
this repo renders reads. Run: pytest test_house_tokens.py, or `make check`.

A copy of the tokens drifts from them: the board and the retro's report page each carried one, and
the README's figures carried one the tokens had since moved past. Every copy declares `--ground`,
and nothing has reason to override it, so its declaration is what marks a copy.
"""

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKENS = Path("mx/skills/house-style/tokens.css")
DECLARES_GROUND = re.compile(r"--ground\s*:")


def test_only_tokens_css_declares_the_house_tokens() -> None:
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True,
                             check=True).stdout.split("\0")
    copies = [name for name in tracked if name and Path(name) != TOKENS and (ROOT / name).is_file()
              and DECLARES_GROUND.search((ROOT / name).read_bytes().decode(errors="ignore"))]
    assert copies == [], "these declare the house tokens: read tokens.css instead"
