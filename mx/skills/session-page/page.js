// The window never scrolls: the turns scroll in their own pane, and so do the question rail and the
// right rail, so every scroll here targets one of them.
const root = document.documentElement
const reduce = matchMedia("(prefers-reduced-motion: reduce)")
const behavior = () => (reduce.matches ? "auto" : "smooth")

const toast = document.getElementById("toast")
let toastTimer = null
// `stay` keeps the toast up until the next one, for a key that waits on more keys
const say = (text, stay = false) => {
  toast.textContent = text
  toast.classList.toggle("on", !!text)
  clearTimeout(toastTimer)
  if (!stay) toastTimer = setTimeout(() => toast.classList.remove("on"), 2200)
}

const pane = document.getElementById("turns-pane")
const rightRail = document.getElementById("right-rail")
const questionRail = document.getElementById("open-questions")
const blocks = [...pane.querySelectorAll("[data-block]")]
// a chat turn is a turn with nothing to open or close, so only a record's turn opens
const turns = blocks.filter((b) => b.matches("details.turn"))
const newest = [...document.querySelectorAll("[data-newest]")]

// automatic chat turns that follow each other are folded into a run, whose head stands for them while it is closed
const runs = [...pane.querySelectorAll(".run")]
const runOf = (b) => b?.closest(".run") ?? null
const shutOver = (b) => { const run = runOf(b); return run && !run.open ? run : null }
const boxOf = (b) => shutOver(b) ?? b

// ---- the pane's scroll: where a block sits in it, and which block the reader is on

const MARGIN = 6  // the px kept above a block scrolled to the top of the pane
const offsetIn = (el) => el.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop
// The pane follows the cursor after a key and the reader after a scroll of theirs: a wheel, a
// touch or a scrolling key (keys.js). Only then does the turn at the top become the turn they are on.
let follow = "cursor"
const scrollTo = (top, how = behavior()) => { follow = "cursor"; pane.scrollTo({ top, behavior: how }) }
const atTop = () => {
  const top = pane.getBoundingClientRect().top + MARGIN
  return blocks.find((b) => boxOf(b).getBoundingClientRect().bottom > top + 1) ?? blocks.at(-1)
}
const inView = () => {
  const p = pane.getBoundingClientRect()
  return blocks.find((b) => { const r = boxOf(b).getBoundingClientRect(); return r.bottom > p.top + MARGIN && r.top < p.bottom - MARGIN })
}
// a scroll inside `box` that brings `el` into its view, a third of the way down, where it is out of it;
// higher where that would cut off its bottom
const keepInView = (box, el, head = 0) => {
  const b = box.getBoundingClientRect(), r = el.getBoundingClientRect(), room = box.clientHeight - head
  if (r.top < b.top + head || r.bottom > b.bottom) box.scrollTop += r.top - b.top - head - Math.max(0, Math.min(room / 3, room - r.height))
}

// ---- the rails: what the reader looks at in one stays at its height, whatever is drawn, opened or closed around it

const rails = [questionRail, rightRail].filter(Boolean)
const railHead = (rail) => rail.querySelector(".t-head, .right-rail-head")
const measured = (rail) => rail.checkVisibility() && !rail.classList.contains("folded")
// Heights in a rail are px of its own, as its scrollTop is; the hub zooms a page, which scales a rect alone.
const heightIn = (rail, el, edge = "top") => {
  const box = rail.getBoundingClientRect()
  return (el.getBoundingClientRect()[edge] - box.top) / (box.height / rail.offsetHeight)
}
const roomIn = (rail, px) => rail.style.setProperty("--below", `${px}px`)
// Scrolls a rail to `top`, with room put under its rows where they end too early for it.
const scrollRail = (rail, top) => {
  const spare = rail.scrollHeight + rail.clientHeight + Math.abs(top)
  roomIn(rail, spare)
  const short = Math.ceil(top + rail.clientHeight - (rail.scrollHeight - spare)) + 2  // both heights are rounded
  roomIn(rail, top > 0 ? Math.max(0, short) : 0)
  rail.scrollTop = top
}
const standAt = (rail, el, height) => scrollRail(rail, rail.scrollTop + heightIn(rail, el) - height)
// the room goes as the reader scrolls up out of it
for (const rail of rails) rail.addEventListener("scroll", () => {
  const room = parseFloat(rail.style.getPropertyValue("--below")) || 0, below = Math.floor(rail.scrollHeight - rail.clientHeight - rail.scrollTop)
  if (room && below > 0) roomIn(rail, Math.max(0, room - below))
}, { passive: true })

const RAIL_ROWS = ".ask, .t-row:not([hidden]), li, .t-thread, :not(.past-list[open]) > .fold-head"  // the head of the user's answers sticks
const nameOf = (row) => {
  if (row.matches(".fold-head")) return row.parentElement.id
  const says = row.querySelector(".artefact, .s-words") ?? row
  return row.dataset.ask ?? row.dataset.card ?? says.dataset.artefact ?? says.textContent
}
// Opens and closes folds of the right rail at their full height: they grow under the reader's own press alone.
const atOnce = (change) => {
  rightRail.classList.add("at-once")
  change()
  rightRail.getAnimations({ subtree: true })  // brings the styles up to date, which the class has to outlast
  rightRail.classList.remove("at-once")
}
// checkVisibility says no for what stands in a fold that opened just now
const shows = (row) => row.getClientRects().length > 0 && !(row.matches(".fold-head") ? row.parentElement : row).parentElement.closest("details:not([open])")
// Which row in view stays put where not all can: an open answer first; a fold's head after the rows, since new ones come in
// right under it; last a row the next load puts elsewhere.
const holds = (row) => (asks.leaves(row) ? 3 : row.matches(".fold-head") ? 2 : row.matches(".ask[open]") ? 0 : 1)
// By each rail's id: how far it is scrolled, and the rows in view by name, each with its height, in that order.
// A rail out of sight keeps what it had.
const places = {}
const notePlaces = () => {
  for (const rail of rails.filter(measured)) {
    const top = rail.scrollTop > 1 ? rail.scrollTop : 0, from = railHead(rail).offsetHeight
    const inSight = !top ? [] : [...rail.querySelectorAll(RAIL_ROWS)].filter((row) => shows(row)
      && heightIn(rail, row, "bottom") > from + 1 && heightIn(rail, row) < rail.clientHeight)
    places[rail.id] = { top, rows: inSight.sort((a, b) => holds(a) - holds(b)).map((row) => [nameOf(row), heightIn(rail, row)]) }
  }
  return { ...places }
}
const putPlaces = () => {
  for (const rail of rails.filter((rail) => measured(rail) && places[rail.id])) {
    const { top, rows } = places[rail.id], here = new Map([...rail.querySelectorAll(RAIL_ROWS)].map((row) => [nameOf(row), row]))
    const known = rows.filter(([name]) => here.has(name)).map(([name, height]) => [here.get(name), height])
    // all of them may be in a fold by now, as after a handoff, or once newer links took their place
    if (known.length && !known.some(([row]) => shows(row))) atOnce(() => {
      for (let fold = known[0][0].closest("details:not(.ask)"); fold; fold = fold.parentElement.closest("details")) fold.open = true
    })
    const at = known.find(([row]) => shows(row))
    at ? standAt(rail, ...at) : scrollRail(rail, top)
  }
}
const steady = (change) => { notePlaces(); change(); putPlaces() }
// Opens or closes a fold, in the question rail under its head, which stays where the reader sees it.
const setOpen = (fold, on) => {
  if (fold.open === on) return
  const held = questionRail?.contains(fold) && measured(questionRail)
  const height = held && Math.max(railHead(questionRail).offsetHeight, heightIn(questionRail, fold.querySelector("summary")))
  fold.open = on
  if (held) standAt(questionRail, fold, height)
}
questionRail?.addEventListener("click", (e) => {
  const head = e.target.closest("summary")
  if (!head || e.defaultPrevented) return
  e.preventDefault()  // the browser's own opening, which tells of it only once it may have been painted
  setOpen(head.parentElement, !head.parentElement.open)
})

