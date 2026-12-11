"""The reflow to one sentence per line, held over the repo's own prose, and the commit hook that hints where a commit breaks it."""

import ast
import functools
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "sembr.py"
HOOK = ROOT / ".githooks" / "pre-commit"

spec = importlib.util.spec_from_file_location("sembr", SCRIPT)
sembr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sembr)

FILES = {
    name: (ROOT / name).read_text()
    for name in subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "*.md", "*.py"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    if (ROOT / name).is_file() and not (ROOT / name).is_symlink()
}


@functools.cache
def reflowed(name: str) -> str:
    return sembr.reflow(name, FILES[name])


def words(text: str) -> list[str]:
    """The words of a file, less the `>` and `#` that open a blockquote's or a comment's lines, which a reflow adds and drops."""
    return [w for w in text.split() if w.strip(">#")]


RENDER = MarkdownIt("commonmark").enable(["table", "strikethrough"])


@pytest.mark.parametrize("name", sorted(FILES))
def test_a_reflow_changes_whitespace_alone(name: str) -> None:
    before = FILES[name]
    after = reflowed(name)
    assert words(after) == words(before)
    if name.endswith(".md"):
        assert " ".join(RENDER.render(after).split()) == " ".join(
            RENDER.render(before).split()
        )
    else:
        assert ast.dump(collapsed(ast.parse(after))) == ast.dump(
            collapsed(ast.parse(before))
        )
    assert sembr.reflow(name, after) == after


def collapsed(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(body, list)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
        ):
            if isinstance(body[0].value.value, str):
                body[0].value.value = " ".join(body[0].value.value.split())
    return tree


@pytest.mark.parametrize("name", sorted(n for n in FILES if n.endswith(".md")))
def test_code_tables_headings_and_frontmatter_are_never_reflowed(name: str) -> None:
    before = FILES[name]
    after = reflowed(name)
    lines = before.splitlines(keepends=True)
    if lines and lines[0] == "---\n":
        end = lines.index("---\n", 1) + 1
        assert after.startswith("".join(lines[:end]))
        lines = lines[end:]
    tokens = RENDER.parse("".join(lines))
    for tok in tokens:
        if tok.map and tok.type in {
            "fence",
            "code_block",
            "html_block",
            "heading_open",
            "table_open",
            "hr",
        }:
            assert "".join(lines[tok.map[0] : tok.map[1]]) in after, (
                f"{tok.type} at line {tok.map[0] + 1}"
            )
    spans = [
        c.content
        for tok in tokens
        if tok.type == "inline"
        for c in tok.children or []
        if c.type == "code_inline"
    ]
    for span in [s for s in spans if any(s in line for line in before.splitlines())]:
        assert any(span in line for line in after.splitlines()), (
            f"`{span}` no longer sits on one line"
        )


def test_a_line_breaks_where_a_sentence_ends_and_a_sentence_it_cut_off_takes_its_rest_back() -> (
    None
):
    cases = {
        "One. Two? Three!\n": "One.\nTwo?\nThree!\n",
        "Wrapped over\ntwo lines. And `a. B` stays.\n": "Wrapped over\ntwo lines.\nAnd `a. B` stays.\n",
        "First. The\nrest of it. Next.\n": "First.\nThe rest of it.\nNext.\n",
        "step: 1\nAn intent. Then more.\n_Avoid_: x\n": "step: 1\nAn intent.\nThen more.\n_Avoid_: x\n",
        "Use e.g. Python, i.e. CPython. Then (see A. Smith) more.\n": "Use e.g. Python, i.e. CPython.\nThen (see A. Smith) more.\n",
        "See cf. Fig. 3 vs. Python. Then more.\n": "See cf. Fig. 3 vs. Python.\nThen more.\n",
        "- **Bold.** Then two.\n  Wrapped. Three.\n": "- **Bold.**\n  Then two.\n  Wrapped.\n  Three.\n",
        "> Quoted. Then more.\n": "> Quoted.\n> Then more.\n",
        "Ends at 1. 2. ```Not a fence``` here.\n": "Ends at 1. 2. ```Not a fence``` here.\n",
        'See [x](u "One. Two") here.\n': 'See [x](u "One. Two") here.\n',
        'A <abbr title="One. Two">t</abbr> here.\n': 'A <abbr title="One. Two">t</abbr> here.\n',
        "Hard break. Here.  \nKept.\n": "Hard break.\nHere.  \nKept.\n",
        "Ends a block.\n</taste>\n": "Ends a block.\n</taste>\n",
        "---\na: One. Two.\n\nb: x\n---\n\nBody. Two.\n": "---\na: One. Two.\n\nb: x\n---\n\nBody.\nTwo.\n",
    }
    assert {before: sembr.reflow("x.md", before) for before in cases} == cases


