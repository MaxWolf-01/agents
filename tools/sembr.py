#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.12"
# dependencies = ["markdown-it-py", "tyro"]
# ///
"""Reflow prose to one sentence per line, and hint at the lines a commit adds that break it: markdown paragraphs, and Python docstrings and comment blocks.

A reflow changes whitespace alone.
It breaks a line between two sentences, and where that leaves the start of a sentence at the end of the line, it joins the line after it on, if that line goes on with the sentence (it opens lowercase).
It joins no other lines, since a line break inside a paragraph is as often a line of its own (a glossary's `_Avoid_:` line, a `key: value` line a script reads) as a sentence wrapped.
Fenced code, tables, headings, frontmatter, HTML blocks and inline code stay as they are, and so do the files under the paths in EXCLUDED.
A reflow whose markdown would render differently, or whose Python would parse differently, is refused and the file left alone.
A PATH that is neither markdown (`.md`) nor Python (`.py`), or is excluded, is skipped.

--staged writes nothing and always exits 0.
It reads the staged prose files and names the lines the staged changes add or change that hold two sentences, or look like a sentence wrapped by hand: a long line ending mid-sentence, not on a colon, whose next line goes on lowercase under the same lead and not as a `key:` line.

JSON schema (--staged --json):

    [{"path": "str", "line": "int", "kind": "two sentences|wrapped"}]

Examples:

    tools/sembr.py README.md tools/sembr.py
    tools/sembr.py --staged
    tools/sembr.py --staged --hints
"""

import ast
import difflib
import io
import json
import os
import re
import subprocess
import sys
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import tyro
from markdown_it import MarkdownIt

# Test fixtures, figure sources whose renders record their bytes, third-party texts kept verbatim, and the changelog, whose entries are a subject with a paragraph's lead indented under it (tools/changelog_section.py).
EXCLUDED = (
    "mx/CHANGELOG.md",
    "mx/skills/tracker/corpus/",
    "mx/skills/session-page/fixtures/",
    "docs/figures/board-fixture/",
    "docs/figures/hub-fixture/",
    "docs/figures/render.py",
    "resources/",
)
FIX = "tools/sembr.py"


@dataclass
class Args:
    paths: Annotated[tuple[Path, ...], tyro.conf.Positional] = ()
    """Files to reflow in place."""
    staged: bool = False
    """Write nothing: print one hint for the staged changes, naming the first line that breaks one sentence per line and how many more do; PATHs are ignored."""
    hints: bool = False
    """With --staged, print every such line, one each, rather than the hint."""
    json: bool = False
    """With --staged, print every such line as JSON (the schema above)."""


def main(args: Args) -> int:
    root = Path(git("rev-parse", "--show-toplevel").strip())
    if args.staged:
        found = staged_hints(root)
        if args.json:
            print(json.dumps([{"path": p, "line": n, "kind": k} for p, n, k in found]))
        elif args.hints:
            print(
                *(f"{p}:{n}: {SAYS[k]}" for p, n, k in found),
                sep="\n",
                end="\n" if found else "",
            )
        elif found:
            print(hint(found), file=sys.stderr)
        return 0
    if not args.paths:
        print(f"{FIX}: name the files to reflow, or pass --staged", file=sys.stderr)
        return 2
    failed = False
    for name in prose([str(p.resolve().relative_to(root)) for p in args.paths], root):
        path = root / name
        text = path.read_text()
        try:
            new = reflow(name, text)
        except ReflowError as e:
            print(f"{name}: {e}; left as it is", file=sys.stderr)
            failed = True
            continue
        if new != text:
            path.write_text(new)
            print(f"reflowed {name}")
    return 1 if failed else 0


class ReflowError(Exception):
    pass


def reflow(name: str, text: str) -> str:
    """`text` reflowed, as the file `name` holds it; `text` itself where `name` is not prose."""
    if name.endswith(".md"):
        return reflow_markdown(text)
    if name.endswith(".py"):
        return reflow_python(text)
    return text


# Which files are prose.


def prose(names: list[str], root: Path) -> list[str]:
    return [
        n
        for n in names
        if n.endswith((".md", ".py"))
        and not n.startswith(EXCLUDED)
        and not (root / n).is_symlink()
    ]


# Sentences.

