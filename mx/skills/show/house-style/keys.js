/* The keys of a page, from one list: it binds them, shows each at its control while Ctrl is held, and lists them
   in the card behind `?`, whose button it puts beside the scheme button. The page binds no key elsewhere.
   Ctrl and Alt held together show them too.

     <template id="about"><p>What the page is, in a sentence or two.</p><details>…</details></template>

     pageKeys([  // a second argument names the page for the container hub, its title otherwise
       { key: "e", does: "export the sheet", at: "#export" },
       { key: ["j", "k"], short: "sheet", does: "next or previous sheet", group: "move", at: true, run: (e) => step(e.key === "j" ? 1 : -1) },
     ])

   key    an event's `key`, or several, a key and its opposite say; "ctrl+Enter" is the one chord
   does   what it does, as the card says it
   short  the same in one to three words, for a held Ctrl; `does` where left out
   group  what it acts on, in a word: the heading it stands under in the card and on a held Ctrl
   at     the control it shows at: a selector for one the page always has, or a function giving the element, where there
          is one now; the key works while that element is visible and enabled. true, or a function answering true, is a key
          that works now and has no control
   run    what it does, given the event; without one it clicks the element, or focuses a field
   typing true for a key that works in a field too, as Escape and ctrl+Enter always do; Shift+Enter stays the field's new line

   With Ctrl held a key shows to the right of its control, which keeps 1.5rem free there; inside data-keys="below", for
   controls that stand closer, it hangs under its control, several of them in a stack. A key with no control in sight
   stands in a panel along the window's foot, in columns by group.
   A letter the browser takes on Ctrl acts only without Ctrl, and shows dashed.

   `o` opens one more level of detail and `O` closes one, on every page that has some; no page binds either itself.
   A page whose only detail is its <details> says nothing. Any other says what it has in a third argument:

     pageKeys([…], "Herbarium", { of: "sheet, then its notes", hand: () => picked && [picked, picked.notes], all: () => sheets.map((s) => [s, s.notes]) })

   A thing is the list of its levels, outermost first. A level is a <details>, or any object whose `open` can be read
   and set, and null where this thing lacks a level the others have.
   hand   the thing in hand, null where none is, and the pair then acts on all of them
   all    every thing on the page; its <details> where left out. A page whose thing in hand is several, a turn with two
          folds in it, gives those here instead of `hand`
   of     the levels, in words, for the card
   group  as for a key */
{
  // With Ctrl held, Chromium or Firefox closes, opens or quits on these, most before the page hears of it.
  const BROWSERS_OWN = ["w", "t", "n", "q", "W", "N", "P"]
  const WHILE_TYPING = ["Escape", "ctrl+Enter"]
  const LABELS = { " ": "space", Enter: "⏎", "ctrl+Enter": "ctrl+enter", Escape: "esc", Backspace: "⌫", ArrowUp: "↑", ArrowDown: "↓", ArrowLeft: "←", ArrowRight: "→", PageDown: "pgdn", PageUp: "pgup", Home: "home", End: "end", Tab: "tab" }
  // Not Alt: Firefox opens its menu bar on a lone one.
  const HOLD = /Mac|iP/.test(navigator.platform) ? "Meta" : "Control"
  const FIELD = "textarea, select, input:not([type=checkbox], [type=radio], [type=range], [type=button], [type=submit])"

  const CSS = `@layer components {
    .key-chip, .page-card kbd { padding: 0 0.35rem; border: 1px solid var(--edge); border-radius: 3px; background: var(--ground-2); color: var(--strong); font: 400 0.8125rem/1.5 var(--font-mono); white-space: nowrap; }
    .key-layer { position: fixed; inset: 0; width: auto; height: auto; margin: 0; padding: 0; border: 0; background: none; color: var(--body); overflow: visible; pointer-events: none; }
    .key-spot { position: absolute; display: flex; gap: 0.125rem; }
    .key-spot.below { flex-direction: column; align-items: center; }
    .key-chip.after { border-style: dashed; background: var(--ground); color: var(--muted); }
    .key-panel { position: absolute; inset: auto 0 0; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0.25rem 1.5rem; padding: 0.625rem 1rem; border-top: 1px solid var(--edge); background: var(--over); }
    .key-panel:not(:has(section)) { justify-content: start; }
    .key-panel[hidden] { display: none; }
    .key-panel.narrow:has(section) { display: block; columns: 9rem; column-gap: 1rem; }
    .key-panel section { break-inside: avoid; padding-bottom: 0.25rem; }
    .key-panel section > div { display: flex; gap: 1.25rem; }
    .key-panel section > div > div { display: grid; grid-template-columns: max-content max-content; align-content: start; gap: 0.125rem 0.5rem; }
    .key-panel section > div > div > span { display: contents; }
    .key-panel span { display: inline-flex; align-items: baseline; gap: 0.375rem; }
    .key-panel span > span { gap: 0.125rem; }
    .key-panel h4, .page-card h4 { margin: 0 0 0.25rem; color: var(--muted); font: 400 0.8125rem/1.5 var(--font-mono); }
    .page-card { box-sizing: border-box; width: min(46rem, 100vw - 2rem); max-height: calc(100dvh - 4rem); padding: 1.5rem; overflow-y: auto; border: 1px solid var(--edge); border-radius: var(--radius); background: var(--over); color: var(--body); }
    .page-card::backdrop { background: color-mix(in srgb, var(--strong) 40%, transparent); }
    .page-card > button { float: right; display: inline-flex; margin-left: 1rem; padding: 0.25rem; border: 0; background: none; color: var(--muted); cursor: pointer; }
    .page-card > button:hover { color: var(--accent); }
    .page-card p { margin-block: 0; }
    .page-card summary { color: var(--muted); cursor: pointer; }
    .page-card summary:hover { color: var(--accent); }
    .page-card dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(18rem, 100%), 1fr)); gap: 0.375rem 2rem; margin: 1.25rem 0; }
    .page-card .key-groups { columns: 18rem; column-gap: 2rem; margin: 1.25rem 0; }
    .page-card section { break-inside: avoid; padding-bottom: 1rem; }
    .page-card section dl { grid-template-columns: 1fr; margin: 0; }
    .page-card dl div { display: flex; gap: 0.75rem; align-items: baseline; }
    .page-card dt { display: flex; flex: none; gap: 0.125rem; min-width: 3rem; }
    .page-card dd { margin: 0; }
    @media (hover: none) { .page-card :is(dl, .key-groups) { display: none; } }
  }`

  const node = (tag, className, ...inside) => {
    const el = Object.assign(document.createElement(tag), { className })
    el.append(...inside)
    return el
  }
  const chip = (key) => node("kbd", "key-chip", LABELS[key] ?? key)
  const chipOnCtrl = (key) => {
    const el = chip(key)
    el.classList.toggle("after", BROWSERS_OWN.includes(key))
    return el
  }
  // digits in a row stand as the first and the last
  const chips = (keys, draw) => (keys.length > 2 && keys.every((key, n) => +key === +keys[0] + n) ? [draw(keys[0]), "to", draw(keys.at(-1))] : keys.map(draw))
  /* entries under the group each names, in the order the groups first come up; those that name none come last */
  const grouped = (entries) => [...Map.groupBy(entries, ({ group }) => group ?? "")].sort(([a], [b]) => !a - !b)

  /* Detail: which level of a thing the next press moves, -1 for none. What is open inside a closed level is out of sight, so it takes no press. */
  const nextLevel = (levels, opens) => {
    const closed = levels.findIndex((level) => level && !level.open)
    return opens ? closed : levels.findLastIndex((level, n) => level && (closed < 0 || n < closed))
  }
  /* The outermost level that is closed anywhere opens everywhere, or the innermost that is open anywhere closes. */
  const moveDetail = (things, opens) => {
    const levels = things.map((thing) => nextLevel(thing, opens)).filter((n) => n >= 0)
    if (!levels.length) return
    const at = levels.reduce((a, b) => (opens ? Math.min(a, b) : Math.max(a, b)))
    // asked again for each, since things can share a level that the one before has moved
    for (const thing of things) if (nextLevel(thing, opens) === at) thing[at].open = opens
  }
  const pageDetails = () => [...document.querySelectorAll("details")].filter((el) => !el.closest("dialog") && !el.querySelector("details")).map((el) => {
    const levels = []
    for (let level = el; level; level = level.parentElement.closest("details")) levels.unshift(level)
    return levels
  }).filter(([outermost]) => outermost.checkVisibility())
  const detailEntry = ({ of, hand = () => null, all = pageDetails, group }) => ({
    key: ["o", "O"], short: "more, less", group, at: true,
    does: `open one more level of detail, or close one${of ? `: ${of}` : ""}`,
    run: (e) => { if (!e.repeat) { const held = hand(); moveDetail(held ? [held] : all(), e.key === "o") } },
  })

  /* What a held Ctrl shows, for a page that draws it itself: `show`, given the event, once Ctrl, or Ctrl and Alt, have been down
     for HELD ms with no other key; `hide` when Ctrl is let go, the pointer pressed or the keyboard gone elsewhere. A Ctrl that
     went down before the page had the keyboard shows nothing. */
  const HELD = 800
  window.heldCtrl = (show, hide) => {
    let timer, down = false
    const over = () => {
      clearTimeout(timer)
      down = false
      hide()
    }
    addEventListener("keydown", (e) => {
      const holds = e.key === HOLD || e.key === "Alt"
      if (holds && e.repeat) return
      clearTimeout(timer)
      down ||= e.key === HOLD
      if (down && holds && !e.shiftKey) timer = setTimeout(show, HELD, e)
    }, true)
    addEventListener("keyup", (e) => { if (e.key === HOLD) over() }, true)
    addEventListener("pointerdown", () => { clearTimeout(timer); hide() }, true)
    addEventListener("blur", over)
  }

  window.pageKeys = (page, title = document.title, detail = document.querySelector("details") && {}) => {
    const words = document.querySelector("template#about")?.content.cloneNode(true)
    const scheme = document.querySelector("#scheme")
    if (!words || !scheme) throw new Error(`pageKeys: the page has no ${words ? "#scheme, the scheme button" : "template#about"}`)
    document.head.append(node("style", "", CSS))

    /* The card and its button */
    const close = node("button", "")
    close.setAttribute("aria-label", "close")
    close.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>`
    const button = node("button", scheme.className)
    button.type = close.type = "button"
    button.setAttribute("aria-label", "about this page, and its keys")
    button.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/></svg>`

    const group = page.find(({ at }) => at === "#scheme")?.group
    const own = page.find(({ key }) => [key].flat().some((k) => k === "o" || k === "O"))
    if (own) throw new Error(`pageKeys: o and O open and close detail on every page, so "${own.does}" needs another key`)
    const list = [...page, ...(detail ? [detailEntry(detail)] : []), { key: "?", short: "about", does: "about this page, and its keys", group, at: () => (card.open ? close : button) }]
      .map(({ key, ...rest }) => ({ ...rest, keys: [key].flat() }))
    for (const { keys, does, at, run } of list) for (const key of keys) {
      if (!key || !does || !at) throw new Error(`pageKeys: ${key || does} needs a key, what it does and where it shows`)
      if (typeof at === "string" && !document.querySelector(at)) throw new Error(`pageKeys: ${key} has nothing at ${at}`)
      if (at === true && !run) throw new Error(`pageKeys: ${key} has no control to press, so it needs a run`)
      if (key.includes("+") && key.length > 1 && key !== "ctrl+Enter") throw new Error(`pageKeys: ${key} is a chord, and ctrl+Enter is the only one`)
    }
    const listed = [...list, { keys: [HOLD === "Meta" ? "cmd" : "ctrl"], does: "held, shows each key in its place", group }]

    const rows = (entries) => node("dl", "v-small", ...entries.map(({ keys, does }) => node("div", "", node("dt", "", ...chips(keys, chip)), node("dd", "", does))))
    const keyList = (entries) => entries.some((entry) => entry.group)
      ? node("div", "key-groups", ...grouped(entries).map(([name, its]) => node("section", "", node("h4", "", name), rows(its))))
      : rows(entries)
    const more = [...words.children].filter((el) => el.matches("details"))
    more.forEach((el) => el.remove())
    const card = node("dialog", "page-card",
      close,
      node("div", "prose", words),
      keyList(listed),
      node("div", "prose v-small", ...more))
    card.setAttribute("aria-label", title)
    document.body.append(card)
    button.addEventListener("click", () => card.showModal())
    close.addEventListener("click", () => card.close())
    card.addEventListener("click", (e) => { if (e.target === card || e.target.closest("a[href^='#']")) card.close() })

    const tool = scheme.closest(".tool")
    if (tool) {
      const beside = node("span", tool.className, button, node("div", "tip", node("p", "v-small", "about this page ", chip("?"))))
      beside.lastChild.setAttribute("role", "tooltip")
      tool.before(beside)
    } else {
      button.title = "About this page, and its keys"
      scheme.before(button)
    }
    // The container hub reads this block to list a framed page's keys beside its own.
    document.head.append(Object.assign(node("script", "", JSON.stringify({
      title, keys: listed.map(({ keys, does }) => ({ keys: chips(keys, (k) => LABELS[k] ?? k).join(" "), does })),
    })), { type: "application/json", id: "page-keys" }))

    /* The keys that work now, each with its entry and the element it shows at, true for none. What is shown and what acts both read
       this, so neither can hold a key the other lacks. */
    const working = () => {
      const now = new Map()
      const modal = [...document.querySelectorAll("dialog:modal")].at(-1)
      const focused = document.activeElement
      const typing = focused?.isContentEditable || focused?.matches(FIELD)
      const pressable = focused?.matches("button, a[href], summary")
      for (const entry of list) {
        const el = typeof entry.at === "function" ? entry.at() : typeof entry.at === "string" ? document.querySelector(entry.at) : entry.at
        if (!el || (el !== true && (el.matches(":disabled") || !el.checkVisibility({ visibilityProperty: true })))) continue
        if (modal && (el === true || !modal.contains(el))) continue
        for (const key of entry.keys) {
          if (now.has(key) || (typing && !entry.typing && !WHILE_TYPING.includes(key)) || (pressable && [" ", "Enter"].includes(key))) continue
          now.set(key, { entry, el })
        }
      }
      return now
    }

    /* The keys in their places, while Ctrl is held */
    const layer = node("div", "key-layer")
    layer.popover = "manual"
    layer.setAttribute("aria-hidden", "true")
    document.body.append(layer)
    const shown = () => layer.matches(":popover-open")
    let frame
    const hide = () => {
      cancelAnimationFrame(frame)
      if (shown()) layer.hidePopover()
    }
    /* The keys with no control in sight: in columns by group, or on a page that names none, one after the other. */
    const panel = (entries) => {
      const narrow = innerWidth < 960
      const el = node("div", `key-panel v-small${narrow ? " narrow" : ""}`)
      const item = ({ keys, short, does }, more = "") => node("span", "", node("span", "", ...chips(keys, chipOnCtrl)), node("span", "", (short ?? does) + more))
      const [after, now] = [true, false].map((own) => entries.filter(({ keys }) => BROWSERS_OWN.includes(keys[0]) === own))
      if (!list.some((entry) => entry.group)) {
        el.append(...now.map((entry) => item(entry)), ...after.map((entry) => item(entry, ", without ctrl")))
        return el
      }
      const section = (name, its) => {
        const columns = []
        for (let at = 0; at < its.length; at += narrow ? its.length : 4) columns.push(node("div", "", ...its.slice(at, narrow ? undefined : at + 4).map((entry) => item(entry))))
        return node("section", "", node("h4", "", name), node("div", "", ...columns))
      }
      el.append(...grouped(now).map(([name, its]) => section(name, its)), ...(after.length ? [section("without ctrl", after)] : []))
      return el
    }
    const show = () => {
      const spots = new Map(), away = new Map() // the keys at each control in sight, and of each entry with none
      const put = (map, at, key) => map.set(at, [...(map.get(at) ?? []), key])
      for (const [key, { entry, el }] of working()) {
        const box = el !== true && (el.getClientRects()[0] ?? el.getBoundingClientRect())
        if (box && el.contains(document.elementFromPoint(Math.min(box.right, innerWidth) - 3, (box.top + box.bottom) / 2))) put(spots, el, { key, entry })
        // a letter that acts only without ctrl is told in words beside its control
        if (!spots.get(el)?.some((spot) => spot.key === key) || BROWSERS_OWN.includes(key)) put(away, entry, key)
      }
      const place = (placed) => {
        const foot = panel([...away].map(([entry, keys]) => ({ ...entry, keys })))
        layer.replaceChildren(...placed.map(({ spot }) => spot), foot)
        foot.hidden = !foot.childElementCount
        if (shown()) layer.hidePopover()
        layer.showPopover() // above a dialog that opened since
        return foot.hidden ? innerHeight : foot.offsetTop
      }
      let placed = [...spots].map(([el, its]) => ({ its, box: el.getClientRects()[0], below: !!el.closest("[data-keys=below]"), spot: node("div", "key-spot", ...its.map(({ key }) => chipOnCtrl(key))) }))
      for (const { below, spot } of placed) spot.classList.toggle("below", below)
      const top = place(placed)
      const [seen, covered] = [false, true].map((under) => placed.filter(({ box }) => (box.top + box.bottom) / 2 + 20 > top === under))
      if (covered.length) {
        for (const { its } of covered) for (const { key, entry } of its) if (!away.get(entry)?.includes(key)) put(away, entry, key)
        place(placed = seen)
      }
      for (const { box, below, spot } of placed) {
        const right = Math.min(box.right, innerWidth), middle = (box.top + box.bottom) / 2, wide = spot.offsetWidth, last = innerWidth - wide - 4
        const left = below ? (box.left + right) / 2 - wide / 2 : right + 2 > last ? right - wide - 4 : right + 2
        spot.style.left = `${Math.max(4, Math.min(left, last))}px`
        spot.style.top = `${below ? middle + 8 : middle - spot.offsetHeight / 2}px`
      }
    }
    const redraw = () => {
      if (!shown()) return
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(show)
    }

    addEventListener("keydown", (e) => {
      const held = e.ctrlKey || e.metaKey
      if (e.key === HOLD || e.key === "Shift" || (e.key === "Alt" && held)) return
      const copies = held && e.key === "c" && !getSelection().isCollapsed
      const newLine = e.key === "Enter" && e.shiftKey && document.activeElement?.matches("textarea")
      const back = e.key === "Tab" && e.shiftKey
      const others = copies || newLine || back || (held ? BROWSERS_OWN.includes(e.key) : e.altKey) // the browser's, or with Alt alone its menus'
      // The container hub, which frames pages, prevents every Ctrl+Alt chord before the page hears it.
      const now = others || e.defaultPrevented || e.isComposing ? new Map() : working()
      const hit = (held && e.key === "Enter" && now.get("ctrl+Enter")) || ((!held || shown()) && now.get(e.key))
      if (!hit) return hide()
      e.preventDefault()
      if (hit.entry.run) hit.entry.run(e)
      else if (e.repeat) return
      else if (hit.el.matches(FIELD)) hit.el.focus()
      else hit.el.click()
      redraw()
    })
    heldCtrl(() => { if (!shown()) show() }, hide)
    for (const moved of ["scroll", "resize", "transitionend"]) addEventListener(moved, redraw, true)

    // The tooltip of a control names its key.
    for (const { keys, at } of list) if (typeof at === "string") document.querySelector(at).closest(".tool")?.querySelector(".tip > :first-child")?.append(" ", ...keys.map(chip))
  }
}
