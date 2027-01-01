// translated from eb5572cbb2fcbbc49fe80d3cbec5060572e903b7722fa2df0e9b484cb26f0e22
// mx/hub/page/main.ts
import { createWorkspace, createDocument, layout as L } from "__TRELLIS__/index.js";

// mx/hub/page/hosts.ts
var peerOf = (U) => U?.includes("/") ? U.slice(0, U.indexOf("/")) : null;
var hostOf = (net, U) => peerOf(U) ?? net.home;
var keyOf = (U) => U?.includes("/") ? U.slice(U.indexOf("/") + 1) : U;
var keyIn = (net, host, key) => host === net.home || key == null ? key : `${host}/${key}`;
var base = (net, host) => !host || host === net.home ? "" : `/h/${encodeURIComponent(host)}`;
var addressOf = (U) => U === null ? "/" : `/u/${U.split("/").map(encodeURIComponent).join("/")}`;
var unitAt = (path) => path.startsWith("/u/") ? decodeURIComponent(path.slice(3)) : null;
var lasting = (u) => u.called ? [peerOf(u.unit), u.called].filter(Boolean).join("/") : u.unit;
var named = (units, key) => units.find((u) => u.unit === key) ?? units.find((u) => lasting(u) === key || peerOf(u.unit) === peerOf(key) && !!u.contexts?.includes(keyOf(key)));
function hostIn(net, url) {
  const named = String(url).replace(net.origin, "").match(/^\/h\/([^/?#]+)\//)?.[1];
  const host = named === undefined ? null : decodeURIComponent(named);
  return host !== null && net.peers.includes(host) ? host : null;
}
function under(net, host, url) {
  const b = base(net, host);
  if (typeof url !== "string" || !b)
    return url;
  if (url.startsWith("/") && !url.startsWith("//"))
    return b + url;
  return url.startsWith(`${net.origin}/`) ? net.origin + b + url.slice(net.origin.length) : url;
}
function toHost(net, host, url) {
  const b = base(net, host);
  if (typeof url !== "string" || !b)
    return url;
  if (url.startsWith(`${b}/`))
    return url.slice(b.length);
  return url.startsWith(`${net.origin}${b}/`) ? net.origin + url.slice(net.origin.length + b.length) : url;
}
function hosted(net, host, u) {
  if (host === net.home)
    return { ...u, host };
  const here = (url) => under(net, host, url);
  const v = { ...u, host };
  if (u.unit !== undefined)
    v.unit = keyIn(net, host, u.unit);
  if (u.board)
    v.board = here(u.board);
  if (u.refusing)
    v.refusing = u.refusing.map(here);
  if (u.handoff?.url)
    v.handoff = { ...u.handoff, url: here(u.handoff.url) };
  if (u.session_page)
    v.session_page = { ...u.session_page, url: here(u.session_page.url) };
  if (u.members)
    v.members = u.members.map((m) => ({ ...m, url: here(m.url) }));
  if (u.pages)
    v.pages = u.pages.map((m) => ({ ...m, url: here(m.url) }));
  return v;
}
function outgoing(net, body) {
  return {
    ...body,
    ...body.unit !== undefined && { unit: keyOf(body.unit) },
    ...typeof body.target === "string" && { target: toHost(net, hostOf(net, body.unit), body.target) }
  };
}

// mx/hub/page/rail.ts
var SORTS = {
  started: { key: "s", label: "started", tip: "in the order the hub first saw them, the oldest first; a new one joins at the foot", by: (a, b) => a.started - b.started },
  activity: { key: "t", label: "last turn", tip: "the latest turn's end first", by: (a, b) => b.last - a.last },
  prompted: { key: "p", label: "last prompt", tip: "the session you last sent a prompt first", by: (a, b) => (b.prompted ?? 0) - (a.prompted ?? 0) }
};
var VIEW = { sort: "started", working: false, group: "project", hidden: [] };
function viewFrom(kept) {
  try {
    return { ...VIEW, ...JSON.parse(kept ?? "{}") };
  } catch {
    return { ...VIEW };
  }
}
var viewChanged = (view) => JSON.stringify({ ...view, hidden: [...view.hidden].sort() }) !== JSON.stringify(VIEW);
var projectOf = (u) => u.project || "no project";
var viewGroup = (view, u) => view.group === "host" ? u.host : view.group === "project" ? projectOf(u) : "";
var inView = (view, u) => !view.hidden.includes(`host:${u.host}`) && !view.hidden.includes(`project:${projectOf(u)}`);
var numberable = (u) => !!u.session && u.state !== "ended" && !u.dismissed && !u.unreachable;
var keepsPin = (u) => !!u.session && !u.dismissed && !u.unreachable;
var rises = (u) => u.state === "waiting" || !!u.tty_job;
var lastUsed = (u) => Math.max(u.last ?? 0, u.prompted ?? 0);
var first = (is) => (a, b) => +is(b) - +is(a);
function ordered(units, view) {
  const places = new Map;
  const pins = units.flatMap((u) => keepsPin(u) && u.pinned ? [{ u, ...u.pinned }] : []);
  for (const { u, place } of pins.sort((a, b) => a.at - b.at))
    places.set(place, u);
  const pinned = [...places].sort(([a], [b]) => a - b).map(([place, u]) => ({ ...u, number: place, place }));
  const held = new Set(places.values());
  const rest = units.filter((u) => numberable(u) && !held.has(u) && inView(view, u)).sort((a, b) => viewGroup(view, a).localeCompare(viewGroup(view, b)) || first(rises)(a, b) || (view.working ? first((u) => u.state === "busy")(a, b) : 0) || SORTS[view.sort].by(a, b) || a.started - b.started || (a.unit < b.unit ? -1 : 1));
  const listed = new Set([...held, ...rest]);
  const others = units.filter((u) => !listed.has(u)).sort((a, b) => a.dismissed && b.dismissed ? lastUsed(b) - lastUsed(a) : b.last - a.last);
  const top = Math.max(0, ...places.keys());
  return [...pinned, ...rest.map((u, i) => ({ ...u, number: top + i + 1, place: null })), ...others.map((u) => ({ ...u, number: null, place: null }))];
}
var count = (n, one) => n > 0 && `${n} ${one}${n === 1 ? "" : "s"}`;
var fresh = (u, current) => u.unit === current || !u.session || u.state === "ended" ? [] : u.agent_opened_at.filter((at) => at > u.visited);
function needs(u, current) {
  const why = [
    count(u.needs_you?.questions ?? 0, "open question"),
    count(u.needs_you?.todos ?? 0, "to-do"),
    !!u.needs_you?.unseen && u.unit !== current && "a turn record you have not seen"
  ].filter((w) => typeof w === "string");
  return why.length ? why : null;
}
function oldestNews(units, current) {
  const news = units.flatMap((u) => {
    const at = fresh(u, current);
    return at.length ? [{ u, at: Math.min(...at) }] : [];
  });
  return news.sort((a, b) => a.at - b.at)[0]?.u ?? null;
}
function stepped(units, current, step) {
  const numbered = units.filter((u) => u.number), at = numbered.findIndex((u) => u.unit === current);
  return numbered[at < 0 ? step > 0 ? 0 : numbered.length - 1 : (at + step + numbered.length) % numbered.length] ?? null;
}
var freePlace = (units) => [1, 2, 3, 4, 5].find((p) => !units.some((u) => u.place === p)) ?? null;

// mx/hub/page/times.ts
var WEEK = 7 * 86400;
var CLOCK = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
var DAY_CLOCK = new Intl.DateTimeFormat([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
var clock = (ms) => CLOCK.format(ms);
var dayClock = (ms, now = Date.now()) => new Date(ms).toDateString() === new Date(now).toDateString() ? clock(ms) : DAY_CLOCK.format(ms);
var dayOf = (at) => new Date(at * 1000).toLocaleDateString([], { day: "numeric", month: "short" });
var shortTime = (s) => s >= 86400 ? `${Math.floor(s / 86400)}d` : s >= 3600 ? `${Math.floor(s / 3600)}h` : `${Math.floor(s / 60)}m`;
var ago = (at, now) => now - at < 60 ? "now" : `${shortTime(now - at)} ago`;
var dayHour = (at) => new Date(at * 1000).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" }).replace(",", "");

// mx/hub/page/view.ts
var h = (tag, props = {}, ...children) => ({ tag, props, children });
var kept = (xs) => xs.filter((x) => !!x);
var ENTITIES = { "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&#x27;": "'", "&amp;": "&" };
var plain = (markup) => markup.replace(/<[^>]*>/g, "").replace(/&(?:lt|gt|quot|amp|#39|#x27);/g, (e) => ENTITIES[e]);
var escaped = (words) => words.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// mx/hub/page/sessions.ts
var STALE_AGE = 5;
var STALE_HOLD = 0.5;
function staleHosts(hosts, since, now) {
  const tracked = new Map;
  const lines = [];
  let nextMs = Infinity;
  for (const h of hosts) {
    if (h.unreachable || !h.stale)
      continue;
    const first = since.get(h.host) ?? now;
    tracked.set(h.host, first);
    const held = now - first;
    const at = typeof h.stale.at === "number" ? h.stale.at : null;
    const age = at !== null ? now - at : held;
    if (age > STALE_AGE && (at === null || held >= STALE_HOLD)) {
      lines.push(at !== null ? `${h.host}: as read at ${dayClock(at * 1000)}` : `reading ${h.host}`);
    } else {
      const wait = Math.max(STALE_AGE - age, at !== null ? STALE_HOLD - held : 0);
      nextMs = Math.min(nextMs, Math.max(50, Math.ceil(wait * 1000) + 50));
    }
  }
  return { lines, nextMs, tracked };
}
var silent = (host, slow) => `${host} ${slow ? "answers too slowly" : "does not answer"}`;
var notAnswering = (host, { at, slow }) => `${silent(host, slow)}${at ? `; as read at ${dayClock(at * 1000)}` : ""}`;
var waitsWords = (job) => `job ${job.job} waits for you: ${job.command}`;
var saidLine = (u) => u.tty_job ? waitsWords(u.tty_job) : u.status_line;
var runs = (u) => (u?.background ?? []).filter((r) => !r.watcher);
var watchers = (u) => (u?.background ?? []).filter((r) => r.watcher);
var unreadJobs = (u) => u?.jobs_unread && !u.unreachable ? `its jobs could not be read, so it may wait on one that does not show: ${u.jobs_unread}` : null;
var readyToHandOff = (u) => u.state === "idle" && u.handoff?.offer === "hand-off" && !u.handoff.behind && !u.handoff.unheard;
var resumable = (u) => u.state === "ended" && !!u.session && !u.unreachable && !u.forked && !u.released && !u.indexed;
function paneRefusal(u) {
  if (!u?.session)
    return "the loose pages are of no session";
  if (u.unreachable)
    return silent(u.host, u.unreachable.slow);
  if (u.state === "ended")
    return "the session has ended";
  if (!u.panes?.length)
    return "the session runs in no tmux pane";
  return "";
}
var STATE_WORDS = { busy: "working", idle: "idle", waiting: "blocked" };
var COPY_WORDS = {
  ended: "its process had exited, so the copy is complete",
  idle: "its turn had ended with nothing left running, so the copy is complete unless someone typed into it since",
  working: "it was working, so the copy is behind"
};
var copyWords = (copy) => `Its copy was pulled at ${dayClock(copy.at * 1000)}, when ${COPY_WORDS[copy.state] ?? copy.state}.`;
function forkedWords({ on, at, session, pulled, after }) {
  const went = !after ? "what it wrote here since is not known" : !after.bytes ? "it wrote nothing after the point the fork started from" : `it wrote ${Math.max(1, Math.round(after.bytes / 1024))} kB after the point the fork started from` + (after.turns ? `, ${after.turns} turn${after.turns > 1 ? "s" : ""} of it ended` : ", in no turn that ended");
  return `forked on ${on} at ${dayClock(at * 1000)} as ${session.slice(0, 8)}, from its copy pulled at ${dayClock(pulled * 1000)}; ${went}. It goes on there, and nothing is typed into it here.`;
}
var releasedWords = ({ to, at }) => `released to ${to} at ${dayClock(at * 1000)}; it is ${to}'s now, and resumes there under its own id. Nothing is typed into it here.`;
var resumeTitle = (u) => `resume it in a new tmux window, under its own id, on the model, effort and permission mode it last ran with: ${u.resume}`;
var forkTitle = (u, home) => `a new session on ${home}, under a new id, from the history in ${u.host}'s copy; ${u.copy ? copyWords(u.copy) : ""}`;
var killedWords = (u, manyHosts) => `closed unexpectedly at ${dayClock(u.killed.at * 1000)}${manyHosts ? ` on ${u.host}` : ""}: ${u.killed.cause}`;
var connShown = (peers) => ({
  state: peers.some((h) => h.unreachable.slow) ? "slow" : peers.length ? "gone" : "",
  title: peers.map(({ host, unreachable: { why, slow } }) => why?.startsWith(`${host} `) ? why : `${silent(host, slow)}${why ? `: ${why}` : ""}`).join(`
`)
});
var turnRuns = (u) => !u || u.unreachable ? null : u.state === "busy" || u.state === "waiting";
function stateShown(u, current) {
  if (!u?.session || u.state === "ended" || u.unreachable || u.forked || u.released || !u.pane)
    return null;
  if (u.tty_job)
    return { word: `job ${u.tty_job.job} waits for you`, state: "tty-job" };
  if (u.state === "waiting")
    return { word: "blocked", state: "blocked" };
  if (u.state === "idle" && needs(u, current))
    return { word: "waiting on you", state: "waiting", needs: true };
  return { word: STATE_WORDS[u.state] ?? u.state, state: u.state === "busy" ? "working" : "waiting" };
}
function mark(u, current) {
  if (!u?.state || u.state === "ended")
    return h("span", { className: "mark" });
  const idle = u.state === "idle", why = needs(u, current), waits = idle ? runs(u) : [], unread = unreadJobs(u), ready = readyToHandOff(u);
  const says = [
    why ? `needs you: ${why.join(", ")}` : waits.length ? `waiting on ${waits.map((r) => r.what).join("; ")}` : idle ? "idle, nothing on its page waits on you" : [STATE_WORDS[u.state] ?? u.state, u.waiting_for].filter(Boolean).join(": "),
    ready && "ready to hand off",
    unread
  ].filter(Boolean).join("; ");
  const drawn = u.tty_job ? { ttyJob: "" } : {
    ...why ? { needs: "" } : waits.length ? { runs: "" } : unread ? { jobsUnread: "" } : {},
    ...ready && (why || waits.length || !unread) ? { handoff: "" } : {}
  };
  const title = u.tty_job ? `${waitsWords(u.tty_job)}; ${says}` : says;
  return h("span", {
    className: "mark",
    dataset: { state: u.state, ...u.unreachable && { unreachable: "" }, ...drawn },
    title: u.unreachable ? `${notAnswering(u.host, u.unreachable)}, when it was ${title}` : title
  });
}

// mx/hub/page/aside.ts
var CONFIRM_MS = 5000;
var isArmed = (armed, unit, clock) => armed?.unit === unit && clock < armed.until;
function asideKey(units, current, armed, clock) {
  const u = units.find((x) => x.unit === current);
  if (!current)
    return { note: "you are in no orchestrator" };
  if (u?.dismissed)
    return isArmed(armed, current, clock) ? { close: current } : broughtBack(u);
  if (!u?.session || u.unreachable)
    return { note: `${u?.title ?? current} cannot be set aside: ${u?.unreachable ? "its host does not answer" : "it has no session"}` };
  return { aside: current };
}
var broughtBack = (u) => u.unreachable ? { note: `${u.title} cannot be brought back: its host does not answer` } : resumable(u) ? { resume: u.unit } : { back: u.unit };
function listKey(units, current) {
  const u = units.find((x) => x.unit === current);
  if (!u)
    return { note: "you are in no orchestrator" };
  return u.dismissed ? listed(u, u.unlisted) : { note: `${u.title} is not set aside; ctrl+alt+d sets it aside` };
}
var listed = (u, on) => u.unreachable ? { note: `${u.title} cannot be ${on ? "put back on" : "taken off"} the list: its host does not answer` } : { list: u.unit, listed: on };
var leftWords = ({ left = [], jobs_unread }) => (!left.length ? "" : left.length > 1 ? `; jobs ${left.join(", ")} still run, each in its own tmux session` : `; job ${left[0]} still runs in its own tmux session`) + (jobs_unread ? `; its jobs could not be read, so ${left.length ? "others" : "some"} may still run: ${jobs_unread}` : "");
var paneWords = (closed) => `tmux pane${closed.length > 1 ? "s" : ""} ${closed.join(", ")}`;
var stillRun = (runs) => `${runs.join(", ")} still ${runs.length > 1 ? "run" : "runs"}`;
function asideSaid(title, a, forced = false) {
  const runs = a.runs?.length ? a.runs : null;
  const said = runs ? `not closed: ${stillRun(runs)}; ctrl+alt+d again to close it anyway` : a.error ? `not closed: ${a.error}` : a.closed?.length ? `closed (${paneWords(a.closed)})${leftWords(a)}; ctrl+alt+d in it resumes it, as the arrow on its row does` : "";
  return { note: `${title} set aside${said && `, ${said}`}`, armed: !!runs, over: runs || forced ? { text: `set aside, ${said || "closed"}`, refused: !!(runs || a.error) } : null };
}

// mx/hub/page/pins.ts
function pinned(units, key, place, at) {
  const u = units.find((x) => x.unit === key);
  if (!u?.session || u.unreachable)
    return { note: `${u?.title ?? key} cannot be pinned: ${u?.unreachable ? "its host does not answer" : "it has no session"}` };
  const holder = place ? units.find((x) => x.place === place && x.unit !== key) : undefined;
  return {
    note: place ? `${u.title} pinned to ${place}${holder ? `, in place of ${holder.title}` : ""}` : `${u.title} unpinned`,
    posts: [place ? { what: "pin", unit: key, place } : { what: "unpin", unit: key }, ...holder && peerOf(holder.unit) !== peerOf(key) ? [{ what: "unpin", unit: holder.unit }] : []],
    change: (all) => {
      for (const x of all) {
        if (x.unit === key)
          Object.assign(x, place ? { pinned: { place, at }, dismissed: false, unlisted: false } : { pinned: null });
        else if (place && x.pinned?.place === place)
          x.pinned = null;
      }
    }
  };
}
function toggled(units, key, at) {
  if (units.find((x) => x.unit === key)?.place)
    return pinned(units, key, null, at);
  const free = freePlace(units);
  return free ? pinned(units, key, free, at) : { note: "every place is taken: ctrl+alt+p and a number pins in that place's stead" };
}
var pinKey = (units, current, n, at) => n > 5 ? { note: "the places are 1 to 5" } : pinned(units, current, n || null, at);

// mx/hub/page/queue.ts
var MIN = 60;
var HOUR = 3600;
var DAY = 86400;
var UNDATED = Number.MAX_VALUE;
var LIFE_NAMES = { followup: "Jarvis", moodle: "Moodle", kusss: "KUSSS", primary: "calendar", unfinished: "unfinished work" };
var lifeName = (source) => LIFE_NAMES[source] ?? source;
var stillIs = (i) => i.source === "unfinished" ? "set aside" : "pending in lifelog";
var QUADRANTS = [
  { place: [1, 1], name: "urgent, important", hint: "start these first" },
  { place: [0, 1], name: "important", hint: "important, not urgent: give it a time" },
  { place: [1, 0], name: "urgent", hint: "urgent, not important: quick, or hand it on" },
  { place: [0, 0], name: "neither", hint: "let it go, or keep it for a slow day" }
];
var NEXT_FEW = 3;
var AWAY = { later: "put off", done: "done", "let-go": "let go" };
var graded = (j) => j ? [+(j.urgent >= 2), +(j.important >= 2)] : null;
var quadrantOf = (place) => place ? QUADRANTS.findIndex((q) => q.place[0] === place[0] && q.place[1] === place[1]) : QUADRANTS.length;
function items(units, read, marking, now) {
  const item = (host, local, sig, of) => {
    const id = `${host}\x00${local}`, kept = marking.get(id)?.mark ?? read.queue[id], mark = kept && kept.sig === sig ? kept : {};
    const judgment = read.judged[local] ?? null, act = (mark.until ?? Infinity) <= now ? undefined : mark.act;
    return {
      tracked: false,
      ...of,
      id,
      host,
      local,
      sig,
      judgment,
      act,
      until: mark.until,
      word: mark.word,
      actedAt: mark.at ?? now,
      away: !!act && act in AWAY,
      left: !mark.place && (judgment ? !!judgment.left && judgment.important < 3 : !!of.tracked),
      skipped: act === "skip" ? mark.until ?? Infinity : 0,
      placed: !!mark.place,
      place: mark.place ?? graded(judgment),
      score: judgment ? judgment.urgent + judgment.important : 0
    };
  };
  const asked = units.filter((u) => u.session && !u.unreachable && ["idle", "busy", "waiting"].includes(u.state)).flatMap((u) => (u.asks ?? []).map((a) => item(u.host, `${keyOf(u.unit)}/${a.handle}`, a.sig, { ...a, title: a.headline, u, project: u.project || "no project", context: u.title, since: a.written || u.last || u.started || now })));
  const handles = new Set(asked.map((i) => i.handle));
  const life = read.life.items.filter((l) => !l.at), aside = life.filter((l) => l.source === "unfinished");
  return [
    ...asked,
    ...[...life.filter((l) => l.source !== "unfinished"), ...once(aside, (l) => read.queue[`${l.host}\x00life/${l.id}`]?.sig === l.sig)].map((l) => item(l.host, `life/${l.id}`, l.sig ?? "", { kind: "life", source: l.source, project: lifeName(l.source), context: lifeName(l.source), title: escaped(l.title), detail: escaped(l.detail ?? "").replace(/`([^`]+)`/g, "<code>$1</code>"), due: l.due ?? null, since: l.due ?? UNDATED })),
    ...once(read.tracked.items, (t) => !!read.queue[`${t.host}\x00${t.id}`]).filter((t) => !t.asks.length || !t.asks.every((handle) => handles.has(handle))).map((t) => item(t.host, t.id, t.sig, { tracked: true, kind: t.kind, project: t.of, context: t.of, says: t.says, title: escaped(t.title), detail: escaped(t.detail), recap: t.options.map((o) => `<p>${escaped(o)}</p>`).join(""), links: t.links, since: 0 }))
  ];
}
function once(all, marked) {
  const held = new Map;
  for (const one of all) {
    const was = held.get(one.id);
    if (!was || marked(one) && !marked(was))
      held.set(one.id, one);
  }
  return [...held.values()];
}
function nextExpiry(read, marking, now) {
  let soonest = Infinity;
  for (const m of Object.values(read.queue))
    if (m.until !== undefined && m.until > now && m.until < soonest)
      soonest = m.until;
  for (const { mark: m } of marking.values())
    if (m.until !== undefined && m.until > now && m.until < soonest)
      soonest = m.until;
  return soonest;
}
var appointments = (read, now) => read.life.items.filter((l) => l.at && l.at > now - 15 * MIN).sort((a, b) => a.at - b.at);
var foot = (a, b) => a.skipped === b.skipped ? 0 : a.skipped - b.skipped;
var stands = (i) => !i.away && !i.left;
var heldTo = (all, project) => all.some((i) => stands(i) && i.project === project) ? project : "";
var waiting = (all, project) => {
  const held = heldTo(all, project);
  return all.filter((i) => stands(i) && (!held || i.project === held)).sort((a, b) => quadrantOf(a.place) - quadrantOf(b.place) || foot(a, b) || worth(a, b));
};
var worth = (a, b) => b.score - a.score || +a.tracked - +b.tracked || a.since - b.since;
var leftOut = (all) => all.filter((i) => i.left && !i.away && i.judgment).sort((a, b) => quadrantOf(a.place) - quadrantOf(b.place) || worth(a, b));
var unranked = (list) => list.filter((i) => !i.judgment).length;
var nextOf = (list) => list.filter((i) => quadrantOf(i.place) < 3).sort(foot).slice(0, NEXT_FEW);
function marked(i, kept, act, { past_deadline, ...more }, now) {
  const was = kept && kept.sig === i.sig ? kept : {}, bare = { sig: i.sig, at: now };
  if (act === "place")
    return { ...was, ...more, ...bare };
  return { ...was.place && { place: was.place }, ...act !== "take-back" && { act, ...more }, ...bare };
}
var REFUSED = { skip: "not skipped", later: "not put off", done: "not done", "let-go": "not let go", place: "not placed", "take-back": "not taken back" };
var refusedWords = (act, error) => `${REFUSED[act]}: ${error}`;
var settled = (marking, id, sent, kept) => new Map([...marking].flatMap(([of, m]) => of !== id || m !== sent ? [[of, m]] : kept ? [[of, kept]] : []));
var stillMarking = (marking, host, started) => new Map([...marking].filter(([id, { answered }]) => answered === null || answered >= started || !id.startsWith(`${host}\x00`)));
var answered = (queue, host, marks) => ({
  ...Object.fromEntries(Object.entries(queue).filter(([id]) => !id.startsWith(`${host}\x00`))),
  ...Object.fromEntries(Object.entries(marks).map(([id, m]) => [`${host}\x00${id}`, m]))
});
function lastActed(all, last) {
  const under = all.filter((i) => i.act);
  return under.find((i) => i.id === last) ?? under.sort((a, b) => b.actedAt - a.actedAt)[0];
}
var after = (list, id) => {
  const at = list.findIndex((i) => i.id === id);
  return (list[at + 1] ?? list[at - 1])?.id ?? null;
};
var answerOf = (i, words) => `${i.handle}: ${words}`;
var wordOf = (i, draft) => (draft.startsWith(answerOf(i, "")) ? draft.slice(answerOf(i, "").length) : draft).trim();
var typeable = (i) => i.u?.state === "idle";
var entered = (i) => !i.u ? { done: i.id } : typeable(i) ? { send: i.id } : null;
var pastDeadline = (i, until, now) => !!i.due && i.due > now && until > i.due;
var likely = (i, times, now) => [2, 1, 0].find((n) => {
  const until = times[n]?.until;
  return !!until && !pastDeadline(i, until, now);
}) ?? 0;
var putOff = (i, until, late, now) => !pastDeadline(i, until, now) ? { send: { until } } : late === until ? { send: { until, past_deadline: true } } : { late: until };
var doneKey = (i) => i.options?.some((o) => o.letter === "d") || i.tracked && i.recap?.includes("(d)") ? undefined : "d";
var HELD = ["j", "k", "ArrowDown", "ArrowUp"];
function queueKey(key, { list, hand, view, later = null, repeat = false }) {
  const at = list.findIndex((x) => x.id === hand), i = list[at];
  const times = i && later?.id === i.id ? timesKey(key, i.id, later.late) : null;
  if (times)
    return repeat ? "nothing" : times;
  const move = (step) => {
    const to = list[Math.max(0, Math.min(list.length - 1, at + step))];
    return to ? { hand: to.id } : null;
  };
  const own = (does) => i ? does(i) : null, place = (quadrant) => own(({ id }) => ({ place: id, quadrant }));
  const keys = {
    j: () => move(1),
    ArrowDown: () => move(1),
    k: () => move(-1),
    ArrowUp: () => move(-1),
    Enter: () => own(({ id }) => ({ enter: id })),
    g: () => own((x) => x.u ? { pane: x.id } : null),
    v: () => own(({ id }) => ({ open: id })),
    x: () => own(({ id }) => ({ letGo: id })),
    u: () => ({ back: null }),
    r: () => own(({ id }) => ({ field: id })),
    d: () => own(({ id }) => ({ done: id })),
    o: () => ({ unfold: true }),
    O: () => ({ unfold: false }),
    s: () => own(({ id }) => ({ skip: id })),
    l: () => own(({ id }) => ({ later: id })),
    p: () => ({ view: view === "plan" ? "next" : "plan" }),
    n: () => ({ rank: true }),
    1: () => place(0),
    2: () => place(1),
    3: () => place(2),
    4: () => place(3),
    0: () => place(null)
  };
  if (key === "d" && i && !doneKey(i) && !i.options)
    return "nothing";
  if (Object.hasOwn(keys, key) && !(key === "d" && i && !doneKey(i)))
    return (repeat && !HELD.includes(key) ? null : keys[key]()) ?? "nothing";
  return i && i.options?.some((o) => o.letter === key) ? typeable(i) ? { option: i.id, letter: key } : "nothing" : null;
}
var timesKey = (key, id, late) => key === "Escape" ? { closeLater: id } : key === "t" ? { otherTime: id } : key === "Enter" && late ? { putOff: id, until: late } : key === "l" || key === "Enter" ? { putOffTo: id, stop: null } : /^[1-5]$/.test(key) ? { putOffTo: id, stop: Number(key) - 1 } : null;
var agoWords = (t, now) => {
  const s = now - t;
  return s < HOUR ? `${Math.max(1, Math.round(s / MIN))} min` : s < 48 * HOUR ? `${Math.round(s / HOUR)} h` : `${Math.round(s / DAY)} d`;
};
var untilWords = (t, now) => t < now ? `${agoWords(t, now)} ago` : `in ${agoWords(now, t)}`;
var whenWords = (i, now) => i.tracked ? i.says : i.kind !== "life" ? `waiting ${agoWords(i.since, now)}` : !i.due ? "" : i.due < now ? `overdue ${agoWords(i.due, now)}` : `due ${untilWords(i.due, now)}`;
var dayTime = (t, now) => {
  return `${sameDay(t, now) ? "today" : new Date(t * 1000).toLocaleDateString([], { weekday: "short" })} ${clock(t * 1000)}`;
};
var sameDay = (t, now) => new Date(t * 1000).toDateString() === new Date(now * 1000).toDateString();
var atWords = (t, now) => `${sameDay(t, now) ? "" : `${new Date(t * 1000).toLocaleDateString([], { weekday: "short", ...Math.abs(t - now) > 6 * DAY && { day: "numeric", month: "short" } })} `}${clock(t * 1000)}`;
var STOPS = { "an hour": "1 hour", "three days": "3 days" };
var stopName = (name) => STOPS[name] ?? name;
var stopWords = (t, now) => {
  const days = (t - now) / DAY;
  return days < 2 ? clock(t * 1000) : new Date(t * 1000).toLocaleDateString([], days < 6 ? { weekday: "short" } : { day: "numeric", month: "short" });
};
var awayWords = (i, now) => i.act === "later" ? `until ${atWords(i.until, now)}` : `${AWAY[i.act]}${i.word ? `, ${i.word}` : ""}${i.act === "done" && i.kind === "life" ? `; still ${stillIs(i)}` : i.tracked && i.word ? "; the next ranking carries it out" : ""}`;
var gradeWords = (i) => i.placed ? `placed here by you; 0 puts it where ${i.judgment ? "its judgment has it" : "it was, not ranked yet"}` : i.judgment ? `urgent ${i.judgment.urgent} of 3, important ${i.judgment.important} of 3${i.judgment.why ? `: ${i.judgment.why}` : ""}` : "not ranked yet: 1 to 4 places it";

// mx/hub/page/icons.ts
var RAIL_ICONS = {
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
  server: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>'
};
var VIEW_ICONS = {
  started: '<path d="M10 12h11"/><path d="M10 18h11"/><path d="M10 6h11"/><path d="M4 10h2"/><path d="M4 6h1v4"/><path d="M6 18H4c0-1 2-2 2-3s-1-1.5-2-1"/>',
  activity: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  prompted: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  working: '<path d="M21 12a9 9 0 1 1-6.219-8.56"/>',
  host: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>',
  project: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  filter: '<path d="M10 20a1 1 0 0 0 .553.895l2 1A1 1 0 0 0 14 21v-7a2 2 0 0 1 .517-1.341L21.74 4.67A1 1 0 0 0 21 3H3a1 1 0 0 0-.742 1.67l7.225 7.989A2 2 0 0 1 10 14z"/>',
  reset: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'
};
var ACT_ICONS = {
  attach: '<path d="m16 6-8.414 8.586a2 2 0 0 0 2.829 2.829l8.414-8.586a4 4 0 1 0-5.657-5.657l-8.379 8.551a6 6 0 1 0 8.485 8.485l8.379-8.551"/>',
  jump: '<path d="m7 11 2-2-2-2"/><path d="M11 13h4"/><rect width="18" height="18" x="3" y="3" rx="2" ry="2"/>',
  close: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  again: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>'
};
var QUEUE_ICONS = {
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
  start: '<path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.77.04"/>',
  step: '<path d="m9 18 6-6-6-6"/>',
  back: '<path d="m15 18-6-6 6-6"/>',
  skip: '<path d="M5 4v16l10-8z"/><path d="M19 5v14"/>',
  later: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  date: '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>'
};
var PLACE_ICONS = {
  server: '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/><rect width="20" height="8" x="2" y="14" rx="2" ry="2"/><path d="M6 6h.01"/><path d="M6 18h.01"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  eye: '<path d="M2.062 12.348a1 1 0 0 1 0-.696 10.75 10.75 0 0 1 19.876 0 1 1 0 0 1 0 .696 10.75 10.75 0 0 1-19.876 0"/><circle cx="12" cy="12" r="3"/>'
};
var placeIcon = (name, size) => h("svg", { viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true", innerHTML: PLACE_ICONS[name] });
var icon = (paths, className) => h("svg", { ...className && { className }, viewBox: "0 0 24 24", "aria-hidden": "true", innerHTML: paths });

// mx/hub/page/ranking.ts
var asking = (r, asked, now) => !!asked && asked.last === r.last && now - asked.at < 60;
var askedStill = (r, asked) => !r || !asked ? asked : r.on ? { ...asked, on: true } : asked.on ? null : asked;
var press = (r, asked, now) => r.running || asking(r, asked, now) ? "a ranking is under way" : { at: now, last: r.last, on: r.on };
var refused = (asked, press) => asked?.at === press.at ? null : asked;
function standing(r, asked, now) {
  if (r.running)
    return { state: "running", full: 1, label: "ranking", when: "", title: "What waits on you is being ranked." };
  if (asking(r, asked, now))
    return { state: "running", full: 0, label: "asked", when: "", title: r.on ? "The hypervisor is asked to rank." : "The hypervisor starts, and ranks." };
  const last = r.last ? ` The last ranking was ${agoWords(r.last, now)} ago.` : "";
  if (!r.on)
    return { state: "off", full: 0, label: "rank", when: "hypervisor off", title: `The hypervisor is off, so nothing is ranked. A press starts it, and it ranks.${last}` };
  const full = r.last && r.every ? Math.min(1, (now - r.last) / r.every) : 1;
  if (!r.next)
    return { state: "", full, label: "rank", when: "", title: `Ranks what waits again. No ranking is due, since nothing came that wants one.${last}` };
  const [when, then] = r.next > now ? [untilWords(r.next, now), `at ${clock(r.next * 1000)}`] : ["now", "within moments"];
  return { state: "", full, label: "rank", when, title: `Ranks what waits now, rather than ${then}.${last}` };
}
var ring = (full) => h("svg", { className: "i q-ring", viewBox: "0 0 16 16", "aria-hidden": "true" }, h("circle", { cx: 8, cy: 8, r: 6.5 }), ...full ? [h("circle", { className: "full", cx: 8, cy: 8, r: 6.5, pathLength: 100, "stroke-dasharray": `${full * 100} 100` })] : []);
var offShown = (r, asked, now) => !r || r.on ? null : asking(r, asked, now) ? { starts: true, title: "", parts: [h("span", { textContent: "hypervisor starts" })] } : { starts: false, title: "nothing is ranked while it is off; a press starts it in its tmux window, and it ranks", parts: [h("span", { textContent: "hypervisor off" }), h("b", {}, icon(QUEUE_ICONS.start, "i"), "start")] };

// mx/hub/page/queueview.ts
var FOLDS = ["left", "away"];
var listOf = (q) => {
  const list = waiting(q.all, q.project);
  return q.view === "plan" ? list : nextOf(list);
};
var inHand = (q) => {
  const list = listOf(q);
  return list.find((i) => i.id === q.hand) ?? list[0];
};
var cap = (key) => h("kbd", { className: "q-k", textContent: key });
var line = (textContent, className = "q-said", title) => h("p", { className, textContent, ...title && { title } });
var glyph = (name) => icon(QUEUE_ICONS[name], "i");
var button = (name, label, title, does, className = "", key) => h("button", { className: `q-btn ${className}`, title, do: does }, glyph(name), ...label ? [h("span", { textContent: label })] : [], ...key ? [cap(key)] : []);
function markOf(q, i) {
  const drawn = i.u ? mark(i.u, q.current) : h("span", { className: "mark", dataset: { life: i.source ?? i.kind } });
  return { ...drawn, props: { ...drawn.props, className: "mark q-mark" } };
}
var judged = (i) => i.judgment ? kept([
  i.judgment.why && line(i.judgment.why, "q-why"),
  i.judgment.step && h("p", { className: "q-step", title: "the first small step into it" }, h("span", {}, glyph("step")), i.judgment.step)
]) : [line(i.placed ? "placed by you, not ranked yet" : "not ranked yet", "q-why unjudged")];
var KINDS = { question: "question", todo: "to do", ticket: "ticket" };
var meta = (q, i) => kept([i.kind === "life" ? i.context : i.project, KINDS[i.kind], whenWords(i, q.now)]).join(" · ");
var head = (q, i) => [
  line(meta(q, i), "q"),
  h("h3", { className: "q-head", innerHTML: i.title }),
  ...judged(i)
];
function answer(q, i) {
  const can = typeable(i), sent = q.sent.get(i.id), failed = q.failed.get(i.id);
  return h("div", { className: "q-answer" }, ...kept([
    i.detail && h("p", { className: "q-detail", innerHTML: i.detail }),
    i.recap && h("div", { className: "q-recap prose", innerHTML: i.recap }),
    i.links?.length && h("div", { className: "q-links" }, ...i.links.map((l, n) => h("a", { href: q.url(l.href, i.host), target: "_blank", rel: "noopener", title: `opens ${plain(l.text)} in a tab of its own` }, h("span", {}, glyph("open")), h("span", { textContent: l.text }), ...n ? [] : [cap("v")]))),
    i.options?.length && h("div", { className: "q-options" }, ...i.options.map((o) => h("button", {
      className: "q-opt",
      do: { option: i.id, letter: o.letter },
      title: `puts "${answerOf(i, o.letter)}" in the field, for your words after it; ctrl+enter sends it`
    }, h("b", { textContent: o.letter }), h("span", {}, h("span", { innerHTML: o.text }), ...o.pick ? [h("span", { className: "q-pick", textContent: "my pick" })] : [])))),
    i.pick && h("div", { className: "q-would", innerHTML: i.pick }),
    h("slot", { dataset: { field: i.id } }),
    can && h("slot", { dataset: { files: i.id } }),
    !can && i.u && line("The session is at work: it takes an answer once its turn ends."),
    sent && line(`sent ${q.now - sent.at < 60 ? "just now" : `${agoWords(sent.at, q.now)} ago`}: ${sent.text}`),
    failed && line(failed, "q-said bad"),
    ...q.later?.id === i.id ? times(q.later, i, q.now) : [h("div", { className: "q-acts" }, ...kept([
      can && button("send", "send", "types what the field holds into the session's pane, and presses Enter", { send: i.id }, "solid", "ctrl+enter"),
      can && button("attach", "upload", "a file from this device, which goes into the field as the path the hub saved it under", { upload: i.id }),
      button("done", "done", i.kind === "life" ? `off the list, what the field holds kept as a word on it; it is still ${stillIs(i)}` : i.tracked ? "off the list; what the field holds is your word on it, which the hypervisor carries out at its next ranking" : `tells the session: types "${answerOf(i, "done")}" and what the field holds after it`, { done: i.id }, "", doneKey(i)),
      button("skip", "skip", "to the foot of the list, for this sitting", { skip: i.id }, "", "s"),
      button("later", "later", "off the list until a time you pick, or until it changes", { later: i.id }, "", "l"),
      i.u && button("enter", "switch in", "into the session: its page, and its box to type in", { enter: i.id }, "", "enter"),
      i.u && button("pane", "pane", "moves your terminal to the session's tmux pane", { pane: i.id }, "ghost", "g"),
      button("x", "let go", `off the list until it changes${i.u ? "; the session is not told" : ""}`, { letGo: i.id }, "ghost", "x")
    ]))]
  ]));
}
function times({ times, other, late }, i, now) {
  const marked = likely(i, times, now);
  return kept([
    h("div", { className: "q-time", role: "group", ariaLabel: "until when" }, ...times.map(({ name, until }, n) => {
      const tooLate = !!until && pastDeadline(i, until, now);
      return h("button", {
        className: kept(["q-stop", n === marked && "likely", tooLate && "late"]).join(" "),
        disabled: !until,
        do: { putOff: i.id, until: until ?? 0 },
        title: until ? `off the list until ${atWords(until, now)}${tooLate ? `, after its deadline, ${atWords(i.due, now)}` : ""}` : "it has begun"
      }, h("b", { textContent: n + 1 }), h("span", {}, stopName(name), ...n === marked ? [cap("l")] : []), h("small", { textContent: !until ? "now" : tooLate ? "too late" : stopWords(until, now) }));
    }), button("date", "", "any other time", { otherTime: i.id }, "ghost", "t"), button("back", "", "leaves it as it is", { closeLater: i.id }, "ghost", "esc")),
    other && h("div", { className: "q-acts" }, h("slot", { dataset: { when: i.id } }), button("later", "put off", "off the list until then", { typedTime: i.id }, "", "enter")),
    late && h("p", { className: "q-said bad", role: "alert" }, `${atWords(late, now)} is after its deadline, ${atWords(i.due, now)}. `, button("later", "put off all the same", "off the list until then, past its deadline", { putOff: i.id, until: late }, "", "enter"))
  ]);
}
function unread({ read: { life, tracked, judgedFailed }, now }) {
  const stale = (name, f) => f.read && line(`${name} cannot be read now, items as of ${atWords(f.read, now)}`, "q-said bad", f.why);
  const missing = tracked.failed.filter((f) => !f.read), aside = life.failed.filter((f) => f.of);
  return kept([
    ...life.failed.filter((f) => !f.of).map((f) => stale(lifeName(f.source), f) || line(`lifelog listed nothing from ${lifeName(f.source)}`, "q-said bad", f.why)),
    aside.length && line(`the unfinished work set aside by ${aside.map((f) => f.of).join(", ")} could not be read`, "q-said bad", aside.map((f) => `${f.of}: ${f.why}`).join(`
`)),
    ...tracked.failed.map((f) => stale(f.source, f)),
    missing.length && line(`not read: ${missing.map((f) => f.source).join(", ")}`, "q-said bad", missing.map((f) => f.why).join(`
`)),
    judgedFailed.length && line("some judgments could not be read", "q-said bad", judgedFailed.join(`
`))
  ]);
}
var top = (q, title, says, swap) => h("div", { className: "q-top" }, h("div", {}, h("h2", { textContent: title }), line(says, "q")), h("div", { className: "q-does" }, ...rank(q), ...filter(q), swap));
function rank({ read: { ranking }, asked, now }) {
  if (!ranking)
    return [];
  const { state, full, label, when, title } = standing(ranking, asked, now);
  return [h("button", { className: "q-btn q-rank", dataset: { state }, title, do: { rank: true } }, ring(full), h("span", { textContent: label }), ...when ? [h("span", { className: "q-due", textContent: when })] : [], cap("n"))];
}
function nextView(q) {
  const list = waiting(q.all, q.project), next = nextOf(list), hand = inHand(q), rest = list.length - next.length, without = unranked(list);
  const ahead = appointments(q.read, q.now);
  const card = (i) => h("article", { className: kept(["q-card", i === hand && "current", q.sent.has(i.id) && "sent"]).join(" "), dataset: { id: i.id } }, h("div", { className: "q-crow", role: "button", title: i === hand ? gradeWords(i) : `${gradeWords(i)}; a click opens it`, do: { hand: i.id } }, markOf(q, i), h("span", { className: "q-crow-text" }, ...head(q, i)), ...i === hand ? [cap("j k")] : []), ...i === hand ? [answer(q, i)] : []);
  return [
    top(q, "waiting on you", next.length ? `${next.length} to start now${rest ? `, ${rest} more in the plan` : ""}${without ? `, ${without} not ranked yet` : ""}` : `${list.length} wait, ${without} of them not ranked yet`, button("plan", "plan", "every item on the urgent × important matrix, where you place an item or let it go", { view: "plan" }, "", "p")),
    ...ahead.length ? [h("div", { className: "q-appts" }, ...ahead.map((a) => h("span", { className: "q-appt", title: `${a.detail}, ${untilWords(a.at, q.now)}` }, h("b", { className: "v-num", textContent: dayTime(a.at, q.now) }), h("span", { textContent: a.title }))))] : [],
    ...unread(q),
    next.length ? h("div", { className: "q-cards" }, ...next.map(card)) : line(list.length ? "Nothing ranked is worth starting now. The plan holds the rest: place an item there to bring it here." : "Nothing waits on you.", "q-empty"),
    ...leftLine(q),
    ...awayLine(q)
  ];
}
function planView(q) {
  const list = waiting(q.all, q.project), hand = inHand(q), unplaced = list.filter((i) => !i.place), without = unranked(list);
  const row = (i) => h("div", { role: "button", className: kept(["q-drow", i === hand && "current", q.sent.has(i.id) && "sent"]).join(" "), draggable: true, dataset: { id: i.id }, title: gradeWords(i), do: { hand: i.id } }, markOf(q, i), h("span", { className: "q-title", innerHTML: i.title }), ...i === hand ? [cap("j k")] : [], h("span", { className: "q-meta", textContent: kept([i.kind === "life" ? i.context : i.project, whenWords(i, q.now)]).join(" · ") }));
  const held = (className, drop, title, name, key, here) => h("section", { className, dataset: { drop } }, h("h3", { className: "q", title }, h("span", { className: "qd-name", textContent: name }), ...key ? [cap(key)] : [], h("span", { className: "qd-sum", textContent: here.length || "" })), ...here.map(row));
  return [
    top(q, "plan", `${list.length} wait on you${without ? `, ${without} not ranked yet` : ""}`, button("next", "next", "the few to start now, each with why and its first step", { view: "next" }, "", "p")),
    ...unread(q),
    h("div", { className: "qd-body" }, h("div", {}, h("div", { className: "qd-grid" }, ...QUADRANTS.map(({ name, hint }, n) => held("qd-q", String(n), `${hint}. Drag an item here, or ${n + 1} moves the highlighted one`, name, String(n + 1), list.filter((i) => quadrantOf(i.place) === n)))), ...unplaced.length ? [held("qd-unjudged", "", "what came since the last ranking: 1 to 4 places the highlighted one", "not ranked yet", null, unplaced)] : []), h("div", { className: "q-hand" }, ...hand ? [...head(q, hand), answer(q, hand)] : [line("Nothing waits on you.", "q-empty")], ...leftLine(q), ...awayLine(q)))
  ];
}
var fold = (q, name, says, title, rows) => h("details", { className: "q-away", open: q.unfolded.has(name), dataset: { fold: name } }, h("summary", { className: "q", title }, says, cap("o O")), ...rows);
function leftLine(q) {
  const judged = leftOut(q.all), unjudged = q.all.filter((i) => i.left && !i.away).length - judged.length;
  return judged.length || unjudged ? [fold(q, "left", kept([judged.length && `${judged.length} left out`, unjudged && `${unjudged} more not ranked yet`]).join(", "), "worth less of your time than what the list holds, by the last ranking", judged.map((i) => h("div", { className: "q-gone", dataset: { id: i.id } }, h("span", { title: gradeWords(i) }, i.links?.[0] ? h("a", { href: q.url(i.links[0].href, i.host), target: "_blank", rel: "noopener", innerHTML: i.title }) : h("span", { innerHTML: i.title }), h("span", { className: "q", textContent: ` ${meta(q, i)}` }), ...i.judgment.why ? [h("span", { className: "q-why", textContent: i.judgment.why })] : []), button("enter", "put on the list", "among what is important and not urgent, where it stays until you place it anew or it changes", { place: i.id, quadrant: 1 }, "ghost"))))] : [];
}
function awayLine(q) {
  const until = (i) => i.until ?? Number.MAX_VALUE, away = q.all.filter((i) => i.away).sort((a, b) => until(a) - until(b) || b.actedAt - a.actedAt);
  const counts = Object.entries(AWAY).flatMap(([act, words]) => {
    const n = away.filter((i) => i.act === act).length;
    return n ? [`${n} ${words}`] : [];
  });
  return away.length ? [fold(q, "away", counts.join(", "), "off the list: each comes back at its time, or once it changes", away.map((i) => h("div", { className: "q-gone" }, h("span", {}, h("span", { innerHTML: i.title }), h("span", { className: "q", textContent: ` ${awayWords(i, q.now)}` })), button("undo", "take back", "on the list again; a session told it is done is told it is not", { back: i.id }, "ghost"))))] : [];
}
function filter(q) {
  const live = q.all.filter(stands), held = heldTo(q.all, q.project), projects = [...new Set(live.map((i) => i.project))].sort();
  return projects.length < 2 ? [] : [h("div", { className: "q-where" }, ...projects.map((p) => {
    const on = held === p;
    return h("button", { className: `q-pill${on ? " on" : ""}`, title: on ? "every project and source again" : `only what ${p} holds`, do: { project: on ? "" : p } }, p, h("span", { className: "n", textContent: ` ${live.filter((i) => i.project === p).length}` }));
  }))];
}
var queueView = (q) => q.view === "plan" ? planView(q) : nextView(q);
var QUEUE = "\x00queue";
function queueEntry(q, picked) {
  if (!holds(q))
    return [];
  const list = waiting(q.all, q.project), next = nextOf(list).length;
  return [h("button", {
    className: `queue-entry${picked ? " current" : ""}`,
    do: { pick: QUEUE },
    title: `${list.length} wait on you, ${list.length - unranked(list)} of them ranked: the few to start now first, the rest one key away. super+w opens it over any view`
  }, h("span", { textContent: "waiting on you" }), h("span", { className: next ? "q new" : "q", textContent: next ? `${next} now · ${list.length}` : list.length || "" })), h("div", { className: "sep" })];
}
var holds = (q) => q.all.length > 0 || appointments(q.read, q.now).length > 0;
var shownOf = (q) => JSON.stringify([
  q.all.map((i) => [i.id, i.sig, i.act, i.until, i.word, i.place, i.judgment, i.u?.state]),
  appointments(q.read, q.now).map((a) => a.id),
  q.read.life.failed,
  q.read.tracked.failed,
  q.read.judgedFailed,
  q.read.ranking,
  q.asked,
  q.hand,
  q.view,
  q.project,
  [...q.sent.keys()],
  [...q.failed],
  q.later?.id,
  Math.floor(q.now / 60)
]);

// mx/hub/page/limits.ts
var label = (names, account) => names[account] ?? account.split("/").pop().replace(/^\.+/, "");
var span = (className, textContent, title, dataset) => h("span", { className, textContent, ...title && { title }, ...dataset && { dataset } });
var words = (...parts) => parts.filter(Boolean).join(" ");
var within = (pct) => Math.max(0, Math.min(100, pct));
var meter = (pct, tone, gone = null) => h("span", { className: "meter", dataset: { tone } }, h("span", { className: "fill", style: `width: ${within(pct)}%` }), ...gone !== null ? [h("span", { className: "tick", style: `left: ${within(gone)}%` })] : []);
var tokens = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1000 ? `${Math.floor(n / 1000)}k` : String(n);
function contextUse({ used_percentage, total_input_tokens: n }) {
  const pct = used_percentage ?? 0, tone = pct < 50 ? "ok" : pct < 75 ? "ahead" : "over";
  return h("span", { className: "ctx", title: `context ${Math.floor(pct)}% used${n ? `, ${tokens(n)} tokens` : ""}`, dataset: { tone } }, meter(pct, tone), span("pct", `${Math.floor(pct)}%`));
}
function standing2(l, now) {
  const left = (l.resets_at ?? Infinity) - now, fresh = left <= 0;
  return { left, fresh, used: fresh ? 0 : Math.floor(l.used), gone: isFinite(left) && l.seconds ? 100 * (l.seconds - left) / l.seconds : null };
}
function needOf(p, a, l) {
  const { left, fresh, used, gone } = standing2(l, p.now);
  if (used >= 100)
    return "out";
  if (fresh || gone === null || gone <= 0)
    return null;
  if (used >= 50 && gone / used <= 6 / 7)
    return "out";
  const spent = (p.spender?.accounts ?? []).some((s) => s.account === a.name && s.mode === "spending");
  return l.window === "week" && left <= 2 * 86400 && used / gone <= 0.6 && !a.shared && !spent ? "lapse" : null;
}
function needWords(l, need, now) {
  const { used } = standing2(l, now), at = l.resets_at ? ` ${dayHour(l.resets_at)}` : "";
  return need === "lapse" ? `${100 - used}% lapses${at}` : used >= 100 ? `used up until${at}` : `runs out early, resets${at}`;
}
var nameOf = (l) => words(l.models, l.window);
function limitWords(l, now) {
  const { left, fresh, used, gone } = standing2(l, now);
  return `${nameOf(l)}: ${used}% used${gone === null ? "" : `, ${Math.floor(gone)}% of the window gone`}${isFinite(left) && !fresh ? `, resets in ${shortTime(left)}` : ""}`;
}
function ringed(p, a) {
  const name = label(p.names, a.account), used = (l) => standing2(l, p.now).used;
  const main = a.limits.filter((l) => l.window === "week").sort((x, y) => used(y) - used(x))[0] ?? a.limits[0];
  const others = a.limits.filter((l) => l !== main && needOf(p, a, l) === "out");
  return [
    { account: a.account, l: main, need: needOf(p, a, main), name },
    ...others.map((l) => ({ account: a.account, l, need: "out", name: words(name, l.models !== main.models && l.models, l.window !== "week" && l.window) }))
  ];
}
function ringOf(p, { account, l, need, name }) {
  const { used, left } = standing2(l, p.now), full = Math.min(100, used);
  const arc = (cls, from, long) => long > 0 ? [h("circle", { className: cls, cx: 15, cy: 15, r: 13, pathLength: 100, "stroke-dasharray": `${long} 100`, "stroke-dashoffset": -from })] : [];
  return h("span", {
    className: `ring${p.hidden.has(account) ? " off" : ""}`,
    ...need && { dataset: { need } },
    title: `${label(p.names, account)}, ${limitWords(l, p.now)}${need ? `
${needWords(l, need, p.now)}` : ""}`
  }, h("svg", { viewBox: "0 0 30 30", "aria-hidden": "true" }, ...arc("rest", full, 100 - full), ...arc("used", 0, full)), span("in", need && isFinite(left) ? shortTime(left) : String(used)), span("name", name));
}
function rings(p) {
  const all = p.usage.flatMap((a) => ringed(p, a));
  return all.length ? all.map((r) => ringOf(p, r)) : p.accounts.length ? [span("none", "limits")] : [];
}
function usedOf(l, now) {
  if (!l)
    return span("win", "");
  const { left, fresh, used, gone } = standing2(l, now);
  const tone = gone === null || used <= gone ? "ok" : used <= gone + 15 ? "ahead" : "over";
  return h("span", { className: "win", title: limitWords(l, now), dataset: { tone } }, meter(used, tone, fresh ? null : gone), span("pct", `${used}%`), span("reset", fresh ? "fresh" : isFinite(left) ? shortTime(left) : ""));
}
var weekOf = (a) => a?.limits.find((l) => l.window === "week" && !l.models);
var weekUse = (a, now) => weekOf(a) ? usedOf(weekOf(a), now) : null;
function limitsList(p) {
  const named = p.accounts.length > 1 || p.accounts.some((a) => p.hidden.has(a));
  const rows = p.accounts.flatMap((account) => {
    const a = p.usage.find((x) => x.account === account), needy = a?.limits.length ? ringed(p, a).filter((r) => r.need) : [];
    const says = (l) => needy.filter((r) => r.l === l).map((r) => span("says", needWords(r.l, r.need, p.now), undefined, { need: r.need }));
    const week = weekOf(a), off = p.hidden.has(account);
    const cells = [
      named ? accountName(p, account) : span("account", label(p.names, account), account),
      usedOf(week, p.now),
      ...says(week),
      ...(a?.limits ?? []).filter((l) => l !== week).flatMap((l) => [span("limit", nameOf(l)), usedOf(l, p.now), ...says(l)])
    ];
    return off ? cells.map((c) => ({ ...c, props: { ...c.props, className: `${c.props.className} off` } })) : cells;
  });
  return [...p.accounts.length ? [span("", ""), span("window", "week")] : [], ...rows, ...spenderRows(p.spender)];
}
function accountName(p, account) {
  const hidden = p.hidden.has(account);
  return h("button", {
    className: "account",
    textContent: label(p.names, account),
    dataset: { account },
    ariaPressed: String(!hidden),
    do: { toggle: account },
    title: `${account}: click to ${hidden ? "show" : "hide"} its orchestrators; this browser profile keeps the choice`
  });
}
var spenderRows = (s) => (s?.accounts ?? []).flatMap((a) => [span("account", `drain ${a.account}`), span("spender", a.says ?? a.mode, a.detail ?? a.mode, { mode: a.mode })]);

// mx/hub/page/finding.ts
function found(query, sessions, recordOf) {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length)
    return null;
  const whole = terms.join(" ");
  const known = sessions.map((u, at) => {
    const record = recordOf(u), said = (xs) => xs.filter((x) => !!x);
    const ids = said([u.session, u.short, u.called, ...record?.ids ?? []]).map((id) => id.toLowerCase()), names = said([u.title, ...record?.names ?? []]);
    const holds = (t) => names.some((name) => name.toLowerCase().includes(t)) || ids.some((id) => id.includes(t));
    const line = [...names, ...ids].join(" "), scores = terms.map((t) => fzfScore(line, t));
    return {
      u,
      at,
      hit: terms.every((t, i) => scores[i] !== null && (holds(t) || fzfScore(u.title, t) !== null)),
      byId: ids.includes(whole) ? 2 : ids.some((id) => id.startsWith(whole)) ? 1 : 0,
      wholes: terms.filter(holds).length,
      group: u.indexed ? 3 : u.state === "ended" ? 2 : u.number ? 0 : 1,
      score: scores.reduce((a, b) => a + (b ?? 0), 0),
      length: line.length
    };
  });
  return known.filter((k) => k.hit).sort((a, b) => b.byId - a.byId || b.wholes - a.wholes || a.group - b.group || (b.u.last ?? 0) - (a.u.last ?? 0) || b.score - a.score || a.length - b.length || a.at - b.at).map((k) => k.u);
}
var pickedIn = (hits, picked) => hits.find((u) => u.unit === picked) ?? hits[0];
var movedPick = (hits, picked, step) => hits[Math.max(0, Math.min(hits.length - 1, hits.indexOf(pickedIn(hits, picked)) + step))]?.unit ?? null;
var fzfRank = (items, terms, lineOf, first) => items.flatMap((item, at) => {
  const line = lineOf(item), scores = terms.map((t) => fzfScore(line, t));
  return scores.includes(null) ? [] : [{ item, at, first: +first(item), score: scores.reduce((a, b) => a + b, 0), length: line.length }];
}).sort((a, b) => b.first - a.first || b.score - a.score || a.length - b.length || a.at - b.at).map((x) => x.item);
var FZF = {
  match: 16,
  gapStart: -3,
  gapExtension: -1,
  boundary: 8,
  boundaryWhite: 10,
  boundaryDelimiter: 9,
  nonWord: 8,
  camel123: 7,
  consecutive: 4,
  firstCharMultiplier: 2
};
var WHITE = 0;
var NONWORD = 1;
var DELIMITER = 2;
var LOWER = 3;
var UPPER = 4;
var LETTER = 5;
var NUMBER = 6;
var classOf = (c) => /\p{Ll}/u.test(c) ? LOWER : /\p{Lu}/u.test(c) ? UPPER : /\p{N}/u.test(c) ? NUMBER : /\p{L}/u.test(c) ? LETTER : /\s/.test(c) ? WHITE : "/,:;|".includes(c) ? DELIMITER : NONWORD;
function bonusFor(before, here) {
  if (here >= NONWORD && before === WHITE)
    return FZF.boundaryWhite;
  if (here >= NONWORD && before === DELIMITER)
    return FZF.boundaryDelimiter;
  if (here >= NONWORD && before === NONWORD)
    return FZF.boundary;
  if (before === LOWER && here === UPPER || before !== NUMBER && here === NUMBER)
    return FZF.camel123;
  return here === NONWORD || here === DELIMITER ? FZF.nonWord : here === WHITE ? FZF.boundaryWhite : 0;
}
function fzfScore(line, term) {
  const chars = [...line], P = [...term], M = P.length, T = chars.map((c) => c.toLowerCase());
  const F = [];
  for (let i = 0;i < T.length && F.length < M; i++)
    if (T[i] === P[F.length])
      F.push(i);
  if (F.length < M)
    return null;
  const B = chars.map((c, i) => bonusFor(i ? classOf(chars[i - 1]) : WHITE, classOf(c))), last = T.lastIndexOf(P[M - 1]);
  let H = new Array(T.length).fill(0), C = new Array(T.length).fill(0), inGap = false, best = 0;
  for (let j = F[0];j <= last; j++) {
    const hit = T[j] === P[0], before = j > F[0] ? H[j - 1] : 0;
    H[j] = hit ? FZF.match + B[j] * FZF.firstCharMultiplier : Math.max(before + (inGap ? FZF.gapExtension : FZF.gapStart), 0);
    if (hit)
      C[j] = 1;
    inGap = !hit;
    if (M === 1 && hit)
      best = Math.max(best, H[j]);
  }
  for (let i = 1;i < M; i++) {
    const over = H, runs = C, from = F[i];
    H = new Array(T.length).fill(0);
    C = new Array(T.length).fill(0);
    inGap = false;
    for (let j = from;j <= last; j++) {
      const gapped = (j > from ? H[j - 1] : 0) + (inGap ? FZF.gapExtension : FZF.gapStart);
      let matched = 0, run = 0;
      if (T[j] === P[i]) {
        let b = B[j];
        run = runs[j - 1] + 1;
        matched = over[j - 1] + FZF.match;
        if (run > 1) {
          const opened = B[j - run + 1];
          if (b >= FZF.boundary && b > opened)
            run = 1;
          else
            b = Math.max(b, FZF.consecutive, opened);
        }
        if (matched + b < gapped)
          [matched, run] = [matched + B[j], 0];
        else
          matched += b;
      }
      C[j] = run;
      inGap = matched < gapped;
      H[j] = Math.max(matched, gapped, 0);
      if (i === M - 1)
        best = Math.max(best, H[j]);
    }
  }
  return best;
}

// mx/hub/page/rows.ts
var span2 = (className, textContent, title) => h("span", { className, textContent, ...title && { title } });
var plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
var badge = (name, className, says, title) => h("span", { className: `ic ${className}`, title }, icon(RAIL_ICONS[name], "i"), says);
var copyable = (className, says, value, title) => h("span", { className, textContent: says, title, dataset: { copy: value }, do: { copy: value } });
function badges(r, u) {
  const n = u.needs_you, opened = fresh(u, r.current).length, idle = u.state === "idle", waits = idle ? runs(u) : [], unread = idle && unreadJobs(u);
  return kept([
    u.state === "waiting" && badge("alarm", "blocked", "blocked", `blocked in its terminal${u.waiting_for ? `: ${u.waiting_for}` : ""}`),
    u.tty_job && badge("terminal", "tty", u.tty_job.job, saidLine(u)),
    n?.questions && badge("question", "needs", String(n.questions), plural(n.questions, "open question")),
    n?.todos && badge("todo", "needs", String(n.todos), plural(n.todos, "to-do")),
    opened && badge("page", "new", String(opened), `${plural(opened, "page")} an agent opened since you were last here`),
    (waits.length || unread) && badge("hourglass", "runs", `${waits.length || ""}${unread ? "?" : ""}`, kept([waits.length && `waiting on ${waits.map((w) => w.what).join("; ")}`, unread]).join("; ")),
    readyToHandOff(u) && badge("handoff", "handoff", "", "ready to hand off")
  ]);
}
function facts(r, u) {
  const id8 = u.session?.slice(0, 8), name = u.short || id8;
  return kept([
    u.last ? h("span", { className: "ago", textContent: ago(u.last, r.now), title: `last turn ended ${dayClock(u.last * 1000)}`, dataset: { at: u.last } }) : span2("ago", ""),
    u.context ? contextUse(u.context) : span2("ctx", ""),
    r.hosts.length > 1 && badge("server", "host", u.host, `runs on ${u.host}`),
    u.called && copyable("called", u.called, u.called, "what the session is called, the same through every handoff, move and rename: a click copies it"),
    name && !(u.called && name === id8) && (name === id8 ? copyable("sid", name, u.session, `session ${u.session}: a click copies it`) : copyable("sid", name, name, "the session's name: a click copies it")),
    u.unreachable && u.copy && span2("copy", `copy, ${u.copy.state} ${dayClock(u.copy.at * 1000)}`, copyWords(u.copy)),
    u.started_by && span2("starter", `by ${u.started_by}`, `started by the session ${u.started_by}`),
    u.forked && span2("forked", `forked on ${u.forked.on}`, forkedWords(u.forked)),
    u.released && span2("released", `released to ${u.released.to}`, releasedWords(u.released))
  ]);
}
var iconButton = (name, title, does, more = {}, ...children) => h("button", { type: "button", className: name, title, ...more, do: does }, icon(RAIL_ICONS[name], "i"), ...children);
function asideActs(u) {
  const act = (name, words, does, ...children) => iconButton(name, u.unreachable ? `${words}: not while its host does not answer` : words, does, { ariaDisabled: String(!!u.unreachable) }, ...children);
  return h("span", { className: "aside-acts" }, act("back", `bring it back (ctrl+alt+d in it)${resumable(u) ? `: ${resumeTitle(u)}` : u.state === "ended" ? ", among the ended" : ", into the numbers"}`, { back: u.unit }), u.unlisted ? act("relist", "put it back on the list of those set aside (ctrl+alt+shift+d in it)", { list: u.unit, listed: true }, "put back") : act("unlist", "take it off this list (ctrl+alt+shift+d in it): its page and transcript stay, and the search still finds it", { list: u.unit, listed: false }));
}
var nav = (to, props, marked, title, badged, cap, said) => h(to === null ? "button" : "a", { ...props, ...to !== null && { href: addressOf(to) } }, marked, span2("name", title), h("span", { className: "badges" }, ...badged), cap, h("span", { className: "icons" }, ...said));
var resumeButton = (u) => h("button", { className: "resume", textContent: "resume", title: resumeTitle(u), do: { resume: u.unit } });
function unitRow(r, u, search) {
  const key = !!u.number && u.number < 10, arrived = r.arrived.get(u.unit), looks = kept(["unit", !u.number && "quiet", u.unlisted && "unlisted", arrived !== undefined && "landed"]);
  const tools = kept([
    keepsPin(u) && iconButton("pin", u.place ? `pinned to ${u.place}: click to unpin` : "pin to the first free place on top (ctrl+alt+p, then a number, picks the place)", { pin: u.unit }, { className: u.place ? "pin on" : "pin" }),
    !paneRefusal(u) && h("button", {
      className: "close",
      textContent: "✕",
      do: { close: u.unit },
      title: "kill every tmux pane this session runs in, its shell too; a second click confirms (ctrl+alt+x)"
    })
  ]);
  return h("div", { className: looks.join(" "), dataset: { unit: u.unit }, ...arrived !== undefined && { style: `animation-delay: ${-arrived}ms` } }, nav(u.unit, {
    className: kept(["nav", u.unit === r.current && "current", search?.picked && "picked"]).join(" "),
    dataset: u.session ? { session: u.session } : { loose: "" },
    do: search ? { pick: u.unit } : { go: u.unit }
  }, mark(u, r.current), u.title, badges(r, u), h("kbd", { className: "cap", ...key && { textContent: u.number, title: `ctrl+alt+${u.number}` } }), facts(r, u)), ...tools.length ? [h("span", { className: "tools" }, ...tools)] : [], ...u.dismissed ? [asideActs(u)] : resumable(u) ? [resumeButton(u)] : [], ...u.unreachable && u.copy && !u.forked ? [h("button", { className: "resume", textContent: `fork onto ${r.home}`, title: forkTitle(u, r.home), do: { fork: u.unit } })] : []);
}
var START_PHASES = {
  asked: "asking the hub to start it",
  environment: "loading the project's environment",
  session: "waiting for the session to register",
  reading: "started, waiting for the hub to read it"
};
function startRow(r, s) {
  const landed = r.units.some((u) => u.unit === s.unit), prompt = s.prompt.trim();
  const act = (className, words, title, does) => h("button", { type: "button", className, title, do: does }, icon(ACT_ICONS[className]), h("span", { textContent: words }));
  return h("div", { className: `unit starting${s.error ? " failed" : ""}`, dataset: { ask: s.ask } }, nav(landed ? s.unit : null, { className: "nav", ...landed && { do: { go: s.unit } }, title: kept([
    s.error ? `failed start: ${s.error}` : "starting",
    kept([s.shown, s.host !== r.home && `on ${s.host}`, s.harness, s.profile, s.model, s.effort, s.mode]).join(" · "),
    prompt && `first prompt: ${prompt}`,
    s.kept
  ]).join(`
`) }, h("span", { className: "mark", dataset: { state: s.error ? "failed" : "starting" } }), s.title || prompt.split(`
`)[0] || `new session in ${s.shown}`, [], h("kbd", { className: "cap" }), [span2("phase", s.error ? s.error.split("; ")[0] : START_PHASES[s.phase ?? "asked"])]), ...s.error ? [h("div", { className: "acts" }, ...landed ? [] : [act("again", "start again", `the start form as this start had it${prompt ? ", its first prompt in it" : ""}`, { again: s.ask })], act("close", "dismiss", "take this failed start off the rail", { dismiss: s.ask }))] : []);
}
function section(r, id, label, rows, count = rows.length) {
  const shut = r.folded.has(id) && count > 0;
  return [h("h2", { className: "section", dataset: { section: id } }, h("button", {
    type: "button",
    className: "fold",
    ariaExpanded: String(!shut),
    do: { fold: id },
    title: shut ? `${count} folded away: a click shows them` : "a click folds this away to its heading"
  }, span2("label", label), ...shut ? [span2("count", String(count))] : [])), ...shut ? [] : rows];
}
function killedRow(r, u) {
  const resumes = resumable(u);
  return h("div", { className: "unit quiet died", dataset: { unit: u.unit } }, nav(u.unit, {
    className: `nav${u.unit === r.current ? " current" : ""}`,
    dataset: { session: u.session },
    do: resumes ? { resume: u.unit } : { go: u.unit },
    ...resumes && { title: "a click resumes it in a new tmux window" }
  }, h("span", { className: "mark" }), u.title, [span2("when", dayClock(u.killed.at * 1000))], h("kbd", { className: "cap" }), [span2("cause", u.killed.cause)]), h("span", { className: "died-acts" }, ...resumes ? [resumeButton(u)] : [], ...u.unreachable ? [] : [h("button", {
    className: "mark-read",
    textContent: "mark read",
    do: { read: u.unit },
    title: "take it off this list, among the ended: its page and transcript stay"
  })]));
}
function killed(r) {
  const units = r.units.filter((u) => u.killed).sort((a, b) => b.killed.at - a.killed.at), command = "systemctl --user start killed-sessions";
  if (!units.length && !r.missed.length)
    return [];
  const [heading, ...rows] = section(r, "killed", "closed unexpectedly", units.map((u) => killedRow(r, u)));
  return [heading, ...r.missed.length ? [h("span", { className: "kills-missed" }, `not recording on ${r.missed.join(", ")}`, copyable("", command, command, `starts what records them, run on ${r.missed.join(" and on ")}: a click copies it`))] : [], ...rows];
}
var projectNamed = (path) => path.replace(/\/+$/, "").split("/").pop().replace(/^\.+/, "");
function listed2(r) {
  const numbered = r.units.filter((u) => u.number), rest = numbered.filter((u) => !u.place), pins = numbered.filter((u) => u.place);
  const groupOf = (u) => viewGroup(r.view, u);
  const starts = r.starts.filter((s) => !s.listed).map((s) => ({ s, group: groupOf(r.units.find((u) => u.unit === s.unit) ?? { host: s.host, project: projectNamed(s.project) }) }));
  const groups = r.view.group ? [...new Set([...rest.map(groupOf), ...starts.map((s) => s.group)])].sort((a, b) => a.localeCompare(b)) : [""];
  return [...pins.map((u) => unitRow(r, u)), ...groups.flatMap((g) => {
    const rows = [...rest.filter((u) => groupOf(u) === g).map((u) => unitRow(r, u)), ...starts.filter((s) => s.group === g).map((s) => startRow(r, s.s))];
    return g ? section(r, `${r.view.group}:${g}`, g, rows) : rows;
  })];
}
var ENDED_SHOWN = 5;
function besides(r) {
  const rows = (units) => units.map((u) => unitRow(r, u));
  const ended = (units) => {
    if (units.length <= ENDED_SHOWN)
      return rows(units);
    const shown = r.endedUnfolded ? units : units.filter((u, i) => i < ENDED_SHOWN || u.unit === r.current);
    return [...rows(shown), h("button", { className: "more", textContent: r.endedUnfolded ? "fewer" : `${units.length - shown.length} more`, do: { ended: true } })];
  };
  const list = (id, label, holds, draw = rows, always = false) => {
    const units = r.units.filter((u) => !u.number && holds(u) && (!u.unlisted || r.leaving.has(u.unit)));
    return units.length || always ? section(r, id, label, draw(units), units.length) : [];
  };
  return [
    ...r.silent.flatMap((x) => list(`down:${x.host}`, notAnswering(x.host, x.unreachable), (u) => u.host === x.host && !!u.session && u.state !== "ended", rows, true)),
    ...list("loose", "no session", (u) => !u.session),
    ...list("ended", "ended", (u) => u.state === "ended" && !u.dismissed && !u.killed, ended),
    ...list("aside", "set aside", (u) => u.dismissed && !u.killed && (!u.unreachable || u.state === "ended"))
  ];
}
function foundRows(r, hits, picked, unread) {
  const none = (textContent) => h("div", { className: "found-none", textContent });
  return [
    ...hits.length ? hits.map((u) => unitRow(r, u, { picked: u === pickedIn(hits, picked) })) : [none("no session matches")],
    ...unread.filter(([, left]) => left).map(([host, left]) => none(`reading ${host}'s transcripts, ${left} to go`))
  ];
}
function hostMoves(r) {
  const others = r.answering.filter((x) => x !== r.home);
  if (!others.length || !r.answering.includes(r.home))
    return [];
  const button = (from, to) => {
    const armed = r.moving === `${from}>${to}`;
    return h("button", {
      className: `move-host${armed ? " armed" : ""}`,
      do: { move: [from, to] },
      textContent: armed ? `move every idle or ended session of ${from} to ${to}? again to confirm` : `move ${from}'s idle and ended sessions to ${to}`,
      title: `for a planned shutdown of ${from}: ${from} releases each of them, closing its pane where it is idle, and ${to} takes them over; one at work is refused, and said so`
    });
  };
  return [h("h2", { textContent: "hosts" }), ...others.flatMap((p) => [button(p, r.home), button(r.home, p)])];
}
var jobsUnread = (units) => [...new Map(units.filter((u) => unreadJobs(u)).map((u) => [u.host, u.jobs_unread]))].map(([host, why]) => `the jobs on ${host} could not be read: ${why}`).join(`
`);
function peek(u, current, manyHosts) {
  const said = saidLine(u);
  return [
    span2("title", u.title),
    ...said ? [span2("said", said)] : [],
    span2("state", mark(u, current).props.title || (u.killed ? killedWords(u, manyHosts) : u.state === "ended" ? "ended" : u.session ? "" : "pages no session opened")),
    h("span", { className: "ids" }, ...kept([
      u.killed && u.called && copyable("called", u.called, u.called, "what the session is called: a click copies it"),
      u.tree && copyable("tree", u.tree, u.tree, `the tree it works on${u.repo ? ` in ${u.repo}` : ""}: a click copies it`),
      u.session && copyable("session", u.session, u.session, "a click copies the session id"),
      u.started && span2("started", `first seen ${dayClock(u.started * 1000)}`)
    ]))
  ];
}
function rowKey(row, index) {
  const ds = row.props.dataset;
  if (ds?.unit !== undefined)
    return `${row.props.className?.includes("died") ? "k:" : "u:"}${ds.unit}`;
  if (ds?.ask !== undefined)
    return `s:${ds.ask}`;
  if (ds?.section !== undefined)
    return `h:${ds.section}`;
  if (row.props.do && "move" in row.props.do)
    return `m:${row.props.do.move.join(">")}`;
  if (row.props.className === "more" || row.props.className === "kills-missed")
    return row.props.className;
  if (row.tag === "h2")
    return `h2:${row.props.textContent ?? index}`;
  return `i:${index}`;
}
function planList(prev, next) {
  const sameOrder = prev.length === next.length && prev.every((p, i) => p.key === next[i].key);
  if (sameOrder) {
    const changed = [];
    for (let i = 0;i < next.length; i++)
      if (prev[i].json !== next[i].json)
        changed.push(i);
    return { sameOrder: true, changed };
  }
  const byKey = new Map, keep = [];
  for (let i = 0;i < prev.length; i++)
    if (!byKey.has(prev[i].key))
      byKey.set(prev[i].key, i);
  for (let j = 0;j < next.length; j++) {
    const i = byKey.get(next[j].key);
    keep.push(i !== undefined && prev[i].json === next[j].json ? i : null);
  }
  return { sameOrder: false, keep };
}

// mx/hub/page/viewbar.ts
function leavable(units) {
  const live = units.filter((u) => u.session && u.state !== "ended" && !u.unreachable), each = (of) => [...new Set(live.map(of))].sort();
  return { hosts: each((u) => `host:${u.host}`), projects: each((u) => `project:${projectOf(u)}`) };
}
var named2 = (id) => id.slice(id.indexOf(":") + 1);
var toggle = (c, ...children) => h("button", { type: "button", className: `toggle${c.on ? " on" : ""}`, title: c.tip, dataset: { pill: c.id, ...c.key && { key: c.key } }, ariaPressed: String(c.on), do: c.does }, ...children, ...c.key ? [h("kbd", { className: "cap", textContent: c.key })] : []);
function viewBar(units, view) {
  const { hosts, projects } = leavable(units), left = [...hosts, ...projects].filter((id) => view.hidden.includes(id));
  const button = (name, c, ...more) => toggle(c, h("span", { className: "icon" }, icon(VIEW_ICONS[name], "i")), ...more);
  const group = (...buttons) => h("span", { className: "icons-group", role: "group" }, ...buttons);
  return h("div", { className: "bar", role: "toolbar" }, group(...Object.keys(SORTS).map((k) => button(k, { id: `sort:${k}`, key: SORTS[k].key, on: view.sort === k, tip: `order: ${SORTS[k].tip}`, does: { view: { sort: k } } }))), group(button("working", {
    id: "working",
    key: "w",
    on: view.working,
    does: { view: { working: !view.working } },
    tip: "at work on top: the sessions at work first, the order under them as it is"
  })), group(...["host", "project"].map((g) => button(g, {
    id: `group:${g}`,
    key: g === "host" ? "o" : "g",
    on: view.group === g,
    does: { view: { group: view.group === g ? "" : g } },
    tip: view.group === g ? `grouped by ${g}: a click lists them as one` : `a heading for each ${g}, its sessions under it`
  }))), group(button("filter", {
    id: "filters",
    key: "f",
    on: left.length > 0,
    does: { filters: true },
    tip: left.length ? `left out: ${left.map(named2).join(", ")}. A click picks what to leave out` : "a click picks hosts or projects to leave out"
  }, ...left.length ? [h("span", { className: "count", textContent: left.length })] : [])), ...viewChanged(view) ? [group(button("reset", {
    id: "reset",
    key: "r",
    on: false,
    does: { view: VIEW },
    tip: "back to the default view: every session, grouped by project, in the order the hub first saw them"
  }))] : []);
}
function filterList(units, view) {
  const { hosts, projects } = leavable(units);
  return [...hosts.length > 1 ? hosts : [], ...projects].map((id) => {
    const on = view.hidden.includes(id), name = named2(id);
    return toggle({
      id,
      on,
      tip: on ? `${name}'s sessions are left out: a click lists them again` : `a click leaves ${name}'s sessions out`,
      does: { view: { hidden: on ? view.hidden.filter((x) => x !== id) : [...view.hidden, id] } }
    }, h("span", { className: "name", textContent: name }));
  });
}
var STEPS = { ArrowLeft: -1, ArrowUp: -1, h: -1, k: -1, ArrowRight: 1, ArrowDown: 1, l: 1, j: 1 };
function alongKey(key, letters, at) {
  const step = STEPS[key], n = letters.length, own = letters.indexOf(key);
  if (key === "Escape")
    return "leave";
  if (step && n)
    return { focus: (at + step + n) % n };
  if (key === "Home" || key === "End")
    return { focus: key === "Home" ? 0 : n - 1 };
  return own < 0 ? null : { focus: own, take: true };
}

// mx/hub/page/hours.ts
var HOURS_UI = { table: false, role: "all", open: [], all: [], measure: "hours", view: "did", asked: 0 };
var oneDecimal = (n) => n?.toFixed(1) ?? "–";
var numberOf = (week, key) => {
  const n = week[key];
  return typeof n === "number" ? n : null;
};
var toggled2 = (keys, key) => keys.includes(key) ? keys.filter((k) => k !== key) : [...keys, key];
var swatch = (b) => h("i", { className: "swatch", style: `background:${b.ink}` });
var lastThenWeeks = (found, last = "last 7 days", week = (day) => day) => [[last, found.last_7_days], ...found.weeks.toReversed().map((w) => [week(dayOf(w.from)), w])];
function agentHours(found, ui, address) {
  const rows = [
    ["week from", ...found.figures.map((f) => f.head)],
    ...lastThenWeeks(found).map(([name, w]) => [name, ...found.figures.map((f) => oneDecimal(numberOf(w, f.key)))])
  ];
  const tickets = [["ticket", "repo", "hours", ""], ...found.tickets.map((t) => [t.title, t.repo, oneDecimal(t.hours), t.became])];
  const went = wentTables(found);
  const all = [rows, ...went, tickets].map((t) => t.map((r) => r.join("\t")).join(`
`)).join(`

`);
  const cells = (tag, row) => h("tr", {}, ...row.map((textContent, i) => h(tag, { textContent, title: tag === "th" && found.figures[i - 1]?.says || "" })));
  const plainRow = (tag, row) => h("tr", {}, ...row.map((textContent) => h(tag, { textContent })));
  const counted = new Date(found.at * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return h("section", { className: "agent-hours" }, h("div", { className: "foot" }, h("h3", { textContent: "agent hours by week" }), h("button", {
    className: "q link turn",
    dataset: { cap: "y" },
    textContent: ui.table ? "charts" : "table",
    do: { turn: true },
    title: ui.table ? "the figures over time (ctrl+alt+y)" : "every figure of every week, to copy as text (ctrl+alt+y)"
  }), ...ui.table ? [h("button", {
    className: "q link copy",
    textContent: "copy",
    title: "every table here as tab-separated text",
    do: { copy: all, what: "the agent hours by week" }
  })] : []), ...ui.table ? [
    h("div", { className: "scroll" }, h("table", { className: "weeks" }, h("thead", {}, cells("th", rows[0])), h("tbody", {}, ...rows.slice(1).map((r) => cells("td", r))))),
    ...went.map(([head = [], ...body]) => h("div", { className: "scroll" }, h("table", { className: "went-table" }, h("thead", {}, plainRow("th", head)), h("tbody", {}, ...body.map((r) => plainRow("td", r)))))),
    mostWorked(found, address)
  ] : [
    h("div", { className: "lines" }, ...found.figures.filter((f) => f.chart).map((f) => weekLine(found, f))),
    wentOn(found, ui),
    mostWorked(found, address)
  ], h("p", { className: "q", textContent: `${found.note} Counted ${counted} from ${found.read.join(", ")}.` }));
}
function weekLine(found, f, W = 260, H = 64) {
  const weeks = found.weeks, at = (i, key) => numberOf(weeks[i], key), [low, high] = f.band ?? [f.key, f.key], n = weeks.length;
  const top = Math.max(...weeks.map((w) => Math.max(numberOf(w, f.key) ?? 0, numberOf(w, high) ?? 0))) || 1;
  const x = (i) => 6 + (n > 1 ? i * (W - 12) / (n - 1) : 0), y = (v) => H - (v ?? 0) / top * (H - 16);
  const runs = weeks.reduce((runs, w, i) => numberOf(w, f.key) === null ? [...runs, []] : [...runs.slice(0, -1), [...runs.at(-1), i]], [[]]).filter((r) => r.length);
  const points = (run, key) => run.map((i) => `${x(i).toFixed(1)},${y(at(i, key)).toFixed(1)}`);
  const peak = weeks.reduce((p, _, i) => (at(i, f.key) ?? 0) > (at(p, f.key) ?? 0) ? i : p, 0), last = at(n - 1, f.key), most = at(peak, f.key);
  const says = (w) => {
    const from = numberOf(w, low), to = numberOf(w, high);
    return `week from ${dayOf(w.from)}: ${oneDecimal(numberOf(w, f.key))}${f.band && from !== null && to !== null ? ` (${oneDecimal(from)} to ${oneDecimal(to)})` : ""}`;
  };
  const plot = h("svg", { viewBox: `0 0 ${W} ${H + 18}`, role: "img", "aria-label": `${f.label}, by week` }, h("line", { className: "base", x1: 0, x2: W, y1: H, y2: H }), ...f.band ? runs.map((r) => h("polygon", { className: "band", points: [...points(r, high), ...points(r, low).reverse()].join(" ") })) : [], ...runs.map((r) => r.length > 1 ? h("polyline", { className: "line", points: points(r, f.key).join(" ") }) : h("circle", { className: "point", cx: x(r[0]), cy: y(at(r[0], f.key)), r: 2 })), ...last === null ? [] : [h("circle", { className: "now", cx: x(n - 1), cy: y(last), r: 4 })], ...most ? [h("text", { x: x(peak), y: y(most) - 7, "text-anchor": peak === 0 ? "start" : peak === n - 1 ? "end" : "middle" }, oneDecimal(most))] : [], h("text", { x: 0, y: H + 14 }, dayOf(weeks[0].from)), h("text", { x: W, y: H + 14, "text-anchor": "end" }, "this week"), ...weeks.map((w, i) => h("rect", { className: "week", x: x(i) - W / n / 2, y: 0, width: W / n, height: H }, h("title", {}, says(w)))));
  return h("figure", { dataset: { key: f.key } }, h("h3", { textContent: f.label, title: f.says }), h("div", { className: "said" }, h("b", { textContent: oneDecimal(numberOf(found.last_7_days, f.key)) }), h("span", { className: "q", textContent: "last 7 days" })), h("div", {}, plot));
}
var JOBS_FIRST = 8;
var GROUP_INKS = { tests: "--accent", model: "--series-2", programs: "--series-1", waiting: "--series-4", still: "--edge" };
var inkOf = (g) => `var(${GROUP_INKS[g.key] ?? "--rest"})`;
var inGroup = (g, parts) => g.parts.reduce((sum, p) => sum + (parts[p.key] ?? 0), 0);
var hoursOver = (groups, parts) => groups.reduce((sum, g) => sum + inGroup(g, parts), 0);
var partsOf = (week, roles, of = "activity") => roles.reduce((all, r) => {
  for (const [part, amount] of Object.entries(week[of]?.[r.key] ?? {}))
    all[part] = (all[part] ?? 0) + amount;
  return all;
}, {});
var inHours = ({ groups }) => ({
  bands: groups.map((g) => ({ ...g, ink: inkOf(g) })),
  besideRole: (n) => `${oneDecimal(n)} h`,
  inReading: oneDecimal,
  aboveBar: (n) => n < 9.95 ? oneDecimal(n) : String(Math.round(n)),
  atTick: String,
  of: (week, roles) => {
    const parts = partsOf(week, roles);
    return Object.fromEntries(groups.map((g) => [g.key, inGroup(g, parts)]));
  }
});
var inDollars = ({ kinds }) => ({
  bands: kinds.map((k) => ({ ...k, work: true, ink: KIND_INKS[k.key] ?? "var(--rest)" })),
  besideRole: usd,
  inReading: usd,
  aboveBar: usd,
  atTick: usd,
  of: (week, roles) => partsOf(week, roles, "cost")
});
var overall = (bands, amounts) => bands.reduce((sum, b) => sum + (amounts[b.key] ?? 0), 0);
var usd = (n) => `$${n > 0 && n < 9.995 ? n.toFixed(2) : Math.round(n).toLocaleString("en-US")}`;
var KIND_INKS = {
  output: "var(--series-3)",
  first: "color-mix(in srgb, var(--series-3) 62%, var(--ground))",
  again: "color-mix(in srgb, var(--series-3) 32%, var(--ground))",
  untold: "repeating-linear-gradient(135deg, color-mix(in srgb, var(--series-3) 55%, var(--ground)) 0 2px, transparent 2px 5px)"
};
var unpricedHours = (activity, week, roles) => hoursOver(activity.groups.filter((g) => g.work), partsOf(week, roles, "unpriced"));
function hourly(week, activity, cost, role) {
  const hours = hoursOver(activity.groups.filter((g) => g.work), week.activity?.[role.key] ?? {}) - unpricedHours(activity, week, [role]);
  return hours > 0.005 ? overall(cost.kinds, week.cost?.[role.key] ?? {}) / hours : null;
}
function wentOn(found, ui) {
  const { activity, cost, purposes } = found;
  if (!activity)
    return "";
  const view = (key, name) => h("button", {
    textContent: name,
    ariaPressed: String(ui.view === key),
    dataset: { view: key },
    do: { ui: { view: key }, focus: `[data-view="${key}"]` }
  });
  const did = `what the agent hours ${cost && ui.measure === "dollars" ? "cost" : "went on"}`;
  const heading = purposes ? h("div", { className: "views" }, view("did", did), view("for", "what they were for")) : h("h3", { textContent: did });
  const sorted = purposes && ui.view === "for";
  const measured = (key, title) => h("button", {
    textContent: key,
    title,
    ariaPressed: String(ui.measure === key),
    dataset: { measure: key },
    do: { ui: { measure: key }, focus: `[data-measure="${key}"]` }
  });
  return h("div", { className: "went" }, h("div", { className: "heads" }, heading, ...cost && !sorted ? [h("div", { className: "views" }, measured("hours", ""), measured("dollars", "what the tokens cost (ctrl+alt+? says how they are counted)"))] : []), ...sorted ? wentFor(purposes, activity, found.host, ui) : wentDid(found, activity, ui));
}
var givenBack = (ui, asked) => ui.asked === asked ? { ...ui, asked: 0 } : ui;
var unheard = ({ result, failed, running }, asked) => asked > 0 && !running && (failed?.at ?? 0) * 1000 <= asked && (result?.at ?? 0) * 1000 <= asked;
function wentFor({ result, failed, running, can_sort }, activity, host, ui) {
  const when = (at) => DAY_CLOCK.format(at * 1000), names = Object.fromEntries(activity.roles.map((r) => [r.key, r.name]));
  const inks = (result?.purposes ?? []).map((p, i) => p.key === "unclear" ? "var(--rest)" : `var(--series-${i + 1})`);
  const rows = Object.entries(result?.hours ?? {}).map(([role, hours]) => {
    const whole = Object.values(hours).reduce((a, b) => a + b, 0) || 1;
    const shown = result.purposes.map((p, i) => ({ ...p, ink: inks[i], share: (hours[p.key] ?? 0) / whole })).filter((p) => p.share >= 0.005);
    return h("div", { className: "purpose", dataset: { role } }, h("span", { textContent: names[role] ?? role }), h("span", { className: "bar" }, ...shown.map((p) => h("span", { style: `width:${p.share * 100}%;background:${p.ink}` }))), h("span", { className: "legend q" }, ...shown.map((p) => h("span", { title: p.says }, h("i", { className: "swatch", style: `background:${p.ink}` }), `${p.name} `, h("b", { textContent: `${Math.round(p.share * 100)}%` })))));
  });
  const busy = !!running || ui.asked > 0;
  return [
    ...rows,
    h("p", { className: "q sum", textContent: result ? `Shares of the hours at work in ${result.runs.worker + result.runs.session} runs drawn at random from the 7 days before ${when(result.at)}: ${result.runs.worker} of workers, ${result.runs.session} sessions with you. Sonnet read their steps. In a comparison it gave 92% of the time the purpose a stronger model did.` : "No sample has been sorted yet." }),
    ...failed ? [h("p", { className: "q failed", textContent: `The sorting of ${when(failed.at)} failed: ${failed.why}.${result ? " What stands here is the one before it." : ""}` })] : [],
    ...can_sort ? [h("div", { className: "foot" }, h("button", {
      className: "start",
      disabled: busy,
      textContent: busy ? "sorting" : "sort a fresh sample",
      do: { sort: host },
      title: "Sonnet reads the steps of about 30 of the last week's finished runs and sessions, which takes a few minutes. It also runs by itself once a week."
    }), h("span", { className: "q price", textContent: running ? `at work since ${when(running.at)}` : busy ? "starting" : result ? `costs about $${result.cost.toFixed(2)}, as the last one did, and never over $2` : "costs under $2" }))] : []
  ];
}
function wentDid(found, activity, ui) {
  const { roles } = activity, { cost } = found, priced = ui.measure === "dollars" ? cost : undefined;
  const { bands, of, besideRole, inReading, aboveBar, atTick } = priced ? inDollars(priced) : inHours(activity);
  const work = bands.filter((b) => b.work), still = bands.filter((b) => !b.work), lately = found.last_7_days, all = of(lately, roles);
  const reading = (title, rows) => h("span", { className: "reading" }, h("span", { className: "q", textContent: title }), ...rows.map(([b, amount, says]) => h("span", {}, b ? swatch(b) : "", h("b", { textContent: amount }), says)));
  const worked = roles.filter((r) => lately.activity?.[r.key] || found.weeks.some((w) => w.activity?.[r.key]));
  const choice = (key, name) => h("button", {
    textContent: name,
    ariaPressed: String(ui.role === key),
    dataset: { role: key },
    do: { ui: { role: key }, focus: `[data-role="${key}"]` }
  });
  const picked = roles.filter((r) => ui.role === "all" || r.key === ui.role);
  const weeks = found.weeks.map((w) => ({ from: w.from, amounts: of(w, picked), unpriced: priced ? unpricedHours(activity, w, picked) : 0 }));
  const most = Math.max(...weeks.map(({ amounts }) => Math.max(overall(work, amounts), overall(still, amounts)))) || 1;
  const step = [0.25, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000].find((n) => most / n <= 4) ?? 5000, top = Math.ceil(most / step) * step;
  const stack = (bands, amounts, className, above = "") => h("span", { className }, ...bands.filter((b) => amounts[b.key]).map((b) => h("i", { style: `height:${amounts[b.key] / top * 100}%;background:${b.ink}` })), ...above ? [h("b", { textContent: above })] : []);
  const column = ({ from, amounts, unpriced }) => {
    const sum = overall(work, amounts), bar = stack(work, amounts, "stack", sum ? aboveBar(sum) : unpriced ? "no prices" : "");
    return h("div", { className: "column", tabIndex: 0 }, bar, stack(still, amounts, "stack still"), h("span", { className: "q", textContent: dayOf(from) }), reading(`week from ${dayOf(from)}`, [
      ...bands.filter((b) => amounts[b.key]).map((b) => [b, inReading(amounts[b.key]), b.name]),
      ...unpriced >= 0.05 ? [[null, `${oneDecimal(unpriced)} h`, "with no price"]] : []
    ]));
  };
  const widest = Math.max(...worked.map((r) => overall(bands, of(lately, [r])))) || 1;
  const role = (r) => {
    const amounts = of(lately, [r]), whole = overall(bands, amounts), share = (n) => `${Math.round(n / whole * 100)}%`, rate = cost ? hourly(lately, activity, cost, r) : null, open2 = ui.open.includes(r.key);
    const detail = priced ? jobsOf(priced, r, bands, ui) : partsIn(lately, activity, r, !open2);
    return [h("button", {
      className: `role${cost ? " rated" : ""}`,
      ariaExpanded: String(open2),
      dataset: { opens: r.key },
      do: { ui: { open: toggled2(ui.open, r.key) }, focus: `[data-opens="${r.key}"]` }
    }, h("span", { textContent: r.name }), h("span", { className: "q", textContent: priced && !whole ? "–" : besideRole(overall(work, amounts)) }), h("span", { className: "bar" }, ...bands.filter((b) => (amounts[b.key] ?? 0) / widest >= 0.002).map((b) => h("span", { className: b.work ? "" : "still", style: `width:${amounts[b.key] / widest * 100}%;background:${b.ink}` }, reading(r.name, [[b, inReading(amounts[b.key]), `${b.name}, ${share(amounts[b.key])}`]])))), ...cost ? [h("span", { className: "q", textContent: rate === null ? "no price" : `${usd(rate)} an hour` })] : []), detail];
  };
  return [
    h("div", { className: "choices" }, choice("all", "All"), ...worked.map((r) => choice(r.key, r.name))),
    h("div", { className: "legend q" }, ...bands.filter((b) => all[b.key] || weeks.some((w) => w.amounts[b.key])).map((b) => h("span", {}, swatch(b), b.name))),
    h("div", { className: `columns${priced ? " dollars" : ""}` }, ...Array.from({ length: Math.round(top / step) + 1 }, (_, i) => h("div", { className: "tick", style: `bottom:${i * step / top * 100}%` }, h("span", { className: "q", textContent: atTick(i * step) }))), ...weeks.map(column)),
    h("div", { className: "roles" }, h("h3", { textContent: "last 7 days, by who the agent was" }), ...worked.filter((r) => lately.activity?.[r.key]).flatMap(role)),
    h("p", { className: "q sum", textContent: priced ? dollarsSummed(found, activity, priced) : hoursSummed(found, activity) })
  ];
}
function partsIn(lately, { groups }, r, hidden) {
  const parts = lately.activity?.[r.key] ?? {}, whole = hoursOver(groups, parts);
  return h("div", { className: "parts", hidden }, ...groups.flatMap((g) => g.parts.filter((p) => (parts[p.key] ?? 0) / whole >= 0.005).flatMap((p) => [
    h("span", {}, swatch({ ink: inkOf(g) }), p.name),
    h("span", { className: "q", textContent: `${oneDecimal(parts[p.key])} h` }),
    h("span", { className: "q", textContent: `${Math.round(parts[p.key] / whole * 100)}%` })
  ])));
}
function jobsOf(cost, r, kinds, ui) {
  const all = ui.all.includes(r.key), jobs = cost.jobs.filter((j) => j.role === r.key), shown = all ? jobs : jobs.slice(0, JOBS_FIRST), rest = jobs.slice(JOBS_FIRST);
  const longest = Math.max(0, ...jobs.map((j) => j.hours)) || 1, dearest = Math.max(0, ...jobs.map((j) => j.dollars ?? 0)) || 1;
  const bar = (className, ...parts) => h("span", { className }, ...parts.map(([part, ink]) => h("i", { style: `width:${part * 100}%;background:${ink}` })));
  return h("div", { className: "jobs", hidden: !ui.open.includes(r.key) }, ...shown.map((j) => h("div", { className: "job" }, h("span", { textContent: j.name, title: j.name }), h("span", { className: "q", textContent: `${oneDecimal(j.hours)} h` }), bar("took", [j.hours / longest, "var(--rest)"]), bar("cost", ...kinds.filter((k) => (j.cost[k.key] ?? 0) / dearest >= 0.002).map((k) => [j.cost[k.key] / dearest, k.ink])), h("span", { className: "q", textContent: j.dollars === null ? "no price" : usd(j.dollars) }), ...j.dollars !== null && j.unpriced >= 0.05 ? [h("span", { className: "q lacks", textContent: `${oneDecimal(j.unpriced)} h of it with no price` })] : [])), ...rest.length ? [h("button", {
    className: "q link more",
    dataset: { more: r.key },
    do: { ui: { all: toggled2(ui.all, r.key) }, focus: `[data-more="${r.key}"]` },
    textContent: all ? `the ${JOBS_FIRST} dearest` : `${rest.length} more, ${rest.some((j) => j.dollars !== null) ? usd(rest.reduce((sum, j) => sum + (j.dollars ?? 0), 0)) : "no price"}`
  })] : []);
}
function hoursSummed(found, { groups, roles, sleep_known_since: known }) {
  const lately = found.last_7_days, all = partsOf(lately, roles), still = groups.filter((g) => !g.work);
  const stood = still.flatMap((g) => g.parts).filter((p) => all[p.key]).map((p) => `${oneDecimal(all[p.key])} ${p.name.charAt(0).toLowerCase()}${p.name.slice(1)}`);
  return `The last 7 days' ${oneDecimal(lately.agent_hours)} agent hours are ${oneDecimal(hoursOver(groups.filter((g) => g.work), all))} at work and ${oneDecimal(hoursOver(still, all))} standing still${stood.length ? ` (${stood.join(", ")})` : ""}.` + (known === null || known > found.weeks[0].from ? ` When ${found.host} slept is known ${known === null ? "for no week" : `from ${dayOf(known)} on`}; hours it slept through before count as the call that was open.` : "");
}
function dollarsSummed(found, activity, cost) {
  const { roles } = activity, lately = found.last_7_days;
  const lacks = lastThenWeeks(found, "the last 7 days", (day) => `the week from ${day}`).map(([when, w]) => [when, unpricedHours(activity, w, roles), w.agent_hours]).filter(([, hours, all]) => hours >= 0.05 && hours / all >= 0.01);
  return (lately.dollars === null ? "No price is known for the last 7 days' agents." : `The last 7 days' agents cost ${usd(overall(cost.kinds, partsOf(lately, roles, "cost")))}.`) + (lacks.length ? ` Hours with no price known, left out here: ${lacks.map(([when, hours]) => `${oneDecimal(hours)} in ${when}`).join(", ")}.` : "");
}
function wentTables(found) {
  const { activity, cost } = found;
  if (!activity)
    return [];
  const { groups, roles } = activity, parts = groups.flatMap((g) => g.parts), lately = found.last_7_days;
  const row = ([name, week]) => {
    const of = partsOf(week, roles);
    return [name, ...groups.map((g) => oneDecimal(inGroup(g, of))), oneDecimal(week.agent_hours)];
  };
  const of = (r) => lately.activity?.[r.key] ?? {};
  return [
    [["agent hours, week from", ...groups.map((g) => g.name), "all"], ...lastThenWeeks(found).map(row)],
    [
      ["agent hours, last 7 days", ...roles.map((r) => r.name)],
      ...parts.map((p) => [p.name, ...roles.map((r) => oneDecimal(of(r)[p.key] ?? 0))]),
      ["all", ...roles.map((r) => oneDecimal(hoursOver(groups, of(r))))]
    ],
    ...cost ? dollarTables(found, activity, cost) : [],
    ...purposesTable(found.purposes?.result, activity)
  ];
}
var JOBS_IN_TABLE = 20;
function dollarTables(found, activity, cost) {
  const { roles } = activity, { kinds, jobs } = cost, lately = found.last_7_days, cents = (n) => n?.toFixed(2) ?? "–";
  const row = ([name, week]) => {
    const of = partsOf(week, roles, "cost");
    return [name, ...kinds.map((k) => cents(of[k.key] ?? 0)), cents(week.dollars), oneDecimal(unpricedHours(activity, week, roles))];
  };
  const of = (r) => lately.cost?.[r.key] ?? {}, name = (key) => roles.find((r) => r.key === key)?.name ?? key;
  return [
    [["dollars, week from", ...kinds.map((k) => k.name), "all", "hours with no price"], ...lastThenWeeks(found).map(row)],
    [
      ["dollars, last 7 days", ...roles.map((r) => r.name)],
      ...kinds.map((k) => [k.name, ...roles.map((r) => cents(of(r)[k.key] ?? 0))]),
      ["all", ...roles.map((r) => cents(overall(kinds, of(r))))],
      ["an agent hour", ...roles.map((r) => cents(hourly(lately, activity, cost, r)))]
    ],
    [[`the ${JOBS_IN_TABLE} dearest jobs, last 7 days`, "role", "hours", "dollars", "hours with no price"], ...jobs.slice(0, JOBS_IN_TABLE).map((j) => [j.name, name(j.role), oneDecimal(j.hours), cents(j.dollars), oneDecimal(j.unpriced)])]
  ];
}
function dollarsExplained(cost) {
  const rows = cost.prices.map((p) => [p.model, ...[p.input, p.cache_read, p.write_5m, p.write_1h, p.output].map((n) => n ? `$${n.toFixed(n % 1 ? Math.max(2, String(n).split(".")[1].length) : 0)}` : "–")]);
  const sources = [...new Map(cost.prices.map((p) => [`${p.source} ${p.read_on}`, [p.source, p.read_on]])).values()];
  return h("details", { className: "dollars" }, h("summary", { textContent: "the dollars beside the agent hours" }), h("p", { textContent: cost.note }), h("table", {}, h("thead", {}, h("tr", {}, ...["per million tokens", "read first", "read again", "read first, kept 5 min", "read first, kept 1 h", "put out"].map((textContent) => h("th", { textContent })))), h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((textContent) => h("td", { textContent })))))), ...cost.prices.filter((p) => p.long_over).map((p) => h("p", { textContent: `${p.model} costs ${p.long_times} times as much for a prompt of over ${p.long_over.toLocaleString("en-US")} tokens.` })), ...cost.unknown.length ? [h("p", { textContent: `No price is known here for ${cost.unknown.join(", ")}.` })] : [], h("p", {}, "Read from ", ...sources.flatMap(([url, day], i) => [i ? " and " : "", h("a", { href: url, target: "_blank", rel: "noreferrer", textContent: new URL(url).host }), ` on ${dayOf(Date.parse(`${day}T00:00`) / 1000)}`]), "."));
}
function purposesTable(sorted, activity) {
  if (!sorted)
    return [];
  const roles = Object.keys(sorted.hours), name = (role) => activity.roles.find((r) => r.key === role)?.name ?? role;
  return [[[`hours of a sample, ${dayOf(sorted.at)}`, ...roles.map(name)], ...sorted.purposes.map((p) => [p.name, ...roles.map((r) => oneDecimal(sorted.hours[r][p.key] ?? 0))])]];
}
function mostWorked(found, address) {
  if (!found.tickets.length)
    return "";
  return h("div", { className: "scroll" }, h("h3", { textContent: "most worked on, last 7 days" }), h("table", { className: "worked" }, h("tbody", {}, ...found.tickets.map((t) => h("tr", {}, h("td", {}, t.path ? h("a", { href: address(t.path), target: "_blank", textContent: t.title, title: t.slug }) : t.title), h("td", { textContent: t.repo }), h("td", { textContent: `${oneDecimal(t.hours)} h` }), h("td", { textContent: t.became }))))));
}

// mx/hub/page/start.ts
var ROWS = ["harness", "profile", "host", "model", "effort", "mode"];
var empty = (home) => ({
  home,
  offers: new Map,
  silent: new Map,
  projects: [],
  line: "",
  shown: [],
  hl: 0,
  project: null,
  taken: false,
  dirs: new Map,
  touched: new Set,
  host: "",
  harness: "",
  profile: "",
  model: "",
  effort: "",
  mode: ""
});
var offerOf = (f, host = f.host) => f.offers.get(host);
var startsOn = (f) => offerOf(f, f.home)?.starts_on ?? f.home;
var standsIn = (f) => f.host !== startsOn(f) && !f.touched.has("host");
var dirKey = (host, path) => `${host} ${path}`;
var has = (f, path, host = f.host) => offerOf(f, host)?.projects.some((p) => p.path === path) || f.dirs.get(dirKey(host, path));
var profiles = (f, host = f.host) => offerOf(f, host)?.profiles ?? [];
var profileNamed = (f, name = f.profile, host = f.host) => profiles(f, host).find((p) => p.name === name);
var tilde = (path, home = "") => home && path.startsWith(`${home}/`) ? `~${path.slice(home.length)}` : path;
var untilde = (path, home = "") => path === "~" ? home : path.startsWith("~/") ? home + path.slice(1) : path;
function ownerOf(f, path, host = f.host) {
  const full = untilde(path, offerOf(f, host)?.home).replace(/(.)\/$/, "$1"), all = profiles(f, host);
  const owning = all.flatMap((profile) => profile.paths.map((prefix) => ({ profile, prefix }))).filter(({ prefix: x }) => full === x || full.startsWith(x === "/" ? x : `${x}/`)).sort((a, b) => b.prefix.length - a.prefix.length)[0];
  const profile = all.find((p) => p.default) ?? all[0];
  return owning ?? { ...profile && { profile }, prefix: "" };
}
var harnessOf = (f, host = f.host, id = f.harness) => {
  const all = offerOf(f, host)?.harnesses;
  return all?.find((x) => x.id === id) ?? all?.[0];
};
var takesProfile = (f, host = f.host, id = f.harness) => harnessOf(f, host, id)?.accounts !== false;
var offers = (on, model) => !!on?.models.some((m) => m.name === model);
var effortsOf = (on, model) => on.models.find((m) => m.name === model)?.efforts ?? on.efforts;
var usual = (f) => f.project ? ownerOf(f, f.project.path).profile?.name : undefined;
var overridden = (f) => !!f.project && !!f.profile && f.profile !== usual(f);
function why(f) {
  const { profile, prefix } = f.project ? ownerOf(f, f.project.path) : {};
  if (!profile)
    return "";
  const own = prefix ? `${tilde(prefix, offerOf(f)?.home)} is ${profile.name}'s` : `no profile owns this path; ${profile.name} is the default`;
  return overridden(f) ? `picked by you; usual here: ${profile.name} (${own})` : `usual here (${own})`;
}
function merged(all) {
  const byPath = new Map;
  for (const [host, o] of all)
    for (const p of o.projects) {
      const last = p.last && { ...p.last, host }, had = byPath.get(p.path);
      const latest = !had?.last || last && (last.at ?? 0) > (had.last.at ?? 0) ? last : had.last;
      byPath.set(p.path, {
        path: p.path,
        shown: had?.shown ?? tilde(p.path, o.home),
        agent: p.agent || !!had?.agent,
        at: Math.max(p.at, had?.at ?? 0),
        hosts: [...had?.hosts ?? [], host],
        ...latest && { last: latest }
      });
    }
  return [...byPath.values()].sort((a, b) => b.at - a.at);
}
function defaultsFor(f, p) {
  const hosts = p?.hosts ?? [...f.offers.keys()], first = startsOn(f), host = f.offers.has(first) ? first : hosts.includes(f.home) ? f.home : hosts[0] ?? "";
  const last = p?.last ?? offerOf(f, host)?.last ?? {};
  return {
    host,
    harness: harnessOf(f, host, last.harness ?? "")?.id ?? "",
    model: last.model ?? "",
    effort: last.effort ?? "",
    mode: last.mode ?? "",
    profile: ownerOf(f, p?.path ?? "", host).profile?.name ?? ""
  };
}
function held(f) {
  const on = harnessOf(f);
  if (!on)
    return f;
  const model = on.id === f.harness ? f.model : "";
  return { ...f, harness: on.id, model, effort: effortsOf(on, model).includes(f.effort) ? f.effort : "", mode: on.modes.includes(f.mode) ? f.mode : "" };
}
function withProject(f, project) {
  const d = defaultsFor(f, project), untouched = ["host", "harness", "model", "effort", "mode"].filter((k) => !f.touched.has(k));
  const brought = { ...f, project, ...Object.fromEntries(untouched.map((k) => [k, d[k]])) };
  const elsewhere = brought.harness !== d.harness && !f.touched.has("model");
  return held({ ...brought, ...elsewhere && { model: "" }, profile: ownerOf(brought, project?.path ?? "").profile?.name ?? "" });
}
function picked(f, k, value) {
  const loses = k === "harness" && value !== f.harness && !offers(harnessOf(f, f.host, value), f.model);
  const next = { ...f, ...loses && { model: "" }, [k]: value, touched: new Set([...f.touched, k, ...k === "model" ? ["harness"] : []]) };
  if (k !== "host")
    return held(next);
  const keeps = profileNamed(next) && f.touched.has("profile");
  return held(find({ ...next, ...!keeps && { profile: usual(next) ?? defaultsFor(next, null).profile } }));
}
function token(f, word) {
  const w = word.toLowerCase(), on = harnessOf(f);
  if (!on)
    return null;
  const all = [on, ...offerOf(f).harnesses], named = (sign) => w.startsWith(sign) && w.length > 1;
  if (named("@")) {
    const value = [...f.offers.keys()].find((x) => x.toLowerCase().startsWith(w.slice(1)));
    return value ? { k: "host", value } : null;
  }
  if (named("#")) {
    const p = profiles(f).find((x) => x.name.toLowerCase().startsWith(w.slice(1)));
    return p ? { k: "profile", value: p.name } : null;
  }
  if (/^m:./.test(word))
    return { k: "model", value: word.slice(2), harness: on.id };
  const offering = all.find((x) => offers(x, w));
  if (offering)
    return { k: "model", value: w, harness: offering.id };
  if (all.some((x) => x.efforts.includes(w)))
    return { k: "effort", value: w };
  const mode = all.flatMap((x) => x.modes).find((m) => [m, m.split(/-|(?=[A-Z])/)[0]].some((x) => x.toLowerCase() === w));
  return mode ? { k: "mode", value: mode } : null;
}
var words2 = (line) => line.split(/\s+/).filter(Boolean);
var tokens2 = (f) => words2(f.line).flatMap((w) => token(f, w) ?? []);
var query = (f) => words2(f.line).filter((w) => !token(f, w)).join(" ");
function completions(f) {
  const last = /\S*$/.exec(f.line)[0], starts = (name) => name.toLowerCase().startsWith(last.slice(1).toLowerCase());
  const all = last.startsWith("@") ? [...f.offers.keys()].filter(starts).map((x) => ({ word: `@${x}`, label: x, sub: x === f.home ? "host, this hub" : "host" })) : last.startsWith("#") ? profiles(f).filter((p) => starts(p.name)).map((p) => ({ word: `#${p.name}`, label: p.name, colour: p.colour, sub: "profile" })) : [];
  return all.length ? all : null;
}
function withTokens(f) {
  const model = tokens2(f).findLast((t) => t.k === "model"), stands = (t) => f.touched.has(t.k) && f[t.k] === t.value;
  if (model && !(stands(model) && f.harness === model.harness))
    f = picked(picked(f, "harness", model.harness), "model", model.value);
  for (const t of tokens2(f))
    if (t.k !== "model" && !stands(t))
      f = picked(f, t.k, t.value);
  return f;
}
function find(f, keep) {
  const typed = query(f), terms = words2(typed.toLowerCase()), typedIs = (p) => [p.path, p.shown].includes(typed);
  const ranked = terms.length ? fzfRank(f.projects, terms, (p) => p.shown, typedIs) : f.projects;
  const itself = { path: untilde(typed, offerOf(f)?.home), shown: typed, typed: true, hosts: [f.host] };
  const shown = !/^[/~]/.test(typed) || ranked.some(typedIs) ? ranked : has(f, itself.path) ? [itself, ...ranked] : [...ranked, itself];
  const kept = shown.findIndex((p) => p.path === keep), hl = kept >= 0 ? kept : Math.min(f.hl, Math.max(0, shown.length - 1)), at = shown[hl];
  const found = { ...f, shown, hl };
  return withTokens(!f.taken && at && f.project?.path !== at.path ? withProject(found, at) : found);
}
function dirAsked(f) {
  const unknown = [f.shown.find((p) => p.typed), f.project].find((p) => p && has(f, p.path) === undefined);
  return unknown && f.offers.has(f.host) ? { host: f.host, path: unknown.path } : null;
}
var undecided = (f) => !!f.project && f.offers.has(f.host) && has(f, f.project.path) === undefined;
var sameDir = (a, b) => a?.host === b?.host && a?.path === b?.path;
var dirAnswered = (f, asked, dir) => sameDir(dirAsked(f), asked) ? find({ ...f, dirs: new Map([...f.dirs, [dirKey(asked.host, asked.path), dir]]) }) : f;
function instead(f, not) {
  const others = [...f.offers.keys()].filter((x) => x !== not && !(f.project && has(f, f.project.path, x) === false)), other = others.find((x) => f.project?.hosts.includes(x)) ?? others[0];
  return other ? `; pick ${other} to start it there` : "";
}
function blocked(f) {
  const first = startsOn(f);
  if (standsIn(f))
    return f.silent.has(first) ? f.silent.get(first) + instead(f, first) : null;
  return f.project && has(f, f.project.path) === false ? `${f.host} has no ${f.project.shown}${instead(f, f.host)}` : null;
}
var typed = (f, line) => find({ ...f, line, taken: false, hl: 0 });
var completed = (f, word) => find({ ...f, line: f.line.replace(/\S*$/, `${word} `) });
function took(f, at = f.hl) {
  const p = f.shown[at];
  if (!p)
    return f;
  const on = withTokens(f.project?.path === p.path ? f : withProject(f, p));
  return { ...on, hl: at, taken: true, line: `${[p.shown, ...words2(f.line).filter((w) => token(on, w))].join(" ")} ` };
}
function rowFrom(f, k, step) {
  const rows = ROWS.filter((r) => r !== "profile" || takesProfile(f)), at = rows.indexOf(k) + step;
  return at < 0 ? "line" : rows[at] ?? "prompt";
}
function lineKey(f, key, ctrl = false, shift = false) {
  const step = key === "ArrowDown" || ctrl && (key === "j" || key === "n") ? 1 : key === "ArrowUp" || ctrl && (key === "k" || key === "p") ? -1 : 0;
  const offered = completions(f)?.[0];
  if (step && !f.taken && !offered) {
    const hl = Math.max(0, Math.min(f.shown.length - 1, f.hl + step)), at = f.shown[hl];
    return { form: at ? withProject({ ...f, hl }, at) : f };
  }
  if (step > 0 && f.taken)
    return { form: f, to: ROWS[0] };
  if (offered && (key === "Tab" && !shift || key === "Enter" && !ctrl))
    return { form: completed(f, offered.word) };
  if (key !== "Enter" || ctrl)
    return null;
  if (f.taken)
    return { form: f, to: "prompt" };
  const form = took(f);
  return { form, ...form.taken && { to: "prompt" } };
}
var OTHER = "\x00other";
function options(f, k) {
  const on = harnessOf(f), none = { value: "", label: "default", title: `${on?.name ?? "the base harness"}'s default` };
  const plain = (all = []) => all.map((value) => ({ value, label: value }));
  const all = {
    harness: () => (offerOf(f)?.harnesses ?? []).map((x) => ({ value: x.id, label: x.id, title: x.name })),
    profile: () => profiles(f).map((p) => ({ value: p.name, label: p.name, colour: p.colour, title: p.dir })),
    host: () => [...f.offers.keys()].map((x) => ({ value: x, label: x, title: x === f.home ? "this hub" : "" })),
    model: () => [none, ...plain(on?.models.map((m) => m.name)), { value: OTHER, label: "other", title: "another model, named" }],
    effort: () => [none, ...plain(on && effortsOf(on, f.model))],
    mode: () => plain(on?.modes)
  }[k]();
  const used = new Set, custom = !!f.model && !offers(on, f.model);
  return all.map((o) => {
    const letters = o.label.toLowerCase(), key = [...letters].findIndex((c) => /[a-z]/.test(c) && !used.has(c));
    if (key >= 0)
      used.add(letters[key]);
    return { ...o, key, on: o.value === OTHER ? custom : f[k] === o.value && !(k === "host" && standsIn(f)) };
  });
}
var optionAt = (row, key) => /^[1-9]$/.test(key) ? row[+key - 1] : row.find((o) => o.key >= 0 && o.label[o.key].toLowerCase() === key.toLowerCase());
var tooOld = (host, offer) => offer.harnesses ? null : `${host} runs an older hub: update it to start a session there`;
var setsAnew = (f, untouched) => untouched || !f.offers.size;
function joined(f, host, offer, hosts, untouched, repo = null) {
  const offers = new Map(hosts.flatMap((x) => {
    const o = x === host ? offer : f.offers.get(x);
    return o ? [[x, o]] : [];
  })), projects = merged(offers);
  if (offers.size > 1 && !untouched) {
    const g = { ...f, offers, projects }, project = projects.find((p) => p.path === f.project?.path) ?? f.project;
    const on = standsIn(g) && offers.has(startsOn(g)) ? withProject(g, project) : g;
    return find({ ...on, ...f.touched.has("profile") && profileNamed(on, f.profile) && { profile: f.profile } }, f.shown[f.hl]?.path);
  }
  const anew = find(withProject({ ...empty(f.home), silent: f.silent, offers, projects }, null));
  if (!repo)
    return anew;
  const checkout = projects.find((p) => p.agent && p.path.split("/").pop().replace(/^\./, "") === repo), at = find({ ...anew, line: checkout?.shown ?? repo });
  return checkout ? took(at, 0) : at;
}
var withSilent = (f, host, why) => ({ ...f, silent: new Map([...f.silent, [host, why]]) });
function submitted(f, prompt, ask, saved = new Map) {
  const profile = takesProfile(f) ? profileNamed(f) : null;
  if (!f.project)
    return { refused: "not started: no project picked" };
  const first = startsOn(f), why = blocked(f) ?? (standsIn(f) ? `${first} has not answered yet${instead(f, first)}` : null);
  if (why)
    return { refused: `not started: ${why}` };
  const astray = [...saved].find(([path, host]) => host !== f.host && prompt.includes(path));
  if (astray)
    return { refused: `not started: ${astray[0]} was saved on ${astray[1]}, where a session on ${f.host} cannot read it; put the file in again` };
  if (profile === undefined)
    return { refused: `not started: ${f.host} offers no profile to start under` };
  const { harness, model, effort, mode } = f, project = f.project.path;
  return {
    start: { ask, host: f.host, project, shown: f.project.shown, harness, profile: profile?.name ?? "", model, effort, mode, prompt, phase: null, unit: null, error: null },
    body: { project, harness, account: profile?.dir ?? "", model, effort, mode, prompt, ask }
  };
}
var answered2 = (s, answer) => ({
  ...s,
  unit: answer.unit ?? s.unit,
  ...answer.at != null && { at: answer.at },
  error: answer.ok ? null : answer.unit ? answer.error : answer.pane ? `started, unconfirmed: ${answer.error}` : `not started: ${answer.error}`
});
var shouldWait = (unitPresent, at, readAt) => !unitPresent || at != null && readAt !== null && readAt < at;
function landingStart(s, rawUnits, shownUnits, readAt, hidden, current) {
  if (s.error || !s.unit)
    return { land: false, gone: false, unhide: null, frame: false };
  const raw = rawUnits.find((u) => u.unit === s.unit);
  if (!raw)
    return { land: false, gone: s.at != null && typeof readAt === "number" && readAt >= s.at, unhide: null, frame: false };
  if (s.at != null && typeof readAt === "number" && readAt < s.at)
    return { land: false, gone: false, unhide: null, frame: false };
  const unhide = s.unhide && raw.account && hidden.has(raw.account) ? raw.account : null;
  if (!unhide && !shownUnits.some((u) => u.unit === s.unit))
    return { land: false, gone: false, unhide: null, frame: false };
  return { land: true, gone: false, unhide, frame: !!s.frame && current === s.from };
}
function again(f, s) {
  f = find({ ...f.offers.has(s.host) ? picked(f, "host", s.host) : f, line: s.shown });
  if (f.shown[0]?.path === s.project)
    f = took(f, 0);
  for (const k of ["harness", "profile", "model", "effort", "mode"])
    if (f[k] !== s[k] && (k !== "profile" || s.profile))
      f = picked(f, k, s[k]);
  return f;
}
var promptAgain = (typed, s) => ({ prompt: typed.trim() ? typed : s.prompt, stays: !!typed.trim() && typed.trim() !== s.prompt.trim() });
var belowTyped = (typed, prompt) => [typed.trimEnd(), prompt].filter(Boolean).join(`

`);

// mx/hub/page/startview.ts
var inked = (colour) => ({ style: `--ink:var(--profile-${colour})` });
var cell = (textContent, className = "c", title) => h("span", { className, textContent, ...title && { title } });
var word = (value) => value || "default";
var inkOf2 = (f) => takesProfile(f) ? `var(--profile-${profileNamed(f)?.colour ?? "blue"})` : "var(--edge)";
function pathOf({ path, shown }) {
  const cut = shown.lastIndexOf("/", shown.length - 2) + 1;
  return h("span", { className: "path", title: path }, cell(shown.slice(0, cut), "dir"), cell(shown.slice(cut), "name"));
}
var PROJECTS_SHOWN = 60;
function projectList(f, now) {
  const offered = completions(f);
  if (offered)
    return offered.map((c, i) => h("li", { className: `completion${i ? "" : " picked"}`, role: "option", do: { complete: c.word } }, cell(c.word, "word"), c.colour ? h("span", { className: "who", textContent: c.label, ...inked(c.colour) }) : h("span", { textContent: c.label }), cell(c.sub, "sub")));
  if (!f.shown.length)
    return [h("li", { className: "none", textContent: "no project matches; a path starting with ~/ or / is taken as typed" })];
  return f.shown.slice(0, PROJECTS_SHOWN).map((p, i) => {
    const d = defaultsFor(f, p), owner = takesProfile(f, d.host, d.harness) && ownerOf(f, p.path, d.host).profile;
    return h("li", {
      className: `${i === f.hl ? "picked" : ""}${p.last ? "" : " fresh"}`,
      role: "option",
      ariaSelected: String(i === f.hl),
      do: { take: i },
      title: p.last ? "" : p.typed ? "a directory, as typed: no start here yet" : "no start here through the hub yet: its host's last settings"
    }, pathOf(p), cell(word(d.model), "c", d.model), ...[word(d.effort), word(d.mode), d.host].map((v) => cell(v)), cell(p.last?.at ? ago(p.last.at, now).replace(" ago", "") : "", "c age"), owner ? h("span", { className: "who", textContent: owner.name, ...inked(owner.colour) }) : cell(d.harness, "who bare"));
  });
}
function pickRow(f, k, open2) {
  const cap = (textContent) => h("kbd", { className: "cap", textContent });
  const name = k !== "profile" ? h("span", { className: "k", textContent: k }) : h("button", {
    type: "button",
    tabIndex: -1,
    className: "k",
    ariaExpanded: String(open2),
    do: { profiles: true },
    title: `${open2 ? "fold away" : "the profiles"}: each one's directory, the paths it owns, hidden ones (ctrl+alt+m)`
  }, "profile", cap("ctrl+alt+m"));
  return [name, ...options(f, k).map((o, i) => {
    const own = k === "profile" && o.on, letter = o.label[o.key];
    return h("button", {
      type: "button",
      tabIndex: -1,
      className: `o${o.on ? " on" : ""}${own && overridden(f) ? " mine" : ""}`,
      ariaPressed: String(o.on),
      title: [own ? why(f) : "", o.title, `key ${letter ? `${letter.toLowerCase()} or ` : ""}${i + 1}`].filter(Boolean).join("; "),
      dataset: { value: o.value, ...o.colour && { ink: "" } },
      ...o.colour && inked(o.colour),
      do: { pick: k, value: o.value }
    }, ...letter ? [o.label.slice(0, o.key), h("u", { textContent: letter }), o.label.slice(o.key + 1)] : [o.label], ...o.value === OTHER && o.on ? [`: ${f.model}`] : [], cap(i + 1));
  })];
}
function profileList(f) {
  const o = offerOf(f), short = (path) => tilde(path, o?.home);
  const line = (p, hidden) => h("div", { className: `profile${hidden ? " gone" : ""}` }, h("span", { className: "who", textContent: p.name, ...inked(p.colour) }), cell(short(p.dir), "dir"), cell(p.paths.map(short).join(", ") || (p.default ? "every path no other profile owns" : "none"), "paths"), cell(hidden ? "hidden" : p.default ? "the default" : "shown", "state"));
  return [...(o?.profiles ?? []).map((p) => line(p, false)), ...(o?.hidden ?? []).map((p) => line(p, true))];
}

// mx/hub/page/box.ts
function boxState(u, enter = true, manyHosts = false) {
  const none = (say) => ({ state: "none", say });
  if (!u?.session)
    return none("");
  if (u.forked)
    return none(forkedWords(u.forked));
  if (u.released)
    return none(releasedWords(u.released));
  if (u.unreachable)
    return none(`${notAnswering(u.host, u.unreachable)}${u.copy ? `. ${copyWords(u.copy)}` : ", so nothing reaches the session until it does."}`);
  if (u.killed)
    return none(`the session ${killedWords(u, manyHosts)}.`);
  if (u.state === "ended")
    return none("the session has ended, so there is nothing to type into.");
  if (u.untyped)
    return none(`No input box: ${u.untyped}.`);
  if (!u.pane)
    return none("No input box. The session runs in no tmux pane, so the hub has nowhere to type; answer it in its terminal.");
  const where = u.pane.includes(":") ? `tmux session ${u.pane.split(":")[0]}` : `tmux pane ${u.pane}`, working = u.state === "busy";
  if (u.state === "waiting")
    return { state: "blocked", say: `blocked in its terminal (${u.waiting_for ?? "waiting"}). Answer it in ${where}; nothing is sent from here meanwhile.` };
  return { state: working ? "working" : "waiting", say: "", title: `${enter ? "enter" : "↑"} types into ${where}${working ? ", queued as typing there would be" : ""}` };
}
var button2 = (textContent, does, title, className = "resume-now") => h("button", { type: "button", className, textContent, do: does, ...title && { title } });
function instead2({ u, net, answering, units }) {
  if (!u?.session)
    return [];
  const known = (host, session) => {
    const at = keyIn(net, host, session);
    return units.some((x) => x.unit === at) ? at : null;
  };
  const there = u.forked ? known(u.forked.on, u.forked.session) : u.released ? known(u.released.to, u.session) : null, to = u.released?.to;
  if (u.forked)
    return there ? [button2("go to the fork", { go: there })] : [];
  if (to && there)
    return [button2(`go to it on ${to}`, { go: there })];
  if (to)
    return answering.includes(to) ? [button2(`resume on ${to}`, { resumeOn: to }, `${to} takes the session over from its copy, and resumes it under its own id`)] : [];
  if (u.unreachable)
    return u.copy ? [button2(`fork onto ${net.home}`, { fork: null }, forkTitle(u, net.home))] : [];
  return u.state === "ended" ? [button2("resume", { resume: true }, resumeTitle(u))] : [];
}
function under2(b, staged) {
  const { state, say } = boxState(b.u, b.enter, b.net.peers.length > 0), key = b.enter ? "enter" : "↑";
  return [...say ? [say] : [], ...staged && state !== "none" ? [
    h("span", { className: "staged", textContent: `${say ? " · " : ""}${staged} staged: ${key} shows them with your text, ${key} again sends both` }),
    button2("send the text alone", { alone: true }, "ctrl+enter; the answers stay staged", "alone")
  ] : [], ...instead2(b)];
}
var replyHead = ({ id, from, quote }) => [
  h("button", { type: "button", className: "quoted", title: "go to the question, in its turn", do: { goTo: id } }, h("span", { className: "from", textContent: from }), h("span", { className: "words", textContent: quote })),
  h("button", { type: "button", className: "out", title: "take the reply out; the question stays in the list of what you asked", ariaLabel: "take the reply out", do: { takeOut: id } }, icon(ACT_ICONS.close))
];
function panesOf(u) {
  const n = u?.state === "ended" ? 0 : u?.panes?.length ?? 0;
  return n ? { jump: n > 1 ? `jump · ${n} panes` : "jump", close: n > 1 ? String(n) : "", reached: !u.unreachable } : null;
}
var needsYou = (u, current) => !!u && !!needs(u, current);
var OFFERS = {
  "hand-off": { button: "hand off", title: "/clear in the session's pane, and a fresh context picks this handoff up" },
  update: { button: "update", title: "asks the session to bring its handoff up to date and commit it" },
  write: { button: "write handoff", title: "no handoff yet: asks the session to write its handoff and commit it" }
};
var offerOf2 = (u) => u?.unreachable ? null : u?.handoff ?? null;
var offerKey = (u) => JSON.stringify(offerOf2(u) && [offerOf2(u).offer, offerOf2(u).path, offerOf2(u).at, !!offerOf2(u).behind, !!offerOf2(u).unheard, offerOf2(u).jobs, offerOf2(u).kept]);
var working = (u) => u?.state !== "idle";
function waitsFor(u, o) {
  const until = [working(u) && "its turn has ended", (o.behind || o.offer !== "hand-off") && "its handoff is up to date", o.unheard && "what it left running has ended"].filter(Boolean);
  return until.length ? `hands off once ${until.join(" and ")}` : o.kept.held ? `not handed off yet: ${o.kept.held}` : "handing off";
}
var offerShows = (u, confirming) => `${offerKey(u)} ${working(u)} ${confirming}`;
function offerRow(u, confirming = false) {
  const o = offerOf2(u), jobs = o?.jobs ?? [];
  if (!o)
    return [];
  const go = (as, title = OFFERS[as].title) => h("button", { type: "button", textContent: OFFERS[as].button, title, do: { handOff: o, as } });
  const request = (as) => working(u) && o.kept?.asked ? h("span", { textContent: `asked to ${as} it, which waits its turn` }) : go(as);
  const back = (textContent, title) => h("button", { type: "button", className: "behind", textContent, title, do: { handOff: o, as: "take-back" } });
  const failed = o.kept?.failed ? [h("span", { className: "failed", textContent: `not handed off: ${o.kept.failed}` }), back("dismiss", "you have read it")] : [];
  const carried = jobs.length ? [h("span", {
    className: "carries",
    textContent: `carries ${jobs.length} job${jobs.length > 1 ? "s" : ""}`,
    title: `a hand-off carries these to the new context, which the pickup line names:
${jobs.map((j) => `${j.command} (${j.job})`).join(`
`)}`
  })] : [];
  const waits = o.kept?.waits ? [h("span", { textContent: waitsFor(u, o) }), back("take back", "the session is not handed off")] : null;
  if (!o.path)
    return [...failed, ...carried, ...waits ?? [], request("write")];
  const link = h("a", { href: o.url, textContent: "handoff", title: `${o.path}
${o.behind ? "written before your last message" : o.offer === "update" ? "edited since its commit" : "committed"}`, do: { read: o.url } });
  const update = o.behind || o.offer === "update" ? [request("update")] : [];
  if (waits)
    return [link, ...carried, ...waits, ...update];
  if (working(u) && o.offer === "hand-off")
    return [...failed, link, ...carried, go("hand-off", `once its turn has ended and its handoff is up to date: ${OFFERS["hand-off"].title}`), ...update];
  if (!o.behind && !o.unheard)
    return [...failed, link, ...carried, ...update.length ? update : [go(o.offer)]];
  const asks = h("button", {
    type: "button",
    className: "behind",
    textContent: confirming ? "hand off anyway? again to confirm" : OFFERS["hand-off"].button,
    title: `${o.unheard ? `a command it left running still runs, and the new context will not hear of its end
` : ""}${OFFERS["hand-off"].title}`,
    do: confirming ? { handOff: o, as: "hand-off" } : { confirm: true }
  });
  return [...failed, link, ...carried, asks, ...update];
}
function boxKey(e, enter, reviewing) {
  if (e.shiftKey || e.altKey || e.metaKey)
    return null;
  if (e.key === "Escape" && !e.ctrlKey && reviewing)
    return "leave review";
  if (e.key !== "Enter" || !(enter || e.ctrlKey))
    return null;
  return e.repeat ? "nothing" : e.ctrlKey ? "alone" : "send";
}
var COMMAND = /^\/[\w:-]+(\s|$)/;
function sends(text, { stuck = null, alone = false, reviewing = false, staged = 0, replies = 0 } = {}) {
  if (stuck !== null && text === stuck)
    return "enter";
  if (!alone && reviewing)
    return "batch";
  if (!alone && (staged || replies) && !COMMAND.test(text))
    return staged ? "review" : "batch";
  return text.trim() ? "words" : null;
}
var batchWith = (batch, typed) => [batch, typed.trim()].filter(Boolean).join(`

`);
function closePress(u, armed, clock) {
  const why = paneRefusal(u);
  return why ? { refused: `not closed: ${why}` } : armed && clock <= armed.until ? { close: true, force: armed.force } : { ask: u.runs ?? [] };
}
var closeAsks = (u, runs) => runs.length ? `not closed: ${stillRun(runs)}; again to close it anyway, all of it` : `close ${(u?.panes.length ?? 0) > 1 ? `all ${u.panes.length} panes` : "its pane"}, shell and all? again to confirm`;
var stays = (held, u, clock) => !!held && ("until" in held ? clock < held.until : held.offer === null || held.offer === offerKey(u));
var refused2 = (text, ms) => ({ text, refused: true, ...ms && { ms } });
var LONG = 8000;
var sentSaid = (a, staged = 0) => a.stuck ? refused2(`not sent: ${a.error} · Enter here presses Enter there`) : !a.ok ? refused2(`not sent: ${a.error}`) : { text: `sent to tmux pane ${a.pane}${staged ? ` · ${staged} staged, not sent` : ""}` };
var askingWords = (as, u) => as === "take-back" ? "taking the hand-off back" : as !== "hand-off" ? `asking the session to ${as} its handoff` : working(u) ? "keeping the hand-off for the end of its turn" : "handing off: /clear, then the new context picks up the handoff";
var handedSaid = (a, as) => a.ok ? !a.asked ? null : a.queued ? { text: `asked the session to ${a.asked} its handoff; it is at work, so the request waits its turn there`, ms: LONG } : { text: `asked the session to ${a.asked} its handoff; read it before you hand off` } : refused2(`${as === "take-back" ? "not taken back" : as === "hand-off" || a.unit ? "not handed off" : "not asked"}: ${a.error}`);
var handed = (a, as) => ({ to: a.unit ?? null, said: handedSaid(a, as), refused: !a.ok });
var jumpedSaid = (a) => a.ok ? { text: `tmux client ${a.client} is on pane ${a.pane}${(a.of ?? 1) > 1 ? ` (one of ${a.of})` : ""}; switch to the terminal` } : refused2(`not gone to: ${a.error}`);
var closedSaid = (a) => a.ok ? { text: `closed ${paneWords(a.closed ?? [])}${leftWords(a)}; resume the session from its row once it has ended` } : refused2(`not closed: ${a.error}${a.closed?.length ? `; closed ${a.closed.join(", ")} before it` : ""}`);
var closedDoes = (a) => a.runs?.length ? { ask: a.runs } : { said: closedSaid(a) };
var notStarted = (a, not, on = "") => refused2(a.pane ? `started${on}, unconfirmed: ${a.error}` : `${not}${on}: ${a.error}`);
var RAN_WITH = { model: "model", effort: "effort", mode: "permission mode" };
function resumedSaid(a) {
  if (!a.ok)
    return notStarted(a, "not resumed");
  const { model, effort, mode } = a.restored ?? {}, left = (a.defaulted ?? []).map((k) => RAN_WITH[k]);
  const on = [model && `on ${model}`, effort && `at ${effort} effort`, mode && `in ${mode} mode`].filter(Boolean).join(", ");
  return { text: `resumed in tmux pane ${a.pane}${on && ` ${on}`}${left.length ? `; its ${left.join(" and ")} recorded nowhere in its transcript, so the base harness's default` : ""}`, ms: LONG };
}
var resumedOnSaid = (a, to) => notStarted(a, "not resumed", ` on ${to}`);
var forkedSaid = (a) => notStarted(a, "not forked");
var forkAsks = (a) => ({ said: { text: `${a.error}: pulled at ${dayClock(a.confirm.at * 1000)}. Fork from it all the same?`, ms: 15000 }, go: button2("fork anyway", { fork: a.confirm.at }) });
var profileMovedSaid = (a, name) => !a.moved ? refused2(`not moved: ${a.error}`) : a.ok ? { text: `moved to profile ${name}, resumed in tmux pane ${a.pane}`, ms: LONG } : refused2(`moved to profile ${name}, but ${a.pane ? "started unconfirmed" : "not resumed"}: ${a.error}`, 1e4);
var movedSaid = (a, to) => !a.ok ? refused2(`not moved: ${a.error}`) : a.taken?.length ? null : refused2(`released to ${to}, which takes it over at its resume: ${a.pulled}`, 1e4);
function hostMovedSaid(a, from, to) {
  if (!a.ok)
    return `nothing moved from ${from} to ${to}: ${a.error}`;
  const taken = a.taken?.length ?? 0, more = (a.released?.length ?? 0) - taken;
  return `moved ${taken} of ${from}'s sessions to ${to}${more > 0 ? `; ${more} more released, taken over at their resume: ${a.pulled}` : ""}` + (a.refused?.length ? `; refused: ${a.refused.map((r) => `${r.title} (${r.error})`).join("; ")}` : "");
}
var LAUNCH_WORDS = {
  environment: "the new tmux window's shell is loading the project's environment; the session starts once it has",
  session: "started in a new tmux window, waiting for the session to register there"
};

// mx/hub/page/sent.ts
var bare = (text) => text.replace(/<\/?pasted_content\b[^>]*>/g, "").replace(/\[Image[^\]]*\]/g, "").replace(/\S*\/container-hub\/drops\/\S*/g, "").replace(/\s+/g, "");
var shownAs = (page, text) => page.yours.filter((m) => bare(m).startsWith(bare(text))).length;
var stillUnder = (list, page) => list.filter((m) => shownAs(page, m.text) <= m.seen && !page.ended.some((at) => Date.parse(at) > m.at));
var command = (text) => /^\/\S+/.exec(text.trim())?.[0] ?? "";
var refusalOf = (u, m) => u.refused?.find((r) => r.command === command(m.text) && r.at * 1000 >= m.at - 1000)?.says ?? null;
function sentTurn(list, u, whole = false) {
  const says = list.map((m) => refusalOf(u, m)), n = list.reduce((sum, m) => sum + m.text.split(/\s+/).filter(Boolean).length, 0);
  const [state, doing] = u.state === "waiting" ? ["blocked", `blocked in its terminal (${u.waiting_for ?? "waiting"})`] : u.state === "busy" ? ["working", "working on it"] : says.every(Boolean) ? ["refused", "refused by its base harness"] : ["idle", "not taken up yet"];
  const lines = (p) => p.trim().split(`
`).flatMap((line, i) => i ? [h("br"), line] : [line]);
  const message = (m, i) => h("div", { className: "msg" }, ...m.text.split(/\n[ \t]*\n+/).filter((p) => p.trim()).map((p) => h("p", {}, ...lines(p))), ...says[i] ? [h("p", { className: "refused v-meta", textContent: `not run: ${says[i]}` })] : []);
  return h("section", { id: "hub-sent", ariaLabel: "sent from the hub, no turn has answered it yet", dataset: { state } }, h("span", { className: "mark" }), h("div", {}, h("p", { className: "v-meta head" }, h("span", { className: "who", textContent: "you" }), ` · ${clock(list[0].at)}${list.length > 1 ? ` · ${list.length} messages` : ""} · `, h("span", { className: "state", textContent: doing })), h("div", { className: `said-text${whole ? "" : " clamped"}` }, ...list.map(message)), h("button", { className: "more v-meta", textContent: whole ? "show less" : `show all · ${n.toLocaleString()} words`, do: { unfold: true } })));
}

// mx/hub/page/runs.ts
function since(at, now) {
  const started = new Date(at * 1000), today = started.toDateString() === new Date(now * 1000).toDateString();
  return `since ${today ? "" : `${started.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} `}${clock(at * 1000)} · ${age(at, now)}`;
}
var age = (at, now) => shortTime(Math.max(0, now - at));
function runsBlock(u, now) {
  const waits = runs(u), quiet = watchers(u), unread = unreadJobs(u), n = waits.length;
  if (!u || !["idle", "busy"].includes(u.state) || !(n || unread))
    return null;
  const known = waits.map((r) => r.at).filter(Boolean), span = (textContent, className = "") => h("span", { className, textContent });
  return h("details", { id: "hub-runs", ariaLabel: "the session's jobs that still run" }, h("summary", { title: waits.map((r) => r.what).join(`
`) }, span("", "mark"), h("span", { className: "v-meta head" }, span(u.state === "idle" ? "idle" : "working", "who"), span(!n ? "" : u.state === "idle" ? " · waiting on " : " · also running "), span(n === 1 ? waits[0].what : n ? `${n} jobs` : "", "what"), span(known.length ? ` · ${age(Math.min(...known), now)}` : ""), ...unread ? [span(" · its jobs could not be read", "unread")] : [])), h("div", { className: "body" }, ...unread ? [h("p", { className: "v-meta unread", textContent: `it may wait on one that does not show: ${u.jobs_unread}` })] : [], ...n ? [h("ul", {}, ...waits.map((r) => h("li", {}, r.what, span(r.at ? since(r.at, now) : "", "v-meta age"), h("code", { textContent: r.command }))))] : [], ...quiet.length ? [h("p", {
    className: "v-meta watching",
    title: quiet.map((r) => r.command).join(`
`),
    textContent: `also running until stopped: ${quiet.map((r) => r.at ? `${r.what} · ${age(r.at, now)}` : r.what).join("; ")}`
  })] : []));
}

// mx/hub/page/insert.ts
function edited({ from, to, was }, now, cursor, ours = false) {
  if (now === was)
    return { from, to, was };
  let tail = Math.min(was.length, now.length - cursor), head = 0;
  while (was.slice(was.length - tail) !== now.slice(now.length - tail))
    tail--;
  while (head < Math.min(was.length, now.length) - tail && was[head] === now[head])
    head++;
  const end = was.length - tail, by = now.length - was.length;
  if (head < to && end > from) {
    const at = Math.min(head, from);
    return { from: at, to: at, was: now };
  }
  return (from < to ? end <= from : head < from || head === from && ours) ? { from: from + by, to: to + by, was: now } : { from, to, was: now };
}
function putIn({ from, to, was }, paths, selection) {
  const put = `${from > 0 && !/\s/.test(was[from - 1]) ? " " : ""}${paths.join(" ")}${to < was.length && !/\s/.test(was[to]) ? " " : ""}`;
  const after = (at) => at < from ? at : Math.max(at, to) + put.length - (to - from);
  return { put, selection: [after(selection[0]), after(selection[1])] };
}

// mx/hub/page/place.ts
var movable = (u) => !!u?.session && !u.unreachable && !u.forked && !u.released && u.moves !== false && ["idle", "ended"].includes(u.state);
var moveTargets = (u, home, answering) => !movable(u) ? [] : u.host === home ? answering.filter((x) => x !== home) : answering.includes(home) ? [home] : [];
var profileOf = ({ targets, names }, host, account) => targets.get(host)?.profiles?.find((x) => x.dir === account) ?? { name: label(names, account ?? ""), dir: account ?? "", paths: [], colour: "" };
var dot = (colour) => h("span", { className: "hub-dot", ...colour && { style: `--ink:var(--profile-${colour})` } });
function chip(p, open2) {
  const { name, colour } = profileOf(p, p.u.host, p.u.account);
  return h("button", {
    type: "button",
    className: "hub-chip",
    ariaHasPopup: "menu",
    ariaExpanded: String(open2),
    do: { menu: true },
    title: `${p.u.account} on ${p.u.host}: move the session to another profile or host`
  }, h("span", {}, dot(colour), name), h("span", {}, placeIcon("server", 12), p.u.host), placeIcon("chevron", 12));
}
function menu(p) {
  const row = (does, lead, name, here, right) => {
    const armed = p.armed === does.to;
    return h("button", { type: "button", className: `row${armed ? " armed" : ""}`, role: "menuitem", dataset: { what: does.to }, ...here ? { ariaCurrent: "true" } : { do: does } }, lead, h("span", { textContent: name }), h("span", { className: "right" }, ...armed ? ["click again to move"] : [...here ? [placeIcon("check", 13)] : [], ...right]));
  };
  const load = (host) => {
    const s = p.targets.get(host)?.slots, busy = p.units.filter((x) => x.host === host && x.state === "busy").length;
    return [s && `${Math.max(0, s.slots - s.held)} of ${s.slots} slots free`, busy && `${busy} at work`].filter(Boolean).join(" · ");
  };
  const profiles = p.targets.get(p.u.host)?.profiles ?? [profileOf(p, p.u.host, p.u.account)], hosts = [...new Set([p.u.host, ...moveTargets(p.u, p.home, p.answering)])];
  return [
    h("div", { className: "head", textContent: "profile" }),
    ...profiles.map((x) => {
      const week = weekUse(p.usage.find((a) => a.account === x.dir), p.now);
      return row({ to: `profile:${x.dir}`, profile: x }, dot(x.colour), x.name, x.dir === p.u.account, week ? [week] : []);
    }),
    h("div", { className: "hr" }),
    h("div", { className: "head", textContent: "host" }),
    ...hosts.map((x) => row({ to: `host:${x}`, host: x }, placeIcon("server", 13), x, x === p.u.host, [load(x)]))
  ];
}

// mx/hub/page/reports.ts
var changedSince = ({ reports }) => reports.filter((r) => r.fresh).length;
var freshReports = (all) => ({ count: changedSince(all), title: `${changedSince(all)} changed since you looked` });
function reportsPane(all, now) {
  const { reports, days } = all;
  return h("section", { className: "pane reports" }, h("div", { className: "top" }, h("div", {}, h("h2", { textContent: "reports" }), h("div", { className: "q", textContent: `${changedSince(all)} changed since you looked · ${reports.length} reports` }))), ...[...Map.groupBy(reports, (r) => r.group)].flatMap(([group, rs]) => [h("h3", { textContent: group }), ...rs.map((r) => row(r, days, now))]), h("div", { className: "q legend" }, `the last ${days} days: a tick per change, `, h("i", { className: "tick" }), "one you have not looked at since, a dot per look"));
}
function says(r) {
  if (r.last_run.outcome === "fail")
    return h("span", { className: "q what failed", textContent: `last run failed: ${r.last_run.reason ?? ""}` });
  const was = new Map(r.was ?? []);
  return h("span", { className: "q what" }, ...(r.headline ?? []).flatMap(([label, value], i) => [
    ...i ? [" · "] : [],
    was.has(label) && was.get(label) !== value ? h("b", { textContent: `${was.get(label)} → ${value}` }) : `${value}`,
    ` ${label}`
  ]));
}
function strip(r, days, now) {
  const W = 200, from = now - days * 86400, x = (t) => (2 + (t - from) / (now - from) * (W - 4)).toFixed(1);
  return h("div", { className: "days", title: `the last ${days} days: ${r.changes.length} changes, ${r.looks.length} looks` }, h("svg", { viewBox: `0 0 ${W} 22`, preserveAspectRatio: "none", "aria-hidden": "true" }, h("line", { className: "base", x1: 0, x2: W, y1: 13.5, y2: 13.5 }), ...r.changes.map((t) => h("line", { className: `chg${r.looked == null || t > r.looked ? " unseen" : ""}`, x1: x(t), x2: x(t), y1: 2, y2: 13 })), ...r.looks.map((t) => h("circle", { className: "look", cx: x(t), cy: 18, r: 2.6 }))));
}
var when = (label, at, now) => [label, h("span", { className: "ago", textContent: at ? ago(at, now) : "never", ...at && { dataset: { at } } })];
function row(r, days, now) {
  const justNow = r.looked != null && now - r.looked < 120;
  return h("div", { className: `rrow${r.fresh ? "" : " quiet"}` }, h("span", { className: "rmark", dataset: { fresh: r.fresh }, title: r.fresh ? "changed since you last looked" : "nothing new since you looked" }), h("div", { className: "name" }, h("a", { className: "t", href: "/f" + r.page.split("/").map(encodeURIComponent).join("/"), target: "_blank", textContent: r.title, title: r.page }), says(r)), strip(r, days, now), h("span", { className: "q when" }, ...when("changed ", r.changed, now), " · ", ...when("looked ", r.looked, now)), h("button", { className: "seen", dataset: { job: r.job }, title: "you looked at it now: the next change marks it again", do: { look: r.job } }, placeIcon(justNow ? "check" : "eye", "1.1em"), "seen"));
}

// mx/hub/page/home.ts
var REPORTS = "\x00reports";
var DAYS = 14;
var REST = 6;
var SHOWN = 6;
var WHOLE = 30;
var live = (u) => !!u.session && u.state !== "ended" && !u.dismissed;
var counted = (units) => units.filter((u) => u.session && !u.found);
function midnights(now) {
  const d = new Date(now * 1000);
  return [...Array(DAYS + 1)].map((_, i) => +new Date(d.getFullYear(), d.getMonth(), d.getDate() - DAYS + 1 + i) / 1000);
}
var startedPerDay = (units, at) => at.slice(0, -1).map((day, i) => units.filter((u) => u.first >= day && u.first < at[i + 1]).length);
var tally = (xs) => [...Map.groupBy(xs.filter((x) => !!x), (x) => x)].map(([k, v]) => [k, v.length]).sort((a, b) => b[1] - a[1]);
function projectsOf(units, now) {
  const days = midnights(now);
  return [...Map.groupBy(counted(units), (u) => u.repo || "")].map(([repo, us]) => {
    const byLast = us.toSorted((a, b) => (b.last ?? 0) - (a.last ?? 0)), week = us.filter((u) => u.last > now - WEEK), boarded = byLast.find((u) => u.board);
    return {
      repo,
      name: repo || "no repo",
      live: byLast.filter(live),
      rest: byLast.filter((u) => !live(u)).slice(0, REST),
      latest: byLast[0].last ?? 0,
      week: week.length,
      board: boarded ? { url: boarded.board, of: boarded.unit } : null,
      perDay: startedPerDay(us, days),
      trees: tally(week.map((u) => u.tree)).slice(0, 6),
      tickets: tally(week.flatMap((u) => u.worked_on ?? [])).slice(0, 8)
    };
  }).sort((a, b) => b.live.length - a.live.length || b.latest - a.latest);
}
function shown(s, projects) {
  if (s.picked === QUEUE && queueWaits(s))
    return { queue: true };
  const reports = s.reports?.reports.length ? { reports: s.reports } : null;
  if (s.picked === REPORTS && reports)
    return reports;
  const project = projects.find((p) => p.repo === s.picked) ?? projects.toSorted((a, b) => b.latest - a.latest)[0];
  return project ? { project } : reports;
}
var queueWaits = (s) => holds({ ...s.queue, now: s.now });
function homeView(s) {
  const projects = projectsOf(s.units, s.now), on = shown(s, projects);
  if (!on)
    return h("div", { className: "home" }, h("p", { className: "none" }, "No session to show yet. ", h("button", { className: "start", textContent: "start a session", do: { start: null } })));
  const list = h("nav", { className: "plist", ariaLabel: "projects" }, ...queueEntry({ ...s.queue, now: s.now }, "queue" in on), ...projects.map((p) => entry(p.name, p.repo, "project" in on && on.project === p, h("span", { className: "q", textContent: p.live.length || "" }))), ...reportsEntry(s, projects.length > 0, "reports" in on));
  if ("queue" in on)
    return h("div", { className: "home" }, list, h("section", { className: "pane queue-slot" }));
  return h("div", { className: "home" }, list, "reports" in on ? reportsPane(on.reports, s.now) : projectPane(s, on.project), ...s.hours ? [agentHours(s.hours.found, s.hours.ui, s.hours.address)] : [], numbers(s));
}
var entry = (name, pick, on, count) => h("button", { className: on ? "current" : "", do: { pick } }, h("span", { textContent: name }), count);
function reportsEntry(s, below, on) {
  if (!s.reports?.reports.length)
    return [];
  const { count, title } = freshReports(s.reports);
  return [...below ? [h("div", { className: "sep" })] : [], entry("reports", REPORTS, on, h("span", { className: count ? "q new" : "q", textContent: count || "", title }))];
}
function projectPane(s, p) {
  const more = p.live.length - SHOWN;
  const behind = [more > 0 && `${more} more live`, p.rest.length && "ended", p.trees.length + p.tickets.length > 0 && "tickets"].filter(Boolean).join(", ");
  return h("section", { className: "pane" }, h("div", { className: "top" }, h("div", {}, h("h2", { textContent: p.name }), h("div", { className: "q", textContent: `${p.live.length} live · ${p.week} active in 7 days` })), sparkline(p, s.now)), h("div", { className: "foot" }, ...p.repo ? [h("button", { className: "start", textContent: "start a session here", do: { start: p.repo } })] : [], ...p.board ? [h("button", { className: "q link", textContent: "board", do: { board: p.board.url, of: p.board.of } })] : []), s.whole ? wholeOf(p, s.now) : h("div", { className: "rows" }, ...p.live.slice(0, SHOWN).map((u) => sessionRow(u, s.now)), ...p.live.length ? [] : [quiet("no live session")]), ...s.whole || behind ? [h("div", { className: "foot" }, h("button", { className: "q link more", textContent: s.whole ? "fold" : behind, do: { whole: !s.whole } }))] : []);
}
var quiet = (textContent) => h("div", { className: "q", textContent });
var agoOf = (u, now) => h("span", { className: "q ago", textContent: u.last ? ago(u.last, now) : "", ...u.last && { dataset: { at: u.last } } });
var sessionRow = (u, now) => h("button", { className: `srow${live(u) ? "" : " quiet"}`, title: `session ${u.session}`, do: { go: u.unit } }, mark(u, null), h("span", { className: "t", textContent: u.title }), agoOf(u, now));
function wholeOf(p, now) {
  const head = (textContent) => h("h3", { textContent });
  const chips = (xs) => h("div", { className: "chips" }, ...xs.map(([t, n]) => h("span", { textContent: t, title: `${n} session${n === 1 ? "" : "s"} this week` })));
  return h("div", { className: "detail" }, h("div", {}, head("live sessions"), ...p.live.length ? p.live.slice(0, WHOLE).map((u) => sessionRow(u, now)) : [quiet("none")], ...p.live.length > WHOLE ? [quiet(`${p.live.length - WHOLE} more on the rail`)] : []), ...p.rest.length ? [h("div", {}, head("set aside or ended, latest"), ...p.rest.map((u) => sessionRow(u, now)))] : [], ...p.trees.length + p.tickets.length ? [h("div", {}, ...p.trees.length ? [head("ticket trees this week"), chips(p.trees)] : [], ...p.tickets.length ? [head("tickets worked on this week"), chips(p.tickets)] : [])] : []);
}
function numbers(s) {
  const units = counted(s.units), on = units.filter(live);
  const figure = (title, ...drawn) => h("figure", {}, h("h3", { textContent: title }), ...drawn);
  const name = (u) => h("button", { className: "one", textContent: u.title, title: `session ${u.session}`, do: { go: u.unit } });
  const word = (what) => h("span", { className: "q one", textContent: what, title: what });
  const bars = (rows, none, bar, className = "bars") => rows.length ? h("div", { className }, ...rows.map(bar).flatMap(({ of, share, says, tone }) => [
    of,
    h("div", { className: "bar", ...tone && { dataset: { tone } } }, h("i", { style: `width:${share}%` })),
    h("span", { className: "q", textContent: says })
  ])) : quiet(none);
  const tallied = (rows, none) => bars(rows, none, ([what, n]) => ({ of: word(what), share: 100 * n / rows[0][1], says: n }));
  const used = (u) => u.context.used_percentage ?? 0;
  const tone = (pct) => pct < 50 ? null : pct < 75 ? "ahead" : "over";
  const idle = on.filter((u) => u.state === "idle" && u.last).sort((a, b) => a.last - b.last).slice(0, 5);
  return h("details", { className: "numbers", open: s.numbers }, h("summary", { className: "q", textContent: "numbers" }), h("div", { className: "band" }, startsByAccount(s, units), figure("live sessions per model", tallied(tally(on.map((u) => u.context?.model)), "none reports its model"))), h("div", { className: "grid" }, figure("context in use, per live session", bars(on.filter((u) => u.context).sort((a, b) => used(b) - used(a)), "no live session reports its context", (u) => ({ of: name(u), share: used(u), says: `${Math.floor(used(u))}%`, tone: tone(used(u)) }), "bars ctx")), figure("idle the longest", idle.length ? h("div", { className: "idle" }, ...idle.flatMap((u) => [agoOf(u, s.now), name(u)])) : quiet("no live session is idle")), figure("live sessions per host", tallied(tally(on.map((u) => u.host)), "none"), ...s.silent.length ? [quiet(`${s.silent.join(", ")} did not answer`)] : [])));
}
function startsByAccount(s, units) {
  const W = 480, H = 96, wide = W / DAYS, at = midnights(s.now), accounts = [...new Set(units.map((u) => u.account))].sort();
  const per = accounts.map((a) => startedPerDay(units.filter((u) => u.account === a), at));
  const sums = at.slice(0, -1).map((_, i) => per.reduce((n, days) => n + days[i], 0)), top = Math.max(1, ...sums);
  const colours = accounts.map((a) => profileOf({ targets: s.targets, names: {} }, units.find((u) => u.account === a).host, a).colour);
  const fill = (k) => colours[k] ? `var(--profile-${colours[k]})` : "var(--muted)", named = (k) => label(s.names, accounts[k] ?? "");
  const day = (sum, i) => {
    let y = H;
    const stack = per.flatMap((days, k) => {
      const n = days[i], tall = n / top * (H - 20);
      y -= tall;
      return n ? [h("rect", { x: i * wide + 4, y, width: wide - 8, height: Math.max(0, tall - 1), rx: 2, fill: fill(k) }, h("title", { textContent: `${named(k)}: ${n}` }))] : [];
    });
    const middle = { x: i * wide + wide / 2, "text-anchor": "middle" };
    return [...stack, ...sum ? [h("text", { ...middle, y: y - 6, textContent: sum })] : [], h("text", { ...middle, y: H + 15, textContent: new Date(at[i] * 1000).getDate() })];
  };
  return h("figure", {}, h("h3", { textContent: `sessions started per day, last ${DAYS} days, every project` }), h("div", {}, h("svg", { viewBox: `0 0 ${W} ${H + 24}`, role: "img", "aria-label": "sessions started per day, by account" }, h("line", { x1: 0, x2: W, y1: H, y2: H, stroke: "var(--edge)" }), ...sums.flatMap(day))), h("div", { className: "legend q" }, ...accounts.map((_, k) => h("span", {}, h("i", { style: `background:${fill(k)}` }), named(k)))));
}
function sparkline(p, now) {
  const top = Math.max(1, ...p.perDay), days = midnights(now), about = `sessions started per day in ${p.name}`;
  return h("figure", { className: "started", title: `${about}: ${p.perDay.join(" ")}` }, quiet(`started, last ${DAYS} days`), h("div", {}, h("svg", { viewBox: "0 0 168 40", preserveAspectRatio: "none", role: "img", "aria-label": about }, ...p.perDay.map((n, i) => {
    const tall = Math.max(1, n / top * 39);
    return h("rect", { x: i * 12 + 1, y: 40 - tall, width: 10, height: tall, rx: 1.5, fill: n ? "var(--muted)" : "var(--edge)" });
  }))), h("div", { className: "q range" }, h("span", { textContent: dayOf(days[0]) }), h("span", { textContent: dayOf(days[DAYS - 1]) })));
}
var homeShown = (el) => JSON.stringify(el, (key, value) => key === "props" && value.dataset?.at ? { ...value, textContent: "" } : value);

// mx/hub/page/pages.ts
var shown2 = (m) => !m.closed;
var own = (net, url) => toHost(net, hostIn(net, url), url);
var diffLabel = (net, m) => own(net, m.url).startsWith("/diff?") ? "diff" : "review";
var pageTitle = (net, units, m) => m.kind === "session" ? `session · ${units.find((u) => u.unit === m.group)?.title ?? m.group}` : m.kind === "diff" ? `${diffLabel(net, m)} · ${m.ticket ?? m.title}` : m.title;
function minimizedLast(members, U, tabbed) {
  const when = (m) => m.tab ? m.at : m.closed_at ?? 0;
  return members.filter((m) => m.group === U && m.kind !== "session" && (m.tab ? !(tabbed(m.url) > m.at) : !shown2(m))).sort((a, b) => when(b) - when(a))[0] ?? null;
}
var bareSays = (awaited, u) => awaited ? `${awaited} has not answered yet; its session opens here once it does` : `nothing of ${u?.title} is open beside its session page. Its lines there open a page, ctrl+alt+shift+w the one minimized last.`;
var boardSays = (board, marking) => !board ? "none here, in no tracker" : marking?.worked_on.length ? `ctrl+alt+b · marks ${marking.title}'s tickets` : "ctrl+alt+b";
var LANDSCAPE = "/landscape";
var boardId = (url) => `board~${url}`;
var floats = (over, board) => over === "landscape" ? { id: LANDSCAPE, url: LANDSCAPE } : over === "board" && board ? { id: boardId(board), url: board } : null;
var floatKey = (kind) => kind === "board" ? "b" : kind === "landscape" ? "⇧l" : null;
var GLYPH = { open: "●", minimized: "–", tab: "↗", "": "○" };
var HOW = { open: "open", minimized: "minimized", tab: "refuses to be framed, so its line opens it as a browser tab", "": "not opened yet" };
function marksOf(u, members) {
  return new Map((u.pages ?? []).map((p) => {
    const m = members.find((x) => x.group === u.unit && x.mid === p.id);
    return [p.artefact, p.tab ? "tab" : !m ? "" : shown2(m) ? "open" : "minimized"];
  }));
}
var CHEVRON = () => h("svg", {
  className: "ico chev",
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  "stroke-width": "1.7",
  "stroke-linecap": "round",
  "stroke-linejoin": "round",
  "aria-hidden": "true",
  innerHTML: '<path d="m9 18 6-6-6-6"/>'
});
function unlinked(net, pages) {
  const rest = pages.filter((p) => !p.linked);
  return rest.length ? h("details", { className: "more-links", id: "hub-unlinked", dataset: { listed: JSON.stringify(rest.map((p) => [p.url, p.title])) } }, h("summary", { className: "fold-head", dataset: { tip: `Pages this session opened on the hub
No turn told you of them.` } }, CHEVRON(), h("span", { className: "count", textContent: `${rest.length} other page${rest.length > 1 ? "s" : ""} it opened` })), h("ul", {}, ...rest.map((p) => h("li", {}, h("span", { className: "name" }, h("a", {
    className: "artefact",
    href: new URL(p.url, net.origin).href,
    textContent: pageTitle(net, [], p),
    dataset: { artefact: p.artefact ?? "" },
    title: own(net, p.url).startsWith("/f/") ? decodeURIComponent(own(net, p.url).slice(2)) : p.url
  })))))) : null;
}

// mx/hub/page/layout.ts
var PANES = ["left", "right"];
var PANE_WEIGHT = { left: 1, right: 1.4 };
var paneOf = (m) => m.lane === "code" ? "right" : "left";
var laidOut = (units, current) => units.filter((u) => u.number || u.unit === current).sort((a, b) => a.first - b.first || (a.unit < b.unit ? -1 : a.unit > b.unit ? 1 : 0));
var leaves = (n) => n.kind === "panel" ? n.views : n.children.flatMap(leaves);
var panelsIn = (n) => n.kind === "panel" ? [n] : n.children.flatMap(panelsIn);
var find2 = (n, id) => !n ? null : n.id === id ? n : n.kind === "split" ? n.children.map((c) => find2(c, id)).find(Boolean) ?? null : null;
function groupOf(doc, n) {
  const score = new Map;
  for (const v of leaves(n)) {
    const g = doc.views[v]?.params.group;
    const name = v.slice(0, v.lastIndexOf("~"));
    if (g)
      score.set(g, (score.get(g) ?? (n.id === `g:${name}` || n.id.startsWith(`p:${name}:`) ? 0.5 : 0)) + 1);
  }
  return [...score].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;
}
var nodeOf = (doc, U) => (doc.root?.kind === "split" && doc.root.id === "root" ? doc.root.children : [doc.root]).find((n) => n && groupOf(doc, n) === U) ?? null;
var panelsOf = (doc, U) => {
  const n = nodeOf(doc, U);
  return n ? panelsIn(n) : [];
};
function unitAt2(doc, id) {
  if (!id || id === "root")
    return null;
  const n = find2(doc.root, id.startsWith("range:") ? JSON.parse(id.slice(6))[0] : id);
  return n && groupOf(doc, n);
}
function tabBeside(doc, panel, step) {
  const p = panel ? find2(doc.root, panel) ?? doc.floating.map((f) => f.panel).find((x) => x.id === panel) : null;
  return p?.kind === "panel" && p.views.length > 1 ? p.views[(p.views.indexOf(p.selected) + step + p.views.length) % p.views.length] : null;
}
function arrangementIn(doc, U) {
  const n = nodeOf(doc, U), own = n ? leaves(n).filter((v) => doc.views[v]?.params.group === U) : [];
  const tree = n && prune(n, (v) => own.includes(v));
  return tree && { tree, panes: Object.fromEntries(own.map((v) => [v, doc.views[v].params.pane])) };
}
function prune(n, stays) {
  if (n.kind === "panel") {
    const views = n.views.filter((v) => stays(v, n));
    return views.length ? { ...n, views, selected: views.includes(n.selected) ? n.selected : views[0] } : null;
  }
  const kids = n.children.map((c) => prune(c, stays)), children = kids.filter((k) => k !== null);
  return children.length > 1 ? { ...n, children, weights: n.weights.filter((_, i) => kids[i]) } : children[0] ?? null;
}
var rankOf = (n, paneAt) => {
  const own = n.kind === "panel" ? PANES.findIndex((p) => n.id.endsWith(`:${p}`)) : -1;
  return own >= 0 ? own : Math.min(...leaves(n).map((v) => PANES.indexOf(paneAt(v))));
};
var sum = (xs) => xs.reduce((a, b) => a + b, 0);
function placed(tree, name, m, paneAt) {
  const pane = paneOf(m), id = `p:${name}:${pane}`, weight = (n) => PANE_WEIGHT[PANES[rankOf(n, paneAt)]];
  const panel = { kind: "panel", id, views: [m.id], selected: m.id };
  if (!tree)
    return panel;
  if (find2(tree, id))
    return within2(tree, id, m.id);
  const row = tree.kind === "split" && tree.axis === "x" && tree.id === `g:${name}` ? tree : { kind: "split", id: `g:${name}`, axis: "x", children: [tree], weights: [weight(tree)] };
  const after = row.children.findIndex((c) => rankOf(c, paneAt) > PANES.indexOf(pane)), at = after < 0 ? row.children.length : after;
  const scale = sum(row.weights) / sum(row.children.map(weight));
  return { ...row, children: row.children.toSpliced(at, 0, panel), weights: row.weights.toSpliced(at, 0, PANE_WEIGHT[pane] * scale) };
}
var within2 = (n, id, view) => n.kind === "split" ? { ...n, children: n.children.map((c) => within2(c, id, view)) } : n.id === id ? { ...n, views: [...n.views, view] } : n;
function treeOf(name, pages, kept) {
  const panes = new Map(pages.map((m) => [m.id, paneOf(m)])), paneAt = (v) => panes.get(v);
  const moved = (v, panel) => panel.id.startsWith(`p:${name}:`) && !!kept.panes?.[v] && kept.panes[v] !== panes.get(v);
  let tree = kept && prune(kept.tree, (v, panel) => panes.has(v) && !moved(v, panel));
  for (const m of pages)
    if (!tree || !leaves(tree).includes(m.id))
      tree = placed(tree, name, m, paneAt);
  return tree;
}
var followed = (doc, now) => ({ ...doc, views: Object.fromEntries(Object.entries(doc.views).map(([id, v]) => [id, v.params.group ? { ...v, params: { ...v.params, group: now(v.params.group) } } : v])) });
function visibleViews(s) {
  const byGroup = new Map;
  for (const m of s.members) {
    if (m.kind === "session" || !shown2(m) || m.tab)
      continue;
    let list = byGroup.get(m.group);
    if (!list)
      byGroup.set(m.group, list = []);
    list.push(m);
  }
  return laidOut(s.units, s.current).map((u) => {
    const U = u.unit;
    const pages = (byGroup.get(U) ?? []).sort((a, b) => a.first - b.first);
    const views = pages.map((m) => ({
      type: m.lane === "code" ? "diff" : "page",
      id: m.id,
      title: pageTitle(s.net, s.units, m),
      params: { url: m.url, group: U, ticket: m.ticket, kind: m.kind, pane: paneOf(m) }
    }));
    return { unit: U, lasts: lasting(u), pages, views };
  });
}
function layoutSignature(s) {
  const parts = [s.top ? `${s.top.over ?? ""}\x01${s.top.id}\x01${s.top.url}` : ""];
  for (const { unit: U, views } of visibleViews(s)) {
    parts.push(views.length ? `${U}:${views.map((v) => `${v.id}\x01${v.type}\x01${v.title}\x01${v.params.url}\x01${v.params.ticket ?? ""}\x01${v.params.kind}\x01${v.params.pane}`).join("\x02")}` : U);
  }
  return parts.join("\x00");
}
function layoutOf(s) {
  const inFront = (n) => n.kind === "split" ? { ...n, children: n.children.map(inFront) } : n.views.includes(s.select) ? { ...n, selected: s.select } : n;
  const views = new Map;
  const rows = visibleViews(s).flatMap(({ unit: U, lasts, pages, views: unitViews }) => {
    for (const v of unitViews)
      views.set(v.id, v);
    const tree = treeOf(lasts, pages, arrangementIn(s.before, U) ?? s.stored(U));
    return tree ? [inFront(tree)] : [];
  });
  if (rows.length < 2)
    return { tree: rows[0] ?? null, views };
  const was = s.before.root, kept = was?.kind === "split" && was.id === "root" && was.weights.length === rows.length;
  return { tree: { kind: "split", id: "root", axis: "y", children: rows, weights: kept ? was.weights : rows.map(() => 1) }, views };
}
var mid = ({ r }) => ({ x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 });
function paneBeside(panes, from, step) {
  const here = panes.find((p) => p.id === from);
  if (!here)
    return step < 0 ? null : panes.toSorted((a, b) => mid(a).x - mid(b).x || mid(a).y - mid(b).y)[0]?.id ?? null;
  const at = mid(here), overlap = ({ r }) => Math.max(0, Math.min(r.bottom, here.r.bottom) - Math.max(r.top, here.r.top));
  return panes.filter((p) => p !== here && (mid(p).x - at.x) * step > 1).sort((a, b) => overlap(b) - overlap(a) || Math.abs(mid(a).x - at.x) - Math.abs(mid(b).x - at.x))[0]?.id ?? null;
}
function nearestTo(gone, panels) {
  const from = mid({ id: "", r: gone }), far = (p) => Math.hypot(mid(p).x - from.x, mid(p).y - from.y);
  return panels.toSorted((a, b) => far(a) - far(b))[0]?.id ?? null;
}

// mx/hub/page/opening.ts
function starts(path, kept, last) {
  const named = unitAt(path);
  return { asked: kept && kept.unit === named ? null : named, current: named ?? (kept ? kept.unit : last) };
}
var waits = (t, units) => {
  const peer = peerOf(t.current);
  return !!peer && t.peers.includes(peer) && !t.settled.has(peer) && !(units.some((u) => u.unit === t.current) && t.held.has(t.current));
};
function opens(t, read, units, members) {
  const at = units.some((u) => u.unit === t.current) ? t.current : null;
  const hidden = read.find((u) => u.unit === t.asked);
  const note = !t.asked || at ? null : hidden ? `${hidden.title} is under ${hidden.account}, hidden on the rail` : `no orchestrator ${t.asked} here yet`;
  const arrived = t.asked && members.find((m) => m.group === t.asked && m.mid === t.fragment) || null;
  const before = !t.asked && at ? members.find((m) => m.id === t.had && m.group === at && shown2(m)) : null;
  return { note, at, enters: !!t.asked, arrived, front: t.phone || t.moved ? null : (arrived ?? before)?.id ?? null };
}

// mx/hub/page/keys.ts
var ROWS2 = [
  { keys: "ctrl+alt+1…9", words: "the orchestrator with that number on the rail: 1 to 5 the places pinned on top, the rest numbered on down the list" },
  { acts: { p: "armPin" }, then: ", then 1…5", words: "pin the orchestrator you are in to that place on top of the rail, as the pin on its row does; then 0, unpin it" },
  { acts: { e: "enterSections" }, words: "the keyboard to the rail's section headings, at the section you are in: ↑ ↓ (j k) to another, enter or space folds it to its heading and the count of its rows, and back, as a click on it does; esc, back where you were" },
  { acts: { v: "toggleViewPanel" }, words: "the rail's view, the keyboard on it: its order, the sessions at work on top, grouped by host or project, hosts or projects left out. ← → (h l) to a control, enter or space or its letter toggles it, esc back where you were; again, it folds away" },
  { acts: { f: "startSearch" }, words: 'find a session of any host, ended ones and those the rail does not list too, by its title as fzf would, or by a name it had, its code (k7m4) or an id, whole (hbrd finds "Hub redesign"; a space starts another term; a title holding the word typed comes first); ↑ ↓ pick, enter goes there and keeps the query, esc clears' },
  { acts: { j: "nextUnit", k: "previousUnit" }, repeats: true, words: "the next, previous orchestrator down the rail, past nine too" },
  { acts: { enter: "nextNewUnit" }, words: "next orchestrator with something new" },
  { acts: { d: "toggleAside" }, shift: false, words: "set the orchestrator you are in aside, at the rail's foot and out of the numbers, and close its session; one with something still running is left running unless you press again within a few seconds. It stays aside until you resume, pin or prompt it; again, back, its session resumed where it was closed" },
  { acts: { d: "toggleListed" }, shift: true, words: "take the orchestrator you are in, set aside, off the rail's list, as the icon on its row does; its page and transcript stay, and the search still finds it. Again, back on the list" },
  { acts: { h: "paneLeft", l: "paneRight" }, shift: false, repeats: true, words: "the keyboard to the pane left, right; left of the panes is the session page" },
  { acts: { s: "toggleSession" }, words: "fold the session page's sidebar away, and back" },
  { acts: { q: "toggleQuestions" }, words: "show or fold the questions waiting on you at the session page's top, as q does inside it, from the box too" },
  { acts: { n: "toNewestTurn" }, words: "the session page's newest turn, as n does inside it, from the box too, the keyboard staying there" },
  { acts: { r: "focusBox" }, words: "the input box under the session page, which types into the session's tmux pane; from inside it, its other height: as tall as it is empty, what it holds scrolling inside it, or half the sidebar" },
  { keys: "enter, shift+enter", words: "in the box: send, a new line; a pasted or dropped file goes in as its path" },
  { keys: "enter twice, ctrl+enter", words: "in the box, with answers staged on the session page: the first enter shows them with the box's words below, as they would go, the second sends both, esc goes back; ctrl+enter sends the box's words alone" },
  { acts: { g: "jump" }, words: `the tmux client you typed in last to the session's pane, as "jump" over the box does; again, to its next pane where it runs in several. The terminal's window you raise yourself` },
  { acts: { x: "closePanes" }, words: 'close every tmux pane the session runs in, shell and all, as "close" over the box and the ✕ on its row on the rail do; again to confirm. One at work, or with something running in the background, is told what still runs, and killed only by the second press' },
  { acts: { z: "toggleMaximize" }, words: "the focused panel over the whole window, the sidebars out of sight, and back, as a double-click on a panel's tabs does for that panel; with the keyboard in the session page or its box, the session page over the whole window. Moving the keyboard to another pane, ctrl+alt+a or s, or another orchestrator brings everything back" },
  { acts: { u: "previousTab", i: "nextTab" }, shift: false, repeats: true, words: "previous, next tab in the panel" },
  { acts: { u: "limits" }, shift: true, words: "every limit of every plan, as a click on the rings beside the hub's name shows them, tab then to an account's name, which hides its orchestrators; again, or esc, away" },
  { acts: { i: "scheme" }, shift: true, words: "the hub's colour scheme, picked on a card at the rail's foot: ← → to another, ↑ ↓ between night, day and the button under them, enter keeps it, esc away. Each kind of page keeps a pick of its own" },
  { keys: "i, I", words: "with the keyboard in no page or field: the hub by day or by night, and the same card" },
  { acts: { w: "closeFocused" }, shift: false, words: "minimize the page (–); the session page still lists it" },
  { keys: "click its line", words: "in the session page's right rail: the page back in its pane, or, for one that refuses to be framed (↗), a browser tab" },
  { keys: "1…9", words: "in the session page: the focused turn's pages, back in their panes" },
  { acts: { w: "restoreLast" }, shift: true, words: "the page minimized last, back in its pane, or as a browser tab for one that refuses to be framed" },
  { keys: "ctrl+alt+ +/-", words: "zoom what holds the keyboard alone: the focused page; the session sidebar while the keyboard is in its page or box; the rail while it is in the rail. The − + at the rail's foot and at the session sidebar's top do the same" },
  { keys: "ctrl+alt+#", words: "its zoom back to 100%, as a click on a sidebar's percentage does; a figure back to fit" },
  { keys: "wheel, drag", words: "zoom, pan a figure" },
  { keys: "double-click", words: "a figure at 100%, and back to fit" },
  { keys: "click an image", words: "in a page, not linked elsewhere: it over the whole tab, zoomed and panned as a figure is; esc closes, p keeps it as a page, o opens it as a browser tab; ctrl+click straight to a browser tab" },
  { acts: { o: "openFocusedInTab" }, words: "the focused page as a browser tab" },
  { keys: "ctrl+alt+0", words: "home: the sessions by project, as the hub's name on the rail and its home entry go to" },
  { acts: { y: "turnHours" }, words: "the agent hours by week as a table, on the homepage, the keyboard on its copy, so enter copies it as text; again, back to the charts" },
  { keys: "super+w", words: "what waits on you over any view, and away again: the few to start now, or the plan on the urgent × important matrix (p swaps them, n has what waits ranked now); hold ctrl for its keys. The home's first entry opens the same in the home" },
  { acts: { c: "openStarter" }, words: "start a session, on the host the form names, in a new window of its tmux session hub, as the + beside the rail's search does; esc folds the form away" },
  { keys: "type, ↑ ↓", words: "in the start form's line: find a project as fzf would, and the next, previous one found (ctrl+j / k too), which is the pick; a word naming a model, effort or mode sets it, a model with the base harness it runs on, @host a host, #profile a profile, m:name another model" },
  { keys: "tab, enter", words: "in the start form's line: take the @ or # completion offered; enter takes the project and goes to the first prompt, ↓ then to the rows" },
  { keys: "a letter, 1…9", words: "in a row of the start form: the option with that letter underlined, or that number; ↑ ↓ to the row above, below, enter to the first prompt, whose ↑ at its start goes back to the rows" },
  { keys: "ctrl+enter", words: "in the start form: start" },
  { acts: { m: "toggleProfiles" }, words: "the profiles the start form offers, hidden ones too, folded open under its profile row, as a click on that row's label does; again, or esc, folds them away" },
  { acts: { b: "toggleBoard" }, words: "board, over everything" },
  { acts: { l: "toggleLandscape" }, shift: true, words: "the landscape of the unfinished work, over everything" },
  { acts: { a: "toggleRail" }, words: "fold the rail" },
  { keys: "ctrl+alt+?", words: "fold this list open and shut; a focused page that lists its own keys adds them at its foot" },
  { keys: "click", words: "link as a panel; another session's session page, that session's unit; a page that refuses to be framed, as a tab; a directory or a file the hub does not serve, its path copied" },
  { keys: "click inline code", words: "its text copied" },
  { keys: "ctrl+click", words: "link as a tab" }
];
var keyCard = () => ROWS2.flatMap((k) => [
  h("kbd", { textContent: k.keys ?? `ctrl+alt+${k.shift ? "shift+" : ""}${Object.keys(k.acts).join(" / ")}${k.then ?? ""}` }),
  h("span", { textContent: k.words })
]);
function pageKeys(json) {
  let declared = null;
  try {
    declared = json ? JSON.parse(json) : null;
  } catch {}
  return !declared ? [] : [
    h("h3", { textContent: declared.title }),
    ...declared.keys.flatMap((k) => [h("kbd", { textContent: k.keys }), h("span", { textContent: k.does })])
  ];
}
var MODIFIERS = ["Control", "Alt", "AltGraph", "Shift", "Meta"];
function pressed(e, pinning) {
  if (e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "w")
    return { does: e.repeat ? { nothing: true } : { act: "toggleQueue" }, pinning: false, unlooks: true };
  const held = e.ctrlKey && e.altKey, modifier = MODIFIERS.includes(e.key), digit = held && /^Digit\d$/.test(e.code);
  const does = held ? keyOf2(e, pinning) : null;
  return { does, pinning: pinning && (modifier || digit && e.shiftKey), unlooks: held && !modifier && !(does && ("zoom" in does)) };
}
function keyOf2(e, pinning) {
  const letter = /^[a-z]$/i.test(e.key) ? e.key.toLowerCase() : e.code.startsWith("Key") ? e.code.slice(3).toLowerCase() : null;
  const name = letter ?? e.key.toLowerCase();
  if (/^Digit\d$/.test(e.code) && !e.shiftKey) {
    const n = Number(e.code.slice(5));
    return pinning ? { pin: n } : n ? { unit: n } : { home: true };
  }
  const row = ROWS2.find((k) => k.acts?.[name] && (k.shift ?? e.shiftKey) === e.shiftKey);
  if (row)
    return e.repeat && !row.repeats ? { nothing: true } : { act: row.acts[name] };
  if (e.key === "?" || e.shiftKey && e.code === "Minus" && e.key !== "_")
    return { card: true };
  if (e.key === "+" || ["Equal", "NumpadAdd"].includes(e.code))
    return { zoom: 1 };
  if (e.key === "-" || ["Minus", "NumpadSubtract"].includes(e.code))
    return { zoom: -1 };
  if (e.key === "#")
    return { zoom: 0 };
  return e.code === "KeyZ" ? { nothing: true } : null;
}
function numberedAs(units, n) {
  const u = units.find((x) => x.number === n);
  return u ? { go: u.unit } : { note: n <= 5 ? `nothing is pinned to ${n}` : `nothing on ${n}` };
}

// mx/hub/page/links.ts
var refuses = (units, href, origin) => units.some((u) => u.refusing.some((url) => new URL(url, origin).href === href));
var samePage = (origin, a, b) => new URL(a, origin).href.split("#")[0] === new URL(b, origin).href.split("#")[0];
var pageOf = (origin, pages, link) => pages?.find((p) => !!link.artefact && p.artefact === link.artefact || samePage(origin, p.url, link.href)) ?? null;
function onLink(origin, link, here, keys, pages = null) {
  if (link.download || link.href.startsWith("javascript:") || link.href.split("#")[0] === here)
    return null;
  if (keys.ctrlKey || keys.metaKey || keys.shiftKey)
    return { tab: link.href };
  const over = pages && pageOf(origin, pages, link);
  return over ? { over } : { route: link.href };
}
function targetOf(net, href, U) {
  const host = hostIn(net, href) ?? hostOf(net, U);
  return { host, target: toHost(net, host, href.startsWith(`${net.origin}/`) ? href.slice(net.origin.length) : href) };
}
var WAITING = "/#waiting";
var listAsked = (hash) => hash === "#waiting" ? "show" : hash === "#waiting-toggle" ? "toggle" : null;
function within3(net, href, U) {
  if (href === net.origin + WAITING)
    return { waiting: true };
  const { host, target } = targetOf(net, href, U), key = /[?#]/.test(target) ? null : unitAt(target), peer = peerOf(key);
  return key ? { go: peer && net.peers.includes(peer) ? key : keyIn(net, host, key) } : null;
}
var opened = (r, U, phone) => r.board ? { board: r.board } : r.unit && r.unit !== U ? { go: r.unit } : r.copy ? { copy: r.copy } : r.error ? { note: `not opened: ${r.error}` } : phone && r.id && r.unit ? { over: r.id, of: r.unit } : r.tab ? { tab: true } : null;
var follows = (held, from, current) => current !== from ? null : held ? "now" : "once read";
var lookable = (img, link) => !!img.src && (link === null || link.split("#")[0] === img.src.split("#")[0]) && img.width >= 48 && img.height >= 48;
function lookKey(key, src) {
  if (key === "Escape")
    return { close: true };
  if (key === "o")
    return { tab: true };
  if (key !== "p")
    return null;
  return src.startsWith("data:") ? { note: "the image is part of its page, with no address to keep it by; o opens it as a browser tab" } : { keep: true };
}
function inTab(net, href, host) {
  if (!href.startsWith("file://"))
    return href;
  const { pathname, search, hash } = new URL(href);
  return `${net.origin}${base(net, host)}/f${pathname}${search}${hash}`;
}

// mx/hub/page/phone.ts
function startsAt(kept, unit, asked, over) {
  if (kept?.screen && !asked)
    return [{ ...kept, unit, queue: false }];
  const first = { screen: asked && unit ? "session" : "rail", unit, page: null, queue: false };
  return over ? [first, { ...first, page: over }] : [first];
}
function among(origin, pages, url) {
  const framed = (pages ?? []).filter((p) => !p.tab);
  return { framed, at: framed.findIndex((p) => samePage(origin, p.url, url)) };
}
function placeAmong(origin, pages, url) {
  const { framed, at } = among(origin, pages, url);
  return at >= 0 && framed.length > 1 ? `${at + 1}/${framed.length}` : "";
}
function pageBeside(origin, pages, url, step) {
  const { framed, at } = among(origin, pages, url);
  return at < 0 ? null : framed[(at + step + framed.length) % framed.length];
}
var barOf = (units, u, current) => {
  const numbered = units.filter((x) => x.number);
  return {
    waiting: numbered.filter((x) => x.state === "waiting" || x.tty_job || needs(x, current)).length || "",
    label: u?.title ?? "session",
    title: u ? `session · ${u.title}` : "the first session on the rail",
    pages: u?.pages?.length ?? "",
    none: !u && !numbered.length
  };
};
var placeOf = (p) => [p.tab && "opens as a browser tab", !p.linked && "no turn links it", p.artefact?.split("/agent/").pop()].filter(Boolean).join(" · ");
function pagesList(u, titles) {
  const pages = u.pages ?? [], where = [u.tree, u.repo].filter(Boolean).join(" · ") || "no ticket";
  return [
    h("div", { className: "head" }, h("div", { className: "v-h3", textContent: u.title }), h("div", { className: "v-meta", textContent: `${pages.length} page${pages.length === 1 ? "" : "s"} · ${where}` })),
    pages.length ? h("ol", {}, ...pages.map((p, i) => h("li", {}, h("button", { type: "button", do: p.tab ? { tab: p.url } : { over: { unit: u.unit, url: p.url, title: titles[i] } } }, h("b", { textContent: titles[i] }), h("span", { className: "v-meta", textContent: placeOf(p) }))))) : h("p", { className: "v-meta none", textContent: "no page yet: the pages its turns link, and those its agents open, are listed here" })
  ];
}

// mx/hub/page/events.ts
var toldBy = (net, host, ev) => ({
  ...ev,
  ...ev.unit && { unit: keyIn(net, host, ev.unit) },
  ...ev.to && { to: keyIn(net, host, ev.to) },
  ...ev.units && { units: ev.units.map((k) => keyIn(net, host, k)) },
  ...ev.url && { url: under(net, host, ev.url) }
});
var forPages = (ev) => ["page", "landscape", "landscape-view", "queue-away"].includes(ev.type);
var changedBy = (ev) => ev.units ?? (["added", "reopened", "listed", "close"].includes(ev.type) && ev.unit ? [ev.unit] : []);
var alongTo = (ev, current, gone) => ev.type === "handed-off" && ev.unit === (current ?? gone) ? ev.to : null;
var boardOpens = (ev, hidden) => ev.by !== "user" && !hidden;
function arrival(ev, m, s) {
  const here = m.group === s.current && s.was === s.current, agent = ev.by === "agent", user = ev.by === "user";
  return {
    front: !s.own && (here || user),
    focus: user && !s.own && !s.phone,
    reload: s.inLayout && agent && ev.type === "reopened",
    marked: here && !user,
    note: `${agent ? `${s.of} opened` : "you opened"} ${s.title}${m.tab ? ", which refuses to be framed and is listed on its session page" : ""}${agent && !here ? " (new there)" : ""}`
  };
}
var wouldLose = (s) => !!(s.search || s.reply || s.form.open || s.form.prompt.trim() || s.frames || s.answers.some((a) => a?.trim()) || s.starts.some((x) => !x.error || x.prompt.trim() && !x.kept) || s.changes.some((p) => p.answered === null || p.unsent));
var UNTOUCHED_MS = 10 * 60000;
var reloadsIn = (s) => s.pictured || s.hidden ? 0 : Math.max(0, UNTOUCHED_MS - s.untouched);
var nextToLoad = (waiting, coming, of) => {
  const busy = new Set(coming.map((f) => of(f).peer));
  if (busy.has(null))
    return null;
  return waiting.toSorted((a, b) => +!!of(a).peer - +!!of(b).peer).find((f) => (!of(f).peer || !busy.has(of(f).peer)) && !of(f).unreachable) ?? null;
};

// mx/hub/page/zoom.ts
var STEPS2 = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
var stepped2 = (z, step) => step === 0 ? 1 : STEPS2[Math.max(0, Math.min(STEPS2.length - 1, STEPS2.indexOf(z) + step))];
var isStep = (z) => STEPS2.includes(z);
var percent = (z) => `${Math.round(z * 100)}%`;
function sizeOf(drawn, svg) {
  const [, , w = 0, height = 0, ...rest] = (svg.viewBox ?? "").trim().split(/[\s,]+/).map(Number);
  const px = (a) => /^[\d.]+(px)?$/.test(a ?? "") ? parseFloat(a) : 0;
  return w > 0 && !rest.length ? { w, h: height } : { w: px(svg.width) || drawn.w, h: px(svg.height) || drawn.h };
}
function fitted(box, size) {
  const s = Math.min(box.w / size.w, box.h / size.h);
  return { s, x: (box.w - size.w * s) / 2, y: (box.h - size.h * s) / 2 };
}
function scaledAbout(at, scale, cx, cy) {
  const s = Math.max(0.05, Math.min(40, scale));
  return { s, x: cx - (cx - at.x) * s / at.s, y: cy - (cy - at.y) * s / at.s };
}

// mx/hub/page/mount.ts
var SVG = "http://www.w3.org/2000/svg";
function mount(el, act = () => {}, inSvg = false) {
  const { dataset, do: does, ...props } = el.props, svg = inSvg || el.tag === "svg";
  const made = svg ? document.createElementNS(SVG, el.tag) : document.createElement(el.tag);
  if (svg)
    for (const [name, value] of Object.entries(props))
      name === "textContent" || name === "innerHTML" ? made[name] = String(value) : made.setAttribute(name === "className" ? "class" : name, String(value));
  else
    Object.assign(made, props);
  for (const [name, value] of Object.entries(dataset ?? {}))
    made.dataset[name] = String(value);
  if (does !== undefined)
    made.addEventListener("click", (e) => act(does, e));
  made.append(...el.children.map((c) => typeof c === "string" ? c : mount(c, act, svg)));
  return made;
}

// mx/hub/page/reading.ts
var NOT_READ = { units: [], usage: [], unreachable: { at: null, why: "not read yet" } };
var withNumbers = (index, { usage, spender, agent_hours, accounts, rows }) => ({
  ...index,
  usage,
  spender: spender ?? null,
  agent_hours: agent_hours ?? null,
  accounts: { ...index.accounts, ...accounts },
  units: index.units.map((u) => ({ ...u, ...rows[u.unit] }))
});
var visitedAt = (u, at) => ({
  visited: at,
  agent_opened_at: u.agent_opened_at.filter((t) => t > at),
  needs_you: u.needs_you?.questions ? { ...u.needs_you, unseen: false } : null
});
var unreadHost = (h) => !!h.unreachable || !!h.stale && h.stale.at == null;
function freshened(index, ev) {
  const nextAt = typeof ev.read_at === "number" ? ev.read_at : index.read_at;
  return { ...index, stale: ev.stale ?? null, ...nextAt != null && { read_at: nextAt } };
}
function freshDraws(settled, wasUnread, nowUnread, startChanged) {
  return wasUnread !== nowUnread || startChanged || settled.some((p) => p.refused || p.what !== "visit");
}
function settledBy(p, peer, idx, started = Infinity) {
  if (peerOf(p.body.unit) !== peer || p.answered === null || p.unsent)
    return false;
  if (p.refused)
    return true;
  if (p.at !== null)
    return !!idx && !idx.unreachable && typeof idx.read_at === "number" && idx.read_at >= p.at;
  return p.answered < started && !!idx && !idx.unreachable && !idx.stale;
}
function readingRetry(readingUnits, readingFound, host, net) {
  return {
    units: [...readingUnits].filter((U) => hostOf(net, U) === host),
    found: readingFound?.host === host
  };
}
var overtaken = (pending, unit, index) => typeof index?.read_at === "number" ? [] : [...pending].filter((p) => p.what === "visit" && p.body.unit === unit);
var overtakenClose = (pending, unit, id) => [...pending].filter((p) => p.what === "close" && p.body.unit === unit && p.body.id === id);
var newest = (all, newer) => all.reduce((a, b) => a === null || newer(b, a) ? b : a, null);
function merged2(net, own, others) {
  const units = own.units.map((u) => hosted(net, net.home, u));
  const usage = new Map(own.usage.map((a) => [a.account, a]));
  for (const [host, index] of others) {
    units.push(...index.units.map((u) => ({ ...hosted(net, host, u), unreachable: index.unreachable ?? null })));
    for (const a of index.usage)
      if (!usage.has(a.account) || (a.at ?? -Infinity) > (usage.get(a.account).at ?? -Infinity))
        usage.set(a.account, a);
  }
  const every = [[net.home, own], ...others];
  return {
    ...own,
    units,
    usage: [...usage.values()],
    spender: newest(every.flatMap(([, i]) => i.spender ? [i.spender] : []), (a, b) => a.at > b.at),
    agent_hours: newest(every.flatMap(([host, i]) => i.agent_hours ? [{ ...i.agent_hours, host }] : []), (a, b) => a.read.length > b.read.length || a.read.length === b.read.length && a.at > b.at),
    accounts: Object.assign({}, ...others.map(([, i]) => i.accounts), own.accounts),
    queue: Object.fromEntries(every.flatMap(([host, i]) => Object.entries(i.queue ?? {}).map(([id, m]) => [`${host}\x00${id}`, m]))),
    life: { items: every.flatMap(([host, i]) => (i.life?.items ?? []).map((l) => ({ ...l, host }))), failed: every.flatMap(([, i]) => i.life?.failed ?? []) },
    tracked: { items: every.flatMap(([host, i]) => (i.tracked?.items ?? []).map((t) => ({ ...t, host }))), failed: every.flatMap(([, i]) => i.tracked?.failed ?? []) },
    judged: Object.assign({}, ...every.map(([, i]) => i.judged?.items)),
    ranking: every.flatMap(([host, i]) => i.ranking && !i.unreachable ? [{ ...i.ranking, host }] : [])[0] ?? null,
    killsMissed: every.filter(([, i]) => i.kills_missed && !i.unreachable).map(([host]) => host),
    judgedFailed: every.flatMap(([, i]) => i.judged?.failed || []),
    hosts: every.map(([host, i], n) => ({ host, unreachable: n ? i.unreachable ?? null : null, stale: i.stale ?? null, read_at: i.read_at ?? null }))
  };
}
var vid = (unit, member) => `${unit}~${member}`;
function shownOf2(read, details, { hidden, sought }) {
  const extra = sought ? details.get(sought) : undefined;
  const units = [...read.units, ...extra ? [{ ...extra, number: null, found: true }] : []].filter((u) => u.account === null || !hidden.has(u.account)).map((u) => ({ ...details.get(u.unit), ...u }));
  return { ...read, units, members: units.flatMap((u) => (u.members ?? []).map((m) => ({ ...m, id: vid(lasting(u), m.id), mid: m.id, group: u.unit }))) };
}
var letGo = (held, laidOut, units, hidden) => [...held].filter((U) => !laidOut.includes(U) && !hidden.has(units.find((u) => u.unit === U)?.account ?? ""));
var lacks = (u, held, { asked = 0, indexed, named }) => !!u && asked <= indexed && (!held || held.digest !== u.digest || !u.digest && named || !!(held.unreachable && !u.unreachable));

// mx/hub/page/main.ts
var RESTART = "__RESTART__";
var CODE = "__CODE__";
var $ = (id) => document.getElementById(id);
var TOKEN = (() => {
  const m = document.querySelector('meta[name="hub-token"]');
  m?.remove();
  return m?.content ?? "";
})();
var hubFetch = window.fetch.bind(window);
var home = "";
var peers = [];
var peerReads = new Map;
var peerStreams = new Map;
var streamsURL = `/static/streams.js?${CODE}`;
var streamsPort = window.SharedWorker ? new SharedWorker(streamsURL).port : new Worker(streamsURL);
var followed2 = new Map;
streamsPort.onmessage = ({ data }) => {
  const stream = followed2.get(data.url);
  stream.readyState = data.state;
  stream["on" + data.kind]?.({ data: data.data });
};
addEventListener("pagehide", (e) => e.persisted || streamsPort.postMessage({ bye: true }));
function hubStream(url) {
  const stream = { readyState: EventSource.CONNECTING, onopen: null, onerror: null, onmessage: null };
  followed2.set(url, stream);
  streamsPort.postMessage({ follow: url });
  return stream;
}
var net = () => ({ home, peers, origin: location.origin });
var hostOf2 = (U) => hostOf(net(), U);
var keyIn2 = (host, key) => keyIn(net(), host, key);
var base2 = (host) => base(net(), host);
var hostIn2 = (url) => hostIn(net(), url);
var under3 = (host, url) => under(net(), host, url);
var lasting2 = (U) => {
  const u = U && (named(read.units, U) ?? unit(U));
  return u ? lasting(u) : U;
};
var viewOf = (U, mid) => vid(lasting2(U), mid);
var toHost2 = (host, url) => toHost(net(), host, url);
var hosted2 = (host, u) => hosted(net(), host, u);
var outgoing2 = (body) => outgoing(net(), body);
var unanswered = () => (read.hosts ?? []).filter((h) => h.unreachable);
var hostReadAt = (host) => (host === home ? ownRead : peerReads.get(host))?.read_at ?? null;
var PEER_WAIT = 1500;
var late = new Set;
var silentHosts = () => unanswered().filter((h) => peerReads.has(h.host) || late.has(h.host));
var ws = null;
var codeDue = false;
var read = { units: [], usage: [], hosts: [], queue: {}, life: { items: [], failed: [] }, tracked: { items: [], failed: [] }, judged: {}, judgedFailed: [], ranking: null, killsMissed: [] };
var ownRead = null;
var details = new Map;
var state = { units: [], members: [] };
var kept2 = history.state;
var waitingAsked = listAsked(location.hash);
var { asked, current: startsIn } = starts(location.pathname, kept2, localStorage.getItem("hub:current"));
var current = startsIn;
var goneUnit = null;
var hiddenAccounts = new Set(JSON.parse(localStorage.getItem("hub:accounts:hidden") || "[]"));
var over = localStorage.getItem("hub:over") ?? "";
var endedUnfolded = false;
var BOARD_WHOLE = { x: 0, y: 0, w: 1, h: 1 };
var boardRect = BOARD_WHOLE;
var handed2 = null;
var log = [];
var note = (line) => {
  log.unshift(`${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })} ${line}`);
  log.length = Math.min(log.length, 4);
  $("log").textContent = log.join(`
`);
};
var now = () => Date.now() / 1000;
var PHONE = matchMedia("(max-width: 640px), (pointer: coarse) and (max-height: 500px)");
var phone = () => PHONE.matches;
var TOUCH = matchMedia("(pointer: coarse)");
var enterSends = () => !(phone() && TOUCH.matches);
document.body.classList.toggle("phone", phone());
var pending = new Set;
function local(change, what, body, then = null) {
  const at = now(), p = { change: (s) => change(s, at), what, body, then, answered: null, at: null, refused: false, unsent: false };
  pending.add(p);
  p.change(state);
  renumber(state);
  send(p);
  return p;
}
function keepChange(U, at, change) {
  if (typeof at !== "number")
    return;
  pending.add({ change, what: "", body: { unit: U }, then: null, answered: performance.now(), at, refused: false, unsent: false });
  derive();
  render();
}
var lanes = new Map;
function alone(kind, host, act) {
  if (!host || host === home)
    return act();
  const lane = `hub:${kind}:${host}`;
  if (navigator.locks)
    return navigator.locks.request(lane, act);
  const turn = (lanes.get(lane) ?? Promise.resolve()).then(act);
  lanes.set(lane, turn.catch(() => {}));
  return turn;
}
var ask = (host, url, how) => alone(how ? "change" : "read", host, () => fetch(url, how));
var readFrom = (host, path, wanted = () => true) => alone("read", host, () => wanted() ? fetch(base2(host) + path) : null).then((r) => r?.ok ? r.json() : null).catch(() => null);
var turns = new Map;
var sending = Promise.resolve();
function inTurn(host, act) {
  const turn = (turns.get(host) ?? Promise.resolve()).then(act);
  turns.set(host, turn);
  sending = Promise.all(turns.values());
  return turn;
}
function send(p) {
  p.unsent = false;
  inTurn(hostOf2(p.body.unit), () => ask(hostOf2(p.body.unit), `${base2(hostOf2(p.body.unit))}/api/${p.what}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Hub-Token": TOKEN },
    body: JSON.stringify(outgoing2(p.body))
  }).then(async (r) => {
    const got = await r.json().catch(() => ({}));
    p.refused = !r.ok;
    if (!r.ok)
      note(`the hub refused ${p.what} (${r.status})`);
    else if (p.then)
      p.then(got);
    p.at = typeof got.at === "number" ? got.at : null;
    p.answered = performance.now();
    mayReloadTab();
  }, () => {
    p.unsent = true;
    note(`the hub did not get ${p.what}; it is sent again when the hub is back`);
  }));
}
var readers = new Map;
var turn = 0;
function refresh(changed = [], host = home) {
  const peer = host === home ? null : host;
  if (!readers.has(peer))
    readers.set(peer, { again: new Set, last: Promise.resolve(), next: null, indexed: 0 });
  const r = readers.get(peer);
  for (const U of changed)
    r.again.add(U);
  if (r.next)
    return r.next;
  const start = () => {
    r.next = null;
    return readHost(peer, r);
  };
  r.last = r.last.then(start, start);
  return r.next = r.last.then((done) => done.newer ?? done);
}
async function readHost(peer, r) {
  const started = performance.now(), again = new Set(r.again);
  r.again.clear();
  if (!await (peer ? peerIndex(peer) : ownIndex()))
    return again.forEach((U) => r.again.add(U)), false;
  r.indexed = ++turn;
  const idx = peer ? peerReads.get(peer) : ownRead;
  const answered = [...pending].filter((p) => settledBy(p, peer, idx, started));
  for (const p of answered)
    again.add(p.body.unit);
  merge();
  if (peer)
    draw();
  const held = await hold(peer, again);
  if (!held.ok)
    return { newer: r.next };
  for (const p of answered)
    pending.delete(p);
  Q.marking = stillMarking(Q.marking, peer ?? home, started);
  const needDerive = held.changed || answered.length > 0;
  if (needDerive)
    derive();
  if (peer && !(idx?.stale && idx.stale.at == null))
    settled2.add(peer);
  for (const k of Object.keys(localStorage)) {
    const [, kind, U] = k.match(/^hub:(panes|draft):(.*)$/s) ?? [];
    if (kind && !read.units.some((u) => u.unit === U || lasting(u) === U) && !(read.hosts ?? []).some((h) => h.host === hostOf2(U) && unreadHost(h)))
      localStorage.removeItem(k);
  }
  if (peer) {
    if (needDerive || !begun)
      draw();
  } else {
    if (ws)
      begin();
    for (const { host } of unanswered())
      if (peerReads.has(host))
        refresh([], host);
    fill();
  }
  return true;
}
var settled2 = new Set;
var merge = () => {
  read = merged2(net(), ownRead, peers.map((host) => [host, heldOf(host)]));
  derive();
};
var draw = () => {
  if (!ws)
    return;
  begun ? apply() : begin();
  loadShown();
};
async function ownIndex() {
  const since = tellings;
  let own;
  try {
    const r = await fetch("/api/hub");
    if (!r.ok)
      return note(`the hub could not read its units (${r.status})`), false;
    own = await r.json();
  } catch {
    return false;
  }
  ownRead = withTold(null, own, since);
  home = own.host ?? "";
  peers = own.peers ?? [];
  for (const host of peers)
    if (!peerStreams.has(host)) {
      listenTo(host);
      refresh([], host);
      setTimeout(() => {
        if (!peerReads.has(host)) {
          late.add(host);
          draw();
        }
      }, PEER_WAIT);
    }
  return true;
}
var peerHeard = new Map;
function heardPeer(host, at) {
  if (!host || typeof at !== "number" || at <= (peerHeard.get(host) ?? -Infinity))
    return;
  peerHeard.set(host, at);
  for (const on of inLane.values())
    if (on.host === host && on.waited && at > on.before)
      on.leave();
}
async function peerIndex(host) {
  const since = tellings;
  try {
    const r = await ask(host, `${base2(host)}/api/hub`), got = await r.json();
    if (r.ok)
      heardPeer(host, got.heard_at);
    peerReads.set(host, r.ok ? withTold(host, got, since) : { units: [], usage: [], unreachable: got.unreachable ?? { at: null, why: got.error } });
    return true;
  } catch {
    return false;
  }
}
var answers = (index) => !index.unreachable ? "yes" : index.unreachable.slow ? "slowly" : "no";
var heldOf = (host) => peerReads.get(host) ?? NOT_READ;
var told = new Map;
var freshTold = new Map;
var tellings = 0;
var withTold = (stream, index, since) => {
  if (index.unreachable)
    return index;
  let out = told.get(stream)?.at > since ? withNumbers(index, told.get(stream).ev) : index;
  if (freshTold.get(stream)?.at > since)
    out = freshened(out, freshTold.get(stream).ev);
  return out;
};
function layOver(stream, ev) {
  const index = stream === null ? ownRead : peerReads.get(stream);
  if (ev.type === "numbers")
    told.set(stream, { ev, at: ++tellings });
  else
    for (const p of overtaken(pending, ev.unit, index))
      pending.delete(p);
  if (!ownRead || !index || index.unreachable)
    return;
  const key = keyOf(ev.unit);
  const changed = ev.type === "numbers" ? withNumbers(index, ev) : { ...index, units: index.units.map((u) => u.unit === key ? { ...u, ...visitedAt(u, ev.visited) } : u) };
  if (stream === null)
    ownRead = changed;
  else
    peerReads.set(stream, changed);
  merge();
  render();
}
var asks = new Map;
var readingUnits = new Set;
function detail(U) {
  if (asks.get(U)?.done)
    return asks.get(U).done;
  const mine = { at: ++turn, done: null };
  asks.set(U, mine);
  return mine.done = (async () => {
    try {
      const r = await ask(hostOf2(U), `${base2(hostOf2(U))}/api/u/${encodeURIComponent(keyOf(U))}`);
      if (r.ok) {
        readingUnits.delete(U);
        details.set(U, hosted2(hostOf2(U), await r.json()));
      } else if (r.status === 404) {
        readingUnits.delete(U);
        details.delete(U);
      } else if (r.status === 503) {
        readingUnits.add(U);
        asks.delete(U);
      }
    } catch {}
    mine.done = null;
  })();
}
var due = (U, again = new Set) => lacks(unit(U), details.get(U), { asked: asks.get(U)?.at, indexed: readers.get(peerOf(U)).indexed, named: again.has(U) });
async function bring(U, again) {
  await asks.get(U)?.done;
  if (due(U, again))
    await detail(U);
}
var laidOutOf = (peer) => laidOut2().map((u) => u.unit).filter((U) => peerOf(U) === peer).sort((a, b) => +(b === current) - +(a === current));
async function hold(peer, again) {
  const r = readers.get(peer), mine = laidOutOf(peer), wanted = mine.filter((U) => due(U, again));
  for (const U of letGo([...details.keys()].filter((U) => peerOf(U) === peer), mine, read.units, hiddenAccounts))
    details.delete(U);
  if (!peer) {
    const pick = wanted.filter((U) => U === current || again.has(U));
    if (pick.length)
      await Promise.all(pick.map((U) => bring(U, again)));
    return { ok: true, changed: pick.length > 0 };
  }
  let dirty = false;
  while (wanted.length) {
    const U = wanted.shift();
    await bring(U, again);
    if (U === current) {
      derive();
      draw();
      dirty = false;
    } else
      dirty = true;
    if (r.next && wanted.length) {
      if (dirty) {
        derive();
        draw();
      }
      for (const left of wanted)
        if (again.has(left))
          r.again.add(left);
      return { ok: false, changed: false };
    }
  }
  return { ok: true, changed: dirty };
}
var filling = false;
async function fill() {
  const next = () => laidOutOf(null).find((U) => due(U));
  if (filling || !next())
    return;
  filling = true;
  for (let U;U = next(); )
    await bring(U);
  filling = false;
  derive();
  draw();
}
function derive() {
  follow();
  if (read.units.some((u) => u.unit === foundUnit))
    foundUnit = null;
  state = shownOf2(read, details, { hidden: hiddenAccounts, sought: foundUnit });
  for (const p of pending)
    p.change(state);
  renumber(state);
  if (unit(current)?.needs_you?.unseen && !unit(current).unreachable)
    visit(current);
  if (begun && current && !unit(current) && !unit(foundUnit) && !(read.hosts ?? []).some((h) => h.host === hostOf2(current) && h.stale && h.stale.at == null)) {
    goneUnit = current;
    record("replaceState", { ...step(), unit: null });
    enter(null);
  }
}
function follow() {
  const units = [...read.units, ...details.has(foundUnit) ? [details.get(foundUnit)] : []], now = (U) => (U && named(units, U)?.unit) ?? U;
  for (const [U, held] of [...details])
    if (now(U) !== U && !details.has(now(U)))
      details.set(now(U), { ...held, unit: now(U), digest: null });
  for (const [U, view] of [...sessionPages]) {
    const to = now(U);
    if (to === U)
      continue;
    sessionPages.delete(U);
    if (sessionPages.has(to))
      view.element.remove();
    else
      sessionPages.set(to, Object.assign(view, { params: { ...view.params, group: to } }));
  }
  for (const [U, box] of [...boxes]) {
    const to = now(U);
    if (to === U)
      continue;
    boxes.delete(U);
    if (boxes.has(to))
      syncDraft(boxes.get(to));
    else
      boxes.set(to, Object.assign(box, { unit: to }));
  }
  for (const [id, words] of [...Q.drafts]) {
    const [host, item] = id.split("\x00"), at = item.lastIndexOf("/"), U = keyIn2(host, item.slice(0, at)), to = now(U);
    if (to !== U && Q.drafts.delete(id))
      Q.drafts.set(`${host}\x00${keyOf(to)}${item.slice(at)}`, words);
  }
  if (paged)
    paged = { ...paged, unit: now(paged.unit) };
  if (handed2)
    handed2.unit = now(handed2.unit);
  foundUnit = now(foundUnit);
  const left = current;
  current = now(current);
  if (!begun)
    return void (asked = now(asked));
  if (current && now(history.state?.unit) === current && history.state.unit !== lasting2(current)) {
    localStorage.setItem("hub:current", lasting2(current));
    record("replaceState");
  }
  if (current !== left)
    loadShown();
}
var accounts = () => [...new Set([...(read.usage ?? []).map((a) => a.account), ...read.units.map((u) => u.account).filter(Boolean)])].sort();
function toggleAccount(account) {
  if (!hiddenAccounts.delete(account))
    hiddenAccounts.add(account);
  localStorage.setItem("hub:accounts:hidden", JSON.stringify([...hiddenAccounts]));
  derive();
  apply();
  for (const peer of new Set(laidOut2().filter((u) => due(u.unit)).map((u) => peerOf(u.unit))))
    peer ? refresh([], peer) : fill();
}
var renumber = (s) => {
  s.units = ordered(s.units, railView);
};
var railView = viewFrom(localStorage.getItem("hub:rail-view"));
function setView(change) {
  railView = { ...railView, ...change };
  localStorage.setItem("hub:rail-view", JSON.stringify(railView));
  renumber(state);
  apply();
}
var unit = (key) => state.units.find((u) => u.unit === key);
var numbered = () => state.units.filter((u) => u.number);
var titleOf = (m) => pageTitle(net(), state.units, m);
var laidOut2 = () => laidOut(state.units, current);
var stored = (U) => {
  try {
    return JSON.parse(localStorage.getItem(`hub:panes:${lasting2(U)}`));
  } catch {
    return null;
  }
};
function keep() {
  const doc = ws.getDocument();
  for (const u of laidOut2()) {
    const kept = arrangementIn(doc, u.unit);
    if (kept)
      localStorage.setItem(`hub:panes:${lasting2(u.unit)}`, JSON.stringify(kept));
  }
}
function spec(before, select) {
  const { tree, views } = layoutOf({ units: state.units, members: state.members, current, net: net(), before: followed(before, (U) => named(read.units, U)?.unit ?? U), stored, select });
  const toSpec = (n) => n.kind === "split" ? L.split(n.axis, n.children.map(toSpec), { id: n.id, weights: n.weights }) : L.panel({ id: n.id, selected: Math.max(0, n.views.indexOf(n.selected)) }, ...n.views.map((v) => {
    const { type, ...of } = views.get(v);
    return L.view(type, of);
  }));
  return tree && toSpec(tree);
}
var unitAt3 = (id) => unitAt2(ws.getDocument(), id);
var taking = null;
function takeKeyboard(box) {
  taking = box;
  box.focus();
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (taking === box && document.activeElement !== box && box.isConnected)
      box.focus();
    if (taking === box)
      taking = null;
  }));
}
var unitFramed = null;
var reachable = (U) => panelsOf(ws.getDocument(), U).filter((p) => ws.view(p.selected)?.params.url.startsWith("/")).map((p) => p.id);
var starting = () => !begun && !!peerOf(current);
var bare2 = () => !!unit(current) && !nodeOf(ws.getDocument(), current);
function frameCurrent() {
  const n = current && nodeOf(ws.getDocument(), current);
  if (!n)
    return false;
  ws.navigation.frame([n.id]);
  unitFramed = ws.navigation.framed;
  return true;
}
function focusIn(U) {
  if (phone())
    return;
  const panels = reachable(U);
  const was = ws.getSnapshot().focusedPanel;
  if (panels.length)
    ws.focus(panels.includes(was) ? was : panels[0]);
  else if (!SIDES.session.classList.contains("folded"))
    focusSession();
}
function focusPane(step) {
  if (!unit(current))
    return note("go into an orchestrator first (ctrl+alt+1…9)");
  restore();
  const panes = reachable(current).map((id) => ({ id, r: panelElement(id)?.getBoundingClientRect() })).filter((p) => p.r);
  const next = paneBeside(panes, sessionHasKeyboard() ? null : ws.getSnapshot().focusedPanel, step);
  if (next)
    ws.focus(next);
  else if (step < 0)
    focusSession();
  else if (!panes.length)
    note(`nothing of ${unit(current).title} is open beside its session page`);
}
var panelElement = (id) => document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(id)}"]`);
var boardOf = () => handed2?.url ?? (current ? unit(current)?.board : state.units.find((u) => u.board)?.board) ?? null;
var floats2 = () => floats(over, boardOf());
var boardUnit = () => [current, handed2?.unit].map(unit).find((u) => u?.board && u.board === boardOf()) ?? null;
var applying = false;
var rebuilding = false;
function batch(fn) {
  const was = rebuilding;
  rebuilding = true;
  try {
    fn();
  } finally {
    rebuilding = was;
  }
  if (!was)
    render();
}
var lastLayoutDoc = null;
var lastLayoutSig = "";
function apply({ select } = {}) {
  const before = ws.getDocument();
  const top = floats2();
  const sig = layoutSignature({ units: state.units, members: state.members, current, net: net(), top: top ? { over, ...top } : null });
  if (!select && before === lastLayoutDoc && sig === lastLayoutSig)
    return render();
  const onUnit = current && (ws.navigation.framed === unitFramed || !nodeOf(before, current));
  const wasFramed = ws.navigation.framed;
  const float = before.floating.find((f) => f.panel.id === "board-panel");
  if (float)
    boardRect = float.rect;
  const s = spec(before, select);
  const floating = top ? [{
    panel: L.panel({ id: "board-panel" }, L.view(over, { id: top.id, title: over, params: { url: top.url, kind: over } })),
    rect: boardRect,
    layer: "overlay"
  }] : [];
  const doc = s ? createDocument(s, { floating }) : { schema: 1, root: null, floating, hidden: [], views: {} };
  const layout = (d) => JSON.stringify([d.root, d.floating, d.hidden, d.views]);
  if (layout(doc) === layout(before)) {
    lastLayoutDoc = before;
    lastLayoutSig = sig;
    return render();
  }
  doc.navigation = { ...before.navigation };
  const active = document.activeElement?.closest?.("[data-trellis-content]")?.dataset.trellisContent;
  if (active && !doc.views[active])
    document.activeElement.blur();
  batch(() => {
    applying = true;
    try {
      ws.setDocument(doc, { animate: false });
    } finally {
      applying = false;
    }
    const lost = !!wasFramed && !ws.navigation.framed;
    keep();
    labelTabs();
    for (const v of ws.views()) {
      const z = figures.has(v.id) ? figures.get(v.id).scale() : zooms[v.params.url];
      ws.view(v.id)?.setBadge(z ? percent(z) : null);
    }
    if (leftMaximized())
      restore();
    else if (onUnit || current && lost)
      frameCurrent();
    lastLayoutDoc = ws.getDocument();
    lastLayoutSig = sig;
  });
}
function frameUnit(U) {
  const known = named(state.units, U);
  if (!known)
    return note(`no orchestrator ${U}`);
  U = known.unit;
  batch(() => {
    enter(U);
    if (!known.number)
      apply();
    if (!phone())
      frameCurrent();
  });
  if (phone())
    return showScreen("session");
  const was = rebuilding;
  rebuilding = true;
  try {
    focusIn(U);
  } finally {
    rebuilding = was;
  }
}
function stepUnit(step) {
  const to = stepped(state.units, current, step);
  if (!to)
    return note("no orchestrator runs");
  frameUnit(to.unit);
}
var visit = (key, at = now()) => unit(key)?.unreachable || unit(key)?.found || local((s) => {
  const u = s.units.find((x) => x.unit === key);
  if (u)
    Object.assign(u, visitedAt(u, at));
}, "visit", { unit: key });
var step = () => ({ screen, unit: lasting2(current), page: paged, queue: phone() && Q.open });
var record = (how, to = step()) => history[how](to, "", addressOf(to.unit));
function enter(U) {
  if (U === current)
    return;
  readingFound = null;
  for (const s of starts2.values())
    if (s.frame)
      s.frame = false;
  begun = true;
  restore(false);
  const board = boardOf();
  handed2 = null;
  if (current && unit(current))
    visit(current);
  const left = current;
  current = U;
  if (!phone() && history.state?.unit !== lasting2(U))
    record("pushState");
  if (U)
    localStorage.setItem("hub:current", lasting2(U));
  else
    localStorage.removeItem("hub:current");
  if (foundUnit && foundUnit !== U) {
    foundUnit = null;
    derive();
  }
  if (U)
    visit(U);
  loadShown();
  const at = acted;
  const lacks = U && (!details.has(U) || due(U));
  if (lacks || U && filling)
    (lacks && peerOf(U) ? refresh([], hostOf2(U)) : bring(U)).then(() => {
      derive();
      apply();
      if (current === U && acted === at)
        focusIn(U);
    });
  if (left && !unit(left)?.number || over === "board" && boardOf() !== board)
    apply();
  else
    render();
}
function nextNewUnit() {
  const next = oldestNews(state.units, current);
  if (!next)
    return note("nothing new for any other orchestrator");
  frameUnit(next.unit);
}
var asideArmed = null;
var doAside = (what) => {
  if (what.note)
    return note(what.note);
  if (what.aside)
    return setAside(what.aside, true);
  if (what.back)
    return setAside(what.back, false);
  if (what.resume)
    return paneKey(async (box) => {
      if (await resumeIn(box) === false)
        setAside(what.resume, false);
    }, what.resume);
  if (what.close)
    return forceAside(what.close);
  setListed(what.list, what.listed);
};
var toggleAside = () => doAside(asideKey(state.units, current, asideArmed, performance.now()));
var toggleListed = () => doAside(listKey(state.units, current));
function setAside(U, aside) {
  const title = unit(U)?.title ?? U;
  asideArmed = null;
  local((s) => {
    const u = s.units.find((x) => x.unit === U);
    if (u)
      Object.assign(u, { dismissed: aside, unlisted: false }, aside && { pinned: null });
  }, aside ? "dismiss" : "recall", { unit: U }, aside && ((a) => asideSaid2(U, title, a)));
  apply();
  if (!aside)
    note(`${title} back`);
}
function markRead(U) {
  local((s) => {
    const u = s.units.find((x) => x.unit === U);
    if (u)
      u.killed = null;
  }, "mark-read", { unit: U });
  render();
}
async function forceAside(U) {
  asideArmed = null;
  asideSaid2(U, unit(U)?.title ?? U, await post(hostOf2(U), "/api/dismiss", { unit: U, force: true }), true);
}
function asideSaid2(U, title, answer, forced = false) {
  if (answer.closed?.length)
    keepChange(U, answer.at, (s) => {
      const u = s.units.find((x) => x.unit === U);
      if (u)
        Object.assign(u, { state: "ended", panes: [], pane: null });
    });
  const said = asideSaid(title, answer, forced), box = boxes.get(U);
  if (said.armed)
    asideArmed = { unit: U, until: performance.now() + CONFIRM_MS };
  note(said.note);
  if (box && said.over)
    tell(box, said.over.text, said.over.refused, said.armed ? CONFIRM_MS : undefined);
}
var PUT_BACK_MS = 8000;
var leaving = new Map;
function setListed(U, listed) {
  const { title } = unit(U);
  if (asideArmed?.unit === U) {
    asideArmed = null;
    const box = boxes.get(U);
    if (box)
      tell(box, "left running; ctrl+alt+d brings it back");
  }
  clearTimeout(leaving.get(U));
  leaving.delete(U);
  if (!listed)
    leaving.set(U, setTimeout(() => {
      leaving.delete(U);
      render();
    }, PUT_BACK_MS));
  local((s) => {
    const u = s.units.find((x) => x.unit === U);
    if (u)
      u.unlisted = !listed;
  }, listed ? "relist" : "unlist", { unit: U });
  render();
  note(listed ? `${title} back on the list` : `${title} taken off the list; the search still finds it`);
}
function doPin({ note: said, posts = [], change }) {
  posts.forEach(({ what, ...body }, i) => local(i ? () => {} : (s) => change(s.units), what, body));
  if (posts.length)
    apply();
  note(said);
}
var pinning = false;
function armPin() {
  if (!current)
    return note("you are in no orchestrator");
  pinning = true;
  note(`pin ${unit(current)?.title ?? current} to: ctrl+alt+1…5; ctrl+alt+0 unpins`);
}
var pinKey2 = (n) => doPin(pinKey(state.units, current, n, now()));
function toggleBoard() {
  handed2 = null;
  if (over !== "board" && !boardOf())
    return note(current ? `${unit(current)?.title ?? current} is in no tracker, so it has no board` : "no orchestrator here has a board");
  showOver(over === "board" ? "" : "board");
}
var toggleLandscape = () => phone() ? openOnPhone(current, LANDSCAPE, "landscape") : showOver(over === "landscape" ? "" : "landscape");
function showOver(what, focus = true) {
  if (what && !over)
    boardRect = BOARD_WHOLE;
  over = what;
  localStorage.setItem("hub:over", over);
  boardScrolled = null;
  apply();
  const top = floats2();
  if (focus && top)
    ws.focus(top.id);
}
var BOARD_MARKS = ".ticket[data-hub-unit] > summary { box-shadow: inset 3px 0 0 var(--accent, green); }";
var boardScrolled = null;
function markBoard() {
  const url = boardOf();
  const doc = url && ws.view(boardId(url))?.element.querySelector("iframe")?.contentDocument;
  if (!doc || doc.readyState !== "complete" || new URL(doc.URL).pathname !== new URL(url, location.href).pathname)
    return;
  if (!doc.getElementById("hub-board-marks"))
    doc.head.append(Object.assign(doc.createElement("style"), { id: "hub-board-marks", textContent: BOARD_MARKS }));
  const u = boardUnit(), slugs = new Set(u?.worked_on ?? []);
  const rows = [...doc.querySelectorAll("details.ticket[data-slug]")].filter((r) => slugs.has(r.dataset.slug));
  for (const r of doc.querySelectorAll("details.ticket[data-hub-unit]"))
    if (!rows.includes(r))
      r.removeAttribute("data-hub-unit");
  for (const r of rows)
    r.setAttribute("data-hub-unit", u.unit);
  const at = `${u?.unit}|${url}`;
  if (boardScrolled === at)
    return;
  boardScrolled = at;
  const first = rows.find((r) => r.getClientRects().length) ?? rows[0];
  if (!first)
    return;
  for (let d = first.parentElement;d; d = d.parentElement)
    if (d.tagName === "DETAILS")
      d.open = true;
  first.scrollIntoView({ block: "start" });
}
var ownOpens = new Map;
function userOpen(a, U) {
  if (a.tab)
    return openAsTab(a.url);
  U = U ?? current ?? unit(a.group)?.unit ?? numbered()[0]?.unit ?? "loose";
  const id = viewOf(U, a.mid ?? a.id);
  ownOpens.set(id, local((s, at) => {
    const m = s.members.find((x) => x.id === id);
    if (m)
      Object.assign(m, { closed: false, at, by: "user" });
    else
      s.members.push({ id, mid: a.mid ?? a.id, url: a.url, group: U, ticket: a.ticket, kind: a.kind, lane: a.lane, title: a.title, first: at, at, by: "user", closed: false });
  }, "open", { unit: U, target: a.url, title: a.title, by: "user" }));
  apply({ select: id });
  if (U !== current)
    frameUnit(U);
  ws.focus(id);
}
var refuses2 = (href) => refuses(state.units, href, location.href);
var tabbedAt = new Map;
function openAsTab(url) {
  const href = new URL(url, location.href).href;
  tabbedAt.set(href, now());
  return window.open(href, "_blank");
}
function route(href, U, win = window, el = null) {
  if (!/^(https?|file):/.test(href))
    return window.open(href, "_blank");
  if (refuses2(href))
    return openAsTab(href);
  const within = within3(net(), href, U);
  if (within && "waiting" in within)
    return openQueue();
  if (over === "landscape" && framed.get(win.frameElement)?.params.kind === over)
    showOver("");
  if (within && "go" in within)
    return frameUnit(within.go);
  const { host, target } = targetOf(net(), href, U);
  const from = current, askedAt = now();
  inTurn(host, () => ask(host, `${base2(host)}/api/open`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...hostOf2(U) === host && { unit: keyOf(U) }, target, by: "user", ...phone() && { aside: true } })
  }).then((r) => r.json()).then((r) => r.host ? { ...r, unit: keyIn2(r.host, r.unit) } : hosted2(host, r)).then((r) => {
    if (r.unit && r.id && (r.action === "reopened" || r.action === "added")) {
      for (const p of overtakenClose(pending, r.unit, r.id))
        pending.delete(p);
      keepChange(r.unit, r.at, (s) => {
        const m = s.members.find((x) => x.group === r.unit && x.mid === r.id);
        if (m)
          m.closed = false;
      });
    }
    const does = opened(r, U, phone());
    if (!does)
      return;
    if ("board" in does)
      return openBoard(does.board, U);
    if ("go" in does) {
      const when = follows(!!unit(does.go), from, current);
      if (!when)
        return;
      if (when === "now")
        return frameUnit(does.go);
      if (!waitForUnit(does.go, { at: r.at ?? askedAt, frame: true, from })) {
        note(`session ${keyOf(does.go).slice(0, 8)} opens once the hub has read it`);
        refresh([], hostOf2(does.go));
      }
      return;
    }
    if ("copy" in does)
      return copy(does.copy, win, el);
    if ("note" in does)
      return note(does.note);
    if ("over" in does)
      return refresh([does.of], hostOf2(does.of)).then(() => {
        const m = state.members.find((x) => x.group === does.of && x.mid === does.over);
        openOnPhone(does.of, m?.url ?? under3(host, target), m ? titleOf(m) : target);
      });
    if (!openAsTab(href))
      note(`${href} refuses to be framed, and the browser held back its tab; click it again`);
  }, () => note("the hub is down; the link is not opened")).catch((e) => note(`the link's page could not be shown (${e})`)));
}
function copy(text, win = window, el = null, what = text) {
  win.navigator.clipboard.writeText(text).then(() => {
    note(`copied ${what}`);
    if (el?.isConnected)
      copiedAt(el);
  }, (e) => note(`could not copy ${what} (${e.message})`));
}
var COPIED_STYLE = `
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
function openBoard(url, U, focus = true) {
  if (phone())
    return focus ? openOnPhone(U, url, "board") : render();
  handed2 = { url, unit: U };
  showOver("board", focus);
}
var tabUrl = (href, host) => inTab(net(), href, host);
var openInTab = (url, host = home) => url.startsWith("data:") ? fetch(url).then((r) => r.blob()).then((b) => window.open(URL.createObjectURL(b), "_blank")) : window.open(tabUrl(new URL(url, location.href).href, host), "_blank");
function openFocusedInTab() {
  const view = focusedPage();
  if (!view)
    return note("focus a page first (click it, or ctrl+alt+h/l)");
  openInTab(view.params.url);
}
var focusedPage = () => sessionHasKeyboard() ? sessionPages.get(current) ?? null : bare2() || atHome() ? null : ws.view(ws.getSnapshot().focusedView ?? "");
function toggleKeys() {
  if (!$("keys").open) {
    $("framed-keys").replaceChildren(...framedKeys());
    const cost = read.agent_hours?.cost;
    $("keys-more").replaceChildren(...cost ? [mount(dollarsExplained(cost))] : []);
  }
  $("keys").open = !$("keys").open;
}
var framedKeys = () => pageKeys(focusedPage()?.element.querySelector("iframe")?.contentDocument?.getElementById("page-keys")?.textContent).map((k) => mount(k));
$("framed-keys").before(...keyCard().map((k) => mount(k)));
var KEY_ACTS = {
  armPin,
  enterSections,
  toggleViewPanel,
  startSearch,
  nextUnit: () => stepUnit(1),
  previousUnit: () => stepUnit(-1),
  nextNewUnit,
  toggleAside,
  toggleListed,
  paneLeft: () => focusPane(-1),
  paneRight: () => focusPane(1),
  toggleSession,
  toggleQuestions,
  toNewestTurn,
  focusBox,
  jump: () => paneKey(jumpTo),
  closePanes: () => paneKey(closePanes),
  toggleMaximize: () => toggleMaximize(),
  previousTab: () => cycleTab(-1),
  nextTab: () => cycleTab(1),
  limits() {
    $("limits").focus();
    showLimits();
  },
  scheme() {
    if (SIDES.rail.classList.contains("folded"))
      toggleRail();
    $("scheme").click();
  },
  closeFocused,
  restoreLast,
  openFocusedInTab,
  turnHours,
  toggleQueue: () => toggleQueue(),
  openStarter: () => openStarter(),
  toggleProfiles,
  toggleBoard,
  toggleLandscape,
  toggleRail: () => toggleRail()
};
var acted = 0;
addEventListener("pointerdown", () => acted++, true);
var touchedAt = performance.now();
var reloadTimer;
var hearTouches = (win) => ["keydown", "pointerdown", "wheel"].forEach((type) => win.addEventListener(type, () => {
  touchedAt = performance.now();
}, { capture: true, passive: true }));
hearTouches(window);
function onKey(e) {
  acted++;
  document.body.classList.toggle("keys-held", e.ctrlKey && e.altKey);
  if (e.repeat && e.key === "Enter" && e.target.closest?.(e.view === window ? "button, a.nav" : ".hub-place button"))
    e.preventDefault();
  const { does, unlooks, ...then } = pressed(e, pinning);
  pinning = then.pinning;
  if (unlooks)
    unlook();
  if (!does)
    return false;
  if ("act" in does)
    KEY_ACTS[does.act]();
  else if ("zoom" in does)
    zoomFocused(does.zoom);
  else if ("pin" in does)
    pinKey2(does.pin);
  else if ("home" in does)
    goHome();
  else if ("card" in does)
    toggleKeys();
  else if ("unit" in does) {
    const to = numberedAs(state.units, does.unit);
    "go" in to ? frameUnit(to.go) : note(to.note);
  }
  e.preventDefault();
  e.stopPropagation();
  return true;
}
document.addEventListener("keydown", onKey, true);
var keysHeld = (e) => document.body.classList.toggle("keys-held", e.ctrlKey && e.altKey);
document.addEventListener("keyup", keysHeld, true);
document.addEventListener("mousemove", keysHeld, true);
addEventListener("blur", () => document.body.classList.remove("keys-held"));
var panelsOnScreen = () => {
  const app = $("app").getBoundingClientRect();
  return [...document.querySelectorAll('[data-trellis-part="panel"]')].map((el) => ({ id: el.dataset.panel, r: el.getBoundingClientRect() })).filter(({ r }) => r.width > 40 && r.height > 40 && r.right > app.left + 4 && r.left < app.right - 4 && r.bottom > app.top + 4 && r.top < app.bottom - 4);
};
function close(id) {
  const view = ws.view(id);
  if (!view)
    return;
  if (view.params.kind === over)
    return showOver("");
  const el = document.querySelector(`[data-trellis-part="panel"][data-panel="${CSS.escape(view.panelId)}"]`);
  const r = el?.getBoundingClientRect();
  const member = state.members.find((x) => x.id === id);
  if (member)
    local((s, at) => {
      const m = s.members.find((x) => x.id === id);
      if (m)
        Object.assign(m, { closed: true, closed_at: at });
    }, "close", { unit: member.group, id: member.mid });
  apply();
  const U = view.params.group;
  const near = r && nearestTo(r, panelsOnScreen().filter((x) => unitAt3(x.id) === U));
  if (near)
    ws.focus(near);
  else if (U === current)
    focusIn(U);
  note(`minimized ${view.title}`);
}
function closeFocused() {
  if (sessionHasKeyboard())
    return note("the session page is no tab; ctrl+alt+s folds its sidebar away");
  const view = focusedPage();
  if (!view)
    return note("focus a page first (click it, or ctrl+alt+h/l)");
  close(view.id);
}
function restoreLast() {
  const u = unit(current);
  if (!u)
    return note("go into an orchestrator first (ctrl+alt+1…9)");
  const last = minimizedLast(state.members, u.unit, (url) => tabbedAt.get(new URL(url, location.href).href));
  if (!last)
    return note(`nothing minimized in ${u.title}`);
  userOpen(last, u.unit);
}
var maximized = null;
function toggleMaximize(clicked = null) {
  if (maximized)
    return restore();
  if (!clicked && sessionHasKeyboard())
    maximized = { kind: "session" };
  else {
    const id = clicked ?? ws.getSnapshot().focusedPanel;
    if (!id || bare2() || atHome())
      return note("focus a panel first (click it, or ctrl+alt+h/l)");
    if (clicked)
      ws.focus(id);
    ws.navigation.frame([id]);
    maximized = { kind: "panel", framed: ws.navigation.framed };
  }
  document.body.classList.add(`max-${maximized.kind}`);
}
function restore(reframe = true) {
  if (!maximized)
    return;
  const was = maximized;
  maximized = null;
  document.body.classList.remove("max-panel", "max-session");
  if (was.kind === "panel" && reframe)
    frameCurrent();
}
var leftMaximized = () => maximized?.kind === "panel" && ws.navigation.framed !== maximized.framed;
function labelTabs() {
  for (const { view, icon } of ws.surfaces()) {
    icon.innerHTML = "";
    const key = floatKey(view.params.kind);
    if (key)
      icon.append(Object.assign(document.createElement("span"), { className: "tabkey", textContent: key }));
  }
}
function cycleTab(step) {
  if (bare2() || atHome())
    return;
  const to = tabBeside(ws.getDocument(), ws.getSnapshot().focusedPanel, step);
  if (to)
    ws.focus(to);
}
var zooms = JSON.parse(localStorage.getItem("wc:zoom") || "{}");
function applyZoom(view) {
  const z = phone() ? 1 : view.params.kind === "session" ? sideZooms.session : zooms[view.params.url] ?? 1;
  try {
    view.element.querySelector("iframe").contentDocument.documentElement.style.zoom = z === 1 ? "" : String(z);
  } catch {}
  view.setBadge(z === 1 ? null : percent(z));
}
function zoomFocused(step) {
  if (looking)
    return looking.zoom.step(step);
  if (sessionHasKeyboard())
    return zoomSide("session", step);
  if (SIDES.rail.contains(document.activeElement))
    return zoomSide("rail", step);
  const view = focusedPage();
  if (!view)
    return note("focus a page first (click it, or ctrl+alt+h/l)");
  if (figures.has(view.id))
    return figures.get(view.id).step(step);
  const z = stepped2(zooms[view.params.url] ?? 1, step);
  if (z === 1)
    delete zooms[view.params.url];
  else
    zooms[view.params.url] = z;
  localStorage.setItem("wc:zoom", JSON.stringify(zooms));
  applyZoom(view);
}
var QUIET_SCROLLBARS = `@supports selector(::-webkit-scrollbar) {
  * { scrollbar-color: auto !important; }
  ::-webkit-scrollbar { width: 11px; height: 11px; background: none; }
  ::-webkit-scrollbar-track, ::-webkit-scrollbar-corner { background: none; }
  ::-webkit-scrollbar-button { display: none; }
  ::-webkit-scrollbar-thumb { min-height: 2.5rem; min-width: 2.5rem; border: 3px solid transparent; border-radius: 99px; background: color-mix(in srgb, currentColor 28%, transparent) content-box; }
  ::-webkit-scrollbar-thumb:is(:hover, :active) { border-width: 2px; background-color: color-mix(in srgb, currentColor 55%, transparent); }
}`;
function wire(iframe, view) {
  let doc;
  try {
    doc = iframe.contentDocument;
  } catch {
    return;
  }
  if (!doc)
    return;
  const style = doc.createElement("style");
  style.textContent = `${QUIET_SCROLLBARS} ${INLINE_CODE} { cursor: pointer; border-radius: 3px; outline: 1px solid transparent;` + ` transition: outline-color 150ms; } ${INLINE_CODE}:hover { outline-color: color-mix(in srgb, currentColor 35%, transparent); }`;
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
    drawPhone();
  }
  if (view.params.kind === "board")
    markBoard();
  catchLinks(iframe.contentWindow, view);
  iframe.contentWindow.addEventListener("focus", () => claim(view));
  wireKeys(iframe, view);
}
var claim = (view) => view.id && ws.getSnapshot().focusedView !== view.id && ws.focus(view.id);
var keyed = new WeakSet;
var gestured = new WeakMap;
var GESTURE_MS = 1000;
function wireKeys(iframe, view) {
  let doc;
  try {
    doc = iframe.contentDocument;
  } catch {
    return;
  }
  if (!doc || keyed.has(doc))
    return;
  keyed.add(doc);
  if (!blank(iframe))
    doc.addEventListener("DOMContentLoaded", () => shownOnceDrawn(iframe));
  for (const type of ["keydown", "pointerdown"])
    doc.addEventListener(type, (e) => {
      if (e.isTrusted)
        gestured.set(doc, Date.now());
    }, true);
  doc.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.altKey && (!current || view.params.group === current))
      claim(view);
    if (onKey(e))
      return;
    if (!(e.ctrlKey && e.altKey))
      return;
    e.preventDefault();
    iframe.dispatchEvent(new KeyboardEvent("keydown", {
      key: e.key,
      code: e.code,
      ctrlKey: e.ctrlKey,
      altKey: e.altKey,
      shiftKey: e.shiftKey,
      metaKey: e.metaKey,
      bubbles: true
    }));
  }, true);
  doc.addEventListener("keyup", keysHeld, true);
  doc.addEventListener("pointerup", released, true);
  if (HOLDS)
    iframe.contentWindow.navigation.addEventListener("navigate", (e) => {
      if (e.navigationType !== "reload" || e.defaultPrevented || reloading.has(iframe) || !uncovered(iframe))
        return;
      e.preventDefault();
      reloadHeld(iframe);
    });
}
var HOLDS = "startViewTransition" in document && "navigation" in window;
var HOLDS_TAB = "onpagereveal" in window;
var painted = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
var undrawn = (iframe, url) => {
  if (new URL(url, location.href).origin !== location.origin)
    return;
  iframe.classList.add("undrawn");
  iframe.addEventListener("load", () => blank(iframe) || shownOnceDrawn(iframe));
};
var shownOnceDrawn = (iframe) => painted().then(() => {
  iframe.classList.remove("undrawn");
  tabDrawn();
});
var partInSight = (el) => {
  const r = el.getBoundingClientRect(), part = [Math.max(r.left, 0), Math.max(r.top, 0), Math.min(r.right, innerWidth), Math.min(r.bottom, innerHeight)];
  return !document.hidden && el.checkVisibility({ visibilityProperty: true }) && part[0] < part[2] && part[1] < part[3] ? part : null;
};
var uncovered = (iframe) => {
  const part = partInSight(iframe), along = (from, to) => [0.05, 0.5, 0.95].map((share) => from + share * (to - from));
  return !!part && along(part[0], part[2]).every((x) => along(part[1], part[3]).every((y) => document.elementFromPoint(x, y) === iframe));
};
var reloading = new Set;
var holding = Promise.resolve();
function reloadHeld(iframe) {
  holding = holding.then(async () => {
    const held = document.startViewTransition();
    await held.ready.catch(() => {});
    if (!iframe.isConnected)
      return held.skipTransition();
    if (waitsToReload(iframe))
      return held.skipTransition();
    const r = iframe.getBoundingClientRect();
    document.documentElement.style.setProperty("--held", `inset(${r.top}px ${innerWidth - r.right}px ${innerHeight - r.bottom}px ${r.left}px)`);
    document.documentElement.style.setProperty("--held-for", "1.5s");
    const load = new Promise((done) => iframe.addEventListener("load", done, { once: true }));
    reloading.add(iframe);
    iframe.contentWindow.location.reload();
    await Promise.race([load.then(painted), held.finished]);
    reloading.delete(iframe);
    held.skipTransition();
  }).catch(() => {});
}
function tabDrawn() {
  if (!window.tabHeld || !begun && !starting() || [...loading.keys(), ...document.querySelectorAll("iframe.undrawn")].some(partInSight))
    return;
  const held = window.tabHeld;
  window.tabHeld = null;
  painted().then(() => held.skipTransition());
}
var framed = new WeakMap;
window.wcCatch = (win) => {
  let el = win.frameElement;
  while (el && el.ownerDocument !== document)
    el = el.ownerDocument.defaultView.frameElement;
  if (framed.has(el))
    catchLinks(win, framed.get(el));
  if (framed.has(win.frameElement))
    wireKeys(win.frameElement, framed.get(win.frameElement));
};
var LINK = "a[*|href]";
function linkAt(target) {
  const a = target.closest?.(LINK);
  if (!a || typeof a.href === "string")
    return a;
  const link = Object.assign(a.ownerDocument.createElement("a"), { href: a.href.baseVal });
  if (a.hasAttribute("download"))
    link.setAttribute("download", "");
  return link;
}
var caught = new WeakSet;
function catchLinks(win, view) {
  const doc = win.document;
  if (caught.has(doc))
    return;
  caught.add(doc);
  hearTouches(win);
  const G = () => view.params.group;
  const here = () => win.location.href.split("#")[0];
  win.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.altKey)
      return;
    const a = linkAt(e.target), U = G() ?? current;
    const img = lookable2(e.target, a);
    if (img) {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey || e.shiftKey)
        openInTab(img.currentSrc, hostOf2(U));
      else
        look(img.currentSrc, img.alt, U, win);
      return;
    }
    if (!a)
      return copyCode(e, win);
    const does = onLink(location.href, { href: a.href, artefact: a.dataset?.artefact, download: a.hasAttribute("download") }, here(), e, phone() ? unit(U)?.pages : null);
    if (!does)
      return;
    e.preventDefault();
    if ("tab" in does)
      window.open(tabUrl(does.tab, hostOf2(U)), "_blank");
    else if ("over" in does)
      openOnPhone(U, does.over.url, pageTitle2(U, does.over));
    else
      route(does.route, U, win, e.target.closest(LINK));
  });
  doc.addEventListener("auxclick", (e) => {
    const a = linkAt(e.target);
    if (e.button !== 1 || !a)
      return;
    e.preventDefault();
    window.open(tabUrl(a.href, hostOf2(G() ?? current)), "_blank");
  }, true);
  const open2 = win.open.bind(win);
  win.open = (url, ...rest) => {
    const href = url ? new URL(url, here()).href : "";
    if (!/^(https?|file):/.test(href))
      return open2(url, ...rest);
    route(href, G() ?? current, win);
    return null;
  };
  if (doc.readyState === "loading")
    doc.addEventListener("DOMContentLoaded", () => markCopies(doc));
  else
    markCopies(doc);
  doc.addEventListener("pointerover", (e) => {
    const img = lookable2(e.target, linkAt(e.target));
    if (img)
      img.style.cursor = "zoom-in";
  });
}
var COPIES_STYLE = "a.hub-copies { color: inherit !important; text-decoration: none !important; cursor: pointer; }" + " a.hub-copies:hover { text-decoration: underline !important; }";
function markCopies(doc) {
  const host = hostIn2(doc.URL) ?? home;
  const links = [...doc.querySelectorAll("a[href]")].filter((a) => a.protocol === "file:" || a.origin === location.origin && toHost2(host, a.pathname).startsWith("/f/"));
  if (!links.length)
    return;
  alone("read", host, () => fetch(`${base2(host)}/api/copies`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ targets: [...new Set(links.map((a) => toHost2(host, a.href)))] })
  })).then((r) => r.json()).then(({ copies = [] }) => {
    const copied = new Set(copies);
    const marked = links.filter((a) => copied.has(toHost2(host, a.href)));
    if (!marked.length)
      return;
    marked.forEach((a) => a.classList.add("hub-copies"));
    const style = doc.createElement("style");
    style.textContent = COPIES_STYLE;
    doc.head?.append(style);
  }, () => {});
}
var INLINE_CODE = "code:not(pre code)";
function copyCode(e, win) {
  const code = e.target.closest?.("code");
  if (!code?.matches(INLINE_CODE) || e.ctrlKey || e.metaKey || e.shiftKey || !win.getSelection().isCollapsed)
    return;
  copy(code.textContent.trim(), win, code);
}
var FIGURE = /\.(svg|png|jpe?g|gif|webp|avif)$/i;
var isFigure = (url) => FIGURE.test(new URL(url, location.href).pathname);
var figures = new Map;
async function naturalSize(img, url) {
  const drawn = { w: img.naturalWidth, h: img.naturalHeight };
  if (!/\.svg$/i.test(new URL(url, location.href).pathname))
    return drawn;
  let svg;
  try {
    svg = new DOMParser().parseFromString(await (await fetch(url, { cache: "force-cache" })).text(), "image/svg+xml").documentElement;
  } catch {
    return drawn;
  }
  return sizeOf(drawn, { viewBox: svg.getAttribute("viewBox"), width: svg.getAttribute("width"), height: svg.getAttribute("height") });
}
function figure(element, view) {
  const pane = Object.assign(document.createElement("div"), { className: "pane" });
  const box = Object.assign(document.createElement("div"), { className: "figure" });
  const img = Object.assign(document.createElement("img"), { alt: view.title, draggable: false });
  unloaded.set(img, view);
  for (const end of ["load", "error"])
    img.addEventListener(end, () => loaded(img));
  box.append(img);
  img.addEventListener("error", () => {
    if (!unit(view.params.group)?.unreachable || box.querySelector(".unreachable"))
      return;
    box.append(Object.assign(document.createElement("iframe"), { className: "unreachable", src: view.params.url }));
  });
  img.addEventListener("load", () => box.querySelector(".unreachable")?.remove());
  pane.append(box);
  element.append(pane);
  figures.set(view.id, zoomable(box, img, view.params.url, (s) => view.setBadge(s ? percent(s) : null)));
  loadShown();
  const offGuard = view.guardClose(() => {
    close(view.id);
    return false;
  });
  return () => {
    offGuard();
    figures.delete(view.id);
    unloaded.delete(img);
    loaded(img);
    pane.remove();
  };
}
function zoomable(box, img, url, drawn) {
  let size = null, at = { s: 1, x: 0, y: 0 }, fitted2 = true;
  const draw = () => {
    Object.assign(img.style, { width: `${size.w * at.s}px`, height: `${size.h * at.s}px`, left: `${at.x}px`, top: `${at.y}px` });
    drawn(fitted2 ? null : at.s);
  };
  const fit = () => {
    if (!size || !box.clientWidth)
      return;
    at = fitted({ w: box.clientWidth, h: box.clientHeight }, size);
    fitted2 = true;
    draw();
  };
  const zoomTo = (next, cx = box.clientWidth / 2, cy = box.clientHeight / 2) => {
    if (!size)
      return;
    at = scaledAbout(at, next, cx, cy);
    fitted2 = false;
    draw();
  };
  img.addEventListener("load", async () => {
    size = await naturalSize(img, url);
    fit();
  });
  new ResizeObserver(() => fitted2 && fit()).observe(box);
  box.addEventListener("wheel", (e) => {
    e.preventDefault();
    e.stopPropagation();
    const r = box.getBoundingClientRect();
    zoomTo(at.s * Math.exp(-e.deltaY * (e.deltaMode === 1 ? 16 : 1) * 0.0015), e.clientX - r.left, e.clientY - r.top);
  }, { passive: false });
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0)
      return;
    const start = { px: e.clientX, py: e.clientY, ...at };
    box.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
    box.onpointermove = (m) => {
      at = { s: at.s, x: start.x + m.clientX - start.px, y: start.y + m.clientY - start.py };
      fitted2 = false;
      draw();
    };
    box.onlostpointercapture = () => {
      box.onpointermove = box.onlostpointercapture = null;
      box.classList.remove("dragging");
    };
  });
  box.addEventListener("dblclick", (e) => {
    const r = box.getBoundingClientRect();
    if (fitted2)
      zoomTo(1, e.clientX - r.left, e.clientY - r.top);
    else
      fit();
  });
  return {
    step: (n) => n === 0 ? fit() : zoomTo(at.s * (n > 0 ? 1.25 : 0.8)),
    scale: () => fitted2 ? null : at.s
  };
}
var looking = null;
var LOOK_KEYS = "esc or a click beside it closes · wheel zooms · drag pans · double-click 100% and back · p as a page · o as a browser tab";
function lookable2(img, link) {
  if (img?.tagName !== "IMG")
    return null;
  const { width, height } = img.getBoundingClientRect();
  return lookable({ src: img.currentSrc, width, height }, link && link.href) ? img : null;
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
  let down = null;
  el.addEventListener("pointerdown", (e) => {
    down = e.target === img ? null : { x: e.clientX, y: e.clientY };
  }, true);
  el.addEventListener("pointerup", (e) => {
    if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 4)
      unlook();
  }, true);
  el.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.altKey || e.metaKey)
      return;
    const does = lookKey(e.key, url);
    if (!does)
      return;
    if ("note" in does)
      note(does.note);
    else {
      unlook();
      if ("keep" in does)
        route(new URL(url, location.href).href, U);
      if ("tab" in does)
        openInTab(url, hostOf2(U));
    }
    e.preventDefault();
  });
  el.focus();
}
function unlook() {
  if (!looking)
    return;
  const { el, from } = looking;
  looking = null;
  el.remove();
  from?.focus();
}
var unloaded = new Map;
var loading = new Map;
var idling = false;
var whenIdle = window.requestIdleCallback ? (f) => requestIdleCallback(f, { timeout: 1000 }) : (f) => setTimeout(f);
function loadFrame(frame) {
  const view = unloaded.get(frame);
  unloaded.delete(frame);
  loadIn(frame, view);
}
var PAGE_WAIT = 1000;
var inLane = new Map;
function loadIn(frame, view) {
  loading.set(frame, view);
  const host = peerOf(view.params.group);
  const shown = view.params.kind !== "session" && view.params.group === current;
  alone("page", host, () => {
    if (!loading.has(frame))
      return;
    if (host && shown && view.params.group !== current) {
      loading.delete(frame);
      unloaded.set(frame, view);
      return loadShown();
    }
    frame.src = view.params.url;
    if (!host)
      return;
    return new Promise((done) => {
      const leave = () => {
        if (!inLane.delete(frame))
          return;
        done();
        if (loading.delete(frame))
          loadShown();
      };
      const entry = { host, leave, waited: false, before: peerHeard.get(host) ?? 0 };
      inLane.set(frame, entry);
      setTimeout(() => {
        if (!inLane.has(frame))
          return;
        if ((peerHeard.get(host) ?? 0) > entry.before)
          return leave();
        entry.waited = true;
        refresh([], host);
      }, PAGE_WAIT);
    });
  });
}
function loadShown() {
  if (phone())
    return;
  for (const [frame, view] of unloaded)
    if (!view.params.group || view.params.group === current)
      loadFrame(frame);
  const of = (frame) => {
    const { group } = (unloaded.get(frame) ?? loading.get(frame)).params;
    return { peer: peerOf(group), unreachable: !!unit(group)?.unreachable };
  };
  const next = () => phone() ? null : nextToLoad([...unloaded.keys()], [...loading.keys()], of);
  if (idling || !next())
    return;
  idling = true;
  whenIdle(() => {
    idling = false;
    const frame = next();
    if (frame) {
      loadFrame(frame);
      loadShown();
    }
  });
}
function loaded(frame) {
  inLane.get(frame)?.leave();
  inLane.delete(frame);
  if (loading.delete(frame))
    loadShown();
  tabDrawn();
}
var blank = (iframe) => {
  try {
    return iframe.contentDocument?.URL === "about:blank";
  } catch {
    return false;
  }
};
function frame(element, view, { onClose } = {}) {
  const pane = document.createElement("div");
  pane.className = "pane";
  const iframe = document.createElement("iframe");
  undrawn(iframe, view.params.url);
  unloaded.set(iframe, view);
  framed.set(iframe, view);
  iframe.addEventListener("load", () => {
    wire(iframe, view);
    if (!blank(iframe))
      loaded(iframe);
  });
  pane.append(iframe);
  element.append(pane);
  wireKeys(iframe, view);
  loadShown();
  const offGuard = view.guardClose(onClose ?? (() => {
    close(view.id);
    return false;
  }));
  return () => {
    offGuard();
    unloaded.delete(iframe);
    loaded(iframe);
    pane.remove();
  };
}
var tabMenu = (view) => [{ id: "tab", label: "Open in a browser tab", shortcut: "Ctrl+Alt+O", run: () => openInTab(view.params.url) }];
var types = {
  page: {
    title: (v) => v.title,
    minSize: { width: 720, height: 480 },
    menu: tabMenu,
    mount: (el, view) => isFigure(view.params.url) ? figure(el, view) : frame(el, view)
  },
  diff: { title: (v) => v.title, minSize: { width: 1180, height: 640 }, menu: tabMenu, mount: (el, view) => frame(el, view) },
  ...Object.fromEntries(["board", "landscape"].map((title) => [title, {
    title,
    minSize: { width: 900, height: 560 },
    menu: tabMenu,
    mount: (el, view) => frame(el, view, { onClose: () => {
      showOver("");
      return false;
    } })
  }]))
};
var pressing = null;
var railDue = false;
$("rail").addEventListener("pointerdown", (e) => {
  pressing = e.button <= 1 ? { by: "pointer" } : null;
}, true);
$("rail").addEventListener("keydown", (e) => {
  if (e.key === " " && e.target.closest("button"))
    pressing = { by: "key" };
}, true);
addEventListener("click", () => {
  pressing = null;
}, true);
var released = () => {
  const press = pressing;
  if (press)
    setTimeout(() => {
      if (pressing && pressing !== press)
        return;
      pressing = null;
      if (railDue)
        render();
    });
};
for (const type of ["pointerup", "pointercancel"])
  addEventListener(type, released);
addEventListener("blur", () => pressing?.by === "pointer" && document.hasFocus() || released());
addEventListener("keyup", (e) => e.key === " " && released(), true);
addEventListener("pointermove", (e) => e.buttons & 5 || pressing?.by === "key" || released(), true);
var staleSince = new Map;
var staleTimer = null;
function drawStale() {
  if (staleTimer !== null)
    clearTimeout(staleTimer);
  staleTimer = null;
  const { lines, nextMs, tracked } = staleHosts(read.hosts ?? [], staleSince, now());
  staleSince = tracked;
  const said = lines.join(`
`);
  if ($("stale-hosts").textContent !== said)
    $("stale-hosts").textContent = said;
  if (Number.isFinite(nextMs))
    staleTimer = setTimeout(drawStale, nextMs);
}
function render() {
  if (rebuilding)
    return;
  drawConn();
  if (!ws)
    return;
  railDue = !!pressing;
  if (!pressing) {
    drawUsage();
    const said = jobsUnread(read.units);
    if ($("jobs-unread").textContent !== said)
      $("jobs-unread").textContent = said;
    drawStale();
    landStarts();
    const hits = found2();
    if (hits)
      listFound(hits);
    else
      listUnits();
    drawView();
  }
  drawPeek();
  $("home-entry").classList.toggle("current", !current);
  const board = boardOf(), marking = boardUnit();
  $("board").classList.toggle("current", over === "board" && !!board);
  $("landscape").classList.toggle("current", over === "landscape");
  $("board").hidden = !board && !unit(current);
  $("board").querySelector(".key").textContent = boardSays(!!board, marking);
  markBoard();
  drawSession();
  markSessionPages();
  for (const U of sessionPages.keys()) {
    showSent(U, undefined, false);
    showRuns(U);
    tellTurn(U);
    sessionTools(U);
  }
  drawTools();
  for (const [U, box] of boxes)
    showBox(box, unit(U));
  document.body.classList.toggle("bare", (bare2() || starting()) && !floats2());
  const t = now();
  if (queuedFor[0] !== state || queuedFor[1] !== read || queuedFor[2] !== Q.marking || t >= queuedUntil) {
    queuedFor = [state, read, Q.marking];
    queuedUntil = nextExpiry(read, Q.marking, t);
    queued = queueItems();
  }
  drawHome();
  drawQueue();
  if (starting() || bare2())
    $("bare").textContent = bareSays(starting() ? hostOf2(current) : null, unit(current));
  drawPhone();
}
var folded = new Set((() => {
  try {
    return JSON.parse(localStorage.getItem("hub:folded")) ?? [];
  } catch {
    return [];
  }
})());
var railNow = () => ({
  home,
  hosts: read.hosts ?? [],
  silent: silentHosts(),
  missed: read.killsMissed ?? [],
  units: state.units,
  current,
  view: railView,
  starts: [...starts2.values()],
  folded,
  endedUnfolded,
  leaving: new Set(leaving.keys()),
  arrived: new Map([...arrivals].map(([U, at]) => [U, performance.now() - at])),
  answering: answering(),
  moving: hostMoving.moving?.what ?? null,
  now: now()
});
var drawnRow = (row) => {
  const el = mount(row, onRail);
  tipped(el);
  return el;
};
var drawnRows = (rows) => rows.map(drawnRow);
$("rail").addEventListener("animationend", (e) => arrivals.delete(e.target.dataset?.unit));
function fold2(id) {
  if (!folded.delete(id))
    folded.add(id);
  localStorage.setItem("hub:folded", JSON.stringify([...folded]));
  render();
  foldOf(id)?.focus({ preventScroll: true });
}
var foldOf = (id) => document.querySelector(`#rail h2[data-section="${CSS.escape(id)}"] .fold`);
var RAIL_ACTS = {
  go: frameUnit,
  pick: (U) => goFromSearch(found2().find((u) => u.unit === U)),
  pin: (U) => doPin(toggled(state.units, U, now())),
  close: (U) => paneKey(closePanes, U),
  resume: (U) => paneKey(resumeIn, U),
  read: markRead,
  fork: (U) => paneKey(forkIn, U),
  back: (U) => doAside(broughtBack(unit(U))),
  list: (U, { listed: listed2 }) => doAside(listed(unit(U), listed2)),
  copy: (value, _, e) => copy(value, window, e.currentTarget),
  fold: fold2,
  ended: () => {
    endedUnfolded = !endedUnfolded;
    render();
  },
  again: (id) => startAgain(starts2.get(id)),
  dismiss: (id) => {
    starts2.delete(id);
    render();
    mayReloadTab();
  },
  move: ([from, to]) => moveHost(from, to)
};
function onRail(what, e) {
  if (e.currentTarget.closest("a") && (e.ctrlKey || e.metaKey || e.shiftKey))
    return;
  e.preventDefault();
  const [[act, on]] = Object.entries(what);
  if (["copy", "pin", "back", "list"].includes(act))
    e.stopPropagation();
  RAIL_ACTS[act](on, what, e);
}
var markNow = (u) => mount(mark(u, current));
var railDrawn = {};
function drawRailList(id, rows) {
  const prev = railDrawn[id] ?? [];
  const next = rows.map((row, i) => ({ key: rowKey(row, i), json: JSON.stringify(row) }));
  const plan = planList(prev, next);
  if ("changed" in plan) {
    if (!plan.changed.length)
      return false;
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
var lastRailUnits = null;
var lastRailRead = null;
var lastRailKey = "";
function listUnits() {
  const railKey = `${current ?? ""}\x00${endedUnfolded}\x00${hostMoving.moving?.what ?? ""}\x00${[...folded].join(",")}\x00${[...leaving.keys()].join(",")}\x00${[...late].join(",")}\x00${starts2.size}\x00${arrivals.size}\x00${Math.floor(now() / 30)}\x00${JSON.stringify(railView)}`;
  if (!starts2.size && !arrivals.size && state.units === lastRailUnits && read === lastRailRead && railKey === lastRailKey)
    return;
  lastRailUnits = state.units;
  lastRailRead = read;
  lastRailKey = railKey;
  const r = railNow(), focused = document.activeElement?.closest?.("#rail h2.section")?.dataset.section;
  const changed = [
    drawRailList("killed-units", killed(r)),
    drawRailList("units", listed2(r)),
    drawRailList("aside-units", besides(r)),
    drawRailList("host-moves", hostMoves(r))
  ].some(Boolean);
  $("rail").style.setProperty("--host-ch", `${Math.max(0, ...r.hosts.map((x) => x.host.length))}`);
  if (!changed)
    return;
  for (const el of document.querySelectorAll('#rail h2.section .fold[data-cap="e"]'))
    el.removeAttribute("data-cap");
  document.querySelector("#rail h2.section .fold")?.setAttribute("data-cap", "e");
  if (focused)
    foldOf(focused)?.focus({ preventScroll: true });
}
var peeked = null;
var peekTimer = null;
var railRow = (box) => box && `.unit${box.classList.contains("died") ? ".died" : ":not(.died)"}[data-unit="${CSS.escape(box.dataset.unit)}"]`;
function drawPeek() {
  const box = peeked && document.querySelector(`#rail ${peeked}`), u = box && unit(box.dataset.unit);
  if (!u || !box || phone())
    return $("peek").classList.remove("on");
  const p = $("peek");
  p.replaceChildren(...drawnRows(peek(u, current, peers.length > 0)));
  const rail = $("rail").getBoundingClientRect(), row = box.getBoundingClientRect();
  p.style.left = `${rail.right + 6}px`;
  p.style.top = `${Math.max(8, Math.min(row.top, innerHeight - p.offsetHeight - 8))}px`;
  p.classList.add("on");
}
function peekAt(row) {
  clearTimeout(peekTimer);
  if (row === peeked)
    return;
  if (!row) {
    peekTimer = setTimeout(() => {
      peeked = null;
      drawPeek();
    }, 150);
    return;
  }
  peekTimer = setTimeout(() => {
    peeked = row;
    drawPeek();
  }, peeked ? 0 : 500);
}
addEventListener("pointerdown", () => {
  pinning = false;
}, true);
function drawConn() {
  const peers = silentHosts(), dot = document.querySelector("#rail .conn");
  const { state: how, title } = connShown(peers);
  dot.dataset.peers = how;
  dot.title = title;
}
function tipped(root) {
  for (const el of [root, ...root.querySelectorAll("[title]")]) {
    if (!el.hasAttribute?.("title"))
      continue;
    el.dataset.tip = el.title;
    el.removeAttribute("title");
  }
}
var titled = new MutationObserver((changes) => {
  for (const c of changes)
    if (c.target.isConnected)
      tipped(c.target);
});
for (const host of [$("rail"), $("peek"), $("view-filter")]) {
  tipped(host);
  titled.observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
}
var tipTimer = null;
function tipAt(el) {
  const tip = $("tip");
  clearTimeout(tipTimer);
  if (el && tip.classList.contains("on") && el.dataset.tip === tip.textContent)
    return;
  tip.classList.remove("on");
  if (!el?.dataset.tip || phone())
    return;
  tipTimer = setTimeout(() => {
    if (!el.isConnected)
      return;
    tip.textContent = el.dataset.tip;
    tip.classList.add("on");
    const r = el.getBoundingClientRect(), { offsetWidth: w, offsetHeight: h } = tip;
    tip.style.left = `${Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2))}px`;
    tip.style.top = `${r.bottom + 6 + h > innerHeight ? r.top - 6 - h : r.bottom + 6}px`;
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
var viewOpen = localStorage.getItem("hub:view:open") === "1";
var viewFrom2 = null;
function toggleViewPanel() {
  if (viewOpen && !$("view").contains(document.activeElement))
    return enterView();
  viewOpen = !viewOpen;
  localStorage.setItem("hub:view:open", viewOpen ? "1" : "0");
  showFilters(false);
  drawView();
  if (viewOpen)
    enterView();
  else
    leaveView();
}
function enterView() {
  if (!$("view").contains(document.activeElement))
    viewFrom2 = document.activeElement;
  $("view").querySelector("button")?.focus();
}
function leaveView() {
  const back = viewFrom2;
  viewFrom2 = null;
  if ($("view").contains(document.activeElement) || $("view-filter").contains(document.activeElement))
    document.activeElement.blur();
  back?.focus?.();
}
var onView = (what) => what.filters ? showFilters(!filterShown()) : setView(what.view);
function drawView() {
  const button = $("view-button");
  button.classList.toggle("on", viewChanged(railView));
  button.setAttribute("aria-expanded", String(viewOpen));
  const panel = $("view");
  const focused = [panel, $("view-filter")].some((p) => p.contains(document.activeElement)) ? document.activeElement.dataset.pill : null;
  panel.hidden = !viewOpen;
  if (!viewOpen)
    return;
  panel.replaceChildren(mount(viewBar(state.units, railView), onView));
  if (filterShown())
    drawFilters();
  if (focused)
    document.querySelector(`#view [data-pill="${CSS.escape(focused)}"], #view-filter [data-pill="${CSS.escape(focused)}"]`)?.focus();
}
var filterShown = () => !$("view-filter").hidden;
function showFilters(open2) {
  $("view-filter").hidden = !open2;
  if (open2) {
    drawView();
    $("view-filter").querySelector("button")?.focus();
  } else if ($("view-filter").contains(document.activeElement))
    $("view").querySelector('[data-pill="filters"]')?.focus();
}
function drawFilters() {
  const list = $("view-filter");
  list.replaceChildren(...filterList(state.units, railView).map((c) => mount(c, onView)));
  const at = $("view").querySelector('[data-pill="filters"]').getBoundingClientRect();
  list.style.top = `${at.bottom + 4}px`;
  list.style.left = `${Math.max(6, at.left)}px`;
}
function viewKeys(e) {
  if (e.ctrlKey || e.altKey || e.metaKey)
    return;
  const inList = e.currentTarget === $("view-filter");
  const all = [...e.currentTarget.querySelectorAll("button")], at = all.indexOf(document.activeElement);
  const does = alongKey(e.key, all.map((b) => inList ? undefined : b.dataset.key), at);
  if (!does)
    return;
  if (does === "leave")
    inList ? showFilters(false) : leaveView();
  else {
    all[does.focus]?.focus();
    if (does.take)
      all[does.focus].click();
  }
  e.preventDefault();
  e.stopPropagation();
}
$("view").addEventListener("keydown", viewKeys);
$("view-filter").addEventListener("keydown", viewKeys);
document.addEventListener("pointerdown", (e) => {
  if (filterShown() && !e.target.closest("#view-filter, #view [data-pill=filters]"))
    showFilters(false);
}, true);
$("view-button").onclick = toggleViewPanel;
var sectionsFrom = null;
function enterSections() {
  const headings = [...document.querySelectorAll("#rail h2.section .fold")];
  if (!headings.length)
    return note("the rail has no section to fold");
  if (!$("rail").contains(document.activeElement))
    sectionsFrom = document.activeElement;
  const mine = document.querySelector(`#rail .unit[data-unit="${CSS.escape(current ?? "")}"]`);
  const before = mine && headings.filter((h) => h.compareDocumentPosition(mine) & Node.DOCUMENT_POSITION_FOLLOWING).pop();
  (before ?? headings[0]).focus();
}
$("rail").addEventListener("keydown", (e) => {
  if (!e.target.matches?.("h2.section .fold") || e.ctrlKey || e.altKey || e.metaKey)
    return;
  const headings = [...document.querySelectorAll("#rail h2.section .fold")], at = headings.indexOf(e.target);
  const step = { ArrowUp: -1, k: -1, ArrowDown: 1, j: 1 }[e.key];
  if (step)
    headings[(at + step + headings.length) % headings.length].focus();
  else if (e.key === "Escape") {
    e.target.blur();
    sectionsFrom?.focus?.();
    sectionsFrom = null;
  } else
    return;
  e.preventDefault();
  e.stopPropagation();
});
var homeProject = localStorage.getItem("hub:home:project");
var homeWhole = false;
var numbersOpen = false;
var atHome = () => !current && !floats2();
function goHome() {
  if (over)
    showOver("");
  enter(null);
  if (phone())
    showScreen("rail");
  if ($("work").contains(document.activeElement))
    document.activeElement.blur();
}
var homeDrawn = "";
var reading = (el) => el.outerHTML.replace(/(data-at="[^"]*">)[^<]*/g, "$1");
var homeNow = () => ({
  units: state.units,
  picked: homeProject,
  whole: homeWhole,
  numbers: numbersOpen,
  queue: { all: queued, read, project: Q.project },
  reports,
  hours: hoursNow(),
  silent: silentHosts().map((x) => x.host),
  names: read.accounts ?? {},
  targets,
  now: now()
});
function drawHome() {
  document.body.classList.toggle("at-home", atHome());
  if (!atHome() || phone())
    return;
  readReports();
  const view = homeView(homeNow()), shown = homeShown(view);
  if (shown === homeDrawn)
    return;
  homeDrawn = shown;
  const page = mount(view, onHome), focus = $("home").contains(document.activeElement) ? document.activeElement : null;
  const inQueue = queueRoot.contains(focus), on = focus && !inQueue ? reading(focus) : null;
  page.querySelector(".queue-slot")?.replaceWith(queueRoot);
  page.querySelector(".numbers")?.addEventListener("toggle", (e) => numbersOpen = e.target.open);
  $("home").replaceChildren(page);
  if (inQueue && queueRoot.isConnected)
    focus.focus();
  if (on)
    [...page.querySelectorAll("button, a")].find((e) => reading(e) === on)?.focus({ preventScroll: true });
}
function onHome(what, e) {
  if ("go" in what)
    return frameUnit(what.go);
  if ("start" in what)
    return openStarter(what.start);
  if ("board" in what)
    return openBoard(what.board, what.of);
  if ("look" in what)
    return seen(what.look);
  if ("pick" in what) {
    homeProject = what.pick;
    homeWhole = false;
    localStorage.setItem("hub:home:project", what.pick);
  } else if ("whole" in what)
    homeWhole = what.whole;
  else
    return onHours(what, e);
  render();
}
var reports = null;
var reportsRead = 0;
function readReports() {
  if (Date.now() - reportsRead < 60000)
    return;
  reportsRead = Date.now();
  hubFetch("/api/reports").then((r) => r.ok ? r.json() : null).then((d) => {
    if (d) {
      reports = d;
      render();
    }
  }, () => {});
}
async function seen(job) {
  const answer = await post(home, "/api/look", { job });
  if (answer.ok) {
    reports = answer;
    reportsRead = Date.now();
    render();
  }
}
var Q = {
  view: localStorage.getItem("hub:queue:view") === "plan" ? "plan" : "next",
  project: "",
  sel: null,
  open: false,
  raised: false,
  last: null,
  sent: new Map,
  failed: new Map,
  drafts: new Map,
  fields: new Map,
  asked: null,
  marking: new Map,
  unfolded: new Set,
  later: null
};
var queued = [];
var queuedFor = [null, null, null];
var queuedUntil = Infinity;
var queueItems = () => items(state.units, read, Q.marking, now());
var queueNow = () => ({ all: queued, read, view: Q.view, project: Q.project, hand: Q.sel, asked: Q.asked, later: Q.later, unfolded: Q.unfolded, sent: Q.sent, failed: Q.failed, current, now: now(), url: tabUrl });
var itemOf = (id) => queued.find((i) => i.id === id);
async function actOn(i, act, more = {}) {
  const sent = { mark: marked(i, Q.marking.get(i.id)?.mark ?? read.queue[i.id], act, more, now()), answered: null };
  Q.marking = new Map(Q.marking).set(i.id, sent);
  Q.failed.delete(i.id);
  if (Q.later?.id === i.id)
    Q.later = null;
  drawQueue(true);
  const a = await inTurn(i.host, () => post(i.host, "/api/queue", { id: i.local, sig: i.sig, act, ...more }));
  if (a.ok)
    read.queue = answered(read.queue, i.host, a.queue);
  else if (Q.marking.get(i.id) === sent) {
    Q.sel = i.id;
    Q.failed.set(i.id, refusedWords(act, a.error));
    note(Q.failed.get(i.id));
  }
  Q.marking = settled(Q.marking, i.id, sent, a.ok ? { mark: a.queue[i.local] ?? {}, answered: performance.now() } : null);
  drawQueue(true);
  return a.ok;
}
var putAway = (act) => (i, _, root) => {
  advance(i, root);
  Q.last = i.id;
  actOn(i, act);
};
async function finish(i, _, root) {
  const typed = Q.drafts.get(i.id) ?? "", word = wordOf(i, typed);
  advance(i, root);
  Q.last = i.id;
  if (await actOn(i, "done", word ? { word } : {}) && (Q.drafts.get(i.id) ?? "") === typed)
    Q.drafts.delete(i.id);
  mayReloadTab();
}
async function sendTo(i, words) {
  const text = words.trim();
  if (!text)
    return false;
  Q.failed.delete(i.id);
  const a = await post(i.host, "/api/type", { unit: i.u.unit, text });
  if (a.ok) {
    Q.sent.set(i.id, { at: now(), text });
    if (Q.drafts.get(i.id)?.trim() === text)
      Q.drafts.delete(i.id);
  } else
    Q.failed.set(i.id, `not sent: ${a.error}`);
  drawQueue(true);
  mayReloadTab();
  return a.ok;
}
function fieldOf(i) {
  if (Q.fields.has(i.id))
    return Q.fields.get(i.id);
  const field = Object.assign(document.createElement("textarea"), {
    className: "q-field",
    rows: 2,
    spellcheck: true,
    placeholder: i.kind === "question" ? i.options?.length ? "a letter picks an option, or your own words" : "your answer" : i.tracked ? "your word on it" : "how it went"
  });
  field.addEventListener("input", () => Q.drafts.set(i.id, field.value));
  field.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      e.stopPropagation();
      const does = !e.repeat && itemOf(i.id) && entered(itemOf(i.id));
      if (does)
        onQueue(does, e);
    }
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      field.closest("[data-keys]")?.focus();
    }
  });
  const said = Object.assign(document.createElement("p"), { className: "q-said", role: "status", hidden: true });
  const attach = (files) => saveInto(field, i.host, keyOf(i.u.unit), files, (text, refused = false) => {
    said.textContent = text;
    said.hidden = false;
    said.classList.toggle("bad", refused);
  });
  if (i.u)
    takesFiles(field, attach);
  const picker = Object.assign(document.createElement("input"), { type: "file", multiple: true, hidden: true, onchange: () => {
    if (picker.files.length)
      attach([...picker.files]);
    picker.value = "";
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
function openLater(i) {
  const input = Object.assign(document.createElement("input"), { type: "datetime-local", className: "q-field q-when", ariaLabel: "any other time" });
  input.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== "Escape")
      return;
    e.preventDefault();
    e.stopPropagation();
    if (!e.repeat)
      onQueue(e.key === "Enter" ? { typedTime: i.id } : { closeLater: i.id }, e);
  });
  const held = Q.later = { id: i.id, times: [], other: false, late: null, input, read: null };
  held.read = ask(home, "/api/later").then((r) => r.json()).then(({ times }) => {
    held.times = times;
    drawQueue(true);
  }).catch(() => {
    if (Q.later === held) {
      Q.later = null;
      note("the hub is down; nothing was put off");
      drawQueue(true);
    }
  });
  drawQueue(true);
}
function putOff2(i, until, root) {
  const off = putOff(i, until, Q.later?.late, now());
  if ("late" in off) {
    Q.later.late = off.late;
    return drawQueue(true);
  }
  advance(i, root);
  Q.last = i.id;
  actOn(i, "later", off.send);
}
var queueRoot = Object.assign(document.createElement("section"), { className: "pane qv", tabIndex: 0 });
queueRoot.dataset.keys = "";
var keysOf = (el) => queueRoot.contains(el) ? queueRoot : overlay.querySelector(".qc");
var focusList = (root) => (root === queueRoot ? root : overlay.querySelector(".qc"))?.focus();
function advance(i, root) {
  if (inHand(queueNow())?.id !== i.id || Q.drafts.get(i.id) && document.activeElement?.matches(".q-field"))
    return;
  Q.sel = after(listOf(queueNow()), i.id);
  drawQueue(true);
  focusList(root);
}
var sendOn = async (i, words, root) => {
  if (await sendTo(i, words)) {
    fieldOf(i).said.hidden = true;
    advance(i, root);
  }
};
var QUEUE_ACTS = {
  hand: (i, _, root) => {
    Q.sel = i.id;
    drawQueue(true);
    focusList(root);
  },
  option: (i, { letter }) => draft(i, `${answerOf(i, letter)} `),
  field: (i) => fieldOf(i).field.focus(),
  send: (i, _, root) => sendOn(i, fieldOf(i).field.value, root),
  upload: (i) => fieldOf(i).picker.click(),
  enter: (i) => {
    if (!i.u)
      return note(`${plain(i.title)}: no session asks it`);
    closeQueue({ stepped: true, wentOn: true });
    frameUnit(i.u.unit);
  },
  pane: async (i) => {
    const a = await post(i.host, "/api/jump", { unit: i.u.unit });
    note(a.ok ? `jumped to ${a.pane ?? "its pane"}` : `not jumped: ${a.error}`);
  },
  open: (i) => i.links?.length ? open(tabUrl(i.links[0].href, i.host), "_blank", "noopener") : note("it links nothing to open"),
  done: finish,
  skip: putAway("skip"),
  letGo: putAway("let-go"),
  later: openLater,
  closeLater: (_, __, root) => {
    Q.later = null;
    drawQueue(true);
    focusList(root);
  },
  otherTime: () => {
    Q.later.other = true;
    drawQueue(true);
    Q.later.input.focus();
  },
  typedTime: (i, _, root) => {
    const { input } = Q.later;
    input.value ? putOff2(i, new Date(input.value).getTime() / 1000, root) : input.focus();
  },
  putOff: (i, { until }, root) => putOff2(i, until, root),
  putOffTo: async (i, { stop }, root) => {
    const held = Q.later;
    await held.read;
    const until = held.times[stop ?? likely(i, held.times, now())]?.until;
    if (until && Q.later === held)
      putOff2(i, until, root);
  },
  place: (i, { quadrant }) => actOn(i, "place", { place: quadrant === null ? null : [...QUADRANTS[quadrant].place] })
};
function onQueue(what, e) {
  const root = keysOf(e.currentTarget), [[act, on]] = Object.entries(what);
  if (act === "close")
    return closeQueue();
  if (act === "rank")
    return rankNow();
  if (act === "project") {
    Q.project = on;
    return drawQueue(true);
  }
  if (act === "view") {
    Q.view = on;
    localStorage.setItem("hub:queue:view", on);
    drawQueue(true);
    return (Q.open ? overlay.querySelector(".qc") : queueRoot).focus();
  }
  if (act === "unfold") {
    for (const fold of document.querySelectorAll(".q-away"))
      fold.open = on;
    return drawQueue(true);
  }
  if (act === "back") {
    const i = on ? itemOf(on) : lastActed(queued, Q.last);
    if (!i)
      return note("nothing to take back");
    Q.last = null;
    Q.sel = i.id;
    return actOn(i, "take-back");
  }
  const i = itemOf(on);
  if (i)
    QUEUE_ACTS[act](i, what, root);
}
function drawOff() {
  Q.asked = askedStill(read.ranking, Q.asked);
  const off = offShown(read.ranking, Q.asked, now()), b = $("hypervisor-off");
  b.hidden = !off;
  if (!off || b.dataset.starts === String(off.starts))
    return;
  b.dataset.starts = String(off.starts);
  Object.assign(b, { disabled: off.starts, title: off.title });
  b.replaceChildren(...off.parts.map((part) => mount(part)));
}
$("hypervisor-off").onclick = () => rankNow();
setInterval(() => read.ranking && drawQueue(), 30000);
async function rankNow() {
  if (!read.ranking)
    return;
  const asked = press(read.ranking, Q.asked, now());
  if (typeof asked === "string")
    return note(asked);
  Q.asked = asked;
  drawQueue(true);
  const a = await post(read.ranking.host, "/api/rank", {});
  if (a.ok)
    return;
  Q.asked = refused(Q.asked, asked);
  note(`not ranked: ${a.error}`);
  drawQueue(true);
}
function listKeys(e) {
  if (e.ctrlKey || e.altKey || e.metaKey || e.target.matches("textarea, input"))
    return false;
  if (e.key === "Enter" && e.target.closest("button, a, summary"))
    return false;
  const q = queueNow(), does = queueKey(e.key, { list: listOf(q), hand: inHand(q)?.id ?? null, view: Q.view, later: Q.later, repeat: e.repeat });
  if (!does)
    return false;
  if (does !== "nothing")
    onQueue(does, e);
  e.preventDefault();
  e.stopPropagation();
  return true;
}
var keysOff = () => document.body.classList.remove("q-keys-on");
heldCtrl((e) => {
  if (!e.altKey)
    document.body.classList.add("q-keys-on");
}, keysOff);
addEventListener("keydown", (e) => {
  if (e.key !== "Control")
    keysOff();
}, true);
function drawQueueIn(root) {
  const q = queueNow();
  root.dataset.view = Q.view;
  root.replaceChildren(...queueView(q).map((part) => mount(part, onQueue)));
  for (const slot of root.querySelectorAll("slot[data-field]")) {
    const i = itemOf(slot.dataset.field), { field } = fieldOf(i), typed = Q.drafts.get(i.id) ?? "";
    if (field.value !== typed)
      field.value = typed;
    slot.replaceWith(field);
  }
  for (const slot of root.querySelectorAll("slot[data-files]")) {
    const { picker, said } = fieldOf(itemOf(slot.dataset.files));
    slot.replaceWith(picker, said);
  }
  root.querySelector("slot[data-when]")?.replaceWith(Q.later.input);
}
var overlay = Object.assign(document.createElement("div"), { id: "queue-overlay" });
document.body.append(overlay);
overlay.addEventListener("pointerdown", (e) => {
  if (e.target === overlay)
    closeQueue();
});
queueRoot.addEventListener("keydown", listKeys);
for (const host of [overlay, queueRoot]) {
  tipped(host);
  titled.observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["title"] });
  host.addEventListener("mouseover", (e) => tipAt(e.target.closest("[data-tip]")));
  host.addEventListener("mouseleave", () => tipAt(null));
  host.addEventListener("dragstart", (e) => e.target.closest?.("[data-id]") && e.dataTransfer.setData("text/plain", e.target.closest("[data-id]").dataset.id));
  for (const type of ["dragover", "dragleave", "drop"])
    host.addEventListener(type, (e) => {
      const zone = e.target.closest?.("[data-drop]");
      if (!zone)
        return;
      if (type !== "dragleave")
        e.preventDefault();
      zone.classList.toggle("over", type === "dragover");
      const i = type === "drop" && itemOf(e.dataTransfer.getData("text/plain"));
      if (i)
        QUEUE_ACTS.place(i, { quadrant: zone.dataset.drop === "" ? null : +zone.dataset.drop });
    });
}
document.addEventListener("focusin", (e) => {
  if (Q.open && !overlay.contains(e.target))
    overlay.querySelector(".qc")?.focus();
});
function toggleQueue() {
  Q.open ? closeQueue() : openQueue();
}
function openQueue({ stepped = false } = {}) {
  Q.from = document.activeElement;
  Q.open = true;
  if (phone() && !stepped)
    record("pushState");
  drawQueue(true);
  overlay.querySelector(".qc")?.focus();
}
function raiseQueue(asks) {
  if (Q.open && asks === "toggle")
    return closeQueue();
  if (!Q.open)
    openQueue();
  Q.raised = true;
}
function closeQueue({ stepped = false, wentOn = false } = {}) {
  if (!Q.open)
    return;
  if (phone() && !stepped && history.state?.queue)
    return history.back();
  Q.open = false;
  if (Q.raised)
    post(home, "/api/queue/away", { back: !wentOn });
  Q.raised = false;
  Q.later = null;
  drawQueue(true);
  Q.from?.focus?.();
}
function drawOverlay() {
  overlay.classList.toggle("on", Q.open);
  if (!Q.open)
    return overlay.replaceChildren();
  const box = mount(h("div", { className: "qc", role: "dialog", ariaLabel: "what waits on you", tabIndex: 0, dataset: { keys: "", view: Q.view } }, h("div", { className: "qc-body" }), h("button", { className: "qc-close", title: "closes it; super+w opens it again", ariaLabel: "close", do: { close: true } }, icon(QUEUE_ICONS.x, "i"), h("kbd", { className: "q-k", textContent: "esc" }))), onQueue);
  box.addEventListener("keydown", (e) => {
    if (listKeys(e) || e.key !== "Escape" || e.target.matches("textarea"))
      return;
    e.preventDefault();
    e.stopPropagation();
    closeQueue();
  });
  drawQueueIn(box.firstChild);
  overlay.replaceChildren(box);
}
function sameButton(list, was) {
  const item = (b) => b.closest("[data-id]")?.dataset.id;
  return was.matches("button") && [...list?.querySelectorAll("button") ?? []].find((b) => b.className === was.className && b.textContent === was.textContent && item(b) === item(was));
}
var queueDrawn = "";
function drawQueue(force = false) {
  drawOff();
  const focus = document.activeElement, at = [focus?.selectionStart, focus?.selectionEnd];
  if (!force && focus?.matches?.("textarea, .q-when") && (overlay.contains(focus) || queueRoot.contains(focus)))
    return;
  if (force)
    queued = queueItems();
  Q.sel = inHand(queueNow())?.id ?? null;
  const atHomeQueue = atHome() && homeProject === QUEUE && queueRoot.isConnected, shown = `${shownOf(queueNow())}${Q.open}${atHomeQueue}`;
  if (!force && shown === queueDrawn)
    return;
  queueDrawn = shown;
  for (const name of FOLDS) {
    const fold = [overlay, document].flatMap((within) => [...within.querySelectorAll(`details[data-fold=${name}]`)])[0];
    if (fold)
      Q.unfolded[fold.open ? "add" : "delete"](name);
  }
  const inside = Q.open && overlay.contains(focus) ? () => overlay.querySelector(".qc") : queueRoot.contains(focus) ? () => queueRoot : null;
  if (atHomeQueue)
    drawQueueIn(queueRoot);
  drawOverlay();
  if (inside && document.activeElement !== focus) {
    if (focus.isConnected && focus.matches("textarea.q-field"))
      focus.focus(), focus.setSelectionRange(...at);
    else if (focus.isConnected && focus.matches(".q-when"))
      focus.focus();
    else
      (!force && sameButton(inside(), focus) || inside())?.focus();
  }
  document.querySelectorAll(":is(.q-drow, .q-card).current").forEach((r) => r.scrollIntoView({ block: "nearest" }));
}
var hoursUi = HOURS_UI;
function hoursNow() {
  const found = read.agent_hours;
  if (!found)
    return null;
  if (hoursUi.asked && !unheard(found.purposes, hoursUi.asked))
    hoursUi = { ...hoursUi, asked: 0 };
  return { found, ui: hoursUi, address: (path) => `${base2(found.host)}/f${path.split("/").map(encodeURIComponent).join("/")}` };
}
function onHours(what, e) {
  if (what.turn)
    return turnHours();
  if (what.copy)
    return copy(what.copy, window, e.currentTarget, what.what);
  if (what.sort)
    return sortPurposes(what.sort);
  hoursUi = { ...hoursUi, ...what.ui };
  render();
  $("home").querySelector(`.went ${what.focus}`)?.focus({ preventScroll: true });
}
var SORT_HEARD_MS = 20000;
function turnHours() {
  if (phone() || !read.agent_hours)
    return note(phone() ? "the agent hours are on the homepage, which a phone has none of" : "no agent hours counted yet");
  hoursUi = { ...hoursUi, table: atHome() ? !hoursUi.table : true };
  if (!atHome())
    goHome();
  render();
  const at = $("home").querySelector(hoursUi.table ? ".agent-hours .copy" : ".agent-hours .turn");
  if (at)
    takeKeyboard(at);
  at?.closest(".agent-hours").scrollIntoView({ block: "nearest" });
}
async function sortPurposes(host) {
  if (hoursUi.asked)
    return;
  const asked = Date.now(), giveBack = () => {
    hoursUi = givenBack(hoursUi, asked);
  };
  hoursUi = { ...hoursUi, asked };
  render();
  setTimeout(() => {
    giveBack();
    render();
  }, SORT_HEARD_MS);
  const said = await post(host, "/api/sort-purposes", {});
  if (said.ok)
    return;
  giveBack();
  note(said.error);
  render();
}
function showLimits(open2 = $("usage").hidden) {
  $("usage").hidden = !open2;
  $("limits").setAttribute("aria-expanded", String(open2));
  if (open2)
    drawUsage();
  tipAt(null);
}
$("limits").onclick = () => showLimits();
document.addEventListener("pointerdown", (e) => {
  if (!e.target.closest("#limits, #usage"))
    showLimits(false);
}, true);
var limitsDrawn = "";
var usageDrawn = "";
function drawUsage() {
  const plans = { usage: read.usage ?? [], spender: read.spender, accounts: accounts(), hidden: hiddenAccounts, names: read.accounts ?? {}, now: Math.floor(now() / 60) * 60 };
  const ringNodes = rings(plans), ringShown = JSON.stringify(ringNodes);
  if (ringShown !== limitsDrawn) {
    limitsDrawn = ringShown;
    $("limits").replaceChildren(...ringNodes.map((r) => mount(r)));
  }
  const listNodes = limitsList(plans), listShown = JSON.stringify(listNodes);
  if (listShown !== usageDrawn) {
    usageDrawn = listShown;
    const focused = $("usage").contains(document.activeElement) ? document.activeElement.dataset.account : null;
    $("usage").replaceChildren(...listNodes.map((l) => mount(l, ({ toggle }) => toggleAccount(toggle))));
    if (focused)
      $("usage").querySelector(`[data-account="${CSS.escape(focused)}"]`)?.focus();
  }
}
setInterval(() => {
  if (pressing)
    railDue = true;
  else
    drawUsage();
}, 60000);
var ago2 = (at) => ago(at, now());
setInterval(() => {
  for (const el of document.querySelectorAll(".unit .ago[data-at], #home .ago[data-at]"))
    el.textContent = ago2(+el.dataset.at);
}, 30000);
var indexes = new Map;
var indexing = null;
var foundUnit = null;
function readIndexes() {
  return indexing ??= Promise.all([home, ...peers].map(async (host) => {
    try {
      const r = await ask(host, `${base2(host)}/api/sessions`);
      if (!r.ok)
        return;
      const got = await r.json();
      indexes.set(host, { unread: got.unread, records: got.records ?? {}, sessions: got.sessions.map(([session, title, account, last]) => ({
        unit: keyIn2(host, session),
        host,
        session,
        title: title || `session ${session.slice(0, 8)}`,
        short: session.slice(0, 8),
        account: got.accounts[account],
        last,
        state: "ended",
        number: null,
        called: got.records?.[session]?.called,
        unreachable: got.unreachable ?? null,
        indexed: true
      })) });
      if (found2())
        render();
    } catch {}
  })).then(() => {
    indexing = null;
    const searching = () => document.activeElement === $("search");
    if (searching() && [...indexes.values()].some((i) => i.unread))
      setTimeout(() => searching() && readIndexes(), 1000);
  });
}
var indexed = () => {
  const listed = new Set(state.units.flatMap((u) => [u.unit, ...(u.contexts ?? []).map((c) => keyIn2(u.host, c))]));
  return [...indexes.values()].flatMap((i) => i.sessions).filter((s) => !listed.has(s.unit) && !hiddenAccounts.has(s.account)).sort((a, b) => b.last - a.last);
};
var readingFound = null;
async function seek(U, wanted = () => true) {
  const host = hostOf2(U), short = keyOf(U).slice(0, 8);
  let got;
  try {
    const r = await ask(host, `${base2(host)}/api/u/${encodeURIComponent(keyOf(U))}`);
    if (r.status === 503) {
      if (wanted())
        readingFound = { unit: U, host, short };
      return `reading session ${short} on ${host}…`;
    }
    if (!r.ok)
      return `${host} shows no session ${short} (${r.status})`;
    got = hosted2(host, await r.json());
  } catch {
    return `the hub did not answer for session ${short}`;
  }
  if (!wanted())
    return null;
  details.set(got.unit, got);
  foundUnit = got.unit;
  derive();
  return null;
}
async function goFound({ unit: U }) {
  readingFound = null;
  const why = unit(U) ? null : await seek(U);
  why ? note(why) : frameUnit(named(state.units, U)?.unit ?? U);
}
var goTo = (u) => u.indexed ? goFound(u) : frameUnit(u.unit);
var picked2 = null;
var before = null;
var found2 = () => found($("search").value, [...state.units, ...indexed()], (u) => indexes.get(u.host)?.records[u.session]);
function listFound(hits) {
  railDrawn["killed-units"] = [];
  railDrawn.units = [];
  railDrawn["aside-units"] = [];
  lastRailKey = "";
  $("units").replaceChildren(...drawnRows(foundRows(railNow(), hits, picked2, [...indexes].map(([host, i]) => [host, i.unread]))));
  $("killed-units").replaceChildren();
  $("aside-units").replaceChildren();
}
function startSearch() {
  if (document.activeElement !== $("search"))
    before = document.activeElement;
  takeKeyboard($("search"));
  $("search").select();
}
function goFromSearch(u) {
  picked2 = u.unit;
  taking = null;
  before = null;
  $("search").blur();
  goTo(u);
}
function endSearch() {
  $("search").value = "";
  picked2 = null;
  taking = null;
  $("search").blur();
  before?.focus?.();
  before = null;
  render();
}
$("search").addEventListener("focus", readIndexes);
$("search").addEventListener("input", () => {
  picked2 = null;
  render();
});
$("search").addEventListener("keydown", (e) => {
  const hits = found2() ?? [];
  if (e.key === "ArrowDown" || e.key === "ArrowUp")
    picked2 = movedPick(hits, picked2, e.key === "ArrowDown" ? 1 : -1);
  else if (e.key === "Enter" && hits.length)
    return e.preventDefault(), goFromSearch(pickedIn(hits, picked2));
  else if (e.key === "Escape")
    return e.preventDefault(), e.stopPropagation(), endSearch();
  else
    return;
  e.preventDefault();
  e.stopPropagation();
  render();
});
var MARKS = `
  #artefacts li:has(> .hub-mark) { grid-template-columns: 1.3rem 0.85rem minmax(0, 1fr); column-gap: 0.15rem; }
  .hub-mark { font: 0.8rem/1 ui-monospace, monospace; color: var(--muted, gray); text-align: center; }
  .hub-mark[data-hub="open"] { color: var(--accent, green); }
  a[data-artefact][data-hub="open"] { font-weight: 600; }
  a[data-artefact][data-hub="minimized"] { color: var(--muted, gray); }`;
var unlinkedOpen = new Map;
function markSessionPages() {
  for (const [U, view] of sessionPages)
    markSessionPage(view.element.querySelector("iframe")?.contentDocument, U);
}
function markSessionPage(doc, U) {
  const u = unit(U), column = doc?.getElementById("artefacts");
  if (!u?.pages || !column)
    return;
  if (!doc.getElementById("hub-marks"))
    doc.head.append(Object.assign(doc.createElement("style"), { id: "hub-marks", textContent: MARKS }));
  const listed = unlinked(net(), u.pages), section = doc.getElementById("hub-unlinked");
  if (section?.dataset.listed !== listed?.props.dataset.listed) {
    section?.remove();
    if (listed) {
      const fold = Object.assign(mount(listed), { open: unlinkedOpen.get(U) ?? !column.querySelector("a[data-artefact]") });
      fold.querySelector("summary").addEventListener("click", () => unlinkedOpen.set(U, !fold.open));
      column.insertBefore(fold, column.querySelector(":scope > .tl-end.previous"));
    }
  }
  const marks = marksOf(u, state.members);
  for (const a of doc.querySelectorAll("a[data-artefact]")) {
    const how = marks.get(a.dataset.artefact);
    if (how === undefined)
      continue;
    if ((a.dataset.hub ?? "") !== how)
      how ? a.dataset.hub = how : delete a.dataset.hub;
    if (!column.contains(a))
      continue;
    let mark = a.previousElementSibling;
    if (!mark?.classList.contains("hub-mark")) {
      mark = Object.assign(doc.createElement("span"), { className: "hub-mark" });
      a.before(mark);
    }
    if (mark.textContent !== GLYPH[how])
      mark.textContent = GLYPH[how];
    mark.dataset.hub = how;
    mark.title = HOW[how];
  }
}
var SIDES = { rail: $("rail-side"), session: $("session-side") };
var WIDEST = { rail: 560, session: 1200 };
function toggleSide(name) {
  const side = SIDES[name];
  if (maximized) {
    restore();
    if (!side.classList.contains("folded"))
      return;
  }
  side.classList.toggle("folded");
  localStorage.setItem(`wc:side:${name}:folded`, side.classList.contains("folded") ? "1" : "0");
}
var toggleRail = () => toggleSide("rail");
for (const [name, side] of Object.entries(SIDES)) {
  const width = localStorage.getItem(`wc:side:${name}:width`);
  if (width)
    side.style.width = `${width}px`;
  if (localStorage.getItem(`wc:side:${name}:folded`) === "1")
    side.classList.add("folded");
  const grip = side.querySelector(".grip");
  grip.ondblclick = () => {
    side.style.width = "";
    localStorage.removeItem(`wc:side:${name}:width`);
  };
  grip.onpointerdown = (e) => {
    e.preventDefault();
    const start = e.clientX, from = side.getBoundingClientRect().width;
    grip.setPointerCapture(e.pointerId);
    grip.classList.add("active");
    document.body.classList.add("resizing");
    grip.onpointermove = (m) => {
      side.style.width = `${Math.max(140, Math.min(WIDEST[name], from + m.clientX - start))}px`;
    };
    grip.onlostpointercapture = () => {
      grip.onpointermove = grip.onlostpointercapture = null;
      grip.classList.remove("active");
      document.body.classList.remove("resizing");
      localStorage.setItem(`wc:side:${name}:width`, String(Math.round(side.getBoundingClientRect().width)));
    };
  };
}
var BOX_HEIGHT = "wc:box:height";
function sizeBox(px, empty = false) {
  $("session-box").classList.toggle("sized", !!px);
  $("session-box").classList.toggle("empty", empty);
  $("session-box").style.setProperty("--box-height", `${px}px`);
}
var BOX_STEP = "wc:box:step";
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
    return area.addEventListener("transitionend", () => {
      if (document.activeElement === area) {
        area.blur();
        area.focus();
      }
    }, { once: true });
  }
  const z = area.currentCSSZoom ?? 1, tall = (e) => e.getBoundingClientRect().height / z;
  const px = Math.round(Math.max(40, tall(SIDES.session) / 2 - (tall(area.closest(".reply")) - tall(area))));
  sizeBox(px);
  localStorage.setItem(BOX_HEIGHT, String(px));
  localStorage.setItem(BOX_STEP, step);
}
new ResizeObserver(() => {
  if (localStorage.getItem(BOX_STEP) === "half" && SIDES.session.clientWidth && boxes.get(current)?.area.checkVisibility())
    stepBox("half");
}).observe(SIDES.session);
$("box-grip").ondblclick = () => stepBox("fit");
$("box-grip").onpointerdown = (e) => {
  const grip = e.currentTarget, area = boxes.get(current)?.area;
  if (!area)
    return;
  e.preventDefault();
  const z = area.currentCSSZoom ?? 1, start = e.clientY, from = area.getBoundingClientRect().height / z;
  let px = null;
  grip.setPointerCapture(e.pointerId);
  grip.classList.add("active");
  document.body.classList.add("resizing", "rows");
  grip.onpointermove = (m) => sizeBox(px = Math.round(Math.max(40, Math.min(innerHeight * 0.85 / z, from + (start - m.clientY) / z))));
  grip.onlostpointercapture = () => {
    grip.onpointermove = grip.onlostpointercapture = null;
    grip.classList.remove("active");
    document.body.classList.remove("resizing", "rows");
    if (px) {
      localStorage.setItem(BOX_HEIGHT, String(px));
      localStorage.removeItem(BOX_STEP);
    }
  };
};
var sessionPages = new Map;
function drawSession() {
  const u = unit(current);
  const own = [sessionPages.get(current)?.element, boxes.get(current)?.root, u && SIDES.session.querySelector(".head")];
  if (SIDES.session.contains(document.activeElement) && !own.some((e) => e?.contains(document.activeElement)))
    document.activeElement.blur();
  SIDES.session.classList.toggle("empty", !u);
  for (const [U, view] of sessionPages) {
    if (U === current ? view.params.url === u?.session_page?.url : unit(U)?.number)
      continue;
    view.element.remove();
    sessionPages.delete(U);
    loaded(view.element.querySelector("iframe"));
  }
  if (!u)
    return;
  if (!sessionPages.has(u.unit) && u.session_page) {
    const element = document.createElement("div");
    const iframe = Object.assign(document.createElement("iframe"), { title: `session · ${u.title}` });
    const view = {
      id: null,
      title: `session · ${u.title}`,
      element,
      params: { url: u.session_page.url, group: u.unit, kind: "session" },
      written: u.session_page.written,
      setBadge() {}
    };
    framed.set(iframe, view);
    undrawn(iframe, view.params.url);
    loadIn(iframe, view);
    iframe.addEventListener("load", () => {
      if (blank(iframe))
        return;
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
    const written = unit(U)?.session_page?.written;
    if (written && written !== view.written) {
      view.written = written;
      reloadWhenFree(view.element.querySelector("iframe"));
    }
  }
  const box = boxOf(u.unit).root;
  if ($("session-box").firstChild !== box)
    $("session-box").replaceChildren(box);
}
var sessionHasKeyboard = () => !!current && SIDES.session.contains(document.activeElement);
function focusSession() {
  const view = sessionPages.get(current);
  if (!view || SIDES.session.classList.contains("folded"))
    return note("the session page's sidebar is folded away; ctrl+alt+s brings it back");
  view.element.querySelector("iframe").focus();
}
function toggleSession() {
  toggleSide("session");
  if (SIDES.session.classList.contains("folded") && sessionHasKeyboard())
    focusIn(current);
}
function toggleQuestions() {
  if (!current)
    return note("go into an orchestrator first (ctrl+alt+1…9)");
  const doc = sessionDoc(current), fold = doc?.getElementById("fold-band");
  if (!fold)
    return note("no questions wait on you in this session");
  if (!SIDES.session.classList.contains("folded"))
    return fold.click();
  toggleSide("session");
  if (doc.getElementById("open-questions")?.classList.contains("collapsed"))
    fold.click();
}
function toNewestTurn() {
  if (!current)
    return note("go into an orchestrator first (ctrl+alt+1…9)");
  const view = sessionPages.get(current), newest = sessionDoc(current)?.querySelector("[data-newest]");
  if (!newest)
    return note("the session page shows no turn yet");
  if (SIDES.session.classList.contains("folded"))
    toggleSide("session");
  const back = document.activeElement;
  newest.click();
  if (back && !view.element.contains(back))
    back.focus({ preventScroll: true });
}
var boxes = new Map;
var TAB = Math.random().toString(36).slice(2);
var DRAFT_SAVE_MS = 300;
var draftKey = (U) => `hub:draft:${lasting2(U)}`;
function keepDraft(box, wait = DRAFT_SAVE_MS) {
  box.unsaved = true;
  localStorage.setItem(draftKey(box.unit), box.area.value);
  clearTimeout(box.saveAfter);
  box.saveAfter = setTimeout(() => saveDraft(box), wait);
}
var postDraft = (box, body) => postAlone(hostOf2(box.unit), "/api/draft", body);
async function saveDraft(box) {
  if (box.saving)
    return void (box.saveAgain = true);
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
async function readDraft(box) {
  const asked = box.reads = (box.reads ?? 0) + 1;
  const answer = await postDraft(box, { unit: box.unit });
  const draft = answer.draft ?? "";
  if (!answer.ok || asked !== box.reads || box.unsaved || box.area.value === draft)
    return;
  box.area.value = draft;
  sessionWin(box.unit)?.waitingWords?.();
}
var syncDraft = (box) => box.unsaved ? saveDraft(box) : readDraft(box);
function underWay(U, kind) {
  if (kind !== "staged" && boxes.has(U))
    syncDraft(boxes.get(U));
  if (kind !== "draft")
    sessionWin(U)?.waitingChanged?.();
}
var underWayAgain = (host) => {
  for (const U of new Set([...boxes.keys(), ...sessionPages.keys()]))
    if (!host || hostOf2(U) === host)
      underWay(U);
};
function drawState(el, u) {
  const s = stateShown(u, current);
  el.hidden = !s;
  el.textContent = s?.word ?? "";
  el.dataset.state = s?.state ?? "";
  el.toggleAttribute("data-needs", !!s?.needs);
}
var boxNow = (U) => ({ u: unit(U), net: net(), answering: answering(), units: state.units, enter: enterSends() });
var onBox = (box) => (does) => {
  if (does.alone)
    return sendBox(box, true);
  if (does.resume)
    return resumeIn(box);
  if (does.resumeOn)
    return resumeOn(box, does.resumeOn);
  return does.go ? frameUnit(does.go) : forkIn(box, does.fork);
};
var repliesOn = (U) => sessionWin(U)?.waitingReplies?.() ?? null;
function passTyped(box) {
  const page = sessionWin(box.unit);
  if (page?.waitingReply)
    for (const [id, words] of box.typed)
      Promise.resolve(page.waitingReply(id, words)).then(() => {
        if (box.typed.get(id) === words)
          box.typed.delete(id);
      });
}
function showReplies(box) {
  passTyped(box);
  const list = repliesOn(box.unit);
  if (!list)
    return;
  for (const [id, { root, field }] of box.fields)
    if (!list.some((r) => r.id === id)) {
      if (document.activeElement === field)
        keyboardBack(box);
      root.remove();
      box.fields.delete(id);
      box.typed.delete(id);
    }
  for (const r of list) {
    const { field } = box.fields.get(r.id) ?? replyField(box, r);
    if (!box.typed.has(r.id) && field.value !== r.words)
      field.value = r.words;
  }
}
function takeOut(box, id) {
  box.typed.set(id, null);
  box.fields.get(id).root.hidden = true;
  showReplies(box);
  keyboardBack(box);
}
var keyboardBack = (box) => phone() ? document.activeElement?.blur() : box.area.focus();
function replyField(box, r) {
  const head = Object.assign(document.createElement("div"), { className: "quote" });
  head.append(...replyHead(r).map((part) => mount(part, (does) => ("goTo" in does) ? sessionWin(box.unit)?.waitingReplied?.(does.goTo) : takeOut(box, does.takeOut))));
  const field = Object.assign(document.createElement("textarea"), { rows: 1, spellcheck: true, placeholder: "your reply; empty, the question is asked again", ariaLabel: `your reply to: ${r.quote}` });
  const root = Object.assign(document.createElement("div"), { className: "one" });
  root.append(head, field);
  field.addEventListener("input", () => {
    box.typed.set(r.id, field.value);
    passTyped(box);
  });
  field.addEventListener("keydown", (e) => boxKeys(box, e, () => sendBox(box)));
  takesFiles(field, (files) => attach(box, files, field));
  box.replies.append(root);
  const made = { root, field };
  box.fields.set(r.id, made);
  return made;
}
function showBox(box, u) {
  const { state, title } = boxState(u, enterSends()), panes = panesOf(u);
  showOffer(box, u);
  showReplies(box);
  box.root.dataset.state = state;
  for (const b of [box.pick, box.jump, box.close])
    b.hidden = !panes;
  box.acts.hidden = !panes?.reached;
  box.jump.lastChild.textContent = panes?.jump ?? "";
  if (!box.closes)
    box.close.lastChild.textContent = panes?.close ?? "";
  if (stays(box.held, u, performance.now()))
    return;
  box.held = null;
  box.how.classList.remove("refused");
  box.area.title = title ?? "";
  const parts = under2(boxNow(box.unit), stagedOn(box.unit)), needs = needsYou(u, current);
  const howShown = JSON.stringify([parts, needs]);
  if (box.howDrawn !== howShown) {
    box.howDrawn = howShown;
    box.how.replaceChildren(...parts.map((part) => typeof part === "string" ? part : mount(part, onBox(box))));
    box.how.toggleAttribute("data-needs", needs);
  }
}
function actButton(className, words, title) {
  return mount(h("button", { type: "button", className, title }, icon(ACT_ICONS[className]), h("span", { textContent: words })));
}
function showOffer(box, u) {
  const offer = offerKey(u), confirming = box.confirming?.offer === offer && performance.now() < box.confirming.until, shows = offerShows(u, confirming);
  box.offer.hidden = !offerOf2(u);
  if (box.offer.dataset.shows === shows)
    return;
  box.offer.dataset.shows = shows;
  box.offer.replaceChildren(...offerRow(u, confirming).map((part) => mount(part, (does, e) => {
    if ("handOff" in does)
      return handOff(box, does.handOff, does.as);
    if ("read" in does) {
      e.preventDefault();
      return route(new URL(does.read, location.href).href, box.unit);
    }
    box.confirming = { offer, until: performance.now() + CONFIRM_MS };
    showOffer(box, unit(box.unit));
    setTimeout(() => showOffer(box, unit(box.unit)), CONFIRM_MS);
  })));
}
async function requested(box, text, host, path, body, doing = null) {
  if (box.sending)
    return null;
  box.sending = true;
  box.held = { until: Infinity };
  box.howDrawn = null;
  box.how.classList.remove("refused");
  box.how.textContent = text;
  box.launch = doing && { ask: newAsk(), doing };
  const answer = await post(host, path, { ...body, ...doing && { ask: box.launch.ask } });
  box.sending = false;
  box.launch = null;
  box.held = null;
  return answer;
}
async function handOff(box, { path, at, behind, unheard }, offer) {
  const from = current;
  const answer = await requested(box, askingWords(offer, unit(box.unit)), hostOf2(box.unit), "/api/hand-off", { unit: box.unit, offer, path, at, behind, unheard, working: working(unit(box.unit)) });
  if (!answer)
    return;
  const { to, said: came, refused } = handed(answer, offer);
  if (!to) {
    if (!refused) {
      if (came)
        said(box, came);
      await refresh([], hostOf2(box.unit));
      return showBox(box, unit(box.unit));
    }
    const refusal = refuse(box, came.text, null);
    await refresh([], hostOf2(box.unit));
    if (box.held === refusal)
      refusal.offer = offerKey(unit(box.unit));
    return;
  }
  await refresh([], hostOf2(box.unit));
  const finish = () => {
    if (current !== to)
      return came ? refuse(box, came.text) : tell(box, `handed off to session ${to.slice(0, 8)}`);
    focusBox();
    if (came)
      refuse(boxOf(to), came.text);
  };
  waitForUnit(to, { title: unit(box.unit)?.title ?? "", project: unit(box.unit)?.project ?? "", at: answer.at ?? null, frame: true, from, onLand: finish, listed: true });
}
function refuse(box, text, offer = offerKey(unit(box.unit))) {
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
var said = (box, { text, refused, ms }) => tell(box, text, refused, ms);
function boxOf(U) {
  if (boxes.has(U))
    return boxes.get(U);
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
  const pick = act("attach", "upload", "a file from this device, which goes in as the path the hub saved it under");
  const picker = Object.assign(document.createElement("input"), { type: "file", multiple: true, hidden: true });
  const jump = act("jump", "jump", "the tmux client you typed in last to this session's pane (ctrl+alt+g)");
  const close = act("close", "", "kill every tmux pane this session runs in, its shell too; a second click confirms (ctrl+alt+x)");
  close.setAttribute("aria-label", "close pane");
  const bar = Object.assign(document.createElement("div"), { className: "bar" });
  bar.append(offer, acts);
  const foot = Object.assign(document.createElement("div"), { className: "foot" });
  foot.append(how);
  const send = Object.assign(document.createElement("button"), { type: "button", className: "send", textContent: "↑", title: "send" });
  send.setAttribute("aria-label", "send");
  send.addEventListener("pointerdown", (e) => e.preventDefault());
  const line = Object.assign(document.createElement("div"), { className: "line" });
  line.append(area, send);
  const composer = Object.assign(document.createElement("div"), { className: "composer" });
  const replies = Object.assign(document.createElement("div"), { className: "replies" });
  composer.append(replies, line, foot);
  root.append(bar, composer, picker);
  const box = { unit: U, root, how, offer, area, replies, fields: new Map, typed: new Map, acts, pick, jump, close, held: null, sending: false, closes: null, stuck: null, unsaved: unsaved !== null };
  pick.addEventListener("click", () => picker.click());
  picker.addEventListener("change", () => {
    if (picker.files.length)
      attach(box, [...picker.files]);
    picker.value = "";
  });
  jump.addEventListener("click", () => jumpTo(box));
  send.addEventListener("click", () => sendBox(box));
  close.addEventListener("click", () => closePanes(box));
  boxes.set(U, box);
  area.addEventListener("input", () => {
    keepDraft(box);
    sessionWin(box.unit)?.waitingWords?.();
  });
  area.addEventListener("keydown", (e) => boxKeys(box, e, (alone) => sendBox(box, alone)));
  takesFiles(area, (files) => attach(box, files));
  showBox(box, unit(U));
  syncDraft(box);
  return box;
}
function boxKeys(box, e, send) {
  const does = e.isTrusted && !e.isComposing && boxKey(e, enterSends(), reviewing(box.unit));
  if (!does)
    return;
  e.preventDefault();
  if (does === "leave review")
    closeReview(box);
  else if (does !== "nothing")
    send(does === "alone");
}
var post = (host, path, body, type = "application/json") => hubFetch(base2(host) + path, {
  method: "POST",
  headers: { "Content-Type": type, "X-Hub-Token": TOKEN },
  body: type === "application/json" ? JSON.stringify(outgoing2(body)) : body
}).then(async (r) => hosted2(host, { ok: r.ok, ...await r.json().catch(() => ({ error: `the hub answered ${r.status}` })) }), () => ({ ok: false, error: "the hub is down; nothing was sent" }));
var postAlone = (host, path, body) => alone("change", host, () => post(host, path, body));
async function sendBox(box, alone = false) {
  if (!alone && box.fields.size && !repliesOn(box.unit))
    return tell(box, "not sent: the session page, which keeps your replies, is still loading", true);
  const text = box.area.value, staged = stagedOn(box.unit), sends2 = (alone) => sends(text, { stuck: box.stuck?.typed ?? null, alone, reviewing: reviewing(box.unit), staged, replies: repliesOn(box.unit)?.length });
  let does = sends2(alone);
  if (does === "review")
    does = openReview(box) ? null : sends2(true);
  if (does === "enter")
    return enterAgain(box);
  if (does === "batch")
    return sendBatch(box.unit);
  if (does !== "words")
    return;
  if (reviewing(box.unit))
    closeReview(box);
  const answer = await typeInto(box, text, text), left = stagedOn(box.unit);
  if (answer.ok && left)
    said(box, sentSaid(answer, left));
}
var reviewing = (U) => !!sessionWin(U)?.waitingReviewing?.();
var typedIn = (box) => [...box.fields.values()].find(({ field }) => field === document.activeElement)?.field ?? box.area;
function openReview(box) {
  const field = typedIn(box);
  sessionDoc(box.unit)?.querySelector('[data-act="review"]')?.click();
  phone() ? field.blur() : field.focus();
  return reviewing(box.unit);
}
function closeReview(box) {
  const field = typedIn(box);
  sessionDoc(box.unit)?.getElementById("card-dialog")?.click();
  field.focus();
}
async function typeInto(box, text, typed, then = () => {}) {
  return sendToPane(box, { unit: box.unit, text }, "/api/type", { text, typed, then });
}
async function enterAgain(box) {
  return sendToPane(box, { unit: box.unit }, "/api/enter", box.stuck);
}
async function sendToPane(box, body, route, { text, typed, then }) {
  if (box.sending)
    return { ok: false, error: "a send is under way" };
  const { state, say } = boxState(unit(box.unit), enterSends(), peers.length > 0);
  if (state === "blocked" || state === "none") {
    tell(box, say, true);
    return { ok: false, error: say };
  }
  box.sending = true;
  const answer = await post(hostOf2(box.unit), route, body);
  box.sending = false;
  if (answer.ok || "stuck" in answer)
    box.stuck = answer.stuck ? { text, typed, then } : null;
  if (!answer.ok) {
    said(box, sentSaid(answer));
    return answer;
  }
  then();
  const area = box.area;
  if (typed && area.value.startsWith(typed) && document.activeElement === area) {
    area.setSelectionRange(0, typed.length);
    document.execCommand("delete");
  } else if (typed && area.value.startsWith(typed))
    area.value = area.value.slice(typed.length);
  keepDraft(box, 0);
  if (phone())
    area.blur();
  const doc = sessionDoc(box.unit);
  keepSent(box.unit, [...sentOf(box.unit), { text, at: Date.now(), seen: doc ? shownAs(pageShows(doc), text) : 0 }]);
  showSent(box.unit);
  said(box, sentSaid(answer));
  return answer;
}
var sessionWin = (U) => sessionPages.get(U)?.element.querySelector("iframe")?.contentWindow ?? null;
var unitOfPage = (win) => [...sessionPages.keys()].find((U) => sessionWin(U) === win);
var stagedOn = (U) => sessionWin(U)?.waitingStaged?.() ?? 0;
var ofUnit = (act) => (win, ...rest) => {
  const U = unitOfPage(win);
  return U === undefined ? { ok: false, error: "no unit holds this page as its session page" } : act(U, win, ...rest);
};
var pageKey = (U, win) => win.document.getElementById("session-id")?.dataset.session ?? keyOf(U);
window.hubWaiting = {
  holds: (win) => unitOfPage(win) !== undefined,
  restaged: ofUnit((U) => showBox(boxOf(U), unit(U))),
  load: ofUnit((U, win) => postAlone(hostOf2(U), "/api/staged", { unit: pageKey(U, win) })),
  save: ofUnit((U, win, doc) => {
    showBox(boxOf(U), unit(U));
    return postAlone(hostOf2(U), "/api/staged", { unit: pageKey(U, win), staged: doc, by: TAB });
  }),
  stagedOf: ofUnit((U, win, session) => postAlone(hostOf2(U), "/api/staged", { unit: session })),
  stageOn: ofUnit((U, win, session, doc) => postAlone(hostOf2(U), "/api/staged", { unit: session, staged: doc, by: null })),
  words: ofUnit((U) => boxOf(U).area.value),
  boxed: ofUnit((U) => boxOf(U).root.dataset.state !== "none"),
  reply: ofUnit((U, win, id) => {
    const box = boxOf(U);
    showReplies(box);
    box.fields.get(id)?.field.focus();
  }),
  drop: ofUnit((U, win, file) => saveFile(hostOf2(U), keyOf(U), file)),
  send: ofUnit(async (U, win) => {
    if (!(Date.now() - (gestured.get(win.document) ?? 0) < GESTURE_MS))
      return { ok: false, error: "a send wants your own key or click on the page" };
    return sendBatch(U);
  })
};
function sendBatch(U) {
  const batch = sessionWin(U).waitingBatch(), box = boxOf(U), typed = box.area.value, text = batchWith(batch, typed);
  if (!text)
    return { ok: false, error: "nothing to send" };
  return typeInto(box, text, typed, async () => {
    if (!batch)
      return;
    const inBox = box.root.contains(document.activeElement);
    await sessionWin(U)?.waitingSent?.(batch);
    if (inBox && !phone())
      box.area.focus();
  });
}
var sentKey = (U) => `hub:sent:${lasting2(U)}`;
var sentOf = (U) => JSON.parse(localStorage.getItem(sentKey(U)) || "[]");
var keepSent = (U, list) => list.length ? localStorage.setItem(sentKey(U), JSON.stringify(list)) : localStorage.removeItem(sentKey(U));
var sessionDoc = (U) => {
  try {
    return sessionWin(U)?.document ?? null;
  } catch {
    return null;
  }
};
var tellTurn = (U) => {
  try {
    sessionWin(U)?.turnTold?.(turnRuns(unit(U)));
  } catch {}
};
var pageShows = (doc) => ({
  yours: [...doc.querySelectorAll(".said.you .msg")].filter((m) => !m.closest("#hub-sent")).map((m) => m.textContent),
  ended: [...doc.querySelectorAll("[data-block][data-at]")].map((t) => t.dataset.at)
});
var builder = (doc) => (tag, { dataset = {}, ...props } = {}, ...children) => {
  const e = Object.assign(doc.createElement(tag), props);
  Object.assign(e.dataset, dataset);
  e.append(...children);
  return e;
};
var addStyle = (doc, id, css) => doc.getElementById(id) || doc.head.append(Object.assign(doc.createElement("style"), { id, textContent: css }));
var BLOCK_STYLE = `
  #hub-sent, #hub-runs { display: grid; grid-template-columns: var(--rail, 2.75rem) minmax(0, 1fr); padding: 0.7rem 0 1.1rem; }
  #hub-sent .mark, #hub-runs .mark { width: 0.6rem; height: 0.6rem; margin-top: 0.45rem; box-sizing: border-box; border-radius: 50%; }
  #hub-sent .head, #hub-runs .head { margin: 0; }`;
var SENT_STYLE = `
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
var ready = (doc) => doc?.body && doc.readyState !== "loading";
function showSent(U, doc = sessionDoc(U), rendered = true) {
  if (!ready(doc))
    return;
  const u = unit(U);
  if (rendered || u?.state === "ended")
    keepSent(U, u?.state === "ended" ? [] : stillUnder(sentOf(U), pageShows(doc)));
  const list = sentOf(U), was = doc.getElementById("hub-sent");
  if (!list.length || !u)
    return was?.remove();
  const turn = sentTurn(list, u, !!was && !was.querySelector(".said-text").classList.contains("clamped") && !!was.querySelector(".more"));
  if (was?.dataset.drawn === JSON.stringify(turn))
    return;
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
var RUNS_STYLE = `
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
  if (!ready(doc))
    return;
  const block = runsBlock(unit(U), now()), was = doc.getElementById("hub-runs");
  if (!block)
    return was?.remove();
  if (was?.dataset.drawn === JSON.stringify(block))
    return;
  addStyle(doc, "hub-block-style", BLOCK_STYLE);
  addStyle(doc, "hub-runs-style", RUNS_STYLE);
  const section = mount(block), sent = doc.getElementById("hub-sent"), turns = doc.querySelector(".turns");
  section.dataset.drawn = JSON.stringify(block);
  section.open = !!was?.open;
  was?.remove();
  sent ? sent.after(section) : turns ? turns.prepend(section) : doc.body.append(section);
}
var TOOLS_STYLE = `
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
  if (!where)
    return false;
  addStyle(doc, "hub-tools-style", TOOLS_STYLE);
  doc.documentElement.classList.toggle("hub-phone", phone());
  let tools = doc.getElementById("hub-tools");
  if (!tools) {
    const el = builder(doc);
    const zoom = (text, className, title, step) => el("button", { className, title, textContent: text, onclick: () => zoomSide("session", step) });
    tools = el("span", { id: "hub-tools", className: "hub-tools" }, el("span", { className: "state" }), el("span", { className: "ran", title: "the model and effort the session runs on, as its statusline last had them" }), el("span", { className: "ctx" }), el("span", { className: "zoom" }, zoom("−", "out", "zoom out (ctrl+alt+-)", -1), zoom("", "pct", "back to 100% (ctrl+alt+#)", 0), zoom("+", "in", "zoom in (ctrl+alt++)", 1)));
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
    ctx.replaceChildren(...use ? [document.createTextNode("ctx"), ...[...use.childNodes]] : []);
    if (use)
      Object.assign(ctx, { title: use.title }).dataset.tone = use.dataset.tone;
  }
  return true;
}
var drawTools = () => {
  if (moveMenu.U && moveMenu.U !== current)
    closePlace();
  const inPage = !!current && sessionTools(current);
  SIDES.session.classList.toggle("tools-in-page", inPage);
  if (current && !inPage)
    drawPlace(current, document, SIDES.session.querySelector(".head"));
  drawState(SIDES.session.querySelector(".head .state"), unit(current));
};
function takesFiles(area, take) {
  const files = (data) => data?.files.length ? [...data.files] : [...data?.items ?? []].filter((x) => x.kind === "file").map((x) => x.getAsFile()).filter(Boolean);
  area.addEventListener("paste", (e) => {
    if (files(e.clipboardData).length) {
      e.preventDefault();
      take(files(e.clipboardData));
    }
  });
  area.addEventListener("dragover", (e) => {
    if (e.dataTransfer?.types.includes("Files"))
      e.preventDefault();
  });
  area.addEventListener("drop", (e) => {
    if (files(e.dataTransfer).length) {
      e.preventDefault();
      take(files(e.dataTransfer));
    }
  });
}
var saveFile = (host, key, file) => post(host, `/api/drop?${key ? `unit=${encodeURIComponent(key)}&` : ""}name=${encodeURIComponent(file.name)}`, file, "application/octet-stream");
var attach = (box, files, into = box.area) => saveInto(into, hostOf2(box.unit), keyOf(box.unit), files, (text, refused) => tell(box, text, refused));
var pastes = 0;
var putting = 0;
async function saveInto(area, host, key, files, say) {
  const n = ++pastes;
  area.focus();
  let place = { from: area.selectionStart, to: area.selectionEnd, was: area.value };
  const edited2 = () => {
    place = edited(place, area.value, area.selectionEnd, putting && putting < n);
  };
  area.addEventListener("input", edited2);
  say(`saving ${files.map((f) => f.name || "a pasted file").join(", ")}`);
  const paths = [], refused = [];
  for (const f of files) {
    const answer = await saveFile(host, key, f);
    if (answer.ok)
      paths.push(answer.path);
    else
      refused.push(`${f.name || "the pasted file"} not saved: ${answer.error}`);
  }
  edited2();
  area.removeEventListener("input", edited2);
  if (!paths.length)
    return say(refused.join("; "), true), paths;
  const { put, selection } = putIn(place, paths, [area.selectionStart, area.selectionEnd]);
  putting = n;
  if (document.activeElement === area) {
    area.setSelectionRange(place.from, place.to);
    document.execCommand("insertText", false, put);
  } else {
    area.setRangeText(put, place.from, place.to);
    area.dispatchEvent(new Event("input", { bubbles: true }));
  }
  putting = 0;
  area.setSelectionRange(...selection);
  if (refused.length)
    say(refused.join("; "), true);
  else
    say(`saved: ${paths.join(" ")}`);
  return paths;
}
async function jumpTo(box) {
  const why = paneRefusal(unit(box.unit));
  said(box, jumpedSaid(why ? { ok: false, error: why } : await post(hostOf2(box.unit), "/api/jump", { unit: box.unit })));
}
function disarm(box) {
  box.closes = null;
  box.close.classList.remove("armed");
  showBox(box, unit(box.unit));
}
function arm(box, runs) {
  const closes = box.closes = { until: performance.now() + CONFIRM_MS, force: runs.length > 0 };
  box.close.classList.add("armed");
  box.close.lastChild.textContent = closeAsks(unit(box.unit), runs);
  setTimeout(() => {
    if (box.closes === closes)
      disarm(box);
  }, CONFIRM_MS);
}
async function closePanes(box) {
  const does = closePress(unit(box.unit), box.closes, performance.now());
  if ("ask" in does)
    return arm(box, does.ask);
  if (box.closes)
    disarm(box);
  if ("refused" in does)
    return tell(box, does.refused, true);
  const answer = await post(hostOf2(box.unit), "/api/close-panes", { unit: box.unit, ...does.force && { force: true } });
  if (answer.ok && answer.closed?.length)
    keepChange(box.unit, answer.at, (s) => {
      const u = s.units.find((x) => x.unit === box.unit);
      if (u)
        Object.assign(u, { state: "ended", panes: [], pane: null });
    });
  const then = closedDoes(answer);
  "ask" in then ? arm(box, then.ask) : said(box, then.said);
}
async function goneTo(box, { open: open2, went }) {
  const at = keyIn2(went.host, went.unit);
  await Promise.all([refresh([box.unit], hostOf2(box.unit)), went.host !== hostOf2(box.unit) && refresh([], went.host)]);
  if (at === box.unit || !unit(at))
    return tell(box, open2, false, 8000);
  frameUnit(at);
  note(open2);
}
async function resumeIn(box) {
  const from = current;
  const answer = await requested(box, "resuming: started in a new tmux window, waiting for the session to register there", hostOf2(box.unit), "/api/resume", { unit: box.unit }, "resuming");
  if (!answer)
    return;
  if (answer.went)
    return goneTo(box, answer);
  if (answer.ok) {
    await refresh([box.unit], hostOf2(box.unit));
    const listed = read.units.some((u) => u.unit === box.unit);
    const readAt = hostReadAt(hostOf2(box.unit));
    if (typeof answer.at === "number" && (!listed || typeof readAt === "number" && readAt < answer.at && unit(box.unit)?.state === "ended")) {
      waitForUnit(box.unit, { title: unit(box.unit)?.title ?? "", project: unit(box.unit)?.project ?? "", at: answer.at, frame: !listed, from });
    }
  }
  said(box, resumedSaid(answer));
  return answer.ok || !!answer.pane;
}
var launches = 0;
var newAsk = () => `${TAB}-${++launches}`;
function launchAt({ phase, ask, unit }) {
  const words = LAUNCH_WORDS[phase];
  if (!words)
    return;
  for (const box of boxes.values())
    if (ask && box.launch?.ask === ask)
      box.how.textContent = `${box.launch.doing}: ${words}`;
  const s = ask && starts2.get(ask);
  if (!s || s.error)
    return;
  Object.assign(s, { phase, unit: keyIn2(s.host, unit) });
  render();
}
async function forkIn(box, pulled = null) {
  const u = unit(box.unit), from = current;
  if (!u?.copy)
    return;
  const answer = await requested(box, `forking onto ${home}: started on the copy in a new tmux window, waiting for the fork to register there`, home, "/api/fork", { host: u.host, session: u.session, ...pulled !== null && { pulled } }, `forking onto ${home}`);
  if (!answer)
    return;
  if (answer.confirm) {
    const asked = forkAsks(answer);
    said(box, asked.said);
    return box.how.append(mount(asked.go, onBox(box)));
  }
  if (!answer.ok)
    return said(box, forkedSaid(answer));
  await refresh();
  waitForUnit(answer.unit, { title: u.title, project: u.project ?? "", at: answer.at ?? null, frame: true, from });
  note(`forked ${u.title} onto ${home} in tmux pane ${answer.pane}${answer.said ? `; ${answer.said}` : ""}`);
}
var answering = () => (read.hosts ?? [{ host: home, unreachable: null, stale: null, read_at: null }]).filter((h) => !unreadHost(h)).map((h) => h.host);
var targets = new Map;
function readTargets(host) {
  return readFrom(host, "/api/move-targets").then((o) => {
    if (o) {
      targets.set(host, o);
      drawTools();
    }
  });
}
var needTargets = (host) => {
  if (!targets.has(host))
    targets.set(host, null), readTargets(host);
};
var moveMenu = { U: null, doc: null, moving: null };
document.addEventListener("pointerdown", (e) => {
  if (moveMenu.U && !e.target.closest?.("#hub-place, #session-account"))
    closePlace();
}, true);
var PROFILE_INKS = ["blue", "violet", "cyan", "rose", "olive"];
var placeStyle = (doc) => `:root { ${["--series-2", "--series-4", "--accent-2", ...PROFILE_INKS.map((c) => `--profile-${c}`)].filter((v) => !getComputedStyle(doc.documentElement).getPropertyValue(v).trim()).map((v) => `${v}: ${getComputedStyle(document.documentElement).getPropertyValue(v).trim()};`).join(" ")} }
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
function drawPlace(U, doc, where) {
  const u = unit(U);
  let label = doc.getElementById("session-account");
  if (moveMenu.U === U && !movable(u))
    closePlace();
  if (!movable(u)) {
    if (label?.dataset.hub === "made")
      label.previousElementSibling?.remove(), label.remove();
    else if (label && "plain" in label.dataset)
      label.replaceChildren(label.dataset.plain), delete label.dataset.plain, delete label.dataset.drawn;
    return;
  }
  const host = hostOf2(U), open2 = moveMenu.U === U;
  if (!label) {
    label = mount(h("span", { id: "session-account", className: "account", dataset: { hub: "made" } }));
    if (doc === document)
      where.querySelector(".zoomer").before(mount(h("span", { className: "sep" })), label);
    else
      where.append(...where.textContent.trim() ? [mount(h("span", { className: "sep hub-sep", textContent: "|" }))] : [], label);
  } else if (!("plain" in label.dataset) && label.dataset.hub !== "made")
    label.dataset.plain = label.textContent;
  needTargets(host);
  if (open2)
    moveTargets(u, home, answering()).forEach(needTargets);
  addStyle(doc, "hub-place-style", placeStyle(doc));
  const drawn = chip(placesNow(u), open2), had = label.querySelector(".hub-chip"), shows = JSON.stringify([U, drawn]);
  if (label.dataset.drawn !== shows) {
    label.dataset.drawn = shows;
    const kept = !!had && doc.activeElement === had;
    label.replaceChildren(mount(drawn, () => moveMenu.U === U ? closePlace(true) : openPlace(U, doc)));
    if (kept)
      label.querySelector(".hub-chip").focus();
  }
  const chip2 = label.querySelector(".hub-chip");
  if (open2) {
    const menu = moveMenu.doc === doc ? null : moveMenu.doc.getElementById("hub-place");
    const at = menu && moveMenu.doc.activeElement?.closest("#hub-place, #session-account") && moveMenu.doc.activeElement;
    menu?.remove();
    moveMenu.doc = doc;
    drawMenu(U, doc, chip2);
    if (at)
      (doc.querySelector(`#hub-place [data-what="${CSS.escape(at.dataset.what ?? "")}"]`) ?? chip2).focus();
  }
}
var placesNow = (u) => ({ u, home, answering: answering(), targets, units: read.units ?? [], usage: read.usage ?? [], names: read.accounts ?? {}, armed: moveMenu.moving?.what ?? null, now: now() });
function openPlace(U, doc) {
  closePlace();
  Object.assign(moveMenu, { U, doc, moving: null });
  for (const host of new Set([hostOf2(U), ...moveTargets(unit(U), home, answering())]))
    readTargets(host);
  drawTools();
  doc.getElementById("hub-place")?.querySelector(".row:not([aria-current])")?.focus();
}
function closePlace(refocus = false) {
  const { doc } = moveMenu;
  Object.assign(moveMenu, { U: null, doc: null, moving: null });
  doc?.getElementById("hub-place")?.remove();
  const chip = doc?.querySelector("#session-account .hub-chip");
  chip?.setAttribute("aria-expanded", "false");
  if (chip)
    delete chip.closest("#session-account").dataset.drawn;
  if (refocus)
    chip?.focus();
}
function drawMenu(U, doc, chip) {
  let pop = doc.getElementById("hub-place");
  if (!pop) {
    pop = mount(h("div", { id: "hub-place", className: "hub-place", role: "menu" }));
    doc.body.append(pop);
    if (!doc.hubPlaceKeys) {
      doc.hubPlaceKeys = true;
      doc.addEventListener("keydown", (e) => {
        const menu = doc.getElementById("hub-place");
        if (!menu)
          return;
        if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          return closePlace(true);
        }
        if (!["ArrowDown", "ArrowUp"].includes(e.key))
          return;
        const rows = [...menu.querySelectorAll(".row:not([aria-current])")], at = rows.indexOf(doc.activeElement);
        e.preventDefault();
        e.stopPropagation();
        rows[(at + (e.key === "ArrowDown" ? 1 : rows.length - 1 + (at < 0 ? 1 : 0))) % rows.length]?.focus();
      }, true);
      doc.addEventListener("pointerdown", (e) => {
        if (!e.target.closest?.("#hub-place, #session-account"))
          closePlace();
      }, true);
    }
  }
  const focused = pop.contains(doc.activeElement) ? doc.activeElement.dataset.what : null;
  pop.replaceChildren(...menu(placesNow(unit(U))).map((part) => mount(part, (does) => {
    if ("menu" in does || !armed(moveMenu, does.to))
      return;
    closePlace();
    "profile" in does ? moveProfile(boxOf(U), does.profile) : moveIn(boxOf(U), does.host);
  })));
  const r = chip.getBoundingClientRect(), width = pop.offsetWidth;
  pop.style.left = `${Math.max(6, Math.min(r.left - 6, doc.documentElement.clientWidth - width - 6))}px`;
  pop.style.top = `${r.bottom + 6}px`;
  if (focused)
    pop.querySelector(`[data-what="${CSS.escape(focused)}"]`)?.focus();
}
async function moveProfile(box, p) {
  const u = unit(box.unit), doing = `moving to profile ${p.name}`;
  if (!u)
    return;
  const answer = await requested(box, `${doing}: ${u.state === "idle" ? "its pane closed, " : ""}its transcript and page copied there, and resumed under it in a new tmux window`, hostOf2(box.unit), "/api/move-profile", { unit: box.unit, to: p.dir }, doing);
  if (!answer)
    return;
  if (answer.went)
    return goneTo(box, answer);
  if (answer.moved) {
    keepChange(box.unit, answer.at, (s) => {
      const x = s.units.find((y) => y.unit === box.unit);
      if (x)
        Object.assign(x, { account: answer.moved, dismissed: false, ...answer.ok ? {} : { state: "ended", panes: [], pane: null } });
    });
    await refresh([box.unit], hostOf2(box.unit));
  }
  said(box, profileMovedSaid(answer, p.name));
}
function armed(holder, what) {
  if (holder.moving?.what === what && performance.now() < holder.moving.until)
    return !(holder.moving = null);
  holder.moving = { what, until: performance.now() + CONFIRM_MS };
  setTimeout(() => {
    if (holder.moving?.what === what && performance.now() >= holder.moving.until) {
      holder.moving = null;
      render();
    }
  }, CONFIRM_MS);
  render();
  return false;
}
async function moveIn(box, to) {
  const u = unit(box.unit), from = current;
  if (!u)
    return;
  const answer = await requested(box, `moving to host ${to}: ${u.host} releases the session, then ${to} pulls it and takes it over`, to, "/api/receive", { host: u.host, unit: box.unit });
  if (!answer)
    return;
  if (answer.went)
    return goneTo(box, answer);
  if (answer.ok)
    await Promise.all([refresh([], u.host), refresh([], to)]);
  const stopped = movedSaid(answer, to);
  if (stopped)
    return said(box, stopped);
  waitForUnit(keyIn2(to, u.session), { title: u.title, project: u.project ?? "", at: answer.at ?? null, frame: true, from });
  note(`moved ${u.title} to ${to}; resume it there from its row`);
}
async function resumeOn(box, to) {
  const u = unit(box.unit), from = current;
  if (!u)
    return;
  const answer = await requested(box, `resuming on ${to}: it takes the session over, and starts it in a new tmux window there`, to, "/api/resume", { unit: u.session }, `resuming on ${to}`);
  if (!answer)
    return;
  if (answer.went)
    return goneTo(box, answer);
  if (!answer.ok)
    return said(box, resumedOnSaid(answer, to));
  await Promise.all([refresh([], u.host), refresh([], to)]);
  waitForUnit(keyIn2(to, u.session), { title: u.title, project: u.project ?? "", at: answer.at ?? null, frame: true, from });
  note(`resumed ${u.title} on ${to} in tmux pane ${answer.pane}${answer.said ? `; ${answer.said}` : ""}`);
}
var hostMoving = {};
async function moveHost(from, to) {
  if (hostMoving.sending || !armed(hostMoving, `${from}>${to}`))
    return;
  hostMoving.sending = true;
  note(`moving ${from}'s sessions to ${to}…`);
  const answer = await post(to, "/api/receive", { host: from });
  hostMoving.sending = false;
  if (answer.ok)
    await Promise.all([refresh([], from), refresh([], to)]);
  note(hostMovedSaid(answer, from, to));
}
var starter = $("starter").querySelector(".card");
var start = empty("");
var offering = {
  asked: new Map,
  at: null,
  dir: null,
  heard: null,
  why: null,
  starting: false
};
var savedOn = new Map;
function toForm(form) {
  start = form;
  if ($("start-line").value !== form.line)
    $("start-line").value = form.line;
  drawStarter();
  const why = blocked(form), ask = dirAsked(form);
  if (why !== offering.why)
    say((offering.why = why) ?? "", !!why);
  if (!sameDir(ask, offering.dir) && (offering.dir = ask))
    offering.heard = askDir(ask);
}
async function askDir(asked) {
  const answer = await readFrom(asked.host, `/api/dir?path=${encodeURIComponent(asked.path)}`, () => sameDir(dirAsked(start), asked));
  if (answer && sameDir(dirAsked(start), asked))
    toForm(dirAnswered(start, asked, answer.dir));
}
var rowOf = (k) => starter.querySelector(`.pick[data-k="${k}"]`);
var toPlace = (place) => (place === "line" ? $("start-line") : place === "prompt" ? $("start-prompt") : rowOf(place)).focus();
var onStart = (what) => {
  if (what.profiles)
    return toggleProfiles();
  if (what.complete) {
    $("start-line").focus();
    return toForm(completed(start, what.complete));
  }
  if (what.pick)
    return choose(what.pick, what.value);
  toForm(took(start, what.take));
  toPrompt();
};
var toPrompt = () => TOUCH.matches ? $("start-line").blur() : $("start-prompt").focus();
function drawStarter() {
  const list = $("start-projects"), offered = completions(start);
  list.hidden = start.taken;
  starter.querySelector(".cols").hidden = start.taken || !!offered;
  $("start-line").setAttribute("aria-expanded", String(!start.taken));
  list.replaceChildren(...projectList(start, Date.now() / 1000).map((li) => mount(li, onStart)));
  if (!offered)
    list.querySelector(".picked")?.scrollIntoView({ block: "nearest" });
  if (!takesProfile(start))
    $("start-profiles").hidden = true;
  ROWS.forEach(drawRow);
  starter.querySelector(".comp").style.setProperty("--ink", inkOf2(start));
}
function drawRow(k) {
  const row = rowOf(k);
  if (k === "profile")
    row.hidden = !takesProfile(start);
  for (const drawn of row.querySelectorAll(":scope > :not(.other)"))
    drawn.remove();
  row.prepend(...pickRow(start, k, !$("start-profiles").hidden).map((part) => mount(part, onStart)));
}
function choose(k, value) {
  if (value === OTHER) {
    otherModel.hidden = false;
    return otherModel.focus();
  }
  if (k === "model")
    otherModel.value = "";
  toForm(picked(start, k, value));
  if (document.activeElement !== rowOf(k))
    rowOf(k).focus();
}
starter.addEventListener("mousedown", (e) => {
  if (e.target.closest("#start-projects li, .pick button, .foot button"))
    e.preventDefault();
});
for (const k of ROWS)
  rowOf(k).addEventListener("keydown", (e) => {
    if (e.target === otherModel)
      return otherModelKey(e);
    if (e.target !== rowOf(k) || e.ctrlKey || e.altKey || e.metaKey)
      return;
    const option = optionAt(options(start, k), e.key), step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!option && !step && !["ArrowLeft", "ArrowRight", "Enter"].includes(e.key))
      return;
    e.preventDefault();
    if (option)
      choose(k, option.value);
    else if (step)
      toPlace(rowFrom(start, k, step));
    else if (e.key === "Enter")
      toPlace("prompt");
  });
var otherModel = starter.querySelector(".other");
otherModel.addEventListener("blur", () => {
  if (document.activeElement === otherModel)
    return;
  const name = otherModel.value.trim();
  otherModel.hidden = true;
  otherModel.value = "";
  if (name)
    toForm(picked(start, "model", name));
});
function otherModelKey(e) {
  if (e.key === "Enter" && !e.ctrlKey) {
    e.preventDefault();
    rowOf("model").focus();
  } else if (e.key === "Escape") {
    e.preventDefault();
    e.stopPropagation();
    otherModel.value = "";
    rowOf("model").focus();
  }
}
$("start-line").addEventListener("input", () => toForm(typed(start, $("start-line").value)));
$("start-line").addEventListener("click", () => {
  if (start.taken)
    toForm({ ...start, taken: false });
});
$("start-line").addEventListener("keydown", (e) => {
  if (e.altKey || e.metaKey || e.isComposing)
    return;
  const does = lineKey(start, e.key, e.ctrlKey, e.shiftKey);
  if (!does)
    return;
  e.preventDefault();
  if (does.form !== start)
    toForm(does.form);
  if (does.to === "prompt")
    toPrompt();
  else if (does.to)
    toPlace(does.to);
});
$("start-prompt").addEventListener("keydown", (e) => {
  if (e.key === "ArrowUp" && !e.ctrlKey && !e.altKey && $("start-prompt").selectionEnd === 0) {
    e.preventDefault();
    toPlace("mode");
  }
});
starter.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.ctrlKey && !e.altKey) {
    e.preventDefault();
    startSession();
  }
});
starter.querySelector(".go").onclick = () => startSession();
var picker = starter.querySelector(".foot [type=file]");
starter.querySelector(".upload").onclick = () => picker.click();
picker.addEventListener("change", () => {
  if (picker.files.length)
    saveForStart([...picker.files]);
  picker.value = "";
});
takesFiles($("start-prompt"), saveForStart);
async function saveForStart(files) {
  const host = start.host;
  for (const path of await saveInto($("start-prompt"), host, "", files, say))
    savedOn.set(path, host);
}
function say(text, refused = false) {
  const said = starter.querySelector(".say");
  said.textContent = text;
  said.classList.toggle("refused", refused);
}
async function openStarter(repo = null) {
  const card = $("starter");
  if (card.open)
    return card.open = false;
  card.open = true;
  otherModel.value = "";
  otherModel.hidden = true;
  start = empty(home);
  $("start-line").value = "";
  $("start-projects").replaceChildren();
  say("");
  const hosts = answering(), at = offering.at = acted, asked = offering.asked = new Map(hosts.map((h) => [h, readFrom(h, "/api/start")]));
  offering.dir = offering.heard = offering.why = null;
  for (const h of peers)
    if (!hosts.includes(h))
      start = withSilent(start, h, `${h} does not answer`);
  const offered = async (host) => {
    const o = await asked.get(host);
    if (offering.asked !== asked || !card.open)
      return;
    const without = o ? tooOld(host, o) : `${host} does not answer`;
    if (without) {
      toForm(withSilent(start, host, without));
      return o && !offering.why ? say(without, true) : undefined;
    }
    const untouched = offering.at === at && acted === at, anew = setsAnew(start, untouched);
    if (anew)
      otherModel.value = "";
    toForm(joined(start, host, o, hosts, untouched, repo));
    if (!anew)
      return;
    if (start.taken)
      toPrompt();
    else
      $("start-line").focus();
  };
  const others = hosts.filter((h) => h !== home).map(offered);
  await offered(home);
  if (!start.offers.size)
    await Promise.all(others);
  if (!start.offers.size && offering.asked === asked) {
    drawStarter();
    say("no host's hub answers; nothing can start", true);
  }
}
async function startSession() {
  if (document.activeElement === otherModel)
    rowOf("model").focus();
  if (offering.starting)
    return;
  offering.starting = true;
  for (let heard = null;$("starter").open && undecided(start) && heard !== offering.heard; )
    await (heard = offering.heard);
  offering.starting = false;
  if (!$("starter").open)
    return;
  const held = submitted(start, $("start-prompt").value, newAsk(), savedOn);
  if ("refused" in held)
    return say(offering.why = held.refused, true);
  const id = held.start.ask, host = held.start.host;
  starts2.set(id, { ...held.start, unhide: true });
  $("starter").open = false;
  $("start-prompt").value = "";
  render();
  const answer = await post(host, "/api/start", held.body), s = answered2(starts2.get(id) ?? { ...held.start, unhide: true }, answer);
  if (!s.error && s.unit && !read.units.some((u) => u.unit === s.unit))
    s.phase = "reading";
  if (starts2.has(id) || s.error)
    starts2.set(id, s);
  if (!s.error && answer.said)
    note(`started in ${s.shown} on ${host}; ${answer.said}`);
  await refresh([], host);
  if (s.error && s.prompt.trim())
    keepPrompt(s);
  render();
  mayReloadTab();
}
var starts2 = new Map;
var arrivals = new Map;
function waitForUnit(U, { title = "", project = "", at = null, frame = true, from = current, onLand = null, listed = false } = {}) {
  const host = hostOf2(U), shouldFrame = frame && current === from;
  if (!shouldWait(!!unit(U), at, hostReadAt(host))) {
    if (shouldFrame)
      frameUnit(U);
    onLand?.();
    return true;
  }
  const existing = [...starts2.values()].find((s) => !s.error && s.unit === U);
  if (existing) {
    Object.assign(existing, { ...shouldFrame && { frame: true, from }, ...at != null && { at }, ...onLand && { onLand } });
  } else {
    const ask = newAsk();
    starts2.set(ask, {
      ask,
      host,
      project,
      shown: projectNamed(project),
      title: title || `session ${keyOf(U).slice(0, 8)}`,
      harness: "",
      profile: "",
      model: "",
      effort: "",
      mode: "",
      prompt: "",
      phase: "reading",
      unit: U,
      at,
      frame: shouldFrame,
      from,
      onLand,
      listed,
      error: null
    });
  }
  render();
  return false;
}
function keepPrompt(s) {
  if (s.unit && read.units.some((u) => u.unit === s.unit)) {
    const box = boxOf(s.unit);
    box.area.value = belowTyped(box.area.value, s.prompt);
    keepDraft(box, 0);
    if (starts2.has(s.ask))
      starts2.set(s.ask, { ...s, kept: "its first prompt is in the session's box" });
  }
}
function landStarts() {
  let unhid = false, changed = false;
  for (const [ask, s] of starts2) {
    const res = landingStart(s, read.units, state.units, hostReadAt(s.host), hiddenAccounts, current);
    if (res.gone) {
      starts2.delete(ask);
      note(`the hub shows no such session (${keyOf(s.unit).slice(0, 8)})`);
      changed = true;
      continue;
    }
    if (!res.land)
      continue;
    changed = true;
    if (res.unhide) {
      hiddenAccounts.delete(res.unhide);
      localStorage.setItem("hub:accounts:hidden", JSON.stringify([...hiddenAccounts]));
      unhid = true;
    }
    starts2.delete(ask);
    arrivals.set(s.unit, performance.now());
    const { unit: target, from, onLand } = s;
    if (res.frame) {
      queueMicrotask(() => {
        if (unit(target) && current === from)
          frameUnit(target);
        onLand?.();
      });
    } else if (onLand) {
      queueMicrotask(() => onLand());
    }
  }
  if (unhid) {
    derive();
    queueMicrotask(() => apply());
  }
  return changed;
}
async function startAgain(s) {
  if (!$("starter").open)
    await openStarter();
  await offering.asked.get(s.host);
  const { prompt, stays } = promptAgain($("start-prompt").value, s);
  if (!stays)
    starts2.delete(s.ask);
  offering.at = null;
  toForm(again(start, s));
  if (start.taken)
    toPrompt();
  $("start-prompt").value = prompt;
  if (stays)
    say("the form holds another first prompt: this start's stays on its row");
  render();
}
async function toggleProfiles() {
  const fold = $("start-profiles");
  if (!$("starter").open)
    await openStarter();
  else if (!fold.hidden)
    return foldProfiles();
  if (!takesProfile(start))
    return say(`no profile to pick: ${harnessOf(start).name} runs on its own sign-in`);
  fold.querySelector(".list").replaceChildren(...profileList(start).map((p) => mount(p)));
  fold.querySelector(".where").textContent = start.offers.size ? `On ${start.host}.` : "No host's hub answers.";
  fold.hidden = false;
  drawRow("profile");
}
function foldProfiles() {
  $("start-profiles").hidden = true;
  drawRow("profile");
}
$("starter").addEventListener("toggle", () => {
  if (!$("starter").open)
    $("start-profiles").hidden = true;
});
function paneKey(act, U = current) {
  const u = unit(U);
  if (!u)
    return note("go into an orchestrator first (ctrl+alt+1…9)");
  if (U !== current)
    frameUnit(U);
  if (maximized?.kind === "panel")
    restore();
  if (SIDES.session.classList.contains("folded"))
    toggleSide("session");
  act(boxOf(u.unit));
}
function focusBox() {
  const u = unit(current);
  if (!u)
    return note("go into an orchestrator first (ctrl+alt+1…9)");
  if (document.activeElement === boxes.get(u.unit)?.area)
    return stepBox();
  if (maximized?.kind === "panel")
    restore();
  if (SIDES.session.classList.contains("folded"))
    toggleSide("session");
  takeKeyboard(boxOf(u.unit).area);
}
$("home-entry").onclick = $("hub-name").onclick = goHome;
$("keys-button").onclick = toggleKeys;
for (const card of ["keys", "starter"])
  $(card).addEventListener("click", (e) => {
    if (e.target === $(card))
      $(card).open = false;
  });
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape")
    return;
  if ($("starter").open && !$("start-profiles").hidden)
    foldProfiles();
  else if (["keys", "starter"].some((card) => $(card).open))
    for (const card of ["keys", "starter"])
      $(card).open = false;
  else if (!$("usage").hidden) {
    showLimits(false);
    $("limits").focus();
  }
});
$("board").onclick = () => phone() && boardOf() ? openOnPhone(current, boardOf(), "board") : toggleBoard();
$("landscape").onclick = toggleLandscape;
$("start-button").onclick = () => openStarter();
var sideZooms = Object.fromEntries(Object.keys(SIDES).map((name) => {
  const z = Number(localStorage.getItem(`wc:side:${name}:zoom`));
  return [name, isStep(z) ? z : 1];
}));
function zoomSide(name, step) {
  const z = stepped2(sideZooms[name], step);
  sideZooms[name] = z;
  if (z === 1)
    localStorage.removeItem(`wc:side:${name}:zoom`);
  else
    localStorage.setItem(`wc:side:${name}:zoom`, String(z));
  drawSideZoom(name);
}
function drawSideZoom(name) {
  const z = sideZooms[name];
  SIDES[name].querySelector("aside").style.setProperty("--zoom", String(z));
  SIDES[name].querySelector(".zoomer .pct").textContent = percent(z);
  if (name === "session")
    for (const [U, view] of sessionPages) {
      applyZoom(view);
      sessionTools(U);
    }
}
for (const zoomer of document.querySelectorAll(".zoomer")) {
  const name = zoomer.dataset.side;
  const button = (text, className, title, step) => Object.assign(document.createElement("button"), { textContent: text, className, title, onclick: () => zoomSide(name, step) });
  zoomer.append(button("−", "out", "zoom out (ctrl+alt+-)", -1), button("", "pct", "back to 100% (ctrl+alt+#)", 0), button("+", "in", "zoom in (ctrl+alt++)", 1));
  drawSideZoom(name);
}
function themePage(doc) {
  if (doc?.documentElement && !doc.defaultView?.flipScheme)
    doc.documentElement.dataset.theme = document.documentElement.dataset.theme;
}
addEventListener("schemechange", () => {
  for (const iframe of document.querySelectorAll("iframe")) {
    try {
      themePage(iframe.contentDocument);
    } catch {}
  }
});
addEventListener("keydown", (e) => {
  if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select, [contenteditable], [role=radiogroup]"))
    return;
  if (e.key === "i")
    flipScheme();
  else if (e.key === "I")
    $("scheme").click();
});
var screen = null;
var paged = null;
function showScreen(to) {
  if (!screen)
    return;
  if (to !== "rail" && !unit(current)) {
    const first = numbered()[0];
    if (!first)
      return note("no orchestrator runs");
    enter(first.unit);
  }
  const moved = screen !== to || paged || history.state?.unit !== lasting2(current);
  screen = to;
  paged = null;
  record(moved ? "pushState" : "replaceState");
  drawPhone();
}
function openOnPhone(U, url, title) {
  if (refuses2(new URL(url, location.href).href))
    return openAsTab(url);
  paged = { unit: U, url, title };
  record("pushState");
  drawPhone();
}
addEventListener("popstate", async (e) => {
  const asks = listAsked(location.hash);
  if (begun && !e.state && asks) {
    record("replaceState");
    return raiseQueue(asks);
  }
  if (!e.state || !begun)
    return location.reload();
  const was = e.state, here = () => history.state?.unit === was.unit, now = () => named(state.units, was.unit)?.unit ?? was.unit;
  let U = now();
  if (Q.open !== was.queue)
    was.queue ? openQueue({ stepped: true }) : closeQueue({ stepped: true });
  if (U && !unit(U)) {
    const why = await seek(U, here);
    if (!here())
      return;
    U = now();
    if (!unit(U)) {
      note(why ?? `session ${keyOf(U).slice(0, 8)} is hidden on the rail`);
      screen = was.screen ? "rail" : null;
      paged = null;
      record("replaceState", { ...step(), unit: null });
      return goHome();
    }
  }
  if (!phone())
    return U ? frameUnit(U) : goHome();
  if (U && U !== current) {
    enter(U);
    if (!unit(U).number)
      apply();
  }
  screen = was.screen ?? "rail";
  paged = was.page && { ...was.page, unit: named(state.units, was.page.unit)?.unit ?? was.page.unit };
  drawPhone();
});
function drawPhone() {
  document.body.classList.toggle("phone", phone());
  document.body.classList.toggle("paging", phone() && !!paged);
  if (!phone() || !screen)
    return;
  if (screen !== "rail" && !unit(current))
    screen = "rail";
  document.body.dataset.screen = screen;
  drawTabs();
  drawPages();
  drawPaged();
}
function drawTabs() {
  const u = unit(current), bar = barOf(state.units, u, current);
  for (const b of $("tabs").querySelectorAll("[data-screen]")) {
    if (b.dataset.screen === screen)
      b.setAttribute("aria-current", "page");
    else
      b.removeAttribute("aria-current");
    if (b.dataset.screen !== "rail")
      b.disabled = bar.none;
  }
  $("tabs").querySelector(".badge").textContent = `${bar.waiting}`;
  const session = $("tabs").querySelector('[data-screen="session"]');
  session.querySelector(".mark").replaceWith(markNow(u));
  session.querySelector(".label").textContent = bar.label;
  session.title = bar.title;
  $("tabs").querySelector('[data-screen="pages"] .count').textContent = `${bar.pages}`;
  $("queue-tab").querySelector(".count").textContent = `${waiting(queued, Q.project).length || ""}`;
}
function pageTitle2(U, p) {
  const a = sessionDoc(U)?.querySelector(`#artefacts a[data-artefact="${CSS.escape(p.artefact)}"]`);
  return a?.textContent.trim() || titleOf(p);
}
function drawPages() {
  const u = unit(current), list = $("pages");
  const rows = u ? pagesList(u, (u.pages ?? []).map((p) => pageTitle2(u.unit, p))) : [], drawn = JSON.stringify(rows);
  if (list.dataset.drawn === drawn)
    return;
  list.dataset.drawn = drawn;
  list.replaceChildren(...rows.map((row) => mount(row, (does) => ("tab" in does) ? openAsTab(does.tab) : openOnPhone(does.over.unit, does.over.url, does.over.title))));
}
function drawPaged() {
  const holder = $("page"), was = holder.querySelector("iframe");
  if (!paged)
    return was?.remove();
  if (was?.dataset.url !== paged.url) {
    const iframe = Object.assign(document.createElement("iframe"), { src: paged.url, title: paged.title });
    iframe.dataset.url = paged.url;
    const view = { id: null, title: paged.title, element: holder, params: { url: paged.url, group: paged.unit, kind: "page" }, setBadge() {} };
    framed.set(iframe, view);
    undrawn(iframe, paged.url);
    iframe.addEventListener("load", () => wire(iframe, view));
    was ? was.replaceWith(iframe) : holder.append(iframe);
    wireKeys(iframe, view);
  }
  holder.querySelector(".title b").textContent = paged.title;
  holder.querySelector(".title .v-meta").textContent = unit(paged.unit)?.title ?? "";
  const at = placeAmong(location.href, unit(paged.unit)?.pages, paged.url);
  holder.querySelector(".at").textContent = at;
  for (const b of holder.querySelectorAll(".back, .next"))
    b.hidden = !at;
}
function stepPage(by) {
  const next = pageBeside(location.href, unit(paged.unit)?.pages, paged.url, by);
  if (!next)
    return;
  paged = { unit: paged.unit, url: next.url, title: pageTitle2(paged.unit, next) };
  record("replaceState");
  drawPhone();
}
for (const b of $("tabs").querySelectorAll("[data-screen]"))
  b.onclick = () => showScreen(b.dataset.screen);
$("queue-tab").onclick = () => openQueue();
$("page").querySelector(".shut").onclick = () => history.back();
$("page").querySelector(".back").onclick = () => stepPage(-1);
$("page").querySelector(".next").onclick = () => stepPage(1);
function startPhone(arrived) {
  const steps = startsAt(kept2, current, !!asked, arrived ? { unit: arrived.group, url: arrived.url, title: titleOf(arrived) } : null);
  steps.forEach((to, i) => record(i ? "pushState" : "replaceState", to));
  ({ screen, page: paged } = steps.at(-1));
  drawPhone();
}
PHONE.addEventListener("change", () => {
  if (phone()) {
    if (!screen)
      screen = current ? "session" : "rail";
    record("replaceState");
  } else {
    paged = null;
    record("replaceState");
    drawPaged();
    loadShown();
    apply();
    frameCurrent();
  }
  for (const v of [...sessionPages.values(), ...ws.views().filter((v) => !figures.has(v.id)).map((v) => ws.view(v.id)).filter(Boolean)])
    applyZoom(v);
  render();
});
function fitViewport() {
  document.documentElement.style.setProperty("--app-h", `${visualViewport?.height ?? innerHeight}px`);
  if (phone())
    scrollTo(0, 0);
}
visualViewport?.addEventListener("resize", fitViewport);
addEventListener("resize", fitViewport);
fitViewport();
var begun = false;
var waitedAt = null;
var answered3 = await refresh();
ws = createWorkspace($("app"), {
  types,
  theme: "system",
  navigation: "free",
  motion: "reduced",
  defaultLayout: null,
  keymap: {
    "frame.toggle": "Ctrl+Alt+Z",
    "navigation.overview": null,
    "navigation.back": null,
    "navigation.forward": null,
    "panel.next": null,
    "panel.previous": null,
    "tab.next": null,
    "tab.previous": null,
    "view.close": null
  },
  hideToward: () => $("rail"),
  gestureKeys: { pan: null, scale: null, rect: null, step: null },
  panelMenu: (entries, { panelId }) => entries.map((e) => e?.id === "maximize" ? { ...e, run: () => toggleMaximize(panelId) } : e)
});
$("app").addEventListener("dblclick", (e) => {
  const bar = e.target.closest?.("[data-trellis-part=tabbar]");
  if (!bar || e.target.closest("button:not([data-trellis-part=tab]), [data-trellis-part=accessory]"))
    return;
  if (ws.getDocument().floating.some((f) => f.panel.id === bar.dataset.panel))
    return;
  e.stopPropagation();
  toggleMaximize(bar.dataset.panel);
}, true);
$("app").addEventListener("click", (e) => {
  const tab = e.target.closest?.("[data-trellis-part=tab]");
  if (tab && !e.target.closest("button:not([data-trellis-part=tab])"))
    ws.focus(tab.dataset.view);
});
window.ws = ws;
window.wc = { get state() {
  return state;
}, get current() {
  return current;
}, get sending() {
  return sending;
} };
ws.subscribe(() => render());
ws.on("surfaces", labelTabs);
ws.on("change", keep);
ws.on("navigate", (framed) => {
  if (applying)
    return;
  if (leftMaximized())
    restore(false);
  if (!framed || framed === "root")
    return enter(unitAt3(ws.getDocument().root?.id) === current ? current : null);
  const U = unitAt3(framed);
  if (U)
    enter(U);
  render();
});
var HAD_KEYBOARD = "hub:had-keyboard";
addEventListener("pagehide", () => sessionStorage.setItem(HAD_KEYBOARD, ws.getSnapshot().focusedView ?? ""));
var seeking = false;
function begin(sought = false) {
  if (begun)
    return;
  const tab = {
    asked,
    fragment: location.hash.slice(1),
    current,
    peers,
    settled: settled2,
    held: details,
    phone: phone(),
    had: sessionStorage.getItem(HAD_KEYBOARD),
    moved: waitedAt !== null && waitedAt !== acted
  };
  const waits2 = waits(tab, state.units);
  if (!waits2 && !seeking && !sought && current && location.pathname !== "/" && !read.units.some((u) => u.unit === current)) {
    seeking = true;
    seek(current, () => !begun).then((why) => {
      seeking = false;
      if (why)
        note(why);
      begin(true);
    });
  }
  if (waits2 || seeking) {
    if (phone())
      screen = "rail";
    waitedAt ??= acted;
    apply();
    return tabDrawn();
  }
  begun = true;
  const { note: why, at, enters, arrived, front } = opens(tab, read.units, state.units, state.members);
  if (why)
    note(why);
  if (!at)
    localStorage.removeItem("hub:current");
  current = at;
  apply();
  record("replaceState");
  if (enters)
    current = null;
  if (at && tab.moved) {
    enter(at);
    frameCurrent();
  } else if (at)
    frameUnit(at);
  if (front && ws.view(front))
    ws.focus(front);
  if (phone())
    tab.moved ? drawPhone() : startPhone(arrived);
  if (waitingAsked)
    raiseQueue(waitingAsked);
  painted().then(tabDrawn);
}
if (answered3)
  begin();
var waiting2 = new Set;
var waitsToReload = (iframe) => !!iframe.contentWindow.reloadWouldLose?.() && !!waiting2.add(iframe);
function reloadWhenFree(iframe) {
  if (!iframe?.isConnected)
    return waiting2.delete(iframe);
  let w;
  try {
    w = iframe.contentWindow;
    if (w.location.href === "about:blank")
      return iframe.addEventListener("load", () => reloadWhenFree(iframe), { once: true });
    if (waitsToReload(iframe))
      return;
  } catch {
    return waiting2.delete(iframe);
  }
  waiting2.delete(iframe);
  try {
    w.location.reload();
  } catch {}
}
window.pageFree = (w) => {
  const iframe = [...waiting2].find((f) => f.contentWindow === w);
  if (iframe)
    reloadWhenFree(iframe);
  mayReloadTab();
};
function newCode(ev, host) {
  tellPages({ ...ev, base: base2(host) });
  if (host || !ev.hub || ev.hub === CODE)
    return;
  codeDue = true;
  mayReloadTab();
}
function mayReloadTab() {
  if (!codeDue || reloadTabWouldLose())
    return;
  clearTimeout(reloadTimer);
  const wait = reloadsIn({ pictured: HOLDS_TAB, hidden: document.hidden, untouched: performance.now() - touchedAt });
  if (wait)
    return void (reloadTimer = setTimeout(mayReloadTab, wait));
  if (HOLDS_TAB)
    location.replace(location.pathname + location.search);
  else
    location.reload();
}
for (const type of ["input", "focusout"])
  document.addEventListener(type, () => setTimeout(mayReloadTab), true);
$("starter").addEventListener("toggle", mayReloadTab);
document.addEventListener("visibilitychange", mayReloadTab);
function reloadTabWouldLose() {
  const frames = [...document.querySelectorAll("iframe")].some((f) => {
    try {
      return f.contentWindow.reloadWouldLose?.();
    } catch {
      return false;
    }
  });
  return wouldLose({
    search: $("search").value,
    reply: document.activeElement?.matches(".reply textarea") ? document.activeElement.value : "",
    answers: queueItems().map((i) => Q.drafts.get(i.id)),
    form: { open: $("starter").open, prompt: $("start-prompt").value },
    starts: [...starts2.values()],
    changes: [...pending],
    frames
  });
}
async function memberOf(U, mid) {
  try {
    const m = hosted2(hostOf2(U), await (await ask(hostOf2(U), `${base2(hostOf2(U))}/api/u/${encodeURIComponent(keyOf(U))}`)).json()).members?.find((x) => x.id === mid);
    return m && { ...m, id: viewOf(U, m.id), mid: m.id, group: U };
  } catch {
    return null;
  }
}
var status = $("status");
var lost = false;
var events = hubStream("/events");
window.HUB_TELLS_PAGES = true;
function tellPages(ev) {
  for (const f of document.querySelectorAll("iframe")) {
    try {
      f.contentWindow.hubTold?.(ev);
    } catch {}
  }
}
events.onopen = () => {
  status.textContent = "hub: connected";
  status.classList.remove("lost");
  if (!begun) {
    lost = saidDown = false;
    return refresh();
  }
  if (!lost) {
    const read = JSON.stringify(state);
    return refresh().then(() => JSON.stringify(state) !== read && apply());
  }
  lost = false;
  for (const p of pending)
    if (p.unsent)
      send(p);
  tellPages({ type: "again" });
  underWayAgain(home);
  refresh().then(() => apply());
  if (saidDown)
    note("hub back; caught up");
  saidDown = false;
};
var checking = false;
var saidDown = false;
events.onerror = () => {
  lost = true;
  if (checking)
    return;
  checking = true;
  setTimeout(async () => {
    checking = false;
    if (events.readyState === EventSource.OPEN)
      return;
    if (await fetch("/.health", { cache: "no-store" }).then((r) => r.ok, () => false))
      return;
    saidDown = true;
    status.innerHTML = "hub: down, retrying. start it with<br><code></code>";
    status.querySelector("code").textContent = RESTART;
    status.classList.add("lost");
  }, 1500);
};
events.onmessage = (e) => heard(JSON.parse(e.data));
function showAgain(host) {
  for (const img of document.querySelectorAll(".figure img")) {
    const notice = img.parentElement.querySelector(".unreachable");
    if (hostIn2(img.src) === host && notice) {
      notice.remove();
      img.setAttribute("src", img.getAttribute("src"));
    }
  }
  for (const f of document.querySelectorAll("iframe")) {
    try {
      if (f.contentDocument?.querySelector(`meta[name="hub-unreachable"][content="${CSS.escape(host)}"]`))
        f.contentWindow.location.reload();
    } catch {}
  }
}
function retryReading(host) {
  const { units, found: retryFound } = readingRetry(readingUnits, readingFound, host, net());
  for (const U of units)
    readingUnits.delete(U);
  if (units.length)
    Promise.all(units.filter((U) => unit(U)).map((U) => detail(U))).then(() => {
      derive();
      draw();
    });
  if (retryFound) {
    const s = readingFound;
    readingFound = null;
    goFound(s);
  }
}
function freshen(peer, ev) {
  if (peer && typeof ev.heard_at !== "number")
    return;
  const host = peer ?? home;
  freshTold.set(peer, { ev, at: ++tellings });
  const index = peer ? peerReads.get(peer) : ownRead;
  if (peer)
    heardPeer(peer, ev.heard_at);
  if (index && !index.unreachable) {
    const wasUnread = unreadHost({ unreachable: null, stale: index.stale ?? null });
    const changed = freshened(index, ev);
    if (peer)
      peerReads.set(peer, changed);
    else
      ownRead = changed;
    const settledPending = [];
    for (const p of [...pending])
      if (settledBy(p, peer, changed)) {
        pending.delete(p);
        settledPending.push(p);
      }
    const nowUnread = unreadHost({ unreachable: null, stale: changed.stale ?? null });
    if (ownRead) {
      const h = read?.hosts?.find((x) => x.host === host);
      if (h) {
        h.stale = changed.stale ?? null;
        h.read_at = changed.read_at ?? null;
      }
      const startChanged = [...starts2.values()].some((s) => s.host === host) && landStarts();
      if (freshDraws(settledPending, wasUnread, nowUnread, startChanged)) {
        merge();
        draw();
      } else
        drawStale();
    }
  }
  retryReading(host);
}
function listenTo(host) {
  const stream = hubStream(`${base2(host)}/events`);
  peerStreams.set(host, stream);
  stream.onmessage = (e) => {
    const ev = JSON.parse(e.data);
    if (ev.type === "code")
      return newCode(ev, host);
    if (ev.type === "numbers")
      return layOver(host, ev);
    if (ev.type === "fresh")
      return freshen(host, ev);
    if (ev.type === "launch")
      return launchAt(ev);
    const shown = peerReads.get(host);
    if (ev.type === "unreachable" && shown && answers(shown) === answers({ unreachable: ev }))
      return;
    if (ev.type === "reached" || ev.type === "unreachable") {
      note(ev.type === "reached" ? `${host} answers` : silent(host, ev.slow));
      if (ev.type === "reached") {
        for (const on of inLane.values())
          if (on.host === host)
            on.leave();
        showAgain(host);
        tellPages({ type: "again" });
        underWayAgain(host);
      }
      return refresh([...details.keys()].filter((U) => hostOf2(U) === host), host);
    }
    heard(toldBy(net(), host, ev), host);
  };
}
var pendingArrivals = new Map;
function finishArrival(ev, m, { was, own, inLayout }) {
  if (m.kind === "session")
    return render();
  const does = arrival(ev, m, { current, was, title: titleOf(m), of: unit(m.group)?.title ?? m.group, own, inLayout, phone: phone() });
  apply({ select: does.front ? m.id : undefined });
  const v = ws.view(m.id);
  if (v && does.reload)
    reloadWhenFree(v.element.querySelector("iframe"));
  if (does.focus)
    ws.focus(m.id);
  if (v && does.marked) {
    const panel = panelElement(v.panelId);
    panel?.classList.add("arrived");
    setTimeout(() => panel?.classList.remove("arrived"), 2500);
  }
  note(does.note);
}
async function heard(ev, host = home) {
  if (ev.type === "code")
    return newCode(ev);
  if (forPages(ev))
    return tellPages({ ...ev, base: base2(host) });
  if (ev.type === "under-way")
    return ev.by === TAB ? undefined : underWay(named(read.units, ev.unit)?.unit ?? ev.unit, ev.kind);
  if (ev.type === "numbers")
    return layOver(null, ev);
  if (ev.type === "fresh")
    return freshen(host === home ? null : host, ev);
  if (ev.type === "launch")
    return launchAt(ev);
  if (ev.type === "visit")
    return layOver(ev.unit.includes("/") ? hostOf2(ev.unit) : null, ev);
  if (ev.type === "added" || ev.type === "reopened") {
    for (const p of overtakenClose(pending, ev.unit, ev.id))
      pending.delete(p);
  }
  const inLayout = !!ws?.view(viewOf(ev.unit, ev.id));
  const own = pending.has(ownOpens.get(viewOf(ev.unit, ev.id)));
  const left = current;
  await refresh(changedBy(ev), host);
  if (ev.type === "disk")
    retryReading(host);
  if (!ws)
    return;
  const was = left && (named(read.units, left)?.unit ?? left);
  if (ev.type === "disk" && pendingArrivals.size) {
    const now = (U) => (U && named(read.units, U)?.unit) ?? U;
    for (const [id, p] of [...pendingArrivals]) {
      const m = state.members.find((x) => x.group === now(p.ev.unit) && x.mid === p.ev.id);
      if (m) {
        pendingArrivals.delete(id);
        finishArrival(p.ev, m, { ...p, was: now(p.was) });
      }
    }
  }
  const hidden = hiddenAccounts.has(read.units.find((u) => u.unit === ev.unit)?.account);
  if (ev.type === "board")
    return boardOpens(ev, hidden) ? openBoard(ev.url, ev.unit, false) : render();
  const along = alongTo(ev, current, goneUnit);
  if (along)
    return frameUnit(along);
  if (ev.type !== "added" && ev.type !== "reopened")
    return host === home ? apply() : undefined;
  const m = state.members.find((x) => x.group === ev.unit && x.mid === ev.id) ?? await memberOf(ev.unit, ev.id);
  if (!m) {
    pendingArrivals.set(vid(ev.unit, ev.id), { ev, was, own, inLayout });
    return apply();
  }
  finishArrival(ev, m, { was, own, inLayout });
}
