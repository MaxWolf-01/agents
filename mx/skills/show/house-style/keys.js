/* The keys of a page, from one list: it binds them, shows each at its control while Ctrl is held, and lists them
   in the card behind `?`, whose button it puts beside the scheme toggle. The page binds no key elsewhere.

     <template id="about"><p>What the page is, in a sentence or two.</p><details>…</details></template>

     pageKeys([
       { key: "e", does: "export the sheet", at: "#export" },
       { key: ["j", "ArrowDown"], does: "next sheet", at: () => row(), run: () => step(1) },
     ])

   key   an event's `key`, or several; "ctrl+Enter" is the one chord
   does  what it does, in a few words
   at    where it shows: a selector, or a function giving the element; the key works while that element is on the page
         and enabled
   run   what it does, given the event; without one it clicks the element, or focuses a field */
{
  // With Ctrl held, Chromium or Firefox closes, opens or quits on these before the page hears of it.
  const BROWSERS_OWN = ["w", "t", "n", "q", "W", "N", "P"]
  const WHILE_TYPING = ["Escape", "ctrl+Enter"]
  const LABELS = { " ": "space", Enter: "enter", "ctrl+Enter": "ctrl+enter", Escape: "esc", ArrowUp: "↑", ArrowDown: "↓", ArrowLeft: "←", ArrowRight: "→" }
  // Not Alt: Firefox opens its menu bar on a lone one. Not Ctrl+Alt: that is the container hub's, which frames pages.
  const HOLD = /Mac|iP/.test(navigator.platform) ? "Meta" : "Control"
  const FIELD = "textarea, select, input:not([type=checkbox], [type=radio], [type=range], [type=button], [type=submit])"

  const CSS = `@layer components {
    .key-chip, .page-card kbd { padding: 0 0.35rem; border: 1px solid var(--edge); border-radius: 3px; background: var(--ground-2); color: var(--strong); font: 400 0.8125rem/1.5 var(--font-mono); white-space: nowrap; }
    .key-layer { position: fixed; inset: 0; width: auto; height: auto; margin: 0; padding: 0; border: 0; background: none; color: var(--body); overflow: visible; pointer-events: none; }
    .key-spot { position: absolute; display: flex; gap: 0.125rem; }
    .key-strip { position: absolute; inset: auto 0 0; display: flex; flex-wrap: wrap; gap: 0.25rem 1.5rem; padding: 0.625rem 1rem; border-top: 1px solid var(--edge); background: var(--ground); }
    .key-strip span { display: inline-flex; align-items: baseline; gap: 0.375rem; }
    .page-card { box-sizing: border-box; width: min(46rem, 100vw - 2rem); max-height: calc(100dvh - 4rem); padding: 1.5rem; overflow-y: auto; border: 1px solid var(--edge); border-radius: var(--radius); background: var(--ground); color: var(--body); }
    .page-card::backdrop { background: color-mix(in srgb, var(--strong) 40%, transparent); }
    .page-card header { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 0.75rem; }
    .page-card h2 { margin: 0; }
    .page-card header button { display: inline-flex; padding: 0.25rem; border: 0; background: none; color: var(--muted); cursor: pointer; }
    .page-card header button:hover { color: var(--accent); }
    .page-card p { margin-block: 0; }
    .page-card summary { color: var(--muted); cursor: pointer; }
    .page-card summary:hover { color: var(--accent); }
    .page-card dl { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(18rem, 100%), 1fr)); gap: 0.375rem 2rem; margin: 1.25rem 0; }
    .page-card dl div { display: flex; gap: 0.75rem; align-items: baseline; }
    .page-card dt { display: flex; flex: none; gap: 0.125rem; min-width: 3rem; }
    .page-card dd { margin: 0; }
    @media (hover: none) { .page-card dl { display: none; } }
  }`

  const node = (tag, className, ...inside) => {
    const el = Object.assign(document.createElement(tag), { className })
    el.append(...inside)
    return el
  }
  const chip = (key) => node("kbd", "key-chip", LABELS[key] ?? key)

  window.pageKeys = (page, { title = document.title, about = "#about", toggle = "#scheme" } = {}) => {
    const words = document.querySelector(about)?.content.cloneNode(true)
    const scheme = document.querySelector(toggle)
    if (!words || !scheme) throw new Error(`pageKeys: the page has no ${words ? toggle : about}`)
    document.head.append(node("style", "", CSS))

    /* The card and its button */
    const close = node("button", "")
    close.setAttribute("aria-label", "close")
    close.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>`
    const button = node("button", scheme.className)
    button.type = close.type = "button"
    button.setAttribute("aria-label", "about this page, and its keys")
    button.innerHTML = `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3M12 17h.01"/></svg>`

    const list = [...page, { key: "?", does: "about this page, and its keys", at: () => (card.open ? close : button) }]
      .map(({ key, ...rest }) => ({ ...rest, keys: [key].flat() }))
    for (const { keys, does, at } of list) for (const key of keys) {
      if (!key || !does || !at) throw new Error(`pageKeys: ${key || does} needs a key, what it does and where it shows`)
      if (BROWSERS_OWN.includes(key)) throw new Error(`pageKeys: ${key} is the browser's while Ctrl is held; take another key`)
      if (key.includes("+") && key.length > 1 && key !== "ctrl+Enter") throw new Error(`pageKeys: ${key} is a chord, and ctrl+Enter is the only one`)
    }
    const listed = [...list, { keys: [HOLD === "Meta" ? "cmd" : "ctrl"], does: "held, shows each key in its place" }]

    const more = [...words.children].filter((el) => el.matches("details, footer"))
    more.forEach((el) => el.remove())
    const card = node("dialog", "page-card",
      node("header", "", node("h2", "v-h2", title), close),
      node("div", "prose", words),
      node("dl", "v-small", ...listed.map(({ keys, does }) => node("div", "", node("dt", "", ...keys.map(chip)), node("dd", "", does)))),
      node("div", "prose v-small", ...more))
    card.setAttribute("aria-label", title)
    document.body.append(card)
    button.addEventListener("click", () => card.showModal())
    close.addEventListener("click", () => card.close())
    card.addEventListener("click", (e) => { if (e.target === card || e.target.closest("a[href^='#']")) card.close() })

    const tool = scheme.closest(".tool")
    if (tool) {
      const beside = node("span", tool.className, button, node("div", "tip", node("p", "v-small", "about this page")))
      beside.lastChild.setAttribute("role", "tooltip")
      tool.before(beside)
    } else {
      button.title = "About this page, and its keys"
      scheme.before(button)
    }
    // The container hub reads this block to list a framed page's keys beside its own.
    document.head.append(Object.assign(node("script", "", JSON.stringify({
      title, keys: listed.map(({ keys, does }) => ({ keys: keys.map((k) => LABELS[k] ?? k).join(" "), does })),
    })), { type: "application/json", id: "page-keys" }))

    /* The keys that work now, each with its entry and the element it shows at. What is shown and what acts both read
       this, so neither can hold a key the other lacks. */
    const working = () => {
      const now = new Map()
      const modal = [...document.querySelectorAll("dialog:modal")].at(-1)
      const focused = document.activeElement
      const typing = focused?.isContentEditable || focused?.matches(FIELD)
      const pressable = focused?.matches("button, a[href], summary")
      for (const entry of list) {
        const el = typeof entry.at === "function" ? entry.at() : document.querySelector(entry.at)
        if (!el || el.matches(":disabled") || !el.checkVisibility({ visibilityProperty: true })) continue
        if (modal && !modal.contains(el)) continue
        for (const key of entry.keys) {
          if (now.has(key) || (typing && !WHILE_TYPING.includes(key)) || (pressable && [" ", "Enter"].includes(key))) continue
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
    let timer, frame
    const hide = () => {
      clearTimeout(timer)
      cancelAnimationFrame(frame)
      if (shown()) layer.hidePopover()
    }
    const show = () => {
      const spots = new Map()
      for (const [key, { entry, el }] of working()) {
        if (!spots.has(el)) spots.set(el, [])
        spots.get(el).push({ key, does: entry.does })
      }
      const strip = node("div", "key-strip v-small")
      const placed = []
      for (const [el, keys] of spots) {
        const box = el.getClientRects()[0] ?? el.getBoundingClientRect()
        const right = Math.min(box.right, innerWidth), middle = (box.top + box.bottom) / 2
        if (el.contains(document.elementFromPoint(right - 3, middle))) placed.push({ right, middle, spot: node("div", "key-spot", ...keys.map(({ key }) => chip(key))) })
        else strip.append(...keys.map(({ key, does }) => node("span", "", chip(key), does)))
      }
      layer.replaceChildren(...placed.map(({ spot }) => spot), ...(strip.childElementCount ? [strip] : []))
      if (!shown()) layer.showPopover()
      for (const { right, middle, spot } of placed) {
        const beside = right + 2, over = right - spot.offsetWidth - 4
        spot.style.left = `${beside + spot.offsetWidth + 4 > innerWidth ? over : beside}px`
        spot.style.top = `${middle - spot.offsetHeight / 2}px`
      }
    }
    const redraw = () => {
      if (!shown()) return
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(show)
    }

    addEventListener("keydown", (e) => {
      if (e.key === HOLD) {
        if (!e.repeat && !e.altKey && !e.shiftKey) { clearTimeout(timer); timer = setTimeout(show, 400) }
        return
      }
      clearTimeout(timer)
      if (e.key === "Shift") return
      const held = e.ctrlKey || e.metaKey
      const key = held && e.key === "Enter" ? "ctrl+Enter" : e.key
      const reaches = !e.defaultPrevented && !e.isComposing && !e.altKey && (!held || shown() || key === "ctrl+Enter")
      const hit = reaches && working().get(key)
      if (!hit) return hide()
      e.preventDefault()
      if (hit.entry.run) hit.entry.run(e)
      else if (e.repeat) return
      else if (hit.el.matches(FIELD)) hit.el.focus()
      else hit.el.click()
      redraw()
    })
    addEventListener("keyup", (e) => { if (e.key === HOLD) hide() })
    addEventListener("pointerdown", hide, true)
    addEventListener("blur", hide)
    for (const moved of ["scroll", "resize", "transitionend"]) addEventListener(moved, redraw, true)

    for (const { keys, at } of list) if (typeof at === "string") document.querySelector(at)?.closest(".tool")?.querySelector(".tip > :first-child")?.append(" ", ...keys.map(chip))
    button.closest(".tool")?.querySelector(".tip > :first-child").append(" ", chip("?"))
  }
}
