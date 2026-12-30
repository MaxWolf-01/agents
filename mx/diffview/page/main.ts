/* ================= what stays packed until it is read =================
   DATA.packed holds the texts files start from, by key, and the commits' diffs. TEXTS is the texts, null until a gap or a
   commit is first opened: withTexts(fn) runs fn at once from then on, and once they are unpacked before. */
let TEXTS = null, unpacking = null;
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
const changed = f => f.status !== "untouched";   // an untouched file is on the page because a note put it there
/* Everything that lists files follows one order, the tree's read top to bottom: the cards, j/J/d,
   the copies. Changed files, then the untouched ones; within a directory its own files, then its
   subdirectories; names compare case-insensitively, digits as numbers. */
const NAME_ORDER = new Intl.Collator("en", { numeric: true, sensitivity: "base" });
function treeOrder(a, b) {
  if (changed(a) !== changed(b)) return changed(a) ? -1 : 1;
  const pa = a.path.split("/"), pb = b.path.split("/");
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    const fileA = i === pa.length - 1, fileB = i === pb.length - 1;
    if (fileA !== fileB) return fileA ? -1 : 1;
    // names equal but for case are still two entries in the tree; code units keep them apart
    const c = NAME_ORDER.compare(pa[i], pb[i]) || (pa[i] < pb[i] ? -1 : pa[i] > pb[i] ? 1 : 0);
    if (c) return c;
  }
  return 0;
}
/* A view is what the page shows: the full diff, or a lens on some of the history's commits. Each
   view keys its files apart, so a viewed mark or opened context in one view never applies to another. */
function viewOf(sources, keyOf) {
  sources.forEach((s, si) => s.files.sort(treeOrder).forEach(f => { f.key = keyOf(s, si, f.path); }));
  const all = sources.flatMap((s, si) => s.files.map(f => ({ s, si, f })));
  // a card without hunks is a stop of its own, at hunk index -1
  const hunks = all.flatMap(x => x.f.hunks.length ? x.f.hunks.map((hk, hi) => ({ x, hk, hi })) : [{ x, hk: null, hi: -1 }]);
  // a hunk's label is fixed here, so a widened hunk still goes by the name git gave it
  for (const { x, hk } of hunks) {
    if (!hk) continue;
    hk.at = changed(x.f) ? `@@ −${hk.os} +${hk.ns}` : `L${hk.ns}`;
    hk.label = hk.at + (hk.header ? "  " + hk.header : "");
  }
  return { sources, all, hunks, churnMax: Math.max(...all.map(x => x.f.adds + x.f.dels), 1), totals: {
    files: all.filter(x => changed(x.f)).length,
    adds: all.reduce((n, x) => n + x.f.adds, 0),
    dels: all.reduce((n, x) => n + x.f.dels, 0),
  } };
}
const RANGE = viewOf(DATA.sources, (s, si, path) => si + ":" + path);
let VIEW = RANGE, ALL = RANGE.all, HUNKS = RANGE.hunks, TOTALS = RANGE.totals;
let LENS = new Set();   // the commits the lens shows, as "si:short"; empty shows the full diff
const COMMITS = DATA.sources.reduce((n, s) => n + (s.commits ? s.commits.length : 0), 0);
const NOTES = new Map();  // fileKey -> agent notes from --notes, each carrying the anchor it resolved to
const WHOLE = "";   // the file key of a comment on the whole diff, which is on no file
for (const n of DATA.notes || []) {
  if (n.whole) {
    Object.assign(n, { fileKey: WHOLE, hi: -1, side: "diff" });
    NOTES.set(WHOLE, [...(NOTES.get(WHOLE) || []), n]);
    continue;
  }
  if (n.lensKey) {   // an answer to a comment written with commits selected sits under it, where those commits show
    Object.assign(n, { fileKey: n.lensKey, hi: -1, side: "new" });
    NOTES.set(n.lensKey, [...(NOTES.get(n.lensKey) || []), n]);
    continue;
  }
  const matches = RANGE.all.filter(x => (!n.source || x.s.root === n.source) && (x.f.path === n.path || x.f.path.endsWith("/" + n.path)));
  if (!matches.length) continue;
  const side = n.side === "old" ? "old" : "new";
  const hunkOf = x => n.line == null ? -1
    : x.f.hunks.findIndex(hk => hk.lines.some(ln => (side === "new" ? ln[2] : ln[1]) === n.line));
  const x = matches.find(m => hunkOf(m) >= 0) || matches[0];   // same path in two sources: prefer the one holding the line
  n.side = side;
  n.fileKey = x.f.key;
  n.hi = hunkOf(x);
  if (!NOTES.has(x.f.key)) NOTES.set(x.f.key, []);
  NOTES.get(x.f.key).push(n);
}
// A page loaded from file:// cannot write to disk, and neither can one a plain file server serves, so a
// page takes comments only once its server has said it saves them. The file beside the page is their home;
// the browser keeps a copy of every write too, so a server that dies mid-review never leaves the page
// holding the only one.
const HTTP = location.protocol.startsWith("http");
let SERVED = false;   // the server said it saves; set by loadState, before anything renders
const FROM_WATCH = !!DATA.restart;   // only --watch writes its restart command into the page it renders
const AGENT_RESOLVED = new Set(DATA.agentResolved || []);
const WRITER = `${Date.now().toString(36)}.${Math.random().toString(36).slice(2, 8)}`;  // this page, while it is open
// localStorage is per origin, so per server; the page's path is the review's identity within it
const LOCAL_KEY = "dv-state:" + DATA.key;       // the local copy: this page's review state, kept until it lands
const READING_KEY = "dv-reading:" + DATA.key;   // the reading state: the reader's own marks, shared by this browser's tabs, never the file's
let SINCE = null;      // the file version this page's next write is based on: the one it last loaded, merged or landed
let LANDED = null;     // the landed state: the review state this page last knew the file to hold; S is that plus its unlanded changes
let LAST_SAVED = 0;    // savedAt of the last write sent: the next is later, however fast the clock
let NEWEST = 0;        // savedAt of the newest write of this page's own that landed
let UNSAVED = false;   // the state loaded is the local copy, holding a write that never landed
let INFLIGHT = 0;      // writes sent and not yet answered
let RETRY = null;      // polling a server that stopped answering
let SYNC = null;       // the file being fetched and merged; one at a time
let S;
function initState(stored, reading) {
  S = {
    split: innerWidth >= 1000, wrap: true, filterMode: "path",   // two columns of code need the width; s toggles
    imageView: "2-up",                  // one view for every image on the page; l cycles it
    viewed: new Set(reading.viewed || []),
    comments: stored.comments || [],   // {id, fileKey, hi, side:'old'|'new'|'hunk'|'file'|'diff', start, end, text, excerpt, re?}; a 'file' comment has hi -1, a 'diff' one no file either
    focus: -1,                          // index into HUNKS
    ann: null,                          // focused annotation: {kind:'note'|'comment', id}
    verdict: new Map(stored.verdict || []),     // comment id -> your resolve call, only where it differs from the agent's
    seen: new Map(stored.seen || []),           // note id -> its text when you marked it seen; a rewritten note comes back unseen
    undo: null,                         // last deleted comment, restorable with u (session-only)
    folded: new Map(),                  // foldKey -> {si, changed, dir}: directories folded in the tree and on the page (session-only)
    nextId: stored.nextId || 1,
    expand: new Map(reading.expand || []),      // fileKey -> {h: {hi: [above, below]}, all}: context opened around hunks
  };
}
/* the review state a blob holds, as this page's own record of it: copies, so what S does next never moves it */
function reviewOf(blob) {
  return { comments: structuredClone(blob.comments || []), verdict: new Map(blob.verdict || []),
           seen: new Map(blob.seen || []), nextId: blob.nextId || 1 };
}

/* ---- reading state: the reader's own marks, in this browser ----
   Which files are viewed and what context is open are one reader's progress, not the review's: they
   stay out of the file a shared page carries, and this browser's tabs on the page share them. A state
   file may still carry them, written when they were the file's; the first load here with none of its
   own takes them over, and the next save writes the file without them. */
function readingState(stored) {
  const kept = loadReading();
  if (kept) return kept;
  const taken = { viewed: stored.viewed || [], expand: stored.expand || [] };
  if (taken.viewed.length || taken.expand.length) storeReading(taken);
  return taken;
}
function loadReading() {
  try { const r = JSON.parse(localStorage.getItem(READING_KEY)); return r && typeof r === "object" ? r : null; } catch (e) { return null; }
}
function storeReading(r) {
  try { localStorage.setItem(READING_KEY, JSON.stringify({ viewed: [...r.viewed], expand: [...r.expand] })); } catch (e) {}
}
/* read, change, write, so two tabs changing different marks never erase each other's. The viewed marks
   come back whole, another tab's included; the opened context stays this tab's own, since only this
   tab's hunks are open the way it recorded */
function changeReading(change) {
  const kept = loadReading();
  const r = { viewed: new Set(kept ? kept.viewed : S.viewed), expand: new Map(kept ? kept.expand : S.expand) };
  change(r);
  storeReading(r);
  S.viewed = r.viewed;
}
function syncReading() {
  const kept = loadReading();
  if (!kept) return;
  const viewed = new Set(kept.viewed || []);
  if (viewed.size === S.viewed.size && [...viewed].every(k => S.viewed.has(k))) return;
  S.viewed = viewed;
  showViewed();
}

/* ---- the state file, and following it ----
   The state baked into the page is as old as the render; the file beside a served page holds
   everything saved since, so a plain reload reads that -- unless this browser holds a write the
   file never got, which is then what the page loads, merged with whatever the file gained meanwhile,
   and saves at once. The file, not a record the page keeps, says whether a write landed: a reload
   can beat the acknowledgement. */
async function loadState() {
  SERVED = HTTP && await saves();
  if (!SERVED) {
    // a file server that does not save still holds what was saved, newer than what the render baked in
    const stored = (HTTP && await fetchBeside(".state.json")) || DATA.saved || {};
    initState(stored, readingState(stored));
    LANDED = reviewOf(stored);
    return;
  }
  const file = await fetchBeside(".state.json");
  const local = localCopy();
  if (local && !(file && file.savedAt === local.savedAt)) {
    UNSAVED = true;
    initState(local, readingState(file || local));
    LANDED = reviewOf(local.landed || {});
    SINCE = local.since ?? null;
    if (file) mergeFile(file);
    return;
  }
  if (local) dropLocal();   // landed after all
  const stored = file || DATA.saved || {};
  initState(stored, readingState(stored));
  LANDED = reviewOf(stored);
  SINCE = file ? file.savedAt ?? null : null;
}
/* whether this page's server saves comments: the container hub answers yes at /.health, and any other answer,
   a static file server's 404 included, is a no. No answer is asked again for a few seconds, since the hub
   restarts itself when its code changes, and a page loaded just before would otherwise stay read-only */
async function saves() {
  for (let tries = 0; tries < 10; tries++) {
    try {
      const res = await fetch("/.health", { cache: "no-store" });
      if (res.status < 500) return res.ok && (await res.json().catch(() => null))?.saves === true;
    } catch (e) {}
    await new Promise(done => setTimeout(done, 500));
  }
  return false;
}
/* a file kept beside this page, parsed; null while nothing is written there, or when no server answers */
async function fetchBeside(suffix) {
  try {
    const res = await fetch(location.pathname + suffix, { cache: "no-store" });
    if (res.ok) return await res.json();
  } catch (e) {}
  return null;
}
function localCopy() {
  try { return JSON.parse(localStorage.getItem(LOCAL_KEY)); } catch (e) { return null; }
}
function dropLocal() {
  try { localStorage.removeItem(LOCAL_KEY); } catch (e) {}
}
let copyRefused = false;
function persist() {
  if (!SERVED) return;
  // savedAt names this write to whoever loads it next; writer and since let the server tell a page
  // that saw the file's current version from one that did not
  LAST_SAVED = Math.max(Date.now(), LAST_SAVED + 1);
  // every field a copy: the write is what S holds now, and landed() records exactly that, not what S holds at the acknowledgement
  const blob = { savedAt: LAST_SAVED, writer: WRITER, since: SINCE, comments: structuredClone(S.comments), nextId: S.nextId,
                 verdict: [...S.verdict], seen: [...S.seen] };
  // before the send, so the file is never the only copy; with the landed state beside it, so a reload
  // merges what never landed into whatever the file holds by then
  const landedState = { ...LANDED, verdict: [...LANDED.verdict], seen: [...LANDED.seen] };
  try { localStorage.setItem(LOCAL_KEY, JSON.stringify({ ...blob, landed: landedState })); }
  catch (e) { if (!copyRefused) toast("the browser refused to keep a copy of this review (storage full?); the file is the only one"); copyRefused = true; }
  INFLIGHT++;
  // keepalive: a reload right after typing must not cancel the save the reload then reads
  fetch(location.pathname + ".state.json", { method: "POST", body: JSON.stringify(blob), keepalive: true })
    .then(res => {
      if (res.status === 409) return refused();
      if (!res.ok) throw new Error(res.status);
      landed(blob);
      saveWorks();
    })
    .catch(() => saveBroke())   // a dead server must not look like a saved comment
    .finally(() => { INFLIGHT--; });
}
/* the file holds this write now: it is the landed state and the base of the next write, and the copy
   of it here has done its job -- unless a later write has already taken the slot */
function landed(blob) {
  if (blob.savedAt < NEWEST) return;   // acknowledged after a later write of this page's own: that one is the landed state
  NEWEST = SINCE = blob.savedAt;
  LANDED = reviewOf(blob);
  const held = localCopy();
  if (held && held.savedAt === blob.savedAt) dropLocal();
}
function saveWorks() {
  if (!RETRY) return;
  clearInterval(RETRY);
  RETRY = null;
  document.querySelector(".savefail")?.remove();   // saving again is the whole message; a stale warning is a lie
  reloadWhenFree();
}
function saveBroke() {
  if (!RETRY) RETRY = setInterval(persist, 3000);  // the server coming back lands everything typed while it was gone
  if (document.querySelector(".savefail")) return;
  const cmd = `diffview --serve ${DATA.key}`;
  const bar = h("div", "readonly savefail",
    h("strong", null, "not saving"),
    ": the container hub stopped answering. What you type stays in this browser and is saved once the hub is back; reload only after that. Start it again with ",
    h("code", null, cmd), copyButton(cmd),
    ", and this page saves everything back on its own. Or press ", h("code", null, "y"), " to copy your comments out.",
    dismiss(() => bar.remove()));
  document.querySelector(".top").after(bar);
}
function copyButton(cmd) {
  const copy = h("button", { cls: "btn", title: "copy the command" }, icon("copy"), "copy");
  copy.addEventListener("click", () => copyText(cmd, () => { copy.lastChild.data = "copied"; setTimeout(() => copy.lastChild.data = "copy", 1200); }));
  return copy;
}
/* the file moved between this page's last sync and this write: take the file, keep what this page
   changed since, send again. Nobody is asked; the merge loses nothing it does not say. A fetch
   follow started just before may be the one taken: then its file predates the move, and the resend is
   refused once more, which comes back here with a fresh fetch */
function refused() {
  return takeFile().then(persist);
}
/* the file as it is now, merged in when it is a version this page has not seen. One at a time, since
   the hub's word of a save, a refused save and a focus can all ask; one asked during another reads once more
   after it, since the save it is for may have landed after that one's read. A read that a save of this page's
   own landed during reads once more too, unmerged: the file it holds may predate that save */
let SYNC_AGAIN = false;
function takeFile() {
  if (SYNC) SYNC_AGAIN = true;
  else {
    const newest = NEWEST;
    SYNC = fetchBeside(".state.json")
      .then(file => {
        if (NEWEST !== newest) SYNC_AGAIN = true;
        else if (file && file.savedAt !== SINCE) mergeFile(file);
      })
      .finally(() => { SYNC = null; if (SYNC_AGAIN) { SYNC_AGAIN = false; takeFile(); } });
  }
  return SYNC;
}
/* the page follows its file: what another page saved is merged in. Nothing is merged over a write of this page's own that is still
   in the air, or waiting on a server that stopped answering: the answer to that write decides, since a write that missed
   another page's save is refused and merges it then, and one that landed first has the other page write again, which
   the hub tells of; so a file found newer here is always another page's */
function follow() {
  if (!S) return;   // the state file is still being read
  syncReading();
  if (INFLIGHT || RETRY) return;
  takeFile();
}

/* ---- the merge ----
   Three ways: the landed state against this page's state against the file. A comment the landed state
   lacks is this page's addition, a restore of a deleted one included; it keeps its id unless the file
   holds another comment under it, and then takes the next free one. An edit lands on the file's copy,
   or is dropped when the file no longer has that comment. A deletion deletes. A verdict or a seen mark
   this page changed applies. Everything else is the file's. The page's own comment objects stay the
   objects they were, so an editor open on one, or the undo slot, still points at the right comment.
   Only the cards whose annotations changed are redrawn, and what the reader is looking at stays put. */
const sameComment = (a, b) => a.fileKey === b.fileKey && a.hi === b.hi && a.side === b.side && a.start === b.start
  && a.end === b.end && a.text === b.text && (a.re ?? null) === (b.re ?? null);
