"""Checks for cold-read, over pages and texts, and the mark it leaves.

The seam is `main`, with a stand-in for the browser, which hands it a page's screens, and one for the reader, which
hands it an answer; the page's words themselves are read in Chromium, a full-path check. The oracle is
cold-read's --help: what is listed, the exit codes, and a mark that holds for the page as it stands.
"""

import base64
import hashlib
import json
import socket
import subprocess
import threading
from collections.abc import Callable
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

import cold_read
from trial import Trial
from cold_read import Args, Unread, main
from cold_stamp import marked, read_as

SCRIPT = Path(__file__).with_name("cold_read.py")
PAGE = "<!doctype html>\n<html><head><title>Banks</title></head><body><p>Two banks</p></body></html>\n"


@pytest.fixture
def page(tmp_path: Path) -> Path:
    path = tmp_path / "index.html"
    path.write_text(PAGE)
    return path


def words(*texts: str) -> list[dict]:
    return [{"kind": "text", "text": text} for text in texts]


def screens(shown: list[dict], **opened: list[dict]) -> list[dict]:
    """The page as it opens, then what a click on each control named brings up."""
    return [{"after": "", "words": shown}, *({"after": control, "words": new} for control, new in opened.items())]


def found(entry: int, kind: str = "unclear", weight: int = 2, where: str = "the count", why: str = "Of what?", instead: str = "") -> dict:
    return {"kind": kind, "entry": entry, "where": where, "why": why, "instead": instead, "weight": weight}


def answer(*findings: dict) -> dict:
    """What the ten questions' reader answers."""
    return {"came_for": "what waits on them", "findings": list(findings)}


def judged(entry: int, verdict: str, least: str = "", instead: str = "") -> dict:
    """What the strike test's reader answers on one entry."""
    return {"entry": entry, "least": least, "does": "", "verdict": verdict, "why": "The rows show it.", "instead": instead}


class Reader:
    """Answers each call with the next answers, or raises them where they are why there are none; keeps the prompts it was
    given, the pictures it could open and why it was asked."""

    def __init__(self, *answers: dict | Unread) -> None:
        self.answers, self.prompts, self.pictures, self.reasons = list(answers), [], [], []

    def __call__(self, prompt: str, shots: Path, because: str) -> list[dict]:
        self.prompts.append(prompt)
        self.reasons.append(because)
        self.pictures.append(sorted(p.name for p in shots.iterdir()))
        given = self.answers.pop(0)
        if isinstance(given, Unread):
            raise given
        return cold_read.weightiest(given)


def run(page: Path, capsys: pytest.CaptureFixture, shown: list[dict], read: Callable, pictures: tuple = (), **flags) -> tuple[int, dict]:
    def browse(path: Path, shots: Path) -> list[dict]:
        for name in pictures:
            (shots / name).touch()
        return shown

    code = main(Args(str(page), json=True, **flags), browse, read)
    return code, json.loads(capsys.readouterr().out)


