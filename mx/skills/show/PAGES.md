# Explainer pages

An HTML page as the artifact: side-by-side panels, an interactive figure, prose interleaved with figures the reader can poke at. One self-contained file, inline CSS with the house style's [`tokens.css`](house-style/tokens.css) inlined, JS only where the reader interacts. The register in `SKILL.md` binds; the look is the house's, a figure on the page included, and a page the reader pokes at behaves as the house style's How a UI behaves says.

## Every page

- Selector specificity: one class per block, no element selectors that can cancel a class's spacing.
- A page names the session the reader resumes to get back to the conversation behind it: `session <first 8 of the id>` in its `v-meta` line, as a button that copies `claude --resume <id>`, the id being `${MX_ORIGIN_SESSION:-$CLAUDE_CODE_SESSION_ID}` read in the shell.

## Layouts that have worked

**Candidates to rule on** (`/mx:improve-codebase-architecture`): a legend for the figure marks, then one card per candidate, titled with what it proposes. Impact as one line, strength and category as pills, the files, problem and solution in a sentence each, benefits as bullets of six words or fewer, an ADR conflict as a note. The before and after figure is the card's centrepiece.

## Build

1. One sentence on what must click for the reader; the sections as a list.
2. Build, then lint and look at both schemes (Produce and present in `SKILL.md`).
3. Remove one thing. Then present.
