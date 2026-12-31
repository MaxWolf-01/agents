// The turns' scroll bar, at the pane's right edge, over the marks the renderer wrote into it (`ticks`): each sits at its
// turn's height, a turn the reader asked something in carries the state of its question, and a card beside the pointer says
// which turn it is and what the mark means. A click takes the turns to that turn, a drag moves them.
;(() => {
  const strip = document.getElementById("strip")
  if (!strip) return
  const thumb = strip.querySelector(".thumb")
  const fly = Object.assign(document.createElement("div"), { className: "fly", id: "strip-card", hidden: true })
  document.body.append(fly)
  const RANK = ["fresh", "none", "read"]  // of several questions in a turn, whose state its mark shows
  const askedIn = (b) => asks.rows.filter((row) => row.dataset.turn === (b.dataset.turn ?? b.id) && row.dataset.context === (b.dataset.context ?? ""))
  const scale = () => pane.scrollHeight / strip.clientHeight  // px of the turns to one of the bar
  let at = []  // each block's height in the bar, in px
  const stops = ends.map((end) => ({ end, mark: Object.assign(document.createElement("span"), { className: "stop-mark" }) }))
  strip.append(...stops.map((s) => s.mark))

  const place = () => {
    thumb.style.top = `${pane.scrollTop / scale()}px`
    thumb.style.height = `${pane.clientHeight / scale()}px`
  }
  const draw = () => {
    if (!strip.checkVisibility()) return
    at = blocks.map((b) => offsetIn(boxOf(b)) / scale() + 5)
    ticks.forEach((t, n) => (t.style.top = `${at[n]}px`))
    for (const { end, mark } of stops) {
      mark.hidden = end.hidden
      if (!end.hidden) mark.style.top = `${offsetIn(end) / scale() + 5}px`
    }
    place()
  }
  const drawStates = () => blocks.forEach((b, n) => {
    const rows = askedIn(b), states = rows.map(asks.stateOf), state = RANK.find((s) => states.includes(s)), t = ticks[n]
    if (state) t.dataset.state = state
    else delete t.dataset.state
    t.setAttribute("aria-label", [`${t.textContent}.`, ...rows.map((row) => `You asked: ${titleOf(row)} ${asks.MEANS[asks.stateOf(row)][0]}.`)].join(" "))
  })
  const titleOf = (row) => row.querySelector(".ask-q").textContent
  const sizes = new ResizeObserver(draw)
  for (const el of [pane, pane.querySelector(".turns")]) sizes.observe(el)
  pane.addEventListener("scroll", place, { passive: true })
  addEventListener("asks", drawStates)
  addEventListener("turns", () => { drawStates(); draw() })
  drawStates()

  // ---- what lies under the pointer: a question's mark within its reach, else the turn that spans the height

  const REACH = 7  // px
  const under = (e) => {
    const y = e.clientY - strip.getBoundingClientRect().top
    const near = at.map((top, n) => ({ n, off: Math.abs(top - y) })).filter(({ n, off }) => ticks[n].dataset.state && off <= REACH).sort((a, b) => a.off - b.off)[0]
    return near ? near.n : Math.max(0, at.findLastIndex((top) => top <= y + 1))
  }
  const MOST = 3  // questions the card names
  const show = (e) => {
    const n = under(e), t = ticks[n]
    if (!t) return
    const rows = askedIn(blocks[n])
    fly.innerHTML = `<span class="v-meta">${esc([t.querySelector(".of").textContent, t.dataset.when].filter(Boolean).join(" · "))}</span>${esc(t.querySelector(".hl").textContent)}` +
      (rows.length ? rows.slice(0, MOST).map((row) => { const s = asks.stateOf(row); return `<div class="fly-ask" data-state="${s}"><span class="ask-state"></span><span><em>You asked. ${asks.MEANS[s][0]}</em>${esc(titleOf(row))}</span></div>` }).join("") +
        (rows.length > MOST ? `<div class="says">and ${rows.length - MOST} more</div>` : "") : `<div class="says">A line is a turn you asked no question in.</div>`)
    fly.hidden = false
    fly.style.right = `${innerWidth - strip.getBoundingClientRect().left + 6}px`
    fly.style.top = `${Math.max(8, Math.min(innerHeight - fly.offsetHeight - 8, e.clientY - 18))}px`
  }
  const hide = () => (fly.hidden = true)

  // ---- a click and a drag

  let held = null  // the press under way: where it began, the scroll it moves from, and whether it has become a drag
  strip.addEventListener("pointerdown", (e) => {
    if (e.button) return
    strip.setPointerCapture(e.pointerId)
    const y = e.clientY - strip.getBoundingClientRect().top, onThumb = y >= thumb.offsetTop && y <= thumb.offsetTop + thumb.offsetHeight
    held = { y: e.clientY, from: onThumb ? pane.scrollTop : y * scale() - pane.clientHeight / 2, drags: false }
    show(e)
  })
  strip.addEventListener("pointermove", (e) => {
    if (held && (held.drags ||= Math.abs(e.clientY - held.y) > 3)) {
      follow = "scroll"
      pane.scrollTop = held.from + (e.clientY - held.y) * scale()
    }
    show(e)
  })
  strip.addEventListener("pointerup", (e) => {
    if (held && !held.drags) focusBlock(under(e))
    held = null
    if (e.pointerType !== "mouse") hide()
  })
  strip.addEventListener("pointercancel", () => { held = null; hide() })
  strip.addEventListener("pointerleave", hide)
  strip.addEventListener("wheel", (e) => { follow = "scroll"; pane.scrollTop += e.deltaY }, { passive: true })
})()