def test_words_that_can_go_are_named_with_what_stays_of_the_entry(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader(answer(found(2, "strike", 2, "'ask you something'", "The rows ask.", "60 more")))
    code, said = run(page, capsys, screens(words("Two banks", "60 more ask you something")), read)
    assert (code, said["findings"]) == (1, [
        {"kind": "strike", "stop": False, "after": "", "element": "text", "text": "60 more ask you something", "where": "'ask you something'",
         "why": "The rows ask.", "instead": "60 more"}])


def test_a_finding_on_a_screen_behind_a_click_names_the_control(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader(answer(found(3, "control", 3, "the tick", "What ticking does is unsaid.", "A count on the button.")))
    code, said = run(page, capsys, screens(words("Two banks"), look=[*words("Hub rail"), {"kind": "checkbox", "text": ""}]), read)
    assert (code, said["findings"]) == (1, [
        {"kind": "control", "stop": True, "after": "look", "element": "checkbox", "text": "", "where": "the tick",
         "why": "What ticking does is unsaid.", "instead": "A count on the button."}])
    assert read.prompts[0].splitlines()[-3:] == ["A click on 'look' brings up:", "2. [text] Hub rail", "3. [checkbox] (no words)"]


def test_the_stops_come_first_and_ten_are_named_none_of_them_one_the_reader_would_let_pass(page: Path, capsys: pytest.CaptureFixture) -> None:
    given = answer(found(0, weight=1, where="let pass"), *(found(0, where=f"said {n}") for n in range(12)), found(0, weight=3, where="stop"))
    _, said = run(page, capsys, screens(words("Two banks")), Reader(given))
    assert [f["where"] for f in said["findings"]] == ["stop", *(f"said {n}" for n in range(9))]


@pytest.mark.parametrize("name, kind", [("index.html", "page"), ("banks.md", "document")])
def test_an_edit_made_while_a_file_is_read_survives_and_the_file_counts_as_unread(name: str, kind: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    page = tmp_path / name
    page.write_text(PAGE)

    def read(prompt: str, shots: Path, because: str) -> list[dict]:
        page.write_text(PAGE.replace("Two", "Three"))
        return []

    code, said = run(page, capsys, screens(words("Two banks")), read)
    assert (code, said["unread"]) == (2, f"the {kind} changed while it was read")
    assert page.read_text() == PAGE.replace("Two", "Three")


def test_the_reader_gets_500_entries_of_the_page_and_40_of_each_other_screen_and_both_sides_hear_how_many_are_left(
    page: Path, capsys: pytest.CaptureFixture,
) -> None:
    read = Reader(answer())
    shown = screens([{"kind": "checkbox", "text": ""}, *words("Seen", "Seen"), *words(*(f"row {n}" for n in range(600)))], look=words(*(f"item {n}" for n in range(50))))

    def browse(path: Path, shots: Path) -> list[dict]:
        for n in (1, 2, 10):
            (shots / f"{n}.jpg").touch()
        return shown

    main(Args(str(page)), browse, read)
    lines = read.prompts[0].splitlines()
    assert [Path(line).name for line in lines[1:4]] == ["1.jpg", "2.jpg", "10.jpg"]
    assert "1. [checkbox] (no words)" in lines and "2. [text] Seen ×2" in lines
    assert "500. [text] row 497" in lines and "501. [text] item 0" in lines and lines[-2] == "540. [text] item 39"
    assert [line for line in lines if "not listed" in line] == ["102 more entries are not listed", "10 more entries are not listed"]
    assert "540 entries, 1 of its screens behind a click, 112 more not listed, 0 findings, 0 of them a stop" in capsys.readouterr().err


def test_a_reader_that_gives_no_answer_is_asked_again_with_the_words_alone(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader(Unread("the reader gave no answer: exit 124"), answer(found(1)))
    code, said = run(page, capsys, screens(words("Two banks")), read, pictures=("1.jpg",))
    assert (code, said["unread"], len(said["findings"])) == (1, "", 1)
    assert read.pictures == [["1.jpg"], []] and "1.jpg" not in read.prompts[1] and "1. [text] Two banks" in read.prompts[1]
    assert read.reasons == ["first", "cut-off"]
    assert read_as(page.read_text()) == "read"


def test_a_page_the_reader_answers_nothing_on_twice_is_unread_saying_why(page: Path, capsys: pytest.CaptureFixture) -> None:
    code, said = run(page, capsys, screens(words("Two banks")), Reader(Unread("slow"), Unread("the reader gave no answer: exit 124")))
    assert (code, said["findings"], said["unread"]) == (2, [], "the reader gave no answer: exit 124")
    assert read_as(page.read_text()) == "unread: the reader gave no answer: exit 124"


def test_a_finding_on_no_entry_keeps_the_place_the_reader_gave(page: Path, capsys: pytest.CaptureFixture) -> None:
    _, said = run(page, capsys, screens(words("Two banks")), Reader(answer(found(0, where="the empty half"), found(2, where="the last row"))))
    assert [(f["where"], f["element"], f["text"]) for f in said["findings"]] == [("the empty half", "", ""), ("the last row", "", "")]


def test_a_page_with_nothing_to_say_of_it_exits_0(page: Path, capsys: pytest.CaptureFixture) -> None:
    assert run(page, capsys, screens(words("Two banks")), Reader(answer(found(1, weight=1))))[0] == 0


def test_an_app_is_read_at_its_address_and_nothing_is_written(tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    opened = []

    def browse(page: str, shots: Path) -> list[dict]:
        opened.append(page)
        return screens(words("Two banks"))

    assert main(Args("http://127.0.0.1:5199/?view=list", json=True), browse, Reader(answer(found(1)))) == 1
    said = json.loads(capsys.readouterr().out)
    assert opened == ["http://127.0.0.1:5199/?view=list"] == [said["page"]] and list(tmp_path.iterdir()) == []


def test_a_read_marks_the_page_and_any_change_voids_the_mark(page: Path, capsys: pytest.CaptureFixture) -> None:
    run(page, capsys, screens(words("Two banks")), Reader(answer(found(1))))
    text = page.read_text()
    assert read_as(text) == "read" and text.startswith("<!doctype html>")
    assert read_as(text.replace("Two", "Three")) is None and read_as(PAGE) is None
    assert marked(text, "read") == text, "a second read leaves one mark"


@pytest.mark.parametrize("opening", ["", "<!doctype html>", "<!-- why -->\n<html lang='en'>", "<head>", "<header>"])
def test_a_page_opening_any_way_keeps_its_own_text_around_the_mark(opening: str) -> None:
    whole = opening + "<p>one</p><script>const s = '<head>'</script>"
    done = marked(whole, 'unread: a "quoted" <why>')
    assert read_as(done) == "unread: a  quoted   why "
    assert done.index("cold-read") < done.index("<p>one") and "'<head>'" in done


def test_a_page_nobody_could_read_says_why_and_exits_2(page: Path, capsys: pytest.CaptureFixture) -> None:
    def restless(path: Path, shots: Path) -> list[dict]:
        raise Unread("the page was still moving after 20s")

    assert main(Args(str(page)), restless, Reader()) == 2
    assert "unread: the page was still moving after 20s" in capsys.readouterr().err
    assert read_as(page.read_text()) == "unread: the page was still moving after 20s"


def test_words_lists_them_and_leaves_the_page_and_the_reader_alone(page: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(Args(str(page), words=True), lambda path, shots: screens(words("Two banks", "Seen", "Seen"), look=words("Hub rail")), Reader()) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == ["text         'Two banks'", "text         'Seen' ×2", "", "A click on 'look' brings up:", "text         'Hub rail'"]
    assert err == "3 entries, 1 of its screens behind a click\n" and page.read_text() == PAGE


def test_findings_are_printed_with_where_they_stand_and_what_to_put_instead(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader(answer(found(2, "control", 3, "the tick", "What ticking does is unsaid.", "A count on the button."),
                         found(1, "strike", 2, "'one at a time'", "The rows show it.")))
    assert main(Args(str(page)), lambda path, shots: screens(words("one at a time"), look=[{"kind": "checkbox", "text": ""}]), read) == 1
    out, err = capsys.readouterr()
    assert out.splitlines() == ["1. STOP control, the tick (after a click on 'look'): What ticking does is unsaid. Instead: A count on the button.",
                                "2. strike, 'one at a time': The rows show it."]
    assert "2 findings, 1 of them a stop" in err


def no_browser(page: str, shots: Path) -> list[dict]:
    raise AssertionError("a text is not rendered")


@pytest.mark.parametrize("name, text, third", [
    ("uploads.md", "# Uploads\n\n\fThey retry.\r\n", "\fThey retry."),
    ("panel.html", "<p>\n\n  {{ said }}</p>", "  {{ said }}</p>"),
    ("retry", "#!/bin/sh\n\n  exec true\n", "  exec true"),
])
def test_a_text_is_read_by_its_own_line_numbers_and_left_as_it_is(name: str, text: str, third: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    file = tmp_path / name
    file.write_bytes(text.encode())
    read = Reader(answer(found(3, where="'it'"), found(0, where="the whole"), found(99, where="past the end"), found(99, where="")))
    assert main(Args(str(file), json=True), no_browser, read) == 1
    said = json.loads(capsys.readouterr().out)
    assert [(f["where"], f["element"], f["text"]) for f in said["findings"]] == [("line 3, 'it'", "line 3", third), ("the whole", "", ""), ("past the end", "", "")]
    assert name in read.prompts[0] and f"\n3. {third}" in read.prompts[0]
    assert file.read_bytes() == text.encode()


@pytest.mark.parametrize("name, content, why", [
    ("core", b"a\0b", "not UTF-8 text"), ("old.html", "<p>Zwei Bänke</p>".encode("latin-1"), "not UTF-8 text"), ("rows.csv", b"a,b", "data"),
    ("figure.svg", b"<svg/>", "a drawing"), ("empty.html", b" \n", "the file is empty"), ("show", None, "a directory"),
    ("bundle.js", b"x" * 200_001, "its first line alone"),
])
def test_a_file_it_cannot_read_comes_back_unread_saying_why_and_unchanged(name: str, content: bytes | None, why: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    file = tmp_path / name
    file.mkdir() if content is None else file.write_bytes(content)
    code, said = run(file, capsys, [], Reader())
    assert code == 2 and said["unread"].startswith(why)
    assert content is None or file.read_bytes() == content


def test_a_text_the_reader_answers_nothing_on_is_asked_of_once_and_unread_saying_why(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    file = tmp_path / "notes.md"
    file.write_text("Two banks\n")
    code, said = run(file, capsys, [], Reader(Unread("the reader gave no answer: exit 124"), answer(found(1))))
    assert (code, said["findings"], said["unread"]) == (2, [], "the reader gave no answer: exit 124")


def test_a_long_text_is_read_in_whole_lines_and_says_how_many_are_left(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    file = tmp_path / "long.py"
    file.write_text(("x" * 99_999 + "\n") * 5)
    read = Reader(answer())
    _, said = run(file, capsys, [], read)
    assert (len(said["screens"][0]["words"]), said["screens"][0]["more"]) == (2, 3)
    assert read.prompts[0].endswith("3 more lines are not listed")


@pytest.mark.parametrize("name, told, test, kinds", [
    ("notes.md", "COLD-READER-DOCUMENT.md", "**Em dash overuse.**", ["unclear", "strike", "too much", "tell", "place", "missing"]),
    ("Panel.tsx", "COLD-READER-SOURCE.md", "## The strike test", ["unclear", "mark", "control", "strike", "too much", "place", "missing"]),
])
def test_a_text_gets_the_reader_of_its_kind_and_is_on_no_side_of_the_trial(
    name: str, told: str, test: str, kinds: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, coin: Callable[[bool], None],
) -> None:
    """In a directory whose pages are on the trial."""
    coin(True)
    file = tmp_path / "agent" / "show" / "banks" / name
    file.parent.mkdir(parents=True)
    file.write_text("Two banks\n")
    ran = []

    def model(command: list[str], **how) -> SimpleNamespace:
        ran.append(command)
        return SimpleNamespace(stdout=json.dumps({"structured_output": answer(found(1))}), stderr="", returncode=0)

    monkeypatch.setattr(cold_read, "reader", partial(cold_read.reader, run=model))
    assert main(Args(str(file)), no_browser) == 1
    given = dict(zip(ran[0], ran[0][1:]))
    assert SCRIPT.with_name(told).read_text() in given["--system-prompt"] and test in given["--system-prompt"]
    assert "## The cold reader" in given["--system-prompt"] and "## One home per fact" in given["--system-prompt"]
    assert "## Wordings the user judges" not in given["--system-prompt"] and "--tried" not in ran[0]
    assert "`chat`" not in given["--system-prompt"]
    assert json.loads(given["--schema"])["properties"]["findings"]["items"]["properties"]["kind"]["enum"] == kinds
    assert "line 1, the count" in capsys.readouterr().out


@pytest.fixture
def coin(tries: Callable[..., Trial]) -> Callable[[bool], None]:
    """Has the trial `page-reader` run, which gives nearly every page the ten questions, or nearly none."""
    return lambda ten: tries("page-reader", default={"name": "strike-test"}, options={"ten-questions": {"share": 0.999999 if ten else 0.000001}}) and None


BOTH = {"kind": "strike", "stop": False, "entry": 1, "why": "The rows show it.", "instead": "Banks"}


@pytest.mark.parametrize("where, heads, side, told, form, answers, findings", [
    ("agent/show/banks", False, "strike-test", "COLD-READER.md", "entries", {"entries": [judged(1, "strike", "Banks"), judged(2, "pass"), judged(3, "show", instead="A count")]},
     [BOTH | {"where": ""}, BOTH | {"kind": "control", "entry": 3, "where": "", "instead": "A count"}]),
    ("agent/show/banks", True, "ten-questions", "COLD-READER-TEN-QUESTIONS.md", "findings", answer(found(1, "strike", 2, "'Banks'", "The rows show it.", "Banks")), [BOTH | {"where": "'Banks'"}]),
    ("docs", None, None, "COLD-READER-TEN-QUESTIONS.md", "findings", answer(), []),
], ids=["tails", "heads", "a page nothing records the fate of"])
def test_the_coin_decides_which_reader_a_page_gets_and_the_run_log_names_it(
    where: str, heads: bool | None, side: str | None, told: str, form: str, answers: dict, findings: list[dict], tmp_path: Path, coin: Callable[[bool], None],
) -> None:
    ran = {}
    coin(bool(heads))

    def model(command: list[str], **how) -> SimpleNamespace:
        ran.update(command=command, **how)
        return SimpleNamespace(stdout=json.dumps({"structured_output": answers}), stderr="", returncode=0)

    page = str(tmp_path / where / "index.html")
    assert cold_read.reader("the words", tmp_path, "cut-off", page, model) == findings
    given = dict(zip(ran["command"], ran["command"][1:]))
    assert "## The strike test" in given["--system-prompt"] and "## Produce and present" not in given["--system-prompt"]
    assert SCRIPT.with_name(told).read_text() in given["--system-prompt"] and form in json.loads(given["--schema"])["properties"]
    assert ran["input"] == "the words" and given["--about"] == page
    assert (given["--kind"], given["--because"]) == ("check", "cut-off")
    assert given.get("--tried") == (side and f"page-reader={side}")


def test_a_page_keeps_its_side_in_every_worktree_and_after_the_trial_gets_the_strike_test(
    tmp_path: Path, tries: Callable[..., Trial], monkeypatch: pytest.MonkeyPatch,
) -> None:
    def reads(checkout: Path | str) -> list[str]:
        return [cold_read.tossed_for(str(Path(checkout) / "agent" / "show" / f"page-{n}" / "index.html")).value for n in range(40)]

    assert set(reads(tmp_path / "lamp")) == {"strike-test"}
    tries("page-reader", default={"name": "strike-test"}, options={"ten-questions": {"share": 0.5}})
    sides = reads(tmp_path / "lamp")
    assert sides == reads(tmp_path / "lamp-warm-preset")
    first = [hashlib.sha256(f"page-reader agent/show/page-{n}/index.html".encode()).digest()[0] % 2 == 0 for n in range(40)]
    assert [side == "ten-questions" for side in sides] == first, "where the trial's first coin put them"
    monkeypatch.chdir(tmp_path)
    assert reads("") == sides, "as a path from where it is run"
    app = cold_read.tossed_for("http://127.0.0.1:5199/agent/show/x/index.html")
    assert (app.value, app.tried) == ("ten-questions", {})


def test_the_maker_is_told_nothing_of_the_side(tmp_path: Path, coin: Callable[[bool], None], capsys: pytest.CaptureFixture) -> None:
    """The same finding on the same page from either reader leaves the same lines, the same mark and the same exit."""
    page = tmp_path / "agent" / "show" / "banks" / "index.html"
    page.parent.mkdir(parents=True)
    said = []
    for heads, answers in ((False, {"entries": [judged(1, "strike"), judged(9, "strike")]}), (True, answer(found(1, "strike", 2, "text 'Two banks'", "The rows show it.")))):
        coin(heads)
        page.write_text(PAGE)
        read = partial(cold_read.reader, page=str(page), run=lambda command, answers=answers, **how: SimpleNamespace(
            stdout=json.dumps({"structured_output": answers}), stderr="", returncode=0))
        code = main(Args(str(page)), lambda path, shots: screens(words("Two banks")), read)
        said.append((code, *capsys.readouterr(), page.read_text()))
    assert said[0] == said[1] and said[0][:2] == (1, "1. strike, text 'Two banks': The rows show it.\n")


@pytest.mark.parametrize("stdout, stderr, said", [("", "usage limit reached\n", "usage limit reached"), ('{"result": "no"}', "", '{"result": "no"}'), ("", "", "exit 1")])
def test_a_reader_that_gave_no_findings_leaves_the_page_unread_saying_why(stdout: str, stderr: str, said: str, tmp_path: Path) -> None:
    with pytest.raises(Unread, match=said.replace("{", "\\{")):
        cold_read.reader("", tmp_path, "first", str(tmp_path / "page.html"), lambda command, **how: SimpleNamespace(stdout=stdout, stderr=stderr, returncode=1))


def test_a_usage_error_and_a_run_that_fails_exit_3_and_help_0(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    codes = []
    for args in ([], ["--help"], [str(tmp_path / "missing.html")]):
        monkeypatch.setattr("sys.argv", ["cold-read", *args])
        with pytest.raises(SystemExit) as stop:
            cold_read.cli()
        codes.append(stop.value.code)
    assert codes == [3, 0, 3]


SHOWN = """
<h1>Waiting</h1>
<p>Read <a href="#x">the ticket</a> first.</p>
<input type="search" placeholder="any thread">
<label><input type="checkbox" checked> Hub rail</label><input type="checkbox">
<button>Seen</button><button>Seen</button>
<svg width="200" height="40"><text x="5" y="20">recordings</text></svg>
<details><summary>More</summary><p>behind a click</p></details>
<p style="visibility:hidden">hidden</p><script>const s = 'code'</script>
<nav><button class="row">one</button><button class="row">two</button><button class="row">three</button></nav>
<button class="away" onclick="location.href = 'other.html'">leave</button><p id="said"></p>
<script>
for (const b of document.querySelectorAll('.row')) b.onclick = () => { said.textContent = `opened ${b.textContent}` }
</script>
"""


def words_of(page: Path | str) -> list[dict]:
    done = subprocess.run([str(SCRIPT), str(page), "--words", "--json"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["screens"]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_words_are_those_on_screen_each_under_its_kind_and_then_those_a_click_brings_up(tmp_path: Path) -> None:
    """Of three rows alike two are clicked, and a button that leaves the page brings up none of it."""
    (tmp_path / "other.html").write_text("<!doctype html><p>another page</p>")
    page = tmp_path / "page.html"
    page.write_text(f"<!doctype html><title>t</title><body>{SHOWN}</body>")
    first, *behind = words_of(page)
    assert [(w["kind"], w["text"], w["times"]) for w in first["words"]] == [
        ("heading", "Waiting", 1), ("text", "Read the ticket first.", 1), ("placeholder", "any thread", 1),
        ("checkbox", "Hub rail", 1), ("label", "Hub rail", 1), ("checkbox", "", 1), ("button", "Seen", 2),
        ("figure label", "recordings", 1), ("button", "More", 1), ("button", "one", 1), ("button", "two", 1),
        ("button", "three", 1), ("button", "leave", 1)]
    assert [(s["after"], [w["text"] for w in s["words"]]) for s in behind] == [
        ("More", ["behind a click"]), ("one", ["opened one"]), ("two", ["opened two"])]


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_page_whose_font_never_comes_is_read_without_it(tmp_path: Path) -> None:
    with socket.create_server(("127.0.0.1", 0)) as silent:
        page = tmp_path / "page.html"
        page.write_text(f'<!doctype html><link rel="stylesheet" href="http://127.0.0.1:{silent.getsockname()[1]}/font.css"><p>Two banks</p>')
        assert [w["text"] for w in words_of(page)[0]["words"]] == ["Two banks"]


APP = """<!doctype html><title>lamp</title><body><p id="lamp">off</p>
<button onclick="fetch('/on', {method: 'POST'}).then(() => lamp.textContent = 'on', () => lamp.textContent = 'refused')">Switch</button>
<button onclick="fetch('/log').then((r) => r.text()).then((t) => lamp.textContent = t)">Log</button>
<button class="dim" onclick="line.send('dim'); lamp.textContent = 'sent'">Dim</button>
<script>const line = new WebSocket(`ws://${location.host}/line`); line.onopen = () => line.send('here')
new EventSource('/events'); fetch('/seen', {method: 'POST'})</script></body>"""


@pytest.mark.full_path
@pytest.mark.starts_process
def test_an_app_draws_itself_as_it_likes_and_a_click_in_it_reads_and_changes_nothing() -> None:
    """The app holds an event stream and a socket open for as long as it is shown, takes its time over a request, waits
    for a font that never comes, and is named by an address without a path."""
    asked, over = [], threading.Event()
    silent = socket.create_server(("127.0.0.1", 0))
    shown = APP.replace("<body>", f'<body><link rel="stylesheet" href="http://127.0.0.1:{silent.getsockname()[1]}/font.css">')

    class App(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(f"GET {self.path}")
            if self.path == "/line":
                return self.listen()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if self.path == "/events" else "text/html")
            self.end_headers()
            if self.path == "/events":
                self.wfile.write(b": open\n\n")
                self.wfile.flush()
                over.wait(120)
            elif self.path == "/log":
                over.wait(0.3)
                self.wfile.write(b"switched on at noon")
            else:
                self.wfile.write(shown.encode())

        def listen(self) -> None:
            """A socket's opening, then each short text frame, as RFC 6455 has them."""
            accept = base64.b64encode(hashlib.sha1(f"{self.headers['Sec-WebSocket-Key']}258EAFA5-E914-47DA-95CA-C5AB0DC85B11".encode()).digest())
            self.wfile.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            self.close_connection = True
            while len(head := self.rfile.read(2)) == 2 and head[0] == 0x81:
                mask = self.rfile.read(4)
                asked.append("SENT " + bytes(b ^ mask[n % 4] for n, b in enumerate(self.rfile.read(head[1] & 0x7F))).decode())

        def do_POST(self) -> None:
            asked.append(f"POST {self.path}")
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_: object) -> None: ...

    server = ThreadingHTTPServer(("127.0.0.1", 0), App)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        first, *behind = words_of(f"http://127.0.0.1:{server.server_port}?view=list")
    finally:
        over.set()
        server.shutdown()
        server.server_close()
        silent.close()
    assert [w["text"] for w in first["words"]] == ["off", "Switch", "Log", "Dim"]
    assert {s["after"]: [w["text"] for w in s["words"]] for s in behind} == {"Switch": ["refused"], "Log": ["switched on at noon"], "Dim": ["sent"]}
    assert "POST /seen" in asked and "POST /on" not in asked
    assert "SENT here" in asked and "SENT dim" not in asked


@pytest.mark.full_path
@pytest.mark.starts_process
def test_a_page_that_never_comes_to_rest_is_read_as_it_stands(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("<!doctype html><p id=p>Two banks</p><script>let n = 0; setInterval(() => p.style.marginLeft = `${n++ % 90}px`, 20)</script>")
    assert [w["text"] for w in words_of(page)[0]["words"]] == ["Two banks"]
