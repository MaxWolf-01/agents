---
name: show
description: "Show, don't tell, and the house style: the artifacts that make a thing visible (a figure, a diagram, a demo, an explainer page), and the default look of anything of max's that renders (palette, type, how a UI behaves, parts, the Tailwind mapping). Load before building, styling or editing any UI, page, app, tool, board, report, figure or HTML artefact of max's; when writing a ticket's Decisions or an ADR; when work lands for the user's ruling; when a research finding goes to the user; when a turn changes something the user looks at or explains how something works or fits; when someone asks for a demo, the house style, the palette, or a look like mwolf.dev; or when another skill needs an artifact."
---

# Show

A thing is understood in front of a render: the reader sees what it is and what it does, whether ruling on it, grilling it, reviewing it or learning how it works. Anything of max's that renders, an explanation or a tool, wears the house style unless it has a reason to look otherwise.

## The file for the job

| Job | Open |
| --- | --- |
| Style or build any page, app, tool, board or report of max's: palette, type, habits, how a UI behaves | [`house-style/SKILL.md`](house-style/SKILL.md), then its `PARTS.md` for how each part looks |
| Decide what to show a reader: the level, the form and the medium for the thing's shape | [`WHAT-TO-SHOW.md`](WHAT-TO-SHOW.md) |
| A figure whose coordinates you place | [`SVG-FIGURES.md`](SVG-FIGURES.md), worn as [`house-style/FIGURES.md`](house-style/FIGURES.md) says |
| A diagram whose layout is solved for you (Mermaid) | [`mermaid/SKILL.md`](mermaid/SKILL.md) |
| A procedure as nested boxes (a Struktogramm) | [`struktogramm/SKILL.md`](struktogramm/SKILL.md) |
| A figure in a README or another page GitHub renders | [`GITHUB-FIGURES.md`](GITHUB-FIGURES.md) |
| A page that explains | [`PAGES.md`](PAGES.md) |
| A demo, or a script a show runs | [`DEMOS.md`](DEMOS.md) |
| A chart | `dataviz`, painted as `house-style/PARTS.md`'s Chart part says |

The four sections below bind every one of them.

## Register

Every artifact, in every medium, reads like a good README: it states, it never sells. A title, if any, names what is shown; a subtitle, if any, is one factual sentence. No slogans, no taglines, no coined phrases, no pitch-deck cadence. This is the direction, not a starting point to improve on: a punchier title or a more striking look is the failure mode, rewritten to plain on sight, and the look itself is the house style's. Where `dataviz` taste disagrees, this wins.

## The strike test

A page shows, and its words are for what it cannot show: a door in a game wears no sign saying "door", and its handle none saying "handle".
Run the test on the finished render, over every word a reader meets there, on what a click opens too (a heading, a label, a placeholder, a count, a caption, an introduction):

1. **Strike it** where it names what the reader already sees, what the page or its maker does, or how the page is to be read.
2. **Ask what the reader can no longer know or do.** Where the answer is nothing, it stays struck.
   A label cut until only its maker understands it ("good for six weeks", "23 from") is the commoner fault, so what stays reads cold.
3. **Where something breaks, show it**: what a control will do, on the thing it acts on and before it is used; a state, by how it looks; what a search finds, by opening on it. A word comes back only where no showing carries it, and then it is the fact itself.

The facts the reader came for are the page and no narration of it: an explanation's text, a name, a number, a source.

`cold-read <page>` has a reader who did not make the page run the test on its render, and name whatever else a person would stop at there.

## On the page, on Ctrl, behind `?`

A page is laid out for the days it is used, by someone who knows it; what they need to learn it or to look it up waits behind a key:

- **On the page**: its subject and what the reader does with it. What each thing is, its place, its shape and its icon say.
- **On a held Ctrl**: the key of each control, at the control.
- **Behind `?`**, and the button for it beside the scheme toggle: what the page is, in two or three sentences, and every key; then, folded, why it is as it is, where its data comes from and when, and links to what explains more (a page, a tutorial, the docs).

What the strike test struck and somebody may still look for goes behind `?`; the rest of it stays struck.
[`house-style/keys.js`](house-style/keys.js) gives a page the last two.
A figure that stands alone, with nothing to press, has neither.

## Produce and present

- Facts in an artifact come from primary sources (the config, the code, the live system), never from prose docs alone: a figure repeats a doc's drift with more authority than the doc had.
- Anything opened in a browser wears the house style ([`house-style/SKILL.md`](house-style/SKILL.md)) unless the artifact has a reason to look otherwise. Look at both its schemes before presenting.
- A script a page loads from outside itself names an exact version (`pele@1.13.0`, never `@1`) and carries its `integrity` hash: a classic script in its `<script src integrity crossorigin>`, a module and every chunk it imports in an import map's `integrity` entries. Where a package ships a one-file classic build, load that: it needs one pin. Every page an agent opens is served from one local origin together with every agent directory, so a script changed at its CDN could read them all and send them off. jsDelivr lists each file's hash, which goes after `sha256-`, at `https://data.jsdelivr.com/v1/packages/npm/<package>@<version>?structure=flat`. An update is a deliberate edit of version and hash together.
- Look at your own render before presenting: `render-lint` an HTML page first (its `--help` says what it reports; `--narrow` for an app or a page read in a narrow window or zoomed in) and fix every fatal finding, then Read the PNG, run what runs, open the page. Drive a page or a UI the user will use as they will, in a browser you script: through the task it is for, by keyboard and by pointer, hovering what they would hover, and fix the friction and the ugliness met on the way before showing it. Done means you have seen it explain the thing *and* look good; an ugly artifact obscures what it was meant to clarify.
- Run one `/mx:writing-for-humans` pass over the artifact's text and fix what it finds.
- `cold-read` an HTML page, or an app at the address it runs on, once it is otherwise done.
  Fix each finding marked `STOP`, or keep the thing for a reason you would give the user; of the rest, fix what you agree with, since it names some on a good page too.
  Where it comes back unread, run the test yourself over the words `cold-read --words` lists.
- Present it: open it and give one line on what it shows and its absolute path.
