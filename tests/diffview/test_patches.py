"""The files, hunks and lines diffview reads out of a git diff, and the lines it opens of a file a note is on.

The diffs are written here from a drawn before and after, in git's own format, so what is read back is checked against the two
files themselves: a reviewer has to see every changed line, at its number, on its side.
"""

import string

import pytest
from hypothesis import example, given
from hypothesis import strategies as st

from check import bin_module, checked

diffview = bin_module("diffview")

SAME, ADDED, GONE = 0, 1, 2
"""What the page calls a line of a hunk."""

# lines that read as part of a diff's own frame, had the hunk's counts not said they are content
content = st.text(string.ascii_letters + " \t+-\\@é\f\r\x85\u2028", max_size=8) | st.sampled_from(
    ["", "-- a/x", "++ b/x", "diff --git a/x b/x", "@@ -1 +1 @@", "\\ No newline at end of file", "Binary files differ", "rename to y"])
name = st.text(string.ascii_letters + "._ -", min_size=1, max_size=8).map(str.strip).filter(lambda n: n not in ("", ".", "..") and "/" not in n)
path = st.lists(name, min_size=1, max_size=3).map("/".join)


@st.composite
def hunks(draw) -> list[dict]:
    """The hunks of one file, each where the page numbers its lines from, as git writes them: apart, and in the file's order."""
    drawn, old, new = [], 1, 1
    for _ in range(draw(st.integers(1, 3))):
        between = draw(st.integers(1, 20))
        old, new = old + between, new + between
        lines = draw(st.lists(st.tuples(st.sampled_from([SAME, ADDED, GONE]), content), min_size=1, max_size=8))
        hunk = {"os": old, "ns": new, "header": draw(st.sampled_from(["", "def f():", "@@ x"])), "lines": []}
        for tag, words in lines:
            hunk["lines"].append([tag, None if tag == ADDED else old, None if tag == GONE else new, words])
            old, new = old + (tag != ADDED), new + (tag != GONE)
        drawn.append(hunk)
    return drawn


def side(start: int, n: int) -> str:
    """git leaves out a count of one."""
    return str(start) if n == 1 else f"{start},{n}"


def written(hunk: dict) -> list[str]:
    olds, news = (sum(tag != other for tag, *_ in hunk["lines"]) for other in (ADDED, GONE))
    head = f"@@ -{side(hunk['os'], olds)} +{side(hunk['ns'], news)} @@" + (f" {hunk['header']}" if hunk["header"] else "")
    return [head, *(" +-"[tag] + words for tag, _, _, words in hunk["lines"])]


@st.composite
def changed(draw) -> tuple[list[str], dict]:
    """One file's part of a git diff, and what the page is to say of it."""
    at, was = draw(path), draw(path)
    kind = draw(st.sampled_from(["modified", "added", "deleted", "renamed", "moved", "binary", "mode"]))
    tab = "\t" if " " in at else ""  # git ends a name holding a space with one
    file = {"path": at, "oldPath": None, "status": "modified", "binary": False, "hunks": []}
    if kind == "mode":
        return [f"diff --git a/{at} b/{at}", "old mode 100644", "new mode 100755"], file
    if kind == "binary":
        return [f"diff --git a/{at} b/{at}", "index 1111111..2222222 100644", f"Binary files a/{at} and b/{at} differ"], file | {"binary": True}
    if kind == "moved":
        return [f"diff --git a/{was} b/{at}", "similarity index 100%", f"rename from {was}", f"rename to {at}"], file | {"status": "renamed", "oldPath": was}
    file["hunks"] = draw(hunks())
    body = [line for hunk in file["hunks"] for line in written(hunk)]
    if draw(st.booleans()):
        body.append("\\ No newline at end of file")
    if kind == "renamed":
        old_tab = "\t" if " " in was else ""
        return [f"diff --git a/{was} b/{at}", "similarity index 90%", f"rename from {was}", f"rename to {at}", "index 1..2 100644",
                f"--- a/{was}{old_tab}", f"+++ b/{at}{tab}", *body], file | {"status": "renamed", "oldPath": was}
    mode = {"added": "new file mode 100644", "deleted": "deleted file mode 100755"}.get(kind)
    froms, to = ("/dev/null" if kind == "added" else f"a/{at}{tab}"), ("/dev/null" if kind == "deleted" else f"b/{at}{tab}")
    return [f"diff --git a/{at} b/{at}", *([mode] if mode else []), "index 1..2", f"--- {froms}", f"+++ {to}", *body], file | {"status": kind}


