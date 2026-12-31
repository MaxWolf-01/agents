import { expect, test } from "bun:test";
import * as B from "./box.ts";
import { click, NET, texts, unit } from "./fixtures.ts";
import type { Placed } from "./rail.ts";
import { runsBlock } from "./runs.ts";
import { sentTurn, shownAs, stillUnder, type Sent } from "./sent.ts";
import { stateShown } from "./sessions.ts";
import { h, text } from "./view.ts";

/** An idle session in the tmux session `answering`. */
const answering = (over: Partial<Placed> = {}) => unit("u", { pane: "answering:@1.%3", panes: ["%3"], ...over });
const at = (hours: number, minutes: number) => new Date(2026, 9, 14, hours, minutes).getTime() / 1000;
const seen = (u: Placed, over: Partial<B.Box> = {}): B.Box => ({ u, net: NET, answering: ["pc", "laptop"], units: [u], enter: true, ...over });
const line = (b: B.Box, staged = 0) => B.under(b, staged).map((p) => text(p)).join("");
const does = (b: B.Box, reads: string, staged = 0) => click(h("div", {}, ...B.under(b, staged)), "button", reads);

test("the box of an idle session says nothing, its tooltip naming where enter types", () => {
  expect([B.boxState(answering()), line(seen(answering()))]).toEqual([{ state: "waiting", say: "", title: "enter types into tmux session answering" }, ""]);
  expect(B.boxState(answering({ state: "busy", pane: "%7" }), false).title).toBe("↑ types into tmux pane %7, queued as typing there would be");
});

test("a session that takes no words says why, and where to go", () => {
  const says = (over: Partial<Placed>) => { const { state, say } = B.boxState(answering(over)); return [state, say]; };
  expect(says({ state: "waiting", waiting_for: "permission prompt" }))
    .toEqual(["blocked", "blocked in its terminal (permission prompt). Answer it in tmux session answering; nothing is sent from here meanwhile."]);
  expect(says({ pane: null })).toEqual(["none", "No input box. The session runs in no tmux pane, so the hub has nowhere to type; answer it in its terminal."]);
  expect(says({ untyped: "its base harness takes no typing; answer it in its terminal" })).toEqual(["none", "No input box: its base harness takes no typing; answer it in its terminal."]);
  expect(says({ unreachable: { at: null } })).toEqual(["none", "pc does not answer, so nothing reaches the session until it does."]);
  expect(says({ session: null })).toEqual(["none", ""]);
});

test("an ended session offers its resume, one whose host is down a fork from its copy, which asks where the copy may be behind", () => {
  expect(does(seen(answering({ state: "ended" })), "resume")).toEqual({ resume: true });
  const died = answering({ state: "ended", killed: { at: at(9, 5), cause: "out of memory" } });
  expect([line(seen(died)), line(seen(died, { net: { ...NET, peers: [] } })), does(seen(died), "resume")])
    .toEqual(["the session closed unexpectedly at Oct 14, 09:05 on pc: out of memory.resume", "the session closed unexpectedly at Oct 14, 09:05: out of memory.resume", { resume: true }]);
  const down = seen(answering({ host: "laptop", unreachable: { at: null }, copy: { state: "idle", at: at(9, 5) } }), { answering: ["pc"] });
  expect(line(down)).toEndWith("when its turn had ended with nothing left running, so the copy is complete unless someone typed into it since.fork onto pc");
  expect(does(down, "fork onto pc")).toEqual({ fork: null });
  const { said, go } = B.forkAsks({ ok: false, error: "the session was idle, so it may be behind", confirm: { at: Date.now() / 1000 } });
  expect(said.text).toMatch(/so it may be behind: pulled at \d\d:\d\d\. Fork from it all the same\?$/);
  expect(go.props.do).toHaveProperty("fork", expect.any(Number));
});

test("a session forked or released goes on elsewhere: the way there where the tab has it, else its resume on the host it went to", () => {
  const forked = answering({ host: "laptop", forked: { on: "pc", session: "abcdef1234", at: 0, pulled: 0, after: null } });
  expect(line(seen(forked))).toStartWith("forked on pc at");
  expect(B.under(seen(forked), 0)).toHaveLength(1);
  expect(does(seen(forked, { units: [unit("abcdef1234")] }), "go to the fork")).toEqual({ go: "abcdef1234" });
  const released = answering({ unit: "laptop/u", session: "u", host: "laptop", released: { to: "pc", at: 0 } });
  expect(does(seen(released, { units: [unit("u")] }), "go to it on pc")).toEqual({ go: "u" });
  expect(does(seen(released, { units: [] }), "resume on pc")).toEqual({ resumeOn: "pc" });
  expect(B.under(seen(released, { units: [], answering: ["laptop"] }), 0)).toHaveLength(1);
});

