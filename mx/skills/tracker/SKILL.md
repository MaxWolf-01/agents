---
name: tracker
description: "Tracker conventions: the ticket tree, how a ticket is filed, fetched, claimed, ruled on and retired, and the board that shows them all. Use when filing or fetching a ticket, picking work from the frontier, cutting a ticket into child tickets, recording a ruling, rendering the board, or when another skill says \"publish to the issue tracker\"."
---

# Tracker

The tracker holds one kind of file, a **ticket**: one file per ticket in a flat directory, its slug its id. `parent: <slug>` makes it the **child ticket** of another, and the tree goes as deep and wide as the work needs. A project's `agent/` is a git repo of its own inside the repo it plans, which ignores it: the **agent repo** holds the tickets and the rest of the planning, and every tool finds it there unconfigured. The tracker is its `tickets`, read in its main checkout.

A project whose tickets also land in repos other than these two lists them in `agent/repos.toml`, and each ticket names the ones its work touches in `repos:`, written when it is filed or cut; `tracker repos --help` says what the list holds.

The `tracker` command owns every mechanical read and write of those files, and `tracker --help` is their reference: publishing to the issue tracker is `tracker new`, fetching a ticket is `tracker context`. Its check runs over the staged tickets from a pre-commit hook (`/mx:project-setup` wires it into a repo), so a file no reader could read is refused where it was written. No command writes the body, the prose the agent puts in the file: its shape is below, and [SLICING.md](SLICING.md) is how one ticket is cut into child tickets.

## The ticket file

All of a ticket's metadata is frontmatter, and the fields are `tracker get --help`'s; `tracker new --help` says what the ones a ticket is filed with hold. Three of them are judgments rather than bookkeeping:

- **priority**: the agent's reading of how soon the ticket matters to the user, never their chore to rank: how important it seemed in the context it came up in, and how much emphasis and enthusiasm they put behind it. An idea they only mentioned is judged the same way, so it is not the lowest by rule.
- **size**: the user's own time on it, never the agent's. XS under 15 minutes, S about 20, M about an hour, L half a day, XL several sessions.
- **needs-user**: the user is in the loop for this one, so dispatch keeps it from a worker and their ruling is what lands it.

**The H1 is the ticket's short name**, the few words a board row shows, and the slug is the same words kebab-cased. Both name what the work delivers, so a reader skimming the board knows the ticket without opening it: "Retry failed uploads", where "Upload panel queue" names only where the work happens. The sentence a title would carry goes in the brief instead. Under it come these sections, in this order and in `GLOSSARY.md`'s vocabulary:

- **`## Brief`**, always, right under the H1: the intent and why it matters, as a technical stakeholder writes it, read cold. A proposal's says what it was cut from.
- **`## User stories`**: numbered, `As an <actor>, I want <a capability>, so that <a benefit>`.
- **`## Properties`**: `- P<n> <the property>`, one always or never sentence each. The id is permanent, and every descendant cites it `<slug>#P<n>`.
- **`## Decisions`**: the calls, each carrying the **call mark** that says who settled it.
- **`## Testing seams`**: the seams the work is tested at, and their oracles.
- **`## Out of scope`**: what this ticket will not do, each with its reason.
- **`## Fog`**: in-scope work whose question cannot yet be stated (`/mx:grilling`, Fog and scope).
- **`## Acceptance criteria`**, always: `- [ ]` items, what the work has to hold to be done.
- **`## Questions`**: the calls only the user can make, below.
- **`## Comments`**, always, at the bottom: notes, follow-up conversation and a worker's closing comment. A research finding lands in the ticket that asked for it, here or in the design sections, its detail in a research file (`/mx:research`).

