"""`docs/how-a-ui-behaves.html` quotes each rule of the house style's "How a UI behaves" in its words, in
its order, and no rule it no longer has. Run: `make check`."""

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "docs" / "how-a-ui-behaves.html"
HOUSE_STYLE = ROOT / "mx" / "skills" / "show" / "house-style" / "SKILL.md"


def test_the_demo_quotes_every_rule_of_how_a_ui_behaves_as_the_house_style_words_it() -> None:
    assert demo_rules() == house_rules(), (
        "a rule of How a UI behaves and its pair on docs/how-a-ui-behaves.html change in the same commit")


def house_rules() -> list[str]:
    section = HOUSE_STYLE.read_text().split("\n## How a UI behaves\n", 1)[1].split("\n## ", 1)[0]
    bullets: list[str] = []
    for line in section.splitlines():
        if line.startswith("- "):
            bullets.append(line[2:])
        elif bullets and line[:1].isspace() and line.strip():
            bullets[-1] += " " + line
    return [plain(re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", bullet).replace("**", "").replace("`", ""))
            for bullet in bullets]


def demo_rules() -> list[str]:
    reader = RuleTexts()
    reader.feed(DEMO.read_text())
    return [plain(text) for text in reader.rules]


def plain(text: str) -> str:
    return " ".join(text.split())


class RuleTexts(HTMLParser):
    """The text of each `p.rule-text`, in page order."""

    def __init__(self) -> None:
        super().__init__()
        self.rules: list[str] = []
        self.inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "p" and "rule-text" in (dict(attrs).get("class") or "").split():
            self.inside = True
            self.rules.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag == "p":
            self.inside = False

    def handle_data(self, data: str) -> None:
        if self.inside:
            self.rules[-1] += data
