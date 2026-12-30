"""A page takes its keys from the house style's keys.js, which opens and closes detail with `o` and `O` on every page that has some.
A page that listens for keys itself, or binds one of those two to something else, goes its own way, and is found here.
Run: pytest test_house_keys.py, or `make check`."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = {str(path.relative_to(ROOT)): path.read_text(errors="ignore")
           for directory in ("mx", "docs", "hypervisor/extension/src") for path in (ROOT / directory).rglob("*")
           if path.suffix in (".html", ".js", ".ts", ".py") and "node_modules" not in path.parts and not re.search(r"(^test_|\.test\.)", path.name)}
LISTENS = re.compile(r"""addEventListener\(\s*["']key(?:down|up|press)["']|\bonkey(?:down|up|press)\b""")
DETAIL_KEY = re.compile(r"""(?:\bkey:\s*(?:\[[^\]]*)?|\bdata-key=)["'][oO]["']""")
FOLDS = re.compile(r"""\bkey:\s*([^\n]*?),[^\n]*\bdoes:\s*["'`][^"'`]*\b(?:un)?(?:fold|collapse|expand)""")

THE_KEYS = {"mx/skills/show/house-style/keys.js", "mx/skills/show/house-style/schemes.js"}  # schemes.js: along its own card alone
# The hub takes only what the pages it frames leave it; in the others nothing opens or closes.
NEVER = {"mx/hub/page/main.ts", "mx/hub/page/released.js", "mx/hub/file_responses.py", "mx/bin/ratings.html", "docs/figures/story/story.js",
         "mx/skills/show/examples/cli-usage-scenarios-and-architecture.html"}
NOT_YET = {"mx/skills/session-page/page.js", "mx/skills/session-page/asks.js", "mx/skills/session-page/log.js", "mx/skills/tracker/board_page.py"}


def test_every_page_but_those_named_takes_its_keys_from_the_house_style() -> None:
    assert {path for path, source in SOURCES.items() if LISTENS.search(source)} == THE_KEYS | NEVER | NOT_YET


def test_a_page_with_a_key_list_opens_detail_by_the_pair_alone() -> None:
    pages = {path: source for path, source in SOURCES.items() if "pageKeys(" in source and path not in THE_KEYS | NEVER}
    assert {"mx/bin/diffview.html", "mx/bin/container-hub-landscape.html", "mx/skills/retro/report_page.html", "hypervisor/extension/src/talk/page.js"} <= set(pages)
    assert [path for path, source in pages.items() if DETAIL_KEY.search(source)] == [], "o or O bound to something else"
    assert [path for path, source in pages.items() if re.search("key(down|up|press)", source)] == [], "a key bound beside the list"
    # Enter does what a click on the highlighted file would
    assert [(path, key) for path, source in pages.items() for key in FOLDS.findall(source)] == [("mx/bin/diffview.html", '"Enter"')], "detail on another key"
