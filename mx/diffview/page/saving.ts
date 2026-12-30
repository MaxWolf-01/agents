// The review and its file. A page loaded from a file cannot write to disk, and neither can one a plain file server serves, so a page takes
// comments only once its server has said it saves them. The file beside the page is their home; the browser keeps a copy of every write until it
// lands, so a server that dies mid-review never leaves the page holding the only one.
import type { StateFile } from "./data.ts";
import { fileOf, merged, reviewOf, type Merged, type Review } from "./review.ts";

export interface World {
  /** The file beside the page; null while nothing is written there, or when no server answers. */
  read(): Promise<StateFile | null>;
  /** Sends it, and answers with the server's status; fails where no server answers. */
  write(file: StateFile): Promise<number>;
  store: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  now(): number;
  /** Runs it every so often, until what it answers with is called. */
  every(ms: number, run: () => void): () => void;
  /** Merges another page's save, by calling `merge`, and redraws what that changed. */
  merging(merge: () => Merged): void;
  say(words: string): void;
  /** Saving stopped working, or works again. */
  works(is: boolean): void;
}
/** This page's review, kept until it lands: the write, and what the file last held as the page knew it, so that a reload merges what never landed
 * into whatever the file holds by then. */
interface Copy extends StateFile {
  landed?: StateFile;
}
export const parsed = <T>(store: Pick<Storage, "getItem">, key: string): T | null => {
  try { return JSON.parse(store.getItem(key)!) as T | null; } catch (e) { return null; }
};
export const RETRY_MS = 3000;

export function saving(world: World, page: { copyKey: string; writer: string }) {
  let review = reviewOf({}), landed = reviewOf({});
  /** The version of the file the next write is based on: the one last loaded, merged or landed. */
  let since: number | null = null;
  let lastSent = 0, newest = 0, inFlight = 0, copyRefused = false;
  let stopRetrying: (() => void) | null = null;
  let taking: Promise<void> | null = null, takeAgain = false;

  const copy = () => parsed<Copy>(world.store, page.copyKey);
  const dropCopy = () => { try { world.store.removeItem(page.copyKey); } catch (e) {} };
  const merge = (file: StateFile): Merged => {
    const m = merged(landed, review, reviewOf(file));
    review = m.review;
    landed = reviewOf(file);
    since = file.savedAt ?? null;
    if (m.says) world.say(m.says);
    return m;
  };

  function persist(): void {
    lastSent = Math.max(world.now(), lastSent + 1);   // each write later than the one before, however fast the clock
    const file: StateFile = { savedAt: lastSent, writer: page.writer, since, ...fileOf(review) };
    // before it is sent, so the file is never the only copy
    try { world.store.setItem(page.copyKey, JSON.stringify({ ...file, landed: fileOf(landed) })); }
    catch (e) { if (!copyRefused) world.say("the browser refused to keep a copy of this review (storage full?); the file is the only one"); copyRefused = true; }
    inFlight++;
    world.write(file).then((status) => {
      if (status === 409) return take().then(persist);   // another page saved since: take its file in, and send again
      if (status < 200 || status > 299) throw new Error(String(status));
      land(file);
      if (stopRetrying) { stopRetrying(); stopRetrying = null; world.works(true); }
    }).catch(() => {
      stopRetrying ??= world.every(RETRY_MS, persist);
      world.works(false);
    }).finally(() => { inFlight--; });
  }
  function land(file: StateFile): void {
    if (file.savedAt! < newest) return;   // answered after a later write of this page's own, which is what the file holds
    newest = since = file.savedAt!;
    landed = reviewOf(file);
    if (copy()?.savedAt === file.savedAt) dropCopy();
  }
  /** Reads the file and merges it in where it is a version this page has not seen. One at a time, since the hub's word of a save, a refused save
   * and a focus can all ask. One asked during another reads once more after it, since the save it is for may have landed after that one's read;
   * so does one that a save of this page's own landed during, unmerged, since the file it holds may be from before that save. */
  function take(): Promise<void> {
    if (taking) { takeAgain = true; return taking; }
    const then = newest;
    return taking = world.read().then((file) => {
      if (newest !== then) takeAgain = true;
      else if (file && file.savedAt !== since) world.merging(() => merge(file));
    }).finally(() => { taking = null; if (takeAgain) { takeAgain = false; take(); } });
  }

  return {
    get review() { return review; },
    /** Writes wait for a server that stopped answering. */
    get stuck() { return !!stopRetrying; },
    /** What the page starts from: the file, or before there is one what the render baked in; but a write this browser holds and the file never got
     * comes first, with what the file gained since merged in, and is to be saved at once (`unsaved`), where the server `saves`. The file says whether a
     * write landed, since a reload can beat the answer to it. */
    load(file: StateFile | null, baked: StateFile | null, saves: boolean): { unsaved: boolean; from: StateFile } {
      const held = saves ? copy() : null;
      if (held && !(file && file.savedAt === held.savedAt)) {
        review = reviewOf(held);
        landed = reviewOf(held.landed ?? {});
        since = held.since ?? null;
        if (file) merge(file);
        return { unsaved: true, from: file ?? held };
      }
      if (held) dropCopy();
      const from = file ?? baked ?? {};
      review = reviewOf(from);
      landed = reviewOf(from);
      since = file?.savedAt ?? null;
      return { unsaved: false, from };
    },
    persist,
    /** Takes in what another page saved. Never over a write of this page's own that is in the air or waiting for a server: the answer to it decides,
     * since a write that missed another page's save is refused and merges it then, and one that landed first has the other page write again, which
     * the hub tells of; so a file found newer here is always another page's. */
    follow(): void { if (!inFlight && !stopRetrying) take(); },
  };
}

/** Whether the page's server saves comments: the container hub says so at /.health, and any other answer, a static file server's 404 included, is a
 * no. No answer is asked for again for a few seconds, since the hub restarts itself when its code changes, and a page loaded just before would
 * otherwise stay read-only. */
export async function serverSaves(health: () => Promise<Response>, wait: () => Promise<void>): Promise<boolean> {
  for (let tries = 0; tries < 10; tries++) {
    try {
      const res = await health();
      if (res.status < 500) return res.ok && ((await res.json().catch(() => null)) as { saves?: unknown } | null)?.saves === true;
    } catch (e) {}
    await wait();
  }
  return false;
}