ABBREVIATIONS = {
    "cf.",
    "vs.",
    "mr.",
    "mrs.",
    "ms.",
    "dr.",
    "st.",
    "fig.",
    "approx.",
    "al.",
    "incl.",
    "resp.",
    "viz.",
}
CLOSERS = ")]\"'”’*_"
OPENERS = "([\"'“‘*_"
# A line opening with one of these would start a block of its own in markdown: a numbered list, a code fence.
BLOCK_START = re.compile(r"\d+[.)](\s|$)|```")
# Where a sentence break cannot fall: code spans, HTML tags, link destinations.
GUARDED = re.compile(
    r"(?P<ticks>`+).*?(?<!`)(?P=ticks)(?!`)|<[A-Za-z/!][^<>]*>|\]\([^)]*\)"
)


def sentences(text: str, strict: bool = False) -> list[str]:
    """`text`, one line, split between its sentences. `strict` breaks only before a capital letter."""
    guarded = [m.span() for m in GUARDED.finditer(text)]
    out, start = [], 0
    for gap in re.finditer(r"\s+", text):
        i, j = gap.span()
        if any(a < i < b for a, b in guarded):
            continue
        if ends_sentence(text[start:i]) and starts_sentence(text[j:], strict):
            out.append(text[start:i])
            start = j
    out.append(text[start:])
    return out


def ends_sentence(text: str) -> bool:
    w = text.rsplit(None, 1)[-1].rstrip(CLOSERS) if text.strip() else ""
    if not w or w[-1] not in ".!?":
        return False
    core = w.lstrip(OPENERS)
    return w[-1] != "." or not (
        core.lower() in ABBREVIATIONS or re.fullmatch(r"(?:[A-Za-z]\.)+", core)
    )


def starts_sentence(rest: str, strict: bool) -> bool:
    if strict:
        return rest[:1].isupper()
    if BLOCK_START.match(rest):
        return False
    c = rest.lstrip(OPENERS)[:1]
    return c.isupper() or c.isdigit() or c == "`"


@dataclass
class Row:
    """A line of prose: what opens it ahead of its text, the text, and what follows it (trailing whitespace, a closing quote)."""

    n: int
    lead: str
    text: str
    trail: str
    rest: str
    """What opens a line broken off this one."""


def flow(
    rows: list[Row], lines: list[str], strict: bool = False
) -> dict[int, list[str]]:
    """Each row's line broken between its sentences, as the lines that replace it.

    Where a break leaves the start of a sentence at the end of a line, the row right after it goes on with that sentence when it opens lowercase under the same lead, and is joined on, leaving no line in its place.
    """
    edits: dict[int, list[str]] = {}
    i = 0
    while i < len(rows):
        row = rows[i]
        last, lead, text, trail, out = row.n, row.lead, row.text, row.trail, []
        i += 1
        while True:
            said = sentences(text, strict)
            after = rows[i] if i < len(rows) else None
            if (
                len(said) > 1
                and not trail
                and after
                and after.n == last + 1
                and after.lead == row.rest
                and after.text[:1].islower()
                and not ends_sentence(said[-1])
            ):
                out += [lead + said[0]] + [row.rest + s for s in said[1:-1]]
                lead, text, trail, last = (
                    row.rest,
                    f"{said[-1]} {after.text}",
                    after.trail,
                    after.n,
                )
                edits[after.n] = []
                i += 1
                continue
            out += [lead + said[0]] + [row.rest + s for s in said[1:]]
            out[-1] += trail
            break
        if out != [lines[row.n].rstrip("\n")] or last > row.n:
            edits[row.n] = out
    return edits


def apply(lines: list[str], edits: dict[int, list[str]]) -> str:
    """`lines` with each line `edits` names replaced by the lines it maps to."""
    return "".join(
        "".join(new + "\n" for new in edits[n]) if n in edits else line
        for n, line in enumerate(lines)
    )


# Markdown.

MD = MarkdownIt("commonmark").enable(["table", "strikethrough"])


def reflow_markdown(text: str) -> str:
    lines = text.splitlines(keepends=True)
    if not lines or "\r" in text:
        return text
    edits = {}
    for rows in paragraphs(lines):
        edits |= flow(rows, lines)
    out = apply(lines, edits)
    if not text.endswith("\n"):
        out = out.removesuffix("\n")
    if render(out) != render(text):
        raise ReflowError("a reflow would change how it renders")
    return out