test("jump and close stand over the box of a session in a pane, saying how many where there are several", () => {
  expect([B.panesOf(answering()), B.panesOf(answering({ panes: ["%3", "%4"] })), B.panesOf(answering({ panes: [] })), B.panesOf(answering({ state: "ended" }))])
    .toEqual([{ jump: "jump", close: "", reached: true }, { jump: "jump · 2 panes", close: "2", reached: true }, null, null]);
  expect(B.panesOf(answering({ unreachable: { at: 1 } }))?.reached).toBe(false);
});

test("the page's bar says it waits on you only where it needs you, and nothing where the box says what there is to know", () => {
  const says = (over: Partial<Placed>) => stateShown(answering(over), null)?.word ?? null, asks = { questions: 1, todos: 0, unseen: false };
  expect([says({}), says({ needs_you: asks }), says({ state: "busy" }), says({ state: "waiting" }), says({ tty_job: { job: "sudo", command: "x", at: 0 } }), says({ state: "ended" }), says({ pane: null })])
    .toEqual(["idle", "waiting on you", "working", "blocked", "job sudo waits for you", null, null]);
});

// ---- the handoff
const PATH = { path: "/a/handoffs/u.md", url: "/f/a/handoffs/u.md", at: 5 };
const offers = (handoff: Placed["handoff"], confirming = false) => h("div", {}, ...B.offerRow(answering({ handoff }), confirming));

test("the box offers to write a handoff, to hand off from one, and to update one edited since", () => {
  expect(text(offers({ offer: "write" }))).toBe("write handoff");
  expect(text(offers({ offer: "hand-off", ...PATH }))).toBe("handoffhand off");
  expect(text(offers({ offer: "update", ...PATH }))).toBe("handoffupdate");
  expect(click(offers({ offer: "hand-off", ...PATH }), "a")).toEqual({ read: PATH.url });
  expect(click(offers({ offer: "hand-off", ...PATH }), "button")).toMatchObject({ as: "hand-off", handOff: PATH });
  expect(B.offerRow(answering({ handoff: { offer: "write" }, unreachable: { at: 1 } }))).toEqual([]);
});

test("a handoff a prompt came after, or whose session left a command unheard, is handed off from once confirmed", () => {
  const behind = { offer: "hand-off" as const, ...PATH, behind: true }, unheard = { offer: "hand-off" as const, ...PATH, unheard: true };
  expect(text(offers(behind))).toBe("handoffhand offupdate");
  expect(click(offers(behind), "button", "hand off")).toEqual({ confirm: true });
  expect(click(offers(behind, true), "button", "hand off anyway? again to confirm")).toMatchObject({ as: "hand-off" });
  expect([text(offers(unheard)), click(offers(unheard), "button")]).toEqual(["handoffhand off", { confirm: true }]);
});

test("at work the box offers the same, and a press on hand off asks nothing, as it waits for a fresh handoff", () => {
  const at = (handoff: Placed["handoff"], state = "busy") => h("div", {}, ...B.offerRow(answering({ handoff, state })));
  expect([text(at({ offer: "write" })), text(at({ offer: "update", ...PATH })), text(at({ offer: "hand-off", ...PATH }, "waiting"))]).toEqual(["write handoff", "handoffupdate", "handoffhand off"]);
  const behind = at({ offer: "hand-off", ...PATH, behind: true });
  expect([text(behind), click(behind, "button", "hand off")]).toMatchObject(["handoffhand offupdate", { as: "hand-off" }]);
});

test("a request that waits its turn is said where its button was, until the session is idle", () => {
  const at = (handoff: Placed["handoff"], state = "busy") => text(h("div", {}, ...B.offerRow(answering({ handoff: { ...handoff!, kept: { asked: 1 } }, state }))));
  expect([at({ offer: "write" }), at({ offer: "update", ...PATH }), at({ offer: "hand-off", ...PATH, behind: true })])
    .toEqual(["asked to write it, which waits its turn", "handoffasked to update it, which waits its turn", "handoffhand offasked to update it, which waits its turn"]);
  expect(at({ offer: "write" }, "idle")).toBe("write handoff");
});

