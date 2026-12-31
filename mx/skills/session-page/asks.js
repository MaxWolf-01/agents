// What the reader asked to understand something: a list in the question rail. page.js, which comes after it, keeps what
// is marked and staged here with the rest of the staging (`state.asks`, `state.replies`), and its `draw` draws the list.
//
// A question is pinned until the reader marks it seen, which is a press of its own: opening one only reads it.
// One that an earlier context answered stays pinned where the reader had opened it and not marked it seen; the others of that
// context stand in a fold below, from where a press pins one again.
// `state.asks[id]`: {seen: marked seen, read: opened with its answer there, kept: pinned after its context's end, or not, whatever
// the other two say}. `state.replies[id]`:
// {from: the turn it was asked in, quote: the reader's words there, words: what they reply}, no words where they ask it again.
const asks = (() => {
  const box = document.getElementById("asks"), list = document.getElementById("asks-list")
  const fold = document.getElementById("asks-earlier"), foldHead = fold?.querySelector("summary")
  const review = document.getElementById("review")
  const rows = box ? [...list.querySelectorAll(".ask")] : []  // the newest turn first, as rendered
  const idOf = (row) => row.dataset.ask
  const marks = (row) => state.asks[idOf(row)] || {}
  const earlier = (row) => row.dataset.earlier === "1"
  const pinned = (row) => (earlier(row) ? marks(row).kept ?? (!!marks(row).read && !marks(row).seen) : !marks(row).seen)
  const folded = (row) => earlier(row) && !pinned(row)
  const groupOf = (row) => (folded(row) ? "fold" : pinned(row) ? "pinned" : "seen")
  // The group each row is drawn in, from when the marks were read: a press marks a row where it stands, and the next load moves it.
  let drawn = null
  const drawnIn = (row) => drawn?.get(row) ?? groupOf(row)
  const leaves = (row) => drawnIn(row) !== groupOf(row)
  const GOES = { pinned: "above, among the pinned ones", seen: "below, among the ones you have seen", fold: "into the fold below" }

  const MEANS = {
    fresh: ["Not opened yet", "It has an answer."],
    none: ["No answer yet", "It gets one here once a turn answers it."],
    read: ["Opened", "It has an answer, and you opened it."],
  }
  // the pin's title and what a press does, on hover, and the button's words
  const PIN = {
    "own pinned": ["Pinned: mark it seen", "It stays above the others until you mark it seen. A handoff puts it into the fold below only if you have not opened it.", "mark seen"],
    "own not": ["Seen: pin it again", "It goes back above the ones you have seen.", "pin again"],
    "earlier pinned": ["Pinned: mark it seen", "It is from before a handoff and stays here over later ones too, until you mark it seen. Then it goes into the fold below.", "mark seen"],
    "earlier not": ["Not pinned: pin it", "It goes above, among the pinned ones, and stays there over later handoffs too, until you mark it seen.", "pin"],
  }
  const stateOf = (row) => (row.dataset.answered === "0" ? "none" : marks(row).read ? "read" : "fresh")

  const mark = (row, patch) => {
    if (reading()) return false
    state.asks[idOf(row)] = { ...marks(row), ...patch }
    persist()
    draw()
    return true
  }
  const reply = (row) => {
    if (reading()) return
    const id = idOf(row)
    if (!(id in state.replies)) {
      state.replies[id] = { from: row.dataset.place, quote: row.dataset.words, words: "" }
      persist()
    }
    draw()
    if (boxed()) return hub.reply(window, id)
    openReview()
    ;[...review.querySelectorAll(".reply-to")].find((one) => one.dataset.reply === id).querySelector("textarea").focus()
  }
  const pin = (row) => {
    const all = stops(), n = all.indexOf(headOf(row)), held = row.contains(document.activeElement)
    if (!mark(row, earlier(row) ? { kept: !pinned(row) } : { seen: pinned(row) })) return
    if (!pinned(row)) setOpen(row, false)
    say(leaves(row) ? `${pinned(row) ? "pinned" : "seen"}: it goes ${GOES[groupOf(row)]} when the page next loads` : "")
    if (held) [all[n + 1], all[n - 1], headOf(row), foldHead].find((head) => head?.checkVisibility())?.focus({ preventScroll: true })
  }

  const putBack = new Set()  // rows a reload opened again, whose answer may be new to the reader

  // ---- the list

  const SHOWN = 8  // of the pinned ones and of the seen ones, before the rest is asked for
  let whole = new Set()  // the groups shown whole
  let wereInView = []  // the questions the reader had in view as the page loaded, which newer ones push out of no group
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
      const some = rows.filter((row) => drawnIn(row) === group)
      const cut = whole.has(group) ? some.length : Math.max(SHOWN, 1 + some.findLastIndex((row) => wereInView.includes(idOf(row))))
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
    const held = box.contains(document.activeElement) ? document.activeElement : null, away = rows.filter((row) => drawnIn(row) === "fold")
    for (const [into, now] of [[list, order()], [fold.lastElementChild, dated(away, (from) => from)]]) if (!same(into, now)) into.replaceChildren(...now)
    foldHead.querySelector("b").textContent = away.length
    const unopened = away.filter((row) => stateOf(row) === "fresh").length
    foldHead.querySelector(".asks-unopened").textContent = unopened ? `, ${unopened} not opened yet` : ""
    fold.hidden = !away.length
    if (held?.isConnected && held !== document.activeElement) held.focus({ preventScroll: true })
  }
  const set = (el, title, more) => { el.dataset.tip = `${title}\n${more}`; el.setAttribute("aria-label", title) }
  const drawRow = (row) => {
    const as = stateOf(row), up = pinned(row), staged = idOf(row) in state.replies
    row.dataset.state = as
    row.classList.toggle("seen", !up)
    set(row.querySelector(".ask-state"), ...MEANS[as])
    const [icon, word] = row.querySelectorAll('[data-ask-act="pin"]'), act = row.querySelector('[data-ask-act="reply"]')
    const [title, more, does] = PIN[`${earlier(row) ? "earlier" : "own"} ${up ? "pinned" : "not"}`]
    set(icon, title, `${leaves(row) ? `It stays here until the page next loads, and then goes ${GOES[groupOf(row)]}.` : more} s does it too.`)
    word.lastElementChild.textContent = does
    word.dataset.tip = icon.dataset.tip
    act.classList.toggle("on", staged)
    act.dataset.tip = staged ? "Go to your reply\nIt goes with your next message. w does it too." : "Reply\nQuotes this question where you type, for your words under it. With none, it is asked again. Nothing is sent now. w does it too."
  }
  const drawAll = () => { if (box) { if (loaded) drawn ??= new Map(rows.map((row) => [row, groupOf(row)])); rows.forEach(drawRow); drawList(); window.dispatchEvent(new Event("asks")) } }

  if (box) {
    // a click on a control in the row's head opens and closes nothing
    box.addEventListener("click", (e) => {
      const act = e.target.closest("[data-ask-act]")
      if (!act) return
      e.preventDefault()
      const row = act.closest(".ask")
      act.dataset.askAct === "pin" ? pin(row) : reply(row)
    })
    fold.addEventListener("toggle", () => refade())
    rows.forEach((row) => row.addEventListener("toggle", () => {
      if (!putBack.delete(row) && row.dataset.answered === "1" && !marks(row).read) read.then(() => mark(row, { read: true, ...(folded(row) && { kept: false }) }))  // opened in the fold, it stays there
      refade()
    }))
  }

  // ---- what the keys step through, while the focus is in the list

  const step = (by) => {
    const all = stops(), at = document.activeElement.closest?.(".ask, .asks-earlier")?.querySelector("summary")
    const to = all[Math.max(0, Math.min(all.length - 1, all.indexOf(at) + by))]
    if (!to) return
    to.focus({ preventScroll: true })
    keepInView(questionRail, to, railHead(questionRail).offsetHeight)
  }
  // the question the focus is in, or the fold whose head has it
  const here = () => document.activeElement?.closest?.(".ask") ?? (foldHead && document.activeElement === foldHead ? fold : null)

  // ---- the replies, in the batch

  const flat = (text) => text.split(/\s+/).filter(Boolean).join(" ")
  const attr = (text) => esc(text).replace(/"/g, "&quot;")
  const rowOf = (id) => rows.find((row) => idOf(row) === id)
  // a turn is named as this page names it, where the question is still listed
  const fromOf = (id) => rowOf(id)?.dataset.place ?? state.replies[id].from
  const replies = () => Object.entries(state.replies).map(([id, r]) => ({ id, from: fromOf(id), quote: flat(r.quote), words: r.words }))
  // What the session gets of one, which `quotes` below reads back in the message sent.
  const HEAD = /^(?:On|Again,) my question from (turn (\d+)|the turn of [\d-]+ [\d:]+)(?: of session (\w+) \([\d-]+\))?:$/
  const written = ({ from, quote, words }) => {
    const own = words.trim()
    if (!quote) return own
    return `${own ? "On" : "Again,"} my question from ${from}:\n> ${quote}${own && `\n\n${own}`}`
  }
  const texts = () => replies().map(written).filter(Boolean)
  const setWords = (id, words) => {
    if (!(id in state.replies) || state.replies[id].words === words) return
    if (words === null) delete state.replies[id]
    else state.replies[id].words = words
    persist()
  }
  // Whether the hub's box holds the replies; the review does where it cannot.
  const boxed = () => hub?.boxed?.(window) === true
  const unboxed = () => (boxed() ? 0 : texts().length)
  const quoted = ({ from, quote }) => quote && `<button type="button" class="quoted" data-tip="Go to the question\nIn its turn.">` +
    `<span class="v-meta">${esc(from)}</span><span class="quoted-words">${esc(quote)}</span></button>`
  const reviewed = () => boxed() ? "" : replies().map((r) =>
    `<div class="reply-to" data-reply="${attr(r.id)}">${quoted(r)}<button type="button" class="ib" data-out aria-label="take the reply out" data-tip="Take it out\nThe question stays in the list of what you asked.">${document.querySelector("#card-dialog [data-act=close] svg").outerHTML}</button>` +
    `<textarea class="note-in" rows="1" aria-label="your reply to: ${attr(r.quote)}" placeholder="your reply; empty, the question is asked again">${esc(r.words)}</textarea></div>`).join("")
  const editing = () => !!document.activeElement?.closest?.(".reply-to textarea")
  review.addEventListener("input", (e) => {
    const one = e.target.closest(".reply-to")
    if (!one || reading()) return
    setWords(one.dataset.reply, e.target.value)
    waitingWords()
  })
  review.addEventListener("focusout", (e) => { if (e.target.closest(".reply-to textarea")) setTimeout(settle) })
  const settle = () => {
    // a redraw between a button's press and its release takes the click
    if (review.matches(":active")) return addEventListener("pointerup", () => setTimeout(settle), { once: true })
    if (!reloadWouldLose()) { draw(); if (hub) parent.pageFree?.(window) }
  }
  review.addEventListener("click", (e) => {
    const b = e.target.closest(".reply-to button")
    if (!b || reading()) return
    const id = b.closest(".reply-to").dataset.reply
    if (b.matches(".quoted")) return toReplied(id)
    setWords(id, null)
    draw()
    review.focus({ preventScroll: true })
  })
  const sent = (text) => { for (const r of replies()) if (written(r) && text.includes(`\n${written(r)}\n`)) delete state.replies[r.id] }

  // What a page's staging holds of them; a page from before there were replies kept each question asked again as a text, `again`.
  const ASKED_AGAIN = /^Again, from (?:turn \d+|the turn of [\d-]+ [\d:]+)(?: of session \w+ \([\d-]+\))?: /
  const kept = (doc) => ({
    ...Object.fromEntries(Object.entries(doc?.again || {}).filter(([, text]) => text.trim()).map(([id, text]) => {
      const row = rowOf(id), quote = row?.dataset.words ?? ""
      return [id, { from: row?.dataset.place ?? "", quote, words: row && text.replace(ASKED_AGAIN, "") === quote ? "" : text }]
    })),
    ...doc?.replies,
  })

  // ---- from a quote to its question

  const OWN = document.getElementById("session-id").dataset.session
  const contextOf = (block) => block.dataset.context ?? OWN
  // The turn, with the reader's message in it open where the words stand.
  const toWords = async (context, turn, words) => {
    if (open) closeDialog()
    if (context === OWN) await reveal(turn)
    else if (location.protocol !== "file:" && ends.some((end) => end.dataset.context === context)) await toContext(context, turn)
    const block = blocks.find((b) => contextOf(b) === context && (b.dataset.turn ?? b.id) === turn)
    if (!block) return say("the turn it was asked in is not on this page")
    const said = block.querySelector(".said.you")
    if (!said) return
    said.open = true
    const at = [...said.querySelectorAll(".msg > p")].find((p) => flat(p.innerText).includes(flat(words))) ?? said
    scrollTo(offsetIn(at) - MARGIN)
  }
  const toAsked = (id, words) => {
    const [context, asked] = id.split("/")
    return toWords(context, asked.slice(0, asked.lastIndexOf(".")), words)
  }
  const toReplied = (id) => toAsked(id, state.replies[id].quote)

  // Each quote in the messages sent, as the control the reader had before the send. What it stands for stays in the text,
  // which the hub holds against the message it sent.
  const quotes = (within) => {
    for (const p of within.querySelectorAll(".said.you .msg > p, #hub-sent .msg > p")) {
      const [head, br, quote] = p.childNodes, [whole, from, number, session] = head?.data?.match(HEAD) ?? []
      if (!whole || br?.nodeName !== "BR" || !quote?.data?.startsWith("> ")) continue
      const words = quote.data.slice(2)
      const link = Object.assign(el("button", "quoted", ""), { type: "button" })
      link.dataset.tip = "Go to the question\nIn its turn."
      link.append(el("span", "v-meta", whole), Object.assign(el("span", "", "> "), { hidden: true }), el("span", "quoted-words", words))
      link.addEventListener("click", () => {
        const block = link.closest("[data-block]")  // none around what the hub sent just now
        const context = session ? ends.find((end) => end.dataset.context.startsWith(session))?.dataset.context : block ? contextOf(block) : OWN
        const row = rows.find((row) => idOf(row).startsWith(`${context}/`) && row.dataset.place.startsWith(from) && flat(row.dataset.words) === words)
        row ? toAsked(idOf(row), words) : toWords(context, `t${number}`, words)
      })
      p.replaceWith(link)
    }
  }

  // What was marked and staged on the pages of the contexts before this one, the nearest first, comes along once. What is
  // staged there leaves that page, or both would send it.
  const bring = async () => {
    for (const session of box ? JSON.parse(box.dataset.before) : []) {
      if (state.brought.includes(session)) continue
      try {
        const doc = await stagedOf(session)
        state.asks = { ...doc.asks, ...state.asks }
        const came = kept(doc)
        state.replies = { ...came, ...state.replies }
        state.brought = [...state.brought, session]
        if (!(await persist())) continue
        if (Object.keys(came).length) await stageOn(session, { ...doc, again: {}, replies: {} })
      } catch (e) {
        if (!e.message.startsWith("no unit")) say(`what you marked before the handoff may not all be here: ${e.message}`)
      }
    }
  }

  return {
    draw: drawAll, here, pin, reply, replies, setWords, toReplied, texts, unboxed, reviewed, editing, sent, kept, quotes, bring, step, rows, stateOf, MEANS, leaves,
    open: () => ({ rows: rows.filter((row) => row.open).map(idOf), fold: !!fold?.open, whole: [...whole] }),
    reopen: ({ rows: ids, fold: unfolded, whole: groups = [] }, inView) => {
      whole = new Set(groups)
      wereInView = inView
      drawAll()
      if (fold) fold.open = unfolded
      rows.forEach((row) => { if (ids.includes(idOf(row)) && !row.open) { putBack.add(row); row.open = true } })
    },
  }
})()
