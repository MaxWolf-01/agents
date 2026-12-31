# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "tyro", "pyyaml", "markdown-it-py[linkify]"]
# ///
"""The session page running in a browser. Run: uv run test_page_in_a_browser.py

The seam is the rendered page: the worked example (conftest.py) rendered by `render_session`, its
artefacts written where its links point, and the page driven in headless Chromium. Two oracles:
the Brief of agent/tickets/session-page-lists-its-artefacts.md (a collapsed turn shows its
artefacts as chips, j and k move between turns, and 1 to 9 open the focused turn's artefacts, a
ticket file being none; its A6, that a key clicks the link so a click handler the hub installs
catches it too, is checked with a handler of the test's own), and the Properties of
agent/tickets/session-page-keeps-your-place.md, P1 to P8, read off the DOM and the panes' scroll
positions. P1 to P3 hold only across a reload, so that probe reloads a page whose file changed in
between, a turn added. test_session_page.py checks which artefacts each turn lists; this
checks what the reader sees of them and what the keys do. The highlighter the page loads is answered
from a copy kept on this machine (show/page_cache.py), so a run after the first touches no network.
"""

import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import pytest

import browsing
from session_checks import SESSION, Context, appended, hub_tab, with_write
from live_hook import LIVE, PREFIX
from session_page import PAGE, QUESTIONS, chat_path, chat_record, read_session, render_session, write_page

# Every check here starts a browser.
pytestmark = pytest.mark.full_path

SHOW = Path(__file__).resolve().parents[1] / "show"

ARTEFACTS = (
    "agent/show/session-page/round-1/index.html",
    "agent/show/session-page/round-2/index.html",
    "agent/show/session-page/round-3/pages.html",
    "agent/show/session-page/round-3/spec.html",
)
# The widths the hub shows a session page at, the first being a wide window's, where the turns have
# room beside their text once the question rail is folded, the last a phone's, where one view shows at a time.
WIDTHS = (2400, 1920, 1240, 900, 530)