test("a kept hand-off says what it waits for, and is taken back", () => {
  const kept = (over: object, state = "idle", held?: string) => h("div", {}, ...B.offerRow(answering({ state, handoff: { offer: "hand-off", ...PATH, kept: { waits: 1, ...(held && { held }) }, ...over } })));
  expect(text(kept({}, "busy"))).toBe("handoffhands off once its turn has endedtake back");
  expect(text(kept({ behind: true }, "busy"))).toBe("handoffhands off once its turn has ended and its handoff is up to datetake backupdate");
  expect(text(kept({ unheard: true }))).toBe("handoffhands off once what it left running has endedtake back");
  expect([text(kept({})), text(kept({}, "idle", "the box holds something"))]).toEqual(["handoffhanding offtake back", "handoffnot handed off yet: the box holds somethingtake back"]);
  expect(text(kept({ offer: "write", path: undefined }))).toBe("hands off once its handoff is up to datetake backwrite handoff");
  expect(click(kept({}, "busy"), "button", "take back")).toMatchObject({ as: "take-back" });
});

test("a kept hand-off that stopped after its /clear is said until you dismiss it, beside what the box offers", () => {
  const failed = offers({ offer: "write", kept: { failed: "no new session" } });
  expect(text(failed)).toBe("not handed off: no new sessiondismisswrite handoff");
  expect(click(failed, "button", "dismiss")).toMatchObject({ as: "take-back" });
});

test("a hand-off carries the jobs that still run, each named", () => {
  const jobs = [1, 2].map((n) => ({ job: `bench-${n}`, command: `python bench.py ${n}` })), carries = B.offerRow(answering({ handoff: { offer: "hand-off", ...PATH, jobs } }))[1]!;
  expect([text(carries), carries.props.title?.split("\n").slice(1)]).toEqual(["carries 2 jobs", ["python bench.py 1 (bench-1)", "python bench.py 2 (bench-2)"]]);
});

test("a refused hand-off stays said while the box offers the same", () => {
  const key = (handoff: Placed["handoff"], state = "idle") => B.offerKey(answering({ handoff, state }));
  expect(key({ offer: "write" })).toBe(key({ offer: "write" }, "waiting"));
  expect(key({ offer: "hand-off", ...PATH })).not.toBe(key({ offer: "hand-off", ...PATH, at: 6 }));
  const u = answering({ handoff: { offer: "write" } }), held = { offer: B.offerKey(u) };
  expect([B.stays(held, u, 1e9), B.stays(held, answering(), 0), B.stays({ offer: null }, answering(), 0)]).toEqual([true, false, true]);
  expect([B.stays({ until: 5 }, u, 4), B.stays({ until: 5 }, u, 5), B.stays(null, u, 0)]).toEqual([true, false, false]); // any other line, for its time
});

test("a hand-off refused says whether it was handed off or not asked, one that started the new session said there", () => {
  const said = (a: object, as: B.Asks) => B.handedSaid({ ok: false, error: "a prompt waits", ...a }, as)?.text;
  expect([said({}, "hand-off"), said({}, "write"), said({ unit: "u2" }, "write")]).toEqual(["not handed off: a prompt waits", "not asked: a prompt waits", "not handed off: a prompt waits"]);
  expect([said({ ok: true, asked: "write" }, "write"), said({ ok: true, unit: "u2" }, "hand-off")]).toEqual(["asked the session to write its handoff; read it before you hand off", undefined]);
  expect(said({ ok: true, asked: "update", queued: true }, "update")).toBe("asked the session to update its handoff; it is at work, so the request waits its turn there");
  expect([B.handedSaid({ ok: true }, "take-back"), B.handedSaid({ ok: false, error: "none is kept" }, "take-back")?.text]).toEqual([null, "not taken back: none is kept"]);
});

test("while the hub works on a press, the box says at what", () => {
  const says = (as: B.Asks, state = "idle") => B.askingWords(as, answering({ state }));
  expect([says("write", "busy"), says("take-back", "busy"), says("hand-off", "busy"), says("hand-off")]).toEqual(["asking the session to write its handoff", "taking the hand-off back",
    "keeping the hand-off for the end of its turn", "handing off: /clear, then the new context picks up the handoff"]);
});

