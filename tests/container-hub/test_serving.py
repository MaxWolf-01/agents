"""What the hub serves of a file, and as what: under /f/, in the pages it writes, and in a frame of the hub tab."""

import json
import queue
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from fakes import InProcess, World, page, process_kept
from hub_checks import ORCHESTRATOR
from hub.session.facts import git_env
from hub.file_responses import TOKENS, admits_hub, content_type, house_font, listing, markdown_page, renders_with, stream_headers, unreachable_page

PAGES = ["chart.png", "clip.mp4", "diagram.svg", "notes.md", "other.html", "pages", "talk.ogg"]
LOADS = {"style": ["style.css"], "script": ["app.js", "app.mjs"], "image": ["chart.png", "diagram.svg"],
         "font": ["face.ttf", "face.woff2"], "audio": ["clip.mp4", "talk.ogg"], "video": ["clip.mp4", "talk.ogg"],
         "track": ["subs.vtt"], "document": PAGES, "iframe": PAGES}
"""What a page renders with, by the kind of request the browser names (Sec-Fetch-Dest)."""


def test_beside_an_opened_page_each_kind_of_load_gets_what_a_page_renders_with(w: InProcess) -> None:
    beside = w.home / "notes"
    names = sorted({name for loaded in LOADS.values() for name in loaded} | {".env", "data.json", "config.yaml"})
    (beside / "pages").mkdir(parents=True)  # a directory is the page its address serves
    files = {name: beside / name if name == "pages" else page(beside / name, "x") for name in names}
    given = lambda dest: [name for name in names if renders_with(dest, files[name])]
    assert {dest: given(dest) for dest in LOADS} == LOADS
    assert given("empty") == [], "a script's fetch() loads none"
    assert given(None) == names, "a request naming no kind comes from no browser, and loads every one"


def test_what_diffview_keeps_beside_an_opened_page_is_served_whole(w: InProcess) -> None:
    beside = w.home / "notes"
    w.opened(page(beside / "other.html"), ORCHESTRATOR)
    assert [w.hub.serving.serving(beside / f"{name}.state.json") for name in ("other.html", "nopage.html")] == ["whole", "rendered"]


