// What the tab draws, as data: a function that decides what stands on the page returns these, and mount.ts alone makes elements of them.

export interface El<Do = unknown> {
  readonly tag: string;
  /** The element's properties, or an svg element's attributes. */
  readonly props: Props<Do>;
  readonly children: readonly Child<Do>[];
}
export type Child<Do = unknown> = El<Do> | string;

export interface Props<Do = unknown> {
  readonly dataset?: Readonly<Record<string, string | number | boolean>>;
  /** What a click on it does. */
  readonly do?: Do;
  readonly className?: string;
  readonly textContent?: string | number;
  readonly title?: string;
  readonly hidden?: boolean;
  readonly disabled?: boolean;
  readonly [property: string]: unknown;
}

export const h = <Do = never>(tag: string, props: Props<Do> = {}, ...children: readonly Child<Do>[]): El<Do> => ({ tag, props, children });

/** All the text in it, as an element's textContent has it. */
export const text = (el: Child): string =>
  typeof el === "string" ? el : el.props.textContent !== undefined ? String(el.props.textContent) : el.children.map(text).join("");
