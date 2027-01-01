"""The hub on what a disk, a page or a user hands it that nobody planned for: names, links and files of odd shape. One of
them costs its own page or unit at most, never the rail of every other."""

import http.server
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Barrier, Thread

import pytest

import fakes
from check import bin_module
from fakes import InProcess, page
from hub_checks import ORCHESTRATOR, STRANGER, note_of
from hub.session.ownership import RELEASE, USER
from hub.file_responses import admits_hub, content_type, framing_refusal, html_type, markdown_page


def pages_of(w: InProcess, session: str) -> Path:
    return w.home / ".claude" / "session-pages" / session


def linking(w: InProcess, session: str, *links: str) -> None:
    """The session's page, its artefact column linking `links`."""
    column = "".join(f'<a data-artefact="{link}">x</a>' for link in links)
    page(pages_of(w, session) / "index.html", f'<!doctype html><h1>t</h1><aside id="artefacts">{column}</aside>')


def titles(w: InProcess) -> dict:
    return {u["unit"]: u["title"] for u in w.rail()}


# --- one unit the hub cannot read

@pytest.mark.parametrize("breaks", ["a heading that is no UTF-8", "a turn record that is no UTF-8", "a link with a host in brackets", "a state file without members"])
def test_one_unit_that_cannot_be_read_leaves_every_other_on_the_rail(w: InProcess, breaks: str) -> None:
    for session in (ORCHESTRATOR, STRANGER):
        w.opened(page(note_of(w, session)), session)
    linking(w, STRANGER)
    if breaks.startswith("a heading"):
        (pages_of(w, STRANGER) / "session.md").write_bytes("# Über\n".encode("latin-1"))
    elif breaks.startswith("a turn"):
        w.turn_record(pages_of(w, STRANGER), 1, "Done")
        with (pages_of(w, STRANGER) / "turns/01.md").open("ab") as f:
            f.write(b"\xfc\n")
    elif breaks.startswith("a link"):
        linking(w, STRANGER, "http://[host]:8377/")
    else:
        w.hub.kept.state_file(STRANGER).write_text('{"key": "%s", "session": null}' % STRANGER)
    assert titles(w).keys() == ({ORCHESTRATOR} if breaks.startswith("a state") else {ORCHESTRATOR, STRANGER})


# --- names

def test_a_markdown_files_link_keeps_its_fragment_and_its_spaces(w: InProcess) -> None:
    text = b"[a](/home/x/notes.md#plan) [b](</home/x/a b.md>) [c](~/n%C3%BC.md) [d](/x/c%23.md)"
    html = markdown_page(Path("n.md"), text).decode()
    links = [part.split('"')[0] for part in html.split('<a href="')[1:]]
    assert links == ["file:///home/x/notes.md#plan", "file:///home/x/a%20b.md", f"file://{w.home}/n%C3%BC.md", "file:///x/c%23.md"]


def test_a_page_right_in_a_show_directory_is_titled_by_its_name(w: InProcess) -> None:
    agent = w.repo("alpha", []) / "agent"
    given = {name: w.opened(page(agent / name), ORCHESTRATOR) for name in ("show/loose.html", "prototypes/loose.html", "show/work/index.html")}
    assert [w.member_of(said)["title"] for said in given.values()] == ["loose.html", "loose.html", "index.html"]


