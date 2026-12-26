#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "playwright"]
# ///
"""Have a page read by a model that did not make it, which names what the person it is for would stop at.

PAGE is an HTML file, or the address of an app that is running. It is rendered at rest at 1400px and every word a reader
sees there listed with the kind of element it sits in; the reader gets both, the render and the list.

It then clicks the page's controls, each on a fresh copy of the page, and lists the words each click brings up: two
controls of each alike group, ten screens at most, one click deep, and forty entries of each. What a hover, a typed word
or a second click brings up is not read. A click on a file's page reaches no network. A click in an app reads from its
server and changes nothing there: every request but a GET is refused, and nothing is sent on a socket.

A page still loading after 8 s is read as it stands without what it loads from elsewhere, and one that never comes to
rest as it stands then. A reader that gives no answer is asked once more, with the words alone.

Each run reads the page anew. It leaves one `<meta name="cold-read">` line in a file, which holds for the page's content
as it stands: `read`, or `unread: <why>` where the page did not render or the reader gave no answer. Any later change to
the page voids it. A page that changed while it was read is left as it is. An address gets no mark.

A finding is one thing in one place, under one of these kinds:

    unclear    words nobody but the maker understands
    mark       a colour, a symbol or a figure that nothing explains
    control    a control that does not say what it does, or whether it is on
    strike     words or parts whose loss costs the reader nothing
    too much   more than a reader takes in
    tell       prose or numbers where the thing could be shown
    place      a thing apart from what it is about, or what matters most standing low
    uneven     cut off, overlapping, out of line, too tight or too loose
    rough      unstyled, clashing, unlike its neighbours
    missing    what the reader came for and does not find

`stop` marks those a reader could not get past, which come first.

JSON schema (--json):

    {"page": str, "unread": str,
     "screens": [{"after": str, "words": [{"kind": str, "text": str, "times": int}], "more": int}],
     "findings": [{"kind": str, "stop": bool, "after": str, "element": str, "text": str, "where": str, "why": str, "instead": str}]}

`after` is the control whose click brings the words up, empty for the page as it opens; `more` counts its entries that
nobody read. `text` is the entry a finding is about and `element` its kind, both empty for a finding on none; `instead`
of a `strike` is what stays, empty where all of it goes.

With --words, `findings` is empty and PAGE is left as it is.

Exit codes: 0 nothing found, 1 findings, 2 unread, 3 the run itself failed, a usage error among them.

Examples:

    cold-read agent/show/upload-retries/index.html
    cold-read 'http://127.0.0.1:5199/?view=list'
    cold-read page.html --words
    cold-read page.html --json | jq -r '.findings[] | select(.stop) | .why'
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
from urllib.parse import urlsplit

import tyro

import render_lint
from cold_stamp import marked

if TYPE_CHECKING:
    from playwright.sync_api import Page, Playwright, Route, WebSocketRoute

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "model-runs"), str(HERE.parent / "session-page")]

import trial  # noqa: E402
from session_dir import page_name  # noqa: E402

MODEL_RUNS = HERE.parent / "model-runs" / "model-runs"
MODEL, EFFORT = "claude-opus-5-6", "medium"
TIMEOUT_S = 240
LOADING_S = 8  # how long the page may load before the network is cut
TALLEST = 30000  # pixels of a page that never comes to rest, which may grow for as long as it is asked
SHOT, SHOTS = 1400, 8  # a picture's height in pixels, and how many of them the reader gets
SCALE = 0.6  # of a picture: the reader has the words beside it, and a slow line has to carry every picture
LISTED = 500  # entries the reader gets
ALIKE, OPENED = 2, 10  # controls of one kind that are clicked, and the screens clicks bring up that the reader gets
EACH = 40  # entries of one such screen
STOPS, SAYS, NAMED = 3, 2, 10  # the weight of a finding nobody gets past, the least weight that is named, and how many are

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
  const walk = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT)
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
    if (nth < alike) found.push({ at, nth, text: ((el.innerText ?? el.textContent).trim() || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').slice(0, 80) })
  })
  return found.sort((a, b) => a.nth - b.nth || a.at - b.at)
}
"""