PROBE = r"""
import json, os, re, shutil, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
from page_cache import copy_of, default_root, serve

scenario, page_url, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
BOX = "(el) => { const r = el.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right} }"
# where the reader is: the block at the top of the turns pane and how far into it, as page.js reads it
PLACE = '''(() => {
  const pane = document.getElementById("turns-pane"), top = pane.getBoundingClientRect().top + 6
  const b = [...pane.querySelectorAll("[data-block]")].find((b) => b.getBoundingClientRect().bottom > top + 1)
  return {anchor: b.id, into: pane.getBoundingClientRect().top - b.getBoundingClientRect().top, scrollTop: pane.scrollTop,
          open: [...document.querySelectorAll("details.turn[open]")].map((t) => t.id),
          cur: document.querySelector(".blk.cur")?.id ?? null, tick: document.querySelector("#scroll-bar .tick.cur")?.getAttribute("href").slice(1) ?? null}
})()'''
# the control to the newest turn the reader can see, wherever the width puts it
CONTROL = '''(() => {
  const n = [...document.querySelectorAll("[data-newest]")].find((n) => n.checkVisibility({visibilityProperty: true}))
  if (!n) return null
  const r = n.getBoundingClientRect()
  return {inView: r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth, fresh: n.classList.contains("fresh"),
          text: n.getAttribute("aria-label"), tip: n.dataset.tip}
})()'''

with sync_playwright() as pw:
    # the run it belongs to, as `browsers --help` defines it
    # headless Chromium hides every scrollbar unless told not to, which would pass P7's check whatever the page does;
    # a wheel scrolls at once, as reduced motion makes the page's own scrolls, so a reading after one waits on no animation
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"), ignore_default_args=["--hide-scrollbars"],
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}", "--disable-smooth-scrolling"])

    # on a phone, a tap on a view's name shows it; wider, every view is there and no name is
    def view(page, name):
        if page.is_visible("#views"):
            page.click(f"#views [data-view={name}]")

    # reduced motion makes the page's own scrolls instant, so a reading after a key needs no wait on an animation
    def open_page(width, height, url=page_url):
        context = browser.new_context(viewport={"width": width, "height": height}, reduced_motion="reduce")
        serve(context, default_root())
        page = context.new_page()
        page.add_init_script("window.errors = []; addEventListener('error', (e) => errors.push(e.message))")
        page.goto(url)
        page.evaluate("document.fonts.ready")
        return context, page

    def settle(page):
        # a scroll's event fires, and the page's handlers of it run, by the frame after the next
        page.evaluate("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")

    def wheel(page, dy):
        box = page.eval_on_selector("#turns-pane", BOX)
        page.mouse.move((box["left"] + box["right"]) / 2, (box["top"] + box["bottom"]) / 2)
        page.mouse.wheel(0, dy)
        settle(page)

    # a file given to the note field: pasted, pasted as a phone's clipboard holds it, its items alone, or dropped
    GIVE = '''(field, [how, ...names]) => { const data = new DataTransfer()
      for (const name of names) data.items.add(new File(["bytes"], name))
      const event = how === "drop" ? new DragEvent("drop", {dataTransfer: data, bubbles: true, cancelable: true})
        : new ClipboardEvent("paste", {clipboardData: data, bubbles: true, cancelable: true})
      if (how === "paste-items") Object.defineProperty(event, "clipboardData", {value: {files: [], items: [...data.items].map((x) => ({kind: x.kind, getAsFile: () => x.getAsFile()}))}})
      field.dispatchEvent(event) }'''

    # the address of a page served from this machine; the cache keeps it by its port, which an earlier run may have had
    def fresh(port, tab):
        base = f"http://127.0.0.1:{port}/"
        for name in (tab, Path(page_url).name):
            copy_of(default_root(), base + name).unlink(missing_ok=True)
        return base + tab

    out = {}
    if scenario == "keys":
        context, page = open_page(1280, 800)
        # what a click on the session id leaves on the clipboard
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.click("#session-id")
        # the word that says so, over the id
        page.wait_for_function("document.querySelector('.copied-tip')?.textContent === 'copied'")
        out["copied"] = page.evaluate("navigator.clipboard.readText()")
        # the title scrolls away with the turns: scrolled to the turns' end, it sits above the pane's top edge
        out["title_scrolls"] = page.evaluate('''(() => {
            const pane = document.getElementById("turns-pane"), intro = document.querySelector(".intro")
            const top = intro.getBoundingClientRect().top
            pane.scrollTop = pane.scrollHeight
            const moved = top - intro.getBoundingClientRect().top
            pane.scrollTop = 0
            return pane.contains(intro) && moved > 0 })()''')
        out["chips"] = page.evaluate('''[...document.querySelectorAll("details.turn")].map((t) => [t.id,
            [...t.querySelectorAll(":scope > summary .chip-link")].filter((a) => a.checkVisibility()).map((a) => a.textContent)])''')

        def where():
            return page.evaluate('''[document.querySelector(".blk.cur")?.id ?? null,
                                     document.querySelector("#scroll-bar .tick.cur")?.getAttribute("href").slice(1) ?? null]''')

        def opened(key):
            with context.expect_page() as tab:
                page.keyboard.press(key)
            tab.value.wait_for_load_state()
            url = tab.value.url
            tab.value.close()
            return url

        out["walk"] = []
        for key in ("j", "j", "j", "k", "k"):  # an open turn's fold is a stop between it and the next
            page.keyboard.press(key)
            out["walk"].append([key, *where()])
        # what a click handler of the hub's would see: the artefact each key clicked
        page.evaluate('''window.clicked = []; document.addEventListener("click", (e) => {
            const a = e.target.closest("a[data-artefact]"); if (a) clicked.push(a.dataset.artefact) }, true)''')
        out["opened"] = {"t04 1": opened("1"), "t04 2": opened("2")}
        page.keyboard.press("j")
        page.keyboard.press("j")
        out["opened"]["t03 1"] = opened("1")
        out["clicked"] = page.evaluate("clicked")
        page.keyboard.press("2")
        page.wait_for_function("document.querySelector('#toast').textContent.startsWith('turn ')")
        out["toast"] = page.text_content("#toast")
        out["help"] = page.evaluate('''[...document.querySelectorAll(".page-card dt")].map((dt) =>
            [...dt.querySelectorAll("kbd")].map((k) => k.textContent).join(" "))''')
        page.keyboard.down("Control")
        page.wait_for_selector(".key-layer:popover-open")
        out["held"] = page.evaluate('[...document.querySelectorAll(".key-spot .key-chip")].map((k) => k.textContent)')
        page.keyboard.up("Control")
        out["let_go"] = page.locator(".key-layer:popover-open").count()

    elif scenario == "detail":
        # what is open after each key: the turns, what is folded in one, and the folds of the other two columns
        context, page = open_page(1400, 400)
        out["steps"] = []
        for key in args["keys"]:
            page.click(key[6:]) if key.startswith("click:") else page.keyboard.press(key)
            settle(page)
            out["steps"].append(page.evaluate('''(() => { const open = (s) => [...document.querySelectorAll(s)].filter((d) => d.open).length
              return {turns: [...document.querySelectorAll("details.turn[open]")].map((t) => t.id), inner: open(".turn details"), beside: open(".side details:not(.ask, .none)"),
                      card: document.querySelector("#card-dialog:not([hidden]) .card:not([hidden])")?.id ?? null, at: document.querySelector(".blk.cur")?.id ?? null} })()'''))
        out["count"] = page.evaluate("[document.querySelectorAll('details.turn').length, document.querySelectorAll('.turn details').length, [...document.querySelectorAll('.side details:not(.ask, details details)')].filter((d) => d.checkVisibility()).length]")

    elif scenario == "more":
        _, page = open_page(1280, 800)
        MORE = "document.querySelector('#t04 details.more').open"
        out["at first"] = page.evaluate(MORE)
        page.keyboard.press("j")
        page.keyboard.press("o")
        out["o"] = page.evaluate(MORE)
        page.reload()
        out["reloaded"] = page.evaluate(MORE)
        page.keyboard.press("O")
        out["O"] = page.evaluate(MORE)

    elif scenario == "copy-code":
        context, page = open_page(1280, 800)
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        pre, button = "#t04 .code pre", "#t04 .copy-code"
        opacity = lambda: page.eval_on_selector(button, "(b) => getComputedStyle(b).opacity")
        out["hidden"] = opacity()
        page.hover(pre)
        out["over_code"] = opacity()
        before = page.eval_on_selector(button, BOX)
        page.eval_on_selector(pre, "(p) => { p.scrollLeft = 200 }")
        out["scrolled"] = page.eval_on_selector(pre, "(p) => p.scrollLeft")
        # the pointer into the block's top right corner, onto where the button sits
        box = page.eval_on_selector(pre, BOX)
        page.mouse.move(box["right"] - 14, box["top"] + 14)
        out["in_corner"] = opacity()
        out["moved"] = page.eval_on_selector(button, BOX) != before
        out["corner"] = page.evaluate(f'''(() => {{ const b = document.querySelector("{button}").getBoundingClientRect(),
            p = document.querySelector("{pre}").getBoundingClientRect(); return [p.right - b.right, b.top - p.top] }})()''')
        page.click(button)
        page.wait_for_function("document.querySelector('.copied-tip')?.textContent === 'copied'")
        out["copied"] = page.evaluate("navigator.clipboard.readText()")

    elif scenario == "copy-turn":
        context, page = open_page(1280, 800)
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        clipboard = lambda: page.evaluate("navigator.clipboard.readText()")
        opacity = lambda: page.eval_on_selector("#t03 .copy-turn", "(b) => getComputedStyle(b).opacity")
        page.keyboard.press("y")
        out["m_newest"], out["m_toast"] = clipboard(), page.text_content("#toast")
        page.mouse.move(5, 5)
        out["hidden"] = opacity()
        page.hover("#t03 > summary .hl")
        out["over_turn"] = opacity()
        page.click("#t03 .copy-turn")
        out["clicked"] = clipboard()
        out["opened_by_click"] = page.evaluate("document.getElementById('t03').open")
        # the click put the cursor on turn 03, and j moves it on to 02
        for key in ("j", "y"):
            page.keyboard.press(key)
        out["m_cursor"] = clipboard()
        page.keyboard.press("Y")
        out["Y"], out["Y_toast"] = clipboard(), page.text_content("#toast")
        page.keyboard.press("M")
        out["M"], out["M_toast"] = clipboard(), page.text_content("#toast")
        out["buttons"] = {}
        for source in ("session", "session-meta"):
            page.evaluate("navigator.clipboard.writeText('')")
            page.click(f'.copy-all[data-source="{source}"]')
            out["buttons"][source] = clipboard()
        out["sources"] = page.evaluate("JSON.parse(document.getElementById('sources').textContent)")

    elif scenario == "copy-under-pointer":
        context, page = open_page(1280, 800)
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        hint = lambda: page.evaluate("document.querySelector('.key-hint')?.textContent ?? null")
        out["hovered"] = {}
        for target in args["targets"]:
            page.evaluate("navigator.clipboard.writeText('')")
            # a scroll takes the hint away, so the target is brought into view, and its scroll event has fired, first
            page.locator(target).scroll_into_view_if_needed()
            page.evaluate("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
            page.hover(target)
            seen_hint = hint()
            page.keyboard.press("c")
            page.wait_for_function("navigator.clipboard.readText().then((t) => t !== '')")
            out["hovered"][target] = [seen_hint, page.evaluate("navigator.clipboard.readText()")]
        page.hover(args["in_page"])
        out["hint_in_page"] = hint()
        page.keyboard.press("c")
        out["toast_in_page"] = page.text_content("#toast")
        page.mouse.move(5, 5)
        out["hint_away"] = hint()
        page.keyboard.press("c")
        out["toast"] = page.text_content("#toast")
        page.evaluate("navigator.clipboard.writeText('')")
        page.focus(args["targets"][0])
        page.keyboard.press("c")
        page.wait_for_function("navigator.clipboard.readText().then((t) => t !== '')")
        out["copied_focused"] = page.evaluate("navigator.clipboard.readText()")

    elif scenario == "reload":
        # P1, P2, P3, P5 across a reload: the reader follows a link to a turn, which
        # puts its fragment in the address, opens a turn, scrolls on, and the page is reloaded with
        # a turn added
        context, page = open_page(1280, 700)
        page.eval_on_selector("#scroll-bar [href='#t03']", "(a) => a.click()")  # as a screen reader does
        settle(page)
        out["hash"] = page.evaluate("location.hash")
        page.click("#t05 > summary")
        wheel(page, args["wheel"])
        out["before"] = page.evaluate(PLACE)
        out["control_before"] = page.evaluate(CONTROL)
        shutil.copyfile(args["after"], args["file"])
        page.reload()
        page.evaluate("document.fonts.ready")
        settle(page)
        out["after"] = page.evaluate(PLACE)
        out["hash_after"] = page.evaluate("location.hash")
        out["control_after"] = page.evaluate(CONTROL)
        wheel(page, -200)
        out["control_short_of_it"] = page.evaluate(CONTROL)
        page.keyboard.press("N")
        settle(page)
        out["newest"] = {**page.evaluate(PLACE), "control": page.evaluate(CONTROL)}
        # a navigation that arrives with a fragment reveals it
        context, page = open_page(1280, 700, page_url + "#t03")
        settle(page)
        out["arrived"] = page.evaluate(PLACE)

    elif scenario == "follow":
        # Q1a: a reader inside the newest turn when turn 13 arrives follows it to the top; one
        # reading further back when a chat turn arrives stays, the control marked until n
        context, page = open_page(1280, 700)
        wheel(page, 200)
        out["caught_up"] = page.evaluate(PLACE)
        shutil.copyfile(args["after"], args["file"])
        page.reload()
        page.evaluate("document.fonts.ready")
        settle(page)
        out["followed"] = {**page.evaluate(PLACE), "control": page.evaluate(CONTROL)}
        wheel(page, 2500)
        out["back"] = page.evaluate(PLACE)
        shutil.copyfile(args["chatted"], args["file"])
        page.reload()
        page.evaluate("document.fonts.ready")
        settle(page)
        out["stayed"] = {**page.evaluate(PLACE), "control": page.evaluate(CONTROL), "newest": page.evaluate("document.querySelector('.turn.chat .rail template').content.querySelector('.ended').textContent")}
        page.keyboard.press("N")
        settle(page)
        out["newest"] = {**page.evaluate(PLACE), "control": page.evaluate(CONTROL)}

    elif scenario == "number":
        # P6: t, then the digits a turn shows
        context, page = open_page(1280, 700)
        out["typed"] = {}
        for keys in (["t", "1", "2"], ["t", "0", "5"], ["t", "9"], ["t", "1"], ["Enter"], ["t", "0", "0"]):
            for key in keys:
                page.keyboard.press(key)
            settle(page)
            out["typed"][" ".join(keys)] = {**page.evaluate(PLACE), "toast": page.text_content("#toast")}

    elif scenario == "turn_card":
        # the card a press on the newest turn's time opens
        context, page = open_page(args["width"], 800)
        press = lambda: page.click("#t04 .rail .meta")
        press()
        out["card"], out["open"] = page.inner_text(".tip.on"), page.evaluate("document.querySelector('#t04').open")
        out["box"] = page.eval_on_selector(".tip.on", BOX)
        page.mouse.click(args["width"] / 2, 790)
        shown = lambda: page.locator(".tip.on").count()
        out["shown"] = [shown()]
        for act in (press, press, lambda: page.keyboard.press("m"), lambda: page.keyboard.press("m")):
            act()
            out["shown"].append(shown())
    elif scenario == "room":
        # where the three columns stand, whether the text of the turns fills its own, and how high a turn answered with "ok" is
        context, page = open_page(args["width"], 1000)
        page.evaluate("document.querySelector('.ask')?.setAttribute('open', '')")
        out.update(page.evaluate('''() => { const box = (el) => { const r = el.getBoundingClientRect(); return {left: r.left, right: r.right, height: r.height} }
          const words = [...document.querySelectorAll(".ask-body td:first-child")].map((td) => { const r = document.createRange(); r.selectNodeContents(td); return [td.textContent, r.getClientRects().length] })
          const ok = [...document.querySelectorAll(".turn.chat")].find((t) => t.querySelector(".reply").textContent.trim() === "ok")
          return {text: box(document.querySelector(".reply")), tasks: box(document.querySelector(".question-rail")), ok: box(ok).height, words,
                  line: parseFloat(getComputedStyle(ok.querySelector(".reply p")).lineHeight), sideways: document.documentElement.scrollWidth > innerWidth} }'''))
    elif scenario == "layout":
        # P3, P7, P8 at one width: the columns, the control at both ends of the turns, the question rail's rows
        width = args["width"]
        context, page = open_page(width, 800)
        geometry = '''(() => { const box = (s) => { const el = document.querySelector(s), r = el.getBoundingClientRect()
            return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, shown: el.checkVisibility({visibilityProperty: true})} }
          return {bar: box(".bar"), tasks: box("#open-questions"), pane: box("#turns-pane"), column: box("#right-rail"),
                  names: box("#views"), height: innerHeight, width: innerWidth,
                  firstTurnBorder: getComputedStyle(document.querySelector(".turns > .blk")).borderTopWidth,
                  rows: [...document.querySelectorAll("#open-questions .t-row")].map((r) => r.getBoundingClientRect().height)} })()'''
        out["top"] = page.evaluate(geometry)
        view(page, "question-rail")
        out["row_heights"] = page.evaluate(geometry)["rows"]
        view(page, "turns")
        out["control_top"] = page.evaluate(CONTROL)
        for _ in range(3):
            wheel(page, 4000)
        page.keyboard.press("G")
        settle(page)
        out["bottom"] = page.evaluate(geometry)
        out["control_bottom"] = page.evaluate(CONTROL)
        out["pane_at_end"] = page.evaluate('''(() => { const p = document.getElementById("turns-pane")
            return p.scrollTop > 0 && p.scrollTop + p.clientHeight >= p.scrollHeight - 1 })()''')
        for key in ("]", "[", "Escape", "j", "k", "g", "End", "PageUp", "Home"):
            page.keyboard.press(key)
        settle(page)
        out["window"] = page.evaluate("[scrollX, scrollY, document.scrollingElement.scrollTop, document.body.scrollTop]")
        out["scrollbars"] = page.evaluate('''[...document.querySelectorAll("*")].filter((e) => { const s = getComputedStyle(e)
            return ["auto", "scroll"].includes(s.overflowY) && e.offsetWidth - e.clientWidth - parseFloat(s.borderLeftWidth) - parseFloat(s.borderRightWidth) > 0 })
            .map((e) => e.id || e.className)''')
        page.keyboard.press("]")
        out["row_heights_focused"] = page.evaluate(geometry)["rows"]
        page.keyboard.press("Escape")
        FOLD = '''(() => ({list: document.querySelector("#open-questions .t-list").checkVisibility(),
            head: document.querySelector("#open-questions .t-head").checkVisibility(),
            column: document.getElementById("right-rail").getBoundingClientRect().top}))()'''
        if width > 704:  # a phone's question rail does not fold
            page.keyboard.press("q")
            out["folded"] = page.evaluate(FOLD)
            page.reload()
            page.evaluate("document.fonts.ready")
            out["folded_reloaded"] = page.evaluate(FOLD)
            page.click("#fold-question-rail")
            out["shown"] = page.evaluate(FOLD)
    elif scenario == "crowded":
        # the row ] goes to among many, each with a card longer than a screen, and the card o opens on it
        context, page = open_page(args["width"], 800)
        view(page, "question-rail")
        for _ in range(args["presses"]):
            page.keyboard.press("]")
        settle(page)
        out["row"] = page.evaluate('''(() => { const t = document.getElementById("open-questions"), r = t.querySelector(".t-row.at")
          const a = t.getBoundingClientRect(), b = r.getBoundingClientRect()
          return {handle: r.dataset.handle, inView: b.top >= a.top - 1 && b.bottom <= a.bottom + 1, rows: t.querySelectorAll(".t-row.at").length} })()''')
        page.keyboard.press("o")
        out.update(page.evaluate('''(() => { const box = (el) => { const r = el.getBoundingClientRect(); return {top: r.top, bottom: r.bottom} }
          const dialog = document.getElementById("card-dialog"), card = dialog.querySelector(".card:not([hidden])")
          return {title: box(card.querySelector("h3")), height: innerHeight, id: card.id,
                  shown: dialog.querySelectorAll(".card:not([hidden])").length, focused: card.contains(document.activeElement)} })()'''))
    elif scenario == "stage":
        # the keys stage an answer on each kind of item, a note stays on the item it was opened on, what is staged
        # outlives a reload, and the review shows the batch, which Enter copies where no hub frames the page
        context, page = open_page(1280, 900)
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        STATE = '''(() => { const t = document.getElementById("open-questions"), r = t.querySelector(".t-row.at")
          const card = document.querySelector("#card-dialog:not([hidden]) .card:not([hidden])")
          return {row: r ? r.dataset.handle : null, picked: r ? [...r.querySelectorAll(".pill.on")].map((p) => p.dataset.pick) : [],
                  act: r ? [...r.querySelectorAll(".ib.on")].map((b) => b.dataset.act) : [],
                  note: r ? r.querySelector("[data-act=note]").dataset.tip : null,
                  staged: [...t.querySelectorAll(".t-row.st")].map((x) => x.dataset.handle),
                  badge: t.querySelector(".rv b")?.textContent ?? "", inBand: t.contains(document.activeElement),
                  card: card ? card.id : null,
                  review: document.getElementById("review").hidden ? null : document.querySelector("#review pre")?.textContent ?? "",
                  stays: [...document.querySelectorAll("#review p.left-out")].at(-1)?.textContent ?? null} })()'''
        out["steps"] = []
        def step(*keys):
            for key in keys:
                page.keyboard.type(key[5:]) if key.startswith("type:") else page.keyboard.press(key)
            out["steps"].append([" ".join(keys), page.evaluate(STATE)])
        step("]")                      # into the question rail, on the first row
        step("b")                      # an option of the question's
        step("a")                      # another, over it
        step("a")                      # and again, which takes it back
        step("a")
        step("n", "type:only after Friday]", "Enter")  # a note, a ] typed in it moving nothing
        step("]")                      # the to-do
        step("x")                      # dismissed
        step("d")                      # done, over it
        step("u")                      # cleared
        step("d")                      # done
        step("n", "type:read", "Escape")  # a note opened and dropped
        page.reload()
        page.evaluate("document.fonts.ready")
        step("]", "o")                 # the reload kept the batch; the question's card opens
        step("r")
        page.evaluate("navigator.clipboard.writeText('')")
        step("Enter")
        page.wait_for_function("navigator.clipboard.readText().then((t) => t !== '')")
        out["copied"] = page.evaluate("navigator.clipboard.readText()")
        step("Escape")                 # back to the card
        step("Escape")                 # out of the dialog
        step("Escape")                 # out of the question rail
        step("j")                      # the turns' key again
        step("n")                      # a note from the turns, on no item: none is in focus
        step("r")                      # the review, in one key from the turns
    elif scenario == "word":
        # a word at a card's foot clicked at the desk, then Space, which is the page's again
        context, page = open_page(1400, 900)
        page.click("#open-questions .t-row[data-handle=Q1] .t-h")
        for key in ("w", "Space"):
            page.click(f"#q1 .keys-row:not(.past-keys) [data-key={key}]") if key == "w" else page.keyboard.press(key)
            out[key] = page.text_content("#q1 .staged")
    elif scenario == "options":
        # where the first question's option words, leads to, gives and costs sit against each other, at a width
        context, page = open_page(args["width"], 900)
        view(page, "question-rail")
        # n's note field on the first row, against the column's content box
        page.keyboard.press("]")
        page.keyboard.press("n")
        out["note"] = page.evaluate('''(() => { const t = document.getElementById("open-questions"), s = getComputedStyle(t)
          const r = t.getBoundingClientRect(), f = document.querySelector("#open-questions .t-note").getBoundingClientRect()
          const row = t.querySelector(".t-row").getBoundingClientRect()
          return {left: f.left, right: f.right, inner: [r.left + parseFloat(s.paddingLeft), r.right - parseFloat(s.paddingRight)], row: [row.left, row.right]} })()''')
        page.keyboard.press("Escape")
        page.click("#open-questions .t-row .qt")
        out.update(page.evaluate('''(() => { const box = (el) => { const r = el.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right} }
          const row = document.querySelector("#q1 tr[data-option]")
          return {words: box(row.children[1]), leads: box(row.querySelector("td.l")), gives: box(row.querySelector("td.g")), costs: box(row.querySelector("td.c")),
                  card: box(document.querySelector("#q1 .card-main")), labelled: getComputedStyle(row.querySelector("td.g"), "::before").content,
                  shown: !document.getElementById("card-dialog").hidden} })()'''))
        WINDOW = '''(() => { const box = (el) => { const r = el.getBoundingClientRect(); return {top: r.top, bottom: r.bottom, left: r.left, right: r.right} }
          const at = (x, y) => document.elementFromPoint(x, y)?.closest("#card-dialog") !== null
          return {dialog: box(document.getElementById("card-dialog")), card: box(document.querySelector(".d-card")), width: innerWidth, height: innerHeight,
                  covers: [at(2, innerHeight / 2), at(innerWidth - 2, innerHeight / 2), at(innerWidth / 2, innerHeight - 2)]} })()'''
        out["card_window"] = page.evaluate(WINDOW)
        page.keyboard.press("r")
        out["review_window"] = page.evaluate(WINDOW)
    elif scenario == "card_table":
        # the first to-do's card open: where its tables and their cells sit against the card and the window
        context, page = open_page(args["width"], 900)
        view(page, "question-rail")
        page.click("#open-questions .t-row[data-kind=do] .qt")
        out.update(page.evaluate('''(() => { const box = (el) => { const r = el.getBoundingClientRect(); return {left: r.left, right: r.right} }
          const card = document.querySelector(".d-card")
          const said = [...card.querySelectorAll(".recap li")].find((li) => !li.querySelector("table"))
          return {card: box(card), width: innerWidth, said: box(said), measure: parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--measure")) * 16, shown: !document.getElementById("card-dialog").hidden,
                  tables: [...card.querySelectorAll(".recap table")].map((t) => ({...box(t), scrolls: t.scrollWidth > t.clientWidth + 1})),
                  cells: [...card.querySelectorAll(".recap :is(th, td)")].map((c) => ({...box(c), clipped: c.scrollWidth > c.clientWidth + 1}))} })()'''))
        # then a card without a table, the question's, in the same dialog
        page.keyboard.press("Escape")
        page.click("#open-questions .t-row[data-handle=Q1] .qt")
        out["plain"] = page.evaluate('''(() => { const r = document.querySelector(".d-card").getBoundingClientRect()
          return {left: r.left, right: r.right, shown: document.querySelector(".card:not([hidden])").id} })()''')
    elif scenario == "early":
        # a click on a pill while the hub has not answered yet, one once it has, and what the hub then holds
        import http.server, threading
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=args["root"], **k)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            context, page = open_page(1280, 900, fresh(server.server_address[1], args["tab"]))
            page.wait_for_function("!!(document.querySelector('iframe')?.contentWindow?.waitingBatch && window.release)")  # a function would be called
            inner = next(f for f in page.frames if f.url.endswith("/" + Path(page_url).name))
            pick = lambda: inner.evaluate("document.querySelector('.t-row:not(.past) .pill[data-pick=a]').click()")
            pick()
            out["early"] = {"saved": page.evaluate("saved"), "said": inner.evaluate("document.getElementById('toast').textContent")}
            inner.evaluate("note(items()[0])")
            out["early"]["noting"] = inner.evaluate("noting")
            page.evaluate("release()")
            page.wait_for_function("window.restaged")
            pick()
            inner.evaluate("saving")
            out["later"] = {"saved": page.evaluate("saved"), "said": inner.evaluate("document.getElementById('toast').textContent")}
            context.close()
        finally:
            server.shutdown()
    elif scenario == "files_alone":
        context, page = open_page(1280, 900)
        page.focus("#open-questions")
        page.keyboard.press("]")
        page.keyboard.press("n")
        page.keyboard.type("mine")
        out["said"] = []
        for how in ("paste", "drop"):
            page.evaluate("document.getElementById('toast').textContent = ''")
            page.locator(".note-in").evaluate(GIVE, [how, "a.png"])
            out["said"].append(page.text_content("#toast"))
        out["note"], out["buttons"] = page.locator(".note-in").input_value(), page.locator(".note-box button").count()
    elif scenario == "framed":
        # the page in a frame of a hub tab: what it staged comes from the hub, every change goes back to it, and the
        # send is the hub's, after which the lines it sent leave the question rail
        import http.server, threading
        root = Path(args["root"])
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(root), **k)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        SHOWN = '''(() => { const t = document.getElementById("open-questions"), r = t.querySelector(".t-row.at")
          const shown = [...t.querySelectorAll(".t-row:not(.past)")].filter((x) => !x.hidden)
          return {row: r ? r.dataset.handle : null, picked: shown[0] ? [...shown[0].querySelectorAll(".pill.on")].map((p) => p.dataset.pick) : [],
                  note: shown[0] ? shown[0].querySelector("[data-act=note]").dataset.tip : null,
                  shown: shown.map((x) => x.dataset.handle), staged: [...t.querySelectorAll(".t-row.st")].map((x) => x.dataset.handle),
                  badge: t.querySelector(".rv b")?.textContent ?? "", scroll: t.scrollTop, inBand: t.contains(document.activeElement)} })()'''
        # the row in focus, its wait-what button, and the open card's staged line
        STAGED = '''(() => { const r = document.querySelector("#open-questions .t-row.at"), c = document.querySelector("#card-dialog:not([hidden]) .card:not([hidden])")
          return {row: r?.dataset.handle ?? null, waitWhat: !!r?.querySelector("[data-act=wait].on"),
                  picked: r ? [...r.querySelectorAll(".pill.on")].map((p) => p.dataset.pick) : [],
                  card: c ? c.id : null, staged: c && !c.querySelector(".staged").hidden ? c.querySelector(".staged").textContent : null} })()'''
        try:
            context, page = open_page(args.get("width", 1280), 900, fresh(server.server_address[1], args["tab"]))
            # the frame's script runs as it parses; its load waits on fonts, which the page cache answers for the tab alone
            page.wait_for_function("document.querySelector('iframe')?.contentDocument?.getElementById('open-questions')")
            inner = next(f for f in page.frames if f.url.endswith("/" + Path(page_url).name))
            page.wait_for_function("window.restaged")  # the page has read what the hub kept
            out["loaded"] = inner.evaluate(SHOWN)
            if args.get("files"):
                note = inner.locator(".note-in")
                give = lambda how, *names: note.evaluate(GIVE, [how, *names])
                asked = lambda n: page.wait_for_function("(n) => window.dropped.length === n", arg=n)
                answer = lambda n, r: page.evaluate("([n, r]) => window.dropped[n].answer(r)", [n, r])
                toast = lambda words: inner.wait_for_function("(w) => document.getElementById('toast').textContent.includes(w)", arg=words)
                holds = lambda words: inner.wait_for_function("(w) => document.querySelector('.note-in').value === w", arg=words)
                fits = lambda: inner.evaluate('''(() => { const f = document.querySelector(".note-in").getBoundingClientRect(), u = document.querySelector(".note-box .ib").getBoundingClientRect()
                  return {sideways: document.documentElement.scrollWidth > innerWidth, inside: f.left >= 0 && u.right <= innerWidth && f.right <= u.left && f.width > 200,
                          size: getComputedStyle(document.querySelector(".note-in")).fontSize} })()''')
                def pick(name):
                    with page.expect_file_chooser() as chooser:
                        inner.click(".note-box .ib")
                    # the picker takes the focus from the page
                    note.evaluate("(f) => f.dispatchEvent(new FocusEvent('focusout', {bubbles: true}))")
                    out["open_under_picker"] = note.count() == 1
                    chooser.value.set_files({"name": name, "mimeType": "image/jpeg", "buffer": b"jpeg"})
                view(inner, "question-rail")
                inner.focus("#open-questions")
                page.keyboard.press("]")
                page.keyboard.press("n")
                page.keyboard.type("see  here")
                note.evaluate("(f) => f.setSelectionRange(4, 4)")
                give("paste", "a.png")
                asked(1)
                page.keyboard.type("both ")  # typed while the hub saves it
                answer(0, {"ok": True, "path": "/drops/a.png"})
                holds("see both /drops/a.png here")
                out["fits"] = [fits()]
                give("paste-items", "b.png")
                asked(2)
                answer(1, {"ok": False, "error": "over the size cap"})
                toast("b.png not saved: over the size cap")
                out["after_refusal"] = note.input_value()
                note.evaluate("(f) => f.setSelectionRange(0, 0)")
                give("drop", "c.txt", "refused.txt")
                asked(3)
                answer(2, {"ok": True, "path": "/drops/c.txt"})
                asked(4)
                answer(3, {"ok": False, "error": "over the size cap"})
                toast("refused.txt not saved: over the size cap")
                holds("/drops/c.txt see both /drops/a.png here")
                # the note left while a file is saved: the path goes after the note kept
                give("paste", "d.png")
                asked(5)
                out["held"] = inner.evaluate("window.reloadWouldLose()")
                page.keyboard.press("Enter")
                out["held_closed"] = [note.count(), inner.evaluate("window.reloadWouldLose()"), page.evaluate("window.freed")]
                answer(4, {"ok": True, "path": "/drops/d.png"})
                page.wait_for_function("window.freed")
                # an edit dropped takes its file with it
                page.keyboard.press("n")
                give("paste", "e.png")
                asked(6)
                page.keyboard.press("Escape")
                answer(5, {"ok": True, "path": "/drops/e.png"})
                inner.wait_for_function("!window.reloadWouldLose()")
                out["inline"] = inner.evaluate("window.waitingBatch()")
                # and in the to-do's card, from the picker
                page.keyboard.press("]")
                page.keyboard.press("o")
                page.keyboard.press("n")
                out["fits"].append(fits())
                pick("f.jpg")
                asked(7)
                answer(6, {"ok": True, "path": "/drops/f.jpg"})
                holds("/drops/f.jpg")
                # left for another window, as to drag a file in, the note stays; left for elsewhere in the page, it is kept and closes
                page.evaluate("document.hasFocus = () => false")
                note.evaluate("(f) => f.dispatchEvent(new FocusEvent('focusout', {bubbles: true}))")
                out["window_left"] = note.count()
                page.evaluate("delete document.hasFocus")
                note.evaluate("(f) => f.blur()")
                out["left"] = note.count()
                out["batch"] = inner.evaluate("window.waitingBatch()")
                # the answer sent while its file is being saved
                page.keyboard.press("n")
                give("paste", "g.png")
                asked(8)
                page.keyboard.press("Enter")
                inner.evaluate("window.waitingSent(window.waitingBatch())")
                answer(7, {"ok": True, "path": "/drops/g.png"})
                toast("A1 was sent without /drops/g.png")
                out["after_send"] = inner.evaluate("window.waitingBatch()")
                out["dropped"] = page.evaluate("window.dropped.map((d) => [d.name, d.size])")
            if args.get("brought"):
                out["elsewhere"], out["saved"] = page.evaluate("[window.elsewhere, window.saved]")
                out["batch"] = inner.evaluate("window.waitingBatch()")
            if args.get("went_on"):
                out["elsewhere"], out["saved"] = page.evaluate("[window.elsewhere, window.saved.at(-1)]")
                out["followed"] = inner.evaluate('''(tag) => { let to = null
                  document.querySelector(".t-on").addEventListener("click", (e) => { e.preventDefault(); to = e.target.href })
                  const a = document.querySelector(".turn-body").appendChild(Object.assign(document.createElement("a"), {href: tag}))
                  a.click()
                  return to }''', args["went_on"])
                # and those staged in another browser, once the hub tab tells the page, `there` being what the other page's session has
                out["later"] = []
                for there, here in args["later"]:
                    page.evaluate("([there, here]) => { window.elsewhere = there; window.kept = here; window.moved = window.saved.length }", [there, here])
                    inner.evaluate("window.waitingChanged()")
                    page.wait_for_function('''window.saved.length > window.moved
                      || document.querySelector("iframe").contentDocument.body.textContent.includes("still staged here: no unit")''')
                    out["later"].append([page.evaluate("window.elsewhere"), inner.evaluate(SHOWN)["badge"]])
                # and with no hub, where the browser keeps what is staged
                page.goto(page.url.rsplit("/", 1)[0] + "/" + Path(page_url).name)
                [own, other] = page.evaluate('''([doc]) => { const key = (s) => "session-page:staged:" + s
                  const keys = [document.getElementById("session-id").dataset.session, document.querySelector(".t-on").dataset.to].map(key)
                  localStorage.setItem(keys[0], JSON.stringify(doc)); return keys }''', [args["later"][0][1]])
                page.reload()
                page.wait_for_function("(key) => localStorage.getItem(key)", arg=other)
                out["alone"] = [json.loads(page.evaluate("(key) => localStorage.getItem(key)", key))["staged"] for key in (own, other)]
            if args.get("send"):
                view(inner, "question-rail")
                inner.focus("#open-questions")
                out["steps"] = []
                for key in args["keys"]:
                    page.keyboard.type(key[5:]) if key.startswith("type:") else page.keyboard.press(key)
                    out["steps"].append(inner.evaluate(STAGED))
                inner.wait_for_function("window.waitingReviewing()")  # the last key opens the review
                out["phones"] = [inner.is_visible(".card-top")]
                out["typed"] = inner.evaluate("document.querySelector('#review pre').textContent")
                out["reviewing"] = inner.evaluate("window.waitingReviewing()")  # what the box's Enter asks before it sends
                page.evaluate("window.words = 'and go on'")
                inner.evaluate("window.waitingWords()")  # what the hub tab calls as the user types in its box
                out["review"] = inner.evaluate("document.querySelector('#review pre').textContent")
                out["stays"] = inner.evaluate("[...document.querySelectorAll('#review p.left-out')].map((p) => p.textContent)")
                out["before"] = page.evaluate("window.sent")
                kept = page.evaluate("window.saved.length")
                page.keyboard.press("Enter")
                inner.wait_for_function("!window.waitingReviewing()")
                # the hub is handed the staging the send left, which the page saves once its earlier saves are in
                page.wait_for_function("(n) => window.saved.length > n", arg=kept)
                out["sent"] = page.evaluate("window.sent")
                out["saved"] = page.evaluate("window.saved.at(-1)")
                out["after"] = inner.evaluate(SHOWN)
                out["phones"].append(inner.is_visible("#sent"))
                out["reviewing_after"] = inner.evaluate("window.waitingReviewing()")
                # the answered items under what waits, and the card open on one
                PAST = '''(() => { const l = document.querySelector(".past-list"), r = document.querySelector("#open-questions .t-row.at")
                  const c = document.querySelector("#card-dialog:not([hidden]) .card:not([hidden])")
                  return {inBand: inBand(), count: l?.querySelector("summary b").textContent, open: l?.open, at: r?.dataset.handle ?? null, onHead: !!l?.querySelector(".fold-head.at"), atPast: !!r?.matches(".past") && r.checkVisibility(),
                          listed: [...(l?.querySelectorAll(".t-row") ?? [])].filter((x) => !x.hidden).map((x) => [x.dataset.handle, x.querySelector(".got").textContent, x.querySelector(".t-said").textContent]),
                          card: c?.id ?? null, readOnly: !!c?.matches(".past"), outcome: c?.querySelector(".outcome").innerText ?? null,
                          mark: !!c?.querySelector(".answered-mark").checkVisibility(),
                          answerFirst: !!c && c.querySelector(".outcome").getBoundingClientRect().bottom > 0 && c.querySelector(".outcome").getBoundingClientRect().bottom <= c.querySelector("h3").getBoundingClientRect().top,
                          chosen: c ? [...c.querySelectorAll("tr.chosen")].map((x) => x.dataset.option) : [],
                          keys: c ? [...c.querySelectorAll(".keys-row")].filter((x) => x.checkVisibility()).map((x) => x.innerText.replace(/\\s+/g, " ").trim()) : []} })()'''
                out["past"] = [inner.evaluate(PAST)]
                for key in args.get("then", []):
                    inner.click(key[6:]) if key.startswith("click:") else page.keyboard.press(key)
                    out["past"].append(inner.evaluate(PAST))
                out["batch"] = inner.evaluate("window.waitingBatch()")
                if args.get("elsewhere_after"):
                    page.evaluate("(d) => { window.kept = {...window.saved.at(-1), ...d}; window.restaged = false }", args["elsewhere_after"])
                    inner.evaluate("window.waitingChanged()")
                    page.wait_for_function("window.restaged")
                    out["told_after"] = inner.evaluate(PAST)
            if args.get("elsewhere"):
                # what the hub tab does when another browser changes the staging: the kept doc moves, and the page is told
                told = lambda doc: (page.evaluate("(d) => { window.kept = d; window.restaged = false }", doc),
                                    inner.evaluate("window.waitingChanged()"), page.wait_for_function("window.restaged"))
                told(args["elsewhere"])
                out["told"] = inner.evaluate(SHOWN)
                view(inner, "question-rail")
                inner.focus("#open-questions")
                page.keyboard.press("]")
                page.keyboard.press("n")
                page.keyboard.type("mine")
                page.keyboard.press("Shift+Enter")
                page.keyboard.type("too")
                told(args["while_noting"])
                out["noting"] = inner.evaluate("document.querySelector('.note-in').value")
                kept = page.evaluate("window.saved.length")  # every earlier save is in: the page reads the hub again only then
                page.keyboard.press("Enter")
                out["noted"] = inner.evaluate(SHOWN)
                page.wait_for_function("(n) => window.saved.length > n", arg=kept)
                out["saved"] = page.evaluate("window.saved.at(-1)")
                told(args["emptied"])
                out["emptied"] = inner.evaluate(SHOWN)
        finally:
            server.shutdown()
    elif scenario == "earlier":
        import http.server, threading
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=args["root"], **k)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            context, page = open_page(args["width"], 900, fresh(server.server_address[1], args["tab"]))
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page.wait_for_function("document.querySelector('iframe')?.contentDocument?.getElementById('earlier')")
            inner = next(f for f in page.frames if f.url.endswith("/" + Path(page_url).name))
            page.wait_for_function("window.restaged")
            LIST = '''(() => { const l = document.getElementById("earlier"), r = l.getBoundingClientRect(), o = document.getElementById("earlier-open")
              return {open: !l.hidden, under: r.top >= o.getBoundingClientRect().bottom && o.checkVisibility(), reviewing: window.waitingReviewing(), at: l.querySelector("li.at")?.dataset.id ?? null, focus: document.activeElement.dataset.id ?? document.activeElement.id,
                      expanded: o.getAttribute("aria-expanded"), inside: r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
                      sideways: l.scrollWidth > l.clientWidth} })()'''
            inner.evaluate("addEventListener('click', (e) => { const a = e.target.closest('a.earlier-line'); if (a) { e.preventDefault(); window.went = a.href } })")
            view(inner, "question-rail")
            inner.focus("#open-questions")
            out["steps"] = []
            for step in args["steps"]:
                inner.click(step[6:]) if step.startswith("click:") else page.keyboard.press(step)
                out["steps"].append(inner.evaluate(LIST))
                if step in args["copying"]:
                    inner.wait_for_function("navigator.clipboard.readText().then((t) => t !== '')")
                    out.setdefault("copied", []).append(inner.evaluate("navigator.clipboard.readText()"))
                    inner.evaluate("navigator.clipboard.writeText('')")
            out["went"] = inner.evaluate("window.went")
            page.wait_for_function("(n) => window.saved.at(-1)?.earlier.length === n", arg=args["uses"])
            out["saved"] = page.evaluate("window.saved.at(-1)")
            # a render while the list is open reloads the page under it, the keyboard being in the hub's box
            page.evaluate("document.body.append(Object.assign(document.createElement('input'), {id: 'box'}))")
            page.focus("#box")
            inner.evaluate("window.before = true; location.reload()")
            page.wait_for_function('''(() => { const w = document.querySelector("iframe").contentWindow
              return !w.before && w.document.querySelector("#earlier:not([hidden]) li.at") })()''')
            out["reloaded"] = next(f for f in page.frames if f.url.endswith("/" + Path(page_url).name)).evaluate(LIST)
            page.keyboard.type("so e")
            out["typed"] = page.input_value("#box")
        finally:
            server.shutdown()

    elif scenario == "tables":
        # where a turn's tables sit against its text, its edge and the pane, and which cells wrap
        context, page = open_page(args["width"], 800)
        if args["folded"]:
            page.keyboard.press("q")
        settle(page)  # the page spreads a table in the frame after the one that drew it
        out.update(page.evaluate('''(([which, text]) => { const box = (el) => { const r = el.getBoundingClientRect(); return {left: r.left, right: r.right} }
          const turn = document.querySelector(which), prose = turn.querySelector(text)
          const wraps = (cell) => { const s = getComputedStyle(cell)
            return cell.clientHeight - parseFloat(s.paddingTop) - parseFloat(s.paddingBottom) > 1.5 * parseFloat(s.lineHeight) }
          return {turn: box(turn), text: box(prose.querySelector("p")), pane: box(document.getElementById("turns-pane")),
                  tables: [...prose.querySelectorAll(":scope > table")].map((t) => ({...box(t), wraps: [...t.querySelectorAll("th, td")].some(wraps)}))} })''',
          [args["turn"], args["text"]]))
    elif scenario == "rail":
        # every turn whose rail meets a block of its text, or stands past its turn's end, at each width, by day and by night
        out["met"], out["views"] = [], []
        for width in args["widths"]:
            for theme in ("day", "night"):
                context, page = open_page(width, 900, f"{page_url}?theme={theme}")
                page.evaluate("document.querySelectorAll('details.turn').forEach((t) => (t.open = true))")
                if width == args["widths"][0]:
                    page.keyboard.press("q")  # the question rail folded, the turns have room beside their text
                settle(page)
                met, laid = page.evaluate('''() => {
                  // the turns the test wrote, each with one block after its text
                  const BLOCK = ".prose table, .prose pre, .prose img"
                  const turns = [...document.querySelectorAll(".turn")].filter((t) => t.querySelector(BLOCK)), tall = [], spread = []
                  const met = turns.flatMap((t) => {
                    const r = t.querySelector(".rail").getBoundingClientRect(), end = t.getBoundingClientRect().bottom
                    tall.push(r.height)
                    const table = t.querySelector(".prose table")?.getBoundingClientRect(), text = t.querySelector(".prose").getBoundingClientRect()
                    if (table && table.top < r.bottom) spread.push(table.right > text.right + 1)
                    const over = [...t.querySelectorAll(BLOCK)].filter((el) => {
                      const b = el.getBoundingClientRect()
                      return b.top < r.bottom - 0.5 && b.bottom > r.top + 0.5 && b.left < r.right - 0.5 && b.right > r.left + 0.5 })
                    return [...over.map((el) => `${t.id} ${el.tagName}`), ...(r.bottom > end + 0.5 ? [`${t.id} end`] : [])] })
                  return [met, {blocks: turns.length, shortest: Math.min(...tall), spread, errors,
                                figures: [...document.querySelectorAll(".prose img")].filter((i) => i.naturalWidth).length}] }''')
                out["met"] += [f"{width} {theme}: {m}" for m in met]
                out["views"].append({"width": width, **laid})
                context.close()
    elif scenario == "small_text":
        # every text the page holds that is under 12.5 px, a key's chip and a count's badge left out
        SMALL = '''() => {
          const small = {}, note = (el, text, size) => { if (parseFloat(size) < 12.5) small[`${el.localName}.${el.className?.baseVal ?? el.className}: ${text}`] = size }
          for (const el of document.body.querySelectorAll("*:not(script, style, kbd, kbd *, .rv b, .pn b)")) {
            const text = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data.trim()).join(" ").trim()
            if (text) note(el, text.slice(0, 40), getComputedStyle(el).fontSize)
            for (const part of ["::before", "::after"]) {
              const style = getComputedStyle(el, part), says = /^"(.*\\S.*)"$/.exec(style.content)
              if (says) note(el, says[1], style.fontSize)
            }
          }
          return small }'''
        out["small"], out["held"] = {}, []
        for width in args["widths"]:
            context, page = open_page(width, 900)
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            page.click("#session-id")
            page.wait_for_selector(".copied-tip")
            out["small"] |= page.evaluate(SMALL)
            page.keyboard.press("l")
            page.wait_for_function("document.querySelector('#log .stretch')")
            page.click("#log [data-level=steps]")
            page.evaluate("document.querySelectorAll('#log .step > button').forEach((b) => b.click())")
            page.wait_for_selector("#log .detail .more")
            page.hover("#log .levels [data-tip]")
            page.wait_for_selector(".tip.on")
            out["small"] |= page.evaluate(SMALL)
            page.keyboard.press("?")
            out["small"] |= page.evaluate(SMALL)
            out["held"].append(page.evaluate("[...document.querySelectorAll('.rail .when, .rail .held, .opttab th, #log .size, #log .label, .turn code')].map((el) => el.className || el.localName)"))
            context.close()
    elif scenario == "log":
        # the drawer as the reader sees it: open or not, the turn it names, each step's line
        context, page = open_page(1280, 800)
        SHOWN = '''(() => { const log = document.getElementById("log")
          return {open: !!log && log.checkVisibility(), which: log?.querySelector(".which")?.textContent ?? null,
                  steps: [...(log?.querySelectorAll(".step") ?? [])].map((s) => s.classList.contains("thinking")
                    ? ["thinking", s.querySelector(".subject").textContent] : [s.querySelector(".kind").dataset.tip, s.querySelector(".subject").textContent])} })()'''
        LOADED = "'toolCalls' in window"
        STEP = '''(verb) => [...document.querySelectorAll("#log .step")].find((s) => s.querySelector(".kind")?.dataset.tip === verb)'''
        out["closed"] = page.evaluate(SHOWN) | {"loaded": page.evaluate(LOADED)}
        page.keyboard.press("l")
        page.wait_for_function("document.querySelector('#log .stretch')")
        page.click("#log [data-level=steps]")
        out["newest"] = page.evaluate(SHOWN) | {"loaded": page.evaluate(LOADED)}
        page.keyboard.press("j")
        page.keyboard.press("j")
        page.keyboard.press("j")
        out["after_jjj"] = page.evaluate(SHOWN)
        page.keyboard.press("k")

        def opened(verb):
            page.evaluate(f"(verb) => ({STEP})(verb).querySelector('button').click()", verb)
            page.wait_for_function(f"(verb) => ({STEP})(verb).querySelector('.detail [class^=hljs-]')", arg=verb)
            return page.evaluate(f'''(verb) => [...({STEP})(verb).querySelectorAll(".detail pre")].map((p) => ({{lang: p.dataset.lang,
                cls: p.className, text: p.textContent, lit: !!p.querySelector("[class^=hljs-]"), more: !!p.nextElementSibling?.matches(".more")}}))''', verb)
        out["bash_size"] = page.evaluate(f'''[...({STEP})('ran').querySelectorAll('.size .amount')]
            .map((a) => [a.querySelector('use').getAttribute('href'), a.textContent])''')
        page.evaluate(f"({STEP})('ran').querySelector('.size').scrollIntoView()")
        page.mouse.move(*page.evaluate(f'''(() => {{ const r = ({STEP})('ran').querySelector('.size').getBoundingClientRect()
            return [r.left + r.width / 2, r.top + r.height / 2] }})()'''))
        page.wait_for_selector(".tip.on")
        out["bash_tip"] = page.evaluate("document.querySelector('.tip.on').textContent")
        page.mouse.move(0, 0)
        out["bash"], out["edit"], out["read"] = opened("ran"), opened("edited"), opened("read")
        out["read_whole"] = page.evaluate(f'''(() => {{ const s = ({STEP})("read"); s.querySelector(".more").click()
            return s.querySelector(".detail pre").textContent.length }})()''')
        page.keyboard.press("Escape")
        out["escaped"] = page.evaluate(SHOWN)["open"]
        page.hover("#t04 > summary .hl")
        page.click("#t04 .turn-log")
        out["clicked"] = page.evaluate(SHOWN)["open"]
        page.keyboard.press("l")
        out["closed_again"] = page.evaluate(SHOWN)["open"]
    elif scenario == "log_text":
        # the log at everything, with the highlighter's request held, then answered: each block's text, place and colours
        context, page = open_page(1280, 800)
        page.add_init_script('''const append = Element.prototype.append
          Element.prototype.append = function (...nodes) {
            if (!nodes.some((n) => n.src?.includes("highlight"))) return append.apply(this, nodes)
            window.release = () => append.apply(this, nodes) }''')
        page.reload()
        BLOCKS = '''[...document.querySelectorAll("#log .step")].map((s) => [s.querySelector(".subject").textContent,
          [...s.querySelectorAll("pre.code")].map((p) => ({text: p.textContent, lang: p.dataset.lang, lit: !!p.querySelector("[class^=hljs-]"), box: [p.getBoundingClientRect().top, p.getBoundingClientRect().height]}))])'''
        page.keyboard.press("l")
        page.wait_for_function("document.querySelector('#log .stretch')")
        page.click("#log [data-level=everything]")
        for more in page.query_selector_all("#log .more"):
            more.click()
        box = "document.querySelector('#log .log-steps')"
        page.evaluate(f"{box}.scrollTop = 120")
        out["held"], out["scrolled"] = page.evaluate(BLOCKS), [page.evaluate(f"{box}.scrollTop")]
        page.evaluate("release()")
        for step in page.query_selector_all("#log .step"):
            if step.query_selector(".subject").text_content() in args["named"]:
                for pre in step.query_selector_all("pre.code:not([data-lang=''])"):
                    pre.scroll_into_view_if_needed()
                    page.wait_for_function("(p) => p.querySelector('[class^=hljs-]')", arg=pre)
        page.evaluate(f"{box}.scrollTop = 120")
        out["answered"] = page.evaluate(BLOCKS)
        out["scrolled"].append(page.evaluate(f"{box}.scrollTop"))
    elif scenario == "unanswered":
        # every request that leaves this machine is caught and never answered
        page = browser.new_context(viewport={"width": args["width"], "height": 800}, reduced_motion="reduce").new_page()
        page.route(re.compile("^https?:"), lambda route: None)
        page.goto(page_url, wait_until="commit")
        page.wait_for_function("document.readyState === 'complete'")
        view(page, "question-rail")
        out["tasks"] = page.is_visible("#" + args["tasks"])
        view(page, "right-rail")
        out["links"] = page.locator("#artefacts a.artefact:visible").count()
        page.keyboard.press("l")
        page.wait_for_selector("#log .stretch")
        out["faces"] = page.evaluate('''async (faces) => {
            const got = await Promise.all(faces.map((f) => document.fonts.load(f)))
            return got.map((g) => g.map((f) => [f.style, f.weight, f.status])) }''', args["faces"])
    elif scenario == "log_image":
        # an image a step's result held: what is loaded of it before its step opens, how it shows, and what a click on it opens
        context, page = open_page(args["width"], 800)
        asked = []
        page.on("request", lambda r: asked.append(r.url))
        page.reload()  # so what the page loads of its own accord is asked for in front of the listener
        page.keyboard.press("l")
        page.wait_for_function("document.querySelector('#log .log-steps')")
        out["loaded_closed"] = [url for url in asked if url.endswith(".png")]
        page.click("#log [data-level=steps]")
        page.click("#log .step:has([data-tip=read]) > button")
        page.wait_for_function("document.querySelector('#log .detail img')?.naturalWidth")
        out["shown"] = page.evaluate('''() => { const img = document.querySelector("#log .detail img"), r = img.getBoundingClientRect(), log = document.getElementById("log").getBoundingClientRect()
          return {whole: [img.naturalWidth, img.naturalHeight], height: r.height, inside: r.left >= log.left && r.right <= log.right,
                  text: [...document.querySelectorAll("#log .detail pre")].map((p) => p.textContent)} }''')
        with context.expect_page() as tab:
            page.click("#log .detail img")
        out["loaded_open"] = len([url for url in asked if url.endswith(".png")])
        tab.value.wait_for_load_state()
        out["opened"] = tab.value.evaluate("(() => { const img = document.querySelector('img'); return [img.naturalWidth, img.naturalHeight] })()")
    elif scenario == "log_keys":
        # Tab hands the keys to the open log and back: its lines at each level, the one the keys are on, what is open
        context, page = open_page(args["width"], 800)
        SHOWN = '''(() => { const log = document.getElementById("log"), seen = (el) => el.checkVisibility()
          return {which: log.querySelector(".which").textContent.split(" ")[0], keyed: log.classList.contains("keyed"),
                  level: [...log.querySelectorAll("[data-level][aria-pressed=true]")].map((b) => b.dataset.level).join(),
                  lines: [...log.querySelectorAll(".name, .step .subject")].filter(seen).map((el) => el.textContent),
                  did: [...log.querySelectorAll(".did")].map((el) => [...el.children].map((c) => c.dataset.tip)),
                  said: [...log.querySelectorAll(".said")].filter(seen).map((el) => el.textContent),
                  cur: [...log.querySelectorAll(".cur > button")].filter(seen).map((b) => b.querySelector(".name, .subject").textContent),
                  details: [...log.querySelectorAll(".detail")].filter(seen).length,
                  took: [...log.querySelectorAll(".step .took")].map((el) => el.textContent),
                  over: [...log.querySelectorAll(".levels, .log-steps :not(pre *)")].filter((el) => seen(el) && el.getBoundingClientRect().right > innerWidth + 1).map((el) => el.outerHTML.slice(0, 200))} })()'''
        page.keyboard.press("l")
        page.wait_for_function("document.querySelector('#log .stretch')")
        out["opened"] = page.evaluate(SHOWN)
        for name, keys in args["walk"]:
            if keys == "reload":
                page.reload()
                page.keyboard.press("l")
                page.wait_for_function("document.querySelector('#log .stretch')")
            for key in keys.split() if keys != "reload" else []:
                page.click(key[6:]) if key.startswith("click:") else page.keyboard.press(key)
            out[name] = page.evaluate(SHOWN)
    elif scenario == "live":
        # the turn under way: shown with no turn picked, a call added while open, left for a turn and come back to
        context, page = open_page(1280, 800)
        live = Path(args["live"])
        SHOWN = '''(() => { const log = document.getElementById("log")
          return {which: log.querySelector(".which").textContent, head: log.querySelector(".log-head").innerText, buttons: [...log.querySelectorAll(".log-head button")].map((b) => b.getAttribute("aria-label")),
                  steps: [...log.querySelectorAll(".step")].map((s) => [s.querySelector(".kind").dataset.tip,
                    s.querySelector(".subject").textContent, s.querySelector(".took").classList.contains("running")])} })()'''
        live.write_text(args["first"])
        page.keyboard.press("l")
        page.wait_for_function("document.querySelector('#log .log-steps')")
        NAMES = "[...document.querySelectorAll('#log .name, #log .step .subject')].filter((el) => el.checkVisibility()).map((el) => el.textContent)"
        out["summary"] = page.evaluate(NAMES)
        page.click("#log .stretch-head")
        live.write_text(args["said"])
        page.wait_for_function("document.querySelectorAll('#log .stretch').length === 2")
        out["said"] = page.evaluate(NAMES)
        CUT = "(() => { const el = document.querySelectorAll('#log .name')[1]; return [el.scrollHeight > el.clientHeight + 1, document.querySelectorAll('#log .said').length] })()"
        out["cut"] = page.evaluate(CUT)
        page.click("#log [data-level=everything]")
        out["whole"] = page.evaluate(CUT)
        page.click("#log [data-level=summary]")
        page.keyboard.press("Tab")  # the click gave the log the keys
        page.click("#log [data-level=steps]")
        out["first"] = page.evaluate(SHOWN)
        live.write_text(args["second"])
        page.wait_for_function("document.querySelectorAll('#log .step').length === 2")
        out["second"] = page.evaluate(SHOWN)
        page.keyboard.press("j")
        out["turn"] = page.evaluate(SHOWN)
        page.keyboard.press("j")
        page.keyboard.press("k")
        out["from_its_fold"] = page.evaluate(SHOWN)
        page.keyboard.press("k")
        out["back"] = page.evaluate(SHOWN)
        page.keyboard.press("j")
        out["newest_again"] = page.evaluate(SHOWN)
        # what it does now, in the right rail: a click opens the log on the turn under way, though a turn is picked
        out["now"] = page.inner_text("#now")
        page.keyboard.press("Escape")
        page.click("#now")
        page.wait_for_function("document.querySelector('#log.open .which > .now-line')")
        out["clicked"] = page.evaluate(SHOWN)["which"]
        page.emulate_media(reduced_motion="no-preference")
        out["moving"] = page.evaluate("document.getAnimations().map((a) => a.animationName).filter(Boolean)")
        page.emulate_media(reduced_motion="reduce")
        page.evaluate("document.querySelector('#t04 .turn-log').click()")
        out["button"] = page.evaluate(SHOWN)["which"]
        page.keyboard.press("k")
        out["edges"] = page.evaluate('[document.getElementById("log").getBoundingClientRect().left, document.querySelector(".question-rail").getBoundingClientRect().left]')
        live.write_text("window.liveCalls = null\n")  # as the Stop hook leaves it
        page.wait_for_function("!document.querySelector('#log .which > .now-line')")
        out["ended"] = page.evaluate(SHOWN)
        # a click there between turns, in the folded rail, where it stands by itself; then a turn begins: the log stays on the turn it shows
        page.keyboard.press("Escape")
        page.keyboard.press("Q")
        out["now_after"] = page.inner_text("#now")
        page.click("#now")
        live.write_text(args["second"])
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("window.liveCalls")
        page.wait_for_function("document.querySelector('#now > .now-line').checkVisibility()")
        out["begun"] = page.evaluate(SHOWN)["which"]
    elif scenario == "chats":
        # chat replies between two records: what names one in the log, and which folds of the question rail a reload keeps
        context, page = open_page(1400, 800)
        page.keyboard.press("j")
        page.keyboard.press("j")
        page.keyboard.press("l")
        out["log"] = page.text_content("#log .which")
        page.keyboard.press("l")
        page.click("#steps-planned > summary")
        page.click("#steps-now > summary")
        page.reload()
        out["folds"] = page.evaluate("Object.fromEntries([...document.querySelectorAll('.steps details')].map((d) => [d.id, d.open]))")
        file = Path(args["file"])
        file.write_text(file.read_text().replace('<section class="steps"', '<details id="new" open><summary>New</summary></details><section class="steps"'))
        page.reload()
        out["new"] = page.evaluate("document.querySelector('#new').open")
    elif scenario == "runs":
        # automatic chat turns folded into one row of the turns: what a click, the keys, a link and a reload do to it
        context, page = open_page(args["width"], 900)
        STANDS = '''(() => { const run = document.querySelector(".run"), at = document.querySelector("#turns-pane .fold-head.at")
          return {open: run.open, on: at ? "run" : document.querySelector(".blk.cur")?.id,
                  seen: [...run.querySelectorAll(".reply")].filter((r) => r.checkVisibility()).length,
                  held: run.querySelectorAll(".reply").length} })()'''
        def after(act):
            act()
            # a fold's toggle event comes in a frame after the one it opened in
            page.evaluate("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(done))))")
            return page.evaluate(STANDS)
        press = lambda *keys: lambda: [page.keyboard.press(key) for key in keys]
        out["click"] = [after(lambda: page.click(".run > summary")) for _ in range(2)]
        out["keys"] = [after(press(*keys)) for keys in (("g", "j", "j"), ("o",), ("j",), ("j",), ("j",), ("k", "k", "k", "O"))]
        out["followed"] = after(lambda: page.evaluate("(id) => document.querySelector(`#scroll-bar a[href='#${id}']`).click()", args["reply"]))
        file = Path(args["file"])
        file.write_text(args["grown"])
        out["reloaded"] = after(page.reload)
        out["wide"] = page.evaluate("document.documentElement.scrollWidth > innerWidth")
    elif scenario == "folds":
        context, page = open_page(args["width"], 1400)
        HEADS = [".said.more", ".past-list", "#steps-now", "#steps-planned"]
        ink = lambda head, part="": head.evaluate("(el, part) => getComputedStyle(part ? el.querySelector(part) : el).color", part)
        # the colours at rest and under the pointer, with no fade between them
        page.add_style_tag(content="*, *::before, *::after { transition: none !important }")
        accent = page.evaluate("getComputedStyle(document.querySelector('.qt')).color")
        out["heads"] = []
        for fold in HEADS:
            view(page, {".said.more": "turns", ".past-list": "question-rail"}.get(fold, "right-rail"))
            head = page.locator(f"{fold} > .fold-head")
            is_open = lambda: page.evaluate("(f) => document.querySelector(f).open", fold)
            page.mouse.move(0, 0)
            was = is_open()
            seen = {"says": " ".join(head.evaluate("(h) => [...h.children].filter((c) => !c.matches('.count')).map((c) => c.textContent.trim()).join(' ')").split()),
                    "ink": ink(head), "chevron": ink(head, ".chev"), "accent": accent, "marker": head.evaluate("(h) => getComputedStyle(h).listStyleType")}
            flat = head.evaluate("(h) => getComputedStyle(h.querySelector('.chev')).transform")
            box = head.bounding_box()
            page.mouse.click(box["x"] + box["width"] - 3, box["y"] + 6)
            seen["hover"], seen["opened"] = ink(head, ".chev"), is_open() != was
            seen["turned"] = head.evaluate("(h) => getComputedStyle(h.querySelector('.chev')).transform") != flat
            page.mouse.click(box["x"] + box["width"] - 3, box["y"] + 6)
            seen["closed"] = is_open() == was
            out["heads"].append(seen)
        page.reload()
        AT = '''(() => { const h = document.querySelector(".side .fold-head.at")
          return h ? [h.textContent.trim(), h.parentElement.open] : [document.querySelector("#open-questions .t-row.at")?.dataset.handle, null] })()'''
        out["tasks"] = []
        for key in ("]", "]", "o", "O", "o", "]", "[", "O", "]", "]", "]", "o", "O", "[", "[", "["):
            page.keyboard.press(key)
            out["tasks"].append(page.evaluate(AT))
        page.keyboard.press("Escape")
        view(page, "turns")
        page.keyboard.press("g")
        TURNS = '''(() => { const said = document.querySelector("#turns-pane .fold-head.at")
          return [document.querySelector(".blk.cur")?.id.replace(/^t/, ""), said ? ["more", ...(said.parentElement.open ? ["open"] : [])] : []] })()'''
        out["turns"] = []
        for key in ("j", "j", "o", "O", "o", "j", "j", "j", "k"):
            page.keyboard.press(key)
            out["turns"].append(page.evaluate(TURNS))
        out["A"] = []
        hide = lambda: view(page, "turns") if args["width"] < 700 else page.keyboard.press("q")
        for hidden in (True, True, False):
            if hidden:
                hide()
            if not hidden:
                page.keyboard.press("o")
            page.keyboard.press("A")
            assert page.is_visible(".past-list > .fold-head"), "A leaves the list out of view"
            out["A"].append(page.evaluate(AT))
        # each column's mark for the head the keys are on, as the reader sees it
        LOOK = "(h) => [getComputedStyle(h).color, getComputedStyle(h).backgroundColor].join()"
        look = lambda fold: page.locator(f"{fold} > .fold-head").evaluate(LOOK)
        page.reload()
        page.mouse.move(0, 0)
        page.add_style_tag(content="*, *::before, *::after { transition: none !important }")
        folds = [".past-list", ".said.more"]
        page.keyboard.press("g")  # which leaves every turn
        rest = [look(fold) for fold in folds]
        page.keyboard.press("j")
        page.keyboard.press("j")
        marked = {folds[1]: look(folds[1])}
        page.keyboard.press("A")
        marked[folds[0]] = look(folds[0])
        out["marked"] = [marked[fold] != was for fold, was in zip(folds, rest)]
        # Tab from a fold's head to a control past it
        was = page.evaluate("document.querySelector('.past-list').open")
        page.focus(".past-list > .fold-head")
        phone = args["width"] < 700  # whose question rail does not fold: the control past the head is the review's
        page.focus("#open-questions [data-act=review]" if phone else "#fold-question-rail")
        page.keyboard.press("Enter")
        out["tabbed"] = [page.evaluate("document.querySelector('.past-list').open") == was,
                         page.is_visible("#review") if phone else page.evaluate("document.querySelector('.question-rail').classList.contains('folded')")]
    elif scenario == "message-hover":
        context, page = open_page(1400, 1400)
        page.add_style_tag(content="*, *::before, *::after { transition: none !important }")
        head = page.locator("#t04 .said.you > .fold-head")
        LOOK = "(h) => [h, ...h.children].filter((e) => e.checkVisibility({visibilityProperty: true})).map((e) => getComputedStyle(e).color + getComputedStyle(e).backgroundColor).join()"
        for state in ("open", "closed"):
            head.evaluate("(h, on) => { h.parentElement.open = on }", state == "open")
            page.mouse.move(0, 0)
            rest = head.evaluate(LOOK)
            head.hover()
            out[state] = head.evaluate(LOOK) != rest
    elif scenario == "now":
        # what the now line says of each live file at a moment, the page's clock set there, and where it stands
        context, page = open_page(args["width"], 800)
        out["between"], out["says"], out["over"] = page.is_visible("#now"), [], []
        for n, (at, doc) in enumerate(args["moments"]):
            page.clock.set_fixed_time(at)
            Path(args["live"]).write_text("window.liveCalls = " + json.dumps(doc | {"n": n}))
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # which looks at once
            page.wait_for_function("(n) => window.liveCalls?.n === n", arg=n)
            out["says"].append(page.inner_text("#now"))
            out["over"] += page.evaluate('''(() => { const edge = (el) => (el.closest(".question-rail, .right-rail") ?? document.body).getBoundingClientRect().right
              return [...document.querySelectorAll("#now, #now *, .steps *")].filter((el) => el.checkVisibility() && el.getBoundingClientRect().right > edge(el) + 1).map((el) => el.outerHTML) })()''')
        out["above"] = []
        for name, first in (("right-rail", ".steps .s-doing"), ("question-rail", "#open-questions")):
            view(page, name)
            out["above"].append(page.evaluate("(first) => ['#now', first].map((s) => document.querySelector(s).getBoundingClientRect().top)", first))
        page.set_viewport_size({"width": 1400, "height": 800})
        page.wait_for_selector(".s-live > #now", state="attached")  # which the page moves there once it hears of its new width
    elif scenario == "idle":
        # a page no turn is under way on moves nothing; once one is, what it does now is the first of the steps under way
        context, page = open_page(1280, 800)
        # the loads of the turn under way's calls, each a script the page adds to its head
        page.evaluate('''window.loads = 0; new MutationObserver((m) => m.forEach((r) => r.addedNodes.forEach((n) =>
          n.src?.includes("live-calls") && window.loads++))).observe(document.head, {childList: true})''')
        page.wait_for_timeout(5000)  # past two POLLs, inside an IDLE
        out["idle"] = page.evaluate("[[...document.querySelectorAll('.s-live, .s-doing')].filter((el) => el.checkVisibility()).map((el) => el.className), document.getAnimations().length, window.loads]")
        Path(args["live"]).write_text(args["calls"])
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # as a tab coming back into view
        page.wait_for_function("document.querySelector('.s-live').checkVisibility()")
        out["marked"] = page.evaluate("document.getAnimations().length")
    elif scenario == "phone":
        # a phone: an artefact opens from the right rail by a tap, a turn's tool calls by its button, which a tap on a
        # view's name leaves; and while the live hook's file is there, the page says a turn is running
        context = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True, reduced_motion="reduce")
        serve(context, default_root())
        page = context.new_page()
        page.goto(page_url)
        page.tap("#views [data-view=right-rail]")
        out["between"] = page.is_visible("#now")
        Path(args["live"]).write_text(args["calls"])
        page.wait_for_function("document.querySelector('#now > .now-line').checkVisibility()")
        out["now"] = page.inner_text("#now")
        with context.expect_page() as tab:
            page.tap("#artefacts a.artefact")
        out["opened"] = tab.value.url
        tab.value.close()
        page.tap("#views [data-view=turns]")
        page.tap("#t01 .turn-log")
        page.wait_for_function("document.querySelector('#log .which')")
        out["log"] = page.text_content("#log .which")
        page.tap("#views [data-view=turns]")
        out["left"] = not page.is_visible("#log") and page.is_visible("#turns-pane")

    elif scenario == "touch":
        # a phone in a hub's tab, driven by taps and swipes alone: what is in sight as a card is opened, answered, sent and left
        import http.server, threading
        handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=args["root"], **k)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            context = browser.new_context(viewport={"width": args["width"], "height": 633}, has_touch=True, is_mobile=True, reduced_motion="reduce")
            serve(context, default_root())
            page = context.new_page()
            page.goto(fresh(server.server_address[1], args["tab"]))
            page.add_style_tag(content="body { margin: 0 } iframe { display: block; border: 0; height: 100vh !important }")
            frame = page.frames[1]
            frame.wait_for_function("document.querySelector('#views b').textContent")
            devtools = context.new_cdp_session(page)

            # a finger up the middle of the screen, which scrolls down, until the scroll has run out: a tap before that only stops it
            def swipe():
                frame.evaluate("window.still = new Promise((done) => document.addEventListener('scrollend', done, {once: true, capture: true})); 0")
                touch = lambda kind, *at: devtools.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": args["width"] // 2, "y": y} for y in at]})
                touch("touchStart", 500)
                for y in range(480, 100, -20):
                    touch("touchMove", y)
                touch("touchEnd")
                frame.evaluate("still.then(() => 0)")

            # what of a selector's elements the reader can see and touch without scrolling: whole in the window, nothing over its middle
            def in_sight(selector):
                return frame.evaluate('''(selector) => [...document.querySelectorAll(selector)].filter((el) => {
                    const r = el.getBoundingClientRect()
                    return r.width && r.top >= 0 && r.left >= 0 && r.bottom <= innerHeight && r.right <= innerWidth
                      && el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)) })
                    .map((el) => ({text: el.textContent.trim(), size: Math.min(el.offsetWidth, el.offsetHeight)}))''', selector)

            VIEW = '''(() => ({shown: ["turns-pane", "open-questions", "right-rail"].filter((id) => document.getElementById(id).checkVisibility()),
              marked: [...document.querySelectorAll("#views [aria-pressed=true]")].map((b) => b.textContent.trim())}))()'''
            CLOSE = "#card-dialog [data-act=close]"
            CARD = "#q1 .card-foot"
            out["opens"] = frame.evaluate(VIEW)
            out["newest"] = frame.evaluate("(() => { const t = document.querySelector('.turns > .turn'); return [t.id, t.open, t.getBoundingClientRect().top < innerHeight / 2] })()")
            out["views"] = []
            for name in ("right-rail", "question-rail", "turns", "question-rail"):
                frame.tap(f"#views [data-view={name}]")
                out["views"].append(frame.evaluate(VIEW))
            # a card opened from a turn is left for that turn
            frame.tap("#views [data-view=turns]")
            frame.tap("#t01 > summary .hl")
            frame.tap("#turns-pane a[href='#q1']")
            frame.tap(CLOSE)
            out["left_for"] = frame.evaluate(VIEW)
            frame.tap("#turns-pane a[href='#q1']")
            out["close"] = [in_sight(CLOSE)]
            swipe()
            out["scrolled"] = frame.evaluate("document.getElementById('card-dialog').scrollTop")
            out["close"].append(in_sight(CLOSE))
            # the foot's words, each in sight, and what a tap on it did
            words = f"{CARD} .keys-row:not(.past-keys)"
            out["foot"] = [b["text"] for b in in_sight(f"{words} button")]
            out["dead"] = frame.evaluate("(row) => [...document.querySelector(row).children].filter((el) => el.checkVisibility() && !el.matches('button')).map((el) => el.textContent)", words)
            tap = lambda key: frame.tap(f"{words} [data-key={key}]")
            tap("w")
            out["wait"] = in_sight(f"{CARD} .staged")
            tap("u")
            out["cleared"] = in_sight(f"{CARD} .staged")
            frame.tap("#q1 tr[data-option=b]")
            out["picked"] = in_sight(f"{CARD} .staged")
            tap("n")
            page.keyboard.type("after Friday")
            tap("r")  # which keeps the note
            out["review"] = in_sight("#review .message") + in_sight("#review .key")
            out["close"].append(in_sight(CLOSE))
            frame.tap("#review [data-key=Escape]")
            out["back"] = in_sight(f"{CARD} .staged")
            frame.tap("#card-dialog .card-top [data-key='\\]']")
            out["next"] = frame.evaluate("document.querySelector('#card-dialog .card:not([hidden])').id")
            frame.evaluate("addEventListener('click', (e) => { if (e.target.matches('a.open')) { e.preventDefault(); window.went.push([e.target.href, e.shiftKey]) } }); window.went = []")
            frame.tap("#q2 .keys-row:not(.past-keys) [data-key=p]")
            page.keyboard.press("p")
            page.keyboard.press("P")
            out["went"] = frame.evaluate("window.went")
            frame.tap("#card-dialog .card-top [data-key='\\]']")
            frame.tap("#a1 [data-key=d]")
            out["done"] = in_sight("#a1 .staged")
            frame.tap("#a1 [data-key=r]")
            frame.tap("#review [data-key=Enter]")
            frame.wait_for_function("document.getElementById('card-dialog').hidden")
            out["sent"] = in_sight("#sent")
            out["sent_on"] = frame.evaluate(VIEW)
            frame.tap(".t-row:not(.past)[data-handle=A1] .t-h")  # answered and not sent, and left
            frame.tap(CLOSE)
            out["left"] = frame.evaluate("document.getElementById('card-dialog').hidden")
            frame.tap("#views [data-view=turns]")
            # the turn read last left them at their end; the wait keeps this scroll's end from passing for the swipe's
            frame.evaluate("new Promise((done) => { const p = document.getElementById('turns-pane'); p.addEventListener('scrollend', () => done(0), {once: true}); p.scrollTop = 0 })")
            swipe()
            TOP = "document.getElementById('turns-pane').scrollTop"
            out["turns_scrolled"] = frame.evaluate(TOP)
            # a turn that lands reloads the page while he is on the question rail
            frame.tap("#views [data-view=question-rail]")
            page.wait_for_function("window.saved.at(-1)?.sent.Q1")
            page.evaluate("window.kept = window.saved.at(-1)")
            frame.evaluate("window.before = true; location.reload()")
            page.wait_for_function("(() => { const w = document.querySelector('iframe').contentWindow; return !w.before && w.document.querySelector('#views b')?.textContent })()")
            frame = page.frames[1]
            out["reloaded"] = frame.evaluate(VIEW)
            frame.tap("#views [data-view=turns]")
            out["turns_kept"] = frame.evaluate(TOP)
            # the log is left by the bar's control to the newest turn too
            frame.tap("#t03 .turn-log")
            frame.wait_for_selector("#log .which")
            frame.tap(".bar .newest")
            out["log_left"] = not frame.is_visible("#log")
        finally:
            server.shutdown()

    elif scenario == "served":
        # each link clicked on a page opened alone, at each address, on a desktop and on a phone, and what it opened
        SCREENS = {"desktop": {"viewport": {"width": 1280, "height": 800}},
                   "phone": {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}}
        for address in args["addresses"]:
            for screen, options in SCREENS.items():
                context = browser.new_context(reduced_motion="reduce", **options)
                serve(context, default_root())
                for name, (shows, *before, link) in args["links"].items():
                    page = context.new_page()
                    page.goto(address)
                    click = page.tap if screen == "phone" else page.click
                    if screen == "phone":
                        click(f"#views [data-view={shows}]")
                    for selector in before:
                        click(selector)
                    if page.get_attribute(link, "target") == "_blank":
                        with context.expect_page() as tab:
                            click(link)
                        went = tab.value
                    else:
                        with page.expect_navigation():
                            click(link)
                        went = page
                    went.wait_for_load_state()
                    out.setdefault(f"{address} {screen}", {})[name] = [went.url, went.title() or went.inner_text("body")]
                    went.close()
                    page.close()
                context.close()
        context = browser.new_context(viewport={"width": 1280, "height": 800}, reduced_motion="reduce")
        context.grant_permissions(["clipboard-read", "clipboard-write"])
        serve(context, default_root())
        page = context.new_page()
        page.goto(args["addresses"][-1])
        page.focus("#artefacts a.artefact")
        page.evaluate("navigator.clipboard.writeText('')")
        page.keyboard.press("c")
        page.wait_for_function("navigator.clipboard.readText().then((t) => t !== '')")
        out["copied"] = page.evaluate("navigator.clipboard.readText()")
        # a hub tab as the page meets one: it defines wcCatch before it frames the page
        page.route("**/hub-tab", lambda route: route.fulfill(content_type="text/html", body=f'''<!doctype html>
            <script>window.wcCatch = () => {{}}</script><iframe src="{args["addresses"][0]}"></iframe>'''))
        page.goto(args["addresses"][0].split("/f/")[0] + "/hub-tab")
        page.wait_for_load_state()
        out["in the hub tab"] = page.frames[1].get_attribute("#artefacts a.artefact", "href")
    browser.close()
print(json.dumps(out))
"""