def test_files_of_one_name_dropped_at_once_are_each_kept(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w.hub.clock, "strftime", lambda _: "20261226-204700")  # all within one second
    interval, saved = sys.getswitchinterval(), []
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(25):
            together = Barrier(4)
            drop = lambda n: (together.wait(), saved.append((n, w.hub.panes.drop(None, "image.png", n)[1]["path"])))
            threads = [Thread(target=drop, args=(b"%d" % n,)) for n in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
    finally:
        sys.setswitchinterval(interval)
    assert [path for n, path in saved if Path(path).read_bytes() != n] == [] and len({path for _, path in saved}) == 100


@pytest.mark.parametrize("name", ["a" * 251 + ".pdf", "ü" * 125 + ".pdf", "名" * 83 + ".pdf"])
def test_a_file_dropped_under_the_longest_name_a_disk_takes_is_saved(w: InProcess, name: str) -> None:
    code, said = w.hub.panes.drop(None, name, b"x")
    assert code == 200 and Path(said["path"]).read_bytes() == b"x" and said["path"].endswith(".pdf")


# --- links

def test_one_link_the_hub_cannot_read_leaves_a_pages_others_their_answer(w: InProcess) -> None:
    (directory := w.home / "work").mkdir()
    odd = ["http://[host]:8377/", "~nobody-here/x", f"/{'x' * 300}/y"]
    assert w.hub.serving.copying({"targets": [*odd, str(directory)]}, w.origins) == (200, {"copies": [str(directory)]})


def test_the_hubs_own_root_is_no_page_of_a_unit(w: InProcess) -> None:
    (cwd := w.home / "work").mkdir()
    for root in (w.origins[0], w.origins[0] + "/"):
        with pytest.raises(ValueError):
            w.hub.serving.open_page({"target": root, "session": ORCHESTRATOR, "cwd": str(cwd)}, w.origins, from_page=False)
    assert w.hub.kept.load(ORCHESTRATOR) is None and not w.hub.kept.opened


def test_a_frame_ancestors_wildcard_admits_the_hub_tab_under_it() -> None:
    tab = "https://pc.example.ts.net:8377"
    admitted = {"https://*.example.ts.net:8377": True, "*.ts.net:*": True, "https://*.example.ts.net": False, "https://*.pc.example.ts.net:8377": False,
                "https://*.other.net:8377": False}
    assert {source: admits_hub(source, tab) for source in admitted} == admitted


def test_open_loads_no_module_of_the_hub_it_does_not_need(monkeypatch: pytest.MonkeyPatch) -> None:
    of_the_hub = lambda: {name for name in sys.modules if name.partition(".")[0] == "hub"}
    for name in of_the_hub():
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "argv", ["container-hub", "open", "x"])
    bin_module("container-hub", "container_hub_open")
    assert of_the_hub() == {"hub", "hub.mx_programs", "hub.unix_http"}
    for name in of_the_hub():
        del sys.modules[name]


# --- the disk watch

def test_a_name_too_long_for_a_disk_leaves_the_disk_watch_on(w: InProcess) -> None:
    (w.home / "loop").symlink_to("loop")
    assert w.hub.disk.watch.start()
    try:
        for odd in (f"/{'x' * 300}/a.html", str(w.home / "loop" / "a.html")):
            w.hub.disk.watch.read("reader", lambda: w.hub.disk.looked(odd))
        assert w.hub.disk.watch.on
    finally:
        if w.hub.disk.watch.on:
            os.close(w.hub.disk.watch.notices.fd)


@pytest.mark.parametrize(("name", "body", "kind"), [("a.txt", "für", "text/plain; charset=utf-8"), ("a.css", "/*ü*/", "text/css; charset=utf-8"),
                                                     ("a.txt", b"f\xfcr", "text/plain")])
def test_text_goes_out_naming_the_encoding_it_is_in(name: str, body: str | bytes, kind: str) -> None:
    assert content_type(Path(name), body if isinstance(body, bytes) else body.encode()) == kind


@pytest.mark.parametrize(("body", "kind"), [
    ("<p>für</p>", "text/html; charset=utf-8"), (b"<p>f\xfcr</p>", "text/html"), ("<meta charset=utf-8><p>für</p>", "text/html"),
    ('<meta http-equiv="Content-Type" content="text/html; charset=latin1">', "text/html"),
])
def test_a_page_that_names_no_encoding_goes_out_naming_the_one_it_is_in(body: str | bytes, kind: str) -> None:
    assert html_type(body if isinstance(body, bytes) else body.encode()) == kind


