// @ts-nocheck: the script as it stood in container-hub.html, untyped; what is cut out of it into a module of its own is checked.
// The layout is not edited step by step: every change rebuilds it from the hub's state (units, members, closes,
// statuses), keeping the arrangement the user left each unit in and the framing they are in, so a reload shows the
// same thing.
// A key's effect is applied to that state here at once, and the hub's answer confirms it.
import { createWorkspace, createDocument, layout as L } from "__TRELLIS__/index.js";
import * as Hosts from "./hosts.ts";
import { keyOf, peerOf } from "./hosts.ts";
import * as Rail from "./rail.ts";
import { keepsPin, projectOf, SORTS, VIEW } from "./rail.ts";
import { merged, NOT_READ, visitedAt, withNumbers } from "./reading.ts";

const RESTART = "__RESTART__"; // the hub writes in the command that brings it back
const CODE = "__CODE__"; // the version of the code this tab runs, as the hub names it (newCode)
const $ = (id) => document.getElementById(id);
// What lets this tab type into a session. The pages it shows share its origin, so the token leaves the document
// before any page is framed, and the fetch that sends it is the browser's own, taken before a page could wrap the
// tab's. A page that sets out to script this tab still can: only another origin for the pages would stop it.
const TOKEN = (() => { const m = document.querySelector('meta[name="hub-token"]'); m?.remove(); return m?.content ?? ""; })();
const hubFetch = window.fetch.bind(window);

// ---- hosts: this hub's own, and the peers it relays at /h/<host>/ (container-hub's docstring)

// Every request about a unit goes to the hub of the host its session runs on, with the unit and the addresses as that hub spells them.
let home = ""; // this hub's host
let peers = []; // the hosts it relays
const peerReads = new Map(); // each peer's index as the tab last read it
const peerStreams = new Map(); // each peer's event stream
// The tab's streams of the hub's events, which every hub tab of this browser shares (container-hub-streams.js says
// why), a browser with no shared worker giving each tab a worker of its own: each hears what an EventSource of the
// tab's own would. A tab running other code shares no worker with this one.
const streamsURL = `/static/streams.js?${CODE}`;
const streamsPort = window.SharedWorker ? new SharedWorker(streamsURL).port : new Worker(streamsURL);
const followed = new Map(); // each stream the tab follows, by its url
streamsPort.onmessage = ({ data }) => {
  const stream = followed.get(data.url);
  stream.readyState = data.state;
  stream["on" + data.kind]?.({ data: data.data });
};
addEventListener("pagehide", (e) => e.persisted || streamsPort.postMessage({ bye: true }));
function hubStream(url) {
  const stream = { readyState: EventSource.CONNECTING, onopen: null, onerror: null, onmessage: null };
  followed.set(url, stream);
  streamsPort.postMessage({ follow: url });
  return stream;
}
const net = () => ({ home, peers, origin: location.origin });
const hostOf = (U) => Hosts.hostOf(net(), U);
const keyIn = (host, key) => Hosts.keyIn(net(), host, key);
const base = (host) => Hosts.base(net(), host);
const hostIn = (url) => Hosts.hostIn(net(), url);
const under = (host, url) => Hosts.under(net(), host, url);
const toHost = (host, url) => Hosts.toHost(net(), host, url);
const hosted = (host, u) => Hosts.hosted(net(), host, u);
const outgoing = (body) => Hosts.outgoing(net(), body);
// The hosts that do not answer, each with when it was last read (null where it never was), by the last reads, and
// whether it is there but too slow to answer, which the relay tells from a host that is gone.
const unanswered = () => (read.hosts ?? []).filter((h) => h.unreachable);
// Those the tab says so of: a peer it has not read yet is on its way for PEER_WAIT, and only then counts as not answering.
const PEER_WAIT = 1500;
const late = new Set();
const silentHosts = () => unanswered().filter((h) => peerReads.has(h.host) || late.has(h.host));
const silent = (host, slow) => `${host} ${slow ? "answers too slowly" : "does not answer"}`;
const notAnswering = (host, { at, slow }) => `${silent(host, slow)}${at ? `; as read at ${dayClock(at * 1000)}` : ""}`;

let ws = null;
let codeDue = false; // a tab that runs other code than the hub serves now; read by mayReloadTab, which a change the hub answers while the tab first reads it calls
let read = { units: [], usage: [] }; // the hub's last index (/api/hub), every account's units in it
let ownRead = null; // this hub's own part of it, as /api/hub answered it, the numbers told since laid over it
const details = new Map(); // /api/u/<key> of each unit the tab lays out: its pages and members, which the index leaves out
let state = { units: [], members: [] }; // those answers as the tab shows them: the shown accounts', with the user's changes
// The unit you are in, by its session, so a reorder of the rail never moves you; null on the homepage. An address
// at a unit (/u/<key>, the Stop hook's link) puts you there.
const asked = location.pathname.startsWith("/u/") ? decodeURIComponent(location.pathname.slice(3)) : null;
let current = asked ?? localStorage.getItem("hub:current") ?? null;
// The accounts hidden from the rail, by their directories: this browser profile's alone. An account the hub comes to know
// later shows until it is hidden.
const hiddenAccounts = new Set(JSON.parse(localStorage.getItem("hub:accounts:hidden") || "[]"));
let boardOpen = localStorage.getItem("hub:board") === "1";
let endedUnfolded = false;
// The board opens over the whole workspace, as a maximized window does; a drag moves it until it closes.
const BOARD_WHOLE = { x: 0, y: 0, w: 1, h: 1 };
let boardRect = BOARD_WHOLE;
let handed = null; // a board handed to the hub, {url, unit}: shown until you go to another unit
const log = [];
const note = (line) => {
  log.unshift(`${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })} ${line}`);
  log.length = Math.min(log.length, 4);
  $("log").textContent = log.join("\n");
};
const now = () => Date.now() / 1000;
// At phone width, or on a phone turned on its side, the tab shows one screen at a time (see "at phone width" below).
const PHONE = matchMedia("(max-width: 640px), (pointer: coarse) and (max-height: 500px)");
const phone = () => PHONE.matches;
// At phone width a touch screen's enter makes a new line, and the box sends by its ↑; a keyboard's enter sends at any
// width, and a tablet's in the desk's layout, which has no ↑.
const TOUCH = matchMedia("(pointer: coarse)");
const enterSends = () => !(phone() && TOUCH.matches);
document.body.classList.toggle("phone", phone()); // before the first read of the hub, so a phone never draws the desk's layout

// ---- the hub's state, with the user's own changes laid over it until the hub has them

// A change made here waits on the hub. It stays laid over every state read until a read that started after
// the hub answered it, which holds it already. One the hub never got is sent again once the hub is back; one
// it refused goes with the next read.
const pending = new Set();
function local(change, what, body, then = null) {
  const p = { change, what, body, then, answered: null, unsent: false };
  pending.add(p);
  change(state);
  renumber(state);
  send(p);
}
// What this browser's hub tabs ask of a peer goes one request at a time of each `kind`: a "read", which the relay gives up
// within seconds, a "change" or a "page", which it waits on for minutes. A browser opens at most six connections to one
// HTTP/1.1 origin, for all its tabs, and those a peer that answers none holds are lost to this host. Beside the three go
// this hub's event stream and the peer's, which leaves this host one. A page on an insecure origin has no locks, and each
// tab there waits on its own.
const lanes = new Map();
function alone(kind, host, act) {
  if (!host || host === home) return act();
  const lane = `hub:${kind}:${host}`;
  if (navigator.locks) return navigator.locks.request(lane, act);
  const turn = (lanes.get(lane) ?? Promise.resolve()).then(act);
  lanes.set(lane, turn.catch(() => {}));
  return turn;
}
const ask = (host, url, how) => alone(how ? "change" : "read", host, () => fetch(url, how));
// One after another to each host: a hub takes each request on a thread of its own, so a close and the reopen right after
// it sent at once could land the other way round, and the hub would keep the page closed.
const turns = new Map(); // host -> the last request in turn there
let sending = Promise.resolve(); // the last to every host
function inTurn(host, act) {
  const turn = (turns.get(host) ?? Promise.resolve()).then(act);
  turns.set(host, turn);
  sending = Promise.all(turns.values());
  return turn;
}
function send(p) {
  p.unsent = false;
  inTurn(hostOf(p.body.unit), () => ask(hostOf(p.body.unit), `${base(hostOf(p.body.unit))}/api/${p.what}`, { method: "POST",
    headers: { "Content-Type": "application/json", "X-Hub-Token": TOKEN }, body: JSON.stringify(outgoing(p.body)) })
    .then(async (r) => {
      if (!r.ok) note(`the hub refused ${p.what} (${r.status})`);
      else if (p.then) p.then(await r.json().catch(() => ({})));
      p.answered = performance.now();
      mayReloadTab();
    }, () => {
      p.unsent = true;
      note(`the hub did not get ${p.what}; it is sent again when the hub is back`);
    }));
}

// A host's index, then the details of its units laid out that the tab does not hold as the index has them (due). True
// where the hub answered. Of this hub's own units it waits for the one you are in, those `changed` names and those a
// change made here waits on; the others come after it (fill). A host is read on its own, so what this one answers waits
// on no other, and one read at a time: one asked for meanwhile starts once that is done, for all who asked.
const readers = new Map(); // peer, null for this hub's own host -> { again: units to read again, last: its last read, next: the one that waits, indexed: the turn its index last answered at }
let turn = 0; // orders the indexes' answers and the asks for details, which a clock could give one time
function refresh(changed = [], host = home) {
  const peer = host === home ? null : host;
  if (!readers.has(peer)) readers.set(peer, { again: new Set(), last: Promise.resolve(), next: null, indexed: 0 });
  const r = readers.get(peer);
  for (const U of changed) r.again.add(U);
  if (r.next) return r.next;
  const start = () => { r.next = null; return readHost(peer, r); };
  r.last = r.last.then(start, start);
  return r.next = r.last.then((done) => done.newer ?? done);
}
async function readHost(peer, r) {
  const started = performance.now(), again = new Set(r.again); // what is named from here on, this index may not have
  r.again.clear();
  if (!(await (peer ? peerIndex(peer) : ownIndex()))) return again.forEach((U) => r.again.add(U)), false;
  r.indexed = ++turn;
  const answered = [...pending].filter((p) => p.answered !== null && p.answered < started && peerOf(p.body.unit) === peer);
  for (const p of answered) again.add(p.body.unit);
  merge();
  if (peer) draw();
  if (!(await hold(peer, again))) return { newer: r.next }; // for who asked; awaited here, it would wait on this read
  for (const p of answered) pending.delete(p);
  derive();
  if (peer) settled.add(peer);
  for (const k of Object.keys(localStorage)) {
    const [, kind, U] = k.match(/^hub:(panes|draft):(.*)$/s) ?? [];
    // a host that does not answer, or has not yet, keeps what was kept of its units
    if (kind && !read.units.some((u) => u.unit === U) && !unanswered().some((h) => h.host === hostOf(U))) localStorage.removeItem(k);
  }
  if (peer) draw();
  else {
    if (ws) begin(); // the tab's first read found the hub restarting: it starts on the first that answers
    // what a host that does not answer shows is this hub's to say, from what it keeps and copied of it
    for (const { host } of unanswered()) if (peerReads.has(host)) refresh([], host);
    fill();
  }
  return true;
}
const settled = new Set(); // the peers read whole once
const merge = () => { read = merged(net(), ownRead, peers.map((host) => [host, heldOf(host)])); derive(); };
// What a peer's read brought, which nobody waits on.
const draw = () => {
  if (!ws) return;
  begun ? apply() : begin();
  loadShown(); // the pages held back while it did not answer
};

// This hub's own index learns the peers it relays, whose streams the tab then listens to.
async function ownIndex() {
  const since = tellings;
  let own;
  try {
    const r = await fetch("/api/hub");
    if (!r.ok) return note(`the hub could not read its units (${r.status})`), false;
    own = await r.json();
  } catch {
    return false; // the hub is down: the status line says so, and the tab reads again once it is back
  }
  ownRead = withTold(null, own, since);
  home = own.host ?? "";
  peers = own.peers ?? [];
  for (const host of peers) if (!peerStreams.has(host)) {
    listenTo(host);
    refresh([], host);
    setTimeout(() => { if (!peerReads.has(host)) { late.add(host); draw(); } }, PEER_WAIT);
  }
  return true;
}
// A peer's index as its relay answers it: live, or as last read and marked unreachable.
async function peerIndex(host) {
  const since = tellings;
  try {
    const r = await ask(host, `${base(host)}/api/hub`), got = await r.json();
    peerReads.set(host, r.ok ? withTold(host, got, since) : { units: [], usage: [], unreachable: got.unreachable ?? { at: null, why: got.error } });
    return true;
  } catch {
    return false; // this hub is down: the status line says so
  }
}
const answers = (index) => (!index.unreachable ? "yes" : index.unreachable.slow ? "slowly" : "no");
const heldOf = (host) => peerReads.get(host) ?? NOT_READ;

// What a numbers event or a visit changed, told by the hub's stream (null) or a peer's, laid over the index the tab
// holds of that host, with no read: a numbers event carries the usage and each unit's row of them whole, a visit the
// time the unit was visited at, whose row the tab works out as the hub does. The numbers a stream told last are kept,
// for a read of its host that started before they were told and answered after, which holds the ones they replaced.
const told = new Map();
let tellings = 0;
const withTold = (stream, index, since) => (told.get(stream)?.at > since && !index.unreachable ? withNumbers(index, told.get(stream).ev) : index);
function layOver(stream, ev) {
  if (ev.type === "numbers") told.set(stream, { ev, at: ++tellings });
  // the hub holds this tab's own visits of the unit now: laid over every derive, an old one would hide what came since
  else for (const p of pending) if (p.what === "visit" && p.body.unit === ev.unit) pending.delete(p);
  const index = stream === null ? ownRead : peerReads.get(stream);
  if (!ownRead || !index || index.unreachable) return; // a read under way holds it, the numbers laid over what it reads
  const key = keyOf(ev.unit);
  const changed = ev.type === "numbers" ? withNumbers(index, ev)
    : { ...index, units: index.units.map((u) => (u.unit === key ? { ...u, ...visitedAt(u, ev.visited) } : u)) };
  if (stream === null) ownRead = changed;
  else peerReads.set(stream, changed);
  merge();
  render();
}
// The details of a unit, asked of its host unless they are on their way.
const asks = new Map(); // unit -> { at: the turn its details were last asked for at, done: that ask, null once it is answered }
function detail(U) {
  if (asks.get(U)?.done) return asks.get(U).done;
  const mine = { at: ++turn, done: null };
  asks.set(U, mine);
  return mine.done = (async () => {
    try {
      const r = await ask(hostOf(U), `${base(hostOf(U))}/api/u/${encodeURIComponent(keyOf(U))}`);
      if (r.ok) details.set(U, hosted(hostOf(U), await r.json()));
      else details.delete(U); // gone since the index was read
    } catch {} // the hub is down: held as it was, and read again once it is back
    mine.done = null;
  })();
}
// Whether the tab lacks a unit's details as its host's index has them: it holds none, or others than the index names (a
// hub of another version names none, and `again` says which changed), or what was kept from before the host answered.
// Those asked for since that index are as new as it, and a unit that left the tab meanwhile lacks none.
function due(U, again = new Set()) {
  const held = details.get(U), u = unit(U);
  if (!u || asks.get(U)?.at > readers.get(peerOf(U)).indexed) return false;
  return !held || held.digest !== u.digest || (!u.digest && again.has(U)) || !!(held.unreachable && !u.unreachable);
}
async function bring(U, again) {
  await asks.get(U)?.done;
  if (due(U, again)) await detail(U);
}
const laidOutOf = (peer) => laidOut().map((u) => u.unit).filter((U) => peerOf(U) === peer).sort((a, b) => (b === current) - (a === current));

// The details a read of a host waits for; those of units no longer laid out are let go. A peer's are all that are due,
// one after another (alone), the unit you are in first, each drawn as it comes. False where a newer read of the peer
// cut it short, which is told what this one left.
async function hold(peer, again) {
  const r = readers.get(peer), mine = laidOutOf(peer), wanted = mine.filter((U) => due(U, again));
  for (const U of details.keys()) if (peerOf(U) === peer && !mine.includes(U)) details.delete(U);
  if (!peer) return await Promise.all(wanted.filter((U) => U === current || again.has(U)).map((U) => bring(U, again))), true;
  while (wanted.length) {
    await bring(wanted.shift(), again);
    derive();
    draw();
    if (r.next && wanted.length) return wanted.forEach((U) => r.again.add(U)), false; // each read brings one, however fast its events come
  }
  return true;
}

// The rest of this host's details, one after another, which leaves the browser's connections to what you do meanwhile,
// and drawn together, the layout built once for them all.
let filling = false;
async function fill() {
  const next = () => laidOutOf(null).find((U) => due(U));
  if (filling || !next()) return;
  filling = true;
  for (let U; (U = next());) await bring(U);
  filling = false;
  derive();
  draw();
}

// The state from the hub's last answers: a hidden account's units leave it, and with them its pages, its numbers
// and its place in the search. The index goes over the details, which are read only when they change.
function derive() {
  if (read.units.some((u) => u.unit === foundUnit)) foundUnit = null; // a unit now, resumed or a page opened in it
  const sought = foundUnit && details.get(foundUnit);
  const units = [...read.units, ...(sought ? [{ ...sought, number: null, found: true }] : [])]
    .filter((u) => !hiddenAccounts.has(u.account)).map((u) => ({ ...details.get(u.unit), ...u }));
  // every unit's members in one list, each knowing its unit, which is what the layout and the keys walk
  state = { ...read, units, members: units.flatMap((u) => (u.members ?? []).map((m) => ({ ...m, id: vid(u.unit, m.id), mid: m.id, group: u.unit }))) };
  for (const p of pending) p.change(state);
  renumber(state);
  // a turn record written in the unit you are in is one you see as it lands; unvisited, it would number the unit 1
  if (unit(current)?.needs_you?.unseen && !unit(current).unreachable) visit(current);
  // the unit you are in gone (its tree retired, its pages deleted, its account hidden): the homepage
  if (begun && current && !unit(current)) enter(null); // before, begin() says why
}

// Every account the hub knows: those the statusline has numbers of, and those a unit's session runs under.
const accounts = () => [...new Set([...(read.usage ?? []).map((a) => a.account), ...read.units.map((u) => u.account).filter(Boolean)])].sort();
function toggleAccount(account) {
  if (!hiddenAccounts.delete(account)) hiddenAccounts.add(account);
  localStorage.setItem("hub:accounts:hidden", JSON.stringify([...hiddenAccounts]));
  derive();
  apply();
}

// A dismissal or a pin made here moves its unit before the hub answers.
const renumber = (s) => { s.units = Rail.ordered(s.units, railView); };
// This browser profile's own.
let railView = Rail.viewFrom(localStorage.getItem("hub:rail-view"));
const viewGroup = (u) => Rail.viewGroup(railView, u);
const viewChanged = () => Rail.viewChanged(railView);
function setView(change) {
  railView = { ...railView, ...change };
  localStorage.setItem("hub:rail-view", JSON.stringify(railView));
  renumber(state);
  apply();
}

const unit = (key) => state.units.find((u) => u.unit === key);
// A page two orchestrators opened is a member of each unit under one id; in the layout, where a view's id is
// unique, it is a view of each.
const vid = (U, mid) => `${U}~${mid}`;
const numbered = () => state.units.filter((u) => u.number);
const shown = (m) => !m.closed;
const fresh = (u) => Rail.fresh(u, current);
const needs = (u) => Rail.needs(u, current);
// A session's `job run --tty` job that waits on what you type into it, in words: where its status line goes, on the rail.
const waitsWords = (u) => `job ${u.tty_job.job} waits for you: ${u.tty_job.command}`;
const saidLine = (u) => (u.tty_job ? waitsWords(u) : u.status_line);
// A session's running jobs, runs and watchers apart (container-hub's docstring defines both).
const runs = (u) => (u?.background ?? []).filter((r) => !r.watcher);
const watchers = (u) => (u?.background ?? []).filter((r) => r.watcher);
// Why a session's jobs could not be read, in words, which leaves those above as last read; null where they were.
const unreadJobs = (u) => u?.jobs_unread && !u.unreachable ? `its jobs could not be read, so it may wait on one that does not show: ${u.jobs_unread}` : null;
// A page is named by its artefact; the unit already says which ticket it works on. A diff page's artefact is the
// ticket's diff, so it is named "review" or "diff" first, which a narrow tab keeps.
const shortTitle = (m) =>
  m.kind === "session" ? `session · ${unit(m.group)?.title ?? m.group}`
  : m.kind === "diff" ? `${diffLabel(m)} · ${m.ticket ?? m.title}`
  : m.title;
// What tells two orchestrators on one tree apart is the title; the tree and the repo say where it works.
const where = (u) => [u.tree, u.repo].filter(Boolean).join(" · ") || "no ticket";

// A ticket's diff pages: the review page an agent rendered reads "review", the render of the code ranges the ticket
// records (/diff?…) reads "diff".
const diffLabel = (a) => (toHost(hostIn(a.url), a.url).startsWith("/diff?") ? "diff" : "review");

// ---- the layout, rebuilt from the state

// The units in the layout: every numbered one, and the one you are in, numbered or not. They stack in the order they
// first appeared, so the rail reordering moves no page.
const laidOut = () => state.units.filter((u) => u.number || u.unit === current).sort((a, b) => a.first - b.first);

// A unit is two panes side by side, each a panel whose tabs are pages: its higher levels (concept and output) on the
// left, its code on the right. Its session page is in the session sidebar, never here. The board floats over
// everything when it is open.
const PANES = ["left", "right"];
const PANE_WEIGHT = { left: 1, right: 1.4 }; // a diffview lays out wide
const paneOf = (m) => (m.lane === "code" ? "right" : "left");

// The user's arrangement of a unit (panes resized, a page dragged beside another) is the unit's subtree of the
// document, kept in localStorage at every change with the pane each page was in. A rebuild starts from it: a page
// no longer shown leaves it, a page not in it goes to its pane's panel, and so does one an agent has put in a lane of
// the other pane since, unless it sits in a panel of the user's own.
const leaves = (n) => (n.kind === "panel" ? n.views : n.children.flatMap(leaves));
// The unit most of a subtree's pages are of, its own ids breaking a tie: a page dragged in from another unit does
// not take the subtree over.
function groupOf(doc, n) {
  const score = new Map();
  for (const v of leaves(n)) {
    const g = doc.views[v]?.params.group;
    if (g) score.set(g, (score.get(g) ?? (n.id === `g:${g}` || n.id.startsWith(`p:${g}:`) ? 0.5 : 0)) + 1);
  }
  return [...score].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}
const nodeOf = (doc, U) => (doc.root?.id === "root" ? doc.root.children : [doc.root]).find((n) => n && groupOf(doc, n) === U) ?? null;
const stored = (U) => { try { return JSON.parse(localStorage.getItem(`hub:panes:${U}`)); } catch { return null; } };
const arrangementIn = (doc, U) => {
  const n = nodeOf(doc, U);
  const own = n ? leaves(n).filter((v) => doc.views[v]?.params.group === U) : [];
  const tree = n && prune(n, (v) => own.includes(v));
  return tree && { tree, panes: Object.fromEntries(own.map((v) => [v, doc.views[v].params.pane])) };
};
function keep() {
  const doc = ws.getDocument();
  for (const u of laidOut()) {
    const kept = arrangementIn(doc, u.unit);
    if (kept) localStorage.setItem(`hub:panes:${u.unit}`, JSON.stringify(kept));
  }
}

// What is left of a tree holding only the views stays(view, panel) keeps: a panel with none goes, and a split of
// one child is that child.
function prune(n, stays) {
  if (n?.kind === "panel") {
    const views = n.views.filter((v) => stays(v, n));
    return views.length ? { ...n, views, selected: views.includes(n.selected) ? n.selected : views[0] } : null;
  }
  if (n?.kind !== "split") return null;
  const kids = n.children.map((c) => prune(c, stays));
  const children = kids.filter(Boolean);
  return children.length > 1 ? { ...n, children, weights: n.weights.filter((_, i) => kids[i]) } : children[0] ?? null;
}

// A column's place among the panes: its pane panel's, else that of the leftmost page's pane in it.
const paneRank = (n, paneAt) =>
  n.kind === "panel" && PANES.includes(n.id.split(":").pop()) ? PANES.indexOf(n.id.split(":").pop())
  : Math.min(...leaves(n).map((v) => PANES.indexOf(paneAt(v))));

// A page goes into its pane's panel. A pane without one gets one, among the unit's columns in pane order, as wide
// beside them as the pane is by default.
function place(tree, U, m, paneAt) {
  const pane = paneOf(m), id = `p:${U}:${pane}`;
  const find = (n) => (n.kind === "panel" ? (n.id === id ? n : null) : n.children.map(find).find(Boolean));
  const into = tree && find(tree);
  if (into) {
    into.views.push(m.id);
    return tree;
  }
  const panel = { kind: "panel", id, views: [m.id], selected: m.id };
  if (!tree) return panel;
  const row = tree.kind === "split" && tree.axis === "x" && tree.id === `g:${U}` ? tree
    : { kind: "split", id: `g:${U}`, axis: "x", children: [tree], weights: [PANE_WEIGHT[PANES[paneRank(tree, paneAt)]] ?? 1] };
  const sum = (xs) => xs.reduce((a, b) => a + b, 0);
  const scale = sum(row.weights) / sum(row.children.map((c) => PANE_WEIGHT[PANES[paneRank(c, paneAt)]] ?? 1));
  const rank = PANES.indexOf(pane);
  const at = row.children.findIndex((c) => paneRank(c, paneAt) > rank);
  const i = at < 0 ? row.children.length : at;
  row.children.splice(i, 0, panel);
  row.weights.splice(i, 0, PANE_WEIGHT[pane] * scale);
  return row;
}

function unitTree(U, ms, before) {
  const panes = new Map(ms.map((m) => [m.id, paneOf(m)]));
  const paneAt = (v) => panes.get(v);
  const kept = arrangementIn(before, U) ?? stored(U);
  const moved = (v, panel) => panel.id.startsWith(`p:${U}:`) && kept.panes?.[v] && kept.panes[v] !== panes.get(v);
  let tree = kept && prune(kept.tree, (v, panel) => panes.has(v) && !moved(v, panel));
  for (const m of ms) if (!tree || !leaves(tree).includes(m.id)) tree = place(tree, U, m, paneAt);
  return tree;
}

function spec(before, select) {
  const toSpec = (n, members) => n.kind === "split"
    ? L.split(n.axis, n.children.map((c) => toSpec(c, members)), { id: n.id, weights: n.weights })
    : L.panel({ id: n.id, selected: Math.max(0, n.views.indexOf(n.views.includes(select) ? select : n.selected)) },
      ...n.views.map((v) => members.get(v)).map((m) => L.view(m.lane === "code" ? "diff" : "page", {
        id: m.id, title: shortTitle(m), params: { url: m.url, group: m.group, ticket: m.ticket, kind: m.kind, pane: paneOf(m) },
      })));
  const rows = laidOut().map((u) => {
    const ms = state.members.filter((m) => m.group === u.unit && m.kind !== "session" && shown(m) && !m.tab)
      .sort((a, b) => a.first - b.first);
    const tree = unitTree(u.unit, ms, before);
    return tree && toSpec(tree, new Map(ms.map((m) => [m.id, m])));
  }).filter(Boolean);
  if (rows.length < 2) return rows[0] ?? null;
  const w = before.root?.id === "root" && before.root.weights.length === rows.length ? before.root.weights : undefined;
  return L.split("y", rows, { id: "root", weights: w });
}

// The unit a node of the document is in, a range of a split's children (what trellis frames siblings as) too.
function unitAt(id) {
  if (!id || id === "root") return null;
  if (id.startsWith("range:")) id = JSON.parse(id.slice(6))[0];
  const doc = ws.getDocument();
  const find = (n) => (!n ? null : n.id === id ? n : n.kind === "split" ? n.children.map(find).find(Boolean) : null);
  const n = find(doc.root);
  return n ? groupOf(doc, n) : null;
}

// Trellis hands the keyboard to a page a frame after focusing it, as going into a unit does (focusIn); a box on a
// sidebar that took the keyboard since takes it back after that frame, unless it gave it away itself (goFromSearch, endSearch).
let taking = null;
function takeKeyboard(box) {
  taking = box;
  box.focus();
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (taking === box && document.activeElement !== box && box.isConnected) box.focus();
    if (taking === box) taking = null;
  }));
}

// ---- the camera: the unit you are in, framed whole

let unitFramed = null; // what the camera framed for the unit last, to tell it from a framing of the user's
const panelsIn = (n) => (n.kind === "panel" ? [n] : n.children.flatMap(panelsIn));
// The panels the keys may send the keyboard to: one showing a page on another origin is left to a click, since the
// hub's keys do not reach into it, and could not take the keyboard back out.
const reachable = (n) => (n ? panelsIn(n).filter((p) => ws.view(p.selected)?.params.url.startsWith("/")) : []);
// The unit you are in has nothing open beside its session page, so the workspace would show another unit's pages.
const starting = () => !begun && !!peerOf(current); // the tab waits for the peer whose unit it starts in (begin)
const bare = () => !!unit(current) && !nodeOf(ws.getDocument(), current);
function frameCurrent() {
  const n = current && nodeOf(ws.getDocument(), current);
  if (!n) return false;
  ws.navigation.frame([n.id]);
  unitFramed = ws.navigation.framed;
  return true;
}

// The keyboard into the unit you went to: to the panel it was in where that is one of the unit's, else to the unit's
// first, else, with none open, to its session page.
function focusIn(U) {
  if (phone()) return; // the workspace is out of sight, and a session page focused would put nothing in sight
  const panels = reachable(nodeOf(ws.getDocument(), U)).map((p) => p.id);
  const was = ws.getSnapshot().focusedPanel;
  if (panels.length) ws.focus(panels.includes(was) ? was : panels[0]);
  else if (!SIDES.session.classList.contains("folded")) focusSession();
}

// The keyboard to the pane left or right of the one that has it, by where the unit's panes sit on the workspace; the
// session sidebar is left of them all. Trellis's focus moves the camera only to a pane out of sight.
function focusPane(step) {
  if (!unit(current)) return note("go into an orchestrator first (ctrl+alt+1…9)");
  restore(); // as tmux unzooms on a move to another pane
  const panes = reachable(nodeOf(ws.getDocument(), current)).map((p) => ({ id: p.id, r: panelElement(p.id)?.getBoundingClientRect() }))
    .filter((p) => p.r);
  const mid = (r) => ({ x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 });
  const from = sessionHasKeyboard() ? null : panes.find((p) => p.id === ws.getSnapshot().focusedPanel);
  if (!from) {
    // from the session page, or from no pane of the unit: right goes to the leftmost pane, left to the session page
    if (step < 0) return focusSession();
    const first = panes.sort((a, b) => mid(a.r).x - mid(b.r).x || mid(a.r).y - mid(b.r).y)[0];
    return first ? ws.focus(first.id) : note(`nothing of ${unit(current).title} is open beside its session page`);
  }
  const at = mid(from.r);
  const overlap = (r) => Math.max(0, Math.min(r.bottom, from.r.bottom) - Math.max(r.top, from.r.top));
  const next = panes.filter((p) => p !== from && (mid(p.r).x - at.x) * step > 1)
    .sort((a, b) => overlap(b.r) - overlap(a.r) || Math.abs(mid(a.r).x - at.x) - Math.abs(mid(b.r).x - at.x))[0];
  if (next) ws.focus(next.id);
  else if (step < 0) focusSession();
}
const panelElement = (id) => document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(id)}"]`);

// The board over the tab: one handed to the hub, else the tree's of the unit you are in, and on the homepage the
// first a unit has. A unit in no tracker has none. Its view's id is its address, so another tree's board loads anew.
const boardOf = () => handed?.url ?? (current ? unit(current)?.board : state.units.find((u) => u.board)?.board) ?? null;
const boardId = (url) => `board~${url}`;
// The unit whose tickets the board marks: the one you are in, else the one it was handed from, where it is that
// unit's tree's board.
const boardUnit = () => [current, handed?.unit].map(unit).find((u) => u?.board && u.board === boardOf()) ?? null;

// Rebuild the workspace from the state. The framing survives: the unit you are in stays framed whole, panes it gains
// or loses included; anything else keeps the panels it framed.
let applying = false;
let rebuilding = false; // the workspace tells of every page it mounts and every badge set: the tab is drawn once, at the end
function apply({ select } = {}) {
  const before = ws.getDocument();
  // a unit alone in the layout framed whole reads as no framing at all; a unit with nothing open had no framing, and
  // gets one with its first pane
  const onUnit = current && (ws.navigation.framed === unitFramed || !nodeOf(before, current));
  const wasFramed = ws.navigation.framed;
  const float = before.floating.find((f) => f.panel.id === "board-panel");
  if (float) boardRect = float.rect;
  const s = spec(before, select);
  const board = boardOf();
  const floating = boardOpen && board
    ? [{ panel: L.panel({ id: "board-panel" }, L.view("board", { id: boardId(board), title: "board", params: { url: board, kind: "board" } })),
         rect: boardRect, layer: "overlay" }]
    : [];
  const doc = s ? createDocument(s, { floating }) : { schema: 1, root: null, floating, hidden: [], views: {} };
  // News that leaves the layout as it is (most of it: a turn ending in some unit, a session going busy) builds
  // nothing anew: a new document would reframe the camera and lay every page out again, under the user's hands.
  const layout = (d) => JSON.stringify([d.root, d.floating, d.hidden, d.views]);
  if (layout(doc) === layout(before)) return render();
  doc.navigation = { ...before.navigation };
  // a page with the keyboard leaving the layout would take the keyboard out of the tab, where no focus() reaches it
  const active = document.activeElement?.closest?.("[data-trellis-content]")?.dataset.trellisContent;
  if (active && !doc.views[active]) document.activeElement.blur();
  // the camera still frames what it framed before, which may be a unit you just left; that is no move of yours
  rebuilding = true;
  try {
    applying = true;
    try { ws.setDocument(doc, { animate: false }); } finally { applying = false; }
    // The panel the camera framed went with the page closed in it, one trellis framed on its own (a click on a panel
    // too small to use): trellis frames the whole layout then, every unit's pages, while you are still in yours.
    const lost = !!wasFramed && !ws.navigation.framed;
    keep();
    labelTabs();
    for (const v of ws.views()) { // a new document drops the tabs' badges
      const z = figures.has(v.id) ? figures.get(v.id).scale() : zooms[v.params.url];
      ws.view(v.id)?.setBadge(z ? `${Math.round(z * 100)}%` : null);
    }
    if (leftMaximized()) restore();
    else if (onUnit || (current && lost)) frameCurrent();
  } finally { rebuilding = false; }
  render();
}

function frameUnit(U) {
  const known = unit(U);
  if (!known) return note(`no orchestrator ${U}`);
  enter(U);
  if (!known.number) apply(); // an ended or dismissed unit joins the layout while you are in it
  if (phone()) return showScreen("session");
  frameCurrent();
  focusIn(U);
}

// The previous or next unit on the rail, wrapping round; from outside the numbers, the first or the last.
function stepUnit(step) {
  const to = Rail.stepped(state.units, current, step);
  if (!to) return note("no orchestrator runs");
  frameUnit(to.unit);
}

// Entering or leaving a unit is what clears its "new": you saw what was there.
// You looked at a unit: what was new there is not.
const visit = (key, at = now()) => unit(key)?.unreachable || unit(key)?.found || local((s) => {
  const u = s.units.find((x) => x.unit === key);
  if (u) Object.assign(u, visitedAt(u, at));
}, "visit", { unit: key });

function enter(U) {
  if (U === current) return;
  if (!begun) { // before the tab could start in a peer's unit (begin)
    begun = true;
    if (asked) history.replaceState(null, "", "/");
  }
  restore(false); // whoever moves you frames where you go
  const board = boardOf();
  handed = null; // the board follows you to the unit's own tree
  if (current && unit(current)) visit(current);
  const left = current;
  current = U;
  if (U) localStorage.setItem("hub:current", U);
  else localStorage.removeItem("hub:current");
  if (foundUnit && foundUnit !== U) { foundUnit = null; derive(); } // a session no unit holds leaves the tab with you
  if (U) visit(U);
  loadShown();
  // the keyboard goes into the unit's pages once they are read, unless you moved it meanwhile: a late answer moves nothing
  const at = acted;
  const lacks = U && (!details.has(U) || due(U));
  if (lacks || (U && filling)) // read, they may still wait to be drawn (fill)
    (lacks && peerOf(U) ? refresh([], hostOf(U)) : bring(U)).then(() => { derive(); apply(); if (current === U && acted === at) focusIn(U); });
  // an unnumbered unit leaves the layout with you, and an open board is the new unit's tree's
  if ((left && !unit(left)?.number) || (boardOpen && boardOf() !== board)) apply();
  render();
}

function nextNewUnit() {
  const next = Rail.oldestNews(state.units, current);
  if (!next) return note("nothing new for any other orchestrator");
  frameUnit(next.unit);
}

// Set aside: out of the numbers, its session closed, until you bring it back, resume it, pin it or send it a prompt;
// you stay where you are. One with something still running is left running, said so, until ctrl+alt+d is pressed in
// it again within a few seconds, which closes it all the same.
let asideArmed = null; // {unit, until}
function setAside(U, aside) {
  const title = unit(U)?.title ?? U;
  asideArmed = null;
  local((s) => { const u = s.units.find((x) => x.unit === U); if (u) Object.assign(u, { dismissed: aside, unlisted: false }, aside && { pinned: null }); },
    aside ? "dismiss" : "recall", { unit: U }, aside && ((a) => asideSaid(U, title, a)));
  apply();
  if (!aside) note(`${title} back`);
}
async function forceAside(U) {
  asideArmed = null;
  asideSaid(U, unit(U)?.title ?? U, await post(hostOf(U), "/api/dismiss", { unit: U, force: true }), true);
}
const resumable = (u) => u.state === "ended" && u.session && !u.unreachable && !u.forked && !u.released && !u.indexed;
// Back from those set aside: resumed where its session was closed and can be, else into the numbers, or among the ended.
function bringBack(U) {
  const u = unit(U);
  if (u.unreachable) return note(`${u.title} cannot be brought back: its host does not answer`);
  if (!resumable(u)) return setAside(U, false);
  // refused, it goes among the ended, where its row offers the resume again
  paneKey(async (box) => { if (await resumeIn(box) === false) setAside(U, false); }, U);
}
// Taken off the list of those set aside, and put back on it. The row taken off stays in its place for PUT_BACK_MS, faded,
// with the way back on it; after that the search still finds the session, and its row there still puts it back.
const PUT_BACK_MS = 8000;
const leaving = new Map(); // the units whose rows are still in place -> the timer that ends it
function setListed(U, listed) {
  const { title, unreachable } = unit(U);
  if (unreachable) return note(`${title} cannot be ${listed ? "put back on" : "taken off"} the list: its host does not answer`);
  if (asideArmed?.unit === U) { // the box asked for a second ctrl+alt+d to close it, which now brings it back
    asideArmed = null;
    const box = boxes.get(U);
    if (box) tell(box, "left running; ctrl+alt+d brings it back");
  }
  clearTimeout(leaving.get(U));
  leaving.delete(U);
  if (!listed) leaving.set(U, setTimeout(() => { leaving.delete(U); render(); }, PUT_BACK_MS));
  local((s) => { const u = s.units.find((x) => x.unit === U); if (u) u.unlisted = !listed; }, listed ? "relist" : "unlist", { unit: U });
  render();
  note(listed ? `${title} back on the list` : `${title} taken off the list; the search still finds it`);
}
function toggleListed() {
  const u = unit(current);
  if (!u) return note("you are in no orchestrator");
  if (!u.dismissed) return note(`${u.title} is not set aside; ctrl+alt+d sets it aside`);
  setListed(current, !!u.unlisted);
}
// What a set aside did, in the log; over the unit's box as well where it left the session running, as the ✕ warns,
// until the confirm window lapses, and where a second press then closed it or failed to.
function asideSaid(U, title, a, forced = false) {
  if (a.runs?.length) asideArmed = { unit: U, until: performance.now() + CONFIRM_MS };
  const said = a.runs?.length ? `not closed: ${stillRun(a.runs)}; ctrl+alt+d again to close it anyway`
    : a.error ? `not closed: ${a.error}`
    : a.closed?.length ? `closed (tmux pane${a.closed.length > 1 ? "s" : ""} ${a.closed.join(", ")})${leftWords(a)}; ctrl+alt+d in it resumes it, as the arrow on its row does` : "";
  note(`${title} set aside${said && `, ${said}`}`);
  const box = boxes.get(U);
  if (box && (a.runs?.length || forced)) tell(box, `set aside, ${said || "closed"}`, !!(a.runs?.length || a.error), a.runs?.length ? CONFIRM_MS : undefined);
}

// Pinned: on top of the rail in its place, 1 to 5, numbered by it, until you unpin it or set it aside. Pinning one set
// aside brings it back, and the unit that held the place lets it go, on its own host as on another.
function pinTo(U, place) {
  const u = unit(U);
  if (!u?.session || u.unreachable) return note(`${u?.title ?? U} cannot be pinned: ${u?.unreachable ? "its host does not answer" : "it has no session"}`);
  const holder = place && state.units.find((x) => x.place === place && x.unit !== U);
  local((s) => {
    for (const x of s.units) {
      if (x.unit === U) Object.assign(x, place ? { pinned: { place, at: now() }, dismissed: false, unlisted: false } : { pinned: null });
      else if (place && x.pinned?.place === place) x.pinned = null;
    }
  }, place ? "pin" : "unpin", place ? { unit: U, place } : { unit: U });
  if (holder && hostOf(holder.unit) !== hostOf(U)) local(() => {}, "unpin", { unit: holder.unit });
  apply();
  note(place ? `${u.title} pinned to ${place}${holder ? `, in place of ${holder.title}` : ""}` : `${u.title} unpinned`);
}
// The pin on a row: unpins a pinned unit, else pins it to the first free place.
function togglePin(U) {
  if (unit(U)?.place) return pinTo(U, null);
  const free = Rail.freePlace(state.units);
  if (!free) return note("every place is taken: ctrl+alt+p and a number pins in that place's stead");
  pinTo(U, free);
}
// ctrl+alt+p arms the next ctrl+alt+digit: 1 to 5 pins the unit you are in there, 0 unpins it.
let pinning = false;
function armPin() {
  if (!current) return note("you are in no orchestrator");
  pinning = true;
  note(`pin ${unit(current)?.title ?? current} to: ctrl+alt+1…5; ctrl+alt+0 unpins`);
}
function pinKey(n) {
  pinning = false;
  if (n > 5) return note("the places are 1 to 5");
  pinTo(current, n || null);
}

function toggleAside() {
  if (!current) return note("you are in no orchestrator");
  const u = unit(current);
  if (u?.dismissed && asideArmed?.unit === current && performance.now() < asideArmed.until) return forceAside(current);
  if (u?.dismissed) return bringBack(current);
  if (!u?.session || u.unreachable) return note(`${u?.title ?? current} cannot be set aside: ${u?.unreachable ? "its host does not answer" : "it has no session"}`);
  setAside(current, true);
}

function toggleBoard() {
  handed = null;
  if (!boardOpen && !boardOf()) return note(current ? `${unit(current)?.title ?? current} is in no tracker, so it has no board` : "no orchestrator here has a board");
  showBoard(!boardOpen);
}

// focus is false for a board an agent handed in, which never takes the keyboard from what you are typing
function showBoard(open, focus = true) {
  if (open && !boardOpen) boardRect = BOARD_WHOLE;
  boardOpen = open;
  localStorage.setItem("hub:board", boardOpen ? "1" : "0");
  boardScrolled = null;
  apply();
  if (focus && boardOpen && boardOf()) ws.focus(boardId(boardOf()));
}

// The unit's tickets marked on the board, and the first of them that shows scrolled into view: once each time the
// board opens or you go to another unit, not when the board re-renders under you. The board's rows carry their
// ticket's slug (details.ticket[data-slug]).
const BOARD_MARKS = ".ticket[data-hub-unit] > summary { box-shadow: inset 3px 0 0 var(--accent, green); }";
let boardScrolled = null;
function markBoard() {
  const url = boardOf();
  const doc = url && ws.view(boardId(url))?.element.querySelector("iframe")?.contentDocument;
  if (!doc || doc.readyState !== "complete" || new URL(doc.URL).pathname !== new URL(url, location.href).pathname) return;
  if (!doc.getElementById("hub-board-marks")) doc.head.append(Object.assign(doc.createElement("style"), { id: "hub-board-marks", textContent: BOARD_MARKS }));
  const u = boardUnit(), slugs = new Set(u?.worked_on ?? []);
  const rows = [...doc.querySelectorAll("details.ticket[data-slug]")].filter((r) => slugs.has(r.dataset.slug));
  for (const r of doc.querySelectorAll("details.ticket[data-hub-unit]")) if (!rows.includes(r)) r.removeAttribute("data-hub-unit");
  for (const r of rows) r.setAttribute("data-hub-unit", u.unit);
  const at = `${u?.unit}|${url}`;
  if (boardScrolled === at) return;
  boardScrolled = at;
  // the first one shown; where every one is folded away (under a parent, or among the done), the first unfolded
  const first = rows.find((r) => r.getClientRects().length) ?? rows[0];
  if (!first) return;
  for (let d = first.parentElement; d; d = d.parentElement) if (d.tagName === "DETAILS") d.open = true;
  first.scrollIntoView({ block: "start" });
}

// The user opens a page: it is in the layout and focused now; the hub adds it to the unit behind. The hub's word of
// it focuses nothing again, since the user may have moved on by then.
const ownOpens = new Map(); // view id -> when this tab opened it
function userOpen(a, U) {
  // a key the user pressed may open a tab, as a click may
  if (a.tab) return openAsTab(a.url);
  U = U ?? current ?? unit(a.group)?.unit ?? numbered()[0]?.unit ?? "loose";
  const id = vid(U, a.mid ?? a.id);
  ownOpens.set(id, performance.now());
  local((s) => {
    const m = s.members.find((x) => x.id === id);
    if (m) Object.assign(m, { closed: false, at: now(), by: "user" });
    else s.members.push({ id, mid: a.mid ?? a.id, url: a.url, group: U, ticket: a.ticket, kind: a.kind, lane: a.lane, title: a.title, first: now(), at: now(), by: "user", closed: false });
  }, "open", { unit: U, target: a.url, title: a.title, by: "user" });
  apply({ select: id });
  if (U !== current) frameUnit(U);
  ws.focus(id);
}

// ---- links and keys inside the pages

// A link clicked in a page: the hub puts it in the page's unit, as `container-hub open` would, but for another session's
// session page, which takes the tab to that session's unit, once the tab has read it. A page on another origin
// that refuses to be framed opens as a browser tab instead: at once where a unit lists it so, else once the hub has
// asked it, which the browser counts as part of the click for a few seconds only; past those, the tab says to click again.
// A link tapped on the phone opens there alone: its page joins the unit minimized, and the desk's layout and focus stay.
const refuses = (href) => state.units.some((u) => u.refusing.some((url) => new URL(url, location.href).href === href));
// When this tab last opened a page that refuses framing as a browser tab, by its address as the browser spells it: the page is minimized no more
// from then until an agent opens it again.
const tabbedAt = new Map();
function openAsTab(url) {
  const href = new URL(url, location.href).href;
  tabbedAt.set(href, now());
  return window.open(href, "_blank");
}
function route(href, U, win = window, el = null) {
  if (!/^(https?|file):/.test(href)) return window.open(href, "_blank"); // a mailto: link, say
  if (refuses(href)) return openAsTab(href);
  const host = hostIn(href) ?? hostOf(U); // a peer's page is under its prefix; a file:// link is the unit's host's
  const target = toHost(host, href.startsWith(`${location.origin}/`) ? href.slice(location.origin.length) : href);
  // After what the tab sent before it, and before what it sends next, so a page minimized and its link clicked at once
  // stays open. What it sends next waits while the hub asks another origin whether it may be framed.
  inTurn(host, () => ask(host, `${base(host)}/api/open`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...(hostOf(U) === host && { unit: keyOf(U) }), target, by: "user", ...(phone() && { aside: true }) }) })
    // a link to the copy of another host's session page names that host's unit (`host`), as this tab keys it
    .then((r) => r.json()).then((r) => (r.host ? { ...r, unit: keyIn(r.host, r.unit) } : hosted(host, r))).then((r) => {
      if (r.board) return openBoard(r.board, U);
      if (r.unit && r.unit !== U) {
        const going = refresh([], hostOf(r.unit)).then(() => frameUnit(r.unit));
        return hostOf(r.unit) === host ? going : undefined; // what goes to this host next waits on no other
      }
      if (r.copy) return copy(r.copy, win, el);
      if (r.error) return note(`not opened: ${r.error}`);
      if (phone() && r.id) return refresh([r.unit], hostOf(r.unit)).then(() => {
        const m = state.members.find((x) => x.group === r.unit && x.mid === r.id);
        openOnPhone(r.unit, m?.url ?? under(host, target), m ? shortTitle(m) : target);
      });
      if (r.tab && !openAsTab(href)) note(`${href} refuses to be framed, and the browser held back its tab; click it again`);
    }, () => note("the hub is down; the link is not opened"))
    .catch((e) => note(`the link's page could not be shown (${e})`))); // the chain never rejects, or nothing after it is sent
}

// Written from the window clicked in: the browser lets only the document that has the keyboard write the clipboard.
// `el`, the element clicked, has "copied" rise over it once the clipboard holds the text; `what` names a long one.
function copy(text, win = window, el = null, what = text) {
  win.navigator.clipboard.writeText(text).then(() => { note(`copied ${what}`); if (el?.isConnected) copiedAt(el); },
    (e) => note(`could not copy ${what} (${e.message})`));
}

// "copied" over an element, rising and fading, in the element's own document: over a page's inline code too. The
// tip sits in the document's body, whose zoom (the hub's per-page zoom) would scale the place it is put at.
const COPIED_STYLE = `
  .hub-copied-tip { position: fixed; z-index: 2147483647; transform: translate(-50%, -100%); padding: 2px 8px; border-radius: 4px;
    background: var(--strong, CanvasText); color: var(--ground, Canvas); font: 500 11px/1.45 "IBM Plex Mono", ui-monospace, monospace;
    white-space: nowrap; pointer-events: none; animation: hub-copied-tip 1.1s ease-out forwards; }
  @keyframes hub-copied-tip { 0% { opacity: 0; margin-top: 0; } 15%, 70% { opacity: 1; margin-top: -6px; } 100% { opacity: 0; margin-top: -10px; } }
  @keyframes hub-copied-still { 0%, 70% { opacity: 1; margin-top: -6px; } 100% { opacity: 0; margin-top: -6px; } }
  @media (prefers-reduced-motion: reduce) { .hub-copied-tip { animation-name: hub-copied-still; } }`;
function copiedAt(el) {
  const doc = el.ownerDocument, r = el.getBoundingClientRect(), z = doc.body.currentCSSZoom ?? 1;
  addStyle(doc, "hub-copied-style", COPIED_STYLE);
  doc.querySelectorAll(".hub-copied-tip").forEach((t) => t.remove());
  const tip = Object.assign(doc.createElement("span"), { className: "hub-copied-tip", textContent: "copied" });
  Object.assign(tip.style, { left: `${(r.left + r.width / 2) / z}px`, top: `${(r.top - 4) / z}px` });
  doc.body.append(tip);
  tip.addEventListener("animationend", () => tip.remove());
}

// A board handed to the hub opens over the tab, with the unit it came from.
function openBoard(url, U, focus = true) {
  if (phone()) return focus ? openOnPhone(U, url, "board") : render(); // an agent's board puts nothing over the phone
  handed = { url, unit: U };
  showBoard(true, focus);
}

// A browser tab cannot open file:// from an http page; the hub of the host the file is on serves the same file.
const tabUrl = (href, host) => (href.startsWith("file://") ? `${location.origin}${base(host)}/f${new URL(href).pathname}` : href);

// A page on its own, where the browser's zoom, save and print act on it rather than on the hub tab. An image its page holds
// in itself opens from a copy, since a browser opens no tab at a data: address.
const openInTab = (url, host) => (url.startsWith("data:")
  ? fetch(url).then((r) => r.blob()).then((b) => window.open(URL.createObjectURL(b), "_blank"))
  : window.open(tabUrl(new URL(url, location.href).href, host), "_blank"));
function openFocusedInTab() {
  const view = focusedPage();
  if (!view) return note("focus a page first (click it, or ctrl+alt+h/l)");
  openInTab(view.params.url);
}

// The page the keys act on: the session page while the keyboard is in its sidebar, else the focused panel's page,
// unless that is another unit's, behind the unit you are in having nothing open.
const focusedPage = () => (sessionHasKeyboard() ? sessionPages.get(current) ?? null : bare() || atHome() ? null
  : ws.view(ws.getSnapshot().focusedView ?? ""));

// The keys list, with a section of the focused page's own keys where the page declares them: a
// <script type="application/json" id="page-keys"> of {title, keys: [{keys, does}]}, the data its own ? list renders from.
function toggleKeys() {
  if (!$("keys").open) {
    $("framed-keys").replaceChildren(...framedKeys());
    const cost = read.agent_hours?.cost;
    $("keys-more").replaceChildren(...(cost ? [dollarsExplained(builder(document), cost)] : []));
  }
  $("keys").open = !$("keys").open;
}
function framedKeys() {
  let declared;
  try {
    const json = focusedPage()?.element.querySelector("iframe")?.contentDocument?.getElementById("page-keys")?.textContent;
    declared = json && JSON.parse(json);
  } catch { return []; } // JSON that does not parse
  if (!declared) return [];
  return [keyCell("h3", declared.title), ...declared.keys.flatMap((k) => [keyCell("kbd", k.keys), keyCell("span", k.does)])];
}
function keyCell(tag, text) { return Object.assign(document.createElement(tag), { textContent: text }); }

// The keys card, a row each, and what onKey does for a key a row names in its acts: ctrl+alt and that key, with shift
// held or not as the row's shift says, either where it says nothing. A row with keys of its own the card only lists. A
// key held down acts once, but one that steps, whose row says it repeats.
const KEYS = [
  { keys: "ctrl+alt+1…9", words: "the orchestrator with that number on the rail: 1 to 5 the places pinned on top, the rest numbered on down the list" },
  { acts: { p: armPin }, then: ", then 1…5", words: "pin the orchestrator you are in to that place on top of the rail, as the pin on its row does; then 0, unpin it" },
  { acts: { e: enterSections }, words: "the keyboard to the rail's section headings, at the section you are in: ↑ ↓ (j k) to another, enter or space folds it to its heading and the count of its rows, and back, as a click on it does; esc, back where you were" },
  { acts: { v: toggleViewPanel }, words: "the rail's view, the keyboard on it: its order, the sessions at work on top, grouped by host or project, hosts or projects left out. ← → (h l) to a control, enter or space or its letter toggles it, esc back where you were; again, it folds away" },
  { acts: { f: startSearch }, words: 'find a session of any host, ended ones and those the rail does not list too, by its title as fzf would, or by a name it had, its code (k7m4) or an id, whole (hbrd finds "Hub redesign"; a space starts another term; a title holding the word typed comes first); ↑ ↓ pick, enter goes there and keeps the query, esc clears' },
  { acts: { j: () => stepUnit(1), k: () => stepUnit(-1) }, repeats: true, words: "the next, previous orchestrator down the rail, past nine too" },
  { acts: { enter: nextNewUnit }, words: "next orchestrator with something new" },
  { acts: { d: toggleAside }, shift: false, words: "set the orchestrator you are in aside, at the rail's foot and out of the numbers, and close its session; one with something still running is left running unless you press again within a few seconds. It stays aside until you resume, pin or prompt it; again, back, its session resumed where it was closed" },
  { acts: { d: toggleListed }, shift: true, words: "take the orchestrator you are in, set aside, off the rail's list, as the icon on its row does; its page and transcript stay, and the search still finds it. Again, back on the list" },
  { acts: { h: () => focusPane(-1), l: () => focusPane(1) }, shift: false, repeats: true, words: "the keyboard to the pane left, right; left of the panes is the session page" },
  { acts: { s: toggleSession }, words: "fold the session page's sidebar away, and back" },
  { acts: { q: toggleQuestions }, words: "show or fold the questions waiting on you at the session page's top, as q does inside it, from the box too" },
  { acts: { n: toNewestTurn }, words: "the session page's newest turn, as n does inside it, from the box too, the keyboard staying there" },
  { acts: { r: focusBox }, words: "the input box under the session page, which types into the session's tmux pane; from inside it, its other height: as tall as it is empty, what it holds scrolling inside it, or half the sidebar" },
  { keys: "enter, shift+enter", words: "in the box: send, a new line; a pasted or dropped file goes in as its path" },
  { keys: "enter twice, ctrl+enter", words: "in the box, with answers staged on the session page: the first enter shows them with the box's words below, as they would go, the second sends both, esc goes back; ctrl+enter sends the box's words alone" },
  { acts: { g: () => paneKey(jumpTo) }, words: 'the tmux client you typed in last to the session\'s pane, as "jump" over the box does; again, to its next pane where it runs in several. The terminal\'s window you raise yourself' },
  { acts: { x: () => paneKey(closePanes) }, words: 'close every tmux pane the session runs in, shell and all, as "close" over the box and the ✕ on its row on the rail do; again to confirm. One at work, or with something running in the background, is told what still runs, and killed only by the second press' },
  { acts: { z: () => toggleMaximize() }, words: "the focused panel over the whole window, the sidebars out of sight, and back, as a double-click on a panel's tabs does for that panel; with the keyboard in the session page or its box, the session page over the whole window. Moving the keyboard to another pane, ctrl+alt+a or s, or another orchestrator brings everything back" },
  { acts: { u: () => cycleTab(-1), i: () => cycleTab(1) }, shift: false, repeats: true, words: "previous, next tab in the panel" },
  { acts: { u: () => { $("limits").focus(); showLimits(); } }, shift: true, words: "every limit of every plan, as a click on the rings beside the hub's name shows them, tab then to an account's name, which hides its orchestrators; again, or esc, away" },
  { acts: { i: () => { if (SIDES.rail.classList.contains("folded")) toggleRail(); $("scheme").click(); } }, shift: true, words: "the hub's colour scheme, picked on a card at the rail's foot: ← → to another, ↑ ↓ between night, day and the button under them, enter keeps it, esc away. Each kind of page keeps a pick of its own" },
  { keys: "i, I", words: "with the keyboard in no page or field: the hub by day or by night, and the same card" },
  { acts: { w: closeFocused }, shift: false, words: "minimize the page (–); the session page still lists it" },
  { keys: "click its line", words: "in the session page's artefact column: the page back in its pane, or, for one that refuses to be framed (↗), a browser tab" },
  { keys: "1…9", words: "in the session page: the focused turn's pages, back in their panes" },
  { acts: { w: restoreLast }, shift: true, words: "the page minimized last, back in its pane, or as a browser tab for one that refuses to be framed" },
  { keys: "ctrl+alt+ +/-", words: "zoom what holds the keyboard alone: the focused page; the session sidebar while the keyboard is in its page or box; the rail while it is in the rail. The − + at the rail's foot and at the session sidebar's top do the same" },
  { keys: "ctrl+alt+#", words: "its zoom back to 100%, as a click on a sidebar's percentage does; a figure back to fit" },
  { keys: "wheel, drag", words: "zoom, pan a figure" },
  { keys: "double-click", words: "a figure at 100%, and back to fit" },
  { keys: "click an image", words: "in a page, not linked elsewhere: it over the whole tab, zoomed and panned as a figure is; esc closes, p keeps it as a page, o opens it as a browser tab; ctrl+click straight to a browser tab" },
  { acts: { o: openFocusedInTab }, words: "the focused page as a browser tab" },
  { keys: "ctrl+alt+0", words: "home: the sessions by project, as the hub's name on the rail and its home entry go to" },
  { acts: { y: turnHours }, words: "the agent hours by week as a table, on the homepage, the keyboard on its copy, so enter copies it as text; again, back to the charts" },
  { keys: "ctrl+alt+space", acts: { " ": () => toggleQueue() }, words: "what waits on you over any view, and away again: the few to start now, or the plan on the urgent × important matrix (p swaps them); hold ctrl for its keys. The home's first entry opens the same in the home" },
  { acts: { c: () => openStarter() }, words: "start a session, on the host the form names, in a new window of its tmux session hub, as the + beside the rail's search does; esc folds the form away" },
  { keys: "type, ↑ ↓", words: "in the start form's line: find a project as fzf would, and the next, previous one found (ctrl+j / k too), which is the pick; a word naming a model, effort or mode sets it, a model with the base harness it runs on, @host a host, #profile a profile, m:name another model" },
  { keys: "tab, enter", words: "in the start form's line: take the @ or # completion offered; enter takes the project and goes to the first prompt, ↓ then to the rows" },
  { keys: "a letter, 1…9", words: "in a row of the start form: the option with that letter underlined, or that number; ↑ ↓ to the row above, below, enter to the first prompt, whose ↑ at its start goes back to the rows" },
  { keys: "ctrl+enter", words: "in the start form: start" },
  { acts: { m: toggleProfiles }, words: "the profiles the start form offers, hidden ones too, folded open under its profile row, as a click on that row's label does; again, or esc, folds them away" },
  { acts: { b: toggleBoard }, words: "board, over everything" },
  { acts: { a: () => toggleRail() }, words: "fold the rail" },
  { keys: "ctrl+alt+?", words: "fold this list open and shut; a focused page that lists its own keys adds them at its foot" },
  { keys: "click", words: "link as a panel; another session's session page, that session's unit; a page that refuses to be framed, as a tab; a directory or a file the hub does not serve, its path copied" },
  { keys: "click inline code", words: "its text copied" },
  { keys: "ctrl+click", words: "link as a tab" },
];
$("framed-keys").before(...KEYS.flatMap((k) => [
  keyCell("kbd", k.keys ?? `ctrl+alt+${k.shift ? "shift+" : ""}${Object.keys(k.acts).join(" / ")}${k.then ?? ""}`),
  keyCell("span", k.words),
]));

const MODIFIERS = ["Control", "Alt", "AltGraph", "Shift", "Meta"];
let acted = 0; // keys pressed and clicks made in the tab, its pages' keys included (wire): what the tab does on its own waits on none
addEventListener("pointerdown", () => acted++, true);
function onKey(e) {
  acted++;
  document.body.classList.toggle("keys-held", e.ctrlKey && e.altKey);
  // ctrl+alt+p is armed for the next ctrl+alt+digit alone: any other key lets it go
  if (pinning && !MODIFIERS.includes(e.key) && !(e.ctrlKey && e.altKey && /^Digit\d$/.test(e.code))) pinning = false;
  // Enter held on a button of the hub's presses it once: its repeats would confirm what the first asked about
  if (e.repeat && e.key === "Enter" && e.target.closest?.(e.view === window ? "button" : ".hub-place button")) e.preventDefault();
  if (!(e.ctrlKey && e.altKey)) return false;
  // the keys that zoom act on an image looked at closer; any other puts it away first
  const zooming = ["+", "-", "#"].includes(e.key) || ["Equal", "Minus", "NumpadAdd", "NumpadSubtract"].includes(e.code);
  if (looking && !zooming && !MODIFIERS.includes(e.key)) unlook();
  // Letters by the character typed, not the key's position: on QWERTZ the Z key sits where Y is on US keyboards.
  const letter = /^[a-z]$/i.test(e.key) ? e.key.toLowerCase() : e.code.startsWith("Key") ? e.code.slice(3).toLowerCase() : null;
  const name = letter ?? e.key.toLowerCase();
  const row = KEYS.find((k) => k.acts?.[name] && (k.shift ?? e.shiftKey) === e.shiftKey);
  const held = e.repeat && !row?.repeats; // a key held down repeats: that steps on, and is no second press to confirm by
  if (/^Digit\d$/.test(e.code) && !e.shiftKey) {
    const n = Number(e.code.slice(5));
    const u = numbered().find((x) => x.number === n);
    if (pinning) pinKey(n);
    else if (n === 0) goHome();
    else if (u) frameUnit(u.unit);
    else note(n <= 5 ? `nothing is pinned to ${n}` : `nothing on ${n}`);
  } else if (row) held || row.acts[name]();
  // ? is shift+ß on a German layout, the key US layouts have - on, and ctrl+alt can act as AltGr there and type \
  else if (e.key === "?" || (e.shiftKey && e.code === "Minus" && e.key !== "_")) toggleKeys();
  // By the character, not the key's position: + and - have keys of their own on a German layout.
  else if (e.key === "+" || e.code === "Equal" || e.code === "NumpadAdd") zoomFocused(+1);
  else if (e.key === "-" || e.code === "Minus" || e.code === "NumpadSubtract") zoomFocused(-1);
  else if (e.key === "#") zoomFocused(0);
  // swallowed: trellis matches its ctrl+alt+z by the key's position, so ctrl+alt+y on a German keyboard would
  // maximize too
  else if (e.code === "KeyZ") {}
  else return false;
  e.preventDefault();
  e.stopPropagation();
  return true;
}
document.addEventListener("keydown", onKey, true);
// the keys on the rail show while ctrl+alt is held; a key let go in a page this tab did not wire reaches nothing here,
// and the next move of the pointer, which knows the keys held, puts them away
const keysHeld = (e) => document.body.classList.toggle("keys-held", e.ctrlKey && e.altKey);
document.addEventListener("keyup", keysHeld, true);
document.addEventListener("mousemove", keysHeld, true);
addEventListener("blur", () => document.body.classList.remove("keys-held"));

// ---- minimizing a page, and bringing it back

const panelsOnScreen = () => {
  const app = $("app").getBoundingClientRect();
  return [...document.querySelectorAll('[data-trellis-part="panel"]')]
    .map((el) => ({ id: el.dataset.panel, r: el.getBoundingClientRect() }))
    .filter(({ r }) => r.width > 40 && r.height > 40 && r.right > app.left + 4 && r.left < app.right - 4 && r.bottom > app.top + 4 && r.top < app.bottom - 4);
};
const dist = (r, p) => Math.hypot((r.left + r.right) / 2 - p.x, (r.top + r.bottom) / 2 - p.y);

// Closing a page minimizes it: it stays a member, listed in its session page, and comes back from its line there,
// by ctrl+alt+shift+w, or when an agent opens it again. The layout loses it at once, and focus goes to the panel of
// its unit nearest it, so the next ctrl+alt+w has something to minimize, or with none left to the unit's session page.
function close(id) {
  const view = ws.view(id);
  if (!view) return;
  if (view.params.kind === "board") return toggleBoard();
  const el = document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(view.panelId)}"]`);
  const r = el?.getBoundingClientRect();
  const member = state.members.find((x) => x.id === id);
  if (member) local((s) => { const m = s.members.find((x) => x.id === id); if (m) Object.assign(m, { closed: true, closed_at: now() }); }, "close", { unit: member.group, id: member.mid });
  apply();
  // another unit's panel taking the keyboard would take the camera, and you with it, into that unit
  const U = view.params.group;
  const p = r && { x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 };
  const near = p && panelsOnScreen().filter((x) => unitAt(x.id) === U).sort((a, b) => dist(a.r, p) - dist(b.r, p))[0];
  if (near) ws.focus(near.id);
  else if (U === current) focusIn(U);
  note(`minimized ${view.title}`);
}
function closeFocused() {
  if (sessionHasKeyboard()) return note("the session page is no tab; ctrl+alt+s folds its sidebar away");
  const view = focusedPage();
  if (!view) return note("focus a page first (click it, or ctrl+alt+h/l)");
  close(view.id);
}

// The page of the unit you are in that was minimized last. A page that refuses to be framed counts as minimized from
// when an agent opened it until you open it, and comes back as a browser tab.
function restoreLast() {
  const u = unit(current);
  if (!u) return note("go into an orchestrator first (ctrl+alt+1…9)");
  const when = (m) => (m.tab ? m.at : m.closed_at ?? 0);
  const last = state.members.filter((m) => m.group === u.unit && m.kind !== "session"
    && (m.tab ? !(tabbedAt.get(new URL(m.url, location.href).href) > m.at) : !shown(m))).sort((a, b) => when(b) - when(a))[0];
  if (!last) return note(`nothing minimized in ${u.title}`);
  userOpen(last, u.unit);
}

// What has the keyboard over the whole window and back, as tmux's prefix+z zooms a pane: the focused panel, framed
// alone with both sidebars out of sight, or the session page, with the rail and the panes out of sight.
// A double-click on a panel's tab bar and its menu's Maximize maximize that panel (clicked), taking the keyboard there.
let maximized = null; // { kind: "panel", framed: what the camera framed for it } or { kind: "session" }
function toggleMaximize(clicked = null) {
  if (maximized) return restore();
  if (!clicked && sessionHasKeyboard()) maximized = { kind: "session" };
  else {
    const id = clicked ?? ws.getSnapshot().focusedPanel;
    if (!id || bare() || atHome()) return note("focus a panel first (click it, or ctrl+alt+h/l)");
    if (clicked) ws.focus(id);
    ws.navigation.frame([id]);
    maximized = { kind: "panel", framed: ws.navigation.framed };
  }
  document.body.classList.add(`max-${maximized.kind}`);
}
// Everything back as it was, the camera on the unit you are in again, unless the camera has moved on already.
function restore(reframe = true) {
  if (!maximized) return;
  const was = maximized;
  maximized = null;
  document.body.classList.remove("max-panel", "max-session");
  if (was.kind === "panel" && reframe) frameCurrent();
}
// The camera left the maximized panel: Esc, a double-click, the panel gone from the layout.
const leftMaximized = () => maximized?.kind === "panel" && ws.navigation.framed !== maximized.framed;

// The board's tab carries its key.
function labelTabs() {
  for (const { view, icon } of ws.surfaces()) {
    icon.innerHTML = "";
    if (view.params.kind === "board") icon.append(Object.assign(document.createElement("span"), { className: "tabkey", textContent: "b" }));
  }
}

// The previous or next tab of the panel focused last. Trellis has keys for this, but they act only
// while the keyboard is inside the workspace, and a click in a sidebar or a tab switch leaves it.
function cycleTab(step) {
  if (bare() || atHome()) return;
  const id = ws.getSnapshot().focusedPanel;
  const find = (n) => !n ? null : n.id === id ? n : n.kind === "split" ? n.children.map(find).find(Boolean) : null;
  const doc = ws.getDocument();
  const panel = find(doc.root) ?? doc.floating.map((f) => f.panel).find((p) => p.id === id);
  if (!panel || panel.views.length < 2) return;
  const i = panel.views.indexOf(panel.selected);
  ws.focus(panel.views[(i + step + panel.views.length) % panel.views.length]);
}

// ---- zooming one page, apart from the others: CSS zoom inside the page, remembered per page. Every session page
// takes the session sidebar's zoom instead (sideZooms).

const zooms = JSON.parse(localStorage.getItem("wc:zoom") || "{}");
const STEPS = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
const stepped = (z, step) => (step === 0 ? 1 : STEPS[Math.max(0, Math.min(STEPS.length - 1, STEPS.indexOf(z) + step))]);

// The phone takes none of it: a zoom set at the desk is the desk's.
function applyZoom(view) {
  const z = phone() ? 1 : view.params.kind === "session" ? sideZooms.session : zooms[view.params.url] ?? 1;
  try { view.element.querySelector("iframe").contentDocument.documentElement.style.zoom = z === 1 ? "" : String(z); } catch {}
  view.setBadge(z === 1 ? null : `${Math.round(z * 100)}%`);
}

function zoomFocused(step) {
  if (looking) return looking.zoom.step(step);
  if (sessionHasKeyboard()) return zoomSide("session", step);
  if (SIDES.rail.contains(document.activeElement)) return zoomSide("rail", step);
  const view = focusedPage();
  if (!view) return note("focus a page first (click it, or ctrl+alt+h/l)");
  if (figures.has(view.id)) return figures.get(view.id).step(step);
  const z = stepped(zooms[view.params.url] ?? 1, step);
  if (z === 1) delete zooms[view.params.url];
  else zooms[view.params.url] = z;
  localStorage.setItem("wc:zoom", JSON.stringify(zooms));
  applyZoom(view);
}

const QUIET_SCROLLBARS = "* { scrollbar-width: thin; scrollbar-color: color-mix(in srgb, currentColor 25%, transparent) transparent; }";

// Pages the hub serves share this origin, so the view reaches into them: a plain click on a link opens it
// as a panel of the page's unit, a ctrl-, shift- or middle-click as a browser tab, and the hub's
// keys work from inside the page. A page on another origin (a diffview on its own server) is out of reach.
function wire(iframe, view) {
  let doc;
  try { doc = iframe.contentDocument; } catch { return; }
  if (!doc) return;
  const style = doc.createElement("style");
  // the outline is there, transparent, before the pointer comes: from none, its colour would start at the text's own and
  // flash bright on a dark page as it fades
  style.textContent = `${QUIET_SCROLLBARS} ${INLINE_CODE} { cursor: pointer; border-radius: 3px; outline: 1px solid transparent;`
    + ` transition: outline-color 150ms; } ${INLINE_CODE}:hover { outline-color: color-mix(in srgb, currentColor 35%, transparent); }`;
  doc.head?.append(style);
  themePage(doc);
  applyZoom(view);
  if (view.params.kind === "session") {
    markSessionPage(doc, view.params.group);
    sessionTools(view.params.group, doc);
    drawTools();
    showSent(view.params.group, doc);
    showRuns(view.params.group, doc);
    drawPhone(); // the pages' titles are its lines'
  }
  if (view.params.kind === "board") markBoard();
  catchLinks(iframe.contentWindow, view);
  // Trellis hears a page take the keyboard only through the workspace window's blur, and focus going from one
  // page straight into another (a click after ctrl+alt+h/l, say) blurs nothing it listens to. Its focused
  // panel would stay the one before, and the keys would act on that one. The session page is in no panel.
  iframe.contentWindow.addEventListener("focus", () => claim(view));
  wireKeys(iframe, view);
}
const claim = (view) => view.id && ws.getSnapshot().focusedView !== view.id && ws.focus(view.id);

// The hub's keys work in a frame from its first moment: in its empty document before the page arrives, then in the
// page from its first script (wcCatch), long before its load. The tab puts the keyboard into a page as you go into a
// unit, and a key pressed while that page loads would otherwise go nowhere.
const keyed = new WeakSet(); // the documents wired
// When the user last pressed a key or a pointer in each page the tab frames, as the browser vouches for it.
const gestured = new WeakMap();
const GESTURE_MS = 1000; // how long after one a page's own call counts as the user's
function wireKeys(iframe, view) {
  let doc;
  try { doc = iframe.contentDocument; } catch { return; }
  if (!doc || keyed.has(doc)) return;
  keyed.add(doc);
  for (const type of ["keydown", "pointerdown"]) doc.addEventListener(type, (e) => { if (e.isTrusted) gestured.set(doc, Date.now()); }, true);
  doc.addEventListener("keydown", (e) => {
    // Trellis hands the keyboard over a frame after a focus, so a key pressed right after going to another unit lands
    // in the page of the unit left, which must not take the focus back there.
    if (e.ctrlKey && e.altKey && (!current || view.params.group === current)) claim(view);
    if (onKey(e)) return;
    if (!(e.ctrlKey && e.altKey)) return;
    e.preventDefault();
    iframe.dispatchEvent(new KeyboardEvent("keydown", {
      key: e.key, code: e.code, ctrlKey: e.ctrlKey, altKey: e.altKey, shiftKey: e.shiftKey, metaKey: e.metaKey, bubbles: true,
    }));
  }, true);
  doc.addEventListener("keyup", keysHeld, true);
  doc.addEventListener("pointerup", released, true); // a press on the rail let go over the page
}

// Every page the hub serves calls this from its first script (container-hub puts the call there), since the page
// shows its links long before its load, which waits on every image, font and script in it. A link in a page framed
// inside a page goes to the outer page's unit.
const framed = new WeakMap(); // iframe -> its view
window.wcCatch = (win) => {
  let el = win.frameElement;
  while (el && el.ownerDocument !== document) el = el.ownerDocument.defaultView.frameElement;
  if (framed.has(el)) catchLinks(win, framed.get(el));
  if (framed.has(win.frameElement)) wireKeys(win.frameElement, framed.get(win.frameElement));
};

// The link an event in a page is on: one of a drawing's, whose href is an object and may be an xlink:href, as an HTML link to the
// same place.
const LINK = "a[*|href]";
function linkAt(target) {
  const a = target.closest?.(LINK);
  if (!a || typeof a.href === "string") return a;
  const link = Object.assign(a.ownerDocument.createElement("a"), { href: a.href.baseVal });
  if (a.hasAttribute("download")) link.setAttribute("download", "");
  return link;
}

const caught = new WeakSet(); // the documents whose links are the hub's, each once
function catchLinks(win, view) {
  const doc = win.document;
  if (caught.has(doc)) return;
  caught.add(doc);
  const G = () => view.params.group;
  const here = () => win.location.href.split("#")[0];
  // Heard on the window, after the document, as the browser would act on the click: a click the page's own script
  // handled stays the page's.
  win.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.altKey) return;
    const a = linkAt(e.target);
    const img = lookable(e.target, a);
    if (img) {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey || e.shiftKey) openInTab(img.currentSrc, hostOf(G() ?? current));
      else look(img.currentSrc, img.alt, G() ?? current, win);
      return;
    }
    if (!a) return copyCode(e, win);
    if (a.hasAttribute("download") || a.protocol === "javascript:") return;
    if (a.href.split("#")[0] === here()) return; // a jump within the page
    e.preventDefault();
    const page = phone() && pageOf(G() ?? current, a);
    if (e.ctrlKey || e.metaKey || e.shiftKey) window.open(tabUrl(a.href, hostOf(G() ?? current)), "_blank");
    else if (page) openOnPhone(G() ?? current, page.url, pageTitle(G() ?? current, page));
    else route(a.href, G() ?? current, win, e.target.closest(LINK));
  });
  doc.addEventListener("auxclick", (e) => {
    const a = linkAt(e.target);
    if (e.button !== 1 || !a) return;
    e.preventDefault();
    window.open(tabUrl(a.href, hostOf(G() ?? current)), "_blank");
  }, true);
  const open = win.open.bind(win);
  win.open = (url, ...rest) => {
    const href = url ? new URL(url, here()).href : "";
    if (!/^(https?|file):/.test(href)) return open(url, ...rest); // a blob or a blank window is the page's own
    route(href, G() ?? current, win);
    return null;
  };
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", () => markCopies(doc));
  else markCopies(doc);
  // an image a click looks at closer says so under the pointer
  doc.addEventListener("pointerover", (e) => {
    const img = lookable(e.target, linkAt(e.target));
    if (img) img.style.cursor = "zoom-in";
  });
}

// The links to a path a click copies rather than opens (see route) look like the code they are: no link colour,
// underlined under the pointer alone.
const COPIES_STYLE = "a.hub-copies { color: inherit !important; text-decoration: none !important; cursor: pointer; }"
  + " a.hub-copies:hover { text-decoration: underline !important; }";
function markCopies(doc) {
  const host = hostIn(doc.URL) ?? home;
  const links = [...doc.querySelectorAll("a[href]")]
    .filter((a) => a.protocol === "file:" || (a.origin === location.origin && toHost(host, a.pathname).startsWith("/f/")));
  if (!links.length) return;
  fetch(`${base(host)}/api/copies`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ targets: [...new Set(links.map((a) => toHost(host, a.href)))] }) })
    .then((r) => r.json()).then(({ copies = [] }) => {
      const copied = new Set(copies);
      const marked = links.filter((a) => copied.has(toHost(host, a.href)));
      if (!marked.length) return;
      marked.forEach((a) => a.classList.add("hub-copies"));
      const style = doc.createElement("style");
      style.textContent = COPIES_STYLE;
      doc.head?.append(style);
    }, () => {}); // a link left green still copies when clicked
}

// A plain click on inline code copies it: a path, a hash, a command. Code in a block, and a click that ends a
// selection, select text as ever.
const INLINE_CODE = "code:not(pre code)";
function copyCode(e, win) {
  const code = e.target.closest?.("code");
  if (!code?.matches(INLINE_CODE) || e.ctrlKey || e.metaKey || e.shiftKey || !win.getSelection().isCollapsed) return;
  copy(code.textContent.trim(), win, code);
}

// ---- a figure: an image in a pane of its own, fitted to it, zoomed with the wheel and panned by dragging

const FIGURE = /\.(svg|png|jpe?g|gif|webp|avif)$/i;
const isFigure = (url) => FIGURE.test(new URL(url, location.href).pathname);
const figures = new Map(); // view id -> { step(n), scale() }: what the zoom keys and the tab's badge reach

// An SVG drawn to fill its page (width="100%", as mermaid writes it) has no size of its own; its viewBox gives one.
// One on another origin that does not share its source keeps the size it was drawn at.
async function naturalSize(img, url) {
  const drawn = { w: img.naturalWidth, h: img.naturalHeight };
  if (!/\.svg$/i.test(new URL(url, location.href).pathname)) return drawn;
  let svg;
  try { svg = new DOMParser().parseFromString(await (await fetch(url)).text(), "image/svg+xml").documentElement; } catch { return drawn; }
  const box = (svg.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
  const px = (a) => (/^[\d.]+(px)?$/.test(svg.getAttribute(a) || "") ? parseFloat(svg.getAttribute(a)) : 0);
  return box.length === 4 && box[2] > 0 ? { w: box[2], h: box[3] } : { w: px("width") || drawn.w, h: px("height") || drawn.h };
}

function figure(element, view) {
  const pane = Object.assign(document.createElement("div"), { className: "pane" });
  const box = Object.assign(document.createElement("div"), { className: "figure" });
  const img = Object.assign(document.createElement("img"), { alt: view.title, draggable: false });
  unloaded.set(img, view);
  for (const end of ["load", "error"]) img.addEventListener(end, () => loaded(img));
  box.append(img);
  // An image of a host that does not answer has the relay's notice in its place, the same address loaded as a frame,
  // which is what the relay answers with its notice; until the image loads.
  img.addEventListener("error", () => {
    if (!unit(view.params.group)?.unreachable || box.querySelector(".unreachable")) return;
    box.append(Object.assign(document.createElement("iframe"), { className: "unreachable", src: view.params.url }));
  });
  img.addEventListener("load", () => box.querySelector(".unreachable")?.remove());
  pane.append(box);
  element.append(pane);
  figures.set(view.id, zoomable(box, img, view.params.url, (s) => view.setBadge(s ? `${Math.round(s * 100)}%` : null)));
  loadShown();
  const offGuard = view.guardClose(() => { close(view.id); return false; });
  return () => { offGuard(); figures.delete(view.id); unloaded.delete(img); loaded(img); pane.remove(); };
}

// An image fitted to its box, zoomed with the wheel about the pointer, panned by dragging, and double-clicked to 100%
// and back to fit. drawn(scale) hears every change: null while it is fitted.
function zoomable(box, img, url, drawn) {
  // Sized rather than CSS-transformed, so an SVG is drawn again at every zoom and stays sharp.
  let size = null, s = 1, x = 0, y = 0, fitted = true;
  const draw = () => {
    Object.assign(img.style, { width: `${size.w * s}px`, height: `${size.h * s}px`, left: `${x}px`, top: `${y}px` });
    drawn(fitted ? null : s);
  };
  const fit = () => {
    if (!size || !box.clientWidth) return;
    s = Math.min(box.clientWidth / size.w, box.clientHeight / size.h);
    x = (box.clientWidth - size.w * s) / 2;
    y = (box.clientHeight - size.h * s) / 2;
    fitted = true;
    draw();
  };
  const zoomTo = (next, cx = box.clientWidth / 2, cy = box.clientHeight / 2) => {
    if (!size) return;
    next = Math.max(0.05, Math.min(40, next));
    x = cx - ((cx - x) * next) / s;
    y = cy - ((cy - y) * next) / s;
    s = next;
    fitted = false;
    draw();
  };
  img.addEventListener("load", async () => {
    size = await naturalSize(img, url);
    fit();
  });
  new ResizeObserver(() => fitted && fit()).observe(box);
  box.addEventListener("wheel", (e) => {
    e.preventDefault();
    e.stopPropagation(); // the workspace would pan its camera
    const r = box.getBoundingClientRect();
    zoomTo(s * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 16 : 1) * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const start = { px: e.clientX, py: e.clientY, x, y };
    box.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
    box.onpointermove = (m) => {
      x = start.x + m.clientX - start.px;
      y = start.y + m.clientY - start.py;
      fitted = false;
      draw();
    };
    box.onlostpointercapture = () => { box.onpointermove = box.onlostpointercapture = null; box.classList.remove("dragging"); };
  });
  box.addEventListener("dblclick", (e) => {
    const r = box.getBoundingClientRect();
    if (fitted) zoomTo(1, e.clientX - r.left, e.clientY - r.top);
    else fit();
  });
  return {
    step: (n) => (n === 0 ? fit() : zoomTo(s * (n > 0 ? 1.25 : 0.8))),
    scale: () => (fitted ? null : s),
  };
}

// ---- an image in a page, looked at closer: over the whole tab, zoomed and panned as a figure is, until esc or a
// click beside it. Nothing about it is kept; p keeps it as a page of the unit, o opens it as a browser tab.

let looking = null; // { el, zoom, from } while an image is looked at; from is the page's window, which gets the keyboard back
const LOOK_KEYS = "esc or a click beside it closes · wheel zooms · drag pans · double-click 100% and back · p as a page · o as a browser tab";

// The image a click in a page looks at closer: one not in a link, or in a link to itself, and no icon.
function lookable(target, link) {
  if (target?.tagName !== "IMG" || !target.currentSrc) return null;
  if (link && link.href.split("#")[0] !== target.currentSrc.split("#")[0]) return null;
  const r = target.getBoundingClientRect();
  return r.width >= 48 && r.height >= 48 ? target : null;
}

function look(url, alt, U, from) {
  unlook();
  const el = Object.assign(document.createElement("div"), { id: "look", tabIndex: -1 });
  const box = Object.assign(document.createElement("div"), { className: "figure" });
  const img = Object.assign(document.createElement("img"), { src: url, alt, draggable: false });
  const keys = Object.assign(document.createElement("div"), { className: "v-meta keys-line", textContent: LOOK_KEYS });
  box.append(img);
  el.append(box, keys);
  document.body.append(el);
  looking = { el, from, zoom: zoomable(box, img, url, () => {}) };
  // a tap beside the image closes it; a drag that starts there pans
  let down = null;
  el.addEventListener("pointerdown", (e) => { down = e.target === img ? null : { x: e.clientX, y: e.clientY }; }, true);
  el.addEventListener("pointerup", (e) => { if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 4) unlook(); }, true);
  el.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (e.key === "Escape") unlook();
    else if (e.key === "p" && url.startsWith("data:")) note("the image is part of its page, with no address to keep it by; o opens it as a browser tab");
    else if (e.key === "p") { unlook(); route(new URL(url, location.href).href, U); }
    else if (e.key === "o") { unlook(); openInTab(url, hostOf(U)); }
    else return;
    e.preventDefault();
  });
  el.focus();
}

function unlook() {
  if (!looking) return;
  const { el, from } = looking;
  looking = null;
  el.remove();
  from?.focus();
}

// ---- the view types

// A desk frame loads once it is on screen: it is the board's, or the unit you are in holds it. Another unit's wait
// until the frames on screen and the session page have loaded, then load one at a time as the browser idles, so an open
// or a reload fetches first what it shows. A phone shows no desk, and opens a page in a frame of its own: its desk
// frames load once the tab is wide enough to show them, rather than every unit's pages loading and polling out of sight.
const unloaded = new Map(); // iframe, or a figure's img -> its view
const loading = new Map(); // those on their way, which the rest wait on -> their views
let idling = false;
const whenIdle = window.requestIdleCallback
  ? (f) => requestIdleCallback(f, { timeout: 1000 }) // a renderer kept busy may not idle for half a minute: a second at most
  : (f) => setTimeout(f); // Safari has none: the next task, then
function loadFrame(frame) {
  const view = unloaded.get(frame);
  unloaded.delete(frame);
  loadIn(frame, view);
}
// A peer's page has its lane to itself until it has loaded, or has taken PAGE_WAIT from a peer that answers a read
// meanwhile: a page slow to draw holds up no other.
const PAGE_WAIT = 1000;
const inLane = new Map(); // a frame on its way -> what lets its lane go
function loadIn(frame, view) {
  loading.set(frame, view);
  const host = peerOf(view.params.group);
  const shown = view.params.kind !== "session" && view.params.group === current;
  alone("page", host, () => {
    if (!loading.has(frame)) return;
    if (host && shown && view.params.group !== current) { // you went on while it waited
      loading.delete(frame);
      unloaded.set(frame, view);
      return loadShown();
    }
    frame.src = view.params.url;
    if (!host) return;
    return new Promise((leave) => {
      inLane.set(frame, { host, leave });
      setTimeout(() => inLane.has(frame) && refresh([], host).then(() => heldOf(host).unreachable || leave()), PAGE_WAIT);
    });
  });
}
// A peer's out of sight load only while it answers.
function loadShown() {
  if (phone()) return;
  const peer = ([, view]) => peerOf(view.params.group), coming = (host) => [...loading].some((x) => peer(x) === host);
  for (const [frame, view] of unloaded) if (!view.params.group || view.params.group === current) loadFrame(frame);
  const next = () => (phone() || coming(null) ? null : [...unloaded].sort((a, b) => !!peer(a) - !!peer(b))
    .find((x) => (!peer(x) || !coming(peer(x))) && !unit(x[1].params.group)?.unreachable));
  if (idling || !next()) return;
  idling = true;
  whenIdle(() => {
    idling = false;
    const x = next();
    if (x) { loadFrame(x[0]); loadShown(); }
  });
}
// A frame's load, or its leaving the tab before one.
function loaded(frame) {
  inLane.get(frame)?.leave();
  inLane.delete(frame);
  if (loading.delete(frame)) loadShown();
}
const blank = (iframe) => { try { return iframe.contentDocument?.URL === "about:blank"; } catch { return false; } };

function frame(element, view, { onClose } = {}) {
  const pane = document.createElement("div");
  pane.className = "pane";
  const iframe = document.createElement("iframe");
  unloaded.set(iframe, view);
  framed.set(iframe, view);
  iframe.addEventListener("load", () => {
    wire(iframe, view);
    if (!blank(iframe)) loaded(iframe); // the empty document a frame holds before its page counts for nothing
  });
  pane.append(iframe);
  element.append(pane);
  wireKeys(iframe, view);
  loadShown();
  const offGuard = view.guardClose(onClose ?? (() => { close(view.id); return false; }));
  return () => { offGuard(); unloaded.delete(iframe); loaded(iframe); pane.remove(); };
}

const tabMenu = (view) => [{ id: "tab", label: "Open in a browser tab", shortcut: "Ctrl+Alt+O", run: () => openInTab(view.params.url) }];
const types = {
  page: {
    title: (v) => v.title, minSize: { width: 720, height: 480 }, menu: tabMenu,
    mount: (el, view) => (isFigure(view.params.url) ? figure(el, view) : frame(el, view)),
  },
  // A diffview reflows badly when narrow, so it lays out wide and scales down instead.
  diff: { title: (v) => v.title, minSize: { width: 1180, height: 640 }, menu: tabMenu, mount: (el, view) => frame(el, view) },
  // The board is the whole tree's: one, floating over every unit, toggled rather than closed.
  board: {
    title: "board",
    minSize: { width: 900, height: 560 },
    menu: tabMenu,
    mount: (el, view) => frame(el, view, { onClose: () => { toggleBoard(); return false; } }),
  },
};

// ---- the rail: every unit

// A press on the rail holds the rail's redraw until the click it makes has landed, which a row drawn anew under the pointer
// would never hear.
let pressing = false, railDue = false;
$("rail").addEventListener("pointerdown", (e) => { pressing = e.button === 0; }, true);
addEventListener("click", () => { pressing = false; }, true);
const released = () => pressing && setTimeout(() => { // after the click
  pressing = false;
  if (railDue) render();
});
for (const type of ["pointerup", "pointercancel", "blur"]) addEventListener(type, released);
addEventListener("pointermove", (e) => (e.buttons & 1) || released(), true); // let go where no event of it came here

function render() {
  drawConn();
  if (!ws) return;
  const unitRow = (u) => {
    const box = Object.assign(document.createElement("div"), { className: `unit${u.number ? "" : " quiet"}${u.unlisted ? " unlisted" : ""}` });
    box.dataset.unit = u.unit;
    if (arrivals.has(u.unit)) { // drawn anew mid-wash, it goes on where it was
      box.classList.add("landed");
      box.style.animationDelay = `${-(performance.now() - arrivals.get(u.unit))}ms`;
      box.addEventListener("animationend", () => arrivals.delete(u.unit));
    }
    const b = document.createElement("button");
    b.className = `nav${u.unit === current ? " current" : ""}`;
    const key = u.number && u.number < 10, closable = !paneRefusal(u), pinnable = keepsPin(u);
    b.innerHTML = `<span class="mark"></span><span class="name"></span><span class="badges"></span><kbd class="cap"></kbd><span class="icons"></span>`;
    drawMark(b.querySelector(".mark"), u);
    b.querySelector(".name").textContent = u.title;
    if (key) Object.assign(b.querySelector(".cap"), { textContent: u.number, title: `ctrl+alt+${u.number}` });
    const { badges, facts } = rowIcons(u);
    b.querySelector(".badges").append(...badges);
    b.querySelector(".icons").append(...facts);
    if (u.session) b.dataset.session = u.session;
    else b.dataset.loose = "";
    b.onclick = () => frameUnit(u.unit);
    box.append(b);
    const tools = Object.assign(document.createElement("span"), { className: "tools" });
    if (pinnable) {
      const pin = iconButton("pin", u.place ? `pinned to ${u.place}: click to unpin` : "pin to the first free place on top (ctrl+alt+p, then a number, picks the place)",
        () => togglePin(u.unit));
      pin.classList.toggle("on", !!u.place);
      tools.append(pin);
    }
    if (closable) {
      const x = Object.assign(document.createElement("button"), { className: "close", textContent: "✕",
        title: "kill every tmux pane this session runs in, its shell too; a second click confirms (ctrl+alt+x)" });
      x.onclick = () => paneKey(closePanes, u.unit);
      tools.append(x);
    }
    if (tools.childElementCount) box.append(tools);
    if (u.dismissed) box.append(asideActs(u));
    else if (resumable(u)) {
      const resume = Object.assign(document.createElement("button"), { className: "resume", textContent: "resume",
        title: resumeTitle(u) });
      resume.onclick = () => paneKey(resumeIn, u.unit);
      box.append(resume);
    }
    if (u.unreachable && u.copy && !u.forked) {
      const fork = Object.assign(document.createElement("button"), { className: "resume", textContent: `fork onto ${home}`,
        title: forkTitle(u) });
      fork.onclick = () => paneKey(forkIn, u.unit);
      box.append(fork);
    }
    return box;
  };
  railDue = pressing;
  if (!pressing) {
    drawUsage();
    const unread = new Map(read.units.filter(unreadJobs).map((u) => [u.host ?? home, u.jobs_unread]));
    const said = [...unread].map(([host, why]) => `the jobs on ${host} could not be read: ${why}`).join("\n");
    if ($("jobs-unread").textContent !== said) $("jobs-unread").textContent = said;
    landStarts();
    const hits = found();
    if (hits) listFound(hits, unitRow);
    else listUnits(unitRow);
    drawView();
  }
  drawPeek();
  $("home-entry").classList.toggle("current", !current);
  // the board's entry sits on the rail alone, and says whose tickets it marks, or why the unit you are in has none
  const board = boardOf(), marking = boardUnit();
  $("board").classList.toggle("current", boardOpen && !!board);
  $("board").hidden = !board && !unit(current);
  $("board").querySelector(".key").textContent = !board ? "none here, in no tracker"
    : marking?.worked_on.length ? `ctrl+alt+b · marks ${marking.title}'s tickets` : "ctrl+alt+b";
  markBoard();
  drawSession();
  markSessionPages();
  for (const U of sessionPages.keys()) { drawSentState(U); showRuns(U); sessionTools(U); }
  drawTools();
  for (const [U, box] of boxes) showBox(box, unit(U));
  document.body.classList.toggle("bare", (bare() || starting()) && !(boardOpen && boardOf())); // the board floats over all as it is
  queued = queueItems();
  drawHome();
  drawQueue();
  if (starting()) $("bare").textContent = `${hostOf(current)} has not answered yet; its session opens here once it does`;
  else if (bare()) $("bare").textContent = `nothing of ${unit(current).title} is open beside its session page. Its lines there open a page, `
    + "ctrl+alt+shift+w the one minimized last.";
  drawPhone();
}

// A unit's state as a mark: a ring idle, turning while it works, filled where it needs you or waits on a run, red while
// it is blocked in its terminal, two rings where it is ready to hand off. Nothing for an ended session.
function drawMark(mark, u) {
  for (const k of ["state", "needs", "runs", "handoff", "ttyJob", "unreachable", "jobsUnread"]) delete mark.dataset[k];
  mark.title = "";
  if (!u?.state || u.state === "ended") return;
  mark.dataset.state = u.state;
  if (u.unreachable) mark.dataset.unreachable = "";
  const why = needs(u), waits = runs(u);
  if (why) mark.dataset.needs = "";
  const waiting = u.state === "idle" && waits.length;
  if (!why && waiting) mark.dataset.runs = "";
  const unread = unreadJobs(u);
  if (!why && !waiting && unread) mark.dataset.jobsUnread = "";
  mark.title = why ? `needs you: ${why.join(", ")}` : waiting ? `waiting on ${waits.map((r) => r.what).join("; ")}`
    : u.state === "idle" ? "idle, nothing on its page waits on you"
    : [STATE_WORDS[u.state] ?? u.state, u.waiting_for].filter(Boolean).join(": ");
  const ready = u.state === "idle" && u.handoff?.offer === "hand-off" && !u.handoff.behind && !u.handoff.unheard;
  if (ready && !("jobsUnread" in mark.dataset)) mark.dataset.handoff = "";
  if (ready) mark.title += "; ready to hand off";
  if (unread) mark.title += `; ${unread}`;
  if (u.tty_job) { // the purple dot alone, whatever else the state's own marks would draw; their words stay in the title
    for (const k of ["needs", "runs", "handoff", "jobsUnread"]) delete mark.dataset[k];
    mark.dataset.ttyJob = "";
    mark.title = `${waitsWords(u)}; ${mark.title}`;
  }
  if (u.unreachable) mark.title = `${notAnswering(u.host, u.unreachable)}, when it was ${mark.title}`;
}

// Shows `text`; a click copies `value` where there is one, and goes no further: the row it sits in stays put.
function copyable(el, text, value, title) {
  Object.assign(el, { textContent: text, title });
  if (!value) return el;
  el.dataset.copy = value;
  el.onclick = (e) => { e.stopPropagation(); copy(value, window, el); };
  return el;
}

// The rail's list: the units pinned on top, in their places, then the rest as the view orders and groups them; under
// them the hosts that do not answer, the loose pages, the ended, and last the units set aside, the latest used first.
// A click on a section's heading, or Enter on it, folds it to its heading and the count of its rows, and unfolds it
// again; this browser profile keeps which are folded.
const folded = new Set((() => { try { return JSON.parse(localStorage.getItem("hub:folded")) ?? []; } catch { return []; } })());
function section(id, label, rows, count = rows.length) {
  const shut = folded.has(id) && count > 0;
  const h = Object.assign(document.createElement("h2"), { className: "section" });
  h.dataset.section = id;
  const b = Object.assign(document.createElement("button"), { type: "button", className: "fold",
    title: shut ? `${count} folded away: a click shows them` : "a click folds this away to its heading" });
  b.setAttribute("aria-expanded", String(!shut));
  b.append(span("label", label), ...(shut ? [span("count", String(count))] : []));
  b.onclick = () => {
    if (!folded.delete(id)) folded.add(id);
    localStorage.setItem("hub:folded", JSON.stringify([...folded]));
    render();
    document.querySelector(`#rail h2[data-section="${CSS.escape(id)}"] .fold`)?.focus({ preventScroll: true });
  };
  h.append(b);
  return [h, ...(shut ? [] : rows)];
}
function listUnits(unitRow) {
  const heading = (text) => Object.assign(document.createElement("h2"), { textContent: text });
  const pins = numbered().filter((u) => u.place), rest = numbered().filter((u) => !u.place);
  const under = [...starts.values()].map((s) => ({ s, ...(unit(s.unit) ?? { host: s.host, project: projectNamed(s.project) }) }));
  const groups = railView.group ? [...new Set([...rest, ...under].map(viewGroup))].sort((a, b) => a.localeCompare(b))
    : [""];
  const focused = document.activeElement?.closest?.("#rail h2.section")?.dataset.section;
  $("units").replaceChildren(...pins.map(unitRow),
    ...groups.flatMap((g) => {
      const mine = (u) => !railView.group || viewGroup(u) === g;
      const rows = [...rest.filter(mine).map(unitRow), ...under.filter(mine).map((x) => startRow(x.s))];
      return g ? section(`${railView.group}:${g}`, g, rows) : rows;
    }));
  const down = silentHosts().map((h) => [`down:${h.host}`, notAnswering(h.host, h.unreachable),
    (u) => u.host === h.host && u.session && u.state !== "ended", true]);
  const lists = [...down, ["loose", "no session", (u) => !u.session], ["ended", "ended", (u) => u.state === "ended" && !u.dismissed],
    ["aside", "set aside", (u) => u.dismissed && (!u.unreachable || u.state === "ended")]];
  $("aside-units").replaceChildren(...lists.flatMap(([id, name, holds, always]) => {
    const units = state.units.filter((u) => !u.number && holds(u) && (!u.unlisted || leaving.has(u.unit)));
    return units.length || always ? section(id, name, id === "ended" ? endedRows(units, unitRow) : units.map(unitRow), units.length) : [];
  }));
  $("host-moves").replaceChildren(...hostMoves(heading));
  $("rail").style.setProperty("--host-ch", Math.max(0, ...(read.hosts ?? []).map((h) => h.host.length)));
  document.querySelector("#rail h2.section .fold")?.setAttribute("data-cap", "e"); // ctrl+alt+e's, shown with the rail's keys
  if (focused) document.querySelector(`#rail h2[data-section="${CSS.escape(focused)}"] .fold`)?.focus({ preventScroll: true });
}

// A start's row: its first prompt's first line as its title, and under it what its host is at; a failed one says why,
// with its dismissal and, where no session came of it, the form again. A click goes to its session once there is one.
const START_PHASES = { asked: "asking the hub to start it", environment: "loading the project's environment",
  session: "waiting for the session to register" };
// The project a session in `path` joins on the rail, as the hub names it: its directory's name, a leading dot dropped.
const projectNamed = (path) => path.replace(/\/+$/, "").split("/").pop().replace(/^\.+/, "");
function startRow(s) {
  const box = Object.assign(document.createElement("div"), { className: `unit starting${s.error ? " failed" : ""}` });
  box.dataset.ask = s.ask;
  const b = Object.assign(document.createElement("button"), { className: "nav" });
  b.innerHTML = `<span class="mark"></span><span class="name"></span><span class="badges"></span><kbd class="cap"></kbd><span class="icons"></span>`;
  b.querySelector(".mark").dataset.state = s.error ? "failed" : "starting";
  b.querySelector(".name").textContent = s.prompt.trim().split("\n")[0] || `new session in ${s.shown}`;
  const where = [s.shown, s.host !== home && `on ${s.host}`, s.harness, s.profile, s.model, s.effort, s.mode].filter(Boolean).join(" · ");
  // a reason's first clause, before its advice; the whole, and where its first prompt went, in the row's tooltip
  b.querySelector(".icons").append(span("phase", s.error ? s.error.split("; ")[0] : START_PHASES[s.phase ?? "asked"]));
  b.title = [s.error ? `failed start: ${s.error}` : "starting", where, s.prompt.trim() && `first prompt: ${s.prompt.trim()}`,
    s.kept].filter(Boolean).join("\n");
  b.onclick = () => unit(s.unit) && frameUnit(s.unit);
  box.append(b);
  if (!s.error) return box;
  const acts = Object.assign(document.createElement("div"), { className: "acts" });
  const act = (className, words, title, run) => Object.assign(actButton(className, words, title), { onclick: run });
  if (!unit(s.unit)) acts.append(act("again", "start again", `the start form as this start had it${s.prompt.trim() ? ", its first prompt in it" : ""}`, () => startAgain(s)));
  acts.append(act("close", "dismiss", "take this failed start off the rail", () => { starts.delete(s.ask); render(); mayReloadTab(); }));
  box.append(acts);
  return box;
}

// What a row says of its unit, each an icon and a number or a word, its meaning in its title. Beside its title, what
// asks for you: a --tty job waiting on you, its open questions and to-dos, the pages agents opened since you were last
// in it, the runs it waits on, a handoff it is ready for. Under it, in columns that line up from row to row: when its
// last turn ended, its context use, its host where there are several, and its session's name, which a click copies.
// The rest of the unit is in its detail, beside the rail on hover.
// Lucide's icons (ISC licence).
const RAIL_ICONS = {
  pin: '<path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/>',
  question: '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  todo: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="m9 12 2 2 4-4"/>',
  page: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
  hourglass: '<path d="M5 22h14"/><path d="M5 2h14"/><path d="M17 22v-4.172a2 2 0 0 0-.586-1.414L12 12l-4.414 4.414A2 2 0 0 0 7 17.828V22"/><path d="M7 2v4.172a2 2 0 0 0 .586 1.414L12 12l4.414-4.414A2 2 0 0 0 17 6.172V2"/>',
  handoff: '<path d="m15 17 5-5-5-5"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/>',
  terminal: '<path d="m4 17 6-6-6-6"/><path d="M12 19h8"/>',
  back: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/>',
  unlist: '<path d="M11 12H3"/><path d="M16 6H3"/><path d="M16 18H3"/><path d="m19 10-4 4"/><path d="m15 10 4 4"/>',
  relist: '<path d="M11 12H3"/><path d="M16 6H3"/><path d="M16 18H3"/><path d="M18 9v6"/><path d="M21 12h-6"/>',
  alarm: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  server: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>',
};
const railIcon = (name) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${RAIL_ICONS[name]}</svg>`;
function iconButton(name, title, act) {
  const b = Object.assign(document.createElement("button"), { type: "button", className: name, title });
  b.innerHTML = railIcon(name);
  b.onclick = (e) => { e.stopPropagation(); act(); };
  return b;
}
// Under the row of a unit set aside, in its resume's place.
function asideActs(u) {
  const acts = span("aside-acts", "");
  const act = (name, words, run) => {
    const b = iconButton(name, u.unreachable ? `${words}: not while its host does not answer` : words, run);
    b.setAttribute("aria-disabled", String(!!u.unreachable));
    acts.append(b);
  };
  act("back", `bring it back (ctrl+alt+d in it)${resumable(u) ? `: ${resumeTitle(u)}` : u.state === "ended" ? ", among the ended" : ", into the numbers"}`,
    () => bringBack(u.unit));
  if (u.unlisted) act("relist", "put it back on the list of those set aside (ctrl+alt+shift+d in it)", () => setListed(u.unit, true));
  else act("unlist", "take it off this list (ctrl+alt+shift+d in it): its page and transcript stay, and the search still finds it",
    () => setListed(u.unit, false));
  if (u.unlisted) acts.lastChild.append("put back");
  return acts;
}
function rowIcons(u) {
  const item = (name, text, title, cls) => {
    const el = span(`ic ${cls}`, "", title);
    el.innerHTML = railIcon(name);
    el.append(text);
    return el;
  };
  const plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
  const out = [], facts = [], n = u.needs_you ?? {}, opened = fresh(u).length, waits = u.state === "idle" ? runs(u) : [];
  if (u.state === "waiting") out.push(item("alarm", "blocked", `blocked in its terminal${u.waiting_for ? `: ${u.waiting_for}` : ""}`, "blocked"));
  if (u.tty_job) out.push(item("terminal", u.tty_job.job, waitsWords(u), "tty"));
  if (n.questions) out.push(item("question", String(n.questions), plural(n.questions, "open question"), "needs"));
  if (n.todos) out.push(item("todo", String(n.todos), plural(n.todos, "to-do"), "needs"));
  if (opened) out.push(item("page", String(opened), `${plural(opened, "page")} an agent opened since you were last here`, "new"));
  const unread = u.state === "idle" && unreadJobs(u);
  if (waits.length || unread) out.push(item("hourglass", `${waits.length || ""}${unread ? "?" : ""}`,
    [waits.length && `waiting on ${waits.map((r) => r.what).join("; ")}`, unread].filter(Boolean).join("; "), "runs"));
  if (u.state === "idle" && u.handoff?.offer === "hand-off" && !u.handoff.behind && !u.handoff.unheard) out.push(item("handoff", "", "ready to hand off", "handoff"));
  // ago and ctx hold their column on a row that has neither, so the columns after them line up
  const when = span("ago", u.last ? ago(u.last) : "", u.last ? `last turn ended ${dayClock(u.last * 1000)}` : undefined);
  if (u.last) when.dataset.at = u.last;
  facts.push(when, u.context ? contextUse(u.context) : span("ctx", ""));
  if ((read.hosts ?? []).length > 1) facts.push(item("server", u.host, `runs on ${u.host}`, "host"));
  const id8 = u.session?.slice(0, 8), name = u.short || id8;
  if (u.called) facts.push(copyable(span("called", ""), u.called, u.called, "what the session is called, the same through every handoff, move and rename: a click copies it"));
  if (name && !(u.called && name === id8)) facts.push(copyable(span("sid", ""), name, name === id8 ? u.session : name,
    name === id8 ? `session ${u.session}: a click copies it` : "the session's name: a click copies it"));
  if (u.unreachable && u.copy) facts.push(span("copy", `copy, ${u.copy.state} ${dayClock(u.copy.at * 1000)}`, copyWords(u)));
  if (u.forked) facts.push(span("forked", `forked on ${u.forked.on}`, forkedWords(u)));
  if (u.released) facts.push(span("released", `released to ${u.released.to}`, releasedWords(u)));
  return { badges: out, facts };
}

// A row's detail, beside the rail, half a second after the pointer comes to rest on it: its whole title, its status
// line, its state in words, its tree and session id, each of which a click copies, and when the hub first saw it.
let peeked = null, peekTimer = null;
function drawPeek() {
  const u = peeked && unit(peeked), box = peeked && document.querySelector(`#rail .unit[data-unit="${CSS.escape(peeked)}"]`);
  if (!u || !box || phone()) return $("peek").classList.remove("on");
  const p = $("peek");
  p.replaceChildren(span("title", u.title), ...(saidLine(u) ? [span("said", saidLine(u))] : []),
    span("state", (box.querySelector(".mark").title || box.querySelector(".mark").dataset.tip) || (u.state === "ended" ? "ended" : u.session ? "" : "pages no session opened")));
  const ids = span("ids", "");
  if (u.tree) ids.append(copyable(span("tree", ""), u.tree, u.tree, `the tree it works on${u.repo ? ` in ${u.repo}` : ""}: a click copies it`));
  if (u.session) ids.append(copyable(span("session", ""), u.session, u.session, "a click copies the session id"));
  if (u.started) ids.append(span("started", `first seen ${dayClock(u.started * 1000)}`));
  p.append(ids);
  const rail = $("rail").getBoundingClientRect(), row = box.getBoundingClientRect();
  p.style.left = `${rail.right + 6}px`;
  p.style.top = `${Math.max(8, Math.min(row.top, innerHeight - p.offsetHeight - 8))}px`;
  p.classList.add("on");
}
function peekAt(U) {
  clearTimeout(peekTimer);
  if (U === peeked) return;
  if (!U) { peekTimer = setTimeout(() => { peeked = null; drawPeek(); }, 150); return; }
  peekTimer = setTimeout(() => { peeked = U; drawPeek(); }, peeked ? 0 : 500);
}
addEventListener("pointerdown", () => { pinning = false; }, true);

// The dot beside "hub", there while something is amiss: whether a peer answers too slowly, or else does not answer at all,
// each named with why in its tip. This hub's own stream lost turns it the alarm's (#status).
function drawConn() {
  const peers = silentHosts(), dot = document.querySelector("#rail .conn");
  dot.dataset.peers = peers.some((h) => h.unreachable.slow) ? "slow" : peers.length ? "gone" : "";
  dot.title = peers.map(({ host, unreachable: { why, slow } }) =>
    (why?.startsWith(`${host} `) ? why : `${silent(host, slow)}${why ? `: ${why}` : ""}`)).join("\n");
}

// The rail's tooltips: an overlay just below its control, centred on it, half a second after the pointer comes to rest
// there, in the stead of the browser's own. Whatever draws the rail or a row's detail writes a title as anywhere else,
// and it becomes the control's data-tip as it lands. The rail is drawn anew on every event, so a tip stays up over the
// control that took its place with the same words.
function tipped(root) {
  for (const el of [root, ...root.querySelectorAll("[title]")]) {
    if (!el.hasAttribute?.("title")) continue;
    el.dataset.tip = el.title;
    el.removeAttribute("title");
  }
}
const titled = new MutationObserver((changes) => { for (const c of changes) if (c.target.isConnected) tipped(c.target); });
for (const host of [$("rail"), $("peek"), $("view-filter")]) {
  tipped(host);
  titled.observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
}
let tipTimer = null;
function tipAt(el) {
  const tip = $("tip");
  clearTimeout(tipTimer);
  if (el && tip.classList.contains("on") && el.dataset.tip === tip.textContent) return;
  tip.classList.remove("on");
  if (!el?.dataset.tip || phone()) return;
  tipTimer = setTimeout(() => {
    if (!el.isConnected) return;
    tip.textContent = el.dataset.tip;
    tip.classList.add("on");
    const r = el.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = `${Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2))}px`;
    tip.style.top = `${r.bottom + 6 + h > innerHeight ? r.top - 6 - h : r.bottom + 6}px`; // above where below runs off
  }, 500);
}
for (const host of [$("rail"), $("peek"), $("view-filter")]) {
  host.addEventListener("mouseover", (e) => tipAt(e.target.closest("[data-tip]")));
  host.addEventListener("mouseleave", () => tipAt(null));
}
$("rail").addEventListener("mouseover", (e) => peekAt(e.target.closest(".unit")?.dataset.unit ?? null));
$("rail").addEventListener("mouseleave", () => peekAt(null));
$("peek").addEventListener("mouseover", () => clearTimeout(peekTimer));
$("peek").addEventListener("mouseleave", () => peekAt(null));

// The rail's view: one row of icons under the search, each a toggle, its words in its tooltip: the three orders, at
// work on top, the two groupings, the filter, which carries the count of the hosts and projects it leaves out and
// names them on hover, and the reset once the view is not the default. Ctrl+alt+v opens it and puts the keyboard on
// it: ← → (h l) move along it, Enter or Space toggles, a control's letter, shown while the keyboard is there or ctrl+alt
// is held, toggles it at once, and Esc puts the keyboard back where it was, the view open.
let viewOpen = localStorage.getItem("hub:view:open") === "1";
let viewFrom = null; // what had the keyboard before the view took it
function toggleViewPanel() {
  if (viewOpen && !$("view").contains(document.activeElement)) return enterView(); // open, the keyboard elsewhere: to it
  viewOpen = !viewOpen;
  localStorage.setItem("hub:view:open", viewOpen ? "1" : "0");
  showFilters(false);
  drawView();
  if (viewOpen) enterView();
  else leaveView();
}
function enterView() {
  if (!$("view").contains(document.activeElement)) viewFrom = document.activeElement;
  $("view").querySelector("button")?.focus();
}
function leaveView() {
  const back = viewFrom;
  viewFrom = null;
  if ($("view").contains(document.activeElement) || $("view-filter").contains(document.activeElement)) document.activeElement.blur();
  back?.focus?.();
}
// Lucide's icons (ISC licence), the view's own.
const VIEW_ICONS = {
  started: '<path d="M10 12h11"/><path d="M10 18h11"/><path d="M10 6h11"/><path d="M4 10h2"/><path d="M4 6h1v4"/><path d="M6 18H4c0-1 2-2 2-3s-1-1.5-2-1"/>',
  activity: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  prompted: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  working: '<path d="M21 12a9 9 0 1 1-6.219-8.56"/>',
  host: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>',
  project: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  filter: '<path d="M10 20a1 1 0 0 0 .553.895l2 1A1 1 0 0 0 14 21v-7a2 2 0 0 1 .517-1.341L21.74 4.67A1 1 0 0 0 21 3H3a1 1 0 0 0-.742 1.67l7.225 7.989A2 2 0 0 1 10 14z"/>',
  reset: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
};
const viewIcon = (name) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${VIEW_ICONS[name]}</svg>`;
// What the view can be set to: each control's id (data-pill, which the tests drive), its key, its icon or words,
// whether it is taken, what it means, and what a click does. A host's or project's control is taken while it is left out.
function viewChoices() {
  const live = state.units.filter((u) => u.session && u.state !== "ended" && !u.unreachable);
  const hosts = [...new Set(live.map((u) => u.host))].sort(), projects = [...new Set(live.map(projectOf))].sort();
  const leaves = (kind, name) => {
    const id = `${kind}:${name}`, out = railView.hidden.includes(id);
    return { id, label: name, on: out, tip: out ? `${name}'s sessions are left out: a click lists them again` : `a click leaves ${name}'s sessions out`,
      act: () => setView({ hidden: out ? railView.hidden.filter((h) => h !== id) : [...railView.hidden, id] }) };
  };
  const left = [...hosts.map((h) => `host:${h}`), ...projects.map((p) => `project:${p}`)].filter((id) => railView.hidden.includes(id));
  return {
    sorts: Object.entries(SORTS).map(([k, v]) => ({ id: `sort:${k}`, key: v.key, icon: k, on: railView.sort === k, tip: `order: ${v.tip}`,
      act: () => setView({ sort: k }) })),
    working: { id: "working", key: "w", icon: "working", on: railView.working,
      tip: "at work on top: the sessions at work first, the order under them as it is", act: () => setView({ working: !railView.working }) },
    groups: ["host", "project"].map((g) => ({ id: `group:${g}`, key: g[0] === "h" ? "o" : "g", icon: g, on: railView.group === g,
      tip: railView.group === g ? `grouped by ${g}: a click lists them as one` : `a heading for each ${g}, its sessions under it`,
      act: () => setView({ group: railView.group === g ? "" : g }) })),
    filter: { id: "filters", key: "f", icon: "filter", on: left.length > 0, count: left.length,
      tip: left.length ? `left out: ${left.map((id) => id.split(":").slice(1).join(":")).join(", ")}. A click picks what to leave out`
        : "a click picks hosts or projects to leave out", act: () => showFilters(!filterShown()) },
    leaves: [...(hosts.length > 1 ? hosts.map((h) => leaves("host", h)) : []), ...projects.map((p) => leaves("project", p))],
    reset: { id: "reset", key: "r", icon: "reset", on: false,
      tip: "back to the default view: every session, grouped by project, in the order the hub first saw them", act: () => setView({ ...VIEW }) },
  };
}
// One kind of control: a toggle button, washed while taken, its letter in a key cap.
function toggle(c, content) {
  const b = Object.assign(document.createElement("button"), { type: "button", className: `toggle${c.on ? " on" : ""}`, title: c.tip, onclick: c.act });
  b.dataset.pill = c.id;
  b.setAttribute("aria-pressed", String(!!c.on));
  b.append(...content, ...(c.key ? [Object.assign(document.createElement("kbd"), { className: "cap", textContent: c.key })] : []));
  if (c.key) b.dataset.key = c.key;
  return b;
}
const iconOf = (name) => Object.assign(document.createElement("span"), { className: "icon", innerHTML: viewIcon(name) });

function drawView() {
  const button = $("view-button");
  button.classList.toggle("on", viewChanged());
  button.setAttribute("aria-expanded", String(viewOpen));
  const panel = $("view");
  const focused = [panel, $("view-filter")].some((p) => p.contains(document.activeElement)) ? document.activeElement.dataset.pill : null;
  panel.hidden = !viewOpen;
  if (!viewOpen) return;
  const v = viewChoices();
  const group = (items) => {
    const g = Object.assign(document.createElement("span"), { className: "icons-group", role: "group" });
    g.append(...items.map((c) => toggle(c, [iconOf(c.icon)])));
    return g;
  };
  const bar = Object.assign(document.createElement("div"), { className: "bar", role: "toolbar" });
  bar.append(group(v.sorts), group([v.working]), group(v.groups),
    group([v.filter]), ...(viewChanged() ? [group([v.reset])] : []));
  if (v.filter.count) bar.querySelector('[data-pill="filters"]').append(span("count", String(v.filter.count)));
  panel.replaceChildren(bar);
  if (filterShown()) drawFilters(v);
  if (focused) document.querySelector(`#view [data-pill="${CSS.escape(focused)}"], #view-filter [data-pill="${CSS.escape(focused)}"]`)?.focus();
}
// The filter's detail, opened from it: every host and project as the same toggle, in a list over the rail just under the
// filter, taken while left out; ← → ↑ ↓ (h j k l) move, Esc goes back to the filter.
const filterShown = () => !$("view-filter").hidden;
function showFilters(open) {
  $("view-filter").hidden = !open;
  if (open) { drawView(); $("view-filter").querySelector("button")?.focus(); }
  else if ($("view-filter").contains(document.activeElement)) $("view").querySelector('[data-pill="filters"]')?.focus();
}
function drawFilters(v) {
  const list = $("view-filter");
  list.replaceChildren(...v.leaves.map((c) => toggle(c, [span("name", c.label)])));
  const at = $("view").querySelector('[data-pill="filters"]').getBoundingClientRect();
  list.style.top = `${at.bottom + 4}px`;
  list.style.left = `${Math.max(6, at.left)}px`;
}
// The keys inside the view and its filter's list: moving along, a control's letter, leaving.
function viewKeys(e) {
  if (e.ctrlKey || e.altKey || e.metaKey) return;
  const inList = e.currentTarget === $("view-filter");
  const all = [...e.currentTarget.querySelectorAll("button")], at = all.indexOf(document.activeElement);
  const step = { ArrowLeft: -1, ArrowUp: -1, h: -1, k: -1, ArrowRight: 1, ArrowDown: 1, l: 1, j: 1 }[e.key];
  const keyed = !inList && all.find((b) => b.dataset.key === e.key);
  if (step) all[(at + step + all.length) % all.length]?.focus();
  else if (e.key === "Home" || e.key === "End") all[e.key === "Home" ? 0 : all.length - 1]?.focus();
  else if (keyed) { keyed.focus(); keyed.click(); }
  else if (e.key === "Escape") inList ? showFilters(false) : leaveView();
  else return;
  e.preventDefault();
  e.stopPropagation();
}
$("view").addEventListener("keydown", viewKeys);
$("view-filter").addEventListener("keydown", viewKeys);
document.addEventListener("pointerdown", (e) => { if (filterShown() && !e.target.closest("#view-filter, #view [data-pill=filters]")) showFilters(false); }, true);
$("view-button").onclick = toggleViewPanel;

// The sections' headings from the keyboard: ctrl+alt+e puts it on the heading of the section you are in, else the
// first; ↑ ↓ (j k) move between headings, Enter or Space folds or opens one, Esc puts the keyboard back.
let sectionsFrom = null;
function enterSections() {
  const headings = [...document.querySelectorAll("#rail h2.section .fold")];
  if (!headings.length) return note("the rail has no section to fold");
  if (!$("rail").contains(document.activeElement)) sectionsFrom = document.activeElement;
  const mine = document.querySelector(`#rail .unit[data-unit="${CSS.escape(current ?? "")}"]`);
  const before = mine && headings.filter((h) => h.compareDocumentPosition(mine) & Node.DOCUMENT_POSITION_FOLLOWING).pop();
  (before ?? headings[0]).focus();
}
$("rail").addEventListener("keydown", (e) => {
  if (!e.target.matches?.("h2.section .fold") || e.ctrlKey || e.altKey || e.metaKey) return;
  const headings = [...document.querySelectorAll("#rail h2.section .fold")], at = headings.indexOf(e.target);
  const step = { ArrowUp: -1, k: -1, ArrowDown: 1, j: 1 }[e.key];
  if (step) headings[(at + step + headings.length) % headings.length].focus();
  else if (e.key === "Escape") { e.target.blur(); sectionsFrom?.focus?.(); sectionsFrom = null; }
  else return;
  e.preventDefault();
  e.stopPropagation();
});

// ---- the homepage: with no unit selected, the sessions by project, one project in view at a time

// A project is the repository its sessions work in, as the hub names it (a unit's repo); the sessions outside any form
// one more, which has nowhere to start a session and no board. Only the shown accounts' sessions are in state.units.
const WEEK = 7 * 86400;
const live = (u) => u.session && u.state !== "ended" && !u.dismissed;
let homeProject = localStorage.getItem("hub:home:project"); // the project picked last in this browser, by its repo
let homeWhole = false; // the picked project's every session and ticket unfolded, until another is picked
let numbersOpen = false; // the fold of numbers, closed at every load
const atHome = () => !current && !(boardOpen && boardOf());

function goHome() {
  if (boardOpen) showBoard(false);
  enter(null);
  if ($("work").contains(document.activeElement)) document.activeElement.blur(); // a page out of sight takes no keys
}

// The 15 midnights that bound the last 14 days, today's included.
function midnights() {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  d.setDate(d.getDate() - 13);
  return [...Array(15)].map((_, i) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + i) / 1000);
}
// A session's start is its unit's first page the hub still keeps (a unit's first): the hub records no start of its own.
const startedPerDay = (units, at = midnights()) => at.slice(0, -1).map((day, i) => units.filter((u) => u.first >= day && u.first < at[i + 1]).length);
const tally = (xs) => [...Map.groupBy(xs, (x) => x)].map(([k, v]) => [k, v.length]).sort((a, b) => b[1] - a[1]);

function projectsOf(units) {
  const groups = Map.groupBy(units.filter((u) => u.session && !u.found), (u) => u.repo || "");
  return [...groups].map(([repo, us]) => {
    const byLast = us.toSorted((a, b) => (b.last ?? 0) - (a.last ?? 0));
    const week = us.filter((u) => u.last > now() - WEEK);
    return { repo, name: repo || "no repo", live: byLast.filter(live), rest: byLast.filter((u) => !live(u)).slice(0, 6),
      latest: byLast[0].last ?? 0, week: week.length, board: byLast.find((u) => u.board)?.board ?? null,
      boardUnit: byLast.find((u) => u.board)?.unit, perDay: startedPerDay(us),
      trees: tally(week.map((u) => u.tree).filter(Boolean)).slice(0, 6), tickets: tally(week.flatMap((u) => u.worked_on ?? [])).slice(0, 8) };
  }).sort((a, b) => b.live.length - a.live.length || b.latest - a.latest);
}

// Redrawn on every render, and put in only when something on it changed; the button the keyboard is on keeps it, as long
// as the new page has one that reads the same. A time the ticker moves on is no change.
let homeDrawn = "";
const homeSig = (n) => n.outerHTML.replace(/(data-at="[^"]*">)[^<]*/g, "$1");
function drawHome() {
  document.body.classList.toggle("at-home", atHome());
  if (!atHome() || phone()) return;
  readReports();
  const h = builder(document), P = projectsOf(state.units);
  if (homeProject === QUEUE && queueHolds()) return drawQueueHome(h, P);
  const p = homeProject === REPORTS && reports?.length ? null
    : P.find((x) => x.repo === homeProject) ?? P.toSorted((a, b) => b.latest - a.latest)[0] ?? (reports?.length ? null : undefined);
  const page = p !== undefined ? homeOf(h, P, p) : h("div", { className: "home" }, h("p", { className: "none" },
    "No session to show yet. ", h("button", { className: "start", textContent: "start a session", onclick: () => openStarter() })));
  if (homeSig(page) === homeDrawn) return;
  homeDrawn = homeSig(page);
  const on = $("home").contains(document.activeElement) ? homeSig(document.activeElement) : null;
  $("home").replaceChildren(page);
  if (on) [...page.querySelectorAll("button, a")].find((e) => homeSig(e) === on)?.focus({ preventScroll: true });
}

// The queue picked: in the right pane, an element of its own the queue draws, which the home's own redraw
// moves over and never rebuilds.
function drawQueueHome(h, P) {
  const page = h("div", { className: "home" }, h("nav", { className: "plist", ariaLabel: "projects" }, ...queueEntry(h, true), ...P.map(pickOf(h, null)),
    ...reportsEntry(h, P, false)), h("section", { className: "pane queue-slot" }));
  if (homeSig(page) !== homeDrawn || !queueRoot.isConnected) {
    homeDrawn = homeSig(page);
    const had = queueRoot.contains(document.activeElement) ? document.activeElement : null;
    page.querySelector(".queue-slot").replaceWith(queueRoot);
    $("home").replaceChildren(page);
    had?.focus();
  }
}

function homeOf(h, P, p) {
  if (!p) return h("div", { className: "home" }, h("nav", { className: "plist", ariaLabel: "projects" }, ...queueEntry(h, false), ...P.map(pickOf(h, p)), ...reportsEntry(h, P, true)),
    reportsPane(h), ...agentHours(h), numbers(h));
  const pick = pickOf(h, p);
  const shown = Math.min(6, p.live.length);
  const behind = [p.live.length > shown && `${p.live.length - shown} more live`, p.rest.length && "ended",
    p.trees.length + p.tickets.length > 0 && "tickets"].filter(Boolean).join(", ");
  const whole = h("button", { className: "q link more", textContent: homeWhole ? "fold" : behind, onclick: () => { homeWhole = !homeWhole; render(); } });
  return h("div", { className: "home" },
    h("nav", { className: "plist", ariaLabel: "projects" }, ...queueEntry(h, false), ...P.map(pick), ...reportsEntry(h, P, false)),
    h("section", { className: "pane" },
      h("div", { className: "top" }, h("div", {}, h("h2", { textContent: p.name }),
        h("div", { className: "q", textContent: `${p.live.length} live · ${p.week} active in 7 days` })), sparkline(h, p)),
      h("div", { className: "foot" },
        ...(p.repo ? [h("button", { className: "start", textContent: "start a session here", onclick: () => openStarter(p.repo) })] : []),
        ...(p.board ? [h("button", { className: "q link", textContent: "board", onclick: () => openBoard(p.board, p.boardUnit) })] : [])),
      homeWhole ? projectWhole(h, p) : h("div", { className: "rows" }, ...p.live.slice(0, shown).map((u) => sessionRow(h, u)),
        ...(p.live.length ? [] : [h("div", { className: "q", textContent: "no live session" })])),
      ...(homeWhole || behind ? [h("div", { className: "foot" }, whole)] : [])),
    ...agentHours(h), numbers(h));
}

const pickOf = (h, p) => (x) => h("button", { className: x === p ? "current" : "",
  onclick: () => { homeProject = x.repo; homeWhole = false; localStorage.setItem("hub:home:project", x.repo); render(); } },
  h("span", { textContent: x.name }), h("span", { className: "q", textContent: x.live.length || "" }));

// ---- the reports: every page a scheduled job rewrites and names in its job run log line (run-log --page), the
// home's last entry. The look is a click on a report's "seen", which the hub keeps as a line in ~/logs/looks.jsonl.

const REPORTS = "\u0000reports"; // homeProject while the reports are picked, which no repo is named
let reports = null; // the hub's reports (/api/reports), as last read
let reportDays = 14; // how many days back their changes and looks go, as the hub said
let reportsRead = 0; // when they were, in ms: read again at home once a minute has passed, and after a look
function readReports() {
  if (Date.now() - reportsRead < 60_000) return;
  reportsRead = Date.now();
  hubFetch("/api/reports").then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) { ({ reports, days: reportDays } = d); render(); } }, () => {});
}
function reportsEntry(h, P, picked) {
  if (!reports?.length) return [];
  const fresh = reports.filter((r) => r.fresh).length;
  return [...(P.length ? [h("div", { className: "sep" })] : []),
    h("button", { className: picked ? "current" : "",
      onclick: () => { homeProject = REPORTS; localStorage.setItem("hub:home:project", REPORTS); render(); } },
    h("span", { textContent: "reports" }),
    h("span", { className: fresh ? "q new" : "q", textContent: fresh || "", title: `${fresh} changed since you looked` }))];
}

function reportsPane(h) {
  const fresh = reports.filter((r) => r.fresh).length;
  return h("section", { className: "pane reports" },
    h("div", { className: "top" }, h("div", {}, h("h2", { textContent: "reports" }),
      h("div", { className: "q", textContent: `${fresh} changed since you looked · ${reports.length} reports` }))),
    ...[...Map.groupBy(reports, (r) => r.group)].flatMap(([group, rs]) => [h("h3", { textContent: group }), ...rs.map((r) => reportRow(h, r))]),
    h("div", { className: "q legend" }, `the last ${reportDays} days: a tick per change, `, h("i", { className: "tick" }), "one you have not looked at since, a dot per look"));
}

// What the report says now: its last run's failure, else its headline beside what it was at the last look.
function reportSays(h, r) {
  if (r.last_run.outcome === "fail") return h("span", { className: "q what failed", textContent: `last run failed: ${r.last_run.reason ?? ""}` });
  const was = new Map(r.was ?? []);
  return h("span", { className: "q what" }, ...(r.headline ?? []).flatMap(([label, value], i) => [
    ...(i ? [" · "] : []),
    was.has(label) && was.get(label) !== value ? h("b", { textContent: `${was.get(label)} → ${value}` }) : `${value}`, ` ${label}`]));
}

// The last days the hub sends: a tick per change, in the accent where no look came after it, and a dot per look.
function reportStrip(h, r) {
  const W = 200, t1 = now(), t0 = t1 - reportDays * 86400, x = (t) => (2 + ((t - t0) / (t1 - t0)) * (W - 4)).toFixed(1);
  const svg = h("div", { className: "days", title: `the last ${reportDays} days: ${r.changes.length} changes, ${r.looks.length} looks` });
  svg.innerHTML = `<svg viewBox="0 0 ${W} 22" preserveAspectRatio="none" aria-hidden="true"><line class="base" x1="0" x2="${W}" y1="13.5" y2="13.5"/>`
    + r.changes.map((t) => `<line class="chg${r.looked == null || t > r.looked ? " unseen" : ""}" x1="${x(t)}" x2="${x(t)}" y1="2" y2="13"/>`).join("")
    + r.looks.map((t) => `<circle class="look" cx="${x(t)}" cy="18" r="2.6"/>`).join("") + "</svg>";
  return svg;
}

function reportRow(h, r) {
  const fresh = r.fresh;
  const justNow = r.looked != null && now() - r.looked < 120;
  const seen = h("button", { className: "seen", dataset: { job: r.job }, title: "you looked at it now: the next change marks it again",
    onclick: async () => {
      const answer = await post(home, "/api/look", { job: r.job });
      if (answer.ok) { ({ reports, days: reportDays } = answer); reportsRead = Date.now(); render(); }
    } }, placeIcon(document, justNow ? "check" : "eye", "1.1em"), "seen");
  const when = (label, at) => { const el = h("span", { className: "ago", textContent: at ? ago(at) : "never" }); if (at) el.dataset.at = at; return [label, el]; };
  return h("div", { className: `rrow${fresh ? "" : " quiet"}` },
    h("span", { className: "rmark", dataset: { fresh }, title: fresh ? "changed since you last looked" : "nothing new since you looked" }),
    h("div", { className: "name" },
      h("a", { className: "t", href: "/f" + r.page.split("/").map(encodeURIComponent).join("/"), target: "_blank", textContent: r.title, title: r.page }),
      reportSays(h, r)),
    reportStrip(h, r),
    h("span", { className: "q when" }, ...when("changed ", r.changed), " · ", ...when("looked ", r.looked)), seen);
}

// ---- what waits on you: one item per question or to-do of every host's sessions, and per life item lifelog lists, in
// the home under its first entry and over any view (ctrl+alt+space). A judgment, which the hub reads, grades each
// item; a mark the user puts on an item (let go, placed by hand) is kept by the item's host with the item as it
// stood, and lapses once the item changes.

const QUEUE = "\u0000queue"; // homeProject while the queue is picked, which no repo is named
const MIN = 60, HOUR = 3600;
const Q = {
  view: localStorage.getItem("hub:queue:view") === "plan" ? "plan" : "next", // the few to start now, or the matrix to plan on
  project: "", sel: null, open: false, last: null,
  sent: new Map(), // item id → {at, text} once the hub typed it into the session's pane
  failed: new Map(), // item id → why the hub refused
  drafts: new Map(), // item id → what is typed in its field
  fields: new Map(), // item id → its field, drawn again as the same element, since a file being saved goes into it
  marking: new Map(), // item id → the mark sent and not yet answered, laid over the hub's
};
const KINDS = { question: "question", todo: "to do", life: "" };
const LIFE_NAMES = { followup: "Jarvis", moodle: "Moodle", kusss: "KUSSS", primary: "calendar" };
const lifeName = (source) => LIFE_NAMES[source] ?? source;

// Where an item sits is [urgent, important], each 0 or 1: as the user placed it, else as its judgment grades it (0 to
// 3; 2 and 3 are urgent, or important); none where nothing judged it. The quadrants are in the matrix's reading order,
// and the next view takes its few from the first three.
const QUADRANTS = [[1, 1, "urgent, important", "start these first"], [0, 1, "important", "important, not urgent: give it a time"],
  [1, 0, "urgent", "urgent, not important: quick, or hand it on"], [0, 0, "neither", "let it go, or keep it for a slow day"]];
const NEXT_FEW = 3;
const graded = (j) => (j ? [+(j.urgent >= 2), +(j.important >= 2)] : null);
const quadrantOf = (place) => (place ? QUADRANTS.findIndex(([u, im]) => u === place[0] && im === place[1]) : QUADRANTS.length);
const byPlace = (a, b) => quadrantOf(a.place) - quadrantOf(b.place) || b.score - a.score || a.since - b.since;

// Every item, each with its host, its id there (which its mark and its judgment are kept by), and its sig: the item as
// it stands, which a mark kept under another sig no longer holds. A title and a detail are HTML, as the hub renders a
// question's. What the rail shows already (a session blocked in its terminal, a job waiting on a touch, a turn to read)
// is no item.
function queueItems() {
  const out = [];
  const add = (host, local, sigOf, item) => {
    const id = `${host}\u0000${local}`, sig = JSON.stringify(sigOf);
    const kept = Q.marking.has(id) ? Q.marking.get(id) : read.queue?.[id];
    const mark = kept?.sig === sig ? kept : {};
    const judgment = read.judged?.[local] ?? null;
    out.push({ ...item, host, local, id, sig, judgment, dismissed: !!mark.dismissed, placed: !!mark.place,
      place: mark.place ?? graded(judgment), score: judgment ? judgment.urgent + judgment.important : 0 });
  };
  for (const u of state.units) {
    if (!u.session || u.unreachable || !["idle", "busy", "waiting"].includes(u.state)) continue;
    const of = { unit: u.unit, u, project: u.project || "no project", context: u.title, since: u.last || u.started || now() };
    for (const a of u.asks ?? [])
      add(u.host, `${keyOf(u.unit)}/${a.handle}`, [a.headline, a.options.map((o) => o.letter), a.written], { ...of, ...a, title: a.headline, since: a.written || of.since });
  }
  for (const l of read.life?.items ?? []) {
    if (l.at) continue; // an appointment is a time to be somewhere: appointments() lists it
    add(l.host, `life/${l.id}`, [l.title, l.due], { kind: "life", source: l.source, project: lifeName(l.source), context: lifeName(l.source),
      title: escQ(l.title), detail: escQ(l.detail ?? ""), due: l.due ?? null, since: l.due ?? now() });
  }
  return out;
}
const escQ = (text) => String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const textOf = (markup) => Object.assign(document.createElement("div"), { innerHTML: markup }).textContent;

// The appointments of the next two days still ahead, at their time, apart from what is ranked.
const appointments = () => (read.life?.items ?? []).filter((l) => l.at && l.at > now() - 15 * MIN).sort((a, b) => a.at - b.at);

const queueShown = (all) => all.filter((i) => !i.dismissed && (!Q.project || i.project === Q.project)).sort(byPlace);
const nextOf = (list) => list.filter((i) => quadrantOf(i.place) < 3).slice(0, NEXT_FEW);

// ---- words

const agoQ = (t) => { const s = now() - t; return s < HOUR ? `${Math.max(1, Math.round(s / MIN))} min` : s < 48 * HOUR ? `${Math.round(s / HOUR)} h` : `${Math.round(s / 86400)} d`; };
const untilQ = (t) => { const s = t - now(); return s < 0 ? `${agoQ(t)} ago` : s < HOUR ? `in ${Math.max(1, Math.round(s / MIN))} min` : s < 48 * HOUR ? `in ${Math.round(s / HOUR)} h` : `in ${Math.round(s / 86400)} d`; };
const whenQ = (i) => (i.kind === "life" ? (!i.due ? "" : i.due < now() ? `overdue ${agoQ(i.due)}` : `due ${untilQ(i.due)}`) : `waiting ${agoQ(i.since)}`);
const metaQ = (i) => [i.kind === "life" ? i.context : i.project, KINDS[i.kind], whenQ(i)].filter(Boolean).join(" · ");
const dayTime = (t) => { const d = new Date(t * 1000); return `${d.toDateString() === new Date().toDateString() ? "today" : d.toLocaleDateString([], { weekday: "short" })} ${clock(d)}`; };
const gradeTip = (i) => (i.placed ? `placed here by you; 0 puts it where ${i.judgment ? "its judgment has it" : "it was, unjudged"}`
  : i.judgment ? `urgent ${i.judgment.urgent} of 3, important ${i.judgment.important} of 3${i.judgment.why ? `: ${i.judgment.why}` : ""}`
  : "not judged yet: 1 to 4 places it");

// ---- acting on an item: the same in the next view and the plan, in the home and over any view

const QUEUE_ICONS = {
  attach: '<path d="m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551"/>',
  send: '<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/>',
  enter: '<path d="m10 17 5-5-5-5"/><path d="M15 12H3"/><path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4"/>',
  pane: '<path d="m7 11 2-2-2-2"/><path d="M11 13h4"/><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/>',
  x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/>',
  done: '<path d="M20 6 9 17l-5-5"/>',
  open: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  plan: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
  next: '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
  step: '<path d="m9 18 6-6-6-6"/>',
};
const qIcon = (name) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${QUEUE_ICONS[name]}</svg>`;
const qel = (tag, props = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "dataset") Object.assign(n.dataset, v);
    else if (k === "html") n.innerHTML = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) n.setAttribute(k === "className" ? "class" : k, v === true ? "" : v);
  }
  n.append(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false && x !== ""));
  return n;
};
// A key, shown beside its control while ctrl is held alone (below), and nowhere otherwise.
const qk = (key) => qel("kbd", { className: "q-k" }, key);
const qbutton = (icon, label, title, onclick, { cls = "", key = null } = {}) =>
  qel("button", { className: `q-btn ${cls}`, title, html: `${qIcon(icon)}${label ? `<span>${label}</span>` : ""}`, onclick }, key && qk(key));

// A mark, laid over the hub's at once and sent to the item's host, which answers with every mark it keeps.
async function markItem(i, change) {
  const kept = Q.marking.get(i.id) ?? read.queue?.[i.id];
  const mark = { ...(kept?.sig === i.sig ? kept : {}), ...change, sig: i.sig };
  Q.marking.set(i.id, mark);
  drawQueue(true);
  const a = await inTurn(i.host, () => post(i.host, "/api/queue", { id: i.local, sig: i.sig, ...change }));
  if (a.ok) read.queue = { ...Object.fromEntries(Object.entries(read.queue ?? {}).filter(([id]) => !id.startsWith(`${i.host}\u0000`))),
    ...Object.fromEntries(Object.entries(a.queue).map(([id, m]) => [`${i.host}\u0000${id}`, m])) };
  else note(`the hub kept no mark: ${a.error}`);
  if (Q.marking.get(i.id) === mark) Q.marking.delete(i.id); // else you marked it again meanwhile
  drawQueue(true);
}
function dismiss(i) {
  Q.last = i;
  markItem(i, { dismissed: true });
}
// The last let go: this tab's last, else the one whose mark is newest, as a reload leaves it.
function undoDismiss(i = Q.last ?? queueItems().filter((x) => x.dismissed).sort((a, b) => (read.queue?.[b.id]?.at ?? 0) - (read.queue?.[a.id]?.at ?? 0))[0]) {
  if (!i) return note("nothing let go to bring back");
  Q.last = null;
  Q.sel = i.id;
  markItem(i, { dismissed: false });
}
function switchIn(i) {
  if (i.kind === "life") return note(`${textOf(i.title)}: a life item has no session`);
  closeQueue();
  frameUnit(i.unit);
}
async function toPane(i) {
  const a = await post(i.host, "/api/jump", { unit: i.unit });
  note(a.ok ? `jumped to ${a.pane ?? "its pane"}` : `not jumped: ${a.error}`);
}
function openLink(i) {
  const link = i.links?.[0];
  if (!link) return note("it links nothing to open");
  open(tabUrl(link.href, i.host), "_blank", "noopener");
}
async function sendTo(i, text) {
  text = text.trim();
  if (!text) return false;
  Q.failed.delete(i.id);
  const a = await post(i.host, "/api/type", { unit: i.unit, text });
  if (a.ok) {
    Q.sent.set(i.id, { at: now(), text });
    if (Q.drafts.get(i.id)?.trim() === text) Q.drafts.delete(i.id); // else you typed on meanwhile
  }
  else Q.failed.set(i.id, a.error);
  drawQueue(true);
  mayReloadTab();
  return a.ok;
}
// The line the session page's own batch sends for an answer: the handle, then the letter or the words.
const answerOf = (i, letter) => `${i.handle}: ${letter}`;
const typeable = (i) => i.kind !== "life" && i.u?.state === "idle";
function queueView(view) {
  Q.view = view;
  localStorage.setItem("hub:queue:view", view);
  drawQueue(true);
  (Q.open ? overlay.querySelector(".qc") : queueRoot).focus();
}

// Why an item is where it is and the first small step into it, as its judgment says; what it asks, its recap and the
// artefacts it leans on as its session page shows them, its options, a field typed straight into its session's pane,
// and its actions.
function itemHead(i, tag) {
  return [qel("p", { className: "q" }, metaQ(i)), qel(tag, { className: "q-head", html: i.title }), judgedLines(i)];
}
function judgedLines(i) {
  if (!i.judgment) return qel("p", { className: "q-why unjudged" }, i.placed ? "placed by you, not judged" : "not judged yet");
  return [i.judgment.why && qel("p", { className: "q-why" }, i.judgment.why),
    i.judgment.step && qel("p", { className: "q-step", title: "the first small step into it" }, qel("span", { html: qIcon("step") }), i.judgment.step)];
}
// An item's field, its picker, which a phone attaches a file with, and the line that says how a file's saving goes.
function fieldOf(i) {
  if (Q.fields.has(i.id)) return Q.fields.get(i.id);
  const field = qel("textarea", { className: "q-field", rows: 2, spellcheck: "true",
    placeholder: i.kind === "question" ? (i.options?.length ? "a letter picks an option, or your own words" : "your answer") : "how it went" });
  field.addEventListener("input", () => Q.drafts.set(i.id, field.value));
  const said = qel("p", { className: "q-said", role: "status", hidden: true });
  const attach = (files) => saveInto(field, i.host, keyOf(i.unit), files, (text, refused = false) => {
    said.textContent = text;
    said.hidden = false;
    said.classList.toggle("bad", refused);
  });
  takesFiles(field, attach);
  const picker = qel("input", { type: "file", multiple: true, hidden: true, onchange: () => {
    if (picker.files.length) attach([...picker.files]);
    picker.value = ""; // the same file picked again is a change too
  } });
  const held = { field, picker, said };
  Q.fields.set(i.id, held);
  return held;
}
function answerer(i, { after = () => {} } = {}) {
  const sent = Q.sent.get(i.id), failed = Q.failed.get(i.id), can = typeable(i);
  const { field, picker, said } = fieldOf(i), draft = Q.drafts.get(i.id) ?? "";
  if (field.value !== draft) field.value = draft;
  const go = async () => { if (await sendTo(i, field.value)) { said.hidden = true; after(i); } };
  field.onkeydown = (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); if (!e.repeat) go(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); field.closest("[data-keys]")?.focus(); }
  };
  const pick = (o) => { field.value = `${answerOf(i, o.letter)} `; Q.drafts.set(i.id, field.value); field.focus(); };
  return qel("div", { className: "q-answer" },
    i.detail && qel("p", { className: "q-detail", html: i.detail }),
    i.recap && qel("div", { className: "q-recap prose", html: i.recap }),
    i.links?.length ? qel("div", { className: "q-links" }, i.links.map((l, n) => qel("a", { href: tabUrl(l.href, i.host), target: "_blank", rel: "noopener",
      title: `opens ${textOf(l.text)} in a tab of its own` }, qel("span", { html: qIcon("open") }), qel("span", {}, l.text), !n && qk("v")))) : null,
    i.options?.length ? qel("div", { className: "q-options" }, i.options.map((o) => qel("button", { className: "q-opt",
      title: `puts "${answerOf(i, o.letter)}" in the field, for your words after it; ctrl+enter sends it` , onclick: () => pick(o) },
      qel("b", {}, o.letter), qel("span", { html: o.text })))) : null,
    can && [field, picker, said],
    !can && i.kind !== "life" && qel("p", { className: "q-said" }, "The session is at work: its pane takes words once its turn ends."),
    sent && qel("p", { className: "q-said" }, `sent ${now() - sent.at < MIN ? "just now" : `${agoQ(sent.at)} ago`}: ${sent.text}`),
    failed && qel("p", { className: "q-said bad" }, `not sent: ${failed}`),
    qel("div", { className: "q-acts" },
      can && qbutton("send", "send", "types what the field holds into the session's pane, and presses Enter", go, { cls: "solid", key: "ctrl+enter" }),
      can && qbutton("attach", "upload", "a file from this device, which goes into the field as the path the hub saved it under", () => picker.click()),
      i.kind === "todo" && can && qbutton("done", "done", `tells the session it is done: types "${i.handle}: done"`, async () => { if (await sendTo(i, `${i.handle}: done`)) after(i); }, { key: "o" }),
      i.kind !== "life" && qbutton("enter", "switch in", "into the session: its page, and its box to type in", () => switchIn(i), { key: "enter" }),
      i.kind !== "life" && qbutton("pane", "pane", "moves your terminal to the session's tmux pane", () => toPane(i), { cls: "ghost", key: "g" }),
      qbutton("x", "let go", `off the list until it changes${i.kind === "life" ? "" : "; the session is not told"}`, () => { after(i); dismiss(i); }, { cls: "ghost", key: "x" })));
}

// The keys of a list: j k move, Enter switches in, a letter picks an option, r goes to the field, o tells a to-do's
// session it is done, g goes to its pane, v opens what it links, x lets it go, u brings the last let go back, 1 to 4
// place it in a quadrant and 0 back where its judgment has it, p swaps the next view and the plan.
function listKeys(e, list, { field, after = () => {} } = {}) {
  if (e.ctrlKey || e.altKey || e.metaKey || e.target.matches("textarea, input")) return;
  if (e.key === "Enter" && e.target.closest("button, a, summary")) return; // the press of what the keyboard is on
  const i = list.find((x) => x.id === Q.sel), at = list.indexOf(i);
  const move = (step) => { Q.sel = list[Math.max(0, Math.min(list.length - 1, at + step))]?.id; drawQueue(true); };
  const place = (q) => i && markItem(i, { place: q === null ? null : QUADRANTS[q].slice(0, 2) });
  const act = {
    j: () => move(1), ArrowDown: () => move(1), k: () => move(-1), ArrowUp: () => move(-1),
    Enter: () => i && switchIn(i),
    g: () => i && i.kind !== "life" && toPane(i),
    v: () => i && openLink(i),
    x: () => { if (!i) return; after(i); dismiss(i); },
    u: () => undoDismiss(),
    r: () => field()?.focus(),
    o: () => i?.kind === "todo" && typeable(i) && sendTo(i, `${i.handle}: done`).then((ok) => ok && after(i)),
    p: () => queueView(Q.view === "plan" ? "next" : "plan"),
    1: () => place(0), 2: () => place(1), 3: () => place(2), 4: () => place(3), 0: () => place(null),
  }[e.key];
  const opt = !act && i?.options?.find((o) => o.letter === e.key);
  if (act) { if (!e.repeat || ["j", "k", "ArrowDown", "ArrowUp"].includes(e.key)) act(); } // held down, x would let go of one after another
  else if (opt) { const f = field(); if (f) { f.value = `${answerOf(i, opt.letter)} `; Q.drafts.set(i.id, f.value); f.focus(); } }
  else return;
  e.preventDefault();
  e.stopPropagation();
}

// The keys show once ctrl has been held alone for 400 ms, and go at any other key, a pointer press, or ctrl let go.
let keysAfter = 0;
const keysOff = () => { clearTimeout(keysAfter); document.body.classList.remove("q-keys-on"); };
addEventListener("keydown", (e) => {
  if (e.repeat && e.key === "Control") return;
  if (e.key === "Control" && !e.altKey && !e.shiftKey && !e.metaKey) keysAfter = setTimeout(() => document.body.classList.add("q-keys-on"), 400);
  else keysOff();
}, true);
addEventListener("keyup", (e) => { if (e.key === "Control") keysOff(); }, true);
addEventListener("pointerdown", keysOff, true);
addEventListener("blur", keysOff);

function whereFilter(all) {
  const live = all.filter((i) => !i.dismissed), projects = [...new Set(live.map((i) => i.project))].sort();
  if (projects.length < 2) return null;
  const pill = (on, label, title, set, count) => qel("button", { className: `q-pill${on ? " on" : ""}`, title, onclick: () => { set(); drawQueue(true); } },
    label, qel("span", { className: "n" }, ` ${count}`));
  return qel("div", { className: "q-controls" }, projects.map((p) => pill(Q.project === p, p, Q.project === p ? "every project and source again" : `only what ${p} holds`,
    () => { Q.project = Q.project === p ? "" : p; }, live.filter((i) => i.project === p).length)));
}

function dismissedLine(all) {
  const gone = all.filter((i) => i.dismissed);
  if (!gone.length) return null;
  return qel("details", { className: "q-dismissed" }, qel("summary", { className: "q", title: "what you let go; each comes back on its own once it changes" }, `${gone.length} let go`),
    gone.map((i) => qel("div", { className: "q-gone" }, qel("span", { html: i.title }),
      qbutton("undo", "back", "back on the list", () => undoDismiss(i), { cls: "ghost" }))));
}

function failedLines() {
  const failed = read.life?.failed ?? [], judging = read.judgedFailed ?? [];
  return [failed.length ? qel("p", { className: "q-said bad", title: failed.map((f) => `${f.source}: ${f.why}`).join("\n") },
    `lifelog listed nothing from ${failed.map((f) => lifeName(f.source)).join(", ")}`) : null,
  judging.length ? qel("p", { className: "q-said bad", title: judging.join("\n") }, "some judgments could not be read") : null];
}

function appointmentStrip() {
  const ahead = appointments();
  return ahead.length ? qel("div", { className: "q-appts" }, ahead.map((a) => qel("span", { className: "q-appt", title: `${a.detail}, ${untilQ(a.at)}` },
    qel("b", { className: "v-num" }, dayTime(a.at)), qel("span", {}, a.title)))) : null;
}

function markOf(i) {
  const m = qel("span", { className: "mark q-mark" });
  if (i.kind === "life") m.dataset.life = i.source;
  else drawMark(m, i.u);
  return m;
}

// ---- the home's first entry, and the queue it opens in the home's right pane

// The entry is there while the queue holds anything, an item let go or an appointment included, as the reports' is.
let queued = []; // the items as the last render built them, which the home's entry and the queue's draw read
const queueHolds = () => queued.length > 0 || appointments().length > 0;
function queueEntry(h, picked) {
  if (!queueHolds()) return [];
  const list = queueShown(queued), next = nextOf(list), judged = list.filter((i) => i.place).length;
  return [h("button", { className: `queue-entry${picked ? " current" : ""}`,
    title: `${list.length} wait on you, ${judged} of them judged: the few to start now first, the rest one key away. ctrl+alt+space opens it over any view`,
    onclick: () => { homeProject = QUEUE; localStorage.setItem("hub:home:project", QUEUE); render(); } },
  h("span", { textContent: "waiting on you" }),
  h("span", { className: next.length ? "q new" : "q", textContent: next.length ? `${next.length} now · ${list.length}` : String(list.length || "") })),
  h("div", { className: "sep" })];
}

// Once `i` is answered, or as it is let go, the one after it is in hand, the keyboard on the list; unless you went on to
// another before the answer came.
const advance = (list, root) => (i) => {
  if (Q.sel !== i.id || (Q.drafts.get(i.id) && document.activeElement?.matches(".q-field"))) return; // or typed on in its field
  const at = list().findIndex((x) => x.id === i.id);
  Q.sel = (list()[at + 1] ?? list()[at - 1])?.id;
  drawQueue(true);
  root()?.focus();
};
const queueRoot = qel("section", { className: "pane qv", tabindex: "0", "data-keys": "" });
let rootList = [];
const rootAfter = advance(() => rootList, () => queueRoot);
queueRoot.addEventListener("keydown", (e) => listKeys(e, rootList, { field: () => queueRoot.querySelector(".q-hand textarea, .q-card.current textarea"), after: rootAfter }));

// The next view: the few judged worth starting now, each with why and its first step, the one in hand open; the rest
// are the plan's, one key away.
function nextView(all, focusRoot, { after } = {}) {
  const list = queueShown(all), next = nextOf(list), rest = list.length - next.length, unjudged = list.filter((i) => !i.place).length;
  if (!next.some((i) => i.id === Q.sel)) Q.sel = next[0]?.id ?? null;
  const card = (i) => {
    const on = i.id === Q.sel;
    return qel("article", { className: `q-card${on ? " current" : ""}${Q.sent.has(i.id) ? " sent" : ""}`, dataset: { id: i.id } },
      qel("div", { className: "q-crow", role: "button", title: on ? gradeTip(i) : `${gradeTip(i)}; a click opens it`,
        onclick: () => { Q.sel = i.id; drawQueue(true); focusRoot().focus(); } },
      markOf(i), qel("span", { className: "q-crow-text" }, itemHead(i, "h3")), on && qk("j k")),
      on && answerer(i, { after }));
  };
  return [qel("div", { className: "q-top" },
    qel("div", {}, qel("h2", {}, "waiting on you"),
      qel("p", { className: "q" }, next.length ? `${next.length} to start now${rest ? `, ${rest} more in the plan` : ""}${unjudged ? `, ${unjudged} not judged` : ""}`
        : `${list.length} wait, ${unjudged} of them not judged`)),
    qbutton("plan", "plan", "every item on the urgent × important matrix, where you place an item or let it go", () => queueView("plan"), { key: "p" })),
  appointmentStrip(), ...failedLines(),
  next.length ? qel("div", { className: "q-cards" }, next.map(card))
    : qel("p", { className: "q-empty" }, list.length ? "Nothing judged is worth starting now. The plan holds the rest: place an item there to bring it here." : "Nothing waits on you.")];
}

// The plan: every item on the matrix, the unjudged apart, the item in hand beside them.
function planView(all, focusRoot, { after } = {}) {
  const list = queueShown(all);
  if (!list.some((i) => i.id === Q.sel)) Q.sel = list[0]?.id ?? null;
  const i = list.find((x) => x.id === Q.sel);
  // a div, not a button: Chromium starts no drag from a button
  const row = (x) => qel("div", { role: "button", className: `q-drow${x.id === Q.sel ? " current" : ""}${Q.sent.has(x.id) ? " sent" : ""}`, draggable: "true",
    dataset: { id: x.id }, title: gradeTip(x),
    ondragstart: (e) => e.dataTransfer.setData("text/plain", x.id),
    onclick: () => { Q.sel = x.id; drawQueue(true); focusRoot().focus(); } },
  markOf(x), qel("span", { className: "q-title", html: x.title }), x.id === Q.sel ? qk("j k") : null,
  qel("span", { className: "q-meta" }, [x.kind === "life" ? x.context : x.project, whenQ(x)].filter(Boolean).join(" · ")));
  const drop = (place) => ({
    ondragover: (e) => { e.preventDefault(); e.currentTarget.classList.add("over"); },
    ondragleave: (e) => e.currentTarget.classList.remove("over"),
    ondrop: (e) => { e.preventDefault(); const x = list.find((y) => y.id === e.dataTransfer.getData("text/plain")); if (x) markItem(x, { place }); } });
  const quad = ([u, im, name, hint], q) => {
    const here = list.filter((x) => quadrantOf(x.place) === q);
    return qel("section", { className: "qd-q", ...drop([u, im]) },
      qel("h3", { className: "q", title: `${hint}. Drag an item here, or ${q + 1} moves the highlighted one` }, qel("span", { className: "qd-name" }, name),
        qk(String(q + 1)), qel("span", { className: "qd-sum" }, here.length ? String(here.length) : "")),
      here.map(row));
  };
  const unjudged = list.filter((x) => !x.place);
  return [qel("div", { className: "q-top" },
    qel("div", {}, qel("h2", {}, "plan"), qel("p", { className: "q" }, `${list.length} wait on you${unjudged.length ? `, ${unjudged.length} not judged` : ""}`)),
    qbutton("next", "next", "the few to start now, each with why and its first step", () => queueView("next"), { key: "p" })),
  whereFilter(all), ...failedLines(),
  qel("div", { className: "qd-body" },
    qel("div", {},
      qel("div", { className: "qd-grid" }, QUADRANTS.map(quad)),
      unjudged.length ? qel("section", { className: "qd-unjudged", ...drop(null) },
        qel("h3", { className: "q", title: "what no judgment places yet: 1 to 4 places the highlighted one" }, qel("span", { className: "qd-name" }, "not judged"),
          qel("span", { className: "qd-sum" }, String(unjudged.length))), unjudged.map(row)) : null),
    qel("div", { className: "q-hand" }, i ? [itemHead(i, "h3"), answerer(i, { after })] : qel("p", { className: "q-empty" }, list.length ? "" : "Nothing waits on you."),
      dismissedLine(all)))];
}

function drawQueueView(root, all, focusRoot, how = {}) {
  const view = Q.view === "plan" ? planView(all, focusRoot, how) : nextView(all, focusRoot, how);
  root.dataset.view = Q.view;
  root.replaceChildren(...view.flat().filter(Boolean));
  return Q.view === "plan" ? queueShown(all) : nextOf(queueShown(all));
}

// ---- the overlay: the same, over any view

const overlay = qel("div", { id: "queue-overlay" });
document.body.append(overlay);
overlay.addEventListener("pointerdown", (e) => { if (e.target === overlay) closeQueue(); });
for (const host of [overlay, queueRoot]) {
  tipped(host);
  titled.observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
  host.addEventListener("mouseover", (e) => tipAt(e.target.closest("[data-tip]")));
  host.addEventListener("mouseleave", () => tipAt(null));
}
// Open, it keeps the keyboard, as a dialog does: a view under it that takes focus once it has loaded (a unit's box, a
// page in a frame) would take the keys meant for it.
document.addEventListener("focusin", (e) => { if (Q.open && !overlay.contains(e.target)) overlay.querySelector(".qc")?.focus(); });
function toggleQueue() { Q.open ? closeQueue() : openQueue(); }
function openQueue() {
  Q.from = document.activeElement;
  Q.open = true;
  drawQueue(true);
  overlay.querySelector(".qc")?.focus();
}
function closeQueue() {
  if (!Q.open) return;
  Q.open = false;
  drawQueue(true);
  Q.from?.focus?.();
}
function drawOverlay(all) {
  overlay.classList.toggle("on", Q.open);
  if (!Q.open) return overlay.replaceChildren();
  const focusRoot = () => overlay.querySelector(".qc");
  let list = [];
  const next = advance(() => list, focusRoot);
  const box = qel("div", { className: "qc", role: "dialog", "aria-label": "what waits on you", tabindex: "0", "data-keys": "",
    onkeydown: (e) => { if (e.key === "Escape" && !e.target.matches("textarea")) { e.preventDefault(); e.stopPropagation(); return closeQueue(); }
      listKeys(e, list, { field: () => box.querySelector(".q-hand textarea, .q-card.current textarea"), after: next }); } });
  const body = qel("div", { className: "qc-body" });
  list = drawQueueView(body, all, focusRoot, { after: next });
  box.dataset.view = Q.view;
  box.append(body, qel("button", { className: "qc-close", title: "closes it; ctrl+alt+space opens it again", "aria-label": "close", html: qIcon("x") }, qk("esc")));
  box.querySelector(".qc-close").onclick = closeQueue;
  overlay.replaceChildren(box);
}

// Both drawn anew on every render of the tab's, and put in only where something they show changed; nothing redraws
// under a field being typed in but what the user did there.
let queueDrawn = "";
function drawQueue(force = false) {
  const focus = document.activeElement, at = [focus?.selectionStart, focus?.selectionEnd];
  if (!force && focus?.matches?.("textarea") && (overlay.contains(focus) || queueRoot.contains(focus))) return;
  const all = force ? (queued = queueItems()) : queued, atHomeQueue = atHome() && homeProject === QUEUE && queueRoot.isConnected;
  const sig = JSON.stringify([all.map((i) => [i.id, i.sig, i.dismissed, i.place, i.judgment, i.u?.state]), appointments().map((a) => a.id),
    read.life?.failed, read.judgedFailed, Q.sel, Q.view, Q.project, Q.open, [...Q.sent.keys()], [...Q.failed], atHomeQueue, Math.floor(now() / MIN)]);
  if (!force && sig === queueDrawn) return;
  queueDrawn = sig;
  // the keyboard stays with the list it was in, whatever of it was redrawn
  const inside = Q.open && overlay.contains(focus) ? () => overlay.querySelector(".qc") : queueRoot.contains(focus) ? () => queueRoot : null;
  if (atHomeQueue) rootList = drawQueueView(queueRoot, all, () => queueRoot, { after: rootAfter });
  drawOverlay(all);
  if (inside && document.activeElement !== focus) {
    // a field typed in while the hub's answer about an item came goes on: the next letters are the list's keys else
    if (focus.isConnected && focus.matches(".q-field")) focus.focus(), focus.setSelectionRange(...at);
    else inside()?.focus();
  }
  document.querySelectorAll(":is(.q-drow, .q-card).current").forEach((r) => r.scrollIntoView({ block: "nearest" }));
}

// When a session last finished a turn, which the rail's ticker moves on as it does the rail's.
function agoOf(h, u) {
  const el = h("span", { className: "q ago", textContent: u.last ? ago(u.last) : "" });
  if (u.last) el.dataset.at = u.last;
  return el;
}

// A session's row goes into its unit, as its row on the rail does.
function sessionRow(h, u) {
  const row = h("button", { className: `srow${live(u) ? "" : " quiet"}`, title: `session ${u.session}`, onclick: () => frameUnit(u.unit) },
    h("span", { className: "mark" }), h("span", { className: "t", textContent: u.title }), agoOf(h, u));
  drawMark(row.firstChild, u);
  return row;
}

// Everything of a project: every live session, the latest set aside or ended, the week's ticket trees and tickets.
function projectWhole(h, p) {
  const chips = (xs) => h("div", { className: "chips" }, ...xs.map(([t, n]) => h("span", { textContent: t, title: `${n} session${n === 1 ? "" : "s"} this week` })));
  return h("div", { className: "detail" },
    h("div", {}, h("h3", { textContent: "live sessions" }), ...(p.live.length ? p.live.slice(0, 30).map((u) => sessionRow(h, u)) : [h("div", { className: "q", textContent: "none" })]),
      ...(p.live.length > 30 ? [h("div", { className: "q", textContent: `${p.live.length - 30} more on the rail` })] : [])),
    ...(p.rest.length ? [h("div", {}, h("h3", { textContent: "set aside or ended, latest" }), ...p.rest.map((u) => sessionRow(h, u)))] : []),
    ...(p.trees.length + p.tickets.length ? [h("div", {},
      ...(p.trees.length ? [h("h3", { textContent: "ticket trees this week" }), chips(p.trees)] : []),
      ...(p.tickets.length ? [h("h3", { textContent: "tickets worked on this week" }), chips(p.tickets)] : []))] : []));
}

// Every figure but the picked project's sparkline, in one fold: the hub's starts per day by account first, then the
// rest.
function numbers(h) {
  const units = state.units.filter((u) => u.session && !u.found), L = units.filter(live);
  const fig = (label, ...kids) => h("figure", {}, h("h3", { textContent: label }), ...kids);
  const name = (u) => h("button", { className: "one", textContent: u.title, title: `session ${u.session}`, onclick: () => frameUnit(u.unit) });
  const bars = (rows, max, className = "bars") => h("div", { className }, ...rows.flatMap(([what, n, tone, shown]) => [
    typeof what === "string" ? h("span", { className: "q one", textContent: what, title: what }) : name(what),
    toned(h("div", { className: "bar" }, h("i", { style: `width:${100 * n / max}%` })), tone),
    h("span", { className: "q", textContent: shown ?? n })]));
  const toned = (el, tone) => { if (tone) el.dataset.tone = tone; return el; };
  const or = (rows, none, draw) => (rows.length ? draw(rows) : h("div", { className: "q", textContent: none }));
  const models = tally(L.map((u) => u.context?.model).filter(Boolean)), hosts = tally(L.map((u) => u.host));
  const contexts = L.filter((u) => u.context).sort((a, b) => b.context.used_percentage - a.context.used_percentage);
  const tone = (pct) => (pct < 50 ? null : pct < 75 ? "ahead" : "over"); // as a session's meter on the rail has it
  const idle = L.filter((u) => u.state === "idle" && u.last).sort((a, b) => a.last - b.last).slice(0, 5);
  const down = silentHosts().map((x) => x.host);
  const d = h("details", { className: "numbers", open: numbersOpen }, h("summary", { className: "q", textContent: "numbers" }),
    h("div", { className: "band" }, startsByAccount(h, units),
      fig("live sessions per model", or(models, "none reports its model", (r) => bars(r, r[0][1])))),
    h("div", { className: "grid" },
      fig("context in use, per live session", or(contexts, "no live session reports its context", (r) =>
        bars(r.map((u) => [u, u.context.used_percentage, tone(u.context.used_percentage), `${Math.floor(u.context.used_percentage)}%`]), 100, "bars ctx"))),
      fig("idle the longest", or(idle, "no live session is idle", (r) =>
        h("div", { className: "idle" }, ...r.flatMap((u) => [agoOf(h, u), name(u)])))),
      fig("live sessions per host", or(hosts, "none", (r) => bars(r, r[0][1])),
        ...(down.length ? [h("div", { className: "q", textContent: `${down.join(", ")} did not answer` })] : []))));
  d.ontoggle = () => (numbersOpen = d.open);
  return d;
}

// ---- the agent hours by week, as the hub's --agent-hours counts them (`container-hub --help`): the figures it marks for it a line each, a point a
// week, or every figure as a table; what the hours went on, by week and by role; and the tickets that took the most of
// them. What the figures, the roles and the parts are is its to say.

let hoursTable = false;
const oneDecimal = (n) => n?.toFixed(1) ?? "–";
const dayOf = (at) => new Date(at * 1000).toLocaleDateString([], { day: "numeric", month: "short" });

function agentHours(h) {
  const found = read.agent_hours;
  if (!found) return [];
  const rows = [["week from", ...found.figures.map((f) => f.head)],
    ...[["last 7 days", found.last_7_days], ...found.weeks.toReversed().map((w) => [dayOf(w.from), w])]
      .map(([name, w]) => [name, ...found.figures.map((f) => oneDecimal(w[f.key]))])];
  const tickets = [["ticket", "repo", "hours", ""], ...found.tickets.map((t) => [t.title, t.repo, oneDecimal(t.hours), t.became])];
  const went = wentTables(found);
  const text = [rows, ...went, tickets].map((t) => t.map((r) => r.join("\t")).join("\n")).join("\n\n");
  const cells = (tag, row) => h("tr", {}, ...row.map((textContent, i) => h(tag, { textContent, title: (tag === "th" && found.figures[i - 1]?.says) || "" })));
  const plainRow = (tag, row) => h("tr", {}, ...row.map((textContent) => h(tag, { textContent })));
  const counted = new Date(found.at * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return [h("section", { className: "agent-hours" },
    h("div", { className: "foot" }, h("h3", { textContent: "agent hours by week" }),
      h("button", { className: "q link turn", dataset: { cap: "y" }, textContent: hoursTable ? "charts" : "table", onclick: turnHours,
        title: hoursTable ? "the figures over time (ctrl+alt+y)" : "every figure of every week, to copy as text (ctrl+alt+y)" }),
      ...(hoursTable ? [h("button", { className: "q link copy", textContent: "copy", title: "every table here as tab-separated text",
        onclick: (e) => copy(text, window, e.currentTarget, "the agent hours by week") })] : [])),
    ...(hoursTable ? [h("div", { className: "scroll" }, h("table", { className: "weeks" }, h("thead", {}, cells("th", rows[0])), h("tbody", {}, ...rows.slice(1).map((r) => cells("td", r))))),
      ...went.map(([head, ...body]) => h("div", { className: "scroll" }, h("table", { className: "went-table" }, h("thead", {}, plainRow("th", head)), h("tbody", {}, ...body.map((r) => plainRow("td", r)))))),
      mostWorked(h, found)]
      : [h("div", { className: "lines" }, ...found.figures.filter((f) => f.chart).map((f) => weekLine(h, found, f))),
        wentOn(h, found), mostWorked(h, found)]),
    h("p", { className: "q", textContent: `${found.note} Counted ${counted} from ${found.read.join(", ")}.` }))];
}

// From anywhere, the key goes to the homepage's table; there it turns table and charts. The keyboard goes to the copy
// button, so enter copies.
function turnHours() {
  if (phone() || !read.agent_hours) return note(phone() ? "the agent hours are on the homepage, which a phone has none of" : "no agent hours counted yet");
  hoursTable = atHome() ? !hoursTable : true;
  if (!atHome()) goHome();
  render();
  const at = $("home").querySelector(hoursTable ? ".agent-hours .copy" : ".agent-hours .turn");
  at?.focus({ preventScroll: true });
  at?.closest(".agent-hours").scrollIntoView({ block: "nearest" });
}

// One figure over the weeks from zero up: its last 7 days in a number, the line, its band where it has one, the peak
// named, and the week under way as a dot of its own.
function weekLine(h, found, f, W = 260, H = 64) {
  const weeks = found.weeks, [low, high] = f.band ?? [f.key, f.key], n = weeks.length;
  const top = Math.max(...weeks.map((w) => Math.max(w[f.key] ?? 0, w[high] ?? 0))) || 1;
  const x = (i) => 6 + (n > 1 ? i * (W - 12) / (n - 1) : 0), y = (v) => H - v / top * (H - 16);
  // a week with no number breaks the line
  const runs = weeks.reduce((runs, w, i) => (w[f.key] === null ? [...runs, []] : [...runs.slice(0, -1), [...runs.at(-1), i]]), [[]]).filter((r) => r.length);
  const points = (run, key) => run.map((i) => `${x(i).toFixed(1)},${y(weeks[i][key]).toFixed(1)}`);
  const peak = weeks.reduce((p, w, i) => ((w[f.key] ?? 0) > (weeks[p][f.key] ?? 0) ? i : p), 0), last = weeks.at(-1)[f.key];
  const plot = h("div");
  plot.innerHTML = `<svg viewBox="0 0 ${W} ${H + 18}" role="img"><line class="base" x1="0" x2="${W}" y1="${H}" y2="${H}"/>`
    + (f.band ? runs.map((r) => `<polygon class="band" points="${[...points(r, high), ...points(r, low).reverse()].join(" ")}"/>`).join("") : "")
    + runs.map((r) => (r.length > 1 ? `<polyline class="line" points="${points(r, f.key).join(" ")}"/>` : `<circle class="point" cx="${x(r[0])}" cy="${y(weeks[r[0]][f.key])}" r="2"/>`)).join("")
    + (last === null ? "" : `<circle class="now" cx="${x(n - 1)}" cy="${y(last)}" r="4"/>`)
    + (weeks[peak][f.key] ? `<text x="${x(peak)}" y="${y(weeks[peak][f.key]) - 7}" text-anchor="${peak === 0 ? "start" : peak === n - 1 ? "end" : "middle"}">${oneDecimal(weeks[peak][f.key])}</text>` : "")
    + `<text x="0" y="${H + 14}">${dayOf(weeks[0].from)}</text><text x="${W}" y="${H + 14}" text-anchor="end">this week</text>`
    + weeks.map((w, i) => `<rect class="week" x="${x(i) - W / n / 2}" y="0" width="${W / n}" height="${H}"><title></title></rect>`).join("") + "</svg>";
  plot.firstChild.setAttribute("aria-label", `${f.label}, by week`);
  plot.querySelectorAll(".week title").forEach((t, i) => {
    const w = weeks[i], band = f.band && w[low] !== null && w[high] !== null ? ` (${oneDecimal(w[low])} to ${oneDecimal(w[high])})` : "";
    t.textContent = `week from ${dayOf(w.from)}: ${oneDecimal(w[f.key])}${band}`;
  });
  return h("figure", { dataset: { key: f.key } }, h("h3", { textContent: f.label, title: f.says }),
    h("div", { className: "said" }, h("b", { textContent: oneDecimal(found.last_7_days[f.key]) }), h("span", { className: "q", textContent: "last 7 days" })), plot);
}

// What the agent hours went on, or the dollars their tokens cost: a bar a week, of every role or of one, and a bar a role
// over the last 7 days that opens into its parts, or its jobs. Hours that stood still are no work: they are in no bar's number, and stand beside it.
let hoursOf = "all"; // the role the weeks are of
const openRoles = new Set();
let measure = "hours"; // or "dollars", where the hub's --agent-hours says them
const allJobsOf = new Set(); // the roles whose every job is listed
const JOBS_FIRST = 8;
const GROUP_INKS = { tests: "--accent", model: "--series-2", programs: "--series-1", waiting: "--series-4", still: "--edge" };
const inkOf = (g) => `var(${GROUP_INKS[g.key] ?? "--rest"})`;
const inGroup = (g, parts) => g.parts.reduce((sum, p) => sum + (parts[p.key] ?? 0), 0);
const hoursOver = (groups, parts) => groups.reduce((sum, g) => sum + inGroup(g, parts), 0);
/** A week's hours by part, of the roles named, or whatever else it holds by role. */
const partsOf = (week, roles, of = "activity") => roles.reduce((all, r) => {
  for (const [part, amount] of Object.entries(week[of][r.key] ?? {})) all[part] = (all[part] ?? 0) + amount;
  return all;
}, {});
/** What the bars are split into, by `key`, `name`, `ink` and whether it is work, how much of each a week has for the
 * roles named, and an amount as each place writes it. */
const MEASURES = {
  hours: ({ activity: { groups } }) => ({
    bands: groups.map((g) => ({ ...g, ink: inkOf(g) })), besideRole: (n) => `${oneDecimal(n)} h`, inReading: oneDecimal,
    aboveBar: (n) => (n < 9.95 ? oneDecimal(n) : Math.round(n)), atTick: String,
    of: (week, roles) => { const parts = partsOf(week, roles); return Object.fromEntries(groups.map((g) => [g.key, inGroup(g, parts)])); } }),
  dollars: ({ cost: { kinds } }) => ({
    bands: kinds.map((k) => ({ ...k, work: true, ink: KIND_INKS[k.key] ?? "var(--rest)" })), besideRole: usd, inReading: usd, aboveBar: usd, atTick: usd,
    of: (week, roles) => partsOf(week, roles, "cost") }),
};
const overall = (bands, amounts) => bands.reduce((sum, b) => sum + (amounts[b.key] ?? 0), 0);
const usd = (n) => `$${n > 0 && n < 9.995 ? n.toFixed(2) : Math.round(n).toLocaleString("en-US")}`;
const KIND_INKS = { output: "var(--series-3)", first: "color-mix(in srgb, var(--series-3) 62%, var(--ground))", again: "color-mix(in srgb, var(--series-3) 32%, var(--ground))",
  untold: "repeating-linear-gradient(135deg, color-mix(in srgb, var(--series-3) 55%, var(--ground)) 0 2px, transparent 2px 5px)" };
/** The hours at work of a week that no price is told for. */
const unpricedHours = (found, week, roles) => hoursOver(found.activity.groups.filter((g) => g.work), partsOf(week, roles, "unpriced"));
/** What an agent hour at work of a role cost in the last 7 days, null where no hour of it has a price. */
function hourly(found, role) {
  const week = found.last_7_days, hours = hoursOver(found.activity.groups.filter((g) => g.work), week.activity[role.key] ?? {}) - unpricedHours(found, week, [role]);
  return hours > 0.005 ? overall(found.cost.kinds, week.cost[role.key] ?? {}) / hours : null;
}

let wentView = "did"; // or "for", what the hours were for

function wentOn(h, found) {
  if (!found.activity) return ""; // a host on an older agent-hours counted
  const view = (key, name) => h("button", { textContent: name, ariaPressed: String(wentView === key), dataset: { view: key }, onclick: () => {
    wentView = key;
    render();
    $("home").querySelector(`.went [data-view="${key}"]`).focus({ preventScroll: true });
  } });
  const did = `what the agent hours ${found.cost && measure === "dollars" ? "cost" : "went on"}`;
  const heading = found.purposes ? h("div", { className: "views" }, view("did", did), view("for", "what they were for")) : h("h3", { textContent: did });
  const sorted = found.purposes && wentView === "for";
  const measured = (key, title) => h("button", { textContent: key, title, ariaPressed: String(measure === key), dataset: { measure: key }, onclick: () => {
    measure = key;
    render();
    $("home").querySelector(`.went [data-measure="${key}"]`).focus({ preventScroll: true });
  } });
  return h("div", { className: "went" }, h("div", { className: "heads" }, heading, ...(found.cost && !sorted ? [h("div", { className: "views" },
    measured("hours", ""), measured("dollars", "what the tokens cost (ctrl+alt+? says how they are counted)"))] : [])),
  ...(sorted ? wentFor(h, found) : wentDid(h, found)));
}

// What a random sample of the last week's runs was for, as a model sorted their steps, and the button that has it sort
// another, whose price stands beside it. From the press until the hub hears the sorting run, the tab holds the button.
let sortAsked = 0; // when a sorting was asked for, in ms, and the hub had not yet said it runs
const SORT_HEARD_MS = 20_000; // backstop: a sorting that never said it runs gives the button back

function wentFor(h, found) {
  const { result, failed, running, can_sort } = found.purposes;
  if (running || (failed?.at ?? 0) * 1000 > sortAsked || (result?.at ?? 0) * 1000 > sortAsked) sortAsked = 0;
  const when = (at) => DAY_CLOCK.format(at * 1000), names = Object.fromEntries(found.activity.roles.map((r) => [r.key, r.name]));
  const inks = (result?.purposes ?? []).map((p, i) => (p.key === "unclear" ? "var(--rest)" : `var(--series-${i + 1})`));
  const rows = Object.entries(result?.hours ?? {}).map(([role, hours]) => {
    const whole = Object.values(hours).reduce((a, b) => a + b, 0) || 1;
    const shown = result.purposes.map((p, i) => ({ ...p, ink: inks[i], share: (hours[p.key] ?? 0) / whole })).filter((p) => p.share >= 0.005);
    return h("div", { className: "purpose", dataset: { role } }, h("span", { textContent: names[role] ?? role }),
      h("span", { className: "bar" }, ...shown.map((p) => h("span", { style: `width:${p.share * 100}%;background:${p.ink}` }))),
      h("span", { className: "legend q" }, ...shown.map((p) => h("span", { title: p.says }, h("i", { className: "swatch", style: `background:${p.ink}` }), `${p.name} `, h("b", { textContent: `${Math.round(p.share * 100)}%` })))));
  });
  const busy = running || sortAsked;
  return [...rows,
    h("p", { className: "q sum", textContent: result
      ? `Shares of the hours at work in ${result.runs.worker + result.runs.session} runs drawn at random from the 7 days before ${when(result.at)}: ${result.runs.worker} of workers, ${result.runs.session} sessions with you. Sonnet read their steps. In a comparison it gave 92% of the time the purpose a stronger model did.`
      : "No sample has been sorted yet." }),
    ...(failed ? [h("p", { className: "q failed", textContent: `The sorting of ${when(failed.at)} failed: ${failed.why}.${result ? " What stands here is the one before it." : ""}` })] : []),
    ...(can_sort ? [h("div", { className: "foot" }, h("button", { className: "start", disabled: !!busy, textContent: busy ? "sorting" : "sort a fresh sample", onclick: () => sortPurposes(found.host),
      title: "Sonnet reads the steps of about 30 of the last week's finished runs and sessions, which takes a few minutes. It also runs by itself once a week." }),
    h("span", { className: "q price", textContent: running ? `at work since ${when(running.at)}` : busy ? "starting" : result ? `costs about $${result.cost.toFixed(2)}, as the last one did, and never over $2` : "costs under $2" }))] : [])];
}

async function sortPurposes(host) {
  if (sortAsked) return;
  const asked = sortAsked = Date.now();
  render();
  setTimeout(() => { if (sortAsked === asked) { sortAsked = 0; render(); } }, SORT_HEARD_MS);
  const said = await post(host, "/api/sort-purposes", {});
  if (said.ok) return;
  if (sortAsked === asked) sortAsked = 0;
  note(said.error);
  render();
}

function wentDid(h, found) {
  const { roles, sleep_known_since: known } = found.activity, inDollars = measure === "dollars" && !!found.cost;
  const { bands, of, besideRole, inReading, aboveBar, atTick } = MEASURES[inDollars ? "dollars" : "hours"](found);
  const work = bands.filter((b) => b.work), still = bands.filter((b) => !b.work), lately = found.last_7_days, all = of(lately, roles);
  const swatch = (b) => h("i", { className: "swatch", style: `background:${b.ink}` });
  const reading = (title, rows) => h("span", { className: "reading" }, h("span", { className: "q", textContent: title }),
    ...rows.map(([b, amount, says]) => h("span", {}, b ? swatch(b) : "", h("b", { textContent: amount }), says)));
  const worked = roles.filter((r) => lately.activity[r.key] || found.weeks.some((w) => w.activity[r.key]));
  const choice = (key, name) => h("button", { textContent: name, ariaPressed: String(hoursOf === key), dataset: { role: key }, onclick: () => {
    hoursOf = key;
    render();
    $("home").querySelector(`.went [data-role="${key}"]`).focus({ preventScroll: true });
  } });

  const picked = roles.filter((r) => hoursOf === "all" || r.key === hoursOf);
  const weeks = found.weeks.map((w) => ({ from: w.from, amounts: of(w, picked), unpriced: inDollars ? unpricedHours(found, w, picked) : 0 }));
  const most = Math.max(...weeks.map(({ amounts }) => Math.max(overall(work, amounts), overall(still, amounts)))) || 1;
  const step = [0.25, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].find((n) => most / n <= 4) ?? 5000, top = Math.ceil(most / step) * step;
  const stack = (bands, amounts, className) => h("span", { className }, ...bands.filter((b) => amounts[b.key]).map((b) =>
    h("i", { style: `height:${amounts[b.key] / top * 100}%;background:${b.ink}` })));
  const column = ({ from, amounts, unpriced }) => {
    const bar = stack(work, amounts, "stack"), sum = overall(work, amounts);
    if (sum) bar.append(h("b", { textContent: aboveBar(sum) }));
    else if (unpriced) bar.append(h("b", { textContent: "no prices" }));
    return h("div", { className: "column", tabIndex: 0 }, bar, stack(still, amounts, "stack still"), h("span", { className: "q", textContent: dayOf(from) }),
      reading(`week from ${dayOf(from)}`, [...bands.filter((b) => amounts[b.key]).map((b) => [b, inReading(amounts[b.key]), b.name]),
        ...(unpriced >= 0.05 ? [[null, `${oneDecimal(unpriced)} h`, "with no price"]] : [])]));
  };

  const widest = Math.max(...worked.map((r) => overall(bands, of(lately, [r])))) || 1;
  const role = (r) => {
    const amounts = of(lately, [r]), whole = overall(bands, amounts), share = (n) => `${Math.round(n / whole * 100)}%`, rate = found.cost && hourly(found, r);
    const detail = inDollars ? jobsOf(h, found, r, bands) : partsIn(h, found, r, swatch);
    detail.hidden = !openRoles.has(r.key);
    return [h("button", { className: `role${found.cost ? " rated" : ""}`, ariaExpanded: String(openRoles.has(r.key)), onclick: (e) => {
      detail.hidden = !detail.hidden;
      openRoles[detail.hidden ? "delete" : "add"](r.key);
      e.currentTarget.ariaExpanded = String(!detail.hidden);
    } }, h("span", { textContent: r.name }), h("span", { className: "q", textContent: inDollars && !whole ? "–" : besideRole(overall(work, amounts)) }),
    h("span", { className: "bar" }, ...bands.filter((b) => amounts[b.key] / widest >= 0.002).map((b) =>
      h("span", { className: b.work ? "" : "still", style: `width:${amounts[b.key] / widest * 100}%;background:${b.ink}` },
        reading(r.name, [[b, inReading(amounts[b.key]), `${b.name}, ${share(amounts[b.key])}`]])))),
    ...(found.cost ? [h("span", { className: "q", textContent: rate === null ? "no price" : `${usd(rate)} an hour` })] : [])), detail];
  };

  return [h("div", { className: "choices" }, choice("all", "All"), ...worked.map((r) => choice(r.key, r.name))),
    h("div", { className: "legend q" }, ...bands.filter((b) => all[b.key] || weeks.some((w) => w.amounts[b.key])).map((b) => h("span", {}, swatch(b), b.name))),
    h("div", { className: `columns${inDollars ? " dollars" : ""}` }, ...Array.from({ length: Math.round(top / step) + 1 }, (_, i) =>
      h("div", { className: "tick", style: `bottom:${i * step / top * 100}%` }, h("span", { className: "q", textContent: atTick(i * step) }))), ...weeks.map(column)),
    h("div", { className: "roles" }, h("h3", { textContent: "last 7 days, by who the agent was" }), ...worked.filter((r) => lately.activity[r.key]).flatMap(role)),
    h("p", { className: "q sum", textContent: inDollars ? dollarsSummed(found) : hoursSummed(found, known) })];
}

/** What a role's hours of the last 7 days went on, part by part. */
function partsIn(h, found, r, swatch) {
  const { groups } = found.activity, parts = found.last_7_days.activity[r.key], whole = hoursOver(groups, parts);
  return h("div", { className: "parts" }, ...groups.flatMap((g) => g.parts.filter((p) => parts[p.key] / whole >= 0.005).flatMap((p) => [
    h("span", {}, swatch({ ink: inkOf(g) }), p.name), h("span", { className: "q", textContent: `${oneDecimal(parts[p.key])} h` }),
    h("span", { className: "q", textContent: `${Math.round(parts[p.key] / whole * 100)}%` })])));
}

/** A role's jobs of the last 7 days, the dearest first: the hours of each to the left, its dollars to the right. */
function jobsOf(h, found, r, kinds) {
  const jobs = found.cost.jobs.filter((j) => j.role === r.key), shown = allJobsOf.has(r.key) ? jobs : jobs.slice(0, JOBS_FIRST), rest = jobs.slice(JOBS_FIRST);
  const longest = Math.max(0, ...jobs.map((j) => j.hours)) || 1, dearest = Math.max(0, ...jobs.map((j) => j.dollars)) || 1;
  const bar = (className, ...parts) => h("span", { className }, ...parts.map(([part, ink]) => h("i", { style: `width:${part * 100}%;background:${ink}` })));
  return h("div", { className: "jobs" }, ...shown.map((j) => h("div", { className: "job" }, h("span", { textContent: j.name, title: j.name }),
    h("span", { className: "q", textContent: `${oneDecimal(j.hours)} h` }), bar("took", [j.hours / longest, "var(--rest)"]),
    bar("cost", ...kinds.filter((k) => j.cost[k.key] / dearest >= 0.002).map((k) => [j.cost[k.key] / dearest, k.ink])),
    h("span", { className: "q", textContent: j.dollars === null ? "no price" : usd(j.dollars) }),
    ...(j.dollars !== null && j.unpriced >= 0.05 ? [h("span", { className: "q lacks", textContent: `${oneDecimal(j.unpriced)} h of it with no price` })] : []))),
  ...(rest.length ? [h("button", { className: "q link more", dataset: { more: r.key }, onclick: () => {
    allJobsOf[allJobsOf.has(r.key) ? "delete" : "add"](r.key);
    render();
    $("home").querySelector(`.went [data-more="${r.key}"]`).focus({ preventScroll: true });
  }, textContent: allJobsOf.has(r.key) ? `the ${JOBS_FIRST} dearest` : `${rest.length} more, ${rest.some((j) => j.dollars !== null) ? usd(rest.reduce((sum, j) => sum + j.dollars, 0)) : "no price"}` })] : []));
}

function hoursSummed(found, known) {
  const { groups, roles } = found.activity, lately = found.last_7_days, all = partsOf(lately, roles), still = groups.filter((g) => !g.work);
  const stood = still.flatMap((g) => g.parts).filter((p) => all[p.key]).map((p) => `${oneDecimal(all[p.key])} ${p.name[0].toLowerCase()}${p.name.slice(1)}`);
  return `The last 7 days' ${oneDecimal(lately.agent_hours)} agent hours are ${oneDecimal(hoursOver(groups.filter((g) => g.work), all))} at work and ${oneDecimal(hoursOver(still, all))} standing still${stood.length ? ` (${stood.join(", ")})` : ""}.`
    + (known === null || known > found.weeks[0].from ? ` When ${found.host} slept is known ${known === null ? "for no week" : `from ${dayOf(known)} on`}; hours it slept through before count as the call that was open.` : "");
}

/** The last 7 days' dollars, and the hours no price is told for, of every time they are 1% or more of. */
function dollarsSummed(found) {
  const { roles } = found.activity, lately = found.last_7_days;
  const lacks = [["the last 7 days", lately], ...found.weeks.toReversed().map((w) => [`the week from ${dayOf(w.from)}`, w])]
    .map(([when, w]) => [when, unpricedHours(found, w, roles), w.agent_hours]).filter(([, hours, all]) => hours >= 0.05 && hours / all >= 0.01);
  return (lately.dollars === null ? "No price is known for the last 7 days' agents." : `The last 7 days' agents cost ${usd(overall(found.cost.kinds, partsOf(lately, roles, "cost")))}.`)
    + (lacks.length ? ` Hours with no price known, left out here: ${lacks.map(([when, hours]) => `${oneDecimal(hours)} in ${when}`).join(", ")}.` : "");
}

/** The same as tables: the groups by week, the last 7 days on top, the last 7 days' parts by role, the dollars alike with
 * the dearest jobs, and the sample's hours by purpose. */
function wentTables(found) {
  if (!found.activity) return [];
  const { groups, roles } = found.activity, parts = groups.flatMap((g) => g.parts), lately = found.last_7_days;
  const row = (name, week) => { const of = partsOf(week, roles); return [name, ...groups.map((g) => oneDecimal(inGroup(g, of))), oneDecimal(week.agent_hours)]; };
  const of = (r) => lately.activity[r.key] ?? {};
  return [[["agent hours, week from", ...groups.map((g) => g.name), "all"], row("last 7 days", lately), ...found.weeks.toReversed().map((w) => row(dayOf(w.from), w))],
    [["agent hours, last 7 days", ...roles.map((r) => r.name)], ...parts.map((p) => [p.name, ...roles.map((r) => oneDecimal(of(r)[p.key] ?? 0))]),
      ["all", ...roles.map((r) => oneDecimal(hoursOver(groups, of(r))))]], ...dollarTables(found), ...purposesTable(found)];
}
const JOBS_IN_TABLE = 20;
function dollarTables(found) {
  if (!found.cost) return [];
  const { roles } = found.activity, { kinds, jobs } = found.cost, lately = found.last_7_days, cents = (n) => n?.toFixed(2) ?? "–";
  const row = (name, week) => { const of = partsOf(week, roles, "cost"); return [name, ...kinds.map((k) => cents(of[k.key] ?? 0)), cents(week.dollars), oneDecimal(unpricedHours(found, week, roles))]; };
  const of = (r) => lately.cost[r.key] ?? {}, name = (key) => roles.find((r) => r.key === key).name;
  return [[["dollars, week from", ...kinds.map((k) => k.name), "all", "hours with no price"], row("last 7 days", lately), ...found.weeks.toReversed().map((w) => row(dayOf(w.from), w))],
    [["dollars, last 7 days", ...roles.map((r) => r.name)], ...kinds.map((k) => [k.name, ...roles.map((r) => cents(of(r)[k.key] ?? 0))]),
      ["all", ...roles.map((r) => cents(overall(kinds, of(r))))], ["an agent hour", ...roles.map((r) => cents(hourly(found, r)))]],
    [[`the ${JOBS_IN_TABLE} dearest jobs, last 7 days`, "role", "hours", "dollars", "hours with no price"], ...jobs.slice(0, JOBS_IN_TABLE).map((j) => [j.name, name(j.role), oneDecimal(j.hours), cents(j.dollars), oneDecimal(j.unpriced)])]];
}

/** What the dollars are and the prices they are counted at, for the card behind `?`. */
function dollarsExplained(h, cost) {
  const rows = cost.prices.map((p) => [p.model, ...[p.input, p.cache_read, p.write_5m, p.write_1h, p.output].map((n) => (n ? `$${n.toFixed(n % 1 ? Math.max(2, String(n).split(".")[1].length) : 0)}` : "–"))]);
  const sources = [...new Map(cost.prices.map((p) => [`${p.source} ${p.read_on}`, [p.source, p.read_on]])).values()];
  return h("details", { className: "dollars" }, h("summary", { textContent: "the dollars beside the agent hours" }), h("p", { textContent: cost.note }),
    h("table", {}, h("thead", {}, h("tr", {}, ...["per million tokens", "read first", "read again", "read first, kept\u00a05\u00a0min", "read first, kept\u00a01\u00a0h", "put out"].map((textContent) => h("th", { textContent })))),
      h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((textContent) => h("td", { textContent })))))),
    ...cost.prices.filter((p) => p.long_over).map((p) => h("p", { textContent: `${p.model} costs ${p.long_times} times as much for a prompt of over ${p.long_over.toLocaleString("en-US")} tokens.` })),
    ...(cost.unknown.length ? [h("p", { textContent: `No price is known here for ${cost.unknown.join(", ")}.` })] : []),
    h("p", {}, "Read from ", ...sources.flatMap(([url, day], i) => [i ? " and " : "", h("a", { href: url, target: "_blank", rel: "noreferrer", textContent: new URL(url).host }), ` on ${dayOf(Date.parse(`${day}T00:00`) / 1000)}`]), "."));
}
function purposesTable(found) {
  const sorted = found.purposes?.result;
  if (!sorted) return [];
  const roles = Object.keys(sorted.hours), name = (role) => found.activity.roles.find((r) => r.key === role)?.name ?? role;
  return [[[`hours of a sample, ${dayOf(sorted.at)}`, ...roles.map(name)], ...sorted.purposes.map((p) => [p.name, ...roles.map((r) => oneDecimal(sorted.hours[r][p.key] ?? 0))])]];
}

// The tickets that took the most of the workers' hours in the last 7 days, each a link to its file on the host that
// counted, which shows one its agent repo took out as it last stood.
function mostWorked(h, found) {
  if (!found.tickets.length) return "";
  const file = (t) => `${base(found.host)}/f${t.path.split("/").map(encodeURIComponent).join("/")}`;
  return h("div", { className: "scroll" }, h("h3", { textContent: "most worked on, last 7 days" }), h("table", { className: "worked" },
    h("tbody", {}, ...found.tickets.map((t) => h("tr", {},
      h("td", {}, t.path ? h("a", { href: file(t), target: "_blank", textContent: t.title, title: t.slug }) : t.title),
      h("td", { textContent: t.repo }), h("td", { textContent: `${oneDecimal(t.hours)} h` }), h("td", { textContent: t.became }))))));
}

// Sessions started per day over the last 14 days, every project's, a bar a day stacked by account in its profile's colour.
function startsByAccount(h, units, W = 480, H = 96) {
  const accounts = [...new Set(units.map((u) => u.account))].sort(), at = midnights();
  const per = accounts.map((a) => startedPerDay(units.filter((u) => u.account === a), at));
  const sums = at.slice(0, -1).map((_, i) => per.reduce((x, c) => x + c[i], 0)), top = Math.max(1, ...sums), bw = W / 14;
  const colours = accounts.map((a) => profileOf(units.find((u) => u.account === a).host, a).colour);
  const fill = (k) => colours[k] ? `var(--profile-${colours[k]})` : "var(--muted)";
  const plot = h("div");
  plot.innerHTML = `<svg viewBox="0 0 ${W} ${H + 24}" role="img" aria-label="sessions started per day, by account">`
    + `<line x1="0" x2="${W}" y1="${H}" y2="${H}" stroke="var(--edge)"/>`
    + sums.map((sum, i) => {
      let y = H;
      return per.map((c, k) => {
        const tall = c[i] / top * (H - 20);
        y -= tall;
        return c[i] ? `<rect x="${i * bw + 4}" y="${y}" width="${bw - 8}" height="${Math.max(0, tall - 1)}" rx="2" fill="${fill(k)}" data-k="${k}" data-n="${c[i]}"><title></title></rect>` : "";
      }).join("") + (sum ? `<text x="${i * bw + bw / 2}" y="${y - 6}" text-anchor="middle">${sum}</text>` : "")
        + `<text x="${i * bw + bw / 2}" y="${H + 15}" text-anchor="middle">${new Date(at[i] * 1000).getDate()}</text>`;
    }).join("") + "</svg>";
  for (const r of plot.querySelectorAll("rect[data-k]")) r.firstChild.textContent = `${label(accounts[r.dataset.k] ?? "")}: ${r.dataset.n}`;
  return h("figure", {}, h("h3", { textContent: "sessions started per day, last 14 days, every project" }), plot,
    h("div", { className: "legend q" }, ...accounts.map((a, k) => h("span", {}, h("i", { style: `background:${fill(k)}` }), label(a ?? "")))));
}

// The sessions started in the project per day over the last 14 days, a bar a day, scaled to its busiest.
function sparkline(h, p) {
  const top = Math.max(1, ...p.perDay), days = midnights(), day = (at) => new Date(at * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
  const fig = h("figure", { className: "started", title: `sessions started per day in ${p.name}: ${p.perDay.join(" ")}` },
    h("div", { className: "q", textContent: "started, last 14 days" }), h("div"),
    h("div", { className: "q range" }, h("span", { textContent: day(days[0]) }), h("span", { textContent: day(days[13]) })));
  fig.children[1].innerHTML = `<svg viewBox="0 0 168 40" preserveAspectRatio="none" role="img">`
    + p.perDay.map((n, i) => `<rect x="${i * 12 + 1}" y="${40 - Math.max(1, n / top * 39)}" width="10" height="${Math.max(1, n / top * 39)}" rx="1.5" fill="${n ? "var(--muted)" : "var(--edge)"}"/>`).join("")
    + "</svg>";
  fig.querySelector("svg").setAttribute("aria-label", `sessions started per day in ${p.name}`);
  return fig;
}

// ---- the statusline's numbers, as the hub read them from what the statusline keeps

const span = (className, textContent, title) => Object.assign(document.createElement("span"), { className, textContent, ...(title && { title }) });
// A meter filled to `pct` in its tone, with a tick at `gone`, the share of its window gone by, where there is one.
function meter(pct, tone, gone = null) {
  const el = span("meter", "");
  el.dataset.tone = tone;
  const fill = span("fill", "");
  fill.style.width = `${Math.max(0, Math.min(100, pct))}%`;
  el.append(fill);
  if (gone !== null && isFinite(gone)) {
    const tick = span("tick", "");
    tick.style.left = `${Math.max(0, Math.min(100, gone))}%`;
    el.append(tick);
  }
  return el;
}
const shortTime = (s) => s >= 86400 ? `${Math.floor(s / 86400)}d` : s >= 3600 ? `${Math.floor(s / 3600)}h` : `${Math.floor(s / 60)}m`;
const tokens = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${Math.floor(n / 1000)}k` : String(n);

function contextUse({ used_percentage: pct, total_input_tokens: n }) {
  const tone = pct < 50 ? "ok" : pct < 75 ? "ahead" : "over";
  const el = span("ctx", "", `context ${Math.floor(pct ?? 0)}% used${n ? `, ${tokens(n)} tokens` : ""}`);
  el.dataset.tone = tone;
  el.append(meter(pct ?? 0, tone), span("pct", `${Math.floor(pct ?? 0)}%`));
  return el;
}

// Where a limit stands: the share used, the share of its window gone by (null with no reset time), the seconds to its
// reset. A window whose reset time has passed is fresh, whatever the statusline last read of it.
function standing(l) {
  const left = (l.resets_at ?? Infinity) - now(), fresh = left <= 0;
  return { left, fresh, used: fresh ? 0 : Math.floor(l.used), gone: isFinite(left) && l.seconds ? 100 * (l.seconds - left) / l.seconds : null };
}
// What a limit needs of you at its pace so far: "out" where it is used up, or will be well before its reset; "lapse"
// where a week ends soon with much of it unused, which is not yours to use on a shared plan, and in hand where the quota
// spender is spending it.
function needOf(a, l) {
  const { left, fresh, used, gone } = standing(l);
  if (used >= 100) return "out";
  if (fresh || !(gone > 0)) return null;
  if (used >= 50 && gone / used <= 6 / 7) return "out";
  const spent = (read.spender?.accounts ?? []).some((s) => s.account === a.name && s.mode === "spending");
  return l.window === "week" && left <= 2 * 86400 && used / gone <= 0.6 && !a.shared && !spent ? "lapse" : null;
}
const dayHour = (at) => new Date(at * 1000).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" }).replace(",", "");
const needWords = (l, need) => {
  const { used } = standing(l), at = l.resets_at ? ` ${dayHour(l.resets_at)}` : "";
  return need === "lapse" ? `${100 - used}% lapses${at}` : used >= 100 ? `used up until${at}` : `runs out early, resets${at}`;
};
// The limits that get a ring: of each account its week, the one used most where it has several, and any other about to run
// out.
const ringed = (a) => {
  const main = a.limits.filter((l) => l.window === "week").sort((x, y) => standing(y).used - standing(x).used)[0] ?? a.limits[0];
  const others = a.limits.filter((l) => l !== main && needOf(a, l) === "out");
  return [{ a, l: main, need: needOf(a, main), name: label(a.account) },
    ...others.map((l) => ({ a, l, need: "out", name: [label(a.account), l.models !== main.models && l.models, l.window !== "week" && l.window].filter(Boolean).join(" ") }))];
};
function ringOf({ a, l, need, name }) {
  const { used, left } = standing(l), full = Math.min(100, used);
  const el = span(`ring${hiddenAccounts.has(a.account) ? " off" : ""}`, "", [`${label(a.account)}, ${limitWords(l)}`, need && needWords(l, need)].filter(Boolean).join("\n"));
  if (need) el.dataset.need = need;
  const arc = (cls, from, long) => (long > 0 ? `<circle class="${cls}" cx="15" cy="15" r="13" pathLength="100" stroke-dasharray="${long} 100" stroke-dashoffset="${-from}"/>` : "");
  el.innerHTML = `<svg viewBox="0 0 30 30" aria-hidden="true">${arc("rest", full, 100 - full)}${arc("used", 0, full)}</svg>`;
  el.append(span("in", need && isFinite(left) ? shortTime(left) : String(used)), span("name", name));
  return el;
}
// The rings beside "hub"; a click on them opens every limit over the list, and esc or a click elsewhere puts it away.
function showLimits(open = $("usage").hidden) {
  $("usage").hidden = !open;
  $("limits").setAttribute("aria-expanded", String(open));
  tipAt(null); // a ring's words are in what opened
}
$("limits").onclick = () => showLimits();
document.addEventListener("pointerdown", (e) => { if (!e.target.closest("#limits, #usage")) showLimits(false); }, true);

const weekOf = (a) => (a?.limits ?? []).find((l) => l.window === "week" && !l.models);
// A usage bar is coloured by pace: "ok" while usage trails the share of the window gone by, "ahead" up to 15 points
// past it, "over" beyond; with no reset time to measure that by, "ok". Each account is named, its name the toggle that
// hides its orchestrators, once there is more than one, or one is hidden. Its week is on its own row, under the heading;
// a limit of some models alone, or of another window, has a row that names it. One with a ring that needs you says why.
function drawUsage() {
  const rings = (read.usage ?? []).flatMap(ringed);
  $("limits").replaceChildren(...(rings.length ? rings.map(ringOf) : accounts().length ? [span("none", "limits")] : []));
  const says = (l) => rings.filter((r) => r.l === l && r.need).map((r) => {
    const el = span("says", needWords(l, r.need));
    el.dataset.need = r.need;
    return el;
  });
  const all = accounts(), named = all.length > 1 || all.some((a) => hiddenAccounts.has(a));
  const focused = $("usage").contains(document.activeElement) ? document.activeElement.dataset.account : null;
  const head = all.length ? [span("", ""), span("window", "week")] : [];
  $("usage").replaceChildren(...head, ...all.flatMap((account) => {
    const a = (read.usage ?? []).find((x) => x.account === account);
    const name = named ? accountName(account) : span("account", label(account), account), week = weekOf(a);
    const others = (a?.limits ?? []).filter((l) => l !== week).flatMap((l) => [span("limit", nameOf(l)), usedOf(l), ...says(l)]);
    const cells = [name, usedOf(week), ...says(week), ...others];
    if (hiddenAccounts.has(account)) for (const c of cells) c.classList.add("off");
    return cells;
  }), ...spenderRows(read.spender));
  if (focused) $("usage").querySelector(`[data-account="${CSS.escape(focused)}"]`)?.focus(); // drawn anew, it keeps the keyboard
}
const limitWords = (l) => {
  const { left, fresh, used, gone } = standing(l);
  return `${nameOf(l)}: ${used}% used${gone === null ? "" : `, ${Math.floor(gone)}% of the window gone`}${isFinite(left) && !fresh ? `, resets in ${shortTime(left)}` : ""}`;
};
const nameOf = (l) => [l.models, l.window].filter(Boolean).join(" ");
// How much of a limit is used, as the statusline last read it: its meter, its percent and the time to its reset, in the
// tone of its pace; empty where the statusline read none.
function usedOf(l) {
  if (!l) return span("win", "");
  const { left, fresh, used, gone } = standing(l);
  const tone = gone === null || used <= gone ? "ok" : used <= gone + 15 ? "ahead" : "over";
  const reset = fresh ? "fresh" : isFinite(left) ? shortTime(left) : "";
  const cell = span("win", "", limitWords(l));
  cell.dataset.tone = tone;
  cell.append(meter(used, tone, fresh ? null : gone), span("pct", `${used}%`), span("reset", reset));
  return cell;
}
// The quota spender's rows under the usage, while it runs: one per account it drains, in its own words
// (`quota-spender --help`, says and detail).
function spenderRows(s) {
  return (s?.accounts ?? []).flatMap((a) => {
    const row = span("spender", a.says ?? a.mode, a.detail ?? a.mode);
    row.dataset.mode = a.mode;
    return [span("account", `drain ${a.account}`), row];
  });
}
// An account's directory as the rail names it: as the hub that lists it does.
const label = (account) => read.accounts?.[account] ?? account.split("/").pop().replace(/^\.+/, "");
function accountName(account) {
  const hidden = hiddenAccounts.has(account);
  const name = Object.assign(document.createElement("button"), { className: `account${hidden ? " off" : ""}`,
    textContent: label(account), onclick: () => toggleAccount(account),
    title: `${account}: click to ${hidden ? "show" : "hide"} its orchestrators; this browser profile keeps the choice` });
  name.setAttribute("aria-pressed", String(!hidden));
  name.dataset.account = account;
  return name;
}
setInterval(drawUsage, 60000); // the time to each reset moves on with no read of the hub
// How long ago a unit's session last finished a turn, as its row on the rail says it; the minute moves on with no read.
const ago = (at) => {
  const s = now() - at;
  return s < 60 ? "now" : s < 3600 ? `${Math.floor(s / 60)}m ago` : s < 86400 ? `${Math.floor(s / 3600)}h ago` : `${Math.floor(s / 86400)}d ago`;
};
setInterval(() => { for (const el of document.querySelectorAll(".unit .ago[data-at], #home .ago[data-at]")) el.textContent = ago(+el.dataset.at); }, 30000);

// ---- finding a session by its title, a name it had, what it is called or an id, as fzf finds a line

// The search finds every unit, and every session a person started on any host that no unit holds, from each host's
// index of them (/api/sessions), read when the search starts and again while a host has transcripts left to read. A
// host that does not answer lists its sessions from its copy. A session found that no unit holds is gone to as its
// unit would be, from its host's view of it, and is in the tab only while you are in it.
const indexes = new Map(); // each host's index as the tab last read it: {sessions, unread}
let indexing = null; // the read of every host's index under way
let foundUnit = null; // the key of the session gone to from the search that no unit holds
function readIndexes() {
  return indexing ??= Promise.all([home, ...peers].map(async (host) => {
    try {
      const r = await ask(host, `${base(host)}/api/sessions`);
      if (!r.ok) return;
      const got = await r.json();
      indexes.set(host, { unread: got.unread, records: got.records ?? {}, sessions: got.sessions.map(([session, title, account, last]) => ({
        unit: keyIn(host, session), host, session, title: title || `session ${session.slice(0, 8)}`, short: session.slice(0, 8),
        account: got.accounts[account], last, state: "ended", number: null, called: got.records?.[session]?.called, unreachable: got.unreachable ?? null, indexed: true })) });
      if (found()) render();
    } catch {} // the hub is down: what was read stays
  })).then(() => {
    indexing = null;
    const searching = () => document.activeElement === $("search");
    if (searching() && [...indexes.values()].some((i) => i.unread)) setTimeout(() => searching() && readIndexes(), 1000);
  });
}
const indexed = () => {
  const listed = new Set(state.units.map((u) => u.unit));
  return [...indexes.values()].flatMap((i) => i.sessions).filter((s) => !listed.has(s.unit) && !hiddenAccounts.has(s.account))
    .sort((a, b) => b.last - a.last);
};
async function goFound(s) {
  if (unit(s.unit)) return frameUnit(s.unit);
  let r;
  try {
    r = await fetch(`${base(s.host)}/api/u/${encodeURIComponent(s.session)}`);
  } catch {
    return note(`the hub did not answer for session ${s.short}`);
  }
  if (!r.ok) return note(`${s.host} shows no session ${s.short} (${r.status})`);
  details.set(s.unit, hosted(s.host, await r.json()));
  foundUnit = s.unit;
  derive();
  frameUnit(s.unit);
}
const goTo = (u) => (u.indexed ? goFound(u) : frameUnit(u.unit));

// A unit or a session is found by its title, a name it had, what it is called and every id it has: every term of the query
// (a space splits them) is in one of them whole, or in the title as fzf finds it, its characters in that order, gaps allowed; case aside. An
// id matches only whole: a short term's letters scattered over a hex session id would match nearly every session.
// The code or the id the whole query is comes first, then one it starts, as a lookup by id; then those holding more of the terms
// whole, so a title with the word typed comes before one that only scatters its letters; then the rail's order, the
// sessions no unit holds after the units, the latest first; fzf's rank breaks a tie. The pick is a unit or a session,
// not a place in the list, so a rail that reorders under it leaves it where it was.
let picked = null;
let before = null; // what had the keyboard before the search took it, which gets it back when the search ends
function found() {
  const terms = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return null;
  const query = terms.join(" ");
  const record = (u) => indexes.get(u.host)?.records[u.session];
  const ids = (u) => [u.session, u.short, u.called, ...(record(u)?.ids ?? [])].filter(Boolean).map((id) => id.toLowerCase());
  const names = (u) => [u.title, ...(record(u)?.names ?? [])].filter(Boolean);
  const byId = (u) => (ids(u).includes(query) ? 2 : ids(u).some((id) => id.startsWith(query)) ? 1 : 0);
  const whole = (u, t) => names(u).some((name) => name.toLowerCase().includes(t)) || ids(u).some((id) => id.includes(t));
  const wholes = (u) => terms.filter((t) => whole(u, t)).length;
  const hits = fzfRank([...state.units, ...indexed()], terms, (u) => [...names(u), ...ids(u)].join(" "), byId)
    .filter((u) => terms.every((t) => whole(u, t) || fzfScore(u.title ?? "", t) !== null));
  const group = (u) => (u.indexed ? 3 : u.state === "ended" ? 2 : u.number ? 0 : 1);
  return hits.map((u, at) => ({ u, at })).sort((a, b) => byId(b.u) - byId(a.u) || wholes(b.u) - wholes(a.u) || group(a.u) - group(b.u)
    || (b.u.last ?? 0) - (a.u.last ?? 0)
    || a.at - b.at).map((x) => x.u);
}
// The items whose line every term matches, those `first` holds for first, then as fzf ranks them: the higher score,
// then the shorter line; then the order they came in.
function fzfRank(items, terms, lineOf, first) {
  return items.map((item, at) => {
    const line = lineOf(item), scores = terms.map((t) => fzfScore(line, t));
    return scores.includes(null) ? null : { item, at, first: first(item), score: scores.reduce((a, b) => a + b, 0), length: line.length };
  }).filter(Boolean).sort((a, b) => b.first - a.first || b.score - a.score || a.length - b.length || a.at - b.at).map((x) => x.item);
}

// fzf's score of a term in a line, or null where its characters are not in the line in order: its FuzzyMatchV2 with
// the default scheme, as fzf 0.74 has them (src/algo/algo.go). A matched character scores, more where a word starts
// (after a space more than after a delimiter, more than after other punctuation, then a camelCase hump or a digit
// after a letter) and more again for the term's first; a run of matched characters keeps its first one's bonus; a
// gap costs 3 to open and 1 for each character after.
const FZF = { match: 16, gapStart: -3, gapExtension: -1, boundary: 8, boundaryWhite: 10, boundaryDelimiter: 9, nonWord: 8,
  camel123: 7, consecutive: 4, firstCharMultiplier: 2 };
const [WHITE, NONWORD, DELIMITER, LOWER, UPPER, LETTER, NUMBER] = [0, 1, 2, 3, 4, 5, 6];
const classOf = (c) => /\p{Ll}/u.test(c) ? LOWER : /\p{Lu}/u.test(c) ? UPPER : /\p{N}/u.test(c) ? NUMBER : /\p{L}/u.test(c) ? LETTER
  : /\s/.test(c) ? WHITE : "/,:;|".includes(c) ? DELIMITER : NONWORD;
function bonusFor(before, here) {
  if (here >= NONWORD && before === WHITE) return FZF.boundaryWhite;
  if (here >= NONWORD && before === DELIMITER) return FZF.boundaryDelimiter;
  if (here >= NONWORD && before === NONWORD) return FZF.boundary;
  if ((before === LOWER && here === UPPER) || (before !== NUMBER && here === NUMBER)) return FZF.camel123;
  return here === NONWORD || here === DELIMITER ? FZF.nonWord : here === WHITE ? FZF.boundaryWhite : 0;
}
function fzfScore(line, term) {
  const chars = [...line], P = [...term], M = P.length;
  const T = chars.map((c) => c.toLowerCase());
  // the first place each of the term's characters can go, in order, and the last place its last one can
  const F = [];
  for (let i = 0; i < T.length && F.length < M; i++) if (T[i] === P[F.length]) F.push(i);
  if (F.length < M) return null;
  const B = chars.map((c, i) => bonusFor(i ? classOf(chars[i - 1]) : WHITE, classOf(c)));
  const last = T.lastIndexOf(P[M - 1]);
  // H[i][j]: the best score of the term's first i+1 characters within the line's first j+1, the (i+1)th at j or
  // before; C[i][j]: the run of matched characters ending at j
  const H = P.map(() => new Array(T.length).fill(0)), C = P.map(() => new Array(T.length).fill(0));
  let best = 0, inGap = false;
  for (let j = F[0]; j <= last; j++) {
    const prev = j > F[0] ? H[0][j - 1] : 0;
    if (T[j] === P[0]) {
      [H[0][j], C[0][j], inGap] = [FZF.match + B[j] * FZF.firstCharMultiplier, 1, false];
    } else [H[0][j], inGap] = [Math.max(prev + (inGap ? FZF.gapExtension : FZF.gapStart), 0), true];
    if (M === 1) best = Math.max(best, T[j] === P[0] ? H[0][j] : 0);
  }
  for (let i = 1; i < M; i++) {
    inGap = false;
    for (let j = F[i]; j <= last; j++) {
      const s2 = (j > F[i] ? H[i][j - 1] : 0) + (inGap ? FZF.gapExtension : FZF.gapStart);
      let s1 = 0, run = 0;
      if (T[j] === P[i]) {
        let b = B[j];
        run = C[i - 1][j - 1] + 1;
        s1 = H[i - 1][j - 1] + FZF.match;
        if (run > 1) {
          const fb = B[j - run + 1];
          if (b >= FZF.boundary && b > fb) run = 1; // a word start breaks the run
          else b = Math.max(b, FZF.consecutive, fb);
        }
        if (s1 + b < s2) [s1, run] = [s1 + B[j], 0];
        else s1 += b;
      }
      C[i][j] = run;
      inGap = s1 < s2;
      H[i][j] = Math.max(s1, s2, 0);
      if (i === M - 1) best = Math.max(best, H[i][j]);
    }
  }
  return best;
}
const pickedIn = (hits) => hits.find((u) => u.unit === picked) ?? hits[0];
function listFound(hits, row) {
  $("units").replaceChildren(...(hits.length ? hits.map((u) => {
    const box = row(u), nav = box.querySelector(".nav");
    nav.classList.toggle("picked", u === pickedIn(hits));
    nav.onclick = () => goFromSearch(u);
    return box;
  }) : [Object.assign(document.createElement("div"), { className: "found-none", textContent: "no session matches" })]),
  ...[...indexes].filter(([, i]) => i.unread).map(([host, i]) => Object.assign(document.createElement("div"),
    { className: "found-none", textContent: `reading ${host}'s transcripts, ${i.unread} to go` })));
  $("aside-units").replaceChildren();
}
function startSearch() {
  if (document.activeElement !== $("search")) before = document.activeElement;
  takeKeyboard($("search"));
  $("search").select();
}
// Going to what the search found keeps the query, so the rail goes on listing what it finds until escape clears it;
// the keyboard goes to the unit. Escape gives it back to what had it before ctrl+alt+f.
function goFromSearch(u) {
  picked = u.unit;
  taking = null;
  before = null;
  $("search").blur();
  goTo(u);
}
function endSearch() {
  $("search").value = "";
  picked = null;
  taking = null;
  $("search").blur();
  before?.focus?.();
  before = null;
  render();
}
$("search").addEventListener("focus", readIndexes); // ctrl+alt+f, or a tap on the phone
$("search").addEventListener("input", () => { picked = null; render(); });
$("search").addEventListener("keydown", (e) => {
  const hits = found() ?? [], at = hits.indexOf(pickedIn(hits));
  if (e.key === "ArrowDown" || e.key === "ArrowUp") picked = hits[Math.max(0, Math.min(hits.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)))]?.unit ?? null;
  else if (e.key === "Enter" && hits.length) return e.preventDefault(), goFromSearch(hits[at]);
  else if (e.key === "Escape") return e.preventDefault(), e.stopPropagation(), endSearch();
  else return;
  e.preventDefault();
  e.stopPropagation();
  render();
});

// The ended list shows the ENDED_SHOWN latest, and the unit you are in; the rest fold under "N more".
const ENDED_SHOWN = 5;
function endedRows(units, row) {
  if (units.length <= ENDED_SHOWN) return units.map(row);
  const shown = endedUnfolded ? units : units.filter((u, i) => i < ENDED_SHOWN || u.unit === current);
  const more = Object.assign(document.createElement("button"), { className: "more",
    textContent: endedUnfolded ? "fewer" : `${units.length - shown.length} more` });
  more.onclick = () => { endedUnfolded = !endedUnfolded; render(); };
  return [...shown.map(row), more];
}

// ---- the session page: the unit's list of its pages

// Each artefact link on a session page is marked open, minimized, not opened yet, or as a page that refuses to be
// framed, and the unit's pages no turn links are listed at the end of its artefact column, so the column holds every
// page of the unit. The marks are laid over the page the renderer wrote, which reads the same with no hub running. In
// the column, the mark sits before each line.
const MARKS = `
  #artefacts li:has(> .hub-mark) { grid-template-columns: 1.3rem 0.85rem minmax(0, 1fr); column-gap: 0.15rem; }
  .hub-mark { font: 0.8rem/1 ui-monospace, monospace; color: var(--muted, gray); text-align: center; }
  .hub-mark[data-hub="open"] { color: var(--accent, green); }
  a[data-artefact][data-hub="open"] { font-weight: 600; }
  a[data-artefact][data-hub="minimized"] { color: var(--muted, gray); }`;
const GLYPH = { open: "●", minimized: "–", tab: "↗", "": "○" };
const HOW = { open: "open", minimized: "minimized", tab: "refuses to be framed, so its line opens it as a browser tab", "": "not opened yet" };

function markSessionPages() {
  for (const [U, view] of sessionPages) markSessionPage(view.element.querySelector("iframe")?.contentDocument, U);
}

function markSessionPage(doc, U) {
  const u = unit(U), column = doc?.getElementById("artefacts");
  if (!u?.pages || !column) return;
  if (!doc.getElementById("hub-marks")) doc.head.append(Object.assign(doc.createElement("style"), { id: "hub-marks", textContent: MARKS }));
  const unlinked = u.pages.filter((p) => !p.linked);
  const listed = JSON.stringify(unlinked.map((p) => [p.url, p.title]));
  let section = doc.getElementById("hub-unlinked");
  if ((section?.dataset.listed ?? "[]") !== listed) {
    section?.remove();
    // above the link to the session this one continued, which closes the timeline
    if (unlinked.length) column.insertBefore(unlinkedSection(doc, unlinked, listed), column.querySelector(":scope > .tl-end.previous"));
  }
  const pages = new Map(u.pages.map((p) => [p.artefact, p]));
  for (const a of doc.querySelectorAll("a[data-artefact]")) {
    const p = pages.get(a.dataset.artefact);
    if (!p) continue;
    const m = state.members.find((x) => x.group === U && x.mid === p.id);
    const how = p.tab ? "tab" : !m ? "" : shown(m) ? "open" : "minimized";
    if ((a.dataset.hub ?? "") !== how) how ? (a.dataset.hub = how) : delete a.dataset.hub;
    // a turn's chips and Links get no mark, since it would sit in the turn's summary, where a click opens the turn
    if (!column.contains(a)) continue;
    let mark = a.previousElementSibling;
    if (!mark?.classList.contains("hub-mark")) {
      mark = Object.assign(doc.createElement("span"), { className: "hub-mark" });
      a.before(mark);
    }
    if (mark.textContent !== GLYPH[how]) mark.textContent = GLYPH[how];
    mark.dataset.hub = how;
    mark.title = HOW[how];
  }
}

// The unit's pages no turn links, as a group of the column like a turn's, under no turn's number.
function unlinkedSection(doc, pages, listed) {
  const section = Object.assign(doc.createElement("section"), { className: "group", id: "hub-unlinked" });
  section.dataset.listed = listed;
  section.innerHTML = `<span class="v-num turn-ref" title="pages of this unit no turn links">+</span>`
    + `<div class="tl"><span class="hl">pages no turn links</span><ol></ol></div>`;
  for (const p of pages) {
    const a = Object.assign(doc.createElement("a"), { className: "artefact", href: new URL(p.url, location.href).href,
      textContent: shortTitle(p),
      title: toHost(hostIn(p.url), p.url).startsWith("/f/") ? decodeURIComponent(toHost(hostIn(p.url), p.url).slice(2)) : p.url });
    a.dataset.artefact = p.artefact;
    const li = doc.createElement("li");
    li.append(Object.assign(doc.createElement("span"), { className: "n" }), a);
    section.querySelector("ol").append(li);
  }
  return section;
}

// ---- the sidebars' widths you drag, and their folds you toggle, all remembered

const SIDES = { rail: $("rail-side"), session: $("session-side") };
const WIDEST = { rail: 560, session: 1200 };
function toggleSide(name) {
  const side = SIDES[name];
  // with something maximized, the key brings its sidebar into sight rather than folding it away unseen
  if (maximized) {
    restore();
    if (!side.classList.contains("folded")) return;
  }
  side.classList.toggle("folded");
  localStorage.setItem(`wc:side:${name}:folded`, side.classList.contains("folded") ? "1" : "0");
}
const toggleRail = () => toggleSide("rail");
for (const [name, side] of Object.entries(SIDES)) {
  const width = localStorage.getItem(`wc:side:${name}:width`);
  if (width) side.style.width = `${width}px`;
  if (localStorage.getItem(`wc:side:${name}:folded`) === "1") side.classList.add("folded");
  const grip = side.querySelector(".grip");
  grip.ondblclick = () => { side.style.width = ""; localStorage.removeItem(`wc:side:${name}:width`); };
  grip.onpointerdown = (e) => {
    e.preventDefault();
    const start = e.clientX, from = side.getBoundingClientRect().width;
    grip.setPointerCapture(e.pointerId);
    grip.classList.add("active");
    document.body.classList.add("resizing"); // iframes would swallow the pointer mid-drag
    grip.onpointermove = (m) => { side.style.width = `${Math.max(140, Math.min(WIDEST[name], from + m.clientX - start))}px`; };
    grip.onlostpointercapture = () => { // after a pointerup, and a pointercancel too
      grip.onpointermove = grip.onlostpointercapture = null;
      grip.classList.remove("active");
      document.body.classList.remove("resizing");
      localStorage.setItem(`wc:side:${name}:width`, String(Math.round(side.getBoundingClientRect().width)));
    };
  };
}

// The box's height, dragged at its top edge: one for every unit's box, remembered. With none, the box is as tall as
// its text, up to a cap, unless stepped to its empty height.
const BOX_HEIGHT = "wc:box:height";
function sizeBox(px, empty = false) {
  $("session-box").classList.toggle("sized", !!px);
  $("session-box").classList.toggle("empty", empty);
  $("session-box").style.setProperty("--box-height", `${px}px`);
}
// Two heights ctrl+alt+r toggles between from inside the box: as tall as it is empty, its text scrolling in it, and
// half the sidebar; any other is a drag. A height dragged to, or fitted to the text, counts as the first.
const BOX_STEP = "wc:box:step";
sizeBox(Number(localStorage.getItem(BOX_HEIGHT)), localStorage.getItem(BOX_STEP) === "empty");
function stepBox(step = localStorage.getItem(BOX_STEP) === "half" ? "empty" : "half") {
  const area = boxes.get(current)?.area;
  if (!area || step === "fit") {
    sizeBox(0);
    localStorage.removeItem(BOX_HEIGHT);
    return localStorage.removeItem(BOX_STEP);
  }
  if (step === "empty") {
    sizeBox(0, true);
    localStorage.removeItem(BOX_HEIGHT);
    localStorage.setItem(BOX_STEP, step);
    // a textarea shrunk under its caret keeps its scroll, so the caret can end up out of sight; Chrome scrolls a
    // textarea to its caret when it takes the focus, and not when its height or its selection is set
    return area.addEventListener("transitionend", () => { if (document.activeElement === area) { area.blur(); area.focus(); } }, { once: true });
  }
  // the box takes its sidebar's zoom, so the sidebar's pixels are not the box's; its text takes what the rest leaves
  const z = area.currentCSSZoom ?? 1, tall = (e) => e.getBoundingClientRect().height / z;
  const px = Math.round(Math.max(40, tall(SIDES.session) / 2 - (tall(area.closest(".reply")) - tall(area))));
  sizeBox(px);
  localStorage.setItem(BOX_HEIGHT, String(px));
  localStorage.setItem(BOX_STEP, step);
}
// half the sidebar as it is now, once it is in sight: a unit gone to or the sidebar unfolded gives it its size too
new ResizeObserver(() => {
  if (localStorage.getItem(BOX_STEP) === "half" && SIDES.session.clientWidth && boxes.get(current)?.area.checkVisibility()) stepBox("half");
}).observe(SIDES.session);
$("box-grip").ondblclick = () => stepBox("fit");
$("box-grip").onpointerdown = (e) => {
  const grip = e.currentTarget, area = $("session-box").querySelector("textarea");
  if (!area) return;
  e.preventDefault();
  // the box takes its sidebar's zoom, so the pointer's pixels are not the box's
  const z = area.currentCSSZoom ?? 1, start = e.clientY, from = area.getBoundingClientRect().height / z;
  let px = null; // a click with no drag leaves the box as it was
  grip.setPointerCapture(e.pointerId);
  grip.classList.add("active");
  document.body.classList.add("resizing", "rows");
  grip.onpointermove = (m) => sizeBox(px = Math.round(Math.max(40, Math.min(innerHeight * 0.85 / z, from + (start - m.clientY) / z))));
  grip.onlostpointercapture = () => {
    grip.onpointermove = grip.onlostpointercapture = null;
    grip.classList.remove("active");
    document.body.classList.remove("resizing", "rows");
    if (px) { localStorage.setItem(BOX_HEIGHT, String(px)); localStorage.removeItem(BOX_STEP); }
  };
};

// ---- the session sidebar: the session page of the unit you are in, and the input box under it

// Each unit's session page, or its stand-in, in a frame of its own, kept while the unit is numbered or you are in it,
// so going back finds it where you left it. The frame is a view of no panel: what wire() and applyZoom read of one.
const sessionPages = new Map();
function drawSession() {
  const u = unit(current);
  // the keyboard in a session page or box going out of sight would leave the tab with no focus at all, as a page
  // leaving the layout would (apply)
  const own = [sessionPages.get(current)?.element, boxes.get(current)?.root];
  if (SIDES.session.contains(document.activeElement) && !own.some((e) => e?.contains(document.activeElement))) document.activeElement.blur();
  SIDES.session.classList.toggle("empty", !u);
  for (const [U, view] of sessionPages) {
    if (U === current ? view.params.url === u?.session_page?.url : unit(U)?.number) continue;
    view.element.remove(); // a session page that came to replace the stand-in loads afresh
    sessionPages.delete(U);
    loaded(view.element.querySelector("iframe"));
  }
  if (!u) return;
  if (!sessionPages.has(u.unit) && u.session_page) {
    const element = document.createElement("div");
    const iframe = Object.assign(document.createElement("iframe"), { title: `session · ${u.title}` });
    const view = { id: null, title: `session · ${u.title}`, element, params: { url: u.session_page.url, group: u.unit, kind: "session" },
      written: u.session_page.written, setBadge() {} };
    framed.set(iframe, view);
    loadIn(iframe, view); // the desk's other units wait on it too
    iframe.addEventListener("load", () => {
      if (blank(iframe)) return; // as mount has it
      wire(iframe, view);
      loaded(iframe);
    });
    element.append(iframe);
    $("session-frames").append(element);
    wireKeys(iframe, view);
    sessionPages.set(u.unit, view);
  }
  for (const [U, view] of sessionPages) {
    view.element.classList.toggle("current", U === current);
    // A page written anew since its frame loaded it reloads, whichever read saw that: an event of the stream, or
    // the read the tab makes once a stream that dropped is back, the events sent meanwhile gone.
    const written = unit(U)?.session_page?.written;
    if (written && written !== view.written) {
      view.written = written;
      reloadWhenFree(view.element.querySelector("iframe"));
    }
  }
  const box = boxOf(u.unit).root;
  if ($("session-box").firstChild !== box) $("session-box").replaceChildren(box); // moved, a box would lose the keyboard
}
const sessionHasKeyboard = () => !!current && SIDES.session.contains(document.activeElement);
function focusSession() {
  const view = sessionPages.get(current);
  if (!view || SIDES.session.classList.contains("folded")) return note("the session page's sidebar is folded away; ctrl+alt+s brings it back");
  view.element.querySelector("iframe").focus();
}
function toggleSession() {
  toggleSide("session");
  if (SIDES.session.classList.contains("folded") && sessionHasKeyboard()) focusIn(current);
}
// The questions' band at the session page's top, by the page's own fold button, so the keyboard stays where it is.
// With the sidebar folded away, the sidebar comes back with the band shown.
function toggleQuestions() {
  if (!current) return note("go into an orchestrator first (ctrl+alt+1…9)");
  const doc = sessionDoc(current), fold = doc?.getElementById("fold-band");
  if (!fold) return note("no questions wait on you in this session");
  if (!SIDES.session.classList.contains("folded")) return fold.click();
  toggleSide("session");
  if (doc.getElementById("open-questions")?.classList.contains("collapsed")) fold.click();
}
// The session page's newest turn, by the page's own control. The keyboard stays where it is, unless it is in the
// session page already, where it goes to the turn as n takes it there.
function toNewestTurn() {
  if (!current) return note("go into an orchestrator first (ctrl+alt+1…9)");
  const view = sessionPages.get(current), newest = sessionDoc(current)?.querySelector("[data-newest]");
  if (!newest) return note("the session page shows no turn yet");
  if (SIDES.session.classList.contains("folded")) toggleSide("session");
  const back = document.activeElement;
  newest.click();
  if (back && !view.element.contains(back)) back.focus({ preventScroll: true });
}

// One box per unit, kept while the tab lives; its undo history is the tab's alone. Its unsent words are kept by the
// unit's hub, which tells every tab of each change, so each browser shows the same words. Until the hub has them they
// are also in localStorage, so a reload or a browser restart with the hub away sends them once it can.
const boxes = new Map();
const TAB = Math.random().toString(36).slice(2); // names this tab's own changes, which the hub tells it of too
const DRAFT_SAVE_MS = 300;
const draftKey = (U) => `hub:draft:${U}`;
function keepDraft(box, wait = DRAFT_SAVE_MS) {
  box.unsaved = true;
  localStorage.setItem(draftKey(box.unit), box.area.value);
  clearTimeout(box.saveAfter);
  box.saveAfter = setTimeout(() => saveDraft(box), wait);
}
const postDraft = (box, body) => alone("change", hostOf(box.unit), () => post(hostOf(box.unit), "/api/draft", body));
// One write at a time, so the hub ends on the newest words; a box that changed meanwhile saves again.
async function saveDraft(box) {
  if (box.saving) return void (box.saveAgain = true);
  box.saving = true;
  const draft = box.area.value;
  const answer = await postDraft(box, { unit: box.unit, draft, by: TAB });
  box.saving = false;
  if (answer.ok && box.area.value === draft) {
    box.unsaved = false;
    localStorage.removeItem(draftKey(box.unit));
  }
  if (box.saveAgain) {
    box.saveAgain = false;
    saveDraft(box);
  }
}
// Words the hub has not got yet stay; they reach it, and every other tab, when their save lands. Of reads that cross,
// the last one asked is the one shown.
async function readDraft(box) {
  const asked = box.reads = (box.reads ?? 0) + 1;
  const answer = await postDraft(box, { unit: box.unit });
  const draft = answer.draft ?? "";
  if (!answer.ok || asked !== box.reads || box.unsaved || box.area.value === draft) return;
  box.area.value = draft;
  sessionWin(box.unit)?.waitingWords?.();
}
const syncDraft = (box) => (box.unsaved ? saveDraft(box) : readDraft(box));
// Another tab changed what is under way in a unit: its words, or what is staged on its session page.
function underWay(U, kind) {
  if (kind !== "staged" && boxes.has(U)) syncDraft(boxes.get(U));
  if (kind !== "draft") sessionWin(U)?.waitingChanged?.();
}
// The tab heard nothing for a while, its stream dropped: every box and session page of `host`, or of every host, reads
// again, and sends what never reached the hub.
const underWayAgain = (host) => {
  for (const U of new Set([...boxes.keys(), ...sessionPages.keys()])) if (!host || hostOf(U) === host) underWay(U);
};
// A unit's states, as the hub shows the registry's statuses; an idle session waits on you only where it needs you
const STATE_WORDS = { busy: "working", idle: "idle", waiting: "blocked" };

// The session's state as the session page's bar shows it, beside its model and context: none where the box says
// what there is to know (ended, on another host, forked, released).
function stateShown(u) {
  if (!u?.session || u.state === "ended" || u.unreachable || u.forked || u.released || !u.pane) return null;
  if (u.tty_job) return { word: `job ${u.tty_job.job} waits for you`, state: "tty-job" };
  if (u.state === "waiting") return { word: "blocked", state: "blocked" };
  if (u.state === "idle" && needs(u)) return { word: "waiting on you", state: "waiting", needs: true };
  return { word: STATE_WORDS[u.state] ?? u.state, state: u.state === "busy" ? "working" : "waiting" };
}
function drawState(el, u) {
  const s = stateShown(u);
  el.hidden = !s;
  el.textContent = s?.word ?? "";
  el.dataset.state = s?.state ?? "";
  el.toggleAttribute("data-needs", !!s?.needs);
}

// What the box says of its session, and whether it sends. Nothing goes to a session blocked in its terminal: what
// it waits on (a permission prompt, a question, a dialog) is answered there.
function boxState(u) {
  if (!u?.session) return { state: "none", say: "" };
  if (u.forked) return { state: "none", say: forkedWords(u), forked: true };
  if (u.released) return { state: "none", say: releasedWords(u), released: true };
  if (u.unreachable && u.copy) return { state: "none", say: `${notAnswering(u.host, u.unreachable)}. ${copyWords(u)}`, fork: true };
  if (u.unreachable) return { state: "none", say: `${notAnswering(u.host, u.unreachable)}, so nothing reaches the session until it does.` };
  if (u.state === "ended") return { state: "none", say: "the session has ended, so there is nothing to type into.", resume: true };
  if (u.untyped) return { state: "none", say: `No input box: ${u.untyped}.` };
  if (!u.pane) return { state: "none", say: "No input box. The session runs in no tmux pane, so the hub has nowhere to type; answer it in its terminal." };
  const where = u.pane.includes(":") ? `tmux session ${u.pane.split(":")[0]}` : `tmux pane ${u.pane}`;
  if (u.state === "waiting") return { state: "blocked", say: `blocked in its terminal (${u.waiting_for ?? "waiting"}). Answer it in ${where}; nothing is sent from here meanwhile.` };
  const working = u.state === "busy";
  return { state: working ? "working" : "waiting", say: "",
    title: `${enterSends() ? "enter" : "↑"} types into ${where}${working ? ", queued as typing there would be" : ""}` };
}

function showBox(box, u) {
  showOffer(box, u);
  box.area.placeholder = "";
  const { state, say, title, resume, fork, forked, released } = boxState(u);
  box.root.dataset.state = state;
  const panes = u?.state !== "ended" ? u?.panes ?? [] : [];
  for (const b of [box.pick, box.jump, box.close]) b.hidden = !panes.length;
  box.acts.hidden = !panes.length || !!u?.unreachable; // a host that does not answer is reached by none of them
  box.jump.lastChild.textContent = panes.length > 1 ? `jump · ${panes.length} panes` : "jump";
  if (!box.armed) box.close.lastChild.textContent = panes.length > 1 ? `${panes.length}` : "";
  if (typeof box.held === "object") {
    if (box.held.offer === null || box.held.offer === offerShows(u)) return;
    box.held = 0;
  }
  if (box.held && performance.now() < box.held) return; // a refusal or a sending in progress stays up a while
  box.how.classList.remove("refused");
  box.area.title = title ?? "";
  const [word, ...rest] = say.split(" · ");
  box.how.replaceChildren(...(rest.length ? [Object.assign(document.createElement("span"), { className: "state", textContent: word }), ` · ${rest.join(" · ")}`] : say ? [say] : []));
  box.how.toggleAttribute("data-needs", !!(u && needs(u)));
  const left = state === "none" ? 0 : stagedOn(box.unit), key = enterSends() ? "enter" : "↑";
  if (left) {
    const alone = Object.assign(document.createElement("button"), { type: "button", className: "alone", textContent: "send the text alone",
      title: "ctrl+enter; the answers stay staged" });
    alone.onclick = () => sendBox(box, true);
    box.how.append(Object.assign(document.createElement("span"), { className: "staged",
      textContent: `${box.how.textContent ? " · " : ""}${left} staged: ${key} shows them with your text, ${key} again sends both` }), alone);
  }
  if (resume) {
    const go = Object.assign(document.createElement("button"), { type: "button", className: "resume-now", textContent: "resume",
      title: resumeTitle(u) });
    go.onclick = () => resumeIn(box);
    box.how.append(go);
  }
  if (fork) {
    const go = Object.assign(document.createElement("button"), { type: "button", className: "resume-now", textContent: `fork onto ${home}`,
      title: forkTitle(u) });
    go.onclick = () => forkIn(box);
    box.how.append(go);
  }
  if (forked && unit(keyIn(u.forked.on, u.forked.session))) {
    const go = Object.assign(document.createElement("button"), { type: "button", className: "resume-now", textContent: "go to the fork" });
    go.onclick = () => frameUnit(keyIn(u.forked.on, u.forked.session));
    box.how.append(go);
  }
  const there = released && keyIn(u.released.to, u.session);
  if (released && unit(there)) {
    const go = Object.assign(document.createElement("button"), { type: "button", className: "resume-now", textContent: `go to it on ${u.released.to}` });
    go.onclick = () => frameUnit(there);
    box.how.append(go);
  } else if (released && answering().includes(u.released.to)) {
    const go = Object.assign(document.createElement("button"), { type: "button", className: "resume-now", textContent: `resume on ${u.released.to}`,
      title: `${u.released.to} takes the session over from its copy, and resumes it under its own id` });
    go.onclick = () => resumeOn(box, u.released.to);
    box.how.append(go);
  }
}
// Lucide's icons (ISC licence), one for each act.
const ACT_ICONS = {
  attach: '<path d="m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551"/>',
  jump: '<path d="m7 11 2-2-2-2"/><path d="M11 13h4"/><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  again: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
};
function actButton(className, words, title) {
  const b = Object.assign(document.createElement("button"), { type: "button", className, title });
  b.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ACT_ICONS[className]}</svg>`;
  b.append(Object.assign(document.createElement("span"), { textContent: words }));
  return b;
}

// What the box offers its session where the hub makes an offer: to hand off from its committed handoff, else to have
// the session write one or update one edited since its commit. A handoff a prompt came after is still handed off
// from, once a second click confirms it, and offered to update beside that; so is one from a session whose command left
// running would tell the new session nothing of its end, with no update. The handoff's link opens it in the unit,
// to be read before the click that hands off.
const OFFERS = {
  "hand-off": { button: "hand off", says: "handoff", title: "/clear in the session's pane, and the new session picks this handoff up; the tab goes with it" },
  update: { button: "update", says: "handoff edited since its commit", title: "asks the session to bring its handoff up to date and commit it" },
  write: { button: "write handoff", says: "no handoff yet", title: "asks the session to write its handoff and commit it" },
};
const offerOf = (u) => u?.unreachable ? null : u?.handoff;
const offerShows = (u) => (h => h ? `${h.offer} ${h.path ?? ""} ${h.at ?? ""} ${!!h.behind} ${!!h.unheard} ${(h.jobs ?? []).map(j => j.job)}` : "")(offerOf(u));
// The session's jobs a hand-off carries to the new session: "carries 2 jobs", each named in its tip.
function carried(jobs) {
  if (!jobs?.length) return [];
  return [Object.assign(document.createElement("span"), { className: "carries", textContent: `carries ${jobs.length} job${jobs.length > 1 ? "s" : ""}`,
    title: `a hand-off carries these to the new session, which the pickup line names:\n${jobs.map(j => `${j.command} (${j.job})`).join("\n")}` })];
}
function showOffer(box, u) {
  const h = offerOf(u);
  box.offer.hidden = !h;
  const shows = offerShows(u);
  if (!h || box.offer.dataset.shows === shows) return;
  box.offer.dataset.shows = shows;
  const button = (offer) => {
    const { button: text, title } = OFFERS[offer];
    const go = Object.assign(document.createElement("button"), { type: "button", textContent: text, title });
    go.onclick = () => handOff(box, h, offer);
    return go;
  };
  const jobs = carried(h.jobs);
  if (!h.path) return box.offer.replaceChildren(...jobs, Object.assign(button(h.offer), { title: `${OFFERS[h.offer].says}: ${OFFERS[h.offer].title}` }));
  const said = h.behind ? "written before your last message" : h.offer === "update" ? "edited since its commit" : "committed";
  const link = Object.assign(document.createElement("a"), { href: h.url, textContent: "handoff", title: `${h.path}\n${said}` });
  link.onclick = (e) => { e.preventDefault(); route(new URL(h.url, location.href).href, box.unit); };
  if (!h.behind && !h.unheard) return box.offer.replaceChildren(link, ...jobs, button(h.offer));
  const go = button("hand-off");
  if (h.unheard) go.title = `a command it left running still runs, and the new session will not hear of its end\n${go.title}`;
  go.classList.add("behind");
  go.onclick = () => {
    if (performance.now() < (go.armedUntil ?? 0)) return handOff(box, h, "hand-off");
    go.armedUntil = performance.now() + CONFIRM_MS;
    go.textContent = "hand off anyway? again to confirm";
    setTimeout(() => { go.textContent = OFFERS["hand-off"].button; }, CONFIRM_MS);
  };
  box.offer.replaceChildren(link, ...jobs, go, ...(h.behind ? [button("update")] : []));
}

async function handOff(box, { path, at, behind, unheard }, offer) {
  if (box.sending) return;
  box.sending = true;
  box.held = Infinity;
  box.how.classList.remove("refused");
  box.how.textContent = offer === "hand-off" ? "handing off: /clear, then the new session picks up the handoff" : `asking the session to ${offer} its handoff`;
  const answer = await post(hostOf(box.unit), "/api/hand-off", { unit: box.unit, offer, path, at, behind, unheard });
  box.sending = false;
  box.held = 0;
  if (answer.ok && answer.asked) return tell(box, `asked the session to ${answer.asked} its handoff; read it before you hand off`);
  // a step refused after the /clear started a new session: the old one is gone, and the new one is where to act
  if (!answer.ok && !answer.unit) {
    const refusal = refuse(box, `${offer === "hand-off" ? "not handed off" : "not asked"}: ${answer.error}`, null);
    await refresh([], hostOf(box.unit));
    if (box.held === refusal) refusal.offer = offerShows(unit(box.unit));
    return;
  }
  await refresh([], hostOf(box.unit));
  frameUnit(answer.unit);
  if (current !== answer.unit) return answer.ok ? tell(box, `handed off to session ${answer.unit.slice(0, 8)}`) : refuse(box, `not handed off: ${answer.error}`);
  focusBox();
  if (!answer.ok) refuse(boxOf(answer.unit), `not handed off: ${answer.error}`);
}

// A refused hand-off stays said until the next click, or until what the box offers changes from what it offered
// once the refusal came, which the refusal's hold holds: none yet before the tab has read the units again (showBox).
function refuse(box, text, offer = offerShows(unit(box.unit))) {
  box.held = { offer };
  box.how.textContent = text;
  box.how.classList.add("refused");
  return box.held;
}

function tell(box, text, refused = false, ms = refused ? 6000 : 2500) {
  box.held = performance.now() + ms;
  box.how.textContent = text;
  box.how.classList.toggle("refused", refused);
  setTimeout(() => showBox(box, unit(box.unit)), ms);
}

function boxOf(U) {
  if (boxes.has(U)) return boxes.get(U);
  const root = Object.assign(document.createElement("div"), { className: "reply" });
  const how = Object.assign(document.createElement("div"), { className: "how" });
  const area = Object.assign(document.createElement("textarea"), { rows: 2, spellcheck: true });
  const offer = Object.assign(document.createElement("div"), { className: "handoff", hidden: true });
  const unsaved = localStorage.getItem(draftKey(U));
  area.value = unsaved ?? "";
  const acts = Object.assign(document.createElement("div"), { className: "acts" });
  const act = (className, words, title) => {
    const b = actButton(className, words, title);
    acts.append(b);
    return b;
  };
  // a phone has no file to paste or drop: its own picker gives one, which goes in as a dropped file does
  const pick = act("attach", "upload", "a file from this device, which goes in as the path the hub saved it under");
  const picker = Object.assign(document.createElement("input"), { type: "file", multiple: true, hidden: true });
  const jump = act("jump", "jump", "the tmux client you typed in last to this session's pane (ctrl+alt+g)");
  const close = act("close", "", "kill every tmux pane this session runs in, its shell too; a second click confirms (ctrl+alt+x)");
  close.setAttribute("aria-label", "close pane");
  const bar = Object.assign(document.createElement("div"), { className: "bar" });
  bar.append(offer, acts);
  const foot = Object.assign(document.createElement("div"), { className: "foot" });
  foot.append(how);
  // a touch screen's enter makes a new line, so at phone width the box sends by a button of its own
  const send = Object.assign(document.createElement("button"), { type: "button", className: "send", textContent: "↑", title: "send" });
  send.setAttribute("aria-label", "send");
  send.addEventListener("pointerdown", (e) => e.preventDefault()); // the keyboard stays in the box, its text cleared as enter clears it
  const line = Object.assign(document.createElement("div"), { className: "line" });
  line.append(area, send);
  const composer = Object.assign(document.createElement("div"), { className: "composer" });
  composer.append(line, foot);
  root.append(bar, composer, picker);
  const box = { unit: U, root, how, offer, area, acts, pick, jump, close, held: 0, sending: false, armed: 0, stuck: null, unsaved: unsaved !== null };
  pick.addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => {
    if (picker.files.length) attach(box, [...picker.files]);
    picker.value = ""; // the same file picked again is a change too
  });
  jump.addEventListener("click", () => jumpTo(box));
  send.addEventListener("click", () => sendBox(box));
  close.addEventListener("click", () => closePanes(box));
  boxes.set(U, box);
  area.addEventListener("input", () => { keepDraft(box); sessionWin(box.unit)?.waitingWords?.(); }); // the page's review shows the words below its batch
  // Only the user's own Enter sends, never one a page in the tab made up.
  area.addEventListener("keydown", (e) => {
    if (!e.isTrusted || e.isComposing || e.shiftKey || e.altKey || e.metaKey) return;
    if (e.key === "Escape" && !e.ctrlKey && reviewing(U)) return e.preventDefault(), closeReview(box);
    if (e.key !== "Enter" || !(enterSends() || e.ctrlKey)) return;
    e.preventDefault();
    if (!e.repeat) sendBox(box, e.ctrlKey); // held down, it would send the review it opened before you read it
  });
  takesFiles(area, (files) => attach(box, files));
  showBox(box, unit(U));
  syncDraft(box);
  return box;
}

// An action, to the hub of the host it acts on: a JSON body names its unit as the tab keys it, and the answer names a
// unit as the tab keys it.
const post = (host, path, body, type = "application/json") =>
  hubFetch(base(host) + path, { method: "POST", headers: { "Content-Type": type, "X-Hub-Token": TOKEN },
    body: type === "application/json" ? JSON.stringify(outgoing(body)) : body })
    .then(async (r) => hosted(host, { ok: r.ok, ...(await r.json().catch(() => ({ error: `the hub answered ${r.status}` }))) }),
      () => ({ ok: false, error: "the hub is down; nothing was sent" }));

// The box's own send. With answers staged on the session page, the first opens the page's review, which shows them with
// the box's words below, and the next sends what it shows; `alone` sends the words and leaves the answers staged. A slash
// command goes alone too, since Claude Code reads one only at a message's start. Where the last send is stuck in the
// session's input box and the box's words are still those, it presses Enter there instead, as typing them again would
// put them in a second time.
const COMMAND = /^\/[\w:-]+(\s|$)/;
async function sendBox(box, alone = false) {
  const text = box.area.value;
  if (box.stuck && text === box.stuck.typed) return enterAgain(box);
  if (!alone && reviewing(box.unit)) return sendBatch(box.unit);
  if (!alone && !COMMAND.test(text) && stagedOn(box.unit) && openReview(box)) return;
  if (!text.trim()) return;
  if (reviewing(box.unit)) closeReview(box);
  const answer = await typeInto(box, text, text), left = stagedOn(box.unit);
  if (answer.ok && left) tell(box, `sent to tmux pane ${answer.pane} · ${left} staged, not sent`);
}

// The session page's review, by the page's own controls, the keyboard staying in the box; on a phone it goes down, so
// the review has the room. Opening answers whether the review shows: a page of an mx from before it has none.
const reviewing = (U) => !!sessionWin(U)?.waitingReviewing?.();
function openReview(box) {
  sessionDoc(box.unit)?.querySelector('[data-act="review"]')?.click();
  phone() ? box.area.blur() : box.area.focus();
  return reviewing(box.unit);
}
function closeReview(box) {
  sessionDoc(box.unit)?.getElementById("card-dialog")?.click(); // its backdrop, which closes a card under the review too
  box.area.focus();
}

// Into the session's pane as one message: `text`, which carries `typed`, the box's words as they stood, cleared from
// the box once it went, and `then` run. Answers whether it went. One typed there that the session did not take stays
// the box's `stuck` until a send goes.
async function typeInto(box, text, typed, then = () => {}) {
  return sendToPane(box, { unit: box.unit, text }, "/api/type", { text, typed, then });
}

async function enterAgain(box) {
  return sendToPane(box, { unit: box.unit }, "/api/enter", box.stuck);
}

async function sendToPane(box, body, route, { text, typed, then }) {
  if (box.sending) return { ok: false, error: "a send is under way" };
  const { state, say } = boxState(unit(box.unit));
  if (state === "blocked" || state === "none") { tell(box, say, true); return { ok: false, error: say }; }
  box.sending = true;
  const answer = await post(hostOf(box.unit), route, body);
  box.sending = false;
  if (answer.ok || "stuck" in answer) box.stuck = answer.stuck ? { text, typed, then } : null; // a hub that never answered knows nothing of it
  if (answer.stuck) { tell(box, `not sent: ${answer.error} · Enter here presses Enter there`, true); return answer; }
  if (!answer.ok) { tell(box, `not sent: ${answer.error}`, true); return answer; }
  then();
  // Cleared through the browser's own editing, so ctrl+z brings back what was sent; what was typed meanwhile stays.
  const area = box.area;
  if (typed && area.value.startsWith(typed) && document.activeElement === area) {
    area.setSelectionRange(0, typed.length);
    document.execCommand("delete");
  } else if (typed && area.value.startsWith(typed)) area.value = area.value.slice(typed.length);
  keepDraft(box, 0);
  if (phone()) area.blur(); // the phone's keyboard goes down, the session page in sight again
  const doc = sessionDoc(box.unit);
  keepSent(box.unit, [...sentOf(box.unit), { text, at: Date.now(), seen: doc ? shownAs(doc, text) : 0 }]);
  showSent(box.unit);
  tell(box, `sent to tmux pane ${answer.pane}`);
  return answer;
}

// What a unit's session page (the mx plugin's page.js) asks of the tab for what waits on the user: what they staged on
// its items, kept by the session's hub (POST /api/staged), the box's words, and the send from its review of the batch,
// which carries those words below the batch. The page is the plugin's own render, whose records' markdown carries no
// markup of its own, so its script is trusted with the staging; a send still wants the user's own key or click in it,
// as the box's Enter does. A window no unit frames as its session page is refused.
const sessionWin = (U) => sessionPages.get(U)?.element.querySelector("iframe")?.contentWindow ?? null;
const unitOfPage = (win) => [...sessionPages.keys()].find((U) => sessionWin(U) === win);
// How many answers are staged on U's session page; a page of an mx from before staging has none.
const stagedOn = (U) => sessionWin(U)?.waitingStaged?.() ?? 0;
// Each act on the unit whose session page `win` is; a window no unit holds gets a refusal.
const ofUnit = (act) => (win, ...rest) => {
  const U = unitOfPage(win);
  return U === undefined ? { ok: false, error: "no unit holds this page as its session page" } : act(U, win, ...rest);
};
window.hubWaiting = {
  holds: (win) => unitOfPage(win) !== undefined,
  restaged: ofUnit((U) => showBox(boxOf(U), unit(U))), // the page has read what it staged: the box counts it
  load: ofUnit((U) => post(hostOf(U), "/api/staged", { unit: U })),
  save: ofUnit((U, win, doc) => {
    showBox(boxOf(U), unit(U));
    return post(hostOf(U), "/api/staged", { unit: U, staged: doc, by: TAB });
  }),
  // the same of another session's page, which took over an item staged here; `by` no tab, so that one showing it hears
  stagedOf: ofUnit((U, win, session) => post(hostOf(U), "/api/staged", { unit: session })),
  stageOn: ofUnit((U, win, session, doc) => post(hostOf(U), "/api/staged", { unit: session, staged: doc, by: null })),
  words: ofUnit((U) => boxOf(U).area.value),
  drop: ofUnit((U, win, file) => saveFile(hostOf(U), keyOf(U), file)), // answers {ok, path}, or {ok: false, error}
  send: ofUnit(async (U, win) => {
    if (!(Date.now() - (gestured.get(win.document) ?? 0) < GESTURE_MS)) return { ok: false, error: "a send wants your own key or click on the page" };
    return sendBatch(U);
  }),
};
// The batch staged on U's session page with the box's words below it, as one message; the lines that went leave the
// page's cards.
function sendBatch(U) {
  const batch = sessionWin(U).waitingBatch(), box = boxOf(U), typed = box.area.value, text = [batch, typed.trim()].filter(Boolean).join("\n\n");
  if (!text) return { ok: false, error: "nothing to send" };
  return typeInto(box, text, typed, async () => {
    if (!batch) return;
    const inBox = document.activeElement === box.area;
    await sessionWin(U)?.waitingSent?.(batch); // the page as it is now: a render may have reloaded it while the send was under way
    if (inBox && !phone()) box.area.focus(); // the page takes the keyboard to its tasks
  });
}

// What the box sent that the session page does not show yet, since the page renders the user's messages only as a
// turn ends: shown meanwhile at the top of the page's turns as the turn under way, the words whole, until a render
// shows them, or shows a turn that ended after it was sent (the session takes a message sent while it works into the
// turn under way). Kept per unit in localStorage, so a reload keeps them too, and dropped once the session ends. `seen`
// counts the messages the page showed that read as this one when it was sent, so an older message of the same words
// does not count as it.
const sentKey = (U) => `hub:sent:${U}`;
const sentOf = (U) => JSON.parse(localStorage.getItem(sentKey(U)) || "[]");
const keepSent = (U, list) => list.length ? localStorage.setItem(sentKey(U), JSON.stringify(list)) : localStorage.removeItem(sentKey(U));
const sessionDoc = (U) => {
  try { return sessionWin(U)?.document ?? null; } catch { return null; }
};
// The page shows a message whole, its line breaks as markup, and only the later of two where the later one extends
// the first, as a resubmission does; so words alone compare, and a later message that starts with this one counts.
// Claude Code keeps a message other than as it was typed: a file's path in it as the image it attached ([Image #2]),
// a long paste wrapped in <pasted_content>. Those leave the words compared on both sides.
const words = (text) => text.replace(/<\/?pasted_content\b[^>]*>/g, "").replace(/\[Image[^\]]*\]/g, "")
  .replace(/\S*\/container-hub\/drops\/\S*/g, "").replace(/\s+/g, "");
const shownAs = (doc, text) =>
  [...doc.querySelectorAll(".said.you .msg")].filter((m) => !m.closest("#hub-sent") && words(m.textContent).startsWith(words(text))).length;
// A turn of the page that ended after `at`, as its data-at says (a page of an older mx carries none).
const turnSince = (doc, at) => [...doc.querySelectorAll("[data-block][data-at]")].some((t) => Date.parse(t.dataset.at) > at);

// What the hub adds to a session page: an element of its document, a style sheet once, and a time as the page's own.
const builder = (doc) => (tag, { dataset = {}, ...props } = {}, ...children) => {
  const e = Object.assign(doc.createElement(tag), props);
  Object.assign(e.dataset, dataset); // a read-only property of the element, set through
  e.append(...children);
  return e;
};
const addStyle = (doc, id, css) => doc.getElementById(id) || doc.head.append(Object.assign(doc.createElement("style"), { id, textContent: css }));
// One formatter each, made once: the rail asks for a time per row at every draw, and a formatter is slow to make.
const CLOCK = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const DAY_CLOCK = new Intl.DateTimeFormat([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const clock = (ms) => CLOCK.format(ms);
// A time that may be days ago, as a host down for days leaves its copy: the clock alone where it is today's.
const dayClock = (ms) => (new Date(ms).toDateString() === new Date().toDateString() ? clock(ms) : DAY_CLOCK.format(ms));

// The page's own classes (.v-meta, .said-text, .msg) carry its type; this lays the hub's blocks out as turns, a mark
// in the number's place, the sent block's marked as the rail's is while the session works.
const BLOCK_STYLE = `
  #hub-sent, #hub-runs { display: grid; grid-template-columns: var(--rail, 2.75rem) minmax(0, 1fr); padding: 0.7rem 0 1.1rem; }
  #hub-sent .mark, #hub-runs .mark { width: 0.6rem; height: 0.6rem; margin-top: 0.45rem; box-sizing: border-box; border-radius: 50%; }
  #hub-sent .head, #hub-runs .head { margin: 0; }`;
const SENT_STYLE = `
  #hub-sent .mark { border: 1.5px solid var(--muted, gray); }
  #hub-sent[data-state="working"] .mark { border-color: var(--accent-2, gray); box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent-2, gray) 30%, transparent); }
  #hub-sent[data-state="blocked"] .mark { border: 0; background: var(--red, var(--accent-2)); }
  #hub-sent[data-state="blocked"] .state { color: var(--red, var(--accent-2)); }
  #hub-sent .head .who { color: var(--accent, green); }
  #hub-sent[data-state="refused"] .mark { border-color: var(--red, var(--accent-2)); }
  #hub-sent[data-state="refused"] .state, #hub-sent .refused { color: var(--red, var(--accent-2)); }
  #hub-sent .refused { margin: 0.2rem 0 0; }
  #hub-sent .said-text { margin-top: 0.45rem; }
  #hub-sent .said-text.clamped { max-height: 12em; overflow: hidden; mask-image: linear-gradient(#000 60%, transparent); }
  #hub-sent .more { display: block; margin-top: 0.35rem; padding: 0; border: 0; background: none; cursor: pointer; }
  #hub-sent .more:hover { color: var(--accent, green); }`;

// A page still loading is drawn on once its load wires it: drawn into now, the block would land in a body the
// parser has not filled yet, above the page's bar.
const ready = (doc) => doc?.body && doc.readyState !== "loading";

function showSent(U, doc = sessionDoc(U)) {
  if (!ready(doc)) return;
  const list = sentOf(U).filter((m) => shownAs(doc, m.text) <= m.seen && !turnSince(doc, m.at));
  keepSent(U, list);
  doc.getElementById("hub-sent")?.remove();
  if (!list.length) return;
  addStyle(doc, "hub-block-style", BLOCK_STYLE);
  addStyle(doc, "hub-sent-style", SENT_STYLE);
  const section = sentTurn(doc, list);
  const turns = doc.querySelector(".turns");
  turns ? turns.prepend(section) : doc.body.append(section);
  const text = section.querySelector(".said-text");
  if (text.scrollHeight <= text.clientHeight + 2) {
    text.classList.remove("clamped");
    section.querySelector(".more").remove();
  }
  drawSentState(U, doc);
}

// The messages as the turn under way: who and when, what the session is doing with them, then their words.
function sentTurn(doc, list) {
  const el = builder(doc), at = clock(list[0].at);
  const count = list.length > 1 ? ` · ${list.length} messages` : "";
  const msgs = list.map((m) => el("div", { className: "msg", dataset: { at: m.at, command: slashCommand(m.text) } }, ...m.text.split(/\n[ \t]*\n+/).filter((p) => p.trim())
    .map((p) => el("p", {}, ...p.trim().split("\n").flatMap((line, i) => (i ? [doc.createElement("br"), line] : [line]))))));
  const text = el("div", { className: "said-text clamped" }, ...msgs);
  const n = list.reduce((sum, m) => sum + m.text.split(/\s+/).filter(Boolean).length, 0);
  const more = el("button", { className: "more v-meta", textContent: `show all · ${n.toLocaleString()} words` });
  more.addEventListener("click", () => {
    const folded = text.classList.toggle("clamped");
    more.textContent = folded ? `show all · ${n.toLocaleString()} words` : "show less";
  });
  return el("section", { id: "hub-sent", ariaLabel: "sent from the hub, no turn has answered it yet" },
    el("span", { className: "mark" }),
    el("div", {}, el("p", { className: "v-meta head" }, el("span", { className: "who", textContent: "you" }),
      ` · ${at}${count} · `, el("span", { className: "state" })), text, more));
}

// The slash command a message is, as a base harness reads one: its first word, where that starts with a slash.
const slashCommand = (text) => /^\/\S+/.exec(text.trim())?.[0] ?? "";
// The refusal of a message sent at `at` (ms), as the transcript has it: a slash command of that name
// refused after the message went. A refusal has a second of grace, for a host whose clock runs behind the tab's.
const refusalOf = (u, command, at) => (command && (u.refused ?? []).find((r) => r.command === command && r.at * 1000 >= at - 1000)) || null;

// What the session is doing with what was sent, as the registry has it, and under each message its base harness refused,
// what it said; an ended session has done all it will.
function drawSentState(U, doc = sessionDoc(U)) {
  const section = doc?.getElementById("hub-sent"), u = unit(U);
  if (!section || !u) return;
  if (u.state === "ended") {
    keepSent(U, []);
    return section.remove();
  }
  const msgs = [...section.querySelectorAll(".msg")];
  for (const m of msgs) {
    const refusal = refusalOf(u, m.dataset.command, Number(m.dataset.at));
    m.querySelector(".refused")?.remove();
    if (refusal) m.append(Object.assign(doc.createElement("p"), { className: "refused v-meta", textContent: `not run: ${refusal.says}` }));
  }
  const refused = msgs.every((m) => m.querySelector(".refused"));
  const [state, says] = u.state === "waiting" ? ["blocked", `blocked in its terminal (${u.waiting_for ?? "waiting"})`]
    : u.state === "busy" ? ["working", "working on it"] : refused ? ["refused", "refused by its base harness"] : ["idle", "not taken up yet"];
  section.dataset.state = state;
  section.querySelector(".state").textContent = says;
}

// What an idle session waits on, at the top of its session page's turns, under what the box sent: one line naming the
// run, or how many, and how long the oldest has run, which opens to each run's age and command and the watchers in
// one quiet line after them. Drawn again only when the list or the minute changes, since the rail redraws on every
// event, and left open where the reader opened it.
const RUNS_STYLE = `
  #hub-runs { display: block; padding: 0.45rem 0 0.6rem; }
  #hub-runs .mark { background: var(--accent-2, gray); margin-top: 0.3rem; }
  #hub-runs summary { display: grid; grid-template-columns: var(--rail, 2.75rem) minmax(0, 1fr); list-style: none; cursor: pointer; }
  #hub-runs summary::-webkit-details-marker { display: none; }
  /* only the run's description gives way to a narrow page; the age and the arrow stay */
  #hub-runs summary .head { display: flex; min-width: 0; white-space: pre; }
  #hub-runs summary .head > * { flex: none; }
  #hub-runs summary .head > .what { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  #hub-runs summary .head::after { content: " ▾"; flex: none; }
  #hub-runs[open] summary .head::after { content: " ▴"; }
  #hub-runs .body { padding-left: var(--rail, 2.75rem); }
  #hub-runs summary:hover .what { color: var(--accent, green); }
  #hub-runs .head .who { color: var(--accent-2, gray); }
  #hub-runs .head .what { color: var(--body, inherit); }
  #hub-runs ul { margin: 0.45rem 0 0; padding: 0; list-style: none; }
  #hub-runs li { margin: 0 0 0.5rem; }
  #hub-runs li .age { display: block; margin-top: 0.1rem; }
  #hub-runs code { display: block; margin-top: 0.05rem; padding: 0; background: none; font-size: 0.8rem; color: var(--muted, gray); overflow-wrap: anywhere; }
  #hub-runs .watching { margin-top: 0.2rem; }
  #hub-runs .unread { color: var(--red, var(--accent-2)); }`;

// When a command started, the day too where that was before today, and how long it has run.
const started = (at) => {
  const day = new Date(at * 1000).toDateString() === new Date().toDateString() ? ""
    : `${new Date(at * 1000).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} `;
  return `since ${day}${clock(at * 1000)} · ${shortTime(Math.max(0, Date.now() / 1000 - at))}`;
};

function showRuns(U, doc = sessionDoc(U)) {
  if (!ready(doc)) return;
  const u = unit(U), waits = runs(u), quiet = watchers(u), unread = unreadJobs(u);
  const drawn = JSON.stringify([waits, quiet, unread, u?.state, Math.floor(Date.now() / 60000)]);
  const was = doc.getElementById("hub-runs");
  if (was?.dataset.drawn === drawn) return;
  was?.remove();
  if (!["idle", "busy"].includes(u?.state) || !(waits.length || unread)) return;
  addStyle(doc, "hub-block-style", BLOCK_STYLE);
  addStyle(doc, "hub-runs-style", RUNS_STYLE);
  const el = builder(doc);
  const n = waits.length, oldest = Math.min(...waits.map((r) => r.at || Infinity));
  const what = n === 1 ? waits[0].what : `${n} jobs`;
  const age = Number.isFinite(oldest) ? ` · ${shortTime(Math.max(0, Date.now() / 1000 - oldest))}` : "";
  const doing = !n ? "" : u.state === "idle" ? " · waiting on " : " · also running ";
  const section = el("details", { id: "hub-runs", ariaLabel: "the session's jobs that still run", open: !!was?.open },
    el("summary", { title: waits.map((r) => r.what).join("\n") }, el("span", { className: "mark" }),
      el("span", { className: "v-meta head" },
        el("span", { className: "who", textContent: u.state === "idle" ? "idle" : "working" }),
        el("span", { textContent: doing }),
        el("span", { className: "what", textContent: n ? what : "" }), el("span", { textContent: age }),
        ...(unread ? [el("span", { className: "unread", textContent: " · its jobs could not be read" })] : []))),
    el("div", { className: "body" },
      ...(unread ? [el("p", { className: "v-meta unread", textContent: `it may wait on one that does not show: ${u.jobs_unread}` })] : []),
      ...(n ? [el("ul", {}, ...waits.map((r) => el("li", {}, r.what,
        el("span", { className: "v-meta age", textContent: r.at ? started(r.at) : "" }),
        el("code", { textContent: r.command }))))] : []),
      ...(quiet.length ? [el("p", { className: "v-meta watching", title: quiet.map((r) => r.command).join("\n"),
        textContent: `also running until stopped: ${quiet.map((r) => r.at ? `${r.what} · ${shortTime(Date.now() / 1000 - r.at)}` : r.what).join("; ")}` })] : [])));
  section.dataset.drawn = drawn;
  const sent = doc.getElementById("hub-sent"), turns = doc.querySelector(".turns");
  sent ? sent.after(section) : turns ? turns.prepend(section) : doc.body.append(section);
}

// The session sidebar's own tools, in its session page's bar beside the page's own: the model and effort the session
// runs on, its context use, and the sidebar's zoom. They keep their size at any zoom, so a click on + never moves the next one's target. A page with no
// bar (a page of an older mx) leaves them in the row over the sidebar.
const TOOLS_STYLE = `
  .hub-tools { display: inline-flex; align-items: center; gap: 16px; min-width: 0; margin-right: 8px; font: 400 12.5px/1 "IBM Plex Mono", ui-monospace, monospace;
    color: var(--muted, gray); white-space: nowrap; }
  .hub-tools .ctx { display: inline-flex; align-items: center; gap: 6px; }
  .hub-tools .meter { position: relative; display: inline-block; width: 40px; height: 4px; border-radius: 2px; background: var(--edge, #8884); overflow: hidden; }
  .hub-tools .meter .fill { position: absolute; inset: 0 auto 0 0; border-radius: 2px; background: var(--accent, green); }
  .hub-tools [data-tone="ahead"] .meter .fill { background: var(--accent-2, olive); }
  .hub-tools [data-tone="over"] .meter .fill { background: var(--red, var(--accent-2)); }
  .hub-tools .ctx .pct { color: var(--body, inherit); }
  /* the bar keeps to its page: the meter gives way first, whose number stays, then the model */
  .hub-tools > * { flex: none; }
  .hub-tools > .ran { flex: 0 1 auto; min-width: 0; line-height: 1.4; overflow: hidden; text-overflow: ellipsis; }
  @media (max-width: 740px) { .hub-tools .meter { display: none; } }
  .hub-tools .ran:empty, .hub-tools .state[hidden] { display: none; }
  .hub-tools .state { color: var(--body, inherit); }
  .hub-tools .state::before { content: ""; display: inline-block; width: 6px; height: 6px; margin-right: 6px; border-radius: 50%;
    vertical-align: 0; border: 1.5px solid var(--muted, gray); box-sizing: border-box; }
  .hub-tools .state[data-needs]::before { border: 0; background: var(--accent, green); }
  .hub-tools .state[data-state="working"]::before { border-color: var(--accent-2, gray); }
  .hub-tools .state[data-state="tty-job"]::before { border: 0; background: var(--purple, var(--accent-2)); }
  .hub-tools .state[data-state="blocked"]::before { border: 0; background: var(--red, var(--accent-2)); }
  .hub-tools .zoom { display: inline-flex; align-items: center; }
  .hub-tools .zoom button { padding: 3px 5px; border: 0; border-radius: 3px; background: none; color: inherit; font: inherit; cursor: pointer; }
  .hub-tools .zoom button:hover { color: var(--accent, green); background: color-mix(in srgb, currentColor 8%, transparent); }
  .hub-tools .zoom .pct { min-width: 4ch; text-align: center; }
  /* at phone width the bar keeps to the screen's width: no zoom, no model, and no keys, which a phone has none of;
     what is left gives way before the page's own buttons, its view toggle above all */
  .hub-phone .hub-tools .zoom, .hub-phone .hub-tools .ran, .hub-phone kbd:not(.n), .hub-phone .bar #keys { display: none; }
  .hub-phone .bar { gap: 4px; padding: 0 10px; }
  .hub-phone .hub-tools { flex: 0 1 auto; min-width: 0; overflow: hidden; gap: 10px; margin-right: 0; }`;
function sessionTools(U, doc = sessionDoc(U)) {
  const where = doc?.querySelector(".bar > .where");
  if (!where) return false;
  addStyle(doc, "hub-tools-style", TOOLS_STYLE);
  doc.documentElement.classList.toggle("hub-phone", phone());
  let tools = doc.getElementById("hub-tools");
  if (!tools) {
    const el = builder(doc);
    const zoom = (text, className, title, step) => el("button", { className, title, textContent: text, onclick: () => zoomSide("session", step) });
    tools = el("span", { id: "hub-tools", className: "hub-tools" },
      el("span", { className: "state" }),
      el("span", { className: "ran", title: "the model and effort the session runs on, as its statusline last had them" }),
      el("span", { className: "ctx" }),
      el("span", { className: "zoom" }, zoom("−", "out", "zoom out (ctrl+alt+-)", -1), zoom("", "pct", "back to 100% (ctrl+alt+#)", 0),
        zoom("+", "in", "zoom in (ctrl+alt++)", +1)));
    where.after(tools);
  }
  tools.style.zoom = String(1 / sideZooms.session);
  tools.querySelector(".zoom .pct").textContent = `${Math.round(sideZooms.session * 100)}%`;
  const ctx = tools.querySelector(".ctx"), c = unit(U)?.context;
  drawState(tools.querySelector(".state"), unit(U));
  drawPlace(U, doc, where);
  tools.querySelector(".ran").textContent = [c?.model, c?.effort].filter(Boolean).join(" · ");
  const drawn = c ? `${Math.floor(c.used_percentage ?? 0)} ${c.total_input_tokens}` : "";
  if (ctx.dataset.drawn !== drawn) {
    ctx.dataset.drawn = drawn;
    const use = c && contextUse(c);
    ctx.replaceChildren(...(use ? [document.createTextNode("ctx"), ...[...use.childNodes]] : []));
    if (use) Object.assign(ctx, { title: use.title }).dataset.tone = use.dataset.tone;
  }
  return true;
}
// The row over the session sidebar goes where the session page in sight holds the tools.
const drawTools = () => {
  if (moveMenu.U && moveMenu.U !== current) closePlace(); // its menu goes with the page it opened on
  const inPage = !!current && sessionTools(current);
  SIDES.session.classList.toggle("tools-in-page", inPage);
  if (current && !inPage) drawPlace(current, document, SIDES.session.querySelector(".head")); // a page with no bar
  drawState(SIDES.session.querySelector(".head .state"), unit(current));
};

// A file pasted or dropped into a textarea goes in as the path the hub saved it under; text stays the browser's own to
// insert.
function takesFiles(area, take) {
  // a phone's clipboard may hold its image among the items alone
  const files = (data) => (data?.files.length ? [...data.files] : [...(data?.items ?? [])].filter((x) => x.kind === "file").map((x) => x.getAsFile()).filter(Boolean));
  area.addEventListener("paste", (e) => { if (files(e.clipboardData).length) { e.preventDefault(); take(files(e.clipboardData)); } });
  area.addEventListener("dragover", (e) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); });
  area.addEventListener("drop", (e) => { if (files(e.dataTransfer).length) { e.preventDefault(); take(files(e.dataTransfer)); } });
}

// `file` saved by the hub of `host`, for the unit keyed `key` (none: a session about to start).
const saveFile = (host, key, file) =>
  post(host, `/api/drop?${key ? `unit=${encodeURIComponent(key)}&` : ""}name=${encodeURIComponent(file.name)}`, file, "application/octet-stream");

const attach = (box, files) => saveInto(box.area, hostOf(box.unit), keyOf(box.unit), files, (text, refused) => tell(box, text, refused));

// `files` saved as saveFile saves one, their paths put into
// `area` in place of what was selected as they came; `say` reports how it goes. Typing goes on meanwhile: the place moves
// with the text around it, and the cursor stays where the typing has it.
let pastes = 0, putting = 0; // counted, so of two at one place the later's path goes after the earlier's, whichever is saved first
async function saveInto(area, host, key, files, say) {
  const n = ++pastes;
  area.focus();
  let { selectionStart: from, selectionEnd: to, value: was } = area;
  // One edit since `was`, as the browser leaves it: the cursor at its end.
  const edited = () => {
    const now = area.value;
    if (now === was) return;
    let tail = Math.min(was.length, now.length - area.selectionEnd), head = 0;
    while (was.slice(was.length - tail) !== now.slice(now.length - tail)) tail--;
    while (head < Math.min(was.length, now.length) - tail && was[head] === now[head]) head++;
    const end = was.length - tail, by = now.length - was.length;
    if (head < to && end > from) from = to = Math.min(head, from); // typed over: what was typed stays, after the place
    else if (from < to ? end <= from : head < from || (head === from && putting && putting < n)) { from += by; to += by; }
    was = now;
  };
  area.addEventListener("input", edited);
  say(`saving ${files.map((f) => f.name || "a pasted file").join(", ")}`);
  const paths = [], refused = [];
  for (const f of files) {
    const answer = await saveFile(host, key, f);
    if (answer.ok) paths.push(answer.path);
    else refused.push(`${f.name || "the pasted file"} not saved: ${answer.error}`);
  }
  edited(); // a draft read from the hub, or a message sent, changes the text with no event
  area.removeEventListener("input", edited);
  if (!paths.length) return say(refused.join("; "), true);
  // a path set apart from the words around it, which the session reads as one
  const before = from > 0 && !/\s/.test(was[from - 1]) ? " " : "";
  const after = to < was.length && !/\s/.test(was[to]) ? " " : "";
  const put = before + paths.join(" ") + after;
  const cursor = [area.selectionStart, area.selectionEnd].map((at) => (at < from ? at : Math.max(at, to) + put.length - (to - from)));
  putting = n;
  if (document.activeElement === area) { // the browser's own editing, which ctrl+z undoes
    area.setSelectionRange(from, to);
    document.execCommand("insertText", false, put);
  } else { // you went elsewhere: the keyboard stays there
    area.setRangeText(put, from, to);
    area.dispatchEvent(new Event("input", { bubbles: true }));
  }
  putting = 0;
  area.setSelectionRange(...cursor);
  if (refused.length) say(refused.join("; "), true);
  else say(`saved: ${paths.join(" ")}`);
}

// Going to a session's tmux pane and closing it there; the hub does each, and refuses, saying why, where it cannot.
// Where no pane holds the session these say so without asking the hub; a close refuses a session at work before
// it asks to be confirmed, the hub refusing again should it have started work since.
function paneRefusal(u) {
  if (!u?.session) return "the loose pages are of no session";
  if (u.unreachable) return silent(u.host, u.unreachable.slow);
  if (u.state === "ended") return "the session has ended";
  if (!u.panes?.length) return "the session runs in no tmux pane";
  return "";
}

async function jumpTo(box) {
  const why = paneRefusal(unit(box.unit));
  if (why) return tell(box, `not gone to: ${why}`, true);
  const answer = await post(hostOf(box.unit), "/api/jump", { unit: box.unit });
  if (!answer.ok) return tell(box, `not gone to: ${answer.error}`, true);
  tell(box, `tmux client ${answer.client} is on pane ${answer.pane}${answer.of > 1 ? ` (one of ${answer.of})` : ""}; switch to the terminal`);
}

// A close kills nothing until it is asked again within a few seconds: the first asks to be confirmed, in place, and
// says what of the session still runs, which only that second press kills.
const CONFIRM_MS = 5000;
function disarm(box) {
  box.armed = 0;
  box.forced = false;
  box.close.classList.remove("armed");
  showBox(box, unit(box.unit));
}
function arm(box, runs) {
  const u = unit(box.unit);
  box.armed = performance.now() + CONFIRM_MS;
  box.forced = runs.length > 0;
  box.close.classList.add("armed");
  box.close.lastChild.textContent = runs.length ? `not closed: ${stillRun(runs)}; again to close it anyway, all of it`
    : `close ${u.panes.length > 1 ? `all ${u.panes.length} panes` : "its pane"}, shell and all? again to confirm`;
  setTimeout(() => { if (box.armed && performance.now() >= box.armed) disarm(box); }, CONFIRM_MS);
}
const stillRun = (runs) => `${runs.join(", ")} still ${runs.length > 1 ? "run" : "runs"}`;
// What a close that killed the session's panes could not end: the `job`s it started, each in a tmux session of its own.
const leftWords = (a) => (!a.left?.length ? "" : a.left.length > 1 ? `; jobs ${a.left.join(", ")} still run, each in its own tmux session`
  : `; job ${a.left[0]} still runs in its own tmux session`)
  + (a.jobs_unread ? `; its jobs could not be read, so ${a.left?.length ? "others" : "some"} may still run: ${a.jobs_unread}` : "");
async function closePanes(box) {
  const u = unit(box.unit);
  const why = paneRefusal(u);
  if (why) { if (box.armed) disarm(box); return tell(box, `not closed: ${why}`, true); }
  if (!box.armed || performance.now() > box.armed) return arm(box, u.runs ?? []);
  const force = box.forced;
  disarm(box);
  const answer = await post(hostOf(box.unit), "/api/close-panes", { unit: box.unit, ...(force && { force: true }) });
  if (answer.runs?.length) return arm(box, answer.runs);
  if (!answer.ok) return tell(box, `not closed: ${answer.error}${answer.closed?.length ? `; closed ${answer.closed.join(", ")} before it` : ""}`, true);
  tell(box, `closed tmux pane${answer.closed.length > 1 ? "s" : ""} ${answer.closed.join(", ")}${leftWords(answer)}; resume the session from its row once it has ended`);
}

// A resume is said in the box, refused or not, with what it restored of how the session last ran: its base harness starts
// in a new tmux window, and the hub answers once the session has registered there.
const RAN_WITH = { model: "model", effort: "effort", mode: "permission mode" };
function resumeTitle(u) {
  return `resume it in a new tmux window, under its own id, on the model, effort and permission mode it last ran with: ${u.resume}`;
}
// A session that a window has already is not opened again: its host went to that window, and the tab shows its unit there.
async function goneTo(box, { open, went }) {
  const at = keyIn(went.host, went.unit);
  await Promise.all([refresh([box.unit], hostOf(box.unit)), went.host !== hostOf(box.unit) && refresh([], went.host)]);
  if (at === box.unit || !unit(at)) return tell(box, open, false, 8000);
  frameUnit(at);
  note(open);
}
// False where its host refused it and started nothing.
async function resumeIn(box) {
  if (box.sending) return;
  box.sending = true;
  box.held = Infinity;
  box.how.classList.remove("refused");
  box.how.textContent = "resuming: started in a new tmux window, waiting for the session to register there";
  box.launch = { ask: newAsk(), doing: "resuming" };
  const answer = await post(hostOf(box.unit), "/api/resume", { unit: box.unit, ask: box.launch.ask });
  box.sending = false;
  box.launch = null;
  box.held = 0;
  if (answer.went) return goneTo(box, answer);
  // started in a window, it may still register there: a second click would be refused while it runs
  if (!answer.ok) {
    tell(box, answer.pane ? `started, unconfirmed: ${answer.error}` : `not resumed: ${answer.error}`, true);
    return !!answer.pane;
  }
  await refresh([box.unit], hostOf(box.unit));
  const ran = answer.restored ?? {}, left = (answer.defaulted ?? []).map((k) => RAN_WITH[k]);
  const on = [ran.model && `on ${ran.model}`, ran.effort && `at ${ran.effort} effort`, ran.mode && `in ${ran.mode} mode`].filter(Boolean);
  tell(box, `resumed in tmux pane ${answer.pane}${on.length ? ` ${on.join(", ")}` : ""}`
    + (left.length ? `; its ${left.join(" and ")} recorded nowhere in its transcript, so the base harness's default` : ""), false, 8000);
}

// A resume, move or fork under way says in its box, and a start on its row in the rail (START_PHASES), what its host is at: the new window's
// shell loading the project's environment, however long that takes, then the base harness starting there. Each request
// names itself (`ask`), which its host's events carry, as several may load at once.
const LAUNCH_WORDS = {
  environment: "the new tmux window's shell is loading the project's environment; the session starts once it has",
  session: "started in a new tmux window, waiting for the session to register there",
};
let launches = 0;
const newAsk = () => `${TAB}-${++launches}`;
function launchAt({ phase, ask, unit }) {
  const words = LAUNCH_WORDS[phase];
  if (!words) return;
  for (const box of boxes.values()) if (ask && box.launch?.ask === ask) box.how.textContent = `${box.launch.doing}: ${words}`;
  const s = ask && starts.get(ask);
  if (!s || s.error) return;
  Object.assign(s, { phase, unit: keyIn(s.host, unit) });
  render();
}

// A session of a host that does not answer is forked onto this tab's host from the copy this host pulled of it, under a
// new id: at once where the copy is of an ended session, else once the box has named the pull and asked again.
const COPY_WORDS = {
  ended: "its process had exited, so the copy is complete",
  idle: "its turn had ended with nothing left running, so the copy is complete unless someone typed into it since",
  working: "it was working, so the copy is behind",
};
const copyWords = (u) => `Its copy was pulled at ${dayClock(u.copy.at * 1000)}, when ${COPY_WORDS[u.copy.state] ?? u.copy.state}.`;
function forkedWords(u) {
  const f = u.forked, after = f.after;
  const went = !after ? "what it wrote here since is not known"
    : !after.bytes ? "it wrote nothing after the point the fork started from"
    : `it wrote ${Math.max(1, Math.round(after.bytes / 1024))} kB after the point the fork started from`
      + (after.turns ? `, ${after.turns} turn${after.turns > 1 ? "s" : ""} of it ended` : ", in no turn that ended");
  return `forked on ${f.on} at ${dayClock(f.at * 1000)} as ${f.session.slice(0, 8)}, from its copy pulled at ${dayClock(f.pulled * 1000)}; `
    + `${went}. It goes on there, and nothing is typed into it here.`;
}
const forkTitle = (u) => `a new session on ${home}, under a new id, from the history in ${u.host}'s copy; ${copyWords(u)}`;
async function forkIn(box, pulled = null) {
  const u = unit(box.unit);
  if (box.sending || !u?.copy) return;
  box.sending = true;
  box.held = Infinity;
  box.how.classList.remove("refused");
  box.how.textContent = `forking onto ${home}: started on the copy in a new tmux window, waiting for the fork to register there`;
  box.launch = { ask: newAsk(), doing: `forking onto ${home}` };
  const answer = await post(home, "/api/fork", { host: u.host, session: u.session, ask: box.launch.ask, ...(pulled !== null && { pulled }) });
  box.sending = false;
  box.launch = null;
  box.held = 0;
  if (answer.confirm) {
    tell(box, `${answer.error}: pulled at ${dayClock(answer.confirm.at * 1000)}. Fork from it all the same?`, false, 15000);
    const go = Object.assign(document.createElement("button"), { type: "button", className: "resume-now", textContent: "fork anyway" });
    go.onclick = () => forkIn(box, answer.confirm.at);
    return box.how.append(go);
  }
  if (!answer.ok) return tell(box, answer.pane ? `started, unconfirmed: ${answer.error}` : `not forked: ${answer.error}`, true);
  await refresh();
  frameUnit(answer.unit);
  note(`forked ${u.title} onto ${home} in tmux pane ${answer.pane}${answer.said ? `; ${answer.said}` : ""}`);
}

// A session moves to another host under its own id by a release from the host it runs on (container-hub's
// docstring): the receiving host's hub asks for it, pulls it, and takes it over. Only an idle or ended session moves,
// between this tab's host and a peer that answers; a click asks to be confirmed, as a close does.
const answering = () => (read.hosts ?? [{ host: home }]).filter((h) => !h.unreachable).map((h) => h.host);
// Whether a session may move, to another host or another profile: an idle or ended one this host still owns, of a base
// harness whose sessions move.
const movable = (u) => u?.session && !u.unreachable && !u.forked && !u.released && u.moves !== false && ["idle", "ended"].includes(u.state);
function moveTargets(u) {
  if (!movable(u)) return [];
  return u.host === home ? answering().filter((h) => h !== home) : answering().includes(home) ? [home] : [];
}
// Where a session runs, its profile and its host, as a chip on its session page's account label (#session-account);
// a click opens the places it may move to under it, each profile with its week's usage and each host with its free
// slots and its sessions at work, read from each host's hub at each opening (/api/move-targets). A click on one arms
// it, a second moves the session there; esc closes. A session that may not move keeps its label as the page wrote it.
const targets = new Map(); // each answering host's {profiles, slots}, as its hub last said
function readTargets(host) {
  return hubFetch(`${base(host)}/api/move-targets`).then((r) => (r.ok ? r.json() : null)).catch(() => null)
    .then((o) => { if (o) { targets.set(host, o); drawTools(); } });
}
const moveMenu = { U: null, doc: null, moving: null }; // the menu open, in which unit's page; `moving` the row armed
document.addEventListener("pointerdown", (e) => { if (moveMenu.U && !e.target.closest?.("#hub-place, #session-account")) closePlace(); }, true);
const PLACE_ICON = {
  server: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  eye: '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>',
};
const placeIcon = (doc, name, size) => {
  const i = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
  Object.entries({ viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true" }).forEach(([k, v]) => i.setAttribute(k, v));
  i.innerHTML = PLACE_ICON[name];
  return i;
};
// The profile colours as the hub tab draws them, for a session page, which has its own palette.
const PROFILE_INKS = ["blue", "violet", "cyan", "rose", "olive"];
const placeStyle = (doc) => `:root { ${["--series-2", "--series-4", "--accent-2", ...PROFILE_INKS.map((c) => `--profile-${c}`)]
  .filter((v) => !getComputedStyle(doc.documentElement).getPropertyValue(v).trim())
  .map((v) => `${v}: ${getComputedStyle(document.documentElement).getPropertyValue(v).trim()};`).join(" ")} }
  .hub-chip { display: inline-flex; align-items: center; gap: 10px; padding: 0 6px 0 8px; margin: 0; line-height: 18px; border: 1px solid var(--edge, #8884);
    border-radius: 5px; vertical-align: middle; background: var(--ground-2, transparent); font: inherit; color: var(--body, inherit); cursor: pointer;
    transition: color 150ms, border-color 150ms; white-space: nowrap; }
  .hub-chip > span { display: inline-flex; align-items: center; gap: 5px; }
  .hub-chip:hover, .hub-chip[aria-expanded="true"], .hub-chip:focus-visible { color: var(--accent, green); border-color: var(--accent, green); outline: none; }
  .hub-chip svg, .hub-place svg { flex: none; fill: none; stroke: currentColor; stroke-width: 1.75; stroke-linecap: round; stroke-linejoin: round; }
  .hub-chip svg { color: var(--muted, gray); }
  .hub-chip > svg { margin-left: -4px; }
  .hub-sep { margin: 0 8px; opacity: .6; }
  .hub-dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--ink, var(--muted, gray)); flex: none; }
  .hub-place { position: fixed; z-index: 50; box-sizing: border-box; min-width: 300px; max-width: calc(100vw - 12px); padding: 6px;
    border: 1px solid var(--edge, #8884); border-radius: 8px; background: var(--over, Canvas);
    box-shadow: 0 8px 28px color-mix(in srgb, var(--strong, black) 16%, transparent); font: 13px/1.4 "IBM Plex Mono", ui-monospace, monospace; color: var(--body, inherit); }
  .hub-place .head { padding: 6px 8px 3px; font-size: 12.5px; color: var(--muted, gray); }
  .hub-place .row { display: grid; grid-template-columns: 14px minmax(0, 1fr) auto; align-items: center; gap: 8px; width: 100%; padding: 5px 8px;
    border: 0; border-radius: 5px; background: none; font: inherit; color: inherit; text-align: left; cursor: pointer; }
  .hub-place .row > span:nth-child(2) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .hub-place .row:hover, .hub-place .row:focus-visible { background: color-mix(in srgb, var(--accent, green) 10%, transparent); outline: none; }
  .hub-place .row[aria-current] { cursor: default; color: var(--muted, gray); }
  .hub-place .row[aria-current]:hover { background: none; }
  .hub-place .row .right { display: inline-flex; align-items: center; gap: 8px; color: var(--muted, gray); font-size: 12.5px; white-space: nowrap; }
  .hub-place .row.armed, .hub-place .row.armed .right { color: var(--red, var(--accent-2)); font-weight: 600; }
  .hub-place .win { display: inline-flex; align-items: center; gap: 6px; }
  .hub-place .meter { position: relative; display: inline-block; width: 40px; height: 4px; border-radius: 2px; background: var(--edge, #8884); overflow: hidden; }
  .hub-place .meter .fill { position: absolute; inset: 0 auto 0 0; border-radius: 2px; background: var(--accent, green); }
  .hub-place .meter .tick { position: absolute; top: 0; bottom: 0; width: 1px; background: var(--muted, gray); }
  .hub-place [data-tone="ahead"] .meter .fill { background: var(--accent-2, olive); }
  .hub-place [data-tone="over"] .meter .fill { background: var(--red, var(--accent-2)); }
  .hub-place [data-tone="over"] .pct { color: var(--red, var(--accent-2)); }
  .hub-place .hr { height: 1px; margin: 5px 4px; background: var(--edge, #8884); }`;
// The label as the hub draws it on the page of `U`, in `where`: a chip where its session may move, else the page's own
// words.
function drawPlace(U, doc, where) {
  const u = unit(U);
  let label = doc.getElementById("session-account");
  if (moveMenu.U === U && !movable(u)) closePlace();
  if (!movable(u)) {
    if (label?.dataset.hub === "made") label.previousElementSibling?.remove(), label.remove();
    else if (label && "plain" in label.dataset) label.replaceChildren(label.dataset.plain), delete label.dataset.plain, delete label.dataset.drawn;
    return;
  }
  const el = builder(doc), host = hostOf(U);
  if (!label) { // a page that names no account: the hub's own label, where the page's would be
    label = el("span", { id: "session-account", className: "account", dataset: { hub: "made" } });
    if (doc === document) where.querySelector(".zoomer").before(el("span", { className: "sep" }), label); // the row over the sidebar
    else where.append(...(where.textContent.trim() ? [el("span", { className: "sep hub-sep", textContent: "|" })] : []), label);
  } else if (!("plain" in label.dataset) && label.dataset.hub !== "made") label.dataset.plain = label.textContent;
  if (!targets.has(host)) targets.set(host, null), readTargets(host);
  addStyle(doc, "hub-place-style", placeStyle(doc));
  const p = profileOf(host, u.account), open = moveMenu.U === U;
  const drawn = `${p.name} ${p.colour} ${host}`;
  if (label.dataset.drawn !== drawn) {
    label.dataset.drawn = drawn;
    const chip = el("button", { type: "button", className: "hub-chip", title: `${u.account} on ${host}: move the session to another profile or host` },
      el("span", {}, dotOf(el, p.colour), p.name), el("span", {}, placeIcon(doc, "server", 12), host), placeIcon(doc, "chevron", 12));
    chip.setAttribute("aria-haspopup", "menu");
    chip.onclick = () => (moveMenu.U === U ? closePlace(true) : openPlace(U, doc));
    label.replaceChildren(chip);
  }
  const chip = label.querySelector(".hub-chip");
  chip.setAttribute("aria-expanded", String(open));
  if (open) {
    const menu = moveMenu.doc === doc ? null : moveMenu.doc.getElementById("hub-place"); // opened before this page was there: it goes along
    const at = menu && moveMenu.doc.activeElement?.closest("#hub-place, #session-account") && moveMenu.doc.activeElement;
    menu?.remove();
    moveMenu.doc = doc;
    drawMenu(U, doc, chip);
    if (at) (doc.querySelector(`#hub-place [data-what="${CSS.escape(at.dataset.what ?? "")}"]`) ?? chip).focus();
  }
}
const dotOf = (el, colour) => { const d = el("span", { className: "hub-dot" }); return colour ? inked(d, colour) : d; };
// A profile of `host` by its directory, as its hub names and colours it; named by its directory where it declares none.
const profileOf = (host, dir) => targets.get(host)?.profiles?.find((p) => p.dir === dir) ?? { name: label(dir ?? ""), dir, colour: null };
function openPlace(U, doc) {
  closePlace();
  Object.assign(moveMenu, { U, doc, moving: null });
  for (const host of new Set([hostOf(U), ...moveTargets(unit(U))])) readTargets(host); // the slots and the usage as they are now
  drawTools();
  doc.getElementById("hub-place")?.querySelector(".row:not([aria-current])")?.focus();
}
function closePlace(refocus = false) {
  const { doc } = moveMenu;
  Object.assign(moveMenu, { U: null, doc: null, moving: null });
  doc?.getElementById("hub-place")?.remove();
  const chip = doc?.querySelector("#session-account .hub-chip");
  chip?.setAttribute("aria-expanded", "false");
  if (refocus) chip?.focus();
}
function drawMenu(U, doc, chip) {
  const u = unit(U), host = hostOf(U), el = builder(doc);
  let pop = doc.getElementById("hub-place");
  if (!pop) {
    pop = el("div", { id: "hub-place", className: "hub-place", role: "menu" });
    doc.body.append(pop);
    if (!doc.hubPlaceKeys) { // once per page: esc, the arrows, and a click elsewhere
      doc.hubPlaceKeys = true;
      doc.addEventListener("keydown", (e) => {
        const menu = doc.getElementById("hub-place");
        if (!menu) return;
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); return closePlace(true); }
        if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
        const rows = [...menu.querySelectorAll(".row:not([aria-current])")], at = rows.indexOf(doc.activeElement);
        e.preventDefault();
        e.stopPropagation();
        rows[(at + (e.key === "ArrowDown" ? 1 : rows.length - 1 + (at < 0 ? 1 : 0))) % rows.length]?.focus();
      }, true);
      doc.addEventListener("pointerdown", (e) => { if (!e.target.closest?.("#hub-place, #session-account")) closePlace(); }, true);
    }
  }
  const focused = pop.contains(doc.activeElement) ? doc.activeElement.dataset.what : null;
  const row = (what, lead, name, right, here, go) => {
    const armedHere = moveMenu.moving?.what === what;
    const r = el("button", { type: "button", className: `row${armedHere ? " armed" : ""}`, role: "menuitem", dataset: { what } },
      lead, el("span", { textContent: name }), el("span", { className: "right" }, ...(armedHere ? ["click again to move"] : right)));
    if (here) r.setAttribute("aria-current", "true");
    else r.onclick = () => { if (armed(moveMenu, what)) { closePlace(); go(); } };
    return r;
  };
  const check = (here) => (here ? [placeIcon(doc, "check", 13)] : []);
  const said = targets.get(host);
  const profiles = said?.profiles ?? [profileOf(host, u.account)];
  const usage = (dir) => {
    const cell = usedOf(weekOf((read.usage ?? []).find((a) => a.account === dir)));
    return cell.childNodes.length ? [cell] : [];
  };
  const hosts = [...new Set([host, ...moveTargets(u)])];
  const load = (h) => {
    const s = targets.get(h)?.slots, busy = (read.units ?? []).filter((x) => (x.host ?? home) === h && x.state === "busy").length;
    return [s ? `${Math.max(0, s.slots - s.held)} of ${s.slots} slots free` : "", busy ? `${busy} at work` : ""].filter(Boolean).join(" · ");
  };
  pop.replaceChildren(el("div", { className: "head", textContent: "profile" }),
    ...profiles.map((p) => {
      const here = p.dir === u.account;
      return row(`profile:${p.dir}`, dotOf(el, p.colour), p.name, [...check(here), ...usage(p.dir)], here,
        () => moveProfile(boxOf(U), p));
    }),
    el("div", { className: "hr" }), el("div", { className: "head", textContent: "host" }),
    ...hosts.map((h) => row(`host:${h}`, placeIcon(doc, "server", 13), h, [...check(h === host), load(h)], h === host, () => moveIn(boxOf(U), h))));
  const r = chip.getBoundingClientRect(), width = pop.offsetWidth;
  pop.style.left = `${Math.max(6, Math.min(r.left - 6, doc.documentElement.clientWidth - width - 6))}px`;
  pop.style.top = `${r.bottom + 6}px`;
  if (focused) pop.querySelector(`[data-what="${CSS.escape(focused)}"]`)?.focus(); // drawn anew, it keeps the keyboard
}
async function moveProfile(box, p) {
  const u = unit(box.unit);
  if (box.sending || !u) return;
  box.sending = true;
  box.held = Infinity;
  box.how.classList.remove("refused");
  box.how.textContent = `moving to profile ${p.name}: ${u.state === "idle" ? "its pane closed, " : ""}its transcript and page copied there, `
    + "and resumed under it in a new tmux window";
  box.launch = { ask: newAsk(), doing: `moving to profile ${p.name}` };
  const answer = await post(hostOf(box.unit), "/api/move-profile", { unit: box.unit, to: p.dir, ask: box.launch.ask });
  box.sending = false;
  box.launch = null;
  box.held = 0;
  if (answer.went) return goneTo(box, answer);
  if (!answer.moved) return tell(box, `not moved: ${answer.error}`, true);
  await refresh([box.unit], hostOf(box.unit));
  if (!answer.ok) return tell(box, `moved to profile ${p.name}, but ${answer.pane ? "started unconfirmed" : "not resumed"}: ${answer.error}`, true, 10000);
  tell(box, `moved to profile ${p.name}, resumed in tmux pane ${answer.pane}`, false, 8000);
}
const releasedWords = (u) => `released to ${u.released.to} at ${dayClock(u.released.at * 1000)}; it is ${u.released.to}'s now, `
  + "and resumes there under its own id. Nothing is typed into it here.";
function armed(holder, what) {
  if (holder.moving?.what === what && performance.now() < holder.moving.until) return !(holder.moving = null);
  holder.moving = { what, until: performance.now() + CONFIRM_MS };
  setTimeout(() => { if (holder.moving?.what === what && performance.now() >= holder.moving.until) { holder.moving = null; render(); } }, CONFIRM_MS);
  render();
  return false;
}
async function moveIn(box, to) {
  const u = unit(box.unit);
  if (box.sending || !u) return;
  box.sending = true;
  box.held = Infinity;
  box.how.classList.remove("refused");
  box.how.textContent = `moving to host ${to}: ${u.host} releases the session, then ${to} pulls it and takes it over`;
  const answer = await post(to, "/api/receive", { host: u.host, unit: box.unit });
  box.sending = false;
  box.held = 0;
  if (answer.went) return goneTo(box, answer);
  if (!answer.ok) return tell(box, `not moved: ${answer.error}`, true);
  await Promise.all([refresh([], u.host), refresh([], to)]);
  if (!answer.taken?.length) return tell(box, `released to ${to}, which takes it over at its resume: ${answer.pulled}`, true, 10000);
  frameUnit(keyIn(to, u.session));
  note(`moved ${u.title} to ${to}; resume it there from its row`);
}
async function resumeOn(box, to) {
  const u = unit(box.unit);
  if (box.sending || !u) return;
  box.sending = true;
  box.held = Infinity;
  box.how.classList.remove("refused");
  box.how.textContent = `resuming on ${to}: it takes the session over, and starts it in a new tmux window there`;
  box.launch = { ask: newAsk(), doing: `resuming on ${to}` };
  const answer = await post(to, "/api/resume", { unit: u.session, ask: box.launch.ask });
  box.sending = false;
  box.launch = null;
  box.held = 0;
  if (answer.went) return goneTo(box, answer);
  if (!answer.ok) return tell(box, answer.pane ? `started on ${to}, unconfirmed: ${answer.error}` : `not resumed on ${to}: ${answer.error}`, true);
  await Promise.all([refresh([], u.host), refresh([], to)]);
  frameUnit(keyIn(to, u.session));
  note(`resumed ${u.title} on ${to} in tmux pane ${answer.pane}${answer.said ? `; ${answer.said}` : ""}`);
}
// At the rail's foot, for a host about to shut down: every idle or ended session of one host moved to another in one
// step, each of the others refused, saying which.
const hostMoving = {};
function hostMoves(heading) {
  const others = answering().filter((h) => h !== home);
  if (!others.length || !answering().includes(home)) return [];
  const button = (from, to) => {
    const what = `${from}>${to}`, b = Object.assign(document.createElement("button"), { className: `move-host${hostMoving.moving?.what === what ? " armed" : ""}`,
      textContent: hostMoving.moving?.what === what ? `move every idle or ended session of ${from} to ${to}? again to confirm`
        : `move ${from}'s idle and ended sessions to ${to}`,
      title: `for a planned shutdown of ${from}: ${from} releases each of them, closing its pane where it is idle, and ${to} takes them over; `
        + "one at work is refused, and said so" });
    b.onclick = () => moveHost(from, to);
    return b;
  };
  return [heading("hosts"), ...others.flatMap((p) => [button(p, home), button(home, p)])];
}
async function moveHost(from, to) {
  if (hostMoving.sending || !armed(hostMoving, `${from}>${to}`)) return;
  hostMoving.sending = true;
  note(`moving ${from}'s sessions to ${to}…`);
  const answer = await post(to, "/api/receive", { host: from });
  hostMoving.sending = false;
  if (!answer.ok) return note(`nothing moved from ${from} to ${to}: ${answer.error}`);
  await Promise.all([refresh([], from), refresh([], to)]);
  const refused = answer.refused.map((r) => `${r.title} (${r.error})`);
  note(`moved ${answer.taken.length} of ${from}'s sessions to ${to}`
    + (answer.released.length > answer.taken.length ? `; ${answer.released.length - answer.taken.length} more released, taken over at their resume: ${answer.pulled}` : "")
    + (refused.length ? `; refused: ${refused.join("; ")}` : ""));
}

// ---- the form that starts a session: one typed line finds the project and takes tokens for the rest; the projects
// under it, each with what it would start with; every setting a row of direct picks; and the first prompt. What it
// offers is each answering host's hub's to say (/api/start), read at each opening.

const starter = $("starter").querySelector(".card");
const start = { asked: new Map(), at: null, offers: new Map(), projects: [], shown: [], hl: 0, taken: false, completing: null, typedDir: null,
  project: null, host: "", harness: "", profile: "", model: "", effort: "", mode: "", touched: new Set() };
const offer = (host = start.host) => start.offers.get(host);
const shownProfiles = (host = start.host) => offer(host)?.profiles ?? [];
const profileNamed = (name, host = start.host) => shownProfiles(host).find((p) => p.name === name);
const homeDirOf = (host) => offer(host)?.home ?? "";
const tilde = (path, host) => (homeDirOf(host) && path.startsWith(`${homeDirOf(host)}/`) ? `~${path.slice(homeDirOf(host).length)}` : path);
const untilde = (path, host) => (path === "~" ? homeDirOf(host) : path.startsWith("~/") ? homeDirOf(host) + path.slice(1) : path);

// The profile a path starts under on a host: the shown one owning the longest prefix of it, else the default.
function ownerOf(path, host = start.host) {
  const full = untilde(path ?? "", host).replace(/(.)\/$/, "$1");
  let best = null, prefix = "";
  for (const p of shownProfiles(host)) for (const x of p.paths)
    if ((full === x || full.startsWith(x === "/" ? x : `${x}/`)) && x.length > prefix.length) [best, prefix] = [p, x];
  return { profile: best ?? shownProfiles(host).find((p) => p.default) ?? shownProfiles(host)[0], prefix };
}
// A base harness as a host's hub offers it; the default one, the first, where that hub offers no such.
const harnessOf = (host = start.host, id = start.harness) => offer(host)?.harnesses.find((h) => h.id === id) ?? offer(host)?.harnesses[0];
// Whether a profile is picked for a start: its base harness has accounts.
const takesProfile = (host = start.host, id = start.harness) => harnessOf(host, id)?.accounts !== false;
const offers = (harness, model) => !!harness?.models.some((m) => m.name === model);
const effortsOf = (harness, model) => harness.models.find((m) => m.name === model)?.efforts ?? harness.efforts;
const usual = () => (start.project ? ownerOf(start.project.path).profile?.name : null);
const overridden = () => !!start.project && !!start.profile && start.profile !== usual();
function why() {
  if (!start.project) return "";
  const { profile, prefix } = ownerOf(start.project.path);
  if (!profile) return "";
  const own = prefix ? `${tilde(prefix, start.host)} is ${profile.name}'s` : `no profile owns this path; ${profile.name} is the default`;
  return overridden() ? `picked by you; usual here: ${profile.name} (${own})` : `usual here (${own})`;
}

// Every answering host's projects as one list, latest first: a path several hosts offer is one project, on the host
// of its last start through a hub, else this one where it has it.
function mergeProjects() {
  const byPath = new Map();
  for (const [host, o] of start.offers) for (const p of o.projects) {
    const last = p.last && { ...p.last, host };
    const had = byPath.get(p.path);
    if (!had) { byPath.set(p.path, { path: p.path, shown: tilde(p.path, host), agent: p.agent, at: p.at, last, hosts: [host] }); continue; }
    had.hosts.push(host);
    had.agent ||= p.agent;
    had.at = Math.max(had.at, p.at);
    if (last && (!had.last || last.at > had.last.at)) had.last = last;
  }
  start.projects = [...byPath.values()].sort((a, b) => b.at - a.at);
}
// What a project starts with: its profile by its path, and its last start's host and settings, else that host's last.
function defaultsFor(p) {
  const hosts = [...start.offers.keys()];
  const host = p?.last?.host ?? (p?.hosts?.includes(home) || !p?.hosts ? (hosts.includes(home) ? home : hosts[0]) : p.hosts[0]);
  const last = p?.last ?? offer(host)?.last ?? {};
  return { host, harness: harnessOf(host, last.harness ?? "")?.id ?? "", model: last.model ?? "", effort: last.effort ?? "", mode: last.mode ?? "", profile: ownerOf(p?.path ?? "", host).profile?.name ?? "" };
}
// A project brings its defaults: its profile always, so an override is this project's alone, the rest where untouched.
function pickProject(p) {
  start.project = p;
  const d = defaultsFor(p);
  for (const k of ["host", "harness", "model", "effort", "mode"]) if (!start.touched.has(k)) start[k] = d[k];
  if (start.harness !== d.harness && !start.touched.has("model")) start.model = ""; // its last model ran on another base harness
  start.profile = p ? ownerOf(p.path).profile?.name ?? "" : d.profile;
  dropUntaken();
}
// Another host may lack the base harness picked, and another base harness or model may take neither the effort nor the
// mode picked for the one before.
function dropUntaken() {
  const on = harnessOf();
  if (!on) return;
  if (on.id !== start.harness) Object.assign(start, { harness: on.id, model: "" });
  if (!effortsOf(on, start.model).includes(start.effort)) start.effort = "";
  if (!on.modes.includes(start.mode)) start.mode = "";
}
function setPick(k, v) {
  if (k === "harness" && v !== start.harness && !offers(harnessOf(start.host, v), start.model)) start.model = "";
  start[k] = v;
  start.touched.add(k);
  if (k === "model") start.touched.add("harness"); // a model is picked on the base harness it is picked under
  if (k === "host") {
    // another host has profiles of its own: the one picked where it has it, else the project's usual there
    if (!profileNamed(start.profile) || !start.touched.has("profile")) start.profile = usual() ?? defaultsFor(null).profile;
    start.typedDir = null;
    findProjects();
  }
  dropUntaken();
}

// ---- the line: a word that names a value sets it, the rest finds the project
// An effort or a mode only another base harness or model takes is a setting too, which dropUntaken drops, rather than a
// part of the project's name. A model comes with the base harness it runs on: the one picked where that offers it, else one
// that does; a name after m: is the picked one's to take, as one under other is.
function token(word) {
  const w = word.toLowerCase();
  if (!offer()) return null;
  const all = [harnessOf(), ...offer().harnesses];
  const mode = all.flatMap((h) => h.modes).find((m) => [m, m.split(/-|(?=[A-Z])/)[0]].some((x) => x.toLowerCase() === w));
  if (w.startsWith("@") && w.length > 1) { const h = [...start.offers.keys()].find((x) => x.toLowerCase().startsWith(w.slice(1))); return h && ["host", h]; }
  if (w.startsWith("#") && w.length > 1) { const p = shownProfiles().find((x) => x.name.toLowerCase().startsWith(w.slice(1))); return p && ["profile", p.name]; }
  if (/^m:./.test(word)) return ["model", word.slice(2), all[0].id];
  const offering = all.find((h) => offers(h, w));
  if (offering) return ["model", w, offering.id];
  if (all.some((h) => h.efforts.includes(w))) return ["effort", w];
  if (mode) return ["mode", mode];
  return null;
}
function parseLine() {
  const value = $("start-line").value, words = value.split(/\s+/).filter(Boolean), query = [];
  for (const w of words) if (!token(w)) query.push(w);
  return { tokens: words.map(token).filter(Boolean), query: query.join(" "), last: /\s$/.test(value) ? "" : words.at(-1) ?? "" };
}
// a word starting @ or # is offered what it completes to, though it already names a host or profile
function completions(last) {
  if (last.startsWith("@")) return [...start.offers.keys()].filter((h) => h.startsWith(last.slice(1)))
    .map((h) => ({ word: `@${h}`, label: h, sub: h === home ? "host, this hub" : "host" }));
  if (last.startsWith("#")) return shownProfiles().filter((p) => p.name.toLowerCase().startsWith(last.slice(1).toLowerCase()))
    .map((p) => ({ word: `#${p.name}`, label: p.name, colour: p.colour, sub: "profile" }));
  return null;
}
// The line's tokens set their values, a model first and the rest read anew under it, since they are held to what it takes;
// one whose value is already set leaves it touched or not as it was.
function applyLine() {
  const [, model, harness] = parseLine().tokens.findLast(([k]) => k === "model") ?? [];
  if (model && !(start.model === model && start.harness === harness && start.touched.has("model"))) { setPick("harness", harness); setPick("model", model); }
  for (const [k, v] of parseLine().tokens) if (k !== "model" && (start[k] !== v || !start.touched.has(k))) setPick(k, v);
}

// The projects: latest first, and as fzf ranks them once something is typed, one whose path is what was typed first.
// A typed path no project is comes first where the host's hub says it is a directory, since typed whole it means
// itself, and last otherwise, so a fragment of one (~/rep/dot-f) finds the projects. The highlighted one is the pick.
function findProjects(keep = null) { // `keep`, a path: the highlight stays on it
  const { query, last } = parseLine();
  start.completing = completions(last);
  if (!start.completing?.length) start.completing = null;
  const typed = query.trim(), terms = typed.toLowerCase().split(/\s+/).filter(Boolean);
  const typedIs = (p) => [p.path, p.shown].includes(typed);
  const ranked = terms.length ? fzfRank(start.projects, terms, (p) => p.shown, typedIs) : start.projects;
  const asTyped = /^[/~]/.test(typed) && !ranked.some(typedIs);
  const itself = { path: untilde(typed, start.host), shown: typed, typed: true, hosts: [start.host] };
  start.shown = !asTyped ? ranked : typed === start.typedDir ? [itself, ...ranked] : [...ranked, itself];
  const kept = start.shown.findIndex((p) => p.path === keep);
  start.hl = kept >= 0 ? kept : Math.min(start.hl, Math.max(0, start.shown.length - 1));
  const hl = start.shown[start.hl];
  if (!start.taken && hl && start.project?.path !== hl.path) pickProject(hl);
  applyLine();
  drawStarter();
  if (asTyped && typed !== start.typedDir) askDir(typed);
}
async function askDir(typed) {
  const host = start.host;
  const answer = await hubFetch(`${base(host)}/api/dir?path=${encodeURIComponent(typed)}`).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  if (!answer?.dir || parseLine().query.trim() !== typed || start.host !== host) return; // typed on since
  start.typedDir = typed;
  findProjects();
}
// A project taken: the line keeps its path and the tokens typed, the list folds away, and the keyboard goes to the
// first prompt (a phone's keyboard folding with the list).
function takeProject(i = start.hl) {
  const p = start.shown[i];
  if (!p) return;
  start.hl = i;
  if (start.project?.path !== p.path) pickProject(p);
  applyLine();
  $("start-line").value = [p.shown, ...$("start-line").value.split(/\s+/).filter((w) => w && token(w))].join(" ") + " ";
  start.taken = true;
  drawStarter();
  if (TOUCH.matches) $("start-line").blur();
  else $("start-prompt").focus();
}
function complete(c) {
  $("start-line").value = $("start-line").value.replace(/\S*$/, `${c.word} `);
  $("start-line").focus();
  findProjects();
}

// ---- drawing it all from `start`
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));
  return e;
};
const word = (v) => v || "default";
const colourOf = (name, host = start.host) => profileNamed(name, host)?.colour ?? "blue";
const inked = (e, colour) => (e.style.setProperty("--ink", `var(--profile-${colour})`), e);
function pathOf({ path, shown }) {
  const cut = shown.lastIndexOf("/", shown.length - 2) + 1;
  return el("span", { className: "path", title: path }, el("span", { className: "dir", textContent: shown.slice(0, cut) }),
    el("span", { className: "name", textContent: shown.slice(cut) }));
}
function drawStarter() {
  const list = $("start-projects"), line = $("start-line");
  list.hidden = start.taken;
  starter.querySelector(".cols").hidden = start.taken || !!start.completing;
  line.setAttribute("aria-expanded", String(!start.taken));
  if (start.completing) {
    list.replaceChildren(...start.completing.map((c, i) => {
      const li = el("li", { className: `completion${i === 0 ? " picked" : ""}`, role: "option" }, el("span", { className: "word", textContent: c.word }),
        c.colour ? inked(el("span", { className: "who", textContent: c.label }), c.colour) : el("span", { textContent: c.label }),
        el("span", { className: "sub", textContent: c.sub }));
      li.onmousedown = (e) => e.preventDefault(); // the keyboard stays in the line
      li.onclick = () => complete(c);
      return li;
    }));
  } else {
    list.replaceChildren(...start.shown.slice(0, 60).map((p, i) => {
      const d = defaultsFor(p), owner = takesProfile(d.host, d.harness) && ownerOf(p.path, d.host).profile;
      // a project never started through a hub shows the settings it would start with, quieter
      const li = el("li", { className: `${i === start.hl ? "picked" : ""}${p.last ? "" : " fresh"}`, role: "option",
        title: p.last ? "" : p.typed ? "a directory, as typed: no start here yet" : "no start here through the hub yet: its host's last settings" },
        pathOf(p), el("span", { className: "c", textContent: word(d.model), title: d.model }), el("span", { className: "c", textContent: word(d.effort) }),
        el("span", { className: "c", textContent: word(d.mode) }), el("span", { className: "c", textContent: d.host }),
        el("span", { className: "c age", textContent: p.last ? ago(p.last.at).replace(" ago", "") : "" }),
        owner ? inked(el("span", { className: "who", textContent: owner.name }), owner.colour) : el("span", { className: "who bare", textContent: d.harness }));
      li.setAttribute("aria-selected", String(i === start.hl));
      li.onmousedown = (e) => e.preventDefault();
      li.onclick = () => takeProject(i);
      return li;
    }));
    if (!start.shown.length) list.append(el("li", { className: "none", textContent: "no project matches; a path starting with ~/ or / is taken as typed" }));
    list.querySelector(".picked")?.scrollIntoView({ block: "nearest" });
  }
  for (const row of starter.querySelectorAll(".pick")) drawRow(row);
  starter.querySelector(".comp").style.setProperty("--ink", takesProfile() ? `var(--profile-${colourOf(start.profile)})` : "var(--edge)");
  if (!takesProfile()) $("start-profiles").hidden = true;
}

// ---- a row of direct picks: every option in sight, each picked by a click, its letter or its digit, never stepped to.
// ↑ ↓ leave it for the row above or below, enter for the first prompt.
const ROWS = ["harness", "profile", "host", "model", "effort", "mode"];
const OTHER = "\u0000other";
function options(k) {
  const on = harnessOf();
  if (k === "harness") return (offer()?.harnesses ?? []).map((h) => ({ value: h.id, label: h.id, title: h.name }));
  if (k === "profile") return shownProfiles().map((p) => ({ value: p.name, label: p.name, colour: p.colour, title: p.dir }));
  if (k === "host") return [...start.offers.keys()].map((h) => ({ value: h, label: h, title: h === home ? "this hub" : "" }));
  const none = { value: "", label: "default", title: `${on?.name ?? "the base harness"}'s default` };
  if (k === "model") return [none, ...(on?.models ?? []).map((m) => ({ value: m.name, label: m.name })), { value: OTHER, label: "other", title: "another model, named" }];
  if (k === "effort") return [none, ...(on ? effortsOf(on, start.model) : []).map((m) => ({ value: m, label: m }))];
  return (on?.modes ?? []).map((m) => ({ value: m, label: m }));
}
// each option's key: the first letter of its label no earlier option in the row took
function mnemonics(opts) {
  const used = new Set();
  return opts.map((o) => {
    const at = [...o.label.toLowerCase()].findIndex((c) => /[a-z]/.test(c) && !used.has(c));
    if (at >= 0) used.add(o.label[at].toLowerCase());
    return at;
  });
}
function drawRow(row) {
  const k = row.dataset.k, opts = options(k), keys = mnemonics(opts);
  const custom = k === "model" && start.model && !offers(harnessOf(), start.model);
  if (k === "profile") row.hidden = !takesProfile();
  row._opts = opts;
  row._keys = keys;
  for (const drawn of row.querySelectorAll(":scope > :not(.other)")) drawn.remove(); // the field stays in place, and so keeps the keyboard
  row.prepend(k === "profile" ? profilesLabel() : el("span", { className: "k", textContent: k }), ...opts.map((o, i) => {
    const on = o.value === OTHER ? custom : start[k] === o.value, at = keys[i];
    const mine = k === "profile" && on && overridden();
    const key = at >= 0 ? o.label[at].toLowerCase() : null;
    const b = el("button", { type: "button", tabIndex: -1, className: `o${on ? " on" : ""}${mine ? " mine" : ""}`,
      title: [k === "profile" && on ? why() : "", o.title, `key ${key ? `${key} or ` : ""}${i + 1}`].filter(Boolean).join("; ") },
      ...(at < 0 ? [o.label] : [o.label.slice(0, at), el("u", { textContent: o.label[at] }), o.label.slice(at + 1)]),
      o.value === OTHER && custom ? `: ${start.model}` : "", el("kbd", { className: "cap", textContent: String(i + 1) }));
    if (o.colour) { inked(b, o.colour); b.dataset.ink = ""; }
    b.setAttribute("aria-pressed", String(on));
    b.dataset.value = o.value;
    b.onmousedown = (e) => e.preventDefault();
    b.onclick = () => choose(row, i);
    return b;
  }));
}
function choose(row, i) {
  const o = row._opts[i];
  if (!o) return;
  if (o.value === OTHER) {
    otherModel.hidden = false;
    return otherModel.focus();
  }
  if (row.dataset.k === "model") otherModel.value = ""; // the option picked is the model, not the name being typed
  setPick(row.dataset.k, o.value);
  drawStarter();
  if (document.activeElement !== row) row.focus();
}
function toRow(k, step) {
  const rows = ROWS.filter((r) => r !== "profile" || takesProfile()), at = rows.indexOf(k) + step;
  if (at < 0) return $("start-line").focus();
  if (at >= rows.length) return $("start-prompt").focus();
  starter.querySelector(`.pick[data-k="${rows[at]}"]`).focus();
}
for (const row of starter.querySelectorAll(".pick")) {
  row.addEventListener("keydown", (e) => {
    if (e.target.matches(".other")) return otherModelKey(row, e);
    if (e.target !== row || e.ctrlKey || e.altKey || e.metaKey) return;
    const l = e.key.toLowerCase();
    const i = /^[1-9]$/.test(e.key) ? +e.key - 1 : row._keys.findIndex((at, j) => at >= 0 && row._opts[j].label[at].toLowerCase() === l);
    if (i >= 0 && i < row._opts.length) { e.preventDefault(); return choose(row, i); }
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { e.preventDefault(); return toRow(row.dataset.k, step); }
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") e.preventDefault(); // a row is never stepped through
    if (e.key === "Enter") { e.preventDefault(); $("start-prompt").focus(); }
  });
}
// The model row's field for another model's name: shown while it has the keyboard, and the name in it taken as it goes.
const otherModel = starter.querySelector(".other");
function takeOtherModel() {
  const name = otherModel.value.trim();
  otherModel.hidden = true;
  otherModel.value = "";
  if (!name) return;
  setPick("model", name);
  drawStarter();
}
otherModel.addEventListener("blur", () => { if (document.activeElement !== otherModel) takeOtherModel(); }); // still active: the window lost the keyboard
function otherModelKey(row, e) {
  if (e.key === "Enter" && !e.ctrlKey) { e.preventDefault(); row.focus(); }
  else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); otherModel.value = ""; row.focus(); }
}

// ---- the keyboard in the line and the first prompt; ctrl+enter starts from anywhere in the form, esc folds it away
$("start-line").addEventListener("input", () => { start.taken = false; start.hl = 0; findProjects(); });
$("start-line").addEventListener("click", () => { if (start.taken) { start.taken = false; drawStarter(); } });
$("start-line").addEventListener("keydown", (e) => {
  if (e.altKey || e.metaKey || e.isComposing) return; // ctrl+alt is the hub's
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key] ?? (e.ctrlKey && { j: 1, n: 1, k: -1, p: -1 }[e.key]);
  if (step && !start.taken && !start.completing) {
    e.preventDefault();
    start.hl = Math.max(0, Math.min(start.shown.length - 1, start.hl + step));
    if (start.shown[start.hl]) pickProject(start.shown[start.hl]);
    drawStarter();
  } else if (step > 0 && start.taken) { e.preventDefault(); toRow(ROWS[0], 0); }
  else if (e.key === "Tab" && !e.shiftKey && start.completing) { e.preventDefault(); complete(start.completing[0]); }
  else if (e.key === "Enter" && !e.ctrlKey) {
    e.preventDefault();
    if (start.completing) complete(start.completing[0]);
    else if (!start.taken) takeProject();
    else $("start-prompt").focus();
  }
});
$("start-prompt").addEventListener("keydown", (e) => {
  if (e.key === "ArrowUp" && !e.ctrlKey && !e.altKey && $("start-prompt").selectionEnd === 0) { e.preventDefault(); toRow("mode", 0); }
});
starter.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.ctrlKey && !e.altKey) { e.preventDefault(); startSession(); }
});
starter.querySelector(".go").onclick = () => startSession();
// a press takes no keyboard: the model's field going at it would move the button from under the pointer before the click
for (const b of starter.querySelectorAll(".foot button")) b.onmousedown = (e) => e.preventDefault();
// a phone has no file to paste or drop: its own picker gives one, which goes in as a dropped file does
const picker = starter.querySelector(".foot [type=file]");
starter.querySelector(".upload").onclick = () => picker.click();
picker.addEventListener("change", () => {
  if (picker.files.length) saveInto($("start-prompt"), start.host, "", [...picker.files], say);
  picker.value = ""; // the same file picked again is a change too
});
takesFiles($("start-prompt"), (files) => saveInto($("start-prompt"), start.host, "", files, say));
function say(text, refused = false) {
  const said = starter.querySelector(".say");
  said.textContent = text;
  said.classList.toggle("refused", refused);
}

// Opening it reads every answering host's offer; the line is empty and the latest project picked. Given a repo, as the
// homepage's start does, the project is that repo's checkout where a host offers it, taken, else the repo's name typed
// in, for the list to find.
async function openStarter(repo = null) {
  const card = $("starter");
  if (card.open) return (card.open = false);
  card.open = true;
  Object.assign(start, { project: null, taken: false, hl: 0, typedDir: null, touched: new Set() });
  $("start-line").value = otherModel.value = "";
  otherModel.hidden = true;
  $("start-projects").replaceChildren(); // a start submitted before the offers are read again finds no project picked
  say("");
  const hosts = answering(), at = start.at = acted, asked = start.asked = new Map(hosts.map((h) =>
    [h, ask(h, `${base(h)}/api/start`).then((r) => (r.ok ? r.json() : null)).catch(() => null)]));
  start.offers = new Map();
  // This host's offer opens the form; a peer's joins it as it comes, bringing its defaults only where you did nothing yet.
  const offered = async (host) => {
    const o = await asked.get(host);
    if (!o || start.asked !== asked || !card.open) return;
    if (!o.harnesses) return say(`${host} runs an older hub: update it to start a session there`, true);
    const pick = start.shown[start.hl]?.path;
    start.offers = new Map(hosts.flatMap((h) => (h === host ? [[h, o]] : start.offers.has(h) ? [[h, start.offers.get(h)]] : [])));
    mergeProjects();
    if (start.offers.size > 1 && (start.at !== at || acted !== at)) return findProjects(pick);
    Object.assign(start, { project: null, taken: false, hl: 0, typedDir: null, touched: new Set() });
    otherModel.value = "";
    pickProject(null);
    findProjects();
    $("start-line").focus();
    if (!repo) return;
    // the hub names a repo by its main checkout's directory, `.dotfiles` read as `dotfiles` (Tracker.repo)
    const checkout = start.projects.find((p) => p.agent && p.path.split("/").pop().replace(/^\./, "") === repo);
    $("start-line").value = checkout?.shown ?? repo;
    findProjects();
    if (checkout) takeProject(0);
  };
  const others = hosts.filter((h) => h !== home).map(offered);
  await offered(home);
  if (!start.offers.size) await Promise.all(others);
  if (!start.offers.size && start.asked === asked) { start.shown = []; drawStarter(); say("no host's hub answers; nothing can start", true); }
}

// A submit hands the start to the rail at once: the form closes, cleared, and the start shows as a row where its session
// will be until the session lands there, its arrival washed; one the hub refused or that failed stays, in the alarm
// colour, saying why. Nothing takes you to it.
async function startSession() {
  if (document.activeElement === otherModel) otherModel.closest(".pick").focus(); // which takes the name in it
  const profile = profileNamed(start.profile);
  if (!start.project) return say("not started: no project picked", true);
  if (takesProfile() && !profile) return say(`not started: ${start.host} offers no profile to start under`, true);
  const s = { ask: newAsk(), host: start.host, project: start.project.path, shown: start.project.shown, harness: start.harness,
    profile: takesProfile() ? start.profile : "", model: start.model, effort: start.effort, mode: start.mode, prompt: $("start-prompt").value,
    phase: null, unit: null, error: null };
  starts.set(s.ask, s);
  $("starter").open = false;
  $("start-prompt").value = "";
  render();
  const answer = await post(s.host, "/api/start", { project: s.project, harness: s.harness, account: s.profile && profile.dir, model: s.model,
    effort: s.effort, mode: s.mode, prompt: s.prompt, ask: s.ask });
  s.unit = answer.unit ?? s.unit;
  if (!answer.ok) { // its row back where its session's row took its place, the session having registered before it failed
    s.error = answer.unit ? answer.error : answer.pane ? `started, unconfirmed: ${answer.error}` : `not started: ${answer.error}`;
    starts.set(s.ask, s);
  }
  await refresh([], s.host);
  // started under an account hidden from the rail, the session would never show there: you just picked that account
  const account = read.units.find((u) => u.unit === s.unit)?.account;
  if (hiddenAccounts.has(account)) toggleAccount(account);
  if (s.error && s.prompt.trim()) keepPrompt(s);
  render();
  mayReloadTab();
}
const starts = new Map(); // ask -> a start under way or failed, as startSession made it
const arrivals = new Map(); // unit -> when its start's row gave way to it, until its row's wash ends
// A failed start's first prompt, typed nowhere: into its session's box where it has one, below what you typed there since,
// else kept on its row, for start again to put in the form.
function keepPrompt(s) {
  if (s.unit && read.units.some((u) => u.unit === s.unit)) {
    const box = boxOf(s.unit);
    box.area.value = [box.area.value.trimEnd(), s.prompt].filter(Boolean).join("\n\n");
    keepDraft(box, 0);
    s.kept = "its first prompt is in the session's box";
  }
}
// A start whose session the rail lists gives way to it; one that failed stays until dismissed.
function landStarts() {
  for (const [ask, s] of starts) {
    if (s.error || !unit(s.unit)) continue;
    starts.delete(ask);
    arrivals.set(s.unit, performance.now());
  }
}
// The form again, as a failed start had it. Its first prompt goes in where the form holds none; else the row stays,
// keeping it.
async function startAgain(s) {
  const prompt = $("start-prompt").value.trim();
  if (!prompt || prompt === s.prompt.trim()) starts.delete(s.ask);
  if (!$("starter").open) await openStarter();
  await start.asked.get(s.host);
  start.at = null; // its picks are this start's, whatever offer comes later
  if (start.offers.has(s.host) && start.host !== s.host) setPick("host", s.host);
  $("start-line").value = s.shown;
  findProjects();
  if (start.shown[0]?.path === s.project) takeProject(0);
  for (const k of ["harness", ...(s.profile ? ["profile"] : []), "model", "effort", "mode"]) if (start[k] !== s[k]) setPick(k, s[k]);
  if (!prompt) $("start-prompt").value = s.prompt;
  else if (prompt !== s.prompt.trim()) say("the form holds another first prompt: this start's stays on its row");
  drawStarter();
  render();
}

// ---- the profiles: as profiles.json declares them on the form's host, hidden ones too, which the form never offers,
// folded open under the profile row by its label or ctrl+alt+m, and away by either again or esc
function profilesLabel() {
  const open = !$("start-profiles").hidden;
  const b = el("button", { type: "button", tabIndex: -1, className: "k", textContent: "profile",
    title: `${open ? "fold away" : "the profiles"}: each one's directory, the paths it owns, hidden ones (ctrl+alt+m)` },
    el("kbd", { className: "cap", textContent: "ctrl+alt+m" }));
  b.setAttribute("aria-expanded", String(open));
  b.setAttribute("aria-controls", "start-profiles");
  b.onmousedown = (e) => e.preventDefault(); // the keyboard stays where it is
  b.onclick = () => toggleProfiles();
  return b;
}
async function toggleProfiles() {
  const fold = $("start-profiles");
  if (!$("starter").open) await openStarter();
  else if (!fold.hidden) return foldProfiles();
  if (!takesProfile()) return say(`no profile to pick: ${harnessOf().name} runs on its own sign-in`);
  const row = (p, hidden) => el("div", { className: `profile${hidden ? " gone" : ""}` },
    inked(el("span", { className: "who", textContent: p.name }), p.colour), el("span", { className: "dir", textContent: tilde(p.dir, start.host) }),
    el("span", { className: "paths", textContent: p.paths.map((x) => tilde(x, start.host)).join(", ") || (p.default ? "every path no other profile owns" : "none") }),
    el("span", { className: "state", textContent: hidden ? "hidden" : p.default ? "the default" : "shown" }));
  const o = offer();
  fold.querySelector(".list").replaceChildren(...(o?.profiles ?? []).map((p) => row(p, false)), ...(o?.hidden ?? []).map((p) => row(p, true)));
  fold.querySelector(".where").textContent = o ? `On ${start.host}.` : "No host's hub answers.";
  fold.hidden = false;
  drawRow(starter.querySelector('.pick[data-k="profile"]'));
}
function foldProfiles() {
  $("start-profiles").hidden = true;
  drawRow(starter.querySelector('.pick[data-k="profile"]'));
}
$("starter").addEventListener("toggle", () => { if (!$("starter").open) $("start-profiles").hidden = true; });

// The ✕ on a unit's row acts on that unit, and goes into it first, so its box is in sight.
function paneKey(act, U = current) {
  const u = unit(U);
  if (!u) return note("go into an orchestrator first (ctrl+alt+1…9)");
  if (U !== current) frameUnit(U);
  if (maximized?.kind === "panel") restore(); // the confirm and any refusal are said in the box, which must be in sight
  if (SIDES.session.classList.contains("folded")) toggleSide("session");
  act(boxOf(u.unit));
}

// The box of the unit you are in, its sidebar unfolded if it was folded away; from inside the box, its next height.
function focusBox() {
  const u = unit(current);
  if (!u) return note("go into an orchestrator first (ctrl+alt+1…9)");
  if (document.activeElement === boxes.get(u.unit)?.area) return stepBox();
  if (maximized?.kind === "panel") restore();
  if (SIDES.session.classList.contains("folded")) toggleSide("session");
  takeKeyboard(boxOf(u.unit).area);
}

$("home-entry").onclick = $("hub-name").onclick = goHome;
$("keys-button").onclick = toggleKeys;
// a card goes with a click beside it, and with esc
for (const card of ["keys", "starter"]) $(card).addEventListener("click", (e) => { if (e.target === $(card)) $(card).open = false; });
// esc folds the profiles away before it closes the form
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if ($("starter").open && !$("start-profiles").hidden) foldProfiles();
  else if (["keys", "starter"].some((card) => $(card).open)) for (const card of ["keys", "starter"]) $(card).open = false;
  else if (!$("usage").hidden) { showLimits(false); $("limits").focus(); }
});
$("board").onclick = () => (phone() && boardOf() ? openOnPhone(current, boardOf(), "board") : toggleBoard());
$("start-button").onclick = () => openStarter();

// ---- each sidebar's zoom, one for everything it shows: the rail whole, and in the session sidebar every unit's session
// page and its box.
const sideZooms = Object.fromEntries(Object.keys(SIDES).map((name) => {
  const z = Number(localStorage.getItem(`wc:side:${name}:zoom`));
  return [name, STEPS.includes(z) ? z : 1];
}));
function zoomSide(name, step) {
  const z = stepped(sideZooms[name], step);
  sideZooms[name] = z;
  if (z === 1) localStorage.removeItem(`wc:side:${name}:zoom`);
  else localStorage.setItem(`wc:side:${name}:zoom`, String(z));
  drawSideZoom(name);
}
function drawSideZoom(name) {
  const z = sideZooms[name];
  SIDES[name].querySelector("aside").style.setProperty("--zoom", String(z));
  SIDES[name].querySelector(".zoomer .pct").textContent = `${Math.round(z * 100)}%`;
  if (name === "session") for (const [U, view] of sessionPages) { applyZoom(view); sessionTools(U); }
}
for (const zoomer of document.querySelectorAll(".zoomer")) {
  const name = zoomer.dataset.side;
  const button = (text, className, title, step) =>
    Object.assign(document.createElement("button"), { textContent: text, className, title, onclick: () => zoomSide(name, step) });
  zoomer.append(button("−", "out", "zoom out (ctrl+alt+-)", -1), button("", "pct", "back to 100% (ctrl+alt+#)", 0),
    button("+", "in", "zoom in (ctrl+alt++)", +1));
  drawSideZoom(name);
}

// ---- the scheme: schemes.js here and in each page of the house, which follows the tab by day and by night until it has a
// pick of its own. A page rendered before mx had schemes.js pins day or night at its load, so the tab brings it along.
function themePage(doc) {
  if (doc?.documentElement && !doc.defaultView?.flipScheme) doc.documentElement.dataset.theme = document.documentElement.dataset.theme;
}
addEventListener("schemechange", () => {
  for (const iframe of document.querySelectorAll("iframe")) {
    try { themePage(iframe.contentDocument); } catch {}
  }
});
// i and I while no page, field or list that takes them has the keyboard
addEventListener("keydown", (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select, [contenteditable], [role=radiogroup]")) return;
  if (e.key === "i") flipScheme();
  else if (e.key === "I") $("scheme").click();
});

// ---- at phone width: one screen at a time, the rail, the unit's session page with its box, or the unit's pages, picked
// in the bar at the bottom; a page opens over all three. The workspace stays laid out out of sight, as the hub's state
// has it. Each move is a step of the browser's history, so the phone's back gesture steps back through them.

let screen = null; // "rail", "session" or "pages"; null until the tab is at phone width
let paged = null; // the page over the screens: { unit, url, title }

// The step of history the phone is at, which the back gesture comes back to.
const step = () => ({ screen, unit: current, page: paged });

function showScreen(to) {
  if (!screen) return; // the tab is starting, and startPhone says where
  if (to !== "rail" && !unit(current)) {
    const first = numbered()[0];
    if (!first) return note("no orchestrator runs");
    enter(first.unit);
  }
  const moved = screen !== to || paged || history.state?.unit !== current;
  screen = to;
  paged = null;
  moved ? history.pushState(step(), "") : history.replaceState(step(), "");
  drawPhone();
}

// A page opens over everything, where it can be framed; one that refuses to be opens as a browser tab.
function openOnPhone(U, url, title) {
  if (refuses(new URL(url, location.href).href)) return openAsTab(url);
  paged = { unit: U, url, title };
  history.pushState(step(), "");
  drawPhone();
}

addEventListener("popstate", (e) => {
  if (!phone()) return;
  const was = e.state ?? {};
  if (was.unit && was.unit !== current && unit(was.unit)) {
    enter(was.unit);
    if (!unit(was.unit).number) apply();
  }
  screen = was.screen ?? "rail";
  paged = was.page ?? null;
  drawPhone();
});

// The unit's page a link in one of its pages goes to: by the path the session page's line names, else by its address.
const samePage = (a, b) => new URL(a, location.href).href.split("#")[0] === new URL(b, location.href).href.split("#")[0];
const pageOf = (U, a) => unit(U)?.pages?.find((p) => (a.dataset?.artefact && p.artefact === a.dataset.artefact) || samePage(p.url, a.href)) ?? null;
// The pages a page over the screens steps through, those that can be framed, and where it is among them.
function pagedAt() {
  const pages = (unit(paged.unit)?.pages ?? []).filter((p) => !p.tab);
  return { pages, at: pages.findIndex((p) => samePage(p.url, paged.url)) };
}

function drawPhone() {
  document.body.classList.toggle("phone", phone());
  document.body.classList.toggle("paging", phone() && !!paged);
  if (!phone() || !screen) return;
  if (screen !== "rail" && !unit(current)) screen = "rail"; // the unit gone from under it
  document.body.dataset.screen = screen;
  drawTabs();
  drawPages();
  drawPaged();
}

function drawTabs() {
  const u = unit(current), none = !u && !numbered().length;
  for (const b of $("tabs").querySelectorAll("button")) {
    if (b.dataset.screen === screen) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
    if (b.dataset.screen !== "rail") b.disabled = none;
  }
  const waiting = numbered().filter((x) => x.state === "waiting" || x.tty_job || needs(x)).length;
  $("tabs").querySelector(".badge").textContent = waiting || "";
  const session = $("tabs").querySelector('[data-screen="session"]');
  drawMark(session.querySelector(".mark"), u);
  session.querySelector(".label").textContent = u?.title ?? "session";
  session.title = u ? `session · ${u.title}` : "the first session on the rail";
  $("tabs").querySelector(".count").textContent = u?.pages?.length ?? "";
}

// A page's title as its line on the session page says it, where the page is loaded and lists it; else the hub's.
function pageTitle(U, p) {
  const a = sessionDoc(U)?.querySelector(`#artefacts a[data-artefact="${CSS.escape(p.artefact)}"]`);
  return a?.textContent.trim() || shortTitle(p);
}

// What a row says of a page beside its title: why it opens otherwise, and where it is.
const pagePlace = (p) => [p.tab && "opens as a browser tab", !p.linked && "no turn links it",
  p.artefact.includes("/agent/") ? p.artefact.split("/agent/").pop() : p.artefact].filter(Boolean).join(" · ");

function drawPages() {
  const u = unit(current), list = $("pages");
  const titles = (u?.pages ?? []).map((p) => pageTitle(u.unit, p));
  const drawn = JSON.stringify(u ? [u.unit, u.title, where(u), u.pages, titles] : null);
  if (list.dataset.drawn === drawn) return;
  list.dataset.drawn = drawn;
  if (!u) return list.replaceChildren();
  const el = builder(document), pages = u.pages ?? [];
  list.replaceChildren(
    el("div", { className: "head" }, el("div", { className: "v-h3", textContent: u.title }),
      el("div", { className: "v-meta", textContent: `${pages.length} page${pages.length === 1 ? "" : "s"} · ${where(u)}` })),
    pages.length ? el("ol", {}, ...pages.map((p, i) => {
      const row = el("button", { type: "button" }, el("b", { textContent: titles[i] }), el("span", { className: "v-meta", textContent: pagePlace(p) }));
      row.onclick = () => (p.tab ? openAsTab(p.url) : openOnPhone(u.unit, p.url, titles[i]));
      return el("li", {}, row);
    })) : el("p", { className: "v-meta none", textContent: "no page yet: the pages its turns link, and those its agents open, are listed here" }));
}

function drawPaged() {
  const holder = $("page"), was = holder.querySelector("iframe");
  if (!paged) return was?.remove();
  if (was?.dataset.url !== paged.url) {
    const iframe = Object.assign(document.createElement("iframe"), { src: paged.url, title: paged.title });
    iframe.dataset.url = paged.url;
    // a view of no panel, as a session page's frame is: what wire() and applyZoom read of one
    const view = { id: null, title: paged.title, element: holder, params: { url: paged.url, group: paged.unit, kind: "page" }, setBadge() {} };
    framed.set(iframe, view);
    iframe.addEventListener("load", () => wire(iframe, view));
    was ? was.replaceWith(iframe) : holder.append(iframe);
    wireKeys(iframe, view);
  }
  const { pages, at } = pagedAt();
  holder.querySelector(".title b").textContent = paged.title;
  holder.querySelector(".title .v-meta").textContent = unit(paged.unit)?.title ?? "";
  const steps = at >= 0 && pages.length > 1;
  holder.querySelector(".at").textContent = steps ? `${at + 1}/${pages.length}` : "";
  for (const b of holder.querySelectorAll(".back, .next")) b.hidden = !steps;
}

function stepPage(by) {
  const { pages, at } = pagedAt();
  if (at < 0) return;
  const next = pages[(at + by + pages.length) % pages.length];
  paged = { unit: paged.unit, url: next.url, title: pageTitle(paged.unit, next) };
  history.replaceState(step(), "");
  drawPhone();
}

for (const b of $("tabs").querySelectorAll("button")) b.onclick = () => showScreen(b.dataset.screen);
$("page").querySelector(".shut").onclick = () => history.back();
$("page").querySelector(".back").onclick = () => stepPage(-1);
$("page").querySelector(".next").onclick = () => stepPage(1);

// A reload stays where the tab was. A tab opened at a unit's address starts in its session page, with the page the
// address names over it; any other starts at the rail.
function startPhone(arrived) {
  const kept = !asked && history.state?.screen ? history.state : null;
  screen = kept?.screen ?? (asked && current ? "session" : "rail");
  paged = kept?.page ?? (arrived ? null : paged);
  history.replaceState(step(), "");
  if (arrived && !kept) { // a step of its own, as any page opened over a screen: ✕ goes back from it
    paged = { unit: arrived.group, url: arrived.url, title: shortTitle(arrived) };
    history.pushState(step(), "");
  }
  drawPhone();
}

// A window made narrow, or wide again, changes layout as it is: the desk's layout gets back what it framed.
PHONE.addEventListener("change", () => {
  if (phone()) {
    if (!screen) screen = current ? "session" : "rail";
    history.replaceState(step(), "");
  } else {
    paged = null;
    drawPaged(); // the page over the screens goes, rather than run on out of sight
    loadShown();
    apply();
    frameCurrent();
  }
  for (const v of [...sessionPages.values(), ...ws.views().filter((v) => !figures.has(v.id)).map((v) => ws.view(v.id)).filter(Boolean)]) applyZoom(v);
  render();
});

// iOS lays the page out under its keyboard: the tab is as tall as what the keyboard leaves in sight, so the box stays
// above it.
function fitViewport() {
  document.documentElement.style.setProperty("--app-h", `${visualViewport?.height ?? innerHeight}px`);
  if (phone()) scrollTo(0, 0);
}
visualViewport?.addEventListener("resize", fitViewport);
addEventListener("resize", fitViewport);
fitViewport();

// ---- the workspace

let begun = false; // see begin()
let waitedAt = null; // what you had done (acted) when begin() first waited for a peer
const answered = await refresh();
ws = createWorkspace($("app"), {
  types,
  theme: "system",
  navigation: "free",
  motion: "reduced", // the camera jumps to a panel, with no motion
  defaultLayout: null,
  keymap: {
    // onKey takes ctrl+alt+z from anywhere; binding it here only puts it on the panel menu's Maximize
    "frame.toggle": "Ctrl+Alt+Z",
    "navigation.overview": null, // ctrl+alt+0 is the homepage, and the arrows are left free
    "navigation.back": null,
    "navigation.forward": null,
    "panel.next": null, // F6 stays the browser's
    "panel.previous": null,
    // ctrl+alt+u and ctrl+alt+i do this (cycleTab); trellis's own ctrl+alt+] sits on the German + key, which zooms
    "tab.next": null,
    "tab.previous": null,
    "view.close": null, // ctrl+alt+w is closeFocused
  },
  hideToward: () => $("rail"),
  // Every hub key is held on ctrl+alt, the chord of trellis's gestures: held, its pan would turn the cursor into a grab
  // hand, and no page would take a click.
  gestureKeys: { pan: null, scale: null, rect: null, step: null },
  // the menu's Maximize is ctrl+alt+z's; trellis's own would frame the panel and leave both sidebars in sight
  panelMenu: (entries, { panelId }) => entries.map((e) => (e?.id === "maximize" ? { ...e, run: () => toggleMaximize(panelId) } : e)),
});
// The same for a double-click on a tab bar, taken before trellis's own listener on the bar hears it.
$("app").addEventListener("dblclick", (e) => {
  const bar = e.target.closest?.("[data-trellis-part=tabbar]");
  if (!bar || e.target.closest("button:not([data-trellis-part=tab]), [data-trellis-part=accessory]")) return;
  if (ws.getDocument().floating.some((f) => f.panel.id === bar.dataset.panel)) return; // the board: trellis frames none
  e.stopPropagation();
  toggleMaximize(bar.dataset.panel);
}, true);
// Trellis leaves the keyboard on a tab clicked, where no key reaches the page the click put in front.
$("app").addEventListener("click", (e) => {
  const tab = e.target.closest?.("[data-trellis-part=tab]");
  if (tab && !e.target.closest("button:not([data-trellis-part=tab])")) ws.focus(tab.dataset.view);
});
window.ws = ws;
window.wc = { get state() { return state; }, get current() { return current; }, get sending() { return sending; } };
ws.subscribe(() => rebuilding || render());
ws.on("surfaces", labelTabs); // a new tab gets its key as soon as it exists
// Framing by hand (a gesture, Esc, a double-click) moves you between units too. Framing the whole layout goes to the
// homepage, unless the layout is one unit's alone: then it is that unit's, and restoring a panel maximized in it
// stays there.
ws.on("change", keep); // a pane resized, a page dragged: committed changes alone, never mid-drag
ws.on("navigate", (framed) => {
  if (applying) return;
  if (leftMaximized()) restore(false);
  if (!framed || framed === "root") return enter(unitAt(ws.getDocument().root?.id) === current ? current : null);
  const U = unitAt(framed);
  if (U) enter(U);
  render();
});
// The page that has the keyboard has it again after a reload of the tab.
const HAD_KEYBOARD = "hub:had-keyboard";
addEventListener("pagehide", () => sessionStorage.setItem(HAD_KEYBOARD, ws.getSnapshot().focusedView ?? ""));
// Where the tab starts, once the hub has answered a read: a tab reloaded while the hub restarts reads nothing at first,
// and starts on the first read that answers (refresh), in the unit it was in. In a peer's, it starts once the peer has
// answered for that unit, or in the unit you go to before that; the rail is there meanwhile.
function begin() {
  if (begun) return;
  const waits = peers.includes(peerOf(current)) && !settled.has(peerOf(current)) && !(unit(current) && details.has(current));
  if (waits) {
    if (phone()) screen = "rail";
    waitedAt ??= acted;
    return apply();
  }
  const waited = waitedAt !== null && waitedAt !== acted; // you did something meanwhile: the keyboard stays where you have it
  begun = true;
  if (current && !unit(current)) { // remembered from before the unit went away, or an address at none
    if (asked) {
      const hidden = read.units.find((u) => u.unit === asked);
      note(hidden ? `${hidden.title} is under ${hidden.account}, hidden on the rail` : `no orchestrator ${asked} here yet`);
    }
    current = null;
    localStorage.removeItem("hub:current");
  }
  apply();
  // Opened at a unit (the Stop hook's link): a page of it, if one, is in the address's fragment. The address goes back to the hub's root, so a reload stays where you are then.
  const arrived = asked && state.members.find((m) => m.group === asked && m.mid === location.hash.slice(1));
  if (asked) history.replaceState(null, "", "/");
  // Arriving at a unit enters it; a reload stays as it was.
  const start = current;
  if (asked) current = null;
  if (start && waited) { enter(start); frameCurrent(); }
  else if (start) frameUnit(start);
  const had = sessionStorage.getItem(HAD_KEYBOARD);
  const front = arrived?.id ?? (!asked && start && ws.view(had)?.params.group === start ? had : null);
  if (front && !phone() && !waited) ws.focus(front);
  if (phone()) waited ? drawPhone() : startPhone(arrived);
}
if (answered) begin();

// A page that would lose what the user is typing (a diffview comment, say) answers reloadWouldLose(); it is
// reloaded once that answer is no, which the page says by calling pageFree, as a key or a click in it may end what it
// would lose.
const waiting = new Set(); // the frames whose reload waits on pageFree, one each however often reopened meanwhile
function reloadWhenFree(iframe) {
  if (!iframe?.isConnected) return waiting.delete(iframe);
  let w;
  try {
    w = iframe.contentWindow;
    // still on about:blank, its page not in yet: a reload now would cancel that load, so it waits for it
    if (w.location.href === "about:blank") return iframe.addEventListener("load", () => reloadWhenFree(iframe), { once: true });
    if (w.reloadWouldLose?.()) return waiting.add(iframe);
  } catch {
    return waiting.delete(iframe); // a page that cannot be asked is left as it is
  }
  waiting.delete(iframe);
  try { w.location.reload(); } catch {}
}
window.pageFree = (w) => {
  const iframe = [...waiting].find((f) => f.contentWindow === w);
  if (iframe) reloadWhenFree(iframe);
  mayReloadTab();
};

// Each stream opens by naming the code each page would be served now, and names it again once that code changes: a
// hub tab's, and a diffview page's, which a diffview page in a frame compares with its own, if the stream is of the hub
// that serves it. A tab that runs other code reloads once that loses nothing, and its frames with it; another host's
// hub serves none of its code.
function newCode(ev, host) {
  tellPages({ type: "code", diffview: ev.diffview, base: base(host) });
  if (host || !ev.hub || ev.hub === CODE) return;
  codeDue = true;
  mayReloadTab();
}
// What it waits on ends with an event here: a key typed or a box left (the search or a reply emptied, or blurred), the
// start form closed, a start landed or its row dismissed, the hub answering a change or taking an answer of the queue's, or
// a frame's pageFree.
function mayReloadTab() {
  if (codeDue && !reloadTabWouldLose()) location.reload();
}
for (const type of ["input", "focusout"]) document.addEventListener(type, () => setTimeout(mayReloadTab), true); // once the focus has moved
$("starter").addEventListener("toggle", mayReloadTab);
// A search held, a reply being typed (its draft is kept, the keys typed during a reload are not), the start form open, words
// only this tab holds (an answer typed in the queue, a first prompt in the form or on the row of a start under way or
// failed), a change the hub has not answered, or a frame that says it would lose something.
function reloadTabWouldLose() {
  const typing = document.activeElement?.matches(".reply textarea") && document.activeElement.value;
  const frames = [...document.querySelectorAll("iframe")].some((f) => {
    try { return f.contentWindow.reloadWouldLose?.(); } catch { return false; } // a page on another origin cannot be asked
  });
  const words = queueItems().some((i) => Q.drafts.get(i.id)?.trim()) || $("start-prompt").value.trim()
    || [...starts.values()].some((s) => !s.error || (s.prompt.trim() && !s.kept));
  return !!(typing || words || $("search").value || $("starter").open || [...pending].some((p) => p.answered === null || p.unsent) || frames);
}

// A member of a unit the tab does not lay out, for the note an agent's open of it earns.
async function memberOf(U, mid) {
  try {
    const m = hosted(hostOf(U), await (await fetch(`${base(hostOf(U))}/api/u/${encodeURIComponent(keyOf(U))}`)).json()).members?.find((x) => x.id === mid);
    return m && { ...m, id: vid(U, m.id), mid: m.id, group: U };
  } catch {
    return null;
  }
}

// ---- the hub's events, and what happens when it goes away

const status = $("status");
let lost = false;
const events = hubStream("/events"); // one stream for the whole tab, whatever it shows
// A diffview page in the tab hears what the hub tells of it from the tab's streams, which call its hubTold, rather than
// through a stream of its own (diffview.html, hearHub): a browser holds few connections to one origin open.
window.HUB_TELLS_PAGES = true;
function tellPages(ev) {
  for (const f of document.querySelectorAll("iframe")) {
    try { f.contentWindow.hubTold?.(ev); } catch {} // a page on another origin hears nothing of the hub's
  }
}
events.onopen = () => {
  status.textContent = "hub: connected";
  status.classList.remove("lost");
  // The hub tells this stream of what changes from when it opened; the view's first read came before that.
  if (!begun) { // the tab's first read found the hub restarting: this read starts it
    lost = saidDown = false;
    return refresh();
  }
  if (!lost) {
    const read = JSON.stringify(state);
    return refresh().then(() => JSON.stringify(state) !== read && apply());
  }
  lost = false;
  for (const p of pending) if (p.unsent) send(p);
  tellPages({ type: "again" });
  underWayAgain(home); // a peer's stream says for itself when it is back
  refresh().then(() => apply()); // events sent while away are gone
  if (saidDown) note("hub back; caught up");
  saidDown = false;
};
// The stream drops for more than the hub going away (the browser's save dialog drops it, say), and reconnects on
// its own; the hub counts as down only once the stream is still closed and the hub does not answer either.
let checking = false, saidDown = false;
events.onerror = () => {
  lost = true; // whatever dropped the stream, the events sent meanwhile are gone: onopen reads again
  if (checking) return;
  checking = true;
  setTimeout(async () => {
    checking = false;
    if (events.readyState === EventSource.OPEN) return;
    if (await fetch("/.health", { cache: "no-store" }).then((r) => r.ok, () => false)) return;
    saidDown = true;
    status.innerHTML = "hub: down, retrying. start it with<br><code></code>";
    status.querySelector("code").textContent = RESTART;
    status.classList.add("lost");
  }, 1500);
};
events.onmessage = (e) => heard(JSON.parse(e.data));
// A peer's stream, through its relay, and its events as this tab keys them. The relay says when the peer answers again
// and when it stops, and the tab reads it again then; a stream that drops is opened again by the browser.
// What shows a host's notice in place of its page loads again once the host answers: an image, and a frame showing the
// relay's notice page.
function showAgain(host) {
  for (const img of document.querySelectorAll(".figure img")) {
    const notice = img.parentElement.querySelector(".unreachable");
    if (hostIn(img.src) === host && notice) { notice.remove(); img.setAttribute("src", img.getAttribute("src")); } // fetched anew
  }
  for (const f of document.querySelectorAll("iframe")) {
    try {
      if (f.contentDocument?.querySelector(`meta[name="hub-unreachable"][content="${CSS.escape(host)}"]`)) f.contentWindow.location.reload();
    } catch {} // a page on another origin is no host's notice
  }
}
function listenTo(host) {
  const stream = hubStream(`${base(host)}/events`);
  peerStreams.set(host, stream);
  stream.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "code") return newCode(ev, host);
    if (ev.type === "numbers") return layOver(host, ev); // its rows keyed as the peer keys its units
    if (ev.type === "launch") return launchAt(ev);
    const shown = peerReads.get(host);
    if (ev.type === "unreachable" && shown && answers(shown) === answers({ unreachable: ev })) return; // as the tab shows it already
    if (ev.type === "reached" || ev.type === "unreachable") {
      note(ev.type === "reached" ? `${host} answers` : silent(host, ev.slow));
      if (ev.type === "reached") {
        for (const on of inLane.values()) if (on.host === host) on.leave();
        showAgain(host);
        tellPages({ type: "again" });
        underWayAgain(host);
      }
      return refresh([...details.keys()].filter((U) => hostOf(U) === host), host);
    }
    heard({ ...ev, ...(ev.unit && { unit: keyIn(host, ev.unit) }), ...(ev.units && { units: ev.units.map((k) => keyIn(host, k)) }),
      ...(ev.url && { url: under(host, ev.url) }) }, host);
  };
}
async function heard(ev, host = home) {
  if (ev.type === "code") return newCode(ev);
  if (ev.type === "page") return tellPages(ev); // nothing of the hub's index changed
  if (ev.type === "under-way") return ev.by === TAB ? undefined : underWay(ev.unit, ev.kind);
  if (ev.type === "numbers") return layOver(null, ev);
  if (ev.type === "launch") return launchAt(ev);
  if (ev.type === "visit") return layOver(ev.unit.includes("/") ? hostOf(ev.unit) : null, ev);
  const inLayout = !!ws?.view(vid(ev.unit, ev.id));
  await refresh(ev.units ?? (["added", "reopened", "listed", "close"].includes(ev.type) ? [ev.unit] : []), host);
  if (!ws) return; // the workspace starts on what is read by then
  // a click answered already; a hidden account's agent puts nothing over the tab
  const hidden = (U) => hiddenAccounts.has(read.units.find((u) => u.unit === U)?.account);
  if (ev.type === "board") return ev.by === "user" || hidden(ev.unit) ? render() : openBoard(ev.url, ev.unit, false);
  if (ev.type !== "added" && ev.type !== "reopened") return apply();
  const m = state.members.find((x) => x.group === ev.unit && x.mid === ev.id) ?? await memberOf(ev.unit, ev.id);
  if (!m) return apply();
  if (m.kind === "session") return render(); // its sidebar's, never the layout's; drawSession reloads it once rewritten
  const here = m.group === current;
  apply({ select: here || ev.by === "user" ? m.id : undefined });
  const v = ws.view(m.id);
  // an agent opening a page again has something new on it, whichever unit it is in. A page coming back from minimized
  // is in a new frame, which loads it anew.
  if (v && inLayout && ev.by === "agent" && ev.type === "reopened") reloadWhenFree(v.element.querySelector("iframe"));
  const own = performance.now() - (ownOpens.get(m.id) ?? -Infinity) < 5000;
  ownOpens.delete(m.id);
  if (ev.by === "user") {
    if (!own && !phone()) ws.focus(m.id); // a link clicked in a page, which the hub opened
  } else if (here && v) {
    const panel = document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(v.panelId)}"]`);
    panel?.classList.add("arrived");
    setTimeout(() => panel?.classList.remove("arrived"), 2500);
  }
  note(`${ev.by === "agent" ? `${unit(m.group)?.title ?? m.group} opened` : "you opened"} ${shortTitle(m)}${m.tab ? ", which refuses to be framed and is listed on its session page" : ""}${ev.by === "agent" && !here ? " (new there)" : ""}`);
};