function mergeFile(file) {
  const theirs = reviewOf(file), landed = LANDED;
  const landedById = new Map(landed.comments.map(c => [c.id, c]));
  const mineById = new Map(S.comments.map(c => [c.id, c]));
  const theirsById = new Map(theirs.comments.map(c => [c.id, c]));
  const before = annotationSigs();
  const out = new Map(), renamed = new Map(), dropped = [];
  let next = Math.max(theirs.nextId, S.nextId);
  for (const t of theirs.comments) {
    const mine = mineById.get(t.id), was = landedById.get(t.id);
    if (was) {
      if (!mine) continue;                                                     // deleted here since the landed state
      if (sameComment(mine, was)) out.set(t.id, Object.assign(mine, t));       // untouched here: the file's version
      else out.set(t.id, Object.assign(mine, t, { text: mine.text, start: mine.start, end: mine.end, excerpt: mine.excerpt }));   // edited here
    } else if (mine && sameComment(mine, t)) out.set(t.id, Object.assign(mine, t));   // added here, and landed meanwhile after all
    else out.set(t.id, t);                                                     // the file's own; one added here under this id moves below
  }
  for (const c of S.comments) {
    const was = landedById.get(c.id);
    if (was) { if (!sameComment(c, was) && !theirsById.has(c.id)) dropped.push(c.id); continue; }   // edited here, deleted there
    if (out.get(c.id) === c) continue;
    if (out.has(c.id)) {
      while (out.has(next)) next++;   // a file edited by hand may hold an id past its own counter
      renamed.set(c.id, next);
      c.id = next++;
    }
    out.set(c.id, c);
    next = Math.max(next, c.id + 1);
  }
  const marks = (mine, was, held, remap) => {   // a mark this page set or cleared since the landed state wins; the rest is the file's
    const merged = new Map(held);
    for (const id of new Set([...mine.keys(), ...was.keys()])) {
      if (mine.get(id) === was.get(id)) continue;
      const to = remap && renamed.has(id) ? renamed.get(id) : id;
      mine.has(id) ? merged.set(to, mine.get(id)) : merged.delete(to);
    }
    return merged;
  };
  S.comments = [...out.values()];
  S.verdict = marks(S.verdict, landed.verdict, theirs.verdict, true);
  S.seen = marks(S.seen, landed.seen, theirs.seen, false);
  S.nextId = Math.max(next, ...S.comments.map(c => c.id + 1));
  if (S.ann && S.ann.kind === "comment" && renamed.has(S.ann.id)) S.ann.id = renamed.get(S.ann.id);
  LANDED = reviewOf(file);
  SINCE = file.savedAt ?? null;
  redraw(before, renamed);
  const said = [];
  if (renamed.size) said.push([...renamed].map(([from, to]) => `C${from} is now C${to}`).join(", ") + ": another page took the number first");
  if (dropped.length) said.push(`your edit of ${dropped.map(id => "C" + id).join(", ")} was dropped: another page deleted it`);
  if (said.length) toast(said.join(". "));
}
/* what each card's annotations show, so a merge redraws only the cards where that changed */
function annotationSigs() {
  const sigs = new Map();
  for (const key of [WHOLE, ...ALL.map(x => x.f.key)]) sigs.set(key, JSON.stringify([
    commentsOn(key).map(c => [c.id, c.text, c.hi, c.side, c.start, c.end, c.re ?? null, isResolved(c.id)]),
    (NOTES.get(key) || []).map(n => isSeen(n))]));
  return sigs;
}
function redraw(before, renamed) {
  const after = annotationSigs();
  const dirty = [...after.keys()].filter(k => after.get(k) !== before.get(k));
  if (!dirty.length) return;
  const draft = takeDraft();
  if (draft && draft.existingId && renamed.has(draft.existingId)) draft.existingId = renamed.get(draft.existingId);
  keepingPlace(() => {
    for (const key of dirty) refreshAnnotations(key);
    if (draft && !document.querySelector(".cbox[data-editing]")) restoreDraft(draft);   // its row went with the card's annotations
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

/* ================= tiny DOM helper ================= */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (typeof attrs === "string") el.className = attrs;
  else if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (k === "cls") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(9)) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(kid));
  return el;
}
/* Lucide's icons (lucide.dev), each the inside of its 24 × 24 svg */
const ICONS = {
  tree: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/>',
  split: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 3v18"/>',
  wrap: '<path d="m16 16-3 3 3 3"/><path d="M3 12h14.5a1 1 0 0 1 0 7H13"/><path d="M3 19h6"/><path d="M3 5h18"/>',
  agent: '<path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/><path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>',
  commit: '<circle cx="12" cy="12" r="3"/><path d="M3 12h6"/><path d="M15 12h6"/>',
  comment: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  addComment: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M12 7v6"/><path d="M9 10h6"/>',
  copy: '<rect width="14" height="14" x="8" y="8" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  patch: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M9 10h6"/><path d="M12 13V7"/><path d="M9 17h6"/>',
  patchComments: '<path d="m5 19-2 2V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2z"/><path d="M9 9h6"/><path d="M12 6v6"/><path d="M9 15h6"/>',
  terminal: '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
  eye: '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>',
  more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  back: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  again: '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/>',
  edit: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
  trash: '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  reply: '<path d="M20 18v-2a4 4 0 0 0-4-4H4"/><path d="m9 17-5-5 5-5"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/>',
};
function icon(name, cls = "") {
  const el = document.createElement("template");
  el.innerHTML = `<svg class="icon ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
  return el.content.firstChild;
}
const button = (cls, name, label, title, onclick) => h("button", { cls: `btn ${cls}`, title, onclick }, icon(name), label);
const dismiss = onclick => h("button", { cls: "rox", title: "dismiss", "aria-label": "dismiss", onclick }, icon("close"));
/* one control of the bar: its icon, a number beside it where it has one, and a tooltip that keys.js adds its key to */
function tool(id, name, what, more, onclick, { count = false, end = false } = {}) {
  return h("span", "tool" + (end ? " end" : ""),
    h("button", { cls: "icon-button", id, "aria-label": what, onclick }, icon(name), count ? h("span", "count") : null),
    h("div", { cls: "tip", role: "tooltip" }, h("p", null, what), more ? h("p", null, more) : null));
}
const esc = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
let toastTimer = null;
function toast(msg) {
  const el = document.getElementById("toast");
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
/* text, as a button that copies value */
function clickCopy(text, value, what) {
  const btn = h("button", { cls: "root-copy", title: `${value}\nclick to copy ${what}`,
                            onclick: () => copyText(value, () => { btn.textContent = "copied"; setTimeout(() => btn.textContent = text, 1200); }) }, text);
  return btn;
}
/* a source's name, as a button that copies the absolute path of the tree it was read from */
function rootCopy(s, text) {
  return s.root ? clickCopy(text, s.root, "the path") : text;   // no root: a page rendered before sources carried one
}
/* a source's range, as a button that copies it as a diffview spec with its ends pinned to commits. A working
   tree or a directory has no commit to pin, so its spec says when the page read it */
function specOf(s) {
  return s.kind === "paths" || s.spec.endsWith("..") ? `${s.spec}  # as rendered ${DATA.generated}` : s.spec;
}
function rangeCopy(s) {
  return s.spec ? clickCopy(s.detail, specOf(s), "the range") : s.detail;   // no spec: a page rendered before sources carried one
}
const STATUS = { added: "A", deleted: "D", modified: "M", renamed: "R", untouched: "·" };
function churnBar(adds, dels, max = VIEW.churnMax) {
  const total = adds + dels || 1;
  const w = Math.max(0.08, Math.sqrt(total / max));
  const bar = h("span", "churn");
  bar.style.width = Math.round(52 * Math.min(1, w)) + "px";
  bar.append(h("i", { cls: "ca", style: `width:${(100 * adds / total).toFixed(1)}%` }),
             h("i", { cls: "cd", style: `width:${(100 * dels / total).toFixed(1)}%` }));
  bar.title = `+${adds} −${dels}`;
  return bar;
}
function stat(f) { return h("span", { cls: "st " + f.status, title: f.status }, STATUS[f.status]); }
function plusMinus(a, d) { return h("span", { style: "white-space:nowrap" }, h("span", "adds", "+" + a), " ", h("span", "dels", "−" + d)); }

/* ================= syntax highlight + word marks ================= */
/* highlight.js has no grammar for justfiles. hlHtml sees one line at a time, so an indented line is taken
   for a recipe body and highlighted as bash, where a {{ }} interpolation stays plain. */
if (window.hljs) hljs.registerLanguage("just", hljs => {
  const STRING = { className: "string", variants: [
    { begin: /"""/, end: /"""/ }, { begin: /'''/, end: /'''/ },
    { begin: /"/, end: /"/, contains: [hljs.BACKSLASH_ESCAPE] }, { begin: /'/, end: /'/ },
    { begin: /`/, end: /`/ },   // a backtick evaluates a command
  ] };
  return {
    name: "just",
    keywords: { keyword: "if else", literal: "true false" },
    contains: [
      { begin: /^[ \t]+(?=\S)/, end: /$/, subLanguage: "bash" },
      hljs.HASH_COMMENT_MODE,
      { className: "meta", begin: /^\[/, end: /\]/, contains: [STRING] },
      { className: "keyword", begin: /^(?:set|alias|export|unexport|import|mod)(?=[\s?])/ },
      { className: "variable", begin: /^[A-Za-z_][\w-]*(?=\s*:=)/ },
      { className: "title", begin: /^@?[A-Za-z_][\w-]*(?=[\s:])/ },
      { className: "template-variable", begin: /\{\{/, end: /\}\}/, contains: [STRING] },
      STRING,
    ],
  };
});
function hlHtml(text, lang) {
  text = text.replace(/\r$/, "").replace(/\r/g, " ");   // innerHTML would turn a carriage return into a line break
  if (text === "") return "";
  if (window.hljs && lang && hljs.getLanguage(lang)) {
    try { return hljs.highlight(text, { language: lang, ignoreIllegals: true }).value; } catch (e) {}
  }
  return esc(text);
}
function applyMarks(el, ranges) {
  if (!ranges.length) return;
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const nodes = []; let n;
  while ((n = walker.nextNode())) nodes.push(n);
  let pos = 0;
  for (const node of nodes) {
    const len = node.textContent.length, nodeStart = pos, nodeEnd = pos + len;
    pos = nodeEnd;
    for (const [s, e] of ranges) {
      const a = Math.max(s, nodeStart), b = Math.min(e, nodeEnd);
      if (a >= b) continue;
      const range = document.createRange();
      range.setStart(node, a - nodeStart); range.setEnd(node, b - nodeStart);
      const mark = document.createElement("mark");
      try { range.surroundContents(mark); } catch (err) { continue; }
      break;
    }
  }
}
function wordDiff(a, b) {
  const tok = s => { const out = []; const re = /\w+|\s+|[^\w\s]/g; let m; while ((m = re.exec(s))) out.push([m[0], m.index]); return out; };
  let ta = tok(a), tb = tok(b);
  let p = 0; while (p < ta.length && p < tb.length && ta[p][0] === tb[p][0]) p++;
  let q = 0; while (q < ta.length - p && q < tb.length - p && ta[ta.length - 1 - q][0] === tb[tb.length - 1 - q][0]) q++;
  const ma = ta.slice(p, ta.length - q), mb = tb.slice(p, tb.length - q);
  const span = t => t.length ? [[t[0][1], t[t.length - 1][1] + t[t.length - 1][0].length]] : [];
  if (ma.length * mb.length > 40000) return [span(ma), span(mb)];
  const dp = Array.from({ length: ma.length + 1 }, () => new Uint16Array(mb.length + 1));
  for (let i = ma.length - 1; i >= 0; i--) for (let j = mb.length - 1; j >= 0; j--)
    dp[i][j] = ma[i][0] === mb[j][0] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const ra = [], rb = []; let i = 0, j = 0;
  const push = (arr, t) => { const end = t[1] + t[0].length;
    if (arr.length && arr[arr.length - 1][1] >= t[1]) arr[arr.length - 1][1] = end; else arr.push([t[1], end]); };
  while (i < ma.length && j < mb.length) {
    if (ma[i][0] === mb[j][0]) { i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) push(ra, ma[i++]);
    else push(rb, mb[j++]);
  }
  while (i < ma.length) push(ra, ma[i++]);
  while (j < mb.length) push(rb, mb[j++]);
  return [ra, rb];
}

/* ================= diff rendering ================= */
function pairHunk(hunk) {
  const rows = []; let dels = [], adds = [];
  const flush = () => {
    const n = Math.max(dels.length, adds.length);
    for (let k = 0; k < n; k++) rows.push({ del: dels[k] || null, add: adds[k] || null });
    dels = []; adds = [];
  };
  for (const ln of hunk.lines) {
    if (ln[0] === 2) dels.push(ln);
    else if (ln[0] === 1) adds.push(ln);
    else { flush(); rows.push({ ctx: ln }); }
  }
  flush();
  return rows;
}
function codeCell(text, lang, ranges) {
  const td = h("td", { cls: "code", html: hlHtml(text, lang) });
  if (ranges && ranges.length) applyMarks(td, ranges);
  return td;
}
function noCell(side, no) {
  const td = h("td", "no", no == null ? "" : no);
  if (no != null) { td.dataset.side = side; td.dataset.no = no; td.title = "comment on this line; drag over several for a range"; }
  return td;
}
function renderDiff(file) {
  const split = S.split && changed(file);   // an untouched file has one side; two columns would show it twice
  const cols = split ? 4 : 3;
  const wrap = h("div", "diffbody");
  const table = h("table", "diff");
  wrap.append(table);
  table.addEventListener("click", e => {
    const td = e.target.closest("td.no");
    if (td && td.dataset.no) gutterClick(file, td, e.shiftKey);
  });
  table.addEventListener("pointerdown", e => dragLines(file, e));
  file.hunks.forEach((hunk, hi) => {
    const tbody = h("tbody", { cls: "hunk", "data-key": file.key, "data-hi": hi, "data-cols": cols });
    table.append(tbody);
    const above = gapAbove(file, hi);
    if (above > 0) tbody.append(gapRow(file, hi, above, cols, "above"));
    // a hunk whose gap above is fully open joins the one before it: a hairline, not a header that reads as folded lines
    tbody.append(h("tr", "hunkhdr" + (above === 0 && hi > 0 ? " joined" : ""), h("td", { colspan: cols }, hunk.label)));
    for (const row of pairHunk(hunk)) {
      if (row.ctx) {
        const [, oNo, nNo, text] = row.ctx;
        if (split) tbody.append(h("tr", null, noCell("old", oNo), codeCell(text, file.lang), noCell("new", nNo), codeCell(text, file.lang)));
        else tbody.append(h("tr", null, noCell("old", oNo), noCell("new", nNo), codeCell(text, file.lang)));
        continue;
      }
      let rd = [], ra = [];
      if (row.del && row.add) [rd, ra] = wordDiff(row.del[3], row.add[3]);
      if (split) {
        const half = (side, ln, no, ranges) => {
          const cells = [noCell(side, ln && no), ln ? codeCell(ln[3], file.lang, ranges) : h("td", "code")];
          cells.forEach(td => ln ? td.classList.add(side === "old" ? "del" : "add") : td.classList.contains("code") && td.classList.add("none"));
          return cells;
        };
        tbody.append(h("tr", "split", half("old", row.del, row.del?.[1], rd), half("new", row.add, row.add?.[2], ra)));
      } else {
        if (row.del) tbody.append(h("tr", "del", noCell("old", row.del[1]), h("td", "no"), codeCell(row.del[3], file.lang, rd)));
        if (row.add) tbody.append(h("tr", "add", h("td", "no"), noCell("new", row.add[2]), codeCell(row.add[3], file.lang, ra)));
      }
    }
    if (hi === file.hunks.length - 1) {
      const below = gapBelow(file, hi);
      if (below > 0) tbody.append(gapRow(file, hi, below, cols, "below"));
    }
  });
  return wrap;
}
/* A gap row sits between two hunks (at the top of the lower one), before the first, or after
   the last. Its buttons open it from either end: ↓ continues the hunk above, ↑ reaches up
   from the hunk below, ⇕ opens all of it into the hunk below (or above, after the last). */
function gapRow(file, hi, gap, cols, where) {
  const td = h("td", { colspan: cols }, `⋯ ${gap} unchanged lines`);
  if (file.length != null) {
    const btn = (label, key, of, fn) => h("button", { "data-opens": `${key} ${file.key}:${of}`,
                                                       onclick: e => { e.stopPropagation(); fn(); } }, label);
    const step = `${EXPAND_STEP}`;
    if (where === "above" && hi > 0) td.append(btn("↓ " + step, "]", hi - 1, () => expandHunk(file, hi - 1, 1, EXPAND_STEP, hi)));
    if (where === "above") td.append(btn("↑ " + step, "[", hi, () => expandHunk(file, hi, -1, EXPAND_STEP)),
                                     btn("⇕ all", "{", hi, () => expandHunk(file, hi, -1, Infinity)));
    else td.append(btn("↓ " + step, "]", hi, () => expandHunk(file, hi, 1, EXPAND_STEP)),
                   btn("⇕ all", "}", hi, () => expandHunk(file, hi, 1, Infinity)));
  }
  return h("tr", "gap", td);
}

/* ================= context expansion =================
   The page carries the old side of every modified file, which its hunks turn into the new one, so
   any gap between hunks can open from it. Opening a gap moves lines into the hunk's own list: comments, line mode and
   the export then see them like any other context line, and hunk indices never shift. */
const EXPAND_STEP = 20;
/* the new side of a file whose length is known, as lines */
function contentOf(f) {
  return f.content ??= f.text != null ? TEXTS[f.text] : applyHunks(TEXTS[f.old], f.hunks);
}
function hunkEnd(hk) {   // the old and new line numbers just past the hunk
  let on = hk.os, nn = hk.ns;
  for (const ln of hk.lines) { if (ln[1] != null) on++; if (ln[2] != null) nn++; }
  return [on, nn];
}
function gapAbove(f, hi) {   // unchanged lines between the previous hunk (or the file's start) and this one
  const from = hi > 0 ? hunkEnd(f.hunks[hi - 1])[1] : 1;
  return f.hunks[hi].ns - from;
}
function gapBelow(f, hi) {   // to the next hunk, or to the end of the file
  const to = hi + 1 < f.hunks.length ? f.hunks[hi + 1].ns : f.length != null ? f.length + 1 : 0;
  return Math.max(0, to - hunkEnd(f.hunks[hi])[1]);
}
function expandAbove(f, hi, n) {
  n = Math.min(n, f.length != null ? gapAbove(f, hi) : 0);
  if (n <= 0) return 0;
  const content = contentOf(f);
  const hk = f.hunks[hi], off = hk.ns - hk.os;
  const rows = [];
  for (let no = hk.ns - n; no < hk.ns; no++) rows.push([0, changed(f) ? no - off : null, no, content[no - 1]]);
  hk.lines.unshift(...rows);
  hk.ns -= n; hk.os -= n;
  return n;
}
function expandBelow(f, hi, n) {
  n = Math.min(n, f.length != null ? gapBelow(f, hi) : 0);
  if (n <= 0) return 0;
  const content = contentOf(f);
  const hk = f.hunks[hi], [on, nn] = hunkEnd(hk);
  for (let i = 0; i < n; i++) hk.lines.push([0, changed(f) ? on + i : null, nn + i, content[nn + i - 1]]);
  return n;
}
/* F keeps the hunks it replaced, and the per-hunk record keeps riding along under `all`, so F
   again is a way back to exactly what [ ] had opened before */
function openWholeFile(f) {
  f.before ??= structuredClone(f.hunks);
  f.hunks.forEach((hk, hi) => expandAbove(f, hi, Infinity));
  expandBelow(f, f.hunks.length - 1, Infinity);
  S.expand.set(f.key, { h: (S.expand.get(f.key) || {}).h || {}, all: true });
}
function closeWholeFile(f) {
  f.hunks.forEach((hk, hi) => Object.assign(hk, f.before[hi]));
  delete f.before;
  const h = S.expand.get(f.key).h;
  Object.keys(h).length ? S.expand.set(f.key, { h, all: false }) : S.expand.delete(f.key);
}
function applyStoredExpand() {   // onto the view as it is built; the files of every other view have keys of their own
  for (const [key, e] of S.expand) {
    const x = ALL.find(x => x.f.key === key);
    if (!x || x.f.length == null) continue;
    for (const [hi, [a, b]] of Object.entries(e.h || {})) {
      if (!x.f.hunks[+hi]) continue;   // the diff moved under the review; extra context elsewhere costs nothing
      expandAbove(x.f, +hi, a);
      expandBelow(x.f, +hi, b);
    }
    if (e.all) openWholeFile(x.f);
  }
}
function recordExpand(f, hi, above, below) {
  const e = S.expand.get(f.key) || { h: {}, all: false };
  const cur = e.h[hi] || [0, 0];
  e.h[hi] = [cur[0] + above, cur[1] + below];
  S.expand.set(f.key, e);
  saveExpand(f.key);
}
function saveExpand(key) {   // this tab's opened context for one file, into the reading state
  changeReading(r => S.expand.has(key) ? r.expand.set(key, S.expand.get(key)) : r.expand.delete(key));
}
function toastNoContent(f) {
  toast(!f.hunks.length ? "nothing to expand: this card has no lines"
      : f.status === "added" || f.status === "deleted" ? "nothing to expand: the diff already holds this whole file"
      : "nothing to expand: this page has no copy of the file (unreadable, or over the size limit, when it was rendered)");
}
/* anchorHi names the hunk that must stay put on screen: the one being widened upward, or the
   one below a gap that is being filled from above */