TEXT = {"type": "string"}
JUDGED = {  # what the strike test's reader answers
    "type": "object", "required": ["entries"], "additionalProperties": False,
    "properties": {"entries": {"type": "array", "items": {
        "type": "object", "required": ["entry", "least", "does", "verdict", "why", "instead"], "additionalProperties": False,
        "properties": {"entry": {"type": "integer"}, "least": TEXT, "does": TEXT,
                       "verdict": {"enum": ["pass", "strike", "show"]}, "why": TEXT, "instead": TEXT}}}},
}
KINDS = ("unclear", "mark", "control", "strike", "too much", "tell", "place", "uneven", "rough", "missing")
FOUND = {  # what the ten questions' reader answers
    "type": "object", "required": ["came_for", "findings"], "additionalProperties": False,
    "properties": {"came_for": TEXT, "findings": {"type": "array", "items": {
        "type": "object", "required": ["kind", "entry", "where", "why", "instead", "weight"], "additionalProperties": False,
        "properties": {"kind": {"enum": list(KINDS)}, "entry": {"type": "integer"}, "where": TEXT, "why": TEXT, "instead": TEXT, "weight": {"enum": [1, 2, 3]}}}}},
}


@dataclass
class Args:
    page: Annotated[str, tyro.conf.Positional]
    """The HTML file to read, or the address of an app that is running."""
    words: bool = False
    """List the page's words and have nobody read them."""
    json: bool = False
    """Print one JSON object."""


class Unread(Exception):
    """Why the page was not read."""


def chromium(page: str, shots: Path) -> list[dict]:  # pragma: no cover: drives Chromium, which test_cold_read.py's full-path checks run
    """The page's words at rest, in their order, then those each click brings up; and a picture of each screenful of the
    page at rest in `shots`."""
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as pw:
            return rendered(pw, page, shots)
    except Error as e:
        raise Unread(f"the browser failed: {str(e).splitlines()[0][:200]}") from None


