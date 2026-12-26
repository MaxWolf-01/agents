#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "playwright"]
# ///
"""Have a page read by a model that did not make it, which names the words the page could do without and the controls
that do not show what they do.

Renders PAGE at rest at 1400px, lists every word a reader sees there with the kind of element it sits in, and hands
both, the render and the list, to the reader. Its test is the strike test of the skill this script belongs to
(SKILL.md).

It then clicks the page's controls, each on a fresh copy of the page that reaches no network, and lists the words each
click brings up: two controls of each alike group, ten screens at most, one click deep, and forty entries of each. What
a hover, a typed word or a second click brings up is not read.

A page still loading after 8 s is read as it stands without what it loads from the network. A reader that gives no
answer is asked once more, with the words alone.

Each run reads the page anew. It leaves one `<meta name="cold-read">` line in PAGE, which holds for the page's content
as it stands: `read`, or `unread: <why>` where the page did not render or the reader gave no answer. Any later change to
the page voids it. A page that changed while it was read is left as it is.

A finding is `strike`, a word whose loss costs the reader nothing, or `show`, a control or a label that leaves a
stranger unable to say what it does.

JSON schema (--json):

    {"page": str, "unread": str,
     "screens": [{"after": str, "words": [{"kind": str, "text": str, "times": int}], "more": int}],
     "findings": [{"verdict": "strike"|"show", "after": str, "kind": str, "text": str, "why": str, "instead": str}]}

`after` is the control whose click brings the words up, empty for the page as it opens; `more` counts its entries that
nobody read. `instead` of a `strike` is what stays of the entry, empty where all of it goes.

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
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import tyro

import render_lint
from cold_stamp import marked

if TYPE_CHECKING:
    from playwright.sync_api import Page, Playwright

HERE = Path(__file__).resolve().parent
MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
MODEL, EFFORT = "claude-opus-5-6", "medium"
TIMEOUT_S = 240
LOADING_S = 8  # how long the page may load before the network is cut
SHOT, SHOTS = 1400, 8  # a picture's height in pixels, and how many of them the reader gets
SCALE = 0.6  # of a picture: the reader has the words beside it, and a slow line has to carry every picture
LISTED = 500  # entries the reader gets
ALIKE, OPENED = 2, 10  # controls of one kind that are clicked, and the screens clicks bring up that the reader gets
EACH = 40  # entries of one such screen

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
  return [...units.values()].map((u) => ({ ...u, text: clean(u.text).slice(0, 400) }))
}
"""

# The controls a click may open something with, as places in the page's own list of them, the first of each alike group
# before the second of any, so a cut falls on the repeats.
CONTROLS = "summary, button, [role=button], [role=tab], [aria-expanded=false]"
IN_TURN = r"""
([css, alike]) => {
  const like = (el) => el ? `${el.tagName}.${el.className?.baseVal ?? el.className}` : ''
  const met = new Map(), found = []
  document.querySelectorAll(css).forEach((el, at) => {
    if (el.disabled || !el.checkVisibility({ visibilityProperty: true, opacityProperty: true })) return
    const group = `${like(el.parentElement)} ${like(el)}`, nth = met.get(group) || 0
    met.set(group, nth + 1)
    if (nth < alike) found.push({ at, nth, text: (el.innerText.trim() || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').slice(0, 80) })
  })
  return found.sort((a, b) => a.nth - b.nth || a.at - b.at)
}
"""

TEXT = {"type": "string"}
ANSWER = {
    "type": "object", "required": ["entries"], "additionalProperties": False,
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "required": ["entry", "least", "does", "verdict", "why", "instead"], "additionalProperties": False,
        "properties": {"entry": {"type": "integer"}, "least": TEXT, "does": TEXT,
                       "verdict": {"enum": ["pass", "strike", "show"]}, "why": TEXT, "instead": TEXT}}}},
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
    """The page's words at rest, in their order, then those each click brings up; and a picture of each screenful of the
    page at rest in `shots`."""
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as pw:
            return rendered(pw, page, shots)
    except Error as e:
        raise Unread(f"the browser failed: {str(e).splitlines()[0][:200]}") from None