# A ticket link ahead of turn 04's artefacts, which no key counts: 1 still opens the first artefact.
TICKET = "- [The ticket](agent/tickets/session-page.md): what this round builds\n"


@pytest.fixture
def rendered(worked_example: Path, transcript: Path) -> tuple[Path, Path]:
    """The worked example's page written beside its records, and the repo root its links resolve
    from, which holds every artefact the records link and the ticket turn 04 links first."""
    root = worked_example.parents[2]
    newest = worked_example / "turns" / "04.md"
    newest.write_text(newest.read_text().replace("## Links\n\n", "## Links\n\n" + TICKET, 1))
    assert TICKET in newest.read_text(), "record 04 has no `## Links` to put the ticket in"
    for path in (*ARTEFACTS, "agent/tickets/session-page.md"):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(f"<title>{path}</title>")
    (worked_example / PAGE).write_text(render_session(worked_example, transcript))
    return worked_example / PAGE, root


def filler(number: int, questions: str = "") -> str:
    """A turn record that links nothing, tall enough that a few of them fill the pane."""
    details = "\n\n".join(f"Paragraph {n} of what turn {number} settled, long enough to wrap across the measure "
                          "once or twice at every width the hub shows the page at." for n in range(1, 7))
    return f"---\ndate: 2026-09-24\n---\n\n# Filler turn {number}: a turn that links nothing\n\n{questions}## Details\n\n{details}\n"