def rendered(pw: Playwright, page: str, shots: Path) -> list[dict]:  # pragma: no cover: as chromium
    from playwright.sync_api import Error, TimeoutError

    look = render_lint.Args(files=[])
    app = is_app(page)
    slow = clicked = False

    def asked(route: Route) -> None:
        """An app draws itself from its server, so a click may still read there and change nothing."""
        ask = route.request
        route.abort() if (slow and urlsplit(ask.url)[:2] != urlsplit(page)[:2]) or (clicked and ask.method != "GET") else route.continue_()

    def connected(socket: WebSocketRoute) -> None:
        server = socket.connect_to_server()
        socket.on_message(lambda said: None if clicked else server.send(said))

    browser = pw.chromium.launch(executable_path=render_lint.browser_path(),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    context = browser.new_context(viewport={"width": look.width, "height": 900}, device_scale_factor=SCALE)
    context.add_init_script("try { localStorage.clear() } catch {}")
    if app:
        context.route("**/*", asked)
        context.route_web_socket("**/*", connected)

    def fresh() -> Page:
        nonlocal slow, clicked
        clicked = False
        for patience in (LOADING_S, look.patience):
            tab = context.new_page()
            tab.clock.install()
            [(_, restless)] = render_lint.at_widths(tab, page, replace(look, patience=patience), TimeoutError)
            if "moving" in restless:
                tab.set_viewport_size({"width": look.width, "height": min(TALLEST, tab.evaluate("document.documentElement.scrollHeight"))})
            if "loading" not in restless:
                return tab
            tab.close()
            if patience == LOADING_S:
                print(f"{restless}: read without what it loads from {'elsewhere' if app else 'the network'}", file=sys.stderr)
                slow = True
                context.set_offline(not app)
        raise Unread(f"the page was {restless}")

    tab = fresh()
    tall = tab.viewport_size["height"]
    for n, top in enumerate(range(0, tall, SHOT)[:SHOTS]):
        tab.screenshot(path=str(shots / f"{n + 1}.jpg"), type="jpeg", quality=60, full_page=True,
                       clip={"x": 0, "y": top, "width": look.width, "height": min(SHOT, tall - top)})
    screens = [{"after": "", "words": tab.evaluate(WORDS)}]
    seen = {key(w) for w in screens[0]["words"]}
    tab.close()
    # Without the network the page may stand otherwise than it did, so its controls are counted anew, and what a click
    # brings up is held against the page it was made on.
    context.set_offline(not app)
    try:
        tab = fresh()
        controls = tab.evaluate(IN_TURN, [CONTROLS, ALIKE])
        tab.close()
    except Unread:
        controls = []
    for control in controls:
        if len(screens) > OPENED:
            break
        tab = fresh()
        before, here = {key(w) for w in tab.evaluate(WORDS)}, tab.url.partition("#")[0]
        clicked, loading = True, render_lint.loading_on(tab)
        try:
            tab.locator(CONTROLS).nth(control["at"]).click(timeout=1000)
            render_lint.at_rest(tab, loading, look, look.patience, time.monotonic)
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


def reader(prompt: str, shots: Path, because: str, page: str, run: Callable = subprocess.run) -> list[dict]:
    """What the page's reader answers to `prompt`, the pictures in `shots` open to it, as findings that name their entry by number;
    `because`, why it is asked, as `model-runs run --because` takes it."""
    side = side_of(page)
    how = READERS[side or TEN_QUESTIONS]
    done = run(
        [str(MODEL_RUNS), "run", "--site", "cold-read", "--kind", "check", "--because", because, "--about", page if is_app(page) else str(Path(page).resolve()),
         *(["--tried", f"{TRIAL}={side}"] if side else []), "--model", MODEL, "--effort", EFFORT, "--timeout", str(TIMEOUT_S),
         "--system-prompt", instructions(how), "--inherit", "nothing", "--reads", str(shots), "--no-subagents", "--short-cache",
         "--schema", json.dumps(how.answers), "--json"],
        input=prompt, capture_output=True, text=True, cwd=shots)
    try:
        return how.findings(json.loads(done.stdout)["structured_output"])
    except (ValueError, KeyError, TypeError):
        said = (done.stderr.strip() or done.stdout.strip() or f"exit {done.returncode}").splitlines()[-1]
        raise Unread(f"the reader gave no answer: {said[:200]}") from None


def instructions(how: Reader) -> str:
    """The reader's own, then the strike test as SKILL.md has it."""
    test = re.search(r"^## The strike test\n.*?(?=^## )", (HERE / "SKILL.md").read_text(), re.M | re.S)
    return f"{(HERE / how.told).read_text()}\n{test[0]}"


def main(args: Args, browse: Callable[[str, Path], list[dict]] = chromium,
         read: Callable[[str, Path, str], list[dict]] | None = None) -> int:
    read = read or partial(reader, page=args.page)
    file = None if is_app(args.page) else Path(args.page)
    html = file.read_text() if file else ""
    screens: list[dict] = []
    findings: list[dict] = []
    unread = ""
    with tempfile.TemporaryDirectory(prefix="cold-read-") as scratch:
        shots = Path(scratch)
        try:
            screens = [listed(s["after"], s["words"], EACH if at else LISTED) for at, s in enumerate(browse(args.page, shots))]
            if not args.words:
                findings = placed(answered(screens, shots, read), screens)
        except Unread as e:
            unread = str(e)
    if file and file.read_text() != html:
        unread = "the page changed while it was read"
    elif file and not args.words:
        file.write_text(marked(html, f"unread: {unread}" if unread else "read"))
    if args.json:
        print(json.dumps({"page": args.page, "unread": unread, "screens": screens, "findings": findings}, indent=1))
    else:
        for s in screens if args.words else []:
            if s["after"]:
                print(f"\n{opened(s)}")
            for w in s["words"]:
                print(f"{w['kind']:12} {w['text']!r}{times(w)}")
        for n, f in enumerate(findings, start=1):
            print(f"{n}. {'STOP ' if f['stop'] else ''}{f['kind']}, {f['where']}{' (after a click on ' + repr(f['after']) + ')' if f['after'] else ''}: {f['why']}"
                  f"{' Instead: ' + f['instead'] if f['instead'] else ''}")
        print(f"unread: {unread}" if unread else ", ".join(filter(None, [size(screens), "" if args.words else tally(findings)])), file=sys.stderr)
    return 2 if unread else 1 if findings else 0


def is_app(page: str) -> bool:
    return page.startswith(("http://", "https://"))


def answered(screens: list[dict], shots: Path, read: Callable[[str, Path, str], list[dict]]) -> list[dict]:
    """What the reader says of the page: with its pictures, or, where that brings no answer, of the words alone, which a slow line carries."""
    pictures = sorted(shots.glob("*.jpg"), key=lambda p: int(p.stem))
    try:
        return read(asked(screens, pictures), shots, "first")
    except Unread:
        for picture in pictures:
            picture.unlink()
        return read(asked(screens, []), shots, "cut-off")


def struck(answer: dict) -> list[dict]:
    """What the strike test did not let pass. Its `show` is a control that does not say what it does."""
    return [{"kind": "strike" if a["verdict"] == "strike" else "control", "stop": False, "entry": a["entry"], "where": "", "why": a["why"],
             "instead": a["least"] if a["verdict"] == "strike" else a["instead"]} for a in answer["entries"] if a["verdict"] != "pass"]


def weightiest(answer: dict) -> list[dict]:
    said = sorted((f for f in answer["findings"] if f["weight"] >= SAYS), key=lambda f: -f["weight"])
    return [{"kind": f["kind"], "stop": f["weight"] == STOPS, "entry": f["entry"], "where": f["where"], "why": f["why"], "instead": f["instead"]} for f in said[:NAMED]]


@dataclass(frozen=True)
class Reader:
    """One side of the trial: what its reader is told and answers, and what of that is a finding."""

    told: str
    answers: dict
    findings: Callable[[dict], list[dict]]


# Which of the two reads a page is a trial on the user (model-runs/trial.py), and `shown --by page-reader` is what reads
# it. A page nothing records what became of is on no side, an app among them, and is read by the ten questions.
TRIAL, STRIKE_TEST, TEN_QUESTIONS = "page-reader", "strike-test", "ten-questions"
READERS = {STRIKE_TEST: Reader("COLD-READER.md", JUDGED, struck), TEN_QUESTIONS: Reader("COLD-READER-TEN-QUESTIONS.md", FOUND, weightiest)}


def side_of(page: str) -> str:
    """The side the coin puts a page on, the same for each of its rounds and in every worktree."""
    name = "" if is_app(page) else page_name(Path(page).resolve())
    return name and (TEN_QUESTIONS if trial.heads(f"{TRIAL} {name}") else STRIKE_TEST)


def placed(findings: list[dict], screens: list[dict]) -> list[dict]:
    """Each finding with the entry it names by number; one that names none keeps its place alone, and goes where it gave none."""
    entries = [(s["after"], w) for s in screens for w in s["words"]]
    nowhere = ("", {"kind": "", "text": ""})

    def named(found: dict) -> dict:
        after, entry = entries[found["entry"] - 1] if 1 <= found["entry"] <= len(entries) else nowhere
        return {"kind": found["kind"], "stop": found["stop"], "after": after, "element": entry["kind"], "text": entry["text"],
                "where": found["where"] or f"{entry['kind']} {entry['text']!r}", "why": found["why"], "instead": found["instead"]}

    return [named(f) for f in findings if f["where"] or 1 <= f["entry"] <= len(entries)]


def listed(after: str, words: list[dict], most: int) -> dict:
    """A screen with each of its entries once, where it first stands, the first `most` of them."""
    seen: dict[tuple, dict] = {}
    for w in words:
        seen.setdefault(key(w), {**w, "times": 0})["times"] += 1
    return {"after": after, "words": list(seen.values())[:most], "more": max(0, len(seen) - most)}


def tally(findings: list[dict]) -> str:
    stops = sum(f["stop"] for f in findings)
    return f"{len(findings)} findings, {stops} of them a stop"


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
