// The page: what the modules beside this one decide, put into the document, and what the document says handed to them.
import { mount } from "../../hub/page/mount.ts";
import * as Anns from "./annotations.ts";
import * as Boxes from "./boxes.ts";
import * as Cards from "./cards.ts";
import { WHOLE, type Comment, type Texts } from "./data.ts";
import * as Files from "./files.ts";
import * as Following from "./following.ts";
import { highlighted, just } from "./highlight.ts";
import * as Hunks from "./hunks.ts";
import { icon } from "./icons.ts";
import * as Images from "./images.ts";
import * as Lens from "./lens.ts";
import * as Markdown from "./markdown.ts";
import * as Motion from "./motion.ts";
import { button, dismiss, plusMinus } from "./parts.ts";
import { patchOf } from "./patch.ts";
import { reading, type Marks } from "./reading.ts";
import { saving, serverSaves } from "./saving.ts";
import * as Sections from "./sections.ts";
import * as Summary from "./summary.ts";

const $ = (id: string) => document.getElementById(id);
const { changed } = Files;

/* ================= what stays packed until it is read =================
   DATA.packed holds the texts files start from, by key, and the commits' diffs. TEXTS is the texts, null until a gap or a
   commit is first opened: withTexts(fn) runs fn at once from then on, and once they are unpacked before. */
let TEXTS: Texts | null = null, unpacking: Promise<void> | null = null;

function unpacked() {
  return unpacking ??= (async () => {
    const bytes = Uint8Array.from(atob(DATA.packed), c => c.charCodeAt(0));
    delete DATA.packed;
    const { texts, commits } = await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate"))).json();
    commits.forEach((cs, si) => cs.forEach((fs, ci) => fs.forEach((f, fi) => Object.assign(DATA.sources[si].commits[ci].files[fi], f))));
    TEXTS = texts;
  })();
}
const withTexts = fn => TEXTS ? fn() : unpacked().then(fn);

/* ================= state ================= */
const RANGE = Files.viewOf(DATA.sources, (s, si, path) => si + ":" + path);
let VIEW: Files.View = RANGE;
let LENS = new Set<string>();   // the commits the lens shows, as "si:short"; empty shows the full diff
const MANY = DATA.sources.length > 1;
const HIST_IDS = Lens.historyIds(DATA.sources), COMMITS = HIST_IDS.length;
const NOTES = Anns.placedNotes(DATA.notes ?? [], RANGE.all);
const AGENT_RESOLVED = new Set(DATA.agentResolved || []);
const HTTP = location.protocol.startsWith("http");
let SERVED = false;   // the server said it saves; set by loadState, before anything renders
const FROM_WATCH = !!DATA.restart;   // only --watch writes its restart command into the page it renders
const READING_KEY = "dv-reading:" + DATA.key;
const placeOf = (key: string) => VIEW.all.find((x) => x.f.key === key);
const fileOf = (key: string) => placeOf(key)?.f;   // none for the whole diff
let READY_STATE = false;   // the state file was read
const S = {
  split: innerWidth >= 1000, wrap: true, filterMode: "path" as Files.FilterMode,   // two columns of code need the width
  imageView: "2-up" as Images.ImageView,   // one view for every image on the page
  focus: -1,                          // index into VIEW.hunks
  ann: null as { kind: Anns.Kind; id: number } | null,   // the annotation in hand
  undo: null as Comment | null,       // the comment deleted last
  folded: new Map<string, Files.Fold>(),   // the directories folded in the tree and on the page, by foldKey
};
let MARKS: Marks = { viewed: new Set(), expand: new Map() };

/* ---- the state file, and following it ---- */
const STATE = location.pathname + ".state.json";
/* a file kept beside this page, parsed; null while nothing is written there, or when no server answers */
async function fetchBeside(suffix) {
  try {
    const res = await fetch(location.pathname + suffix, { cache: "no-store" });
    if (res.ok) return await res.json();
  } catch (e) {}
  return null;
}
/* reached at each use, since a browser that keeps nothing refuses even to name it */
const STORE = {
  getItem: (key: string) => localStorage.getItem(key),
  setItem: (key: string, value: string) => localStorage.setItem(key, value),
  removeItem: (key: string) => localStorage.removeItem(key),
};
const FILE = saving({
  read: () => fetchBeside(".state.json"),
  // keepalive: a reload right after typing must not cancel the save the reload then reads. A browser refuses one of over 64 KiB
  // (https://fetch.spec.whatwg.org/#http-network-or-cache-fetch), and a character is at most three bytes; a longer save has the browser's copy alone
  write: (file) => {
    const body = JSON.stringify(file);
    return fetch(STATE, { method: "POST", body, keepalive: body.length < 20_000 }).then((res) => res.status);
  },
  store: STORE,
  now: Date.now,
  every: (ms, run) => { const timer = setInterval(run, ms); return () => clearInterval(timer); },
  merging, say: toast, works: saveWorks,
}, { copyKey: "dv-state:" + DATA.key, writer: `${Date.now().toString(36)}.${Math.random().toString(36).slice(2, 8)}` });
const READING = reading(STORE, READING_KEY);
const reviewed = (): Anns.Reviewed => ({ ...FILE.review, notes: NOTES, agentResolved: AGENT_RESOLVED, lensed: LENS.size > 0, many: MANY });
const persist = () => { if (SERVED) FILE.persist(); };

let UNSAVED = false;   // the state loaded holds a write that never landed
async function loadState() {
  SERVED = HTTP && await serverSaves(() => fetch("/.health", { cache: "no-store" }), () => new Promise((done) => setTimeout(done, 500)));
  const { unsaved, from } = FILE.load(HTTP ? await fetchBeside(".state.json") : null, DATA.saved, SERVED);
  UNSAVED = unsaved;
  MARKS = READING.load(from);
  READY_STATE = true;
}
function changeReading(change: (m: Marks) => void) { MARKS.viewed = READING.change(MARKS, change); }
function syncReading() {
  const viewed = READING.changedElsewhere(MARKS.viewed);
  if (viewed) { MARKS.viewed = viewed; showViewed(); }
}
function follow() {
  if (!READY_STATE) return;
  syncReading();
  FILE.follow();
}
function saveWorks(works) {
  if (works) {
    document.querySelector(".savefail")?.remove();   // saving again is the whole message; a stale warning is a lie
    reloadWhenFree();
  } else if (!document.querySelector(".savefail")) showBanner(Sections.notSaving(DATA.key));
}
/* a banner under the bar; what is run once it is dismissed */
function bannerOf(el, dismissed = () => {}) {
  const made = mount<Sections.BannerDo>(el, (does, e) => {
    if (does === "dismiss") { made.remove(); dismissed(); }
    else if (does === "full") setLens(new Set());
    else copyFrom(does, e);
  });
  return made;
}
const showBanner = (el, dismissed?) => document.querySelector(".top").after(bannerOf(el, dismissed));

/* another page's save, merged in: only the cards whose annotations changed are redrawn, and what the reader is looking at stays put */
function merging(merge) {
  const keys = [WHOLE, ...VIEW.all.map((x) => x.f.key)], sigs = () => { const r = reviewed(); return keys.map((key) => Anns.signature(r, key)); };
  const before = sigs(), { renamed } = merge(), after = sigs();
  if (S.ann?.kind === "comment") S.ann.id = renamed.get(S.ann.id) ?? S.ann.id;
  const dirty = keys.filter((_, i) => after[i] !== before[i]);
  if (!dirty.length) return;
  const draft = takeDraft();
  if (draft?.existingId) draft.existingId = renamed.get(draft.existingId) ?? draft.existingId;
  keepingPlace(() => {
    for (const key of dirty) refreshAnnotations(key);
    restoreDraft(draft);   // its row went with the card's annotations
  });
}

/* what the reader is looking at stays where it is while annotations appear or vanish above it: the
   first row under the sticky headers is measured before and put back after. The browser's own scroll
   anchoring does the same, except when the node it anchored on is removed and made again, which a
   redrawn annotation is; a code row is never redrawn, so it is the one measured */
function keepingPlace(fn) {
  const top = document.querySelector(".top"), head = document.querySelector(".fhead"), main = document.querySelector(".main");
  let el = null, before = 0;
  if (top && head && main) {
    const r = main.getBoundingClientRect();
    // hit testing returns cells, never rows: the row is the cell's ancestor
    let hit = document.elementsFromPoint(r.left + Math.min(240, r.width / 2), top.offsetHeight + head.offsetHeight + 2)
      .map(e => e.closest("table.diff tr, .imgblock, .binmsg, .summary, .src-hdr")).find(Boolean);
    while (hit && hit.matches("tr.crow, tr.arow")) hit = hit.previousElementSibling;   // an annotation may be redrawn; the row above it stays
    if (hit) { el = hit; before = hit.getBoundingClientRect().top; }
  }
  fn();
  if (el && el.isConnected && el.getClientRects().length) {   // a row whose card just collapsed has no place to be put back to
    const after = el.getBoundingClientRect().top;
    if (after !== before) scrollBy(0, after - before);
  }
}
function canEdit() {
  if (SERVED) return true;
  toast(HTTP ? "read-only: this page's server does not save comments"
             : "read-only: this page is open as a file, so comments have nowhere to go");
  return false;
}

/* ================= the document's odds and ends ================= */

let toastTimer = null;
function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.style.display = "none", 8000);
}
// a panel resized in a container makes the browser report a ResizeObserver loop as an error; it is harmless
window.addEventListener("error", e => { if (!/^ResizeObserver loop/.test(e.message)) toast("JS error: " + e.message); });
window.addEventListener("unhandledrejection", e => toast("JS error: " + (e.reason && e.reason.message || e.reason)));
function copyText(t, onDone) {
  const fallback = () => {
    const ta = document.createElement("textarea");
    ta.value = t; document.body.append(ta); ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    if (ok) onDone();
    else toast("copy failed: the clipboard is blocked here; in the browser console: copy(commentsMarkdown()), copy(diffText(false)) or copy(diffText(true))");
  };
  if (navigator.clipboard && navigator.clipboard.writeText)
    navigator.clipboard.writeText(t).then(onDone, fallback);
  else fallback();
}

Object.assign(window, { commentsMarkdown, diffText });   // what the message above names
/* the button pressed copies its text, and says so for a moment */
function copyFrom({ copy }: { copy: string }, e: MouseEvent) {
  const btn = e.currentTarget as HTMLElement, words = btn.lastChild as Text, was = btn.dataset.says ??= words.data;   // pressed again, it shows "copied" already
  copyText(copy, () => { words.data = "copied"; setTimeout(() => words.data = was, 1200); });
}

if (window.hljs) hljs.registerLanguage("just", just);
const codeIn = (lang: string | null) => (text: string) => highlighted(window.hljs, text, lang);

