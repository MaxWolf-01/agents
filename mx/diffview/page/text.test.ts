import { expect, test } from "bun:test";
import { highlighted, just, marked, type Highlighter } from "./highlight.ts";
import { blocks, inline } from "./markdown.ts";

test("markup in what a reader or an agent writes comes out as typed, inside code too", () => {
  expect(inline("a <img src=x onerror=alert(2)> `and <u>code</u>` & more")).toBe("<p>a &lt;img src=x onerror=alert(2)&gt; <code>and &lt;u&gt;code&lt;/u&gt;</code> &amp; more</p>");
});
test("a note has code, bold, italics and paragraphs, its lines run on unless it is written as lines", () => {
  expect(inline("**b** and *i*, 2*3*4\nnext\n\nlast")).toBe("<p><b>b</b> and <i>i</i>, 2*3*4 next</p><p>last</p>");
  expect(inline("one\ntwo", true)).toBe("<p>one<br>two</p>");
});
test("a report's headings and tables show as such, and nothing in a code block does", () => {
  expect(blocks("## What it costs\n\n| case | after |\n| --- | ---: |\n| `a \\| b` | 8 <MB> |\n| idle | **0** |\nOne line on.\n```sh\n# no heading\n| no | table |\n```\n### Details\nA pipe | in a sentence.\n")).toBe(
    "<h4>What it costs</h4><div class=\"table\"><table><thead><tr><th>case</th><th>after</th></tr></thead><tbody><tr><td><code>a | b</code></td><td>8 &lt;MB&gt;</td></tr>"
    + "<tr><td>idle</td><td><b>0</b></td></tr></tbody></table></div><p>One line on.</p><pre># no heading\n| no | table |</pre><h5>Details</h5><p>A pipe | in a sentence.</p>");
});

const upper: Highlighter = { registerLanguage() {}, getLanguage: (name) => name === "x" || name === "broken",
  highlight: (text, { language }) => { if (language === "broken") throw new Error("no"); return { value: `<b>${text}</b>` }; } };
test("a line is highlighted where there is a highlighter for it, else shown as typed", () => {
  expect([highlighted(upper, "a", "x"), highlighted(upper, "a<b", "y"), highlighted(undefined, "a<b", "x"), highlighted(upper, "a", null), highlighted(upper, "a<", "broken"), highlighted(upper, "", "x")]).toEqual(["<b>a</b>", "a&lt;b", "a&lt;b", "a", "a&lt;", ""]);
});
test("a carriage return makes no line of its own", () => {
  expect(highlighted(undefined, "a\rb\r", null)).toBe("a b");
});
test("the changed words are marked within the highlighter's own elements, an escaped character counted as one", () => {
  expect(marked("a &lt; <i>bcd</i> e", [[2, 7]])).toBe("a <mark>&lt; </mark><i><mark>bcd</mark></i> e");
  expect(marked("abc", [[1, 2]])).toBe("a<mark>b</mark>c");
  expect(marked("<i>a</i>", [])).toBe("<i>a</i>");
});
test("a justfile's indented line is read as bash", () => {
  const grammar = just({ BACKSLASH_ESCAPE: {}, HASH_COMMENT_MODE: {} }) as { contains: { subLanguage?: string; begin: RegExp }[] };
  expect(grammar.contains.find((c) => c.begin?.test("  echo hi"))?.subLanguage).toBe("bash");
});