test("a hand-off leaves you in the session its /clear started, a refusal after that included, else where you are", () => {
  expect(B.handed({ ok: true, unit: "u2" }, "hand-off")).toEqual({ to: "u2", said: null, refused: false });
  expect(B.handed({ ok: false, error: "it took no prompt", unit: "u2" }, "hand-off")).toEqual({ to: "u2", said: { text: "not handed off: it took no prompt", refused: true }, refused: true });
  expect(B.handed({ ok: false, error: "a prompt waits" }, "hand-off")).toMatchObject({ to: null, refused: true });
  expect(B.handed({ ok: true, asked: "write" }, "write")).toMatchObject({ to: null, refused: false });
});

// ---- keys and sends
test("enter sends, held down nothing; shift+enter is the field's, ctrl+enter sends the words alone", () => {
  const key = (over: object, enter = true, reviewing = false) =>
    B.boxKey({ key: "Enter", ctrlKey: false, shiftKey: false, altKey: false, metaKey: false, repeat: false, ...over }, enter, reviewing);
  expect([key({}), key({ repeat: true }), key({ shiftKey: true }), key({ ctrlKey: true }), key({ key: "a" })]).toEqual(["send", "nothing", null, "alone", null]);
  expect([key({}, false), key({ ctrlKey: true }, false)]).toEqual([null, "alone"]); // on a touch screen
  expect([key({ key: "Escape" }, true, true), key({ key: "Escape" })]).toEqual(["leave review", null]);
});

test("with answers staged the first send opens the review and the next sends it; ctrl+enter and a slash command go alone", () => {
  expect([B.sends("hold on", { staged: 2 }), B.sends("hold on", { staged: 2, reviewing: true }), B.sends("", { staged: 2 })]).toEqual(["review", "batch", "review"]);
  expect([B.sends("hold on", { staged: 2, alone: true, reviewing: true }), B.sends("/compact", { staged: 2 }), B.sends("/tmp/x is full", { staged: 2 })]).toEqual(["words", "words", "review"]);
  expect([B.sends("go on"), B.sends(" \n")]).toEqual(["words", null]);
  const b = seen(answering());
  expect(line(b, 2)).toBe("2 staged: enter shows them with your text, enter again sends bothsend the text alone");
  expect(does(b, "send the text alone", 2)).toEqual({ alone: true });
  expect(line(seen(answering({ pane: null })), 2)).not.toContain("staged");
  expect([B.batchWith("Q1: a\nA1: done", " and then deploy "), B.batchWith("Q1: a", " "), B.batchWith("", "")]).toEqual(["Q1: a\nA1: done\n\nand then deploy", "Q1: a", ""]);
});

test("replies alone go at the first send, since the box shows them; ctrl+enter and a slash command leave them, and staged answers are reviewed with them", () => {
  expect([B.sends("", { replies: 1 }), B.sends("and go", { replies: 2 }), B.sends("and go", { replies: 1, staged: 1 })]).toEqual(["batch", "batch", "review"]);
  expect([B.sends("and go", { replies: 1, alone: true }), B.sends("/compact", { replies: 1 }), B.sends("", { replies: 1, alone: true })]).toEqual(["words", "words", null]);
});

test("a reply stands under its quote and its turn, which lead to the question, with a way to take it out", () => {
  const r = { id: "s/t02.1", from: "turn 02", quote: "so who pays?", words: "" }, head = h("div", {}, ...B.replyHead(r));
  expect(text(head)).toBe("turn 02so who pays?");
  expect([click(head, "button.quoted"), click(head, "button.out")]).toEqual([{ goTo: "s/t02.1" }, { takeOut: "s/t02.1" }]);
  expect([B.replyHint(r), B.replyHint({ ...r, quote: "" })]).toEqual(["your reply; empty, the question is asked again", ""]);
});

test("a message stuck in the session's input box gets its enter, changed words go in anew", () => {
  expect([B.sends("go on", { stuck: "go on" }), B.sends("go on now", { stuck: "go on" })]).toEqual(["enter", "words"]);
  expect(B.sentSaid({ ok: false, error: "it waits in the session's input box", stuck: true })).toEqual({ text: "not sent: it waits in the session's input box · Enter here presses Enter there", refused: true });
  expect([B.sentSaid({ ok: true, pane: "%3" }), B.sentSaid({ ok: true, pane: "%3" }, 2)].map((s) => s.text)).toEqual(["sent to tmux pane %3", "sent to tmux pane %3 · 2 staged, not sent"]);
});

