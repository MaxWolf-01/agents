# Parts

How each part wears the tokens; `demo.html` renders every part that has a look, and its stylesheet carries the heights and paddings, which are the project's to change.

- **Page**: one column, `--page` wide, air at the sides, everything on the 4px grid. The header is a row with a hairline under it.
- **Divider**: a hairline, or a `v-meta` word with the hairline running on from it.
- **Link**: in running text, accent with a 1px underline at 40% accent that fills on hover; in chrome (nav, back, next), muted text that turns accent on hover.
- **Button**: quiet (hairline, body ink) is the default; solid (accent fill, ground text) for the one primary action on the page; ghost (muted text) for the rest. Hover turns the accent; radius `--radius`; disabled at 45% opacity.
- **Icon**: in the ink of its control.
- **Tooltip**: an overlay just below its control, centred on it.
- **Keys** and the **`?` card**: [`keys.js`](keys.js) draws both, each key a small mono chip to the right of its control, so a control keeps 1.5rem free there; in a denser bar, `data-keys="below"` hangs it under its icon. A key with no control in sight stands in a panel along the window's bottom edge. A page of more than about eight such keys gives each a `group`, which makes the panel and the card columns under headings, and a `short` of one to three words; a key and its opposite are one entry. `o` and `O`, which open and close detail, are `keys.js`'s own: it works out what they move from the page's `<details>`, or from what the page tells it.
- **Pill**: a mono word in a hairline capsule, the only fully rounded shape; active is accent fill with ground text.
- **Input, textarea, select**: hairline on `ground-2`, radius `--radius`, focus turns the border accent. Label and hint are `v-meta`; an error is `v-meta` in accent-2.
- **Switch**: a hairline track and a hollow dot; checked is an accent-filled track with a ground dot, so on reads from across the page.
- **Scheme button**: one icon in muted, `id="scheme"`, at the right end of the header row, in a group of its own, where `keys.js` puts the `?` button before it in the same class; a sun by day and a moon by night, accent on hover; no label. A click opens the card of schemes, which [`schemes.js`](schemes.js) draws; `i` switches day and night without it.
- **Table**: a rule under the head, hairlines between rows, nothing vertical. Heads are `v-meta`; numbers `v-num`, right-aligned. A table wider than the measure leaves the column and takes the page width at full size; a head that still wraps wants fewer columns, since `v-meta` has one size and does not step down.
- **Note**: a 2px bar on the left (edge; accent-2 for caution), `v-small` muted text, and a `v-meta` title only when the note has a name.
- **Figure, code**: the filled boxes: hairline on `ground-2`, radius `--radius`; the caption `v-small` muted, its source in `v-num`. Code that is the page's subject, as in a diff, stands on `ground` instead, only its heads and gaps on `ground-2`. Code is highlighted with the hues by Flexoki's syntax mapping (its Mappings table on [stephango.com/flexoki](https://stephango.com/flexoki)). Punctuation and operators are muted; comments and docstrings, quotes included, faint. A string's quotes take the string's colour, built-in types and constants (`int`, `True`) yellow, and variables stay body ink, ALL_CAPS ones included, since blue would turn a whole block blue.
- **Heading anchor**: a `¶` in accent that appears on hover, so the margin stays clean while reading.
- **Contents**: the `v-meta` word "contents" over `v-small` muted links, the current one in accent.
- **Steps, definitions, footnotes**: step numbers in `v-num` muted, in a margin column beside the text; a term in `v-h3` with its definition in muted under a hairline; footnotes as a list under a hairline, numbers in accent.
- **Overlay** (dialog, menu, tooltip, toast): `over`, a hairline, radius `--radius`. The dialog backdrop is strong at 40% and does the layering; a highlighted menu item is wash with accent text.
- **Chart**: `dataviz` picks the form and the house paints it. Grid lines are edge, the baseline muted, the data body ink, and the one series that carries the point accent with the wash under it. Three or more series take `series-1` onward, in order, each labelled where its line ends or beside its marks, since the five are muted and by night green and purple sit close; past five, fold the rest into "other" or split the chart, and a scatter takes the first three only. A series that carries the point still takes the accent, and the others keep their slots. A radar's areas fill at 18%.
- **Two-valued data** (hit and miss, added and removed): the first value sits on `wash`, the second on accent-2 at 18%, its line number or marker in accent-2 at weight 500. A diff takes `add` and `del` instead, their washes for the lines and their marks for the words.
- **Diagram**: `FIGURES.md`.
- **Motion**: colour transitions at 150ms, overlays fade in place at 200ms, and the place a jump lands on is marked by a brief wash.
- **Focus**: a 2px accent outline, 3px off the element.

## Tailwind v4

`@import "tailwindcss"; @import "./tokens.css";` in that order, so the token rules land after preflight in the same layers, then expose the tokens as utilities in one `@theme inline` block: each colour token `--x` in `tokens.css` as `--color-x: var(--x)`, each font token under its own name (`--font-body: var(--font-body)`), and the three whose Tailwind name differs:

```css
@theme inline {
  /* the colour and font lines */
  --spacing-measure: var(--measure);
  --spacing-page: var(--page);
  --radius-soft: var(--radius);
}
```

Base UI (`@base-ui/react`) supplies the behaviour for field, switch, toggle group, dialog, menu, tooltip, toast and collapsible; the lines above are the paint. The bundler rewrites `light-dark()` into a polyfill keyed on `color-scheme` declarations, which is why day and night switch by `data-theme` on the root and never by writing `style.colorScheme`.
