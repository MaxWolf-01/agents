# Explainer pages

An HTML page as the artifact: side-by-side panels, an interactive figure, prose interleaved with figures the reader can poke at. One self-contained file, the house's fonts, tokens, [`schemes.js`](house-style/schemes.js) and [`keys.js`](house-style/keys.js) put in by `house-css`, other JS only where the reader interacts. The register in `SKILL.md` binds; the look is the house's, a figure on the page included, and a page the reader pokes at behaves as the house style's How a UI behaves says.

## Every page

- Selector specificity: one class per block, no element selectors that can cancel a class's spacing.
- A page names the session the reader resumes to get back to the conversation behind it: `session <first 8 of the id>` behind its `?`, as a button that copies the command that resumes it; `session-page --resume` prints the id and the command, a line each.

## Layouts that have worked

**Candidates to rule on** (`/mx:improve-codebase-architecture`): a legend for the figure marks, then one card per candidate, titled with what it proposes. Impact as one line, strength and category as pills, the files, problem and solution in a sentence each, benefits as bullets of six words or fewer, an ADR conflict as a note. The before and after figure is the card's centrepiece.

**An interface, before or after it is built** ([`examples/cli-usage-scenarios-and-architecture.html`](examples/cli-usage-scenarios-and-architecture.html)), for a reader who judges the interface and trusts the code behind it. The interface is the commands themselves, highlighted, never a diagram of them. Usage scenarios come first, one per use case and grouped by actor: what the user types, then what their agents type, each with its output. Then the architecture: one component diagram that marks who starts each component and what it costs. Then the data layout, and a before and after table of the tools it replaces. Commands, output and comments are coloured apart. No code, and a line that says so where the output is made up.

**A research finding** (`agent/show/agents-coordinate-on-a-shared-board/index.html` in the agents repo, which its reader called "so much easier than reading a report"), for a reader who has not seen the research note and knows none of its terms.
A figure carries at most two paragraphs of text, ballpark: text past that gets a figure of its own or is cut.
Each source is a link beside what it supports, the note's own among them.

`examples/` holds pages their reader called good, each named for what it shows. Open the one nearest to the page at hand before building.

## Build

1. **Task analysis, before any markup.** One sentence on what must click for the reader. Then, in their words, the questions they open the page with, most pressing first, and what they will want to do there. Give every piece of content one of three places: on screen, under the question it answers; one click away; or cut. The sections are those questions in that order. A page a program fills is planned the same way, against a real and messy example of its data.
2. Build, then lint and look at both schemes (Produce and present in `SKILL.md`). Look once more as that reader: say what the first screen answers, and go through every question of step 1 on the render.
3. Run the strike test (`SKILL.md`). Then present.