let cur = -1
let onFold = null  // the fold whose head the cursor is on: one inside the turn at `cur`, or a run of chat replies that starts there
const ticks = [...document.querySelectorAll("#scroll-bar .tick")]  // the turns' marks on their scroll bar, in the order of `blocks`
const rightRailHead = rightRail.querySelector(".right-rail-head")
const headOf = (fold) => fold.querySelector(":scope > .fold-head")
const mark = () => {
  const onRun = shutOver(blocks[cur]) ?? (onFold?.matches(".run") ? onFold : null)
  blocks.forEach((b, n) => b.classList.toggle("cur", n === cur))
  pane.querySelectorAll(".fold-head").forEach((h) => h.classList.toggle("at", h.parentElement === onFold || h.parentElement === onRun))
  ticks.forEach((t, n) => t.classList.toggle("cur", n === cur))
}
const watchRuns = (some) => { for (const d of some) d.addEventListener("toggle", mark) }
watchRuns(runs)
const focusBlock = (i, how, fold = null) => {
  if (!blocks.length) return
  cur = Math.max(0, Math.min(blocks.length - 1, i))
  const b = blocks[cur], box = fold?.matches(".run") ? fold : boxOf(b)
  ;(box.matches("details") ? box.querySelector(":scope > summary") : box).focus({ preventScroll: true })
  onFold = fold ?? shutOver(b)  // which the focus sets too, but not in a view a phone does not show
  mark()
  scrollTo(offsetIn(box) - MARGIN, how)
}
document.addEventListener("focusin", (e) => {
  if (e.target.matches?.(".run > .fold-head")) {
    onFold = runOf(e.target)
    cur = blocks.indexOf(onFold.querySelector("[data-block]"))
    return mark()
  }
  const b = e.target.closest && e.target.closest("[data-block]")
  if (!b) return
  const n = blocks.indexOf(b)
  onFold = e.target.matches(".fold-head") ? e.target.parentElement : null
  cur = n
  mark()
})
// What j and k step through: each turn, an open one's folds after it, and the head of a run of chat replies, which stands
// for the replies while it is closed.
const walk = (met = new Set()) => blocks.flatMap((b, i) => {
  const fold = runOf(b)
  const starts = fold && !met.has(fold) ? [{ i, fold }] : []
  met.add(fold)
  if (fold && !fold.open) return starts
  const inside = b.matches("details:not([open])") ? [] : [...b.querySelectorAll("details:has(> .fold-head)")]
  return [...starts, { i, fold: null }, ...inside.map((fold) => ({ i, fold }))]
})
// where the cursor is in it: on a reply of a closed run, the run's head
const stand = (list) => {
  const n = list.findIndex((s) => s.i === cur && s.fold === onFold)
  if (n >= 0) return n
  const over = shutOver(blocks[cur])
  return list.findIndex((s) => (over && s.fold === over) || (s.i === cur && !s.fold))
}
const foldHere = () => { const list = walk(); return onFold ?? list[stand(list)]?.fold ?? null }
const stepTo = (by) => {
  const list = walk(), n = cur < 0 ? 0 : stand(list) + by, link = moreLink()
  if (document.activeElement === link && by < 0) return focusBlock(cur)
  if (link && n >= list.length) { follow = "cursor"; link.focus({ preventScroll: true }); return keepInView(pane, link) }
  const to = list[Math.max(0, Math.min(list.length - 1, n))]
  if (!to) return
  if (!to.fold || to.fold.matches(".run")) return focusBlock(to.i, undefined, to.fold)
  cur = to.i
  follow = "cursor"
  headOf(to.fold).focus({ preventScroll: true })
  onFold = to.fold  // which the focus sets too, but not in a view a phone does not show
  mark()
  keepInView(pane, headOf(to.fold))
}

// ---- the control to the newest turn, a chat turn too: marked while it is one the reader has not reached

// the id of the newest block that has been in view in this tab; null until one has
let seen = null
const rank = (id) => { const i = blocks.findIndex((b) => b.id === id); return i < 0 ? Infinity : i }
const reach = () => {
  const b = inView()
  if (b && (seen === null || blocks.indexOf(b) < rank(seen))) seen = b.id
  const fresh = seen !== null && rank(seen) > 0
  newest.forEach((n) => n.classList.toggle("fresh", fresh))
}
const toNewest = () => {
  setView("turns")
  if (!blocks.length) return
  if (blocks[0].matches("details")) blocks[0].open = true
  focusBlock(0)
}
newest.forEach((n) => n.addEventListener("click", toNewest))

// ---- a table below its turn's rail spreads left over the rail's column, one beside it does not (page.css)

const TABLES = ".turn .prose > table"
const clear = (turn) => {
  const end = turn.querySelector(".rail").getBoundingClientRect().bottom
  // in order: a table's width sets its height, and so where the next one starts
  turn.querySelectorAll(TABLES).forEach((t) => t.classList.toggle("clear", t.getBoundingClientRect().top >= end))
}
// in the next frame: marking a table resizes its turn, which a browser logs as an error from inside an observer's callback
const clearing = new ResizeObserver((sized) => requestAnimationFrame(() => new Set(sized.map((s) => s.target.closest(".turn"))).forEach(clear)))
const watchTables = (some) => some.filter((b) => b.querySelector(TABLES)).forEach((b) => { clearing.observe(b); clearing.observe(b.querySelector(".rail")) })
watchTables(blocks)

// ---- no scrollbars: a fade at whichever edge of a pane has more to scroll to

const STUCK = ":is(.ask, .past-list)[open] > summary"  // the heads that stay under the rail's own while what they opened is scrolled (asks.css)
const faded = []
const fade = (box, head) => {
  const update = () => {
    if (head) {
      const end = head.offsetHeight, stuck = [...box.querySelectorAll(STUCK)].filter((el) => el.checkVisibility() && heightIn(box, el) < end + 1)
      box.style.setProperty("--head", `${end}px`)
      box.style.setProperty("--solid", `${Math.max(end, ...stuck.map((el) => heightIn(box, el, "bottom")))}px`)
    }
    box.classList.toggle("fade-t", box.scrollTop > 1)
    box.classList.toggle("fade-b", box.scrollTop + box.clientHeight < box.scrollHeight - 1)
  }
  box.addEventListener("scroll", update, { passive: true })
  const sizes = new ResizeObserver(update)
  sizes.observe(box)
  ;[...box.children].forEach((c) => sizes.observe(c))
  faded.push(update)
}
const refade = () => requestAnimationFrame(() => faded.forEach((u) => u()))
fade(pane)
fade(rightRail, rightRailHead)
if (questionRail) fade(questionRail, railHead(questionRail))

let ticking = false
pane.addEventListener("scroll", () => {
  if (ticking) return
  ticking = true
  requestAnimationFrame(() => {
    ticking = false
    reach()
    if (follow === "scroll") { cur = blocks.indexOf(atTop()); onFold = null; mark() }
  })
}, { passive: true })
for (const ev of ["wheel", "touchstart"]) pane.addEventListener(ev, () => (follow = "scroll"), { passive: true })

// ---- the question rail: what waits on the reader, each answer staged, the batch sent as one message
// Each item is a row the renderer wrote, a question's and a to-do's with a card in the rail's
// dialog, which opens one card at a time. The keys go to the rail while the focus is in it ([ and ]
// put it there). What is staged is kept as the reader stages it: by the hub tab the page sits in,
// through the `hubWaiting` the container hub's tab defines (mx/hub/page/main.ts), which
// also sends the batch and tells the page when another browser changed what is staged; or, where no
// hub frames the page, in this browser's storage, and the review then copies the batch instead of
// sending it. Nothing reaches the session but by a send from the review.
// Last, folded, sits a row for each item answered already, its card read-only: the ones the
// render knows, each question or to-do sent since, whose row the renderer wrote hidden, and those of an earlier context
// once the reader asked for it, whose rows carry its name (`data-context`).
// The head of each fold of the agent's steps, in the right rail, is a stop of [ and ] too.

const dialog = document.getElementById("card-dialog"), review = document.getElementById("review")
const rows = questionRail ? [...questionRail.querySelectorAll(".t-row[data-handle]:not(.past)")] : []
const pastRows = questionRail ? [...questionRail.querySelectorAll(".t-row.past")] : []
const pastList = questionRail && questionRail.querySelector(".past-list")
const threads = document.getElementById("threads")
const steps = [...rightRail.querySelectorAll(".s-group"), threads].filter(Boolean)  // the folds of the right rail [ and ] go on to
const waitCount = document.querySelector('#views [data-view="question-rail"] b')
const isPast = (row) => row.matches(".past")
const isHead = (row) => row.matches(".fold-head")
const cardOf = (row) => (row && row.dataset.card ? document.getElementById(row.dataset.card) : null)
const hub = (() => { try { return parent !== window && parent.hubWaiting && parent.hubWaiting.holds(window) ? parent.hubWaiting : null } catch { return null } })()
const stagedKey = (session) => "session-page:staged:" + session
const STAGED = stagedKey(document.getElementById("session-id").dataset.session)
// staged: each item's answer by its handle, {pick, act, note}; sent: when each item went in a batch,
// which keeps it off the question rail until a turn that ended after the send is on the page; said: what each
// sent item was staged with, for its answered row; asks, replies: the marks and the replies on what the reader asked (asks.js);
// brought: the contexts before this one whose marks came along; threads: the find of a handoff that was opened (`data-find`)
let state = { staged: {}, sent: {}, said: {}, earlier: [], asks: {}, replies: {}, brought: [], threads: "" }
let readable = true  // whether what the hub or this browser keeps could be read
let visited = null  // the row of an item that went with no answer, while its card is open
let loaded = !questionRail, at = -1, open = false, reviewing = false, noting = null, noteField = null, noteDone = null, before = "", pending = null
let unfiled = 0  // the files of a note the hub has not answered for yet
const handles = new Set(rows.map((r) => r.dataset.handle))

const items = () => rows.filter((r) => !state.sent[r.dataset.handle])
// an item sent as "wait what" was answered nowhere: it stays off the page until a turn says it again
const answeredSince = (h) => !!state.sent[h] && (state.said[h] || {}).act !== WAIT
const waits = (row) => !row.dataset.context && handles.has(row.dataset.handle)
// one that went with no answer is there only while a link to it has its card open
const past = () => pastRows.filter((r) => (r.matches(".gone") ? r === visited : !waits(r) || answeredSince(r.dataset.handle)))
// what the keys step through: what waits, the answers' head and, where they are unfolded, each of them, then the heads of the agent's
// steps and threads that are in sight; `at` counts in it
const stops = () => [...items(), ...(pastList && !pastList.hidden ? [headOf(pastList), ...(pastList.open ? past() : [])] : []),
  ...steps.map(headOf).filter((head) => head.checkVisibility())]
