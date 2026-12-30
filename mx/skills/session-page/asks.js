// What the reader asked to understand something: the list under their tasks. page.js, which comes after it, keeps what
// is marked and staged here with the rest of the staging (`state.asks`, `state.again`), and its `draw` draws the list.
//
// A question is pinned until the reader marks it seen, which is a press of its own: opening one only reads it.
// One that an earlier context answered stands in a fold below the others, unless the reader pinned it from there.
// `state.asks[id]`: {seen: marked seen, read: opened with its answer there, kept: pinned from the fold}. `state.again[id]`:
// the text that asks it again.
const asks = (() => {
  const box = document.getElementById("asks"), list = document.getElementById("asks-list")
  const fold = document.getElementById("asks-earlier"), foldHead = fold?.querySelector("summary")
  const review = document.getElementById("review")
  const rows = box ? [...list.querySelectorAll(".ask")] : []  // the newest turn first, as rendered
  const idOf = (row) => row.dataset.ask
  const marks = (row) => state.asks[idOf(row)] || {}
  const earlier = (row) => row.dataset.earlier === "1"
  const pinned = (row) => (earlier(row) ? !!marks(row).kept : !marks(row).seen)
  const folded = (row) => earlier(row) && !pinned(row)

  const MEANS = {
    fresh: ["Not opened yet", "It has an answer."],
    none: ["No answer yet", "It gets one here once a turn answers it."],
    read: ["Opened", "It has an answer, and you opened it."],
  }
  // the pin's title and what a press does, on hover, and the button's words
  const PIN = {
    "own pinned": ["Pinned: mark it seen", "It stays above the others until you mark it seen, opened or not.", "mark seen"],
    "own not": ["Seen: pin it again", "It goes back above the ones you have seen.", "pin again"],
    "earlier pinned": ["Pinned: unpin it", "You pinned it from before a handoff, so it stays here over later ones too. Unpinned, it goes back into the fold below.", "unpin"],
    "earlier not": ["Not pinned: pin it", "It goes above, among the pinned ones, and stays there over later handoffs too, until you unpin it.", "pin"],
  }
  const stateOf = (row) => (row.dataset.answered === "0" ? "none" : marks(row).read ? "read" : "fresh")

  const mark = (row, patch) => {
    if (reading()) return false
    state.asks[idOf(row)] = { ...marks(row), ...patch }
    persist()
    draw()
    return true
  }
  const again = (row) => {
    if (reading()) return
    const id = idOf(row), staged = id in state.again
    if (staged) delete state.again[id]
    else state.again[id] = row.dataset.words
    persist()
    draw()
    say(staged ? "taken out of your next message" : "goes with your next message: r shows it, to edit or take out")
  }
  const pin = (row) => {
    const all = stops(), n = all.indexOf(headOf(row)), held = row.contains(document.activeElement)
    if (!mark(row, earlier(row) ? { kept: !pinned(row) } : { seen: pinned(row) })) return
    if (!pinned(row)) row.open = false
    if (held) [all[n + 1], all[n - 1], headOf(row), foldHead].find((head) => head?.checkVisibility())?.focus({ preventScroll: true })
  }

  const putBack = new Set()  // rows a reload opened again, whose answer may be new to the reader

  // ---- the list

  const SHOWN = 8  // of the pinned ones and of the seen ones, before the rest is asked for
  const whole = new Set()  // the groups shown whole
  const headOf = (row) => row.querySelector("summary")
  // what the keys walk: the questions in view and the fold's head
  const stops = () => [...rows.map(headOf), foldHead].filter((head) => head.checkVisibility()).sort((a, b) => (a.compareDocumentPosition(b) & 4 ? -1 : 1))
  const el = (tag, cls, text) => Object.assign(document.createElement(tag), { className: cls, textContent: text })

  const dated = (some, says) => some.flatMap((row, n) => {
    const from = row.dataset.from
    return from === (n ? some[n - 1].dataset.from : "") ? [row] : [el("p", "ask-from v-meta", says(from)), row]
  })
  const order = () => {
    const out = []
    for (const group of ["pinned", "seen"]) {
      const some = rows.filter((row) => !folded(row) && pinned(row) === (group === "pinned"))
      const cut = whole.has(group) ? some.length : SHOWN
      if (out.length && some.length) out.push(el("div", "t-gap", ""))
      out.push(...dated(some.slice(0, cut), (from) => `before the handoff, ${from}`))
      if (some.length > cut) {
        const more = Object.assign(el("button", "ask-more", `${some.length - cut} more${group === "seen" ? " you have seen" : ""}`), { type: "button" })
        more.addEventListener("click", () => { whole.add(group); drawList(); headOf(some[cut]).focus() })
        out.push(more)
      }
    }
    return out
  }
  const same = (into, now) => now.length === into.children.length && now.every((x, i) => x === into.children[i])
  const drawList = () => {
    const held = box.contains(document.activeElement) ? document.activeElement : null, away = rows.filter(folded)
    for (const [into, now] of [[list, order()], [fold.lastElementChild, dated(away, (from) => from)]]) if (!same(into, now)) into.replaceChildren(...now)
    foldHead.querySelector("b").textContent = away.length
    fold.hidden = !away.length
    if (held?.isConnected && held !== document.activeElement) held.focus({ preventScroll: true })
  }
  const set = (el, title, more) => { el.dataset.tip = `${title}\n${more}`; el.setAttribute("aria-label", title) }
  const drawRow = (row) => {
    const as = stateOf(row), up = pinned(row), staged = idOf(row) in state.again
    row.dataset.state = as
    row.classList.toggle("seen", !up)
    set(row.querySelector(".ask-state"), ...MEANS[as])
    const [icon, word] = row.querySelectorAll('[data-ask-act="pin"]'), act = row.querySelector('[data-ask-act="again"]')
    const [title, more, does] = PIN[`${earlier(row) ? "earlier" : "own"} ${up ? "pinned" : "not"}`]
    set(icon, title, `${more} s does it too.`)
    word.lastElementChild.textContent = does
    word.dataset.tip = icon.dataset.tip
    act.classList.toggle("on", staged)
    act.setAttribute("aria-pressed", staged)
    act.lastElementChild.textContent = staged ? "goes with your next message" : "ask again with your next message"
    act.dataset.tip = staged ? "Take it out\nIt is staged for your next message; r shows it." : "Ask again\nStages your question, in your words and with its turn, for your next message. You can edit it there or take it out. Nothing is sent now."
  }
  const drawAll = () => { if (box) { rows.forEach(drawRow); drawList(); window.dispatchEvent(new Event("asks")) } }

  if (box) {
    // a click on a control in the row's head opens and closes nothing
    box.addEventListener("click", (e) => {
      const act = e.target.closest("[data-ask-act]")
      if (!act) return
      e.preventDefault()
      const row = act.closest(".ask")
      act.dataset.askAct === "pin" ? pin(row) : again(row)
    })
    fold.addEventListener("toggle", () => refade())
    rows.forEach((row) => row.addEventListener("toggle", () => {
      if (!putBack.delete(row) && row.dataset.answered === "1" && !marks(row).read) read.then(() => mark(row, { read: true }))
      refade()
    }))
  }

  // ---- the keys, while the focus is in the list

  const step = (by) => {
    const all = stops(), at = document.activeElement.closest?.(".ask, .asks-earlier")?.querySelector("summary")
    const to = all[Math.max(0, Math.min(all.length - 1, all.indexOf(at) + by))]
    if (!to) return
    to.focus({ preventScroll: true })
    keepInView(waiting, to, waiting.querySelector(".t-head").offsetHeight)
  }
  const key = (e) => {
    const row = document.activeElement === foldHead ? fold : document.activeElement?.closest?.(".ask")
    if (!row) return false
    switch (e.key) {
      case "j": case "k": step(e.key === "j" ? 1 : -1); return true
      case "o": row.open = !row.open; return true
      case "Enter": if (!document.activeElement.matches("summary")) return false; row.open = !row.open; return true
      case "s": if (row !== fold) pin(row); return true
      case "w": if (row !== fold) again(row); return true
      case "Escape": document.activeElement.blur(); return true
    }
    return false
  }

  // ---- what is asked again, in the batch

  const texts = () => Object.values(state.again).map((text) => text.trim()).filter(Boolean)
  const titleOf = (id) => rows.find((row) => idOf(row) === id)?.querySelector(".ask-q").textContent || "your question"
  const reviewed = () => Object.entries(state.again).map(([id, text]) =>
    `<div class="again" data-again="${esc(id).replace(/"/g, "&quot;")}"><textarea class="note-in" rows="2" aria-label="ask again: ${esc(titleOf(id)).replace(/"/g, "&quot;")}">${esc(text)}</textarea>` +
    `<button type="button" class="ask-act" data-tip="Take it out\nIt stays in the list of what you asked.">${rows[0]?.querySelector('[data-ask-act="again"] svg').outerHTML || ""}take it out</button></div>`).join("")
  const editing = () => !!document.activeElement?.closest?.(".again textarea")
  review.addEventListener("input", (e) => {
    const one = e.target.closest(".again")
    if (!one || reading()) return
    state.again[one.dataset.again] = e.target.value
    persist()
    waitingWords()
  })
  review.addEventListener("keydown", (e) => {
    if (!e.target.closest(".again textarea") || e.shiftKey || (e.key !== "Enter" && e.key !== "Escape")) return
    e.preventDefault()
    e.stopPropagation()
    review.focus({ preventScroll: true })
  })
  review.addEventListener("focusout", (e) => {
    if (!e.target.closest(".again textarea")) return
    for (const [id, text] of Object.entries(state.again)) if (!text.trim()) { delete state.again[id]; persist() }
    setTimeout(settle)
  })
  const settle = () => {
    // a redraw between a button's press and its release takes the click
    if (review.matches(":active")) return addEventListener("pointerup", () => setTimeout(settle), { once: true })
    if (!reloadWouldLose()) { draw(); if (hub) parent.pageFree?.(window) }
  }
  review.addEventListener("click", (e) => {
    const b = e.target.closest(".again .ask-act")
    if (!b || reading()) return
    delete state.again[b.closest(".again").dataset.again]
    persist()
    draw()
    review.focus({ preventScroll: true })
  })
  const sent = (text) => { for (const [id, asked] of Object.entries(state.again)) if (text.includes(`\n${asked.trim()}\n`)) delete state.again[id] }

  // What was marked and staged on the pages of the contexts before this one, the nearest first, comes along once. What is
  // staged there leaves that page, or both would send it.
  const bring = async () => {
    for (const session of box ? JSON.parse(box.dataset.before) : []) {
      if (state.brought.includes(session)) continue
      try {
        const doc = await stagedOf(session)
        state.asks = { ...doc.asks, ...state.asks }
        state.again = { ...doc.again, ...state.again }
        state.brought = [...state.brought, session]
        if (!(await persist())) continue
        if (Object.keys(doc.again || {}).length) await stageOn(session, { ...doc, again: {} })
      } catch (e) {
        if (!e.message.startsWith("no unit")) say(`what you marked before the handoff may not all be here: ${e.message}`)
      }
    }
  }

  return {
    draw: drawAll, key, texts, reviewed, editing, sent, bring, step: () => step(1), rows, stateOf, MEANS,
    open: () => ({ rows: rows.filter((row) => row.open).map(idOf), fold: !!fold?.open }),
    reopen: ({ rows: ids, fold: unfolded }) => {
      if (fold) fold.open = unfolded
      rows.forEach((row) => { if (ids.includes(idOf(row)) && !row.open) { putBack.add(row); row.open = true } })
    },
  }
})()
