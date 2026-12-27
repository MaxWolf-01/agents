"""A page that wears the house style's keys.js binds no key of its own: one bound beside the list would work
unshown and unlisted. Its keys are among them for the colour schemes, which are the same on every page. Run: pytest test_house_keys.py, or `make check`."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = [page for directory in ("mx", "docs") for page in (ROOT / directory).rglob("*.html")
         if "pageKeys(" in page.read_text(errors="ignore")]


def test_a_page_with_a_key_list_listens_for_no_key_itself() -> None:
    assert {"demo.html", "how-a-ui-behaves.html", "report_page.html"} <= {page.name for page in PAGES}
    assert [page.name for page in PAGES if any(event in page.read_text() for event in ("keydown", "keyup", "keypress"))] == []


def test_a_page_with_a_key_list_lists_the_schemes_keys() -> None:
    assert [page.name for page in PAGES if "...schemeKeys" not in page.read_text()] == []