const rowOf = (card) => [...items(), ...past()].find((r) => r.dataset.card === card)
// the place of an item in `stops`, the answered ones unfolded where it is one
const placeOf = (row) => { if (row && isPast(row)) pastList.open = true; return stops().indexOf(row) }
const visit = (card) => { visited = pastRows.find((r) => r.dataset.card === card && r.matches(".gone")) ?? null }
const current = () => stops()[at] || null
// the item ] or [ goes to from the open card: the one after or before it among those waiting, or among those answered
const beside = (key) => { const same = (isPast(current()) ? past() : items()).filter(cardOf); return same[same.indexOf(current()) + (key === "]" ? 1 : -1)] }
const st = (h) => state.staged[h] || {}
const answer = (h) => [st(h).pick || st(h).act, st(h).note].filter(Boolean).join(", ")
const line = (h) => `${h}: ${answer(h)}`
const goes = (h) => !!state.staged[h]
// What was staged on an item this render no longer shows (a question settled meanwhile): kept until
// it is sent, and sent after the rows' lines.
const orphans = () => Object.keys(state.staged).filter((h) => !handles.has(h))
// Each reply stands between blank lines, and a rule after the last keeps the box's words off it.
const batch = () => {
  const lines = [...items().map((r) => r.dataset.handle).filter(goes), ...orphans()].map(line).join("\n"), replies = asks.texts()
  return [lines, ...replies, replies.length && words() && "---"].filter(Boolean).join("\n\n")
}
const words = () => (hub ? hub.words(window) : "").trim()

let saving = Promise.resolve()
let unsaved = 0  // the saves the hub has not answered yet, which a reload would throw away
let changes = 0
// Each save waits for the one before it, so the hub keeps the newest. Answers whether this one was kept.
const persist = () => {
  changes++
  // a save replaces all the hub keeps, so one made without having read that would lose it
  if (hub && !readable) {
    say("not kept: what you staged before could not be read. Reload the page to stage on top of it")
    return Promise.resolve(false)
  }
  const doc = JSON.parse(JSON.stringify(state))
  if (!hub) {
    try { localStorage.setItem(STAGED, JSON.stringify(doc)) } catch (e) { say(`not kept: this browser's storage refused it (${e.name})`); return Promise.resolve(false) }
    return Promise.resolve(true)
  }
  unsaved++
  return (saving = saving.then(() => hub.save(window, doc))
    .then((r) => { if (!r.ok) say(`not kept: ${r.error}`); return r.ok }, () => { say("not kept: the hub tab did not answer"); return false })
    .finally(() => { unsaved--; if (!reloadWouldLose()) parent.pageFree?.(window) }))
}
// Whether what was staged is still being read, which says so: an answer taken before it is in would replace all of it.
const reading = () => {
  if (!loaded) say("what you staged is still being read")
  return !loaded
}
// `redraw` false leaves the row as it is, for the note field typed into
const stage = (h, patch, redraw = true) => {
  if (reading()) return
  const s = { ...st(h), ...patch }
  Object.keys(s).forEach((k) => { if (!s[k]) delete s[k] })
  if (Object.keys(s).length) state.staged[h] = s
  else delete state.staged[h]
  persist()
  if (redraw) draw()
}
// a pick and an act are one answer each, so picking an option takes back a "wait what"
const toggle = (h, key, value) => stage(h, { [key]: st(h)[key] === value ? null : value, ...(key === "pick" && { act: null }) })
// "something is off with it": the answer in place of any other, which the agent reads as RULES.md says
const WAIT = "wait what"
const waitWhat = (h) => stage(h, { pick: null, act: st(h).act === WAIT ? null : WAIT })

// What was staged before this render, less what no longer waits; a sent item comes back once a turn
// ended after its send, since that turn says whether it settled.
const ended = [...document.querySelectorAll("[data-block][data-at]")].map((b) => Date.parse(b.dataset.at))
const adopt = (doc) => {
  take(doc ?? {})
  return passOn().then(fetchBrought).then(asks.bring)
}
const take = (doc) => {
  const sent = Object.fromEntries(Object.entries(doc.sent || {}).filter(([h, t]) => handles.has(h) && !ended.some((e) => e > t)))
  state = { staged: doc.staged || {}, sent,
            said: Object.fromEntries(Object.entries(doc.said || {}).filter(([h]) => sent[h])), earlier: doc.earlier || [],
            asks: doc.asks || {}, replies: asks.kept(doc), brought: doc.brought || [], threads: doc.threads || "" }
}
// What another session's page has staged, and staging there.
const stagedOf = async (session) => {
  const r = hub ? await hub.stagedOf(window, session) : { ok: true, staged: JSON.parse(localStorage.getItem(stagedKey(session)) || "null") }
  if (!r.ok) throw new Error(r.error)
  return { staged: {}, sent: {}, said: {}, ...r.staged }
}
const stageOn = async (session, doc) => {
  if (!hub) return localStorage.setItem(stagedKey(session), JSON.stringify(doc))
  const r = await hub.stageOn(window, session, doc)
  if (!r.ok) throw new Error(r.error)
}
// The items came or went: the question rail and the hub's count show it.
const restage = () => { if (loaded) { draw(); if (hub) hub.restaged(window) } }
// What was staged here on an item a later session took over (the renderer's `went_on`) is staged on the page that holds
// the item now, which sends it to that session; what is staged or sent there already is the newer.
const passOn = async () => {
  for (const to of questionRail.querySelectorAll(".t-on")) {
    const went = [...to.querySelectorAll("[data-handle]")].map((a) => a.dataset.handle).filter(goes), session = to.dataset.to
    if (!went.length) continue
    try {
      const doc = await stagedOf(session)
      for (const h of went) if (!doc.sent[h] && !doc.staged[h]) doc.staged[h] = st(h)
      await stageOn(session, doc)
    } catch (e) { say(`${went.join(", ")} still staged here: ${e.message}`); continue }
    for (const h of went) delete state.staged[h]
    persist()
    restage()
    say(`${went.join(", ")}: staged on the page ${went.length > 1 ? "they" : "it"} went on to`)
  }
}
// What was staged on an earlier session's page on an item this one took over (the renderer's `brought`) is staged here:
// the hub closes that page as its session ends, before it could pass anything on. What is staged or sent here already
// is the newer, and the older leaves that page all the same, or it would come back once the newer is cleared here.
// It leaves only once what it brought is kept here.
const fetchBrought = async () => {
  for (const from of questionRail.querySelectorAll(".t-from")) {
    const session = from.dataset.from, wanted = JSON.parse(from.dataset.handles).filter((h) => handles.has(h))
    if (!wanted.length) continue
    try {
      const doc = await stagedOf(session), there = wanted.filter((h) => doc.staged[h])
      if (!there.length) continue
      const came = there.filter((h) => !state.sent[h] && !goes(h))
      for (const h of came) state.staged[h] = doc.staged[h]
      for (const h of there) delete doc.staged[h]
      if (came.length) {
        restage()
        if (!(await persist())) continue
      }
      await stageOn(session, doc)
    } catch (e) {
      // a session whose unit the hub let go of with nothing staged there has nothing to bring
      if (!e.message.startsWith("no unit")) say(`what was staged on the page before may not all be here: ${e.message}`)
    }
  }
}
const read = !questionRail ? Promise.resolve()
  : (hub ? Promise.resolve().then(() => hub.load(window)).then((r) => { if (!r.ok) throw new Error(r.error); return r.staged })
         : Promise.resolve().then(() => JSON.parse(localStorage.getItem(STAGED) || "null")))
      .then(adopt, (e) => { readable = false; say(`what you staged could not be read: ${e.message}`) })
      .finally(() => {
        loaded = true
        // a card the reload or a link named, found among the items once the sent ones are known
        if (pending) { visit(pending); const n = placeOf(rowOf(pending)); if (n >= 0) { at = n; open = true } }
        pending = null
        steady(draw)
        if (hub) hub.restaged(window)
      })

// Another browser changed what is staged: the page reads it again once its own saves are in, and shows it. A change
// made here meanwhile is the newer, and goes to the other browser in turn. A note being typed stays as typed.
window.waitingChanged = () => {
  const asked = ++changes
  return read.then(() => saving).then(() => hub.load(window)).then((r) => {
    if (!r.ok || asked !== changes) return
    readable = true
    const typed = noting !== null ? st(noting).note : null, row = current()
    adopt(r.staged)
    // an open card stays open where the other browser sent its item, read-only from then on, and an answered row keeps the keys
    if (row) {
      const n = isHead(row) ? stops().indexOf(row) : isPast(row) || open ? placeOf(rowOf(row.dataset.card)) : -1
      if (n < 0 && !reviewing) open = false  // its item is nowhere on the page, as one sent as a "wait what" is
      at = n < 0 ? Math.min(at, items().length - 1) : n
    }
    if (noting !== null) {
      const { note: _, ...kept } = st(noting)
      const s = typed ? { ...kept, note: typed } : kept
      if (Object.keys(s).length) state.staged[noting] = s
      else delete state.staged[noting]
    }
    steady(draw)
    hub.restaged(window)
  }, () => {})
}
// the hub tab's side: the batch a send from the review carries, and the lines that went, which leave the question rail
window.waitingBatch = () => (loaded ? batch() : "")
window.waitingStaged = () => (loaded ? items().filter((r) => goes(r.dataset.handle)).length + orphans().length + asks.unboxed() : 0)
window.waitingSent = (text) => read.then(() => {
  // a line runs over several where its note does
  const sent = `\n${text}\n`, now = Date.now(), keys = inBand()
  for (const h of Object.keys(state.staged)) if (sent.includes(`\n${line(h)}\n`)) {
    if (handles.has(h)) { state.sent[h] = now; state.said[h] = st(h) }
    delete state.staged[h]
  }
  asks.sent(sent)
  persist()
  // back to the first item still waiting, the keys kept in the rail where the review had them
  reviewing = false
  open = false
  at = items().length ? 0 : -1
  setView("question-rail")
  draw()
  questionRail.scrollTop = 0
  if (keys) questionRail.focus({ preventScroll: true })
})
// the replies, which its box shows, null until they are read; the words typed under one, or null to take it out; and the way to its question
window.waitingReplies = () => (loaded ? asks.replies() : null)
window.waitingReply = (id, words) => {
  const set = () => { asks.setWords(id, words); draw() }
  return loaded ? set() : read.then(set)
}
window.waitingReplied = (id) => asks.toReplied(id)
window.linkQuotes = (within) => asks.quotes(within)
// the review is open: the box's Enter sends what it shows, the batch with the box's words below it
window.waitingReviewing = () => reviewing
// the box's words changed as the user typed there: the review's message shows them, the rest of it left as it is
window.waitingWords = () => { if (reviewing) review.querySelector(".message").outerHTML = message() }
// a reload under a note being typed would take the field from under the reader's fingers, one under a file being saved its path, and one
// under a save what it saves
window.reloadWouldLose = () => noting !== null || unfiled > 0 || unsaved > 0 || asks.editing()