/* ================= hunks ================= */
/* the hunk that stays put on screen is the one widened upward, or the one below a gap that fills from above */
function expandHunk(f, hi, dir, n, anchorHi = dir < 0 ? hi : null) {
  if (f.length == null) { toast(Hunks.nothingToOpen(f)); return; }
  withTexts(() => {
    openCard(CARDS.get(f.key));
    ensureRendered(f.key);
    const anchor = anchorHi == null ? null : rowAnchor(hunkTbody(f.key, anchorHi));
    const done = (dir < 0 ? Hunks.expandAbove : Hunks.expandBelow)(f, hi, n, TEXTS);
    if (!done) return;
    keepOpened(f.key, Hunks.widened(MARKS.expand.get(f.key), hi, dir < 0 ? done : 0, dir > 0 ? done : 0));
    rerenderCard(f.key);
    restoreAnchor(f.key, anchorHi, anchor);
  });
}
function toggleWholeFile(f) {
  if (f.length == null) { toast(Hunks.nothingToOpen(f)); return; }
  withTexts(() => {
    const was = MARKS.expand.get(f.key);
    keepOpened(f.key, f.before ? Hunks.closeWhole(f, was) : Hunks.openWhole(f, was, TEXTS));
    openCard(CARDS.get(f.key));
    rerenderCard(f.key);
  });
}
/* the context open in one file, kept in this tab and in the reading state */
function keepOpened(key, opened) {
  const change = (m: Marks) => { opened ? m.expand.set(key, opened) : m.expand.delete(key); };
  change(MARKS);
  changeReading(change);
}
function applyStoredExpand() {   // onto the view as it is built; the files of every other view have keys of their own
  for (const [key, opened] of MARKS.expand) { const f = fileOf(key); if (f) Hunks.reopen(f, opened, TEXTS); }
}

function hunkTbody(fileKey, hi) {
  return document.querySelector(`tbody.hunk[data-key="${CSS.escape(fileKey)}"][data-hi="${hi}"]`);
}
function rowAnchor(tbody) {
  const td = tbody && tbody.querySelector("td.no[data-no]");
  return td ? { side: td.dataset.side, no: td.dataset.no, top: td.getBoundingClientRect().top } : null;
}
function restoreAnchor(fileKey, hi, a) {
  const tbody = a && hi != null && hunkTbody(fileKey, hi);
  const td = tbody && tbody.querySelector(`td.no[data-side="${a.side}"][data-no="${a.no}"]`);
  if (td) scrollBy(0, td.getBoundingClientRect().top - a.top);
}

/* ================= images =================
   A card scrolls its versions as one: a spot in one version sits at the same place in the other, as it does in the overlaid
   views. 2-up is a window per version, locked together; the overlaid views look through one. */
interface Look { slider: number; drawn: Images.Drawn | null; zoom: number | null; last: number | null; pan: [number, number] }
const LOOKS = new WeakMap<object, Look>();   // file -> how its card shows its image
function lookAt(f): Look {
  if (!LOOKS.has(f)) LOOKS.set(f, { slider: 50, drawn: null, zoom: null, last: null, pan: [0, 0] });
  return LOOKS.get(f);
}
const viewIn = (f) => Images.viewIn(f, S.imageView);
const imageOf = (f) => document.querySelector(`.imgblock[data-key="${CSS.escape(f.key)}"]`) as HTMLElement;
function imageBlock(f) {
  const look = lookAt(f), block = mount(Cards.imageBlock(f, look.slider, DATA.imageLimit), setImageView);
  for (const img of block.querySelectorAll("img")) {
    const v = f.image[img.closest(".imgside").dataset.side];
    img.addEventListener("load", () => layoutImages(block, f));
    img.addEventListener("error", () => {
      v.broken = true;
      const miss = document.createElement("div");
      miss.className = "imgmiss";
      miss.textContent = Images.missing(v, DATA.imageLimit);
      img.closest(".imgframe").replaceChildren(miss);
      layoutImages(block, f);
    });
  }
  const range = block.querySelector(".imgslider input");
  range.addEventListener("input", () => { look.slider = +range.value; layoutImages(block, f); });
  wireZoom(block, block.querySelector(".imgscroll"), f);
  let width = 0;   // fit follows the card's width: a resized window, the tree or the history opening
  // on the next frame, like the top bar's height: a new fit changes the card's own height, mid-observation
  new ResizeObserver(() => {
    if (block.clientWidth !== width) { width = block.clientWidth; requestAnimationFrame(() => layoutImages(block, f)); }
  }).observe(block);
  layoutImages(block, f);
  return block;
}
function layoutImages(block, f) {
  const view = viewIn(f), look = lookAt(f), stage = block.querySelector(".imgview"), scroller = block.querySelector(".imgscroll"), beside = view === "2-up";
  stage.style.setProperty("--p", look.slider);
  block.querySelectorAll(".pills .pill").forEach((c) => c.classList.toggle("on", c.dataset.view === view));
  block.querySelector(".imgslider").classList.toggle("hidden", !Images.hasSlider(view));
  stage.className = `imgview ${Images.VIEWS[view]}`;   // first, so the measuring below sees this view's columns
  if (beside) stage.style.width = "";         // an overlaid view's width would squeeze them
  const imgs = [...stage.querySelectorAll("img")].map((img) => [img, f.image[img.closest(".imgside").dataset.side]]);
  for (const [img, v] of imgs) if (img.complete && img.naturalWidth) [v.w, v.h] = [img.naturalWidth, img.naturalHeight];
  block.querySelector(".imgdims").textContent = Images.imageFacts(f);
  const across = beside ? Math.min(...[...stage.children].map((side) => side.clientWidth)) : scroller.offsetWidth;
  const drawn = Images.drawn(f, look.zoom, { across, cap: parseFloat(getComputedStyle(block).getPropertyValue("--img-cap")), scrollbar: scrollbarThickness() });
  if (!drawn) return;   // nothing decoded yet, or the card not on the page yet: load and resize come back
  look.drawn = drawn;
  look.zoom = drawn.zoom;
  stage.classList.toggle("zoomed", !!drawn.zoom);
  stage.classList.toggle("magnified", drawn.magnified);
  for (const [img, v] of imgs) if (v.w) img.style.width = `${v.w * drawn.scale}px`;
  for (const canvas of stage.querySelectorAll(".imgcanvas")) Object.assign(canvas.style, { width: `${drawn.width}px`, height: `${drawn.height}px` });
  if (!beside) stage.style.width = `${drawn.width}px`;
  scroller.style.height = beside ? "" : drawn.window;
  for (const frame of stage.querySelectorAll(".imgframe")) frame.style.height = beside && frame.querySelector(".imgcanvas") ? drawn.window : "";
  block.querySelector(".imgzoom").textContent = drawn.says;
  panTo(block, f, ...look.pan);
  placeGhost(block, f);
}
let SCROLLBAR = null;
function scrollbarThickness() {   // the house's, or the platform's where it takes none; overlay scrollbars have none
  if (SCROLLBAR == null) {
    const probe = document.createElement("div");
    probe.style.cssText = "position:absolute;visibility:hidden;overflow:scroll;width:60px;height:60px";
    document.body.append(probe);
    SCROLLBAR = probe.offsetHeight - probe.clientHeight;
    probe.remove();
  }
  return SCROLLBAR;
}

/* ---- zoom and pan: one scale and one scroll position per card, whichever window moves ---- */
const PANNED = new WeakMap();   // window -> the scroll position this page last gave it, so its echo is not taken for a move
function windowsOf(block, f) {
  return viewIn(f) === "2-up" ? [...block.querySelectorAll(".imgframe:has(> .imgcanvas)")] : [block.querySelector(".imgscroll")];
}
function panTo(block, f, left, top) {
  for (const w of windowsOf(block, f)) {
    w.scrollLeft = left; w.scrollTop = top;
    PANNED.set(w, [w.scrollLeft, w.scrollTop]);
  }
  const w = windowsOf(block, f)[0];
  if (w) lookAt(f).pan = [w.scrollLeft, w.scrollTop];
}
/* to a scale, holding still the image point at (x, y) in window w */
function zoomAt(block, f, scale, w, x, y) {
  const look = lookAt(f), was = look.drawn, [left, top] = [w.scrollLeft, w.scrollTop];
  look.zoom = Images.zoomTo(scale, was.fit);
  look.last = look.zoom ?? look.last;
  layoutImages(block, f);
  panTo(block, f, Images.heldAt(left, x, was.scale, look.drawn.scale), Images.heldAt(top, y, was.scale, look.drawn.scale));
}
/* in (1), out (-1) or to fit (0), around the middle of the window */
function zoomStep(f, dir) {
  const block = imageOf(f), w = block && windowsOf(block, f)[0], { drawn } = lookAt(f);
  if (!w || !drawn) { toast("this image has no version on the page to zoom"); return; }
  zoomAt(block, f, Images.zoomStep(drawn, dir), w, w.clientWidth / 2, w.clientHeight / 2);
}

/* 2-up: a ring in each other version at the image point under the pointer; the image moves under a
   still pointer too, so zooming and scrolling place it again */
const POINTER = new WeakMap<object, [number, number]>();   // image block -> the pointer's [x, y] while it is over the block
function placeGhost(block, f) {
  const at = POINTER.get(block);
  const under = at && viewIn(f) === "2-up" && document.elementFromPoint(...at);
  const here = under && under.closest(".imgcanvas");
  const r = here && here.getBoundingClientRect();
  for (const canvas of block.querySelectorAll(".imgcanvas")) {
    const ring = canvas.querySelector(".imgghost");
    ring.classList.toggle("on", !!here && block.contains(here) && canvas !== here);
    if (here) ring.style.transform = `translate(${at[0] - r.left}px, ${at[1] - r.top}px)`;
  }
}

function wireZoom(block, scroller, f) {
  const look = lookAt(f);
  const windowAt = target => windowsOf(block, f).find(w => w.contains(target));
  const local = (w, e): [number, number] => { const r = w.getBoundingClientRect(); return [e.clientX - r.left - w.clientLeft, e.clientY - r.top - w.clientTop]; };
  let dragged = false;
  // scroll events do not bubble; caught on the way down, every window's reach this one listener
  scroller.addEventListener("scroll", e => {
    const w = e.target, was = PANNED.get(w);
    if (was && Math.abs(w.scrollLeft - was[0]) < 1 && Math.abs(w.scrollTop - was[1]) < 1) return;
    panTo(block, f, w.scrollLeft, w.scrollTop);
    placeGhost(block, f);
  }, true);
  scroller.addEventListener("click", e => {
    if (dragged) { dragged = false; return; }
    const w = e.target.tagName === "IMG" && windowAt(e.target);
    if (w && look.drawn) zoomAt(block, f, Images.zoomClick(look.drawn, look.last), w, ...local(w, e));
  });
  // Ctrl+wheel is also what a touchpad pinch arrives as; over an image it zooms the image, not the page
  scroller.addEventListener("wheel", e => {
    const w = e.ctrlKey && look.drawn && windowAt(e.target);
    if (!w) return;
    e.preventDefault();
    zoomAt(block, f, Images.zoomWheel(look.drawn, e.deltaY, e.deltaMode === 1), w, ...local(w, e));
  }, { passive: false });
  scroller.addEventListener("pointerdown", e => {
    const w = e.button === 0 && look.zoom && windowAt(e.target);
    if (!w) return;
    const from = [e.clientX, e.clientY, w.scrollLeft, w.scrollTop];
    dragged = false;
    const move = ev => {
      const dx = ev.clientX - from[0], dy = ev.clientY - from[1];
      if (!dragged && !Motion.isDrag([0, 0], [dx, dy])) return;
      dragged = true;
      block.classList.add("panning");
      panTo(block, f, from[2] - dx, from[3] - dy);
    };
    const up = () => {
      removeEventListener("pointermove", move);
      removeEventListener("pointerup", up);
      block.classList.remove("panning");
    };
    addEventListener("pointermove", move);
    addEventListener("pointerup", up);
  });
  scroller.addEventListener("pointermove", e => { POINTER.set(block, [e.clientX, e.clientY]); placeGhost(block, f); });
  scroller.addEventListener("pointerleave", () => { POINTER.delete(block); placeGhost(block, f); });
}

