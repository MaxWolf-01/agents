"""Checks for cold-read and the mark it leaves.

The seam is `main`, with a stand-in for the browser, which hands it a page's screens, and one for the reader, which
hands it verdicts by entry; the page's words themselves are read in Chromium, a full-path check. The oracle is
cold-read's --help: what is listed, the exit codes, and a mark that holds for the page as it stands.
"""

import json
import socket
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

import cold_read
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


def verdict(entry: int, says: str = "strike", why: str = "the page shows it", least: str = "", instead: str = "") -> dict:
    return {"entry": entry, "least": least, "does": "", "verdict": says, "why": why, "instead": instead}


class Reader:
    """Answers each call with the next answers, or raises them where they are why there are none; keeps the prompts it was
    given and the pictures it could open."""

    def __init__(self, *answers: list[dict] | Unread) -> None:
        self.answers, self.prompts, self.pictures = list(answers), [], []

    def __call__(self, prompt: str, shots: Path) -> list[dict]:
        self.prompts.append(prompt)
        self.pictures.append(sorted(p.name for p in shots.iterdir()))
        answer = self.answers.pop(0)
        if isinstance(answer, Unread):
            raise answer
        return answer


def run(page: Path, capsys: pytest.CaptureFixture, shown: list[dict], read: Callable, pictures: tuple = (), **flags) -> tuple[int, dict]:
    def browse(path: Path, shots: Path) -> list[dict]:
        for name in pictures:
            (shots / name).touch()
        return shown

    code = main(Args(page, json=True, **flags), browse, read)
    return code, json.loads(capsys.readouterr().out)


