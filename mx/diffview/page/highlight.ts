// A line of code as markup: highlighted, and its changed words marked.
import type { Span } from "./linediff.ts";
import { escaped } from "../../hub/page/view.ts";

/** Of highlight.js, what the page uses. */
export interface Highlighter {
  registerLanguage(name: string, grammar: (hljs: any) => object): void;
  getLanguage(name: string): unknown;
  highlight(text: string, how: { language: string; ignoreIllegals: boolean }): { value: string };
}
/** highlight.js has no grammar for justfiles. It is given one line at a time, so an indented line is taken for a recipe body and highlighted as
 * bash, where a {{ }} interpolation stays plain. */
export function just(hljs: any): object {
  const STRING = { className: "string", variants: [
    { begin: /"""/, end: /"""/ }, { begin: /'''/, end: /'''/ },
    { begin: /"/, end: /"/, contains: [hljs.BACKSLASH_ESCAPE] }, { begin: /'/, end: /'/ },
    { begin: /`/, end: /`/ },   // a backtick evaluates a command
  ] };
  return {
    name: "just",
    keywords: { keyword: "if else", literal: "true false" },
    contains: [
      { begin: /^[ \t]+(?=\S)/, end: /$/, subLanguage: "bash" },
      hljs.HASH_COMMENT_MODE,
      { className: "meta", begin: /^\[/, end: /\]/, contains: [STRING] },
      { className: "keyword", begin: /^(?:set|alias|export|unexport|import|mod)(?=[\s?])/ },
      { className: "variable", begin: /^[A-Za-z_][\w-]*(?=\s*:=)/ },
      { className: "title", begin: /^@?[A-Za-z_][\w-]*(?=[\s:])/ },
      { className: "template-variable", begin: /\{\{/, end: /\}\}/, contains: [STRING] },
      STRING,
    ],
  };
}
/** Plain where there is no highlighter, or none for the language. */
export function highlighted(hljs: Highlighter | undefined, text: string, lang: string | null): string {
  text = text.replace(/\r$/, "").replace(/\r/g, " ");   // innerHTML would turn a carriage return into a line break
  if (text && hljs && lang && hljs.getLanguage(lang)) {
    try { return hljs.highlight(text, { language: lang, ignoreIllegals: true }).value; } catch (e) {}
  }
  return escaped(text);
}
/** The markup with these parts of its text in <mark>, inside the highlighter's own elements. */
export function marked(markup: string, parts: readonly Span[]): string {
  if (!parts.length) return markup;
  let pos = 0;
  return markup.split(/(<[^>]*>)/).map((piece) => {
    if (piece.startsWith("<")) return piece;
    const chars = piece.match(/&[^;]+;|[^]/g) ?? [], from = pos;
    pos += chars.length;
    const words = (x: number, y?: number) => chars.slice(x, y).join("");
    let out = "", done = 0;
    for (const [s, e] of parts) {
      const a = Math.max(s, from) - from, b = Math.min(e, pos) - from;
      if (a >= b) continue;
      out += `${words(done, a)}<mark>${words(a, b)}</mark>`;
      done = b;
    }
    return out + words(done);
  }).join("");
}
