// What differs between two lines, and between two versions of a file.
import type { Hunk, Line } from "./data.ts";

/** From a character to the one past the last. */
export type Span = [from: number, to: number];

/** The words that differ, as spans of each line. */
export function wordDiff(a: string, b: string): [Span[], Span[]] {
  const words = (s: string) => [...s.matchAll(/\w+|\s+|[^\w\s]/g)].map((m): [string, number] => [m[0], m.index]);
  const ta = words(a), tb = words(b);
  let p = 0; while (p < ta.length && p < tb.length && ta[p]![0] === tb[p]![0]) p++;
  let q = 0; while (q < ta.length - p && q < tb.length - p && ta[ta.length - 1 - q]![0] === tb[tb.length - 1 - q]![0]) q++;
  const ma = ta.slice(p, ta.length - q), mb = tb.slice(p, tb.length - q);
  const span = (t: [string, number][]): Span[] => (t.length ? [[t[0]![1], t.at(-1)![1] + t.at(-1)![0].length]] : []);
  if (ma.length * mb.length > 40000) return [span(ma), span(mb)];
  const common = Array.from({ length: ma.length + 1 }, () => new Uint16Array(mb.length + 1));
  for (let i = ma.length - 1; i >= 0; i--) for (let j = mb.length - 1; j >= 0; j--)
    common[i]![j] = ma[i]![0] === mb[j]![0] ? common[i + 1]![j + 1]! + 1 : Math.max(common[i + 1]![j]!, common[i]![j + 1]!);
  const ra: Span[] = [], rb: Span[] = [];
  const push = (spans: Span[], [word, at]: [string, number]) => {
    if (spans.length && spans.at(-1)![1] >= at) spans.at(-1)![1] = at + word.length; else spans.push([at, at + word.length]);
  };
  let i = 0, j = 0;
  while (i < ma.length && j < mb.length) {
    if (ma[i]![0] === mb[j]![0]) { i++; j++; }
    else if (common[i + 1]![j]! >= common[i]![j + 1]!) push(ra, ma[i++]!);
    else push(rb, mb[j++]!);
  }
  while (i < ma.length) push(ra, ma[i++]!);
  while (j < mb.length) push(rb, mb[j++]!);
  return [ra, rb];
}

type Op = [kind: 0 | 1 | 2, a: number | null, b: number | null];
/** A line diff as git would print it: hunks with `ctx` lines of context. */
export function diffHunks(a: readonly string[], b: readonly string[], ctx: number): Hunk[] {
  let pre = 0, suf = 0;
  while (pre < a.length && pre < b.length && a[pre] === b[pre]) pre++;
  while (suf < a.length - pre && suf < b.length - pre && a[a.length - 1 - suf] === b[b.length - 1 - suf]) suf++;
  const ops: Op[] = [];
  for (let k = 0; k < pre; k++) ops.push([0, k, k]);
  for (const [kind, x, y] of myers(a.slice(pre, a.length - suf), b.slice(pre, b.length - suf))) ops.push([kind, x == null ? null : x + pre, y == null ? null : y + pre]);
  for (let k = suf; k > 0; k--) ops.push([0, a.length - k, b.length - k]);
  const changes = ops.flatMap((op, k) => op[0] ? [k] : []);
  const hunks: Hunk[] = [];
  for (let c = 0; c < changes.length;) {
    let end = c;
    while (end + 1 < changes.length && changes[end + 1]! - changes[end]! <= 2 * ctx + 1) end++;
    const from = Math.max(0, changes[c]! - ctx), to = Math.min(ops.length, changes[end]! + ctx + 1);
    const lines = ops.slice(from, to).map(([kind, x, y]): Line => [kind, kind === 1 ? null : x! + 1, kind === 2 ? null : y! + 1, kind === 1 ? b[y!]! : a[x!]!]);
    const oldBefore = ops.slice(0, from).filter((op) => op[0] !== 1).length, newBefore = ops.slice(0, from).filter((op) => op[0] !== 2).length;
    const hasOld = lines.some((ln) => ln[1] != null), hasNew = lines.some((ln) => ln[2] != null);
    hunks.push({ os: oldBefore + (hasOld ? 1 : 0), ns: newBefore + (hasNew ? 1 : 0), header: "", lines });
    c = end + 1;
  }
  return hunks;
}
/** Myers' O(ND) diff over lines, each block of changes in git's order: removals, then additions. When the trace would take too much memory, the
 * whole middle becomes one removal and one addition. */
function myers(a: readonly string[], b: readonly string[]): Op[] {
  const n = a.length, m = b.length, max = n + m, off = max + 1;
  const replace = (): Op[] => [...a.map((_, x): Op => [2, x, null]), ...b.map((_, y): Op => [1, null, y])];
  if (!n || !m) return replace();
  const v = new Int32Array(2 * max + 3), trace: Int32Array[] = [];
  let found = -1;
  for (let d = 0; d <= max && found < 0; d++) {
    if ((d + 1) * v.length > 1e7) return replace();
    trace.push(v.slice());
    for (let k = -d; k <= d; k += 2) {
      let x = k === -d || (k !== d && v[off + k - 1]! < v[off + k + 1]!) ? v[off + k + 1]! : v[off + k - 1]! + 1;
      let y = x - k;
      while (x < n && y < m && a[x] === b[y]) { x++; y++; }
      v[off + k] = x;
      if (x >= n && y >= m) { found = d; break; }
    }
  }
  const ops: Op[] = [];
  let x = n, y = m;
  for (let d = found; d > 0; d--) {
    const vd = trace[d]!, k = x - y;
    const pk = k === -d || (k !== d && vd[off + k - 1]! < vd[off + k + 1]!) ? k + 1 : k - 1;
    const px = vd[off + pk]!, py = px - pk;
    while (x > px && y > py) ops.push([0, --x, --y]);
    if (pk === k + 1) ops.push([1, null, --y]); else ops.push([2, --x, null]);
  }
  while (x > 0 && y > 0) ops.push([0, --x, --y]);
  ops.reverse();
  for (let s = 0; s < ops.length;) {
    if (!ops[s]![0]) { s++; continue; }
    let e = s;
    while (e < ops.length && ops[e]![0]) e++;
    ops.splice(s, e - s, ...ops.slice(s, e).sort((p, q) => q[0] - p[0] || (p[1] ?? p[2])! - (q[1] ?? q[2])!));
    s = e;
  }
  return ops;
}