@checked(150)
@given(st.lists(changed(), max_size=3))
def test_a_diffs_files_reach_the_page_with_every_line_at_its_number(files: list):
    read = diffview.parse_patch("\n".join(line for lines, _ in files for line in lines) + "\n")
    assert [{key: f[key] for key in ("path", "oldPath", "status", "binary", "hunks")} for f in read] == [file for _, file in files]
    for f in read:
        tags = [line[0] for hunk in f["hunks"] for line in hunk["lines"]]
        assert (f["adds"], f["dels"]) == (tags.count(ADDED), tags.count(GONE))


def test_an_added_or_deleted_files_mode_is_kept():
    modes = [f["mode"] for f in diffview.parse_patch(
        "diff --git a/x b/x\nnew file mode 100755\ndiff --git a/y b/y\ndeleted file mode 120000\ndiff --git a/z b/z\nold mode 100644\nnew mode 100755\n")]
    assert modes == ["100755", "120000", None]


def test_a_binary_rename_and_a_git_binary_patch_are_named_and_marked():
    read = diffview.parse_patch("diff --git a/old one.png b/new one.png\nsimilarity index 80%\nrename from old one.png\nrename to new one.png\n"
                                "Binary files a/old one.png and b/new one.png differ\ndiff --git a/x.bin b/x.bin\nGIT binary patch\nliteral 3\nKcmZ\n")
    assert [(f["path"], f["oldPath"], f["binary"]) for f in read] == [("new one.png", "old one.png", True), ("x.bin", None, True)]


def test_a_rename_between_directories_called_a_and_b_keeps_them():
    (f,) = diffview.parse_patch("diff --git a/a/x b/b/y\nsimilarity index 100%\nrename from a/x\nrename to b/y\n")
    assert (f["oldPath"], f["path"]) == ("a/x", "b/y")


def test_a_files_own_lines_read_as_its_diffs_lines_do():
    stored = b"one\r\ntwo\rhalf\r\n"
    (f,) = diffview.parse_patch(diffview.decoded(b"diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1,2 +0,0 @@\n-one\r\n-two\rhalf\r\n"))
    assert [words for *_, words in f["hunks"][0]["lines"]] == diffview.lines_of(stored) == ["one", "two\rhalf"]


@pytest.mark.parametrize(("roots", "path"), [((), "tmp/w/new/dir/x.py"), (("/tmp/w/new",), "dir/x.py"), (("/tmp/w/new/dir/x.py",), "x.py")])
def test_a_compare_of_two_paths_names_its_files_from_the_roots_it_was_given(roots: tuple, path: str):
    (f,) = diffview.parse_patch("diff --git a/tmp/w/old/dir/x.py b/tmp/w/new/dir/x.py\n--- a/tmp/w/old/dir/x.py\n+++ b/tmp/w/new/dir/x.py\n@@ -1 +1 @@\n-a\n+b\n", roots)
    assert f["path"] == path


@pytest.mark.parametrize(("roots", "printed", "path"), [
    (("config", "config-new"), "config-new/a.json", "a.json"),
    (("v1.png", "v1.png.bak"), "v1.png.bak", "v1.png.bak"),
    ((".", "../other"), "../other/.gitignore", ".gitignore"),
    ((".", "../other"), "./.gitignore", ".gitignore"),
    (("old/", "new/"), "old/new/x.py", "new/x.py")])
def test_a_compare_takes_one_root_whole_off_a_path_and_nothing_more(roots: tuple, printed: str, path: str):
    (f,) = diffview.parse_patch(f"diff --git a/{printed} b/{printed}\n--- a/{printed}\n+++ b/{printed}\n@@ -1 +1 @@\n-a\n+b\n", roots)
    assert f["path"] == path


@pytest.mark.parametrize(("spec", "repo", "range_"), [
    ("~/repo@A..B", "~/repo", "A..B"), ("/a@b/repo@A..", "/a@b/repo", "A.."), ("../repo@..B", "../repo", "..B"), ("v1.2..v1.3", ".", "v1.2..v1.3"),
    ("@~3..@", ".", "@~3..@"), ("@{u}..", ".", "@{u}.."), ("main@{u}...", ".", "main@{u}..."), ("~/repo@HEAD@{1}..HEAD", "~/repo", "HEAD@{1}..HEAD"),
    ("~/repo@@..B", "~/repo", "@..B")])
