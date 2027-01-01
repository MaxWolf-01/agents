// The box under a session's page: what it says of its session and offers it, what a key and a press in it do, and what it says of what came of them.
import type { GoesOn, Handoff } from "./contract.ts";
import { leftWords, paneWords, stillRun, type Closing } from "./aside.ts";
import { onWords, picks, type Choice, type OnPart } from "./goeson.ts";
import { keyIn, type Net } from "./hosts.ts";
import { ACT_ICONS, icon } from "./icons.ts";
import { needs, type Placed } from "./rail.ts";
import { copyWords, forkedWords, forkTitle, killedWords, notAnswering, paneRefusal, releasedWords, resumeTitle } from "./sessions.ts";
import { dayClock } from "./times.ts";
import { h, type El } from "./view.ts";

/** What a click under the box does: `alone` sends its words without the answers staged on the session page, `fork` forks from the copy, whose
 * pull at that time you saw where it names one. */
export type BoxDo = { alone: true } | { resume: true } | { fork: number | null } | { go: string } | { resumeOn: string };
export interface Box {
  u: Placed | null | undefined;
  net: Net;
  /** The hosts whose hubs answer, and every unit the tab knows. */
  answering: readonly string[];
  units: readonly Pick<Placed, "unit">[];
  /** Whether enter sends, which on a touch screen makes a new line. */
  enter: boolean;
}

/** Whether the box sends, and what it says where it does not. Nothing goes to a session blocked in its terminal: what it waits on (a
 * permission prompt, a question, a dialog) is answered there. */
export function boxState(u: Box["u"], enter = true, manyHosts = false): { state: "none" | "blocked" | "working" | "waiting"; say: string; title?: string } {
  const none = (say: string) => ({ state: "none" as const, say });
  if (!u?.session) return none("");
  if (u.forked) return none(forkedWords(u.forked));
  if (u.released) return none(releasedWords(u.released));
  if (u.unreachable) return none(`${notAnswering(u.host, u.unreachable)}${u.copy ? `. ${copyWords(u.copy)}` : ", so nothing reaches the session until it does."}`);
  if (u.killed) return none(`the session ${killedWords(u, manyHosts)}.`);
  if (u.state === "ended") return none("the session has ended, so there is nothing to type into.");
  if (u.untyped) return none(`No input box: ${u.untyped}.`);
  if (!u.pane) return none("No input box. The session runs in no tmux pane, so the hub has nowhere to type; answer it in its terminal.");
  const where = u.pane.includes(":") ? `tmux session ${u.pane.split(":")[0]}` : `tmux pane ${u.pane}`, working = u.state === "busy";
  if (u.state === "waiting") return { state: "blocked", say: `blocked in its terminal (${u.waiting_for ?? "waiting"}). Answer it in ${where}; nothing is sent from here meanwhile.` };
  return { state: working ? "working" : "waiting", say: "", title: `${enter ? "enter" : "↑"} types into ${where}${working ? ", queued as typing there would be" : ""}` };
}
const button = (textContent: string, does: BoxDo, title?: string, className = "resume-now"): El<BoxDo> =>
  h("button", { type: "button", className, textContent, do: does, ...(title && { title }) });
/** What a session that takes no words here can be made to do instead. */
function instead({ u, net, answering, units }: Box): El<BoxDo>[] {
  if (!u?.session) return [];
  const known = (host: string, session: string) => { const at = keyIn(net, host, session); return units.some((x) => x.unit === at) ? at : null; };
  const there = u.forked ? known(u.forked.on, u.forked.session) : u.released ? known(u.released.to, u.session) : null, to = u.released?.to;
  if (u.forked) return there ? [button("go to the fork", { go: there })] : [];
  if (to && there) return [button(`go to it on ${to}`, { go: there })];
  if (to) return answering.includes(to) ? [button(`resume on ${to}`, { resumeOn: to }, `${to} takes the session over from its copy, and resumes it under its own id`)] : [];
  if (u.unreachable) return u.copy ? [button(`fork onto ${net.home}`, { fork: null }, forkTitle(u, net.home))] : [];
  return u.state === "ended" ? [button("resume", { resume: true }, resumeTitle(u))] : [];
}
/** What stands under the box: what it says of its session, the answers staged on the session's page, and what else can be done. */
export function under(b: Box, staged: number): (El<BoxDo> | string)[] {
  const { state, say } = boxState(b.u, b.enter, b.net.peers.length > 0), key = b.enter ? "enter" : "↑";
  return [...(say ? [say] : []), ...(staged && state !== "none" ? [
    h("span", { className: "staged", textContent: `${say ? " · " : ""}${staged} staged: ${key} shows them with your text, ${key} again sends both` }),
    button("send the text alone", { alone: true }, "ctrl+enter; the answers stay staged", "alone")] : []), ...instead(b)];
}
/** A reply on the session's page to a question you asked: the turn it was asked in, your words there, and what you type under them. */
export interface Reply {
  id: string;
  from: string;
  quote: string;
  words: string;
}
export type ReplyDo = { goTo: string } | { takeOut: string };
/** What stands over a reply's field: the quote, which leads to its question, and the way to take the reply out. */
export const replyHead = ({ id, from, quote }: Reply): El<ReplyDo>[] => [
  h("button", { type: "button", className: "quoted", title: "go to the question, in its turn", do: { goTo: id } },
    h("span", { className: "from", textContent: from }), h("span", { className: "words", textContent: quote })),
  h("button", { type: "button", className: "out", title: "take the reply out; the question stays in the list of what you asked", ariaLabel: "take the reply out", do: { takeOut: id } }, icon(ACT_ICONS.close))];

