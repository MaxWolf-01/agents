// The tool-call log: a drawer over both rails, showing what the
// focused turn did (page.js marks that turn's block .cur); with none focused, the turn under way's,
// else the newest turn's; k on the newest turn goes on to the turn under way. l opens and closes
// it, a turn's button opens it on that turn, and Esc closes it. While a turn is under way, the right rail
// says what the agent is doing (#now), and a click there opens the log on that turn.
// The log shows a turn at one of three levels, one choice for the whole log: a line per stretch of work,
// named by what the agent said before it; a row per step under each; or everything, each step's
// request and result open. Tab, or a click on a line, hands the keys to the open
// log (keys.js binds them): they are on one line, or above the first, on the whole log. The steps live beside the
// page in tool-calls.js, which the first opening loads; until then the page holds none of them. An image a result held is a file of its own, loaded as its step is opened.
// The turn under way's are in live-calls.js, which the live hook rewrites as
// each call starts and ends, and which the page loads again while it is in view: every POLL while a turn is under
// way, every IDLE while none is, but as a hub tab says where it is in one (turnTold). It runs after page.js
// in the same page, and uses its `pane` and `blocks`.
const log = (() => {
  const nowRow = document.getElementById("now")
  const HLJS = "https://cdnjs.cloudflare.com/ajax/libs/highlight.js/11.11.1/highlight.min.js"
  const HLJS_SRI = "sha384-RH2xi4eIQ/gjtbs9fUXM68sLSi99C7ZWBRX1vDrVv6GQXRibxXLbwO2NGZB74MbU"
  const CUT = 1500  // the characters of a request or a result a step shows until "show all"
  const POLL = 2000  // ms between two loads of the turn under way's calls
  const IDLE = 10000  // ms between two loads while no turn is under way
  // How long the now line's model may trail the turn: past STANDS after the first step it did not see, its line is an
  // old one. Past QUIET with no step, or LONGEST with one still running, the turn may be over with no hook to say so,
  // or the agent be writing one long thing.
  const STANDS = 2 * 60e3, QUIET = 3 * 60e3, LONGEST = 10 * 60e3
  const WORDS = 12  // the now line's longest

  const ICON = {
    command: '<path d="M4 17l6-5-6-5M12 19h8"/>',
    read: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    write: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
    web: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    subagent: '<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><circle cx="17" cy="9" r="2"/><path d="M15 20a5 5 0 0 1 6-4.5"/>',
    thinking: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6"/>',
    other: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.5-2.5z"/>',
    summary: '<path d="M5 7h14M5 17h14"/>',
    steps: '<path d="M4 5h16M8 10h12M8 14.5h12M4 19.5h16"/>',
    everything: '<path d="M4 4h16M4 8h16M4 12h16M4 16h16M4 20h16"/>',
  }
  // what a count of each kind counts: one, several
  const NAMES = { command: ["command run", "commands run"], read: ["file read or searched", "files read or searched"], write: ["file written", "files written"],
    web: ["look on the web", "looks on the web"], subagent: ["subagent", "subagents"], thinking: ["thought", "thoughts"], other: ["other tool", "other tools"] }
  const icon = (k) => `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${ICON[k] || ICON.other}</svg>`
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c])
  const secs = (a, b) => (a && b ? Math.max(0, (Date.parse(b) - Date.parse(a)) / 1000) : null)
  // sizes as session_page.py's `size`, `about_tokens` and `amount` write them: bytes in decimal units after the glyph
  // that says whether the model read or wrote them, tokens estimated at four characters each
  const encoder = new TextEncoder(), bytes = (text) => encoder.encode(text).length
  const size = (n) => (n < 1000 ? `${n} B` : n < 999950 ? `${(n / 1000).toFixed(1)} kB` : `${(n / 1e6).toFixed(1)} MB`)
  const guess = (text) => Math.ceil((text.length - (text.match(/[\ud800-\udbff][\udc00-\udfff]/g)?.length ?? 0)) / 4)
  const about = (text) => `≈${guess(text).toLocaleString("en")} tokens`
  const amount = (glyph, count) => `<span class="amount"><svg class="glyph" aria-hidden="true"><use href="#g-${glyph}"/></svg>${count}</span>`
  // rounded before it is split, or 119.7 s would be 1m 60s
  const took = (s) => (s == null ? "" : s < 1 ? "<1s" : spell(Math.round(s)))
  const spell = (s) => (s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`)

  // ---- loading, once, at the first opening: the steps, and the highlighter, which nothing waits for

  const script = (src, integrity) => new Promise((done, fail) => {
    const s = Object.assign(document.createElement("script"), { src, onload: done, onerror: fail })
    if (integrity) Object.assign(s, { integrity, crossOrigin: "anonymous" })
    document.head.append(s)
  })
  // the steps of an earlier context's turns by the file they are in, each file read once; undefined until it is, null where there is none
  const earlier = new Map()
  const loadEarlier = (src) => {
    if (earlier.has(src)) return
    earlier.set(src, undefined)
    reads = reads.then(async () => {
      const own = window.toolCalls
      window.toolCalls = null
      await script(src).catch(() => {})
      for (const steps of Object.values(window.toolCalls ?? {})) for (const s of steps) if (s.images) s.images = s.images.map((image) => new URL(image, src).href)
      earlier.set(src, window.toolCalls)
      window.toolCalls = own
      if (isOpen()) draw()
    })
  }
  const stepsOf = (b) => {
    if (!b.dataset.calls) return window.toolCalls?.[b.id]
    loadEarlier(b.dataset.calls)
    return earlier.get(b.dataset.calls)?.[b.dataset.turn]
  }
  let reads = Promise.resolve()  // one file after the other, since each sets the same `toolCalls`
  let loading = false, settled = false  // whether tool-calls.js was asked for, and whether it came or failed
  const load = () => {
    if (loading) return
    loading = true
    reads = script(nowRow.dataset.src).catch(() => {}).finally(() => { settled = true; if (isOpen() && shownFor !== LIVE) draw() })
    script(HLJS, HLJS_SRI).then(() => panel.querySelectorAll("pre.code").forEach(colourOnSight), () => {})
  }
  // the turn under way's calls as the file has them now, null with none under way; no file is none either
  const loadLive = () => {
    const src = `${nowRow.dataset.live}?${Date.now()}`
    return script(src).catch(() => (window.liveCalls = null))
      .finally(() => document.querySelectorAll(`script[src="${src}"]`).forEach((s) => s.remove()))
  }

  // ---- the text of a request or a result, as the model wrote or read it, and its colours
  // The text goes in first; the highlighter only wraps it in spans, a block at a time as it comes into view.

  const EXT = { py: "python", ts: "typescript", tsx: "typescript", js: "javascript", mjs: "javascript", jsx: "javascript", sh: "bash", bash: "bash",
    zsh: "bash", json: "json", jsonl: "json", md: "markdown", html: "xml", xml: "xml", svg: "xml", css: "css", scss: "scss", yaml: "yaml", yml: "yaml",
    toml: "ini", ini: "ini", rs: "rust", go: "go", c: "c", h: "c", cpp: "cpp", java: "java", kt: "kotlin", lua: "lua", sql: "sql", rb: "ruby",
    swift: "swift", mk: "makefile", nix: "nix", diff: "diff", patch: "diff" }
  const langOf = (path) => {
    const name = String(path || "").split("/").pop()
    if (name === "Makefile") return "makefile"
    return EXT[name.includes(".") ? name.split(".").pop().toLowerCase() : ""] || ""
  }
  // a language by a text's own shape: JSON, or JSON a line; a diff; a script that names its interpreter
  const INTERPRETER = { python: "python", bash: "bash", sh: "bash", zsh: "bash", node: "javascript", bun: "typescript", ruby: "ruby" }
  const parses = (text) => { try { JSON.parse(text); return true } catch { return false } }
  const langBy = (text) => {
    if (/^\s*[[{]/.test(text) && (parses(text) || text.trim().split("\n").every(parses))) return "json"
    if (/^(diff --git |@@ -\d+(,\d+)? \+\d)/m.test(text)) return "diff"
    return INTERPRETER[text.match(/^#!.*?\b(python|bash|zsh|sh|node|bun|ruby)/)?.[1]] || ""
  }
  // a command that only prints files of one kind prints that kind
  const langPrinted = (command) => {
    if (!/^\s*(cat|head|tail|sed -n)\s[^|;&<>`$()\n]*$/.test(command)) return ""
    const langs = new Set(command.split(/\s+/).map((word) => langOf(word.replace(/['"]/g, ""))).filter(Boolean))
    return langs.size === 1 ? [...langs][0] : ""
  }
  // the number and mark a Read result carries at the front of each line, which the highlighter is spared
  const NUMBER = /^ *\d+[→\t]/
  const highlighted = (text, lang) => hljs.highlight(text, { language: lang, ignoreIllegals: true }).value
  const coloured = (text, lang, numbered) => {
    if (!numbered) return highlighted(text, lang)
    const lines = text.split("\n"), numbers = lines.map((line) => line.match(NUMBER)?.[0] ?? "")
    return highlighted(lines.map((line, k) => line.slice(numbers[k].length)).join("\n"), lang).split("\n")
      .map((line, k) => (numbers[k] ? `<span class="line-number">${numbers[k]}</span>` : "") + line).join("\n")
  }
  const colours = new Map()  // a block's coloured HTML by its language and text, so a log drawn again is not plain first
  const colour = (pre) => {
    const code = pre.firstElementChild, text = code.textContent, { lang, numbered } = pre.dataset, key = `${lang} ${text}`
    if (!colours.has(key)) try { colours.set(key, coloured(text, lang, numbered).replace(/\r/g, "&#13;")) } catch { return }
    code.innerHTML = colours.get(key)
    // a character HTML cannot hold, such as NUL, keeps the block plain
    if (code.textContent !== text) { colours.delete(key); code.textContent = text }
  }
  const sight = new IntersectionObserver((seen) => seen.forEach((s) => { if (s.isIntersecting) { sight.unobserve(s.target); colour(s.target) } }), { scrollMargin: "600px" })
  const colourOnSight = (pre) => {
    if (!window.hljs || !hljs.getLanguage(pre.dataset.lang)) return
    colours.has(`${pre.dataset.lang} ${pre.textContent}`) ? colour(pre) : sight.observe(pre)
  }

  // what a step asked for and what came back, each a block: whether it is the result, its text, language and class
  const pieces = (s) => {
    const i = s.input, lang = langOf(i.file_path || i.notebook_path), out = []
    const asked = (text, lang, cls = "") => out.push({ text: String(text || ""), lang, cls })
    if (s.tool === "Bash") asked(i.command, "bash")
    else if (s.tool === "Edit" || s.tool === "MultiEdit") (i.edits || [i]).forEach((e) => { asked(e.old_string, lang, "del"); asked(e.new_string, lang, "add") })
    else if (s.tool === "Write") asked(i.content, lang || langBy(String(i.content || "")), "add")
    else if (s.tool !== "Read") asked(JSON.stringify(i), "json")
    // where a result's images show, the lines standing in for them in its text do not
    const text = s.images?.length ? s.output.split("\n").filter((line) => line !== "[image]").join("\n") : s.output || ""
    if (!text) return out
    const numbered = s.tool === "Read" && NUMBER.test(text), bare = numbered ? text.replace(new RegExp(NUMBER, "gm"), "") : text
    const read = s.failed ? "" : s.tool === "Read" ? lang : s.tool === "Bash" ? langPrinted(i.command || "") : ""
    out.push({ result: true, text, lang: read || langBy(bare), cls: s.failed ? "failed" : "", numbered })
    return out
  }
  // a block's text is cut at CUT until "show all"
  const block = ({ text, lang, cls, numbered }) => `<pre class="code ${cls}" data-lang="${lang}"${numbered ? " data-numbered=1" : ""}><code></code></pre>` +
    (text.length > CUT ? `<button class="more" type="button">show all ${text.length.toLocaleString()} characters</button>` : "")
  const fill = (pre, text) => { pre.firstElementChild.textContent = text; colourOnSight(pre) }
  // the step's line names the file; a Read of part of one says which part
  const where = (s) => {
    const i = s.input
    if (s.tool !== "Read" || !(i.offset || i.limit)) return ""
    return `<p class="path">${i.offset ? `from line ${i.offset}` : "from the top"}${i.limit ? ` · ${i.limit} lines` : ""}</p>`
  }
  const contents = (s) => {
    const shown = pieces(s), el = Object.assign(document.createElement("div"), { className: "detail" })
    el.innerHTML = where(s) + shown.map((p) => (p.result ? `<p class="label">${s.failed ? "error" : "result"}</p>` : "") + block(p)).join("") + images(s)
    el.querySelectorAll("pre.code").forEach((pre, k) => fill(pre, shown[k].text.slice(0, CUT)))
    return el
  }
  // the images a result holds, small, each a link to the whole one
  const images = (s) => (s.images || []).map((src) =>
    `<a class="image" href="${esc(src)}" target="_blank" rel="noopener" data-tip="open the whole image"><img src="${esc(src)}" alt="an image the model saw"></a>`).join("")

  // ---- the drawer

  const panel = Object.assign(document.createElement("aside"), { className: "log", id: "log" })
  panel.setAttribute("aria-label", "the log")
  document.body.append(panel)
  // its left edge is the question rail's left edge, whatever width it has (folded, the narrow layout's single
  // column), so it covers both rails whole; where it is hidden (a phone, on the turns), the window
  const questionRail = document.querySelector(".question-rail")
  const place = () => (panel.style.left = `${questionRail ? questionRail.getBoundingClientRect().left : 0}px`)
  if (questionRail) new ResizeObserver(place).observe(questionRail)
  addEventListener("resize", place)
  const cursor = () => blocks.find((b) => b.classList.contains("cur"))
  const focused = () => cursor() || blocks[0]
  // the turn under way shows where no turn is focused, or where the reader went on to it from the newest turn
  let toLive = false, cursorWas
  const target = () => (window.liveCalls && (toLive || !cursor()) ? LIVE : focused())
  const LIVE = "live"
  // a turn by its number and headline, or its reply's first line; the one under way by the
  // now line, which drawNow writes
  const label = (b) => {
    if (b === LIVE) return '<span class="now-line"></span>'
    if (!b) return "no turn yet"
    return `${b.matches("details.turn") ? `<span class="v-num">${numberOf(b)}</span> ` : ""}${esc(gist(b))}`
  }
  const gist = (b) => ticks[blocks.indexOf(b)].querySelector(".hl").textContent
  let shownFor = null

  // what a step wrote and read, as the model sees it: a thought or a call's request written, and the call's result read
  const spent = (s) => {
    const made = s.kind === "thinking" ? s.output : JSON.stringify(s.input), read = s.kind === "thinking" ? "" : s.output || ""
    const line = (what, text) => `${what}: ${bytes(text).toLocaleString("en")} bytes, ${about(text)}`
    const tip = s.kind === "thinking" ? line("the thought it wrote", made) : `${line("the request it wrote", made)}${read ? `\n${line("the result it read", read)}` : ""}`
    return `<span class="size" data-tip="${esc(tip)}">${amount("wrote", size(bytes(made)))}${read ? amount("read", size(bytes(read))) : ""}</span>`
  }
  const running = (s) => `<span class="took running" data-at="${esc(s.at)}">${took(secs(s.at, new Date().toISOString()))}…</span>`
  // when a step started, on the clock
  const hours = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" })
  const clock = (iso) => (iso ? hours.format(new Date(iso)) : "")
  // a step's icon, its verb (ran, read, …) in the icon's tooltip
  const kind = (s) => `<span class="kind" data-tip="${esc(s.kind === "thinking" ? "thought" : s.verb)}">${icon(s.kind)}</span>`
  // a step's row: its icon, what it acted on, then in columns of their own whether it failed, its sizes, how long it took and when it started
  const step = (s, n) => `<div class="step${s.kind === "thinking" ? " thinking" : ""}" data-n="${n}" data-line="${esc(keyOf(s, n))}"><button type="button">${kind(s)}` +
    `<span class="subject">${esc(s.kind === "thinking" ? s.output : s.subject)}</span>` +
    `<span class="failed"${s.failed ? ' data-tip="failed">✕' : ">"}</span>${spent(s)}` +
    `${s.kind === "thinking" ? '<span class="took"></span>' : s.done ? `<span class="took">${took(secs(s.at, s.done))}</span>` : running(s)}` +
    `<span class="at">${clock(s.at)}</span></button></div>`

  // ---- the levels

  const LEVELS = ["summary", "steps", "everything"]
  const SAYS = { summary: "Summary\nA line per stretch of work.", steps: "Steps\nA row per step.", everything: "Everything\nWhat each step asked for and what came back." }
  const LEVEL = KEY + ":log"
  let level = LEVELS[0]
  try { if (LEVELS.includes(sessionStorage.getItem(LEVEL))) level = sessionStorage.getItem(LEVEL) } catch {}
  // the lines the reader opened or closed against the level, by their keys, until the level or the turn changes
  let turned = new Set()
  const isOpenLine = (key, isStep) => (isStep ? level === "everything" : level !== "summary") !== turned.has(key)
  // the same line through every redraw of the turn under way, whose texts land ahead of steps already there
  const keyOf = (s, n) => s.id ?? String(n)

  // A turn's steps as stretches of work: each what the agent said and the steps it then took. Several texts with no
  // step between them open one stretch. Texts with none after them are the turn's reply, which the page shows, or, in
  // the turn under way, what the agent is about to do.
  const stretches = (steps, live) => {
    const out = []
    steps.forEach((s, n) => {
      const now = out.at(-1)
      if (s.kind !== "said") now ? now.steps.push([s, n]) : out.push({ said: [], steps: [[s, n]] })
      else if (now && !now.steps.length) now.said.push(s)
      else out.push({ said: [s], steps: [] })
    })
    return out.filter((x) => x.steps.length || live)
  }
  const tallyOf = (steps) => {
    const tally = {}
    steps.forEach((s) => (tally[s.kind] = (tally[s.kind] || 0) + 1))
    return Object.entries(tally).map(([k, n]) => `<span data-tip="${n} ${NAMES[k][+(n !== 1)]}">${icon(k)}${n}</span>`).join("")
  }
  // A call whose result never came is over once a batch begun after it came back whole. One failed call of a batch
  // comes back ahead of the others, so it says nothing of them.
  const isRunning = (s, steps) => !s.done && s.kind !== "thinking" && s.kind !== "said"
    && !steps.some((t) => t.done && !t.failed && Date.parse(t.at) > Date.parse(s.at))
  const stretch = ({ said, steps }) => {
    const all = steps.map(([s]) => s), first = all[0], key = first ? `stretch ${keyOf(first, steps[0][1])}` : "stretch", waits = all.find((s) => isRunning(s, shownSteps))
    const ends = all.map((s) => s.done || s.at).sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1)
    const name = said.length ? said.map((s) => s.subject).join(" ") : gistOf(first)
    const whole = said.some((s) => /\n|\]\(/.test(s.output.trim())) ? said : []  // the name lacks a text's lines and where its links go
    return `<section class="stretch" data-line="${esc(key)}"><button type="button" class="stretch-head"><span class="name">${esc(name)}</span>` +
      `<span class="did">${tallyOf(all)}</span>${!first ? '<span class="took"></span>' : waits ? running({ at: first.at }) : `<span class="took">${took(secs(first.at, ends))}</span>`}` +
      `<span class="at">${clock((said[0] || first).at)}</span></button>` +
      `<div class="stretch-body">${whole.map((s) => `<p class="said">${esc(s.output.trim())}</p>`).join("")}${steps.map(([s, n]) => step(s, n)).reverse().join("")}</div></section>`
  }

  // Drawn again over the same turn, as its calls come in, the log keeps the lines the reader opened, the one the
  // keys are on and where they scrolled to, and follows the newest call where they were at the end.
  function draw() {
    const was = panel.querySelector(".log-steps"), now = target(), same = now === shownFor && was
    const kept = same && { top: was.scrollTop, line: lines()[at]?.dataset.line }
    sight.disconnect()
    if (!same) { turned = new Set(); colours.clear() }
    shownFor = now
    panel.dataset.level = level
    const steps = (shownFor === LIVE ? window.liveCalls.steps : shownFor && stepsOf(shownFor)) || []
    shownSteps = steps
    const did = steps.filter((s) => s.kind !== "said")
    const first = did[0], last = did[did.length - 1]
    // a turn begins with its message, ahead of its first step
    const began = shownFor === LIVE && (window.liveCalls.heard?.[0] ?? first)
    const span = began ? running(began) : !first ? "" : `<span class="took" data-tip="From the first step to the last">${took(secs(first.at, last.done || last.at))}</span>`
    const work = stretches(steps, shownFor === LIVE)
    const from = shownFor?.dataset?.calls, calls = from ? earlier.get(from) : settled ? window.toolCalls ?? null : undefined
    const empty = shownFor === LIVE ? "no tool calls yet"
      : calls === undefined ? "loading the tool calls…"
      : !calls ? from ? "the tool calls are not beside that turn's page" : "the tool calls are not beside this page: the next turn's render writes them"
      : "no tool calls for this turn"
    panel.innerHTML = `
      <div class="log-head">
        <span class="which">${label(shownFor)}</span>${span}
        <span class="levels" role="group" aria-label="how much the log shows">${LEVELS.map((l) =>
          `<button type="button" data-level="${l}" aria-pressed="${l === level}" aria-label="${l}" data-tip="${SAYS[l]}${"\n"}o and O go through the three, once Tab has given the log the keys.">${icon(l)}</button>`).join("")}</span>
      </div>
      <div class="log-steps">${work.length ? work.map(stretch).reverse().join("") : `<p class="log-empty">${empty}</p>`}</div>`
    drawNow()
    const box = panel.querySelector(".log-steps")
    box.querySelectorAll("[data-line]").forEach(show)
    at = kept?.line ? lines().findIndex((el) => el.dataset.line === kept.line) : -1
    if (kept) box.scrollTop = kept.top
    point(at, false)
  }

  // a line opened or closed as the level and the reader have it: a stretch shows its steps; a step, what it asked for
  // and what came back; a thought, its whole text
  function show(el) {
    const isStep = el.matches(".step"), open = isOpenLine(el.dataset.line, isStep)
    el.classList.toggle("open", open)
    if (!isStep || shownSteps[+el.dataset.n].kind === "thinking") return
    if (!open) return el.querySelector(".detail")?.remove()
    if (!el.querySelector(".detail")) el.append(contents(shownSteps[+el.dataset.n]))
  }
  function flip(el) {
    if (!el) return
    const key = el.dataset.line
    turned.has(key) ? turned.delete(key) : turned.add(key)
    show(el)
  }
  // the lines the reader sees, which the keys walk: a stretch, and its steps where it is open
  const lines = () => [...panel.querySelectorAll(".stretch, .stretch.open .step")]
  function setLevel(to) {
    panel.dataset.level = level = to
    try { sessionStorage.setItem(LEVEL, level) } catch {}
    const line = lines()[at], on = line?.closest(".stretch")
    turned = new Set()
    panel.querySelectorAll("[data-level]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.level === level))
    panel.querySelectorAll("[data-line]").forEach(show)
    const all = lines()
    point(all.includes(line) ? all.indexOf(line) : all.indexOf(on))
  }

  // ---- the keys, while the log holds them: `at` is the line they are on, -1 the whole log

  let keyed = false, at = -1
  function point(n, scroll = true) {
    const els = lines()
    at = els.length ? Math.max(-1, Math.min(n, els.length - 1)) : -1
    els.forEach((el, k) => el.classList.toggle("cur", keyed && k === at))
    if (scroll && els[at]) els[at].querySelector("button").scrollIntoView({ block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" })
  }
  function steer(on) {
    keyed = on
    panel.classList.toggle("keyed", on)
    if (on) document.activeElement?.blur()  // or Enter would press the turn or the line that had the focus
    point(at)
  }

  panel.addEventListener("click", (e) => {
    const to = e.target.closest("button[data-level]")
    if (to) return setLevel(to.dataset.level)
    const more = e.target.closest(".more")
    if (more) {
      const pre = more.previousElementSibling, step = more.closest(".step")
      fill(pre, pieces(shownSteps[+step.dataset.n])[[...step.querySelectorAll("pre.code")].indexOf(pre)].text)
      return more.remove()
    }
    const head = e.target.closest(".stretch-head, .step > button")
    if (!head) return
    const el = head.parentElement
    flip(el)
    at = lines().indexOf(el)
    steer(true)
  })
  // a click anywhere else hands the keys back to the turns
  document.addEventListener("mousedown", (e) => { if (keyed && !panel.contains(e.target)) steer(false) })

  // ---- what the agent does now, in the right rail: the model's line (now_line.py) while it is a current one,
  // else the newest step in the words the log has for it

  // It is the first of the steps under way. On a phone, the width at which page.css shows one view at a time, it stands over
  // the question rail too, and the folded right rail shows it alone.
  const side = document.querySelector(".side"), phone = matchMedia("(max-width: 44rem)"), first = nowRow.parentElement
  const placeNow = () => {
    if (phone.matches) side.prepend(nowRow)
    else if (rightRail.classList.contains("folded")) rightRailHead.after(nowRow)
    else first.append(nowRow)
  }
  placeNow()
  phone.addEventListener("change", placeNow)
  addEventListener("folded", placeNow)
  const cut = (text) => { const words = text.split(/\s+/).filter(Boolean); return words.slice(0, WORDS).join(" ") + (words.length > WORDS ? "…" : "") }
  const gistOf = (s) => {
    if (s.kind === "thinking") return "Thinking"
    if (s.kind === "command") return s.subject
    const subject = /^\S*\/\S+$/.test(s.subject) ? s.subject.split("/").pop() : s.subject
    return `${s.verb[0].toUpperCase()}${s.verb.slice(1)} ${subject}`
  }
  function nowSays(live, now) {
    const steps = live.steps.filter((s) => s.kind !== "said"), last = steps.at(-1), running = steps.findLast((s) => isRunning(s, steps))
    const events = [...(live.heard || []).map((h) => h.at), ...live.steps.flatMap((s) => [s.at, s.done])].filter(Boolean).map((at) => Date.parse(at))
    const quiet = events.length ? now - Math.max(...events) : 0, minutes = `${Math.floor(quiet / 60e3)}m`
    if (running && quiet > LONGEST) return `Running for ${minutes}: ${gistOf(running)}`
    if (!running && quiet > QUIET) return `No new step for ${minutes}${last ? `, last: ${gistOf(last)}` : ""}`
    if (live.now) {
      const unseen = steps.find((s) => Date.parse(s.at) > Date.parse(live.now.asked))
      if (!unseen || now - Date.parse(unseen.at) < STANDS) return live.now.line
    }
    return last ? gistOf(last) : "Taking up your message"
  }
  function drawNow() {
    const live = window.liveCalls
    if (!live) return
    const says = cut(nowSays(live, Date.now()))
    document.querySelectorAll(".now-line").forEach((el) => { if (el.textContent !== says) el.textContent = says })
  }

  // While the page is in view, it loads the turn under way's calls again. The open log is drawn again
  // where they changed; where they did not, its running calls' times move on. The now line ages with the clock.
  // A hub tab keeps the session page of each unit it is not showing in a frame it hides, whose document
  // still counts as shown and hears nothing when the tab shows it again: a hidden frame only looks every
  // POLL whether it is shown, and stands still meanwhile.
  const shown = () => !document.hidden && (!window.frameElement || window.frameElement.checkVisibility({ visibilityProperty: true }))
  let liveWas, next = null
  let turnOn = null  // whether a turn is under way, by the hub tab's word; null where none gave it, or it does not know
  // The hub tab calls this as the page loads and at each of its redraws. Its word that no turn is under way
  // goes over the file's, which keeps the calls of a turn the user interrupted.
  window.turnTold = (on) => {
    if (on === turnOn) return
    turnOn = on
    poll()
  }
  const poll = async () => {
    const seen = shown()
    if (seen || turnOn === false) await tick()
    else root.classList.remove("live")
    clearTimeout(next)  // a poll the page's coming into view started, beside the timer's: one chain goes on
    if (turnOn !== false) next = setTimeout(poll, turnOn || window.liveCalls || !seen ? POLL : IDLE)
  }
  const tick = async () => {
    if (turnOn !== false) await loadLive()
    if (turnOn === false) window.liveCalls = null  // told meanwhile, too
    root.classList.toggle("live", !!window.liveCalls)
    const live = JSON.stringify(window.liveCalls ?? null)
    drawNow()
    if (isOpen() && (target() !== shownFor || (shownFor === LIVE && live !== liveWas))) draw()
    else document.querySelectorAll(".took.running").forEach((el) => (el.textContent = `${took(secs(el.dataset.at, new Date().toISOString()))}…`))
    liveWas = live
  }

  const isOpen = () => panel.classList.contains("open")
  function toggle(open = !isOpen()) {
    nowRow.setAttribute("aria-expanded", String(open))
    panel.classList.toggle("open", open)
    if (!open) return steer(false)
    load()
    place()
    draw()
    poll()  // a turn may have begun since the last look
  }
  // a turn's own button sits in the summary, which the click would open
  pane.addEventListener("click", (e) => {
    const b = e.target.closest(".turn-log")
    if (!b) return
    e.preventDefault()
    const block = b.closest("[data-block]")
    ;(block.querySelector(":scope > summary") ?? block).focus({ preventScroll: true })
    toLive = false
    isOpen() ? draw() : toggle(true)
  })
  // on a phone, which has no Esc, the way out of the log: a view's name, or the bar's control to the newest turn
  document.querySelectorAll("#views, .bar .newest").forEach((el) => el.addEventListener("click", () => toggle(false)))
  nowRow.addEventListener("click", () => { toLive = !!window.liveCalls; isOpen() ? draw() : toggle(true) })
  poll()
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll() })
  // k on the newest turn goes on to the turn under way, which j leaves for the newest turn again; whether it did
  const stepLive = (by) => {
    if (!isOpen() || !window.liveCalls || (by > 0 ? !toLive : !cursor() || cursor() !== blocks[0] || foldHere())) return false
    toLive = by < 0
    draw()
    return true
  }
  // whatever moves the page's focus (j, k, a click, n, t) moves the open log with it, off the turn under way
  new MutationObserver(() => {
    if (cursor() !== cursorWas) { cursorWas = cursor(); toLive = false }
    if (isOpen() && target() !== shownFor) draw()
  })
    .observe(pane, { subtree: true, attributes: true, attributeFilter: ["class"] })

  // ---- what o and O move, as keys.js in the house style has it: a list of levels for each thing

  const lineLevel = (el) => ({
    get open() { return el.classList.contains("open") },
    set open(on) {
      const line = lines()[at]
      if (on !== this.open) flip(el)
      if (!line) return queueMicrotask(levelled)  // once every line has moved
      const all = lines()
      point(all.includes(line) ? all.indexOf(line) : all.indexOf(line.closest(".stretch")))
    },
  })
  // the whole log moved by a level its lines now agree on is at that level, which is kept for the other turns
  const levelled = () => {
    const agree = (which, open) => [...panel.querySelectorAll(which)].every((el) => el.classList.contains("open") === open)
    const to = LEVELS.find((l) => agree(".stretch", l !== "summary") && agree(".step", l === "everything"))
    if (to && to !== level) setLevel(to)
  }
  const detail = () => {
    const line = lines()[at], stretches = line ? [line.closest(".stretch")] : [...panel.querySelectorAll(".stretch")]
    return stretches.flatMap((el) => {
      const steps = line?.matches(".step") ? [line] : [...el.querySelectorAll(".step")]
      return steps.length ? steps.map((step) => [lineLevel(el), lineLevel(step)]) : [[lineLevel(el)]]
    })
  }

  return {
    isOpen, toggle, stepLive, detail, keyed: () => keyed, steer: () => steer(!keyed),
    step: (by) => point(at + by), first: () => point(0), last: () => point(lines().length - 1),
  }
})()
