import { expect, test } from "bun:test";
import { all, click, texts, unit } from "./fixtures.ts";
import { VIEW, type Placed } from "./rail.ts";
import { besides, foundRows, hostMoves, jobsUnread, killed, listed, peek, planList, rowKey, unitRow, type Rail, type RailDo, type Start } from "./rows.ts";
import { mark, saidLine } from "./sessions.ts";
import { dayClock } from "./times.ts";
import { h, text, type El } from "./view.ts";

const NOW = 1_800_000_000, HOST = { host: "pc", unreachable: null };
const rail = (over: Partial<Rail> = {}): Rail => ({ home: "pc", hosts: [HOST], silent: [], missed: [], units: [], current: null, view: VIEW, starts: [], folded: new Set(), endedUnfolded: false,
  leaving: new Set(), arrived: new Map(), answering: ["pc"], moving: null, now: NOW, ...over });
const job = (what: string, watcher = false) => ({ what, command: `run ${what}`, at: NOW, watcher });
const row = (over: Partial<Placed> = {}, r = rail()) => unitRow(r, unit("a1b2c3d4-0000", { panes: ["%1"], number: 1, ...over }));
const marks = (u: Partial<Placed>, current: string | null = null) => { const { state, ...data } = mark(unit("a", u), current).props.dataset ?? {}; return Object.keys(data); };
const says = (u: Partial<Placed>, current: string | null = null) => mark(unit("a", u), current).props.title;
const div = (rows: El<RailDo>[]) => h("div", {}, ...rows);
const order = (rows: El<RailDo>[]) => rows.map((x) => (x.tag === "h2" ? `# ${text(x)}` : texts(x, "span.name")[0] ?? text(x)));

// ---- a row

test("a row says how long ago its last turn ended, and when, on hover", () => {
  const ago = (s: number) => all(row({ last: NOW - s }), "span.ago")[0]!;
  expect([30, 100, 3 * 3600, 2 * 86400].map((s) => text(ago(s)))).toEqual(["now", "1m ago", "3h ago", "2d ago"]);
  expect(ago(100).props.title).toBe(`last turn ended ${dayClock((NOW - 100) * 1000)}`);
});

test("a row whose session has no name shows its id's first 8 characters, a click copying the whole", () => {
  const sid = all(row(), "span.sid")[0]!;
  expect([text(sid), sid.props.title, click(sid, "span.sid")]).toEqual(["a1b2c3d4", "session a1b2c3d4-0000: a click copies it", { copy: "a1b2c3d4-0000" }]);
});

test("a session's name stands in its id's place, and what mx calls it beside, each copied by a click", () => {
  const named = row({ short: "map-columns", called: "k7m4" });
  expect([click(named, "span.sid"), click(named, "span.called")]).toEqual([{ copy: "map-columns" }, { copy: "k7m4" }]);
  expect(all(row({ called: "k7m4" }), "span.sid")).toEqual([]);
});

test("a row is a link to its session, whose click goes there in this tab", () => {
  expect(click(row(), "a.nav")).toEqual({ go: "a1b2c3d4-0000" });
  const died = killed(rail({ units: [unit("k", { state: "ended", killed: { at: NOW, cause: "x" } })] })), found = foundRows(rail(), [unit("laptop/f")], null, []);
  expect([row(), div(died), div(found)].map((r) => all(r, "a.nav")[0]!.props.href)).toEqual(["/u/a1b2c3d4-0000", "/u/k", "/u/laptop/f"]);
});

test("a row shows its number's key only up to 9", () => {
  expect([row({ number: 9 }), row({ number: 10 }), row({ number: null })].map((r) => texts(r, "kbd.cap")[0])).toEqual(["9", "", ""]);
});

test("what asks for you stands beside the title: the questions, the to-dos, the pages opened since you were there", () => {
  const u = { needs_you: { questions: 2, todos: 1, unseen: false }, agent_opened_at: [5, 9], visited: 5 };
  const badges = (over: Partial<Placed>, r?: Rail) => all(row(over, r), "span.ic").map((b) => [text(b), b.props.title]);
  expect(badges(u)).toEqual([["2", "2 open questions"], ["1", "1 to-do"], ["1", "1 page an agent opened since you were last here"]]);
  expect(badges({ state: "waiting", waiting_for: "permission prompt" })).toEqual([["blocked", "blocked in its terminal: permission prompt"]]);
});