/** The words of its jump and close over it, null where the session runs in no pane; none of its acts reaches a host that does not answer. */
export function panesOf(u: Box["u"]): { jump: string; close: string; reached: boolean } | null {
  const n = u?.state === "ended" ? 0 : u?.panes?.length ?? 0;
  return n ? { jump: n > 1 ? `jump · ${n} panes` : "jump", close: n > 1 ? String(n) : "", reached: !u!.unreachable } : null;
}
export const needsYou = (u: Box["u"], current: string | null): boolean => !!u && !!needs(u, current);

// ---- the handoff
export type OfferDo = { read: string } | { confirm: true } | { handOff: Handoff; as: Asks; on?: GoesOn } | { pick: OnPart };
/** What a press asks of the hub: what the box offers, or to take a kept hand-off back. */
export type Asks = Handoff["offer"] | "take-back";
const OFFERS: Record<Handoff["offer"], { button: string; title: string }> = {
  "hand-off": { button: "hand off", title: "/clear in the session's pane, and a fresh context picks this handoff up" },
  update: { button: "update", title: "asks the session to bring its handoff up to date and commit it" },
  write: { button: "write handoff", title: "no handoff yet: asks the session to write its handoff and commit it" },
};
export const offerOf = (u: Box["u"]): Handoff | null => (u?.unreachable ? null : u?.handoff ?? null);
/** Which offer it is: a refused hand-off stays said while the box offers what it offered then. */
export const offerKey = (u: Box["u"]): string => JSON.stringify(offerOf(u) && [offerOf(u)!.offer, offerOf(u)!.path, offerOf(u)!.at, !!offerOf(u)!.behind, !!offerOf(u)!.unheard, !!offerOf(u)!.background, offerOf(u)!.jobs, offerOf(u)!.kept]);
export const working = (u: Box["u"]): boolean => u?.state !== "idle";
/** What a kept hand-off goes on in, where that was picked, and waits for. */
function waitsFor(u: Box["u"], o: Handoff, choice: Choice | null): string {
  const until = [working(u) && "its turn has ended", (o.behind || o.offer !== "hand-off") && "its handoff is up to date", o.unheard && "what it left running has ended"].filter(Boolean);
  const to = o.kept!.on ? ` to ${onWords(o.kept!.on, choice?.harnesses)}` : "";
  return until.length ? `hands off${to} once ${until.join(" and ")}` : o.kept!.held ? `not handed off yet: ${o.kept!.held}` : `handing off${to}`;
}
/** What decides how the offer is drawn. */
export const offerShows = (u: Box["u"], confirming: boolean, choice: Choice | null = null, on: GoesOn = {}): string =>
  `${offerKey(u)} ${working(u)} ${confirming} ${JSON.stringify(choice && picks(choice, on))}`;
/** To hand off from its committed handoff, else to have the session write one or update one edited since its commit; the handoff's link opens
 * it, to be read first. A handoff a prompt came after is still handed off from, once a second click confirms it (`confirming`, after the
 * first), and offered to update beside that; so is one from a session whose command left running would tell the new context nothing of its
 * end, with no update. While it is at work, a press on hand off is kept instead, with nothing to confirm, as it waits for a fresh handoff;
 * a kept one says what it waits for, and is taken back. Beside hand off stands what it goes on in (`choice`), `on` what of it was picked: one that
 * goes on in something else ends what the session left running, so it is kept until that has ended, as one pressed at work is. */
