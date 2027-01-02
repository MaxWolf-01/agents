// The layout is not edited step by step: every change rebuilds it from the hub's state (units, members, closes,
// statuses), keeping the arrangement the user left each unit in and the framing they are in, so a reload shows the
// same thing.
// A key's effect is applied to that state here at once, and the hub's answer confirms it.
import { createWorkspace, createDocument, layout as L } from "__TRELLIS__/index.js";
import type { Act, Handoff } from "./contract.ts";
import * as Hosts from "./hosts.ts";
import { keyOf, peerOf } from "./hosts.ts";
import * as Rail from "./rail.ts";
import * as Aside from "./aside.ts";
import { CONFIRM_MS } from "./aside.ts";
import * as Pins from "./pins.ts";
import * as Queue from "./queue.ts";
import * as Queueview from "./queueview.ts";
import * as Ranking from "./ranking.ts";
import { h, plain } from "./view.ts";
import * as Rows from "./rows.ts";
import * as Bar from "./viewbar.ts";
import { ACT_ICONS, icon, QUEUE_ICONS } from "./icons.ts";
import { batteries, contextUse, label } from "./limits.ts";
import type * as Week from "./week.js";
import * as Finding from "./finding.ts";
import { connShown, mark, paneRefusal, silent, staleHosts, stateShown, turnRuns } from "./sessions.ts";
import { dollarsExplained, givenBack, HOURS_UI, unheard } from "./hours.ts";
import * as Start from "./start.ts";
import { choiceOf, repicked } from "./goeson.ts";
import { inkOf, pickRow, profileList, projectList } from "./startview.ts";
import * as Box from "./box.ts";
import * as Sent from "./sent.ts";
import { runsBlock } from "./runs.ts";
import * as Insert from "./insert.ts";
import * as Place from "./place.ts";
import { homeShown, homeView } from "./home.ts";
import * as Layout from "./layout.ts";
import * as Holding from "./holding.ts";
import * as Opening from "./opening.ts";
import * as Pages from "./pages.ts";
import * as Keys from "./keys.ts";
import * as Links from "./links.ts";
import * as Phone from "./phone.ts";
import * as Events from "./events.ts";
import { fitted as fittedIn, isStep, percent, scaledAbout, sizeOf, stepped } from "./zoom.ts";
import { mount } from "./mount.ts";
import { ago as agoAt } from "./times.ts";
import { type Shown, type Whole, freshened, freshDraws, lacks, letGo, merged, NOT_READ, overtaken, overtakenClose, readingRetry, settledBy, shownOf, unreadHost, vid, visitedAt, withNumbers } from "./reading.ts";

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
  const stream = { readyState: EventSource.CONNECTING as number, onopen: null, onerror: null, onmessage: null };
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
// What names the unit in every context its session goes on in: its address, and what this browser keeps of it, are by that.
const lasting = (U) => { const u = U && (Hosts.named(read.units, U) ?? unit(U)); return u ? Hosts.lasting(u) : U; };
const viewOf = (U, mid) => vid(lasting(U), mid);
const toHost = (host, url) => Hosts.toHost(net(), host, url);
const hosted = (host, u) => Hosts.hosted(net(), host, u);
const outgoing = (body) => Hosts.outgoing(net(), body);
// The hosts that do not answer, each with when it was last read (null where it never was), by the last reads, and
// whether it is there but too slow to answer, which the relay tells from a host that is gone.
const unanswered = () => (read.hosts ?? []).filter((h) => h.unreachable);
const hostReadAt = (host) => (host === home ? ownRead : peerReads.get(host))?.read_at ?? null;
// Those the tab says so of: a peer it has not read yet is on its way for PEER_WAIT, and only then counts as not answering.
const PEER_WAIT = 1500;
const late = new Set();
const silentHosts = () => unanswered().filter((h) => peerReads.has(h.host) || late.has(h.host));

let ws = null;
let codeDue = false; // a tab that runs other code than the hub serves now; read by mayReloadTab, which a change the hub answers while the tab first reads it calls
let read: Whole = { units: [], usage: [], hosts: [], queue: {}, life: { items: [], failed: [] }, tracked: { items: [], failed: [] }, judged: {}, judgedFailed: [], ranking: null, killsMissed: [] }; // the hub's last index (/api/hub), every account's units in it
let ownRead = null; // this hub's own part of it, as /api/hub answered it, the numbers told since laid over it
const details = new Map(); // /api/u/<key> of each unit the tab lays out: its pages and members, which the index leaves out
let state: Pick<Shown, "units" | "members"> = { units: [], members: [] }; // those answers as the tab shows them: the shown accounts', with the user's changes
// The unit you are in, by its session, so a reorder of the rail never moves you; null on the homepage. The tab's address
// names it (record), and puts you there (Opening.starts).
const kept = history.state as Phone.Step | null, waitingAsked = Links.listAsked(location.hash), weekAsked = Links.drainAsked(location.hash);
let { asked, current: startsIn } = Opening.starts(location.pathname, kept, localStorage.getItem("hub:current"));
let current = startsIn;
let goneUnit = null; // the unit that went while you were in it, which left you on the homepage
// The accounts hidden from the rail, by their directories: this browser profile's alone. An account the hub comes to know
// later shows until it is hidden.
const hiddenAccounts = new Set<string>(JSON.parse(localStorage.getItem("hub:accounts:hidden") || "[]"));
let over = (localStorage.getItem("hub:over") ?? "") as Pages.Over;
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

// A change made here waits on the hub. It stays laid over every state read until a read that began after
// the hub answered it (`read_at >= at`), which holds it already. One the hub never got is sent again once the hub is
// back; one it refused goes with the next read. Laid over many times, it is given the one moment it was made at.
const pending = new Set<any>();
function local(change, what, body, then = null) {
  const at = now(), p = { change: (s) => change(s, at), what, body, then, answered: null, at: null, refused: false, unsent: false };
  pending.add(p);
  p.change(state);
  renumber(state);
  send(p);
  return p;
}
function keepChange(U, at, change) {
  if (typeof at !== "number") return;
  pending.add({ change, what: "", body: { unit: U }, then: null, answered: performance.now(), at, refused: false, unsent: false });
  derive();
  render();
}
// What this browser's hub tabs ask of a peer goes one request at a time of each `kind`: a "read", which the relay gives up
// within seconds, a "change" or a "page", which it waits on for minutes. A browser opens at most six connections to one
// HTTP/1.1 origin, for all its tabs, and those a peer that answers none holds are lost to this host: three, which leaves
// this host three, the event streams going elsewhere (container-hub-streams.js). A page on an insecure origin has no locks,
// and each tab there waits on its own.
const lanes = new Map();
function alone(kind, host, act) {
  if (!host || host === home) return act();
  const lane = `hub:${kind}:${host}`;
  if (navigator.locks) return navigator.locks.request(lane, act);
  const turn = (lanes.get(lane) ?? Promise.resolve()).then(act);
  lanes.set(lane, turn.catch(() => {}));
  return turn;
}
const ask = (host, url, how?) => alone(how ? "change" : "read", host, () => fetch(url, how));
// What a host's hub answers to a read; null where it does not, or where the read's turn comes once it is not `wanted`.
const readFrom = (host, path, wanted = () => true) => alone("read", host, () => (wanted() ? fetch(base(host) + path) : null))
  .then((r) => (r?.ok ? r.json() : null)).catch(() => null);
