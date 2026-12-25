#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "playwright"]
# ///
"""Have a page read by a model that did not make it, which names the words the page could do without and the controls
that do not show what they do.

Renders PAGE at rest at 1400px, lists every word a reader sees there with the kind of element it sits in, and hands
both, the render and the list, to the reader. Its test is the strike test of the skill this script belongs to
(SKILL.md). The words are those on screen as the page opens: what a click or a hover brings up is not among them.

Each run reads the page anew. It leaves one `<meta name="cold-read">` line in PAGE, which holds for the page's content
as it stands: `read`, or `unread: <why>` where the page did not render or the reader gave no answer. Any later change to
the page voids it. A page that changed while it was read is left as it is.

A finding is `strike`, a word whose loss costs the reader nothing, or `show`, a control or a label that leaves a
stranger unable to say what it does.

JSON schema (--json):

    {"page": str, "unread": str, "words": [{"kind": str, "text": str, "times": int}],
     "findings": [{"verdict": "strike"|"show", "kind": str, "text": str, "why": str, "instead": str}]}

With --words, `findings` is empty and PAGE is left as it is.

Exit codes: 0 nothing found, 1 findings, 2 unread, 3 the run itself failed, a usage error among them.

Examples:

    cold-read agent/show/upload-retries/index.html
    cold-read page.html --words
    cold-read page.html --json | jq -r '.findings[] | select(.verdict == "strike") | .text'
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import tyro

import render_lint
from cold_stamp import marked

if TYPE_CHECKING:
    from playwright.sync_api import Playwright

HERE = Path(__file__).resolve().parent
MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
MODEL, EFFORT = "claude-opus-5-6", "medium"
TIMEOUT_S = 240
SHOT, SHOTS = 1400, 8  # a picture's height in pixels, and how many of them the reader gets
LISTED = 500  # entries the reader gets

# Every word on the page a reader sees, in document order, gathered by the nearest box it is laid out in, so a sentence
# with a link in it is one entry; and every field and tick, which may carry none.
WORDS = r"""
() => {
  const KINDS = [
    ['button, summary, [role=button], [role=tab], [role=switch]', 'button'], ['h1, h2, h3, h4, h5, h6, [role=heading]', 'heading'],
    ['label', 'label'], ['th', 'table head'], ['td', 'cell'], ['figcaption, caption', 'caption'], ['pre, code', 'code'], ['nav', 'nav'], ['a', 'link'], ['li', 'list item'],
  ]
  const shown = (el) => {
    const b = el.getBoundingClientRect()
    if (!el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && getComputedStyle(el).display !== 'contents') return false
    return b.right + scrollX > 0 && b.bottom + scrollY > 0
  }
  const clean = (s) => s.trim().replace(/\s+/g, ' ')
  const kindOf = (el) => (KINDS.find(([css]) => el.closest(css)) || [, 'text'])[1]
  const holder = (el) => {
    const control = el.closest('button, summary, a, label, [role=button], [role=tab], [role=switch]')
    if (control && getComputedStyle(control).display !== 'inline') return control
    let a = el
    while (a.parentElement && a !== document.body && ['inline', 'contents'].includes(getComputedStyle(a).display)) a = a.parentElement
    return a
  }
  const units = new Map()
  // A box's kind is that of the one element its words sit in, and its own where they sit in several.
  const add = (key, kind, text) => { const u = units.get(key) || { kind, text: '' }; if (u.kind !== kind) u.kind = kindOf(key); u.text += text; units.set(key, u) }
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (n.nodeType === Node.ELEMENT_NODE) {
      if (!n.matches('input:not([type=hidden]), textarea, select, [role=checkbox]') || !shown(n)) continue
      const type = n.getAttribute('role') || n.type
      if (['checkbox', 'radio'].includes(type)) add(n, type, clean([...(n.labels || [])].map((l) => l.textContent).join(' ')) || n.getAttribute('aria-label') || '')
      else if (n.matches('select')) add(n, 'choice', clean(n.selectedOptions[0]?.textContent || ''))
      else if (['button', 'submit', 'reset'].includes(type)) add(n, 'button', n.value)
      else { if (n.placeholder && !n.value) add(n, 'placeholder', clean(n.placeholder)); else add(n, 'field', clean(n.value || '')) }
      continue
    }
    const el = n.parentElement
    if (!n.nodeValue.trim() || ['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEXTAREA', 'OPTION', 'TITLE'].includes(el.tagName.toUpperCase()) || !shown(el)) continue
    const svg = el.closest('svg text')
    if (svg) add(svg, 'figure label', n.nodeValue)
    else add(holder(el), kindOf(el), n.nodeValue)
  }
  return [...units.values()].map((u) => ({ kind: u.kind, text: clean(u.text).slice(0, 400) }))
}
"""

ANSWER = {
    "type": "object", "required": ["findings"], "additionalProperties": False,
    "properties": {"findings": {"type": "array", "items": {
        "type": "object", "required": ["entry", "verdict", "why", "instead"], "additionalProperties": False,
        "properties": {"entry": {"type": "integer"}, "verdict": {"enum": ["strike", "show"]},
                       "why": {"type": "string"}, "instead": {"type": "string"}}}}},
}


@dataclass
class Args:
    page: Annotated[Path, tyro.conf.Positional]
    """The HTML file to read."""
    words: bool = False
    """List the page's words and have nobody read them."""
    json: bool = False
    """Print one JSON object."""


