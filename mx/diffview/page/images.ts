// An image's versions compared: which view shows them, at which scale, and what the card says of them. A card draws every version at one scale,
// their top-left corners together. Scales are in CSS pixels, so zooming the page scales the images with the text.
import type { FileDiff, ImageVersion, Side } from "./data.ts";
import { changed } from "./files.ts";

/** Each view, by the name its button has, and the classes that draw it. */
export const VIEWS = { "2-up": "twoup", swipe: "stacked swipe", "onion skin": "stacked onion", difference: "stacked difference" };
export type ImageView = keyof typeof VIEWS;
export const VIEW_NAMES = Object.keys(VIEWS) as ImageView[];
/** The digit that picks a view. */
export const viewKey = (view: ImageView): number => VIEW_NAMES.indexOf(view) + 1;
export const nextView = (view: ImageView): ImageView => VIEW_NAMES[(VIEW_NAMES.indexOf(view) + 1) % VIEW_NAMES.length]!;
const WITH_SLIDER: ImageView[] = ["swipe", "onion skin"];
export const hasSlider = (view: ImageView): boolean => WITH_SLIDER.includes(view);
export const SLIDER_STEP = 10;
export const SIDES: Side[] = ["old", "new"];

const drawable = (v: ImageVersion | undefined): boolean => !!v?.src && !v.broken;
const versions = (f: FileDiff): ImageVersion[] => SIDES.flatMap((s) => f.image?.[s] ?? []);
/** The view a card is in: the page's, or 2-up where a version is missing, which the overlaid ones need. */
export const viewIn = (f: FileDiff, page: ImageView): ImageView => (SIDES.every((s) => drawable(f.image![s])) ? page : "2-up");
/** The slider moved, from 0 for the old version to 100 for the new, or why there is none. */
export function slid(f: FileDiff, page: ImageView, from: number, by: number): number | string {
  const view = viewIn(f, page);
  if (hasSlider(view)) return Math.max(0, Math.min(100, from + by));
  return view === page ? `the ${view} view has no slider; ${WITH_SLIDER.map((v) => `${viewKey(v)} switches to ${v}`).join(", ")}`
    : "this image has one version on the page, so there is nothing to slide between";
}

// ---- the scale

/** The sizes of a card in the browser: the room a version has across, the most a fitted image is tall, and what a horizontal scrollbar takes. */
export interface Room {
  across: number;
  cap: number;
  scrollbar: number;
}
export interface Drawn {
  /** The scale at which the widest version fills its room and the tallest the cap, never past natural size. */
  fit: number;
  scale: number;
  /** null at fit. */
  zoom: number | null;
  width: number;
  height: number;
  /** The CSS height of the window it is seen through, which grows zoomed in up to --view-cap and scrolls past that. */
  window: string;
  /** Each image pixel is a square block from here on. */
  magnified: boolean;
  says: string;
}
/** How the versions are drawn, given the zoom asked for; null while none is decoded or the card has no room. */
export function drawn(f: FileDiff, zoom: number | null | undefined, room: Room): Drawn | null {
  const widest = Math.max(0, ...versions(f).map((v) => v.w || 0)), tallest = Math.max(0, ...versions(f).map((v) => v.h || 0));
  if (!widest || !room.across) return null;
  const fit = Math.min(1, room.across / widest, room.cap / tallest), zoomed = zoom && zoom > fit ? zoom : null, scale = zoomed ?? fit;
  const bar = widest * scale > room.across + .5 ? room.scrollbar : 0, percent = `${Math.round(scale * 100)}%`;
  return { fit, scale, zoom: zoomed, width: widest * scale, height: tallest * scale, magnified: scale >= 2, says: zoomed ? percent : `fit · ${percent}`,
    window: `min(${tallest * scale + bar}px, max(${tallest * fit}px, var(--view-cap)))` };
}
const STOPS = [1 / 8, 1 / 6, 1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 1.5, 2, 3, 4, 6, 8, 12, 16, 24, 32];
const MOST = 32;
/** The zoom that asking for a scale comes to; null for fit. */
export const zoomTo = (scale: number, fit: number): number | null => (scale > fit * 1.001 ? Math.min(scale, MOST) : null);
/** The next stop in (1) or out (-1), or fit (0). */
export const zoomStep = ({ fit, scale }: Pick<Drawn, "fit" | "scale">, dir: number): number =>
  Math.max(fit, dir === 0 ? fit : dir > 0 ? STOPS.find((s) => s > scale * 1.001) ?? MOST : STOPS.findLast((s) => s < scale / 1.001) ?? fit);
/** A click on an image: back to fit, or in to the last zoom, else to a round stop at least natural size and twice fit, so it always shows more. */
export const zoomClick = ({ fit, zoom }: Pick<Drawn, "fit" | "zoom">, last: number | null | undefined): number =>
  zoom ? fit : last && last > fit ? last : STOPS.find((s) => s >= Math.max(1, 2 * fit)) ?? MOST;
/** A turn of the wheel with Ctrl held, which a pinch on a touchpad arrives as; a mouse wheel's notch is about ×1.5. */
export function zoomWheel({ fit, scale }: Pick<Drawn, "fit" | "scale">, delta: number, byLine: boolean): number {
  const dy = Math.max(-40, Math.min(40, byLine ? 16 * delta : delta));
  return Math.max(fit, scale * Math.exp(-dy / 100));
}
/** Where a window scrolls to, so the image point at `at` in it holds still from one scale to another. */
export const heldAt = (scroll: number, at: number, from: number, to: number): number => (scroll + at) / from * to - at;

// ---- in words

export function humanSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${Math.round(n / 1024)} KB`;
  return `${(n / 1048576).toFixed(1).replace(/\.0$/, "")} MB`;
}
const typeName = (mime: string): string => mime.split("/")[1]!.replace(/^x-/, "").replace(/\+xml$/, "").toUpperCase();
/** "1512×800 → 1512×820 · 312 KB → 354 KB", a value both versions share named once. */
export function imageFacts(f: FileDiff): string {
  const part = (get: (v: ImageVersion) => string) => [...new Set(versions(f).map(get))].join(" → ");
  return part((v) => v.w ? `${v.w}×${v.h}` : drawable(v) ? "…" : "?") + " · " + part((v) => v.size == null ? "unreadable" : humanSize(v.size));
}
/** In a card's header, where a text has its line counts. */
export const sizeChange = (f: FileDiff): string => versions(f).map((v) => v.size == null ? "?" : humanSize(v.size)).join(" → ");
/** What a card without lines says of itself, where a line comment quotes lines. */
export function cardFacts(f: FileDiff): string[] {
  if (!f.image) return [f.binary ? "binary file" : "no textual hunks (mode change or rename only)"];
  return SIDES.flatMap((s) => {
    const v = f.image![s];
    return v ? [(changed(f) ? s + " " : "") + typeName(v.type) + (v.w ? ` ${v.w}×${v.h}` : "") + (v.size == null ? "" : `, ${humanSize(v.size)}`)] : [];
  });
}
/** Why a version is not shown. */
export function missing(v: ImageVersion, limit: number): string {
  if (v.broken) return `not shown: these bytes do not decode as ${typeName(v.type)}`;
  if (v.size == null) return "not shown: the source has no readable copy of this version";
  return `not shown: ${v.size.toLocaleString("en-US")} bytes, over the ${limit.toLocaleString("en-US")} an image may bring into the page`;
}