function setImageView(view: Images.ImageView) {
  S.imageView = view;
  for (const block of document.querySelectorAll(".imgblock")) layoutImages(block, fileOf((block as HTMLElement).dataset.key));
}
function moveSlider(f, by) {
  const block = imageOf(f), look = lookAt(f);
  if (!block) return;
  const to = Images.slid(f, S.imageView, look.slider, by);
  if (typeof to === "string") { toast(to); return; }
  block.querySelector(".imgslider input").value = look.slider = to;
  layoutImages(block, f);
}

/* lazy file card */
const io = new IntersectionObserver((entries) => {
  for (const en of entries) if (en.isIntersecting) { io.unobserve(en.target); en.target.dispatchEvent(new Event("render")); }
}, { rootMargin: "600px" });

const CARDS = new Map<string, HTMLElement>();  // file key -> card element
function fileCard(f) {
  const r = reviewed(), viewed = MARKS.viewed.has(f.key), card = document.createElement("div"), body = document.createElement("div");
  card.className = "fcard" + (viewed ? " viewed collapsed" : "");
  card.dataset.key = f.key;
  CARDS.set(f.key, card);
  const head = mount(Cards.cardHead(f, { comments: Anns.openOn(r, f.key), notes: Anns.unseenNotes(r, f.key), viewed, churnMax: VIEW.churnMax }));
  const box = head.querySelector("input");
  box?.addEventListener("change", () => setViewed(f.key, box.checked));
  head.addEventListener("click", (e) => {
    if (e.target.tagName === "INPUT") return;
    const opening = isClosed(card);
    toggleCard(card);
    if (opening) focusFile(f.key);   // opening a file is arriving at it; collapsing one leaves the focus wherever it was
  });
  body.className = "fbody";
  card.append(head, body);
  card.addEventListener("render", () => {
    if (body.dataset.done) return;
    body.dataset.done = "1";
    body.style.minHeight = "0";
    if (f.image) body.append(imageBlock(f));
    if (f.hunks.length) body.append(diffTable(f));
    else if (!f.image) body.append(mount({ tag: "div", props: { className: "binmsg" }, children: [Cards.noLines(f)] }));
    placeAnnotations(f.key);
    spySoon();   // a body that just appeared may be the one under the header
  });
  body.style.minHeight = Cards.roomFor(f) + "px";
  io.observe(card);
  return card;
}
function diffTable(f) {
  const wrap = document.createElement("div"), table = document.createElement("table");
  wrap.className = "diffbody";
  table.className = "diff";
  wrap.append(table);
  table.append(...Cards.hunkBodies(f, S.split, codeIn(f.lang)).map((el) => mount(el, (o, e) => { e.stopPropagation(); expandHunk(f, o.hi, o.dir, o.lines, o.holds); })));
  table.addEventListener("click", (e) => {
    const td = e.target.closest("td.no");
    if (td?.dataset.no) gutterClick(f, td, e.shiftKey);
  });
  table.addEventListener("pointerdown", (e) => dragLines(f, e));
  return wrap;
}

function ensureRendered(fileKey) {
  const card = CARDS.get(fileKey);
  if (card) { io.unobserve(card); card.dispatchEvent(new Event("render")); }
  return card;
}

function setViewed(key, on) {
  changeReading(r => on ? r.viewed.add(key) : r.viewed.delete(key));
  showViewed();
}
/* the viewed marks, on every card and tree row that shows otherwise: this tab's own
   tick, or another tab's picked up from the reading state */
function showViewed() {
  keepingPlace(() => {
    for (const el of document.querySelectorAll(".main .fcard, .tree-file")) {
      const on = MARKS.viewed.has(el.dataset.key);
      if (el.classList.contains("viewed") === on) continue;
      el.classList.toggle("viewed", on);
      if (el.classList.contains("fcard")) on ? el.classList.add("collapsed") : openCard(el);  // one-time collapse; the file stays openable
      const box = el.querySelector(".fhead input[type=checkbox]");
      if (box) box.checked = on;
    }
  });
  drawBar();
}

/* ================= comments ================= */

function gutterClick(file, td, shift) {
  const side = td.dataset.side, no = +td.dataset.no;
  const tbody = td.closest("tbody.hunk");
  const hi = +tbody.dataset.hi;
  const openBox = document.querySelector(".cbox[data-editing]");
  if (shift && openBox && openBox.dataset.fileKey === file.key && +openBox.dataset.hi === hi && openBox.dataset.side === side) {
    const start = Math.min(+openBox.dataset.start, no), end = Math.max(+openBox.dataset.start, no);
    openBox.dataset.start = start; openBox.dataset.end = end;
    openBox.querySelector(".cref").textContent = Anns.editorRef(file, { side, start, end },
      openBox.dataset.re ? +openBox.dataset.re : null, openBox.dataset.existingId ? +openBox.dataset.existingId : null);
    highlightSel(tbody, side, start, end);
    openBox.querySelector("textarea").focus({ preventScroll: true });
    return;
  }
  commentOn({ fileKey: file.key, hi, side, start: no, end: no });
}
function commentOn(ref: Anns.Ref) {
  exitLineMode();
  openCommentEditor(ref, null);
}
/* one editor at a time: one with something in it keeps its place, and an empty one goes */
function editorFree(): boolean {
  const openBox = document.querySelector(".cbox[data-editing]");
  if (openBox?.querySelector("textarea").value.trim()) {
    const { fileKey, hi, side, start, end } = openBox.dataset, tbody = hunkTbody(fileKey, +hi);
    if (tbody) highlightSel(tbody, side, +start, +end);
    openBox.querySelector("textarea").focus();
    return false;
  }
  openBox?.querySelector(".cancel").click();
  return true;
}
/* a press on a line number, dragged over others of its side in the hunk, picks the lines between; one let go where it began is a click */
function dragLines(file, e) {
  const from = e.target.closest("td.no[data-no]");
  if (!from || e.button || e.shiftKey || e.pointerType === "touch") return;
  const tbody = from.closest("tbody.hunk"), side = from.dataset.side;
  let start = +from.dataset.no, end = start;
  const over = ev => {
    const td = ev.target.closest?.("tr")?.querySelector(`td.no[data-side="${side}"][data-no]`);
    if (!td || !tbody.contains(td)) return;
    [start, end] = [+from.dataset.no, +td.dataset.no].sort((a, b) => a - b);
    document.body.classList.add("dragging");
    highlightSel(tbody, side, start, end);
  };
  const done = ev => {
    removeEventListener("pointerover", over);
    removeEventListener("pointerup", done);
    removeEventListener("pointercancel", done);
    document.body.classList.remove("dragging");
    highlightSel(tbody, "hunk");
    if (ev.type === "pointerup" && start !== end) commentOn({ fileKey: file.key, hi: +tbody.dataset.hi, side, start, end });
  };
  addEventListener("pointerover", over);
  addEventListener("pointerup", done);
  addEventListener("pointercancel", done);
}

/* the row of a hunk's line, or of its header for none */
function rowOf(fileKey, hi, side, no) {
  const tbody = hunkTbody(fileKey, hi);
  return [tbody, no == null ? tbody.querySelector("tr.hunkhdr") : tbody.querySelector(`td.no[data-side="${side}"][data-no="${no}"]`).closest("tr")];
}

const codeOf = td => { while (td && !td.classList.contains("code")) td = td.nextElementSibling; return td; };
function highlightSel(tbody, side, start?, end?) {
  tbody.querySelectorAll("td.csel").forEach(td => td.classList.remove("csel"));
  if (side === "hunk") return;
  for (const td of tbody.querySelectorAll(`td.no[data-side="${side}"]`))
    if (+td.dataset.no >= start && +td.dataset.no <= end) [td, codeOf(td)].forEach(cell => cell.classList.add("csel"));
}

function openCommentEditor(ref: Anns.Ref, existing: Comment | null, draft?: string) {
  if (!canEdit() || !editorFree()) return;
  const file = fileOf(ref.fileKey), whole = ref.side === "diff";
  const atFile = ref.side === "file" || whole;   // on no line: the editor sits at the top of the card, or of the page
  if (!atFile && !hunkTbody(ref.fileKey, ref.hi)) return;
  const [tbody, row] = atFile ? [null, null] : rowOf(ref.fileKey, ref.hi, ref.side, Anns.lineOf(file.hunks[ref.hi], ref.side, ref.end));
  if (existing) document.querySelectorAll(`[data-ann="c${existing.id}"]`).forEach((el) => (el.closest("tr.crow") || el).remove());
  if (tbody) highlightSel(tbody, ref.side, ref.start, ref.end);
  const re = existing ? existing.re : ref.re;
  // the top of the page is far from what the reader was reading, so writing there ends back where it began
  const reading = whole && draft == null && scrollY > innerHeight / 2 ? document.documentElement.scrollHeight - scrollY : null;
  const close = () => { holder.remove(); if (tbody) highlightSel(tbody, "hunk"); };
  const goBack = () => { if (reading != null) scrollTo(0, document.documentElement.scrollHeight - reading); };
  const acts = {
    save() {
      const text = ta.value.trim();
      if (!text) { acts.cancel(); return; }
      const start = +box.dataset.start, end = +box.dataset.end, on = { ...ref, start, end }, said = { text, start, end, excerpt: Anns.excerptFor(file, on) };
      if (existing) Object.assign(existing, said);
      else {
        const c = { id: FILE.review.nextId++, fileKey: ref.fileKey, hi: ref.hi, side: ref.side, ...said, ...(re != null && { re }) };
        FILE.review.comments.push(c);
        S.ann = { kind: "comment", id: c.id };
      }
      persist();
      close();
      refreshAnnotations(ref.fileKey);
      goBack();
    },
    cancel() {
      close();
      if (existing) refreshAnnotations(ref.fileKey);
      goBack();
    },
    delete() {
      close();
      deleteComment(existing);
    },
  };
  const box = mount(Boxes.editor(ref, existing, file), (act) => acts[act]()), ta = box.querySelector("textarea");
  ta.value = draft ?? existing?.text ?? "";
  const holder = atFile ? box : inRow("crow", tbody, box);
  // a reply is written under the note it answers, where it will sit once saved
  const parent = re != null && document.querySelector(`[data-ann="a${re}"]`);
  if (atFile) {
    const body = whole ? document.querySelector(".whole") : CARDS.get(ref.fileKey).children[1];
    const after = parent || [...body.querySelectorAll(":scope > :is(.cbox, .abox)")].pop();
    after ? after.insertAdjacentElement("afterend", holder) : body.prepend(holder);
  } else ((parent && parent.closest("tr.arow")) || row).insertAdjacentElement("afterend", holder);
  ta.focus({ preventScroll: draft != null });   // a draft put back after a redraw stays where it was; a fresh editor is already in view
}
function inRow(cls, tbody, box) {
  const tr = document.createElement("tr"), td = document.createElement("td");
  tr.className = cls;
  td.colSpan = +tbody.dataset.cols;
  td.append(box);
  tr.append(td);
  return tr;
}
/* a note's or a comment's box, wired */
const boxOf = (a: Anns.Ann, top = false, orphan = false) =>
  mount(Boxes.boxOf(a, fileOf(a.fileKey), { top, orphan }, { r: reviewed(), saves: SERVED, ids: HIST_IDS }), onBox);