// One after another to each host: a hub takes each request on a thread of its own, so a close and the reopen right after
// it sent at once could land the other way round, and the hub would keep the page closed.
const turns = new Map(); // host -> the last request in turn there
let sending: Promise<unknown> = Promise.resolve(); // the last to every host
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
      const got = await r.json().catch(() => ({}));
      p.refused = !r.ok;
      if (!r.ok) note(`the hub refused ${p.what} (${r.status})`);
      else if (p.then) p.then(got);
      p.at = typeof got.at === "number" ? got.at : null;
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
  const idx = peer ? peerReads.get(peer) : ownRead;
  const answered = [...pending].filter((p) => settledBy(p, peer, idx, started));
  for (const p of answered) again.add(p.body.unit);
  merge();
  if (peer) draw();
  const held = await hold(peer, again);
  if (!held.ok) return { newer: r.next }; // for who asked; awaited here, it would wait on this read
  for (const p of answered) pending.delete(p);
  Q.marking = Queue.stillMarking(Q.marking, peer ?? home, started);
  const needDerive = held.changed || answered.length > 0;
  if (needDerive) derive();
  if (peer && !(idx?.stale && idx.stale.at == null)) settled.add(peer);
  for (const k of Object.keys(localStorage)) {
    const [, kind, U] = k.match(/^hub:(panes|draft):(.*)$/s) ?? [];
    // a host that does not answer, or has not yet, keeps what was kept of its units
    if (kind && !read.units.some((u) => u.unit === U || Hosts.lasting(u) === U) && !(read.hosts ?? []).some((h) => h.host === hostOf(U) && unreadHost(h))) localStorage.removeItem(k);
  }
  if (peer) { if (needDerive || !begun) draw(); }
  else {
    if (ws) begin(); // the tab's first read found the hub restarting: it starts on the first that answers
    // what a host that does not answer shows is this hub's to say, from what it keeps and copied of it
    for (const { host } of unanswered()) if (peerReads.has(host)) refresh([], host);
    fill();
  }
  return true;
}
const settled = new Set<string>(); // the peers read whole once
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
const peerHeard = new Map<string, number>(); // host -> last relay timestamp (heard_at) when the peer answered
function heardPeer(host, at) {
  if (!host || typeof at !== "number" || at <= (peerHeard.get(host) ?? -Infinity)) return;
  peerHeard.set(host, at);
  for (const on of inLane.values()) if (on.host === host && on.waited && at > on.before) on.leave();
}
async function peerIndex(host) {
  const since = tellings;
  try {
    const r = await ask(host, `${base(host)}/api/hub`), got = await r.json();
    if (r.ok) heardPeer(host, got.heard_at);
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
const freshTold = new Map();
let tellings = 0;
const withTold = (stream, index, since) => {
  if (index.unreachable) return index;
  let out = told.get(stream)?.at > since ? withNumbers(index, told.get(stream).ev) : index;
  if (freshTold.get(stream)?.at > since) out = freshened(out, freshTold.get(stream).ev);
  return out;
};
function layOver(stream, ev) {
  const index = stream === null ? ownRead : peerReads.get(stream);
  if (ev.type === "numbers") told.set(stream, { ev, at: ++tellings });
  else for (const p of overtaken(pending, ev.unit, index)) pending.delete(p);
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
const readingUnits = new Set<string>(); // units whose host answered 503 reading, retried once fresh or disk arrives
function detail(U) {
  if (asks.get(U)?.done) return asks.get(U).done;
  const mine = { at: ++turn, done: null };
  asks.set(U, mine);
  return mine.done = (async () => {
    try {
      const r = await ask(hostOf(U), `${base(hostOf(U))}/api/u/${encodeURIComponent(keyOf(U))}`);
      if (r.ok) { readingUnits.delete(U); details.set(U, hosted(hostOf(U), await r.json())); }
      else if (r.status === 404) { readingUnits.delete(U); details.delete(U); } // gone since the index was read
      else if (r.status === 503) { readingUnits.add(U); asks.delete(U); }
    } catch {} // the hub is down: held as it was, and read again once it is back
    mine.done = null;
  })();
}
const due = (U, again = new Set()) => lacks(unit(U), details.get(U), { asked: asks.get(U)?.at, indexed: readers.get(peerOf(U)).indexed, named: again.has(U) });
async function bring(U, again?) {
  await asks.get(U)?.done;
  if (due(U, again)) await detail(U);
}
const laidOutOf = (peer) => laidOut().map((u) => u.unit).filter((U) => peerOf(U) === peer).sort((a, b) => +(b === current) - +(a === current));

// The details a read of a host waits for; those reading.ts names are let go. A peer's are all that are due,
// one after another (alone), the unit you are in first and drawn at once, the rest drawn together when the read ends
// or yields to a newer one. False where a newer read of the peer cut it short, which is told what this one left.
async function hold(peer, again) {
  const r = readers.get(peer), mine = laidOutOf(peer), wanted = mine.filter((U) => due(U, again));
  for (const U of letGo([...details.keys()].filter((U) => peerOf(U) === peer), mine, read.units, hiddenAccounts)) details.delete(U);
  if (!peer) {
    const pick = wanted.filter((U) => U === current || again.has(U));
    if (pick.length) await Promise.all(pick.map((U) => bring(U, again)));
    return { ok: true, changed: pick.length > 0 };
  }
  let dirty = false;
  while (wanted.length) {
    const U = wanted.shift();
    await bring(U, again);
    if (U === current) { derive(); draw(); dirty = false; }
    else dirty = true;
    if (r.next && wanted.length) {
      if (dirty) { derive(); draw(); }
      for (const left of wanted) if (again.has(left)) r.again.add(left);
      return { ok: false, changed: false }; // each read brings one, however fast its events come
    }
  }
  return { ok: true, changed: dirty };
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
  follow();
  if (read.units.some((u) => u.unit === foundUnit)) foundUnit = null; // a unit now, resumed or a page opened in it
  state = shownOf(read, details, { hidden: hiddenAccounts, sought: foundUnit });
  for (const p of pending) p.change(state);
  renumber(state);
  // a turn record written in the unit you are in is one you see as it lands; unvisited, it would number the unit 1
  if (unit(current)?.needs_you?.unseen && !unit(current).unreachable) visit(current);
  // the unit you are in gone (its tree retired, its pages deleted, its account hidden): the homepage
  // but not while a session sought is about to take its place, or its host has not been read yet
  if (begun && current && !unit(current) && !unit(foundUnit) && !(read.hosts ?? []).some((h) => h.host === hostOf(current) && h.stale && h.stale.at == null)) { // before, begin() says why
    goneUnit = current;
    record("replaceState", { ...step(), unit: null });
    enter(null);
  }
}

// A session gone on in another context has its unit under another key: you stay in it, its box with your words and its pages as they stand.
// So does a tab that starts at one by its address, or by the unit it was last in.
function follow() {
  const units = [...read.units, ...(details.has(foundUnit) ? [details.get(foundUnit)] : [])], now = (U) => (U && Hosts.named(units, U)?.unit) ?? U;
  for (const [U, held] of [...details]) if (now(U) !== U && !details.has(now(U))) details.set(now(U), { ...held, unit: now(U), digest: null }); // till it is read
  for (const [U, view] of [...sessionPages]) {
    const to = now(U);
    if (to === U) continue;
    sessionPages.delete(U);
    if (sessionPages.has(to)) view.element.remove();
    else sessionPages.set(to, Object.assign(view, { params: { ...view.params, group: to } }));
  }
  for (const [U, box] of [...boxes]) {
    const to = now(U);
    if (to === U) continue;
    boxes.delete(U);
    if (boxes.has(to)) syncDraft(boxes.get(to));
    else boxes.set(to, Object.assign(box, { unit: to }));
  }
  for (const [id, words] of [...Q.drafts]) {
    const [host, item] = id.split("\u0000"), at = item.lastIndexOf("/"), U = keyIn(host, item.slice(0, at)), to = now(U);
    if (to !== U && Q.drafts.delete(id)) Q.drafts.set(`${host}\u0000${keyOf(to)}${item.slice(at)}`, words);
  }
  if (paged) paged = { ...paged, unit: now(paged.unit) };
  if (handed) handed.unit = now(handed.unit);
  foundUnit = now(foundUnit);
  const left = current;
  current = now(current);
  if (!begun) return void (asked = now(asked));
  if (current && now(history.state?.unit) === current && history.state.unit !== lasting(current)) {
    localStorage.setItem("hub:current", lasting(current));
    record("replaceState");
  }
  if (current !== left) loadShown();
}

// Every account the hub knows: those the statusline has numbers of, and those a unit's session runs under.
const accounts = () => [...new Set([...(read.usage ?? []).map((a) => a.account), ...read.units.map((u) => u.account).filter(Boolean)])].sort();
function toggleAccount(account) {
  if (!hiddenAccounts.delete(account)) hiddenAccounts.add(account);
  localStorage.setItem("hub:accounts:hidden", JSON.stringify([...hiddenAccounts]));
  derive();
  apply();
  readHeld(); // what changed in its units meanwhile, which no read asks for while it is hidden
}
const readHeld = () => { for (const peer of new Set(laidOut().filter((u) => due(u.unit)).map((u) => peerOf(u.unit)))) peer ? refresh([], peer) : fill(); };

// A dismissal or a pin made here moves its unit before the hub answers.
const renumber = (s) => { s.units = Rail.ordered(s.units, railView); rehold(s.units); };
// This browser profile's own.
let railView = Rail.viewFrom(localStorage.getItem("hub:rail-view"));
function setView(change) {
  railView = { ...railView, ...change };
  localStorage.setItem("hub:rail-view", JSON.stringify(railView));
  renumber(state);
  apply();
}

const unit = (key) => state.units.find((u) => u.unit === key);
const numbered = () => state.units.filter((u) => u.number);
const titleOf = (m) => Pages.pageTitle(net(), state.units, m);

// ---- the layout, rebuilt from the state

let held = new Set<string>(); // the units whose details and pages the tab holds (holding.ts)
function rehold(units) {
  const now = (U) => Hosts.named(units, U)?.unit ?? U; // a session may have gone on in another context since
  held = Holding.held(units, current, new Set([...held].map(now)), (U) => [...document.querySelectorAll("iframe")].some((iframe) => {
    const of = framed.get(iframe)?.params.group;
    return of && now(of) === U && holdsYours(iframe, U);
  }));
}
const laidOut = () => Layout.laidOut(state.units, held);
// The board floats over everything when it is open. The user's arrangement of a unit is kept in localStorage at every change.
const stored = (U) => { try { return JSON.parse(localStorage.getItem(`hub:panes:${lasting(U)}`)); } catch { return null; } };
function keep() {
  const doc = ws.getDocument();
  for (const u of laidOut()) {
    const kept = Layout.arrangementIn(doc, u.unit);
    if (kept) localStorage.setItem(`hub:panes:${lasting(u.unit)}`, JSON.stringify(kept));
  }
}
function spec(before, select) {
  const { tree, views } = Layout.layoutOf({ units: state.units, members: state.members, held, net: net(), before: Layout.followed(before, (U) => Hosts.named(read.units, U)?.unit ?? U), stored, select });
  const toSpec = (n) => (n.kind === "split" ? L.split(n.axis, n.children.map(toSpec), { id: n.id, weights: n.weights })
    : L.panel({ id: n.id, selected: Math.max(0, n.views.indexOf(n.selected)) }, ...n.views.map((v) => { const { type, ...of } = views.get(v); return L.view(type, of); })));
  return tree && toSpec(tree);
}
const unitAt = (id) => Layout.unitAt(ws.getDocument(), id);

// Trellis moves the keyboard into a panel a frame after it is asked to, whatever took the keyboard meanwhile. Here what took it
// outside the workspace keeps it, since nothing in an inert element takes the focus. `taken` tells an element gone back to,
// which had the keyboard all along, from one left behind.
let taken = false;
function focusPanel(id) {
  const work = $("app"), from = document.activeElement;
  taken = false;
  requestAnimationFrame(() => {
    const at = document.activeElement;
    work.inert = at !== document.body && !work.contains(at) && (taken || at !== from);
  });
  ws.focus(id);
  requestAnimationFrame(() => { work.inert = false; });
}
function takeKeyboard(element) {
  taken = true;
  element.focus();
}
addEventListener("pointerdown", () => { taken = true; }, true);

// ---- the camera: the unit you are in, framed whole

let unitFramed = null; // what the camera framed for the unit last, to tell it from a framing of the user's
// The panels the keys may send the keyboard to: one showing a page on another origin is left to a click, since the
// hub's keys do not reach into it, and could not take the keyboard back out.
const reachable = (U) => Layout.panelsOf(ws.getDocument(), U).filter((p) => ws.view(p.selected)?.params.url.startsWith("/")).map((p) => p.id);
// The unit you are in has nothing open beside its session page, so the workspace would show another unit's pages.
const starting = () => !begun && !!peerOf(current); // the tab waits for the peer whose unit it starts in (begin)
const bare = () => !!unit(current) && !Layout.nodeOf(ws.getDocument(), current);
function frameCurrent() {
  const n = current && Layout.nodeOf(ws.getDocument(), current);
  if (!n) return false;
  ws.navigation.frame([n.id]);
  unitFramed = ws.navigation.framed;
  return true;
}

// The keyboard into the unit you went to: to the panel it was in where that is one of the unit's, else to the unit's
// first, else, with none open, to its session page.
function focusIn(U) {
  if (phone()) return; // the workspace is out of sight, and a session page focused would put nothing in sight
  const panels = reachable(U);
  const was = ws.getSnapshot().focusedPanel;
  if (panels.length) focusPanel(panels.includes(was) ? was : panels[0]);
  else if (!SIDES.session.classList.contains("folded")) focusSession();
}

// The keyboard to the pane left or right of the one that has it, by where the unit's panes sit on the workspace; the
// session sidebar is left of them all. Trellis's focus moves the camera only to a pane out of sight.
function focusPane(step) {
  if (!unit(current)) return note("go into an orchestrator first (ctrl+alt+1…9)");
  restore(); // as tmux unzooms on a move to another pane
  const panes = reachable(current).map((id) => ({ id, r: panelElement(id)?.getBoundingClientRect() })).filter((p) => p.r);
  const next = Layout.paneBeside(panes, sessionHasKeyboard() ? null : ws.getSnapshot().focusedPanel, step);
  if (next) focusPanel(next);
  else if (step < 0) focusSession();
  else if (!panes.length) note(`nothing of ${unit(current).title} is open beside its session page`);
}
const panelElement = (id) => document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(id)}"]`);

// The board over the tab: one handed to the hub, else the tree's of the unit you are in, and on the homepage the
// first a unit has. A unit in no tracker has none. Its view's id is its address, so another tree's board loads anew.
const boardOf = () => handed?.url ?? (current ? unit(current)?.board : state.units.find((u) => u.board)?.board) ?? null;
const floats = () => Pages.floats(over, boardOf());
// The unit whose tickets the board marks: the one you are in, else the one it was handed from, where it is that
// unit's tree's board.
const boardUnit = () => [current, handed?.unit].map(unit).find((u) => u?.board && u.board === boardOf()) ?? null;

// Rebuild the workspace from the state. The framing survives: the unit you are in stays framed whole, panes it gains
// or loses included; anything else keeps the panels it framed.
let applying = false;
let rebuilding = false; // the workspace tells of every page it mounts and every badge set: the tab is drawn once, at the end
function batch(fn: () => void) {
  const was = rebuilding;
  rebuilding = true;
  try { fn(); } finally { rebuilding = was; }
  if (!was) render();
}
let lastLayoutDoc = null;
let lastLayoutSig = "";
function apply({ select }: { select?: string } = {}) {
  const before = ws.getDocument();
  const top = floats();
  const sig = Layout.layoutSignature({ units: state.units, members: state.members, held, net: net(), top: top ? { over, ...top } : null });
  if (!select && before === lastLayoutDoc && sig === lastLayoutSig) return render();
  // a unit alone in the layout framed whole reads as no framing at all; a unit with nothing open had no framing, and
  // gets one with its first pane
  const onUnit = current && (ws.navigation.framed === unitFramed || !Layout.nodeOf(before, current));
  const wasFramed = ws.navigation.framed;
  const float = before.floating.find((f) => f.panel.id === "board-panel");
  if (float) boardRect = float.rect;
  const s = spec(before, select);
  const floating = top
    ? [{ panel: L.panel({ id: "board-panel" }, L.view(over, { id: top.id, title: over, params: { url: top.url, kind: over } })),
         rect: boardRect, layer: "overlay" }]
    : [];
  const doc = createDocument(s, { floating });
  // News that leaves the layout as it is (most of it: a turn ending in some unit, a session going busy) builds
  // nothing anew: a new document would reframe the camera and lay every page out again, under the user's hands.
  const layout = (d) => JSON.stringify([d.root, d.floating, d.hidden, d.views]);
  if (layout(doc) === layout(before)) {
    lastLayoutDoc = before;
    lastLayoutSig = sig;
    return render();
  }
  doc.navigation = { ...before.navigation };
  // a page with the keyboard leaving the layout would take the keyboard out of the tab, where no focus() reaches it
  const active = document.activeElement?.closest?.("[data-trellis-content]")?.dataset.trellisContent;
  if (active && !doc.views[active]) document.activeElement.blur();
  for (const [id, v] of Object.entries<any>(before.views)) if (!doc.views[id] && v.params.group && !held.has(v.params.group)) keepPlace(id);
  // the camera still frames what it framed before, which may be a unit you just left; that is no move of yours
  batch(() => {
    applying = true;
    try { ws.setDocument(doc, { animate: false }); } finally { applying = false; }
    // The panel the camera framed went with the page closed in it, one trellis framed on its own (a click on a panel
    // too small to use): trellis frames the whole layout then, every unit's pages, while you are still in yours.
    const lost = !!wasFramed && !ws.navigation.framed;
    keep();
    labelTabs();
    for (const v of ws.views()) { // a new document drops the tabs' badges
      const z = figures.has(v.id) ? figures.get(v.id).scale() : zooms[v.params.url];
      ws.view(v.id)?.setBadge(z ? percent(z) : null);
    }
    if (leftMaximized()) restore();
    else if (onUnit || (current && lost)) frameCurrent();
    lastLayoutDoc = ws.getDocument();
    lastLayoutSig = sig;
  });
}

function frameUnit(U) {
  const known = Hosts.named(state.units, U);
  if (!known) return note(`no orchestrator ${U}`);
  U = known.unit;
  batch(() => {
    enter(U);
    if (!phone()) frameCurrent();
  });
  if (phone()) return showScreen("session");
  const was = rebuilding;
  rebuilding = true;
  try { focusIn(U); } finally { rebuilding = was; }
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

// The steps of the browser's history, each with the address of the unit it was in. At phone width a screen is a step too
// (showScreen); a step already at the unit, as one the browser went back to is, is not taken again.
const step = (): Phone.Step => ({ screen, unit: lasting(current), page: paged, queue: phone() && Q.open });
const record = (how: "pushState" | "replaceState", to = step()) => history[how](to, "", Hosts.addressOf(to.unit));

function enter(U) {
  if (U === current) return;
  readingFound = null;
  for (const s of starts.values()) if (s.frame) s.frame = false;
  begun = true; // before the tab could start in a peer's unit (begin)
  restore(false); // whoever moves you frames where you go
  handed = null; // the board follows you to the unit's own tree
  if (current && unit(current)) { visit(current); been.add(lasting(current)); }
  current = U;
  if (!phone() && history.state?.unit !== lasting(U)) record("pushState");
  if (U) localStorage.setItem("hub:current", lasting(U));
  else localStorage.removeItem("hub:current");
  if (foundUnit && foundUnit !== U) { foundUnit = null; derive(); } // a session no unit holds leaves the tab with you
  if (U) visit(U);
  rehold(state.units);
  loadShown();
  // the keyboard goes into the unit's pages once they are read, unless you moved it meanwhile: a late answer moves nothing
  const at = acted;
  const lacks = U && (!details.has(U) || due(U));
  if (lacks || (U && filling)) // read, they may still wait to be drawn (fill)
    (lacks && peerOf(U) ? refresh([], hostOf(U)) : bring(U)).then(() => { derive(); apply(); if (current === U && acted === at) focusIn(U); });
  apply(); // other units are held now, and an open board is the new unit's tree's
  readHeld();
}

function nextNewUnit() {
  const next = Rail.oldestNews(state.units, current);
  if (!next) return note("nothing new for any other orchestrator");
  frameUnit(next.unit);
}

// Setting aside and pinning (aside.ts, pins.ts): what is decided there, done.
let asideArmed = null;
const doAside = (what) => {
  if (what.note) return note(what.note);
  if (what.aside) return setAside(what.aside, true);
  if (what.back) return setAside(what.back, false);
  // refused, it goes among the ended, where its row offers the resume again
  if (what.resume) return paneKey(async (box) => { if (await resumeIn(box) === false) setAside(what.resume, false); }, what.resume);
  if (what.close) return forceAside(what.close);
  setListed(what.list, what.listed);
};
const toggleAside = () => doAside(Aside.asideKey(state.units, current, asideArmed, performance.now()));
const toggleListed = () => doAside(Aside.listKey(state.units, current));
function setAside(U, aside) {
  const title = unit(U)?.title ?? U;
  asideArmed = null;
  local((s) => { const u = s.units.find((x) => x.unit === U); if (u) Object.assign(u, { dismissed: aside, unlisted: false }, aside && { pinned: null }); },
    aside ? "dismiss" : "recall", { unit: U }, aside && ((a) => asideSaid(U, title, a)));
  apply();
  if (!aside) note(`${title} back`);
}
function markRead(U) {
  local((s) => { const u = s.units.find((x) => x.unit === U); if (u) u.killed = null; }, "mark-read", { unit: U });
  render();
}
async function forceAside(U) {
  asideArmed = null;
  asideSaid(U, unit(U)?.title ?? U, await post(hostOf(U), "/api/dismiss", { unit: U, force: true }), true);
}
function asideSaid(U, title, answer, forced = false) {
  if (answer.closed?.length) keepChange(U, answer.at, (s) => { const u = s.units.find((x) => x.unit === U); if (u) Object.assign(u, { state: "ended", panes: [], pane: null }); });
  const said = Aside.asideSaid(title, answer, forced), box = boxes.get(U);
  if (said.armed) asideArmed = { unit: U, until: performance.now() + CONFIRM_MS };
  note(said.note);
  if (box && said.over) tell(box, said.over.text, said.over.refused, said.armed ? CONFIRM_MS : undefined);
}
// The row taken off the list stays in its place for PUT_BACK_MS, faded, with the way back on it; after that the search still finds the
// session, and its row there still puts it back.
const PUT_BACK_MS = 8000;
const leaving = new Map(); // the units whose rows are still in place -> the timer that ends it
function setListed(U, listed) {
  const { title } = unit(U);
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

function doPin({ note: said, posts = [], change }: Pins.Pinned) {
  posts.forEach(({ what, ...body }, i) => local(i ? () => {} : (s) => change(s.units), what, body));
  if (posts.length) apply();
  note(said);
}
// ctrl+alt+p arms the next ctrl+alt+digit.
let pinning = false;
function armPin() {
  if (!current) return note("you are in no orchestrator");
  pinning = true;
  note(`pin ${unit(current)?.title ?? current} to: ctrl+alt+1…5; ctrl+alt+0 unpins`);
}
const pinKey = (n) => doPin(Pins.pinKey(state.units, current, n, now()));

function toggleBoard() {
  handed = null;
  if (over !== "board" && !boardOf()) return note(current ? `${unit(current)?.title ?? current} is in no tracker, so it has no board` : "no orchestrator here has a board");
  showOver(over === "board" ? "" : "board");
}
const toggleLandscape = () => (phone() ? openOnPhone(current, Pages.LANDSCAPE, "landscape") : showOver(over === "landscape" ? "" : "landscape"));
// What a subscription's week went into, at the one pressed, or at the one it was at last. The page in the tab's frame hears of another picked (storage).
function openDrain(budget = localStorage.getItem("drain:budget")) {
  if (!drain.state) return note(`nothing is known of the drain: ${drain.failed}`);
  if (!phone() && over === "drain" && localStorage.getItem("drain:budget") === budget) return showOver("");
  showWeek(budget);
}
function showWeek(budget: string | null) {
  if (budget) localStorage.setItem("drain:budget", budget);
  if (phone()) openOnPhone(current, Pages.DRAIN, "the drain");
  else showOver("drain");
}

// focus is false for a board an agent handed in, which never takes the keyboard from what you are typing
function showOver(what: Pages.Over, focus = true) {
  if (what && !over) boardRect = BOARD_WHOLE;
  over = what;
  localStorage.setItem("hub:over", over);
  boardScrolled = null;
  apply();
  const top = floats();
  if (focus && top) focusPanel(top.id);
}

// The unit's tickets marked on the board, and the first of them that shows scrolled into view: once each time the
// board opens or you go to another unit, not when the board re-renders under you. The board's rows carry their
// ticket's slug (details.ticket[data-slug]).
const BOARD_MARKS = ".ticket[data-hub-unit] > summary { box-shadow: inset 3px 0 0 var(--accent, green); }";
let boardScrolled = null;
function markBoard() {
  const url = boardOf();
  const doc = url && ws.view(Pages.boardId(url))?.element.querySelector("iframe")?.contentDocument;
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
const ownOpens = new Map(); // view id -> this tab's last opening of it, as `pending` holds it
function userOpen(a, U) {
  // a key the user pressed may open a tab, as a click may
  if (a.tab) return openAsTab(a.url);
  U = U ?? current ?? unit(a.group)?.unit ?? numbered()[0]?.unit ?? "loose";
  const id = viewOf(U, a.mid ?? a.id);
  ownOpens.set(id, local((s, at) => {
    const m = s.members.find((x) => x.id === id);
    if (m) Object.assign(m, { closed: false, at, by: "user" });
    else s.members.push({ id, mid: a.mid ?? a.id, url: a.url, group: U, ticket: a.ticket, kind: a.kind, lane: a.lane, title: a.title, first: at, at, by: "user", closed: false });
  }, "open", { unit: U, target: a.url, title: a.title, by: "user" }));
  apply({ select: id });
  if (U !== current) frameUnit(U);
  focusPanel(id);
}

// ---- links and keys inside the pages

// A link clicked in a page: the hub puts it in the page's unit, as `container-hub open` would, but for another session's
// session page, which takes the tab to that session's unit, once the tab has read it. A page on another origin
// that refuses to be framed opens as a browser tab instead: at once where a unit lists it so, else once the hub has
// asked it, which the browser counts as part of the click for a few seconds only; past those, the tab says to click again.
// A link tapped on the phone opens there alone: its page joins the unit minimized, and the desk's layout and focus stay.
const refuses = (href) => Links.refuses(state.units, href, location.href);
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
  const within = Links.within(net(), href, U);
  if (within && "waiting" in within) return openQueue();
  if (over === "landscape" && framed.get(win.frameElement)?.params.kind === over) showOver(""); // which would cover what opens
  if (within && "go" in within) return frameUnit(within.go);
  const { host, target } = Links.targetOf(net(), href, U);
  const from = current, askedAt = now();
  // After what the tab sent before it, and before what it sends next, so a page minimized and its link clicked at once
  // stays open. What it sends next waits while the hub asks another origin whether it may be framed.
  inTurn(host, () => ask(host, `${base(host)}/api/open`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...(hostOf(U) === host && { unit: keyOf(U) }), target, by: "user", ...(phone() && { aside: true }) }) })
    // a link to the copy of another host's session page names that host's unit (`host`), as this tab keys it
    .then((r) => r.json()).then((r) => (r.host ? { ...r, unit: keyIn(r.host, r.unit) } : hosted(host, r))).then((r) => {
      if (r.unit && r.id && (r.action === "reopened" || r.action === "added")) {
        for (const p of overtakenClose(pending, r.unit, r.id)) pending.delete(p);
        keepChange(r.unit, r.at, (s) => { const m = s.members.find((x) => x.group === r.unit && x.mid === r.id); if (m) m.closed = false; });
      }
      const does = Links.opened(r, U, phone());
      if (!does) return;
      if ("board" in does) return openBoard(does.board, U);
      if ("go" in does) {
        const when = Links.follows(!!unit(does.go), from, current);
        if (!when) return;
        if (when === "now") return frameUnit(does.go);
        if (!waitForUnit(does.go, { at: r.at ?? askedAt, frame: true, from })) {
          note(`session ${keyOf(does.go).slice(0, 8)} opens once the hub has read it`);
          refresh([], hostOf(does.go)); // what the tab sends next does not wait for it
        }
        return;
      }
      if ("copy" in does) return copy(does.copy, win, el);
      if ("note" in does) return note(does.note);
      if ("over" in does) return refresh([does.of], hostOf(does.of)).then(() => {
        const m = state.members.find((x) => x.group === does.of && x.mid === does.over);
        openOnPhone(does.of, m?.url ?? under(host, target), m ? titleOf(m) : target);
      });
      if (!openAsTab(href)) note(`${href} refuses to be framed, and the browser held back its tab; click it again`);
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
  showOver("board", focus);
}

const tabUrl = (href, host) => Links.inTab(net(), href, host);

// A page on its own, where the browser's zoom, save and print act on it rather than on the hub tab. An image its page holds
// in itself opens from a copy, since a browser opens no tab at a data: address.
const openInTab = (url, host = home) => (url.startsWith("data:")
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
    $("keys-more").replaceChildren(...(cost ? [mount(dollarsExplained(cost))] : []));
  }
  $("keys").open = !$("keys").open;
}
const framedKeys = () => Keys.pageKeys(focusedPage()?.element.querySelector("iframe")?.contentDocument?.getElementById("page-keys")?.textContent).map((k) => mount(k));
$("framed-keys").before(...Keys.keyCard().map((k) => mount(k)));
// What each press is named by, without what else it carries: an act missing below is an error of the type check's.
type NameOf<Do> = Exclude<Do extends unknown ? keyof Do : never, "listed" | "letter" | "quadrant" | "until" | "stop">;
const KEY_ACTS: Record<Keys.Act, () => unknown> = {
  armPin, enterSections, toggleViewPanel, startSearch, nextUnit: () => stepUnit(1), previousUnit: () => stepUnit(-1), nextNewUnit, toggleAside, toggleListed,
  paneLeft: () => focusPane(-1), paneRight: () => focusPane(1), toggleSession, toggleQuestions, toNewestTurn, focusBox, jump: () => paneKey(jumpTo),
  closePanes: () => paneKey(closePanes), toggleMaximize: () => toggleMaximize(), previousTab: () => cycleTab(-1), nextTab: () => cycleTab(1),
  scheme() { if (SIDES.rail.classList.contains("folded")) toggleRail(); $("scheme").click(); },
  closeFocused, restoreLast, openFocusedInTab, turnHours, toggleQueue: () => toggleQueue(), openStarter: () => openStarter(), toggleProfiles, toggleBoard, toggleLandscape, toggleDrain: () => openDrain(), toggleRail: () => toggleRail(),
};

let acted = 0; // keys pressed and clicks made in the tab, its pages' keys included (wire): what the tab does on its own waits on none
addEventListener("pointerdown", () => acted++, true);
// When a key, a click or the wheel was last used in the tab or a page in it. Not a `scroll`, which a page also does by itself, as it follows a turn.
let touchedAt = performance.now();
let reloadTimer: ReturnType<typeof setTimeout>;
const hearTouches = (win) => ["keydown", "pointerdown", "wheel"].forEach((type) => win.addEventListener(type, () => { touchedAt = performance.now(); }, { capture: true, passive: true }));
hearTouches(window);
function onKey(e) {
  acted++;
  document.body.classList.toggle("keys-held", e.ctrlKey && e.altKey);
  // Enter held on a button of the hub's presses it once: its repeats would confirm what the first asked about
  if (e.repeat && e.key === "Enter" && e.target.closest?.(e.view === window ? "button, a.nav" : ".hub-place button")) e.preventDefault();
  const { does, unlooks, ...then } = Keys.pressed(e, pinning);
  pinning = then.pinning;
  if (unlooks) unlook();
  if (!does) return false;
  if ("act" in does) KEY_ACTS[does.act]();
  else if ("zoom" in does) zoomFocused(does.zoom);
  else if ("pin" in does) pinKey(does.pin);
  else if ("home" in does) goHome();
  else if ("card" in does) toggleKeys();
  else if ("unit" in does) {
    const to = Keys.numberedAs(state.units, does.unit);
    "go" in to ? frameUnit(to.go) : note(to.note);
  }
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

// Closing a page minimizes it: it stays a member, listed in its session page, and comes back from its line there,
// by ctrl+alt+shift+w, or when an agent opens it again. The layout loses it at once, and focus goes to the panel of
// its unit nearest it, so the next ctrl+alt+w has something to minimize, or with none left to the unit's session page.
function close(id) {
  const view = ws.view(id);
  if (!view) return;
  if (view.params.kind === over) return showOver("");
  const el = document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(view.panelId)}"]`);
  const r = el?.getBoundingClientRect();
  const member = state.members.find((x) => x.id === id);
  if (member) local((s, at) => { const m = s.members.find((x) => x.id === id); if (m) Object.assign(m, { closed: true, closed_at: at }); }, "close", { unit: member.group, id: member.mid });
  apply();
  // another unit's panel taking the keyboard would take the camera, and you with it, into that unit
  const U = view.params.group;
  const near = r && Layout.nearestTo(r, panelsOnScreen().filter((x) => unitAt(x.id) === U));
  if (near) focusPanel(near);
  else if (U === current) focusIn(U);
  note(`minimized ${view.title}`);
}
function closeFocused() {
  if (sessionHasKeyboard()) return note("the session page is no tab; ctrl+alt+s folds its sidebar away");
  const view = focusedPage();
  if (!view) return note("focus a page first (click it, or ctrl+alt+h/l)");
  close(view.id);
}

function restoreLast() {
  const u = unit(current);
  if (!u) return note("go into an orchestrator first (ctrl+alt+1…9)");
  const last = Pages.minimizedLast(state.members, u.unit, (url) => tabbedAt.get(new URL(url, location.href).href));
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
    if (clicked) focusPanel(id);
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

// The tab of what floats carries its key.
function labelTabs() {
  for (const { view, icon } of ws.surfaces()) {
    icon.innerHTML = "";
    const key = Pages.floatKey(view.params.kind);
    if (key) icon.append(Object.assign(document.createElement("span"), { className: "tabkey", textContent: key }));
  }
}

// The previous or next tab of the panel focused last. Trellis has keys for this, but they act only
// while the keyboard is inside the workspace, and a click in a sidebar or a tab switch leaves it.
function cycleTab(step) {
  if (bare() || atHome()) return;
  const to = Layout.tabBeside(ws.getDocument(), ws.getSnapshot().focusedPanel, step);
  if (to) focusPanel(to);
}

// ---- zooming one page, apart from the others: CSS zoom inside the page, remembered per page. Every session page
// takes the session sidebar's zoom instead (sideZooms).

const zooms = JSON.parse(localStorage.getItem("wc:zoom") || "{}");

// The phone takes none of it: a zoom set at the desk is the desk's.
function applyZoom(view) {
  const z = phone() ? 1 : view.params.kind === "session" ? sideZooms.session : zooms[view.params.url] ?? 1;
  try { view.element.querySelector("iframe").contentDocument.documentElement.style.zoom = z === 1 ? "" : String(z); } catch {}
  view.setBadge(z === 1 ? null : percent(z));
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

// The house's scrollbars (house-style/tokens.css), for a page that has none of the house's CSS or an earlier one's.
const QUIET_SCROLLBARS = `@supports selector(::-webkit-scrollbar) {
  * { scrollbar-color: auto !important; }
  ::-webkit-scrollbar { width: 11px; height: 11px; background: none; }
  ::-webkit-scrollbar-track, ::-webkit-scrollbar-corner { background: none; }
  ::-webkit-scrollbar-button { display: none; }
  ::-webkit-scrollbar-thumb { min-height: 2.5rem; min-width: 2.5rem; border: 3px solid transparent; border-radius: 99px; background: color-mix(in srgb, currentColor 28%, transparent) content-box; }
  ::-webkit-scrollbar-thumb:is(:hover, :active) { border-width: 2px; background-color: color-mix(in srgb, currentColor 55%, transparent); }
}`;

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
    tellTurn(view.params.group);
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
const claim = (view) => view.id && ws.getSnapshot().focusedView !== view.id && focusPanel(view.id);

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
  hearPlace(doc);
  if (!blank(iframe)) doc.addEventListener("DOMContentLoaded", () => { putBack(iframe, view); shownOnceDrawn(iframe); });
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
  if (!view.id) doc.addEventListener("pointerdown", () => { taken = true; }, true); // the session page's, outside the workspace
  doc.addEventListener("pointerup", released, true); // a press on the rail let go over the page
  if (HOLDS) iframe.contentWindow.navigation.addEventListener("navigate", (e) => {
    // heard twice where the frame's empty document handed its window, and this listener, to the page
    if (e.navigationType !== "reload" || e.defaultPrevented || reloading.has(iframe) || !uncovered(iframe)) return;
    e.preventDefault();
    reloadHeld(iframe);
  });
}

// ---- a page as you left it, once the tab has let go of its session (holding.ts) and you come back. One that says what a reload would
// lose (reloadWouldLose) keeps the rest itself. Of any other, its folds and where it is scrolled to are put back, and its session is not let
// go of once you typed in it, pressed a control of its own, or changed what it shows by a click or a key, whose effect only the page knows;
// nor is one with a page on another origin you were at, which tells nothing.

interface PlaceKept { folds?: [path: string, open: boolean][]; scrolled?: [path: string, left: number, top: number][]; drawnAt?: number; figure?: { s: number; x: number; y: number } | null }
const places = new Map<string, PlaceKept>(); // by view id
const been = new Set<string>(); // the units you went on from, by their lasting names
const touched = new WeakMap<Document, { scrolled: Set<Element>; folds: Set<HTMLDetailsElement>; yours: boolean }>();
const CONTROLS = "button, label, canvas, video, audio, [role], [tabindex], [onclick]";
function hearPlace(doc) {
  const t = { scrolled: new Set<Element>(), folds: new Set<HTMLDetailsElement>(), yours: false };
  touched.set(doc, t);
  doc.addEventListener("scroll", (e) => t.scrolled.add(e.target === doc ? doc.scrollingElement : e.target), true);
  doc.addEventListener("toggle", (e) => { if (e.target.tagName === "DETAILS") t.folds.add(e.target); }, true);
  doc.addEventListener("input", (e) => { if (e.isTrusted) t.yours = true; }, true);
  doc.addEventListener("click", (e) => { if (e.isTrusted && !e.target.closest?.(LINK) && e.target.closest?.(CONTROLS)) t.yours = true; }, true);
  const changes = new MutationObserver((seen) => { if (seen.some((m) => !(m.target.nodeName === "DETAILS" && m.attributeName === "open"))) t.yours = true; });
  for (const type of ["click", "keydown"]) doc.addEventListener(type, (e) => {
    if (!e.isTrusted || t.yours) return;
    changes.observe(doc, { subtree: true, childList: true, attributes: true, characterData: true });
    setTimeout(() => changes.disconnect()); // what the page does of itself later is not yours
  }, true);
}
function holdsYours(iframe, U) {
  try {
    const { reloadWouldLose, document: doc } = iframe.contentWindow;
    return reloadWouldLose ? !!reloadWouldLose() : !!touched.get(doc)?.yours;
  } catch {
    return been.has(lasting(U));
  }
}
const pathOf = (el) => (el.parentElement ? `${pathOf(el.parentElement)} > :nth-child(${[...el.parentElement.children].indexOf(el) + 1})` : ":root");
function keepPlace(id) {
  if (figures.has(id)) return void places.set(id, { figure: figures.get(id).at() });
  const iframe = ws.view(id)?.element.querySelector("iframe");
  try {
    if (blank(iframe) || iframe.contentWindow.reloadWouldLose) return;
    const { folds, scrolled } = touched.get(iframe.contentDocument), there = (e) => e.isConnected;
    places.set(id, { folds: [...folds].filter(there).map((d) => [pathOf(d), d.open]), scrolled: [...scrolled].filter(there).map((e) => [pathOf(e), e.scrollLeft, e.scrollTop]) });
  } catch {} // a page on another origin
}
// Before the page is first seen, and again once its images are in, unless you did something meanwhile.
function putBack(iframe, view) {
  const kept = places.get(view.id), doc = kept && iframe.contentDocument;
  if (!doc || kept.drawnAt < touchedAt) return;
  kept.drawnAt = performance.now();
  applyZoom(view);
  for (const [path, open] of kept.folds) { const d = doc.querySelector(path); if (d?.tagName === "DETAILS") d.open = open; }
  for (const [path, left, top] of kept.scrolled) doc.querySelector(path)?.scrollTo({ left, top, behavior: "instant" });
}

// ---- a document loading anew under the picture of the one before it. A browser shows an empty frame, or an empty tab,
// from the old document's end until the new one is drawn, so a view transition holds its picture of the tab in front
// meanwhile (container-hub.html styles it, and ends it after a while at the latest).

const HOLDS = "startViewTransition" in document && "navigation" in window;
const HOLDS_TAB = "onpagereveal" in window; // from one document to the next, which Firefox has not
const painted = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
// A new frame is white in either scheme until its page's styles are in, so it stays transparent until the page is drawn;
// but for a page on another origin, which tells of nothing before its last image is in.
const undrawn = (iframe, url) => {
  if (new URL(url, location.href).origin !== location.origin) return;
  iframe.classList.add("undrawn");
  iframe.addEventListener("load", () => blank(iframe) || shownOnceDrawn(iframe));
};
const shownOnceDrawn = (iframe) => painted().then(() => {
  iframe.classList.remove("undrawn");
  tabDrawn();
});
// What of it is in the window: [left, top, right, bottom], null where nothing is.
const partInSight = (el) => {
  const r = el.getBoundingClientRect(), part = [Math.max(r.left, 0), Math.max(r.top, 0), Math.min(r.right, innerWidth), Math.min(r.bottom, innerHeight)];
  return !document.hidden && el.checkVisibility({ visibilityProperty: true }) && part[0] < part[2] && part[1] < part[3] ? part : null;
};
// What lies over a frame, the queue or the board, would stand still with the picture in front of it.
const uncovered = (iframe) => {
  const part = partInSight(iframe), along = (from, to) => [0.05, 0.5, 0.95].map((share) => from + share * (to - from));
  return !!part && along(part[0], part[2]).every((x) => along(part[1], part[3]).every((y) => document.elementFromPoint(x, y) === iframe));
};
const reloading = new Set(); // the frames whose reload is this one's own
let holding: Promise<unknown> = Promise.resolve(); // a document has one view transition at a time
function reloadHeld(iframe) {
  holding = holding.then(async () => {
    const held = document.startViewTransition();
    await held.ready.catch(() => {}); // none for a tab gone out of sight
    if (!iframe.isConnected) return held.skipTransition();
    if (waitsToReload(iframe)) return held.skipTransition(); // typed into while it waited its turn
    const r = iframe.getBoundingClientRect();
    document.documentElement.style.setProperty("--held", `inset(${r.top}px ${innerWidth - r.right}px ${innerHeight - r.bottom}px ${r.left}px)`);
    document.documentElement.style.setProperty("--held-for", "1.5s"); // a page may load for ever; the tab, slower to draw, has longer
    const load = new Promise((done) => iframe.addEventListener("load", done, { once: true }));
    reloading.add(iframe);
    iframe.contentWindow.location.reload();
    await Promise.race([load.then(painted), held.finished]);
    reloading.delete(iframe);
    held.skipTransition();
  }).catch(() => {});
}
// The tab's own, which the head of the page (container-hub.html) was handed as the tab replaced the one before.
function tabDrawn() {
  if (!window.tabHeld || !begun && !starting() || [...loading.keys(), ...document.querySelectorAll("iframe.undrawn")].some(partInSight)) return;
  const held = window.tabHeld;
  window.tabHeld = null;
  painted().then(() => held.skipTransition());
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
  hearTouches(win);
  const G = () => view.params.group;
  const here = () => win.location.href.split("#")[0];
  // Heard on the window, after the document, as the browser would act on the click: a click the page's own script
  // handled stays the page's.
  win.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.altKey) return;
    const a = linkAt(e.target), U = G() ?? current;
    const img = lookable(e.target, a);
    if (img) {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey || e.shiftKey) openInTab(img.currentSrc, hostOf(U));
      else look(img.currentSrc, img.alt, U, win);
      return;
    }
    if (!a) return copyCode(e, win);
    const does = Links.onLink(location.href, { href: a.href, artefact: a.dataset?.artefact, download: a.hasAttribute("download") }, here(), e, phone() ? unit(U)?.pages : null);
    if (!does) return;
    e.preventDefault();
    if ("tab" in does) window.open(tabUrl(does.tab, hostOf(U)), "_blank");
    else if ("over" in does) openOnPhone(U, does.over.url, pageTitle(U, does.over));
    else route(does.route, U, win, e.target.closest(LINK));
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
  alone("read", host, () => fetch(`${base(host)}/api/copies`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ targets: [...new Set(links.map((a) => toHost(host, a.href)))] }) }))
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