# A session waiting on the user for one item of each kind, a question with an option table and a to-do, whose turn
# links two artefacts.
WAITING = (
    "---\ndate: 2026-10-29\n---\n\n# Unity's lint baseline cleared\n\n"
    "## Questions\n\n- [Q1] **Force-push devops #4 and #5 now?** nobody has reviewed them\n"
    "  - (a) Push now\n    - Leads to: both PRs rebased\n    - Gives: #4 and #5 carry the rule today\n    - Costs: their old SHAs stop resolving\n"
    "  - (b) Wait for the first review\n\n"
    "## To do\n\n- [A1] **Review devops #3** at `4d7a3b8`\n\n"
    "## Links\n\n- [The six PR texts](agent/show/lint/texts.html): Q1 leans on them\n"
    "- [The stack's diff](agent/show/lint/diff.html): the six layers\n"
)


# A to-do whose recap holds, as indented lines under a list item, a table of rows each two or three
# long quoted sentences, wider than the card at any width, as session 5a7d9f07's A8 was; and a question
# whose recap holds a code block as wide, without a table.
SENTENCE = "the quoted skill text, which runs on as long as a sentence in a skill does"
WIDE_ROW = "| C2 | `mx/skills/session-page/test_page_in_a_browser.py:1316`: \"{s}\" | `claude/CLAUDE.md:105`: \"{s}, with no `Merge:` marker\" | \"{s}\" | keep CLAUDE.md's; {s} |"
WIDE_CARD = WAITING.replace("- [A1] **Review devops #3** at `4d7a3b8`\n", (
    "- [A1] **Say which rows you rule differently** the rest is fixed as the last column says\n"
    "  - Recap: every row quotes the skill text as it stands on master today\n"
    f"    - Two sentences that rule differently: {SENTENCE}, {SENTENCE}, {SENTENCE}\n"
    "    - | # | One side | The other side | Where else | I would |\n"
    "      | --- | --- | --- | --- | --- |\n"
    + "".join(f"      {WIDE_ROW.format(s=SENTENCE)}\n" for _ in range(3)))).replace(
    "  - (b) Wait for the first review\n", "  - (b) Wait for the first review\n  - Recap: the push, as one line that scrolls in its block\n"
    f"    ```\n    git push --force-with-lease {' '.join(f'origin/devops-{n}' for n in range(40))}\n    ```\n")


@pytest.fixture
def waiting_page(tmp_path: Path) -> Path:
    """WAITING's page, in a session directory of an agent repo, beside the artefacts it links."""
    return waiting(tmp_path, WAITING)


@pytest.fixture
def wide_card_page(tmp_path: Path) -> Path:
    return waiting(tmp_path, WIDE_CARD)


def waiting(tmp_path: Path, record: str) -> Path:
    directory = tmp_path / "agent" / "sessions" / SESSION
    (directory / "turns").mkdir(parents=True)
    (directory / "turns" / "01.md").write_text(record)
    for name in ("texts", "diff"):
        (tmp_path / "agent" / "show" / "lint").mkdir(parents=True, exist_ok=True)
        (tmp_path / "agent" / "show" / "lint" / f"{name}.html").write_text(f"<title>{name}</title>")
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("")
    with_write(transcript, "Write", directory / "turns" / "01.md")  # record 01 ends at 2026-09-23T01:36Z
    (directory / PAGE).write_text(render_session(directory, transcript))
    return directory / PAGE


@pytest.fixture
def long_session(rendered: tuple[Path, Path], transcript: Path) -> tuple[Path, Path]:
    """The worked example grown to twelve turns, with a first open question, Q7, long enough to fill
    the band's cap and two more waiting below it; and beside its page, the page rendered once a
    thirteenth turn has arrived."""
    page, _ = rendered
    directory = page.parent
    record = directory / "turns" / "04.md"
    sentence = "It replaces Q5, which assumed a chat reply worth reviewing."
    assert sentence in record.read_text()
    record.write_text(record.read_text().replace(sentence, " ".join([sentence] * 40), 1))
    asked = ("## Questions\n\n"
             "- [Q8] **Which width does the sheet open at?** The sidebar's.\n  - (a) The sidebar's. *my pick*\n  - (b) Any.\n"
             "- [Q9] **Does the band fold by default?** It does not.\n  - (a) It stays open. *my pick*\n  - (b) It folds.\n\n")
    for number in range(5, 13):
        (directory / "turns" / f"{number:02d}.md").write_text(filler(number, asked if number == 6 else ""))
    page.write_text(render_session(directory, transcript))
    (directory / "turns" / "13.md").write_text(filler(13))
    after = directory / "after.html"
    after.write_text(render_session(directory, transcript))
    (directory / "turns" / "13.md").unlink()
    return page, after


@pytest.fixture
def crowded(long_session: tuple[Path, Path], transcript: Path) -> Path:
    """The long session with eleven more questions waiting, Q10 to Q20, each long enough to fill the
    band on its own: fourteen rows, more than the band holds folded."""
    page, _ = long_session
    detail = " ".join(["A sentence of the question's detail, long enough to wrap across the measure."] * 12)
    asked = "## Questions\n\n" + "".join(
        f"- [Q{n}] **Question {n}, one of many waiting at once?** {detail}\n  - (a) Yes.\n  - (b) No.\n"
        for n in range(10, 21))
    (page.parent / "turns" / "12.md").write_text(filler(12, asked + "\n"))
    crowded = page.parent / "crowded.html"
    crowded.write_text(render_session(page.parent, transcript))
    return crowded


@pytest.fixture
def chatted(long_session: tuple[Path, Path], transcript: Path) -> Path:
    """Beside the long session's page, the page rendered once turn 13 and then a chat turn have
    arrived."""
    page, _ = long_session
    turns = page.parent / "turns"
    now = datetime.now(UTC)
    (turns / "13.md").write_text(filler(13))
    chat = chat_path(turns, now)
    chat.write_text(chat_record("A reply that ended a turn in the chat.", now))
    rendered = page.parent / "chatted.html"
    rendered.write_text(render_session(page.parent, transcript))
    (turns / "13.md").unlink()
    chat.unlink()
    return rendered


WIDE_TABLE = """| What runs | Where its key comes from | What it is billed as |
| --- | --- | --- |
| a script run by hand from a shell on the laptop, now and then | the environment the shell exports | usage of the account the key belongs to |
| a scheduled job on the server, once an hour | a file only the job's user can read | the same account's usage, every hour |
"""
BEFORE_TABLES = "A paragraph before the tables.\n\n" * 6  # tall enough that the tables start below their turn's rail
NARROW_TABLE = "| Key | Does |\n| --- | --- |\n| j | the next turn |\n"


@pytest.fixture
def tabled(rendered: tuple[Path, Path], transcript: Path) -> Path:
    """The worked example with a fifth turn whose Details hold a table too wide for the text's
    measure and a narrow one."""
    page, _ = rendered
    record = filler(5).replace("## Details\n\n", f"## Details\n\n{BEFORE_TABLES}{WIDE_TABLE}\n{NARROW_TABLE}\n", 1)
    (page.parent / "turns" / "05.md").write_text(record)
    page.write_text(render_session(page.parent, transcript))
    return page


