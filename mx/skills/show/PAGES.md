# Explainer pages

An HTML page as the artifact: side-by-side panels, an interactive figure, prose interleaved with figures the reader can poke at.
One self-contained file, the house's fonts, tokens, [`schemes.js`](house-style/schemes.js) and [`keys.js`](house-style/keys.js) put in by `house-css`, other JS only where the reader interacts.
A page the reader pokes at behaves as the house style's How a UI behaves says.

## Every page

- Selector specificity: one class per block, no element selectors that can cancel a class's spacing.
- A page names the session the reader resumes to get back to the conversation behind it: `session <first 8 of the id>` behind its `?`, as a button that copies the command that resumes it; `session-page --resume` prints the id and the command, a line each.

## Layouts that have worked

`examples/` holds pages their reader called good, each named for what it shows. Open the one nearest to the page at hand before building.

**Candidates to rule on** (`/mx:improve-codebase-architecture`): a legend for the figure marks, then one card per candidate, titled with what it proposes.
The before and after figure is the card's centrepiece; around it impact as one line, strength and category as pills, the files, problem and solution in a sentence each, benefits as bullets of six words or fewer, an ADR conflict as a note.

**A page a question links** ([`RULES.md`](../session-page/RULES.md), The notes), for a reader who has to pick and has the card beside it.
What decides the pick stands on one screen: the options side by side, and only where they differ in what the reader would notice.
How each works, the cases they agree on, how it was measured and what was considered and dropped are behind a click, or left out.
`render-lint --one-screen` fails a page that runs past it.
Where the card's option lines already say it, there is no page.

**An interface, before or after it is built** ([`examples/cli-usage-scenarios-and-architecture.html`](examples/cli-usage-scenarios-and-architecture.html)), for a reader who judges the interface and trusts the code behind it.
The interface is the commands themselves, highlighted, never a diagram of them; commands, output and comments are coloured apart.

1. Usage scenarios, one per use case and grouped by actor: what the user types, then what their agents type, each with its output.
2. The architecture: one component diagram that marks who starts each component and what it costs.
3. The data layout, and a before and after table of the tools it replaces.

No code, and a line that says so where the output is made up.

**Much at a glance, out of the way** (the session page's scroll bar, [`scroll-bar.js`](../session-page/scroll-bar.js)), for a reader who works beside it all day.
Each turn is a tick at its place in the whole, and what happened in it a small mark, told apart by shape and by colour; a hover says what a mark is and opens the rest, and a press goes there.
It takes 40 px at the edge of the text, with no legend and no words.

**A research finding** (`agent/show/agents-coordinate-on-a-shared-board/index.html` in the agents repo, which its reader called "so much easier than reading a report"), for a reader who has not seen the research note and knows none of its terms.
A figure carries at most two paragraphs of text, ballpark: text past that gets a figure of its own or is cut.
Each source is a link beside what it supports, the note's own among them.

## Build

1. **Task analysis, before any markup.** One sentence on what must click for the reader. Then, in their words, the questions they open the page with, most pressing first, and what they will want to do there. Give every piece of content one of three places: on screen, under the question it answers; one click away; or cut. The sections are those questions in that order. A page a program fills is planned the same way, against a real and messy example of its data.
2. Build it, then go through Before you present it (`SKILL.md`, Produce and present). Where that has you look, look once more as that reader: say what the first screen answers, and go through every question of step 1 on the render.