// One on another origin that does not share its source keeps the size it was drawn at. Its source is what the browser
// has just drawn, so no host is asked for it again.
async function naturalSize(img, url) {
  const drawn = { w: img.naturalWidth, h: img.naturalHeight };
  if (!/\.svg$/i.test(new URL(url, location.href).pathname)) return drawn;
  let svg;
  try { svg = new DOMParser().parseFromString(await (await fetch(url, { cache: "force-cache" })).text(), "image/svg+xml").documentElement; } catch { return drawn; }
  return sizeOf(drawn, { viewBox: svg.getAttribute("viewBox"), width: svg.getAttribute("width"), height: svg.getAttribute("height") });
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
  figures.set(view.id, zoomable(box, img, view.params.url, (s) => view.setBadge(s ? percent(s) : null), places.get(view.id)?.figure));
  places.delete(view.id);
  loadShown();
  const offGuard = view.guardClose(() => { close(view.id); return false; });
  return () => { offGuard(); figures.delete(view.id); unloaded.delete(img); loaded(img); pane.remove(); };
}

// An image fitted to its box, zoomed with the wheel about the pointer, panned by dragging, and double-clicked to 100%
// and back to fit. drawn(scale) hears every change: null while it is fitted. `from`: where it was zoomed and panned to before.
function zoomable(box, img, url, drawn, from = null) {
  // Sized rather than CSS-transformed, so an SVG is drawn again at every zoom and stays sharp.
  let size = null, at = { s: 1, x: 0, y: 0 }, fitted = true;
  const draw = () => {
    Object.assign(img.style, { width: `${size.w * at.s}px`, height: `${size.h * at.s}px`, left: `${at.x}px`, top: `${at.y}px` });
    drawn(fitted ? null : at.s);
  };
  const fit = () => {
    if (!size || !box.clientWidth) return;
    at = fittedIn({ w: box.clientWidth, h: box.clientHeight }, size);
    fitted = true;
    draw();
  };
  const zoomTo = (next, cx = box.clientWidth / 2, cy = box.clientHeight / 2) => {
    if (!size) return;
    at = scaledAbout(at, next, cx, cy);
    fitted = false;
    draw();
  };
  img.addEventListener("load", async () => {
    size = await naturalSize(img, url);
    if (!from) return fit();
    [at, fitted, from] = [from, false, null];
    draw();
  });
  new ResizeObserver(() => fitted && fit()).observe(box);
  box.addEventListener("wheel", (e) => {
    e.preventDefault();
    e.stopPropagation(); // the workspace would pan its camera
    const r = box.getBoundingClientRect();
    zoomTo(at.s * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 16 : 1) * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const start = { px: e.clientX, py: e.clientY, ...at };
    box.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
    box.onpointermove = (m) => {
      at = { s: at.s, x: start.x + m.clientX - start.px, y: start.y + m.clientY - start.py };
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
    step: (n) => (n === 0 ? fit() : zoomTo(at.s * (n > 0 ? 1.25 : 0.8))),
    scale: () => (fitted ? null : at.s),
    at: () => from ?? (fitted ? null : at),
  };
}

// ---- an image in a page, looked at closer: over the whole tab, zoomed and panned as a figure is, until esc or a
// click beside it. Nothing about it is kept; p keeps it as a page of the unit, o opens it as a browser tab.

let looking = null; // { el, zoom, from } while an image is looked at; from is the page's window, which gets the keyboard back
const LOOK_KEYS = "esc or a click beside it closes · wheel zooms · drag pans · double-click 100% and back · p as a page · o as a browser tab";

function lookable(img, link) {
  if (img?.tagName !== "IMG") return null;
  const { width, height } = img.getBoundingClientRect();
  return Links.lookable({ src: img.currentSrc, width, height }, link && link.href) ? img : null;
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
    const does = Links.lookKey(e.key, url);
    if (!does) return;
    if ("note" in does) note(does.note);
    else {
      unlook();
      if ("keep" in does) route(new URL(url, location.href).href, U);
      if ("tab" in does) openInTab(url, hostOf(U));
    }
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
    return new Promise<void>((done) => {
      const leave = () => {
        if (!inLane.delete(frame)) return;
        done();
        if (loading.delete(frame)) loadShown();
      };
      const entry = { host, leave, waited: false, before: peerHeard.get(host) ?? 0 };
      inLane.set(frame, entry);
      setTimeout(() => {
        if (!inLane.has(frame)) return;
        if ((peerHeard.get(host) ?? 0) > entry.before) return leave();
        entry.waited = true;
        refresh([], host);
      }, PAGE_WAIT);
    });
  });
}
// A peer's out of sight load only while it answers.
function loadShown() {
  if (phone()) return;
  for (const [frame, view] of unloaded) if (!view.params.group || view.params.group === current) loadFrame(frame);
  const of = (frame) => { const { group } = (unloaded.get(frame) ?? loading.get(frame)).params; return { peer: peerOf(group), unreachable: !!unit(group)?.unreachable }; };
  const next = () => (phone() ? null : Events.nextToLoad([...unloaded.keys()], [...loading.keys()], of));
  if (idling || !next()) return;
  idling = true;
  whenIdle(() => {
    idling = false;
    const frame = next();
    if (frame) { loadFrame(frame); loadShown(); }
  });
}
// A frame's load, or its leaving the tab before one.
function loaded(frame) {
  inLane.get(frame)?.leave();
  inLane.delete(frame);
  if (loading.delete(frame)) loadShown();
  tabDrawn();
}
const blank = (iframe) => { try { return iframe.contentDocument?.URL === "about:blank"; } catch { return false; } };

