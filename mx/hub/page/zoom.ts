// The zooms: a page's and a sidebar's in steps, a figure's about a point.

const STEPS = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
/** The next zoom up or down, 0 back to 100%. */
export const stepped = (z: number, step: 1 | -1 | 0): number => (step === 0 ? 1 : STEPS[Math.max(0, Math.min(STEPS.length - 1, STEPS.indexOf(z) + step))]!);
export const isStep = (z: number): boolean => STEPS.includes(z);
export const percent = (z: number): string => `${Math.round(z * 100)}%`;

export interface Size {
  w: number;
  h: number;
}
/** An svg drawn to fill its page (width="100%", as mermaid writes it) has no size of its own; its viewBox gives one. */
export function sizeOf(drawn: Size, svg: { viewBox: string | null; width: string | null; height: string | null }): Size {
  const [, , w = 0, height = 0, ...rest] = (svg.viewBox ?? "").trim().split(/[\s,]+/).map(Number);
  const px = (a: string | null) => (/^[\d.]+(px)?$/.test(a ?? "") ? parseFloat(a!) : 0);
  return w > 0 && !rest.length ? { w, h: height } : { w: px(svg.width) || drawn.w, h: px(svg.height) || drawn.h };
}

/** Where an image stands in its box, and at what scale. */
export interface Stands {
  s: number;
  x: number;
  y: number;
}
export function fitted(box: Size, size: Size): Stands {
  const s = Math.min(box.w / size.w, box.h / size.h);
  return { s, x: (box.w - size.w * s) / 2, y: (box.h - size.h * s) / 2 };
}
/** Scaled with the point of it at (cx, cy) kept there. */
export function scaledAbout(at: Stands, scale: number, cx: number, cy: number): Stands {
  const s = Math.max(0.05, Math.min(40, scale));
  return { s, x: cx - ((cx - at.x) * s) / at.s, y: cy - ((cy - at.y) * s) / at.s };
}