def paragraphs(lines: list[str]) -> list[list[Row]]:
    """The rows of each paragraph of a markdown file's `lines`, its frontmatter left out."""
    start = frontmatter_end(lines)
    tokens = MD.parse("".join(lines[start:]))
    return [
        paragraph_rows(
            tok.map[0] + start,
            lines[tok.map[0] + start : tok.map[1] + start],
            tokens[i + 1].content,
        )
        for i, tok in enumerate(tokens)
        if tok.type == "paragraph_open" and tok.map
    ]


def frontmatter_end(lines: list[str]) -> int:
    if lines[0].rstrip() != "---":
        return 0
    for n, line in enumerate(lines[1:], 1):
        if line.rstrip() == "---":
            return n + 1
    return 0


def paragraph_rows(first: int, source: list[str], content: str) -> list[Row]:
    """The lines of a paragraph, `source`, from line `first` of the file on; none where markdown-it maps them other than one to one."""
    texts = content.split("\n")
    if len(texts) != len(source):
        return []
    rows = []
    for k, (line, text) in enumerate(zip(source, texts)):
        line, text = line.rstrip("\n"), text.strip()
        end = len(line.rstrip())
        # What opens the line ahead of its text: indentation, a list marker, a blockquote's `>`.
        lead = line[: end - len(text)]
        if not line[:end].endswith(text) or "\t" in lead:
            return []
        rows.append(
            Row(
                first + k,
                lead,
                text,
                line[end:],
                re.sub(r"[^>\s]", " ", lead) if k == 0 else lead,
            )
        )
    return rows


def render(text: str) -> str:
    return " ".join(MD.render(text).split())


# Python.


