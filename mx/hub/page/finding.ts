// Finding a session by its title, a name it had, what it is called or an id, as fzf finds a line.
import type { Placed } from "./rail.ts";

/** A session a person started that no unit holds, from its host's index of them. */
export interface Indexed {
  unit: string;
  host: string;
  session: string;
  title: string;
  short: string;
  account: string;
  last: number;
  state: "ended";
  number: null;
  called?: string;
  indexed: true;
}
/** Every id a session has had and every name, as its host's records have them. */
export interface Known {
  ids?: string[];
  names?: string[];
}
export type Findable = (Placed & { indexed?: undefined }) | Indexed;

/** What the query finds, the best first, or null where it is empty.
 *
 * A session is found by its title, a name it had, what it is called and every id it has: every term of the query (a space splits them) is in
 * one of them whole, or in the title as fzf finds it, its characters in that order, gaps allowed; case aside. An id matches only whole: a
 * short term's letters scattered over a hex session id would match nearly every session.
 *
 * The code or the id the whole query is comes first, then one it starts, as a lookup by id; then those holding more of the terms whole, so a
 * title with the word typed comes before one that only scatters its letters; then the numbered, the rest of the rail, the ended and those no
 * unit holds, the latest first; fzf's rank breaks a tie. */
export function found<U extends Findable>(query: string, sessions: readonly U[], recordOf: (u: U) => Known | undefined): U[] | null {
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return null;
  const whole = terms.join(" ");
  const known = sessions.map((u, at) => {
    const record = recordOf(u), said = (xs: (string | null | undefined)[]) => xs.filter((x): x is string => !!x);
    const ids = said([u.session, u.short, u.called, ...(record?.ids ?? [])]).map((id) => id.toLowerCase()), names = said([u.title, ...(record?.names ?? [])]);
    const holds = (t: string) => names.some((name) => name.toLowerCase().includes(t)) || ids.some((id) => id.includes(t));
    const line = [...names, ...ids].join(" "), scores = terms.map((t) => fzfScore(line, t));
    return { u, at, hit: terms.every((t, i) => scores[i] !== null && (holds(t) || fzfScore(u.title, t) !== null)), byId: ids.includes(whole) ? 2 : ids.some((id) => id.startsWith(whole)) ? 1 : 0,
      wholes: terms.filter(holds).length, group: u.indexed ? 3 : u.state === "ended" ? 2 : u.number ? 0 : 1,
      score: scores.reduce<number>((a, b) => a + (b ?? 0), 0), length: line.length };
  });
  return known.filter((k) => k.hit).sort((a, b) => b.byId - a.byId || b.wholes - a.wholes || a.group - b.group || (b.u.last ?? 0) - (a.u.last ?? 0)
    || b.score - a.score || a.length - b.length || a.at - b.at).map((k) => k.u);
}

/** The pick is a session, not a place in the list, so a rail that reorders under it leaves it where it was. */
export const pickedIn = <U extends Findable>(hits: readonly U[], picked: string | null): U | undefined => hits.find((u) => u.unit === picked) ?? hits[0];
/** What the arrow keys pick, staying within the list. */
export const movedPick = <U extends Findable>(hits: readonly U[], picked: string | null, step: 1 | -1): string | null =>
  hits[Math.max(0, Math.min(hits.length - 1, hits.indexOf(pickedIn(hits, picked)!) + step))]?.unit ?? null;

/** The items whose line every term matches, those `first` holds for first, then as fzf ranks them: the higher score, then the shorter line;
 * then the order they came in. */
export const fzfRank = <T>(items: readonly T[], terms: readonly string[], lineOf: (item: T) => string, first: (item: T) => boolean): T[] =>
  items.flatMap((item, at) => {
    const line = lineOf(item), scores = terms.map((t) => fzfScore(line, t));
    return scores.includes(null) ? [] : [{ item, at, first: +first(item), score: scores.reduce<number>((a, b) => a + b!, 0), length: line.length }];
  }).sort((a, b) => b.first - a.first || b.score - a.score || a.length - b.length || a.at - b.at).map((x) => x.item);

