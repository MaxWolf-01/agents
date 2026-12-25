"""The house style's keys.js in Chromium and Firefox, on a page that has one key of each kind.

The browsers are the ones nix builds, as tests/container-hub/tabs.test takes them, with the Playwright of the same
version. Run: make test-full-path TESTS=mx/skills/show/test_keys.py.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.full_path

KEYS = Path(__file__).with_name("house-style") / "keys.js"
PAGE = """<!doctype html><title>herbarium</title>
<header><button id="scheme" class="scheme">day</button></header>
<template id="about"><p>Every sheet of the herbarium.</p><details><summary>Where it is read from</summary><p>The index.</p></details></template>
<button id="export">export</button> <button id="publish" disabled>publish</button> <button id="gone" hidden>gone</button>
<ol><li id="row" style="width:20rem">h-0114</li></ol>
<form><input id="note"><button type="button" id="save">save</button></form>
<button id="far" style="margin-top:3000px">far</button>
<script>%s</script><script>
const did = []
for (const b of document.querySelectorAll("button")) b.addEventListener("click", () => did.push(b.id))
pageKeys([
  { key: "e", does: "export the sheet", at: "#export" },
  { key: "p", does: "publish it", at: "#publish" },
  { key: "g", does: "bring it back", at: "#gone" },
  { key: ["j", "ArrowDown"], does: "next sheet", at: () => document.getElementById("row"), run: (e) => did.push(e.key) },
  { key: "f", does: "to the end", at: "#far" },
  { key: "ctrl+Enter", does: "save the note", at: () => document.activeElement.id === "note" ? document.getElementById("save") : null },
  { key: "i", does: "day or night", at: "#scheme" },
])
const refused = (entry) => { try { pageKeys([entry]) } catch (e) { return e.message } }
</script>"""

PROBE = r"""
import json, sys
from playwright.sync_api import sync_playwright
name, url = sys.argv[1:]
seen = {}
with sync_playwright() as pw:
    page = getattr(pw, name).launch().new_page(viewport={"width": 900, "height": 700})
    page.goto(url)
    did = lambda: page.evaluate("did.splice(0)")
    chips = lambda: sorted(page.locator(".key-layer kbd").all_text_contents())
    def hold():
        page.keyboard.down("Control")
        page.wait_for_selector(".key-layer:popover-open")
    shown = lambda: page.locator(".key-layer:popover-open").count()

    hold()
    seen["held"] = chips()
    seen["in the strip"] = page.locator(".key-strip").inner_text().split("\n")
    for key in ("e", "j", "p", "g"):
        page.keyboard.press(key)
        seen[f"ctrl+{key}"] = [did(), shown()]
    page.keyboard.up("Control")
    seen["let go"] = shown()

    hold()
    page.mouse.click(5, 300)
    seen["after a press of the pointer"] = shown()
    page.keyboard.up("Control")

    for key in ("e", "ArrowDown", "p", "g", "f", "i"):
        page.keyboard.press(key)
    seen["pressed"] = did()

    page.evaluate("scrollTo(0, 0)")
    page.click("#note")
    page.keyboard.type("jeep")
    hold()
    seen["held in a field"] = chips()
    page.keyboard.press("Enter")
    page.keyboard.up("Control")
    seen["in a field"] = [page.input_value("#note"), did()]
    page.evaluate("document.activeElement.blur()")

    page.click("[aria-label='about this page, and its keys']")
    page.wait_for_selector(".page-card[open]")
    seen["card"] = page.locator(".page-card dl kbd").all_text_contents()
    page.keyboard.press("e")
    seen["behind the card"] = did()
    page.keyboard.press("?")
    seen["card after ?"] = page.locator(".page-card[open]").count()
    page.keyboard.press("?")
    seen["card after another"] = page.locator(".page-card[open]").count()

    seen["for the hub"] = json.loads(page.locator("#page-keys").text_content())
    seen["refused"] = {what: page.evaluate("refused", entry) for what, entry in {
        "ctrl+w closes the tab": {"key": "w", "does": "the whole report", "at": "#export"},
        "no words": {"key": "e", "at": "#export"}, "no place": {"key": "e", "does": "export"}}.items()}
print(json.dumps(seen))
"""


@pytest.fixture(scope="module")
def playwright() -> tuple[list[str], dict[str, str]]:
    """The command that runs a script with nix's Playwright, and its environment."""
    if not shutil.which("nix"):
        pytest.skip("no nix, which builds the browsers")
    nix = lambda *args: subprocess.run(["nix", *args], check=True, capture_output=True, text=True, timeout=600).stdout.strip()
    browsers = nix("build", "--no-link", "--print-out-paths", "nixpkgs#playwright-driver.browsers")
    version = nix("eval", "--raw", "nixpkgs#playwright-driver.version")
    return (["uv", "run", "--quiet", "--no-project", "--with", f"playwright=={version}", "python", "-"],
            {**os.environ, "PLAYWRIGHT_BROWSERS_PATH": browsers})


@pytest.mark.starts_process
@pytest.mark.parametrize("browser", ["chromium", "firefox"])
def test_the_keys_shown_the_keys_that_act_and_the_keys_listed_are_the_pages_one_list(browser, playwright, tmp_path):
    command, env = playwright
    page = tmp_path / "page.html"
    page.write_text(PAGE % KEYS.read_text())
    done = subprocess.run([*command, browser, page.as_uri()], input=PROBE, capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    seen = json.loads(done.stdout)

    assert seen["held"] == sorted(["e", "j", "↓", "f", "i", "?"]), "neither the disabled control's key nor the hidden one's"
    assert seen["in the strip"] == ["f", "to the end"], "the control out of sight"
    assert [seen[f"ctrl+{k}"] for k in "ejpg"] == [[["export"], 1], [["j"], 1], [[], 0], [[], 0]]
    assert seen["let go"] == seen["after a press of the pointer"] == 0
    assert seen["pressed"] == ["export", "ArrowDown", "far", "scheme"]
    assert seen["held in a field"] == ["ctrl+enter"]
    assert seen["in a field"] == ["jeep", ["save"]]

    listed = ["e", "p", "g", "j", "↓", "f", "ctrl+enter", "i", "?", "ctrl"]
    assert seen["card"] == listed
    assert [k for entry in seen["for the hub"]["keys"] for k in entry["keys"].split(" ")] == listed
    assert seen["behind the card"] == []
    assert (seen["card after ?"], seen["card after another"]) == (0, 1)
    assert all(seen["refused"].values()), seen["refused"]