function expandHunk(f, hi, dir, n, anchorHi = dir < 0 ? hi : null) {
  if (f.length == null) { toastNoContent(f); return; }
  if (!TEXTS) return unpacked().then(() => expandHunk(f, hi, dir, n, anchorHi));
  const card = CARDS.get(f.key);
  openCard(card);
  ensureRendered(f.key);
  const anchor = anchorHi == null ? null : rowAnchor(hunkTbody(f.key, anchorHi));
  const done = dir < 0 ? expandAbove(f, hi, n) : expandBelow(f, hi, n);
  if (!done) return;
  recordExpand(f, hi, dir < 0 ? done : 0, dir > 0 ? done : 0);
  rerenderCard(f.key);
  restoreAnchor(f.key, anchorHi, anchor);
}
function toggleWholeFile(f) {
  if (f.length == null) { toastNoContent(f); return; }
  if (!TEXTS) return unpacked().then(() => toggleWholeFile(f));
  f.before ? closeWholeFile(f) : openWholeFile(f);
  saveExpand(f.key);
  const card = CARDS.get(f.key);
  openCard(card);
  rerenderCard(f.key);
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
   An image's versions come baked into the page as data URIs, and the browser measures them as
   they decode. The view is one setting for the whole page (1 to 4 pick it, l cycles it); the slider and the
   zoom belong to each card. The overlaid views need both versions on screen, so a card missing
   one shows 2-up whatever the setting.
   A card draws every version at one scale, top-left corners together, and scrolls them as one: a
   spot in one version sits at the same place in the other, as it does in the overlaid views. 2-up
   is a window per version, locked together; the overlaid views look through one. */
const IMAGE_VIEWS = { "2-up": "twoup", "swipe": "stacked swipe", "onion skin": "stacked onion", "difference": "stacked difference" };
const SLIDER_VIEWS = ["swipe", "onion skin"];
const SLIDER_STEP = 10;
const viewKey = view => Object.keys(IMAGE_VIEWS).indexOf(view) + 1;   // the digit that picks a view
const SIDES = ["old", "new"];
function humanSize(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1048576).toFixed(1).replace(/\.0$/, "")} MB`;
}
const typeName = mime => mime.split("/")[1].replace(/^x-/, "").replace(/\+xml$/, "").toUpperCase();
const drawable = v => v && v.src && !v.broken;
function imageView(f) {
  return SIDES.every(s => drawable(f.image[s])) ? S.imageView : "2-up";
}
function imageBlock(f) {
  f.imgSlider ??= 50;
  const block = h("div", { cls: "imgblock" + (changed(f) ? "" : " untouched"), "data-key": f.key });
  const stage = h("div", "imgview");
  const both = SIDES.every(s => f.image[s]);
  for (const side of SIDES) {
    const v = f.image[side];
    if (!v) continue;
    const frame = h("div", "imgframe");
    if (v.src) {
      const img = h("img", { src: v.src, alt: `${side} version of ${f.path}`, draggable: "false",
                             title: "click: zoom in here ⇄ fit · Ctrl+scroll or pinch: zoom · drag or scroll: move both versions" });
      img.addEventListener("load", () => layoutImages(block, f));
      img.addEventListener("error", () => {
        v.broken = true;
        frame.replaceChildren(h("div", "imgmiss", `not shown: these bytes do not decode as ${typeName(v.type)}`));
        layoutImages(block, f);
      });
      frame.append(h("div", "imgcanvas", img, h("div", "imgghost")));
    } else {
      frame.append(h("div", "imgmiss", v.size == null ? "not shown: the source has no readable copy of this version"
        : `not shown: ${v.size.toLocaleString("en-US")} bytes, over the ${DATA.imageLimit.toLocaleString("en-US")} an image may bring into the page`));
    }
    stage.append(h("div", { cls: "imgside " + side, "data-side": side }, both ? h("div", "imglabel", side) : null, frame));
  }
  const pills = h("span", "pills", Object.keys(IMAGE_VIEWS).map(view =>
    h("button", { cls: "pill", "data-view": view, title: "the view for every image on the page",
                  onclick: () => setImageView(view) }, view)));
  const range = h("input", { type: "range", min: 0, max: 100, value: f.imgSlider, "aria-label": "from the old version to the new" });
  range.addEventListener("input", () => { f.imgSlider = +range.value; layoutImages(block, f); });
  const scroller = h("div", "imgscroll", stage);
  block.append(h("div", "imgmeta", h("span", "imgdims"), h("span", "imgzoom"), both ? pills : null),
               scroller,
               h("div", "imgslider", h("span", null, "old"), range, h("span", null, "new")));
  wireZoom(block, scroller, f);
  let width = 0;   // fit follows the card's width: a resized window, the tree or the history opening
  // on the next frame, like the top bar's height: a new fit changes the card's own height, mid-observation
  new ResizeObserver(() => {
    if (block.clientWidth !== width) { width = block.clientWidth; requestAnimationFrame(() => layoutImages(block, f)); }
  }).observe(block);
  layoutImages(block, f);
  return block;
}
/* Fit is the one scale at which the widest version fills its column and the tallest --img-cap, never
   past natural size. Zoomed, the window grows up to --view-cap and scrolls past that. Scales are in
   CSS pixels, so zooming the page scales the images with the text. */
function layoutImages(block, f) {
  const view = imageView(f), stage = block.querySelector(".imgview"), scroller = block.querySelector(".imgscroll");
  stage.style.setProperty("--p", f.imgSlider);
  block.querySelectorAll(".pills .pill").forEach(c => c.classList.toggle("on", c.dataset.view === view));
  block.querySelector(".imgslider").classList.toggle("hidden", !SLIDER_VIEWS.includes(view));
  stage.className = `imgview ${IMAGE_VIEWS[view]}`;   // first, so the measuring below sees this view's columns
  if (view === "2-up") stage.style.width = "";         // an overlaid view's width would squeeze them
  const imgs = [...stage.querySelectorAll("img")].map(img => [img, f.image[img.closest(".imgside").dataset.side]]);
  for (const [img, v] of imgs) if (img.complete && img.naturalWidth) [v.w, v.h] = [img.naturalWidth, img.naturalHeight];
  const widest = Math.max(0, ...imgs.map(([, v]) => v.w || 0));
  const tallest = Math.max(0, ...imgs.map(([, v]) => v.h || 0));
  const room = view === "2-up" ? Math.min(...[...stage.children].map(side => side.clientWidth)) : scroller.offsetWidth;
  block.querySelector(".imgdims").textContent = imageFacts(f);
  if (!widest || !room) return;   // nothing decoded yet, or the card not on the page yet: load and resize come back
  f.fit = Math.min(1, room / widest, parseFloat(getComputedStyle(block).getPropertyValue("--img-cap")) / tallest);
  if (f.zoom <= f.fit) f.zoom = null;
  const z = f.scale = f.zoom || f.fit;
  stage.classList.toggle("zoomed", !!f.zoom);
  stage.classList.toggle("magnified", z >= 2);
  for (const [img, v] of imgs) if (v.w) img.style.width = `${v.w * z}px`;
  for (const canvas of stage.querySelectorAll(".imgcanvas")) Object.assign(canvas.style, { width: `${widest * z}px`, height: `${tallest * z}px` });
  if (view !== "2-up") stage.style.width = `${widest * z}px`;
  const across = widest * z > room + .5 ? scrollbarThickness() : 0;   // a horizontal scrollbar takes its height from the window
  const height = `min(${tallest * z + across}px, max(${tallest * f.fit}px, var(--view-cap)))`;
  scroller.style.height = view === "2-up" ? "" : height;
  for (const frame of stage.querySelectorAll(".imgframe")) frame.style.height = view === "2-up" && frame.querySelector(".imgcanvas") ? height : "";
  block.querySelector(".imgzoom").textContent = f.zoom ? `${Math.round(z * 100)}%` : `fit · ${Math.round(z * 100)}%`;
  panTo(block, f, ...(f.pan || [0, 0]));
  placeGhost(block, f);
}
let SCROLLBAR = null;
function scrollbarThickness() {   // the house's, or the platform's where it takes none; overlay scrollbars have none
  if (SCROLLBAR == null) {
    const probe = h("div", { style: "position:absolute;visibility:hidden;overflow:scroll;width:60px;height:60px" });
    document.body.append(probe);
    SCROLLBAR = probe.offsetHeight - probe.clientHeight;
    probe.remove();
  }
  return SCROLLBAR;
}

/* ---- zoom and pan: one scale and one scroll position per card, whichever window moves ---- */
const ZOOM_STOPS = [1/8, 1/6, 1/4, 1/3, 1/2, 2/3, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32];
const ZOOM_MAX = 32;
const PANNED = new WeakMap();   // window -> the scroll position this page last gave it, so its echo is not taken for a move
function windowsOf(block, f) {
  return imageView(f) === "2-up" ? [...block.querySelectorAll(".imgframe:has(> .imgcanvas)")] : [block.querySelector(".imgscroll")];
}
function panTo(block, f, left, top) {
  for (const w of windowsOf(block, f)) {
    w.scrollLeft = left; w.scrollTop = top;
    PANNED.set(w, [w.scrollLeft, w.scrollTop]);
  }
  const w = windowsOf(block, f)[0];
  if (w) f.pan = [w.scrollLeft, w.scrollTop];
}
/* to scale z, holding still the image point at (x, y) in window w */
function zoomAt(block, f, z, w, x, y) {
  const at = [(w.scrollLeft + x) / f.scale, (w.scrollTop + y) / f.scale];
  f.zoom = z > f.fit * 1.001 ? Math.min(z, ZOOM_MAX) : null;
  if (f.zoom) f.lastZoom = f.zoom;
  layoutImages(block, f);
  panTo(block, f, at[0] * f.scale - x, at[1] * f.scale - y);
}
/* the next stop in or out (dir 1 / -1), or fit (dir 0), around the middle of the window */
function zoomStep(f, dir) {
  const block = document.querySelector(`.imgblock[data-key="${CSS.escape(f.key)}"]`);
  const w = block && windowsOf(block, f)[0];
  if (!w || !f.scale) { toast("this image has no version on the page to zoom"); return; }
  const z = dir === 0 ? f.fit : dir > 0 ? ZOOM_STOPS.find(s => s > f.scale * 1.001) ?? ZOOM_MAX
    : ZOOM_STOPS.findLast(s => s < f.scale / 1.001) ?? f.fit;
  zoomAt(block, f, Math.max(z, f.fit), w, w.clientWidth / 2, w.clientHeight / 2);
}
/* 2-up: a ring in each other version at the image point under the pointer; the image moves under a
   still pointer too, so zooming and scrolling place it again */
const POINTER = new WeakMap();   // image block -> the pointer's [x, y] while it is over the block
function placeGhost(block, f) {
  const at = POINTER.get(block);
  const under = at && imageView(f) === "2-up" && document.elementFromPoint(...at);
  const here = under && under.closest(".imgcanvas");
  const r = here && here.getBoundingClientRect();
  for (const canvas of block.querySelectorAll(".imgcanvas")) {
    const ring = canvas.querySelector(".imgghost");
    ring.classList.toggle("on", !!here && block.contains(here) && canvas !== here);
    if (here) ring.style.transform = `translate(${at[0] - r.left}px, ${at[1] - r.top}px)`;
  }
}
function wireZoom(block, scroller, f) {
  const windowAt = target => windowsOf(block, f).find(w => w.contains(target));
  const local = (w, e) => { const r = w.getBoundingClientRect(); return [e.clientX - r.left - w.clientLeft, e.clientY - r.top - w.clientTop]; };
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
    if (!w || !f.scale) return;
    // in: to the last zoom, else to a round stop at least natural size and twice fit, so a click always shows more
    const back = f.lastZoom > f.fit ? f.lastZoom : ZOOM_STOPS.find(s => s >= Math.max(1, 2 * f.fit));
    zoomAt(block, f, f.zoom ? f.fit : back, w, ...local(w, e));
  });
  // Ctrl+wheel is also what a touchpad pinch arrives as; over an image it zooms the image, not the page
  scroller.addEventListener("wheel", e => {
    const w = e.ctrlKey && f.scale && windowAt(e.target);
    if (!w) return;
    e.preventDefault();
    const dy = Math.max(-40, Math.min(40, e.deltaMode === 1 ? 16 * e.deltaY : e.deltaY));   // a mouse wheel's notch: about ×1.5
    zoomAt(block, f, Math.max(f.fit, f.scale * Math.exp(-dy / 100)), w, ...local(w, e));
  }, { passive: false });
  scroller.addEventListener("pointerdown", e => {
    const w = e.button === 0 && f.zoom && windowAt(e.target);
    if (!w) return;
    const from = [e.clientX, e.clientY, w.scrollLeft, w.scrollTop];
    dragged = false;
    const move = ev => {
      const dx = ev.clientX - from[0], dy = ev.clientY - from[1];
      if (!dragged && Math.hypot(dx, dy) <= DRAG_SLOP) return;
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
/* "1512×800 → 1512×820 · 312 KB → 354 KB", naming a value once where both versions share it */
function imageFacts(f) {
  const vs = SIDES.map(s => f.image[s]).filter(Boolean);
  const part = get => { const vals = vs.map(get); return vals.length === 2 && vals[0] === vals[1] ? vals[0] : vals.join(" → "); };
  return part(v => v.w ? `${v.w}×${v.h}` : drawable(v) ? "…" : "?") + " · " + part(v => v.size == null ? "unreadable" : humanSize(v.size));
}
function sizeChange(f) {
  return h("span", { cls: "dim mono", style: "font-size:12px;white-space:nowrap" },
    SIDES.map(s => f.image[s]).filter(Boolean).map(v => v.size == null ? "?" : humanSize(v.size)).join(" → "));
}
/* what a comment on a card without lines quotes where a line comment quotes lines */
function cardFacts(f) {
  if (!f.image) return [f.binary ? "binary file" : "no textual hunks (mode change or rename only)"];
  return SIDES.filter(s => f.image[s]).map(s => {
    const v = f.image[s];
    return (changed(f) ? s + " " : "") + typeName(v.type) + (v.w ? ` ${v.w}×${v.h}` : "") + (v.size == null ? "" : `, ${humanSize(v.size)}`);
  });
}
function setImageView(view) {
  S.imageView = view;
  layoutAllImages();
}
function layoutAllImages() {
  for (const block of document.querySelectorAll(".imgblock")) layoutImages(block, ALL.find(x => x.f.key === block.dataset.key).f);
}
function cycleImageView() {
  const views = Object.keys(IMAGE_VIEWS);
  setImageView(views[(views.indexOf(S.imageView) + 1) % views.length]);
}
function moveSlider(f, by) {
  const block = document.querySelector(`.imgblock[data-key="${CSS.escape(f.key)}"]`);
  if (!block) return;
  const view = imageView(f);
  if (!SLIDER_VIEWS.includes(view)) {
    toast(view === S.imageView ? `the ${view} view has no slider; ${SLIDER_VIEWS.map(v => `${viewKey(v)} switches to ${v}`).join(", ")}`
                               : "this image has one version on the page, so there is nothing to slide between");
    return;
  }
  f.imgSlider = Math.max(0, Math.min(100, f.imgSlider + by));
  block.querySelector(".imgslider input").value = f.imgSlider;
  layoutImages(block, f);
}

/* lazy file card */
const io = new IntersectionObserver(entries => {
  for (const en of entries) if (en.isIntersecting) { io.unobserve(en.target); en.target.dispatchEvent(new Event("render")); }
}, { rootMargin: "600px" });

const CARDS = new Map();  // fileKey -> card element
function fileCard(x) {
  const f = x.f;
  const card = h("div", { cls: "fcard" + (S.viewed.has(f.key) ? " viewed collapsed" : ""), "data-key": f.key });
  CARDS.set(f.key, card);
  const dir = dirOfPath(f.path);
  const base = f.path.slice(dir.length);
  const nComments = openOn(f.key);
  const nNotes = unseenNotes(f.key).length;
  const head = h("div", "fhead",
    stat(f),
    h("span", { cls: "path", title: f.path },
      f.oldPath ? h("span", null, f.oldPath + " → ") : null, h("span", null, dir), h("b", null, base)),
    changed(f) ? churnBar(f.adds, f.dels) : null,
    !changed(f) ? h("span", "dim", "untouched · here because a note points at it")
      : f.image && !f.hunks.length ? sizeChange(f) : plusMinus(f.adds, f.dels),
    h("span", { cls: "ccount" + (nComments ? "" : " hidden") }, icon("comment"), h("span", null, nComments)),
    h("span", { cls: "acount" + (nNotes ? "" : " hidden"), title: "agent notes not yet marked seen" }, icon("agent"), h("span", null, nNotes)),
    h("span", "spacer"),
    h("span", "pos"),
    changed(f) ? viewedBox(f) : null);
  head.addEventListener("click", e => {
    if (e.target.tagName === "INPUT") return;
    const opening = isClosed(card);
    toggleCard(card);
    if (opening) focusFile(f.key);   // opening a file is arriving at it; collapsing one leaves the focus wherever it was
  });
  card.append(head);
  const body = h("div", "fbody");
  card.append(body);
  card.addEventListener("render", () => {
    if (body.dataset.done) return;
    body.dataset.done = "1";
    body.style.minHeight = "0";
    if (f.image) body.append(imageBlock(f));
    if (f.hunks.length) body.append(renderDiff(f));
    else if (!f.image) body.append(h("div", "binmsg", f.why || cardFacts(f)[0]));
    placeAnnotations(f.key);
    spySoon();   // a body that just appeared may be the one under the header
  });
  body.style.minHeight = Math.min(600, 24 * f.hunks.reduce((n, hk) => n + hk.lines.length, 4)) + "px";
  io.observe(card);
  return card;
}
function ensureRendered(fileKey) {
  const card = CARDS.get(fileKey);
  if (card) { io.unobserve(card); card.dispatchEvent(new Event("render")); }
  return card;
}
function viewedBox(f) {
  const box = h("input", { type: "checkbox" });
  box.checked = S.viewed.has(f.key);
  box.addEventListener("change", () => setViewed(f.key, box.checked));
  return h("label", null, box, h("span", null, "viewed"));
}
function setViewed(key, on) {
  changeReading(r => on ? r.viewed.add(key) : r.viewed.delete(key));
  showViewed();
}
/* the viewed marks as S holds them, on every card and tree row that shows otherwise: this tab's own
   tick, or another tab's picked up from the reading state */
function showViewed() {
  keepingPlace(() => {
    for (const el of document.querySelectorAll(".main .fcard, .tree-file")) {
      const on = S.viewed.has(el.dataset.key);
      if (el.classList.contains("viewed") === on) continue;
      el.classList.toggle("viewed", on);
      if (el.classList.contains("fcard")) on ? el.classList.add("collapsed") : openCard(el);  // one-time collapse; the file stays openable
      const box = el.querySelector(".fhead input[type=checkbox]");
      if (box) box.checked = on;
    }
  });
  drawBar();
}
function viewedCount() { return ALL.filter(x => changed(x.f) && S.viewed.has(x.f.key)).length; }

/* ================= comments ================= */
function gutterClick(file, td, shift) {
  const side = td.dataset.side, no = +td.dataset.no;
  const tbody = td.closest("tbody.hunk");
  const hi = +tbody.dataset.hi;
  const openBox = document.querySelector(".cbox[data-editing]");
  if (shift && openBox && openBox.dataset.fileKey === file.key && +openBox.dataset.hi === hi && openBox.dataset.side === side) {
    const start = Math.min(+openBox.dataset.start, no), end = Math.max(+openBox.dataset.start, no);
    openBox.dataset.start = start; openBox.dataset.end = end;
    openBox.querySelector(".cref").textContent = editorRef(file, { side, start, end },
      openBox.dataset.re ? +openBox.dataset.re : null, openBox.dataset.existingId ? +openBox.dataset.existingId : null);
    highlightSel(tbody, side, start, end);
    openBox.querySelector("textarea").focus({ preventScroll: true });
    return;
  }
  commentOn({ fileKey: file.key, hi, side, start: no, end: no });
}
/* a new comment's editor; one open already keeps its place while there is something in it */
function commentOn(ref) {
  exitLineMode();
  const openBox = document.querySelector(".cbox[data-editing]");
  if (openBox) {
    if (openBox.querySelector("textarea").value.trim()) {
      const { fileKey, hi, side, start, end } = openBox.dataset, tbody = hunkTbody(fileKey, +hi);
      if (tbody) highlightSel(tbody, side, +start, +end);
      openBox.querySelector("textarea").focus();
      return;
    }
    openBox.querySelector(".cancel").click();
  }
  openCommentEditor(ref, null);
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
function editorRef(file, ref, re, existingId) {
  return (existingId != null ? `C${existingId} · ` : "") + refLabel(file, ref.side, ref.start, ref.end)
       + (re != null ? ` · re A${re}` : "");
}
const fileOf = key => ALL.find(x => x.f.key === key)?.f;   // none for the whole diff
function refLabel(file, side, start, end) {
  if (side === "diff") return "the whole diff";
  const tag = side === "hunk" ? "hunk" : side === "file" ? "whole file" : (side === "old" ? "old" : "new") + " L" + start + (end !== start ? "–" + end : "");
  return file.path + " · " + tag;
}
function excerptFor(file, hi, side, start, end) {
  if (side === "diff") return [];
  if (side === "file") return file.hunks.length ? [`+${file.adds} −${file.dels}`] : cardFacts(file);
  if (side === "hunk") return [file.hunks[hi].label];
  const out = [];
  for (const ln of file.hunks[hi].lines) {
    const no = side === "old" ? ln[1] : ln[2];
    if (no != null && no >= start && no <= end)
      out.push((ln[0] === 1 ? "+ " : ln[0] === 2 ? "- " : "  ") + ln[3]);
  }
  if (out.length > 12) return [...out.slice(0, 12), `… (+${out.length - 12} more lines)`];
  return out;
}
function anchorRow(fileKey, hi, side, end) {
  const tbody = hunkTbody(fileKey, hi);
  if (!tbody) return [null, null];
  if (side === "hunk") return [tbody, tbody.querySelector("tr.hunkhdr")];
  let best = tbody.querySelector("tr.hunkhdr");
  for (const td of tbody.querySelectorAll(`td.no[data-side="${side}"]`))
    if (+td.dataset.no <= end) best = td.closest("tr");
  return [tbody, best];
}
const codeOf = td => { while (td && !td.classList.contains("code")) td = td.nextElementSibling; return td; };
function highlightSel(tbody, side, start, end) {
  tbody.querySelectorAll("td.csel").forEach(td => td.classList.remove("csel"));
  if (side === "hunk") return;
  for (const td of tbody.querySelectorAll(`td.no[data-side="${side}"]`))
    if (+td.dataset.no >= start && +td.dataset.no <= end) [td, codeOf(td)].forEach(cell => cell.classList.add("csel"));
}
function openCommentEditor(ref, existing, draft) {
  if (!canEdit()) return;
  const file = fileOf(ref.fileKey), whole = ref.side === "diff";
  const atFile = ref.side === "file" || whole;   // on no line: the editor sits at the top of the card, or of the page
  const [tbody, row] = atFile ? [null, null] : anchorRow(ref.fileKey, ref.hi, ref.side, ref.end);
  if (!atFile && !row) return;
  if (existing) document.querySelectorAll(`[data-ann="c${existing.id}"]`).forEach(el => (el.closest("tr.crow") || el).remove());
  if (tbody) highlightSel(tbody, ref.side, ref.start, ref.end);
  const unselect = () => tbody && highlightSel(tbody, "hunk");
  const re = existing ? existing.re : ref.re;
  const box = h("div", { cls: "cbox", "data-editing": "1", "data-file-key": ref.fileKey, "data-hi": ref.hi,
                         "data-side": ref.side, "data-start": ref.start, "data-end": ref.end,
                         ...(re != null ? { "data-re": re } : {}),
                         ...(existing ? { "data-existing-id": existing.id } : {}) });
  const ta = h("textarea", { placeholder: "a comment for the agent that wrote this" });
  ta.value = draft != null ? draft : existing ? existing.text : "";
  // the top of the page is far from what the reader was reading, so writing there ends back where it began
  const reading = whole && draft == null && scrollY > innerHeight / 2 ? document.documentElement.scrollHeight - scrollY : null;
  const goBack = () => { if (reading != null) scrollTo(0, document.documentElement.scrollHeight - reading); };
  const save = () => {
    const text = ta.value.trim();
    if (!text) { cancel(); return; }
    const start = +box.dataset.start, end = +box.dataset.end;
    const excerpt = excerptFor(file, ref.hi, ref.side, start, end);
    if (existing) Object.assign(existing, { text, start, end, excerpt });
    else {
      const c = { id: S.nextId++, fileKey: ref.fileKey, hi: ref.hi, side: ref.side, start, end, text, excerpt };
      if (re != null) c.re = re;
      S.comments.push(c);
      S.ann = { kind: "comment", id: c.id };
    }
    persist();
    holder.remove();
    unselect();
    refreshAnnotations(ref.fileKey);
    goBack();
  };
  const cancel = () => {
    holder.remove();
    unselect();
    if (existing) refreshAnnotations(ref.fileKey);
    goBack();
  };
  const dropExisting = () => {
    holder.remove();
    unselect();
    deleteComment(existing);
  };
  box.append(h("div", "cref", editorRef(file, ref, re, existing ? existing.id : null)), ta,
    h("div", "cbtns",
      existing ? button("", "trash", "delete", "delete this comment", dropExisting) : null,
      button("cancel", "close", "cancel", "leave it as it was (Esc)", cancel),
      button("solid save", "check", "save", "save the comment (Ctrl+Enter)", save)));
  const holder = atFile ? box : h("tr", "crow", h("td", { colspan: tbody.dataset.cols }, box));
  // a reply is written under the note it answers, where it will sit once saved
  const parent = re != null && document.querySelector(`[data-ann="a${re}"]`);
  if (atFile) {
    box.classList.toggle("file", !whole);
    const body = whole ? document.querySelector(".whole") : CARDS.get(ref.fileKey).children[1];
    const after = parent || [...body.querySelectorAll(":scope > :is(.cbox, .abox)")].pop();
    after ? after.insertAdjacentElement("afterend", holder) : body.prepend(holder);
  } else ((parent && parent.closest("tr.arow")) || row).insertAdjacentElement("afterend", holder);
  ta.focus({ preventScroll: draft != null });   // a draft put back after a redraw stays where it was; a fresh editor is already in view
}
function commentRef(f, c) {
  return `C${c.id} · ` + refLabel(f, c.side, c.start, c.end)
       + (c.re != null ? ` · re A${c.re}` : "") + (isResolved(c.id) ? " · resolved" : "");
}
/* ---- threads ----
   A reply sits under what it answers, one indent step per level: a comment under the note it
   answers (re A3), a note under the comment it answers (re C4). The whole thread sits at its
   root's anchor; a reply's own lines only matter once its parent is gone from the page, which
   is when it becomes a root itself. Roots under one row go notes first, then comments, by id. */
function threads(fileKey) {
  const all = [...(NOTES.get(fileKey) || []).map(n => ({ kind: "note", obj: n })),
               ...commentsOn(fileKey).map(c => ({ kind: "comment", obj: c }))];
  const annOf = a => annKey(a.kind, a.obj.id);
  const parentOf = a => a.obj.re == null ? null : annKey(a.kind === "note" ? "comment" : "note", a.obj.re);
  const present = new Set(all.map(annOf));
  const kids = new Map();
  const roots = [];
  for (const a of all) {
    const p = parentOf(a);
    if (p && present.has(p)) kids.set(p, [...(kids.get(p) || []), a]);
    else roots.push(a);
  }
  const anchor = a => a.kind === "note"
    ? { hi: a.obj.hi, side: a.obj.side, start: a.obj.line || 0, end: a.obj.end || a.obj.line || 0 }
    // a comment written on selected commits has no lines here: it sits at the top of the file it is about
    : a.obj.fileKey !== fileKey ? { hi: -1, side: "file", start: 0, end: 0 }
    : { hi: a.obj.hi, side: a.obj.side, start: a.obj.start, end: a.obj.end };
  const inIdOrder = (a, b) => a.obj.id - b.obj.id;
  roots.sort((a, b) => anchor(a).hi - anchor(b).hi || anchor(a).start - anchor(b).start
                    || (a.kind === b.kind ? inIdOrder(a, b) : a.kind === "note" ? -1 : 1));
  const out = [], done = new Set();
  const walk = (a, depth, root) => {
    if (done.has(annOf(a))) return;   // a reply loop never renders twice
    done.add(annOf(a));
    out.push({ ...a, fileKey, depth, root, ...anchor(root) });
    for (const k of (kids.get(annOf(a)) || []).sort(inIdOrder)) walk(k, depth + 1, root);
  };
  for (const r of roots) walk(r, 0, r);
  for (const a of all) walk(a, 0, a);   // whatever a loop kept from being reached
  return out;
}
function placeWhole() {
  document.querySelector(".whole").replaceChildren(...threads(WHOLE).map(a => {
    const el = a.kind === "note" ? noteEl(a) : commentEl(a, false);
    el.style.setProperty("--depth", a.depth);
    return el;
  }));
}
function placeAnnotations(fileKey) {
  const card = CARDS.get(fileKey);
  const body = card && card.children[1];
  if (!body || !body.dataset.done) return;
  card.querySelectorAll("tr.crow, tr.arow").forEach(tr => tr.remove());
  card.querySelectorAll(".cbox.file, .abox.file").forEach(el => el.remove());
  const atTop = [];
  let lastRow = null, cursor = null;
  for (const a of threads(fileKey)) {
    const [tbody, row] = a.hi < 0 ? [null, null] : anchorRow(fileKey, a.hi, a.side, a.end);
    // a root comment with no row left to sit on has lost its lines; a reply under a whole-file note, or a
    // comment on the whole file, never had any
    const el = a.kind === "note" ? noteEl(a) : commentEl(a, !row && a.depth === 0 && a.obj.side !== "file");
    el.style.setProperty("--depth", a.depth);
    if (!row) { el.classList.add("file"); atTop.push(el); continue; }
    const tr = h("tr", a.kind === "note" ? { cls: "arow" } : { cls: "crow", "data-cid": a.obj.id },
      h("td", { colspan: tbody.dataset.cols }, el));
    // boxes under one row keep thread order: each goes after the one placed before it
    if (row !== lastRow) { lastRow = row; cursor = row; }
    cursor.insertAdjacentElement("afterend", tr);
    cursor = tr;
  }
  body.prepend(...atTop);
}
/* Which file a comment shows on in the view on screen. A comment written with commits selected shows
   there, and in the full diff on the file it is about, so no comment is only reachable by selecting
   the same commits again. */
function shownOn(c) {
  const lens = lensOf(c.fileKey);
  return !lens || LENS.size ? c.fileKey : `${lens.si}:${lens.path}`;
}
const commentsOn = fileKey => S.comments.filter(c => shownOn(c) === fileKey);
const openOn = fileKey => commentsOn(fileKey).filter(c => !isResolved(c.id)).length;
/* what a comment written on selected commits says about where it was written, and where those lines are */
function writtenOn(c) {
  const { name } = lensOf(c.fileKey);
  const where = c.side === "hunk" ? "a hunk" : c.side === "file" ? "the file" : `${c.side} L${c.start}${c.end !== c.start ? "–" + c.end : ""}`;
  return `written on ${name === "worktree" ? "the uncommitted changes" : `${name.includes("..") ? "commits" : "commit"} ${name}`}, at ${where}`;
}
/* the way back to the commits a comment was written on, disabled once they are gone from the history */
function toCommits(sel, then) {
  const btn = button("", "commit", "show those commits", sel ? "the page as it was when this was written" : "those commits are no longer in the history", () => setLens(sel, then));
  btn.disabled = !sel;
  return btn;
}
function commentEl(a, orphan) {
  const c = a.obj, elsewhere = c.fileKey !== a.fileKey, f = fileOf(a.fileKey);
  const sel = elsewhere && runSelection(lensOf(c.fileKey));
  const box = h("div", { cls: "cbox" + (isResolved(c.id) ? " resolved" : ""), "data-ann": "c" + c.id },
    // orphan: the lines it anchored to left the diff (e.g. under --watch); it stays visible at file level
    h("div", "cref", elsewhere ? `C${c.id} · ${f.path} · ${writtenOn(c)}` + (isResolved(c.id) ? " · resolved" : "")
                               : commentRef(f, c) + (orphan ? "  (these lines are no longer in the diff)" : "")),
    h("div", "ctext", c.text),
    h("div", { cls: "cbtns", "data-keys": "below" },
      elsewhere ? toCommits(sel, () => gotoAnn(threads(c.fileKey).find(t => t.kind === "comment" && t.obj.id === c.id))) : null,
      ...(SERVED ? [
        isResolved(c.id) ? button("resolve", "back", "unresolve", "open it again (r)", () => toggleResolved(c)) : button("resolve", "check", "resolve", "dealt with: fold it away and leave it out of the copy (r)", () => toggleResolved(c)),
        orphan || elsewhere ? null : button("edit", "edit", "edit", "edit this comment (e)", () => openCommentEditor(c, c)),
        button("delete", "trash", "delete", "delete this comment (Backspace); it asks first, and u brings it back", () => askDelete(a)),
      ] : [])));
  focusOnClick(box, a);
  return box;
}
function noteEl(a) {
  const n = a.obj;
  const where = n.re != null ? `re C${n.re}` + (a.depth ? "" : " (deleted)")
    : n.line == null ? "whole file" : n.side + " L" + n.line + (n.end && n.end !== n.line ? "–" + n.end : "");
  const box = h("div", { cls: "abox" + (isSeen(n) ? " seen" : ""), "data-ann": "a" + n.id },
    h("div", "aref", icon("agent"), h("span", null, `A${n.id} · ${where}` + (isSeen(n) ? " · seen" : "")),
      SERVED ? h("span", { cls: "btns", "data-keys": "below" }, button("reply", "reply", "reply", "answer this note (c)", () => replyToNote(n)),
        isSeen(n) ? button("seen", "back", "mark unseen", "open it again (r)", () => toggleSeen(n)) : button("seen", "eye", "mark seen", "read, nothing to add: fold it away (r)", () => toggleSeen(n))) : null),
    h("div", { cls: "atext", html: mdInline(n.text) }));
  focusOnClick(box, a);
  return box;
}
/* clicking an annotation is the mouse's way of arriving at it — and the only way back
   into a folded one for anyone who does not know its id */
function focusOnClick(box, entry) {
  box.addEventListener("click", e => {
    if (e.target.closest("button, textarea, a")) return;
    gotoAnn(entry, { scroll: false });
  });
}
/* a reply to a note is a comment tagged re A<n>, written at the thread's anchor */
function replyToNote(n) {
  const card = CARDS.get(n.fileKey);
  openCard(card);
  ensureRendered(n.fileKey);
  const t = threads(n.fileKey).find(a => a.kind === "note" && a.obj.id === n.id);
  const ref = t.hi >= 0 ? { fileKey: n.fileKey, hi: t.hi, side: t.side, start: t.start, end: t.end, re: n.id }
    : { fileKey: n.fileKey, hi: -1, side: n.fileKey === WHOLE ? "diff" : "file", start: 0, end: 0, re: n.id };
  openCommentEditor(ref, null);
}

/* seen: read, nothing to add — folded away like a resolved comment, skipped by a/A, and named
   in the export so the agent can tell "read and fine" from "never got there". The text the
   note had when you marked it is what is stored: a note rewritten since comes back unseen. */
function isSeen(n) { return S.seen.get(n.id) === n.text; }
function unseenNotes(fileKey) { return (NOTES.get(fileKey) || []).filter(n => !isSeen(n)); }
function toggleSeen(n) {
  if (!canEdit()) return;
  const want = !isSeen(n);
  want ? S.seen.set(n.id, n.text) : S.seen.delete(n.id);
  persist();
  // focus stays: the note holds open, dimmed and marked seen, until n moves on
  refreshAnnotations(n.fileKey);
}
/* resolved: addressed, not gone — folded away and out of the export, still reachable by id.
   The agent claims resolutions in its own file and S.verdict holds only the ids where you
   disagreed, so your call survives a rebuild and agreeing again leaves no trace to go stale. */
function isResolved(id) { return S.verdict.has(id) ? S.verdict.get(id) : AGENT_RESOLVED.has(id); }
function toggleResolved(c) {
  if (!canEdit()) return;
  const want = !isResolved(c.id);
  if (want === AGENT_RESOLVED.has(c.id)) S.verdict.delete(c.id);
  else S.verdict.set(c.id, want);
  persist();
  refreshAnnotations(shownOn(c));
  // focus keeps a resolved comment open, so resolving the one you stand on would look
  // like nothing happened: leave it behind, for the next one still open or for nothing
  if (want && S.ann && S.ann.kind === "comment" && S.ann.id === c.id) {
    moveAnn(1, "comment");
    if (S.ann && S.ann.kind === "comment" && S.ann.id === c.id) clearAnn();
  }
}
/* the comment's buttons give way to the question, until it is answered or the comment is no longer in hand (drawAnn) */
function askDelete(a) {
  if (!canEdit()) return;
  gotoAnn(a, { scroll: false });
  document.activeElement?.blur();   // a button still focused from a click would take the Enter
  const buttons = annIn(".cbtns")();
  buttons.append(h("span", "ask", "delete this comment?",
    h("button", { cls: "btn yes", onclick: () => deleteComment(a.obj) }, icon("trash"), "delete", h("kbd", null, "enter")),
    h("button", { cls: "btn keep", onclick: unask }, "keep", h("kbd", null, "esc"))));
  buttons.scrollIntoView({ block: "nearest" });
}
function unask() { document.querySelectorAll(".ask").forEach(el => el.remove()); }
function deleteComment(c) {
  if (!canEdit()) return;
  S.undo = c;
  S.comments = S.comments.filter(cc => cc !== c);
  if (S.ann && S.ann.kind === "comment" && S.ann.id === c.id) S.ann = null;
  persist();
  refreshAnnotations(shownOn(c));
  toast(`deleted C${c.id} — u brings it back`);
}
function undoDelete() {
  if (!S.undo) return;
  const c = S.undo;
  S.undo = null;
  S.comments.push(c);
  persist();
  refreshAnnotations(shownOn(c));
  gotoAnn({ kind: "comment", obj: c, fileKey: shownOn(c), hi: shownOn(c) === c.fileKey ? c.hi : -1 });
}
function unresolvedCount() { return S.comments.filter(c => !isResolved(c.id)).length; }

function refreshAnnotations(fileKey) {
  const card = CARDS.get(fileKey);
  if (fileKey === WHOLE) placeWhole();
  if (card) {
    placeAnnotations(fileKey);
    const nc = openOn(fileKey);
    const cc = card.querySelector(".ccount");
    if (cc) { cc.lastChild.textContent = nc; cc.classList.toggle("hidden", !nc); }
    const nn = unseenNotes(fileKey).length;
    const ac = card.querySelector(".acount");
    if (ac) { ac.lastChild.textContent = nn; ac.classList.toggle("hidden", !nn); }
  }
  drawBar();
  drawAnn();
}
function commentsMarkdown() {
  const out = [`# review comments: ${DATA.title}`, "",
    "Anchor by excerpt; line numbers may have drifted. Once a comment is addressed, list it as " +
    "\"resolved\": [\"C4\"] in the --notes file and it stops coming back. " +
    "A note with \"re\": \"C4\" answers it in the page but does not resolve it.", ""];
  const emit = (c, label) => {
    out.push(`- **C${c.id}** · ${label}${c.re != null ? ` · reply to your note A${c.re}` : ""}`);
    if (c.excerpt.length) out.push("  ```", ...c.excerpt.map(ln => "  " + ln), "  ```");
    out.push("  " + c.text.replace(/\n/g, "\n  "), "");
  };
  const seen = new Set();
  const onAll = S.comments.filter(c => c.side === "diff" && !isResolved(c.id));
  if (onAll.length) out.push("## the whole diff", "");
  for (const c of onAll) { seen.add(c.id); emit(c, "the whole diff"); }
  for (const x of RANGE.all) {   // comments live on the full diff, whichever view is on screen
    const cs = S.comments.filter(c => c.fileKey === x.f.key && !isResolved(c.id));
    if (!cs.length) continue;
    out.push(`## ${x.s.label} · ${x.f.path}` + (changed(x.f) ? "" : " (untouched by the diff)"), "");
    for (const c of cs.sort((a, b) => a.hi - b.hi || a.start - b.start)) {
      seen.add(c.id);
      const hk = x.f.hunks[c.hi];
      const where = c.side === "hunk" ? (hk ? `hunk ${hk.at}` : "hunk (from an earlier version of this diff)")
        : c.side === "file" ? "whole file"
        : `${c.side} line ${c.start}${c.end !== c.start ? "–" + c.end : ""}`;
      emit(c, where);
    }
  }
  const onCommits = S.comments.filter(c => lensOf(c.fileKey) && !isResolved(c.id));
  if (onCommits.length) {
    out.push("## on selected commits", "", "Written while the page showed only some commits' changes. Line numbers are the file's as those " +
      "commits left it, and the line may no longer be in the full diff.", "");
    for (const c of onCommits.sort((a, b) => a.fileKey.localeCompare(b.fileKey) || a.hi - b.hi || a.start - b.start)) {
      seen.add(c.id);
      const { si, name, path } = lensOf(c.fileKey);
      const where = c.side === "hunk" ? "hunk" : c.side === "file" ? "whole file" : `${c.side} line ${c.start}${c.end !== c.start ? "–" + c.end : ""}`;
      const commits = name === "worktree" ? "the uncommitted changes" : `${name.includes("..") ? "commits" : "commit"} ${name}`;
      emit(c, `${DATA.sources.length > 1 ? DATA.sources[si].label + " · " : ""}${path} · ${where} · in ${commits}`);
    }
  }
  const orphans = S.comments.filter(c => !seen.has(c.id) && !isResolved(c.id));
  if (orphans.length) {
    out.push("## comments from an earlier version of this diff (file no longer in range)", "");
    for (const c of orphans) emit(c, c.fileKey.replace(/^\d+:/, "") + (c.side === "hunk" ? " · hunk" : c.side === "file" ? " · whole file" : ` · ${c.side} line ${c.start}`));
  }
  // a seen note that also has a reply is spoken for by the reply
  const read = annList({ kind: "note", withFolded: true, withHidden: true, over: RANGE.all })
    .map(a => a.obj).filter(n => isSeen(n) && !S.comments.some(c => c.re === n.id));
  if (read.length) out.push("## notes read, nothing needed", "", read.map(n => `A${n.id}`).join(", "), "");
  return out.join("\n");
}

