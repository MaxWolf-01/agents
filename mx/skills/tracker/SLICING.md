# Cutting a ticket into child tickets

A ticket is cut into **child tickets** where its contexts are independent: a child's worker needs little of the others' context and hands back something compact (a component behind a clean interface, an independent research path, a black-box check).
Everything else stays one ticket, however long: one worker builds it, its vertical slices landing as commits in order, and hands off to a fresh worker when its context passes its mark.
Every cut costs coordination and loses information at the boundary, so size alone never makes one.

Cut as soon as the grilling's frontier is empty (`/mx:grilling`), ratified or not: what the user has not ruled on travels into the child tickets as the assumptions their workers carry.
Leave the ticket being cut as written, except to number properties an earlier round left without ids.

## 1. Read the code first

Look for prefactoring that makes the implementation easier: make the change easy, then make the easy change.

## 2. Draft the slices, then find the independent parts

Draw the work up as vertical slices first, whether they become child tickets or commits of one:

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer
- A completed slice is drivable or verifiable on its own
- Any prefactoring should be done first

</vertical-slice-rules>

Then test each candidate child for **independent context**: could its worker build it from the ticket context and the interfaces it consumes, without reading what its siblings build, and hand back something its dependents take whole?
Slices that fail the test against each other are one ticket.
Slices that share one surface (one UI, one document, one API façade) fail it, however few files they share.

Give each child its **blocking edges**: the tickets that must be done before it can start.
Prefer orderings that make the work **drivable early**, since every slice that lands before a drivable surface exists accumulates unreviewed taste debt.

**Settle the shapes before the cut.** Children build on each other unruled until the close-out, so an interface or data shape they consume is decided in the Decisions of the ticket being cut before any child is filed.
Test each blocking edge: if the blocker came back wrong, would the fix to the dependent be an amend? Where it would be a rewrite, the shape is still open, and the cut waits for it.

**Properties stay on the ticket being cut**, where every child reads them. A property no single child can make hold means the cut is wrong: merge the children, or split the property at the seam.

**Stamp floors.** A child building a surface with a promoted floor (the ticket's Decisions) carries it as an acceptance criterion: "the prototype at `<path>` is the quality floor: match it or consciously beat it; its incidental slop is not the target; name deviations in the closing comment."

**A part whose question you can state now, but whose answer nobody holds, is a child ticket like any other**: its acceptance criteria say what is decided, the answer lands in the Decisions of the ticket being cut, and every child that needs the answer is blocked by it.
One the user has to be in the loop for carries `needs-user`. Fog stays uncut (`/mx:grilling`, Fog and scope).

Two exceptions to vertical slicing:

- **A wide refactor**, one mechanical change (rename a column, retype a shared symbol) that breaks call sites across the whole codebase at once, is sequenced as **expand-contract**: a ticket that adds the new form beside the old; the call sites migrated in batches (per package, per directory), each its own ticket blocked by the expand and green on its own; a ticket that deletes the old form, blocked by every batch. Where even the batches can't stay green alone, land them on one branch of their own, cut from the trunk, all blocking a final integrate-and-verify ticket, the only place green is promised.
- **A cross-cutting capability** (the shared renderer, the error boundary) that a property needs under every slice is one deliberately horizontal ticket: schedule it early, and block the children that need it on it. Greenfield hides these most.

## 3. File them

`tracker new <slug> --parent <the ticket being cut> --status open --priority <1 to 5> --size <XS to XL>` per child, in dependency order.
`open`, since how a ticket is cut is your call; the priority comes from what the user has said about the work and the child's place in it; the size is, for most children, the time to read the closing comment and the show.

The brief names the calls of the parent ticket this child rests on, by their call marks, so its worker knows what it builds on and files none of them again.

## 4. Report the breakdown, then dispatch

Check the breakdown against the vertical-slice rules and the independence test yourself: the user judges the built tree at its close-out, not the cut.
Render the board, report the breakdown on [the session page](../session-page/RULES.md) as a numbered list (slug, blocked by, what it delivers), and go straight on to `/mx:dispatch`, at any size.