# --- a copy that stops halfway

def released_to_here(w: InProcess, session: str) -> tuple[bytes, Path]:
    """A session pc released to this host, in this host's copy of pc: its transcript, and the copy of its account."""
    w.hub.sources.host, w.hub.owner.copies = "here", w.home / "copies"
    root = w.hub.owner.copies / "pc" / USER
    page(root.with_name(f"{USER}.pulled.json"), json.dumps({"home": "/home/x", "at": w.clock.now}))
    said = fakes.transcript(session, w.home, *({"type": "user", "n": n} for n in range(50)), branch="HEAD").encode()
    held = page(root / ".claude" / "projects" / "-x" / f"{session}.jsonl", said.decode())
    page(held.with_name(session + RELEASE), json.dumps({"to": "here", "at": w.clock.now, "from": "pc", "unit": None}))
    page(root / ".claude" / "session-pages" / session / "session.md", "# From pc\n")
    (w.home / ".claude" / "projects").mkdir(parents=True, exist_ok=True)
    return said, root / ".claude"


@pytest.mark.parametrize("stops", ["copy2", "copytree"])
def test_a_session_whose_copy_here_stopped_halfway_is_taken_over_whole_at_the_next_try(w: InProcess, monkeypatch: pytest.MonkeyPatch, stops: str) -> None:
    said, _ = released_to_here(w, STRANGER)

    def full(source, to, **how):
        Path(to).parent.mkdir(parents=True, exist_ok=True)
        if stops == "copy2":
            Path(to).write_bytes(Path(source).read_bytes()[:100])
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as disk:
        disk.setattr(shutil, stops, full)
        with pytest.raises(OSError):
            w.hub.moves.take_over(STRANGER)
    assert w.hub.sources.own_transcripts(STRANGER) == [], "half a transcript is no session of this host's"
    assert w.hub.moves.take_over(STRANGER) == "pc"
    assert [path.read_bytes() for path in w.hub.sources.own_transcripts(STRANGER)] == [said]
    assert (pages_of(w, STRANGER) / "session.md").read_text() == "# From pc\n"