function onBox(does: Boxes.BoxDo, e: MouseEvent) {
  // clicking an annotation is the mouse's way of arriving at it, and the only way back into a folded one for anyone who does not know its id
  if ("arrive" in does) { if (!(e.target as Element).closest("button, textarea, a")) gotoAnn(does.arrive, { scroll: false }); }
  else if ("reply" in does) replyToNote(does.reply);
  else if ("see" in does) toggleSeen(does.see);
  else if ("resolve" in does) toggleResolved(does.resolve);
  else if ("edit" in does) openCommentEditor(does.edit, does.edit);
  else if ("ask" in does) askDelete(does.ask);
  else if ("remove" in does) deleteComment(does.remove);
  else if ("keep" in does) unask();
  else setLens(does.select, () => { const c = does.comment; if (c) gotoAnn(Anns.threads(reviewed(), c.fileKey).find((t) => t.kind === "comment" && t.obj.id === c.id)); });
}
function placeWhole() {
  document.querySelector(".whole").replaceChildren(...Anns.threads(reviewed(), WHOLE).map((a) => boxOf(a)));
}
function placeAnnotations(fileKey) {
  const card = CARDS.get(fileKey), body = card?.children[1];
  if (!body?.dataset.done) return;
  card.querySelectorAll("tr.crow, tr.arow, .cbox.file, .abox.file").forEach((el) => el.remove());
  const { top, rows } = Anns.arranged(fileOf(fileKey), Anns.threads(reviewed(), fileKey));
  const under = new Map();   // row -> the last box under it, since two sides of one row can both have some
  for (const { ann, no } of rows) {
    const [tbody, row] = rowOf(fileKey, ann.hi, ann.side, no), tr = inRow(ann.kind === "note" ? "arow" : "crow", tbody, boxOf(ann));
    if (ann.kind === "comment") tr.dataset.cid = String(ann.obj.id);
    (under.get(row) ?? row).after(tr);
    under.set(row, tr);
  }
  body.prepend(...top.map(({ ann, orphan }) => boxOf(ann, true, orphan)));
}
/* a reply to a note is a comment tagged re A<n>, written at the thread's anchor */
function replyToNote(n: Anns.PlacedNote) {
  openCard(CARDS.get(n.fileKey));
  ensureRendered(n.fileKey);
  openCommentEditor(Anns.replyTo(reviewed(), n), null);
}
function toggleSeen(n: Anns.PlacedNote) {
  if (!canEdit()) return;
  FILE.review.seen = Anns.seenToggled(reviewed(), n);
  persist();
  // focus stays: the note holds open, dimmed and marked seen, until n moves on
  refreshAnnotations(n.fileKey);
}
const inHand = (c: Comment) => S.ann?.kind === "comment" && S.ann.id === c.id;
function toggleResolved(c: Comment) {
  if (!canEdit()) return;
  FILE.review.verdict = Anns.verdictToggled(reviewed(), c.id);
  persist();
  refreshAnnotations(Anns.shownOn(reviewed(), c));
  // focus keeps a resolved comment open, so resolving the one you stand on would look
  // like nothing happened: leave it behind, for the next one still open or for nothing
  if (Anns.isResolved(reviewed(), c.id) && inHand(c)) {
    moveAnn(1, "comment");
    if (inHand(c)) clearAnn();
  }
}
/* the comment's buttons give way to the question, until it is answered or the comment is no longer in hand (drawAnn) */
function askDelete(a) {
  if (!canEdit()) return;
  gotoAnn(a, { scroll: false });
  document.activeElement?.blur();   // a button still focused from a click would take the Enter
  const buttons = annIn(".cbtns")();
  buttons.append(mount(Boxes.question(a.obj), onBox));
  buttons.scrollIntoView({ block: "nearest" });
}
function unask() { document.querySelectorAll(".ask").forEach((el) => el.remove()); }
function deleteComment(c: Comment) {
  if (!canEdit()) return;
  S.undo = c;
  FILE.review.comments = FILE.review.comments.filter((cc) => cc !== c);
  if (inHand(c)) S.ann = null;
  persist();
  refreshAnnotations(Anns.shownOn(reviewed(), c));
  toast(`deleted C${c.id} — u brings it back`);
}
function undoDelete() {
  const c = S.undo;
  if (!c) return;
  S.undo = null;
  FILE.review.comments.push(c);
  persist();
  const key = Anns.shownOn(reviewed(), c);
  refreshAnnotations(key);
  gotoAnn(Anns.threads(reviewed(), key).find((a) => a.kind === "comment" && a.obj === c));
}
function refreshAnnotations(fileKey) {
  const card = CARDS.get(fileKey), r = reviewed();
  if (fileKey === WHOLE) placeWhole();
  if (card) {
    placeAnnotations(fileKey);
    const drawn = Cards.counts(Anns.openOn(r, fileKey), Anns.unseenNotes(r, fileKey));
    card.querySelectorAll(".fhead :is(.ccount, .acount)").forEach((el, i) => el.replaceWith(mount(drawn[i])));
  }
  drawBar();
  drawAnn();
}
function commentsMarkdown() { return Anns.commentsMarkdown(reviewed(), DATA.title, RANGE); }
const notesShown = () => !document.body.classList.contains("hide-notes");
function diffText(annotated) { return patchOf(VIEW, reviewed(), DATA.title, annotated, notesShown()); }

/* ================= annotations: navigating the agent's notes and your comments ================= */
const findNote = (id: number) => [...NOTES.values()].flat().find((n) => n.id === id);
const isHidden = (key: string) => !!CARDS.get(key)?.classList.contains("hidden");
const onPage = (withHidden = false) => [WHOLE, ...VIEW.all.map((x) => x.f.key)].filter((key) => withHidden || !isHidden(key));
const listed = (opts?, withHidden = false) => Anns.listed(reviewed(), onPage(withHidden), opts);
const everyAnn = () => listed({ withFolded: true }, true);
function moveAnn(dir, kind) {
  const next = Anns.nextAnn(everyAnn(), listed({ kind }), S.ann, dir, kind);
  if (next) gotoAnn(next);
}
function gotoAnn(a: Anns.Ann, opts?) {
  exitLineMode();
  const card = ensureRendered(a.fileKey);
  if (isHidden(a.fileKey)) {
    // named by id, but the filter is hiding it: the filter is the stale intent, so drop it
    ($("filter") as HTMLInputElement).value = "";
    applyFilter();
    toast("filter cleared to reach " + Anns.keyOf(a));
  }
  if (a.kind === "note" && !notesShown()) toggleNotes();
  openCard(card);   // you asked to come here; 'viewed' is your judgement, left alone
  closeSideOver();
  S.ann = { kind: a.kind, id: a.obj.id };
  // a line-less annotation takes the focus only where the card itself is the stop
  const idx = VIEW.hunks.findIndex((e) => e.x.f.key === a.fileKey && (a.hi < 0 ? !e.hk : e.hi === a.hi));
  if (idx >= 0) focusHunk(idx, { scroll: false });
  drawAnn({ scroll: opts?.scroll !== false });
}
function drawAnn(opts?) {
  document.querySelectorAll(".focus-ann").forEach((el) => el.classList.remove("focus-ann"));
  unask();
  const el = annIn("")();
  if (!el) return;
  el.classList.add("focus-ann");
  if (opts?.scroll) el.scrollIntoView({ block: "center" });
}
function clearAnn() { S.ann = null; drawAnn(); }

/* ---- jump straight to an id: the page's own find, since the browser's cannot see file cards that are collapsed or
   not rendered yet ---- */
function wireJump() {
  const box = $("jump") as HTMLDialogElement, input = box.querySelector("input");
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
  box.querySelector("form").addEventListener("submit", (e) => {
    e.preventDefault();
    const go = (elsewhere: boolean) => {
      const to = Anns.jump(input.value, reviewed(), everyAnn(), HIST_IDS);
      if ("ann" in to) { box.close(); gotoAnn(to.ann); }
      else if ("select" in to && elsewhere) setLens(to.select, () => go(false));   // it may be in another view
      else toast(to.none);
    };
    go(true);
  });
}
function openJump() {
  exitLineMode();   // jumping away from the hunk line mode was anchored to
  const box = $("jump") as HTMLDialogElement;
  box.querySelector("input").value = "";
  box.showModal();
}

/* ================= folding: a folded directory is closed in the tree, and every card under it collapsed ================= */
const foldOver = (x) => Files.foldHolding(S.folded.values(), x);
function setFold(fold: Files.Fold, on: boolean) {
  const key = Files.foldKey(fold);
  on ? S.folded.set(key, fold) : S.folded.delete(key);
  document.querySelector(`.tree-dir[data-fold="${CSS.escape(key)}"]`)?.classList.toggle("closed", on);
  for (const x of VIEW.all) {
    // unfolded, a card shows as the page loads it: collapsed when viewed, or while another folded directory still holds it
    if (Files.holds(fold, x)) CARDS.get(x.f.key)?.classList.toggle("collapsed", on || MARKS.viewed.has(x.f.key) || !!foldOver(x));
  }
  if (S.focus >= 0) focusHunk(S.focus, { scroll: false });
  // the file the tree marks may have gone into a closed directory, or come out of one
  spyCard?.querySelector(".fhead .pos").replaceChildren();
  spyCard = null;
  spy();
}
function openCard(card) {
  if (!card) return;
  const x = placeOf(card.dataset.key);
  [...S.folded.values()].filter((fold) => Files.holds(fold, x)).forEach((fold) => setFold(fold, false));   // directories folded within others too
  card.classList.remove("collapsed");
}
function toggleCard(card) {
  exitLineMode();
  isClosed(card) ? openCard(card) : card.classList.add("collapsed");
}
/* What o and O move through, for one file: its directory, null for a file of the root; the file; and all of its lines, null
   where the page holds no more of it (keys.js). */
