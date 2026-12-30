"""A page that wears the house style's keys.js binds no key of its own: one bound beside the list would work
unshown and unlisted. Run: pytest test_house_keys.py, or `make check`."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = {"diffview.html": ROOT / "mx/diffview/page/main.ts"}
"""The pages whose script is beside them in TypeScript, by name."""


def code(page: Path) -> str:
    return page.read_text(errors="ignore") + (SCRIPTS[page.name].read_text() if page.name in SCRIPTS else "")


PAGES = [page for directory in ("mx", "docs") for page in (ROOT / directory).rglob("*.html") if "pageKeys(" in code(page)]


def test_a_page_with_a_key_list_listens_for_no_key_itself() -> None:
    assert {"demo.html", "diffview.html", "how-a-ui-behaves.html", "report_page.html"} <= {page.name for page in PAGES}
    assert [page.name for page in PAGES if any(event in code(page) for event in ("keydown", "keyup", "keypress"))] == []
