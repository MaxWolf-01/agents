// Where a file's path goes in a field that is typed in while the hub saves the file: the place moves with the text around it, and the cursor
// stays where the typing has it.

/** The place, `from` to `to` in the text as it `was`. */
export interface Place {
  from: number;
  to: number;
  was: string;
}
/** The place after one edit since, as the browser leaves it: the cursor at its end. `ours` says the edit put in the path of a file pasted
 * before this one, which stays ahead of it at the same place. */
export function edited({ from, to, was }: Place, now: string, cursor: number, ours = false): Place {
  if (now === was) return { from, to, was };
  let tail = Math.min(was.length, now.length - cursor), head = 0;
  while (was.slice(was.length - tail) !== now.slice(now.length - tail)) tail--;
  while (head < Math.min(was.length, now.length) - tail && was[head] === now[head]) head++;
  const end = was.length - tail, by = now.length - was.length;
  if (head < to && end > from) { const at = Math.min(head, from); return { from: at, to: at, was: now }; } // typed over: what was typed stays, after the place
  return (from < to ? end <= from : head < from || (head === from && ours)) ? { from: from + by, to: to + by, was: now } : { from, to, was: now };
}
/** The paths at the place, set apart from the words around them, which the session reads as one; and where the selection is then. */
export function putIn({ from, to, was }: Place, paths: readonly string[], selection: readonly [number, number]): { put: string; selection: [number, number] } {
  const put = `${from > 0 && !/\s/.test(was[from - 1]!) ? " " : ""}${paths.join(" ")}${to < was.length && !/\s/.test(was[to]!) ? " " : ""}`;
  const after = (at: number) => (at < from ? at : Math.max(at, to) + put.length - (to - from));
  return { put, selection: [after(selection[0]), after(selection[1])] };
}