function frame(element, view, { onClose }: { onClose?: () => boolean } = {}) {
  const pane = document.createElement("div");
  pane.className = "pane";
  const iframe = document.createElement("iframe");
  undrawn(iframe, view.params.url);
  unloaded.set(iframe, view);
  framed.set(iframe, view);
  iframe.addEventListener("load", () => {
    wire(iframe, view);
    if (!blank(iframe)) { putBack(iframe, view); places.delete(view.id); loaded(iframe); } // the empty document a frame holds before its page counts for nothing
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
  // One of them floats over every unit, toggled rather than closed.
  ...Object.fromEntries(["board", "landscape", "drain"].map((title) => [title, {
    title,
    minSize: { width: 900, height: 560 },
    menu: tabMenu,
    mount: (el, view) => frame(el, view, { onClose: () => { showOver(""); return false; } }),
  }])),
};

// ---- the rail: every unit

// A press on the rail, or on the filter's list over it, holds their redraw until the click it makes has landed, which a row drawn anew under the pointer
// would never hear, the middle button's too. So does Space on a button of it, which acts as the key is let go.
let pressing: { by: "pointer" | "key" } | null = null, railDue = false;
for (const drawn of [$("rail"), $("view-filter")]) {
  drawn.addEventListener("pointerdown", (e) => { pressing = e.button <= 1 ? { by: "pointer" } : null; }, true);
  drawn.addEventListener("keydown", (e) => { if (e.key === " " && e.target.closest("button")) pressing = { by: "key" }; }, true);
}
addEventListener("click", () => { pressing = null; }, true);
const released = () => {
  const press = pressing;
  if (press) setTimeout(() => { // after the click, whose work may outlast the start of the next press
    if (pressing && pressing !== press) return;
    pressing = null;
    if (railDue) render();
  });
};
for (const type of ["pointerup", "pointercancel"]) addEventListener(type, released);
// A page framed here that takes the keyboard blurs this window too. The pointer's release still comes here; a key's goes to that page.
addEventListener("blur", () => (pressing?.by === "pointer" && document.hasFocus()) || released());
addEventListener("keyup", (e) => e.key === " " && released(), true);
addEventListener("pointermove", (e) => (e.buttons & 5) || pressing?.by === "key" || released(), true); // let go where no event of it came here

let staleSince = new Map<string, number>();
let staleTimer: ReturnType<typeof setTimeout> | null = null;
function drawStale() {
  if (staleTimer !== null) clearTimeout(staleTimer);
  staleTimer = null;
  const { lines, nextMs, tracked } = staleHosts(read.hosts ?? [], staleSince, now());
  staleSince = tracked;
  const said = lines.join("\n");
  if ($("stale-hosts").textContent !== said) $("stale-hosts").textContent = said;
  if (Number.isFinite(nextMs)) staleTimer = setTimeout(drawStale, nextMs);
}

function render() {
  if (rebuilding) return;
  drawConn();
  if (!ws) return;
  railDue = !!pressing;
  if (!pressing) {
    drawBatteries();
    const said = Rows.jobsUnread(read.units);
    if ($("jobs-unread").textContent !== said) $("jobs-unread").textContent = said;
    drawStale();
    landStarts();
    const hits = found();
    if (hits) listFound(hits);
    else listUnits();
    drawView();
  }
  drawPeek();
  $("home-entry").classList.toggle("current", !current);
  // the board's entry sits on the rail alone, and says whose tickets it marks, or why the unit you are in has none
  const board = boardOf(), marking = boardUnit();
  $("board").classList.toggle("current", over === "board" && !!board);
  $("landscape").classList.toggle("current", over === "landscape");
  $("board").hidden = !board && !unit(current);
  $("board").querySelector(".key").textContent = Pages.boardSays(!!board, marking);
  markBoard();
  drawSession();
  markSessionPages();
  for (const U of sessionPages.keys()) { showSent(U, undefined, false); showRuns(U); tellTurn(U); sessionTools(U); }
  drawTools();
  for (const [U, box] of boxes) showBox(box, unit(U));
  const awaited = bare() && !starting() && !details.has(current) && !unit(current).unreachable;
  document.body.classList.toggle("bare", (bare() || starting()) && !awaited && !floats()); // what floats is over all as it is
  document.body.classList.toggle("awaited", awaited && !floats());
  const t = now();
  if (queuedFor[0] !== state || queuedFor[1] !== read || queuedFor[2] !== Q.marking || t >= queuedUntil) {
    queuedFor = [state, read, Q.marking];
    queuedUntil = Queue.nextExpiry(read, Q.marking, t);
    queued = queueItems();
  }
  drawHome();
  drawQueue();
  if (awaited) $("bare").textContent = "";
  else if (starting() || bare()) $("bare").textContent = Pages.bareSays(starting() ? hostOf(current) : null, unit(current));
  drawPhone();
}

// What the rail draws from, and what a click on it does (rows.ts).
const folded = new Set<string>((() => { try { return JSON.parse(localStorage.getItem("hub:folded")) ?? []; } catch { return []; } })()); // this browser profile's
const railNow = () => ({ home, hosts: read.hosts ?? [], silent: silentHosts(), missed: read.killsMissed ?? [], units: state.units, current, view: railView, starts: [...starts.values()], folded,
  endedUnfolded, leaving: new Set(leaving.keys()), arrived: new Map([...arrivals].map(([U, at]) => [U, performance.now() - at])), answering: answering(),
  moving: hostMoving.moving?.what ?? null, now: now() });
const drawnRow = (row) => { const el = mount(row, onRail); tipped(el); return el; };
const drawnRows = (rows) => rows.map(drawnRow);
$("rail").addEventListener("animationend", (e) => arrivals.delete(e.target.dataset?.unit));
function fold(id) {
  if (!folded.delete(id)) folded.add(id);
  localStorage.setItem("hub:folded", JSON.stringify([...folded]));
  render();
  foldOf(id)?.focus({ preventScroll: true });
}
const foldOf = (id) => document.querySelector(`#rail h2[data-section="${CSS.escape(id)}"] .fold`);
const RAIL_ACTS: Record<NameOf<Rows.RailDo>, (on: any, what: any, e: any) => unknown> = {
  go: frameUnit, pick: (U) => goFromSearch(found().find((u) => u.unit === U)), pin: (U) => doPin(Pins.toggled(state.units, U, now())), close: (U) => paneKey(closePanes, U), resume: (U) => paneKey(resumeIn, U),
  read: markRead, fork: (U) => paneKey(forkIn, U), back: (U) => doAside(Aside.broughtBack(unit(U))), list: (U, { listed }) => doAside(Aside.listed(unit(U), listed)), copy: (value, _, e) => copy(value, window, e.currentTarget), fold,
  ended: () => { endedUnfolded = !endedUnfolded; render(); }, again: (id) => startAgain(starts.get(id)),
  dismiss: (id) => { starts.delete(id); render(); mayReloadTab(); }, move: ([from, to]) => moveHost(from, to),
};
function onRail(what, e) {
  if (e.currentTarget.closest("a") && (e.ctrlKey || e.metaKey || e.shiftKey)) return; // a tab or window of its own, which the browser opens
  e.preventDefault(); // a row is a link, whose click goes to its session in this tab
  const [[act, on]] = Object.entries<any>(what);
  if (["copy", "pin", "back", "list"].includes(act)) e.stopPropagation(); // the row it sits in stays put
  RAIL_ACTS[act](on, what, e);
}
const markNow = (u) => mount(mark(u, current));

const railDrawn: Record<string, { key: string; json: string; el: Element }[]> = {};
function drawRailList(id: string, rows: ReturnType<typeof Rows.listed>) {
  const prev = railDrawn[id] ?? [];
  const next = rows.map((row, i) => ({ key: Rows.rowKey(row, i), json: JSON.stringify(row) }));
  const plan = Rows.planList(prev, next);
  if ("changed" in plan) {
    if (!plan.changed.length) return false;
    for (const i of plan.changed) {
      const el = drawnRow(rows[i]);
      prev[i].el.replaceWith(el);
      prev[i] = { ...next[i], el };
    }
    return true;
  }
  const { keep: keepIdx } = plan;
  const built = rows.map((row, j) => {
    const keep = keepIdx[j];
    return { ...next[j], el: keep !== null ? prev[keep].el : drawnRow(row) };
  });
  railDrawn[id] = built;
  $(id).replaceChildren(...built.map((b) => b.el));
  return true;
}

let lastRailUnits: Shown["units"] | null = null, lastRailRead: Whole | null = null, lastRailKey = "";
function listUnits() {
  const railKey = `${current ?? ""}\u0000${endedUnfolded}\u0000${hostMoving.moving?.what ?? ""}\u0000${[...folded].join(",")}\u0000${[...leaving.keys()].join(",")}\u0000${[...late].join(",")}\u0000${starts.size}\u0000${arrivals.size}\u0000${Math.floor(now() / 30)}\u0000${JSON.stringify(railView)}`;
  if (!starts.size && !arrivals.size && state.units === lastRailUnits && read === lastRailRead && railKey === lastRailKey) return;
  lastRailUnits = state.units;
  lastRailRead = read;
  lastRailKey = railKey;
  const r = railNow(), focused = document.activeElement?.closest?.("#rail h2.section")?.dataset.section;
  const changed = [
    drawRailList("killed-units", Rows.killed(r)),
    drawRailList("units", Rows.listed(r)),
    drawRailList("aside-units", Rows.besides(r)),
    drawRailList("host-moves", Rows.hostMoves(r)),
  ].some(Boolean);
  $("rail").style.setProperty("--host-ch", `${Math.max(0, ...r.hosts.map((x) => x.host.length))}`);
  if (!changed) return;
  for (const el of document.querySelectorAll('#rail h2.section .fold[data-cap="e"]')) el.removeAttribute("data-cap");
  document.querySelector("#rail h2.section .fold")?.setAttribute("data-cap", "e"); // ctrl+alt+e's, shown with the rail's keys
  if (focused) foldOf(focused)?.focus({ preventScroll: true });
}

// A row's detail, beside the rail, half a second after the pointer comes to rest on it: its whole title, its status
// line, its state in words, its tree and session id, each of which a click copies, and when the hub first saw it.
let peeked = null, peekTimer = null; // the row's selector, since a unit can have two: its place on top, and among those that closed unexpectedly
const railRow = (box) => box && `.unit${box.classList.contains("died") ? ".died" : ":not(.died)"}[data-unit="${CSS.escape(box.dataset.unit)}"]`;
function drawPeek() {
  const box = peeked && document.querySelector<HTMLElement>(`#rail ${peeked}`), u = box && unit(box.dataset.unit);
  if (!u || !box || phone()) return $("peek").classList.remove("on");
  const p = $("peek");
  p.replaceChildren(...drawnRows(Rows.peek(u, current, peers.length > 0)));
  const rail = $("rail").getBoundingClientRect(), row = box.getBoundingClientRect();
  p.style.left = `${rail.right + 6}px`;
  p.style.top = `${Math.max(8, Math.min(row.top, innerHeight - p.offsetHeight - 8))}px`;
  p.classList.add("on");
}
function peekAt(row) {
  clearTimeout(peekTimer);
  if (row === peeked) return;
  if (!row) { peekTimer = setTimeout(() => { peeked = null; drawPeek(); }, 150); return; }
  peekTimer = setTimeout(() => { peeked = row; drawPeek(); }, peeked ? 0 : 500);
}
addEventListener("pointerdown", () => { pinning = false; }, true);

// The dot beside "hub", there while something is amiss: whether a peer answers too slowly, or else does not answer at all,
// each named with why in its tip. This hub's own stream lost turns it the alarm's (#status).
function drawConn() {
  const peers = silentHosts(), dot = document.querySelector("#rail .conn");
  const { state: how, title } = connShown(peers);
  dot.dataset.peers = how;
  dot.title = title;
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
$("rail").addEventListener("mouseover", (e) => peekAt(railRow(e.target.closest(".unit[data-unit]"))));
$("rail").addEventListener("mouseleave", () => peekAt(null));
$("peek").addEventListener("mouseover", () => clearTimeout(peekTimer));
$("peek").addEventListener("mouseleave", () => peekAt(null));

// The rail's view (viewbar.ts). Ctrl+alt+v opens it and puts the keyboard on it, and Esc puts the keyboard back where it was, the view open.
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
const onView = (what) => (what.filters ? showFilters(!filterShown()) : what.account ? toggleAccount(what.account) : setView(what.view));
const leavableAccounts = () => accounts().map((account) => ({ account, name: label(read.accounts ?? {}, account), hidden: hiddenAccounts.has(account) }));
function drawView() {
  const button = $("view-button");
  button.classList.toggle("on", Rail.viewChanged(railView) || hiddenAccounts.size > 0);
  button.setAttribute("aria-expanded", String(viewOpen));
  const panel = $("view");
  const focused = [panel, $("view-filter")].some((p) => p.contains(document.activeElement)) ? document.activeElement.dataset.pill : null;
  panel.hidden = !viewOpen;
  if (!viewOpen) return;
  panel.replaceChildren(mount(Bar.viewBar(state.units, railView, leavableAccounts()), onView));
  if (filterShown()) drawFilters();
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
function drawFilters() {
  const list = $("view-filter");
  list.replaceChildren(...Bar.filterList(state.units, railView, leavableAccounts()).map((c) => mount(c, onView)));
  const at = $("view").querySelector('[data-pill="filters"]').getBoundingClientRect();
  list.style.top = `${at.bottom + 4}px`;
  list.style.left = `${Math.max(6, at.left)}px`;
}
// The keys inside the view and its filter's list: moving along, a control's letter, leaving.
function viewKeys(e) {
  if (e.ctrlKey || e.altKey || e.metaKey) return;
  const inList = e.currentTarget === $("view-filter");
  const all = [...e.currentTarget.querySelectorAll("button")], at = all.indexOf(document.activeElement);
  const does = Bar.alongKey(e.key, all.map((b) => (inList ? undefined : b.dataset.key)), at);
  if (!does) return;
  if (does === "leave") inList ? showFilters(false) : leaveView();
  else {
    all[does.focus]?.focus();
    if (does.take) all[does.focus].click();
  }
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
  const headings = [...document.querySelectorAll("#rail h2.section .fold")], at = headings.indexOf(e.target as Element);
  const step = { ArrowUp: -1, k: -1, ArrowDown: 1, j: 1 }[e.key];
  if (step) headings[(at + step + headings.length) % headings.length].focus();
  else if (e.key === "Escape") { e.target.blur(); sectionsFrom?.focus?.(); sectionsFrom = null; }
  else return;
  e.preventDefault();
  e.stopPropagation();
});

// ---- the homepage: with no unit selected, the sessions by project, one project in view at a time

let homeProject = localStorage.getItem("hub:home:project"); // what was picked last in this browser (home.ts)
let homeWhole = false; // the picked project's every session and ticket unfolded, until another is picked
let numbersOpen = false; // the fold of numbers, closed at every load
const atHome = () => !current && !floats();

function goHome() {
  if (over) showOver("");
  enter(null);
  if (phone()) showScreen("rail");
  if ($("work").contains(document.activeElement)) document.activeElement.blur(); // a page out of sight takes no keys
}

// Redrawn on every render, and put in only when something on it changed; the button the keyboard is on keeps it, as long as the new page has
// one that reads the same. The queue draws in an element of its own, which this moves over and never rebuilds.
let homeDrawn = "";
const reading = (el) => el.outerHTML.replace(/(data-at="[^"]*">)[^<]*/g, "$1");
const homeNow = () => ({ units: state.units, picked: homeProject, whole: homeWhole, numbers: numbersOpen, queue: { all: queued, read, project: Q.project }, reports, hours: hoursNow(),
  silent: silentHosts().map((x) => x.host), names: read.accounts ?? {}, targets, now: now() });
function drawHome() {
  document.body.classList.toggle("at-home", atHome());
  if (!atHome() || phone()) return;
  readReports();
  const view = homeView(homeNow()), shown = homeShown(view);
  if (shown === homeDrawn) return;
  homeDrawn = shown;
  const page = mount(view, onHome), focus = $("home").contains(document.activeElement) ? document.activeElement : null;
  const inQueue = queueRoot.contains(focus), on = focus && !inQueue ? reading(focus) : null;
  page.querySelector(".queue-slot")?.replaceWith(queueRoot);
  page.querySelector(".numbers")?.addEventListener("toggle", (e) => (numbersOpen = e.target.open));
  $("home").replaceChildren(page);
  if (inQueue && queueRoot.isConnected) focus.focus();
  if (on) [...page.querySelectorAll("button, a")].find((e) => reading(e) === on)?.focus({ preventScroll: true });
}
function onHome(what, e) {
  if ("go" in what) return frameUnit(what.go);
  if ("start" in what) return openStarter(what.start);
  if ("board" in what) return openBoard(what.board, what.of);
  if ("look" in what) return seen(what.look);
  if ("pick" in what) {
    homeProject = what.pick;
    homeWhole = false;
    localStorage.setItem("hub:home:project", what.pick);
  } else if ("whole" in what) homeWhole = what.whole;
  else return onHours(what, e);
  render();
}

let reports = null; // the hub's reports (/api/reports), as last read
let reportsRead = 0; // when they were, in ms: read again at home once a minute has passed, and after a look
function readReports() {
  if (Date.now() - reportsRead < 60_000) return;
  reportsRead = Date.now();
  hubFetch("/api/reports").then((r) => (r.ok ? r.json() : null)).then((d) => { if (d) { reports = d; render(); } }, () => {});
}
async function seen(job) {
  const answer = await post(home, "/api/look", { job });
  if (answer.ok) { reports = answer; reportsRead = Date.now(); render(); }
}

// ---- what waits on you (queue.ts, queueview.ts), in the home under its first entry and over any view

const Q: { from?: any; view: Queueview.Queue["view"]; [state: string]: any } = {
  view: localStorage.getItem("hub:queue:view") === "plan" ? "plan" : "next", // the few to start now, or the matrix to plan on
  project: "", sel: null, open: false, raised: false, last: null,
  sent: new Map(), // item id → {at, text} once the hub typed it into the session's pane
  failed: new Map(), // item id → why the hub refused
  drafts: new Map(), // item id → what is typed in its field
  fields: new Map(), // item id → its field, drawn again as the same element, since a file being saved goes into it
  asked: null, // a ranking asked for (Ranking.Asked), until it begins
  marking: new Map() as ReadonlyMap<string, Queue.Marking>, // item id → the mark made here
  unfolded: new Set<Queueview.Fold>(),
  later: null, // the item being put off (Queue.Later), with `input`, its field for any other time, and `read`, settled once its times are read
};
let queued = []; // the items as the last render built them, which the home's entry and the queue's draw read
let queuedFor: [typeof state | null, typeof read | null, ReadonlyMap<string, Queue.Marking> | null] = [null, null, null];
let queuedUntil = Infinity;
const queueItems = () => Queue.items(state.units, read, Q.marking, now());
const queueNow = () => ({ all: queued, read, view: Q.view, project: Q.project, hand: Q.sel, asked: Q.asked, later: Q.later, unfolded: Q.unfolded, sent: Q.sent, failed: Q.failed, current, now: now(), url: tabUrl });
const itemOf = (id) => queued.find((i) => i.id === id);

// An act, laid over the hub's marks at once and sent to the item's host. One it refuses puts the item back, in hand, saying why.
async function actOn(i, act: Act, more: Queue.More = {}) {
  const sent = { mark: Queue.marked(i, Q.marking.get(i.id)?.mark ?? read.queue[i.id], act, more, now()), answered: null };
  Q.marking = new Map(Q.marking).set(i.id, sent);
  Q.failed.delete(i.id);
  if (Q.later?.id === i.id) Q.later = null;
  drawQueue(true);
  const a = await inTurn(i.host, () => post(i.host, "/api/queue", { id: i.local, sig: i.sig, act, ...more }));
  if (a.ok) read.queue = Queue.answered(read.queue, i.host, a.queue);
  else if (Q.marking.get(i.id) === sent) { // else you acted on it again meanwhile
    Q.sel = i.id;
    Q.failed.set(i.id, Queue.refusedWords(act, a.error));
    note(Q.failed.get(i.id));
  }
  Q.marking = Queue.settled(Q.marking, i.id, sent, a.ok ? { mark: a.queue[i.local] ?? {}, answered: performance.now() } : null);
  drawQueue(true);
  return a.ok;
}
const putAway = (act: Act) => (i, _, root) => { advance(i, root); Q.last = i.id; actOn(i, act); };
// Done, with what its field holds as the word on it.
async function finish(i, _, root) {
  const typed = Q.drafts.get(i.id) ?? "", word = Queue.wordOf(i, typed);
  advance(i, root);
  Q.last = i.id;
  if (await actOn(i, "done", word ? { word } : {}) && (Q.drafts.get(i.id) ?? "") === typed) Q.drafts.delete(i.id); // else you typed on meanwhile
  mayReloadTab();
}
async function sendTo(i, words) {
  const text = words.trim();
  if (!text) return false;
  Q.failed.delete(i.id);
  const a = await post(i.host, "/api/type", { unit: i.u.unit, text });
  if (a.ok) {
    Q.sent.set(i.id, { at: now(), text });
    if (Q.drafts.get(i.id)?.trim() === text) Q.drafts.delete(i.id); // else you typed on meanwhile
  }
  else Q.failed.set(i.id, `not sent: ${a.error}`);
  drawQueue(true);
  mayReloadTab();
  return a.ok;
}
// An item's field, its picker, which a phone attaches a file with, and the line that says how a file's saving goes.
function fieldOf(i) {
  if (Q.fields.has(i.id)) return Q.fields.get(i.id);
  const field = Object.assign(document.createElement("textarea"), { className: "q-field", rows: 2, spellcheck: true,
    placeholder: i.kind === "question" ? (i.options?.length ? "a letter picks an option, or your own words" : "your answer") : i.tracked ? "your word on it" : "how it went" });
  field.addEventListener("input", () => Q.drafts.set(i.id, field.value));
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); e.stopPropagation(); const does = !e.repeat && itemOf(i.id) && Queue.entered(itemOf(i.id)); if (does) onQueue(does, e); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); field.closest("[data-keys]")?.focus(); }
  });
  const said = Object.assign(document.createElement("p"), { className: "q-said", role: "status", hidden: true });
  const attach = (files) => saveInto(field, i.host, keyOf(i.u.unit), files, (text, refused = false) => {
    said.textContent = text;
    said.hidden = false;
    said.classList.toggle("bad", refused);
  });
  if (i.u) takesFiles(field, attach);
  const picker = Object.assign(document.createElement("input"), { type: "file", multiple: true, hidden: true, onchange: () => {
    if (picker.files.length) attach([...picker.files]);
    picker.value = ""; // the same file picked again is a change too
  } });
  const held = { field, picker, said };
  Q.fields.set(i.id, held);
  return held;
}
function draft(i, words) {
  const { field } = fieldOf(i);
  field.value = words;
  Q.drafts.set(i.id, words);
  field.focus();
}

// Putting off: the times take the place of the item's buttons, its field for any other time behind them.
function openLater(i) {
  const input = Object.assign(document.createElement("input"), { type: "datetime-local", className: "q-field q-when", ariaLabel: "any other time" });
  input.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== "Escape") return;
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat) onQueue(e.key === "Enter" ? { typedTime: i.id } : { closeLater: i.id }, e);
  });
  const held = Q.later = { id: i.id, times: [], other: false, late: null, input, read: null };
  held.read = ask(home, "/api/later").then((r) => r.json()).then(({ times }) => { held.times = times; drawQueue(true); })
    .catch(() => { if (Q.later === held) { Q.later = null; note("the hub is down; nothing was put off"); drawQueue(true); } });
  drawQueue(true);
}
function putOff(i, until, root) {
  const off = Queue.putOff(i, until, Q.later?.late, now());
  if ("late" in off) { Q.later.late = off.late; return drawQueue(true); }
  advance(i, root);
  Q.last = i.id;
  actOn(i, "later", off.send);
}

// Where the press was: the home's queue or the overlay's, each with the list its keys walk and the element that has them.
const queueRoot = Object.assign(document.createElement("section"), { className: "pane qv", tabIndex: 0 });
queueRoot.dataset.keys = "";
const keysOf = (el) => (queueRoot.contains(el) ? queueRoot : overlay.querySelector(".qc"));
const focusList = (root) => (root === queueRoot ? root : overlay.querySelector(".qc"))?.focus();
// Once `i` is answered, or as it is acted on, the one after it is in hand, the keyboard on the list; unless you went on to another before the
// answer came, or typed on in its field.
function advance(i, root) {
  if (Queueview.inHand(queueNow())?.id !== i.id || (Q.drafts.get(i.id) && document.activeElement?.matches(".q-field"))) return;
  Q.sel = Queue.after(Queueview.listOf(queueNow()), i.id);
  drawQueue(true);
  focusList(root);
}
const sendOn = async (i, words, root) => { if (await sendTo(i, words)) { fieldOf(i).said.hidden = true; advance(i, root); } };
const QUEUE_ACTS: Record<Exclude<NameOf<Queue.QueueDo>, "close" | "project" | "view" | "back" | "rank" | "unfold">, (i: any, what?: any, root?: any) => unknown> = {
  hand: (i, _, root) => { Q.sel = i.id; drawQueue(true); focusList(root); },
  option: (i, { letter }) => draft(i, `${Queue.answerOf(i, letter)} `),
  field: (i) => fieldOf(i).field.focus(),
  send: (i, _, root) => sendOn(i, fieldOf(i).field.value, root),
  upload: (i) => fieldOf(i).picker.click(),
  enter: (i) => {
    if (!i.u) return note(`${plain(i.title)}: no session asks it`);
    closeQueue({ stepped: true, wentOn: true }); // stepped so a phone's back gesture comes back to the list
    frameUnit(i.u.unit);
  },
  pane: async (i) => { const a = await post(i.host, "/api/jump", { unit: i.u.unit }); note(a.ok ? `jumped to ${a.pane ?? "its pane"}` : `not jumped: ${a.error}`); },
  open: (i) => (i.links?.length ? open(tabUrl(i.links[0].href, i.host), "_blank", "noopener") : note("it links nothing to open")),
  done: finish, skip: putAway("skip"), letGo: putAway("let-go"), later: openLater,
  closeLater: (_, __, root) => { Q.later = null; drawQueue(true); focusList(root); },
  otherTime: () => { Q.later.other = true; drawQueue(true); Q.later.input.focus(); },
  typedTime: (i, _, root) => { const { input } = Q.later; input.value ? putOff(i, new Date(input.value).getTime() / 1000, root) : input.focus(); },
  putOff: (i, { until }, root) => putOff(i, until, root),
  putOffTo: async (i, { stop }, root) => {
    const held = Q.later;
    await held.read;
    const until = held.times[stop ?? Queue.likely(i, held.times, now())]?.until;
    if (until && Q.later === held) putOff(i, until, root); // else you closed it, or put it off already
  },
  place: (i, { quadrant }) => actOn(i, "place", { place: quadrant === null ? null : [...Queue.QUADRANTS[quadrant].place] }),
};
function onQueue(what, e) {
  const root = keysOf(e.currentTarget), [[act, on]] = Object.entries<any>(what);
  if (act === "close") return closeQueue();
  if (act === "rank") return rankNow();
  if (act === "project") { Q.project = on; return drawQueue(true); }
  if (act === "view") {
    Q.view = on;
    localStorage.setItem("hub:queue:view", on);
    drawQueue(true);
    return (Q.open ? overlay.querySelector(".qc") : queueRoot).focus();
  }
  if (act === "unfold") {
    for (const fold of document.querySelectorAll<HTMLDetailsElement>(".q-away")) fold.open = on; // which the redraw reads
    return drawQueue(true);
  }
  if (act === "back") {
    const i = on ? itemOf(on) : Queue.lastActed(queued, Q.last);
    if (!i) return note("nothing to take back");
    Q.last = null;
    Q.sel = i.id;
    return actOn(i, "take-back");
  }
  const i = itemOf(on);
  if (i) QUEUE_ACTS[act](i, what, root);
}
// ---- the ranking of what waits (ranking.ts)