def test_an_at_sign_of_gits_own_is_part_of_the_range(spec: str, repo: str, range_: str):
    assert (diffview.compared(spec), diffview.repo_range(spec)) == (None, (repo, range_))


def test_two_paths_are_compared_wherever_they_are():
    assert [diffview.compared(spec) for spec in ("old=new", "../old=../new", "../v1/a.py=a.py", "A..B=x")] == [
        ("old", "new"), ("../old", "../new"), ("../v1/a.py", "a.py"), None]


def test_each_commits_file_carries_the_blobs_of_its_two_sides():
    one, two, none = "1" * 40, "2" * 40, "0" * 40
    raw = (f":100644 100644 {one} {two} M\ta.txt\n:000000 100644 {none} {two} A\tnew.txt\n:100644 000000 {one} {none} D\tgone.txt\n"
           f":100644 100644 {one} {two} R090\twas.txt\tis.txt\n\n")
    patch = "".join(f"diff --git a/{was} b/{now}\n" for was, now in [("a.txt", "a.txt"), ("new.txt", "new.txt"), ("gone.txt", "gone.txt"), ("other", "other")])
    patch += f"diff --git a/was.txt b/is.txt\nrename from was.txt\nrename to is.txt\n:100644 100644 {two} {one} M\ta.txt\n"
    assert {f["path"]: f["blobs"] for f in diffview.with_blobs(raw + patch)} == {
        "a.txt": [one, two], "new.txt": [None, two], "gone.txt": [one, None], "other": [None, None], "is.txt": [one, two]}


# --- what a note opens of a file no hunk shows


@checked(150)
@given(st.integers(1, 60), st.lists(st.tuples(st.integers(1, 70), st.none() | st.integers(0, 9)), min_size=1, max_size=5), st.integers(0, 6))
@example(n_lines=60, noted=[(10, None), (15, None)], context=2)  # two windows that touch
def test_the_windows_on_a_file_show_each_noted_line_with_its_context_and_no_line_twice(n_lines: int, noted: list, context: int):
    notes = [{"line": line} | ({} if more is None else {"end": line + more}) for line, more in noted]
    windows = diffview.merge_windows([diffview.note_window(n, n_lines, context) for n in notes])
    shown = [no for a, b in windows for no in range(a, b + 1)]
    # a note past the file's end is one on its last line
    wanted = {no for line, more in noted for at in range(min(line, n_lines), min(line + (more or 0), n_lines) + 1)
              for no in range(at - context, at + context + 1) if 1 <= no <= n_lines}
    assert shown == sorted(wanted)
    assert all(b + 1 < a for (_, b), (a, _) in zip(windows, windows[1:]))


def test_a_note_on_a_whole_file_opens_its_top():
    assert diffview.note_window({}, 10_000, 3) == (1, diffview.TOP_WINDOW)
    assert diffview.note_window({"line": None}, 5, 3) == (1, 5)


@pytest.mark.parametrize(("path", "first", "lang"), [
    ("a/x.PY", "", "python"), ("Dockerfile.dev", "", "dockerfile"), ("Makefile", "", "makefile"), ("notes.txt", "#!/bin/sh", None), ("x.weird", "#!/bin/sh", None),
    ("run", "#!/usr/bin/env python3", "python"), ("run", "#!/bin/zsh", "bash"), ("run", "#!/usr/bin/env fish", None), ("run", "plain", None),
    ("bin/run", "plain", "bash"), ("scripts/run", "", "bash"), ("bin/run", "#!/usr/bin/python", "python"),
])
def test_a_files_language_is_its_names_or_its_first_lines(path: str, first: str, lang: str | None):
    assert diffview.guess_lang({"path": path, "hunks": [{"os": 1, "ns": 1, "lines": [[ADDED, None, 1, first]]}]}) == lang


@pytest.mark.parametrize(("os", "ns"), [(0, 1), (1, 0)], ids=["added", "deleted"])
def test_a_script_with_one_side_alone_is_read_by_its_shebang_too(os: int, ns: int):
    assert diffview.guess_lang({"path": "run", "hunks": [{"os": os, "ns": ns, "lines": [[ADDED, None, 1, "#!/bin/sh"]]}]}) == "bash"


def test_a_shebang_further_down_is_no_files_first_line():
    assert diffview.guess_lang({"path": "run", "hunks": [{"os": 40, "ns": 41, "lines": [[ADDED, None, 41, "#!/bin/sh"]]}]}) is None