// ---- the panes
test("a close asks first, saying what still runs, and closes at a second press before it lapses", () => {
  const two = answering({ panes: ["%3", "%4"] }), busy = answering({ state: "busy", runs: ["its turn"] });
  expect(B.closePress(two, null, 0)).toEqual({ ask: [] });
  expect([B.closeAsks(two, []), B.closeAsks(answering(), []), B.closeAsks(busy, ["its turn"])]).toEqual(["close all 2 panes, shell and all? again to confirm",
    "close its pane, shell and all? again to confirm", "not closed: its turn still runs; again to close it anyway, all of it"]);
  const armed = { until: 5000, force: false };
  expect([B.closePress(two, armed, 4999), B.closePress(two, armed, 5001), B.closePress(busy, { until: 5000, force: true }, 1)]).toEqual([{ close: true, force: false }, { ask: [] }, { close: true, force: true }]);
  expect(B.closePress(answering({ panes: [] }), armed, 1)).toEqual({ refused: "not closed: the session runs in no tmux pane" });
  expect(B.closedSaid({ ok: true, closed: ["%3"], left: ["bench"] }).text).toBe("closed tmux pane %3; job bench still runs in its own tmux session; resume the session from its row once it has ended");
});

test("a close the hub refused, the session at work since, asks again with what runs, and the press after closes that too", () => {
  expect(B.closedDoes({ ok: false, error: "its turn still runs", runs: ["its turn"] })).toEqual({ ask: ["its turn"] });
  expect(B.closedDoes({ ok: false, error: "no tmux server runs" })).toEqual({ said: { text: "not closed: no tmux server runs", refused: true } });
  expect(B.closedDoes({ ok: true, closed: ["%3"], runs: [] })).toHaveProperty("said");
});

// ---- what came of it
test("a resume says what it restored and what it left to the base harness, and one that may still register that it started", () => {
  expect(B.resumedSaid({ ok: true, pane: "%3", restored: { model: "claude-opus-5-5", effort: "high" }, defaulted: ["mode"] }).text)
    .toBe("resumed in tmux pane %3 on claude-opus-5-5, at high effort; its permission mode recorded nowhere in its transcript, so the base harness's default");
  expect([B.resumedSaid({ ok: false, error: "gone" }), B.resumedSaid({ ok: false, error: "slow", pane: "%3" }), B.resumedOnSaid({ ok: false, error: "gone" }, "pc")].map((s) => s.text))
    .toEqual(["not resumed: gone", "started, unconfirmed: slow", "not resumed on pc: gone"]);
});

test("a move says how far it came", () => {
  const profile = (a: object) => B.profileMovedSaid({ ok: false, error: "busy", ...a }, "work").text;
  expect([profile({}), profile({ moved: true }), profile({ moved: true, pane: "%3" }), profile({ moved: true, ok: true, pane: "%3" })]).toEqual(["not moved: busy",
    "moved to profile work, but not resumed: busy", "moved to profile work, but started unconfirmed: busy", "moved to profile work, resumed in tmux pane %3"]);
  expect([B.movedSaid({ ok: true, taken: [1] }, "pc"), B.movedSaid({ ok: true, taken: [], pulled: "no route" }, "pc")?.text])
    .toEqual([null, "released to pc, which takes it over at its resume: no route"]);
  expect(B.hostMovedSaid({ ok: true, taken: [1, 2], released: [1, 2, 3], pulled: "no route", refused: [{ title: "Two", error: "at work" }] }, "pc", "laptop"))
    .toBe("moved 2 of pc's sessions to laptop; 1 more released, taken over at their resume: no route; refused: Two (at work)");
});

// ---- what was sent, on the session's page until the page shows it
const DROP = "/home/a/.cache/container-hub/drops/u/20261014-171130-image.png";
const sent = (words: string, over: Partial<Sent> = {}): Sent => ({ text: words, at: at(12, 0) * 1000, seen: 0, ...over });
const under = (m: Sent, yours: string[], ended: string[] = []) => stillUnder([m], { yours, ended }).length === 1;

test("a message sent stays at the top until the page shows it, an older one of the same words not counting", () => {
  const m = sent("go on\nbut leave the tests", { seen: 1 }), older = "go onbut leave the tests";
  expect([under(m, []), under(m, [older]), under(m, [older, older]), under(m, [older, `${older} and the docs`])]).toEqual([true, true, false, false]);
  expect(shownAs({ yours: [older, "other"], ended: [] }, m.text)).toBe(1);
});