export function offerRow(u: Box["u"], confirming = false, choice: Choice | null = null, on: GoesOn = {}): El<OfferDo>[] {
  const o = offerOf(u), jobs = o?.jobs ?? [];
  if (!o) return [];
  const changes = !!choice && Object.keys(on).length > 0, chosen: El<OfferDo>[] = choice ? picks(choice, on) : [];
  const handsOff = changes ? `ends the session's process and starts ${onWords({ ...on, harness: on.harness ?? o.harness! }, choice!.harnesses)} in its pane, where a fresh context picks this handoff up` : OFFERS["hand-off"].title;
  const go = (as: Handoff["offer"], title = OFFERS[as].title): El<OfferDo> => h("button", { type: "button", textContent: OFFERS[as].button, title, do: { handOff: o, as, ...(as === "hand-off" && changes && { on }) } });
  const request = (as: "update" | "write"): El<OfferDo> => working(u) && o.kept?.asked ? h("span", { textContent: `asked to ${as} it, which waits its turn` }) : go(as);
  const back = (textContent: string, title: string) => h("button", { type: "button", className: "behind", textContent, title, do: { handOff: o, as: "take-back" as const } });
  const failed = o.kept?.failed ? [h("span", { className: "failed", textContent: `not handed off: ${o.kept.failed}` }), back("dismiss", "you have read it")] : [];
  const carried = jobs.length ? [h("span", { className: "carries", textContent: `carries ${jobs.length} job${jobs.length > 1 ? "s" : ""}`,
    title: `a hand-off carries these to the new context, which the pickup line names:\n${jobs.map((j) => `${j.command} (${j.job})`).join("\n")}` })] : [];
  const waits = o.kept?.waits ? [h("span", { textContent: waitsFor(u, o, choice) }), back("take back", "the session is not handed off")] : null;
  if (!o.path) return [...failed, ...carried, ...(waits ?? []), request("write")];
  const link = h("a", { href: o.url!, textContent: "handoff", title: `${o.path}\n${o.behind ? "written before your last message" : o.offer === "update" ? "edited since its commit" : "committed"}`, do: { read: o.url! } });
  const update = o.behind || o.offer === "update" ? [request("update")] : [];
  if (waits) return [link, ...carried, ...waits, ...update];
  const keptUntil = working(u) ? "its turn has ended" : changes && o.background ? "what it left running has ended" : "";
  if (keptUntil && o.offer === "hand-off") return [...failed, link, ...carried, go("hand-off", `once ${keptUntil} and its handoff is up to date: ${handsOff}`), ...chosen, ...update];
  if (!o.behind && !o.unheard) return [...failed, link, ...carried, ...(update.length ? update : [go(o.offer, handsOff), ...chosen])];
  const asks = h("button", { type: "button", className: "behind", textContent: confirming ? "hand off anyway? again to confirm" : OFFERS["hand-off"].button,
    title: `${o.unheard ? "a command it left running still runs, and the new context will not hear of its end\n" : ""}${handsOff}`,
    do: confirming ? { handOff: o, as: "hand-off" as const, ...(changes && { on }) } : { confirm: true as const } });
  return [...failed, link, ...carried, asks, ...chosen, ...update];
}

// ---- keys and presses
/** What a key in the box does; null where it is the field's own. A key held down sends nothing: it would send the review it opened before
 * you read it. */
export function boxKey(e: { key: string; ctrlKey: boolean; shiftKey: boolean; altKey: boolean; metaKey: boolean; repeat: boolean }, enter: boolean, reviewing: boolean):
  "send" | "alone" | "leave review" | "nothing" | null {
  if (e.shiftKey || e.altKey || e.metaKey) return null;
  if (e.key === "Escape" && !e.ctrlKey && reviewing) return "leave review";
  if (e.key !== "Enter" || !(enter || e.ctrlKey)) return null;
  return e.repeat ? "nothing" : e.ctrlKey ? "alone" : "send";
}
const COMMAND = /^\/[\w:-]+(\s|$)/;
/** What a send does. With answers staged on the session page, the first opens the page's review, which shows them with the box's words
 * below, and the next sends what it shows; with replies alone, which the box shows itself, the first sends; `alone` sends the words and leaves the answers staged. A slash command goes alone too, since
 * Claude Code reads one only at a message's start. Where the last send is `stuck` in the session's input box and the words are still those,
 * it presses Enter there, as typing them again would put them in a second time. */