Every section but the three marked always appears only when it has content. Read [`/mx:grilling`'s DESIGN.md](../grilling/DESIGN.md) in the round that writes the design sections, User stories through Fog: it is how each one is written.

**A ticket states the work**: what it is for, what it must hold, what was decided. How its build is shown, reviewed and landed is derived from the ticket and the skills when the build runs, so the ticket carries none of it and a change to the skills reaches every ticket at once. A ticket that makes sense only with the conversation that produced it still holds a decision nobody made: grill it (`/mx:grilling`) rather than lengthen the brief.

### Questions

One `- [Dn] **headline** detail` item each, the tag continued from the highest the file already carries so it names one thing for good:

```markdown
## Questions

- [D1] **Retry the upload, or fake the clock?** A retry hides a real slowdown; a fake clock makes the test say nothing about timing.
- [D2] **Keep the test in the fast suite?** It takes four seconds either way.
  - Ruled 2026-09-21: keep it in the fast suite.
```

A question is open, and shows in the board's needs-me group, until a `Ruled <date>:` line sits under it. A worker's question reaches the ticket with its report, which puts it in front of the user; `tracker rule` writes the answer under it, before the build's merge or after it. Every question belongs to a ticket: one with no ticket to hang on is filed as a proposed ticket, whose ruling is the answer. A question the ruling on a build leaves open is filed as a proposed ticket then and ruled there, so a done ticket carries none.

## The tree

A ticket's **context** is its own body and every ancestor's, so a parent ticket says once what its children are parts of and a child ticket never repeats it.

Every ticket file is written and committed in the agent repo's main checkout, on the branch it has out, so a ticket change needs no branch or merge of its own. A project worked from two machines has a main checkout on each, kept in step by the sync hook (`tracker hook` installs it), which pushes each commit in the agent repo to its upstream as it is made, merging first whatever the other machine pushed; a ticket both machines changed stops that merge at a conflict for whoever committed second to resolve, and ticket commits in that checkout wait until it is resolved (`tracker sync --help`). Whoever merges into the trunk pushes it, as on one machine. The writers are the sessions working with the user and the orchestrator of a build (`/mx:dispatch`). A worker opens no ticket file, and `tracker` refuses every write from a `ticket/<slug>` branch; what a worker has to say reaches its ticket when the orchestrator imports the report it committed at `agent/show/<slug>/report.md`, and `tracker check --help` says what the commit hook refuses of either.

**A parent ticket is ruled whole**, with its children, at its close-out: the full suite and the review one level up, what they propose filed as proposed tickets and what is the user's as ticket questions (`/mx:dispatch`). A parent that is itself a child is ruled whole at its own close-out. From the parent's review page the user can still amend, redo or reject a single child.

## State

`tracker` decides which status may follow which and names the rule a refusal breaks. What they mean:

- **proposed**: an agent filed it on its own reading, where whether the work is wanted at all is the user's call (friction a worker hit, a taste call, a guard the spec does not name), and nobody has promoted it yet; the turn that filed it names that call. Work an agent could do or dispatch now is filed `open` and dispatched (`/mx:dispatch`, Punts get filed, never buried). It waits off the frontier for a **triage** (`/mx:triage`), which drops it, merges it into another ticket, or promotes it to open; the user's own "build this" makes it open at once. Its brief says what it was cut from. It may record a problem, bug, inefficiency or research question without offering a solution.
- **open**: ruled, and not yet built. A ticket the user asked for in conversation is ruled already, and so is an idea of theirs that they only mentioned, whose brief quotes their words, a child of a ticket being cut (SLICING.md) and a proposal a triage promotes as bookkeeping (`/mx:triage`); silence is not a ruling.
- **claimed**: a session holds it, a worker resumed to revise included. Where several run at once, one agent is the sole claim-writer.
- **review**: the work is finished and waits for the user's **ruling**, made on the calls the landing shows them, or as a line in chat. Which tickets in review unblock their dependents is `tracker frontier --help`'s.
- **done**: the user's accept, given or standing, and nothing less: the ticket's work has reached the branch the user's accept merges it into, for a child the branch above its parent, which the parent's accept brings it to. A listed repo is read the same way, its trunk standing in for the branch the work lands on. A ticket with no code (no range in `diff:` and no branch in any of its repos) is done on the user's ruling once every child ticket is; a ticket the user is in the loop for (`needs-user`), with no branch to merge, at the ruling itself. Each travels the same statuses to get there.

The ruling has four outcomes: **accept** the build, **amend** it with the user's comments, **redo** it from the ticket, or **reject** the ticket with it. `/mx:dispatch` runs each one. What the ruling asks of the user is the calls `/mx:dispatch`'s sort finds theirs to make, each shown to them, with the review page as the drill-down. A build carrying none merges into its parent ticket's branch on their **standing yes**, with nothing put to them; a yes they gave at the start of a tree ("all your calls, just go") carries work that far too. Into the trunk, the standing yes covers a build that is Ship or Show, and one that is Ask waits for the user's word on that work: their standing instructions say which a merge is, what counts as their word, and that a review they are in holds every merge. A reason for a rejection that the next build must know goes where rules live: an ADR, the project's AGENTS.md, the tool's config.

Two facts carry **provenance**. Whether the ticket is wanted at all is its status, a triage's promotion giving its reason in the commit that made it. Whose framing it carries is marked inline: an approach an agent sketched says so ("options sketched by agent <date>, frame unconfirmed"), and unmarked framing reads as agent-sketched. Acceptance criteria that keep the option space open ("options outside this list count") hand the session working the ticket the problem, not the menu it arrived with.

### Landing without the user

A merge that is **Ship** or **Show** (the git block of the user's standing instructions) lands before the user has looked at it; a Show stays listed until they have. Step 1 is for both, the rest for a Show.

1. **Does it change an ask path?** A repo marks each path whose changes wait for the user with `land=ask` in its `.gitattributes`. In every repo the merge lands in:

   ```
   git --attr-source=<trunk> diff --name-only <trunk>...<branch> -- ':(top,attr:land=ask)'
   ```

   Exit 0 with nothing printed is a merge that changes none. A path printed, or a failure, makes it Ask. The list is read from the trunk, so a branch cannot take its own paths off it. What the list holds is the user's call.
2. **Mark it before it lands**: `tracker set <slug> unseen=true`, on the ticket whose branch reaches the trunk. The board then lists it as landed and not seen, and `tracker retire` keeps its tree, its show with it. A build that turns out not to land drops the field again (`unseen=`).
3. **Clear it once the user has looked**: any word of theirs on what it built, its show or its review page, is `tracker set <slug> unseen=`, then `tracker retire`.

The ruling still comes, after the landing. An amend is a new ticket, since the old one is done. A reject is a `git revert -m 1` of the merge in each repo; where later work already builds on it, a new ticket that fixes it forward instead. A redo is that revert and a new ticket carrying the old one's brief and the user's reason.

## Supersede

A newer artefact never leaves the older one looking live, since agents read whatever exists as current truth. A superseded file is **tombstoned** (one line at the very top: `> Historical artifact as of <date>, superseded by <successor>. Not current; kept as the reasoning trail.`) or, with no reader value left, deleted, which git history keeps.

While nothing is built on a ticket's answer, a later decision that overturns it amends it in place, marking the changed claim inline (`(amended <date>, was <old>)`). Once code reads the answer, it is the reasoning behind that code: leave it, file a ticket that supersedes it, and put a one-line forward pointer on the old one. Either way the **sweep** follows in the same session: grep the retired claim across `agent/tickets/`, `GLOSSARY.md` and `decisions/`, since a copy left standing is current truth to every later reader. A sweep that cannot run now is a ticket with a blocking edge.

## Retire

A **finished tree** leaves the live tracker through `tracker retire`, whose `--help` says what a finished tree is and what goes with it. Dispatch runs it after its landings, and a session that writes a `done` itself runs it after that commit. What a README, a PR or the build still needs is promoted out of `agent/show/` before the `done` (`/mx:show`'s `WORKFLOW.md`, Promotion). `git log --diff-filter=D -- tickets show prototypes`, run in the agent repo, is where retired work is read afterwards.

Work a session did without a ticket has none to retire: its artefacts stay with the session's records. A prototype answers a design question, which makes its work a ticket's, and leaves with that ticket.

## Board

The board is the tracker as one page; `board --help` says what it shows and how it is served. A ticket's row lists its show directory, and an executable file there (`/mx:show`, A runnable artifact) gets a button carrying the command that runs it from the code repo's root. The human runs `board`. A session that changes tracker state renders once after it, `board --no-watch --no-open`, so the page on disk is current for whoever opens it next.