function drawOff() {
  Q.asked = Ranking.askedStill(read.ranking, Q.asked);
  const off = Ranking.offShown(read.ranking, Q.asked, now()), b = $("hypervisor-off");
  b.hidden = !off;
  if (!off || b.dataset.starts === String(off.starts)) return;
  b.dataset.starts = String(off.starts);
  Object.assign(b, { disabled: off.starts, title: off.title });
  b.replaceChildren(...off.parts.map((part) => mount(part)));
}
$("hypervisor-off").onclick = () => rankNow();
setInterval(() => read.ranking && drawQueue(), 30000); // the ring fills with no read of the hub
async function rankNow() {
  if (!read.ranking) return;
  const asked = Ranking.press(read.ranking, Q.asked, now());
  if (typeof asked === "string") return note(asked);
  Q.asked = asked;
  drawQueue(true);
  const a = await post(read.ranking.host, "/api/rank", {});
  if (a.ok) return;
  Q.asked = Ranking.refused(Q.asked, asked);
  note(`not ranked: ${a.error}`);
  drawQueue(true);
}

/** Whether the key was one of the list's. */
function listKeys(e): boolean {
  if (e.ctrlKey || e.altKey || e.metaKey || e.target.matches("textarea, input")) return false;
  if (e.key === "Enter" && e.target.closest("button, a, summary")) return false; // the press of what the keyboard is on
  const q = queueNow(), does = Queue.queueKey(e.key, { list: Queueview.listOf(q), hand: Queueview.inHand(q)?.id ?? null, view: Q.view, later: Q.later, repeat: e.repeat });
  if (!does) return false;
  if (does !== "nothing") onQueue(does, e);
  e.preventDefault();
  e.stopPropagation();
  return true;
}

// The list's keys show on a held ctrl, as on every page of the house style, but go at any other key: ctrl+alt has keys of its own.
const keysOff = () => document.body.classList.remove("q-keys-on");
heldCtrl((e) => { if (!e.altKey) document.body.classList.add("q-keys-on"); }, keysOff);
addEventListener("keydown", (e) => { if (e.key !== "Control") keysOff(); }, true);

function drawQueueIn(root) {
  const q = queueNow();
  root.dataset.view = Q.view;
  root.replaceChildren(...Queueview.queueView(q).map((part) => mount(part, onQueue)));
  for (const slot of root.querySelectorAll("slot[data-field]")) {
    const i = itemOf(slot.dataset.field), { field } = fieldOf(i), typed = Q.drafts.get(i.id) ?? "";
    if (field.value !== typed) field.value = typed;
    slot.replaceWith(field);
  }
  for (const slot of root.querySelectorAll("slot[data-files]")) { const { picker, said } = fieldOf(itemOf(slot.dataset.files)); slot.replaceWith(picker, said); }
  root.querySelector("slot[data-when]")?.replaceWith(Q.later.input);
}
const overlay = Object.assign(document.createElement("div"), { id: "queue-overlay" });
document.body.append(overlay);
overlay.addEventListener("pointerdown", (e) => { if (e.target === overlay) closeQueue(); });
queueRoot.addEventListener("keydown", listKeys);
for (const host of [overlay, queueRoot]) {
  tipped(host);
  titled.observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
  host.addEventListener("mouseover", (e) => tipAt(e.target.closest("[data-tip]")));
  host.addEventListener("mouseleave", () => tipAt(null));
  host.addEventListener("dragstart", (e) => e.target.closest?.("[data-id]") && e.dataTransfer.setData("text/plain", e.target.closest("[data-id]").dataset.id));
  for (const type of ["dragover", "dragleave", "drop"]) host.addEventListener(type, (e) => {
    const zone = e.target.closest?.("[data-drop]");
    if (!zone) return;
    if (type !== "dragleave") e.preventDefault();
    zone.classList.toggle("over", type === "dragover");
    const i = type === "drop" && itemOf(e.dataTransfer.getData("text/plain"));
    if (i) QUEUE_ACTS.place(i, { quadrant: zone.dataset.drop === "" ? null : +zone.dataset.drop });
  });
}
// Open, it keeps the keyboard, as a dialog does: a view under it that takes focus once it has loaded (a unit's box, a
// page in a frame) would take the keys meant for it.
document.addEventListener("focusin", (e) => { if (Q.open && !overlay.contains(e.target as Node)) overlay.querySelector(".qc")?.focus(); });
function toggleQueue() { Q.open ? closeQueue() : openQueue(); }
// On a phone it is a step of the history too, which the back gesture closes; `stepped` where that step was taken already.
function openQueue({ stepped = false } = {}) {
  Q.from = document.activeElement;
  Q.open = true;
  if (phone() && !stepped) record("pushState");
  drawQueue(true);
  overlay.querySelector(".qc")?.focus();
}
// By the tab's address, as a key of the desktop shows it; closeQueue says how such a list was closed.
function raiseQueue(asks: "show" | "toggle") {
  if (Q.open && asks === "toggle") return closeQueue();
  if (!Q.open) openQueue();
  Q.raised = true;
}
function closeQueue({ stepped = false, wentOn = false } = {}) {
  if (!Q.open) return;
  if (phone() && !stepped && history.state?.queue) return history.back();
  Q.open = false;
  if (Q.raised) post(home, "/api/queue/away", { back: !wentOn });
  Q.raised = false;
  Q.later = null;
  drawQueue(true);
  Q.from?.focus?.();
}
function drawOverlay() {
  overlay.classList.toggle("on", Q.open);
  if (!Q.open) return overlay.replaceChildren();
  const box = mount(h("div", { className: "qc", role: "dialog", ariaLabel: "what waits on you", tabIndex: 0, dataset: { keys: "", view: Q.view } }, h("div", { className: "qc-body" }),
    h("button", { className: "qc-close", title: "closes it; super+w opens it again", ariaLabel: "close", do: { close: true } }, icon(QUEUE_ICONS.x, "i"), h("kbd", { className: "q-k", textContent: "esc" }))), onQueue);
  box.addEventListener("keydown", (e) => {
    if (listKeys(e) || e.key !== "Escape" || e.target.matches("textarea")) return;
    e.preventDefault();
    e.stopPropagation();
    closeQueue();
  });
  drawQueueIn(box.firstChild);
  overlay.replaceChildren(box);
}

// The button of a list drawn anew that `was` is now: Enter, meant for it, would go into the session else.
function sameButton(list, was) {
  const item = (b) => b.closest("[data-id]")?.dataset.id;
  return was.matches("button") && [...list?.querySelectorAll("button") ?? []].find((b) => b.className === was.className && b.textContent === was.textContent && item(b) === item(was));
}

// Both drawn anew on every render of the tab's, and put in only where something they show changed; nothing redraws
// under a field being typed in but what the user did there.
let queueDrawn = "";
function drawQueue(force = false) {
  drawOff();
  const focus = document.activeElement, at = [focus?.selectionStart, focus?.selectionEnd];
  if (!force && focus?.matches?.("textarea, .q-when") && (overlay.contains(focus) || queueRoot.contains(focus))) return;
  if (force) queued = queueItems();
  Q.sel = Queueview.inHand(queueNow())?.id ?? null; // what is in hand stays so, whatever comes to stand above it
  const atHomeQueue = atHome() && homeProject === Queueview.QUEUE && queueRoot.isConnected, shown = `${Queueview.shownOf(queueNow())}${Q.open}${atHomeQueue}`;
  if (!force && shown === queueDrawn) return;
  queueDrawn = shown;
  for (const name of Queueview.FOLDS) {
    const fold = [overlay, document].flatMap((within) => [...within.querySelectorAll<HTMLDetailsElement>(`details[data-fold=${name}]`)])[0];
    if (fold) Q.unfolded[fold.open ? "add" : "delete"](name);
  }
  // the keyboard stays with the list it was in, whatever of it was redrawn
  const inside = Q.open && overlay.contains(focus) ? () => overlay.querySelector(".qc") : queueRoot.contains(focus) ? () => queueRoot : null;
  if (atHomeQueue) drawQueueIn(queueRoot);
  drawOverlay();
  if (inside && document.activeElement !== focus) {
    // a field typed in while the hub's answer about an item came goes on: the next letters are the list's keys else
    if (focus.isConnected && focus.matches("textarea.q-field")) focus.focus(), focus.setSelectionRange(...at);
    else if (focus.isConnected && focus.matches(".q-when")) focus.focus();
    else ((!force && sameButton(inside(), focus)) || inside())?.focus(); // by an act of yours, the keyboard goes on to the list
  }
  document.querySelectorAll(":is(.q-drow, .q-card).current").forEach((r) => r.scrollIntoView({ block: "nearest" }));
}

// ---- the agent hours by week (hours.ts)

let hoursUi = HOURS_UI;
function hoursNow() {
  const found = read.agent_hours;
  if (!found) return null;
  if (hoursUi.asked && !unheard(found.purposes, hoursUi.asked)) hoursUi = { ...hoursUi, asked: 0 };
  return { found, ui: hoursUi, address: (path) => `${base(found.host)}/f${path.split("/").map(encodeURIComponent).join("/")}` };
}
function onHours(what, e) {
  if (what.turn) return turnHours();
  if (what.copy) return copy(what.copy, window, e.currentTarget, what.what);
  if (what.sort) return sortPurposes(what.sort);
  hoursUi = { ...hoursUi, ...what.ui };
  render();
  $("home").querySelector(`.went ${what.focus}`)?.focus({ preventScroll: true });
}
const SORT_HEARD_MS = 20_000; // backstop: a sorting that never said it runs gives the button back

// From anywhere, the key goes to the homepage's table; there it turns table and charts. The keyboard goes to the copy
// button, so enter copies.
function turnHours() {
  if (phone() || !read.agent_hours) return note(phone() ? "the agent hours are on the homepage, which a phone has none of" : "no agent hours counted yet");
  hoursUi = { ...hoursUi, table: atHome() ? !hoursUi.table : true };
  if (!atHome()) goHome();
  render();
  const at = $("home").querySelector(hoursUi.table ? ".agent-hours .copy" : ".agent-hours .turn");
  if (at) takeKeyboard(at);
  at?.closest(".agent-hours").scrollIntoView({ block: "nearest" });
}

// From the press until the hub hears the sorting run, the tab holds the button.
async function sortPurposes(host) {
  if (hoursUi.asked) return;
  const asked = Date.now(), giveBack = () => { hoursUi = givenBack(hoursUi, asked); };
  hoursUi = { ...hoursUi, asked };
  render();
  setTimeout(() => { giveBack(); render(); }, SORT_HEARD_MS);
  const said = await post(host, "/api/sort-purposes", {});
  if (said.ok) return;
  giveBack();
  note(said.error);
  render();
}

// ---- what is left of each subscription's week

let drain: { state: { budgets: Record<string, Week.Budget> } | null; failed: string } = { state: null, failed: "" }; // what the drain last said, or why it says nothing
async function askDrain() {
  const r = await ask(home, "/api/drain").catch(() => null);
  if (!r?.ok) return;
  drain = await r.json();
  drawBatteries();
}
let batteriesDrawn = "";
function drawBatteries() {
  const nodes = batteries({ budgets: drain.state?.budgets ?? null, silent: drain.failed, usage: read?.usage ?? [], names: read?.accounts ?? {}, now: Math.floor(now() / 60) * 60 });
  const shown = JSON.stringify(nodes), at = over === "drain" ? localStorage.getItem("drain:budget") : null;
  if (shown !== batteriesDrawn) {
    batteriesDrawn = shown;
    const focused = $("batteries").contains(document.activeElement) ? document.activeElement.dataset.budget : null;
    $("batteries").replaceChildren(...nodes.map((n) => mount(n, ({ budget }) => openDrain(budget))));
    if (focused) $("batteries").querySelector(`[data-budget="${CSS.escape(focused)}"]`)?.focus(); // drawn anew, it keeps the keyboard
  }
  for (const el of $("batteries").children) el.ariaCurrent = at && el.dataset.budget === at ? "true" : null;
}
setInterval(() => { if (pressing) railDue = true; else drawBatteries(); }, 60000); // the week goes on with no read of the hub
// How long ago a unit's session last finished a turn, as its row on the rail says it; the minute moves on with no read.
const ago = (at) => agoAt(at, now());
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
  const listed = new Set(state.units.flatMap((u) => [u.unit, ...(u.contexts ?? []).map((c) => keyIn(u.host, c))]));
  return [...indexes.values()].flatMap((i) => i.sessions).filter((s) => !listed.has(s.unit) && !hiddenAccounts.has(s.account))
    .sort((a, b) => b.last - a.last);
};
let readingFound: { unit: string; host: string; short: string } | null = null; // a session picked from search or opened by address whose host answered 503 reading, retried on fresh or disk
// A session no unit holds, brought into the tab, or why it is not.
async function seek(U, wanted = () => true): Promise<string | null> {
  const host = hostOf(U), short = keyOf(U).slice(0, 8);
  let got;
  try {
    const r = await ask(host, `${base(host)}/api/u/${encodeURIComponent(keyOf(U))}`);
    if (r.status === 503) {
      if (wanted()) readingFound = { unit: U, host, short };
      return `reading session ${short} on ${host}…`;
    }
    if (!r.ok) return `${host} shows no session ${short} (${r.status})`;
    got = hosted(host, await r.json());
  } catch {
    return `the hub did not answer for session ${short}`;
  }
  if (!wanted()) return null;
  details.set(got.unit, got);
  foundUnit = got.unit;
  derive();
  return null;
}
async function goFound({ unit: U }) {
  readingFound = null;
  const why = unit(U) ? null : await seek(U);
  why ? note(why) : frameUnit(Hosts.named(state.units, U)?.unit ?? U);
}
const goTo = (u) => (u.indexed ? goFound(u) : frameUnit(u.unit));

let picked = null;
let before = null; // what had the keyboard before the search took it, which gets it back when the search ends
const found = () => Finding.found($("search").value, [...state.units, ...indexed()], (u) => indexes.get(u.host)?.records[u.session]);
function listFound(hits) {
  railDrawn["killed-units"] = [];
  railDrawn.units = [];
  railDrawn["aside-units"] = [];
  lastRailKey = "";
  $("units").replaceChildren(...drawnRows(Rows.foundRows(railNow(), hits, picked, [...indexes].map(([host, i]) => [host, i.unread]))));
  $("killed-units").replaceChildren();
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
  before = null;
  $("search").blur();
  goTo(u);
}
function endSearch() {
  $("search").value = "";
  picked = null;
  $("search").blur();
  if (before) takeKeyboard(before);
  before = null;
  render();
}
$("search").addEventListener("focus", readIndexes); // ctrl+alt+f, or a tap on the phone
$("search").addEventListener("input", () => { picked = null; render(); });
$("search").addEventListener("keydown", (e) => {
  const hits = found() ?? [];
  if (e.key === "ArrowDown" || e.key === "ArrowUp") picked = Finding.movedPick(hits, picked, e.key === "ArrowDown" ? 1 : -1);
  else if (e.key === "Enter" && hits.length) return e.preventDefault(), goFromSearch(Finding.pickedIn(hits, picked));
  else if (e.key === "Escape") return e.preventDefault(), e.stopPropagation(), endSearch();
  else return;
  e.preventDefault();
  e.stopPropagation();
  render();
});

// ---- the session page: the unit's list of its pages

// Each artefact link on a session page is marked open, minimized, not opened yet, or as a page that refuses to be
// framed, and the unit's pages no turn links are listed at the end of its right rail, so the rail holds every
// page of the unit. The marks are laid over the page the renderer wrote, which reads the same with no hub running. In
// the rail, the mark sits before each line.
const MARKS = `
  #artefacts li:has(> .hub-mark) { grid-template-columns: 1.3rem 0.85rem minmax(0, 1fr); column-gap: 0.15rem; }
  .hub-mark { font: 0.8rem/1 ui-monospace, monospace; color: var(--muted, gray); text-align: center; }
  .hub-mark[data-hub="open"] { color: var(--accent, green); }
  a[data-artefact][data-hub="open"] { font-weight: 600; }
  a[data-artefact][data-hub="minimized"] { color: var(--muted, gray); }`;

const unlinkedOpen = new Map();  // by unit, whether the reader has that fold open: a turn's end draws the page anew

function markSessionPages() {
  for (const [U, view] of sessionPages) markSessionPage(view.element.querySelector("iframe")?.contentDocument, U);
}