/* ---- the diff as text (p / Y) ----
   Rebuilt from the hunks as the page shows them: expanded context is in, a file folded back
   is out, and each @@ line counts the lines under it. What git prints and the page does not
   carry stays out: index and mode lines, and "no newline at end of file", so a patch for a
   file without a final newline will not apply cleanly. Annotated, the open comments and the
   unseen notes (none, while they are hidden) follow the lines they are about, as # lines; an
   untouched file is in only then, and only with something on it. */
function diffText(annotated) {
  const out = [];
  if (annotated) out.push(`# ${DATA.title}`,
    '# "## C4" opens a reviewer comment, "## A3" an agent note, its text on the # lines after it; each sits under the line it is about.', "");
  const notesHidden = document.body.classList.contains("hide-notes");
  const showing = a => a.kind === "note" ? !notesHidden && !isSeen(a.obj) : !isResolved(a.obj.id);
  const onAll = annotated ? threads(WHOLE).filter(showing).flatMap(annText) : [];
  if (onAll.length) out.push(...onAll, "");
  for (const s of VIEW.sources) {
    if (VIEW.sources.length > 1 || LENS.size) out.push(`# ${s.label} · ${s.detail}`, "");
    for (const f of s.files) {
      const anns = annotated ? threads(f.key).filter(showing) : [];
      if (changed(f) || anns.length) out.push(...fileDiff(f, anns));
    }
  }
  return out.join("\n") + "\n";
}
const TAG = [" ", "+", "-"];   // a line's prefix by its kind: context, added, removed
function fileDiff(f, anns) {
  const from = f.oldPath || f.path;
  const out = [`diff --git a/${from} b/${f.path}`];
  if (f.status === "renamed") out.push(`rename from ${from}`, `rename to ${f.path}`);
  // the mode line is what tells git that /dev/null below is not a path
  if (f.status === "added") out.push(`new file mode ${f.mode}`);
  if (f.status === "deleted") out.push(`deleted file mode ${f.mode}`);
  if (!changed(f)) out.push("# untouched by the diff; here for the notes on it");
  if (f.binary) out.push(`Binary files a/${from} and b/${f.path} differ`);
  else if (f.hunks.length) out.push(f.status === "added" ? "--- /dev/null" : `--- a/${from}`,
                                    f.status === "deleted" ? "+++ /dev/null" : `+++ b/${f.path}`);
  // a whole-file note, or a comment whose hunk has left the diff, goes before the hunks
  const byHunk = Array.from(f.hunks, () => []), atTop = [];
  for (const a of anns) (f.hunks[a.hi] ? byHunk[a.hi] : atTop).push(a);
  for (const a of atTop) out.push(...annText(a));
  f.hunks.forEach((hk, hi) => {
    const range = (start, n) => n === 1 ? `${start}` : `${start},${n}`;
    const oc = hk.lines.filter(ln => ln[1] != null).length, nc = hk.lines.filter(ln => ln[2] != null).length;
    out.push(`@@ -${range(hk.os, changed(f) ? oc : nc)} +${range(hk.ns, nc)} @@` + (hk.header ? " " + hk.header : ""));
    const at = a => {   // the line an annotation follows: the last one on its side up to its end; -1 is the @@ line
      if (a.side === "hunk") return -1;
      let best = -1;
      hk.lines.forEach((ln, i) => { const no = a.side === "old" ? ln[1] : ln[2]; if (no != null && no <= a.end) best = i; });
      return best;
    };
    const after = new Map();
    for (const a of byHunk[hi]) { const i = at(a); after.set(i, [...(after.get(i) || []), a]); }
    const emit = i => { for (const a of after.get(i) || []) out.push(...annText(a)); };
    emit(-1);
    hk.lines.forEach((ln, i) => { out.push(TAG[ln[0]] + ln[3]); emit(i); });
  });
  return out;
}
function annText(a) {
  const o = a.obj, note = a.kind === "note";
  const span = (s, e) => `L${s}` + (e && e !== s ? `–${e}` : "");
  const where = a.side === "diff" ? "the whole diff" : note ? (o.line == null ? "whole file" : `${o.side} ${span(o.line, o.end)}`)
              : o.side === "hunk" ? "hunk" : o.side === "file" ? "whole file" : `${o.side} ${span(o.start, o.end)}`;
  const re = o.re != null ? ` · re ${note ? "C" : "A"}${o.re}` : "";
  return [`## ${note ? "A" : "C"}${o.id} · ${note ? "agent" : "reviewer"} · ${where}${re}`,
          ...o.text.split("\n").map(l => "#  " + l)];
}

