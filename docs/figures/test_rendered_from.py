"""Which figures a render run rewrites: those an edit reached, and none of the others."""

import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import render  # noqa: E402
import rendered_from  # noqa: E402

FIGURES = ("landing", "session-boundary", "ticket-life", "workflow-map")


@contextmanager
def camera(shot: list[str], fail_after: int | None = None):
    """Stands in for chromium: writes each PNG from its figure's HTML and notes the figure shot."""
    def shoot(html: Path, scheme: str, out: Path) -> None:
        if fail_after is not None and len(shot) == fail_after:
            raise RuntimeError("the browser died")
        out.write_text(f"{scheme}: {html.read_text()}")
        if html.stem not in shot:
            shot.append(html.stem)
    yield shoot


def run(fail_after: int | None = None) -> list[str]:
    """One render run: the figures it shot, in order."""
    shot: list[str] = []
    render.render(lambda: camera(shot, fail_after))
    return shot


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A checkout whose README embeds four figures, each rendered once by `render.py` as it is now."""
    figures, assets = tmp_path / "docs" / "figures", tmp_path / "mx" / "assets"
    figures.mkdir(parents=True)
    assets.mkdir(parents=True)
    (tmp_path / "mx" / "README.md").write_text("".join(f"![](assets/{stem}.png)\n" for stem in FIGURES))
    (figures / "render.py").write_text("# the renderer\n")
    tokens = tmp_path / "mx" / "skills" / "show" / "house-style" / "tokens.css"
    tokens.parent.mkdir(parents=True)
    tokens.write_text(":root { --ground: light-dark(#fff, #000); }\n")
    (tokens.parent / "schemes").mkdir()
    (tokens.parent / "schemes" / "house-day.css").write_text(":root { --day-ground: #fff; }\n")
    fonts = tmp_path / "mx" / "skills" / "show" / "fonts"
    fonts.mkdir()
    (fonts / "fonts.css").write_text("/* the faces */\n")
    for stem in FIGURES:
        (figures / f"{stem}.html").write_text(f"<p>{stem}</p>\n")
    monkeypatch.setattr(render, "RENDERER", figures / "render.py")
    monkeypatch.setattr(render, "HERE", figures)
    monkeypatch.setattr(render, "README", tmp_path / "mx" / "README.md")
    monkeypatch.setattr(render, "ASSETS", assets)
    monkeypatch.setattr(render, "TOKENS", tokens)
    monkeypatch.setattr(render, "FONTS", fonts)
    monkeypatch.setattr(rendered_from, "ROOT", tmp_path)
    monkeypatch.setattr(rendered_from, "ASSETS", assets)
    assert run() == list(FIGURES)
    return tmp_path


def test_a_render_after_no_edit_rewrites_no_figure(checkout: Path) -> None:
    assert run() == []


def test_an_edit_to_one_figure_rewrites_that_figure_alone(checkout: Path) -> None:
    (checkout / "docs/figures/ticket-life.html").write_text("<p>ticket-life, redrawn</p>\n")

    assert run() == ["ticket-life"]
    assert (checkout / "mx/assets/ticket-life.png").read_text() == "dark: <p>ticket-life, redrawn</p>\n"
    assert run() == []


@pytest.mark.parametrize("source", ["house-style/tokens.css", "house-style/schemes/house-day.css", "fonts/fonts.css"])
def test_an_edit_to_the_house_tokens_or_fonts_rewrites_every_figure(checkout: Path, source: str) -> None:
    (checkout / "mx/skills/show" / source).write_text(":root { --ground: light-dark(#eee, #111); }\n")

    assert run() == list(FIGURES)


def test_an_edit_to_the_renderer_rewrites_every_figure_it_rendered(checkout: Path) -> None:
    (checkout / "docs/figures/render.py").write_text("# the renderer, changed\n")

    assert run() == list(FIGURES)


@pytest.mark.parametrize("missing", ["landing-light.png", "landing.png"])
def test_a_figure_missing_a_png_or_its_record_is_rendered(checkout: Path, missing: str) -> None:
    (checkout / "mx/assets" / missing).unlink()
    (checkout / "mx/assets/workflow-map.rendered-from.json").unlink()
    for png in ("session-boundary.png", "session-boundary-light.png"):
        (checkout / "mx/assets" / png).unlink()

    assert run() == ["landing", "session-boundary", "workflow-map"]


def test_a_run_that_dies_partway_leaves_every_figure_it_shot_due(checkout: Path) -> None:
    (checkout / "docs/figures/render.py").write_text("# the renderer, changed\n")

    with pytest.raises(RuntimeError):
        run(fail_after=2)

    assert run() == list(FIGURES)


def test_the_check_names_the_pngs_of_a_figure_whose_source_moved(checkout: Path) -> None:
    (checkout / "docs/figures/ticket-life.html").write_text("<p>ticket-life, redrawn</p>\n")

    assert render.check() == ["mx/assets/ticket-life-light.png, mx/assets/ticket-life.png: docs/figures/ticket-life.html "
                              "changed since it was rendered; docs/figures/render.py renders it again"]
