// The session page's keys, as one list for the house style's keys.js, whose head comment is the interface. Of two entries
// with one key the first that works now has it. Most act where the reader is: in a note, on a card, in the log once Tab
// gave it the keys, on what they asked, on an item of the question rail, else on the turn marked.
(() => {
  // ---- where the reader is

  const focus = () => document.activeElement
  const writing = () => (noteField && focus() === noteField ? noteDone : asks.editing() ? () => review.focus({ preventScroll: true }) : null)
  const listing = () => !!earlier && !earlier.hidden
  const item = () => { const row = inBand() && !reviewing && current(); return row && !isHead(row) ? row : null }
  const asked = () => { const row = asks.here(); return row?.matches(".ask") ? row : null }
  const turnHere = () => (blocks[cur]?.matches("details.turn") ? blocks[cur] : turns[0])

  // a control a key shows at while the reader sees it; the key works without it too
  const shown = (find) => () => { const el = find(); return el && el.checkVisibility({ visibilityProperty: true }) && !el.matches(":disabled") ? el : true }
  const one = (selector) => shown(() => [...document.querySelectorAll(selector)].find((el) => el.checkVisibility({ visibilityProperty: true })))
  const onItem = (works, selector) => () => { const row = item(); return !!row && works(row) && shown(() => !open && row.querySelector(selector))() }
  const onAsked = (act) => () => !!asked() && shown(() => asked().querySelector(`[data-ask-act="${act}"]`))()

  // ---- what o and O move

  const headIn = (fold) => fold.querySelector(":scope > summary")
  // a fold as a level: closed over the focus, its head takes it
  const level = (fold) => ({
    get open() { return fold.open },
    set open(on) {
      const held = !on && fold.contains(focus())
      setOpen(fold, on)
      if (held) headIn(fold).focus({ preventScroll: true })
    },
  })
  const foldsTo = (el) => {
    const folds = []
    for (let fold = el?.closest("details"); fold; fold = fold.parentElement.closest("details")) folds.unshift(fold)
    return folds
  }
  const innermost = (folds) => folds.filter((fold) => !folds.some((other) => other !== fold && fold.contains(other)))
  // every fold in an element, each with those around it; the element's own where it holds none
  const within = (el) => {
    const folds = innermost([...el.querySelectorAll("details")])
    return (folds.length ? folds : [el]).map((fold) => foldsTo(fold).map(level))
  }
  const ofItem = (row) => [
    ...foldsTo(row).map((fold) => ({
      get open() { return fold.open },
      set open(on) { setOpen(fold, on); focusRow(stops().indexOf(headIn(fold))) },
    })),
    cardOf(row) && { get open() { return open }, set open(on) { on ? openCard(row) : closeDialog() } },
  ]
  // Every fold of the three columns, but for each question the reader asked: opening one marks it as read.
  const everywhere = () => innermost([...document.querySelectorAll("main details:not(.ask, .ask *)")])
    .map(foldsTo).filter(([outermost]) => outermost.checkVisibility()).map((folds) => folds.map(level))
  const inHand = () => {
    unnamed()
    if (reviewing) return []
    if (item()) return [ofItem(item())]
    if (log.keyed()) return log.detail()
    if (asks.here()) return [foldsTo(asks.here()).map(level)]
    if (inBand() && current()) return [foldsTo(current()).map(level)]
    if (rightRail.contains(focus()) && focus().closest("details")) return [foldsTo(focus()).map(level)]
    if (!blocks[cur] || !pane.checkVisibility()) return everywhere()
    const fold = shutOver(blocks[cur]) ?? (onFold?.parentElement.closest("details:not([open])") ? null : onFold)
    return fold?.matches(".run") ? [[level(fold)]] : within(fold ?? blocks[cur])
  }

  // ---- moving

  const step = (by) => {
    if (log.keyed()) log.step(by)
    else if (listing()) toEntry(entryAt + by)
    else if (asks.here()) asks.step(by)
    else if (!log.stepLive(by)) stepTo(by)
  }
  const letGo = () => { follow = "cursor"; cur = -1; onFold = null; mark(); focus()?.blur() }
  const ends = (first) => {
    if (log.keyed()) return first ? log.first() : log.last()
    if (!first) return focusBlock(blocks.length - 1)
    scrollTo(0)
    letGo()
  }
  const scroller = () => focus()?.closest?.(".right-rail, .question-rail, .card-dialog, .earlier")  // which the browser scrolls itself
  const scroll = (key) => {
    const page = pane.clientHeight * 0.85
    const by = { PageDown: page, " ": page, PageUp: -page, ArrowDown: 40, ArrowUp: -40 }[key]
    follow = "scroll"
    if (by !== undefined) pane.scrollBy({ top: by })
    else pane.scrollTop = key === "Home" ? 0 : pane.scrollHeight
  }
  const toQuestionRail = (n) => { setView("question-rail"); foldQuestionRail(false); focusRow(n) }
  // what Escape leaves, the innermost first
  const leaving = () => writing() ? () => writing()(false)
    : typed !== null ? unnamed
    : listing() ? () => showEarlier(false)
    : open ? () => bandKey("Escape")
    : log.isOpen() ? () => log.toggle(false)
    : asks.here() ? () => focus().blur()
    : inBand() ? () => bandKey("Escape")
    : blocks[cur] ? letGo
    : null

  const digits = [..."0123456789"], band = (e) => bandKey(e.key)
  const letters = [...new Set([...rows, ...pastRows].flatMap((row) => [...(row.dataset.options ?? "")]))].filter((key) => key !== "o").sort()
  const isDo = (row) => row.dataset.kind === "do" || isPast(row)
  const nth = (key) => {
    if (open && !reviewing) {
      const card = cardOf(current()), numbered = card?.querySelector("[data-n]")  // a card an earlier mx drew numbers none
      return (numbered ? card.querySelector(`a[data-n="${key}"], [data-n="${key}"] a.link`) : card?.querySelectorAll(".links a")[key - 1])?.click()
    }
    const turn = turnHere(), link = turn?.querySelectorAll(".links a[data-artefact]")[key - 1]
    if (link) link.click()  // a click, so whatever handles one on the page handles the key too
    else say(`turn ${turn ? numberOf(turn) : ""} has no artefact ${key}`)
  }

  const list = [
    { group: "move", key: ["j", "k"], short: "next, previous", does: "next or previous turn, and each row in it that opens; or line of the log, question you asked, earlier session", at: true, run: (e) => step(e.key === "j" ? 1 : -1) },
    { group: "move", key: ["g", "G"], short: "top, last", does: "the top of the turns, or the last one; or of the log's lines", at: true, run: (e) => ends(e.key === "g") },
    { group: "move", key: "N", short: "newest", does: "the newest turn", at: one("[data-newest]"), run: toNewest },
    { group: "move", key: "t", short: "turn by number", does: "a turn by the number it shows, typed after it: t 0 7", at: () => numbered().length > 0, run: () => { focus()?.blur(); typed = ""; say("turn …", true) } },
    { group: "move", key: digits, short: "its number", does: "after t, the turn's number", at: () => typed !== null, names: true, run: (e) => byNumber(e.key) },
    { group: "move", key: ["Enter", "Backspace"], short: "go, take back", does: "after t, go to the number typed so far, or take back a digit", at: () => typed !== null, names: true, run: (e) => byNumber(e.key) },
    { group: "move", key: ["PageDown", "PageUp", " "], short: "scroll", does: "scroll the turns by a page", at: () => !scroller(), run: (e) => scroll(e.key) },
    { group: "move", key: ["ArrowDown", "ArrowUp", "Home", "End"], short: "scroll", does: "scroll them a little, or to an end", at: () => !scroller(), run: (e) => scroll(e.key) },
    { group: "move", key: "Escape", short: "leave", does: "leave what is open or in hand: a note, a card, the log, the question rail, the turn", at: () => !!leaving(), names: true, run: () => leaving()() },

    { group: "question rail", key: ["]", "["], short: "next, previous item", does: "next or previous item of the question rail, or card; past the last, the heads of the agent's steps", at: () => stops().length > 0 && !reviewing, run: (e) => (inBand() ? band(e) : toQuestionRail(Math.max(at, 0))) },
    ...letters.map((key) => ({ group: "question rail", key, short: `pick ${key}`, does: `pick option ${key} of the question`, at: onItem((row) => (row.dataset.options ?? "").includes(key), `[data-pick="${key}"]`), run: band })),
    { group: "question rail", key: "d", short: "done", does: "the to-do is done", at: onItem(isDo, "[data-act=done]"), run: band },
    { group: "question rail", key: "x", short: "dismiss", does: "dismiss the to-do", at: onItem(isDo, "[data-act=dismissed]"), run: band },
    { group: "question rail", key: "n", short: "note", does: "a note on the item, from anywhere on the page", at: shown(() => item() && !open && item().querySelector("[data-act=note]")), run: () => {
      const row = current()
      if (row && isPast(row)) bandKey("n")
      else if (row && !isHead(row) && !reviewing) note(row)
      else say("no item in focus: ] picks one")
    } },
    { group: "question rail", key: "Enter", typing: true, short: "keep", does: "keep the note", at: () => !!writing(), run: () => writing()(true) },
    { group: "question rail", key: "w", short: "wait what", does: "something is off with the item, and the agent says it again", at: onItem(() => true, "[data-act=wait]"), run: band },
    { group: "question rail", key: "u", short: "clear", does: "clear what is staged on the item", at: () => !!item(), run: band },
    { group: "question rail", key: ["p", "P"], short: "its page", does: "open what the item is about, a ticket or a test, or in a browser tab of its own", at: () => !!item() && !!pageOf(item()), run: band },
    { group: "question rail", key: "r", short: "review", does: "review what you staged, or go back", at: one("[data-act=review]"), run: () => (reviewing ? bandKey("r") : openReview()) },
    { group: "question rail", key: "Enter", short: "send", does: "send the batch, from its review", at: () => reviewing && shown(() => review.querySelector("[data-key=Enter]"))(), run: band },
    { group: "question rail", key: "A", short: "your answers", does: "go to your answers", at: () => !!pastList && !pastList.hidden && shown(() => headOf(pastList).querySelector("b"))(), run: () => { open = reviewing = false; toQuestionRail(stops().indexOf(headOf(pastList))) } },
    { group: "question rail", key: "q", short: "question rail", does: "show or hide the question rail", at: one("#fold-question-rail"), run: () => foldQuestionRail() },

    ...(asks.rows.length ? [
      { group: "you asked", key: "U", short: "first", does: "go to the first question you asked", at: true, run: () => { setView("question-rail"); foldQuestionRail(false); asks.step(1) } },
      { group: "you asked", key: "s", short: "seen", does: "mark the question seen, or pin it", at: onAsked("pin"), run: () => asks.pin(asked()) },
      { group: "you asked", key: "w", short: "reply", does: "reply to the question, or ask it again, with your next message", at: onAsked("reply"), run: () => asks.reply(asked()) },
    ] : []),

    { group: "open", key: digits.slice(1), short: "artefact", does: "open the turn's nth artefact, or the open card's", at: true, run: (e) => nth(e.key) },
    { group: "open", key: "l", short: "log", does: "show or hide the turn's log; of the turn under way where none is in hand", at: one("#now"), run: () => log.toggle() },
    { group: "open", key: "m", short: "what it took", does: "show or put away what the turn took: its tokens, its context, your message", at: true, run: () => toggleCard(blocks[cur] || blocks[0]) },
    { group: "open", key: "Tab", short: "log's keys", does: "give the keys to the open log, or back to the turns", at: () => log.isOpen() && !open, run: log.steer },
    { group: "open", key: "Q", short: "right rail", does: "show or hide the right rail", at: one("#fold-right-rail"), run: () => foldRightRail() },

    ...(earlier ? [
      { group: "earlier sessions", key: "Enter", short: "its page", does: "open the page of the one in hand", at: listing, run: () => { const a = entries[entryAt].querySelector("a.earlier-line"); if (a) a.click(); else say("this session has no page") } },
      { group: "earlier sessions", key: "y", short: "copy", does: "copy the one in hand", at: () => listing() && shown(() => copyButton(entries[entryAt].dataset.id))(), run: () => copyEarlier(copyButton(entries[entryAt].dataset.id)) },
      { group: "earlier sessions", key: "i", short: "ids", does: "copy their ids", at: () => listing() && shown(() => copyButton("ids"))(), run: () => copyEarlier(copyButton("ids")) },
      { group: "earlier sessions", key: "e", short: "list", does: "show or hide the earlier sessions on this subject", at: one("#earlier-open"), run: () => showEarlier() },
      { group: "earlier sessions", key: "E", short: "copy all", does: "copy every one of them", at: shown(() => copyButton("all")), run: () => copyEarlier(copyButton("all")) },
    ] : []),

    { group: "copy", key: "y", short: "turn", does: "copy the turn as markdown", at: true, run: () => copyTurn(blocks[cur] || blocks[0]) },
    { group: "copy", key: "Y", short: "session", does: "copy the session as markdown", at: one('.copy-all[data-source="session"]'), run: () => copySession("session") },
    { group: "copy", key: "M", short: "with metadata", does: "copy it with each turn's times and tokens", at: one('.copy-all[data-source="session-meta"]'), run: () => copySession("session-meta") },
    { group: "copy", key: "c", short: "link, code", does: "copy the link or code under the pointer", at: true, run: () => { const el = copyableAt(); if (el) write(copyText(el), el); else say("no link or code under the pointer") } },

    ...schemeKeys.map((entry) => ({ group: "page", ...entry })),
  ]
  // any key of the page's but those that name a turn ends the naming
  const ending = (entry) => (entry.names || !entry.run ? entry : { ...entry, run: (e) => { unnamed(); entry.run(e) } })
  pageKeys(list.map(ending), "Session page", {
    of: "a turn, then what is folded in it; an item's card; the log's lines, then what each asked for and got; the whole page with nothing in hand",
    group: "open", all: inHand,
  })
})()