export function sends(text: string, { stuck = null, alone = false, reviewing = false, staged = 0, replies = 0 }: { stuck?: string | null; alone?: boolean; reviewing?: boolean; staged?: number; replies?: number } = {}):
  "enter" | "batch" | "review" | "words" | null {
  if (stuck !== null && text === stuck) return "enter";
  if (!alone && reviewing) return "batch";
  if (!alone && (staged || replies) && !COMMAND.test(text)) return staged ? "review" : "batch";
  return text.trim() ? "words" : null;
}
/** The batch staged on the session's page with the box's words below it, as one message. */
export const batchWith = (batch: string, typed: string): string => [batch, typed.trim()].filter(Boolean).join("\n\n");

/** A close asked for and not confirmed: until when, and whether it closes what still runs. */
export type Closes = { until: number; force: boolean } | null;
/** What a press on close does. The first asks to be confirmed, saying what of the session still runs, which only the second kills. */
export function closePress(u: Box["u"], armed: Closes, clock: number): { refused: string } | { ask: string[] } | { close: true; force: boolean } {
  const why = paneRefusal(u);
  return why ? { refused: `not closed: ${why}` } : armed && clock <= armed.until ? { close: true, force: armed.force } : { ask: u!.runs ?? [] };
}
export const closeAsks = (u: Box["u"], runs: string[]): string => runs.length ? `not closed: ${stillRun(runs)}; again to close it anyway, all of it`
  : `close ${(u?.panes.length ?? 0) > 1 ? `all ${u!.panes.length} panes` : "its pane"}, shell and all? again to confirm`;

// ---- what came of it: a line under the box, for as long as it says, a refusal in the alarm colour
export interface Said {
  text: string;
  refused?: boolean;
  ms?: number;
}
/** What keeps a line under the box: the time it is said for, or, a refused hand-off, the offer that was refused, until the box offers
 * another; null while that is not known yet. */
export type Held = { until: number } | { offer: string | null } | null;
export const stays = (held: Held, u: Box["u"], clock: number): boolean => !!held && ("until" in held ? clock < held.until : held.offer === null || held.offer === offerKey(u));
interface Answer extends Closing {
  ok: boolean;
  error?: string;
  pane?: string;
}
const refused = (text: string, ms?: number): Said => ({ text, refused: true, ...(ms && { ms }) });
const LONG = 8000;
export const sentSaid = (a: Answer & { stuck?: boolean }, staged = 0): Said => a.stuck ? refused(`not sent: ${a.error} · Enter here presses Enter there`)
  : !a.ok ? refused(`not sent: ${a.error}`) : { text: `sent to tmux pane ${a.pane}${staged ? ` · ${staged} staged, not sent` : ""}` };
/** What is said while the hub works on a press. */
export const askingWords = (as: Asks, u: Box["u"], changes = false): string => as === "take-back" ? "taking the hand-off back" : as !== "hand-off" ? `asking the session to ${as} its handoff`
  : working(u) ? "keeping the hand-off for the end of its turn" : changes && offerOf(u)?.background ? "keeping the hand-off until what it left running has ended" : changes ? "handing off: what you picked starts in its pane, then picks up the handoff" : "handing off: /clear, then the new context picks up the handoff";
/** What a hand-off came to where it did not end in the new context, whose `unit` the answer names: a step refused after the /clear started it
 * is for that one's box to say; one kept or taken back, its offer says. */
export const handedSaid = (a: Answer & { asked?: string; queued?: boolean; unit?: string }, as: Asks): Said | null =>
  a.ok ? (!a.asked ? null : a.queued ? { text: `asked the session to ${a.asked} its handoff; it is at work, so the request waits its turn there`, ms: LONG }
      : { text: `asked the session to ${a.asked} its handoff; read it before you hand off` })
    : refused(`${as === "take-back" ? "not taken back" : as === "hand-off" || a.unit ? "not handed off" : "not asked"}: ${a.error}`);
/** Where a hand-off's answer leaves you: in the session its /clear started, though a step after that was refused, else where you are. */
export const handed = (a: Answer & { asked?: string; queued?: boolean; unit?: string }, as: Asks): { to: string | null; said: Said | null; refused: boolean } =>
  ({ to: a.unit ?? null, said: handedSaid(a, as), refused: !a.ok });
