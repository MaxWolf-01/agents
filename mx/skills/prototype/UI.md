# UI Prototype

Generate **radically different UI variations** on a single route, switchable from a floating bottom bar. The user flips between variants in the browser and picks one, or asks for parts of several built whole in the next round.

## Two sub-shapes: strongly prefer sub-shape A

A UI prototype is judged best **butting up against the rest of the app**: real header, real sidebar, real data, real density; on a route of its own, every variant looks fine. Use sub-shape A whenever an existing page could plausibly host the variants, and sub-shape B only when none could.

### Sub-shape A: adjustment to an existing page (preferred)

Variants render **on the existing route**, gated by a `?variant=` URL search param; its data fetching, params and auth stay, and only the rendering swaps.

Something with no page yet that *would naturally live inside one* (a new section of the dashboard, a new card on the settings screen, a new step in an existing flow) is still sub-shape A: mount the variants inside the host page.

### Sub-shape B: a new page (last resort)

For a thing with no existing page to live inside, such as an entirely new top-level surface or a flow that embeds nowhere sensible: a **throwaway route**, with the same `?variant=` pattern.

## Process

### 1. State the question and pick N

N is the number of rival whole designs the question holds: two, or ten or more.

Write the plan in one line (how many variants of what, on which route), in the prototype's location or a top-of-file comment.

### 2. Generate radically different variants

Variants are **structurally different**: in layout, information hierarchy and primary affordance, not just colour. Where two drafts come out too similar, redo one with explicit guidance against the shape they share ("do not use a card grid").

Two more tests every variant passes before it is offered for a pick:

- **Different at rest.** Loaded and left untouched, each variant differs on what a reader sees first, before anything is opened, hovered or expanded.
- **Whole.** Each variant is a complete design that could ship as it stands. Where the question has independent axes (where a panel sits, how its rows read), each variant commits to one answer on every axis, so the user never assembles a design to pick one. The axes may also be exposed beside the wholes (step 4) where that helps the user see more variations or try a combination of their own; the pick is still offered from the wholes.

### 3. Wire them together

One switcher component on the route reads `?variant=` and renders that variant with the page's data, and the floating switcher (step 4) beside it; for sub-shape B, the throwaway route under `/prototype/<name>` mounts it.

### 4. Build the floating switcher

A small fixed-position bar at the bottom-centre of the screen.

It has a left and a right arrow that cycle through the variants, wrapping around, and between them the current variant's key, with its name where it exports one, e.g. `B: Sidebar layout`.

Behaviour:

- Clicking an arrow updates the URL search param.
- Keyboard: `←` and `→` also cycle, except while an `<input>`, `<textarea>` or `[contenteditable]` has focus.
- Visually distinct from the page (a high-contrast pill, a subtle shadow), so nobody takes it for part of the design being judged.
- Hidden in production builds: gate on `process.env.NODE_ENV !== 'production'` or an equivalent check.

Where the axes are exposed beside the wholes (step 2), the bar also carries one control per axis, each kept in its own search param beside `?variant=` (e.g. `?variant=B&panel=left`). Cycling to a variant resets every axis to that variant's answers.

### 5. Hand it over

Give the user the URL and the `?variant=` keys. The useful feedback is usually **"I want the header from B with the sidebar from C"**: that is the design they want, and the next round offers it built whole.

### 6. Capture the answer and clean up

Once a variant has won, capture the answer (which variant and why) and the prototype as rules 7 and 8 of the [SKILL](SKILL.md) say, and rewrite the winner into the real code: into the existing page (sub-shape A) or a real route (sub-shape B).
The losing variants, the throwaway route and the switcher leave the app tree for where rule 7 puts a captured prototype, and the full set is kept there for as long as the work is being built.

## Anti-patterns

- **Sharing too much code between variants.** A shared `<Header>` is fine; a shared `<Layout>` is not, since each variant has to be free to throw out the layout.
- **Wiring variants to real mutations.** A variant that has to mutate points at a stub.
- **Promoting the prototype directly to production.** Variant code has no tests and minimal error handling; rewrite it properly when you fold it in.
