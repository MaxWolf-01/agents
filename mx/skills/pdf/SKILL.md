---
name: pdf
description: "Make or edit a PDF: render HTML, Markdown or LaTeX to PDF; merge, split, encrypt, PDF/A. Use when the user wants a PDF or a printable document."
---

- Designed page (report, invoice): write HTML with `@page { size: A4; margin: … }`, then `chromium --headless --mx-run="${MX_RUN:-$PWD}" --no-pdf-header-footer --print-to-pdf=out.pdf file://$PWD/page.html`. Its output is tagged (headings, reading order).
- Markdown or an Obsidian note: `pandoc note.md -s --mathml --embed-resources --css=note.css -o page.html`, then the same chromium line. Pandoc leaves `> [!type]` callouts as plain blockquotes and `[[wikilinks]]` raw unless a Lua filter rewrites them.
- Math-heavy or paper-grade text: `pandoc --pdf-engine=xelatex` with a font that has every glyph in the text, or LaTeX directly.
- Merge, split, encrypt: `qpdf` (`--empty --pages a.pdf b.pdf -- out.pdf`, `--split-pages`, `--encrypt`). PDF/A: `gs -dPDFA=2 -dPDFACompatibilityPolicy=1 -sDEVICE=pdfwrite -o out.pdf in.pdf`. PDF/A forbids encryption. Both rewrite the file and drop Chromium's tag tree, so where accessibility matters, render the whole document as one page instead of merging, and leave PDF/A off.
