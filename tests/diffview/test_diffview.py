"""What diffview holds in memory: the pages the hub has it render anew."""

import json
from pathlib import Path
from types import ModuleType

import pytest

from check import bin_module

@pytest.fixture(scope="module")
def diffview() -> ModuleType:
    loaded = bin_module("diffview")
    loaded.fetch_hljs = lambda langs: ""
    return loaded


# --- the pages the hub has rendered anew


def test_pages_rendered_anew_stay_within_the_bytes_allowed_them(diffview: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    data = json.loads((Path(__file__).parent / "before-packed.json").read_text())
    first, second, third, fourth = pages = [
        f'<!-- Template for bin/diffview: -->\n<meta name="diffview-code" content="0123456789abcdef">\n<script>\nconst DATA = {json.dumps({**data, "title": f"page {n}"})};\n</script>'.encode() for n in range(4)]
    size = len(diffview.on_current_template(first))
    diffview.RENDERED_ANEW.clear()
    monkeypatch.setattr(diffview, "ANEW_BYTES", int(size * 2.5))
    shown = {page: diffview.on_current_template(page) for page in (first, second, first, third)}
    assert all(f"page {n}".encode() in shown[page] for n, page in enumerate(pages[:3])), "each page is answered, held or not"
    assert list(diffview.RENDERED_ANEW.values()) == [shown[first], shown[third]], "the two that fit are the ones asked for last"
    assert diffview.on_current_template(shown[first]) is None, "a page on the current template is served as it is"
    monkeypatch.setattr(diffview, "ANEW_BYTES", size // 2)
    assert b"page 3" in diffview.on_current_template(fourth), "a page over the bound alone is answered"
    assert not diffview.RENDERED_ANEW, "and not held"