test("...as Claude Code keeps it: a file's path as the image it attached, a long paste wrapped", () => {
  expect(under(sent(`${DROP}\n\nis this a bug`), ["[Image #1]is this a bug"])).toBe(false);
  expect(under(sent("a long paste"), ['<pasted_content id="1">a long paste</pasted_content>'])).toBe(false);
});

test("...or shows a turn that ended after it was sent, whatever it shows of its words", () => {
  const ended = (minutes: number) => new Date(at(12, minutes) * 1000).toISOString();
  expect([under(sent("fix it"), [], [ended(-1)]), under(sent("fix it"), [], [ended(1)])]).toEqual([true, false]);
});

test("it shows as the turn under way: the words with their breaks, and what the session does with them", () => {
  const turn = (over: Partial<Placed>, ...list: Sent[]) => sentTurn(list, answering(over)), m = sent("go on\nbut leave the tests\n\nthen stop");
  const p = turn({}, m), message = p.children[1] as any;
  expect(message.children[1].children[0].children).toEqual([h("p", {}, "go on", h("br"), "but leave the tests"), h("p", {}, "then stop")]);
  expect(texts(p, "p.head")).toEqual(["you · 12:00 · not taken up yet"]);
  const state = (over: Partial<Placed>) => [turn(over, m).props.dataset?.["state"], texts(turn(over, m), "span.state")[0]];
  expect([state({ state: "busy" }), state({ state: "waiting", waiting_for: "a dialog" })]).toEqual([["working", "working on it"], ["blocked", "blocked in its terminal (a dialog)"]]);
  expect(texts(turn({}, m, sent("x")), "p.head")).toEqual(["you · 12:00 · 2 messages · not taken up yet"]);
});

test("a slash command its base harness refused says so, one refused before it went not", () => {
  const refused = (when: number) => answering({ refused: [{ command: "/wrp", at: when, says: "Unknown command: /wrp. Did you mean /wrap?" }] });
  const after = sentTurn([sent("/wrp")], refused(at(12, 1)));
  expect([after.props.dataset, texts(after, "p.refused")]).toEqual([{ state: "refused" }, ["not run: Unknown command: /wrp. Did you mean /wrap?"]]);
  expect(texts(sentTurn([sent("/wrp")], refused(at(11, 0))), "p.refused")).toEqual([]);
});

test("a long message is folded to its first lines, a click unfolding it", () => {
  const long = sent(Array.from({ length: 30 }, (_, i) => `paragraph ${i} of a long message`).join("\n\n"));
  expect([texts(sentTurn([long], answering()), "button"), texts(sentTurn([long], answering(), true), "button")]).toEqual([["show all · 180 words"], ["show less"]]);
  expect(click(sentTurn([long], answering()), "button")).toEqual({ unfold: true });
});

// ---- what it waits on
test("an idle session's page lists each run it waits on, and the watchers after them", () => {
  const now = at(12, 0), job = (what: string, command: string, ago: number, watcher = false) => ({ what, command, at: now - ago, watcher });
  const background = [job("review-watch", "diffview --watch", 1800, true), job("backend-wait", "dispatch wait backend", 720), job("make-3f", "make test", 95)];
  const block = runsBlock(answering({ background }), now)!;
  expect(texts(block, "span.head")).toEqual(["idle · waiting on 2 jobs · 12m"]);
  expect(texts(block, "li")).toEqual(["backend-waitsince 11:48 · 12mdispatch wait backend", "make-3fsince 11:58 · 1mmake test"]);
  expect(texts(block, "p.watching")).toEqual(["also running until stopped: review-watch · 30m"]);
  expect(texts(runsBlock(answering({ background: background.slice(1, 2), state: "busy" }), now)!, "span.head")).toEqual(["working · also running backend-wait · 12m"]);
  expect([runsBlock(answering({ background: background.slice(0, 1) }), now), runsBlock(answering({ background, state: "ended" }), now)]).toEqual([null, null]);
});

test("jobs that could not be read are said, whatever else it waits on", () => {
  const block = runsBlock(answering({ jobs_unread: "perl has to be on PATH" }), 0)!;
  expect([texts(block, "span.head"), texts(block, "p.unread")]).toEqual([["idle · its jobs could not be read"], ["it may wait on one that does not show: perl has to be on PATH"]]);
});
