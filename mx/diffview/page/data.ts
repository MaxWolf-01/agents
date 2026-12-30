// What diffview writes into a page (build in mx/bin/diffview), and what the page adds to it.

export type Status = "added" | "deleted" | "modified" | "renamed" | "untouched";
/** 0 a line both versions have, 1 one added, 2 one removed; its number in the old version and in the new; its text. */
export type Line = readonly [kind: 0 | 1 | 2, old: number | null, now: number | null, text: string];
/** Lines around a change; `os` and `ns` are the numbers it starts at in the old version and in the new. */
export interface Hunk {
  os: number;
  ns: number;
  header: string;
  lines: Line[];
  /** How git names it, kept as it is when the hunk is widened (files.ts). */
  at?: string;
  label?: string;
}
export type Side = "old" | "new";
export interface ImageVersion {
  type: string;
  /** null where the source has no readable copy. */
  size: number | null;
  /** Left out where the version is too big for a page. */
  src?: string;
  /** Set once the browser has decoded it, or failed to. */
  w?: number;
  h?: number;
  broken?: boolean;
}
export interface FileDiff {
  path: string;
  oldPath: string | null;
  status: Status;
  mode: string | null;
  adds: number;
  dels: number;
  binary: boolean;
  lang: string | null;
  hunks: Hunk[];
  /** The text its gaps open from, by its key in the packed texts: `old` the old version, `text` this one; and how many lines this one has. */
  old?: string;
  text?: string;
  length?: number;
  image?: Partial<Record<Side, ImageVersion>>;
  /** The blob ids of its two sides, on a commit's file. */
  blobs?: [string, string];
  /** The view's own name for the file (files.ts). */
  key: string;
  /** This version's lines, once a gap was opened. */
  content?: string[];
  /** The hunks as they were before the whole file was opened. */
  before?: Hunk[] | undefined;
  /** Why a card has no lines, where it is no binary file. */
  why?: string;
}
export interface Commit {
  short: string;
  author: string;
  date: string;
  subject: string;
  body: string;
  files: FileDiff[];
}
export interface Source {
  label: string;
  kind: "git" | "paths" | "lens";
  detail: string;
  root?: string;
  spec?: string;
  files: FileDiff[];
  commits: Commit[] | null;
}
export interface Note {
  id: number;
  text: string;
  path?: string;
  line?: number;
  end?: number;
  side?: Side | "diff";
  source?: string;
  /** The comment it answers. */
  re?: number;
  /** On the whole diff. */
  whole?: boolean;
  /** The file key of the comment it answers, where that one was written on selected commits. */
  lensKey?: string;
}
export interface Comment {
  id: number;
  /** The file it is on, as the view it was written in names it; WHOLE for the whole diff. */
  fileKey: string;
  /** The hunk it is on, -1 for one on the whole file or the whole diff. */
  hi: number;
  side: Side | "hunk" | "file" | "diff";
  start: number;
  end: number;
  text: string;
  excerpt: string[];
  /** The note it answers. */
  re?: number;
}
/** What the file beside the page holds. */
export interface StateFile {
  savedAt?: number;
  /** The page that wrote it, and the version of the file it had seen. */
  writer?: string;
  since?: number | null;
  comments?: Comment[];
  nextId?: number;
  verdict?: [number, boolean][];
  seen?: [number, string][];
  /** The reader's own marks, in a file written while they were kept in it. */
  viewed?: string[];
  expand?: [string, Opened][];
}
/** The context opened around a file's hunks: how many lines above and below each, and whether the whole file is open. */
export interface Opened {
  h: Record<string, [number, number]>;
  all: boolean;
}
export interface Size {
  files: number;
  adds: number;
  dels: number;
}
export interface Data {
  title: string;
  generated: string;
  sources: Source[];
  /** The texts and the commits' diffs, deflated; gone once unpacked. */
  packed?: string;
  /** Left out by a render from before it was recorded. */
  size?: Size;
  context?: number;
  imageLimit: number;
  summary: string;
  summaryPending: boolean;
  notes: Note[];
  agentResolved: number[];
  agentText: string;
  saved: StateFile | null;
  key: string;
  session: string;
  resume: string;
  /** The command that watches its sources again; empty where none did. */
  restart: string;
}
/** The packed texts, by key. */
export type Texts = Record<string, string[]>;
/** The file key of what is on the whole diff. */
export const WHOLE = "";
