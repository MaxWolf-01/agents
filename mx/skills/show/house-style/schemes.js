/* The colour scheme of a page: worn before the first paint, switched by a key, and picked on a card at the sun or
   moon. The page takes it whole and keeps nothing of day and night itself:

     <html data-kind="diffview">                in its head, on a diff alone: diffs keep a pick of their own
     <script src="schemes.js">                  in its head, so that no other scheme is painted first
     #scheme                                    a button, a sun by day and a moon by night; a click opens the card
     pageKeys([..., ...schemeKeys])             its keys, `i` and `I`; a page without keys.js calls flipScheme() for `i`

   The card offers every scheme the page's styles hold. The root wears the pick as data-theme="day|night" and
   data-day and data-night, a scheme's name each; `schemechange` on the window says it changed. ?theme=day|night opens
   the page in that half of the day until a pick. A pick holds for every page of the origin, the container hub and what
   it frames among them, but for a diff's, which is the diffs'; a diff in a frame follows the frame by day and by night
   until it has one. */
{
  const root = document.documentElement, DIFFS = "scheme:diffview", OF_DIFFS = root.dataset.kind === "diffview", KEY = OF_DIFFS ? DIFFS : "scheme"
  const DARK = "(prefers-color-scheme: dark)", half = (query) => (query.matches ? "night" : "day")
  const around = matchMedia(DARK) // in a frame, the frame's color-scheme
  const system = (() => { try { return top.matchMedia(DARK) } catch { return around } })()
  let store = {} // of a page opened as a file, and of one the browser keeps nothing for: a pick lasts while it is open
  try { if (location.protocol !== "file:") store = localStorage } catch {}
  let asked = ["day", "night"].find((half) => half === new URLSearchParams(location.search).get("theme"))
  let preview = {}, card
  let column // the one a way up or down began in, which a shorter row on it cuts short

  /* What is worn: { mode: "day" | "night", day: a scheme, night: a scheme }, the record in the store holding any of the
     three. The mode is kept only where the page would not wear it anyway, so that it goes on following what it follows:
     the system, or for a diff in a frame, the frame. */
  const read = (key = KEY) => { try { return JSON.parse(store[key]) ?? {} } catch { return {} } }
  const kept = () => ({ mode: half(around), day: "house", night: "house", ...read(), ...(asked && { mode: asked }) })
  const keep = (...changes) => {
    const record = Object.assign(read(), ...changes)
    if (record.mode === half(system) && (!OF_DIFFS || half(around) === half(system))) delete record.mode
    store[KEY] = JSON.stringify(record)
  }
  // A page rendered by an mx up to 1.3.0 keeps a pick under scheme:<its kind>, and wears that before `scheme`.
  const ofEarlier = (key) => key.startsWith("scheme:") && key !== DIFFS
  const takeEarlier = () => {
    const keys = OF_DIFFS ? [] : Object.keys(store).filter(ofEarlier)
    if (keys.length) keep(...keys.map(read))
    for (const key of keys) delete store[key]
  }
  const pick = (change) => {
    keep(change)
    asked = undefined
    wear({})
  }

  const wear = (shown = preview) => {
    preview = shown
    const { mode: theme, day, night } = { ...kept(), ...preview }
    const was = JSON.stringify(root.dataset)
    Object.assign(root.dataset, { theme, day, night })
    if (card) draw()
    if (JSON.stringify(root.dataset) !== was) dispatchEvent(new Event("schemechange"))
  }
  takeEarlier()
  wear()
  around.addEventListener("change", () => wear())
  addEventListener("storage", ({ key }) => {
    if (key && ofEarlier(key)) takeEarlier()
    else if (key && key !== KEY) return
    wear()
  })

  /* The card */
  const CSS = `
    .scheme-card { box-sizing: border-box; inset: auto; margin: 6px 8px; padding: 14px; border: 1px solid var(--edge); border-radius: var(--radius); background: var(--over); color: var(--body); font: 400 16px/1.4 var(--font-body);
      max-width: calc(100vw - 16px); position-area: bottom span-left; position-try-fallbacks: flip-inline, flip-block, flip-block flip-inline; }
    .scheme-card:popover-open { display: grid; gap: 14px; }
    .scheme-card > div { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
    .scheme-card svg { flex: none; width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
    .scheme-card > div > svg { margin-right: 4px; color: var(--muted); }
    .scheme-card button { padding: 0; border: 0; border-radius: 5px; background: none; color: var(--muted); font: 400 13px/1.3 var(--font-mono); text-align: center; cursor: pointer; transition: color 150ms; }
    .scheme-card button:hover, .scheme-card [aria-pressed=true] { color: var(--strong); }
    .scheme-card button:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
    .scheme-card i { position: relative; display: block; width: 72px; height: 46px; margin-bottom: 5px; overflow: hidden; border: 1px solid var(--edge); border-radius: 5px; font: 600 17px/42px var(--font-body); background: var(--ground-of); color: var(--ink-of); }
    .scheme-card i::after { content: ""; position: absolute; inset: auto 0 0; height: 5px; background: linear-gradient(90deg, var(--one) 25%, var(--two) 0 50%, var(--three) 0 75%, var(--four) 0); }
    .scheme-card [aria-pressed=true] i { outline: 2px solid var(--accent); outline-offset: 2px; }
    .scheme-card [data-day] { --ground-of: var(--day-ground); --ink-of: var(--day-strong); --one: var(--day-accent); --two: var(--day-blue); --three: var(--day-orange); --four: var(--day-purple); }
    .scheme-card [data-night] { --ground-of: var(--night-ground); --ink-of: var(--night-strong); --one: var(--night-accent); --two: var(--night-blue); --three: var(--night-orange); --four: var(--night-purple); }
    @media (prefers-reduced-motion: reduce) { .scheme-card button { transition: none; } }`
  const ICONS = {
    night: '<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/>',
    day: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  }
  const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`
  const called = (name) => name[0].toUpperCase() + name.slice(1).replaceAll("-", " ")

  /* The schemes the page's styles hold, by the half of the day each is for: the house in both, where a page opened as a
     file cannot read the styles it links. */
  const held = () => {
    const names = { night: new Set(["house"]), day: new Set(["house"]) }
    const look = (sheet) => {
      let rules = []
      try { rules = sheet.cssRules } catch {}
      for (const { styleSheet, selectorText } of rules) {
        if (styleSheet) look(styleSheet)
        for (const [, half, name] of selectorText?.matchAll(/(?:^|, )\[data-(day|night)="([\w-]+)"\]$/g) ?? []) names[half].add(name)
      }
    }
    for (const sheet of document.styleSheets) look(sheet)
    return names
  }

  const samples = () => [...card.querySelectorAll("[aria-pressed]")]
  const draw = () => {
    const { mode, [mode]: name } = kept()
    for (const el of samples()) {
      el.autofocus = el.dataset.half === mode && el.value === name // where the keyboard lands as the card opens
      el.setAttribute("aria-pressed", el.autofocus)
    }
  }
  const make = () => {
    document.head.append(Object.assign(document.createElement("style"), { textContent: CSS }))
    card = Object.assign(document.createElement("div"), { className: "scheme-card", popover: "auto" })
    card.setAttribute("role", "dialog")
    card.setAttribute("aria-label", "colour schemes")
    card.innerHTML = Object.entries(held()).map(([half, names]) => `<div>${icon(half)}${[...names].map((name) =>
      `<button type="button" aria-pressed="false" data-half="${half}" value="${name}" aria-label="${called(name)}, by ${half}"><i data-${half}="${name}" aria-hidden="true">Aa</i>${called(name)}</button>`).join("")}</div>`).join("")
    const over = (e) => { const el = e.target.closest("[aria-pressed]"); wear(el ? { mode: el.dataset.half, [el.dataset.half]: el.value } : {}) }
    for (const type of ["pointerover", "focusin"]) card.addEventListener(type, over)
    card.addEventListener("focusin", () => { column = undefined })
    for (const type of ["pointerleave", "focusout"]) card.addEventListener(type, () => wear({}))
    card.addEventListener("click", (e) => {
      const el = e.target.closest("button")
      if (el) pick({ mode: el.dataset.half, [el.dataset.half]: el.value })
    })
    card.addEventListener("keydown", (e) => {
      const across = { ArrowLeft: -1, ArrowRight: 1 }[e.key], down = { ArrowUp: -1, ArrowDown: 1 }[e.key]
      const rows = [...card.querySelectorAll("div")].map((row) => [...row.querySelectorAll("button")])
      const row = rows.findIndex((row) => row.includes(document.activeElement)), at = rows[row].indexOf(document.activeElement)
      if (["Enter", " "].includes(e.key)) return e.stopPropagation() // the button's own, and no key of the page's
      if (e.key === "Escape") card.hidePopover()
      else if (across) rows[row][at + across]?.focus()
      else if (down) {
        const keep = column ?? at, to = rows[row + down]
        to?.[Math.min(keep, to.length - 1)].focus()
        column = keep
      } else return
      e.preventDefault()
      e.stopPropagation()
    })
    card.addEventListener("beforetoggle", () => wear({}))
    document.body.append(card)
    draw()
  }
  // Before the click acts: the card is the button's popover, which the browser opens, closes and hangs at it.
  addEventListener("click", (e) => {
    const button = e.target.closest?.("#scheme")
    if (!button) return
    if (!card) make()
    button.style.anchorName = card.style.positionAnchor = "--scheme"
    button.popoverTargetElement = card
  }, true)

  window.flipScheme = () => pick({ mode: kept().mode === "night" ? "day" : "night" })
  window.schemeKeys = [
    { key: "i", short: "day, night", does: "day or night", at: "#scheme", run: () => flipScheme() },
    { key: "I", short: "scheme", does: "pick a colour scheme", at: "#scheme" },
  ]
}