def test_a_finding_names_the_word_it_is_about_and_what_stays_of_it(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader([verdict(1, "pass"), verdict(2, why="the rows ask", least="60 more")])
    code, said = run(page, capsys, screens(words("Two banks", "60 more ask you something")), read)
    assert (code, said["findings"]) == (1, [
        {"verdict": "strike", "after": "", "kind": "text", "text": "60 more ask you something", "why": "the rows ask", "instead": "60 more"}])


def test_a_finding_on_a_screen_behind_a_click_names_the_control(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader([verdict(3, "show", "What ticking does is unsaid.", instead="A count on the button.")])
    code, said = run(page, capsys, screens(words("Two banks"), look=[*words("Hub rail"), {"kind": "checkbox", "text": ""}]), read)
    assert (code, said["findings"]) == (1, [
        {"verdict": "show", "after": "look", "kind": "checkbox", "text": "", "why": "What ticking does is unsaid.", "instead": "A count on the button."}])
    assert read.prompts[0].splitlines()[-3:] == ["A click on 'look' brings up:", "2. [text] Hub rail", "3. [checkbox] (no words)"]


def test_an_edit_made_while_the_page_is_read_survives_and_the_page_counts_as_unread(page: Path, capsys: pytest.CaptureFixture) -> None:
    def read(prompt: str, shots: Path) -> list[dict]:
        page.write_text(PAGE.replace("Two", "Three"))
        return []

    code, said = run(page, capsys, screens(words("Two banks")), read)
    assert (code, said["unread"]) == (2, "the page changed while it was read")
    assert page.read_text() == PAGE.replace("Two", "Three")


def test_the_reader_gets_500_entries_of_the_page_and_40_of_each_other_screen_and_both_sides_hear_how_many_are_left(
    page: Path, capsys: pytest.CaptureFixture,
) -> None:
    read = Reader([])
    shown = screens([{"kind": "checkbox", "text": ""}, *words("Seen", "Seen"), *words(*(f"row {n}" for n in range(600)))], look=words(*(f"item {n}" for n in range(50))))

    def browse(path: Path, shots: Path) -> list[dict]:
        for n in (1, 2, 10):
            (shots / f"{n}.jpg").touch()
        return shown

    main(Args(page), browse, read)
    lines = read.prompts[0].splitlines()
    assert [Path(line).name for line in lines[1:4]] == ["1.jpg", "2.jpg", "10.jpg"]
    assert "1. [checkbox] (no words)" in lines and "2. [text] Seen ×2" in lines
    assert "500. [text] row 497" in lines and "501. [text] item 0" in lines and lines[-2] == "540. [text] item 39"
    assert [line for line in lines if "not listed" in line] == ["102 more entries are not listed", "10 more entries are not listed"]
    assert "540 entries, 1 of its screens behind a click, 112 more not listed, 0 to strike, 0 to show" in capsys.readouterr().err


def test_a_reader_that_gives_no_answer_is_asked_again_with_the_words_alone(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader(Unread("the reader gave no answer: exit 124"), [verdict(1)])
    code, said = run(page, capsys, screens(words("Two banks")), read, pictures=("1.jpg",))
    assert (code, said["unread"], len(said["findings"])) == (1, "", 1)
    assert read.pictures == [["1.jpg"], []] and "1.jpg" not in read.prompts[1] and "1. [text] Two banks" in read.prompts[1]
    assert read_as(page.read_text()) == "read"


def test_a_page_the_reader_answers_nothing_on_twice_is_unread_saying_why(page: Path, capsys: pytest.CaptureFixture) -> None:
    code, said = run(page, capsys, screens(words("Two banks")), Reader(Unread("slow"), Unread("the reader gave no answer: exit 124")))
    assert (code, said["findings"], said["unread"]) == (2, [], "the reader gave no answer: exit 124")
    assert read_as(page.read_text()) == "unread: the reader gave no answer: exit 124"


def test_a_finding_on_an_entry_that_is_not_there_is_none(page: Path, capsys: pytest.CaptureFixture) -> None:
    assert run(page, capsys, screens(words("Two banks")), Reader([verdict(0), verdict(2)]))[0] == 0


def test_a_read_marks_the_page_and_any_change_voids_the_mark(page: Path, capsys: pytest.CaptureFixture) -> None:
    run(page, capsys, screens(words("Two banks")), Reader([verdict(1)]))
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

    assert main(Args(page), restless, Reader()) == 2
    assert "unread: the page was still moving after 20s" in capsys.readouterr().err
    assert read_as(page.read_text()) == "unread: the page was still moving after 20s"


def test_words_lists_them_and_leaves_the_page_and_the_reader_alone(page: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(Args(page, words=True), lambda path, shots: screens(words("Two banks", "Seen", "Seen"), look=words("Hub rail")), Reader()) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == ["text         'Two banks'", "text         'Seen' ×2", "", "A click on 'look' brings up:", "text         'Hub rail'"]
    assert err == "3 entries, 1 of its screens behind a click\n" and page.read_text() == PAGE


def test_findings_are_printed_with_where_they_stand_and_what_to_put_instead(page: Path, capsys: pytest.CaptureFixture) -> None:
    read = Reader([verdict(1, why="The rows show it."), verdict(2, "show", "What ticking does is unsaid.", instead="A count on the button.")])
    assert main(Args(page), lambda path, shots: screens(words("one at a time"), look=[{"kind": "checkbox", "text": ""}]), read) == 1
    out, err = capsys.readouterr()
    assert out.splitlines() == ["strike text 'one at a time': The rows show it.",
                                "show   checkbox '' after 'look': What ticking does is unsaid. Instead: A count on the button."]
    assert "1 to strike, 1 to show" in err


def test_the_reader_runs_on_the_strike_test_as_the_skill_words_it(tmp_path: Path) -> None:
    ran = {}

    def model(command: list[str], **how) -> SimpleNamespace:
        ran.update(command=command, **how)
        return SimpleNamespace(stdout=json.dumps({"structured_output": {"entries": [verdict(1)]}}), stderr="", returncode=0)

    assert cold_read.reader("the words", tmp_path, tmp_path / "page.html", model) == [verdict(1)]
    given = dict(zip(ran["command"], ran["command"][1:]))
    assert "## The strike test" in given["--system-prompt"] and "## Produce and present" not in given["--system-prompt"]
    assert ran["input"] == "the words" and given["--about"] == str(tmp_path / "page.html")


@pytest.mark.parametrize("stdout, stderr, said", [("", "usage limit reached\n", "usage limit reached"), ('{"result": "no"}', "", '{"result": "no"}'), ("", "", "exit 1")])
def test_a_reader_that_gave_no_findings_leaves_the_page_unread_saying_why(stdout: str, stderr: str, said: str, tmp_path: Path) -> None:
    with pytest.raises(Unread, match=said.replace("{", "\\{")):
        cold_read.reader("", tmp_path, tmp_path / "page.html", lambda command, **how: SimpleNamespace(stdout=stdout, stderr=stderr, returncode=1))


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


def words_of(page: Path) -> list[dict]:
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