def test_a_page_opened_while_another_is_looked_up_breaks_neither(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    beside = w.home / "notes"
    w.opened(page(beside / "one.html"), ORCHESTRATOR)
    broad, opened = w.hub.serving.too_broad, w.hub.kept.opened
    monkeypatch.setattr(w.hub.serving, "too_broad", lambda directory: opened.add(beside / f"{len(opened)}.html") or broad(directory))
    assert w.hub.serving.serving(page(w.home / "elsewhere.png")) is None


@pytest.fixture
def real(tmp_path: Path) -> Iterator[World]:
    with process_kept():
        yield World(scratch=tmp_path)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_repos_own_git_config_runs_nothing_when_one_of_its_files_is_asked_for(real: World) -> None:
    repo, ran = real.repo("unpacked", []), real.home / "ran"
    real.git(repo, "config", "core.fsmonitor", f"touch {ran};:")
    assert (real.hub.serving.serving(repo / "README.md"), ran.exists()) == ("whole", False)


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_clones_directory_shaped_as_a_repo_is_not_read_as_one(real: World) -> None:
    """Through the hub's own git, and through what runs git for it."""
    clone, ran = real.repo("cloned", []), real.home / "ran"
    inner = clone / "inner"
    (inner / "agent" / "tickets").mkdir(parents=True)
    page(inner / "page.html", "x")
    real.git(inner, "init", "-q", "--bare", ".")
    for setting in (("core.bare", "false"), ("core.worktree", "."), ("alias.x", f"!touch {ran}"), ("core.fsmonitor", f"touch {ran};:")):
        real.git(inner, "--git-dir=.", "config", *setting)
    real.git(inner, "--git-dir=.", "--work-tree=.", "add", "page.html")
    ran.unlink(missing_ok=True)
    assert (real.hub.serving.serving(inner / "page.html"), ran.exists()) == (None, False)
    subprocess.run(["git", "x"], cwd=inner, env=git_env(), capture_output=True, check=False)
    assert not ran.exists()


def test_a_frame_ancestors_source_admits_the_hub_tab_where_csp_says_it_would() -> None:
    """The tab on the tailnet, as tailscale serve puts it, is an https origin on a port of its own. CSP's own rules, a
    source with no port naming 443, read loosely where an http source would count for an https tab once upgraded."""
    tab, loopback = "https://pc.example.ts.net:8377", "http://127.0.0.1:8377"
    admitted = {"*": True, "https:": True, "http:": True, "'self'": False, tab: True, "http://pc.example.ts.net:8377": True,
                "pc.example.ts.net:8377": True, "https://pc.example.ts.net:*": True, "https://pc.example.ts.net": False,
                "https://zephyrus.example.ts.net:8377": False, loopback: False}
    assert {source: admits_hub(source, tab) for source in admitted} == admitted
    assert [admits_hub(source, loopback) for source in ("https:", "https://127.0.0.1:8377", "127.0.0.1:8377")] == [False, False, True]


def test_every_page_the_hub_writes_takes_the_house_palette_from_the_stylesheet_it_serves(w: InProcess) -> None:
    w.registered(ORCHESTRATOR, cwd=w.home)
    pages = {"the hub tab": w.hub.tab.read_text(), "a markdown file": markdown_page(Path("n.md"), b"# n").decode(),
             "a stand-in": w.hub.serving.stand_in_page(w.view(ORCHESTRATOR)).decode(), "a directory's listing": listing(w.home).decode(),
             "a peer that does not answer": unreachable_page("pc", None, "timed out", False).decode()}
    palette = re.findall(r"--([\w-]+):\s*(?:light-dark|color-mix)", TOKENS.read_text())
    of_its_own = re.compile(rf"--({'|'.join(palette)})\s*:")
    link = '<link rel="stylesheet" href="/static/tokens.css">'
    assert palette and {name: (link in text, of_its_own.findall(text)) for name, text in pages.items()} == dict.fromkeys(pages, (True, []))
    fonts = '<link rel="stylesheet" href="/static/fonts/fonts.css">'
    assert [name for name, text in pages.items() if fonts in text] == ["the hub tab", "a markdown file"]


@pytest.mark.parametrize(("name", "status", "kind"), [
    ("fonts.css", 200, "text/css; charset=utf-8"), ("newsreader-latin-opsz-normal.woff2", 200, "font/woff2"),
    ("no-such-face.woff2", 404, "text/plain"), ("OFL-Newsreader.txt", 404, "text/plain"), ("../house-style/tokens.css", 404, "text/plain"),
])
def test_the_house_fonts_are_served_and_nothing_else_beside_them(name: str, status: int, kind: str) -> None:
    assert house_font(name)[::2] == (status, kind)


@pytest.mark.parametrize(("name", "body", "kind"), [
    *((name, b"a = 1\n", "text/plain; charset=utf-8") for name in ("periods.toml", "a.yaml", "flake.nix", "run.sh", "notes.md")),
    ("index.html", b"a = 1\n", "text/html"), ("data.json", b"a = 1\n", "application/json"), ("fig.png", b"a = 1\n", "image/png"),
    ("paper.pdf", b"a = 1\n", "application/pdf"), ("blob", b"\xff\xfe\x00", "application/octet-stream"),
    ("out.zip", b"PK\x03\x04\xff", "application/zip")])
def test_text_a_browser_would_download_is_served_as_plain_text_and_the_rest_as_what_it_is(name: str, body: bytes, kind: str) -> None:
    assert content_type(Path(name), body) == kind


def test_a_markdown_file_is_served_rendered(w: InProcess) -> None:
    source = (b"---\nstatus: open\n---\n\n# The *plan*\n\n| a | b |\n| - | - |\n| 1 | 2 |\n\n"
              b"[up](../other.md) [home](~/x.md) [abs](/tmp/y.md) <script>alert(1)</script>\n")
    rendered = markdown_page(Path("notes.md"), source).decode()
    assert "<title>The *plan*</title>" in rendered and "<em>plan</em></h1>" in rendered and "<td>1</td>" in rendered
    assert '<pre class="front">status: open</pre>' in rendered, "its frontmatter as the YAML it is"
    links = [target for target in ("../other.md", f"{w.home.as_uri()}/x.md", "file:///tmp/y.md") if f'href="{target}"' in rendered]
    assert len(links) == 3, "a relative link left to resolve beside it, an absolute or a ~ path a file:// URL"
    shown = rendered.split('<main class="prose">')[1].split("</main>")[0]
    assert "<script>alert" not in shown and "&lt;script&gt;" in shown, "raw HTML shown as text"
    assert "<title>bare.md</title>" in markdown_page(Path("bare.md"), b"text").decode(), "titled by its name where it has no heading"


def test_a_rendered_markdown_file_carries_its_source_whatever_it_quotes() -> None:
    source = b"# Notes\n\nA __BODY__ marker, `<!--<script>` and `</script>` quoted.\n"
    carried = re.search(r'<script type="application/json" id="source">(.*?)</script>', markdown_page(Path("n.md"), source).decode(), re.S)
    assert json.loads(carried[1]) == source.decode()


# --- the disk watch


def test_a_disk_watch_that_keeps_failing_says_so_once_per_error_and_once_that_it_recovered(
        w: InProcess, capsys: pytest.CaptureFixture[str]) -> None:
    digest = w.hub.units.view_digest
    w.hub.kept.listeners.append(queue.Queue())  # a round reads only while a tab listens

    def failing(why: str):
        def view_digest():
            raise OSError(why)
        return view_digest

    state, moved, went = frozenset(), failing("a ticket moved"), failing("a page went")
    capsys.readouterr()
    for read in (moved, moved, went, moved, went, digest, digest):
        w.hub.units.view_digest = read
        state = w.hub.watch_round(state)
    assert capsys.readouterr().err.splitlines() == ["watching: OSError: a ticket moved", "watching: OSError: a page went", "watching again"]


@pytest.mark.parametrize("origin, reads", [
    ("http://localhost:8377", True), ("http://127.0.0.1:8377", True), ("http://attacker.example", False), ("null", False), (None, False),
])
def test_only_a_page_of_the_hubs_own_reads_its_streams_from_another_name(origin: str | None, reads: bool) -> None:
    allowed = stream_headers(origin, ("http://127.0.0.1:8377", "http://localhost:8377")).get("Access-Control-Allow-Origin")
    assert allowed == (origin if reads else None)


def test_the_health_names_the_machine_that_leads(w: InProcess, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from hub.server import health

    monkeypatch.setattr(w.hub.programs.leading, "DIR", tmp_path)
    page(tmp_path / "heard", "3 laptop pc\n")
    assert health(w.hub)["lead"] == {"number": 3, "machine": "laptop"}