const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;")
const picked = (row, s) => {
  const c = cardOf(row), option = s.pick && c && c.querySelector(`tr[data-option="${s.pick}"] .option`)
  return option ? `${s.pick} · ${option.textContent.trim()}` : s.pick
}
const staged = (row) => {
  const h = row.dataset.handle, s = st(h)
  const what = picked(row, s) || s.act
  return what || s.note ? `staged: ${[what, s.note && `note: ${s.note}`].filter(Boolean).join(" · ")}` : ""
}
const drawRow = (row, n) => {
  const h = row.dataset.handle, s = st(h)
  row.hidden = !!state.sent[h]
  row.classList.toggle("at", n >= 0 && n === at)
  row.classList.toggle("st", goes(h))
  row.querySelectorAll(".pill").forEach((p) => p.classList.toggle("on", p.dataset.pick === s.pick))
  row.querySelectorAll("[data-act=done], [data-act=dismissed]").forEach((b) => b.classList.toggle("on", b.dataset.act === s.act))
  row.querySelector("[data-act=wait]").classList.toggle("on", s.act === WAIT)
  const noteButton = row.querySelector("[data-act=note]")
  noteButton.classList.toggle("kept", !!s.note)
  noteButton.dataset.tip = s.note ? `Your note\n${s.note}` : "Add a note\nn works from anywhere on the page."
}
// an answered item's row; one sent since the render shows what was sent, on its row and its card
const sentAnswer = (row) => { const s = state.said[row.dataset.handle] || {}; return [picked(row, s) || s.act, s.note].filter(Boolean).join(", ") }
const drawPast = (row, n) => {
  const h = row.dataset.handle, sent = answeredSince(h)
  row.hidden = row.matches(".gone") ? row !== visited : waits(row) && !sent
  row.classList.toggle("at", n >= 0 && n === at)
  if (!waits(row)) return
  const s = state.said[h] || {}, c = cardOf(row), said = sentAnswer(row)
  const got = row.querySelector(".got")
  got.hidden = !s.pick && !s.act
  got.classList.toggle("pick-got", !!s.pick)
  got.replaceChildren(...(s.pick ? [s.pick] : s.act ? [rows.find((r) => r.dataset.handle === h).querySelector(`[data-act="${s.act}"] svg`)?.cloneNode(true) ?? ""] : []))
  got.dataset.tip = picked(row, s) || s.act || ""
  row.querySelector(".t-said").textContent = s.note || ""
  ;[row, c].forEach((el) => el.classList.toggle("answered", sent))
  c.classList.toggle("past", sent)
  c.querySelector(".outcome").innerHTML = sent ? `${said && `<p class="answer">${esc(said)}</p>`}<p class="v-meta">sent</p>` : ""
  if (sent) c.querySelectorAll("tr[data-option]").forEach((tr) => tr.classList.toggle("chosen", tr.dataset.option === s.pick))
}
// what went to the session and no turn has taken up yet, which a phone shows over the question rail
const drawSent = () => {
  const went = rows.filter((r) => state.said[r.dataset.handle]), box = document.getElementById("sent")
  box.hidden = !went.length
  box.innerHTML = `<p class="v-meta">sent</p>` + went.map((r) => `<p><span class="v-num">${r.dataset.handle}</span> ${esc(sentAnswer(r))}</p>`).join("")
}
const drawCard = (c, row) => {
  const h = row.dataset.handle, s = st(h)
  c.querySelectorAll("tr[data-option]").forEach((tr) => tr.classList.toggle("chosen", tr.dataset.option === s.pick))
  const out = c.querySelector(".staged")
  if (noting === h) return
  out.textContent = staged(row)
  out.hidden = !out.textContent
}
const draw = () => {
  if (!questionRail) return
  const list = items(), all = stops()
  at = Math.min(at, all.length - 1)
  rows.forEach((r) => drawRow(r, all.indexOf(r)))
  pastRows.forEach((r) => drawPast(r, all.indexOf(r)))
  if (pastList) {
    const more = nextAnswers(), count = past().filter((r) => r !== visited).length
    pastList.hidden = !past().length && !more
    pastList.querySelector("summary b").textContent = `${count || ""}${more && count ? "+" : ""}`
  }
  waitCount.textContent = list.length || ""
  const c = cardOf(current())
  for (const rail of [questionRail, rightRail]) rail.querySelectorAll(".fold-head").forEach((h) => h.classList.toggle("at", h === current()))
  if (threads && loaded && state.threads !== threads.dataset.find) threads.dataset.state = "fresh"
  else threads?.removeAttribute("data-state")
  dialog.querySelectorAll(".card").forEach((card) => { card.hidden = reviewing || card !== c })
  dialog.hidden = !(open && (reviewing || c))
  if (c && !isPast(current())) drawCard(c, current())
  dialog.querySelectorAll(".card-top [data-key]").forEach((b) => { b.disabled = reviewing || !c || !beside(b.dataset.key) })
  drawSent()
  const n = list.filter((r) => goes(r.dataset.handle)).length + orphans().length + asks.texts().length
  const badge = questionRail.querySelector(".rv b") || questionRail.querySelector(".rv").appendChild(Object.assign(document.createElement("b"), { className: "v-num" }))
  badge.textContent = n || ""
  review.hidden = !reviewing
  if (reviewing && !asks.editing()) drawReview(list)
  asks.draw()
  dispatchEvent(new Event("items"))
  refade()
}
const message = () => {
  const text = [batch(), words()].filter(Boolean).join("\n\n")
  return text ? `<pre class="message">${esc(text)}</pre>` : `<p class="v-small empty message">Nothing staged yet.</p>`
}
const drawReview = (list) => {
  const left = list.filter((r) => !goes(r.dataset.handle))
  const stays = left.length ? `<p class="left-out v-small">Still open: ${esc(left.map((r) => r.dataset.handle).join(", "))}</p>` : ""
  const gone = orphans()
  review.innerHTML = `<h3 class="v-h2">The batch</h3>` + message() + asks.reviewed() +
    (gone.length ? `<p class="left-out v-small">No longer on the page, sent too: ${esc(gone.join(", "))}</p>` : "") +
    stays +
    `<p class="keys-row v-meta"><button type="button" class="key" data-key="Enter"><kbd>↵</kbd> ${hub ? "send" : "copy"}</button>` +
    `<button type="button" class="key" data-key="Escape"><kbd>Esc</kbd> back</button></p>`
}

const inBand = () => !!questionRail && (questionRail.contains(document.activeElement) || open)
// the question rail takes the keys: the row in focus is marked, and kept in its view
const focusRow = (n) => {
  const list = stops()
  if (!list.length) return
  at = Math.max(0, Math.min(list.length - 1, n))
  questionRail.focus({ preventScroll: true })
  draw()
  const rail = rightRail.contains(list[at]) ? rightRail : questionRail
  keepInView(rail, list[at], railHead(rail).offsetHeight + (isPast(list[at]) ? headOf(pastList).offsetHeight : 0))
}
const openCard = (row) => {
  if (!cardOf(row)) return false
  if (row !== visited) visited = null
  at = placeOf(row)
  open = true
  reviewing = false
  draw()
  dialog.scrollTop = 0
  cardOf(row).focus({ preventScroll: true })
  return true
}
const closeDialog = () => { open = false; reviewing = false; visited = null; draw(); questionRail.focus({ preventScroll: true }) }
const openReview = () => {
  open = true
  reviewing = true
  draw()
  review.focus({ preventScroll: true })
}

// q and the head's chevron fold the question rail to its head, which gives the right rail its room
const foldQuestionRailButton = document.getElementById("fold-question-rail")
const foldQuestionRail = (on = !questionRail.classList.contains("folded")) => {
  steady(() => questionRail.classList.toggle("folded", on))
  foldQuestionRailButton.setAttribute("aria-expanded", !on)
  foldQuestionRailButton.setAttribute("aria-label", on ? "show the question rail" : "fold the question rail")
  foldQuestionRailButton.dataset.tip = on ? "Show the question rail" : "Fold the question rail\nThe turns get the room."
  refade()
}

