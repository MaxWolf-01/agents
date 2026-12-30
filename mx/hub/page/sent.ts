// What the box sent that the session page does not show yet, since the page renders your messages only as a turn ends: shown meanwhile at the
// top of the page's turns as the turn under way, until a render shows them, or shows a turn that ended after they were sent (the session takes
// a message sent while it works into the turn under way).
import type { Placed } from "./rail.ts";
import { clock } from "./times.ts";
import { h, type El } from "./view.ts";

export interface Sent {
  text: string;
  /** In epoch ms. */
  at: number;
  /** How many messages the page showed that read as this one when it was sent, so an older one of the same words does not count as it. */
  seen: number;
}
/** What a session page shows: the words of each of your messages, and when each of its turns ended, as the page has it. */
export interface PageShows {
  yours: readonly string[];
  ended: readonly string[];
}

/** A message without what Claude Code keeps otherwise than typed: a file's path in it as the image it attached ([Image #2]), a long paste
 * wrapped in <pasted_content>; and without its spaces, since the page has its line breaks as markup. */
const bare = (text: string): string => text.replace(/<\/?pasted_content\b[^>]*>/g, "").replace(/\[Image[^\]]*\]/g, "").replace(/\S*\/container-hub\/drops\/\S*/g, "").replace(/\s+/g, "");
/** How many messages of the page read as this one. Of two where the later extends the first, as a resubmission does, the page shows only the
 * later, so one that starts with it counts. */
export const shownAs = (page: PageShows, text: string): number => page.yours.filter((m) => bare(m).startsWith(bare(text))).length;
export const stillUnder = (list: readonly Sent[], page: PageShows): Sent[] =>
  list.filter((m) => shownAs(page, m.text) <= m.seen && !page.ended.some((at) => Date.parse(at) > m.at));

/** The slash command a message is, as a base harness reads one: its first word, where that starts with a slash. */
const command = (text: string): string => /^\/\S+/.exec(text.trim())?.[0] ?? "";
/** What the base harness said to a slash command it refused after the message went; a second of grace, for a host whose clock runs behind the
 * tab's. */
const refusalOf = (u: Placed, m: Sent): string | null => u.refused?.find((r) => r.command === command(m.text) && r.at * 1000 >= m.at - 1000)?.says ?? null;

export type SentDo = { unfold: true };
/** The messages as the turn under way: who and when, what the session is doing with them, then their words, folded to their first lines
 * unless `whole`, and under each its base harness refused, what it said. */
export function sentTurn(list: readonly Sent[], u: Placed, whole = false): El<SentDo> {
  const says = list.map((m) => refusalOf(u, m)), n = list.reduce((sum, m) => sum + m.text.split(/\s+/).filter(Boolean).length, 0);
  const [state, doing] = u.state === "waiting" ? ["blocked", `blocked in its terminal (${u.waiting_for ?? "waiting"})`]
    : u.state === "busy" ? ["working", "working on it"] : says.every(Boolean) ? ["refused", "refused by its base harness"] : ["idle", "not taken up yet"];
  const lines = (p: string) => p.trim().split("\n").flatMap((line, i) => (i ? [h("br"), line] : [line]));
  const message = (m: Sent, i: number): El<SentDo> => h("div", { className: "msg" }, ...m.text.split(/\n[ \t]*\n+/).filter((p) => p.trim()).map((p) => h<SentDo>("p", {}, ...lines(p))),
    ...(says[i] ? [h("p", { className: "refused v-meta", textContent: `not run: ${says[i]}` })] : []));
  return h("section", { id: "hub-sent", ariaLabel: "sent from the hub, no turn has answered it yet", dataset: { state } }, h("span", { className: "mark" }),
    h<SentDo>("div", {}, h("p", { className: "v-meta head" }, h("span", { className: "who", textContent: "you" }),
      ` · ${clock(list[0]!.at)}${list.length > 1 ? ` · ${list.length} messages` : ""} · `, h("span", { className: "state", textContent: doing })),
    h("div", { className: `said-text${whole ? "" : " clamped"}` }, ...list.map(message)),
    h("button", { className: "more v-meta", textContent: whole ? "show less" : `show all · ${n.toLocaleString()} words`, do: { unfold: true } })));
}
