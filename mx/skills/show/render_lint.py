#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.11"
# dependencies = ["tyro", "playwright"]
# ///
"""Find text that escapes, crowds or overlaps its box in a rendered HTML page.

Opens each address in a tab of its own, in one headless Chromium context at the given
width, and measures every text element against its box. With --narrow it then measures the
same tab twice more: as the window at 150% zoom, which lays the page out in width/1.5 CSS
pixels, and at 700px; a finding already made at an earlier width is not repeated at a later
one. Findings are geometric, so a clean run means nothing sticks out or collides, not that the
page looks good.

Kinds, by severity:
- escapes: an SVG text runs past the rect it starts in, or past the SVG itself;
  an HTML element's text is wider than its box while its overflow is visible.
- overlap: two SVG texts intersect, or two pieces of HTML text are drawn over each
  other, measured where their glyphs land rather than on their elements' boxes, and
  only where the engine says the browser paints both of them there.
- tight: an SVG text sits closer to its rect's edge than --pad, in a rect that is a
  box rather than a mask sized to the label (reported, never fatal).
- clipped: a box with overflow hidden cuts an HTML text off, by an ellipsis or plainly
  (reported, never fatal: a truncated title is sometimes the design). Its --json cutters
  tell the box meant to truncate from one that was not.
- scrolls: with --one-screen, a page taller than one screen of --width by 900 pixels, or a
  box on it that scrolls down.
- unmeasurable: the page never finished loading or never stopped moving, so nothing on it was
  measured.

Every finding names the element it was measured on, as a path up to the nearest ancestor
carrying an id: a graph label reads as its node.

A page is measured at rest and at the top. The run waits for the page's geometry to hold
still, with none of its requests in flight, before it reads the height, resizes the window to
it, waits again, then scrolls to the top, so what an address' fragment slides under sticky or
fixed chrome is no finding.

Skipped on purpose: overflow under 2px, and a cut under 2px by each box (a clipped finding's
size is the most any one box cut); the touching line boxes of a multi-line label; text a
clip leaves less than 4px of, or a collapsed box hides; and two texts whose glyphs cross by
less than half the shorter one's height. Text inside an ancestor that scrolls sideways never
counts as escaping, and still counts as overlapping. A box that scrolls on either axis never counts
as cutting, even on an axis whose overflow it hides; a box around it still cuts what it shows.

How far the paint-over rule reaches: a surface counts as covering a text when its background
resolves to an opaque colour, so a card drawn as an image or a gradient does not, and neither
does an SVG shape, whose fill is not a background.

render-lint asks the browser what a reader sees of a text, by hit-testing points over it. A point
past the window's edge is reached by scrolling the window, on an axis the reader can scroll. Every
clip is read as a rectangle, and text the page makes inert, or a modal dialog leaves behind it, as
hidden. The paint-over check asks only inside the window, and a pair that meets outside it keeps
its finding.

Exit codes: 0 nothing found, 1 an escape, an overlap or a page past its one screen, 2 a page that never loaded or stopped moving,
3 the run itself failed, a usage error among them. A page that could not be measured outranks a
finding, so a run holding both exits 2.

Examples:

    render-lint figure.html
    render-lint app.html --narrow              # also at 150% zoom and at 700px
    render-lint options.html --one-screen      # what a question links: all of it seen at once
    render-lint page.html?theme=night#row-3    # a query and a fragment go on the address
    render-lint figure.html --crops /tmp/lint  # a PNG per finding, to look at
    render-lint board.html --cache ~/.cache/mx/page-cache  # the CDN answered from disk after the first run
    render-lint a.html b.html --json | jq '.[] | select(.kind != "tight" and .kind != "clipped")'
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import tyro

if TYPE_CHECKING:
    from playwright.sync_api import Page

# The kinds that never fail a run: a crowded label and a truncated title can both be the design.
SOFT = ("tight", "clipped")

# A hash of the page's geometry: every box on it, weighted by where in the document it sits so
# that two boxes trading places do not cancel, and the height the page asks for. A script that
# polls, or a class the page toggles, reads as still because neither moves a box. Readings that
# agree to 0.01px of total drift count as equal.
STILL = r"""
() => {
  let n = 0, s = 0
  for (const el of document.querySelectorAll('body *')) {
    const b = el.getBoundingClientRect()
    s += ++n * (b.x + 2 * b.y + 3 * b.width + 5 * b.height)
  }
  return `${n}:${Math.round(s * 100)}:${document.documentElement.scrollHeight}`
}
"""
# Readings that have to agree before a page counts as at rest: three, so the quiet window is two
# settle intervals of the page's clock wide.
AGREE = 3
# How far the box that scrolls furthest down does.
INNER = """() => Math.max(0, ...[...document.body.querySelectorAll("*")]
  .filter((e) => e.clientHeight && e.checkVisibility({ visibilityProperty: true }) && ["auto", "scroll"].includes(getComputedStyle(e).overflowY))
  .map((e) => e.scrollHeight - e.clientHeight))"""
SCREEN = 900  # pixels high
# Seconds between looks at the requests still in flight, and at what the browser has yet to render,
# while a page waits on them.
REQUEST_POLL = 0.05
# What the browser renders in real time, on a rendering update the page's clock does not drive: a
# content-visibility:auto section in view whose content is still skipped, a lazy image in view not
# yet loaded, and fonts still loading. Its count, which is nothing once the page has drawn them.
UNRENDERED = r"""
() => {
  const seen = (b) => b.bottom > 0 && b.top < innerHeight && b.right > 0 && b.left < innerWidth && b.width + b.height > 0
  let n = document.fonts.status === 'loading' ? 1 : 0
  for (const el of document.querySelectorAll('body *')) {
    if (!seen(el.getBoundingClientRect())) continue
    const inner = el.firstElementChild
    if (inner && getComputedStyle(el).contentVisibility === 'auto' && inner.checkVisibility() && !inner.checkVisibility({ contentVisibilityAuto: true })) n++
    else if (el.tagName === 'IMG' && el.loading === 'lazy' && !el.complete) n++
  }
  return n
}
"""
# Resolves on the browser's next rendering update, where it decides what in view to render and
# delivers intersection observers: a ResizeObserver's first delivery comes there, and the page's
# clock, which fakes animation frames, has no hold on it.
FRAME = "() => new Promise((done) => { const o = new ResizeObserver(() => { o.disconnect(); done() }); o.observe(document.documentElement) })"

MEASURE = r"""
(pad) => {
  const out = []
  // Hit-testing is how the paint-over check below asks what the browser draws where, and it
  // passes straight through a box that takes no pointer. Nothing here moves any layout.
  const relax = document.createElement('style')
  relax.textContent = '* { pointer-events: auto !important }'
  document.head.append(relax)
  const vis = (el) => { const cs = getComputedStyle(el); return cs.display !== 'none' && cs.visibility !== 'hidden' }
  const box = (b) => ({ x: b.left + scrollX, y: b.top + scrollY, w: b.width, h: b.height })
  const snip = (s) => s.trim().replace(/\s+/g, ' ').slice(0, 70)
  // Where a finding sits, as a path to look up on the page: the element, and the nearest
  // ancestors up to the first one carrying an id.
  const at = (el) => {
    const one = (e) => (e.tagName || '').toLowerCase() + (e.id ? '#' + e.id : (e.classList && e.classList[0] ? '.' + e.classList[0] : ''))
    if (el.id) return one(el)
    const parts = [one(el)]
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      if (a.id) { parts.unshift(one(a)); break }
      if (parts.length < 3) parts.unshift(one(a))
    }
    return parts.join(' ')
  }
  const scrolls = (el) => { for (let a = el.parentElement; a; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if (o === 'auto' || o === 'scroll') return true } return false }
  const span = (bs) => { const left = Math.min(...bs.map((b) => b.left)), top = Math.min(...bs.map((b) => b.top)), right = Math.max(...bs.map((b) => b.right)), bottom = Math.max(...bs.map((b) => b.bottom)); return { left, top, right, bottom, width: right - left, height: bottom - top } }
  const round = (n) => Math.round(n * 10) / 10
  for (const el of document.querySelectorAll('body *')) {
    if (el instanceof SVGElement || !vis(el)) continue
    if (getComputedStyle(el).overflowX !== 'visible' || el.clientWidth === 0 || scrolls(el)) continue
    if (el.scrollWidth > el.clientWidth + 2)
      out.push({ kind: 'escapes', where: 'html', el: at(el), text: snip(el.textContent), by: el.scrollWidth - el.clientWidth, box: box(el.getBoundingClientRect()) })
  }
  // What a reader can see of a text is asked of the engine: with every element but the text's own
  // made transparent to the pointer, elementFromPoint answers whether the browser paints that
  // element at a point, which takes in every clip on the page, whatever a position escapes. A
  // point off the window is brought into it by scrolling the window, on an axis the reader can
  // scroll; on one they cannot, it is off the page.
  const passThrough = document.createElement('style')
  passThrough.textContent = '*, *::before, *::after { pointer-events: none !important }'
  document.head.append(passThrough)
  // Takes the pointer back for one element, as an inline !important style, which outranks any the
  // page sets on it but its own inline !important one. Gives back the function that undoes it.
  const lift = (el) => {
    const was = el.getAttribute('style')
    el.style.setProperty('pointer-events', 'auto', 'important')
    return () => (was === null ? el.removeAttribute('style') : el.setAttribute('style', was))
  }
  const doc = document.documentElement
  // Overflow on the root elements is the viewport's: html's, or body's while html has none.
  const viewport = getComputedStyle(doc).overflowX === 'visible' && getComputedStyle(doc).overflowY === 'visible' ? document.body : doc
  const rolls = { overflowX: !['hidden', 'clip'].includes(getComputedStyle(viewport).overflowX), overflowY: !['hidden', 'clip'].includes(getComputedStyle(viewport).overflowY) }
  const backToTop = () => { if (scrollX || scrollY) scrollTo({ left: 0, top: 0, behavior: 'instant' }) }
  // `ask` at the point the window shows (x, y) at once scrolled to it, or undefined where it cannot.
  const probe = (x, y, ask) => {
    const w = doc.clientWidth, h = doc.clientHeight
    if (x < 0 || y < 0 || (x >= w && !rolls.overflowX) || (y >= h && !rolls.overflowY)) return undefined
    const left = Math.floor(x / w) * w, top = Math.floor(y / h) * h
    if (left !== scrollX || top !== scrollY) scrollTo({ left, top, behavior: 'instant' })
    const [cx, cy] = [x - scrollX, y - scrollY]
    return cx >= 0 && cy >= 0 && cx < w && cy < h ? ask(cx, cy) : undefined
  }
  const SIDES = { left: ['overflowX', 1], right: ['overflowX', -1], top: ['overflowY', 1], bottom: ['overflowY', -1] }
  const OPPOSITE = { left: 'right', right: 'left', top: 'bottom', bottom: 'top' }
  const clips = (cs, axis) => cs[axis] !== 'visible' && cs.display !== 'inline' && cs.display !== 'contents'
  const scroller = (cs) => ['auto', 'scroll'].includes(cs.overflowX) || ['auto', 'scroll'].includes(cs.overflowY)
  // Where a box's clip runs on one side: inside its border, past it by its clip margin, or for the
  // viewport, its frame, and on an axis the reader scrolls the whole page.
  const frame = (a, side) => {
    const axis = SIDES[side][0]
    if (a === viewport) return { left: 0, top: 0, right: rolls.overflowX ? doc.scrollWidth : doc.clientWidth, bottom: rolls.overflowY ? doc.scrollHeight : doc.clientHeight }[side]
    const b = a.getBoundingClientRect(), cs = getComputedStyle(a)
    const Side = side[0].toUpperCase() + side.slice(1), border = parseFloat(cs[`border${Side}Width`])
    if (cs[axis] !== 'clip') return b[side] + SIDES[side][1] * border
    // A clip margin is measured out from the box it names, the padding box unless it says otherwise.
    const margin = cs.overflowClipMargin
    const base = margin.includes('border-box') ? 0 : margin.includes('content-box') ? border + parseFloat(cs[`padding${Side}`]) : border
    return b[side] + SIDES[side][1] * (base - (parseFloat(margin.split(' ').find((w) => /\d/.test(w))) || 0))
  }
  // The boxes whose clip reaches a text whatever the engine says, nearest first: those it sits in
  // the flow of, up to the first box positioned out of it.
  const inFlowClips = (el) => {
    const out = []
    for (let a = el; a && a !== viewport; a = a.parentElement) {
      const cs = getComputedStyle(a)
      if (clips(cs, 'overflowX') || clips(cs, 'overflowY')) out.push(a)
      if (['absolute', 'fixed'].includes(cs.position)) break
    }
    return out
  }
  const past = (r, side, edge) => SIDES[side][1] * (r[OPPOSITE[side]] - edge) <= 0
  // The engine lays out on a grid of 1/64px, so an edge found on it is the edge to the pixel.
  const GRID = 64
  // Of two grid steps, one where `on` holds and one where it does not, the step nearest the
  // other where it still holds.
  const flip = (on, yes, no) => {
    while (Math.abs(yes - no) > 1) { const m = Math.round((yes + no) / 2); if (on(m)) yes = m; else no = m }
    return yes
  }
  // The part of one text rect the engine paints, on the assumption every clip is a rectangle: a
  // point it paints, then each edge walked out from that point. Null when a box in whose flow the
  // text sits leaves none of it, or no point 3.5px apart over the rect is painted, which leaves
  // less than 4px. Scrolls the window back to the top before it returns.
  const painted = (el, r, flowClips) => {
    if (flowClips.some((a) => Object.entries(SIDES).some(([side, [axis]]) => clips(getComputedStyle(a), axis) && past(r, side, frame(a, side))))) return null
    const on = (x, y) => probe(x / GRID, y / GRID, (cx, cy) => document.elementFromPoint(cx, cy) === el) === true
    const [L, R, T, B] = [Math.ceil(r.left * GRID), Math.ceil(r.right * GRID) - 1, Math.ceil(r.top * GRID), Math.ceil(r.bottom * GRID) - 1]
    let p = [Math.round((L + R) / 2), Math.round((T + B) / 2)]
    if (!on(...p)) {
      p = null
      const STEP = 3.5 * GRID
      grid: for (let y = T + STEP / 2; y <= B; y += STEP) for (let x = L + STEP / 2; x <= R; x += STEP)
        if (on(Math.round(x), Math.round(y))) { p = [Math.round(x), Math.round(y)]; break grid }
    }
    if (!p) return backToTop(), null
    const row = (x) => on(x, p[1]), col = (y) => on(p[0], y)
    const seen = {
      left: row(L) ? r.left : flip(row, p[0], L) / GRID, right: row(R) ? r.right : (flip(row, p[0], R) + 1) / GRID,
      top: col(T) ? r.top : flip(col, p[1], T) / GRID, bottom: col(B) ? r.bottom : (flip(col, p[1], B) + 1) / GRID,
    }
    return backToTop(), seen
  }
  // Hit-testing answers for the element's whole box, its border included, where its own overflow
  // cuts its text at its clip edge: that one clip is the box's own, so it is applied here.
  const own = (el, seen) => {
    if (!seen) return null
    const cs = getComputedStyle(el)
    const edge = (side) => (clips(cs, SIDES[side][0]) ? frame(el, side) : SIDES[side][1] * -Infinity)
    const kept = {
      left: Math.max(seen.left, edge('left')), top: Math.max(seen.top, edge('top')),
      right: Math.min(seen.right, edge('right')), bottom: Math.min(seen.bottom, edge('bottom')),
    }
    return kept.right > kept.left && kept.bottom > kept.top ? kept : null
  }
  // Whether a text scrolls with a box, asked by scrolling the box a pixel and back.
  const scrollsWith = (s, range, axis) => {
    const [key, side] = axis === 'overflowX' ? ['scrollLeft', 'left'] : ['scrollTop', 'top']
    const was = s[key], before = range.getBoundingClientRect()[side]
    s[key] = was + (was > 0 ? -1 : 1)
    const moved = s[key] !== was && range.getBoundingClientRect()[side] !== before
    s[key] = was
    return moved
  }
  // What one text loses on each side, and to which boxes:
  // - The box whose clip edge lies where the engine says a rect stops showing cut it there.
  // - A line the engine shows none of is cut by the nearest box it lies wholly past.
  // - A box the text sits in the flow of cuts it too, where the engine shows nothing of it past
  //   that box's edge; a box around it then cuts only from that edge on.
  // - A box the reader scrolls cuts nothing that scrolls in it, and a box around it cuts only what
  //   the scroller shows, since the rest is the reader's to scroll to.
  // - An edge no clip explains is the text's own shape, not a cut.
  const cuts = (el, range, parts, flowClips) => {
    let cut = 0
    const by = []
    for (const [side, [axis, sign]] of Object.entries(SIDES)) {
      const stops = parts.filter((p) => p.seen && sign * (p.seen[side] - p.r[side]) > 0.5)
      const gone = parts.filter((p) => !p.seen)
      if (!stops.length && !gone.length) continue
      // how far the text reaches on this side within what the boxes inside the current one show
      let limit = null
      const within = (v) => (limit === null ? v : sign > 0 ? Math.max(v, limit) : Math.min(v, limit))
      const charge = (a, edge) => {
        const here = Math.max(...parts.map((p) => sign * (edge - within(p.r[side]))))
        cut = Math.max(cut, here)
        if (here > 2) by.push(a)
      }
      for (let a = el; a; a = a === viewport ? null : a.parentElement) {
        const cs = getComputedStyle(a)
        if (a !== viewport && !clips(cs, axis)) continue
        const edge = frame(a, side)
        const stopsHere = stops.length ? stops.some((p) => Math.abs(p.seen[side] - edge) < 0.5) : gone.some((p) => past(p.r, side, edge))
        const crosses = parts.some((p) => sign * (edge - within(p.r[side])) > 0)
        if (a === viewport) {
          if (stopsHere && !rolls[axis]) charge(a, edge)
          break
        }
        if (scroller(cs)) {
          if (crosses && scrollsWith(a, range, axis)) {
            if (stopsHere) break
            limit = within(edge)
          }
          continue
        }
        const nothingPast = parts.every((p) => !p.seen || sign * (p.seen[side] - edge) >= -0.5)
        if (stopsHere || (crosses && nothingPast && flowClips.includes(a))) {
          charge(a, edge)
          if (stopsHere) break
          limit = within(edge)
        }
      }
    }
    return { cut, by }
  }
  // display: contents leaves an element with no box, and checkVisibility calls a box-less element
  // hidden; its text is laid out and painted by the formatting context above it.
  const shown = (el) => { const cs = getComputedStyle(el); return el.checkVisibility({ visibilityProperty: true, opacityProperty: true }) || (cs.display === 'contents' && cs.visibility === 'visible' && !!el.parentElement && shown(el.parentElement)) }
  const runs = []
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const el = n.parentElement
    if (!n.nodeValue.trim() || !el || el instanceof SVGElement) continue
    if (!shown(el)) continue
    const range = document.createRange()
    range.selectNodeContents(n)
    const drop = lift(el), flowClips = inFlowClips(el)
    const parts = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0).map((r) => ({ r, seen: own(el, painted(el, r, flowClips)) }))
    const seen = parts.map((p) => p.seen).filter((s) => s && s.right - s.left >= 4 && s.bottom - s.top >= 4)
    const { cut, by } = seen.length ? cuts(el, range, parts, flowClips) : { cut: 0, by: [] }
    drop()
    if (!seen.length) continue
    const text = snip(n.nodeValue)
    if (cut > 2) out.push({ kind: 'clipped', where: 'html', el: at(el), text, by: round(cut), box: box(span(seen)), cutters: [...new Set(by)].map(at) })
    runs.push({ el, text, rects: seen })
  }
  passThrough.remove()
  // An overlap is a collision only where the browser paints both texts. At the point the two
  // meet, elementsFromPoint says what the browser draws there: a card over the page hides the
  // text under it, and two texts nothing covers still collide.
  const SOLID = 0.99
  // A surface Chrome states any way but rgb() is not read as covering, which keeps a finding
  // rather than losing one to a colour space this cannot take an alpha out of.
  const covers = (el) => {
    const cs = getComputedStyle(el)
    const said = cs.backgroundColor.match(/^rgba?\(([^)]+)\)/)
    if (!said) return false
    const parts = said[1].split(/[,/]/)
    return (parts.length < 4 || parseFloat(parts[3]) >= SOLID) && parseFloat(cs.opacity) >= SOLID
  }
  // elementsFromPoint lists the stack topmost first, so what precedes a text's own box in it is
  // drawn over that text.
  const drawn = (el, x, y) => {
    const stack = document.elementsFromPoint(x, y)
    const i = stack.findIndex((e) => e === el || e.contains(el))
    return i >= 0 && !stack.slice(0, i).some(covers)
  }
  // Nine points across the rectangle the two share. A point outside the window cannot be asked
  // about, and a pair with no point inside it keeps its finding rather than losing it unseen:
  // scrolled to, the point would sit under whatever chrome the page pins to the window.
  const collide = (ea, eb, p, q) => {
    const x0 = Math.max(p.left, q.left), x1 = Math.min(p.right, q.right)
    const y0 = Math.max(p.top, q.top), y1 = Math.min(p.bottom, q.bottom)
    let asked = false, both = false
    for (let i = 1; i < 4 && !both; i++) for (let j = 1; j < 4 && !both; j++) {
      const x = x0 + (x1 - x0) * i / 4, y = y0 + (y1 - y0) * j / 4
      if (x < 0 || y < 0 || x >= doc.clientWidth || y >= doc.clientHeight) continue
      asked = true
      both = drawn(ea, x, y) && drawn(eb, x, y)
    }
    return both || !asked
  }
  const flat = []
  runs.forEach((run, i) => run.rects.forEach((r) => flat.push({ i, r })))
  flat.sort((p, q) => p.r.top - q.r.top)
  const paired = new Set()
  for (let a = 0; a < flat.length; a++)
    for (let b = a + 1; b < flat.length && flat[b].r.top < flat[a].r.bottom; b++) {
      const [p, q] = [flat[a].r, flat[b].r]
      const pair = [flat[a].i, flat[b].i].sort((x, y) => x - y).join(':')
      if (flat[a].i === flat[b].i || paired.has(pair)) continue
      const over = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top)
      if (Math.min(p.right, q.right) - Math.max(p.left, q.left) < 2) continue
      if (over < 0.5 * Math.min(p.bottom - p.top, q.bottom - q.top)) continue
      const [one, two] = [runs[flat[a].i], runs[flat[b].i]]
      if (!collide(one.el, two.el, p, q)) continue
      paired.add(pair)
      out.push({ kind: 'overlap', where: 'html', el: at(one.el) + ' | ' + at(two.el), text: one.text + ' | ' + two.text, by: 0, box: box(span([p, q])) })
    }
  const inside = (a, b, p) => a.left >= b.left + p && a.right <= b.right - p && a.top >= b.top + p && a.bottom <= b.bottom - p
  const meets = (a, b) => a.left + 2 < b.right - 2 && b.left + 2 < a.right - 2 && a.top + 2 < b.bottom - 2 && b.top + 2 < a.bottom - 2
  for (const svg of document.querySelectorAll('svg')) {
    if (!vis(svg)) continue
    const sb = svg.getBoundingClientRect()
    const rects = [...svg.querySelectorAll('rect')].map((r) => r.getBoundingClientRect())
    const texts = [...svg.querySelectorAll('text')].filter(vis).map((t) => ({ t, b: t.getBoundingClientRect() })).filter(({ b }) => b.width > 0)
    for (const { t, b } of texts) {
      const text = snip(t.textContent)
      const host = rects.find((rb) => b.left >= rb.left && b.left < rb.right && b.top >= rb.top && b.top < rb.bottom)
      if (host && !inside(b, host, 0)) {
        const by = Math.max(b.right - host.right, host.left - b.left, b.bottom - host.bottom, host.top - b.top)
        out.push({ kind: 'escapes', where: 'svg rect', el: at(t), text, by: round(by), box: box(b) })
      } else if (host && !inside(b, host, pad) && host.width > b.width + 3 * pad && host.height > b.height + 3 * pad) {
        const gap = Math.min(b.left - host.left, host.right - b.right, b.top - host.top, host.bottom - b.bottom)
        out.push({ kind: 'tight', where: 'svg rect', el: at(t), text, by: round(gap), box: box(b) })
      }
      if (!inside(b, sb, 0)) out.push({ kind: 'escapes', where: 'svg', el: at(t), text, by: round(Math.max(b.right - sb.right, sb.left - b.left, b.bottom - sb.bottom, sb.top - b.top)), box: box(b) })
    }
    for (let i = 0; i < texts.length; i++)
      for (let j = i + 1; j < texts.length; j++)
        if (meets(texts[i].b, texts[j].b) && collide(texts[i].t, texts[j].t, texts[i].b, texts[j].b))
          out.push({ kind: 'overlap', where: 'svg', el: at(texts[i].t) + ' | ' + at(texts[j].t), text: snip(texts[i].t.textContent) + ' | ' + snip(texts[j].t.textContent), by: 0, box: box(texts[i].b) })
  }
  relax.remove()
  return out
}
"""


@dataclass
class Args:
    files: Annotated[list[Path], tyro.conf.Positional]
    """HTML files to check. A query string and a fragment may follow the path (page.html?theme=night#row-3)."""
    width: int = 1400
    """Viewport width in CSS pixels; the page gets the height it asks for."""
    narrow: bool = False
    """Also measure each page at width/1.5 (the window at 150% zoom) and at 700px, in the same tab,
    narrowest last; a width not narrower than --width is skipped."""
    one_screen: bool = False
    """Fail a page that is taller than one screen at --width, for a page that has to be taken in at once."""
    pad: float = 6.0
    """Clearance in pixels an SVG text needs from its rect's edge before it counts as tight."""
    settle: float = 0.25
    """Seconds the page's clock runs forward between readings of its geometry; three that agree mean
    it is at rest."""
    patience: float = 20.0
    """Seconds a page gets to load and come to rest, and again to come to rest at each later width,
    before it is reported unmeasurable: the time waited on its requests and the time its clock was
    run forward, together."""
    crops: Path | None = None
    """Directory for one PNG per finding, the finding's box with a margin around it."""
    cache: Path | None = None
    """Directory answering every remote request from a copy kept there, fetched once when missing
    (page_cache.py says how). A copy is never refreshed, so a page linking an address whose content
    moves is measured against the day it was first fetched."""
    json: bool = False
    """Emit findings as a JSON array. Schema: [{"file": str, "width": int, "kind": "escapes"|"overlap"|"tight"|"clipped"|"scrolls"|"unmeasurable", "where": str, "el": str, "text": str, "by": float, "box": {"x","y","w","h"}, "crop": str|null}], `crop` null without --crops and for a finding past the page's edge, and a clipped finding adds "cutters": [str], every box that cuts off what the boxes inside it left showing."""


def chromium(args: Args) -> list[dict]:  # pragma: no cover: drives Chromium, which test_render_lint.py's checks run
    from playwright.sync_api import TimeoutError, sync_playwright

    findings: list[dict] = []
    with sync_playwright() as pw:
        # the run it belongs to, as `browsers --help` defines it
        browser = pw.chromium.launch(executable_path=browser_path(),
                                     args=[f"--mx-run={os.environ.get('MX_RUN') or os.getcwd()}"])
        # One context, a tab per address: a fresh document and window each time, and whatever the
        # pages fetch in common, a graph engine among them, fetched once.
        context = browser.new_context(viewport={"width": args.width, "height": SCREEN})
        for spec in args.files:
            page = context.new_page()
            page.clock.install()
            if args.cache:
                from page_cache import serve

                serve(context, args.cache)
            try:
                for f in measure(page, spec, args, TimeoutError, before=len(findings)):
                    findings.append({"file": str(spec), "crop": None} | f)
            finally:
                page.close()
        browser.close()
    return findings


def main(args: Args, browse: Callable[[Args], list[dict]] = chromium) -> int:
    """Measure every page `args` names in `browse`, print what it found, and return the exit code."""
    if args.crops:
        args.crops.mkdir(parents=True, exist_ok=True)
    findings = browse(args)
    if args.json:
        print(json.dumps(findings, indent=1))
    else:
        for f in findings:
            by = f"{f['by']}px" if f["kind"] not in ("overlap", "unmeasurable") else ""
            crop = f"  {f['crop']}" if f["crop"] else ""
            print(f"{f['file']} {f['width']}px: {f['kind']:12} {f['where']:9} {by:>8}  {f['el']}  {f['text']!r}{crop}")
        fatal = sum(f["kind"] not in SOFT for f in findings)
        print(f"{len(findings)} findings, {fatal} fatal", file=sys.stderr)
    if any(f["kind"] == "unmeasurable" for f in findings):
        return 2
    return 1 if any(f["kind"] not in SOFT for f in findings) else 0


def measure(page: Page, spec: Path, args: Args, slow: type[Exception],
            clock: Callable[[], float] = time.monotonic, before: int = 0) -> list[dict]:
    """What one address, in a tab of its own, holds at each width it comes to rest at (`at_widths`).
    `before` is how many findings the run has made on other pages: a crop is named by its number in
    the run, since many a page is called index.html."""
    path = str(spec) if Path(spec).is_file() else str(spec).partition("#")[0].partition("?")[0]
    found: list[dict] = []
    made: set[tuple] = set()
    for width, restless in at_widths(page, spec, args, slow, clock):
        if restless:
            found.append(unmeasurable(width, restless))
            continue
        here = page.evaluate(MEASURE, args.pad)
        if args.one_screen and width == args.width and (over := max(page.viewport_size["height"] - SCREEN, page.evaluate(INNER))) > 0:
            here.append({"kind": "scrolls", "where": "page", "el": "", "by": over, "text": f"past one screen of {width}x{SCREEN}",
                         "box": {"x": 0, "y": SCREEN, "w": width, "h": over}})
        for f in [f for f in here if same(f) not in made]:
            f["width"] = width
            if args.crops:
                b, m = f["box"], 24
                # not the window's height: a page laid out in vh outgrows the window made as tall as it
                wide, tall = (page.evaluate(f"document.documentElement.{side}") for side in ("scrollWidth", "scrollHeight"))
                if b["x"] - m >= wide or b["y"] - m >= tall or b["x"] + b["w"] + m <= 0 or b["y"] + b["h"] + m <= 0:
                    found.append(f)  # past the page's edge, where there is nothing to picture
                    continue
                out = args.crops / f"{Path(path).stem}-{before + len(found) + 1:02d}-{f['kind']}.png"
                page.screenshot(path=str(out), full_page=True, clip={"x": max(0, b["x"] - m), "y": max(0, b["y"] - m), "width": b["w"] + 2 * m, "height": b["h"] + 2 * m})
                f["crop"] = str(out)
            found.append(f)
        made |= {same(f) for f in here}
    return found


def address(spec: Path | str) -> str:
    """Where a tab opens `spec`: a file, with the query and the fragment that follow its path, or an address as it stands."""
    if str(spec).startswith(("http://", "https://")):
        return str(spec)
    if Path(spec).is_file():  # its name may hold a `#` or a `?`
        return Path(spec).resolve().as_uri()
    head, mark, fragment = str(spec).partition("#")
    path, _, query = head.partition("?")
    return Path(path).resolve().as_uri() + (f"?{query}" if query else "") + mark + fragment


def loading_on(page: Page) -> set:
    """The page's requests in flight from here on, kept current as they come and go."""
    loading: set = set()
    # An event stream stays open for as long as its page does.
    page.on("request", lambda r: loading.add(r) if r.resource_type != "eventsource" else None)
    page.on("requestfinished", lambda r: loading.discard(r))
    page.on("requestfailed", lambda r: loading.discard(r))
    return loading


def at_widths(page: Page, spec: Path | str, args: Args, slow: type[Exception],
              clock: Callable[[], float] = time.monotonic) -> Iterator[tuple[int, str]]:
    """Bring one address to each width in turn: at rest, in a window as tall as the page, at the top. Yields the
    width, and why the page never rested there, which ends the walk; empty where it did. A later width resizes the
    same tab rather than loading the page again. `slow` is what the page raises when it outlasts the patience it was
    given to load.

    The patience is each width's, not each wait's: the rests and the scroll at one width share one
    deadline, and the load shares the first width's."""
    loading, left = loading_on(page), args.patience
    try:
        page.goto(address(spec), timeout=args.patience * 1000)
    except slow:
        yield args.width, f"still loading after {args.patience:g}s"
        return
    narrower = sorted({w for w in (round(args.width / 1.5), 700) if w < args.width}, reverse=True)
    for n, width in enumerate([args.width, *(narrower if args.narrow else [])]):
        if n:
            # The window keeps the last width's height, so a page that is as tall here costs one rest.
            left = args.patience
            page.set_viewport_size({"width": width, "height": page.viewport_size["height"]})
        still, left = at_rest(page, loading, args, left, clock)
        tall = page.evaluate("document.documentElement.scrollHeight")
        if still and tall != page.viewport_size["height"]:
            page.set_viewport_size({"width": width, "height": tall})
            still, left = at_rest(page, loading, args, left, clock)
        if still and page.evaluate("scrollX || scrollY"):
            # instant, because a page set to scroll smoothly would still be travelling on the next call
            page.evaluate("scrollTo({top: 0, left: 0, behavior: 'instant'})")
            still, left = at_rest(page, loading, args, left, clock)
        if not still:
            waiting = loading or page.evaluate(UNRENDERED)
            yield width, f"still {'loading' if waiting else 'moving'} after {args.patience:g}s"
            return
        yield width, ""


def same(finding: dict) -> tuple:
    """What makes two findings at different widths one."""
    return finding["kind"], finding["where"], finding["el"], finding["text"]


def unmeasurable(width: int, why: str) -> dict:
    return {"width": width, "kind": "unmeasurable", "where": "page", "el": "", "by": 0, "text": why, "box": {"x": 0, "y": 0, "w": 0, "h": 0}}


def at_rest(page: Page, loading: set, args: Args, left: float, clock: Callable[[], float]) -> tuple[bool, float]:
    """Block until AGREE readings of the page's geometry in a row agree with none of its requests
    in flight, or `left` seconds of patience are spent; answers whether it rested, and the patience
    left. A request pending drops every reading before it, since what it brings (a module, a
    stylesheet, a font) moves the page when it lands, and so does what the browser has yet to render
    in view (UNRENDERED). Each reading follows a rendering update of the browser's own; between
    readings the page's own clock runs `settle` forward, firing its timers and frames at once. A
    request and an unrendered section are waited on in real time, as Playwright reports a request's
    end only to a wait in progress."""
    seen: list[str] = []
    started, ran = clock(), 0.0
    while True:
        page.evaluate(FRAME)
        pending = loading or page.evaluate(UNRENDERED)
        seen = [] if pending else [*seen, page.evaluate(STILL)]
        spent = clock() - started + ran
        if seen and seen[-AGREE:].count(seen[-1]) == AGREE:
            return True, left - spent
        if spent > left:
            return False, 0.0
        if pending:
            page.wait_for_timeout(REQUEST_POLL * 1000)
        else:
            page.clock.run_for(args.settle * 1000)
            ran += args.settle


def browser_path() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        if found := shutil.which(name):
            return found
    return None


def cli() -> None:
    try:
        args = tyro.cli(Args, description=__doc__)
    except SystemExit as stop:  # argparse answers a usage error with 2, which a page holds here
        raise SystemExit(3 if stop.code else 0) from None
    if not args.files:  # tyro takes a list of none, as an unset variable or an empty glob leaves it
        print("no page to measure", file=sys.stderr)
        sys.exit(3)
    try:
        code = main(args)
    except Exception:
        traceback.print_exc()
        code = 3
    sys.exit(code)


if __name__ == "__main__":
    cli()