// a note on the row, in a field under it, or in the open card's
const note = (row) => {
  if (reading()) return
  const h = row.dataset.handle, c = open && cardOf(row)
  noting = h
  before = st(h).note || ""
  const field = Object.assign(document.createElement("textarea"), { className: "note-in", value: before, rows: 1,
    placeholder: `a note on ${h}; ↵ keeps it, ⇧↵ a new line, Esc drops the edit` })
  const box = Object.assign(document.createElement("div"), { className: "note-box" })
  box.append(field)
  const fit = () => { field.style.height = "auto"; field.style.height = `${field.scrollHeight + 2}px` }
  field.setAttribute("aria-label", "note")
  const edit = { h, dropped: false }
  let picking = false  // the browser's file picker is open
  const done = (keep) => {
    noting = null
    edit.dropped = !keep
    stage(h, { note: keep ? field.value.trim() : before })
    if (!c) box.remove()
    ;(c || questionRail).focus({ preventScroll: true })
  }
  // kept as typed, so a crash loses nothing; it belongs to the item it was opened on whatever moves
  field.addEventListener("input", () => { fit(); stage(h, { note: field.value.trim() }, false) })
  // the note stays open while the whole window is left, for the file picker or for a file to drag in
  const left = () => !(hub ? parent.document : document).hasFocus()
  box.addEventListener("focusout", (e) => { if (noting === h && !picking && !box.contains(e.relatedTarget) && !left()) done(true) })
  const take = (files) => { field.focus(); saveFiles(edit, files) }
  field.addEventListener("paste", (e) => { const files = filesIn(e.clipboardData); if (files.length) { e.preventDefault(); take(files) } })
  field.addEventListener("dragover", (e) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault() })
  field.addEventListener("drop", (e) => { const files = filesIn(e.dataTransfer); if (files.length) { e.preventDefault(); take(files) } })
  if (hub?.drop) {
    const upload = document.getElementById("note-upload").content.firstElementChild.cloneNode(true)
    const picker = Object.assign(document.createElement("input"), { type: "file", multiple: true, hidden: true })
    upload.addEventListener("mousedown", (e) => e.preventDefault())  // the keyboard stays in the field
    upload.addEventListener("click", () => { picking = true; picker.click() })
    picker.addEventListener("cancel", () => { picking = false; field.focus() })
    picker.addEventListener("change", () => {
      picking = false
      take([...picker.files])
      picker.value = ""  // the same file picked again is a change too
    })
    box.append(upload, picker)
  }
  if (c) { const out = c.querySelector(".staged"); out.hidden = false; out.replaceChildren(box) }
  else { box.classList.add("t-note"); row.after(box) }
  noteField = field
  noteDone = done
  fit()
  field.focus()
}

// ---- files in a note: each saved by the hub on the session's host, its path put into the note

// a phone's clipboard may hold its image among the items alone
const filesIn = (data) => data?.files.length ? [...data.files]
  : [...(data?.items ?? [])].filter((x) => x.kind === "file").map((x) => x.getAsFile()).filter(Boolean)
const spaced = (before, path, after) => (before && !/\s$/.test(before) ? " " : "") + path + (after && !/^\s/.test(after) ? " " : "")
// Into the item's field where one is open, at its cursor as it is by then, else after the note kept from it. False
// where the item was sent meanwhile.
const putPath = (h, path) => {
  if (noting === h) {
    const f = noteField, put = spaced(f.value.slice(0, f.selectionStart), path, f.value.slice(f.selectionEnd))
    if (document.activeElement === f) return document.execCommand("insertText", false, put)  // the browser's own editing, which ctrl+z undoes
    f.setRangeText(put, f.selectionStart, f.selectionEnd, "end")
    return f.dispatchEvent(new Event("input"))
  }
  if (state.sent[h]) return false
  const kept = st(h).note || ""
  stage(h, { note: kept + spaced(kept, path, "") })
  return true
}
let filing = Promise.resolve()  // one file at a time, so the paths land in the order the files came
const saveFiles = (edit, files) => {
  if (!hub?.drop) return say("open this page in the hub to attach files")
  unfiled += files.length
  say(`saving ${files.map((f) => f.name || "a pasted file").join(", ")}`, true)
  filing = filing.then(async () => {
    const refused = []
    for (const f of files) {
      const r = await hub.drop(window, f)
      if (!r.ok) refused.push(`${f.name || "the pasted file"} not saved: ${r.error}`)
      else if (!edit.dropped && !putPath(edit.h, r.path)) refused.push(`${edit.h} was sent without ${r.path}`)
      unfiled--
    }
    say(refused.join("\n") || "saved")
    if (!window.reloadWouldLose()) parent.pageFree?.(window)
  })
}

const send = async () => {
  if (!batch() && !words()) return say("nothing staged: nothing to send")
  if (!hub) { await write(batch()); return say("no hub frames this page: the batch is copied, to paste into the session") }
  const r = await hub.send(window)
  if (!r.ok) say(`not sent: ${r.error}`)
}

// What a key does on the question rail, which a click on its button on a card does too.
const bandKey = (key) => {
  if (reviewing) {
    if (key === "Enter") send()
    else if (key === "Escape" || key === "r") { reviewing = false; if (!openCard(current())) closeDialog() }
    return
  }
  const row = current()
  if (key === "Escape") {
    if (open) closeDialog()
    else { document.activeElement.blur(); at = -1; draw(); if (blocks[cur]) focusBlock(cur) }
    return
  }
  if (key === "]" || key === "[") {
    const step = key === "]" ? 1 : -1
    if (open) {
      const to = beside(key)
      if (to) openCard(to)
      // between the cards that wait and the answered ones stands the fold's head, which no card covers
      else if (pastList && !pastList.hidden && isPast(row) === (step < 0)) { closeDialog(); focusRow(stops().indexOf(headOf(pastList))) }
    } else if (key === "[" && at <= 0) { at = 0; questionRail.scrollTo({ top: 0, behavior: behavior() }); focusRow(0) }
    else focusRow(at + step)
    return
  }
  if (key === "r") return openReview()
  if (!row || isHead(row)) return
  const h = row.dataset.handle, kind = row.dataset.kind
  // a shift click is what the hub takes for "in a browser tab of its own"
  if (key === "p" || key === "P") return pageOf(row)?.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, shiftKey: key === "P" }))
  if (kind === "past") return say(`${h} is answered: its card is read-only`)
  if ((row.dataset.options || "").includes(key)) return toggle(h, "pick", key)
  switch (key) {
    case "d": case "x": return toggle(h, "act", key === "d" ? "done" : "dismissed")
    case "n": return note(row)
    case "w": return waitWhat(h)
    case "u": return stage(h, { pick: null, act: null, note: null })
  }
}
// what an item's card is about, a ticket or a test
const pageOf = (row) => cardOf(row)?.querySelector("a.open")
const rowAct = (row, act) => {
  const h = row.dataset.handle
  at = items().indexOf(row)
  if (act === "note") note(row)
  else if (act === "wait") waitWhat(h)
  else toggle(h, "act", act)
}
// Q and the right rail's head's chevron fold it to a strip, which gives the turns, and a page beside them, its room
const foldRightRailButton = document.getElementById("fold-right-rail")
const foldRightRail = (on = !rightRail.classList.contains("folded")) => {
  steady(() => rightRail.classList.toggle("folded", on))
  foldRightRailButton.setAttribute("aria-expanded", !on)
  foldRightRailButton.setAttribute("aria-label", on ? "show the right rail" : "fold the right rail")
  foldRightRailButton.dataset.tip = on ? "Show the right rail" : "Fold the right rail\nThe question rail gets the room."
  dispatchEvent(new Event("folded"))
  refade()
}
const railFolds = () => [...rightRail.querySelectorAll("details")]  // the hub adds one of its own
rightRail.addEventListener("toggle", refade, true)
threads?.addEventListener("toggle", () => {
  if (threads.open) read.then(() => { if (readable && state.threads !== threads.dataset.find) { state.threads = threads.dataset.find; persist(); draw() } })
})
// a step's words are cut after two lines until it is pressed
rightRail.addEventListener("click", (e) => { if (!e.target.closest("a, button, summary")) e.target.closest(".s-group li")?.classList.toggle("whole") })
foldRightRailButton?.addEventListener("click", () => foldRightRail())

// the question rail's clicks and the dialog's, which sits outside it, over the whole window
const onQuestionRail = (e) => {
  const t = e.target, k = t.closest("[data-key]"), row = t.closest(".t-row"), act = t.closest("[data-act]"), c = t.closest(".card")
  if (t === dialog) { closeDialog(); return }
  if (k) {
    e.preventDefault()
    bandKey(k.dataset.key)
    if (c && document.activeElement === k) c.focus({ preventScroll: true })  // or Space would press the word again
    return
  }
  if (act && act.dataset.act === "close") { closeDialog(); return }
  if (act && act.dataset.act === "work") { openCard(items().find(cardOf)); return }
  if (act && act.dataset.act === "review") { openReview(); return }
  if (act && act.dataset.act === "fold") { foldQuestionRail(); return }
  if (row && act) { e.preventDefault(); rowAct(row, act.dataset.act); return }
  if (row && t.closest(".pill")) { at = items().indexOf(row); toggle(row.dataset.handle, "pick", t.closest(".pill").dataset.pick); return }
  const option = t.closest("tr[data-option]")
  if (option && c && !c.matches(".past")) { const r = rows.find((x) => x.dataset.card === c.id); toggle(r.dataset.handle, "pick", option.dataset.option); return }
  // a row's tag or words open its card; a link in it, a ticket's, opens what it names
  if (row && !t.closest("a:not(.qt), button, input")) { e.preventDefault(); if (!openCard(row)) focusRow(stops().indexOf(row)) }
}
if (questionRail) {
  [questionRail, dialog].forEach((el) => el.addEventListener("click", onQuestionRail, true))
  // a click and Tab put the keys on a fold's head as ] does, and Tab takes them on to the next control, whose Enter is its own
  questionRail.addEventListener("focusin", (e) => {
    if (isHead(e.target)) at = stops().indexOf(e.target)
    else if (e.target !== questionRail && current() && (isHead(current()) || e.target.closest("#asks"))) at = -1
    else return
    draw()
  })
  ;[...steps, pastList].forEach((d) => d?.addEventListener("toggle", draw))
}

// ---- the answers of the contexts before this one, one context's more each time the reader asks, from that context's own page