// fzf's score of a term in a line, or null where its characters are not in the line in order: its FuzzyMatchV2 with
// the default scheme, as fzf 0.74 has them (src/algo/algo.go). A matched character scores, more where a word starts
// (after a space more than after a delimiter, more than after other punctuation, then a camelCase hump or a digit
// after a letter) and more again for the term's first; a run of matched characters keeps its first one's bonus; a
// gap costs 3 to open and 1 for each character after.
const FZF = { match: 16, gapStart: -3, gapExtension: -1, boundary: 8, boundaryWhite: 10, boundaryDelimiter: 9, nonWord: 8,
  camel123: 7, consecutive: 4, firstCharMultiplier: 2 };
const WHITE = 0, NONWORD = 1, DELIMITER = 2, LOWER = 3, UPPER = 4, LETTER = 5, NUMBER = 6;
const classOf = (c: string) => /\p{Ll}/u.test(c) ? LOWER : /\p{Lu}/u.test(c) ? UPPER : /\p{N}/u.test(c) ? NUMBER : /\p{L}/u.test(c) ? LETTER
  : /\s/.test(c) ? WHITE : "/,:;|".includes(c) ? DELIMITER : NONWORD;
function bonusFor(before: number, here: number): number {
  if (here >= NONWORD && before === WHITE) return FZF.boundaryWhite;
  if (here >= NONWORD && before === DELIMITER) return FZF.boundaryDelimiter;
  if (here >= NONWORD && before === NONWORD) return FZF.boundary;
  if ((before === LOWER && here === UPPER) || (before !== NUMBER && here === NUMBER)) return FZF.camel123;
  return here === NONWORD || here === DELIMITER ? FZF.nonWord : here === WHITE ? FZF.boundaryWhite : 0;
}
function fzfScore(line: string, term: string): number | null {
  const chars = [...line], P = [...term], M = P.length, T = chars.map((c) => c.toLowerCase());
  // the first place each of the term's characters can go, in order, and the last place its last one can
  const F: number[] = [];
  for (let i = 0; i < T.length && F.length < M; i++) if (T[i] === P[F.length]) F.push(i);
  if (F.length < M) return null;
  const B = chars.map((c, i) => bonusFor(i ? classOf(chars[i - 1]!) : WHITE, classOf(c))), last = T.lastIndexOf(P[M - 1]!);
  // H[j]: the best score of the term's characters so far within the line's first j+1, the last of them at j or before; C[j]: the run of
  // matched characters ending at j
  let H = new Array<number>(T.length).fill(0), C = new Array<number>(T.length).fill(0), inGap = false, best = 0;
  for (let j = F[0]!; j <= last; j++) {
    const hit = T[j] === P[0], before = j > F[0]! ? H[j - 1]! : 0;
    H[j] = hit ? FZF.match + B[j]! * FZF.firstCharMultiplier : Math.max(before + (inGap ? FZF.gapExtension : FZF.gapStart), 0);
    if (hit) C[j] = 1;
    inGap = !hit;
    if (M === 1 && hit) best = Math.max(best, H[j]!);
  }
  for (let i = 1; i < M; i++) {
    const over = H, runs = C, from = F[i]!;
    H = new Array<number>(T.length).fill(0);
    C = new Array<number>(T.length).fill(0);
    inGap = false;
    for (let j = from; j <= last; j++) {
      const gapped: number = (j > from ? H[j - 1]! : 0) + (inGap ? FZF.gapExtension : FZF.gapStart);
      let matched = 0, run = 0;
      if (T[j] === P[i]) {
        let b = B[j]!;
        run = runs[j - 1]! + 1;
        matched = over[j - 1]! + FZF.match;
        if (run > 1) {
          const opened = B[j - run + 1]!;
          if (b >= FZF.boundary && b > opened) run = 1; // a word start breaks the run
          else b = Math.max(b, FZF.consecutive, opened);
        }
        if (matched + b < gapped) [matched, run] = [matched + B[j]!, 0];
        else matched += b;
      }
      C[j] = run;
      inGap = matched < gapped;
      H[j] = Math.max(matched, gapped, 0);
      if (i === M - 1) best = Math.max(best, H[j]!);
    }
  }
  return best;
}