/* ================= annotations: navigating the agent's notes and your comments ================= */
const annKey = (kind, id) => (kind === "note" ? "a" : "c") + id;
const findNote = id => [...NOTES.values()].flat().find(n => n.id === id);
const findComment = id => S.comments.find(c => c.id === id);

// document order, one entry per annotation, as the threads render; the same list backs the motions and the jump
function annList(opts) {
  const { kind = "all", withFolded = false, withHidden = false, over = ALL } = opts || {};   // folded: resolved comments, seen notes
  const out = [];
  for (const key of [WHOLE, ...over.map(x => x.f.key)]) {
    const card = CARDS.get(key);
    if (!withHidden && card && card.classList.contains("hidden")) continue;
    for (const a of threads(key)) {
      if (kind !== "all" && a.kind !== kind) continue;
      if (!withFolded && (a.kind === "note" ? isSeen(a.obj) : isResolved(a.obj.id))) continue;
      out.push(a);
    }
  }
  return out;
}
/* Motion is over document position, never over an index into the ring being walked: where you
   stand is routinely absent from that ring — a comment you just resolved, or a note while m
   walks comments — and an index lookup that misses would send you back to the top. */
function moveAnn(dir, kind) {
  const ring = annList({ kind });
  if (!ring.length) return;
  const everything = annList({ withFolded: true, withHidden: true });
  const order = new Map(everything.map((a, i) => [annKey(a.kind, a.obj.id), i]));
  const pos = a => order.get(annKey(a.kind, a.obj.id));
  const here = S.ann && order.has(annKey(S.ann.kind, S.ann.id))
    ? order.get(annKey(S.ann.kind, S.ann.id))
    : (dir > 0 ? -1 : everything.length);
  const ahead = ring.filter(a => dir > 0 ? pos(a) > here : pos(a) < here);
  if (ahead.length) { gotoAnn(dir > 0 ? ahead[0] : ahead[ahead.length - 1]); return; }
  // Walking a ring stops at its end, and that is worth knowing. Entering one is not the
  // same thing: you were never in it, so there is no end you have reached — refusing to
  // move would just hide the page's only comment because it sits above the note you read.
  if (!S.ann || S.ann.kind === kind) return;
  const behind = ring.filter(a => dir > 0 ? pos(a) < here : pos(a) > here);
  if (behind.length) gotoAnn(dir > 0 ? behind[behind.length - 1] : behind[0]);
}
function gotoAnn(a, opts) {
  exitLineMode();
  const card = ensureRendered(a.fileKey);
  if (card && card.classList.contains("hidden")) {
    // named by id, but the filter is hiding it: the filter is the stale intent, so drop it
    document.getElementById("filter").value = "";
    applyFilter();
    toast("filter cleared to reach " + annKey(a.kind, a.obj.id));
  }
  if (a.kind === "note" && document.body.classList.contains("hide-notes")) document.getElementById("notes-btn").click();
  openCard(card);   // you asked to come here; 'viewed' is your judgement, left alone
  closeSideOver();
  S.ann = { kind: a.kind, id: a.obj.id };
  // a line-less annotation takes the focus only where the card itself is the stop
  const idx = HUNKS.findIndex(e => e.x.f.key === a.fileKey && (a.hi < 0 ? !e.hk : e.hi === a.hi));
  if (idx >= 0) focusHunk(idx, { scroll: false });
  drawAnn({ scroll: !opts || opts.scroll !== false });
}
function drawAnn(opts) {
  document.querySelectorAll(".focus-ann").forEach(el => el.classList.remove("focus-ann"));
  unask();
  if (!S.ann) return;
  const el = document.querySelector(`[data-ann="${annKey(S.ann.kind, S.ann.id)}"]`);
  if (!el) return;
  el.classList.add("focus-ann");
  if (opts && opts.scroll) el.scrollIntoView({ block: "center" });
}
function clearAnn() { S.ann = null; drawAnn(); }

/* ---- jump straight to an id: the page's own find, since the browser's cannot see file cards that are collapsed or
   not rendered yet ---- */