def reflow_python(text: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return text
    lines = text.splitlines(keepends=True)
    out = apply(
        lines,
        flow(docstring_rows(tree, lines), lines, strict=True)
        | flow(comment_rows(text, lines), lines),
    )
    try:
        same = shape(ast.parse(out)) == shape(tree)
    except SyntaxError:
        same = False
    if not same:
        raise ReflowError("a reflow would change what it parses to")
    return out


def shape(tree: ast.AST) -> str:
    """The tree with each docstring's whitespace collapsed, which a reflow may move."""
    for node in docstrings(tree):
        node.value.value = " ".join(node.value.value.split())
    return ast.dump(tree)


def docstrings(tree: ast.AST) -> list[ast.Expr]:
    """The docstrings of a module, class or function.

    A string statement after a dataclass field is not one: tyro shows its line breaks in --help as they are.
    """
    owners = [
        n
        for n in ast.walk(tree)
        if isinstance(
            n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        )
    ]
    return [
        n.body[0]
        for n in owners
        if n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
        and isinstance(n.body[0].value.value, str)
    ]


LIST_ITEM = re.compile(r"([-*+]|\d+[.)]) ")


def docstring_rows(tree: ast.AST, lines: list[str]) -> list[Row]:
    """The prose lines of every docstring that is one triple-quoted literal: those at its own indentation, less list items.

    A line breaks only before a capital letter, since tyro joins a line onto the one above only when it opens with a letter, so --help reads as before.
    A list item stays as it is: tyro prints each of its lines on a line of its own.
    """
    rows = []
    for node in docstrings(tree):
        s, e = node.lineno - 1, node.end_lineno - 1
        col = len(lines[s].encode()[: node.col_offset].decode())
        end = len(lines[e].encode()[: node.end_col_offset].decode())
        opening = re.match(r"[rRuU]?('''|\"\"\")", lines[s][col:])
        if (
            not opening
            or lines[s][:col].strip()
            or not lines[e][:end].endswith(opening.group(1))
            or lines[e][end:].strip()
        ):
            continue
        indents = [
            len(line) - len(line.lstrip())
            for line in lines[s + 1 : e + 1]
            if line.strip()
        ]
        base = min(indents) if indents else col
        for n in range(s, e + 1):
            line = lines[n].rstrip()
            lo = col + opening.end() if n == s else base
            hi = end - 3 if n == e else len(line)
            text = line[lo:hi]
            if (
                text.strip()
                and (n == s or not line[:lo].strip() and text[:1].strip())
                and not LIST_ITEM.match(text)
            ):
                rows.append(Row(n, line[:lo], text, line[hi:], " " * base))
    return rows


def comment_rows(text: str, lines: list[str]) -> list[Row]:
    """The whole-line `# ` comments that are prose; a numbered or bulleted item, and the script metadata block (`# /// script`), are not."""
    rows, metadata = [], False
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.COMMENT or tok.line[: tok.start[1]].strip():
            continue
        if tok.string.startswith("# ///"):
            metadata = tok.string.rstrip() != "# ///" or not metadata
        elif (
            not metadata
            and re.match(r"# [A-Za-z0-9`'\"(\[]", tok.string)
            and not LIST_ITEM.match(tok.string[2:])
        ):
            lead = tok.line[: tok.start[1]] + "# "
            rows.append(Row(tok.start[0] - 1, lead, tok.string[2:].rstrip(), "", lead))
    return rows


# Hints.

# Shorter lines are left alone: a short line ending mid-sentence is more often a deliberate break than a wrap.
WRAP_WIDTH = 60
# A line a script reads as `key: value` (story.md's `step: 2`, `region: ...`).
KEY_LINE = re.compile(r"[\w-]+:(\s|$)")
SAYS = {"two sentences": "holds two sentences", "wrapped": "looks wrapped by hand"}


def hint(found: list[tuple[str, int, str]]) -> str:
    """The one line a commit is told: its first flagged line, and how many more there are."""
    path, line, kind = found[0]
    if len(found) > 1:
        return (
            f"info: {path}:{line} {SAYS[kind]}, and {len(found) - 1} more lines break one sentence per line;"
            f" `{FIX} --staged --hints` lists them (disregard without comment where a wrap is deliberate)"
        )
    if kind == "wrapped":
        return f"info: {path}:{line} looks wrapped by hand; one sentence per line is preferred (disregard without comment if the wrap is deliberate)"
    return f"info: {path}:{line} holds two sentences; one sentence per line is preferred, and `{FIX} {path}` breaks them apart"


def flagged(name: str, text: str) -> list[tuple[int, str]]:
    """The lines of `text` (from 1) that hold two sentences, or look like a sentence wrapped by hand onto the next line, each with which."""
    lines = text.splitlines(keepends=True)
    if name.endswith(".md") and lines and "\r" not in text:
        blocks = [(rows, False) for rows in paragraphs(lines)]
    elif name.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return []
        blocks = [
            (docstring_rows(tree, lines), True),
            (comment_rows(text, lines), False),
        ]
    else:
        return []
    two = [
        (r.n + 1, "two sentences")
        for rows, strict in blocks
        for r in rows
        if len(sentences(r.text, strict)) > 1
    ]
    wrapped = [
        (a.n + 1, "wrapped")
        for rows, _ in blocks
        for a, b in zip(rows, rows[1:])
        if b.n == a.n + 1
        and b.lead == a.rest
        and not a.trail
        and len(a.text) >= WRAP_WIDTH
        and not ends_sentence(a.text)
        and not a.text.endswith(":")
        and b.text[:1].islower()
        and not KEY_LINE.match(b.text)
    ]
    return sorted(two + wrapped)


def staged_hints(root: Path) -> list[tuple[str, int, str]]:
    """Each flagged line of a staged prose file that the staged changes add or change."""
    names = [
        n
        for n in git(
            "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z", cwd=root
        ).split("\0")
        if n
    ]
    found = []
    for name in prose(names, root):
        staged = git("show", f":{name}", cwd=root)
        head = subprocess.run(
            ["git", "show", f"HEAD:{name}"], capture_output=True, text=True, cwd=root
        ).stdout
        changed = touched(head, staged)
        found += [(name, n, kind) for n, kind in flagged(name, staged) if n in changed]
    return found


def touched(old: str, new: str) -> set[int]:
    """The lines of `new` (from 1) that `old` does not hold in place."""
    ops = difflib.SequenceMatcher(
        None, old.splitlines(), new.splitlines(), autojunk=False
    ).get_opcodes()
    return {n + 1 for tag, _, _, j1, j2 in ops if tag != "equal" for n in range(j1, j2)}


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
        cwd=cwd or os.getcwd(),
    ).stdout


if __name__ == "__main__":
    sys.exit(main(tyro.cli(Args, description=__doc__)))
