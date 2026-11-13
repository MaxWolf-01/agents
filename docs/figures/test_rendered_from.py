"""Which figures a render run rewrites: those an edit reached, and none of the others."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import render  # noqa: E402
import rendered_from  # noqa: E402

FIGURES = ("landing", "ticket-life", "workflow-map", "session-boundary")


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout whose README embeds four figures, each rendered and recorded by `render.py` as it is now."""
    figures, assets = tmp_path / "docs" / "figures", tmp_path / "mx" / "assets"
    figures.mkdir(parents=True)
    assets.mkdir(parents=True)
    (tmp_path / "mx" / "README.md").write_text("".join(f"![](assets/{stem}.png)\n" for stem in FIGURES))
    (figures / "render.py").write_text("# the renderer\n")
    for stem in FIGURES:
        (figures / f"{stem}.html").write_text(f"<p>{stem}</p>\n")
    monkeypatch.setattr(render, "RENDERER", figures / "render.py")
    monkeypatch.setattr(render, "HERE", figures)
    monkeypatch.setattr(render, "README", tmp_path / "mx" / "README.md")
    monkeypatch.setattr(render, "ASSETS", assets)
    monkeypatch.setattr(rendered_from, "ROOT", tmp_path)
    monkeypatch.setattr(rendered_from, "ASSETS", assets)
    for stem in FIGURES:
        (assets / f"{stem}.png").write_bytes(b"dark")
        (assets / f"{stem}-light.png").write_bytes(b"light")
        render.record(figures / f"{stem}.html")
    return tmp_path


def due(checkout: Path) -> list[str]:
    return [html.stem for html in render.due()]


def test_a_render_after_no_edit_rewrites_no_figure(checkout: Path) -> None:
    assert due(checkout) == []


def test_an_edit_to_one_figure_rewrites_that_figure_alone(checkout: Path) -> None:
    (checkout / "docs/figures/ticket-life.html").write_text("<p>ticket-life, redrawn</p>\n")

    assert due(checkout) == ["ticket-life"]


def test_an_edit_to_the_renderer_rewrites_every_figure_it_rendered(checkout: Path) -> None:
    (checkout / "docs/figures/render.py").write_text("# the renderer, changed\n")

    assert due(checkout) == sorted(FIGURES)


@pytest.mark.parametrize("missing", ["landing-light.png", "landing.png"])
def test_a_figure_missing_a_png_or_its_record_is_rendered(checkout: Path, missing: str) -> None:
    (checkout / "mx/assets" / missing).unlink()
    (checkout / "mx/assets/workflow-map.rendered-from.json").unlink()
    for png in ("session-boundary.png", "session-boundary-light.png"):
        (checkout / "mx/assets" / png).unlink()

    assert due(checkout) == ["landing", "session-boundary", "workflow-map"]
