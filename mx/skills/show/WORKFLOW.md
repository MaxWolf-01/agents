# Show in the mx workflow

## A landing's show

Every landing (`/mx:dispatch`) comes with its review page and one show, a build that puts no call to the user included; a typo or a rename goes without one, and the landing says so in a line.
The show is for the user's understanding of what was built, and is built around the calls the landing puts to them, where there are any.
Whether the tests are green or it runs is not the show's to demonstrate, and a build that does not run has no show.
Its reader has the product sense and none of the weeds: technical, did not build it, wants to understand it, told accurately and never sold.

- **One per landing.** A tree's show covers every child ticket in review, in the parent ticket's directory; a tick that brings another to review rebuilds it rather than adding a second. A standalone ticket's goes to its own.
- **Built by a fork** of the session landing the work (`spawn --fork`), which holds the conversation the user's questions came from.
- **Top down.** It opens with the intent and the change to how the parts fit, a figure where the structure moved; each lower level appears only where the one above needs it, and the code diff, on the review page, comes last. So a mistake high up is caught before the diff is read.
- **The few things the user would notice.** Each gets a caption of a sentence or two, the cells the grid in `WHAT-TO-SHOW.md` picks, and numbered notes on where to look. The commands a run made sit folded under what they produced.

It is usually the output of a run of the full-path checks the change reaches (`/mx:testing`), so the script that makes it (`DEMOS.md`, A runnable artifact) is the natural home for those checks.

## Who builds it

Every artifact is built by a subagent or a fork, never by the session answering the user, so its render and debug loop stays out of that session's context.
The prompt says who reads the page and the questions they bring, in the order the page answers them (`PAGES.md`, Build).

- **A subagent**: its prompt also names the artifact, its output path and the sources on disk to read. It runs at medium effort, since its own render checks its work.
- **A fork** (`spawn --fork`), where the conversation itself is the source the artifact needs and no file carries it.

The builder hands back the path once it has done all of Produce and present (`SKILL.md`), with every place where drawing the thing showed its source to be unclear or to contradict itself: those go back into the design before the page is shown.

## Committing a show

A ticket's show is committed with the round or the landing that made it, in the agent repo's main checkout as a ticket file is, and leaves with the ticket (`/mx:tracker`, Retire).

## Promotion

A figure or an output that a README or a PR description needs moves to the `docs/` or `assets/` directory that document already reads from: the render, its source and the script that regenerates it travel together, every reference repointed in the same commit, and no copy stays behind, since the show directory goes with its ticket.
A PNG the README embeds is committed with it; an image in an issue or a PR description is pushed with `gh-asset push` for its URL; a script that asserts moves under `make check`.
The move is your own call, and no ruling gates it.