@pytest.fixture
def chat_tabled(rendered: tuple[Path, Path], transcript: Path) -> Path:
    """The worked example with a chat turn after its turns, whose reply holds the same two tables."""
    page, _ = rendered
    now = datetime.now(UTC)
    chat_path(page.parent / "turns", now).write_text(
        chat_record(f"{BEFORE_TABLES}{WIDE_TABLE}\n{NARROW_TABLE}", now))
    page.write_text(render_session(page.parent, transcript))
    return page


def probe(page: Path, scenario: str, **args: object) -> dict:
    done = browsing.run(["probe", scenario, page.as_uri(), json.dumps(args)], code=PROBE, env=os.environ | {"PYTHONPATH": str(SHOW)})
    assert done.returncode == 0, f"probe: {done.stderr.strip()[-2000:]}"
    return json.loads(done.stdout)


@pytest.mark.starts_process
def test_the_chips_and_keys_work_in_a_browser(rendered: tuple[Path, Path]) -> None:
    """The newest turn, open, shows no chips and each collapsed turn shows its artefacts as chips;
    j and k walk the turns, marking the cursor's turn on the scroll bar (P5); 1 and 2 open the
    focused turn's first and second artefact, past the ticket file turn 04 links first, by clicking
    its link, and a number the turn has no artefact for opens nothing and says so. The key list
    names the keys this page added (P6). The title scrolls away with the turns.
    Ctrl held shows each control's key at it, until it is let go."""
    page, root = rendered
    seen = probe(page, "keys")
    assert seen["chips"] == [
        ["t04", []],
        ["t03", ["Round 2 as a hand-built session page"]],
        ["t02", ["The grid, the session page sketch and Q1 to Q3"]],
        ["t01", []],
    ]
    assert seen["walk"] == [[key, f"t{at}", f"t{at}"] for key, at in (("j", "04"), ("j", "04"), ("j", "03"), ("k", "04"), ("k", "04"))]
    url = lambda path: (root / path).as_uri()
    assert seen["opened"] == {"t04 1": url(ARTEFACTS[2]), "t04 2": url(ARTEFACTS[3]), "t03 1": url(ARTEFACTS[1])}
    assert seen["clicked"] == [str(root / ARTEFACTS[i]) for i in (2, 3, 1)]
    assert seen["toast"] == "turn 03 has no artefact 2"
    assert seen["copied"] == SESSION, "a click on the session id did not copy it whole"
    assert seen["title_scrolls"], "the title stays put while the turns scroll"
    for keys in ("N", "n", "t", "] [", "A", "q", "r", "c", "y", "Y", "M", "l", "m", "o O", "ctrl"):
        assert keys in seen["help"], f"the key list has no {keys}: {seen['help']}"
    assert {"?", "N", "r"} <= set(seen["held"]), f"Ctrl held shows each control's key at it: {seen['held']}"
    assert seen["let_go"] == 0


@pytest.mark.starts_process
def test_o_opens_one_more_level_and_O_closes_one_of_what_is_in_hand_or_of_the_whole_page(waiting_page: Path) -> None:
    """In hand: the turn the reader is on; an item of the question rail, whose level is its card; nothing, once Escape let go of it."""
    folded_page(waiting_page, "---\ndate: 2026-10-30\nanswered:\n  Q1: a\n---\n\n# Again\n\nIt is done.\n\n## Details\n\n- how it went\n")
    seen = probe(waiting_page, "detail", keys=["o", "o", "O", "O", "G", "o", "O", "O", "Escape", "o", "O", "]", "o", "O", "O", "A", "o", "]", "o", "O", "O", "Escape", "G", "End", "Escape", "o", "o"])
    turns, inner, beside = seen["count"]
    all_turns, everything, less, least, on, one, shut, _, let_go, again, _, item, card, no_card, still, _, listed, _, old, shut_card, shut_list, *_, after_scroll = seen["steps"]
    assert inner and beside > 1, "the page holds no second level, or no folds beside the turns"
    assert (len(all_turns["turns"]), all_turns["beside"]) == (turns, beside) and all_turns["inner"] < inner, all_turns
    assert (len(everything["turns"]), everything["inner"]) == (turns, inner), everything
    assert (len(less["turns"]), less["inner"], less["beside"]) == (turns, 0, beside), less
    assert (least["turns"], least["inner"], least["beside"]) == ([], 0, 0), least
    assert on["at"] == "t01" and one["turns"] == ["t01"] and one["beside"] == 0 and shut["turns"] == [], (on, one, shut)
    assert let_go["at"] is None and len(again["turns"]) == turns, (let_go, again)
    assert [step["card"] for step in (item, card, no_card, still)] == [None, "a1", None, None]
    assert (old["card"], shut_card["card"], listed["beside"], shut_card["beside"], shut_list["beside"]) == ("q1", None, 1, 1, 0), "an answered item, then the list it is in"
    assert (len(after_scroll["turns"]), after_scroll["inner"]) == (turns, inner), "what was let go after a scroll is not in hand again"
    assert card["turns"] == item["turns"] and still["turns"] == item["turns"], "with an item in hand the turns stay as they are"


@pytest.mark.starts_process
def test_o_opens_the_rest_of_a_turn_and_a_reload_keeps_it_open(rendered: tuple[Path, Path], transcript: Path) -> None:
    """The page reloads as each turn renders, which may be while the reader is in the notes."""
    page, _ = rendered
    (page.parent / "notes").mkdir()
    (page.parent / "notes" / "04.md").write_text("- what the round was written from\n")
    page.write_text(render_session(page.parent, transcript))
    assert probe(page, "more") == {"at first": False, "o": True, "reloaded": True, "O": False}


@pytest.mark.starts_process
def test_a_code_blocks_button_copies_its_code(rendered: tuple[Path, Path], transcript: Path) -> None:
    """A code block in the newest turn shows its copy button only once the pointer is in the
    block's top right corner, not anywhere over the code, and the button stays in that corner while
    a line too long for the block scrolls it sideways. A click copies the code short of the newline
    that ends it, so a pasted command waits for Enter, and says so."""
    page, _ = rendered
    record = page.parent / "turns" / "04.md"
    code = "make test BASE=master\nclaude --resume " + "x" * 200
    record.write_text(record.read_text().replace("## Details\n\n", f"## Details\n\n```sh\n{code}\n```\n\n", 1))
    page.write_text(render_session(page.parent, transcript))
    seen = probe(page, "copy-code")
    assert seen["hidden"] == "0" and seen["over_code"] == "0", f"the button shows outside the corner: {seen}"
    assert seen["in_corner"] == "1", "the pointer in the corner does not show the button"
    assert seen["scrolled"] > 0, "the long line does not scroll the block, so the check proves nothing"
    assert not seen["moved"], "the button scrolled with the code"
    right, top = seen["corner"]
    assert 0 < right < 20 and 0 < top < 20, f"the button is not in the block's top right corner: {seen['corner']}"
    assert seen["copied"] == code


@pytest.mark.starts_process
def test_a_turn_copies_as_its_markdown_by_its_button_and_by_y(rendered: tuple[Path, Path]) -> None:
    """A turn's copy button shows only while the pointer is on the turn, and a click copies the turn's record as
    written without opening the turn, the cursor going to it. y copies the newest turn's record while the cursor is on
    no turn, and the cursor's turn once it is on one; Y copies the whole session as one conversation and M the same
    with its metadata, as the two buttons under the title do. Each key says what it copied."""
    page, _ = rendered
    directory = page.parent
    record = lambda n: (directory / "turns" / f"{n}.md").read_text()
    seen = probe(page, "copy-turn")
    assert (seen["hidden"], seen["over_turn"]) == ("0", "1"), f"the button does not show on the turn alone: {seen}"
    assert seen["clicked"] == record("03") and seen["opened_by_click"] is False
    assert (seen["m_newest"], seen["m_toast"]) == (record("04"), "copied turn 04 as markdown")
    assert seen["m_cursor"] == record("02")
    plain, meta = seen["sources"]["session"], seen["sources"]["session-meta"]
    assert plain.startswith("# ") and "**Agent** · turn 04" in plain and plain != meta
    assert (seen["Y"], seen["M"]) == (plain, meta) and seen["buttons"] == {"session": plain, "session-meta": meta}
    assert (seen["Y_toast"], seen["M_toast"]) == ("copied the session as markdown", "copied the session as markdown, with its metadata")


@pytest.mark.starts_process
def test_c_copies_the_link_or_code_under_the_pointer(rendered: tuple[Path, Path], transcript: Path) -> None:
    """Every link and code span shows the key that copies it while the pointer is on it, and c copies
    it: a path written as code as the turn shows it, `:line` and all; other code, inline or a fenced
    block, as its text short of the newline that ends it; a URL as it is, the pointer on code inside
    its link too; a link to a file on this machine as that file's path. A link to a place on the page,
    or the pointer elsewhere, copies nothing and says so, and a link Tab focused takes the key
    without the pointer."""
    page, root = rendered
    record = page.parent / "turns" / "04.md"
    url = "https://example.org/a?b=1"
    block = "make test BASE=master\nmake check"
    details = (f"See `{ARTEFACTS[0]}:3`, run `make test-all`, read {url}, [`T-12`]({url}12), [the plan]({ARTEFACTS[1]}) and [turn 03](#t03).\n\n"
               f"```sh\n{block}\n```\n\n")
    record.write_text(record.read_text().replace("## Details\n\n", f"## Details\n\n{details}", 1))
    page.write_text(render_session(page.parent, transcript))
    expected = {
        "#t04 a.path": f"{ARTEFACTS[0]}:3",
        '#t04 code:text-is("make test-all")': "make test-all",
        f'#t04 a:text-is("{url}")': url,
        '#t04 a code:text-is("T-12")': f"{url}12",
        '#t04 a:text-is("the plan")': str(root / ARTEFACTS[1]),
        "#t04 .code pre": block,
    }
    seen = probe(page, "copy-under-pointer", targets=list(expected), in_page='#t04 a:text-is("turn 03")')
    assert seen["hovered"] == {target: ["c copy", text] for target, text in expected.items()}
    assert seen["hint_in_page"] is None and seen["toast_in_page"] == "no link or code under the pointer"
    assert seen["hint_away"] is None, "the hint stayed after the pointer left"
    assert seen["toast"] == "no link or code under the pointer"
    assert seen["copied_focused"] == f"{ARTEFACTS[0]}:3"


@pytest.mark.starts_process
def test_a_reload_with_a_turn_added_keeps_the_readers_place(long_session: tuple[Path, Path]) -> None:
    """P1, P2, P3, P5: the reader follows a link to turn 03, which leaves #t03 in the
    address, opens turn 05 and scrolls on with the wheel, which marks the turn at the top of the
    pane on the scroll bar. A reload with turn 13 added leaves them on the same block at the same
    offset, with the same turns open and the new one open as rendered, not on turn 03. The control
    is marked until turn 13 has been in view, and n takes the reader to it. A page opened with #t03
    in its address reveals turn 03."""
    page, after = long_session
    seen = probe(page, "reload", file=str(page), after=str(after), wheel=900)
    assert seen["hash"] == "#t03"
    before = seen["before"]
    assert not (before["anchor"] == "t03" and abs(before["into"]) < 20), f"the wheel left the reader on turn 03's top: {before}"
    assert before["anchor"].startswith("t") and before["tick"] == before["anchor"], f"P5: the scroll bar marks {before['tick']}"
    assert seen["control_before"]["fresh"] is False
    now = seen["after"]
    assert seen["hash_after"] == "#t03", "the reload dropped the fragment, so the check proves nothing about it"
    assert now["anchor"] == before["anchor"] and abs(now["into"] - before["into"]) <= 3, f"P1: {before} became {now}"
    assert sorted(now["open"]) == sorted([*before["open"], "t13"]), f"P1: open {before['open']} became {now['open']}"
    assert now["cur"] == before["cur"]
    assert seen["control_after"]["fresh"] is True and "13" in seen["control_after"]["text"], f"P3: {seen['control_after']}"
    assert seen["control_short_of_it"]["fresh"] is True, "P3: the control was cleared before turn 13 was in view"
    newest = seen["newest"]
    assert newest["anchor"] == "t13" and abs(newest["into"]) <= 7 and "t13" in newest["open"], f"n: {newest}"
    assert newest["control"]["fresh"] is False, "P3: turn 13 is in view and the control is still marked"
    arrived = seen["arrived"]
    assert arrived["anchor"] == "t03" and abs(arrived["into"]) <= 7 and "t03" in arrived["open"], f"P2: {arrived}"


@pytest.mark.starts_process
def test_a_reader_caught_up_follows_a_new_turn_and_one_reading_back_stays(
    long_session: tuple[Path, Path], chatted: Path
) -> None:
    """A reader scrolled into the newest turn, turn 12, is caught up: a reload with turn 13 added
    takes them to the top, onto turn 13, and leaves nothing marked. A reader further back when a
    chat turn arrives stays on the block they were reading, the control marked and naming the turn
    by its time, and n takes them to it."""
    page, after = long_session
    seen = probe(page, "follow", file=str(page), after=str(after), chatted=str(chatted))
    assert seen["caught_up"]["anchor"] == "t12" and seen["caught_up"]["scrollTop"] > 0, seen["caught_up"]
    followed = seen["followed"]
    assert followed["anchor"] == "t13" and followed["scrollTop"] <= 1, f"the caught-up reader stayed: {followed}"
    assert followed["control"]["fresh"] is False, followed
    back, stayed = seen["back"], seen["stayed"]
    assert back["anchor"] not in ("t13", "t12"), f"the wheel left the newest turns in view: {back}"
    assert stayed["anchor"] == back["anchor"] and abs(stayed["into"] - back["into"]) <= 3, f"{back} became {stayed}"
    assert stayed["control"]["fresh"] is True and stayed["newest"] in stayed["control"]["text"], stayed["control"]
    newest = seen["newest"]
    assert newest["anchor"].startswith("chat-") and abs(newest["into"]) <= 7, f"n: {newest}"
    assert newest["control"]["fresh"] is False, newest


@pytest.mark.starts_process
def test_t_and_a_turns_number_go_to_that_turn(long_session: tuple[Path, Path]) -> None:
    """P6 on a page of twelve turns: t12 and t05 go at once, t9 too since no number extends 9, t1
    waits, as 10 to 12 extend it, until Enter goes to turn 01; t00 names no turn and goes nowhere.
    Each turn it goes to opens."""
    page, _ = long_session
    seen = probe(page, "number")["typed"]
    for keys, turn in (("t 1 2", "t12"), ("t 0 5", "t05"), ("t 9", "t09")):
        assert seen[keys]["cur"] == turn and turn in seen[keys]["open"], f"{keys}: {seen[keys]}"
        assert seen[keys]["anchor"] == turn or seen[keys]["scrollTop"] > 0, f"{keys} did not scroll to {turn}: {seen[keys]}"
    assert seen["t 1"]["cur"] == "t09" and seen["t 1"]["toast"] == "turn 1…", seen["t 1"]
    assert seen["Enter"]["cur"] == "t01" and "t01" in seen["Enter"]["open"], seen["Enter"]
    assert seen["t 0 0"]["cur"] == "t01" and seen["t 0 0"]["toast"] == "no turn 00", seen["t 0 0"]


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (WIDTHS[0], WIDTHS[-1]))
def test_a_press_on_a_turns_time_opens_what_the_turn_took(rendered: tuple[Path, Path], width: int) -> None:
    """A press on a turn's time opens its card, which says the size of what the user sent, inside the window at any width,
    and leaves the turn as it was; the next press puts it away, on the time or elsewhere, and m does both."""
    page, _ = rendered
    seen = probe(page, "turn_card", width=width)
    assert re.search(r"your \d+ messages\s+[\d.]+ k?B\s+≈[\d,]+ tokens", seen["card"]), seen
    assert seen["open"] and seen["box"]["left"] >= 0 and seen["box"]["right"] <= width and seen["shown"] == [0, 1, 0, 1, 0], seen


@pytest.mark.starts_process
@pytest.mark.parametrize("width", [1048, 1400, 1648, 2000, 2208, 2560])
def test_the_questions_get_the_room_the_turns_leave(width: int) -> None:
    """the-session-page-gives-its-questions-the-room: no empty band between the turns and the questions at the widths of the hub at
    1400, 2000 and 2560 px, its rail open and closed; no word of a table in an answer broken; a one-word answer as low as its lines."""
    here = Context(SESSION)
    here.turn("What does it cost?", "A table.")
    here.found(1, ("What does each vendor charge?", "| Vendor | Models | Price step |\n| --- | --- | --- |\n" + "".join(
        f"| {vendor} | {models} | {step} |\n" for vendor, models, step in (
            ("Anthropic", "Haiku 5.5, the one exception", "Five times the price above 100k"),
            ("Google", "Gemini 3.1 Pro, older", "Above 200k, input goes from 2 to 4 dollars per million and output from 12 to 18")))))
    here.chat("Go on.", "ok")
    seen = probe(here.render(), "room", width=width)
    assert seen["tasks"]["left"] - seen["text"]["right"] <= 51, f"an empty band beside the scroll bar, which is 40 px: {seen}"
    assert seen["tasks"]["right"] - seen["tasks"]["left"] >= 479 and not seen["sideways"], seen
    assert seen["words"] == [["Anthropic", 1], ["Google", 1]]
    assert seen["ok"] <= 3.5 * seen["line"], f"two lines of text and their air: {seen}"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", WIDTHS)
def test_the_panes_hold_at_every_width(long_session: tuple[Path, Path], width: int) -> None:
    """P3, P7 and what-waits-on-you-rethought's layout, at each width the hub shows the page at: the
    window never scrolls and no pane shows a scrollbar. Where three columns fit, the turns, the question rail
    and the right rail sit side by side, each full height; narrower, the question rail sits over the right rail
    right of the turns; on a phone the page opens on the turns alone, the names of all three over them.
    The control to the newest turn is in view with the pane at either end, and no row of the question rail changes height when it takes the focus."""
    page, _ = long_session
    seen = probe(page, "layout", width=width)
    assert seen["window"] == [0, 0, 0, 0], f"P7: the window scrolled: {seen['window']}"
    assert seen["scrollbars"] == [], f"P7: these show a scrollbar: {seen['scrollbars']}"
    assert seen["pane_at_end"], "the turns never scrolled to their end"
    assert seen["control_top"] and seen["control_top"]["inView"], f"P3 at the top: {seen['control_top']}"
    assert seen["control_bottom"] and seen["control_bottom"]["inView"], f"P3 at the bottom: {seen['control_bottom']}"
    assert seen["row_heights_focused"] == seen["row_heights"] and max(seen["row_heights"]) > 0, "a row changed height as it took the focus"
    if width > 704:
        folded, shown = seen["folded"], seen["shown"]
        assert not folded["list"] and folded["head"] and not seen["folded_reloaded"]["list"], "q folds the question rail to its head, and a reload keeps it"
        assert shown["list"], "the chevron shows the question rail again"
        if width < 1180:
            assert folded["column"] < shown["column"], "folded, the question rail gives the right rail its room"
    for moment in ("top", "bottom"):
        at = seen[moment]
        tasks, pane, column = at["tasks"], at["pane"], at["column"]
        assert at["firstTurnBorder"] == "0px", "the first turn draws a rule under the title's"
        assert pane["shown"] and pane["bottom"] >= at["height"] - 1, f"{moment}: {at}"
        if width >= 1180:
            assert pane["right"] <= tasks["left"] + 1 and tasks["right"] <= column["left"] + 1, f"{moment}: three columns: {at}"
            assert tasks["bottom"] >= at["height"] - 1 and column["bottom"] >= at["height"] - 1 and not at["names"]["shown"], f"{moment}: {at}"
        elif width > 704:
            assert pane["right"] <= tasks["left"] + 1 and abs(tasks["left"] - column["left"]) < 2, f"{moment}: {at}"
            assert tasks["bottom"] <= column["top"] + 1 and column["bottom"] >= at["height"] - 1, f"{moment}: the question rail over the right rail: {at}"
        else:
            assert not tasks["shown"] and not column["shown"] and at["names"]["shown"], f"{moment}: the turns alone: {at}"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", WIDTHS)
def test_the_row_gone_to_is_in_view_and_its_card_opens_alone_in_a_crowded_question_rail(crowded: Path, width: int) -> None:
    """With fourteen questions waiting, each with a card longer than a screen, ] goes into the question rail
    on the first row and on through them: the sixth is in the rail's view, and o opens its
    card alone, holding the keys, its headline in view."""
    seen = probe(crowded, "crowded", width=width, presses=6)
    assert seen["row"]["inView"] and seen["row"]["rows"] == 1, seen["row"]
    assert (seen["id"], seen["shown"], seen["focused"]) == (seen["row"]["handle"].lower(), 1, True), seen
    assert seen["title"]["top"] >= 0 and seen["title"]["bottom"] <= seen["height"], f"out of view: {seen}"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("kind", ["record", "chat"])
def test_a_wide_table_spreads_past_the_text_and_stays_in_its_turn(
    kind: str, width: int, request: pytest.FixtureRequest
) -> None:
    """A table too wide for the text's measure spreads past the text rather than wrap its cells, as
    far as the room the turn has: never left of the turn's edge, where the current turn's mark runs,
    nor past the pane's. At a wide window with the question rail folded it fits on one line a row, having spread left of the text
    too, below its turn's rail. A narrow table stays at the text's start. A chat turn's reply lays its tables out the same
    as a turn record's Details."""
    if kind == "record":
        seen = probe(request.getfixturevalue("tabled"), "tables", width=width, folded=width == WIDTHS[0], turn="#t05", text=".turn-body .prose")
    else:
        seen = probe(request.getfixturevalue("chat_tabled"), "tables", width=width, folded=width == WIDTHS[0], turn=".turn.chat", text=".reply")
    (wide, narrow), turn, text, pane = seen["tables"], seen["turn"], seen["text"], seen["pane"]
    assert wide["left"] >= turn["left"] - 1, f"the table runs over the current turn's mark: {seen}"
    assert wide["right"] <= pane["right"] + 1, f"the table runs past the pane: {seen}"
    if width == WIDTHS[0]:
        assert not wide["wraps"] and wide["left"] < text["left"] - 1, f"the table did not spread past the text: {seen}"
    assert abs(narrow["left"] - text["left"]) <= 1, f"the narrow table left the text's start: {seen}"


FIGURE = "![a figure](figure.svg)\n"
BLOCKS = {"table": WIDE_TABLE, "code": "```\n" + "a line of code as wide as the pane, and wider " * 8 + "\n```\n", "figure": FIGURE}