def rendered(pw: Playwright, page: Path, shots: Path) -> list[dict]:  # pragma: no cover: as chromium
    from playwright.sync_api import Error, TimeoutError

    look = render_lint.Args(files=[page])
    browser = pw.chromium.launch(executable_path=render_lint.browser_path(),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    context = browser.new_context(viewport={"width": look.width, "height": 900}, device_scale_factor=SCALE)
    context.add_init_script("try { localStorage.clear() } catch {}")

    def fresh() -> Page:
        for patience in (LOADING_S, look.patience):
            tab = context.new_page()
            tab.clock.install()
            [(_, restless)] = render_lint.at_widths(tab, page, replace(look, patience=patience), TimeoutError)
            if not restless:
                return tab
            tab.close()
            if "loading" in restless and patience == LOADING_S:
                print(f"{restless}: read without what it loads from the network", file=sys.stderr)
                context.set_offline(True)
        raise Unread(f"the page was {restless}")

    tab = fresh()
    tall = tab.viewport_size["height"]
    for n, top in enumerate(range(0, tall, SHOT)[:SHOTS]):
        tab.screenshot(path=str(shots / f"{n + 1}.jpg"), type="jpeg", quality=60, full_page=True,
                       clip={"x": 0, "y": top, "width": look.width, "height": min(SHOT, tall - top)})
    screens = [{"after": "", "words": tab.evaluate(WORDS)}]
    seen = {key(w) for w in screens[0]["words"]}
    # Without the network the page may stand otherwise than it did, so its controls are counted anew, and what a click
    # brings up is held against the page it was made on.
    context.set_offline(True)
    try:
        controls = fresh().evaluate(IN_TURN, [CONTROLS, ALIKE])
    except Unread:
        controls = []
    for control in controls:
        if len(screens) > OPENED:
            break
        tab = fresh()
        before, here = {key(w) for w in tab.evaluate(WORDS)}, tab.url.partition("#")[0]
        try:
            tab.locator(CONTROLS).nth(control["at"]).click(timeout=1000)
            render_lint.at_rest(tab, set(), look, look.patience, time.monotonic)
            stayed = tab.url.partition("#")[0] == here
            new = [w for w in tab.evaluate(WORDS) if stayed and key(w) not in seen | before]
        except Error:  # something else covers it
            new = []
        tab.close()
        if new:
            seen |= {key(w) for w in new}
            screens.append({"after": control["text"], "words": new})
    browser.close()
    return screens


def reader(prompt: str, shots: Path, page: Path, run: Callable = subprocess.run) -> list[dict]:
    """What the model answers to `prompt` on `page`, the pictures in `shots` open to it."""
    done = run(
        [str(MODEL_RUNS), "run", "--site", "cold-read", "--about", str(page.resolve()), "--model", MODEL, "--effort", EFFORT, "--timeout", str(TIMEOUT_S),
         "--system-prompt", instructions(), "--inherit", "nothing", "--reads", str(shots), "--no-subagents", "--short-cache",
         "--schema", json.dumps(ANSWER), "--json"],
        input=prompt, capture_output=True, text=True, cwd=shots)
    try:
        return json.loads(done.stdout)["structured_output"]["entries"]
    except (ValueError, KeyError, TypeError):
        said = (done.stderr.strip() or done.stdout.strip() or f"exit {done.returncode}").splitlines()[-1]
        raise Unread(f"the reader gave no answer: {said[:200]}") from None


def instructions() -> str:
    """The reader's own, then the strike test as SKILL.md has it."""
    test = re.search(r"^## The strike test\n.*?(?=^## )", (HERE / "SKILL.md").read_text(), re.M | re.S)
    return f"{(HERE / 'COLD-READER.md').read_text()}\n{test[0]}"


def main(args: Args, browse: Callable[[Path, Path], list[dict]] = chromium,
         read: Callable[[str, Path], list[dict]] | None = None) -> int:
    read = read or partial(reader, page=args.page)
    html = args.page.read_text()
    screens: list[dict] = []
    findings: list[dict] = []
    unread = ""
    with tempfile.TemporaryDirectory(prefix="cold-read-") as scratch:
        shots = Path(scratch)
        try:
            screens = [listed(s["after"], s["words"], EACH if at else LISTED) for at, s in enumerate(browse(args.page, shots))]
            if not args.words:
                findings = named(answered(screens, shots, read), screens)
        except Unread as e:
            unread = str(e)
    if args.page.read_text() != html:
        unread = "the page changed while it was read"
    elif not args.words:
        args.page.write_text(marked(html, f"unread: {unread}" if unread else "read"))
    if args.json:
        print(json.dumps({"page": str(args.page), "unread": unread, "screens": screens, "findings": findings}, indent=1))
    else:
        for s in screens if args.words else []:
            if s["after"]:
                print(f"\n{opened(s)}")
            for w in s["words"]:
                print(f"{w['kind']:12} {w['text']!r}{times(w)}")
        for f in findings:
            print(f"{f['verdict']:6} {f['kind']} {f['text']!r}{' after ' + repr(f['after']) if f['after'] else ''}: {f['why']}"
                  f"{' Instead: ' + f['instead'] if f['instead'] else ''}")
        print(f"unread: {unread}" if unread else ", ".join(filter(None, [size(screens), "" if args.words else tally(findings)])), file=sys.stderr)
    return 2 if unread else 1 if findings else 0


def answered(screens: list[dict], shots: Path, read: Callable[[str, Path], list[dict]]) -> list[dict]:
    """What the reader says of the page: with its pictures, or, where that brings no answer, of the words alone, which a slow line carries."""
    pictures = sorted(shots.glob("*.jpg"), key=lambda p: int(p.stem))
    try:
        return read(asked(screens, pictures), shots)
    except Unread:
        for picture in pictures:
            picture.unlink()
        return read(asked(screens, []), shots)


def named(answers: list[dict], screens: list[dict]) -> list[dict]:
    """Each answer that is a finding, with the entry it names by number; one naming none is dropped."""
    entries = [(s["after"], w) for s in screens for w in s["words"]]
    return [{"verdict": a["verdict"], "after": entries[a["entry"] - 1][0], "kind": entries[a["entry"] - 1][1]["kind"], "text": entries[a["entry"] - 1][1]["text"],
             "why": a["why"], "instead": a["least"] if a["verdict"] == "strike" else a["instead"]}
            for a in answers if a["verdict"] != "pass" and 1 <= a["entry"] <= len(entries)]


def listed(after: str, words: list[dict], most: int) -> dict:
    """A screen with each of its entries once, where it first stands, the first `most` of them."""
    seen: dict[tuple, dict] = {}
    for w in words:
        seen.setdefault(key(w), {**w, "times": 0})["times"] += 1
    return {"after": after, "words": list(seen.values())[:most], "more": max(0, len(seen) - most)}


def tally(findings: list[dict]) -> str:
    strikes = sum(f["verdict"] == "strike" for f in findings)
    return f"{strikes} to strike, {len(findings) - strikes} to show"


def size(screens: list[dict]) -> str:
    """How much was read, and how much was not."""
    more = sum(s["more"] for s in screens)
    clicks = f", {len(screens) - 1} of its screens behind a click" if len(screens) > 1 else ""
    return f"{sum(len(s['words']) for s in screens)} entries{clicks}{f', {more} more not listed' if more else ''}"


def opened(screen: dict) -> str:
    return f"A click on {screen['after']!r} brings up:"


def key(entry: dict) -> tuple[str, str]:
    return entry["kind"], entry["text"]


def times(word: dict) -> str:
    return f" ×{word['times']}" if word["times"] > 1 else ""


def asked(screens: list[dict], pictures: list[Path]) -> str:
    """The reader's prompt: the pictures, and each screen's words, numbered through."""
    lines, n = ["The page as it opens, top to bottom:", *map(str, pictures), ""], 0
    for s in screens:
        lines += ["", opened(s)] if s["after"] else []
        for w in s["words"]:
            n += 1
            lines.append(f"{n}. [{w['kind']}] {w['text'] or '(no words)'}{times(w)}")
        lines += [f"{s['more']} more entries are not listed"] if s["more"] else []
    return "\n".join(lines)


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