test("a row names its host where there are several", () => {
  expect([texts(row(), "span.host"), texts(row({}, rail({ hosts: [HOST, { host: "laptop", unreachable: null }] })), "span.host")]).toEqual([[], ["pc"]]);
});

test("a pin and a close are offered on a session they reach, and not on one ended", () => {
  expect([click(row(), "button.pin"), click(row(), "button.close")]).toEqual([{ pin: "a1b2c3d4-0000" }, { close: "a1b2c3d4-0000" }]);
  expect(all(row({ place: 2 }), "button.pin")[0]!.props).toMatchObject({ className: "pin on", title: "pinned to 2: click to unpin" });
  const ended = row({ state: "ended", number: null, resume: "opus" });
  expect([all(ended, "button.close"), click(ended, "button.resume", "resume")]).toEqual([[], { resume: "a1b2c3d4-0000" }]);
});

test("a row set aside brings its session back or takes it off the list, and one taken off puts it back on, each naming its key", () => {
  const aside = row({ dismissed: true, number: null }), off = row({ dismissed: true, unlisted: true, number: null });
  expect(all(aside, "span.aside-acts button").map((b) => b.props.do)).toEqual([{ back: "a1b2c3d4-0000" }, { list: "a1b2c3d4-0000", listed: false }]);
  expect(all(aside, "span.aside-acts button").map((b) => b.props.title!.match(/\(ctrl\S+/)![0])).toEqual(["(ctrl+alt+d", "(ctrl+alt+shift+d"]);
  expect([click(off, "button.relist", "put back"), off.props.className]).toEqual([{ list: "a1b2c3d4-0000", listed: true }, "unit quiet unlisted"]);
});

test("a session whose host does not answer is forked from the copy held of it, once", () => {
  const down = { unreachable: { at: 5 }, host: "laptop", copy: { state: "idle", at: 5 }, number: null };
  expect(click(row(down), "button.resume", "fork onto pc")).toEqual({ fork: "a1b2c3d4-0000" });
  expect(texts(row(down), "span.copy")[0]).toStartWith("copy, idle");
  const forked = row({ ...down, forked: { on: "pc", session: "f0f0f0f0-1", at: 5, pulled: 4, after: { bytes: 2048, turns: 2 } } });
  expect([all(forked, "button.resume"), texts(forked, "span.forked")]).toEqual([[], ["forked on pc"]]);
  expect(all(forked, "span.forked")[0]!.props.title).toContain("it wrote 2 kB after the point the fork started from, 2 turns of it ended.");
});

test("a row that takes a start's place washes on from where it was", () => {
  const r = row({}, rail({ arrived: new Map([["a1b2c3d4-0000", 250]]) }));
  expect(r.props).toMatchObject({ className: "unit landed", style: "animation-delay: -250ms" });
});

// ---- its mark

test("an idle session's mark fills where it needs you, else where runs of its own go on, a watcher aside", () => {
  expect([marks({}), marks({ needs_you: { questions: 1, todos: 0, unseen: false } }), marks({ background: [job("wait"), job("make")] }), marks({ background: [job("watch", true)] })])
    .toEqual([[], ["needs"], ["runs"], []]);
  expect([says({}), says({ needs_you: { questions: 1, todos: 0, unseen: true } }), says({ background: [job("wait"), job("make"), job("watch", true)] })]).toEqual([
    "idle, nothing on its page waits on you", "needs you: 1 open question, a turn record you have not seen", "waiting on wait; make"]);
});

test("a turn record unseen fills no mark of the unit you are in", () => {
  const u = { needs_you: { questions: 0, todos: 0, unseen: true } };
  expect([marks(u), marks(u, "a")]).toEqual([["needs"], []]);
});

test("a job waiting on you draws its mark alone, whatever else the session waits for, which its words still say", () => {
  const u = { tty_job: { job: "apt", command: "sudo apt-get install -y pcscd", at: 0 }, needs_you: { questions: 1, todos: 0, unseen: false } };
  const line = "job apt waits for you: sudo apt-get install -y pcscd";
  expect([marks(u), marks({ ...u, state: "waiting" }), says(u), saidLine(unit("a", u)), texts(row(u), "span.tty")])
    .toEqual([["ttyJob"], ["ttyJob"], `${line}; needs you: 1 open question`, line, ["apt"]]);
});

test("where its jobs could not be read, an idle session's row says it may wait on one, and the rail which host's and why", () => {
  const u = { jobs_unread: "sed is not on PATH" }, why = "its jobs could not be read, so it may wait on one that does not show: sed is not on PATH";
  expect([marks(u), says(u), texts(row(u), "span.runs")]).toEqual([["jobsUnread"], `idle, nothing on its page waits on you; ${why}`, ["?"]]);
  expect(jobsUnread([unit("a", u), unit("b", u), unit("c", { host: "laptop" })])).toBe("the jobs on pc could not be read: sed is not on PATH");
});

test("a session ready to hand off is marked so, unless a prompt came after its handoff", () => {
  const offer = (over = {}) => ({ handoff: { offer: "hand-off" as const, ...over } });
  expect([marks(offer()), says(offer()), marks(offer({ behind: true })), marks(offer({ unheard: true })), marks({ ...offer(), state: "busy" })])
    .toEqual([["handoff"], "idle, nothing on its page waits on you; ready to hand off", [], [], []]);
});

test("an ended session has no mark, and one whose host does not answer says what it was when last read", () => {
  expect([mark(unit("a", { state: "ended" }), null).props.dataset, marks({ unreachable: { at: null } })]).toEqual([undefined, ["unreachable"]]);
  expect(says({ unreachable: { at: null }, host: "laptop", state: "busy" })).toBe("laptop does not answer, when it was working");
});

// ---- the lists

test("the pins come first, over no heading, then each project's sessions under its own", () => {
  const units = [unit("p", { number: 1, place: 1, project: "beta" }), unit("b", { number: 2, project: "beta" }), unit("a", { number: 3, project: "alpha" }), unit("n", { number: 4, project: null })];
  expect(order(listed(rail({ units })))).toEqual(["p", "# alpha", "a", "# beta", "b", "# no project", "n"]);
  expect(order(listed(rail({ units, view: { ...VIEW, group: "" } })))).toEqual(["p", "b", "a", "n"]);
});

test("a heading folds its rows to their count, and a click on it opens or shuts it", () => {
  const units = [unit("a", { number: 1 }), unit("b", { number: 2 })], shut = listed(rail({ units, folded: new Set(["project:alpha"]) }));
  expect([order(shut), all(div(shut), "button.fold")[0]!.props.ariaExpanded, click(div(shut), "button.fold")]).toEqual([["# alpha2"], "false", { fold: "project:alpha" }]);
  expect(all(div(listed(rail({ units }))), "button.fold")[0]!.props.ariaExpanded).toBe("true");
});

test("under the numbered stand the silent hosts' sessions, the loose pages, the ended and those set aside", () => {
  const units = [unit("l", { host: "laptop", unreachable: { at: null } }), unit("loose", { session: null }), unit("e", { state: "ended" }), unit("s", { dismissed: true }),
    unit("se", { dismissed: true, state: "ended" })];
  const silent = [{ host: "laptop", unreachable: { at: null, slow: true } }];
  expect(order(besides(rail({ units, silent })))).toEqual(["# laptop answers too slowly", "l", "# no session", "loose", "# ended", "e", "# set aside", "s", "se"]);
  expect(order(besides(rail({ silent })))).toEqual(["# laptop answers too slowly"]);
});

// ---- those that closed unexpectedly

const AT = NOW - 600, died = (key: string, over: Partial<Placed> = {}) => unit(key, { state: "ended", killed: { at: AT, cause: "out of memory" }, resume: "opus", ...over });

test("those that closed unexpectedly stand in a list of their own, the last first, one pinned, set aside or off the list among them, and in no other", () => {
  const units = [died("p", { number: 1, place: 1, killed: { at: AT - 5, cause: "x" } }), died("a"), died("s", { dismissed: true, killed: { at: AT + 5, cause: "y" } }),
    died("o", { dismissed: true, unlisted: true, killed: { at: AT + 9, cause: "z" } }), unit("e", { state: "ended" })];
  const r = rail({ units });
  expect([order(killed(r)), order(listed(r)), order(besides(r))]).toEqual([["# closed unexpectedly", "o", "s", "a", "p"], ["p"], ["# ended", "e"]]);
  expect([order(killed(rail({ units, folded: new Set(["killed"]) }))), killed(rail({ units: units.slice(4) }))]).toEqual([["# closed unexpectedly4"], []]);
});

test("...each saying when and of what, a click on it or its button resuming it, and one that takes it off as read", () => {
  const rows = div(killed(rail({ units: [died("a")] })));
  expect([texts(rows, "span.when"), texts(rows, "span.cause")]).toEqual([[dayClock(AT * 1000)], ["out of memory"]]);
  expect([click(rows, "a.nav"), click(rows, "button.resume"), click(rows, "button.mark-read", "mark read")]).toEqual([{ resume: "a" }, { resume: "a" }, { read: "a" }]);
});

test("...and one whose host does not answer is gone to, with nothing to do of it there", () => {
  const rows = div(killed(rail({ units: [died("a", { unreachable: { at: 5 }, host: "laptop" })] })));
  expect([click(rows, "a.nav"), all(rows, "span.died-acts button")]).toEqual([{ go: "a" }, []]);
});

test("a host that records none is named over them, its command copied by a click, also with none to list or the rows folded", () => {
  const missed = ["pc", "laptop"], alone = killed(rail({ missed })), folded = killed(rail({ missed, units: [died("a")], folded: new Set(["killed"]) }));
  expect(alone.map((x) => text(x))).toEqual(["closed unexpectedly", "not recording on pc, laptopsystemctl --user start killed-sessions"]);
  expect(all(div(alone), "span").find((x) => x.props.do)!.props.do).toEqual({ copy: "systemctl --user start killed-sessions" });
  expect(folded.map((x) => x.props.className)).toEqual(["section", "kills-missed"]);
});

test("the detail of one that closed unexpectedly says so, on which host where there are several, with what it is called", () => {
  const u = died("a", { called: "k7m4" }), says = `${dayClock(AT * 1000)}`;
  expect([text(peek(u, null, false)[1]!), text(peek(u, null, true)[1]!)]).toEqual([`closed unexpectedly at ${says}: out of memory`, `closed unexpectedly at ${says} on pc: out of memory`]);
  expect(click(div(peek(u, null, false)), "span.called")).toEqual({ copy: "k7m4" });
});

test("a session another one started names that one", () => {
  expect([texts(row({ started_by: "k7m4" }), "span.starter"), texts(row({ started_by: "" }), "span.starter")]).toEqual([["by k7m4"], []]);
});

test("the ended list shows its five latest and the unit you are in, the rest folded under how many more", () => {
  const units = Array.from({ length: 8 }, (_, i) => unit(`e${i}`, { state: "ended" })), rows = besides(rail({ units, current: "e7" }));
  expect(order(rows)).toEqual(["# ended", "e0", "e1", "e2", "e3", "e4", "e7", "2 more"]);
  expect(click(div(rows), "button.more")).toEqual({ ended: true });
  expect(order(besides(rail({ units, endedUnfolded: true }))).at(-1)).toBe("fewer");
});

test("one taken off the list leaves it, its row there a while longer to put it back", () => {
  const units = [unit("s", { dismissed: true, unlisted: true })];
  expect([order(besides(rail({ units }))), order(besides(rail({ units, leaving: new Set(["s"]) })))]).toEqual([[], ["# set aside", "s"]]);
});

test("the search's rows go to what they name from there, the one enter goes to marked, and say what is left to read", () => {
  const hits = [unit("a"), unit("b")], rows = foundRows(rail(), hits, "b", [["pc", 0], ["laptop", 12]]);
  expect(all(div(rows), "a.picked").map((b) => b.props.do)).toEqual([{ pick: "b" }]);
  expect([text(rows.at(-1)!), texts(div(foundRows(rail(), [], null, [])), "div.found-none")]).toEqual(["reading laptop's transcripts, 12 to go", ["no session matches"]]);
});

const start = (over: Partial<Start> = {}): Start => ({ ask: "k1", host: "pc", project: "/home/a/repos/.alpha/", shown: "~/repos/.alpha", harness: "claude", profile: "work", model: "opus", effort: "high",
  mode: "auto", prompt: "Mend it\nall of it", phase: "environment", unit: null, error: null, ...over });

test("a start has a row in the project its session will join, saying what its host is at", () => {
  const rows = listed(rail({ starts: [start()], units: [unit("a", { number: 1 })] }));
  expect([order(rows), texts(div(rows), "span.phase")]).toEqual([["# alpha", "a", "Mend it"], ["loading the project's environment"]]);
  const waiting = listed(rail({ starts: [start({ phase: "reading", title: "Linked session", prompt: "" })] }));
  expect([order(waiting), texts(div(waiting), "span.phase")]).toEqual([["# alpha", "Linked session"], ["started, waiting for the hub to read it"]]);
});

test("a session waited for in its next context keeps the one row it has", () => {
  expect(order(listed(rail({ starts: [start({ phase: "reading", unit: "b", listed: true })], units: [unit("a", { number: 1 })] })))).toEqual(["# alpha", "a"]);
});

test("a failed start says why, and offers the form again until a session came of it, and its dismissal", () => {
  const error = "not started: no such model; pick another", failed = div(listed(rail({ starts: [start({ error })] })));
  expect([texts(failed, "span.phase"), click(failed, "button.again"), click(failed, "button.close", "dismiss")]).toEqual([["not started: no such model"], { again: "k1" }, { dismiss: "k1" }]);
  expect(all(failed, "button.nav")[0]!.props.title).toBe(`failed start: ${error}\n~/repos/.alpha · claude · work · opus · high · auto\nfirst prompt: Mend it\nall of it`);
  const landed = div(listed(rail({ starts: [start({ error, unit: "a" })], units: [unit("a", { number: 1 })] })));
  expect([all(landed, "button.again"), click(landed, "div.failed a.nav")]).toEqual([[], { go: "a" }]);
});

test("every session of a host moves to another by a click asked again, offered while this host and another answer", () => {
  const both = { answering: ["pc", "laptop"] };
  expect([hostMoves(rail()), hostMoves(rail({ answering: ["laptop"] }))]).toEqual([[], []]);
  expect(click(div(hostMoves(rail(both))), "button", "move laptop's")).toEqual({ move: ["laptop", "pc"] });
  expect(texts(div(hostMoves(rail({ ...both, moving: "pc>laptop" }))), "button.armed")).toEqual(["move every idle or ended session of pc to laptop? again to confirm"]);
});

test("a row's detail holds what the row has no room for, its tree and whole session id copied by a click", () => {
  const detail = div(peek(unit("a1b2c3d4-0000", { tree: "map-columns", repo: "alpha", status_line: "waiting for CI", started: NOW, title: "A long title" }), null, false));
  expect(detail.children.map((c) => text(c)).slice(0, 3)).toEqual(["A long title", "waiting for CI", "idle, nothing on its page waits on you"]);
  expect([click(detail, "span.tree"), click(detail, "span.session")]).toEqual([{ copy: "map-columns" }, { copy: "a1b2c3d4-0000" }]);
  expect(text(peek(unit("x", { session: null, state: "" }), null, false)[1]!)).toBe("pages no session opened");
});

test("a rail list patches only the rows that changed and reuses every unchanged row across updates, reorders, and size changes", () => {
  const keyed = (rows: El<RailDo>[]) => rows.map((el, i) => ({ key: rowKey(el, i), json: JSON.stringify(el) }));
  const num: Record<string, number> = { a: 1, b: 2, c: 3 };
  const make = (ctxB: number, order = ["a", "b", "c"]) => keyed(listed(rail({
    units: order.map((id) => unit(id, { number: num[id]!, context: id === "b" ? { used_percentage: ctxB, total_input_tokens: ctxB * 100 } : null })),
  })));
  const first = make(10);
  expect(planList(first, make(10))).toEqual({ sameOrder: true, changed: [] });
  expect(planList(first, make(55))).toEqual({ sameOrder: true, changed: [2] });
  expect(planList(first, make(55, ["c", "a", "b"]))).toEqual({ sameOrder: false, keep: [0, 3, 1, null] });
  expect(planList(first, make(10, ["a", "c"]))).toEqual({ sameOrder: false, keep: [0, 1, 3] });
  expect([
    rowKey(killed(rail({ units: [unit("k1", { killed: { at: NOW, cause: "oom" } })], missed: ["pc"] }))[1]!, 1),
    rowKey(killed(rail({ units: [unit("k1", { killed: { at: NOW, cause: "oom" } })] }))[1]!, 1),
    rowKey(listed(rail({ starts: [start()] }))[1]!, 1),
    rowKey(hostMoves(rail({ answering: ["pc", "laptop"] }))[0]!, 0),
    rowKey(hostMoves(rail({ answering: ["pc", "laptop"] }))[1]!, 1),
    rowKey(h("button", { className: "more" }), 0),
    rowKey(h("div", {}), 4),
  ]).toEqual(["kills-missed", "k:k1", "s:k1", "h2:hosts", "m:laptop>pc", "more", "i:4"]);
});