class Unread(Exception):
    """Why the page was not read."""


def chromium(page: Path, shots: Path) -> list[dict]:  # pragma: no cover: drives Chromium, which test_cold_read.py's full-path checks run
    """Every word on the page at rest, in its order, and a picture of each screenful in `shots`."""
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as pw:
            return rendered(pw, page, shots)
    except Error as e:
        raise Unread(f"the browser failed: {str(e).splitlines()[0][:200]}") from None


def rendered(pw: Playwright, page: Path, shots: Path) -> list[dict]:  # pragma: no cover: as chromium
    from playwright.sync_api import TimeoutError

    look = render_lint.Args(files=[page])
    browser = pw.chromium.launch(executable_path=render_lint.browser_path(),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    tab = browser.new_page(viewport={"width": look.width, "height": 900})
    tab.clock.install()
    [(width, restless)] = render_lint.at_widths(tab, page, look, TimeoutError)
    if restless:
        raise Unread(f"the page was {restless}")
    tall = tab.viewport_size["height"]
    for n, top in enumerate(range(0, tall, SHOT)[:SHOTS]):
        tab.screenshot(path=str(shots / f"{n + 1}.png"), full_page=True,
                       clip={"x": 0, "y": top, "width": width, "height": min(SHOT, tall - top)})
    words = tab.evaluate(WORDS)
    browser.close()
    return words


def reader(prompt: str, shots: Path, run: Callable = subprocess.run) -> list[dict]:
    """What the model answers to `prompt`, the pictures in `shots` open to it."""
    done = run(
        [str(MODEL_RUNS), "run", "--site", "cold-read", "--model", MODEL, "--effort", EFFORT, "--timeout", str(TIMEOUT_S),
         "--system-prompt", instructions(), "--inherit", "nothing", "--reads", str(shots), "--no-subagents", "--short-cache",
         "--schema", json.dumps(ANSWER), "--json"],
        input=prompt, capture_output=True, text=True, cwd=shots)
    try:
        return json.loads(done.stdout)["structured_output"]["findings"]
    except (ValueError, KeyError, TypeError):
        said = (done.stderr.strip() or done.stdout.strip() or f"exit {done.returncode}").splitlines()[-1]
        raise Unread(f"the reader gave no answer: {said[:200]}") from None


def instructions() -> str:
    """The reader's own, then the strike test as SKILL.md has it."""
    test = re.search(r"^## The strike test\n.*?(?=^## )", (HERE / "SKILL.md").read_text(), re.M | re.S)
    return f"{(HERE / 'COLD-READER.md').read_text()}\n{test[0]}"


def main(args: Args, browse: Callable[[Path, Path], list[dict]] = chromium,
         read: Callable[[str, Path], list[dict]] = reader) -> int:
    html = args.page.read_text()
    words: list[dict] = []
    findings: list[dict] = []
    unread = ""
    with tempfile.TemporaryDirectory(prefix="cold-read-") as scratch:
        shots = Path(scratch)
        try:
            words = counted(browse(args.page, shots))
            if not args.words:
                findings = named(read(asked(words, shots), shots), words[:LISTED])
        except Unread as e:
            unread = str(e)
    if args.page.read_text() != html:
        unread = "the page changed while it was read"
    elif not args.words:
        args.page.write_text(marked(html, f"unread: {unread}" if unread else "read"))
    if args.json:
        print(json.dumps({"page": str(args.page), "unread": unread, "words": words, "findings": findings}, indent=1))
    else:
        for w in words if args.words else []:
            print(f"{w['kind']:12} {w['text']!r}{times(w)}")
        for f in findings:
            print(f"{f['verdict']:6} {f['kind']} {f['text']!r}: {f['why']}{' Instead: ' + f['instead'] if f['instead'] else ''}")
        print(f"unread: {unread}" if unread else f"{len(words)} entries" if args.words else
              ", ".join(filter(None, [f"{len(words)} entries", unlisted(words), tally(findings)])), file=sys.stderr)
    return 2 if unread else 1 if findings else 0


def named(found: list[dict], listed: list[dict]) -> list[dict]:
    """Each finding with the entry it names by number; one naming none is dropped."""
    return [{"verdict": f["verdict"], "kind": listed[f["entry"] - 1]["kind"], "text": listed[f["entry"] - 1]["text"],
             "why": f["why"], "instead": f["instead"]} for f in found if 1 <= f["entry"] <= len(listed)]


def tally(findings: list[dict]) -> str:
    strikes = sum(f["verdict"] == "strike" for f in findings)
    return f"{strikes} to strike, {len(findings) - strikes} to show"


def unlisted(words: list[dict]) -> str:
    """Said of the entries past those a reader gets; empty where there are none."""
    return f"{len(words) - LISTED} more entries further down are not listed" if len(words) > LISTED else ""


def counted(words: list[dict]) -> list[dict]:
    """Each entry once, where it first stands, with how often it does."""
    seen: dict[tuple, dict] = {}
    for w in words:
        seen.setdefault(key(w), {**w, "times": 0})["times"] += 1
    return list(seen.values())


def key(entry: dict) -> tuple[str, str]:
    return entry["kind"], entry["text"]


def times(word: dict) -> str:
    return f" ×{word['times']}" if word["times"] > 1 else ""


def asked(words: list[dict], shots: Path) -> str:
    """The reader's prompt: where the pictures are, and the words, numbered."""
    pictures = sorted(shots.glob("*.png"), key=lambda p: int(p.stem))
    lines = [f"{n}. [{w['kind']}] {w['text'] or '(no words)'}{times(w)}" for n, w in enumerate(words[:LISTED], 1)]
    return "\n".join(["The page, top to bottom:", *map(str, pictures), "", "Its words:", *lines, unlisted(words)])


def cli() -> None:
    try:
        args = tyro.cli(Args, description=__doc__)
    except SystemExit as stop:  # argparse answers a usage error with 2, which an unread page holds here
        raise SystemExit(3 if stop.code else 0) from None
    try:
        code = main(args)
    except Exception:
        traceback.print_exc()
        code = 3
    sys.exit(code)


if __name__ == "__main__": cli()
