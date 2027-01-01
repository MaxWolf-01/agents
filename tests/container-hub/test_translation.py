"""What script the hub tab is served: its sources translated, the release's, or the one before."""

import shutil
import subprocess
from pathlib import Path

import pytest

from fakes import InProcess  # puts mx/ on sys.path
from hub import translation
from hub.translation import Script, digest


def no_bun(page: Path) -> bytes:
    raise FileNotFoundError("no bun")


def joined(page: Path) -> bytes:
    """A stand-in for bun: the sources one after another, refused while one holds a syntax error."""
    text = "".join(path.read_text() for path in translation.sources(page))
    if ": =" in text:
        raise OSError("a syntax error")
    return text.encode()


@pytest.fixture
def page(tmp_path: Path) -> Path:
    (tmp_path / "main.ts").write_text("import { said } from './words.ts';\nconsole.log(said as string);\n")
    (tmp_path / "words.ts").write_text("export const said: string = 'hello';\n")
    return tmp_path


def released(page: Path) -> None:
    translation.release(page, lambda _: b"the release's\n")


def test_a_release_serves_its_script_without_bun(page: Path) -> None:
    released(page)
    assert Script(page, translate=no_bun).read() == b"the release's\n"


def test_sources_changed_since_the_release_without_bun_leave_its_script_and_say_so(page: Path, capfd: pytest.CaptureFixture) -> None:
    released(page)
    (page / "words.ts").write_text("export const said: string = 'changed';\n")
    script = Script(page, translate=no_bun)
    assert (script.read(), script.read()) == (b"the release's\n", b"the release's\n")
    assert capfd.readouterr().err.count("the last release of its script") == 1


def test_neither_bun_nor_a_release_is_an_error(page: Path) -> None:
    with pytest.raises(OSError, match="no bun"):
        Script(page, translate=no_bun).read()


def test_a_checkout_serves_its_sources_as_they_stand_and_the_script_before_while_they_do_not_translate(
        page: Path, capfd: pytest.CaptureFixture) -> None:
    released(page)
    script = Script(page, translate=joined)
    (page / "words.ts").write_text("export const said: string = 'changed';\n")
    changed = script.read()
    assert b"changed" in changed
    (page / "words.ts").write_text("export const said: = ;\n")
    assert script.read() == changed
    assert "its script as last served: a syntax error" in capfd.readouterr().err
    (page / "words.ts").write_text("export const said = 'mended';\n")
    assert b"mended" in script.read()


def test_the_digest_leaves_out_what_the_tab_does_not_run(page: Path) -> None:
    was = digest(page)
    shutil.copy(page / "words.ts", page / "words.test.ts")
    assert digest(page) == was


def test_a_module_of_another_pages_directory_is_one_of_the_sources(page: Path) -> None:
    other = page / "other"
    other.mkdir()
    (other / "main.ts").write_text("import {\n  said,\n} from '../words.ts';\nimport '../apart.js';\n")
    (page / "apart.js").write_text("")
    assert translation.sources(other) == [page / "apart.js", other / "main.ts", page / "words.ts"]


def test_bun_is_the_one_on_path_else_the_checkouts_own(tmp_path: Path) -> None:
    own = tmp_path / "node_modules/.bin/bun"
    assert translation.found_bun(lambda _: None, tmp_path) is None
    own.parent.mkdir(parents=True)
    own.touch()
    assert translation.found_bun(lambda _: None, tmp_path) == str(own)
    assert translation.found_bun(lambda name: f"/bin/{name}", tmp_path) == "/bin/bun"


def test_what_bun_says_of_a_source_it_cannot_translate_is_passed_on(page: Path) -> None:
    ran = lambda code, out=b"", err=b"": lambda *_, **__: subprocess.CompletedProcess([], code, out, err)
    assert translation.translated(page, lambda: "bun", ran(0, b"script")) == b"script"
    with pytest.raises(OSError, match="words.ts:1: Unexpected ="):
        translation.translated(page, lambda: "bun", ran(1, err=b"words.ts:1: Unexpected =\n"))
    with pytest.raises(OSError, match="no bun on PATH"):
        translation.translated(page, lambda: None)


def test_the_tab_is_served_with_its_script_in_it_which_ends_no_script_element(w: InProcess, page: Path) -> None:
    w.hub.script = Script(page, translate=lambda _: b"say('</script>')")
    served = w.hub.tab_page()
    assert rb"say('<\/script>')" in served and b"__HUB_TAB__" not in served


@pytest.mark.full_path
@pytest.mark.starts_process
def test_bun_makes_one_script_of_the_sources_and_says_what_it_cannot_translate(page: Path) -> None:
    if not translation.found_bun():
        pytest.skip("no bun")
    script = translation.translated(page)
    assert b"hello" in script and b": string" not in script and b"import" not in script
    (page / "words.ts").write_text("export const said: = ;\n")
    with pytest.raises(OSError, match="words.ts"):
        translation.translated(page)
