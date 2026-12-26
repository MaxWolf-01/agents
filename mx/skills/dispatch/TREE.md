# A ticket with child tickets

What the loop in [`SKILL.md`](SKILL.md) adds where the ticket you work has children.

## Setup (once)

1. **The ticket holds the branch its children merge into**, in its own worktree of the code repo, and stays claimed (`dispatch claim <slug>`) until its close-out.
   Cut both from the branch above (its parent ticket's, or the trunk) with `git worktree add ../<repo>-<slug> -b <slug>`, and a `<slug>` branch from the same base in each listed repo a child names.
   The worktree needs no `agent/`: `dispatch` finds the agent repo from there.
2. **One orchestrator per tree, and check the neighbours.** Read the tracker for other trees' open and claimed tickets.
   Where another tree's design space or file surface overlaps this one's, let the user decide whether to serialize: a shared design space is one piece of work wearing two names, where small merge conflicts are fine.

## Landing a child

A child is ruled with its parent, so it lands on your read: `dispatch review <slug> --merge`, onto the parent's branch.
Its ticket branches stay until the parent's accept, which reads them.
Announce it in one line: merged into the parent's branch, its calls waiting for the close-out.

A call of the user's that its dependents would build on (a shape they consume) holds the merge instead: it becomes a question on the ticket, and the child waits unmerged, holding its dependents, until the user rules.

Where the user criticises one merged child, run the ruling on that child:

- **Amend** → it revises on top of the parent's branch and merges again on your read; re-verify, and resume each sibling built on it that goes red.
- **Redo, reject** → also revert its merge in each repo (a revert, so what merged after it stays), empty its `diff:`, re-verify its siblings, and rebuild the show without it.

## The close-out

This tree's frontier empty, and every child `done` or merged into your branch:

1. Run the full suite on your branch, and the full-path checks the tree's changes reach, on a host that has what they drive (`/mx:testing`).
2. **The review one level up**: a `/mx:code-review` of your branch against the branch it cut from, with the ticket's context as its spec, since incoherence between children shows only in the whole.
   It is one more child ticket, filed `open` with `--close-out`, its body naming the range; its worker reviews, fixes and aggregates, and you integrate it as usual.
   What it proposes is disposed of as a punt is, and the close-out goes on at step 3 when the frontier empties again: steps 1 and 2 run once.
3. **Put the tree up for its ruling.** `tracker set <slug> status=review`, and run the sort over the whole tree.
   Tell the user on [the session page](../session-page/RULES.md): the commits that fixed, the tickets filed, each proposed one with the call it waits on, and what was left, with its reason; and put the tree's calls to them.
   With none, the tree lands in the trunk as a ticket dispatched from it does, and in a parent ticket's branch on their standing yes.
4. **The user rules on the parent, whole.** File a question the ruling leaves open outside this tree, since `dispatch accept` refuses a tree holding a child neither `done` nor merged.
   - **Accept** → land the parent's branch on the branch above with `mq merge` (`mq --help`), its message recording the rulings and what was left, with a `Ticket: <slug>` trailer. Landed → `dispatch accept <slug>` from the branch above, then remove the parent's worktree and branch. Red, or a conflict → fix on the parent's branch, and sort again.
   - **Redo** → discard the parent's branch and worktree and each child's, revert each child's merge in the agent repo and empty its `diff:`, and reset the children to `open` (rewritten first where the miss needs grilling); build again from Setup.
   - **Reject** → the same discard and reverts, then `tracker drop` on each child and the parent, the reason in its `--message`.

Then stop the loop.