const nextAnswers = () => pastList?.querySelector(".ans-more:not([hidden])") ?? null
const fetchedAnswers = () => {  // how many contexts' answers the reader has asked for
  const all = [...(pastList?.querySelectorAll(".ans-more") ?? [])], next = all.indexOf(nextAnswers())
  return next < 0 ? all.length : next
}
let fetching = null
// Answers the first row it put there, null where there is none more or it could not be read.
const moreAnswers = () => (fetching ??= (async () => {
  for (let more = nextAnswers(); more; more = nextAnswers()) {
    more.setAttribute("aria-busy", "true")
    const page = await contextPage(more.dataset.context)
    more.removeAttribute("aria-busy")
    if (!page) return null
    const found = answersOf(page, more)
    more.hidden = true
    if (more.nextElementSibling) more.nextElementSibling.hidden = false
    if (found) more.before(found)
    draw()
    if (found) return found.querySelector(".t-row")
  }
  return null
})().finally(() => (fetching = null)))
// The answers a context's page lists, under the time it ran, null for none; each one's card comes along into the dialog.
const answersOf = (page, more) => {
  const context = more.dataset.context, url = contextUrl(context)
  const groups = page.querySelector(".past-list > .ans-context") ? [...page.querySelectorAll(".past-list > .ans-context > .ans-turn:has(.answered)")] : byTurn(page)
  if (!groups.length) return null
  const section = Object.assign(document.createElement("section"), { className: "ans-context" })
  section.append(Object.assign(document.createElement("p"), { className: "ans-when", textContent: more.querySelector(".v-meta").textContent }), ...groups)
  const cards = new Map()  // by the id each had on its own page
  for (const row of section.querySelectorAll(".t-row")) {
    if (!row.matches(".answered")) { row.remove(); continue }
    const card = page.getElementById(row.dataset.card)
    cards.set(`#${card.id}`, card)
    card.id = `answer-${context.slice(0, 8)}-${card.id}`
    row.dataset.card = card.id
    row.dataset.context = context
  }
  // what names one of these items leads to its card here, any other link to that context's page
  for (const a of [section, ...cards.values()].flatMap((el) => [...el.querySelectorAll("a[href]")])) {
    const to = a.getAttribute("href"), card = cards.get(to)
    a.setAttribute("href", card ? `#${card.id}` : new URL(to, url).href)
  }
  review.before(...cards.values())
  pastRows.push(...section.querySelectorAll(".t-row"))
  tipTags(section)
  cards.forEach(tipTags)
  return section
}
// A page mx drew before it grouped them lists the rows alone: each goes under the turn its card says answered it, else the one that asked.
const byTurn = (page) => {
  const groups = new Map()
  for (const row of page.querySelectorAll(".past-list .t-row.answered")) {
    const card = page.getElementById(row.dataset.card), turn = (card.querySelector('.outcome a[href^="#t"]') ?? card.querySelector('.from a[href^="#t"]'))?.getAttribute("href") ?? ""
    if (!groups.has(turn)) {
      const group = Object.assign(document.createElement("div"), { className: "ans-turn" })
      group.append(Object.assign(document.createElement("a"), { className: "v-num at-turn", href: turn, textContent: turn.slice(2) }), document.createElement("div"))
      groups.set(turn, group)
    }
    groups.get(turn).lastElementChild.append(row)
  }
  return [...groups.entries()].sort(([a], [b]) => (a < b ? 1 : -1)).map(([, group]) => group)
}
// opened with none of this context's to show, it goes on to the context before
pastList?.addEventListener("toggle", () => { if (pastList.open && !past().length && nextAnswers() && location.protocol !== "file:") moreAnswers() })
draw()

// ---- a phone: the turns, the question rail or the right rail, one at a time; a tap on a name shows it and puts the others away
const views = [...document.querySelectorAll("#views button")]
let left = null  // the reader's place in the turns as another view took them away, whose hidden pane has none
const setView = (view) => {
  if (pane.checkVisibility()) left = placeInTurns()
  steady(() => (document.body.dataset.view = view))
  views.forEach((b) => b.setAttribute("aria-pressed", b.dataset.view === view))
}
views.forEach((b) => b.addEventListener("click", () => { setView(b.dataset.view); reach() }))

// ---- links within the page: a turn opens first, a waiting question opens its card

const reveal = (id, how) => {
  const el = id && document.getElementById(id)
  if (!el) return void seek(id, how)
  if (el.matches(".t-on a")) return el.click()  // its card is on the page it went on to
  if (dialog && dialog.contains(el) && el.matches(".card")) {
    if (!loaded) pending = el.id
    else { visit(el.id); openCard(rowOf(el.id)) }
    return
  }
  if (!pane.contains(el)) return
  setView("turns")
  const turn = el.closest("details.turn")
  if (turn) turn.open = true
  const run = shutOver(el.closest("[data-block]"))
  if (run && !el.matches(".run")) run.open = true
  scrollTo(offsetIn(el) - MARGIN, how)
  const b = el.closest("[data-block]")
  if (b) { cur = blocks.indexOf(b); onFold = null; mark() }
}
document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest('a[href^="#"]')
  if (!a) return
  e.preventDefault()
  history.replaceState(null, "", a.getAttribute("href"))
  reveal(a.getAttribute("href").slice(1))
})

// ---- the contexts before this one: a context's turns come from its own page as the reader asks for them, and go below the last
// The renderer wrote an element where each context began (`context_ends`), all but the newest's hidden until the turns
// above it are here. A page opened as a file cannot read another, so there each is a link to that page.

