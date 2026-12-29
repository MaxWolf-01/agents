---
name: house-style
description: "House style for the user's own sites and tools: parchment over brown ink by day, charcoal and sand by night, one moss accent, serif text, mono for data. Load before building or styling any page, app, report, board, figure or HTML artefact that is the user's own, and when asked for the house style, the palette, or to make something look like mwolf.dev."
---

# House style

The look the user likes for their own sites and tools, [mwolf.dev](https://mwolf.dev) among them, as a floor: a quiet page, separated by space rather than by boxes, on which nothing raises its voice. Bring the house's CSS in, then fit the serif, its size and leading, the measure and the spacing to the project. The colours, the muted/strong split and the habits make it the house, so they stay.

The fit goes after the house, as the page's own declarations: a token redeclared in `:root` wins over the house's, and a rule of the page's own wins over the house's rules, which sit in layers. So the house is a baseline the page links and overrides, never one it copies and edits:

```html
<link rel="stylesheet" href="../fonts/fonts.css">
<link rel="stylesheet" href="tokens.css">
<script src="schemes.js"></script>
<style>:root { --size-body: 17px; --page: 70rem; }</style>
<style>.board { /* the page's own rules */ }</style>
```

How the CSS reaches the page, by what the page is:

- **A page that stands alone as one file** (an explainer, a report, a figure, anything under `agent/show/`): write its head with the links and the script above, as `demo.html` has them, then run `house-css <page>` once it is written, before you lint it and have it read cold, since any edit voids that read's mark. It puts the fonts, the tokens with every scheme, `schemes.js` and `keys.js` where the page links them, and a second run brings them up to date.
- **A page a program writes**: the program puts in what `house-css` prints, or in Python what `house_css()` of [`house_css.py`](../house_css.py) returns, and the scripts its `SCRIPTS` names.
- **A project that serves its own files**: copy `tokens.css`, `schemes/`, `schemes.js` and the [`fonts/`](../fonts) directory in and link them.

A page asks no other host for a font or a stylesheet: on a connection that hangs, the browser holds back the scripts after such a link until it answers.
A project that swaps the serif ships that font's files the same way.

## Colour

A page's colours come from a **scheme**, a file in [`schemes/`](schemes) for the day or for the night, and any day scheme pairs with any night one.
`tokens.css` gives the two on wear as one set of tokens, and a page paints with those alone, so that another scheme recolours all of it, its code and charts included.
House is what a page wears until the reader picks another.

What a scheme sets:

| token | job |
| --- | --- |
| `ground` | the page, and running code |
| `ground-2` | the filled surface: an input, a figure, a code block, the heads and gaps of a diff |
| `over` | what content scrolls beneath, or what floats: a sticky bar, a card, a menu, a tooltip, a dialog |
| `edge` | hairlines |
| `faint` | what may be passed over: comments in code, line numbers, a placeholder |
| `muted` | secondary text: meta, captions, chrome, summaries |
| `body` | running text |
| `strong` | headings and emphasis |
| `accent` | links, the primary action, the one focal mark |
| `accent-2` | caution, errors, and the second value of two-valued data |
| `add`, `del` | what a diff adds and removes, and nothing else |
| `red` `orange` `yellow` `green` `cyan` `blue` `purple` `magenta` | the hues, for what comes in kinds: syntax, statuses, series; `red` for an alarm |

What `tokens.css` derives from those, and no scheme sets:

| token | job |
| --- | --- |
| `wash` | the fill under an accent stroke, the highlighted row |
| `wash-ink` | a zone's fill; a banner's ramp is the same mix of muted, 6% to 22% |
| `mark` | text selection |
| `add-wash`, `del-wash` | a changed line |
| `add-mark`, `del-mark` | the changed words in it |
| `series-1` to `series-5` | the series of a chart that has three or more, taken in order |

A colour the page needs besides these is a mix of them.

A scheme holds colours alone, every one of them opaque: layout, type and depth are the page's.
Text has to read on `ground`, `ground-2` and `over` in each: 7:1 for `body` and `strong`, 4.5:1 for every other ink, meaning and hue.
Two series that follow each other stay apart for a reader with deuteranopia or protanopia.

To add one, write its file beside the others, import it in `tokens.css`, and run `mx/test_house_schemes.py`, which refuses a scheme that breaks any of this.
Its hues start well from [Flexoki 2.0](https://github.com/kepano/flexoki/blob/2.0.0/css/flexoki.css) at half its chroma in OKLCH, the lightness then moved only as far as the contrast needs: they are calibrated as a set, and at full chroma they read as neon on parchment.

The reader picks on the card behind the sun or moon, which every page built on this has (`PARTS.md`): [`schemes.js`](schemes.js) draws it, keeps the pick for the page's kind, and reads `?theme=day|night`, so a screenshot can pin a half of the day.

## Type

Newsreader for text; Literata, EB Garamond and Source Serif 4 fit too; a grotesk over a sans reads as a generated page. Sizes are set per family, because x-heights differ by more than a point: a project that swaps the serif redeclares `--size-body` and `--leading-body` after `tokens.css`, and re-measures small text ported from a grotesk downward, since Newsreader runs wider at the same size. IBM Plex Mono is for content that is data (dates, numbers, field labels, table heads, code) and nothing else; as texture it reads cheap. No display serif, no italics as decoration, no type chosen to look distinctive.

Roles, so a page asks for a heading rather than a size:

| class | job |
| --- | --- |
| `v-title` | the page title, one per page |
| `v-h2`, `v-h3` | section, sub-section |
| `v-lead` | the sentence under a title, usually muted |
| body | running text, stopped at the measure; `prose` styles it by tag |
| `v-small` | captions, chrome, asides |
| `v-meta` | the mono line: dates, counts, provenance, field labels |
| `v-num` | a number inside text or a cell, tabular |

## Habits

1. **Separate with space, not with boxes.** A hairline only where two things would otherwise touch; a filled block only where something must be found. A number only where the content is a sequence. A hairline does what a shadow would, and the dimmed backdrop says which layer is in front.
2. **Labels in sentence case, never small caps.** Small type in capitals shouts, and one shouting label makes the whole palette loud.
3. **One accent, one job.** Links and the primary action wear it and nothing else does, so the eye can trust it: one meaning, however many marks carry it.
4. **Progressive disclosure: the screen holds what is read every time.** A chart or a table few read, the tail of a long list: each sits one hover, click or key away, where the reader is; what the page is waits behind `?` (On the page, on Ctrl, behind `?` in [`SKILL.md`](../SKILL.md)). A long list shows its first rows and a button for the next ones, and a thing already on the page opens its own details, so no second section repeats it. The way on is where the reader stands (HATEOAS, for a page): what was left out says how much there is, and a state that needs something done holds the control that does it. Decluttering moves a needed fact to a better place rather than deleting it.
5. **A state or a kind shows by how it looks, and each fact shows once.** What a word beside a mark still has to do, the strike test decides ([`SKILL.md`](../SKILL.md)); the good state needs no mark at all. Things of several kinds stay one list, the most important first, each kind shown in the item itself the way syntax highlighting shows a keyword: a column or a heading per kind spreads them out until nobody skims them. Where the accent or the series colours already mean something else on the page, the kind gets another look, such as an icon or the mono face.
6. **Each thing sits beside what it is about**: a status with the item it describes, an action next to its subject, a control where its effect shows.
7. **Every word reads cold**, in words the user already has.
8. **The content gets the room.** Margins as wide as reading needs and no wider, no horizontal scroll, full names wherever the space allows. A phone and a desktop each get the component that suits them, so neither is compromised for the other.
9. **A dashboard leads with what the user can act on**, in the user's scales (days, gigabytes left) rather than the system's counters. A chart earns its place by showing change over time. Every status page is a small dashboard.
10. **The information architecture follows the reader's tasks, never the data's schema.** A field is no reason for a section, a count nobody acts on goes, and a key from the schema is no heading. What the reader came to do is in sight on every view, where the thing comes from stands at the top, and nothing leads that makes sense only after the rest is read. A tool or a dashboard opens on the thing itself, under a small header.
11. **Reuse what already works.** One component and one icon set per job across every surface of a project, and the best surface it already has as the reference for the next.

Copy on the page is artefact text: `/mx:writing-for-humans` binds every label and every line of chrome.

## How a UI behaves

Every page or app of the user's that they click, type into or read more than once behaves like this; `PARTS.md` says how each part looks doing it, and [`docs/how-a-ui-behaves.html`](../../../../docs/how-a-ui-behaves.html), in this repo, shows each rule broken beside kept.

- **Anything clickable is a control and looks like one.** It answers hover, its on and off states differ at a glance, and an action is a button rather than a bare click zone.
- **Every action carries an icon**, from the project's one icon set ([Lucide](https://lucide.dev) where it has none). An action is a control that does something (save, delete, open); a choice among options (a pill, a switch, a select) and a field are none. A word joins the icon only where the icon alone would be a guess.
- **Every action has a tooltip**, shown after 750 ms of hover or 500 ms of keyboard focus. It says what the name does not: what the thing does and when it matters, in several lines where the meaning needs them, with the key, an icon or a small graphic where that says it faster.
- **Every action has a key**, read from the project's config where it keeps one, and moving through a list is vim-shaped (`j`/`k`). The page gives its keys as one list to [`keys.js`](keys.js), its only key handler, which shows each beside its control while Ctrl (Cmd on a Mac) is held, lets it act with Ctrl still down, lists them all behind `?`, and marks a letter the browser keeps for itself on Ctrl (`w`, `n`, `t`), which acts only without Ctrl. A key with no control of its own (`j`, `k`, Enter) shows at the end of the highlighted row, or, where a page has many, in columns by what the keys act on. Enter confirms the highlighted choice and Ctrl+Enter submits. A page leaves alone the keys the browser takes without Ctrl (Firefox's quick find on `/` and `'`, Space, the arrows) and those of the page underneath.
- **Every option is visible at once.** Two buttons beat a mode switch, a few good presets beat a raw slider, a filter row of pills beats a dropdown that hides two of three words, and a door opens the thing itself rather than a menu holding it. From about seven options on, a dropdown is right again, since a row of them crowds the page.
- **Nothing moves but what answers the user**: a colour on hover, an overlay fading in place. Nothing shifts the layout as it appears, a jump is instant, and `prefers-reduced-motion` turns the fades off.
- **What is static stays static.** A control keeps its place when the content beside it changes length, so the hand finds it where it was: the changing part sits where it cannot push the control (below it, say) or is bounded (a fixed size, a scroll area).
- **The page appears at once.** A slow part arrives when it is ready, in a place held for it, and a click or a key acts in the page before the server confirms it; where the server refuses, the page puts the thing back and says why.
- **Done with an item puts it away.** The act that ends the work on an item closes what was open of it, one level, and takes the next one in hand; when it is taken back, the item is in hand again. It holds where the act leaves nothing to do there: ticking off a to-do folds its details and goes on to the next. It does not where the work may go on: moving a row up a list keeps that row in hand, since the next press may move it again.
- **Focus always shows**, on everything Tab reaches.
- **The page works at 700px wide**: nothing scrolls sideways and nothing is cut off.
- **Scrollbars are the house's**, and come with `tokens.css`: a page sets no `scrollbar-width` or `scrollbar-color` of its own, which would bring the browser's track and arrows back, but for `scrollbar-width: none`.

## Ruled out

The default-page kit: a middle dot between facts, a hero with a big number and a small label, gradient washes, identical rounded cards with the same soft shadow (three of equal width the commonest), `→` appended to links, dark backgrounds with a cyan or purple glow, entrance fades on every section; in a figure, an identical box for every node, which erases its hierarchy. The mono meta lines and the legend strip are not on this list: they are the house, chosen, and they stay.

## Companions

- `PARTS.md`: how each part looks (button, icon, tooltip, keys, input, table, note, overlay, chart, motion), and the Tailwind v4 mapping. Read it before building anything the user clicks or types into.
- `FIGURES.md`: the house worn by a figure whose coordinates are placed by hand, and by one GitHub renders. Read it before drawing one.
- `schemes.js`: the scheme a page wears, `i` for day or night and the card for the rest; its head comment is the interface.
- `keys.js`: a page's keys, bound, shown on a held Ctrl and listed behind `?`, whose button it adds; its head comment is the interface. Linked, or put in by `house-css` where the page is one file.
- `demo.html`: every token, role and part rendered, with the scheme button and the keys to copy.

Before presenting anything built on this, lint it, have it read cold, look at it by day and by night and drive it, as show's [`SKILL.md`](../SKILL.md) says under Produce and present. Then go through Habits and How a UI behaves rule by rule on the render, and fix what breaks: most of what the user sends back was already written here.