function markSessionPage(doc, U) {
  const u = unit(U), column = doc?.getElementById("artefacts");
  if (!u?.pages || !column) return;
  if (!doc.getElementById("hub-marks")) doc.head.append(Object.assign(doc.createElement("style"), { id: "hub-marks", textContent: MARKS }));
  const listed = Pages.unlinked(net(), u.pages), section = doc.getElementById("hub-unlinked");
  if (section?.dataset.listed !== listed?.props.dataset.listed) {
    section?.remove();
    // above the link to the session this one continued, which closes the rail; open where the rail has no other link
    if (listed) {
      const fold = Object.assign(mount(listed) as HTMLDetailsElement, { open: unlinkedOpen.get(U) ?? !column.querySelector("a[data-artefact]") });
      fold.querySelector("summary").addEventListener("click", () => unlinkedOpen.set(U, !fold.open));
      column.insertBefore(fold, column.querySelector(":scope > .tl-end.previous"));
    }
  }
  const marks = Pages.marksOf(u, state.members);
  for (const a of doc.querySelectorAll("a[data-artefact]")) {
    const how = marks.get(a.dataset.artefact);
    if (how === undefined) continue;
    if ((a.dataset.hub ?? "") !== how) how ? (a.dataset.hub = how) : delete a.dataset.hub;
    // a turn's chips and Links get no mark, since it would sit in the turn's summary, where a click opens the turn
    if (!column.contains(a)) continue;
    let mark = a.previousElementSibling;
    if (!mark?.classList.contains("hub-mark")) {
      mark = Object.assign(doc.createElement("span"), { className: "hub-mark" });
      a.before(mark);
    }
    if (mark.textContent !== Pages.GLYPH[how]) mark.textContent = Pages.GLYPH[how];
    mark.dataset.hub = how;
    mark.title = Pages.HOW[how];
  }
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
  const grip = e.currentTarget, area = boxes.get(current)?.area;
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
  const own = [sessionPages.get(current)?.element, boxes.get(current)?.root, u && SIDES.session.querySelector(".head")];
  if (SIDES.session.contains(document.activeElement) && !own.some((e) => e?.contains(document.activeElement))) document.activeElement.blur();
  SIDES.session.classList.toggle("empty", !u);
  for (const [U, view] of sessionPages) {
    if (U === current ? view.params.url === u?.session_page?.url : held.has(U)) continue;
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
    undrawn(iframe, view.params.url);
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
  takeKeyboard(view.element.querySelector("iframe"));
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
const draftKey = (U) => `hub:draft:${lasting(U)}`;
function keepDraft(box, wait = DRAFT_SAVE_MS) {
  box.unsaved = true;
  localStorage.setItem(draftKey(box.unit), box.area.value);
  clearTimeout(box.saveAfter);
  box.saveAfter = setTimeout(() => saveDraft(box), wait);
}
const postDraft = (box, body) => postAlone(hostOf(box.unit), "/api/draft", body);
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
function underWay(U, kind?) {
  if (kind !== "staged" && boxes.has(U)) syncDraft(boxes.get(U));
  if (kind !== "draft") sessionWin(U)?.waitingChanged?.();
}
// The tab heard nothing for a while, its stream dropped: every box and session page of `host`, or of every host, reads
// again, and sends what never reached the hub.
const underWayAgain = (host) => {
  for (const U of new Set([...boxes.keys(), ...sessionPages.keys()])) if (!host || hostOf(U) === host) underWay(U);
};
function drawState(el, u) {
  const s = stateShown(u, current);
  el.hidden = !s;
  el.textContent = s?.word ?? "";
  el.dataset.state = s?.state ?? "";
  el.toggleAttribute("data-needs", !!s?.needs);
}

const boxNow = (U) => ({ u: unit(U), net: net(), answering: answering(), units: state.units, enter: enterSends() });
// What a click under the box does, by the first word of its data (box.ts).
const onBox = (box) => (does) => {
  if (does.alone) return sendBox(box, true);
  if (does.resume) return resumeIn(box);
  if (does.resumeOn) return resumeOn(box, does.resumeOn);
  return does.go ? frameUnit(does.go) : forkIn(box, does.fork);
};
// The replies the session page holds, each its quote over a field of its own, above the box's words. The page keeps what is typed in them; what
// it has not taken yet, as while it reloads, stays here (`box.typed`) and goes to it once it is back.
const repliesOn = (U): Box.Reply[] | null => sessionWin(U)?.waitingReplies?.() ?? null;
function passTyped(box) {
  const page = sessionWin(box.unit);
  // a page that has it holds its reload back until it is saved
  if (page?.waitingReply) for (const [id, words] of box.typed) Promise.resolve(page.waitingReply(id, words)).then(() => { if (box.typed.get(id) === words) box.typed.delete(id); });
}
function showReplies(box) {
  passTyped(box);
  const list = repliesOn(box.unit);
  if (!list) return;
  for (const [id, { root, field }] of box.fields) if (!list.some((r) => r.id === id)) {
    if (document.activeElement === field) keyboardBack(box);
    root.remove();
    box.fields.delete(id);
    box.typed.delete(id);
  }
  for (const r of list) {
    const { field } = box.fields.get(r.id) ?? replyField(box, r);
    if (!box.typed.has(r.id) && field.value !== r.words) field.value = r.words;
  }
}
function takeOut(box, id) {
  box.typed.set(id, null);
  box.fields.get(id).root.hidden = true;
  showReplies(box);
  keyboardBack(box);
}
// The keyboard from a field that goes to the box's words; a phone's goes down.
const keyboardBack = (box) => (phone() ? (document.activeElement as HTMLElement)?.blur() : box.area.focus());
function replyField(box, r: Box.Reply) {
  const head = Object.assign(document.createElement("div"), { className: "quote" });
  head.append(...Box.replyHead(r).map((part) => mount(part, (does) => "goTo" in does ? sessionWin(box.unit)?.waitingReplied?.(does.goTo) : takeOut(box, does.takeOut))));
  const field = Object.assign(document.createElement("textarea"), { rows: 1, spellcheck: true, placeholder: "your reply; empty, the question is asked again", ariaLabel: `your reply to: ${r.quote}` });
  const root = Object.assign(document.createElement("div"), { className: "one" });
  root.append(head, field);
  field.addEventListener("input", () => { box.typed.set(r.id, field.value); passTyped(box); });
  field.addEventListener("keydown", (e) => boxKeys(box, e, () => sendBox(box)));
  takesFiles(field, (files) => attach(box, files, field));
  box.replies.append(root);
  const made = { root, field };
  box.fields.set(r.id, made);
  return made;
}

function showBox(box, u) {
  const { state, title } = Box.boxState(u, enterSends()), panes = Box.panesOf(u);
  showOffer(box, u);
  showReplies(box);
  box.root.dataset.state = state;
  for (const b of [box.pick, box.jump, box.close]) b.hidden = !panes;
  box.acts.hidden = !panes?.reached;
  box.jump.lastChild.textContent = panes?.jump ?? "";
  if (!box.closes) box.close.lastChild.textContent = panes?.close ?? "";
  if (Box.stays(box.held, u, performance.now())) return;
  box.held = null;
  box.how.classList.remove("refused");
  box.area.title = title ?? "";
  const parts = Box.under(boxNow(box.unit), stagedOn(box.unit)), needs = Box.needsYou(u, current);
  const howShown = JSON.stringify([parts, needs]);
  if (box.howDrawn !== howShown) {
    box.howDrawn = howShown;
    box.how.replaceChildren(...parts.map((part) => (typeof part === "string" ? part : mount(part, onBox(box)))));
    box.how.toggleAttribute("data-needs", needs);
  }
}
function actButton(className, words, title) {
  return mount(h("button", { type: "button", className, title }, icon(ACT_ICONS[className]), h("span", { textContent: words })));
}

// Drawn again only when the offer changes, or a click asked to be confirmed.
function showOffer(box, u) {
  const offer = Box.offerKey(u), confirming = box.confirming?.offer === offer && performance.now() < box.confirming.until, choice = choiceOf(u, targets.get(hostOf(box.unit)));
  const shows = Box.offerShows(u, confirming, choice, box.on);
  if (Box.offerOf(u)?.harness) needTargets(hostOf(box.unit));
  box.offer.hidden = !Box.offerOf(u);
  if (box.offer.dataset.shows === shows) return;
  box.offer.dataset.shows = shows;
  box.offer.replaceChildren(...Box.offerRow(u, confirming, choice, box.on).map((part) => mount(part, (does, e) => {
    if ("handOff" in does) return handOff(box, does.handOff, does.as, does.on);
    if ("pick" in does) {
      const select = e.target as HTMLSelectElement;
      box.on = repicked(choice, box.on, does.pick, select.value);
      showOffer(box, unit(box.unit));
      return box.offer.querySelector(`select[aria-label="${select.ariaLabel}"]`)?.focus();
    }
    if ("read" in does) { e.preventDefault(); return route(new URL(does.read, location.href).href, box.unit); }
    box.confirming = { offer, until: performance.now() + CONFIRM_MS };
    showOffer(box, unit(box.unit));
    setTimeout(() => showOffer(box, unit(box.unit)), CONFIRM_MS);
  })));
}

// One request of the box at a time, said under it until the hub answers; null where one is under way. `doing`: a launch, whose events say
// what its host is at.
async function requested(box, text, host, path, body, doing = null) {
  if (box.sending) return null;
  box.sending = true;
  box.held = { until: Infinity };
  box.howDrawn = null;
  box.how.classList.remove("refused");
  box.how.textContent = text;
  box.launch = doing && { ask: newAsk(), doing, inPane: path === "/api/hand-off" };
  const answer = await post(host, path, { ...body, ...(doing && { ask: box.launch.ask }) });
  box.sending = false;
  box.launch = null;
  box.held = null;
  return answer;
}

async function handOff(box, { path, at, behind, unheard }: Partial<Handoff>, offer, on = undefined) {
  const from = current;
  const answer = await requested(box, Box.askingWords(offer, unit(box.unit), !!on),
    hostOf(box.unit), "/api/hand-off", { unit: box.unit, offer, path, at, behind, unheard, on, working: Box.working(unit(box.unit)) }, on ? "handing off" : null);
  if (!answer) return;
  if (answer.ok && offer === "hand-off") box.on = {};
  const { to, said: came, refused } = Box.handed(answer, offer);
  if (!to) {
    if (!refused) {
      if (came) said(box, came);
      await refresh([], hostOf(box.unit));
      return showBox(box, unit(box.unit));
    }
    const refusal = refuse(box, came.text, null);
    await refresh([], hostOf(box.unit));
    if (box.held === refusal) refusal.offer = Box.offerKey(unit(box.unit));
    return;
  }
  // a step refused after the /clear started a new context: the old one is gone, and the new one is where to act
  await refresh([], hostOf(box.unit));
  const finish = () => {
    if (current !== to) return came ? refuse(box, came.text) : tell(box, `handed off to session ${to.slice(0, 8)}`);
    focusBox();
    if (came) refuse(boxOf(to), came.text);
  };
  waitForUnit(to, { title: unit(box.unit)?.title ?? "", project: unit(box.unit)?.project ?? "", at: answer.at ?? null, frame: true, from, onLand: finish, listed: true });
}

// A refused hand-off stays said until the next click, or until what the box offers changes from what it offered
// once the refusal came, which the refusal's hold holds: none yet before the tab has read the units again (showBox).
function refuse(box, text, offer = Box.offerKey(unit(box.unit))) {
  box.held = { offer };
  box.howDrawn = null;
  box.how.textContent = text;
  box.how.classList.add("refused");
  return box.held;
}

function tell(box, text, refused = false, ms = refused ? 6000 : 2500) {
  box.held = { until: performance.now() + ms };
  box.howDrawn = null;
  box.how.textContent = text;
  box.how.classList.toggle("refused", refused);
  setTimeout(() => showBox(box, unit(box.unit)), ms);
}
const said = (box, { text, refused, ms }: Box.Said) => tell(box, text, refused, ms);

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
  const replies = Object.assign(document.createElement("div"), { className: "replies" });
  composer.append(replies, line, foot);
  root.append(bar, composer, picker);
  const box = { unit: U, root, how, offer, area, replies, fields: new Map(), typed: new Map(), acts, pick, jump, close, held: null, sending: false, closes: null, stuck: null, on: {}, unsaved: unsaved !== null };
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
  area.addEventListener("keydown", (e) => boxKeys(box, e, (alone) => sendBox(box, alone)));
  takesFiles(area, (files) => attach(box, files));
  showBox(box, unit(U));
  syncDraft(box);
  return box;
}

// Only the user's own Enter sends, never one a page in the tab made up.
function boxKeys(box, e, send) {
  const does = e.isTrusted && !e.isComposing && Box.boxKey(e, enterSends(), reviewing(box.unit));
  if (!does) return;
  e.preventDefault();
  if (does === "leave review") closeReview(box);
  else if (does !== "nothing") send(does === "alone");
}

// An action, to the hub of the host it acts on: a JSON body names its unit as the tab keys it, and the answer names a
// unit as the tab keys it.
const post = (host, path, body, type = "application/json") =>
  hubFetch(base(host) + path, { method: "POST", headers: { "Content-Type": type, "X-Hub-Token": TOKEN },
    body: type === "application/json" ? JSON.stringify(outgoing(body)) : body })
    .then(async (r) => hosted(host, { ok: r.ok, ...(await r.json().catch(() => ({ error: `the hub answered ${r.status}` }))) }),
      () => ({ ok: false, error: "the hub is down; nothing was sent" }));
// One the tab makes by itself, in its turn among the host's changes.
const postAlone = (host, path, body) => alone("change", host, () => post(host, path, body));

async function sendBox(box, alone = false) {
  if (!alone && box.fields.size && !repliesOn(box.unit)) return tell(box, "not sent: the session page, which keeps your replies, is still loading", true);
  const text = box.area.value, staged = stagedOn(box.unit), sends = (alone) => Box.sends(text, { stuck: box.stuck?.typed ?? null, alone, reviewing: reviewing(box.unit), staged, replies: repliesOn(box.unit)?.length });
  let does = sends(alone);
  if (does === "review") does = openReview(box) ? null : sends(true); // a page of an mx from before it has no review
  if (does === "enter") return enterAgain(box);
  if (does === "batch") return sendBatch(box.unit);
  if (does !== "words") return;
  if (reviewing(box.unit)) closeReview(box);
  const answer = await typeInto(box, text, text), left = stagedOn(box.unit);
  if (answer.ok && left) said(box, Box.sentSaid(answer, left));
}

// The session page's review, by the page's own controls, the keyboard staying in the box; on a phone it goes down, so
// the review has the room. Opening answers whether the review shows: a page of an mx from before it has none.
const reviewing = (U) => !!sessionWin(U)?.waitingReviewing?.();
const typedIn = (box): HTMLElement => [...box.fields.values()].find(({ field }) => field === document.activeElement)?.field ?? box.area;
function openReview(box) {
  const field = typedIn(box); // the page takes the focus as it opens
  sessionDoc(box.unit)?.querySelector('[data-act="review"]')?.click();
  phone() ? field.blur() : field.focus();
  return reviewing(box.unit);
}
function closeReview(box) {
  const field = typedIn(box);
  sessionDoc(box.unit)?.getElementById("card-dialog")?.click(); // its backdrop, which closes a card under the review too
  field.focus();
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
  const { state, say } = Box.boxState(unit(box.unit), enterSends(), peers.length > 0);
  if (state === "blocked" || state === "none") { tell(box, say, true); return { ok: false, error: say }; }
  box.sending = true;
  const answer = await post(hostOf(box.unit), route, body);
  box.sending = false;
  if (answer.ok || "stuck" in answer) box.stuck = answer.stuck ? { text, typed, then } : null; // a hub that never answered knows nothing of it
  if (!answer.ok) { said(box, Box.sentSaid(answer)); return answer; }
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
  keepSent(box.unit, [...sentOf(box.unit), { text, at: Date.now(), seen: doc ? Sent.shownAs(pageShows(doc), text) : 0 }]);
  showSent(box.unit);
  said(box, Box.sentSaid(answer));
  return answer;
}

// What a unit's session page (the mx plugin's page.js) asks of the tab for what waits on the user: what they staged on
// its items, kept by the session's hub (POST /api/staged), the box's words, and the send from its review of the batch,
// which carries those words below the batch. The page is the plugin's own render, whose records' markdown carries no
// markup of its own, so its script is trusted with the staging; a send still wants the user's own key or click in it,
// as the box's Enter does. A window no unit frames as its session page is refused.
// None while its frame shows the browser's own error page (loadFailed), or one on another origin.
const sessionWin = (U) => { const f = sessionPages.get(U)?.element.querySelector("iframe"); return f?.contentDocument ? f.contentWindow : null; };
const unitOfPage = (win) => [...sessionPages.keys()].find((U) => sessionWin(U) === win);
// How many answers are staged on U's session page; a page of an mx from before staging has none.
const stagedOn = (U) => sessionWin(U)?.waitingStaged?.() ?? 0;
// Each act on the unit whose session page `win` is; a window no unit holds gets a refusal.
const ofUnit = (act) => (win, ...rest) => {
  const U = unitOfPage(win);
  return U === undefined ? { ok: false, error: "no unit holds this page as its session page" } : act(U, win, ...rest);
};
// The context a session page is of, which its unit's session may have gone on from: what is staged is kept by the page's own.
const pageKey = (U, win) => win.document.getElementById("session-id")?.dataset.session ?? keyOf(U);
// What the page of the drain has the drain do: framed, it holds no token to act with.
window.hubDrain = (win, args) => (framed.get(win.frameElement)?.params.url === Pages.DRAIN ? post(home, "/api/drain", { args })
  : { ok: false, error: "the tab shows no page of the drain in this frame" });
window.hubWaiting = {
  holds: (win) => unitOfPage(win) !== undefined,
  restaged: ofUnit((U) => showBox(boxOf(U), unit(U))), // the page has read what it staged: the box counts it
  load: ofUnit((U, win) => postAlone(hostOf(U), "/api/staged", { unit: pageKey(U, win) })),
  save: ofUnit((U, win, doc) => {
    showBox(boxOf(U), unit(U));
    return postAlone(hostOf(U), "/api/staged", { unit: pageKey(U, win), staged: doc, by: TAB });
  }),
  // the same of another session's page, one that took an item over from this one or that this one took it over from; `by` no tab, so that one showing it hears
  stagedOf: ofUnit((U, win, session) => postAlone(hostOf(U), "/api/staged", { unit: session })),
  stageOn: ofUnit((U, win, session, doc) => postAlone(hostOf(U), "/api/staged", { unit: session, staged: doc, by: null })),
  words: ofUnit((U) => boxOf(U).area.value),
  boxed: ofUnit((U) => boxOf(U).root.dataset.state !== "none"), // whether the box shows the page's replies, for the user to type in
  reply: ofUnit((U, win, id) => { const box = boxOf(U); showReplies(box); box.fields.get(id)?.field.focus(); }),
  drop: ofUnit((U, win, file) => saveFile(hostOf(U), keyOf(U), file)), // answers {ok, path}, or {ok: false, error}
  send: ofUnit(async (U, win) => {
    if (!(Date.now() - (gestured.get(win.document) ?? 0) < GESTURE_MS)) return { ok: false, error: "a send wants your own key or click on the page" };
    return sendBatch(U);
  }),
};
// The batch staged on U's session page with the box's words below it, as one message; the lines that went leave the
// page's cards.
function sendBatch(U) {
  const batch = sessionWin(U).waitingBatch(), box = boxOf(U), typed = box.area.value, text = Box.batchWith(batch, typed);
  if (!text) return { ok: false, error: "nothing to send" };
  return typeInto(box, text, typed, async () => {
    if (!batch) return;
    const inBox = box.root.contains(document.activeElement);
    await sessionWin(U)?.waitingSent?.(batch); // the page as it is now: a render may have reloaded it while the send was under way
    if (inBox && !phone()) box.area.focus(); // the page takes the keyboard to its tasks
  });
}

// What the box sent that the session page does not show yet (sent.ts), kept per unit in localStorage, so a reload keeps it too, and dropped
// once the session ends.
const sentKey = (U) => `hub:sent:${lasting(U)}`;
const sentOf = (U) => JSON.parse(localStorage.getItem(sentKey(U)) || "[]");
const keepSent = (U, list) => list.length ? localStorage.setItem(sentKey(U), JSON.stringify(list)) : localStorage.removeItem(sentKey(U));
const sessionDoc = (U) => {
  try { return sessionWin(U)?.document ?? null; } catch { return null; }
};
const tellTurn = (U) => {
  try { sessionWin(U)?.turnTold?.(turnRuns(unit(U))); } catch {} // a page on another origin
};
const pageShows = (doc) => ({ yours: [...doc.querySelectorAll(".said.you .msg")].filter((m) => !m.closest("#hub-sent")).map((m) => m.textContent),
  ended: [...doc.querySelectorAll("[data-block][data-at]")].map((t) => t.dataset.at) });

const builder = (doc) => (tag, { dataset = {}, ...props }: Record<string, any> = {}, ...children) => {
  const e = Object.assign(doc.createElement(tag), props);
  Object.assign(e.dataset, dataset); // a read-only property of the element, set through
  e.append(...children);
  return e;
};
const addStyle = (doc, id, css) => doc.getElementById(id) || doc.head.append(Object.assign(doc.createElement("style"), { id, textContent: css }));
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

// `rendered`: the page is one the messages have not been held against yet.
function showSent(U, doc = sessionDoc(U), rendered = true) {
  if (!ready(doc)) return;
  const u = unit(U);
  if (rendered || u?.state === "ended") keepSent(U, u?.state === "ended" ? [] : Sent.stillUnder(sentOf(U), pageShows(doc)));
  const list = sentOf(U), was = doc.getElementById("hub-sent");
  if (!list.length || !u) return was?.remove();
  const turn = Sent.sentTurn(list, u, !!was && !was.querySelector(".said-text").classList.contains("clamped") && !!was.querySelector(".more"));
  if (was?.dataset.drawn === JSON.stringify(turn)) return;
  addStyle(doc, "hub-block-style", BLOCK_STYLE);
  addStyle(doc, "hub-sent-style", SENT_STYLE);
  const section = mount(turn, () => {
    const text = section.querySelector(".said-text");
    text.classList.toggle("clamped");
    showSent(U, doc, false);
  }), turns = doc.querySelector(".turns");
  section.dataset.drawn = JSON.stringify(turn);
  was ? was.replaceWith(section) : turns ? turns.prepend(section) : doc.body.append(section);
  doc.defaultView.linkQuotes?.(section);
  const text = section.querySelector(".said-text");
  if (text.classList.contains("clamped") && text.scrollHeight <= text.clientHeight + 2) {
    text.classList.remove("clamped");
    section.querySelector(".more").remove();
  }
}

// What an idle session waits on (runs.ts), at the top of its session page's turns, under what the box sent. Drawn again only when what it
// says changes, since the rail redraws on every event, and left open where the reader opened it.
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

function showRuns(U, doc = sessionDoc(U)) {
  if (!ready(doc)) return;
  const block = runsBlock(unit(U), now()), was = doc.getElementById("hub-runs");
  if (!block) return was?.remove();
  if (was?.dataset.drawn === JSON.stringify(block)) return;
  addStyle(doc, "hub-block-style", BLOCK_STYLE);
  addStyle(doc, "hub-runs-style", RUNS_STYLE);
  const section = mount(block), sent = doc.getElementById("hub-sent"), turns = doc.querySelector(".turns");
  section.dataset.drawn = JSON.stringify(block);
  section.open = !!was?.open;
  was?.remove();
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
  .hub-phone .hub-tools .zoom, .hub-phone .hub-tools .ran, .hub-phone kbd:not(.n), .hub-phone .bar [aria-label^="about this page"] { display: none; }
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
  tools.querySelector(".zoom .pct").textContent = percent(sideZooms.session);
  const ctx = tools.querySelector(".ctx"), c = unit(U)?.context;
  drawState(tools.querySelector(".state"), unit(U));
  drawPlace(U, doc, where);
  tools.querySelector(".ran").textContent = [c?.model, c?.effort].filter(Boolean).join(" · ");
  const drawn = c ? `${Math.floor(c.used_percentage ?? 0)} ${c.total_input_tokens}` : "";
  if (ctx.dataset.drawn !== drawn) {
    ctx.dataset.drawn = drawn;
    const use = c && mount(contextUse(c));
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

const attach = (box, files, into = box.area) => saveInto(into, hostOf(box.unit), keyOf(box.unit), files, (text, refused) => tell(box, text, refused));

// `files` saved as saveFile saves one, their paths put into
// `area` in place of what was selected as they came; `say` reports how it goes. Typing goes on meanwhile: the place moves
// with the text around it, and the cursor stays where the typing has it.
let pastes = 0, putting = 0; // counted, so of two at one place the later's path goes after the earlier's, whichever is saved first
async function saveInto(area, host, key, files, say) {
  const n = ++pastes;
  area.focus();
  let place = { from: area.selectionStart, to: area.selectionEnd, was: area.value };
  const edited = () => { place = Insert.edited(place, area.value, area.selectionEnd, putting && putting < n); };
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
  if (!paths.length) return say(refused.join("; "), true), paths;
  const { put, selection } = Insert.putIn(place, paths, [area.selectionStart, area.selectionEnd]);
  putting = n;
  if (document.activeElement === area) { // the browser's own editing, which ctrl+z undoes
    area.setSelectionRange(place.from, place.to);
    document.execCommand("insertText", false, put);
  } else { // you went elsewhere: the keyboard stays there
    area.setRangeText(put, place.from, place.to);
    area.dispatchEvent(new Event("input", { bubbles: true }));
  }
  putting = 0;
  area.setSelectionRange(...selection);
  if (refused.length) say(refused.join("; "), true);
  else say(`saved: ${paths.join(" ")}`);
  return paths;
}

// Going to a session's tmux pane and closing it there; the hub does each, and refuses, saying why, where it cannot.
// Where no pane holds the session these say so without asking the hub; a close refuses a session at work before
// it asks to be confirmed, the hub refusing again should it have started work since.
async function jumpTo(box) {
  const why = paneRefusal(unit(box.unit));
  said(box, Box.jumpedSaid(why ? { ok: false, error: why } : await post(hostOf(box.unit), "/api/jump", { unit: box.unit })));
}

function disarm(box) {
  box.closes = null;
  box.close.classList.remove("armed");
  showBox(box, unit(box.unit));
}
function arm(box, runs) {
  const closes = box.closes = { until: performance.now() + CONFIRM_MS, force: runs.length > 0 };
  box.close.classList.add("armed");
  box.close.lastChild.textContent = Box.closeAsks(unit(box.unit), runs);
  setTimeout(() => { if (box.closes === closes) disarm(box); }, CONFIRM_MS);
}
async function closePanes(box) {
  const does = Box.closePress(unit(box.unit), box.closes, performance.now());
  if ("ask" in does) return arm(box, does.ask);
  if (box.closes) disarm(box);
  if ("refused" in does) return tell(box, does.refused, true);
  const answer = await post(hostOf(box.unit), "/api/close-panes", { unit: box.unit, ...(does.force && { force: true }) });
  if (answer.ok && answer.closed?.length) keepChange(box.unit, answer.at, (s) => { const u = s.units.find((x) => x.unit === box.unit); if (u) Object.assign(u, { state: "ended", panes: [], pane: null }); });
  const then = Box.closedDoes(answer);
  "ask" in then ? arm(box, then.ask) : said(box, then.said);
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
  const from = current;
  const answer = await requested(box, "resuming: started in a new tmux window, waiting for the session to register there", hostOf(box.unit), "/api/resume", { unit: box.unit }, "resuming");
  if (!answer) return;
  if (answer.went) return goneTo(box, answer);
  if (answer.ok) {
    await refresh([box.unit], hostOf(box.unit));
    const listed = read.units.some((u) => u.unit === box.unit);
    const readAt = hostReadAt(hostOf(box.unit));
    if (typeof answer.at === "number" && (!listed || (typeof readAt === "number" && readAt < answer.at && unit(box.unit)?.state === "ended"))) {
      waitForUnit(box.unit, { title: unit(box.unit)?.title ?? "", project: unit(box.unit)?.project ?? "", at: answer.at, frame: !listed, from });
    }
  }
  said(box, Box.resumedSaid(answer));
  return answer.ok || !!answer.pane; // started in a window, it may still register there: a second click would be refused while it runs
}

// A resume, move or fork under way says in its box, and a start on its row in the rail, what its host is at. Each request names itself
// (`ask`), which its host's events carry, as several may load at once.
let launches = 0;
const newAsk = () => `${TAB}-${++launches}`;
function launchAt({ phase, ask, unit }) {
  if (!Box.launchWords(phase)) return;
  for (const box of boxes.values()) if (ask && box.launch?.ask === ask) box.how.textContent = `${box.launch.doing}: ${Box.launchWords(phase, box.launch.inPane)}`;
  const s = ask && starts.get(ask);
  if (!s || s.error) return;
  Object.assign(s, { phase, unit: keyIn(s.host, unit) });
  render();
}

// A session of a host that does not answer is forked onto this tab's host from the copy this host pulled of it, under a
// new id: at once where the copy is of an ended session, else once the box has named the pull and asked again.
async function forkIn(box, pulled = null) {
  const u = unit(box.unit), from = current;
  if (!u?.copy) return;
  const answer = await requested(box, `forking onto ${home}: started on the copy in a new tmux window, waiting for the fork to register there`,
    home, "/api/fork", { host: u.host, session: u.session, ...(pulled !== null && { pulled }) }, `forking onto ${home}`);
  if (!answer) return;
  if (answer.confirm) {
    const asked = Box.forkAsks(answer);
    said(box, asked.said);
    return box.how.append(mount(asked.go, onBox(box)));
  }
  if (!answer.ok) return said(box, Box.forkedSaid(answer));
  await refresh();
  waitForUnit(answer.unit, { title: u.title, project: u.project ?? "", at: answer.at ?? null, frame: true, from });
  note(`forked ${u.title} onto ${home} in tmux pane ${answer.pane}${answer.said ? `; ${answer.said}` : ""}`);
}

// A session moves to another host under its own id by a release from the host it runs on (container-hub's
// docstring): the receiving host's hub asks for it, pulls it, and takes it over. Only an idle or ended session moves,
// between this tab's host and a peer that answers; a click asks to be confirmed, as a close does.
const answering = () => (read.hosts ?? [{ host: home, unreachable: null, stale: null, read_at: null }]).filter((h) => !unreadHost(h)).map((h) => h.host);
// Where a session runs, its profile and its host, as a chip on its session page's account label (#session-account);
// a click opens the places it may move to under it, each profile with its week's usage and each host with its free
// slots and its sessions at work, read from each host's hub at each opening (/api/move-targets). A click on one arms
// it, a second moves the session there; esc closes. A session that may not move keeps its label as the page wrote it.
const targets = new Map(); // each answering host's {profiles, harnesses, slots}, as its hub last said
function readTargets(host) {
  return readFrom(host, "/api/move-targets").then((o) => { if (o) { targets.set(host, o); drawTools(); if (current && hostOf(current) === host) showBox(boxOf(current), unit(current)); } });
}
const needTargets = (host) => { if (!targets.has(host)) targets.set(host, null), readTargets(host); };
const moveMenu = { U: null, doc: null, moving: null }; // the menu open, in which unit's page; `moving` the row armed
document.addEventListener("pointerdown", (e) => { if (moveMenu.U && !e.target.closest?.("#hub-place, #session-account")) closePlace(); }, true);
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
  if (moveMenu.U === U && !Place.movable(u)) closePlace();
  if (!Place.movable(u)) {
    if (label?.dataset.hub === "made") label.previousElementSibling?.remove(), label.remove();
    else if (label && "plain" in label.dataset) label.replaceChildren(label.dataset.plain), delete label.dataset.plain, delete label.dataset.drawn;
    return;
  }
  const host = hostOf(U), open = moveMenu.U === U;
  if (!label) { // a page that names no account: the hub's own label, where the page's would be
    label = mount(h("span", { id: "session-account", className: "account", dataset: { hub: "made" } }));
    if (doc === document) where.querySelector(".zoomer").before(mount(h("span", { className: "sep" })), label); // the row over the sidebar
    else where.append(...(where.textContent.trim() ? [mount(h("span", { className: "sep hub-sep", textContent: "|" }))] : []), label);
  } else if (!("plain" in label.dataset) && label.dataset.hub !== "made") label.dataset.plain = label.textContent;
  needTargets(host);
  if (open) Place.moveTargets(u, home, answering()).forEach(needTargets); // one that began to answer with the menu open
  addStyle(doc, "hub-place-style", placeStyle(doc));
  const drawn = Place.chip(placesNow(u), open), had = label.querySelector(".hub-chip"), shows = JSON.stringify([U, drawn]); // the row over the sidebar is every unit's
  if (label.dataset.drawn !== shows) {
    label.dataset.drawn = shows;
    const kept = !!had && doc.activeElement === had;
    label.replaceChildren(mount(drawn, () => (moveMenu.U === U ? closePlace(true) : openPlace(U, doc))));
    if (kept) label.querySelector(".hub-chip").focus();
  }
  const chip = label.querySelector(".hub-chip");
  if (open) {
    const menu = moveMenu.doc === doc ? null : moveMenu.doc.getElementById("hub-place"); // opened before this page was there: it goes along
    const at = menu && moveMenu.doc.activeElement?.closest("#hub-place, #session-account") && moveMenu.doc.activeElement;
    menu?.remove();
    moveMenu.doc = doc;
    drawMenu(U, doc, chip);
    if (at) (doc.querySelector(`#hub-place [data-what="${CSS.escape(at.dataset.what ?? "")}"]`) ?? chip).focus();
  }
}
const placesNow = (u) => ({ u, home, answering: answering(), targets, units: read.units ?? [], usage: read.usage ?? [], names: read.accounts ?? {}, armed: moveMenu.moving?.what ?? null, now: now() });
function openPlace(U, doc) {
  closePlace();
  Object.assign(moveMenu, { U, doc, moving: null });
  for (const host of new Set([hostOf(U), ...Place.moveTargets(unit(U), home, answering())])) readTargets(host); // the slots and the usage as they are now
  drawTools();
  doc.getElementById("hub-place")?.querySelector(".row:not([aria-current])")?.focus();
}
function closePlace(refocus = false) {
  const { doc } = moveMenu;
  Object.assign(moveMenu, { U: null, doc: null, moving: null });
  doc?.getElementById("hub-place")?.remove();
  const chip = doc?.querySelector("#session-account .hub-chip");
  chip?.setAttribute("aria-expanded", "false");
  if (chip) delete chip.closest("#session-account").dataset.drawn; // it is no longer the chip drawn for the open menu
  if (refocus) chip?.focus();
}
function drawMenu(U, doc, chip) {
  let pop = doc.getElementById("hub-place");
  if (!pop) {
    pop = mount(h("div", { id: "hub-place", className: "hub-place", role: "menu" }));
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
  pop.replaceChildren(...Place.menu(placesNow(unit(U))).map((part) => mount(part, (does) => {
    if ("menu" in does || !armed(moveMenu, does.to)) return;
    closePlace();
    "profile" in does ? moveProfile(boxOf(U), does.profile) : moveIn(boxOf(U), does.host);
  })));
  const r = chip.getBoundingClientRect(), width = pop.offsetWidth;
  pop.style.left = `${Math.max(6, Math.min(r.left - 6, doc.documentElement.clientWidth - width - 6))}px`;
  pop.style.top = `${r.bottom + 6}px`;
  if (focused) pop.querySelector(`[data-what="${CSS.escape(focused)}"]`)?.focus(); // drawn anew, it keeps the keyboard
}
async function moveProfile(box, p) {
  const u = unit(box.unit), doing = `moving to profile ${p.name}`;
  if (!u) return;
  const answer = await requested(box, `${doing}: ${u.state === "idle" ? "its pane closed, " : ""}its transcript and page copied there, and resumed under it in a new tmux window`,
    hostOf(box.unit), "/api/move-profile", { unit: box.unit, to: p.dir }, doing);
  if (!answer) return;
  if (answer.went) return goneTo(box, answer);
  if (answer.moved) {
    keepChange(box.unit, answer.at, (s) => { const x = s.units.find((y) => y.unit === box.unit); if (x) Object.assign(x, { account: answer.moved, dismissed: false, ...(answer.ok ? {} : { state: "ended", panes: [], pane: null }) }); });
    await refresh([box.unit], hostOf(box.unit));
  }
  said(box, Box.profileMovedSaid(answer, p.name));
}
function armed(holder, what) {
  if (holder.moving?.what === what && performance.now() < holder.moving.until) return !(holder.moving = null);
  holder.moving = { what, until: performance.now() + CONFIRM_MS };
  setTimeout(() => { if (holder.moving?.what === what && performance.now() >= holder.moving.until) { holder.moving = null; render(); } }, CONFIRM_MS);
  render();
  return false;
}
async function moveIn(box, to) {
  const u = unit(box.unit), from = current;
  if (!u) return;
  const answer = await requested(box, `moving to host ${to}: ${u.host} releases the session, then ${to} pulls it and takes it over`, to, "/api/receive", { host: u.host, unit: box.unit });
  if (!answer) return;
  if (answer.went) return goneTo(box, answer);
  if (answer.ok) await Promise.all([refresh([], u.host), refresh([], to)]);
  const stopped = Box.movedSaid(answer, to);
  if (stopped) return said(box, stopped);
  waitForUnit(keyIn(to, u.session), { title: u.title, project: u.project ?? "", at: answer.at ?? null, frame: true, from });
  note(`moved ${u.title} to ${to}; resume it there from its row`);
}
async function resumeOn(box, to) {
  const u = unit(box.unit), from = current;
  if (!u) return;
  const answer = await requested(box, `resuming on ${to}: it takes the session over, and starts it in a new tmux window there`, to, "/api/resume", { unit: u.session }, `resuming on ${to}`);
  if (!answer) return;
  if (answer.went) return goneTo(box, answer);
  if (!answer.ok) return said(box, Box.resumedOnSaid(answer, to));
  await Promise.all([refresh([], u.host), refresh([], to)]);
  waitForUnit(keyIn(to, u.session), { title: u.title, project: u.project ?? "", at: answer.at ?? null, frame: true, from });
  note(`resumed ${u.title} on ${to} in tmux pane ${answer.pane}${answer.said ? `; ${answer.said}` : ""}`);
}
// At the rail's foot, for a host about to shut down: every idle or ended session of one host moved to another in one
// step, each of the others refused, saying which.
const hostMoving: { sending?: boolean; moving?: { what: string } | null } = {};
async function moveHost(from, to) {
  if (hostMoving.sending || !armed(hostMoving, `${from}>${to}`)) return;
  hostMoving.sending = true;
  note(`moving ${from}'s sessions to ${to}…`);
  const answer = await post(to, "/api/receive", { host: from });
  hostMoving.sending = false;
  if (answer.ok) await Promise.all([refresh([], from), refresh([], to)]);
  note(Box.hostMovedSaid(answer, from, to));
}

// ---- the form that starts a session (start.ts), read from each answering host's hub at each opening

const starter = $("starter").querySelector(".card");
let start = Start.empty("");
const offering = {
  asked: new Map(), // each host's offer as it comes
  at: null, // `acted` at the opening
  dir: null, // the host and the path asked about
  heard: null, // settles once that is answered
  why: null, // why no start can go, as last said
  starting: false, // a start waits for that answer
};
const savedOn = new Map(); // the path of each file put into a first prompt -> the host it was saved on
// The form as it is from here on, drawn, and its host's hub asked about a path no project there is at.
function toForm(form) {
  start = form;
  if ($("start-line").value !== form.line) $("start-line").value = form.line;
  drawStarter();
  const why = Start.blocked(form), ask = Start.dirAsked(form);
  if (why !== offering.why) say((offering.why = why) ?? "", !!why);
  if (!Start.sameDir(ask, offering.dir) && (offering.dir = ask)) offering.heard = askDir(ask);
}
async function askDir(asked) {
  const answer = await readFrom(asked.host, `/api/dir?path=${encodeURIComponent(asked.path)}`, () => Start.sameDir(Start.dirAsked(start), asked)); // null once typed on
  if (answer && Start.sameDir(Start.dirAsked(start), asked)) toForm(Start.dirAnswered(start, asked, answer.dir));
}
const rowOf = (k) => starter.querySelector(`.pick[data-k="${k}"]`);
const toPlace = (place) => (place === "line" ? $("start-line") : place === "prompt" ? $("start-prompt") : rowOf(place)).focus();
const onStart = (what) => {
  if (what.profiles) return toggleProfiles();
  if (what.complete) { $("start-line").focus(); return toForm(Start.completed(start, what.complete)); }
  if (what.pick) return choose(what.pick, what.value);
  toForm(Start.took(start, what.take));
  toPrompt();
};
// The keyboard goes to the first prompt once a project is settled on, a phone's folding with the list.
const toPrompt = () => (TOUCH.matches ? $("start-line").blur() : $("start-prompt").focus());
function drawStarter() {
  const list = $("start-projects"), offered = Start.completions(start);
  list.hidden = start.taken;
  starter.querySelector(".cols").hidden = start.taken || !!offered;
  $("start-line").setAttribute("aria-expanded", String(!start.taken));
  list.replaceChildren(...projectList(start, Date.now() / 1000).map((li) => mount(li, onStart)));
  if (!offered) list.querySelector(".picked")?.scrollIntoView({ block: "nearest" });
  if (!Start.takesProfile(start)) $("start-profiles").hidden = true;
  Start.ROWS.forEach(drawRow);
  starter.querySelector(".comp").style.setProperty("--ink", inkOf(start));
}
function drawRow(k) {
  const row = rowOf(k);
  if (k === "profile") row.hidden = !Start.takesProfile(start);
  for (const drawn of row.querySelectorAll(":scope > :not(.other)")) drawn.remove(); // the field stays in place, and so keeps the keyboard
  row.prepend(...pickRow(start, k, !$("start-profiles").hidden).map((part) => mount(part, onStart)));
}
function choose(k, value) {
  if (value === Start.OTHER) {
    otherModel.hidden = false;
    return otherModel.focus();
  }
  if (k === "model") otherModel.value = ""; // the option picked is the model, not the name being typed
  toForm(Start.picked(start, k, value));
  if (document.activeElement !== rowOf(k)) rowOf(k).focus();
}
// a press on what is drawn, or on a button at the foot, takes no keyboard: the model's field going at it would move the
// button from under the pointer before the click
starter.addEventListener("mousedown", (e) => { if (e.target.closest("#start-projects li, .pick button, .foot button")) e.preventDefault(); });
for (const k of Start.ROWS) rowOf(k).addEventListener("keydown", (e) => {
  if (e.target === otherModel) return otherModelKey(e);
  if (e.target !== rowOf(k) || e.ctrlKey || e.altKey || e.metaKey) return;
  const option = Start.optionAt(Start.options(start, k), e.key), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!option && !step && !["ArrowLeft", "ArrowRight", "Enter"].includes(e.key)) return; // a row is never stepped through
  e.preventDefault();
  if (option) choose(k, option.value);
  else if (step) toPlace(Start.rowFrom(start, k, step));
  else if (e.key === "Enter") toPlace("prompt");
});
// The model row's field for another model's name: shown while it has the keyboard, and the name in it taken as it goes.
const otherModel = starter.querySelector(".other");
otherModel.addEventListener("blur", () => {
  if (document.activeElement === otherModel) return; // the window lost the keyboard
  const name = otherModel.value.trim();
  otherModel.hidden = true;
  otherModel.value = "";
  if (name) toForm(Start.picked(start, "model", name));
});
function otherModelKey(e) {
  if (e.key === "Enter" && !e.ctrlKey) { e.preventDefault(); rowOf("model").focus(); }
  else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); otherModel.value = ""; rowOf("model").focus(); }
}