const WHOLE_ASKED = new Map<object, boolean>();   // by file, while the texts unpack: whether all its lines are to show
function levelsOf(x: Files.Placed) {
  const { f } = x, card = CARDS.get(f.key), own = Files.foldOf(x), focus = () => focusHunk(S.focus);
  return [
    own.dir ? { get open() { return !foldOver(x); }, set open(on) {
      exitLineMode();
      const fold = foldOver(x) ?? own;
      setFold(fold, !on);
      // one level at a time: the files of a directory just opened stay closed
      if (on) for (const y of VIEW.all) if (Files.holds(fold, y)) CARDS.get(y.f.key)?.classList.add("collapsed");
      focus();
    } } : null,
    { get open() { return !isClosed(card); }, set open(on) { toggleCard(card); focus(); } },
    Hunks.opensWhole(f) ? { get open() { return WHOLE_ASKED.get(f) ?? !!f.before; }, set open(on) {
      WHOLE_ASKED.set(f, on);
      withTexts(() => { WHOLE_ASKED.delete(f); if (on !== !!f.before) toggleWholeFile(f); focus(); });
    } } : null,
  ];
}
const DETAIL = {
  of: "the directory, the file, all its lines; of every file, short of its lines, where none is in hand",
  group: "open",
  hand: () => S.focus >= 0 ? levelsOf(VIEW.hunks[S.focus].x) : null,
  all: () => VIEW.all.filter((x) => !isHidden(x.f.key)).map((x) => levelsOf(x).slice(0, 2)),
};

/* ================= keyboard ================= */

function isClosed(card) {
  return !card || card.classList.contains("collapsed");
}

const stops = () => Motion.stopsOf(VIEW.hunks, { hidden: isHidden, closed: (key) => isClosed(CARDS.get(key)), folded: [...S.folded.values()] });
function moveFocus(dir, by: Motion.By) {
  if (by === "hunk" && S.focus >= 0 && pageWithinHunk(dir)) return;   // still reading here; nothing moves
  closeSideOver();   // moving on to read: a tree over the diff would cover what you move to
  clearAnn();   // annotation focus follows the annotation; moving by hunk leaves it behind
  const to = Motion.step(VIEW.hunks, stops(), S.focus, dir, by);
  if (to != null) focusHunk(to);
}
function focusHunk(idx, opts?) {
  if (!VIEW.hunks.length || idx < 0) return;
  idx = Math.min(idx, VIEW.hunks.length - 1);
  const { x, hi } = VIEW.hunks[idx];
  if (LINE && (LINE.fileKey !== x.f.key || LINE.hi !== hi)) exitLineMode();
  clearFocus();
  S.focus = idx;
  const card = CARDS.get(x.f.key), scroll = opts?.scroll !== false;
  if (isClosed(card)) {
    if (card) { card.querySelector(".fhead").classList.add("focus-file"); if (scroll) card.scrollIntoView({ block: "center" }); }
    spy();
    return;
  }
  ensureRendered(x.f.key);
  const target = focusTarget(x.f.key, hi);
  if (target) {
    target.classList.add("focus");
    const by = scroll && Motion.arriveBy(seenAt(target));
    if (by === "center") target.scrollIntoView({ block: "center" });
    else if (scroll) scrollBy(0, by as number);
  }
  spy();
}

/* what focus outlines: a hunk's rows, or the whole body of a card without hunks */
function focusTarget(fileKey, hi) {
  return hi < 0 ? CARDS.get(fileKey)?.children[1] : hunkTbody(fileKey, hi);
}

/* ---- the mouse as a second cursor ----
   A click that arrives somewhere puts the keyboard focus there, as j and k do, and never scrolls:
   the click landed on what is already on screen. A control acts on itself instead: a button, the
   viewed box, a comment or note box, which has its own focus rule, and the file header, which takes
   the focus when it opens a file but not when it collapses one. */
function focusOnArrival(idx) {
  if (idx < 0) return;
  clearAnn();   // the annotation focus follows the annotation; arriving elsewhere leaves it behind
  focusHunk(idx, { scroll: false });
}
function focusFile(key) { focusOnArrival(VIEW.hunks.findIndex(e => e.x.f.key === key)); }

/* dragging a selection across lines is reading, not arriving. How far the pointer travelled between
   press and release is what separates the two: the selection itself cannot, since it survives a click
   in the line-number gutter, which is user-select: none and so never collapses one. */
let pressAt = null;

function clickFocus(e) {
  if (pressAt && Motion.isDrag(pressAt, [e.clientX, e.clientY])) return;
  if (e.target.closest("button, input, textarea, a, .cbox, .abox, .fhead")) return;
  const tbody = e.target.closest("tbody.hunk");
  if (tbody) {
    focusOnArrival(VIEW.hunks.findIndex(stop => stop.x.f.key === tbody.dataset.key && stop.hi === +tbody.dataset.hi));
    return;
  }
  const card = e.target.closest(".fcard");   // a card without hunks (an image, any other binary) is a stop of its own
  if (card && !card.querySelector("tbody.hunk")) focusFile(card.dataset.key);
}

/* ---- where am I: the file and hunk the tree and the file header mark ----
   The one keyboard focus outlines, while any of it is on screen: a small hunk sits mid-screen
   with the tail of the file before it still under the sticky header. Otherwise the file under
   that header, however the page got there, mouse wheel included. */
let spyCard = null;
function spy() {
  const top = document.querySelector(".top"), head = document.querySelector(".fhead");
  if (!head) return;
  // below the sticky headers: the card under them, or the next one down when nothing is docked
  // yet (top of the page, or a diff that fits the screen)
  const y = top.offsetHeight + head.offsetHeight + 2;
  const below = el => el.getBoundingClientRect().bottom > y;
  const focused = document.querySelector(".main tbody.hunk.focus, .main .fbody.focus, .main .fhead.focus-file");
  const onScreen = focused && below(focused) && focused.getBoundingClientRect().top < innerHeight;
  const card = onScreen ? focused.closest(".fcard") : [...document.querySelectorAll(".main .fcard:not(.hidden)")].find(below);
  if (!card) return;
  const tbody = onScreen ? focused.closest("tbody.hunk") : [...card.querySelectorAll("tbody.hunk")].find(below);

  const key = card.dataset.key, f = fileOf(key), pos = card.querySelector(".fhead .pos");
  pos.replaceChildren();
  if (tbody) {
    const hi = +tbody.dataset.hi, [where, label] = [document.createElement("b"), document.createElement("span")];
    where.textContent = `hunk ${hi + 1}/${f.hunks.length}`;
    label.textContent = " · " + f.hunks[hi].label;
    pos.append(where, label);
  }

  if (card === spyCard) return;
  if (spyCard) spyCard.querySelector(".fhead .pos").replaceChildren();
  spyCard = card;
  document.querySelectorAll(".side .current").forEach(el => el.classList.remove("current"));
  let row = document.querySelector(`.tree-file[data-key="${CSS.escape(key)}"]`);
  if (!row) return;
  // a file inside a closed directory has no row on screen: the outermost closed directory stands in for it
  for (let kids = row.closest(".tree-kids"); kids; kids = kids.parentElement.closest(".tree-kids"))
    if (kids.previousElementSibling.classList.contains("closed")) row = kids.previousElementSibling;
  row.classList.add("current");
  const side = document.querySelector(".side"), sr = side.getBoundingClientRect(), rr = row.getBoundingClientRect();
  if (rr.top < sr.top + 40) side.scrollTop -= sr.top + 40 - rr.top;
  else if (rr.bottom > sr.bottom - 40) side.scrollTop += rr.bottom - (sr.bottom - 40);
}
let spyQueued = false;
function spySoon() {
  if (spyQueued) return;
  spyQueued = true;
  requestAnimationFrame(() => { spyQueued = false; spy(); });
}
addEventListener("scroll", spySoon, { passive: true });
addEventListener("resize", spySoon);
function focusedFile() { return S.focus >= 0 ? VIEW.hunks[S.focus].x.f : null; }

function stickyHeight(el) {
  const head = el.closest(".fcard").querySelector(".fhead");
  return document.querySelector(".top").offsetHeight + (head ? head.offsetHeight : 0);
}
function seenAt(el): Motion.Seen {
  const { top, bottom } = el.getBoundingClientRect();
  return { top, bottom, under: stickyHeight(el), height: innerHeight };
}
function pageWithinHunk(dir) {
  const { x, hi } = VIEW.hunks[S.focus], target = isClosed(CARDS.get(x.f.key)) ? null : focusTarget(x.f.key, hi);
  const by = target && Motion.pageOn(seenAt(target), dir);
  if (by != null) scrollBy(0, by);
  return by != null;
}

/* ---- the line cursor: v puts it on a line of the focused hunk, V starts a range there, j and k move the end ---- */
let LINE: Motion.Cursor & { fileKey: string; hi: number; trs: HTMLElement[] } | null = null;
function enterLineMode() {
  if (!takenFile()) return;
  clearAnn();   // line mode and annotation focus are exclusive
  const { x, hi } = VIEW.hunks[S.focus];
  if (isClosed(CARDS.get(x.f.key))) return;
  ensureRendered(x.f.key);
  const tbody = hunkTbody(x.f.key, hi);
  if (!tbody) return;
  const numbered = [...tbody.querySelectorAll("tr")].flatMap((tr) => {
    const td = tr.querySelector('td.no[data-side="new"][data-no]') || tr.querySelector('td.no[data-side="old"][data-no]');
    return td ? [{ tr: tr as HTMLElement, side: td.dataset.side, no: +td.dataset.no }] : [];
  });
  if (!numbered.length) return;
  const cur = Motion.firstLine(numbered.map(({ tr }) => {
    const at = seenAt(tr);
    return { edited: /(^| )(add|del|split)( |$)/.test(tr.className), seen: at.top >= at.under && at.bottom <= at.height };
  }));
  LINE = { fileKey: x.f.key, hi, rows: numbered, trs: numbered.map((r) => r.tr), cur, anchor: null };
  drawLineMode();
}
const pickedLines = (): Anns.Ref => ({ fileKey: LINE.fileKey, hi: LINE.hi, ...Motion.picked(LINE) });
function drawLineMode() {
  document.querySelectorAll("td.lcur").forEach((td) => td.classList.remove("lcur"));
  if (!LINE) return;
  const tr = LINE.trs[LINE.cur];
  if (!tr.isConnected) { exitLineMode(); return; }
  const { side, start, end } = pickedLines();
  highlightSel(tr.closest("tbody"), side, start, end);
  tr.querySelectorAll("td").forEach((td) => td.classList.add("lcur"));
  tr.scrollIntoView({ block: "nearest" });
}
function exitLineMode() {
  if (!LINE) return;
  document.querySelectorAll("td.csel, td.lcur").forEach((td) => td.classList.remove("csel", "lcur"));
  LINE = null;
  setTimeout(reloadWhenFree);   // a comment on the lines may open next
}
function moveLine(dir) {
  LINE.cur = Motion.moved(LINE, dir);
  drawLineMode();
}
function startRange() {
  if (!LINE) enterLineMode();
  if (!LINE) return;
  LINE.anchor = LINE.cur;
  drawLineMode();
}
function commentHere() {
  const { x, hi = -1 } = VIEW.hunks[S.focus] ?? {}, key = x?.f.key ?? spyCard?.dataset.key, note = S.ann?.kind === "note" ? findNote(S.ann.id) : null;
  const ref = Anns.about(reviewed(), { picked: LINE && pickedLines(), note, fileKey: key, hi, closed: isClosed(CARDS.get(key)) });
  if (!ref) return;
  openCard(CARDS.get(ref.fileKey));
  ensureRendered(ref.fileKey);
  ref.re != null ? openCommentEditor(ref, null) : commentOn(ref);
}

