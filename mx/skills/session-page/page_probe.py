"""The probe the browser checks of the page's rails and questions share: a rendered page driven in headless Chromium, on its own
or in a hub tab that keeps what it stages."""

import json
import os
import shutil
from pathlib import Path

import pytest

import browsing

SHOW = Path(__file__).resolve().parents[1] / "show"
FIRST, SECOND, THIRD = "11111111-0000-4000-8000-000000000000", "22222222-0000-4000-8000-000000000000", "33333333-0000-4000-8000-000000000000"

# `list` reads the questions as the user does: those in view, in their order, each with its turn, its state's words and
# whether it is pinned.
PROBE = r"""
import functools, http.server, json, os, shutil, sys, threading
from playwright.sync_api import sync_playwright
from page_cache import default_root, serve

steps, url, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
LIST = '''() => [...document.querySelectorAll("#asks .ask")].filter((a) => a.checkVisibility()).map((a) => [
  a.querySelector(".ask-title").firstChild.textContent.trim(), a.querySelector(".ask-state").getAttribute("aria-label"),
  a.querySelector("summary [data-ask-act=pin]").getAttribute("aria-label").split(":")[0]])'''

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}", "--disable-smooth-scrolling"])
    phone = args.get("phone")
    context = browser.new_context(viewport={"width": 390, "height": 844} if phone else {"width": 1440, "height": 900}, reduced_motion="reduce",
                                  **({"has_touch": True, "is_mobile": True} if phone else {}))
    if not args["root"]:  # the cache would keep a page by its port
        serve(context, default_root())
    page = context.new_page()
    page.set_default_timeout(15_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    if args["root"]:  # a frame reads what its tab holds only where both came over http
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *_): pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=args["root"]))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/{url}"
    page.goto(url)
    page.wait_for_load_state()
    def frame():
        return page.frames[1] if len(page.frames) > 1 else page.frames[0]
    def settle():
        frame().evaluate("read.then(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))))")
    def ask(title):
        return frame().locator(".ask", has=frame().locator(".ask-title", has_text=title))
    def shown():
        settle()
        return frame().evaluate(LIST)
    def again_loaded():  # the page in the tab, over what the hub kept of it
        page.evaluate("kept = saved.at(-1) ?? kept")
        frame().evaluate("window.old = true")
        with page.expect_event("framenavigated"):
            frame().evaluate("setTimeout(() => location.reload())")
        frame().wait_for_function("!window.old && document.readyState === 'complete'")
        settle()
    def folded():  # the fold of the earlier questions: open or not, and how many it says it holds; None where there is none
        settle()
        return frame().evaluate('''() => { const f = document.getElementById("asks-earlier"); return f.checkVisibility() ? [f.open, +f.querySelector("summary b").textContent] : null }''')
    unfold = lambda: frame().click("#asks-earlier > summary")
    pin = lambda title: ask(title).locator("summary [data-ask-act=pin]").click()
    press = page.tap if phone else page.click
    out = {}
    exec(steps)
    out["errors"] = errors
    context.close()
    browser.close()
print(json.dumps(out))
"""


def drive(page: Path, steps: str, tab: str = "", **args: object) -> dict:
    for tool in ("uv", "chromium"):
        if not shutil.which(tool):
            pytest.skip(f"no {tool} to drive the page with")
    url = tab or page.as_uri()
    done = browsing.run(["probe", steps, url, json.dumps(args | {"root": str(page.parent) if tab else ""})], code=PROBE, env=os.environ | {"PYTHONPATH": str(SHOW)})
    assert done.returncode == 0, f"probe: {done.stderr.strip()[-2000:]}"
    out = json.loads(done.stdout)
    assert out.pop("errors") == []
    return out


# where the scroll bar marks a turn, the card its hover shows, and the block at the top of the pane
MARK = """
def mark(n):
    r = page.locator(f"#scroll-bar [href='#t{n:02d}']").bounding_box()
    return r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
CARD = lambda: page.inner_text("#scroll-bar-card") if page.is_visible("#scroll-bar-card") else None
AT = '''() => { const p = document.getElementById("turns-pane"), top = p.getBoundingClientRect().top + 7
  return [[...p.querySelectorAll("[data-block]")].find((b) => b.getBoundingClientRect().bottom > top).id, Math.round(p.scrollTop)] }'''
settle()
"""
