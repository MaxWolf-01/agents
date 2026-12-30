// The little markdown a note, a summary or a notes file is written in, as markup; whatever else they hold comes out as the characters typed.

export const esc = (s: string): string => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const spans = (s: string): string => esc(s).trim()
  .replace(/`([^`]+)`/g, "<code>$1</code>")
  .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
  .replace(/(^|\s)\*([^*\n]+)\*(?=[\s.,;:)]|$)/g, "$1<i>$2</i>");
/** Paragraphs. `breaks` keeps a single newline a line break, for text written as lines. */
export const inline = (s: string, breaks = false): string =>
  "<p>" + spans(s).replace(/\n{2,}/g, "</p><p>").replace(/\n/g, breaks ? "<br>" : " ") + "</p>";

const BLOCK = /^(`{3,})[^`\n]*\n([\s\S]*?)\n?^\1`* *$|^(#{1,6}) +(.+?)(?: +#+)? *$|^(\|.*)\n\|[ :|-]+$((?:\n\|.*)*)/gm;
/** A notes file's own text: its headings, tables and code blocks, and the rest as paragraphs. */
export function blocks(text: string): string {
  const row = (line: string, cell: "th" | "td") => "<tr>" + line.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/)
    .map((c) => `<${cell}>${spans(c.replaceAll("\\|", "|"))}</${cell}>`).join("") + "</tr>";
  const out: string[] = [];
  let at = 0;
  const words = (to?: number) => { const s = text.slice(at, to); if (s.trim()) out.push(inline(s, true)); };
  for (const m of text.matchAll(BLOCK)) {
    const [all, fence, code, marks, heading, head, rows] = m;
    words(m.index);
    at = m.index + all.length;
    if (fence) out.push(`<pre>${esc(code!)}</pre>`);
    else if (marks) { const tag = `h${Math.min(marks.length + 2, 5)}`; out.push(`<${tag}>${spans(heading!)}</${tag}>`); }
    else out.push(`<div class="table"><table><thead>${row(head!, "th")}</thead><tbody>${rows!.split("\n").slice(1).map((r) => row(r, "td")).join("")}</tbody></table></div>`);
  }
  words();
  return out.join("");
}