function wireJump() {
  const box = document.getElementById("jump"), input = box.querySelector("input");
  box.addEventListener("click", e => { if (e.target === box) box.close(); });
  box.querySelector("form").addEventListener("submit", e => {
    e.preventDefault();
    const q = input.value.trim().toLowerCase().replace(/^#/, "");
    const find = () => annList({ withFolded: true, withHidden: true }).find(a => annKey(a.kind, a.obj.id) === q);
    const go = () => {
      const target = find();
      if (!target) { toast(`no ${q || "annotation"} on this page`); return; }
      box.close();
      gotoAnn(target);
    };
    // it may be in another view: the full diff, or the selection of commits it was written on
    const obj = find() ? null : /^c\d+$/.test(q) ? findComment(+q.slice(1)) : /^a\d+$/.test(q) ? findNote(+q.slice(1)) : null;
    const lens = obj && lensOf(obj.fileKey), sel = !obj ? null : lens ? runSelection(lens) : new Set();
    sel ? setLens(sel, go) : go();
  });
}
function openJump() {
  exitLineMode();   // jumping away from the hunk line mode was anchored to
  const box = document.getElementById("jump");
  box.querySelector("input").value = "";
  box.showModal();
}

/* ================= folding =================
   A folded directory is closed in the tree and every card under it is collapsed, subdirectories
   included; j/J/d pass it as one stop, and opening any card inside unfolds it. A section's root
   has no row in the tree, so folding the root takes only its own files. A fold is {si, changed, dir},
   so the untouched section folds apart from the changed one. Folds last the session, as collapsed
   cards do. */
const dirOfPath = path => path.slice(0, path.lastIndexOf("/") + 1);
const foldKey = fold => [fold.si, fold.changed, fold.dir].join(":");
function holds(fold, x) {
  return x.si === fold.si && changed(x.f) === fold.changed
    && (fold.dir ? x.f.path.startsWith(fold.dir) : !x.f.path.includes("/"));
}
function foldHolding(x) {   // the outermost folded directory a file sits in, if any
  let out = null;
  for (const fold of S.folded.values()) if (holds(fold, x) && (!out || fold.dir.length < out.dir.length)) out = fold;
  return out;
}
function setFold(fold, on) {
  on ? S.folded.set(foldKey(fold), fold) : S.folded.delete(foldKey(fold));
  document.querySelector(`.tree-dir[data-fold="${CSS.escape(foldKey(fold))}"]`)?.classList.toggle("closed", on);
  for (const x of ALL) {
    if (!holds(fold, x)) continue;
    // unfolded, a card shows as the page loads it: collapsed when viewed, or while another folded directory still holds it
    CARDS.get(x.f.key)?.classList.toggle("collapsed", on || S.viewed.has(x.f.key) || !!foldHolding(x));
  }
  if (S.focus >= 0) focusHunk(S.focus, { scroll: false });
  // the file the tree marks may have gone into a closed directory, or come out of one
  spyCard?.querySelector(".fhead .pos").replaceChildren();
  spyCard = null;
  spy();
}
function openCard(card) {
  if (!card) return;
  const x = ALL.find(x => x.f.key === card.dataset.key);
  [...S.folded.values()].filter(fold => holds(fold, x)).forEach(fold => setFold(fold, false));   // directories folded within others too
  card.classList.remove("collapsed");
}
function toggleCard(card) {
  exitLineMode();
  isClosed(card) ? openCard(card) : card.classList.add("collapsed");
}
/* z: fold the directory of the file the tree marks, and move on to what follows it; on a folded one, unfold it */
function foldHere() {
  spy();
  if (!spyCard) return;
  const x = ALL.find(x => x.f.key === spyCard.dataset.key);
  const folded = foldHolding(x);
  if (folded) { setFold(folded, false); return; }
  const fold = { si: x.si, changed: changed(x.f), dir: dirOfPath(x.f.path) };
  setFold(fold, true);
  // what follows is counted in files: the first stop past the last file the fold holds
  const st = stops(), last = ALL.findLastIndex(x => holds(fold, x));
  const target = st.find(i => ALL.indexOf(HUNKS[i].x) > last) ?? st.find(i => holds(fold, HUNKS[i].x));
  if (target != null) focusHunk(target);
}

/* ================= keyboard ================= */
function isClosed(card) {
  return !card || card.classList.contains("collapsed");
}
// navigable stops: every hunk of an open file; a closed (collapsed/viewed) file is ONE stop, never auto-expanded, and so is a folded directory
function stops() {
  const out = [];
  let last = null;
  HUNKS.forEach((hk, i) => {
    const card = CARDS.get(hk.x.f.key);
    if (card && card.classList.contains("hidden")) return;
    const fold = foldHolding(hk.x);
    const unit = fold ? "fold " + foldKey(fold) : isClosed(card) ? "file " + hk.x.f.key : null;
    if (unit === null || unit !== last) out.push(i);
    last = unit;
  });
  return out;
}
// the directory a file sits in, as the tree heads it: its own files only, and the untouched section heads its own
const dirOf = i => { const { x } = HUNKS[i]; return foldKey({ si: x.si, changed: changed(x.f), dir: dirOfPath(x.f.path) }); };
const keyOf = i => HUNKS[i].x.f.key;
function moveFocus(dir, granularity) {
  if (granularity === "hunk" && S.focus >= 0 && pageWithinHunk(dir)) return;   // still reading here; nothing moves
  closeSideOver();   // moving on to read: a tree over the diff would cover what you move to
  clearAnn();   // annotation focus follows the annotation; moving by hunk leaves it behind
  const st = stops();
  if (!st.length) return;
  if (S.focus < 0) { focusHunk(dir > 0 ? st[0] : st[st.length - 1]); return; }
  const differ = granularity === "file" ? (i => keyOf(i) !== keyOf(S.focus))
               : granularity === "dir" ? (i => dirOf(i) !== dirOf(S.focus))
               : (() => true);
  const candidates = (dir > 0 ? st.filter(i => i > S.focus) : st.filter(i => i < S.focus).reverse()).filter(differ);
  if (!candidates.length) return;
  if (granularity === "hunk") { focusHunk(candidates[0]); return; }
  const same = granularity === "file" ? (i => keyOf(i) === keyOf(candidates[0])) : (i => dirOf(i) === dirOf(candidates[0]));
  focusHunk(st.filter(same)[0]);  // land on the first stop of the target file/dir
}
function focusHunk(idx, opts) {
  if (!HUNKS.length || idx < 0) return;
  idx = Math.min(idx, HUNKS.length - 1);
  S.focus = idx;
  const { x, hi } = HUNKS[idx];
  if (LINE && (LINE.fileKey !== x.f.key || LINE.hi !== hi)) exitLineMode();
  document.querySelectorAll("tbody.hunk.focus, .fbody.focus").forEach(el => el.classList.remove("focus"));
  document.querySelectorAll(".fhead.focus-file").forEach(el => el.classList.remove("focus-file"));
  const card = CARDS.get(x.f.key);
  const scroll = !opts || opts.scroll !== false;
  if (isClosed(card)) {
    if (card) { card.querySelector(".fhead").classList.add("focus-file"); if (scroll) card.scrollIntoView({ block: "center" }); }
    spy();
    return;
  }
  ensureRendered(x.f.key);
  const target = focusTarget(x.f.key, hi);
  if (target) {
    target.classList.add("focus");
    if (scroll) {
      // a hunk that fits sits centred; one that does not starts right under the sticky headers,
      // so reading begins at its first line rather than somewhere in its middle
      const r = target.getBoundingClientRect();
      if (r.height <= innerHeight - stickyHeight(target)) target.scrollIntoView({ block: "center" });
      else scrollBy(0, r.top - stickyHeight(target));
    }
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
function focusFile(key) { focusOnArrival(HUNKS.findIndex(e => e.x.f.key === key)); }
/* dragging a selection across lines is reading, not arriving. How far the pointer travelled between
   press and release is what separates the two: the selection itself cannot, since it survives a click
   in the line-number gutter, which is user-select: none and so never collapses one. */
let pressAt = null;
const DRAG_SLOP = 4;
function clickFocus(e) {
  if (pressAt && Math.hypot(e.clientX - pressAt[0], e.clientY - pressAt[1]) > DRAG_SLOP) return;
  if (e.target.closest("button, input, textarea, a, .cbox, .abox, .fhead")) return;
  const tbody = e.target.closest("tbody.hunk");
  if (tbody) {
    focusOnArrival(HUNKS.findIndex(stop => stop.x.f.key === tbody.dataset.key && stop.hi === +tbody.dataset.hi));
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
  const key = card.dataset.key, f = ALL.find(x => x.f.key === key).f;
  const pos = card.querySelector(".fhead .pos");
  pos.replaceChildren();
  if (tbody) {
    const hi = +tbody.dataset.hi, hk = f.hunks[hi];
    pos.append(h("b", null, `hunk ${hi + 1}/${f.hunks.length}`), h("span", null, " · " + hk.label));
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
function focusedFile() { return S.focus >= 0 ? HUNKS[S.focus].x.f : null; }
/* j and k are also how you read a hunk taller than the screen: while the focused hunk still
   runs past the fold in the direction pressed, the key turns a page inside it and only moves
   on once the whole hunk has been on screen -- paging as in `less` */
function stickyHeight(el) {
  const head = el.closest(".fcard").querySelector(".fhead");
  return document.querySelector(".top").offsetHeight + (head ? head.offsetHeight : 0);
}
function pageWithinHunk(dir) {
  const { x, hi } = HUNKS[S.focus];
  const target = isClosed(CARDS.get(x.f.key)) ? null : focusTarget(x.f.key, hi);
  if (!target) return false;
  const r = target.getBoundingClientRect(), top = stickyHeight(target);
  const page = Math.max(40, (innerHeight - top) * 0.85);
  if (dir > 0 && r.bottom > innerHeight + 1) { scrollBy(0, Math.min(page, r.bottom - innerHeight)); return true; }
  if (dir < 0 && r.top < top - 1) { scrollBy(0, -Math.min(page, top - r.top)); return true; }
  return false;
}

/* ---- the line cursor: v puts it on a line of the focused hunk, V starts a range there, j and k move the end ---- */
let LINE = null;  // {fileKey, hi, rows: [{tr, side, no}], cur, anchor}
function enterLineMode() {
  if (S.focus < 0) focusFile(spyCard?.dataset.key);
  if (S.focus < 0) return;
  clearAnn();   // line mode and annotation focus are exclusive
  const { x, hi } = HUNKS[S.focus];
  if (isClosed(CARDS.get(x.f.key))) return;
  ensureRendered(x.f.key);
  const tbody = hunkTbody(x.f.key, hi);
  if (!tbody) return;
  const rows = [...tbody.querySelectorAll("tr")].map(tr => {
    const td = tr.querySelector('td.no[data-side="new"][data-no]') || tr.querySelector('td.no[data-side="old"][data-no]');
    return td ? { tr, side: td.dataset.side, no: +td.dataset.no } : null;
  }).filter(Boolean);
  if (!rows.length) return;
  // the first changed line on screen, else the first line on screen, else the first changed one
  const seen = r => { const b = r.tr.getBoundingClientRect(); return b.top >= stickyHeight(r.tr) && b.bottom <= innerHeight; };
  const edited = r => /(^| )(add|del|split)( |$)/.test(r.tr.className);
  const cur = [r => edited(r) && seen(r), seen, edited, () => true].map(is => rows.findIndex(is)).find(i => i >= 0);
  LINE = { fileKey: x.f.key, hi, rows, cur, anchor: null };
  drawLineMode();
}
/* what the picked lines come to as a comment: on the new side, or on the old one where all of them were removed */
function pickedLines() {
  const [a, b] = [LINE.anchor ?? LINE.cur, LINE.cur].sort((m, n) => m - n), rows = LINE.rows.slice(a, b + 1);
  const side = rows.some(r => r.side === "new") ? "new" : "old", nos = rows.filter(r => r.side === side).map(r => r.no);
  return { fileKey: LINE.fileKey, hi: LINE.hi, side, start: Math.min(...nos), end: Math.max(...nos) };
}
function drawLineMode() {
  document.querySelectorAll("td.lcur").forEach(td => td.classList.remove("lcur"));
  if (!LINE) return;
  const { tr } = LINE.rows[LINE.cur];
  if (!tr.isConnected) { exitLineMode(); return; }
  const { side, start, end } = pickedLines();
  highlightSel(tr.closest("tbody"), side, start, end);
  tr.querySelectorAll("td").forEach(td => td.classList.add("lcur"));
  tr.scrollIntoView({ block: "nearest" });
}
function exitLineMode() {
  if (!LINE) return;
  document.querySelectorAll("td.csel, td.lcur").forEach(td => td.classList.remove("csel", "lcur"));
  LINE = null;
  setTimeout(reloadWhenFree);   // a comment on the lines may open next
}
function moveLine(dir) {
  LINE.cur = Math.max(0, Math.min(LINE.cur + dir, LINE.rows.length - 1));
  drawLineMode();
}
function startRange() {
  if (!LINE) enterLineMode();
  if (!LINE) return;
  LINE.anchor = LINE.cur;
  drawLineMode();
}
/* c: on the picked lines, else the note in hand, else the focused hunk, else the file */
function commentHere() {
  if (LINE) return commentOn(pickedLines());
  const note = S.ann?.kind === "note" && findNote(S.ann.id);
  if (note) return replyToNote(note);
  const { x, hi } = HUNKS[S.focus] ?? {}, key = x?.f.key ?? spyCard?.dataset.key;
  if (!key) return;
  const card = CARDS.get(key), closed = isClosed(card);
  openCard(card);
  ensureRendered(key);
  commentOn(x && hi >= 0 && !closed ? { fileKey: key, hi, side: "hunk", start: 0, end: 0 } : { fileKey: key, hi: -1, side: "file", start: 0, end: 0 });
}
const commentOnAll = () => commentOn({ fileKey: WHOLE, hi: -1, side: "diff", start: 0, end: 0 });
let allCollapsed = false;
function foldAll() {
  allCollapsed = !allCollapsed;
  exitLineMode();
  if (!allCollapsed) [...S.folded.values()].forEach(fold => setFold(fold, false));   // everything open leaves nothing folded
  document.querySelectorAll(".main .fcard").forEach(el => el.classList.toggle("collapsed", allCollapsed));
  if (S.focus >= 0) focusHunk(S.focus, { scroll: false });
}
function onFile(act) { const f = focusedFile(); if (f) { act(f); focusHunk(S.focus, { scroll: false }); } }
function openGap(dir, whole) {
  if (S.focus < 0) return;
  const { x, hi } = HUNKS[S.focus];
  if (hi < 0 && x.f.image) moveSlider(x.f, dir * (whole ? 100 : SLIDER_STEP));
  else expandHunk(x.f, hi, dir, whole ? Infinity : EXPAND_STEP);
}
function zoomFocused(dir) {
  const f = focusedFile();
  if (f && f.image) zoomStep(f, dir);
}

/* ---- the keys ---- */
const fileInHand = () => S.focus >= 0 || !!spyCard;
const hunkInHand = () => S.focus >= 0;
const annIn = part => () => S.ann && document.querySelector(`[data-ann="${annKey(S.ann.kind, S.ann.id)}"] ${part}`);
const imagePart = part => () => { const f = focusedFile(); return f?.image ? CARDS.get(f.key)?.querySelector(part) : null; };
/* a pair's direction: 1 for the key named, -1 for its opposite */
const way = (key, go) => e => go(e.key === key ? 1 : -1);
/* what Escape leaves: the innermost of what is open, as [its control, or true, how it is left where that is no click] */
function leaving() {
  const typing = document.activeElement?.closest?.(".cbox[data-editing]"), filter = document.getElementById("filter");
  if (typing) return [typing.querySelector(".cancel")];
  if (document.activeElement === filter) return [filter, () => filter.blur()];
  const asked = annIn(".ask .keep")();
  if (asked) return [asked];
  if (LINE) return [true, exitLineMode];
  if (sideOver()) return [true, () => toggleSide(false)];
  if (document.getElementById("commits").classList.contains("open")) return [document.querySelector("#commits .rox")];
  if (S.ann) return [true, clearAnn];
  return [null];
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
  { group: "move", key: ["a", "A"], short: "note", does: "next or previous note of the agent's", at: () => annList({ kind: "note" }).length > 0, run: way("a", d => moveAnn(d, "note")) },
  { group: "move", key: ["m", "M"], short: "comment", does: "next or previous comment of yours", at: () => annList({ kind: "comment" }).length > 0, run: way("m", d => moveAnn(d, "comment")) },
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
  { group: "find", key: "/", short: "files", does: "filter the files", at: "#filter", run: () => { if (document.querySelector(".filterbox.folded")) toggleMore(true); document.getElementById("filter").focus(); } },
  { group: "find", key: "#", short: "note by id", does: "go to a note or a comment by its id", at: () => annList({ withFolded: true }).length > 0, run: openJump },
  { group: "open", key: ["o", "Enter"], short: "file", does: "fold or open the file", at: fileInHand, run: () => onFile(f => toggleCard(CARDS.get(f.key))) },
  { group: "open", key: "O", short: "all files", does: "fold or open all files", at: fileInHand, run: foldAll },
  { group: "open", key: "z", short: "directory", does: "fold the directory and go on, or unfold it", at: fileInHand, run: foldHere },
  { group: "open", key: "F", short: "whole file", does: "the whole file, or back to its hunks", at: fileInHand, run: () => onFile(toggleWholeFile) },
  { group: "open", key: ["[", "]"], short: `${EXPAND_STEP} lines`, does: `${EXPAND_STEP} more lines above or below the hunk; on an image, its slider`, at: hunkInHand, run: way("]", d => openGap(d)) },
  { group: "open", key: ["{", "}"], short: "all lines", does: "all the lines above or below the hunk", at: hunkInHand, run: way("}", d => openGap(d, true)) },
  { group: "open", key: "Escape", short: "leave", does: "leave what is open, or let go of what is in hand", at: () => leaving()[0], run: () => { const [el, how] = leaving(); how ? how() : el.click(); } },
  { group: "viewed", key: "x", short: "on, off", does: "mark the file viewed, or not", at: fileInHand, run: () => onFile(f => setViewed(f.key, !S.viewed.has(f.key))) },
  { group: "viewed", key: " ", short: "and next file", does: "mark it viewed and go on to the next", at: fileInHand, run: () => { const f = focusedFile(); if (f) { setViewed(f.key, true); moveFocus(1, "file"); } } },
  ...(RANGE.all.some(x => x.f.image) ? [
    ...Object.keys(IMAGE_VIEWS).map(view => ({ group: "image", key: `${viewKey(view)}`, short: view, does: `every image as ${view}`, at: () => imagePart(`[data-view="${view}"]`)() ?? document.querySelector(`.pill[data-view="${view}"]`), run: () => setImageView(view) })),
    { group: "image", key: "l", short: "next view", does: "the next view of every image", at: () => !!document.querySelector(".imgmeta .pills"), run: cycleImageView },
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
/* files arrive in treeOrder, so each directory meets its files and subdirectories in the order they are drawn */
function buildTree(files, si) {
  const dirNode = () => ({ files: [], dirs: new Map() });
  const root = dirNode();
  for (const f of files) {
    let at = root;
    for (const p of f.path.split("/").slice(0, -1)) {
      if (!at.dirs.has(p)) at.dirs.set(p, dirNode());
      at = at.dirs.get(p);
    }
    at.files.push(f);
  }
  const section = files.length ? changed(files[0]) : true;   // one call per section: the changed files, or the untouched ones
  const build = (node, prefix) => {
    const box = h("div", null);
    for (const f of node.files) {
      const row = h("div", { cls: "tree-file" + (S.viewed.has(f.key) ? " viewed" : ""), "data-key": f.key, title: f.path },
        stat(f), h("span", "nm", f.path.split("/").pop()), churnBar(f.adds, f.dels));
      row.addEventListener("click", () => {
        const card = ensureRendered(f.key);
        if (card) { openCard(card); card.scrollIntoView({ block: "start" }); }
        focusFile(f.key);
        closeSideOver();
      });
      box.append(row);
    }
    for (const [name, kid] of node.dirs) {
      const fold = { si, changed: section, dir: prefix + name + "/" };
      const dir = h("div", { cls: "tree-dir", "data-fold": foldKey(fold) }, name + "/");
      dir.addEventListener("click", () => setFold(fold, !S.folded.has(foldKey(fold))));
      box.append(dir, h("div", "tree-kids", build(kid, fold.dir)));
    }
    return box;
  };
  return build(root, "");
}
const FILTER_MODES = {
  path:  (f, q) => f.path.toLowerCase().includes(q),
  text:  (f, q) => f.path.toLowerCase().includes(q) || f.hunks.some(hk => hk.lines.some(ln => ln[3].toLowerCase().includes(q))),
  fuzzy: (f, q) => { let i = 0; for (const ch of f.path.toLowerCase()) if (ch === q[i]) i++; return i >= q.length; },
};
function applyFilter() {
  const q = document.getElementById("filter").value.trim().toLowerCase();
  const match = FILTER_MODES[S.filterMode];
  for (const x of ALL) {
    const on = !q || match(x.f, q);
    document.querySelectorAll(`.main .fcard[data-key="${CSS.escape(x.f.key)}"], .tree-file[data-key="${CSS.escape(x.f.key)}"]`)
      .forEach(el => el.classList.toggle("hidden", !on));
  }
  for (const dirEl of [...document.querySelectorAll(".side .tree-dir")].reverse()) {
    const kids = dirEl.nextElementSibling;
    const any = kids && kids.querySelector(".tree-file:not(.hidden)");
    dirEl.classList.toggle("hidden", !any);
    if (kids) kids.classList.toggle("hidden", !any);
  }
  if (S.focus >= 0) {
    const card = CARDS.get(HUNKS[S.focus].x.f.key);
    if (card && card.classList.contains("hidden")) clearFocus();
  }
  if (S.ann && !document.querySelector(`:is(.fcard:not(.hidden), .whole) [data-ann="${annKey(S.ann.kind, S.ann.id)}"]`)) clearAnn();
  spySoon();
}
function clearFocus() {
  S.focus = -1;
  document.querySelectorAll("tbody.hunk.focus, .fbody.focus").forEach(el => el.classList.remove("focus"));
  document.querySelectorAll(".fhead.focus-file").forEach(el => el.classList.remove("focus-file"));
}

/* ================= history: the range's commits, and the lens on them =================
   The panel lists every commit with the files it changed. Selecting commits as in a file manager
   narrows the tree and the cards to what those commits changed; the code calls that view a lens.
   A run is a stretch of selected commits with no unselected commit between them. Each run shows
   as one diff, from before its first commit to after its last, in a section of its own. With
   nothing selected the page shows the full diff. A comment written under a lens belongs to its run:
   its file key is the run's, so it shows whenever that run is selected again, and the copied comments
   name the commits. The full diff shows it too, at the top of the file it is about, with a button
   back to those commits. The agent's notes on the full diff stay there. */
const HIST_IDS = DATA.sources.flatMap((s, si) => (s.commits || []).map(c => si + ":" + c.short));   // page order: source by source, oldest first
let histAnchor = null;   // where a Shift-click range starts: the last commit clicked without Shift
function histClick(id, e) {
  const sel = new Set(e.ctrlKey || e.metaKey ? LENS : []);
  if (e.shiftKey && histAnchor != null) {
    const [a, b] = [HIST_IDS.indexOf(histAnchor), HIST_IDS.indexOf(id)].sort((m, n) => m - n);
    HIST_IDS.slice(a, b + 1).forEach(i => sel.add(i));
  } else {
    if ((e.ctrlKey || e.metaKey) && sel.has(id)) sel.delete(id); else sel.add(id);
    histAnchor = id;
  }
  setLens(sel);
}
/* < and >: one commit at a time, from where the lens is */
function stepLens(dir) {
  if (!HIST_IDS.length) return;
  const at = [...LENS].map(id => HIST_IDS.indexOf(id)).sort((a, b) => a - b);
  const i = !at.length ? (dir > 0 ? 0 : HIST_IDS.length - 1) : dir > 0 ? at[at.length - 1] + 1 : at[0] - 1;
  if (i < 0 || i >= HIST_IDS.length) { toast(dir > 0 ? "no newer commit" : "no older commit"); return; }
  histAnchor = HIST_IDS[i];
  setLens(new Set([HIST_IDS[i]]));
}
/* shows the lens on these commits, the full diff for none, and then runs `then`; not while a comment is being typed */
function setLens(sel, then = () => {}) {
  const typing = document.querySelector(".cbox[data-editing] textarea");
  if (typing && typing.value.trim()) { toast("finish or cancel the comment you are writing first"); typing.focus(); return; }
  withTexts(() => {
    useLens(sel);
    history.replaceState(null, "", sel.size ? "#lens=" + [...sel].join(",") : location.pathname + location.search);
    rerenderApp();
    drawHistory();
    then();
  });
}
function useLens(sel) {
  LENS = sel;
  VIEW = sel.size ? lensView(sel) : RANGE;
  ALL = VIEW.all; HUNKS = VIEW.hunks; TOTALS = VIEW.totals;
  if (sel.size) applyStoredExpand();   // a lens is built fresh each time; the full diff keeps what was opened on it
}
/* "@0.abc1234..def5678:path" -> { si: 0, name: "abc1234..def5678", path }; null for a file key of the full diff */
function lensOf(fileKey) {
  // the source's number leads only on a page of several sources, so a short id of digits alone never reads as one
  const m = fileKey.match(DATA.sources.length > 1 ? /^@(\d+)\.([^:]+):(.*)$/ : /^@()([^:]+):(.*)$/);
  return m && { si: +m[1] || 0, name: m[2], path: m[3] };
}
/* the selection that shows a run again, as history ids; null once its commits are gone from the history */
function runSelection({ si, name }) {
  const [a, b = a] = name.split("..").map(short => HIST_IDS.indexOf(si + ":" + short));
  return a < 0 || b < 0 ? null : new Set(HIST_IDS.slice(a, b + 1));
}
function lensFromHash() {
  const m = location.hash.match(/^#lens=(.+)$/);
  return new Set(m ? m[1].split(",").filter(id => HIST_IDS.includes(id)) : []);
}

/* ---- the lens's diff ----
   The page carries each commit's own diff, with the blob ids of the two sides of every file it
   changes. A run of one commit shows git's diff unchanged. For a longer run the page replays the
   run's changes onto each file as it was before them, and diffs the two versions itself. */
function lensView(sel) {
  const sources = [];
  DATA.sources.forEach((s, si) => {
    const picked = (s.commits || []).map((c, i) => sel.has(si + ":" + c.short) ? i : -1).filter(i => i >= 0);
    for (const [i, j] of runsOf(picked)) sources.push(runSource(s, si, i, j));
  });
  return viewOf(sources, (s, si, path) => `@${s.lensId}:${path}`);
}
function runsOf(idx) {
  const runs = [];
  for (const i of idx) runs.length && runs[runs.length - 1][1] === i - 1 ? runs[runs.length - 1][1] = i : runs.push([i, i]);
  return runs;
}
function runSource(s, si, i, j) {
  const cs = s.commits.slice(i, j + 1), version = versions(s);
  const name = i === j ? cs[0].short : `${cs[0].short}..${cs[cs.length - 1].short}`;
  const files = i === j ? structuredClone(cs[0].files) : composeRun(s, i, j);
  if (i === j) for (const f of files) {
    const lines = version(newKey(cs[0], f));   // what the context around a hunk opens from
    if ((f.status === "modified" || f.status === "renamed") && f.hunks.length && Array.isArray(lines)) { f.content = lines; f.length = lines.length; }
  }
  return { label: s.label, kind: "lens", detail: i === j ? cs[0].subject : `${cs.length} commits`, lensId: (DATA.sources.length > 1 ? si + "." : "") + name,
           srcIndex: si, name, root: s.root, run: cs, files, commits: null };
}
/* A file version goes by its blob id; the working tree's side of a file, which has none, by commit and path */
const newKey = (c, f) => f.status === "deleted" ? null : f.blobs[1] || `${c.short}:${f.path}`;
/* version(key): a file version as lines; false where the page has no text of it (binary, or over the size
   limit). TEXTS holds the versions no commit in the list produces, and derives each of the others by
   applying the diff of the first commit that produced it to the version that commit started from */
function versions(s) {
  if (s.version) return s.version;
  const producer = new Map(), memo = new Map();
  for (const c of s.commits) for (const f of c.files) {
    const key = newKey(c, f);
    if (key && !producer.has(key)) producer.set(key, f);
  }
  const version = key => {
    if (memo.has(key)) return memo.get(key);
    let v = false;
    if (key in TEXTS) v = TEXTS[key];
    else if (producer.has(key)) {
      const f = producer.get(key), old = f.status === "added" ? [] : version(f.blobs[0]);
      v = !f.binary && Array.isArray(old) && applyHunks(old, f.hunks);
    }
    memo.set(key, v);
    return v;
  };
  return s.version = version;
}
/* A commit's diff applied to a version of the file; false where its lines are not there. Strict, the
   diff applies to the version it was made on, exactly where it says. Loose, as patch applies it to a
   version it was not made on: a hunk may sit some lines away, and failing that, may drop up to two
   lines of context at either end */
function applyHunks(old, hunks, loose = false) {
  const out = [];
  let i = 0, drift = 0;
  for (const hk of hunks) {
    let placed = null;
    for (let fuzz = 0; fuzz <= (loose ? 2 : 0) && !placed; fuzz++) placed = placeHunk(old, hk, fuzz, loose ? drift : null, i);
    if (!placed) return false;
    drift = placed.start - placed.stated;
    while (i < placed.start) out.push(old[i++]);
    for (const [kind, , , text] of placed.lines) {
      if (kind !== 1) i++;
      if (kind !== 2) out.push(text);
    }
  }
  while (i < old.length) out.push(old[i++]);
  return out;
}
/* where a hunk's lines, less fuzz lines of context at either end, sit in old: at the line it names, or
   with drift given, the nearest place at or after from */
function placeHunk(old, hk, fuzz, drift, from) {
  let a = 0, b = hk.lines.length;
  while (a < fuzz && a < b && hk.lines[a][0] === 0) a++;
  while (b > a && hk.lines.length - b < fuzz && hk.lines[b - 1][0] === 0) b--;
  const lines = hk.lines.slice(a, b), want = lines.filter(ln => ln[0] !== 1).map(ln => ln[3]);
  // git numbers a hunk with no old lines by the line it follows
  const stated = (hk.lines.some(ln => ln[1] != null) ? hk.os - 1 : hk.os) + a;
  const fits = p => p >= from && p + want.length <= old.length && want.every((t, k) => old[p + k] === t);
  let start = -1;
  if (drift == null) start = fits(stated) ? stated : -1;
  else for (let d = 0, at = stated + drift; d <= old.length && start < 0; d++) start = fits(at - d) ? at - d : d && fits(at + d) ? at + d : -1;
  return start < 0 ? null : { start, lines, stated };
}
/* A run's diff, file by file: the file as it was before the first commit in the run that changes it,
   against that version with the run's changes to the file replayed onto it in order, as cherry-picking
   them would. A commit made on exactly the version reached so far, as on a branch in one line, gives
   its own result; one made elsewhere has its diff applied loosely. What an unselected commit changed
   stays out either way */
function composeRun(s, i, j) {
  const version = versions(s), chains = new Map();   // path after the run -> the path before it, and the run's changes to the file in order
  for (let k = i; k <= j; k++) for (const f of s.commits[k].files) {
    const was = f.status === "renamed" ? f.oldPath : f.path;
    const chain = chains.get(was) || { from: was, steps: [] };
    chains.delete(was);
    chain.steps.push({ c: s.commits[k], f });
    chains.set(f.path, chain);
  }
  const files = [];
  for (const [path, { from, steps }] of chains) {
    const first = steps[0].f, last = steps[steps.length - 1].f;
    let key = first.status === "added" ? null : first.blobs[0];   // the blob the replayed version is, while it is one
    const old = key == null ? null : version(key);
    let now = old, overlap = false;
    for (const { c, f } of steps) {
      if (f.status === "deleted") { now = null; key = null; continue; }
      if (f.status === "added" || (key != null && key === f.blobs[0])) { key = newKey(c, f); now = version(key); continue; }
      key = null;
      if (now === false || f.binary) { now = false; continue; }
      now = applyHunks(now || [], f.hunks, true);
      if (now === false) overlap = true;
    }
    if (old === null && now === null) continue;   // came and went inside the run
    const status = old === null ? "added" : now === null ? "deleted" : from !== path ? "renamed" : "modified";
    const f = { path: status === "deleted" ? from : path, oldPath: status === "renamed" ? from : null, status, mode: last.mode || "100644",
                adds: 0, dels: 0, binary: false, lang: last.lang ?? null, hunks: [] };
    if (old === false || now === false) {
      f.binary = steps.some(st => st.f.binary);
      if (!f.binary) f.why = overlap
        ? "These commits were made on different versions of this file, and their changes overlap, so the page cannot put them together. Select them one at a time to see each change."
        : "This file is over the size limit, so the page carries no text of it to combine these commits with. Select them one at a time to see each change.";
    } else {
      f.hunks = diffHunks(old || [], now || [], DATA.context ?? 3);
      if (!f.hunks.length && status === "modified") continue;   // these commits undo each other here
      for (const hk of f.hunks) for (const ln of hk.lines) { if (ln[0] === 1) f.adds++; if (ln[0] === 2) f.dels++; }
      if (status !== "added" && status !== "deleted") { f.content = now; f.length = now.length; }
    }
    files.push(f);
  }
  return files;
}
/* a line diff as git would print it: hunks of [kind, old no, new no, text], with ctx lines of context */
function diffHunks(a, b, ctx) {
  let pre = 0, suf = 0;
  while (pre < a.length && pre < b.length && a[pre] === b[pre]) pre++;
  while (suf < a.length - pre && suf < b.length - pre && a[a.length - 1 - suf] === b[b.length - 1 - suf]) suf++;
  const ops = [];   // [kind, index in a, index in b]; kind as the page's lines: 0 same, 1 added, 2 removed
  for (let k = 0; k < pre; k++) ops.push([0, k, k]);
  for (const [kind, x, y] of myers(a.slice(pre, a.length - suf), b.slice(pre, b.length - suf))) ops.push([kind, x == null ? null : x + pre, y == null ? null : y + pre]);
  for (let k = suf; k > 0; k--) ops.push([0, a.length - k, b.length - k]);
  const changes = ops.flatMap((op, k) => op[0] ? [k] : []);
  const hunks = [];
  for (let c = 0; c < changes.length;) {
    let end = c;
    while (end + 1 < changes.length && changes[end + 1] - changes[end] <= 2 * ctx + 1) end++;
    const from = Math.max(0, changes[c] - ctx), to = Math.min(ops.length, changes[end] + ctx + 1);
    const lines = ops.slice(from, to).map(([kind, x, y]) => [kind, kind === 1 ? null : x + 1, kind === 2 ? null : y + 1, kind === 1 ? b[y] : a[x]]);
    const oldBefore = ops.slice(0, from).filter(op => op[0] !== 1).length, newBefore = ops.slice(0, from).filter(op => op[0] !== 2).length;
    const hasOld = lines.some(ln => ln[1] != null), hasNew = lines.some(ln => ln[2] != null);
    hunks.push({ os: oldBefore + (hasOld ? 1 : 0), ns: newBefore + (hasNew ? 1 : 0), header: "", lines });
    c = end + 1;
  }
  return hunks;
}
/* Myers' O(ND) diff over lines, with each block of changes put in git's order: removals, then
   additions. When the trace would take too much memory, the whole middle becomes one removal and one addition */
function myers(a, b) {
  const n = a.length, m = b.length, max = n + m, off = max + 1;
  const replace = () => [...a.map((_, x) => [2, x, null]), ...b.map((_, y) => [1, null, y])];
  if (!n || !m) return replace();
  const v = new Int32Array(2 * max + 3), trace = [];
  let found = -1;
  for (let d = 0; d <= max && found < 0; d++) {
    if ((d + 1) * v.length > 1e7) return replace();
    trace.push(v.slice());
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]) ? v[off + k + 1] : v[off + k - 1] + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) { x++; y++; }
      v[off + k] = x;
      if (x >= n && y >= m) { found = d; break; }
    }
  }
  const ops = [];
  let x = n, y = m;
  for (let d = found; d > 0; d--) {
    const vd = trace[d], k = x - y;
    const pk = k === -d || (k !== d && vd[off + k - 1] < vd[off + k + 1]) ? k + 1 : k - 1;
    const px = vd[off + pk], py = px - pk;
    while (x > px && y > py) ops.push([0, --x, --y]);
    if (pk === k + 1) ops.push([1, null, --y]); else ops.push([2, --x, null]);
  }
  while (x > 0 && y > 0) ops.push([0, --x, --y]);
  ops.reverse();
  // within each block of changes, removals before additions
  for (let s = 0; s < ops.length;) {
    if (!ops[s][0]) { s++; continue; }
    let e = s;
    while (e < ops.length && ops[e][0]) e++;
    const block = ops.slice(s, e).sort((p, q) => q[0] - p[0] || (p[1] ?? p[2]) - (q[1] ?? q[2]));
    ops.splice(s, e - s, ...block);
    s = e;
  }
  return ops;
}

/* ---- the panel ---- */
function renderHistory() {
  const panel = document.getElementById("commits");
  panel.replaceChildren(
    h("div", "hist-top",
      h("span", "label", `${COMMITS} commit${COMMITS === 1 ? "" : "s"}, oldest first`),
      h("button", { cls: "rox", style: "position:static", title: "close the history", "aria-label": "close the history", onclick: () => toggleHistory(false) }, icon("close"))),
    h("div", "hist-hint", "Click a commit to see its changes. Ctrl-click adds or removes one, Shift-click selects a range."));
  const files = DATA.sources.flatMap(s => (s.commits || []).flatMap(c => c.files));
  for (const k of ["adds", "dels"]) panel.style.setProperty("--" + k + "-w", String(Math.max(0, ...files.map(f => f[k]))).length + 1 + "ch");
  DATA.sources.forEach((s, si) => {
    if (!s.commits || !s.commits.length) return;
    if (DATA.sources.length > 1) panel.append(h("div", { cls: "label", style: "margin:12px 4px 4px" }, s.label));
    const max = Math.max(1, ...s.commits.flatMap(c => c.files.map(f => f.adds + f.dels)));
    let day = "";
    for (const c of s.commits) {
      const id = si + ":" + c.short;
      if (c.date && commitDay(c.date) !== day) panel.append(h("div", "hist-day", day = commitDay(c.date)));
      const more = c.body ? h("button", { cls: "fold", title: "show the whole commit message" }) : h("span", "fold");
      const row = h("div", { cls: "hc" + (c.short === "worktree" ? " wt" : ""), "data-id": id },
        h("div", "hc-head",
          more, h("span", "sha", c.short), h("span", { cls: "subj", title: c.subject }, c.subject),
          h("span", { cls: "when", title: c.date }, commitTime(c.date))),
        c.body ? h("div", "hc-body", c.body) : null,
        h("div", "hc-files", c.files.map(f => {
          const line = h("div", { cls: "hc-file", title: (f.oldPath ? f.oldPath + " → " : "") + f.path },
            stat(f), pathLabel(f.path), count("adds", "+", f.adds), count("dels", "−", f.dels), churnBar(f.adds, f.dels, max));
          line.addEventListener("click", e => {
            if (e.ctrlKey || e.metaKey || e.shiftKey) return;   // a modified click selects, as on the commit
            e.stopPropagation();
            histAnchor = id;
            const go = () => gotoLensFile(si, c.short, f.path);
            LENS.has(id) ? go() : setLens(new Set([id]), go);
          });
          return line;
        })));
      if (c.body) more.addEventListener("click", e => { e.stopPropagation(); row.classList.toggle("open"); });
      row.addEventListener("mousedown", e => { if (e.shiftKey) e.preventDefault(); });   // a Shift-click selects commits, not text
      row.addEventListener("click", e => histClick(id, e));
      panel.append(row);
    }
  });
  drawHistory();
}
const commitDay = iso => new Date(iso).toLocaleDateString("en", { weekday: "short", month: "short", day: "numeric" });   // "Tue, Sep 22", local time
const commitTime = iso => iso ? new Date(iso).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "";   // "14:32"
const count = (cls, sign, n) => h("span", cls + (n ? "" : " zero"), sign + n);
function pathLabel(path) {
  const dir = dirOfPath(path);
  return h("span", "hc-p", dir ? h("span", "d", dir) : null, h("b", null, path.slice(dir.length)));
}
function drawHistory() {
  document.querySelectorAll("#commits .hc").forEach(el => el.classList.toggle("sel", LENS.has(el.dataset.id)));
}
function gotoLensFile(si, short, path) {
  const s = VIEW.sources.find(src => src.srcIndex === si && src.run.some(c => c.short === short));
  const key = s && s.files.find(f => f.path === path || f.oldPath === path)?.key;
  if (!key) { toast("together these commits do not change that file"); return; }
  const card = ensureRendered(key);
  if (card) { openCard(card); card.scrollIntoView({ block: "start" }); }
  focusFile(key);
}
function toggleHistory(on = !document.getElementById("commits").classList.contains("open")) {
  document.getElementById("commits").classList.toggle("open", on);
  document.body.classList.toggle("history-open", on);
  sessionStorage.setItem("dv-history:" + DATA.key, on ? "1" : "");
  drawBar();
}

/* ================= layout ================= */
const VISIBLE_SPECS = DATA.sources.filter(s => s.spec).map(specOf);
/* the bar, made once: what changes in it is its counts and which toggles are on (drawBar) */
function renderBar() {
  const filter = h("input", { type: "search", placeholder: "filter files", id: "filter", "aria-label": "filter the files" });
  filter.addEventListener("input", applyFilter);
  // shown while filtering; pressing one keeps the focus in the filter, so they stay up to be clicked
  const modes = h("span", "modes", Object.entries({ path: "by path", text: "by path or any line of the diff", fuzzy: "by the letters typed, in order, anywhere in the path" }).map(([m, title]) =>
    h("button", { cls: "pill" + (S.filterMode === m ? " on" : ""), title, onmousedown: e => e.preventDefault(), onclick: e => {
      S.filterMode = m;
      modes.querySelectorAll(".pill").forEach(p => p.classList.toggle("on", p === e.target));
      applyFilter(); filter.focus();
    } }, m)));
  const copies = (id, name, what, more, text, opts) => {
    const el = tool(id, name, what, more, () => copyText(text(), () => {
      btn.classList.add("done");
      btn.firstChild.replaceWith(icon("check"));
      setTimeout(() => { btn.classList.remove("done"); btn.firstChild.replaceWith(icon(name)); }, 1200);
    }), opts), btn = el.firstChild;
    return el;
  };
  const toggles = (key, then) => () => { S[key] = !S[key]; then(); drawBar(); };
  // a bar too narrow for one row folds controls behind ⋯ one at a time, lowest rank first, until the rest fit (fitTop)
  const ranked = (rank, el) => { if (el) el.dataset.fold = rank; return el; };
  // the title copies every source's range, one per line: what this page showed, to paste where it is talked about
  const title = VISIBLE_SPECS.length ? clickCopy(DATA.title, VISIBLE_SPECS.join("\n"), "the ranges") : DATA.title;
  if (VISIBLE_SPECS.length) title.title = `${DATA.title}\n\n${title.title}`;   // the full title too, which the bar may cut short
  const scheme = tool("scheme", "sun", "colour scheme", "Kept for every diff.", null, { end: true });
  scheme.firstChild.replaceChildren(icon("sun", "sun"), icon("moon", "moon"));
  document.getElementById("app").before(h("div", { cls: "top", "data-keys": "below" },
    h("span", "title", h("h1", { id: "title", title: DATA.title }, title),
      DATA.session ? ranked(4, copies("session-btn", "terminal", "copy the command that resumes the session", DATA.resume, () => DATA.resume)) : null),
    ranked(1, h("span", { cls: "totals", title: "lines added and removed" })),
    h("span", { cls: "progress", title: "files viewed" }, h("span", { cls: "count", id: "viewed-count" })),
    ranked(7, h("span", "filterbox", filter, modes)),
    h("span", "tools",
      tool("side-btn", "tree", "the file tree", null, () => toggleSide()),
      ranked(3, tool("split-btn", "split", "two columns, or one", "The old version beside the new, or removed lines above added ones.", toggles("split", rerenderBodies))),
      ranked(2, tool("wrap-btn", "wrap", "wrap long lines", null, toggles("wrap", () => document.body.classList.toggle("wrap", S.wrap)))),
      ranked(5, tool("notes-btn", "agent", "the agent's notes", "Shown among the code, or hidden.", () => {
        if (document.body.classList.toggle("hide-notes") && S.ann?.kind === "note") clearAnn();
        drawBar();
      })),
      COMMITS ? ranked(9, tool("hist-btn", "commit", "the commits", "The files each one changed. Select commits to see only their changes.", () => toggleHistory(), { count: true })) : null,
      tool("comment-all", "addComment", "comment on the whole diff", "On no file or line; it stands at the top of the page.", commentOnAll),
      copies("copy-btn", "copy", "copy your comments", "The open ones, as markdown for the agent that wrote this.", commentsMarkdown, { count: true }),
      ranked(6, copies("diff-btn", "patch", "copy the patch", "The diff as the page shows it, the lines you opened around it included.", () => diffText(false))),
      ranked(8, copies("diff-ann-btn", "patchComments", "copy the patch with the comments in it", "Your open comments and the agent's notes, each under the lines it is about.", () => diffText(true), { end: true })),
      h("span", "tool end more-tool", h("button", { cls: "icon-button", id: "more-btn", "aria-label": "the controls that do not fit in the bar", title: "the controls that do not fit in the bar", onclick: () => toggleMore() }, icon("more"))),
      scheme)));
  const top = document.querySelector(".top");
  // a control behind ⋯ still answers its key, and Tab reaching one opens ⋯
  top.addEventListener("focusin", e => { if (e.target.closest(".folded") && !top.classList.contains("more")) toggleMore(true); });
  TOP_SIZE.observe(top);
}
function drawBar() {
  const top = document.querySelector(".top");
  if (!top) return;
  const on = (id, is) => document.getElementById(id)?.classList.toggle("on", is);
  const count = (id, n) => { const el = document.getElementById(id)?.querySelector(".count"); if (el) el.textContent = n; };
  top.querySelector(".totals").replaceChildren(plusMinus(TOTALS.adds, TOTALS.dels));
  document.getElementById("viewed-count").textContent = `${viewedCount()}/${TOTALS.files}`;
  on("side-btn", !document.body.classList.contains("no-side"));
  on("split-btn", S.split);
  on("wrap-btn", S.wrap);
  on("notes-btn", !document.body.classList.contains("hide-notes"));
  on("hist-btn", LENS.size > 0 || document.body.classList.contains("history-open"));
  count("hist-btn", LENS.size ? `${LENS.size}/${COMMITS}` : COMMITS);
  count("copy-btn", unresolvedCount());
  fitTop();
}
/* the tree and the cards of the view on screen */
function render() {
  const app = document.getElementById("app");
  if (!SERVED) {
    const bar = h("div", "readonly",
      h("strong", null, "read-only"),
      ...(HTTP ? [", served by a server that does not save comments: it shows the ones saved and takes no new ones."]
               : [", opened as a file. To comment, run ", h("code", null, `diffview --serve ${DATA.key}`), " and open the page it prints."]),
      dismiss(() => bar.remove()));
    app.append(bar);
  }
  const side = h("div", "side");
  const main = h("div", "main");
  main.addEventListener("mousedown", e => pressAt = [e.clientX, e.clientY]);
  main.addEventListener("click", clickFocus);
  if (LENS.size) main.append(lensBar());
  else if (SERVED && sessionStorage.getItem(ASKED)) {
    const box = h("div", "summary");
    main.append(box);
    awaitSummary(box);
  }
  else if (DATA.summary) {
    const box = h("div", { cls: "summary", html: mdInline(DATA.summary) });
    main.append(box);
    if (SERVED) offerRewrite(box);
  }
  else if (SERVED && DATA.summaryPending) {
    const box = h("div", "summary");
    main.append(box);
    awaitSummary(box);
  }
  else if (SERVED && ALL.length && !sessionStorage.getItem("dv-summary-declined:" + DATA.key)) {
    const box = h("div", "summary pending", "No summary yet.");
    main.append(box);
    offerSummary(box);
  }
  if (DATA.agentText) main.append(h("div", "abox agent-text", h("div", "aref", icon("agent"), h("span", null, "notes")),
                                    h("div", { cls: "atext", html: mdBlocks(DATA.agentText) })));
  main.append(h("div", "whole"));
  if (!LENS.size) {
    // a comment written on commits that changed a file the whole range leaves as it was: no card carries it
    const stray = S.comments.filter(c => lensOf(c.fileKey) && !isResolved(c.id) && !RANGE.all.some(x => x.f.key === shownOn(c)));
    if (stray.length) main.append(h("div", "strays", h("div", "label", "comments on files the full diff does not show"),
      stray.map(c => {
        const sel = runSelection(lensOf(c.fileKey));
        return h("div", { cls: "cbox file", "data-ann": "c" + c.id },
          h("div", "cref", `C${c.id} · ${lensOf(c.fileKey).path} · ${writtenOn(c)}`),
          h("div", "ctext", c.text),
          h("div", "cbtns", toCommits(sel)));
      })));
  }
  if (!ALL.length) main.append(h("div", "summary pending", LENS.size ? "the selected commits undo each other, so together they change nothing"
                                                                     : "no changes in the sources yet. The page regenerates when they appear"));
  VIEW.sources.forEach((s, si) => {
    const sAdds = s.files.reduce((n, f) => n + f.adds, 0), sDels = s.files.reduce((n, f) => n + f.dels, 0);
    if (s.run) {
      side.append(h("div", "src", rootCopy(s, s.name), h("span", "mono", s.detail)), buildTree(s.files, si));
      main.append(h("div", "src-hdr", h("h2", { cls: "mono" }, rootCopy(s, s.name)), h("span", "dim", s.run.length > 1 ? `${s.run.length} commits, as one diff` : s.label),
        churnBar(sAdds, sDels), plusMinus(sAdds, sDels)));
      main.append(runMessage(s.run));
      for (const f of s.files) main.append(fileCard({ s, si, f }));
      return;
    }
    side.append(h("div", "src", rootCopy(s, s.label), h("span", "mono", rangeCopy(s))));
    side.append(buildTree(s.files.filter(changed), si));
    const untouched = s.files.filter(f => !changed(f));
    if (untouched.length) {
      side.append(h("div", { cls: "src", title: "files the diff does not touch, shown because an agent note points at them" }, "untouched · noted"));
      side.append(buildTree(untouched, si));
    }
    main.append(h("div", "src-hdr", h("h2", null, rootCopy(s, s.label)), h("span", "dim mono", rangeCopy(s)),
      churnBar(sAdds, sDels), plusMinus(sAdds, sDels),
      s.commits ? h("span", "dim", `${s.commits.length} commits`) : null));
    for (const f of s.files) main.append(fileCard({ s, si, f }));
  });
  app.append(h("div", "layout", side, main));
  placeWhole();
  document.body.classList.toggle("wrap", S.wrap);
  drawBar();
}
/* the bar is one row: while its controls do not fit beside a readable title, the lowest-ranked one left folds behind ⋯ */
function fitTop() {
  const top = document.querySelector(".top");
  if (!top) return;   // the window resized before the page is drawn
  const ranked = [...top.querySelectorAll("[data-fold]")].sort((a, b) => a.dataset.fold - b.dataset.fold);
  const more = top.classList.contains("more");
  top.classList.remove("compact", "more");
  ranked.forEach(el => el.classList.remove("folded"));
  const over = () => top.scrollWidth > top.clientWidth;
  if (!over()) return;
  top.classList.add("compact");   // shows ⋯, which needs its own room
  for (const el of ranked) {
    el.classList.add("folded");
    if (!over()) break;
  }
  if (more) toggleMore(true);
}
/* opens or closes the rows under the bar that hold the folded controls */
function toggleMore(open) {
  open = document.querySelector(".top").classList.toggle("more", open);
  document.getElementById("more-btn").classList.toggle("on", open);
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
  document.getElementById("app").replaceChildren();
  render();
  toggleSide(!document.body.classList.contains("no-side"));
  if (document.getElementById("filter").value) applyFilter();
  scrollTo(0, 0);
  spySoon();
}
/* the banner at the top of a lens: what it shows, and a button back to the full diff */
function lensBar() {
  const n = LENS.size;
  return h("div", "lensbar",
    h("span", null, h("b", null, `${n} of ${COMMITS} commit${COMMITS === 1 ? "" : "s"} selected.`),
      ` Below are only ${n === 1 ? "its" : "their"} changes. A comment written here shows on its file in the full diff too; the agent's notes on the full diff stay there.`),
    button("", "back", "full diff", "back to every change (H)", () => setLens(new Set())));
}
/* a run's commit messages, the way git show heads its diff: one commit in full, several by subject */
function runMessage(run) {
  if (run.length === 1) {
    const c = run[0];
    return h("div", "src-msg", h("div", "subj", c.subject),
      c.author ? h("div", "dim mono", `${c.author} · ${c.date.replace("T", " ").slice(0, 16)}`) : null,
      c.body ? h("div", "body", c.body) : null);
  }
  return h("div", "src-msg", run.map(c => {
    const line = h("div", "line" + (c.body ? " has-body" : ""), h("span", "fold"), h("span", "mono dim", c.short + "  "), h("span", "t", c.subject));
    if (!c.body) return line;
    const item = h("div", "item", line, h("div", "body", c.body));
    line.addEventListener("click", () => item.classList.toggle("open"));
    return item;
  }));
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
  for (const [key, card] of CARDS) rebuildBody(card);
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
  if (!draft) return;
  ensureRendered(draft.ref.fileKey);
  const existing = draft.existingId ? S.comments.find(c => c.id === draft.existingId) : null;
  if (draft.existingId && !existing) toast(`C${draft.existingId} was deleted in another tab; what you are typing goes on as a new comment`);
  openCommentEditor(draft.ref, existing, draft.text);
  const ta = document.querySelector(".cbox[data-editing] textarea");
  if (!ta) return;
  ta.setSelectionRange(...draft.caret);
  if (!draft.focused) ta.blur();
}
/* the summary is written after the page opens, so it arrives into a slot held for it
   here rather than delaying the whole page behind a model call */
const ASKED = "dv-summary-asked:" + DATA.key;   // when this tab asked for one: a rebuild can reload the page while the summary it asked for is written
function awaitSummary(box) {
  box.className = "summary pending";
  box.textContent = "writing a summary…";
  const deadline = (+sessionStorage.getItem(ASKED) || Date.now()) + 900000;   // when generate_summary gives up
  const poll = setInterval(async () => {
    if (Date.now() > deadline) { clearInterval(poll); sessionStorage.removeItem(ASKED); noSummary(box, "none came within fifteen minutes"); return; }
    const sidecar = await fetchBeside(".summary.json");
    if (!sidecar) return;   // not written yet
    clearInterval(poll);
    sessionStorage.removeItem(ASKED);
    const { summary, error } = sidecar;
    if (summary) {
      DATA.summary = summary;
      box.className = "summary";
      box.innerHTML = mdInline(summary);
      if (error) toast("summary not rewritten: " + error);   // the old paragraph came back with the reason
      offerRewrite(box);
    } else if (error) {
      box.textContent = "No summary: " + error;
      offerRewrite(box);
    } else {
      box.remove();
    }
  }, 1500);
}
/* a page with no summary offers one, dismissable for the life of the tab: its watcher writes it, or the hub that serves it */
function noSummary(box, why = "") {
  box.className = "summary pending";
  box.replaceChildren(why ? `No summary: ${why}.` : "No summary yet.",
    button("", "edit", "write one", "a model reads the diff and says in a paragraph what it does", () => requestSummary(box)),
    dismiss(() => { sessionStorage.setItem("dv-summary-declined:" + DATA.key, "1"); box.remove(); }));
}
/* a failure, once its sidecar is there to say why, shows that; so does a page loaded after it */
async function offerSummary(box) {
  const sidecar = await fetchBeside(".summary.json");
  if (!sidecar?.error && !sidecar?.summary) { noSummary(box); return; }
  box.className = "summary";
  if (sidecar.summary) box.innerHTML = mdInline(DATA.summary = sidecar.summary);
  else box.textContent = "No summary: " + sidecar.error;
  offerRewrite(box);
}
async function requestSummary(box) {
  try {
    const answer = await fetch(location.pathname + ".summary.json", { method: "POST" });
    if (!answer.ok) { noSummary(box, await answer.text()); return; }
  } catch (e) { noSummary(box, "the container hub did not answer"); return; }
  sessionStorage.setItem(ASKED, Date.now());
  awaitSummary(box);
}
/* only --watch has sources to rerun, and only while its watcher runs */
async function watched() {
  return FROM_WATCH && !!(await fetchBeside(".watch.json"))?.alive;
}
/* a watched page keeps its first summary for the life of the watch; the ↻ says how far the diff
   has moved since it was written, and asks the watcher for a new one. A summary that failed is
   tried again by the hub where no watcher runs */
async function offerRewrite(box) {
  const sidecar = await fetchBeside(".summary.json");
  if (!sidecar) return;                       // a summary given by hand: nothing to compare against
  if (sidecar.summary && !(await watched())) return;
  const written = sidecar.for;
  if (!written || sidecar.summary && !DATA.size) return;
  const moved = sidecar.summary && Math.abs(DATA.size.adds - written.adds) + Math.abs(DATA.size.dels - written.dels);
  const at = new Date(written.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const title = !sidecar.summary ? "no summary was written. Click to try again."
    : moved ? `written ${at} for +${written.adds} −${written.dels}; the diff is now +${DATA.size.adds} −${DATA.size.dels}. Click to rewrite it for the diff as it is.`
    : `written ${at} for this diff. Click to rewrite it.`;
  const btn = h("button", { cls: "rewrite" + (moved || !sidecar.summary ? " stale" : ""), title,
    "aria-label": "write the summary again", onclick: () => requestSummary(box) }, icon("again"));
  box.append(btn);
}
/* breaks keeps a single newline a line break, for text written as lines rather than as paragraphs */
const mdSpans = s => esc(s).trim()
  .replace(/`([^`]+)`/g, "<code>$1</code>")
  .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
  .replace(/(^|\s)\*([^*\n]+)\*(?=[\s.,;:)]|$)/g, "$1<i>$2</i>");
function mdInline(s, breaks = false) {
  return "<p>" + mdSpans(s).replace(/\n{2,}/g, "</p><p>").replace(/\n/g, breaks ? "<br>" : " ") + "</p>";
}
/* a notes file's own text: its headings, tables and code blocks, and the rest as mdInline has it */
const MD_BLOCK = /^(`{3,})[^`\n]*\n([\s\S]*?)\n?^\1`* *$|^(#{1,6}) +(.+?)(?: +#+)? *$|^(\|.*)\n\|[ :|-]+$((?:\n\|.*)*)/gm;
function mdBlocks(text) {
  const row = (line, cell) => "<tr>" + line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/)
    .map(c => `<${cell}>${mdSpans(c.replaceAll("\\|", "|"))}</${cell}>`).join("") + "</tr>";
  const out = [];
  let at = 0;
  const words = to => { const s = text.slice(at, to); if (s.trim()) out.push(mdInline(s, true)); };
  for (const m of text.matchAll(MD_BLOCK)) {
    const [all, fence, code, marks, heading, head, rows] = m;
    words(m.index);
    at = m.index + all.length;
    if (fence) out.push(`<pre>${esc(code)}</pre>`);
    else if (marks) { const h = `h${Math.min(marks.length + 2, 5)}`; out.push(`<${h}>${mdSpans(heading)}</${h}>`); }
    else out.push(`<div class="table"><table><thead>${row(head, "th")}</thead><tbody>${rows.split("\n").slice(1).map(r => row(r, "td")).join("")}</tbody></table></div>`);
  }
  words();
  return out.join("");
}
const READY = loadState().then(() => { if (S.expand.size || lensFromHash().size) return unpacked(); });   // what a reload comes back to
READY.then(() => {
  applyStoredExpand();
  const lens = lensFromHash();   // a reload, --watch's included, comes back to the same lens
  if (lens.size) useLens(lens);
  renderBar();
  render();
  toggleSide(!SIDE_OVER.matches);
  renderHistory();
  wireJump();
  pageKeys(KEYS, "diffview");
  drawBar();   // the ? button takes its room
  if (sessionStorage.getItem("dv-history:" + DATA.key)) toggleHistory(true);
  spySoon();
  if (UNSAVED) persist();   // the local copy held a write the file never got: land it, merged with whatever the file gained meanwhile
});

/* ================= served pages: following the file, and watch mode's live reload ================= */
/* file bodies render lazily, so the browser restores a reload into a page that is not
   built yet and lands at the wrong place; carry the offset across ourselves instead, under the page's own
   key, since every page a container view shows shares one tab's sessionStorage */
const SCROLL_KEY = "dv-scroll:" + DATA.key;
addEventListener("pagehide", () => sessionStorage.setItem(SCROLL_KEY, scrollY));
const savedScroll = sessionStorage.getItem(SCROLL_KEY);
if (savedScroll != null) {
  sessionStorage.removeItem(SCROLL_KEY);
  requestAnimationFrame(() => scrollTo(0, +savedScroll));
}
/* the hub tells a served page of each save to its state file and, for a page --watch rebuilds, of each change to
   the record its watcher keeps beside it, naming the build it wrote last and whether it still runs (hearHub). The
   page also looks at once when it comes to the front */
READY.then(() => {
  if (!SERVED) return;
  addEventListener("focus", follow);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") follow(); });
  addEventListener("storage", e => { if (e.key === READING_KEY) syncReading(); });   // another tab of this browser changed the reading marks
  if (FROM_WATCH) lookAtWatch();   // a build written between this page's load and its first event
  hearHub(ev => {
    if (ev.type === "code") return onCode(ev);
    const missed = ev.type === "again" || ev.type === "reached";   // the stream was down
    if (!missed && (ev.type !== "page" || decodeURIComponent(ev.url) !== decodeURIComponent(location.pathname))) return;
    if (missed || ev.saved) follow();
    if (FROM_WATCH && missed) lookAtWatch();
    if (FROM_WATCH && ev.watch) onWatch(ev.watch);
  });
});
const BASE = location.pathname.match(/^\/h\/[^/]+/)?.[0] ?? "";   // a page of a host this hub relays: its hub's streams, relayed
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
    stream.onmessage = (e) => {   // a relayed host's hub names its pages as its own, under no /h/<host>
      const ev = JSON.parse(e.data);
      tell(ev.url ? { ...ev, url: BASE + ev.url } : ev);
    };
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
function onWatch(watch) {
  watcherStopped(!watch.alive, watch);
  if (!watch.alive || !watch.g || watch.g === DATA.generated) return;   // against THIS page's build, no baseline races
  NEWER_WAITS = true;
  reloadWhenFree();
}
/* the hub opens each stream by naming the version of the template it renders this page with now; it differs from the
   one this page runs once diffview.html changed. One a hub tab passes on names the hub it came from, which this page
   heeds only if it is the one serving it */
const CODE = document.querySelector('meta[name="diffview-code"]').content;
function onCode(ev) {
  if ((ev.base ?? BASE) !== BASE || !ev.diffview || ev.diffview === CODE) return;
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
  return !!(document.querySelector(".cbox[data-editing]") || LINE || RETRY);
}
window.reloadWouldLose = reloadWouldLose;
let watcherBarDismissed = false;
function watcherStopped(stopped, watch) {
  const bar = document.querySelector(".watchgone");
  if (!stopped) { bar?.remove(); watcherBarDismissed = false; return; }
  if (bar || watcherBarDismissed) return;
  // a removed worktree ended the watch for good, and the command would only fail on it
  const note = h("div", "readonly watchgone",
    h("strong", null, "not following its sources."),
    ...(watch.gone ? [" A repo this page was read from has been removed, so this page is final; comments still save."]
      : [" The diffview watcher that rebuilt this page has stopped; comments still save. Start it again with ",
         h("code", null, DATA.restart), copyButton(DATA.restart), " and the page catches up."]),
    dismiss(() => { watcherBarDismissed = true; note.remove(); }));
  document.querySelector(".top").after(note);
}