export const jumpedSaid = (a: Answer & { client?: string; of?: number }): Said => a.ok
  ? { text: `tmux client ${a.client} is on pane ${a.pane}${(a.of ?? 1) > 1 ? ` (one of ${a.of})` : ""}; switch to the terminal` } : refused(`not gone to: ${a.error}`);
export const closedSaid = (a: Answer): Said => a.ok ? { text: `closed ${paneWords(a.closed ?? [])}${leftWords(a)}; resume the session from its row once it has ended` }
  : refused(`not closed: ${a.error}${a.closed?.length ? `; closed ${a.closed.join(", ")} before it` : ""}`);
/** A close the hub refused since the session went to work meanwhile asks again, saying what runs, and the press after closes that too. */
export const closedDoes = (a: Answer & { runs?: string[] }): { ask: string[] } | { said: Said } => (a.runs?.length ? { ask: a.runs } : { said: closedSaid(a) });
/** Started in a window, a session may still register there. */
const notStarted = (a: Answer, not: string, on = ""): Said => refused(a.pane ? `started${on}, unconfirmed: ${a.error}` : `${not}${on}: ${a.error}`);
const RAN_WITH: Record<string, string> = { model: "model", effort: "effort", mode: "permission mode" };
/** With what the resume restored of how the session last ran, and what it left to the base harness. */
export function resumedSaid(a: Answer & { restored?: { model?: string; effort?: string; mode?: string }; defaulted?: string[] }): Said {
  if (!a.ok) return notStarted(a, "not resumed");
  const { model, effort, mode } = a.restored ?? {}, left = (a.defaulted ?? []).map((k) => RAN_WITH[k]);
  const on = [model && `on ${model}`, effort && `at ${effort} effort`, mode && `in ${mode} mode`].filter(Boolean).join(", ");
  return { text: `resumed in tmux pane ${a.pane}${on && ` ${on}`}${left.length ? `; its ${left.join(" and ")} recorded nowhere in its transcript, so the base harness's default` : ""}`, ms: LONG };
}
export const resumedOnSaid = (a: Answer, to: string): Said => notStarted(a, "not resumed", ` on ${to}`);
export const forkedSaid = (a: Answer): Said => notStarted(a, "not forked");
/** The copy a fork would start from may be behind its session, so it asks, naming the pull. */
export const forkAsks = (a: Answer & { confirm: { at: number } }): { said: Said; go: El<BoxDo> } =>
  ({ said: { text: `${a.error}: pulled at ${dayClock(a.confirm.at * 1000)}. Fork from it all the same?`, ms: 15000 }, go: button("fork anyway", { fork: a.confirm.at }) });
export const profileMovedSaid = (a: Answer & { moved?: unknown }, name: string): Said => !a.moved ? refused(`not moved: ${a.error}`)
  : a.ok ? { text: `moved to profile ${name}, resumed in tmux pane ${a.pane}`, ms: LONG }
  : refused(`moved to profile ${name}, but ${a.pane ? "started unconfirmed" : "not resumed"}: ${a.error}`, 10000);
/** A move to another host that did not end there. */
export const movedSaid = (a: Answer & { taken?: unknown[]; pulled?: string }, to: string): Said | null => !a.ok ? refused(`not moved: ${a.error}`)
  : a.taken?.length ? null : refused(`released to ${to}, which takes it over at its resume: ${a.pulled}`, 10000);
/** Every session of one host moved to another, each refused named. */
export function hostMovedSaid(a: Answer & { taken?: unknown[]; released?: unknown[]; pulled?: string; refused?: { title: string; error: string }[] }, from: string, to: string): string {
  if (!a.ok) return `nothing moved from ${from} to ${to}: ${a.error}`;
  const taken = a.taken?.length ?? 0, more = (a.released?.length ?? 0) - taken;
  return `moved ${taken} of ${from}'s sessions to ${to}${more > 0 ? `; ${more} more released, taken over at their resume: ${a.pulled}` : ""}`
    + (a.refused?.length ? `; refused: ${a.refused.map((r) => `${r.title} (${r.error})`).join("; ")}` : "");
}
/** What a launch's host is at: the shell of the new window, or of the session's own pane, loading the project's environment, however long that
 * takes, then the base harness starting there. */
export const launchWords = (phase: string, inPane = false): string | undefined => ({
  environment: `the ${inPane ? "pane's new shell" : "new tmux window's shell"} is loading the project's environment; the session starts once it has`,
  session: `started in ${inPane ? "its pane" : "a new tmux window"}, waiting for the session to register there`,
})[phase];