@pytest.mark.starts_process
def test_no_table_code_block_or_figure_meets_its_turns_rail(rendered: tuple[Path, Path], transcript: Path, tmp_path: Path) -> None:
    """Whatever a turn's text is, none of a table, a code block and a figure after it overlaps the turn's
    rail, nor does the rail stand past its turn's end. Turn records and chat turns, each block after no text
    and after one to eight lines, on rails as tall as they get: a time and the context,
    one over the other but in a pane too narrow for the column."""
    page, _ = rendered
    turns = page.parent / "turns"
    (page.parent / "figure.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="300"><rect width="1600" height="300"/></svg>')
    start, entries = datetime(2026, 9, 24, tzinfo=UTC), []
    usage = {"input_tokens": 5, "cache_read_input_tokens": 123456, "cache_creation_input_tokens": 45678, "output_tokens": 12345}
    cases = [(kind, lines, block) for kind in ("record", "chat") for lines in (0, 1, 2, 4, 8) for block in BLOCKS.values()]
    for n, (kind, lines, block) in enumerate(cases):
        at = start + timedelta(minutes=10 * n)
        asked = [{"type": "user", "timestamp": (at + timedelta(minutes=m)).isoformat(), "message": {"role": "user", "content": f"message {n}.{m}"}} for m in (0, 1)]
        spent = {"type": "assistant", "timestamp": (at + timedelta(minutes=2)).isoformat(),
                 "message": {"id": f"m{n}", "role": "assistant", "content": [{"type": "text", "text": "done"}], "usage": usage}}
        entries += [*asked, spent]
        written = at + timedelta(minutes=3)
        text = "a line  \n" * lines + "\n" + block
        if kind == "chat":
            chat_path(turns, written).write_text(chat_record(text, written))
        else:
            (turns / f"{n + 5:02d}.md").write_text(f"---\ndate: 2026-09-24\nwritten: {written.isoformat()}\n---\n\n# A turn\n\n## Details\n\n{text}")
    spoken = tmp_path / "spoken.jsonl"
    spoken.write_text(transcript.read_text() + "".join(json.dumps(e) + "\n" for e in entries))
    page.write_text(render_session(page.parent, spoken))
    seen = probe(page, "rail", widths=(WIDTHS[0], 1400, 700, 530))
    for view in seen["views"]:
        assert view["blocks"] == len(cases) and view["figures"] == len(cases) / 3 and view["shortest"] > (30 if view["width"] > 544 else 0), f"not the turns or the rails meant: {view}"
        assert view["errors"] == []
        if view["width"] == WIDTHS[0]:
            assert view["spread"] and all(view["spread"]), f"a table beside its rail did not spread to the right: {view}"
    assert seen["met"] == []


READ_LINES = [f"def line_{n}(): return {n}\n" for n in range(1, 400)]  # far more than a step shows before "show all"


def worked(transcript: Path, out: Path) -> Path:
    """The worked example's transcript with turn 04's work: a Bash call, an Edit of a CSS file and a
    long Read of a Python file; and in turn 03 a thinking block that kept its text and one that did not."""
    def did(at: str, *blocks: dict) -> str:
        return json.dumps({"type": "assistant", "timestamp": at, "message": {"content": list(blocks)}})

    def came_back(at: str, id: str, text: str) -> str:
        return json.dumps({"type": "user", "timestamp": at, "message": {"content": [{"type": "tool_result", "tool_use_id": id, "content": text}]}})

    edit = {"file_path": "/repo/page.css", "old_string": ".bar { color: red; }", "new_string": ".bar { color: green; }"}
    lines = [
        did("2026-09-22T22:05:00Z", {"type": "thinking", "thinking": "", "signature": "x"}),
        did("2026-09-22T22:06:00Z", {"type": "thinking", "thinking": "The grid wants a leading word.", "signature": "x"}),
        did("2026-09-23T01:21:00Z", {"type": "tool_use", "id": "b", "name": "Bash", "input": {"command": "make test BASE=master", "description": "Run the suite"}}),
        came_back("2026-09-23T01:21:09Z", "b", "321 passed"),
        did("2026-09-23T01:22:00Z", {"type": "tool_use", "id": "e", "name": "Edit", "input": edit}),
        came_back("2026-09-23T01:22:01Z", "e", "The file /repo/page.css has been updated."),
        did("2026-09-23T01:23:00Z", {"type": "tool_use", "id": "r", "name": "Read", "input": {"file_path": "/repo/lines.py"}}),
        came_back("2026-09-23T01:23:01Z", "r", "".join(f"{n:6}→{line}" for n, line in enumerate(READ_LINES, start=1))),
    ]
    out.write_text(transcript.read_text() + "".join(line + "\n" for line in lines))
    return out


@pytest.mark.starts_process
def test_no_text_is_smaller_than_twelve_and_a_half_pixels(rendered: tuple[Path, Path], transcript: Path, tmp_path: Path) -> None:
    """A key's chip and a count's badge aside, whatever the page holds at a wide window and on a phone: its bar, its turns and
    the rails beside them, the cards with their option table, the log with its steps open, a tooltip."""
    page, _ = rendered
    record = page.parent / "turns" / "03.md"
    asked = WAITING.partition("## Questions\n\n")[2].partition("  - (b)")[0].replace("[Q1]", "[Q90]")
    record.write_text(record.read_text().replace("## Questions\n\n", "## Questions\n\n" + asked + "  - (b) Wait\n", 1))
    spoken = worked(transcript, tmp_path / "t.jsonl")
    usage = {"input_tokens": 5, "cache_read_input_tokens": 123456, "cache_creation_input_tokens": 45678, "output_tokens": 12345}
    spoken.write_text(spoken.read_text() + json.dumps({"type": "assistant", "timestamp": "2026-09-23T01:24:00Z", "message": {
        "id": "m", "role": "assistant", "content": [{"type": "text", "text": "done"}], "usage": usage}}) + "\n")
    write_page(read_session(page.parent, spoken), datetime.now())
    seen = probe(page, "small_text", widths=(WIDTHS[0], WIDTHS[-1]))
    for held in seen["held"]:
        assert {"when", "held", "th", "size", "label", "code"} <= set(held), f"not the page meant: {held}"
    assert seen["small"] == {}


@pytest.mark.starts_process
def test_the_log_opens_on_demand_on_the_focused_turns_tool_calls(rendered: tuple[Path, Path], transcript: Path, tmp_path: Path) -> None:
    """show-a-turns-tool-calls-on-demand: closed, the page shows no log and has loaded none of it. l
    opens the newest turn's calls in order, one line each, and the log follows j and k. A Bash call
    shows its command highlighted as shell, an Edit its old and new text as a diff highlighted by
    the file's extension, a long Read is cut short, and shows whole on
    demand. Thinking shows where the transcript kept its text. A call shows the bytes of the request it wrote and of the result it read, their tokens on hover. Esc
    closes it, the turn's own button opens it, l closes it."""
    page, _ = rendered
    write_page(read_session(page.parent, worked(transcript, tmp_path / "t.jsonl")), datetime.now())
    seen = probe(page, "log")
    assert seen["closed"] == {"open": False, "which": None, "steps": [], "loaded": False}
    newest = seen["newest"]
    assert newest["open"] and newest["loaded"] and newest["which"].startswith("04 "), newest
    assert [verb for verb, _ in newest["steps"][:1]] == ["wrote"], "the newest step on top: the Write of record 04"
    assert newest["steps"][1:] == [["read", "/repo/lines.py"], ["edited", "/repo/page.css"], ["ran", "Run the suite"]]
    assert seen["after_jjj"]["which"].startswith("03 ")
    assert [s for s in seen["after_jjj"]["steps"] if s[0] == "thinking"] == [["thinking", "The grid wants a leading word."]]
    bash, ran = seen["bash"]
    assert (bash["lang"], bash["text"], bash["lit"], ran["text"]) == ("bash", "make test BASE=master", True, "321 passed")
    assert seen["bash_size"] == [["#g-wrote", "65 B"], ["#g-read", "10 B"]], "the result it consumed and the request it produced, as compact JSON"
    assert seen["bash_tip"] == "the request it wrote: 65 bytes, ≈17 tokens\nthe result it read: 10 bytes, ≈3 tokens", "the detail, on hover"
    old, new, _ = seen["edit"]
    assert (old["cls"], old["lang"], old["text"], old["lit"]) == ("code del", "css", ".bar { color: red; }", True)
    assert (new["cls"], new["lang"], new["text"], new["lit"]) == ("code add", "css", ".bar { color: green; }", True)
    [read] = seen["read"]
    assert (read["lang"], read["more"]) == ("python", True) and read["text"].startswith("     1→" + READ_LINES[0])
    assert len(read["text"]) < len("".join(READ_LINES)) / 2
    assert seen["read_whole"] == len("".join(READ_LINES)) + 7 * len(READ_LINES)
    assert (seen["escaped"], seen["clicked"], seen["closed_again"]) == (False, True, False)


# what the model wrote and read, by the line its step shows: the tool, its request, its result, and the language each is coloured as
SEEN = {
    "compact JSON": ("Bash", {"command": "curl  -s 'x' | jq -c .\n", "description": "compact JSON"}, '{"a":1,"b":[true,null],"c":"\\u00e9 <b>&amp;"}\n', ["bash", "json"]),
    "JSON a line": ("Bash", {"command": "tail 'x'", "description": "JSON a line"}, '{"a": 1}\n{"a":   2}', ["bash", "json"]),
    "a diff": ("Bash", {"command": "git diff 'x'", "description": "a diff"}, "diff --git a/x b/x\n@@ -1 +1 @@\n-old\t \n+new  \n", ["bash", "diff"]),
    "a file printed": ("Bash", {"command": "sed -n '1,20p' x.py", "description": "a file printed"}, "\n\ndef f():\r\n    return '😀'  \n", ["bash", "python"]),
    "plain words": ("Bash", {"command": "make 'x'", "description": "plain words"}, "  <pre>12 passed</pre> &lt;\r\nin 3s \n\n", ["bash", ""]),
    "/r/numbered.py": ("Read", {"file_path": "/r/numbered.py"}, "".join(f"{n:6}\t{line}\n" for n, line in enumerate(['s = """one', "two <i>", '"""', "  return 1"] * 200, start=1)), ["python"]),
    "/r/tool": ("Read", {"file_path": "/r/tool"}, "     1→#!/usr/bin/env -S uv run python\n     2→import os", ["python"]),
    "a table": ("mcp__x__query", {"q": "a table", "deep": {"n": [1, 2]}}, '[ {"n":1} ]', ["json", "json"]),
}


@pytest.mark.starts_process
def test_the_log_shows_each_text_as_received_and_colours_it_when_the_highlighter_comes(
    rendered: tuple[Path, Path], transcript: Path, tmp_path: Path
) -> None:
    """Colour changes no character of a request or a result: numbers, spacing, line ends and entities stay as the model
    saw them, whatever the language. The log shows them with the highlighter's request unanswered, and its answer
    moves nothing, closes nothing and colours each by its file's extension or its own shape."""
    page, _ = rendered
    spoken, entries = tmp_path / "t.jsonl", []
    for n, (tool, asked, result, _) in enumerate(SEEN.values()):
        entry = lambda kind, block: json.dumps({"type": kind, "timestamp": f"2026-09-23T01:2{n}:00Z", "message": {"content": [block]}}) + "\n"
        entries += [entry("assistant", {"type": "tool_use", "id": f"s{n}", "name": tool, "input": asked}),
                    entry("user", {"type": "tool_result", "tool_use_id": f"s{n}", "content": result})]
    spoken.write_text(transcript.read_text() + "".join(entries))
    write_page(read_session(page.parent, spoken), datetime.now())
    seen = probe(page, "log_text", named=list(SEEN))
    held, answered = ({name: blocks for name, blocks in seen[when] if name in SEEN} for when in ("held", "answered"))
    assert set(held) == set(answered) == set(SEEN)
    for name, (tool, asked, result, langs) in SEEN.items():
        request = [] if tool == "Read" else [asked["command"] if tool == "Bash" else json.dumps(asked, separators=(",", ":"))]
        assert [b["text"] for b in held[name]] == [b["text"] for b in answered[name]] == [*request, result], name
        assert [b["lang"] for b in answered[name]] == langs, name
        assert [b["lit"] for b in answered[name]] == [bool(lang) for lang in langs] and not any(b["lit"] for b in held[name]), name
        assert [b["box"] for b in held[name]] == [b["box"] for b in answered[name]], f"{name} moved as its colours came"
    assert seen["scrolled"] == [120, 120]


def png(width: int, height: int) -> bytes:
    """A PNG of one colour."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + bytes([170, 90, 60]) * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


@pytest.mark.starts_process
@pytest.mark.parametrize("width", [1280, WIDTHS[-1]])
def test_the_page_is_whole_with_every_outside_request_unanswered(rendered: tuple[Path, Path], transcript: Path, tmp_path: Path, width: int) -> None:
    """Both rails are there, the log opens, and the page's own faces are loaded, the italic a drawn one."""
    page, _ = rendered
    write_page(read_session(page.parent, worked(transcript, tmp_path / "t.jsonl")), datetime.now())
    seen = probe(page, "unanswered", width=width, tasks=QUESTIONS,
                 faces=["400 17px Newsreader", "600 17px Newsreader", "italic 400 17px Newsreader", "400 12px IBM Plex Mono", "500 12px IBM Plex Mono"])
    assert seen["tasks"] and seen["links"] == 4
    serif, mono = "400 600", ("400", "500")
    assert seen["faces"] == [[["normal", serif, "loaded"]], [["normal", serif, "loaded"]], [["italic", serif, "loaded"]],
                             *([["normal", weight, "loaded"]] for weight in mono)]


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (1400, 530))
def test_an_image_the_model_saw_shows_small_in_the_log_and_opens_whole(
    rendered: tuple[Path, Path], transcript: Path, tmp_path: Path, width: int
) -> None:
    """An image a tool result holds shows in its step, small and inside the log, in place of the line that stands in for it, and a
    click opens it whole. Until its step is opened, none of it is loaded."""
    page, _ = rendered
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(png(1600, 1000)).decode()}}
    read = {"type": "tool_use", "id": "i", "name": "Read", "input": {"file_path": "/repo/shot.png"}}
    spoken = tmp_path / "t.jsonl"
    spoken.write_text(transcript.read_text() + "".join(json.dumps({"type": kind, "timestamp": "2026-09-23T01:21:00Z", "message": {"content": [block]}}) + "\n" for kind, block in (
        ("assistant", read), ("user", {"type": "tool_result", "tool_use_id": "i", "content": [{"type": "text", "text": "the page"}, image]}))))
    write_page(read_session(page.parent, spoken), datetime.now())
    seen = probe(page, "log_image", width=width)
    assert (seen["loaded_closed"], seen["loaded_open"]) == ([], 1)
    assert seen["shown"]["whole"] == [1600, 1000] and seen["shown"]["height"] < 250 and seen["shown"]["inside"], seen
    assert seen["shown"]["text"] == ["the page"]
    assert seen["opened"] == [1600, 1000]


@pytest.mark.starts_process
def test_the_log_shows_the_turn_under_way_as_its_calls_come_in(rendered: tuple[Path, Path], transcript: Path, tmp_path: Path) -> None:
    """With no turn picked, the open log shows the turn under way's calls, a running one's time
    still moving, and a call the live hook adds shows without a reload. A picked turn shows its own; k on the newest
    turn goes on to the turn under way, j back, and the head holds no button for either, nor one to close it; once
    the turn ends, the log falls back. A click on what the agent does now, in the right rail, opens the log on
    the turn under way, from the question rail's left edge."""
    page, _ = rendered
    (page.parent / "plan").write_text("doing Measure the page | job a subagent\n")
    write_page(read_session(page.parent, worked(transcript, tmp_path / "t.jsonl")), datetime.now())
    at = datetime.now(UTC).isoformat()

    def calls(*steps: tuple[str, str | None]) -> str:
        return PREFIX + json.dumps({"prompt": "make the log live", "steps": [
            {"kind": "command", "tool": "Bash", "verb": "ran", "subject": what, "input": {"command": what}, "output": "",
             "failed": False, "at": at, "done": done, "id": what} if done != "said" else
            {"kind": "said", "tool": "", "verb": "said", "subject": what, "input": {}, "output": what, "failed": False, "at": at, "done": None, "id": what}
            for what, done in steps]}) + "\n"

    long = "I run the tests, all of them. " * 20
    seen = probe(page, "live", live=str(page.parent / LIVE), first=calls(("make test", at)),
                 said=calls((long, "said"), ("make test", at), ("Next the checks.", "said")),
                 second=calls(("make test", at), ("make check", None)))
    assert seen["summary"] == ["make test"], "it opens at summary, a stretch the agent said nothing before named by its call"
    assert seen["said"] == ["Next the checks.", long, "make test"], "what it says next is a line at once, and the opened one stays open"
    assert (seen["cut"], seen["whole"]) == ([True, 0], [False, 0]), "the page cuts a line to two rows, and at everything shows a text of one line whole, once"
    assert re.fullmatch(r"make test\s+\S+…", seen["first"].pop("head")), "the head says what the agent does now and for how long, nothing else"
    assert seen["first"] == {"which": "make test", "buttons": ["summary", "steps", "everything"], "steps": [["ran", "make test", False]]}
    assert seen["second"]["steps"] == [["ran", "make check", True], ["ran", "make test", False]], "the newest on top"
    assert re.fullmatch(r"04\s+Round 3: the page is a container, and the spec gets a page of its own\s+9m 0s", seen["turn"]["head"]), "its number, headline and time"
    assert seen["from_its_fold"] == seen["turn"], "k on a fold in the newest turn goes to the turn's head"
    assert seen["turn"]["buttons"] == ["summary", "steps", "everything"]
    assert (seen["back"]["which"], seen["back"]["steps"]) == (seen["second"]["which"], seen["second"]["steps"]), "k on the newest turn goes on to the turn under way"
    assert seen["newest_again"]["which"] == seen["turn"]["which"], "and j goes back to the newest turn"
    assert seen["now"] == "make check"
    assert (seen["clicked"], seen["moving"]) == ("make check", []), "a click on the now line shows the turn under way, a turn picked or not"
    assert seen["button"] == seen["turn"]["which"], "a turn's button shows that turn, though the log is on the one under way"
    assert seen["edges"][0] == seen["edges"][1], "the open log covers both rails whole"
    assert seen["ended"]["which"] == seen["turn"]["which"] and seen["now_after"] == "Measure the page"
    assert seen["begun"] == seen["ended"]["which"], "a click there between turns asks for no turn to come"


# a step under way, more to come than the right rail shows, and two that landed
FOLDED_PLAN = ("doing The pump\n" + "".join(f"next Step {n}\n" for n in range(7)) + "done Merge the board fix | landed 2026-12-21 09:12\n"
               + "done Move the backups to keys that only add, with a prune that wants the key touched and says when | landed 2026-12-22 14:05\n")


NOTED = "Noted, and the second bank loads beside the old one."  # long enough to stand in the turns by itself


def folded_page(page: Path, second: str, reply: str = NOTED) -> list[str]:
    """Render `page` with a second record, two chat replies between it and the first, and FOLDED_PLAN. The replies' ids, the older first."""
    directory, transcript = page.parent, page.parents[3] / "transcript.jsonl"
    (directory / "turns" / "02.md").write_text(second)
    before = transcript.read_text()
    with_write(transcript, "Write", directory / "turns" / "02.md")
    transcript.write_text(before + transcript.read_text().removeprefix(before).replace("T01:36", "T01:46"))
    first, last = (t.written for t in read_session(directory, transcript).turns)
    ids = []
    for n in (1, 2):
        at = first + (last - first) * n / 3
        path = chat_path(directory / "turns", at)
        path.write_text(chat_record(reply, at))
        ids.append(path.stem)
    (directory / "plan").write_text(FOLDED_PLAN)
    page.write_text(render_session(directory, transcript))
    return ids


@pytest.mark.starts_process
def test_the_log_names_a_chat_turn_by_its_first_line_and_a_reload_keeps_each_fold(waiting_page: Path) -> None:
    folded_page(waiting_page, filler(2))
    seen = probe(waiting_page, "chats", file=str(waiting_page))
    assert seen["folds"] == {"steps-now": False, "steps-planned": True, "steps-planned-more": False}, "each fold as the reader left it"
    assert seen["new"], "a fold the reader has not met is as the page was rendered"
    assert seen["log"] == NOTED, "the log's head names a chat turn by its first line"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", [1400, 530])
def test_every_fold_is_one_kind_of_row_that_its_columns_keys_stop_at_and_open(waiting_page: Path, width: int) -> None:
    """the-page-says-now-and-next-and-loses-the-look-list, max on the third round: a turn's more, his answers and the agent's
    steps. Each head opens at a click anywhere along its row and
    answers the pointer; ] walks the answers' head after the items and then the heads of the steps in sight, and j the turns', o opens
    and O closes the one the keys are on; A goes to the answers from anywhere."""
    older, newer = folded_page(waiting_page, "---\ndate: 2026-10-30\nanswered:\n  Q1: a\n---\n\n# Again\n\nIt is done.\n\n## Details\n\n- how it went\n")
    seen = probe(waiting_page, "folds", width=width)
    names = ["more", "your answers 1", "now 1", "planned 7"]
    assert [head["says"] for head in seen["heads"]] == names, seen["heads"]
    for head in seen["heads"]:
        assert head["opened"] and head["closed"] and head["hover"] == head["accent"] != head["ink"], head
        assert head["chevron"] == head["ink"] and head["turned"] and head["marker"] == "none", head
    tasks = seen["tasks"]
    assert tasks[:5] == [["A1", None], ["your answers 1", False], ["your answers 1", True], ["your answers 1", False], ["your answers 1", True]], "after the items, and o, O, o"
    assert tasks[5][0] == "Q1" and tasks[6:8] == [["your answers 1", True], ["your answers 1", False]], "into what it holds, back, and closed"
    if width == 1400:
        assert tasks[8:13] == [["now1", True], ["planned7", False], ["planned7", False], ["planned7", True], ["planned7", False]], "on into the right rail, whose last head is the last stop"
        assert tasks[13:] == [["now1", True], ["your answers 1", False], ["A1", None]]
    else:
        assert tasks[8:12] == [["your answers 1", False]] * 3 + [["your answers 1", True]], "a head out of sight is no stop"
    assert seen["turns"] == [["02", []], ["02", ["more"]], ["02", ["more", "open"]], ["02", ["more"]], ["02", ["more", "open"]], [newer, []], [older, []], ["01", []], [older, []]]
    assert seen["A"] == [["your answers 1", False], ["your answers 1", False], ["your answers 1", True]], "it goes to the list, out of view or in it, and leaves it open or closed"
    assert seen["marked"] == [True] * 2, "a head the keys are on looks unlike itself without them, in each column"
    assert seen["tabbed"] == [True, True], "Enter on a control Tab came to from a fold's head is the control's"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", [1400, 530])