$("start-line").addEventListener("input", () => toForm(Start.typed(start, $("start-line").value)));
$("start-line").addEventListener("click", () => { if (start.taken) toForm({ ...start, taken: false }); });
$("start-line").addEventListener("keydown", (e) => {
  if (e.altKey || e.metaKey || e.isComposing) return; // ctrl+alt is the hub's
  const does = Start.lineKey(start, e.key, e.ctrlKey, e.shiftKey);
  if (!does) return;
  e.preventDefault();
  if (does.form !== start) toForm(does.form);
  if (does.to === "prompt") toPrompt();
  else if (does.to) toPlace(does.to);
});
$("start-prompt").addEventListener("keydown", (e) => {
  if (e.key === "ArrowUp" && !e.ctrlKey && !e.altKey && $("start-prompt").selectionEnd === 0) { e.preventDefault(); toPlace("mode"); }
});
starter.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.ctrlKey && !e.altKey) { e.preventDefault(); startSession(); }
});
starter.querySelector(".go").onclick = () => startSession();
// a phone has no file to paste or drop: its own picker gives one, which goes in as a dropped file does
const picker = starter.querySelector(".foot [type=file]");
starter.querySelector(".upload").onclick = () => picker.click();
picker.addEventListener("change", () => {
  if (picker.files.length) saveForStart([...picker.files]);
  picker.value = ""; // the same file picked again is a change too
});
takesFiles($("start-prompt"), saveForStart);
async function saveForStart(files) {
  const host = start.host;
  for (const path of await saveInto($("start-prompt"), host, "", files, say)) savedOn.set(path, host);
}
function say(text, refused = false) {
  const said = starter.querySelector(".say");
  said.textContent = text;
  said.classList.toggle("refused", refused);
}

// Opening it reads every answering host's offer; `repo`, as the homepage's start gives it, is the one whose checkout is taken.
async function openStarter(repo = null) {
  const card = $("starter");
  if (card.open) return (card.open = false);
  card.open = true;
  otherModel.value = "";
  otherModel.hidden = true;
  start = Start.empty(home); // a start submitted before the offers are read again finds no project picked
  $("start-line").value = "";
  $("start-projects").replaceChildren();
  say("");
  const hosts = answering(), at = offering.at = acted, asked = offering.asked = new Map(hosts.map((h) =>
    [h, readFrom(h, "/api/start")]));
  offering.dir = offering.heard = offering.why = null;
  for (const h of peers) if (!hosts.includes(h)) start = Start.withSilent(start, h, `${h} does not answer`);
  // This host's offer opens the form; a peer's joins it as it comes, bringing its defaults only where you did nothing yet.
  const offered = async (host) => {
    const o = await asked.get(host);
    if (offering.asked !== asked || !card.open) return;
    const without = o ? Start.tooOld(host, o) : `${host} does not answer`;
    if (without) {
      toForm(Start.withSilent(start, host, without));
      return o && !offering.why ? say(without, true) : undefined;
    }
    const untouched = offering.at === at && acted === at, anew = Start.setsAnew(start, untouched);
    if (anew) otherModel.value = "";
    toForm(Start.joined(start, host, o, hosts, untouched, repo));
    if (!anew) return;
    if (start.taken) toPrompt();
    else $("start-line").focus();
  };
  const others = hosts.filter((h) => h !== home).map(offered);
  await offered(home);
  if (!start.offers.size) await Promise.all(others);
  if (!start.offers.size && offering.asked === asked) { drawStarter(); say("no host's hub answers; nothing can start", true); }
}

