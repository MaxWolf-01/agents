// What the hub tells a served page, and what the page does with it. The hub tells of each save to a page's state file and, for a page --watch
// rebuilds, of each change to the record its watcher keeps beside it.

/** The watcher's record: the build it wrote last, whether it still runs, and whether a repo it read is gone. */
export interface Watch {
  alive: boolean;
  g?: string;
  gone?: boolean;
}
export interface Told {
  type: string;
  url?: string;
  saved?: unknown;
  watch?: Watch;
  /** The page's own template at the hub, and the hub it came from. */
  diffview?: string;
  base?: string;
}
export interface Page {
  /** Its path, and what a host this hub relays puts before it. */
  path: string;
  base: string;
  /** The version of the template it was rendered from. */
  code: string;
  /** Rendered by --watch. */
  watched: boolean;
}
/** The host a page's hub relays it from, as its address starts. */
export const baseOf = (path: string): string => path.match(/^\/h\/[^/]+/)?.[0] ?? "";
/** A relayed host's hub names its pages as its own, under no /h/<host>. */
export const relayed = (ev: Told, base: string): Told => (ev.url ? { ...ev, url: base + ev.url } : ev);

export interface Heard {
  /** The state file may have changed. */
  follow: boolean;
  /** The watcher's record is to be read, or is this. */
  look: boolean;
  watch: Watch | null;
  /** The page's own code changed. */
  newer: boolean;
}
const NOTHING: Heard = { follow: false, look: false, watch: null, newer: false };
export function heard(ev: Told, page: Page): Heard {
  if (ev.type === "code") return { ...NOTHING, newer: (ev.base ?? page.base) === page.base && !!ev.diffview && ev.diffview !== page.code };
  if (ev.type === "again" || ev.type === "reached") return { ...NOTHING, follow: true, look: page.watched };   // the stream was down
  if (ev.type !== "page" || decodeURIComponent(ev.url!) !== decodeURIComponent(page.path)) return NOTHING;
  return { ...NOTHING, follow: !!ev.saved, watch: page.watched ? ev.watch ?? null : null };
}
/** Whether the watcher has written another build than the one on screen. */
export const newerBuild = (watch: Watch, generated: string): boolean => watch.alive && !!watch.g && watch.g !== generated;