/* the file a key acts on: the one in focus, or with none the one being read, which takes it */
function takenFile() {
  if (S.focus < 0) focusFile(spyCard?.dataset.key);
  return focusedFile();
}
function onFile(act) { const f = takenFile(); if (f) { act(f); focusHunk(S.focus, { scroll: false }); } }
function openGap(dir, whole = false) {
  if (S.focus < 0) return;
  const { x, hi } = VIEW.hunks[S.focus];

  if (hi < 0 && x.f.image) moveSlider(x.f, dir * (whole ? 100 : Images.SLIDER_STEP));
  else expandHunk(x.f, hi, dir, whole ? Infinity : Hunks.STEP);
}

function zoomFocused(dir) {
  const f = focusedFile();
  if (f && f.image) zoomStep(f, dir);
}

/* ---- the keys ---- */
const fileInHand = () => S.focus >= 0 || !!spyCard;
const hunkInHand = () => S.focus >= 0;

const annIn = (part: string) => () => S.ann && document.querySelector(`[data-ann="${Anns.annKey(S.ann.kind, S.ann.id)}"] ${part}`.trim()) as HTMLElement | null;
const imagePart = (part) => () => { const f = focusedFile(); return f?.image ? CARDS.get(f.key)?.querySelector(part) : null; };
/* a pair's direction: 1 for the key named, -1 for its opposite */
const way = (key: string, go: (dir: number) => void) => (e) => go(e.key === key ? 1 : -1);
/* what Escape leaves, as [its control, or true, how it is left where that is no click] */
function leaving(): [unknown, (() => void)?] {
  const filter = $("filter"), typing = document.activeElement?.closest?.(".cbox[data-editing]"), asked = annIn(".ask .keep")(), history = $("commits");
  switch (Motion.innermost({ typing, filter: document.activeElement === filter, asked, lines: LINE, tree: sideOver(), history: history.classList.contains("open"), annotation: S.ann, focus: S.focus >= 0 })) {
    case "typing": return [typing.querySelector(".cancel")];
    case "filter": return [filter, () => filter.blur()];
    case "asked": return [asked];
    case "lines": return [true, exitLineMode];
    case "tree": return [true, () => toggleSide(false)];
    case "history": return [history.querySelector(".rox")];
    case "annotation": return [true, clearAnn];
    case "focus": return [true, clearFocus];
    default: return [null];
  }
}

const KEYS = [
  { group: "move", key: ["j", "k"], short: "hunk, line", does: "next or previous hunk, a page of it first where it is taller than the window; once v has picked a line, the next or previous line", at: true,
    run: way("j", d => LINE ? moveLine(d) : moveFocus(d, "hunk")) },
  { group: "move", key: ["J", "K"], short: "file", does: "next or previous file", at: true, run: way("J", d => moveFocus(d, "file")) },
  { group: "move", key: ["d", "D"], short: "directory", does: "next or previous directory", at: true, run: way("d", d => moveFocus(d, "dir")) },
  { group: "move", key: ["g", "G"], short: "top, bottom", does: "to the top or the bottom of the page", at: true, run: e => {
    exitLineMode();
    if (e.key === "g") { scrollTo(0, 0); clearFocus(); return; }
    scrollTo(0, document.body.scrollHeight);
    const last = stops().at(-1);
    if (last != null) focusHunk(last, { scroll: false });
  } },
  { group: "move", key: ["a", "A"], short: "note", does: "next or previous note of the agent's", at: () => listed({ kind: "note" }).length > 0, run: way("a", d => moveAnn(d, "note")) },
  { group: "move", key: ["m", "M"], short: "comment", does: "next or previous comment of yours", at: () => listed({ kind: "comment" }).length > 0, run: way("m", d => moveAnn(d, "comment")) },
  ...(COMMITS ? [
    { group: "move", key: [">", "<"], short: "commit", does: "the next or previous commit on its own", at: true, run: way(">", d => stepLens(d)) },
    { group: "move", key: "H", short: "full diff", does: "back from the commits to the full diff", at: () => document.querySelector(".lensbar .btn") },
  ] : []),
  { group: "comment", key: "c", short: "comment, reply", does: "comment on the picked lines, else answer the note in hand, else comment on the hunk, else on the file", at: () => (!LINE && annIn(".reply")()) || fileInHand(), run: commentHere },
  { group: "comment", key: "C", short: "whole diff", does: "comment on the whole diff", at: "#comment-all" },
  { group: "comment", key: "v", short: "pick a line", does: "pick one line of the hunk; again, let it go", at: fileInHand, run: () => LINE ? exitLineMode() : enterLineMode() },
  { group: "comment", key: "V", short: "pick a range", does: "pick a range of lines, from here", at: fileInHand, run: startRange },
  { group: "comment", key: "ctrl+Enter", short: "save", does: "save the comment", at: () => document.querySelector(".cbox[data-editing] .save") },
  { group: "comment", key: "e", short: "edit", does: "edit the comment in hand", at: annIn(".edit") },
  { group: "comment", key: "r", short: "resolve, seen", does: "resolve the comment in hand, or mark the note seen; again, take it back", at: annIn(":is(.resolve, .seen)") },
  { group: "comment", key: "Backspace", short: "delete", does: "delete the comment in hand; it asks first: enter deletes, esc keeps", at: annIn(".delete") },
  { group: "comment", key: "Enter", short: "delete", does: "delete the comment, once it has asked", at: annIn(".ask .yes") },
  { group: "comment", key: "u", short: "undelete", does: "bring back the comment deleted last", at: () => !!S.undo, run: undoDelete },
  { group: "find", key: "/", short: "files", does: "filter the files", at: "#filter", run: () => { if (document.querySelector(".filterbox.folded")) toggleMore(true); $("filter").focus(); } },
  { group: "find", key: "#", short: "note by id", does: "go to a note or a comment by its id", at: () => listed({ withFolded: true }).length > 0, run: openJump },
  { group: "open", key: "Enter", short: "file", does: "fold or open the file", at: fileInHand, run: () => onFile(f => toggleCard(CARDS.get(f.key))) },
  { group: "open", key: ["[", "]"], short: `${Hunks.STEP} lines`, does: `${Hunks.STEP} more lines above or below the hunk; on an image, its slider`, at: hunkInHand, run: way("]", d => openGap(d)) },
  { group: "open", key: ["{", "}"], short: "all lines", does: "all the lines above or below the hunk", at: hunkInHand, run: way("}", d => openGap(d, true)) },
  { group: "open", key: "Escape", short: "leave", does: "leave what is open, or let go of what is in hand", at: () => leaving()[0], run: () => { const [el, how] = leaving(); how ? how() : (el as HTMLElement).click(); } },
  { group: "viewed", key: "x", short: "on, off", does: "mark the file viewed, or not", at: fileInHand, run: () => onFile(f => setViewed(f.key, !MARKS.viewed.has(f.key))) },
  { group: "viewed", key: " ", short: "and next file", does: "mark it viewed and go on to the next", at: fileInHand, run: () => { const f = takenFile(); if (f) { setViewed(f.key, true); moveFocus(1, "file"); } } },
  ...(RANGE.all.some(x => x.f.image) ? [
    ...Images.VIEW_NAMES.map(view => ({ group: "image", key: `${Images.viewKey(view)}`, short: view, does: `every image as ${view}`, at: () => imagePart(`[data-view="${view}"]`)() ?? document.querySelector(`.pill[data-view="${view}"]`), run: () => setImageView(view) })),
    { group: "image", key: "l", short: "next view", does: "the next view of every image", at: () => !!document.querySelector(".imgmeta .pills"), run: () => setImageView(Images.nextView(S.imageView)) },
    { group: "image", key: ["+", "=", "-"], short: "zoom", does: "zoom the image in, or with - out", at: imagePart(".imgzoom"), run: e => zoomFocused(e.key === "-" ? -1 : 1) },
    { group: "image", key: "0", short: "fit", does: "fit the image", at: imagePart(".imgzoom"), run: () => zoomFocused(0) },
  ] : []),
  { group: "show", key: "b", short: "file tree", does: "show or hide the file tree", at: "#side-btn" },
  { group: "show", key: "s", short: "two columns", does: "two columns, or one", at: "#split-btn" },
  { group: "show", key: "w", short: "wrap lines", does: "wrap long lines, or not", at: "#wrap-btn" },
  { group: "show", key: "N", short: "notes", does: "show or hide the agent's notes", at: "#notes-btn" },
  ...(COMMITS ? [{ group: "show", key: "h", short: "commits", does: "show or hide the history", at: "#hist-btn" }] : []),
  ...schemeKeys.map(entry => ({ group: "show", ...entry })),
  { group: "copy", key: "y", short: "comments", does: "copy your comments", at: "#copy-btn" },
  { group: "copy", key: "p", short: "patch", does: "copy the patch", at: "#diff-btn" },
  { group: "copy", key: "Y", short: "patch, comments", does: "copy the patch with the comments and notes in it", at: "#diff-ann-btn" },
  ...(DATA.session ? [{ group: "copy", key: "R", short: "resume command", does: "copy the command that resumes the session", at: "#session-btn" }] : []),
];

/* ================= tree + filter ================= */
function onTree(does: Cards.TreeDo) {
  if ("fold" in does) { setFold(does.fold, !S.folded.has(Files.foldKey(does.fold))); return; }
  gotoFile(does.file);
  closeSideOver();
}
function gotoFile(key) {
  const card = ensureRendered(key);
  if (card) { openCard(card); card.scrollIntoView({ block: "start" }); }
  focusFile(key);
}
function applyFilter() {
  const words = ($("filter") as HTMLInputElement).value, shown = new Set(VIEW.all.filter((x) => Files.passes(x.f, S.filterMode, words)).map((x) => x.f.key));
  for (const el of document.querySelectorAll(".main .fcard, .tree-file")) el.classList.toggle("hidden", !shown.has(el.dataset.key));
  for (const kids of document.querySelectorAll(".side .tree-kids")) {
    const empty = ![...kids.querySelectorAll(".tree-file")].some((el) => shown.has(el.dataset.key));
    kids.classList.toggle("hidden", empty);
    kids.previousElementSibling.classList.toggle("hidden", empty);
  }
  if (S.focus >= 0 && isHidden(VIEW.hunks[S.focus].x.f.key)) clearFocus();
  if (S.ann && !document.querySelector(`:is(.fcard:not(.hidden), .whole) [data-ann="${Anns.annKey(S.ann.kind, S.ann.id)}"]`)) clearAnn();
  spySoon();
}

function clearFocus() {
  S.focus = -1;
  document.querySelectorAll("tbody.hunk.focus, .fbody.focus").forEach(el => el.classList.remove("focus"));
  document.querySelectorAll(".fhead.focus-file").forEach(el => el.classList.remove("focus-file"));
}

