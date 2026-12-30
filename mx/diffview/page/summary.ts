// What stands in the summary's place, which a model writes after the page opens.
import type { Size } from "./data.ts";

/** The file beside the page that holds a summary once one is written, and what it was written for; or why none was. */
export interface Sidecar {
  summary?: string;
  error?: string;
  for?: Size & { at: number | string };
}
/** The summary given, one being written, the offer to write one; null for nothing at all. */
export type Slot = "given" | "awaited" | "offered";
export function slotOf(page: { lensed: boolean; saves: boolean; asked: boolean; summary: string; pending: boolean; files: number; declined: boolean }): Slot | null {
  if (page.lensed) return null;
  if (page.saves && page.asked) return "awaited";   // a rebuild can reload the page while the summary this tab asked for is written
  if (page.summary) return "given";
  if (!page.saves) return null;
  return page.pending ? "awaited" : page.files && !page.declined ? "offered" : null;
}
export const GIVES_UP_MS = 900000;   // when generate_summary does
/** What the sidecar has come to for a page that waits on it: nothing yet, the summary, with why it is still the old one where it is, or why there
 * is none; `gone` where it holds neither. */
export const arrived = (sidecar: Sidecar | null): null | { summary: string; error?: string } | { failed: string } | "gone" =>
  !sidecar ? null : sidecar.summary ? { summary: sidecar.summary, ...(sidecar.error && { error: sidecar.error }) } : sidecar.error ? { failed: sidecar.error } : "gone";

/** The ↻ on a summary: how far the diff has moved since it was written, and a press has it written anew. A watched page keeps its first summary
 * for the life of the watch, so one is offered where a watcher runs; one that failed is tried again by the hub, where none does. */
export function rewrite(sidecar: Sidecar | null, now: Size | undefined, watched: boolean, clock: (at: number | string) => string): { title: string; stale: boolean } | null {
  const was = sidecar?.for;
  if (!was) return null;   // one given by hand has nothing to be compared with
  if (!sidecar.summary) return { title: "no summary was written. Click to try again.", stale: true };
  if (!watched || !now) return null;
  const moved = Math.abs(now.adds - was.adds) + Math.abs(now.dels - was.dels) > 0, at = clock(was.at);
  return { stale: moved, title: moved ? `written ${at} for +${was.adds} −${was.dels}; the diff is now +${now.adds} −${now.dels}. Click to rewrite it for the diff as it is.`
    : `written ${at} for this diff. Click to rewrite it.` };
}