const ends = [...pane.querySelectorAll(".context-end")]
const moreEnd = () => ends.find((e) => !e.hidden && e.querySelector(".earlier-turns"))
const moreLink = () => moreEnd()?.querySelector(".earlier-turns")
const joined = new Map()  // each context whose turns were fetched, to the ids of its elements that were taken here, each with its new one
const contextUrl = (context) => new URL(ends.find((e) => e.dataset.context === context).dataset.page, location.href)
const texts = new Map()  // the pages read so far, which the turns and the answers both come from
// An earlier context's page, parsed anew for whoever takes parts out of it; null where it could not be read, which it says.
const contextPage = async (context) => {
  const read = async () => {
    const answer = await fetch(contextUrl(context))
    if (!answer.ok) throw new Error(`${answer.status} ${answer.statusText}`)
    return answer.text()
  }
  if (!texts.has(context)) texts.set(context, read())
  try { return new DOMParser().parseFromString(await texts.get(context), "text/html") }
  catch (e) {
    texts.delete(context)
    say(`the page of the context before could not be read: ${e.message}`)
    return null
  }
}
const SESSION_IDS = /^(t\d+|[qa]\d+|chat-.+)$/
let extending = null
const extend = () => (extending ??= moreEnd() ? fetchTurns(moreEnd()).finally(() => (extending = null)) : null) ?? Promise.resolve(null)
// Answers the blocks it added, null where it could not.
const fetchTurns = async (end) => {
  const link = end.querySelector(".earlier-turns"), url = contextUrl(end.dataset.context)
  link.setAttribute("aria-busy", "true")
  const page = await contextPage(end.dataset.context)
  if (!page) {
    link.removeAttribute("aria-busy")
    return null
  }
  const theirs = page.querySelector(".turns"), renamed = {}
  theirs.querySelectorAll(".context-end").forEach((e) => e.remove())
  // an item settled there has its card on that page, so what names it leads to it under its turn
  theirs.querySelectorAll(".aq > a.k").forEach((a) => (a.parentElement.id ||= a.getAttribute("href").slice(1)))
  for (const el of theirs.querySelectorAll("[id]")) if (document.getElementById(el.id)) {
    renamed[el.id] = `${end.dataset.context.slice(0, 8)}-${el.id}`
    el.id = renamed[el.id]
  }
  for (const el of theirs.querySelectorAll("[src], [href]")) for (const at of ["src", "href"]) {
    const to = el.getAttribute(at)
    if (to?.startsWith("#")) el.setAttribute(at, `#${renamed[to.slice(1)] ?? to.slice(1)}`)
    else if (to) el.setAttribute(at, new URL(to, url).href)
  }
  const added = [...theirs.querySelectorAll("[data-block]")]
  const calls = new URL(page.getElementById("now")?.dataset.src ?? "tool-calls.js", url).href
  const was = Object.fromEntries(Object.entries(renamed).map(([old, id]) => [id, old])), records = JSON.parse(page.getElementById("sources").textContent)
  for (const b of added) {
    if (b.matches("details")) b.open = false
    Object.assign(b.dataset, { calls, context: end.dataset.context, turn: was[b.id] ?? b.id })
    sources[b.id] = records[b.dataset.turn]
  }
  for (const whole of ["session", "session-meta"]) sources[whole] = `${records[whole]}\n---\n\n${sources[whole]}`
  joined.set(end.dataset.context, renamed)
  end.after(...theirs.children)
  link.remove()
  const next = ends[ends.indexOf(end) + 1]
  if (next) next.hidden = false
  const folds = added.map(runOf).filter((run, n, all) => run && all.indexOf(run) === n)
  blocks.push(...added)
  turns.push(...added.filter((b) => b.matches("details.turn")))
  runs.push(...folds)
  const marks = [...page.querySelectorAll(":is(#scroll-bar, #strip) .tick")]  // a page an earlier mx drew names it the strip
  for (const mark of marks) { const of = mark.getAttribute("href").slice(1); mark.setAttribute("href", `#${renamed[of] ?? of}`) }
  ticks.push(...marks)
  document.getElementById("scroll-bar").append(...marks)
  watchRuns(folds)
  watchTables(added)
  added.forEach((b) => { tipTags(b); keepWritten(b); asks.quotes(b) })
  document.getElementById("scroll-bar-more").hidden = !moreLink()
  dispatchEvent(new Event("turns"))
  refade()
  return added
}
const lengthen = async () => {
  const added = await extend()
  if (added?.length) focusBlock(blocks.indexOf(added[0]))
}
// a turn or an item an earlier context holds, looked for one context after the other
const seek = async (id, how) => {
  while (SESSION_IDS.test(id) && !document.getElementById(id)) if (!(await extend())) return
  if (document.getElementById(id)) reveal(id, how)
}
// a link to the page of an earlier context leads to its turns here
const toContext = async (context, id) => {
  while (!joined.has(context)) if (!(await extend())) return
  const to = joined.get(context)[id] ?? id
  if (to) return reveal(to)
  const first = blocks.find((b) => ends.find((e) => e.dataset.context === context).compareDocumentPosition(b) & 4)
  if (first) focusBlock(blocks.indexOf(first))
}
if (location.protocol !== "file:") addEventListener("click", (e) => {
  const a = e.target.closest?.("a[href]")
  if (!a || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return
  const [, context] = decodeURIComponent(new URL(a.href).pathname).match(/\/([^/]+)\/index\.html$/) ?? []
  if (!ends.some((end) => end.dataset.context === context)) return
  // ahead of the hub, which would open that page
  e.preventDefault()
  e.stopImmediatePropagation()
  if (a.matches(".ans-more")) moreAnswers().then((row) => row && focusRow(stops().indexOf(row)))
  else if (a === moreLink()) lengthen()
  else toContext(context, new URL(a.href).hash.slice(1))
}, true)
document.getElementById("scroll-bar-more")?.addEventListener("click", () => moreLink()?.click())

// ---- the reader's place, kept across a reload
// The hub reloads the page each time a turn renders. Before it unloads, the page saves the block at
// the top of the pane and the offset into it, the open turns and the rest of what the reader set,
// and sets them again once reloaded. A reader who had the newest turn in view was caught up, and
// follows a turn that arrived above it to the top; one reading further back stays where they
// were. A reload never replays the fragment a link left in the address; only a navigation that
// arrives with one reveals it.

history.scrollRestoration = "manual"
const KEY = "session-page:" + document.getElementById("session-id").dataset.copy
const moreOf = (t) => t.querySelector("details.more")  // a turn's rest, folded under its lines
const placeInTurns = () => {
  const b = atTop()
  return {
    top: pane.scrollTop <= 1,
    caughtUp: blocks.length > 0 && boxOf(blocks[0]).getBoundingClientRect().bottom > pane.getBoundingClientRect().top + MARGIN,
    anchor: b ? b.id : null,
    into: b ? pane.getBoundingClientRect().top - boxOf(b).getBoundingClientRect().top : 0,
  }
}
const place = () => ({
  ...(pane.checkVisibility() ? placeInTurns() : left),
  newest: blocks.length ? blocks[0].id : null,
  context: STAGED,
  contexts: joined.size,
  turns: turns.map((t) => t.id),
  open: turns.filter((t) => t.open).map((t) => t.id),
  more: turns.filter((t) => moreOf(t)?.open).map((t) => t.id),
  runs: runs.filter((d) => d.open).map((d) => d.id),
  cur: blocks[cur] ? blocks[cur].id : null,
  seen,
  card: open && current() ? current().dataset.card : null,
  pastOpen: !!pastList && pastList.open,
  answers: fetchedAnswers(),
  asks: asks.open(),
  marks: { asks: state.asks, sent: state.sent, said: state.said },
  rails: notePlaces(),
  rests: railFolds().filter((d) => d.open).map((d) => d.id),
  folds: railFolds().map((d) => d.id),
  folded: !!questionRail && questionRail.classList.contains("folded"),
  view: document.body.dataset.view,
  linksFolded: !!rightRail && rightRail.classList.contains("folded"),
  earlier: !!earlier && !earlier.hidden && entryAt,
})
const save = () => { try { sessionStorage.setItem(KEY, JSON.stringify(place())) } catch {} }
addEventListener("pagehide", save)
document.addEventListener("visibilitychange", () => { if (document.hidden) save() })

// as many contexts' answers as were there, and the card that was open on one of them
const again = async (s) => {
  while (fetchedAnswers() < s.answers) if (!(await moreAnswers())) break
  await read
  if (!moved) { Object.assign(places, s.rails); putPlaces() }  // which may stand on one of these answers
  if (s.card && !open && at < 0) openCard(rowOf(s.card))
}
let moved = false  // whether the reader did anything here yet
for (const ev of ["wheel", "touchstart", "keydown", "mousedown"]) addEventListener(ev, () => (moved = true), { once: true, capture: true })
let restored = false
const restore = (s) => {
  const stood = restored ? notePlaces() : s.rails
  // on the first call alone, as the hub may have answered by the next: until the marks are read again, the ones known last stand in for them, or the list would be drawn twice
  if (!restored && !loaded && s.marks) {
    take(s.context === STAGED ? s.marks : { asks: s.marks.asks })
    draw()
  }
  // a turn the save did not know is new, and stays as rendered
  const known = new Set(s.turns), open = new Set(s.open)
  turns.forEach((t) => { if (known.has(t.id)) t.open = open.has(t.id) })
  turns.forEach((t) => { if ((s.more || []).includes(t.id)) moreOf(t)?.setAttribute("open", "") })
  runs.forEach((d) => { d.open = (s.runs || []).includes(d.id) })
  const follows = s.caughtUp && blocks.length > 0 && blocks[0].id !== s.newest
  cur = s.cur && !follows ? blocks.findIndex((b) => b.id === s.cur) : -1
  mark()
  if (questionRail) { pending = s.card; foldQuestionRail(!!s.folded) }
  if (pastList) pastList.open = !!s.pastOpen
  if (s.pastOpen && s.answers) again(s)
  if (s.asks) asks.reopen(s.asks, (stood?.[questionRail?.id]?.rows ?? []).map(([name]) => name))
  // a fold the save did not know stays as rendered
  atOnce(() => railFolds().forEach((d) => { if ((s.folds || []).includes(d.id)) d.open = (s.rests || []).includes(d.id) }))
  if (foldRightRailButton) foldRightRail(!!s.linksFolded)
  const anchor = s.anchor && document.getElementById(s.anchor)
  const go = () => { pane.scrollTop = follows || s.top || !anchor ? 0 : offsetIn(boxOf(anchor)) + s.into; putPlaces(); reach() }
  Object.assign(places, stood)
  restored = true
  go()
  if (arrival?.type === "reload") setView(views.some((b) => b.dataset.view === s.view) ? s.view : "turns")
  // the web fonts land after the first layout and move every block: until the reader moves, the place is set again
  document.fonts.ready.then(() => { if (!moved) { go(); reach() } })
  addEventListener("load", () => { if (!moved) { go(); reach() } })
}

setView("turns")
let saved = null
try { saved = JSON.parse(sessionStorage.getItem(KEY)) } catch {}
seen = saved ? saved.seen : null
const arrival = performance.getEntriesByType("navigation")[0]
const arrive = () => {
  if (location.hash && (!arrival || arrival.type === "navigate")) reveal(location.hash.slice(1), "auto")
  else if (saved) restore(saved)
  reach()
}
arrive()
refade()

// ---- a turn by its number: t, then the digits it shows

let typed = null  // the digits typed after t, while a turn is being named
const numberOf = (t) => (t.dataset.turn ?? t.id).slice(1)
const numbered = () => turns.filter((t) => /^t\d+$/.test(t.id)).map((t) => t.id.slice(1))
const forms = (key) => [key, String(+key)]  // 07 is typed as 07 or as 7
const goTo = (key) => {
  typed = null
  const t = document.getElementById("t" + key)
  t.open = true
  focusBlock(blocks.indexOf(t))
  say(`turn ${key}`)
}
// a turn named by the digits so far, and whether a longer number still starts with them
const named = () => numbered().find((k) => forms(k).includes(typed))
const longer = () => numbered().some((k) => forms(k).some((f) => f.length > typed.length && f.startsWith(typed)))
// turn 00 is what the context took over, and no turn of its own
const notHere = () => {
  if (moreLink() && +typed < Math.min(...numbered().map(Number).filter(Boolean))) seek(`t${typed.padStart(2, "0")}`)
  else say(`no turn ${typed}`)
  typed = null
}
const byNumber = (key) => {
  if (key === "Enter") return named() ? goTo(named()) : notHere()
  typed = key === "Backspace" ? typed.slice(0, -1) : typed + key
  if (named() && !longer()) goTo(named())
  else if (!named() && !longer()) notHere()
  else say(`turn ${typed}…`, true)
}
const unnamed = () => { if (typed !== null) { typed = null; say("") } }

// ---- tooltips

// An element's `data-tip`, or the `<template>` it holds in its place, shows below it, or above it where the window ends, after 750 ms of hover, centred on it and kept inside the window: an
// overlay fixed to the window, so a pane that clips its overflow cannot cut it off.
const tipBox = Object.assign(document.createElement("div"), { className: "tip", role: "tooltip" })
document.body.append(tipBox)
let tipFor = null, tipTimer = null
const showTip = (el) => {
  if (!el.isConnected) return  // the log drew its steps again under the pointer
  tipFor = el
  const card = el.querySelector(":scope > template")
  // the first line is the tooltip's title, the rest what it says beneath
  const [first, ...rest] = el.dataset.tip.split("\n")
  tipBox.replaceChildren(...(card ? [card.content.cloneNode(true)] : [Object.assign(document.createElement("b"), { textContent: first }), ...(rest.length ? ["\n" + rest.join("\n")] : [])]))
  const r = el.getBoundingClientRect(), w = tipBox.offsetWidth, h = tipBox.offsetHeight
  tipBox.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`
  tipBox.style.top = `${r.bottom + 6 + h > innerHeight ? r.top - 6 - h : r.bottom + 6}px`
  tipBox.classList.add("on")
}
const hideTip = () => { clearTimeout(tipTimer); tipFor = null; tipBox.classList.remove("on") }
document.addEventListener("pointermove", (e) => {
  const el = e.target.closest && e.target.closest("[data-tip]")
  if (el === tipFor) return
  hideTip()
  if (!el) return
  tipFor = el
  tipTimer = setTimeout(showTip, 750, el)
})
// a press on a turn's time shows its card at once, which is how a finger gets it, and the next press anywhere puts it away
const tipOf = () => (tipBox.classList.contains("on") ? tipFor : null)
let putAway = null
document.addEventListener("pointerdown", () => { putAway = tipOf(); hideTip() }, true)
document.addEventListener("click", (e) => { const el = e.target.closest?.(".rail .meta"); if (el && el !== putAway) showTip(el) })
const toggleCard = (block) => {
  const el = block?.querySelector(".rail .meta")
  if (!el) say("no turn yet")
  else if (tipOf() === el) hideTip()
  else showTip(el)
}
document.addEventListener("pointerout", (e) => { if (!e.relatedTarget) hideTip() })
document.addEventListener("scroll", hideTip, true)

// A tag's preview is a tooltip too: the renderer writes it as the link's title, which the browser
// would show in its own plain box, late.
const tipTags = (within) => within.querySelectorAll("a.qualified[title]").forEach((a) => { a.dataset.tip = a.title; a.removeAttribute("title") })
tipTags(document)

// ---- copying

// "copied" rises over the element a click copied, and fades
const copied = (el) => {
  const r = el.getBoundingClientRect()
  const tip = Object.assign(document.createElement("span"), { className: "copied-tip", textContent: "copied" })
  Object.assign(tip.style, { left: `${r.left + r.width / 2}px`, top: `${r.top - 4}px` })
  document.body.append(tip)
  tip.addEventListener("animationend", () => tip.remove())
}
const write = async (text, el) => {
  try { await navigator.clipboard.writeText(text) }
  catch {
    const ta = Object.assign(document.createElement("textarea"), { value: text })
    document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove()
  }
  if (el) copied(el)
}
const id = document.getElementById("session-id")
id.addEventListener("click", () => write(id.dataset.copy, id))
// a code block's button copies its code short of the newline that ends it, so a command pasted
// into a terminal waits for Enter rather than running
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest(".copy-code")
  if (b) write(b.parentElement.querySelector("pre").textContent.replace(/\n$/, ""), b)
})
// a turn's button copies its record as written, as y does for the cursor's turn, and Y every record of the
// session; a click on the button, which sits in the turn's summary, opens and closes nothing
const sources = JSON.parse(document.getElementById("sources").textContent)
asks.quotes(document)
const copyTurn = (b) => {
  if (!b) { say("no turn yet"); return }
  write(sources[b.id], b.querySelector(".copy-turn"))
  say(`copied ${b.matches(".chat") ? "the turn" : "turn " + numberOf(b)} as markdown`)
}
const copySession = (source, el) => {
  if (!blocks.length) { say("no turn yet"); return }
  write(sources[source], el)
  say(`copied the session as markdown${source === "session-meta" ? ", with its metadata" : ""}`)
}
document.querySelectorAll(".copy-all").forEach((b) => b.addEventListener("click", () => copySession(b.dataset.source, b)))
document.addEventListener("click", (e) => {
  const b = e.target.closest && e.target.closest(".copy-turn")
  if (b) { e.preventDefault(); copyTurn(b.closest("[data-block]")) }
})
// ---- the earlier sessions on this subject: a count in the title's line, their list over the page

const earlier = document.getElementById("earlier"), earlierOpen = document.getElementById("earlier-open")
const entries = earlier ? [...earlier.querySelectorAll("li")] : []
// What the reader did with the list goes with the staging, which the hub keeps: earlier.py's docstring has the shape. No
// log is kept where no hub frames the page, nor where the staging could not be read, which a save would overwrite.
const used = (act, which) => {
  if (!hub) return
  read.then(() => { if (!readable) return; state.earlier = [...state.earlier, [new Date().toISOString(), act, ...(which ? [which] : [])]]; persist() })
}
let entryAt = 0
const markEntry = (n) => { entryAt = n; entries.forEach((li, i) => li.classList.toggle("at", i === n)) }
const toEntry = (n) => {
  markEntry(Math.max(0, Math.min(entries.length - 1, n)))
  entries[entryAt].focus({ preventScroll: true })
  entries[entryAt].scrollIntoView({ block: "nearest" })
}
const placeEarlier = () => {
  const r = earlierOpen.getBoundingClientRect(), top = Math.max(8, r.bottom + 8)
  earlier.style.top = `${top}px`
  earlier.style.maxHeight = `${innerHeight - top - 12}px`
  earlier.style.left = `${Math.max(12, Math.min(r.left, innerWidth - earlier.offsetWidth - 12))}px`
}
// `again` is the list a reload found open: it stands as it was, is no new opening, and takes the keyboard from nobody,
// who may be typing in the hub's box by then
const showEarlier = (on = earlier.hidden, again = false) => {
  if (on === !earlier.hidden) return
  if (on) setView("turns")  // a phone may show the question rail, and the count is with the turns
  if (on && !again) scrollTo(0, "auto")  // the count scrolls away with the title
  const within = earlier.contains(document.activeElement)
  earlier.hidden = !on
  earlierOpen.setAttribute("aria-expanded", on)
  if (on) placeEarlier()
  if (on && again) markEntry(saved.earlier)
  else if (on) { toEntry(0); used("opened") }
  else if (within) earlierOpen.focus({ preventScroll: true })
}
const copyEarlier = (b) => { write(b.dataset.copy, earlier.hidden ? earlierOpen : b); used("copied", b.dataset.what) }
const copyButton = (what) => earlier.querySelector(`[data-what="${what}"]`)
if (earlier) {
  earlierOpen.addEventListener("click", () => showEarlier())
  addEventListener("resize", () => { if (!earlier.hidden) placeEarlier() })
  // the keys are the list's only while the focus is: the question rail, the review or a turn that takes it closes the list
  document.addEventListener("focusin", (e) => {
    const n = entries.indexOf(e.target.closest("li"))
    if (n >= 0) markEntry(n)
    else if (!earlier.hidden && !earlier.contains(e.target) && e.target !== earlierOpen) showEarlier(false)
  })
  document.addEventListener("click", (e) => {
    const b = e.target.closest(".earlier-copy"), a = e.target.closest("a.earlier-line")
    if (b) copyEarlier(b)
    else if (a) used("followed", a.closest("li").dataset.id)
    else if (!earlier.hidden && !earlier.contains(e.target) && !earlierOpen.contains(e.target)) showEarlier(false)
  })
  if (saved && Number.isInteger(saved.earlier)) showEarlier(true, true)
}

// ---- copying

// Each link's file:// URL as rendered, kept before the hub rewrites it to /f/ for http, so c still copies its path.
const written = new Map()
const keepWritten = (within) => within.querySelectorAll('a[href^="file:" i]').forEach((a) => written.set(a, a.href))
keepWritten(document)

// c copies the link or code under the pointer, or the link Tab focused: a path written as code as the turn
// shows it, `:line` and all, since a click opens the file and the browser's own copy gives its URL;
// any other link its target, a file on this machine as its path; code its text, short of the newline that
// ends a block. A link to a place on the page copies nothing of its own, only code inside it. A link out wins
// over code inside it, so a ticket's tag copies the same wherever the pointer sits on it.
const LINK = "a.path, a[href]:not([href^='#'])"
const copyable = (el) => el && el.closest ? el.closest(LINK) || el.closest("pre, code") : null
const copyText = (el) => {
  if (!el.matches("a") || el.matches(".path")) return el.textContent.replace(/\n$/, "")
  const url = new URL(written.get(el) ?? el.href)
  return url.protocol === "file:" ? decodeURIComponent(url.pathname) : el.href
}
const copyableAt = () => copyable([...document.querySelectorAll(":hover")].at(-1)) || copyable(document.activeElement)
let hint = null
const hideHint = () => { if (hint) { hint.remove(); hint = null } }
const showHint = (el) => {
  if (hint && hint.over === el) return
  hideHint()
  const r = [...el.getClientRects()].at(-1)  // under the last line of a link that wraps
  hint = Object.assign(document.createElement("span"), { className: "key-hint", over: el, innerHTML: "<kbd>c</kbd> copy" })
  Object.assign(hint.style, { left: `${r.left}px`, top: `${r.bottom + 4}px` })
  document.body.append(hint)
}
// mousemove rather than mouseover, so the hint a scroll took away comes back with the pointer's next move
document.addEventListener("mousemove", (e) => { const el = copyable(e.target); if (el) showHint(el) })
document.addEventListener("mouseout", (e) => {
  const el = copyable(e.target)
  if (el && !el.contains(e.relatedTarget) && document.activeElement !== el) hideHint()
})
document.addEventListener("focusin", (e) => { const el = copyable(e.target); if (el) showHint(el) })
document.addEventListener("focusout", (e) => { const el = copyable(e.target); if (el && !el.matches(":hover")) hideHint() })
addEventListener("scroll", hideHint, { capture: true, passive: true })

// ---- what a page with contexts before it opens on

;(async () => {
  // a context that has said nothing yet opens on the turns of the one before
  const bare = !blocks.some((b) => b.id !== "t00"), same = saved?.context === STAGED
  const wants = () => joined.size < Math.max(bare ? 1 : 0, same ? saved.contexts : 0)
    || (saved && !same && !saved.caughtUp && saved.anchor && !document.getElementById(saved.anchor))
  if (!wants()) return
  while (wants()) if (!(await extend())) break
  const first = turns.find((t) => t.id !== "t00")
  if (bare && !saved && first) first.open = true
  arrive()
})()
