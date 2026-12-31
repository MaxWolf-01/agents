// The turns' scroll bar, at the pane's right edge, over the marks the renderer wrote into it (`ticks`): each sits at its
// turn's height, a turn the reader asked something in carries the state of its question, a diamond says that a turn put a question
// to the reader and a check that something landed in it (`data-marks`), and a card beside the pointer says which turn it is
// and what each mark means. A click takes the turns to that turn, a drag moves them. A finger hovers over nothing, so its tap
// leaves the card there until the next press.
;(() => {
  const bar = document.getElementById("scroll-bar")
  if (!bar) return
  const thumb = bar.querySelector(".thumb")
  const fly = Object.assign(document.createElement("div"), { className: "fly", id: "scroll-bar-card", hidden: true })
  document.body.append(fly)
  const RANK = ["fresh", "none", "read"]  // of several questions in a turn, whose state its mark shows
  const askedIn = (b) => asks.rows.filter((row) => row.dataset.turn === (b.dataset.turn ?? b.id) && row.dataset.context === (b.dataset.context ?? ""))
  const scale = () => pane.scrollHeight / bar.clientHeight  // px of the turns to one of the bar
  let at = []  // each block's height in the bar, in px
  const stops = ends.map((end) => ({ end, mark: Object.assign(document.createElement("span"), { className: "stop-mark" }) }))
  bar.append(...stops.map((s) => s.mark))

  const SHAPE = {
    open: "M5.5 .8 10.2 5.5 5.5 10.2 .8 5.5Z", answered: "M5.5 1.3 9.7 5.5 5.5 9.7 1.3 5.5Z", landed: "M1.5 6 4.3 8.8 9.6 2.4",
  }
  const shape = (kind) => `<svg class="mk" data-kind="${kind}" viewBox="0 0 11 11" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${SHAPE[kind]}"/></svg>`
  const sentSince = (m) => (m.kind === "open" && handles.has(m.item) && answeredSince(m.item)
    ? { ...m, kind: "answered", answer: sentAnswer(pastRows.find((r) => r.dataset.handle === m.item)) } : m)
  let marks = [], drawn = []  // what each turn's marks stand for; the marks in the bar, each with the place of its turn
  const drawMarks = () => {
    // an item a later context took over is marked at the oldest turn that has it, in the state the newest gives it
    const written = ticks.map((t) => JSON.parse(t.dataset.marks ?? "[]")), key = (m) => `${m.item} ${m.words}`
    const newest = new Map(), oldest = new Map()
    written.forEach((some, n) => some.filter((m) => m.item).forEach((m) => {
      if (!newest.has(key(m))) newest.set(key(m), blocks[n].dataset.context ? m : sentSince(m))
      oldest.set(key(m), n)
    }))
    marks = written.map((some, n) => some.filter((m) => !m.item || oldest.get(key(m)) === n).map((m) => newest.get(key(m)) ?? m))
    drawn.forEach(({ el }) => el.remove())
    drawn = marks.flatMap((some, n) => [["open", "answered"].find((k) => some.some((m) => m.kind === k)), some.some((m) => m.kind === "landed") && "landed"]
      .filter(Boolean).map((kind) => ({ n, el: document.createRange().createContextualFragment(shape(kind)).firstElementChild })))
    bar.append(...drawn.map(({ el }) => el))
    drawn.forEach(({ el, n }) => (el.style.top = ticks[n].style.top))
    drawStates()
  }

  const place = () => {
    thumb.style.top = `${pane.scrollTop / scale()}px`
    thumb.style.height = `${pane.clientHeight / scale()}px`
  }
  const draw = () => {
    if (!bar.checkVisibility()) return
    at = blocks.map((b) => offsetIn(boxOf(b)) / scale() + 5)
    ticks.forEach((t, n) => (t.style.top = `${at[n]}px`))
    drawn.forEach(({ el, n }) => (el.style.top = `${at[n]}px`))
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
    t.setAttribute("aria-label", [`${t.textContent}.`, ...marks[n].map((m) => `${says(m)}: ${m.words}.`), ...rows.map((row) => `You asked: ${titleOf(row)} ${asks.MEANS[asks.stateOf(row)][0]}.`)].join(" "))
  })
  const SHORT = 60  // characters of an answer the card shows
  const says = ({ kind, item, answer, when }) => kind === "landed" ? `Landed ${when}` : kind === "open" ? `${item}, open`
    : `${item}, answered${answer ? `: ${answer.length > SHORT ? `${answer.slice(0, SHORT)}…` : answer}` : ""}`
  const titleOf = (row) => row.querySelector(".ask-q").textContent
  const sizes = new ResizeObserver(draw)
  for (const el of [pane, pane.querySelector(".turns")]) sizes.observe(el)
  pane.addEventListener("scroll", place, { passive: true })
  addEventListener("asks", drawStates)
  addEventListener("items", drawMarks)
  addEventListener("turns", () => { drawMarks(); draw() })
  drawMarks()

  // ---- what lies under the pointer: a mark within its reach, else the turn that spans the height

  const REACH = 7, FINGER = 16  // px
  const under = (e) => {
    const reach = e.pointerType === "touch" ? FINGER : REACH
    const y = e.clientY - bar.getBoundingClientRect().top
    const near = at.map((top, n) => ({ n, off: Math.abs(top - y) })).filter(({ n, off }) => (ticks[n].dataset.state || marks[n].length) && off <= reach).sort((a, b) => a.off - b.off)[0]
    return near ? near.n : Math.max(0, at.findLastIndex((top) => top <= y + 1))
  }
  const MOST = 3  // of each kind the card names
  const line = (mark, about, words) => `<div class="fly-line">${mark}<span><em>${esc(about)}</em>${esc(words)}</span></div>`
  const most = (some, draw) => some.slice(0, MOST).map(draw).join("") + (some.length > MOST ? `<div class="says">and ${some.length - MOST} more</div>` : "")
  const show = (e) => {
    const n = under(e), t = ticks[n]
    if (!t) return
    const asked = askedIn(blocks[n]), of = (kind) => most(marks[n].filter((m) => m.kind === kind), (m) => line(shape(kind), says(m), m.words))
    fly.innerHTML = `<span class="v-meta">${esc([t.querySelector(".of").textContent, t.dataset.when].filter(Boolean).join(" · "))}</span>${esc(t.querySelector(".hl").textContent)}` +
      of("open") + of("answered") + of("landed") +
      most(asked, (row) => { const s = asks.stateOf(row); return line(`<span data-state="${s}"><span class="ask-state"></span></span>`, `You asked. ${asks.MEANS[s][0]}`, titleOf(row)) })
    fly.hidden = false
    fly.style.right = `${innerWidth - bar.getBoundingClientRect().left + 6}px`
    fly.style.top = `${Math.max(8, Math.min(innerHeight - fly.offsetHeight - 8, e.clientY - 18))}px`
  }
  const hide = () => (fly.hidden = true)

  // ---- a click and a drag

  let held = null  // the press under way: where it began, the scroll it moves from, and whether it has become a drag
  bar.addEventListener("pointerdown", (e) => {
    if (e.button) return
    bar.setPointerCapture(e.pointerId)
    const y = e.clientY - bar.getBoundingClientRect().top, onThumb = y >= thumb.offsetTop && y <= thumb.offsetTop + thumb.offsetHeight
    held = { y: e.clientY, from: onThumb ? pane.scrollTop : y * scale() - pane.clientHeight / 2, drags: false }
    show(e)
  })
  bar.addEventListener("pointermove", (e) => {
    if (held && (held.drags ||= Math.abs(e.clientY - held.y) > 3)) {
      follow = "scroll"
      pane.scrollTop = held.from + (e.clientY - held.y) * scale()
    }
    show(e)
  })
  bar.addEventListener("pointerup", (e) => {
    if (held && !held.drags) focusBlock(under(e))
    if (e.pointerType === "touch" && held?.drags) hide()
    held = null
  })
  bar.addEventListener("pointercancel", () => { held = null; hide() })
  bar.addEventListener("pointerleave", (e) => { if (e.pointerType !== "touch") hide() })
  document.addEventListener("pointerdown", hide, true)
  bar.addEventListener("wheel", (e) => { follow = "scroll"; pane.scrollTop += e.deltaY }, { passive: true })
})()