/* ================= history: the range's commits, and the lens on them ================= */
let histAnchor: string | null = null;   // where a Shift-click range starts
function stepLens(dir) {
  if (!HIST_IDS.length) return;
  const id = Lens.stepped(HIST_IDS, LENS, dir);
  if (!id) { toast(dir > 0 ? "no newer commit" : "no older commit"); return; }
  histAnchor = id;
  setLens(new Set([id]));
}
/* shows the lens on these commits, the full diff for none, and then runs `then`; not while a comment is being typed */
function setLens(sel: Set<string>, then = () => {}) {
  const typing = document.querySelector(".cbox[data-editing] textarea") as HTMLTextAreaElement | null;
  if (typing?.value.trim()) { toast("finish or cancel the comment you are writing first"); typing.focus(); return; }
  withTexts(() => {
    useLens(sel);
    history.replaceState(null, "", Lens.hashOf(sel) || location.pathname + location.search);
    rerenderApp();
    drawHistory();
    then();
  });
}
function useLens(sel) {
  LENS = sel;
  VIEW = sel.size ? Lens.lensView(DATA.sources, sel, TEXTS, DATA.context) : RANGE;
  if (sel.size) applyStoredExpand();   // a lens is built fresh each time; the full diff keeps what was opened on it
}
const lensFromHash = () => Lens.fromHash(location.hash, HIST_IDS);

/* ---- the panel ---- */
function renderHistory() {
  const panel = $("commits");
  panel.replaceChildren(...Sections.history(DATA.sources).map((el) => mount(el, onHistory)));
  for (const k of ["adds", "dels"] as const) panel.style.setProperty(`--${k}-w`, `${Sections.widest(DATA.sources, k)}ch`);
  panel.addEventListener("mousedown", (e) => { if (e.shiftKey && e.target.closest(".hc")) e.preventDefault(); });   // a Shift-click selects commits, not text
  drawHistory();
}
function onHistory(does: Sections.HistoryDo, e: MouseEvent) {
  const ctrl = e.ctrlKey || e.metaKey;
  if (does === "close") return toggleHistory(false);
  if (does === "unfold") { e.stopPropagation(); (e.currentTarget as Element).closest(".hc").classList.toggle("open"); return; }
  if ("select" in does) {
    const { selected, anchor } = Lens.clicked(HIST_IDS, LENS, histAnchor, does.select, { ctrl, shift: e.shiftKey });
    histAnchor = anchor;
    setLens(selected);
    return;
  }
  if (ctrl || e.shiftKey) return;   // a modified click selects, as on the commit
  e.stopPropagation();
  histAnchor = does.file;
  const go = () => {
    const key = Lens.fileIn(VIEW.sources as Lens.RunSource[], does);
    key ? gotoFile(key) : toast("together these commits do not change that file");
  };
  LENS.has(does.file) ? go() : setLens(new Set([does.file]), go);
}

function drawHistory() {
  document.querySelectorAll("#commits .hc").forEach(el => el.classList.toggle("sel", LENS.has(el.dataset.id)));
}

function toggleHistory(on = !$("commits").classList.contains("open")) {
  $("commits").classList.toggle("open", on);
  document.body.classList.toggle("history-open", on);
  sessionStorage.setItem("dv-history:" + DATA.key, on ? "1" : "");
  drawBar();
}

/* ================= layout ================= */
/* the bar, made once: what changes in it is its counts and which toggles are on (drawBar) */
const COPIED = { session: ["terminal", () => DATA.resume], comments: ["copy", commentsMarkdown], diff: ["patch", () => diffText(false)], annotated: ["patchComments", () => diffText(true)] } as const;
const PRESSED = {
  side: () => toggleSide(),
  split: () => { S.split = !S.split; rerenderBodies(); drawBar(); },
  wrap: () => { S.wrap = !S.wrap; document.body.classList.toggle("wrap", S.wrap); drawBar(); },
  notes: toggleNotes,
  hist: () => toggleHistory(),
  all: () => commentOn(Anns.onAll),
  more: () => toggleMore(),
  scheme: () => {},   // the house's own (schemes.js)
};
function toggleNotes() {
  if (document.body.classList.toggle("hide-notes") && S.ann?.kind === "note") clearAnn();
  drawBar();
}
function renderBar() {
  const modes = Object.entries(Files.FILTERS).map(([mode, { title }]) => ({ mode, title, on: mode === S.filterMode }));
  const top = mount(Sections.bar(DATA, COMMITS, modes), (does, e) => {
    if ("copy" in does) return copyFrom(does, e);
    if (!(does.press in COPIED)) return PRESSED[does.press]();
    const btn = e.currentTarget as HTMLElement, [name, text] = COPIED[does.press], show = (what) => btn.firstChild.replaceWith(mount(icon(what)));
    copyText(text(), () => {
      btn.classList.add("done");
      show("check");
      setTimeout(() => { btn.classList.remove("done"); show(name); }, 1200);
    });
  });
  const filter = top.querySelector("#filter") as HTMLInputElement, modesEl = top.querySelector(".modes");
  filter.addEventListener("input", applyFilter);
  // shown while filtering; pressing one keeps the focus in the filter, so they stay up to be clicked
  modesEl.addEventListener("mousedown", (e) => e.preventDefault());
  modesEl.addEventListener("click", (e) => {
    if (!e.target.dataset.mode) return;
    S.filterMode = e.target.dataset.mode;
    modesEl.querySelectorAll(".pill").forEach((p) => p.classList.toggle("on", p === e.target));
    applyFilter(); filter.focus();
  });
  $("app").before(top);
  // a control behind ⋯ still answers its key, and Tab reaching one opens ⋯
  top.addEventListener("focusin", (e) => { if (e.target.closest(".folded") && !top.classList.contains("more")) toggleMore(true); });
  TOP_SIZE.observe(top);
}
function drawBar() {
  const top = document.querySelector(".top"), is = (cls) => document.body.classList.contains(cls);
  if (!top) return;
  const { on, counts, viewed } = Sections.barNow({ side: !is("no-side"), split: S.split, wrap: S.wrap, notes: notesShown(), history: is("history-open"), selected: LENS.size, commits: COMMITS,
    open: Anns.openComments(reviewed()), viewed: VIEW.all.filter((x) => changed(x.f) && MARKS.viewed.has(x.f.key)).length, files: VIEW.totals.files });
  for (const [id, yes] of Object.entries(on)) $(id)?.classList.toggle("on", yes);
  for (const [id, n] of Object.entries(counts)) { const el = $(id)?.querySelector(".count"); if (el) el.textContent = n; }
  top.querySelector(".totals").replaceChildren(mount(plusMinus(VIEW.totals.adds, VIEW.totals.dels)));
  $("viewed-count").textContent = viewed;
  fitTop();
}
/* the tree and the cards of the view on screen */
function render() {
  const app = $("app"), side = document.createElement("div"), main = document.createElement("div"), layout = document.createElement("div");
  [side.className, main.className, layout.className] = ["side", "main", "layout"];
  const div = (props) => mount({ tag: "div", props, children: [] });
  if (!SERVED) app.append(bannerOf(Sections.readOnly(HTTP, DATA.key)));
  main.addEventListener("mousedown", (e) => pressAt = [e.clientX, e.clientY]);
  main.addEventListener("click", clickFocus);
  if (LENS.size) main.append(bannerOf(Sections.lensBar(LENS.size, COMMITS)));
  const slot = Summary.slotOf({ lensed: LENS.size > 0, saves: SERVED, asked: !!sessionStorage.getItem(ASKED), summary: DATA.summary, pending: DATA.summaryPending,
    files: VIEW.all.length, declined: !!sessionStorage.getItem(DECLINED) });
  if (slot) {
    const box = div({ className: "summary" });
    main.append(box);
    if (slot === "awaited") awaitSummary(box);
    else if (slot === "given") { box.innerHTML = Markdown.inline(DATA.summary); if (SERVED) offerRewrite(box); }
    else { box.className = "summary pending"; box.textContent = "No summary yet."; offerSummary(box); }
  }
  if (DATA.agentText) {
    const box = div({ className: "abox agent-text", innerHTML: `<div class="aref"><span>notes</span></div><div class="atext">${Markdown.blocks(DATA.agentText)}</div>` });
    box.firstChild.prepend(mount(icon("agent")));
    main.append(box);
  }
  main.append(div({ className: "whole" }));
  const r = reviewed(), strays = LENS.size ? [] : Anns.strays(r, RANGE.all);
  if (strays.length) main.append(mount(Boxes.straysBox(strays, { r, ids: HIST_IDS }), onBox));
  if (!VIEW.all.length) main.append(div({ className: "summary pending", textContent: Sections.nothingHere(LENS.size > 0) }));
  const unfoldOrCopy = (does, e) => does === "unfold" ? e.currentTarget.closest(".item").classList.toggle("open") : copyFrom(does, e);
  VIEW.sources.forEach((s, si) => {
    for (const { heading, files } of Sections.treeSections(s, DATA.generated))
      side.append(mount(heading, copyFrom), mount(Cards.tree(files, si, MARKS.viewed, VIEW.churnMax), onTree));
    main.append(...Sections.heading(s, VIEW.churnMax, DATA.generated).map((el) => mount(el, unfoldOrCopy)), ...s.files.map(fileCard));
  });
  layout.append(side, main);
  app.append(layout);
  placeWhole();
  document.body.classList.toggle("wrap", S.wrap);
  drawBar();
}
/* the bar is one row: while its controls do not fit beside a readable title, the lowest-ranked ones fold behind ⋯ */
function fitTop() {
  const top = document.querySelector(".top");
  if (!top) return;   // the window resized before the page is drawn
  const ranked = [...top.querySelectorAll("[data-fold]")] as HTMLElement[], more = top.classList.contains("more");
  top.classList.remove("more");
  const show = (folded: readonly number[]) => {
    top.classList.toggle("compact", folded.length > 0);   // shows ⋯, which needs its own room
    ranked.forEach((el) => el.classList.toggle("folded", folded.includes(+el.dataset.fold)));
  };
  const folded = Sections.folding(ranked.map((el) => +el.dataset.fold), (tried) => { show(tried); return top.scrollWidth > top.clientWidth; });
  show(folded);
  if (more && folded.length) toggleMore(true);
}
/* opens or closes the rows under the bar that hold the folded controls */
function toggleMore(open?: boolean) {
  open = document.querySelector(".top").classList.toggle("more", open);
  $("more-btn").classList.toggle("on", open);
}

let fitFrame = 0;
addEventListener("resize", () => { cancelAnimationFrame(fitFrame); fitFrame = requestAnimationFrame(fitTop); });
// written on the next frame: a write inside the callback relayouts the page mid-observation, which the browser reports as an error
const TOP_SIZE = new ResizeObserver(entries => requestAnimationFrame(() =>
  document.documentElement.style.setProperty("--topbar-h", entries[0].target.offsetHeight + "px")));
/* rebuilds the tree, the cards and the counts for the chosen view, and leaves the history panel alone */
function rerenderApp() {
  exitLineMode();
  clearFocus();
  S.ann = null;
  S.folded.clear();
  CARDS.clear();
  io.disconnect();
  spyCard = null;
  $("app").replaceChildren();
  render();
  toggleSide(!document.body.classList.contains("no-side"));
  if ($("filter").value) applyFilter();
  scrollTo(0, 0);
  spySoon();
}

