# A figure on GitHub

A figure embedded in a markdown file GitHub renders (a README, a doc page, an issue) wears the On GitHub skin in [`house-style/FIGURES.md`](house-style/FIGURES.md) and follows the mechanics in [`SVG-FIGURES.md`](SVG-FIGURES.md), but for this.

## A label sits beside its connector

A transparent page has no colour for the mechanics' opaque backing rect, so every label goes beside its line or in clear space, and a connector is routed around a node, never under one.

## Two renders, one source

The figure's page reads three query parameters: `theme=day|night` pins the scheme, `bare` hides the page's chrome and makes its background transparent, and `gh` puts GitHub's page colour behind the figure, to judge it where it will sit.

```css
.bare body { background: transparent; }
.gh body { background: light-dark(#ffffff, #0d1117); }
```

Render the bare figure once per scheme at the size of its `viewBox`, device scale 2, with Chromium's `--default-background-color=00000000`, which keeps the PNG's ground transparent. The markdown embeds both, and GitHub shows the one for the reader's theme:

```html
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/out/<name>-dark.png">
  <img alt="<the figure's facts, in sentences>" src="docs/figures/out/<name>-light.png" width="880">
</picture>
```

The alt text states what the figure states. Look at both renders over `?gh` before presenting.
