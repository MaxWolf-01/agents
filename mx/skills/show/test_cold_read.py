"""Checks for cold-read and the mark it leaves.

The seam is `main`, with a stand-in for the browser, which hands it a page's words, and one for the reader, which
hands it findings by entry; the page's words themselves are read in Chromium, a full-path check. The oracle is
cold-read's --help: a word judged once, a finding named while the page still shows its word, the exit codes, and a mark
that holds for the page as it stands.
"""

import json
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
def page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    path = tmp_path / "index.html"
    path.write_text(PAGE)
    return path


def words(*texts: str) -> list[dict]:
    return [{"kind": "text", "text": text} for text in texts]


def strike(entry: int, why: str = "the page shows it") -> dict:
    return {"entry": entry, "verdict": "strike", "why": why, "instead": ""}


class Reader:
    """Answers each call with the next findings, and keeps the prompts it was given."""

    def __init__(self, *answers: list[dict]) -> None:
        self.answers, self.prompts = list(answers), []

    def __call__(self, prompt: str, shots: Path) -> list[dict]:
        self.prompts.append(prompt)
        return self.answers.pop(0)


def run(page: Path, capsys: pytest.CaptureFixture, shown: list[dict], read: Callable, **flags) -> tuple[int, dict]:
    code = main(Args(page, json=True, **flags), lambda path, shots: [dict(w) for w in shown], read)
    return code, json.loads(capsys.readouterr().out)


def struck(said: dict) -> list[str]:
    return [f["text"] for f in said["findings"]]


def test_a_word_is_judged_once_and_a_finding_stands_while_the_page_shows_it(page: Path, capsys: pytest.CaptureFixture) -> None:
    reader = Reader([strike(1), strike(3)], [strike(1, "a second thought"), strike(2)])
    code, said = run(page, capsys, words("This page shows banks", "Two banks", "one at a time"), reader)
    assert (code, struck(said)) == (1, ["This page shows banks", "one at a time"])
    code, said = run(page, capsys, words("Two banks", "one at a time"), reader)
    assert (code, struck(said)) == (1, ["one at a time"])
    code, said = run(page, capsys, words("Two banks"), reader)
    assert (code, struck(said), len(reader.prompts)) == (0, [], 1), "struck words cost no second read"
    code, said = run(page, capsys, words("Two banks", "60 more"), reader)
    assert (code, struck(said), len(reader.prompts)) == (1, ["60 more"], 2), "a judged word is not judged again"


def test_the_reader_gets_every_word_with_its_kind_and_count_and_the_pictures_in_order(page: Path) -> None:
    reader = Reader([])
    shown = [{"kind": "checkbox", "text": ""}, *words("Seen", "Seen"), *words(*(f"row {n}" for n in range(600)))]

    def browse(path: Path, shots: Path) -> list[dict]:
        for n in (1, 2, 10):
            (shots / f"{n}.png").touch()
        return shown

    main(Args(page), browse, reader)
    lines = reader.prompts[0].splitlines()
    assert [Path(line).name for line in lines[1:4]] == ["1.png", "2.png", "10.png"]
    assert "1. [checkbox] (no words)" in lines and "2. [text] Seen ×2" in lines
    assert lines[-1] == "102 more entries further down are not listed."


def test_a_finding_on_an_entry_that_is_not_there_is_none(page: Path, capsys: pytest.CaptureFixture) -> None:
    assert run(page, capsys, words("Two banks"), Reader([strike(0), strike(2)]))[0] == 0


def test_a_read_marks_the_page_and_any_change_voids_the_mark(page: Path, capsys: pytest.CaptureFixture) -> None:
    run(page, capsys, words("Two banks"), Reader([strike(1)]))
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
    assert main(Args(page, words=True), lambda path, shots: words("Two banks", "Seen", "Seen"), Reader()) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == ["text         'Two banks'", "text         'Seen' ×2"] and "2 entries" in err
    assert page.read_text() == PAGE


def test_findings_are_printed_with_what_to_show_instead(page: Path, capsys: pytest.CaptureFixture) -> None:
    found = {"entry": 1, "verdict": "show", "why": "What ticking does is unsaid.", "instead": "A count on the button."}
    assert main(Args(page), lambda path, shots: [{"kind": "checkbox", "text": ""}], Reader([found])) == 1
    out, err = capsys.readouterr()
    assert out == "show   checkbox '': What ticking does is unsaid. Instead: A count on the button.\n"
    assert "0 to strike, 1 to show" in err


def test_the_reader_runs_on_the_strike_test_and_may_read_the_pictures_alone(tmp_path: Path) -> None:
    ran = {}

    def model(command: list[str], **how) -> SimpleNamespace:
        ran.update(command=command, **how)
        return SimpleNamespace(stdout=json.dumps({"structured_output": {"findings": [strike(1)]}}), stderr="", returncode=0)

    assert cold_read.reader("the words", tmp_path, model) == [strike(1)]
    given = dict(zip(ran["command"], ran["command"][1:]))
    assert "## The strike test" in given["--system-prompt"] and "## Produce and present" not in given["--system-prompt"]
    assert (given["--reads"], given["--inherit"], ran["input"]) == (str(tmp_path), "nothing", "the words")


@pytest.mark.parametrize("stdout, stderr, said", [("", "usage limit reached\n", "usage limit reached"), ('{"result": "no"}', "", '{"result": "no"}'), ("", "", "exit 1")])
def test_a_reader_that_gave_no_findings_leaves_the_page_unread_saying_why(stdout: str, stderr: str, said: str, tmp_path: Path) -> None:
    with pytest.raises(Unread, match=said.replace("{", "\\{")):
        cold_read.reader("", tmp_path, lambda command, **how: SimpleNamespace(stdout=stdout, stderr=stderr, returncode=1))


def test_a_usage_error_and_a_run_that_fails_exit_3_and_help_0(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    codes = []
    for argv in (["cold-read"], ["cold-read", "--help"], ["cold-read", str(tmp_path / "missing.html")]):
        monkeypatch.setattr("sys.argv", argv)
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
"""


@pytest.mark.full_path
@pytest.mark.starts_process
def test_the_words_are_those_on_screen_each_under_its_kind_and_a_sentence_whole(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text(f"<!doctype html><title>t</title><body>{SHOWN}</body>")
    done = subprocess.run([str(SCRIPT), str(page), "--words", "--json"], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    found = [(w["kind"], w["text"], w["times"]) for w in json.loads(done.stdout)["words"]]
    assert found == [
        ("heading", "Waiting", 1), ("text", "Read the ticket first.", 1), ("placeholder", "any thread", 1),
        ("checkbox", "Hub rail", 1), ("label", "Hub rail", 1), ("checkbox", "", 1), ("button", "Seen", 2),
        ("figure label", "recordings", 1), ("button", "More", 1)]
