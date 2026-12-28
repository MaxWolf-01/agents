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
  /** Markup the hub rendered, or an icon's. */
  readonly innerHTML?: string;
  readonly title?: string;
  readonly hidden?: boolean;
  readonly disabled?: boolean;
  readonly [property: string]: unknown;
}

export const h = <Do = never>(tag: string, props: Props<Do> = {}, ...children: readonly Child<Do>[]): El<Do> => ({ tag, props, children });
/** The parts drawn, without those a condition left out. */
export const kept = <T>(xs: (T | false | null | undefined | "" | 0)[]): T[] => xs.filter((x): x is T => !!x);

/** All the text in it, as an element's textContent has it. */
export const text = (el: Child): string =>
  typeof el === "string" ? el : el.props.textContent !== undefined ? String(el.props.textContent)
    : el.props.innerHTML !== undefined ? plain(el.props.innerHTML) : el.children.map(text).join("");

const ENTITIES: Record<string, string> = { "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&#x27;": "'", "&amp;": "&" };
/** The text of markup the hub rendered, which escapes nothing but these. */
export const plain = (markup: string): string => markup.replace(/<[^>]*>/g, "").replace(/&(?:lt|gt|quot|amp|#39|#x27);/g, (e) => ENTITIES[e]!);
export const escaped = (words: string): string => words.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