def test_a_run_of_automatic_replies_opens_at_a_click_a_key_or_a_link_to_one_of_them(waiting_page: Path, width: int) -> None:
    """Open, j walks into it, and a reload keeps it as it was."""
    older, newer = folded_page(waiting_page, "---\ndate: 2026-10-30\n---\n\n# Again\n\nIt is done.\n", "ok")
    directory, transcript = waiting_page.parent, waiting_page.parents[3] / "transcript.jsonl"
    at = max(chat.written for chat in read_session(directory, transcript).chats) + timedelta(seconds=1)
    chat_path(directory / "turns", at).write_text(chat_record("ok", at))
    grown = render_session(directory, transcript)
    seen = probe(waiting_page, "runs", width=width, reply=older, file=str(waiting_page), grown=grown)
    assert [(s["open"], s["seen"], s["on"]) for s in seen["click"]] == [(True, 2, "run"), (False, 0, "run")]
    assert [(s["open"], s["on"]) for s in seen["keys"]] == [
        (False, "run"), (True, "run"), (True, newer), (True, older), (True, "t01"), (False, "run")], seen["keys"]
    assert (seen["followed"]["open"], seen["followed"]["on"]) == (True, older)
    assert (seen["reloaded"]["open"], seen["reloaded"]["on"], seen["reloaded"]["held"]) == (True, older, 3), "with a newer reply in it"
    assert not seen["wide"]


@pytest.mark.starts_process
def test_the_head_of_a_message_answers_the_pointer_open_and_closed(rendered: tuple[Path, Path]) -> None:
    """What the user said wears the accent already, which is the ink other heads take under the pointer."""
    assert probe(rendered[0], "message-hover") == {"open": True, "closed": True}


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (1400, 700, 530))
def test_the_now_line_is_the_models_while_it_is_current_and_else_what_a_script_can_say(waiting_page: Path, width: int) -> None:
    """the-page-says-now-and-next-and-loses-the-look-list: between turns nothing stands there; while a turn runs, first of the
    steps under way, or over both rails on a phone, the
    model's line, until a step it did not see is two minutes old; then, and where no line came, the newest step; and
    where nothing has happened for minutes, as in a turn the user interrupted, that. Never more than twelve words, none of
    them the agent's own, and none past the rail's edge."""
    step = lambda at, done=None, **more: {"kind": "command", "tool": "Bash", "verb": "ran", "subject": "Run the suite", "input": {}, "output": "",
                                          "failed": False, "at": f"2026-12-24T10:{at}Z", "done": done and f"2026-12-24T10:{done}Z", **more}
    doc = lambda *steps, **more: {"prompt": "go", "heard": [{"at": "2026-12-24T10:00:00Z", "text": "go", "user": True}], "steps": steps, **more}
    line = {"now": {"line": "Making a failed upload try again", "asked": "2026-12-24T10:00:10Z"}}
    seen_step, unseen = step("00:09", "00:20"), step("01:00", "03:30", subject="Read the retry test")
    long = step("00:09", "00:10", subject=" ".join(["word"] * 20))
    edit = step("00:09", "00:10", kind="write", verb="edited", subject="/repo/src/upload.py")
    moments = [
        ("00:05", doc(), "Taking up your message"),
        ("00:15", doc(edit), "Edited upload.py"),
        ("00:15", doc(long), " ".join(["word"] * 12) + "…"),
        ("00:30", doc(seen_step, **line), "Making a failed upload try again"),
        ("00:30", doc(seen_step, now=line["now"] | {"line": " ".join(["word"] * 13)}), " ".join(["word"] * 12) + "…"),
        ("02:50", doc(seen_step, unseen, **line), "Making a failed upload try again"),
        ("03:10", doc(seen_step, unseen, **line), "Read the retry test"),
        ("09:40", doc(step("00:09"), **line), "Making a failed upload try again"),
        ("14:09", doc(step("00:09"), **line), "Running for 14m: Run the suite"),
        ("04:20", doc(seen_step, **line), "No new step for 4m, last: Run the suite"),
        # a call whose result never came, then a later one that came back: the first is not running
        ("32:00", doc(step("00:09"), step("20:00", "21:00", subject="Read the retry test")), "No new step for 11m, last: Read the retry test"),
        # one of a batch failed ahead of the other, which runs on
        ("14:10", doc(step("00:09"), step("00:10", "00:11", failed=True)), "Running for 13m: Run the suite"),
        ("00:15", doc(step("00:09", "00:10"), step("00:12", kind="said", verb="said", subject="Now the retry.")), "Run the suite"),
    ]
    (waiting_page.parent / "plan").write_text(FOLDED_PLAN)
    waiting_page.write_text(render_session(waiting_page.parent, waiting_page.parents[3] / "transcript.jsonl"))
    seen = probe(waiting_page, "now", width=width, live=str(waiting_page.parent / LIVE), moments=[[f"2026-12-24T10:{at}Z", d] for at, d, _ in moments])
    assert not seen["between"] and seen["over"] == []
    (now, turns), (over, tasks) = seen["above"]
    assert 0 <= now < turns and (over < tasks) == (width <= 704), seen["above"]
    for (at, _, expected), says in zip(moments, seen["says"], strict=True):
        assert says == expected, at


@pytest.mark.starts_process
def test_an_idle_page_moves_nothing_until_a_turn_is_under_way(rendered: tuple[Path, Path], transcript: Path) -> None:
    """An idle page costs next to no CPU: nothing on it moves.
    What the agent does now comes to stand first of the steps under way once a turn is under way."""
    page, _ = rendered
    plan = page.parent / "plan"
    plan.write_text(plan.read_text() + "doing  Measure the idle page\n")
    page.write_text(render_session(page.parent, transcript))
    seen = probe(page, "idle", live=str(page.parent / LIVE), calls=PREFIX + json.dumps({"prompt": "go", "steps": []}) + "\n")
    under_way, animations, loads = seen["idle"]
    assert under_way == ["s-doing"] and animations == 0, "the step under way stands still, alone, on an idle page"
    assert loads <= 1, "an idle page looks for a turn under way far less often than it follows one"
    assert seen["marked"] == 0, "a page coming into view sees at once that a turn is under way, and still nothing moves"


@pytest.mark.starts_process
def test_the_log_never_says_sixty_seconds(rendered: tuple[Path, Path], transcript: Path, tmp_path: Path) -> None:
    page, _ = rendered
    calls = []
    for name, ended in (("nearly one", "50:59.700"), ("nearly two", "51:59.700")):
        calls += [
            {"type": "assistant", "timestamp": "2026-09-23T01:50:00.000Z",
             "message": {"content": [{"type": "tool_use", "id": name, "name": "Bash", "input": {"command": name}}]}},
            {"type": "user", "timestamp": f"2026-09-23T01:{ended}Z",
             "message": {"content": [{"type": "tool_result", "tool_use_id": name, "content": "ok"}]}}]
    write_page(read_session(page.parent, appended(transcript, tmp_path / "long.jsonl", *calls)), datetime.now())
    took = probe(page, "log_keys", width=1400, walk=[["everything", "Tab o o"]])["everything"]["took"]
    assert {"1m 0s", "2m 0s"} <= {*took}, took


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (1400, 700, 530))
def test_the_log_shows_three_levels_and_takes_the_keys_to_walk_and_open_its_lines(
    rendered: tuple[Path, Path], transcript: Path, tmp_path: Path, width: int
) -> None:
    """the-page-says-now-and-next-and-loses-the-look-list: at summary, where it opens, a line per stretch of work, named by what
    the agent said before it, or by its first call where it said none, with what kind of steps it took; at
    steps a row per step under each; at everything what each step asked for and what came back, and what the agent said
    whole. One choice for the whole log, by the head's switch or by o and O with no line in hand, kept across a reload. Tab
    hands the keys to the log: j and k walk the lines, k past the first to the whole log, and o and O open and close the one
    in hand; Tab hands them back, and j moves the turns again. The reply the turn ended on is no stretch."""
    page, _ = rendered
    spoken = tmp_path / "t.jsonl"
    says = lambda at, text: json.dumps({"type": "assistant", "timestamp": f"2026-09-23T01:{at}Z", "message": {"content": [{"type": "text", "text": text}]}}) + "\n"
    spoken.write_text(worked(transcript, tmp_path / "w.jsonl").read_text() + says("21:29", "The page is found.\n\nIt is red.") + says("21:30", "Now I am making it green.")
                      + says("59:00", "It is green."))
    write_page(read_session(page.parent, spoken), datetime.now())
    seen = probe(page, "log_keys", width=width, walk=[
        ["tab", "Tab"], ["first", "j"], ["o", "o"], ["j", "j"], ["step", "o"], ["step shut", "O"], ["stretch shut", "O"],
        ["steps", "k o"], ["walked", "G"], ["everything", "g k o"], ["reloaded", "reload"],
        ["one less", "Tab O"], ["least", "O"], ["bottom", "G"], ["up", "k"], ["top", "G g"],
        ["some", "o k O"], ["part", "j o j o k k k o"], ["less", "O"], ["none", "O"], ["line", "Tab click:.stretch-head"], ["shut", "click:.stretch-head"], ["clicked", "click:[data-level=steps]"], ["back", "Tab j j j"]])
    stretches, calls = ["The page is found. It is red. Now I am making it green.", "Run the suite"], [str(page.parent.name) + "/turns/04.md", "/repo/lines.py", "/repo/page.css"]
    lines = lambda name: [line if "/turns/" not in line else calls[0] for line in seen[name]["lines"]]
    assert (seen["opened"]["level"], lines("opened"), seen["opened"]["said"]) == ("summary", stretches, []), "it opens at summary, the newest on top"
    assert seen["opened"]["did"] == [["2 files written", "1 file read or searched"], ["1 command run"]]
    assert (seen["tab"]["keyed"], seen["tab"]["cur"], seen["first"]["cur"]) == (True, [], stretches[:1])
    assert lines("o") == [stretches[0], *calls, stretches[1]], "o opens the stretch the keys are on, and no other"
    assert "/turns/04.md" in seen["j"]["cur"][0] and seen["j"]["details"] == 0 and seen["step"]["details"] == 1, "j goes on into it, and o opens a step"
    assert (seen["step shut"]["details"], seen["step shut"]["cur"]) == (0, seen["j"]["cur"])
    assert (lines("stretch shut"), seen["stretch shut"]["cur"]) == (stretches, stretches[:1]), "O closes the step, then the stretch it is in"
    assert (seen["steps"]["level"], lines("steps"), seen["steps"]["details"]) == ("steps", [stretches[0], *calls, stretches[1], "Run the suite"], 0)
    assert seen["steps"]["cur"] == [], "the keys stay on the whole log as its level changes"
    assert seen["walked"]["cur"] == ["Run the suite"]
    for name in ("everything", "reloaded"):
        assert (seen[name]["level"], seen[name]["details"]) == ("everything", 4), name
        assert seen[name]["said"] == ["The page is found.\n\nIt is red.", "Now I am making it green."], name
    assert (seen["one less"]["level"], seen["one less"]["details"], seen["least"]["level"], lines("least")) == ("steps", 0, "summary", stretches)
    assert [seen[name]["cur"] for name in ("bottom", "up", "top")] == [stretches[1:], stretches[:1], stretches[:1]], "G, k and g"
    assert (lines("line"), seen["line"]["cur"], seen["line"]["keyed"]) == (lines("o"), stretches[:1], True), "a click opens a line and takes the keys"
    assert lines("shut") == stretches
    assert lines("some") == stretches, "O closes what one line has open"
    assert (lines("part"), seen["part"]["details"]) == (lines("steps"), 1), "o opens what one line lacks, and closes nothing"
    assert (seen["less"]["level"], lines("less"), seen["less"]["details"]) == ("steps", lines("steps"), 0)
    assert (seen["none"]["level"], lines("none")) == ("summary", stretches)
    assert (seen["clicked"]["level"], seen["clicked"]["cur"]) == ("steps", stretches[:1]), "the keys stay on their line as the level changes"
    assert (seen["back"]["which"], seen["back"]["level"], seen["back"]["keyed"]) == ("03", "steps", False), "one choice for every turn"
    assert not [state["over"] for state in seen.values() if state["over"]], "a line leaves the window"


@pytest.mark.starts_process
def test_the_keys_stage_each_kind_of_item_and_the_review_shows_the_batch(waiting_page: Path) -> None:
    """work-through-what-waits-one-item-at-a-time#P2, #P4 and #P5, in the question rail of
    what-waits-on-you-rethought, on a page no hub frames: ] goes into the question rail, a letter picks and
    takes it back, d and x a to-do's, u clears; n a note that stays on the row it was opened on even
    with a ] typed in it, Esc in a note drops the edit; a reload keeps it all; o opens a card; r
    reviews the batch, and Enter copies it, since no hub sends it; Esc leaves the review, the dialog,
    then the question rail; n with no item in focus says so; and r from the turns opens the review in one key."""
    seen = probe(waiting_page, "stage")
    (into, picked, over, unpicked, taken, noted, todo, dismissed, done, cleared, redone, dropped,
     reloaded, review, copied, back, left, out, turns, no_item, reviewed) = (s for _, s in seen["steps"])
    assert [s["row"] for s in (into, picked, over, unpicked, taken, noted)] == ["Q1"] * 6 and into["inBand"], seen["steps"][:6]
    assert (picked["picked"], over["picked"], unpicked["picked"], taken["picked"]) == (["b"], ["a"], [], ["a"])
    assert noted["note"] == "Your note\nonly after Friday]", noted
    assert todo["row"] == "A1" and [s["act"] for s in (dismissed, done, cleared, redone)] == [["dismissed"], ["done"], [], ["done"]]
    assert dropped["row"] == "A1" and dropped["note"].startswith("Add a note"), "Esc kept the note it was to drop"
    assert reloaded["staged"] == ["Q1", "A1"] and reloaded["badge"] == "2", reloaded
    assert reloaded["card"] == "q1", reloaded
    batch = "Q1: a, only after Friday]\nA1: done"
    assert review["review"] == batch and seen["copied"] == batch, (review, seen["copied"])
    assert review["stays"] is None, review["stays"]
    assert back["review"] is None and back["card"] == "q1", back
    assert left["card"] is None and left["inBand"], left
    assert not out["inBand"] and not turns["inBand"], (out, turns)
    assert reviewed["review"] == batch, reviewed


@pytest.mark.starts_process
def test_in_a_hub_tab_the_staging_is_the_hubs_and_the_send_takes_the_lines_it_sent_off_the_tasks(waiting_page: Path) -> None:
    """#P2 and #P3 at the page's seam with the hub tab: what the hub kept is staged on load, a note on
    an item this render no longer shows among it; nothing goes before the review's Enter, which shows
    the batch with the box's words below it, as they stand when the box last changed; once the hub
    sent it, the lines it sent leave the question rail and the staging, and one it left out (A1's) stays
    staged; the question rail starts again at the first item still waiting, the keys in it. What an older page
    marked seen there goes nowhere."""
    staged = {"Q1": {"pick": "b", "note": "kept by the hub\nover two lines"}, "agent/show/old/fig.html": {"note": "the axis is off"}}
    kept = {"staged": staged, "seen": ["agent/show/lint/texts.html"], "sent": {}}
    seen = probe(waiting_page, "framed", root=str(waiting_page.parent), tab=hub_tab(waiting_page, kept), send=True, keys=["]", "]", "d", "r"])
    assert seen["loaded"]["picked"] == ["b"] and seen["loaded"]["note"] == "Your note\nkept by the hub\nover two lines", seen["loaded"]
    message = "Q1: b, kept by the hub\nover two lines\nA1: done\nagent/show/old/fig.html: the axis is off\n\nand go on"
    assert seen["typed"] == message[: -len(" on")] and seen["review"] == message and seen["before"] is None, seen
    assert seen["reviewing"] and not seen["reviewing_after"], "the hub's box reads whether the review is open to send what it shows"
    assert seen["stays"] == ["No longer on the page, sent too: agent/show/old/fig.html"], seen["stays"]
    assert seen["sent"] == "Q1: b, kept by the hub\nover two lines\nagent/show/old/fig.html: the axis is off\n\nand go on", seen["sent"]
    assert seen["saved"]["staged"] == {"A1": {"act": "done"}} and set(seen["saved"]["sent"]) == {"Q1"}, seen["saved"]
    after = seen["after"]
    assert (after["shown"], after["staged"], after["row"], after["badge"]) == (
        ["A1"], ["A1"], "A1", "1"), after
    assert after["inBand"] and after["scroll"] == 0, after
    assert seen["phones"] == [False, False], "the desk shows a phone's row over a card, or its note of what was sent"


@pytest.mark.starts_process
def test_what_was_staged_on_an_item_that_went_on_to_another_page_is_staged_there(waiting_page: Path, tmp_path: Path) -> None:
    """a-pickup-brings-what-was-left-open, its third round: an answer given on the page before reaches the session that holds
    the question now. A link to the question here leads to its card there."""
    directory, onward = waiting_page.parent, waiting_page.parent.with_name("b" * 8)
    (onward / "turns").mkdir(parents=True)
    (onward / "previous").write_text(f"{directory.name}\n")
    (onward / "turns" / "00.md").write_text("---\ndate: 2026-09-23\n---\n\n# Carried over\n\n## Questions\n\n- [Q1] **Which?**\n  - (a) one\n  - (b) two\n")
    waiting_page.write_text(render_session(directory, tmp_path / "transcript.jsonl"))
    kept = {"staged": {"Q1": {"pick": "b", "note": "and soon"}, "A1": {"act": "done"}}, "sent": {}}
    later = {"staged": {"Q1": {"act": "wait what"}, "A1": {"act": "done"}}, "sent": {}}
    newer, sent = ({onward.name: {"staged": staged, "sent": went, "said": {}}} for staged, went in (({"Q1": {"pick": "a"}}, {}), ({}, {"Q1": 1})))
    seen = probe(waiting_page, "framed", root=str(directory), tab=hub_tab(waiting_page, kept), went_on="#q1",
                 later=[[newer, later], [sent, later], [None, later]])
    assert seen["elsewhere"] == {onward.name: {"staged": {"Q1": {"pick": "b", "note": "and soon"}}, "sent": {}, "said": {}}}
    assert seen["saved"]["staged"] == {"A1": {"act": "done"}} and seen["loaded"]["staged"] == ["A1"], "what stayed here is staged here"
    assert seen["followed"] == f"{(onward / PAGE).as_uri()}#q1"
    assert seen["later"] == [[newer, "1"], [sent, "1"], [None, "2"]], "what is staged or sent there already is the newer, and what cannot go there stays"
    assert seen["alone"] == [{"A1": {"act": "done"}}, {"Q1": {"act": "wait what"}}]


@pytest.mark.starts_process
@pytest.mark.parametrize("kept", [None, {"staged": {"Q1": {"pick": "a"}}, "sent": {}}], ids=["nothing-staged-here", "a-newer-answer-here"])
def test_what_was_staged_before_the_handoff_is_staged_on_the_page_that_took_the_item_over(tmp_path: Path, kept: dict | None) -> None:
    """The hub closes a session's page as the session ends, so the page it hands over to is the only one open. Q1 was
    answered two sessions before, and the page in between, never opened, passed nothing on."""
    page = waiting(tmp_path, WAITING)
    directory, between, first = page.parent, page.parent.with_name("b" * 8), page.parent.with_name("c" * 8)
    (directory / "turns" / "01.md").rename(directory / "turns" / "00.md")
    (between / "turns").mkdir(parents=True)
    (between / "turns" / "00.md").write_text("---\ndate: 2026-09-23\n---\n\n# Carried over\n\n## Questions\n\n- [Q1] **Which?**\n  - (a) one\n  - (b) two\n")
    first.mkdir()
    (directory / "previous").write_text(f"{between.name}\n")
    (between / "previous").write_text(f"{first.name}\n")
    page.write_text(render_session(directory, tmp_path / "transcript.jsonl"))
    answer, other = {"pick": "b", "note": "and soon"}, {"act": "dismissed"}  # the first session's A1 is no to-do of the one between
    elsewhere = {between.name: {"staged": {"A1": {"act": "done"}, "Q9": {"note": "settled there"}}, "sent": {}, "said": {}},
                 first.name: {"staged": {"Q1": answer, "A1": other}, "sent": {}, "said": {}}}
    seen = probe(page, "framed", root=str(directory), tab=hub_tab(page, kept, elsewhere), brought=True)
    q1 = answer if kept is None else {"pick": "a"}
    assert seen["loaded"]["staged"] == ["Q1", "A1"] and seen["loaded"]["badge"] == "2", seen["loaded"]
    assert seen["saved"][-1]["staged"] == {"Q1": q1, "A1": {"act": "done"}}
    assert seen["batch"] == ("Q1: b, and soon" if kept is None else "Q1: a") + "\nA1: done"
    left = {name: doc["staged"] for name, doc in seen["elsewhere"].items()}
    assert left == {between.name: {"Q9": {"note": "settled there"}}, first.name: {"A1": other}}, "an older answer to Q1 left there would come back once the newer is cleared"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", [1400, 700, 530])
def test_the_list_of_earlier_sessions_opens_walks_copies_and_closes_by_key_and_says_so_to_the_hub(waiting_page: Path, tmp_path: Path, width: int) -> None:
    """what-a-new-session-is-told-of-earlier-ones: `e` or a click opens it, j and k walk it, Enter opens a session's page,
    y copies one, E all, i the ids, Esc closes it, all within the window; a reload under it leaves it open. What was done
    is kept with the staging, and what was staged stays."""
    directory = waiting_page.parent
    one, two = ({"id": f"{n}1111111-0000-4000-8000-000000000000", "title": f"Session {n}", "last": "2026-12-01T10:00+01:00", "line": f"What {n} came to.",
                 "why": f"Why {n} matters. " * 12, "page": f"/pages/{n}/index.html", "text": f"/pages/{n}/turns"} for n in "ab")
    (directory / "earlier.json").write_text(json.dumps({"sessions": [one, two]}))
    waiting_page.write_text(render_session(directory, tmp_path / "transcript.jsonl"))
    before = ["2026-12-01T10:00:00.000Z", "opened"]
    kept = {"staged": {"Q1": {"pick": "b"}}, "sent": {}, "earlier": [before]}
    seen = probe(waiting_page, "earlier", root=str(directory), tab=hub_tab(waiting_page, kept), width=width, uses=9, copying=["y", "i", "E"],
                 steps=["e", "j", "j", "y", "k", "i", "Enter", "Escape", "E", "click:#earlier-open", "click:.intro .v-title", "e", "r", "Escape", "e", "j"])
    opened, down, end, _, up, _, _, closed, _, clicked, away, _, review, _, _, _ = seen["steps"]
    assert (opened["open"], opened["at"], opened["focus"], opened["expanded"]) == (True, one["id"], one["id"], "true")
    assert (down["at"], end["at"], up["at"]) == (two["id"], two["id"], one["id"])
    assert not closed["open"] and closed["focus"] == "earlier-open" and clicked["open"] and not away["open"]
    assert review["reviewing"] and not review["open"], "the review's Enter sends the batch, not the reader to a session"
    assert all(step["inside"] and step["under"] and not step["sideways"] for step in seen["steps"] if step["open"])
    y, i, every = seen["copied"]
    assert two["id"] in y and one["id"] not in y and i == f"{one['id']}\n{two['id']}" and y in every and one["id"] in every
    assert seen["went"] == "file:///pages/a/index.html"
    assert seen["saved"]["earlier"][0] == before
    assert [use[1:] for use in seen["saved"]["earlier"][1:]] == [["opened"], ["copied", two["id"]], ["copied", "ids"], ["followed", one["id"]], ["copied", "all"],
                                                             ["opened"], ["opened"], ["opened"]]
    assert seen["saved"]["staged"] == {"Q1": {"pick": "b"}}
    assert (seen["reloaded"]["open"], seen["reloaded"]["at"], seen["reloaded"]["under"]) == (True, two["id"], True)
    assert seen["typed"] == "so e", "the reload took the keyboard from the hub's box"