def test_a_docstring_breaks_only_where_tyro_would_join_the_lines_again() -> None:
    before = (
        '"""Summary. Then more\nwrapped. `code` opens this. Last.\n\n- An item. The copy a\n  document reads. Done.\n\nExamples:\n\n    a. B\n"""\n'
        '# /// script\n# x = "A. B"\n# ///\n# A comment. Two.\n# Wrapped\n# here.\nx = "Not. A docstring."\n'
    )
    after = (
        '"""Summary.\nThen more wrapped. `code` opens this.\nLast.\n\n- An item. The copy a\n  document reads. Done.\n\nExamples:\n\n    a. B\n"""\n'
        '# /// script\n# x = "A. B"\n# ///\n# A comment.\n# Two.\n# Wrapped\n# here.\nx = "Not. A docstring."\n'
    )
    assert sembr.reflow("x.py", before) == after


def test_a_named_file_is_reflowed_in_place(tmp_path: Path) -> None:
    repo = scratch_repo(tmp_path)
    (repo / "notes.md").write_text("One. Two.\n")
    out = run(["tools/sembr.py", "notes.md"], repo)
    assert (out.returncode, out.stdout) == (0, "reflowed notes.md\n")
    assert (repo / "notes.md").read_text() == "One.\nTwo.\n"


@pytest.mark.parametrize("prefix", sembr.EXCLUDED)
def test_an_excluded_file_is_never_reflowed(prefix: str, tmp_path: Path) -> None:
    name = next(
        n for n in sorted(FILES) if n.startswith(prefix) and reflowed(n) != FILES[n]
    )
    repo = scratch_repo(tmp_path)
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (repo / name).write_text(FILES[name])
    assert run(["tools/sembr.py", name], repo).returncode == 0
    assert (repo / name).read_text() == FILES[name]


WRAP = "This line runs on past sixty characters and then it is broken off\nmid-sentence by hand.\n"


def test_a_sentence_wrapped_by_hand_is_flagged_and_a_deliberate_break_is_not() -> None:
    deliberate = (
        "A line of its own that is long enough to count, and then a key line\nstep: 2\n\n"
        "A short line\nwrapped.\n\n"
        "Introduces a list that is long enough to be counted as wrapped:\nfirst, second.\n\n"
        "[A link that is long enough to count](https://example.com/a/long/path)\n[another](https://b)\n\n"
        "A prompt block's last sentence, long enough to be counted as a wrap\n</taste>\n"
    )
    assert sembr.flagged("x.md", WRAP) == [(1, "wrapped")]
    assert sembr.flagged("x.md", deliberate) == []
    assert sembr.flagged("x.py", "# " + WRAP.replace("\n", "\n# ", 1)) == [
        (1, "wrapped")
    ]
    assert sembr.flagged("x.md", "Intro.\n\nOne. Two.\n") == [(3, "two sentences")]


