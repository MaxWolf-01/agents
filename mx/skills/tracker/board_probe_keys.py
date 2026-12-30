# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright"]
# ///
"""What `o` and `O` open and close on the board: the row in hand, one folded under its parent
ticket's, and the whole board with a tree hidden and with a filter on; what Escape lets go of; and
that no other key opens or closes a row."""

import json, os, shutil, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "show"))  # page_cache, beside render_lint
from page_cache import default_root, serve

page_url = Path(sys.argv[1]).resolve().as_uri()
ROW, KIN, TREE = sys.argv[2:]
# the folds around a row, outermost first, then its comments, null where it has none
LEVELS = """(id) => {
  const row = document.getElementById(id), around = []
  for (let d = row; d; d = d.parentElement.closest("details")) around.unshift(d.open)
  return [...around, row.querySelector(":scope > .body > .history")?.open ?? null]
}"""
# how many groups, rows and comments are open, of how many, those the filters hide left out; then the hidden rows, open and all
WHOLE = """() => {
  const counted = (all) => [all.filter((d) => d.open).length, all.length], hidden = ".off, .miss, .empty"
  const folds = (kind) => [...document.querySelectorAll("#rows details." + kind)]
  return [...["grp", "ticket", "history"].map((kind) => counted(folds(kind).filter((d) => !d.closest(hidden)))),
          counted(folds("ticket").filter((d) => d.closest(hidden)))]
}"""

with sync_playwright() as pw:
    # the run it belongs to, as `browsers --help` defines it
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"),
                                 args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
    context = browser.new_context(viewport={"width": 1600, "height": 950})
    serve(context, default_root())
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(page_url)

    def walk(keys, read, *arg):
        seen = [page.evaluate(read, *arg)]
        for key in keys:
            page.keyboard.press(key)
            seen.append(page.evaluate(read, *arg))
        return seen

    def in_hand():
        return page.evaluate("document.querySelector('.ticket.kcur')?.id ?? null")

    out = {}
    page.click(f'.treechip[data-tree="{TREE}"]')
    out["whole"] = walk("oooOOOO", WHOLE)
    page.click(f'.treechip[data-tree="{TREE}"]')
    page.fill("#search", ROW.removeprefix("t-"))
    page.evaluate("document.activeElement.blur()")
    out["filtered"] = walk("ooo", WHOLE)[-1]
    page.fill("#search", "")
    page.reload()
    for which, row, keys in (("row", ROW, "oOOOOoo"), ("kin", KIN, "OOOOooo")):
        page.evaluate("(id) => { location.hash = id }", row)
        page.wait_for_function("(id) => document.querySelector('.ticket.kcur')?.id === id", arg=row)
        out[which] = walk(keys, LEVELS, row)
        out[f"{which} in hand"] = in_hand()
    out["other keys"] = walk(["x", "X", "z", "Enter"], LEVELS, KIN)
    # the row clicked keeps the browser's focus until a key moves on from it
    page.click(f"#{KIN} > summary")
    page.keyboard.press("k")
    moved = in_hand()
    clicked = page.evaluate(LEVELS, KIN)
    page.keyboard.press("Enter")
    out["enter after a click"] = [moved != KIN, in_hand() == moved, page.evaluate(LEVELS, KIN) == clicked]
    page.click(f"#{KIN} > summary")
    page.keyboard.press("Escape")
    out["let go"] = [in_hand(), page.evaluate(LEVELS, KIN)]
    page.keyboard.press("/")
    page.keyboard.type("oO")
    out["typed"] = page.input_value("#search")
    page.keyboard.press("Escape")
    out["cleared"] = page.input_value("#search")
    out["errors"] = errors
    browser.close()
print(json.dumps(out))