def test_a_move_to_another_profile_that_stopped_halfway_is_made_whole_at_the_next_try(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    other = w.home / ".claude-other"
    for account in (w.home / ".claude", other):
        (account / "projects").mkdir(parents=True, exist_ok=True)
    said = fakes.transcript(STRANGER, w.home, branch="HEAD")
    page(w.home / ".claude/projects/-x" / f"{STRANGER}.jsonl", said)
    page(pages_of(w, STRANGER) / "session.md", "# Moved\n")
    monkeypatch.setattr(w.hub.starts, "launch", lambda *_, **how: (200, {"pane": "%1"}))

    def full(source, to, **how):
        Path(to).mkdir(parents=True)
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as disk:
        disk.setattr(shutil, "copytree", full)
        with pytest.raises(OSError):
            w.hub.moves.move_profile({"unit": STRANGER, "to": str(other)})
    code, answer = w.hub.moves.move_profile({"unit": STRANGER, "to": str(other)})
    assert answer.get("moved") == str(other), (code, answer)
    assert (other / "session-pages" / STRANGER / "session.md").read_text() == "# Moved\n"
    assert [path.read_text() for path in other.glob("projects/*/*.jsonl")] == [said]


# --- a hub too slow for `container-hub open`

def test_a_page_the_hub_takes_too_long_over_says_so_before_xdg_open(w: InProcess, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    given, opened = page(w.home / "a.html"), []
    script = bin_module("container-hub")
    monkeypatch.setattr(script, "hub_ask", lambda method, *_, **how: (200, b'{"url": "http://127.0.0.1:18377"}') if method == "GET" else (0, b""))
    monkeypatch.setattr(script.subprocess, "Popen", lambda argv, **how: opened.append(argv))
    assert script.open_pages(script.Open((str(given),))) == 0
    assert [argv[-2:] for argv in opened] == [["xdg-open", str(given.resolve())]] and "has not answered yet" in capsys.readouterr().err


def test_a_session_forked_here_can_still_be_released_to_this_host(w: InProcess, monkeypatch: pytest.MonkeyPatch) -> None:
    said, account = released_to_here(w, STRANGER)
    (release := next(account.glob("projects/*/*.release.json"))).rename(held := release.with_suffix(".later"))
    w.hub.peers.sockets["pc"] = w.home / "no.sock"  # a host that is down
    no_server = subprocess.CompletedProcess([], 1, "", "no server running")
    monkeypatch.setattr(w.hub.panes, "tmux", lambda *_, **how: no_server)
    w.hub.moves.fork({"host": "pc", "session": STRANGER})
    assert w.hub.owner.fork_sources() == {STRANGER: "pc"}
    code, answer = w.hub.moves.resume({"unit": STRANGER})
    assert (code, "it is pc's to resume" in answer["error"]) == (409, True)
    held.rename(release)  # pc is back, and releases the session here
    code, answer = w.hub.moves.resume({"unit": STRANGER})
    assert "to resume" not in answer["error"], "refused for its directory, which is not here, and no longer as pc's"
    assert not w.hub.owner.fork_sources() and [path.read_bytes() for path in w.hub.sources.own_transcripts(STRANGER)] == [said]


# --- what only the process itself shows

@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_page_named_outside_ascii_in_a_tickets_show_directory_counts_for_its_ticket(tmp_path: Path) -> None:
    with fakes.process_kept():
        w = fakes.World(scratch=tmp_path)
        page((repo := tmp_path / "agent") / "show/csv/Übersicht.html", "x")
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", f"x\n\nSession: {ORCHESTRATOR}"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True)
        assert w.hub.sources.read_log(repo, repo)[1] == {ORCHESTRATOR: ["csv"]}


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_session_starts_in_a_directory_whose_name_tmux_would_expand(tmp_path: Path) -> None:
    with fakes.process_kept():
        w = fakes.World(tmux=True, scratch=tmp_path)
        tmux = lambda *args: subprocess.run(["tmux", "-S", str(w.tmux_socket), *args], env=w.env, capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["tmux", "-S", str(w.tmux_socket), "-f", "/dev/null", "new-session", "-d", "-s", "base"], env=w.env, check=True)
        try:
            tmux("set-option", "-g", "default-shell", "/bin/sh")
            (project := w.home / "C#Sharp #(date)").mkdir()
            w.hub.starts.start_wait = 0
            with w.hub.starts.starting:
                _, said = w.hub.starts.launch(ORCHESTRATOR, project, w.hub.programs.front_end.running(""), "sleep 60", "")
            assert tmux("display-message", "-p", "-t", said["pane"], "#{pane_current_path} #{window_name}") == f"{project} {project.name}"
        finally:
            tmux("kill-server")


@pytest.mark.full_path
@pytest.mark.starts_process
@pytest.mark.parametrize(("query", "header"), [("?filter[name]=x", "X-A: b"), ("", "X-Titel: f\xfcr")])
def test_a_page_that_refuses_framing_is_heard_to_whatever_its_address_and_headers_hold(tmp_path: Path, query: str, header: str) -> None:
    class Refuses(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.wfile.write(f"HTTP/1.0 200 OK\r\n{header}\r\nX-Frame-Options: DENY\r\n\r\n".encode("latin-1"))

        def log_message(self, *_) -> None:
            pass

    with fakes.process_kept(), http.server.HTTPServer(("127.0.0.1", 0), Refuses) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            w = fakes.World(scratch=tmp_path)
            assert framing_refusal(f"http://127.0.0.1:{server.server_port}/{query}", w.origins[0]) == "its X-Frame-Options is DENY"
        finally:
            server.shutdown()