// A submit hands the start to the rail at once: the form closes, cleared, and the start shows as a row where its session
// will be until the session lands there, its arrival washed; one the hub refused or that failed stays, in the alarm
// colour, saying why. Nothing takes you to it.
async function startSession() {
  if (document.activeElement === otherModel) rowOf("model").focus(); // which takes the name in it
  if (offering.starting) return;
  offering.starting = true;
  for (let heard = null; $("starter").open && Start.undecided(start) && heard !== offering.heard;) await (heard = offering.heard);
  offering.starting = false;
  if (!$("starter").open) return;
  const held = Start.submitted(start, $("start-prompt").value, newAsk(), savedOn);
  if ("refused" in held) return say((offering.why = held.refused), true);
  const id = held.start.ask, host = held.start.host;
  starts.set(id, { ...held.start, unhide: true });
  $("starter").open = false;
  $("start-prompt").value = "";
  render();
  const answer = await post(host, "/api/start", held.body), s = Start.answered(starts.get(id) ?? { ...held.start, unhide: true }, answer);
  if (!s.error && s.unit && !read.units.some((u) => u.unit === s.unit)) s.phase = "reading";
  if (starts.has(id) || s.error) starts.set(id, s); // its row back where its session's row took its place, the session having registered before it failed
  if (!s.error && answer.said) note(`started in ${s.shown} on ${host}; ${answer.said}`);
  await refresh([], host);
  if (s.error && s.prompt.trim()) keepPrompt(s);
  render();
  mayReloadTab();
}
const starts = new Map<string, Rows.Start>(); // ask -> a start under way or failed
const arrivals = new Map(); // unit -> when its start's row gave way to it, until its row's wash ends
// Show a newly started, resumed, forked, handed-off or linked unit as starting until a read holds it, then frame it if
// the user is still where they asked from.
function waitForUnit(U, { title = "", project = "", at = null, frame = true, from = current, onLand = null, listed = false }: { title?: string; project?: string; at?: number | null; frame?: boolean; from?: string | null; onLand?: (() => void) | null; listed?: boolean } = {}) {
  const host = hostOf(U), shouldFrame = frame && current === from;
  if (!Start.shouldWait(!!unit(U), at, hostReadAt(host))) {
    if (shouldFrame) frameUnit(U);
    onLand?.();
    return true;
  }
  const existing = [...starts.values()].find((s) => !s.error && s.unit === U);
  if (existing) {
    Object.assign(existing, { ...(shouldFrame && { frame: true, from }), ...(at != null && { at }), ...(onLand && { onLand }) });
  } else {
    const ask = newAsk();
    starts.set(ask, { ask, host, project, shown: Rows.projectNamed(project), title: title || `session ${keyOf(U).slice(0, 8)}`,
      harness: "", profile: "", model: "", effort: "", mode: "", prompt: "", phase: "reading", unit: U, at, frame: shouldFrame, from, onLand, listed, error: null });
  }
  render();
  return false;
}
// A failed start's first prompt, typed nowhere: into its session's box where it has one, else kept on its row, for start
// again to put in the form.
function keepPrompt(s) {
  if (s.unit && read.units.some((u) => u.unit === s.unit)) {
    const box = boxOf(s.unit);
    box.area.value = Start.belowTyped(box.area.value, s.prompt);
    keepDraft(box, 0);
    if (starts.has(s.ask)) starts.set(s.ask, { ...s, kept: "its first prompt is in the session's box" });
  }
}
// A start whose session the rail lists gives way to it; one whose read caught up without it goes; one that failed stays until dismissed.
function landStarts() {
  let unhid = false, changed = false;
  for (const [ask, s] of starts) {
    const res = Start.landingStart(s, read.units, state.units, hostReadAt(s.host), hiddenAccounts, current);
    if (res.gone) {
      starts.delete(ask);
      note(`the hub shows no such session (${keyOf(s.unit).slice(0, 8)})`);
      changed = true;
      continue;
    }
    if (!res.land) continue;
    changed = true;
    if (res.unhide) {
      hiddenAccounts.delete(res.unhide);
      localStorage.setItem("hub:accounts:hidden", JSON.stringify([...hiddenAccounts]));
      unhid = true;
    }
    starts.delete(ask);
    arrivals.set(s.unit, performance.now());
    const target = s.unit, from = s.from, onLand = s.onLand;
    if (res.frame) {
      queueMicrotask(() => { if (unit(target) && current === from) frameUnit(target); onLand?.(); });
    } else if (onLand) {
      queueMicrotask(() => onLand());
    }
  }
  if (unhid) { derive(); queueMicrotask(() => apply()); }
  return changed;
}
// The form again, as a failed start had it.
async function startAgain(s) {
  if (!$("starter").open) await openStarter();
  await offering.asked.get(s.host);
  const { prompt, stays } = Start.promptAgain($("start-prompt").value, s); // as typed by now
  if (!stays) starts.delete(s.ask);
  offering.at = null; // its picks are this start's, whatever offer comes later
  toForm(Start.again(start, s));
  if (start.taken) toPrompt();
  $("start-prompt").value = prompt;
  if (stays) say("the form holds another first prompt: this start's stays on its row");
  render();
}

// ---- the profiles, folded open under the profile row by its label or ctrl+alt+m, and away by either again or esc
async function toggleProfiles() {
  const fold = $("start-profiles");
  if (!$("starter").open) await openStarter();
  else if (!fold.hidden) return foldProfiles();
  if (!Start.takesProfile(start)) return say(`no profile to pick: ${Start.harnessOf(start).name} runs on its own sign-in`);
  fold.querySelector(".list").replaceChildren(...profileList(start).map((p) => mount(p)));
  fold.querySelector(".where").textContent = start.offers.size ? `On ${start.host}.` : "No host's hub answers.";
  fold.hidden = false;
  drawRow("profile");
}
function foldProfiles() {
  $("start-profiles").hidden = true;
  drawRow("profile");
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
  const { area } = boxOf(u.unit);
  if (document.activeElement === area) {
    takeKeyboard(area);
    return stepBox();
  }
  if (maximized?.kind === "panel") restore();
  if (SIDES.session.classList.contains("folded")) toggleSide("session");
  takeKeyboard(area);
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
});
$("board").onclick = () => (phone() && boardOf() ? openOnPhone(current, boardOf(), "board") : toggleBoard());
$("landscape").onclick = toggleLandscape;
$("start-button").onclick = () => openStarter();

// ---- each sidebar's zoom, one for everything it shows: the rail whole, and in the session sidebar every unit's session
// page and its box.
const sideZooms = Object.fromEntries(Object.keys(SIDES).map((name) => {
  const z = Number(localStorage.getItem(`wc:side:${name}:zoom`));
  return [name, isStep(z) ? z : 1];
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
  SIDES[name].querySelector(".zoomer .pct").textContent = percent(z);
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

let screen: Phone.Screen | null = null; // null until the tab is at phone width
let paged: Phone.Paged | null = null; // the page over the screens

function showScreen(to) {
  if (!screen) return; // the tab is starting, and startPhone says where
  if (to !== "rail" && !unit(current)) {
    const first = numbered()[0];
    if (!first) return note("no orchestrator runs");
    enter(first.unit);
  }
  const moved = screen !== to || paged || history.state?.unit !== lasting(current);
  screen = to;
  paged = null;
  record(moved ? "pushState" : "replaceState");
  drawPhone();
}

// A page opens over everything, where it can be framed; one that refuses to be opens as a browser tab.
function openOnPhone(U, url, title) {
  if (refuses(new URL(url, location.href).href)) return openAsTab(url);
  paged = { unit: U, url, title };
  record("pushState");
  drawPhone();
}

addEventListener("popstate", async (e) => {
  const asks = Links.listAsked(location.hash);
  if (begun && !e.state && asks) { record("replaceState"); return raiseQueue(asks); }
  const week = Links.drainAsked(location.hash);
  if (begun && !e.state && week !== null) { record("replaceState"); return showWeek(week); }
  // an address typed that differs in its fragment alone, which the browser loads nothing for, or a step taken before the tab started
  if (!e.state || !begun) return location.reload();
  const was: Phone.Step = e.state, here = () => history.state?.unit === was.unit, now = () => Hosts.named(state.units, was.unit)?.unit ?? was.unit;
  let U = now();
  if (Q.open !== was.queue) was.queue ? openQueue({ stepped: true }) : closeQueue({ stepped: true });
  if (U && !unit(U)) {
    const why = await seek(U, here);
    if (!here()) return; // you went on meanwhile
    U = now();
    if (!unit(U)) { // gone, or its account hidden
      note(why ?? `session ${keyOf(U).slice(0, 8)} is hidden on the rail`);
      screen = was.screen ? "rail" : null;
      paged = null;
      record("replaceState", { ...step(), unit: null });
      return goHome();
    }
  }
  if (!phone()) return U ? frameUnit(U) : goHome();
  if (U && U !== current) {
    enter(U);
  }
  screen = was.screen ?? "rail";
  paged = was.page && { ...was.page, unit: Hosts.named(state.units, was.page.unit)?.unit ?? was.page.unit };
  drawPhone();
});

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
  const u = unit(current), bar = Phone.barOf(state.units, u, current);
  for (const b of $("tabs").querySelectorAll("[data-screen]")) {
    if (b.dataset.screen === screen) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
    if (b.dataset.screen !== "rail") b.disabled = bar.none;
  }
  $("tabs").querySelector(".badge").textContent = `${bar.waiting}`;
  const session = $("tabs").querySelector('[data-screen="session"]');
  session.querySelector(".mark").replaceWith(markNow(u));
  session.querySelector(".label").textContent = bar.label;
  session.title = bar.title;
  $("tabs").querySelector('[data-screen="pages"] .count').textContent = `${bar.pages}`;
  $("queue-tab").querySelector(".count").textContent = `${Queue.waiting(queued, Q.project).length || ""}`;
}

// A page's title as its line on the session page says it, where the page is loaded and lists it; else the hub's.
function pageTitle(U, p) {
  const a = sessionDoc(U)?.querySelector(`#artefacts a[data-artefact="${CSS.escape(p.artefact)}"]`);
  return a?.textContent.trim() || titleOf(p);
}

function drawPages() {
  const u = unit(current), list = $("pages");
  const rows = u ? Phone.pagesList(u, (u.pages ?? []).map((p) => pageTitle(u.unit, p))) : [], drawn = JSON.stringify(rows);
  if (list.dataset.drawn === drawn) return;
  list.dataset.drawn = drawn;
  list.replaceChildren(...rows.map((row) => mount(row, (does) => ("tab" in does ? openAsTab(does.tab) : openOnPhone(does.over.unit, does.over.url, does.over.title)))));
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
    undrawn(iframe, paged.url);
    iframe.addEventListener("load", () => wire(iframe, view));
    was ? was.replaceWith(iframe) : holder.append(iframe);
    wireKeys(iframe, view);
  }
  holder.querySelector(".title b").textContent = paged.title;
  holder.querySelector(".title .v-meta").textContent = unit(paged.unit)?.title ?? "";
  const at = Phone.placeAmong(location.href, unit(paged.unit)?.pages, paged.url);
  holder.querySelector(".at").textContent = at;
  for (const b of holder.querySelectorAll(".back, .next")) b.hidden = !at;
}

function stepPage(by) {
  const next = Phone.pageBeside(location.href, unit(paged.unit)?.pages, paged.url, by);
  if (!next) return;
  paged = { unit: paged.unit, url: next.url, title: pageTitle(paged.unit, next) };
  record("replaceState");
  drawPhone();
}

for (const b of $("tabs").querySelectorAll("[data-screen]")) b.onclick = () => showScreen(b.dataset.screen);
$("queue-tab").onclick = () => openQueue();
$("page").querySelector(".shut").onclick = () => history.back();
$("page").querySelector(".back").onclick = () => stepPage(-1);
$("page").querySelector(".next").onclick = () => stepPage(1);

function startPhone(arrived) {
  const steps = Phone.startsAt(kept, current, !!asked, arrived ? { unit: arrived.group, url: arrived.url, title: titleOf(arrived) } : null);
  steps.forEach((to, i) => record(i ? "pushState" : "replaceState", to));
  ({ screen, page: paged } = steps.at(-1));
  drawPhone();
}

// A window made narrow, or wide again, changes layout as it is: the desk's layout gets back what it framed.
PHONE.addEventListener("change", () => {
  if (phone()) {
    if (!screen) screen = current ? "session" : "rail";
    record("replaceState");
  } else {
    paged = null;
    record("replaceState"); // back at its first step, the rail, the phone was in a unit the step does not name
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
  if (tab && !e.target.closest("button:not([data-trellis-part=tab])")) focusPanel(tab.dataset.view);
});
window.ws = ws;
window.wc = { get state() { return state; }, get current() { return current; }, get sending() { return sending; } };
ws.subscribe(() => render());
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
// answered for that unit, or in the unit you go to before that; the rail is there meanwhile. So it is while the address's
// session, which no unit holds, is sought.
let seeking = false;
function begin(sought = false) {
  if (begun) return;
  const tab = { asked, fragment: location.hash.slice(1), current, peers, settled, held: details, phone: phone(), had: sessionStorage.getItem(HAD_KEYBOARD),
    moved: waitedAt !== null && waitedAt !== acted };
  const waits = Opening.waits(tab, state.units);
  if (!waits && !seeking && !sought && current && location.pathname !== "/" && !read.units.some((u) => u.unit === current)) {
    seeking = true;
    seek(current, () => !begun).then((why) => {
      seeking = false;
      if (why) note(why);
      begin(true);
    });
  }
  if (waits || seeking) {
    if (phone()) screen = "rail";
    waitedAt ??= acted;
    apply();
    return tabDrawn();
  }
  begun = true;
  const { note: why, at, enters, arrived, front } = Opening.opens(tab, read.units, state.units, state.members);
  if (why) note(why);
  if (!at) localStorage.removeItem("hub:current");
  current = at;
  apply();
  record("replaceState");
  if (enters) current = null;
  if (at && tab.moved) { enter(at); frameCurrent(); }
  else if (at) frameUnit(at);
  if (front && ws.view(front)) focusPanel(front);
  if (phone()) tab.moved ? drawPhone() : startPhone(arrived);
  if (waitingAsked) raiseQueue(waitingAsked);
  if (weekAsked !== null) showWeek(weekAsked);
  painted().then(tabDrawn); // trellis mounts the pages meanwhile
}
if (answered) begin();

// A page that would lose what the user is typing (a diffview comment, say) answers reloadWouldLose(); it is
// reloaded once that answer is no, which the page says by calling pageFree, as a key or a click in it may end what it
// would lose.
const waiting = new Set<any>(); // the frames whose reload waits on pageFree, one each however often reopened meanwhile
const waitsToReload = (iframe) => !!iframe.contentWindow.reloadWouldLose?.() && !!waiting.add(iframe);
function reloadWhenFree(iframe) {
  if (!iframe?.isConnected) return waiting.delete(iframe);
  let w;
  try {
    w = iframe.contentWindow;
    // still on about:blank, its page not in yet: a reload now would cancel that load, so it waits for it
    if (w.location.href === "about:blank") return iframe.addEventListener("load", () => reloadWhenFree(iframe), { once: true });
    if (waitsToReload(iframe)) return;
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
// that serves it. A tab that runs other code reloads once that loses nothing and its wait is over (Events.reloadsIn), and
// its frames with it; another host's hub serves none of its code.
function newCode(ev, host?) {
  tellPages({ ...ev, base: base(host) });
  if (host || !ev.hub || ev.hub === CODE) return;
  codeDue = true;
  mayReloadTab();
}
// What it waits on ends with an event here: a key typed or a box left (the search or a reply emptied, or blurred), the
// start form closed, a start landed or its row dismissed, the hub answering a change or taking an answer of the queue's, or
// a frame's pageFree; or the tab going out of sight, and the timer of one nobody touches.
function mayReloadTab() {
  if (!codeDue || reloadTabWouldLose()) return;
  clearTimeout(reloadTimer);
  const wait = Events.reloadsIn({ pictured: HOLDS_TAB, hidden: document.hidden, untouched: performance.now() - touchedAt });
  if (wait) return void (reloadTimer = setTimeout(mayReloadTab, wait));
  // no reload carries a view transition; the fragment left out, since with one this would load nothing
  if (HOLDS_TAB) location.replace(location.pathname + location.search);
  else location.reload();
}
for (const type of ["input", "focusout"]) document.addEventListener(type, () => setTimeout(mayReloadTab), true); // once the focus has moved
$("starter").addEventListener("toggle", mayReloadTab);
document.addEventListener("visibilitychange", mayReloadTab);
function reloadTabWouldLose() {
  const frames = [...document.querySelectorAll("iframe")].some((f) => {
    try { return f.contentWindow.reloadWouldLose?.(); } catch { return false; } // a page on another origin cannot be asked
  });
  return Events.wouldLose({ search: $("search").value, reply: document.activeElement?.matches(".reply textarea") ? document.activeElement.value : "",
    answers: queueItems().map((i) => Q.drafts.get(i.id)), form: { open: $("starter").open, prompt: $("start-prompt").value }, starts: [...starts.values()], changes: [...pending], frames });
}

// A member of a unit the tab does not lay out, for the note an agent's open of it earns.
async function memberOf(U, mid) {
  try {
    const m = hosted(hostOf(U), await (await ask(hostOf(U), `${base(hostOf(U))}/api/u/${encodeURIComponent(keyOf(U))}`)).json()).members?.find((x) => x.id === mid);
    return m && { ...m, id: viewOf(U, m.id), mid: m.id, group: U };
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
  askDrain();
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
  loadFailed();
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
// A frame whose load found no hub shows the browser's own error page, whose document no script may read.
function loadFailed() {
  for (const f of document.querySelectorAll<HTMLIFrameElement>("iframe[src]")) if (!f.contentDocument && new URL(f.src).origin === location.origin) f.src = f.src;
}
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
function retryReading(host) {
  const { units, found: retryFound } = readingRetry(readingUnits, readingFound, host, net());
  for (const U of units) readingUnits.delete(U);
  if (units.length) Promise.all(units.filter((U) => unit(U)).map((U) => detail(U))).then(() => { derive(); draw(); });
  if (retryFound) { const s = readingFound; readingFound = null; goFound(s); }
}
function freshen(peer, ev) {
  // Ignore a peer's raw forwarded `fresh` event (no `heard_at`); only the relay's own `fresh` confirms its cache.
  if (peer && typeof ev.heard_at !== "number") return;
  const host = peer ?? home;
  freshTold.set(peer, { ev, at: ++tellings });
  const index = peer ? peerReads.get(peer) : ownRead;
  if (peer) heardPeer(peer, ev.heard_at);
  if (index && !index.unreachable) {
    const wasUnread = unreadHost({ unreachable: null, stale: index.stale ?? null });
    const changed = freshened(index, ev);
    if (peer) peerReads.set(peer, changed);
    else ownRead = changed;
    const settledPending = [];
    for (const p of [...pending]) if (settledBy(p, peer, changed)) { pending.delete(p); settledPending.push(p); }
    const nowUnread = unreadHost({ unreachable: null, stale: changed.stale ?? null });
    if (ownRead) {
      const h = read?.hosts?.find((x) => x.host === host);
      if (h) { h.stale = changed.stale ?? null; h.read_at = changed.read_at ?? null; }
      const startChanged = [...starts.values()].some((s) => s.host === host) && landStarts();
      if (freshDraws(settledPending, wasUnread, nowUnread, startChanged)) { merge(); draw(); }
      else drawStale();
    }
  }
  retryReading(host);
}
function listenTo(host) {
  const stream = hubStream(`${base(host)}/events`);
  peerStreams.set(host, stream);
  stream.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "code") return newCode(ev, host);
    if (ev.type === "numbers") return layOver(host, ev); // its rows keyed as the peer keys its units
    if (ev.type === "fresh") return freshen(host, ev);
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
    heard(Events.toldBy(net(), host, ev), host);
  };
}
const pendingArrivals = new Map<string, { ev: any; was: string | null; own: boolean; inLayout: boolean }>();
function finishArrival(ev, m, { was, own, inLayout }) {
  if (m.kind === "session") return render(); // its sidebar's, never the layout's; drawSession reloads it once rewritten
  const does = Events.arrival(ev, m, { current, was, title: titleOf(m), of: unit(m.group)?.title ?? m.group, own, inLayout, phone: phone() });
  apply({ select: does.front ? m.id : undefined });
  const v = ws.view(m.id);
  if (v && does.reload) reloadWhenFree(v.element.querySelector("iframe"));
  if (does.focus) focusPanel(m.id);
  if (v && does.marked) {
    const panel = panelElement(v.panelId);
    panel?.classList.add("arrived");
    setTimeout(() => panel?.classList.remove("arrived"), 2500);
  }
  note(does.note);
}
async function heard(ev, host = home) {
  if (ev.type === "code") return newCode(ev);
  if (ev.type === "drain" && host === home) { drain = ev; drawBatteries(); }
  if (Events.forPages(ev)) return tellPages({ ...ev, base: base(host) });
  if (ev.type === "under-way") return ev.by === TAB ? undefined : underWay(Hosts.named(read.units, ev.unit)?.unit ?? ev.unit, ev.kind);
  if (ev.type === "numbers") return layOver(null, ev);
  if (ev.type === "fresh") return freshen(host === home ? null : host, ev);
  if (ev.type === "launch") return launchAt(ev);
  if (ev.type === "visit") return layOver(ev.unit.includes("/") ? hostOf(ev.unit) : null, ev);
  if (ev.type === "added" || ev.type === "reopened") {
    for (const p of overtakenClose(pending, ev.unit, ev.id)) pending.delete(p);
  }
  const inLayout = !!ws?.view(viewOf(ev.unit, ev.id));
  const own = pending.has(ownOpens.get(viewOf(ev.unit, ev.id))); // asked before the read, which may hold it and end its wait
  const left = current;
  await refresh(Events.changedBy(ev), host);
  if (ev.type === "disk") retryReading(host);
  if (!ws) return; // the workspace starts on what is read by then
  const was = left && (Hosts.named(read.units, left)?.unit ?? left); // under the key its session goes on under
  if (ev.type === "disk" && pendingArrivals.size) {
    const now = (U) => (U && Hosts.named(read.units, U)?.unit) ?? U; // a session may have gone on in another context since
    for (const [id, p] of [...pendingArrivals]) {
      const m = state.members.find((x) => x.group === now(p.ev.unit) && x.mid === p.ev.id);
      if (m) { pendingArrivals.delete(id); finishArrival(p.ev, m, { ...p, was: now(p.was) }); }
    }
  }
  const hidden = hiddenAccounts.has(read.units.find((u) => u.unit === ev.unit)?.account);
  if (ev.type === "board") return Events.boardOpens(ev, hidden) ? openBoard(ev.url, ev.unit, false) : render();
  const along = Events.alongTo(ev, current, goneUnit);
  if (along) return frameUnit(along);
  if (ev.type !== "added" && ev.type !== "reopened") return host === home ? apply() : undefined;
  const m = state.members.find((x) => x.group === ev.unit && x.mid === ev.id) ?? await memberOf(ev.unit, ev.id);
  if (!m) {
    pendingArrivals.set(vid(ev.unit, ev.id), { ev, was, own, inLayout });
    return apply();
  }
  finishArrival(ev, m, { was, own, inLayout });
};