@pytest.mark.parametrize(
    "name",
    [
        "docs/figures/story/story.md",
        "GLOSSARY.md",
        "mx/skills/writing-for-humans/references.md",
        "claude/CLAUDE.md",
        "mx/skills/dispatch/worker-prompt.md",
    ],
)
def test_the_repos_structure_lines_are_not_taken_for_wraps(name: str) -> None:
    assert [
        n for n, kind in sembr.flagged(name, FILES[name]) if kind == "wrapped"
    ] == []


def test_a_commit_is_hinted_at_the_line_it_adds_and_takes_it_as_staged(
    tmp_path: Path,
) -> None:
    repo = hooked_repo(tmp_path)
    (repo / "notes.md").write_text("Old. Two.\n")
    git(repo, "add", "notes.md")
    git(repo, "commit", "-q", "--no-verify", "-m", "old")
    (repo / "notes.md").write_text("Old. Two.\n\nNew. Two.\n")
    git(repo, "add", "notes.md")

    out = run(["git", "commit", "-q", "-m", "new"], repo)

    assert out.returncode == 0
    assert (
        out.stderr
        == "info: notes.md:3 holds two sentences; one sentence per line is preferred, and `tools/sembr.py notes.md` breaks them apart\n"
    )
    assert git(repo, "show", "HEAD:notes.md") == "Old. Two.\n\nNew. Two.\n"


def test_a_commit_with_many_breaks_is_hinted_once_and_the_hints_list_them_all(
    tmp_path: Path,
) -> None:
    repo = hooked_repo(tmp_path)
    (repo / "notes.md").write_text("One. Two.\n\n" + WRAP + "\nThree. Four.\n")
    git(repo, "add", "notes.md")
    listed = run(["tools/sembr.py", "--staged", "--hints"], repo).stdout
    as_json = json.loads(run(["tools/sembr.py", "--staged", "--json"], repo).stdout)

    out = run(["git", "commit", "-q", "-m", "notes"], repo)

    assert out.returncode == 0
    assert out.stderr == (
        "info: notes.md:1 holds two sentences, and 2 more lines break one sentence per line;"
        " `tools/sembr.py --staged --hints` lists them (disregard without comment where a wrap is deliberate)\n"
    )
    assert (
        listed
        == "notes.md:1: holds two sentences\nnotes.md:3: looks wrapped by hand\nnotes.md:6: holds two sentences\n"
    )
    assert as_json == [
        {"path": "notes.md", "line": 1, "kind": "two sentences"},
        {"path": "notes.md", "line": 3, "kind": "wrapped"},
        {"path": "notes.md", "line": 6, "kind": "two sentences"},
    ]


def test_install_leaves_another_pre_commit_hook_standing_and_names_it(
    tmp_path: Path,
) -> None:
    repo = scratch_repo(tmp_path)
    shutil.copytree(HOOK.parent, repo / HOOK.parent.name)
    theirs = repo / ".git" / "hooks" / "pre-commit"
    theirs.write_text("#!/bin/sh\nexec tracker check\n")
    out = subprocess.run(
        ["make", "-s", "-f", str(ROOT / "Makefile"), "install"],
        cwd=repo,
        env=ENV,
        capture_output=True,
        text=True,
    )
    assert out.returncode == 0
    assert theirs.read_text() == "#!/bin/sh\nexec tracker check\n"
    assert f"{theirs} is another hook" in out.stderr


def scratch_repo(tmp_path: Path) -> Path:
    """A repo holding the reflow tool."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "tools")
    git(repo, "init", "-q")
    return repo


def hooked_repo(tmp_path: Path) -> Path:
    """A scratch repo with the commit hook installed as `make install` installs it."""
    repo = scratch_repo(tmp_path)
    shutil.copytree(HOOK.parent, repo / HOOK.parent.name)
    subprocess.run(
        ["make", "-s", "-f", str(ROOT / "Makefile"), "install"],
        cwd=repo,
        env=ENV,
        check=True,
    )
    return repo


ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env=ENV, capture_output=True, text=True, check=True
    ).stdout


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, env=ENV, capture_output=True, text=True)