@pytest.mark.starts_process
def test_an_item_is_among_the_answered_ones_as_it_is_sent_and_the_keys_step_on_to_them(waiting_page: Path, tmp_path: Path) -> None:
    """answered-questions-stay-browsable: the send moves Q1 to the answered items, with what was sent, before any
    render; ] past the last item that waits stops on their fold, which o opens; o on one opens the whole card, the pick marked,
    read-only: a letter, a click on an option and the note key stage nothing. In the dialog [ and ] step from card to card, and out to the fold between both.
    A1, replaced by A2, is not listed: the user gave it no answer."""
    directory = waiting_page.parent
    (directory / "turns" / "02.md").write_text("---\ndate: 2026-10-30\nsuperseded:\n  A1: A2\n---\n\n# Again\n\n## To do\n\n- [A2] **Review devops #4**\n- [A3] **Rotate the key**\n")
    (directory / "turns" / "03.md").write_text("---\ndate: 2026-10-30\nanswered:\n  A3: done\n---\n\n# Rotated\n")
    waiting_page.write_text(render_session(directory, tmp_path / "transcript.jsonl"))
    seen = probe(waiting_page, "framed", root=str(directory), tab=hub_tab(waiting_page, {"staged": {}, "sent": {}}), send=True,
                 keys=["]", "a", "n", "type:on Monday", "Enter", "r"],
                 then=["]", "]", "o", "]", "o", "b", "click:#q1 tr[data-option=b]", "n", "]", "[", "[", "[", "o"])
    sent, head, held, unfolded, onto, card, letter, click, note, beside, back, up, waits, a2 = seen["past"]
    listed = [["Q1", "a", "on Monday"], ["A3", "", ""]]
    assert (sent["listed"], sent["count"], sent["open"], sent["at"], sent["onHead"]) == (listed, "2", False, "A2", False), sent
    assert head == held and (head["at"], head["onHead"], head["open"]) == (None, True, False), "past the last item that waits stands the fold, closed until o"
    assert (unfolded["onHead"], unfolded["open"]) == (True, True), unfolded
    assert onto["at"] == "Q1" and onto["atPast"] and not onto["onHead"], onto
    assert (card["card"], card["readOnly"], card["chosen"], card["outcome"]) == ("q1", True, ["a"], "a · Push now, on Monday\n\nsent"), card
    assert (card["mark"], card["answerFirst"], a2["mark"]) == (True, True, False)
    assert card["keys"] == ["[ ] items Esc back"], card
    assert letter == click == note == back == card and seen["batch"] == "", (letter, click, note, back)
    assert (beside["card"], beside["readOnly"]) == ("a3", True), beside
    assert (up["card"], up["onHead"], waits["at"]) == (None, True, "A2"), "the fold's head stands between"
    assert (a2["card"], a2["readOnly"]) == ("a2", False), a2


@pytest.mark.starts_process
def test_a_change_in_another_browser_leaves_the_keys_on_the_answered_row_they_were_on(waiting_page: Path) -> None:
    """The next letter would otherwise stage an answer on an item that waits, which the reader was not on."""
    seen = probe(waiting_page, "framed", root=str(waiting_page.parent), tab=hub_tab(waiting_page, {"staged": {}, "sent": {}}), send=True,
                 keys=["]", "a", "r"], then=["]", "o", "]"], elsewhere_after={"staged": {"A1": {"act": "done"}}})
    assert seen["past"][-1]["at"] == "Q1" and seen["past"][-1]["atPast"], seen["past"]
    assert seen["told_after"]["at"] == "Q1" and seen["told_after"]["atPast"], seen["told_after"]


@pytest.mark.starts_process
def test_a_change_in_another_browser_leaves_the_keys_on_the_folds_head_and_closes_a_card_whose_item_went(waiting_page: Path) -> None:
    framed = lambda then, change: probe(waiting_page, "framed", root=str(waiting_page.parent), tab=hub_tab(waiting_page, {"staged": {}, "sent": {}}),
                                        send=True, keys=["]", "a", "r"], then=then, elsewhere_after=change)["told_after"]
    head = framed(["]"], {"staged": {"A1": {"act": "done"}}})
    assert (head["at"], head["onHead"]) == (None, True), head
    # A1 sent there as "wait what" is on no list until a turn says it again
    gone = framed(["o"], {"sent": {"Q1": 1e13, "A1": 1e13}, "said": {"Q1": {"pick": "a"}, "A1": {"act": "wait what"}}})
    assert (gone["card"], gone["at"], gone["inBand"]) == (None, None, False), gone


@pytest.mark.starts_process
def test_w_sends_wait_what_for_a_question_and_a_to_do(waiting_page: Path) -> None:
    """session-page-wait-what-key#P1 at the page's seam with the hub tab: w stages `wait what` on the item in focus, in
    place of a pick, which in turn takes it back; a second w takes it back too, and so does u. The open
    card shows it, and a note typed on the item goes on its line. The batch
    the send carries holds both lines; the hub's send leaves out A1's, as it does in every framed run."""
    keys = ["]", "w", "a", "w", "o", "n", "type:the options read the same", "Enter", "Escape",
            "]", "w", "w", "w", "u", "w", "r"]
    seen = probe(waiting_page, "framed", root=str(waiting_page.parent), tab=hub_tab(waiting_page, {"staged": {}, "sent": {}}),
                 send=True, keys=keys)
    steps = dict(zip(range(len(keys)), seen["steps"]))
    assert [(steps[n]["row"], steps[n]["waitWhat"], steps[n]["picked"]) for n in (1, 2, 3)] == [("Q1", True, []), ("Q1", False, ["a"]), ("Q1", True, [])]
    assert steps[4]["card"] == "q1" and steps[4]["staged"] == "staged: wait what", steps[4]
    assert steps[7]["staged"] == "staged: wait what · note: the options read the same", steps[7]
    assert [(steps[n]["row"], steps[n]["waitWhat"]) for n in range(10, 15)] == [("A1", True), ("A1", False), ("A1", True), ("A1", False), ("A1", True)]
    assert seen["typed"] == "Q1: wait what, the options read the same\nA1: wait what\n\nand go"
    assert seen["sent"] == "Q1: wait what, the options read the same\n\nand go on", seen["sent"]
    assert seen["past"][0]["listed"] == [], "an item the user wants said again was answered nowhere"


@pytest.mark.starts_process
@pytest.mark.parametrize("answers", [True, False], ids=["the hub answers late", "the hub does not answer"])
def test_a_click_never_replaces_the_staging_the_page_has_not_read(waiting_page: Path, answers: bool) -> None:
    """A save hands the hub the whole staging, and the hub reloads the page as each turn ends, under a reader who may be
    answering. So a click before the hub has said what it keeps stages nothing, and says so; and where the hub could not say,
    nothing is saved over it."""
    kept = {"staged": {"A1": {"act": "done", "note": "typed an hour ago"}}, "sent": {}}
    tab = waiting_page.parent / hub_tab(waiting_page, kept)
    load = "load: async () => ({ ok: true, staged: window.kept }),"
    assert load in tab.read_text()
    said = "{ ok: true, staged: window.kept }" if answers else '{ ok: false, error: "it is restarting" }'
    tab.write_text(tab.read_text().replace(load, f"load: () => new Promise((done) => (window.release = () => done({said}))),"))
    seen = probe(waiting_page, "early", root=str(waiting_page.parent), tab=tab.name)
    assert seen["early"] == {"saved": [], "said": "what you staged is still being read", "noting": None}
    if answers:
        assert seen["later"]["saved"][-1]["staged"] == kept["staged"] | {"Q1": {"pick": "a"}}
    else:
        assert seen["later"]["saved"] == [] and seen["later"]["said"].startswith("not kept: "), seen


@pytest.mark.starts_process
def test_a_change_staged_in_another_browser_shows_without_a_reload_and_leaves_a_note_being_typed(waiting_page: Path) -> None:
    """Told that another browser changed the staging, the page shows what the hub now holds. A note being typed stays as
    typed, its new lines too, the other browser's pick on that item taken beside it; and a staging the hub dropped empties the question rail."""
    doc = lambda staged: {"staged": staged, "sent": {}}
    seen = probe(waiting_page, "framed", root=str(waiting_page.parent), tab=hub_tab(waiting_page, doc({})),
                 elsewhere=doc({"Q1": {"pick": "b"}}), while_noting=doc({"Q1": {"pick": "a", "note": "theirs"}}), emptied=None)
    assert (seen["loaded"]["staged"], seen["loaded"]["badge"]) == ([], ""), seen["loaded"]
    told = seen["told"]
    assert (told["shown"][0], told["picked"], told["staged"], told["badge"]) == ("Q1", ["b"], ["Q1"], "1"), told
    assert seen["noting"] == "mine\ntoo", seen
    assert seen["saved"]["staged"] == {"Q1": {"pick": "a", "note": "mine\ntoo"}}, seen["saved"]
    assert (seen["emptied"]["staged"], seen["emptied"]["badge"]) == ([], ""), seen["emptied"]


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (1400, 530, 400))
def test_a_note_takes_files_pasted_dropped_and_uploaded(waiting_page: Path, width: int) -> None:
    """question-fields-take-pasted-and-uploaded-files: each file's path lands at the note's cursor and in what is staged."""
    seen = probe(waiting_page, "framed", root=str(waiting_page.parent), tab=hub_tab(waiting_page, {"staged": {}, "sent": {}}), files=True, width=width)
    kept = "/drops/c.txt see both /drops/a.png here"
    assert seen["after_refusal"] == "see both /drops/a.png here", "a refusal leaves the words"
    assert seen["held"] and seen["held_closed"] == [0, True, 0], "no reload while a file is being saved, its note closed or not"
    assert seen["inline"] == f"Q1: {kept} /drops/d.png", "a note closed meanwhile takes the path at its end, an edit dropped takes none"
    assert seen["open_under_picker"] and (seen["window_left"], seen["left"]) == (1, 0), seen
    assert seen["batch"] == f"Q1: {kept} /drops/d.png\nA1: /drops/f.jpg"
    assert seen["dropped"] == [["a.png", 5], ["b.png", 5], ["c.txt", 5], ["refused.txt", 5], ["d.png", 5], ["e.png", 5], ["f.jpg", 4], ["g.png", 5]]
    assert seen["after_send"] == "", "a path is staged on no item already sent"
    for fit in seen["fits"]:
        assert not fit["sideways"] and fit["inside"] and (width > 640 or fit["size"] == "16px"), seen["fits"]


@pytest.mark.starts_process
def test_a_page_no_hub_frames_says_where_a_note_takes_files(waiting_page: Path) -> None:
    seen = probe(waiting_page, "files_alone")
    assert seen == {"said": ["open this page in the hub to attach files"] * 2, "note": "mine", "buttons": 0}


@pytest.mark.starts_process
def test_a_sent_item_comes_back_once_a_turn_ended_after_its_send(waiting_page: Path) -> None:
    """A sent item stays off the question rail until a turn that ended after the send is on the page, which
    says whether it settled: Q1, sent before record 01 ended, waits again; A1, sent after, stays off."""
    page = waiting_page.read_text()
    assert 'data-at="' in page, "record 01 carries no time it ended"
    sent = {"Q1": 1790000000000, "A1": 1890000000000}  # 2026-09-21 and 2029-11-23, around 2026-09-23T01:36Z
    tab = hub_tab(waiting_page, {"staged": {}, "sent": sent})
    loaded = probe(waiting_page, "framed", root=str(waiting_page.parent), tab=tab)["loaded"]
    assert loaded["shown"] == ["Q1"], loaded


@pytest.mark.starts_process
def test_on_a_phone_an_artefact_and_a_turns_tool_calls_open_by_touch_and_the_page_says_a_turn_runs(waiting_page: Path) -> None:
    """what-waits-on-you-rethought: no key reaches anything on a phone, so an artefact opens by a tap
    on it in the right rail and a turn's tool calls by its button, which a tap on a view's name leaves; over the right rail
    the page says what a running turn does while the live hook's file is there."""
    calls = PREFIX + json.dumps({"prompt": "make the log live", "steps": []}) + "\n"
    seen = probe(waiting_page, "phone", live=str(waiting_page.parent / LIVE), calls=calls)
    assert not seen["between"], seen
    assert seen["now"] == "Taking up your message", seen
    assert seen["opened"].endswith("agent/show/lint/texts.html"), seen
    assert seen["log"].startswith("01 ") and seen["left"], seen


@pytest.mark.starts_process
def test_space_after_a_click_on_a_word_at_a_cards_foot_leaves_the_answer(waiting_page: Path) -> None:
    assert probe(waiting_page, "word") == {"w": "staged: wait what", "Space": "staged: wait what"}


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (390, 360))
def test_by_touch_alone_a_question_is_opened_answered_sent_and_left(tmp_path: Path, width: int) -> None:
    """a-question-can-be-left-on-a-phone: the page opens on the newest turn, the three views each a tap on a name away; a card
    longer than the screen keeps its close button and its foot in sight, every word there works by a tap, and what was
    picked and what was sent show without scrolling."""
    page = waiting(tmp_path, WAITING.replace("nobody has reviewed them", " ".join(["Nobody has reviewed either of them yet."] * 40))
                   .replace("## To do", "- [Q2] **Which look reads better?** both are drawn\n  - Blind: agent/show/lint/diff.html\n\n## To do"))
    for number in (2, 3):
        (page.parent / "turns" / f"{number:02d}.md").write_text(filler(number))
    page.write_text(render_session(page.parent, tmp_path / "transcript.jsonl"))
    seen = probe(page, "touch", root=str(page.parent), tab=hub_tab(page, None), width=width)
    turns = {"shown": ["turns-pane"], "marked": ["Turns"]}
    tasks = {"shown": ["open-questions"], "marked": ["Question rail 3"]}
    assert seen["opens"] == turns and seen["newest"] == ["t03", True, True], seen
    assert seen["views"] == [{"shown": ["right-rail"], "marked": ["Right rail"]}, tasks, turns, tasks], seen["views"]
    assert seen["scrolled"] > 0, "the card is no longer than the screen, so nothing of it could scroll away"
    for close in seen["close"]:
        assert len(close) == 1 and close[0]["size"] >= 40, seen["close"]
    text = lambda name: [each["text"] for each in seen[name]]
    assert seen["foot"] == ["w wait what", "n note", "u clear", "r review"] and seen["dead"] == [], seen
    assert text("wait") == ["staged: wait what"] and seen["cleared"] == [], seen
    assert text("picked") == ["staged: b · Wait for the first review"], seen
    assert text("review") == ["Q1: b, after Friday\n\nand go", "↵ send", "Esc back"], seen
    assert text("back") == ["staged: b · Wait for the first review · note: after Friday"], seen
    assert seen["left_for"] == turns, "a card opened from a turn is left for the turns"
    assert seen["next"] == "q2" and [shifted for _, shifted in seen["went"]] == [False, False, True] and all(to.endswith("agent/show/lint/diff.html") for to, _ in seen["went"]) and text("done") == ["staged: done"], seen
    assert text("sent") == ["sentQ1 b · Wait for the first review, after Friday"], seen
    assert seen["sent_on"] == {"shown": ["open-questions"], "marked": ["Question rail 2"]} == seen["reloaded"], seen
    assert seen["left"] and seen["turns_kept"] == seen["turns_scrolled"] > 0, seen
    assert seen["log_left"], seen


@pytest.fixture
def hubs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """The origin of a hub that relays another, "laptop", both of them on this check's files."""
    home = tmp_path / "home"
    home.mkdir()
    for variable, kind in (("UV_CACHE_DIR", "cache"), ("UV_PYTHON_INSTALL_DIR", "python")):
        monkeypatch.setenv(variable, subprocess.run(["uv", kind, "dir"], capture_output=True, text=True, check=True).stdout.strip())
    monkeypatch.setenv("HOME", str(home))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="hub.") as sockets:  # a unix socket's path has to be short
        peer = f"{sockets}/laptop.sock"
        with hub(tmp_path, "laptop", "--socket", peer, "--url", "http://laptop.invalid"), \
             hub(tmp_path, "pc", "--socket", f"{sockets}/pc.sock", "--port", str(port), "--peer", f"laptop={peer}"):
            yield f"http://127.0.0.1:{port}"


@contextmanager
def hub(tmp_path: Path, host: str, *flags: str) -> Iterator[None]:
    command = [str(SHOW.parents[1] / "bin" / "container-hub"), "--host", host, "--state", str(tmp_path / f"{host}-state"), *flags]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
        try:
            assert process.stdout.readline().startswith("container-hub on "), f"the hub of {host} did not start"
            yield
        finally:
            process.terminate()


@pytest.mark.starts_process
def test_a_page_opened_alone_over_a_hubs_address_opens_its_links_from_that_hub(tmp_path: Path, hubs: str) -> None:
    """session-page-links-open-outside-the-hub-too: each kind of link to a file opens it, on a desktop and on a phone, from
    the hub and through a peer's relay; one the hub refuses says so; c still copies a file's path; and in the hub
    tab, which follows file:// links itself, a link stays as written."""
    show, refused = tmp_path / "agent" / "show" / "lint", tmp_path / "elsewhere" / "notes ü.txt"
    refused.parent.mkdir()
    (tmp_path / "agent" / "tickets").mkdir(parents=True)  # what a hub knows an agent repo by
    refused.write_text("no agent opened this")
    page = waiting(tmp_path, WAITING.replace("  - (a) Push now\n", "  - [The stack](agent/show/lint/diff.html): what would go\n  - (a) Push now\n", 1)
                   + f"\n## Details\n\nIt is in `agent/show/lint/named.html`, and [the notes](<{refused}>) say why.\n")
    (show / "named.html").write_text("<title>named</title>")
    before = tmp_path / "agent" / "sessions" / "a1111111-0000-4000-8000-000000000000" / PAGE
    before.parent.mkdir()
    before.write_text("<title>earlier</title>")
    (page.parent / "earlier.json").write_text(json.dumps({"sessions": [
        {"id": before.parent.name, "title": "Before", "last": "2026-12-01T10:00+01:00", "line": "What it came to.", "why": "It matters.",
         "page": str(before), "text": str(before.parent / "turns")}]}))
    page.write_text(render_session(page.parent, tmp_path / "transcript.jsonl"))
    links = {"question": ["question-rail", ".t-row[data-handle=Q1] .t-h", "#card-dialog .links a"], "turn": ["right-rail", "#artefacts a.artefact"],
             "text": ["turns", "#t01 a.path"], "earlier": ["turns", "#earlier-open", "a.earlier-line"],
             "refused": ["turns", '#t01 a:text-is("the notes")']}
    bases = [hubs, f"{hubs}/h/laptop"]
    seen = probe(page, "served", addresses=[f"{base}/f{quote(str(page))}" for base in bases], links=links)
    opened = {"question": (show / "diff.html", "diff"), "turn": (show / "texts.html", "texts"), "text": (show / "named.html", "named"),
              "earlier": (before, "earlier"), "refused": (refused, f"the hub does not serve {refused}")}
    for base in bases:
        for screen in ("desktop", "phone"):
            assert seen[f"{base}/f{quote(str(page))} {screen}"] == {
                name: [f"{base}/f{quote(str(file))}", said] for name, (file, said) in opened.items()}
    assert seen["copied"] == str(show / "texts.html")
    assert seen["in the hub tab"] == (show / "texts.html").as_uri()


@pytest.mark.starts_process
@pytest.mark.parametrize("width", (2000, *WIDTHS))
def test_a_cards_wide_table_stays_inside_the_card(wide_card_page: Path, width: int) -> None:
    """A to-do whose recap holds a table wider than the card widens the card to the window's width,
    less the backdrop's margin, and wraps the table's cells inside it at every width, so no cell runs
    out of it over either rail, and none hides past a scroll; the recap's text beside it
    keeps the measure. A card without a table, in
    the same dialog, keeps its width."""
    seen = probe(wide_card_page, "card_table", width=width)
    card, tables = seen["card"], seen["tables"]
    assert seen["shown"] and len(tables) == 1, seen
    assert 0 <= card["left"] and card["right"] <= seen["width"], f"the card leaves the window: {seen}"
    assert card["right"] - card["left"] >= seen["width"] - 2 * 16 - 1, f"the card did not grow to the window: {seen}"
    for box in (*tables, *seen["cells"]):
        assert card["left"] - 1 <= box["left"] and box["right"] <= card["right"] + 1, f"out of the card: {box}, {card}"
    assert not any(t["scrolls"] for t in tables) and not any(c["clipped"] for c in seen["cells"]), seen
    assert seen["said"]["right"] - seen["said"]["left"] <= seen["measure"] + 1, f"the recap's text beside the table outran the measure: {seen}"
    plain = seen["plain"]
    assert plain["shown"] == "q1" and abs(plain["right"] - plain["left"] - (seen["width"] if seen["width"] <= 704 else min(56 * 16, seen["width"] - 2 * 16))) < 2, f"a card without a table grew: {seen}"


@pytest.mark.starts_process
@pytest.mark.parametrize("width", WIDTHS)
def test_a_questions_options_read_at_every_width(waiting_page: Path, width: int) -> None:
    """On a phone an option's leads to, gives and costs, each named, stack under its words, which keep
    the card's width; wider, they sit beside the words in columns of their own. A row's tag opens the card."""
    seen = probe(waiting_page, "options", width=width)
    words, leads, gives, costs = seen["words"], seen["leads"], seen["gives"], seen["costs"]
    assert seen["shown"], "the row's tag did not open its card"
    note = seen["note"]
    assert note["inner"][0] - 1 <= note["left"] and note["right"] <= note["inner"][1] + 1, f"the note field leaves the column's content: {note}"
    assert note["right"] - note["left"] >= note["inner"][1] - note["inner"][0] - 2, f"the note field is not the column's width: {note}"
    for which in ("card_window", "review_window"):
        at = seen[which]
        assert (at["dialog"]["left"], at["dialog"]["top"], at["dialog"]["right"], at["dialog"]["bottom"]) == (0, 0, at["width"], at["height"]), at
        assert all(at["covers"]), f"{which}: the backdrop does not cover the whole page: {at}"
        assert abs((at["card"]["left"] + at["card"]["right"]) / 2 - at["width"] / 2) < 2, f"{which}: the card is not centred: {at}"
    if width <= 704:
        assert words["bottom"] <= leads["top"] + 1 and leads["bottom"] <= gives["top"] + 1 and gives["bottom"] <= costs["top"] + 1, seen
        assert words["right"] - words["left"] >= 0.8 * (seen["card"]["right"] - seen["card"]["left"]) and "gives" in seen["labelled"], seen
    else:
        assert abs(words["top"] - gives["top"]) < 2 and words["right"] <= leads["left"] + 1 <= gives["left"] + 1 <= costs["left"], seen


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