/* the tree: a column beside the diff on a wide window, a slide-over on a narrow one, hidden on request */
const SIDE_OVER = matchMedia("(max-width: 1099px)");
function toggleSide(on = document.body.classList.contains("no-side")) {
  document.body.classList.toggle("no-side", !on);
  drawBar();
}
const sideOver = () => SIDE_OVER.matches && !document.body.classList.contains("no-side");
function closeSideOver() { if (sideOver()) toggleSide(false); }
function rerenderBodies() {
  exitLineMode();
  const draft = takeDraft();
  for (const card of CARDS.values()) rebuildBody(card);
  focusHunk(S.focus, { scroll: false });
  drawAnn();
  restoreDraft(draft);
}
function rerenderCard(fileKey) {
  exitLineMode();
  const draft = takeDraft();
  rebuildBody(CARDS.get(fileKey));
  focusHunk(S.focus, { scroll: false });
  drawAnn();
  restoreDraft(draft);
}
function rebuildBody(card) {
  const body = card && card.children[1];
  if (!body || !body.dataset.done) return;
  body.replaceChildren();
  delete body.dataset.done;
  card.dispatchEvent(new Event("render"));
}
/* a comment being typed survives a rebuild of the table under it, and a merge that redraws its card:
   text, caret and focus come back as they were */
function takeDraft() {
  const open = document.querySelector(".cbox[data-editing]");
  if (!open) return null;
  const ta = open.querySelector("textarea");
  return {
    ref: { fileKey: open.dataset.fileKey, hi: +open.dataset.hi, side: open.dataset.side,
           start: +open.dataset.start, end: +open.dataset.end,
           ...(open.dataset.re ? { re: +open.dataset.re } : {}) },
    text: ta.value,
    existingId: open.dataset.existingId ? +open.dataset.existingId : null,
    focused: document.activeElement === ta,
    caret: [ta.selectionStart, ta.selectionEnd],
  };
}
function restoreDraft(draft) {
  if (!draft || document.querySelector(".cbox[data-editing]")) return;   // the card it is in was not redrawn
  ensureRendered(draft.ref.fileKey);
  const existing = draft.existingId ? FILE.review.comments.find(c => c.id === draft.existingId) : null;
  if (draft.existingId && !existing) toast(`C${draft.existingId} was deleted in another tab; what you are typing goes on as a new comment`);
  openCommentEditor(draft.ref, existing, draft.text);
  const ta = document.querySelector(".cbox[data-editing] textarea");
  if (!ta) return;
  ta.setSelectionRange(...draft.caret);
  if (!draft.focused) ta.blur();
}

/* the summary is written after the page opens, so it arrives into a slot held for it
   here rather than delaying the whole page behind a model call */
const ASKED = "dv-summary-asked:" + DATA.key;   // when this tab asked for one
const DECLINED = "dv-summary-declined:" + DATA.key;
function awaitSummary(box) {
  box.className = "summary pending";
  box.textContent = "writing a summary…";
  const deadline = (+sessionStorage.getItem(ASKED) || Date.now()) + Summary.GIVES_UP_MS;
  const stop = () => { clearInterval(poll); sessionStorage.removeItem(ASKED); };
  const poll = setInterval(async () => {
    if (Date.now() > deadline) { stop(); noSummary(box, "none came within fifteen minutes"); return; }
    const came = Summary.arrived(await fetchBeside(".summary.json"));
    if (!came) return;   // not written yet
    stop();
    showSummary(box, came);
  }, 1500);
}
function showSummary(box, came: NonNullable<ReturnType<typeof Summary.arrived>>) {
  if (came === "gone") { box.remove(); return; }
  if ("summary" in came) {
    box.className = "summary";
    box.innerHTML = Markdown.inline(DATA.summary = came.summary);
    if (came.error) toast("summary not rewritten: " + came.error);   // the old paragraph came back with the reason
  } else box.textContent = "No summary: " + came.failed;
  offerRewrite(box);
}
/* a page with no summary offers one, dismissable for the life of the tab: its watcher writes it, or the hub that serves it */
function noSummary(box, why = "") {
  box.className = "summary pending";
  box.replaceChildren(why ? `No summary: ${why}.` : "No summary yet.",
    mount(button("", "edit", "write one", "a model reads the diff and says in a paragraph what it does", "write"), () => requestSummary(box)),
    mount(dismiss("dismiss"), () => { sessionStorage.setItem(DECLINED, "1"); box.remove(); }));
}
/* a failure, once its sidecar is there to say why, shows that; so does a page loaded after it */
async function offerSummary(box) {
  const came = Summary.arrived(await fetchBeside(".summary.json"));
  if (!came || came === "gone") { noSummary(box); return; }
  box.className = "summary";
  showSummary(box, "summary" in came ? { summary: came.summary } : came);
}
async function requestSummary(box) {
  try {
    const answer = await fetch(location.pathname + ".summary.json", { method: "POST" });
    if (!answer.ok) { noSummary(box, await answer.text()); return; }
  } catch (e) { noSummary(box, "the container hub did not answer"); return; }
  sessionStorage.setItem(ASKED, String(Date.now()));
  awaitSummary(box);
}
async function offerRewrite(box) {
  const sidecar = await fetchBeside(".summary.json"), watched = FROM_WATCH && !!(await fetchBeside(".watch.json"))?.alive;
  const offer = Summary.rewrite(sidecar, DATA.size, watched, (at) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  if (offer) box.append(mount({ tag: "button", props: { className: "rewrite" + (offer.stale ? " stale" : ""), title: offer.title, ariaLabel: "write the summary again", do: "again" },
    children: [icon("again")] }, () => requestSummary(box)));
}

const READY = loadState().then(() => { if (MARKS.expand.size || lensFromHash().size) return unpacked(); });   // what a reload comes back to
READY.then(() => {
  applyStoredExpand();
  const lens = lensFromHash();   // a reload, --watch's included, comes back to the same lens
  if (lens.size) useLens(lens);
  renderBar();
  render();
  toggleSide(!SIDE_OVER.matches);
  renderHistory();
  wireJump();
  pageKeys(KEYS, "diffview", DETAIL);
  drawBar();   // the ? button takes its room
  if (sessionStorage.getItem("dv-history:" + DATA.key)) toggleHistory(true);
  spySoon();
  if (UNSAVED) persist();   // the local copy held a write the file never got: land it, merged with whatever the file gained meanwhile
});

/* ================= served pages: following the file, and watch mode's live reload ================= */
/* file bodies render lazily, so the browser restores a reload into a page that is not
   built yet and lands at the wrong place; carry the file being read and where it stood across ourselves instead, under the page's own
   key, since every page a container view shows shares one tab's sessionStorage */
const SCROLL_KEY = "dv-scroll:" + DATA.key;
addEventListener("pagehide", () => { if (spyCard) sessionStorage.setItem(SCROLL_KEY, JSON.stringify({ key: spyCard.dataset.key, top: spyCard.getBoundingClientRect().top })); });
const savedScroll = JSON.parse(sessionStorage.getItem(SCROLL_KEY));
sessionStorage.removeItem(SCROLL_KEY);
if (savedScroll) READY.then(() => {
  const card = ensureRendered(savedScroll.key);
  if (card) requestAnimationFrame(() => scrollBy(0, card.getBoundingClientRect().top - savedScroll.top));
});
/* the hub tells a served page of each save to its state file and, for a page --watch rebuilds, of each change to
   the record its watcher keeps beside it, naming the build it wrote last and whether it still runs (hearHub). The
   page also looks at once when it comes to the front */

READY.then(() => {
  if (!SERVED) return;
  addEventListener("focus", follow);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") follow(); });
  addEventListener("storage", (e) => { if (e.key === READING_KEY) syncReading(); });   // another tab of this browser changed the reading marks
  if (FROM_WATCH) lookAtWatch();   // a build written between this page's load and its first event
  const page = { path: location.pathname, base: BASE, watched: FROM_WATCH, code: (document.querySelector('meta[name="diffview-code"]') as HTMLMetaElement).content };
  hearHub((ev) => {
    const { follow: moved, look, watch, newer } = Following.heard(ev, page);
    if (moved) follow();
    if (look) lookAtWatch();
    if (watch) onWatch(watch);
    if (newer) loadNewer();
  });
});
const BASE = Following.baseOf(location.pathname);   // a page of a host this hub relays: its hub's streams, relayed

/* what the hub tells this page: through the hub tab it is shown in, which calls hubTold, else through one stream of
   the hub's (/events/pages) that every page of this browser on the hub shares, held by whichever of them holds the
   lock and passed to the rest on a channel. A browser keeps only six connections to one origin open, and the hub tab
   holds some of them already */
function hearHub(told) {
  let hubTab = false;
  try { hubTab = parent !== window && parent.HUB_TELLS_PAGES === true; } catch (e) {}   // a parent on another origin
  if (hubTab) { window.hubTold = told; return; }
  const listen = (tell) => {
    const stream = new EventSource(BASE + "/events/pages");
    stream.onopen = () => tell({ type: "again" });
    stream.onmessage = (e) => tell(Following.relayed(JSON.parse(e.data), BASE));
  };
  if (!navigator.locks || !window.BroadcastChannel) return listen(told);   // no lock outside a secure context
  const name = "diffview-told" + BASE, channel = new BroadcastChannel(name);
  channel.onmessage = (e) => told(e.data);
  navigator.locks.request(name, () => new Promise(() => listen(ev => { channel.postMessage(ev); told(ev); })));   // held while the page lives
}

async function lookAtWatch() {
  const watch = await fetchBeside(".watch.json");
  if (watch) onWatch(watch);                   // the hub not answering is the save warning's to say
}
let NEWER_WAITS = false;   // a newer build, or newer code, is not loaded, since that would lose what is being typed
function onWatch(watch: Following.Watch) {
  watcherStopped(!watch.alive, watch);
  if (Following.newerBuild(watch, DATA.generated)) loadNewer();
}
function loadNewer() {
  NEWER_WAITS = true;
  reloadWhenFree();
}

/* what ends the typing a reload waits on is a click, which a key is too (keys.js clicks the control it shows at), the
   line cursor let go (exitLineMode), or a save landing after the hub was down (saveWorks);
   a hub tab that holds this page waits on it the same way, for its own reload or this page's, and hears it (pageFree) */
function reloadWhenFree() {
  if (reloadWouldLose()) return;
  try { if (parent !== window) parent.pageFree?.(window); } catch (e) {}   // a parent on another origin
  if (NEWER_WAITS) location.reload();
}
addEventListener("click", reloadWhenFree);
/* never yank a review mid-comment, nor over comments that never reached disk (a restarted --watch rebuilds
   on sight); a container view asks this too before it reloads the page */
function reloadWouldLose() {
  return !!(document.querySelector(".cbox[data-editing]") || LINE || FILE.stuck);
}
window.reloadWouldLose = reloadWouldLose;
let watcherBarDismissed = false;

function watcherStopped(stopped, watch) {
  const bar = document.querySelector(".watchgone");
  if (!stopped) { bar?.remove(); watcherBarDismissed = false; return; }
  if (!bar && !watcherBarDismissed) showBanner(Sections.notFollowing(!!watch.gone, DATA.restart), () => { watcherBarDismissed = true; });
}
