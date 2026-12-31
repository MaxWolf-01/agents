// The history: which commits are selected, and the lens on them. A run is a stretch of selected commits with no unselected one between them; each
// shows as one diff, from before its first commit to after its last.
import type { Commit, FileDiff, Source, Texts } from "./data.ts";
import { viewOf, type View } from "./files.ts";
import { applyHunks } from "./hunks.ts";
import { diffHunks } from "./linediff.ts";

/** Every commit of the page, as "<source's place>:<short id>", source by source, oldest first. */
export const historyIds = (sources: readonly Source[]): string[] => sources.flatMap((s, si) => (s.commits ?? []).map((c) => `${si}:${c.short}`));

/** The selection after a click on a commit, as in a file manager, and where a Shift-click's range starts from then on. */
export function clicked(ids: readonly string[], selected: ReadonlySet<string>, anchor: string | null, id: string, by: { ctrl: boolean; shift: boolean }): { selected: Set<string>; anchor: string | null } {
  const next = new Set(by.ctrl ? selected : []);
  if (by.shift && anchor != null) {
    const [a, b] = [ids.indexOf(anchor), ids.indexOf(id)].sort((m, n) => m - n) as [number, number];
    ids.slice(a, b + 1).forEach((i) => next.add(i));
    return { selected: next, anchor };
  }
  if (by.ctrl && next.has(id)) next.delete(id); else next.add(id);
  return { selected: next, anchor: id };
}
/** The commit after the selected ones, or before them; from the full diff the first, or the last. null past either end. */
export function stepped(ids: readonly string[], selected: ReadonlySet<string>, dir: number): string | null {
  const at = [...selected].map((id) => ids.indexOf(id)).sort((a, b) => a - b);
  return ids[!at.length ? (dir > 0 ? 0 : ids.length - 1) : dir > 0 ? at.at(-1)! + 1 : at[0]! - 1] ?? null;
}
/** The selection an address names, and the address of one; the commits no longer in the history are left out. */
export function fromHash(hash: string, ids: readonly string[]): Set<string> {
  const m = hash.match(/^#lens=(.+)$/);
  return new Set(m ? m[1]!.split(",").filter((id) => ids.includes(id)) : []);
}
export const hashOf = (selected: ReadonlySet<string>): string => (selected.size ? "#lens=" + [...selected].join(",") : "");

/** Where a file of a lens is from: its source, the run by name, and its path. */
export interface OnCommits {
  si: number;
  name: string;
  path: string;
}
/** "@0.abc1234..def5678:path" read; null for the key of a file of the full diff. The source's number leads only on a page of several sources
 * (`many`), so a short id of digits alone never reads as one. */
export function lensOf(fileKey: string, many: boolean): OnCommits | null {
  const m = fileKey.match(many ? /^@(\d+)\.([^:]+):(.*)$/ : /^@()([^:]+):(.*)$/);
  return m && { si: +m[1]! || 0, name: m[2]!, path: m[3]! };
}
/** The selection that shows a run again; null once its commits are gone from the history. */
export function runSelection({ si, name }: Pick<OnCommits, "si" | "name">, ids: readonly string[]): Set<string> | null {
  const [a, b = a] = name.split("..").map((short) => ids.indexOf(`${si}:${short}`)) as [number, number?];
  return a < 0 || b < 0 ? null : new Set(ids.slice(a, b + 1));
}
/** The key of a file a commit changed, in the run on screen that holds the commit; null where the run leaves it as it was. */
export const fileIn = (sources: readonly RunSource[], { si, short, path }: { si: number; short: string; path: string }): string | null =>
  sources.find((s) => s.srcIndex === si && s.run.some((c) => c.short === short))?.files.find((f) => f.path === path || f.oldPath === path)?.key ?? null;

// ---- the lens's diff
//
// The page carries each commit's own diff, with the blob ids of the two sides of every file it changes. A run of one commit shows git's diff
// unchanged. For a longer run the page replays the run's changes onto each file as it was before them, and diffs the two versions itself.

/** A run as a section of the page. */
export interface RunSource extends Source {
  kind: "lens";
  srcIndex: number;
  name: string;
  run: Commit[];
}
export function lensView(sources: readonly Source[], selected: ReadonlySet<string>, texts: Texts, context = 3): View<RunSource> {
  const many = sources.length > 1, runs = sources.flatMap((s, si) =>
    runsOf((s.commits ?? []).flatMap((c, i) => (selected.has(`${si}:${c.short}`) ? [i] : []))).map(([i, j]) => runSource(s, si, i, j, texts, context)));
  return viewOf(runs, (s, _, path) => `@${many ? s.srcIndex + "." : ""}${s.name}:${path}`);
}
function runsOf(picked: number[]): [number, number][] {
  const runs: [number, number][] = [];
  for (const i of picked) runs.at(-1)?.[1] === i - 1 ? runs.at(-1)![1] = i : runs.push([i, i]);
  return runs;
}
function runSource(s: Source, si: number, i: number, j: number, texts: Texts, context: number): RunSource {
  const run = s.commits!.slice(i, j + 1), first = run[0]!, alone = i === j;
  return { label: s.label, kind: "lens", detail: alone ? first.subject : `${run.length} commits`, srcIndex: si, name: alone ? first.short : `${first.short}..${run.at(-1)!.short}`,
    ...(s.root !== undefined && { root: s.root }), run, files: alone ? ofOneCommit(s, first, texts) : composeRun(s, i, j, texts, context), commits: null };
}
function ofOneCommit(s: Source, c: Commit, texts: Texts): FileDiff[] {
  const files = structuredClone(c.files), version = versions(s, texts);
  for (const f of files) {
    const lines = version(newKey(c, f));
    if ((f.status === "modified" || f.status === "renamed") && f.hunks.length && lines) { f.content = lines; f.length = lines.length; }
  }
  return files;
}
/** A file version goes by its blob id; the working tree's side of a file, which has none, by commit and path. */
const newKey = (c: Commit, f: FileDiff): string | null => (f.status === "deleted" ? null : f.blobs![1] || `${c.short}:${f.path}`);
type Version = (key: string | null) => string[] | false;
const VERSIONS = new WeakMap<Source, Version>();
/** Reads a file version as lines; false where the page has no text of it (binary, or over the size limit). The texts hold the versions no commit
 * in the list produces, and each of the others comes of the diff of the first commit that produced it, applied to the version it started from. */
function versions(s: Source, texts: Texts): Version {
  const known = VERSIONS.get(s);
  if (known) return known;
  const producer = new Map<string, FileDiff>(), memo = new Map<string, string[] | false>();
  for (const c of s.commits!) for (const f of c.files) {
    const key = newKey(c, f);
    if (key && !producer.has(key)) producer.set(key, f);
  }
  const version: Version = (key) => {
    if (key == null) return false;
    const had = memo.get(key);
    if (had !== undefined) return had;
    memo.set(key, false);   // what a version with no text comes to where its history leads back to it: a rename alone, a change taken back
    let v: string[] | false = false;
    const f = producer.get(key);
    if (key in texts) v = texts[key]!;
    else if (f) {
      const old = f.status === "added" ? [] : version(f.blobs![0]);
      v = !f.binary && Array.isArray(old) && applyHunks(old, f.hunks);
    }
    memo.set(key, v);
    return v;
  };
  VERSIONS.set(s, version);
  return version;
}
const OVERLAP = "These commits were made on different versions of this file, and their changes overlap, so the page cannot put them together. Select them one at a time to see each change.";
const TOO_BIG = "This file is over the size limit, so the page carries no text of it to combine these commits with. Select them one at a time to see each change.";
/** A run's diff, file by file: the file as it was before the first commit in the run that changes it, against that version with the run's changes
 * to the file replayed onto it in order, as cherry-picking them would. A commit made on exactly the version reached so far, as on a branch in one
 * line, gives its own result; one made elsewhere has its diff applied loosely. What an unselected commit changed stays out either way. */
function composeRun(s: Source, i: number, j: number, texts: Texts, context: number): FileDiff[] {
  const version = versions(s, texts);
  // path after the run -> the path before it, and the run's changes to the file in order
  const chains = new Map<string, { from: string; steps: { c: Commit; f: FileDiff }[] }>();
  for (const c of s.commits!.slice(i, j + 1)) for (const f of c.files) {
    const was = f.status === "renamed" ? f.oldPath! : f.path;
    const chain = chains.get(was) ?? { from: was, steps: [] };
    chains.delete(was);
    chain.steps.push({ c, f });
    chains.set(f.path, chain);
  }
  const files: FileDiff[] = [];
  for (const [path, { from, steps }] of chains) {
    const first = steps[0]!.f, last = steps.at(-1)!.f;
    let key = first.status === "added" ? null : first.blobs![0];   // the blob the replayed version is, while it is one
    const old = key == null ? null : version(key);
    let now = old, overlap = false;
    for (const { c, f } of steps) {
      if (f.status === "deleted") { now = null; key = null; continue; }
      if (f.status === "added" || (key != null && key === f.blobs![0])) { key = newKey(c, f); now = version(key); continue; }
      key = null;
      if (now === false || f.binary) { now = false; continue; }
      now = applyHunks(now ?? [], f.hunks, true);
      if (now === false) overlap = true;
    }
    if (old === null && now === null) continue;   // came and went inside the run
    const status = old === null ? "added" : now === null ? "deleted" : from !== path ? "renamed" : "modified";
    const f: FileDiff = { path: status === "deleted" ? from : path, oldPath: status === "renamed" ? from : null, status, mode: last.mode || "100644",
      adds: 0, dels: 0, binary: false, lang: last.lang ?? null, hunks: [], key: "" };
    if (old === false || now === false) {
      f.binary = steps.some((st) => st.f.binary);
      if (!f.binary) f.why = overlap ? OVERLAP : TOO_BIG;
    } else {
      f.hunks = diffHunks(old ?? [], now ?? [], context);
      if (!f.hunks.length && status === "modified") continue;   // these commits undo each other here
      for (const hk of f.hunks) for (const ln of hk.lines) { if (ln[0] === 1) f.adds++; if (ln[0] === 2) f.dels++; }
      if (f.hunks.length && status !== "added" && status !== "deleted") { f.content = now!; f.length = now!.length; }
    }
    files.push(f);
  }
  return files;
}
