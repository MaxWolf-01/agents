# Figures

The house worn by a figure whose coordinates are placed by hand: its tokens and type roles as `SKILL.md` gives them, plus what a figure adds, below. How such a figure is built, its mechanics, its compositions and its renders, is show's [`SVG-FIGURES.md`](../SVG-FIGURES.md). Replace the skin as a set: the pieces are balanced against each other.

## Tokens

| Figure role | House token |
|---|---|
| page background | `ground` |
| mask rects | the surface the figure sits on: `ground`, or `ground-2` inside a framed figure |
| default node fill, code and figure surfaces | `ground-2` |
| primary text and the strongest stroke | `body` |
| secondary text, default arrows, zone and legend labels | `muted` |
| hairlines | `edge` |
| focal only | `accent` |
| fill behind an accent stroke | `wash` |
| zone fill, a phase banner's ramp | `wash-ink` |
| a security boundary, a caution | `accent-2` |

The scheme, its `?theme=` reading and the toggle are the house's, copied from `demo.html`; on a figure's own page the toggle sits at the right of the title. A standalone `.svg` has no script, so it gets both renders and no toggle.

**The accent goes on the thing the reader should look at first.**

Node treatments: focal is `wash` on `accent`; a service or step is `ground-2` on `body`; a store is `ground-2` on `muted`; an external system is unfilled on `muted`; an optional or async node is unfilled on `edge` dashed `4,3`; a security boundary is unfilled on `accent-2` dashed `4,4`. Four weights come from the stroke colour and from whether the box is filled at all; every stroke is a hairline. A zone is a `wash-ink` fill under a hairline, its label sitting in a `ground` mask on its top edge.

Strokes 0.8 / 1 / 1.2. Radius 4 on tags, 6 on nodes, 8 on containers. Never a `box-shadow`; borders do that job. Every coordinate, size and gap is a multiple of 4.

## Type

The house roles, at figure sizes. Mono is for content that *is* technical (ports, paths, URLs, field types, state transitions) and for labels; a node's name is not data.

| Role | Family | Size |
|---|---|---|
| Title | `v-title` | as the role sets it |
| Subtitle | serif 400, `muted`, one sentence | 15px |
| Node name | serif 600, `body` (`accent` on the focal node) | 14px |
| Node role | serif 400, `body` | 13px |
| Node detail | mono, `muted`, only when the content is technical; else serif 400 `muted` | 12px / 13px |
| Arrow label | serif 400, `muted` | 12px, ≤14 chars |
| Zone label / tag / eyebrow | `v-meta` | 13px |
| Legend | `v-meta` | 13px |
| Aside | serif 400, `muted` | 13px |

These are floors, not targets: a label that does not fit gets a wider box, never a smaller size.

In an 80px node every text block sits 12px in from the box on every side, on baselines at the box top +24 (name), +41 (role) and +58 (detail).

A node carries a name, a role, and a detail, one line each, and a label is a name, not a clause: `pc` with the role line `backup hub`, never `pc — backup hub`; `repos, docs, config`, never `repos · docs · config`. Grey is for the one detail line; a card that is mostly grey text reads as unfinished.

The figure's file links the house's CSS as `demo.html`'s head does, and `house-css` puts it inside.

## Markers and page

Define both markers up front, then reference by role: muted for internal flow, accent for the primary path. An HTTP or external call is muted and labelled; a third colour for it would be a category colour. A dashed line is `stroke-dasharray="5,4"`.

```svg
<marker id="arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
  <polygon points="0 0, 8 3, 0 6" fill="var(--muted)"/>
</marker>
```

Page is an H1 in `v-title`, an optional one-sentence subtitle under it, no eyebrow above it, the SVG sitting directly on the ground with no container chrome, and the legend a horizontal strip under a hairline.

## On GitHub

A figure embedded in a markdown file GitHub renders (a README, a doc page, an issue) is the house's ink on a transparent ground, so it sits on GitHub's own page, white or `#0d1117`, where a parchment rectangle would look pasted in. It takes the ink tokens of `tokens.css` as they are: `edge`, `muted`, `body`, `strong`, `accent`, `accent-2`, `wash`. The surfaces are washes of the ink, since a mix with `transparent` reads on either page and `ground` and `ground-2` read on neither:

```css
--fill: color-mix(in srgb, var(--muted) 8%, transparent);            /* a node */
--zone: color-mix(in srgb, var(--muted) 4%, transparent);            /* a zone or a boundary box */
--caution-wash: color-mix(in srgb, var(--accent-2) 10%, transparent); /* under an accent-2 stroke */
```

A node is `fill` on a `strong` stroke; the focal node is `wash` on `accent`; a failure or caution node is `caution-wash` on `accent-2`, dashed; a zone is `zone` on `edge`. Type is the figure type above. A dark render on a white ground looks faint and is fine.
