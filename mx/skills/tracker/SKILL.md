---
name: tracker
description: "The ticket tree. Use when filing or fetching a ticket, picking work from the frontier, cutting a ticket into child tickets, recording a ruling, retiring finished work, rendering the board, or when another skill says \"publish to the issue tracker\"."
---

# Tracker

The tracker holds one kind of file, a **ticket**: `agent/tickets/<slug>.md`, its slug its id.
`parent: <slug>` makes it the **child ticket** of another, to any depth.
`agent/` is the **agent repo**, a git repo of its own that the project ignores; its main checkout is where every ticket is read, written and committed, so a ticket change needs no branch.
A project whose tickets land in other repos too lists them in `agent/repos.toml` (`tracker repos --help`), and each ticket names the ones it touches in `repos:` when it is filed or cut.

The `tracker` command owns every mechanical read and write, and `tracker --help` is their reference: publishing to the issue tracker is `tracker new`, fetching a ticket is `tracker context`.
Its check runs from a pre-commit hook, which `/mx:project-setup` wires in.
The body is yours to write, in the shape below; [SLICING.md](SLICING.md) is how a ticket is cut into child tickets.

## The ticket file

The frontmatter's fields are `tracker get --help`'s, and `tracker new --help` says what the ones a ticket is filed with hold. Three are judgments:

- **priority**: your reading of how soon the ticket matters to the user, never their chore to rank: how important it seemed in the context it came up in, and how much emphasis and enthusiasm they put behind it. An idea they only mentioned is judged the same way, never the lowest by rule. A priority whose last change quotes the user in its commit is their own: only newer words of theirs change it, quoted in the `--message`.
- **size**: the user's own time on it, never the agent's. XS under 15 minutes, S about 20, M about an hour, L half a day, XL several sessions.
- **needs-user**: the user is in the loop for this one, so dispatch keeps it from a worker and their ruling is what lands it.

**The H1 is the ticket's short name**, the few words a board row shows, and the slug is the same words kebab-cased.
It names what the work delivers, "Retry failed uploads", where "Upload panel queue" names only where the work happens.
Under it come these sections, in this order and in `GLOSSARY.md`'s vocabulary, each only when it has content but for the three marked always:

- **`## Brief`**, always: the intent and why it matters, as a technical stakeholder writes it, read cold. A proposal's says what it was cut from.
- **`## User stories`**: numbered, `As an <actor>, I want <a capability>, so that <a benefit>`.
- **`## Properties`**: `- P<n> <the property>`, one always or never sentence each. The id is permanent, cited as `<slug>#P<n>`.
- **`## Decisions`**: the calls, each carrying the **call mark** that says who settled it.
- **`## Testing seams`**: the seams the work is tested at, and their oracles.
- **`## Out of scope`**: what this ticket will not do, each with its reason.
- **`## Fog`**: `/mx:grilling`, Fog and scope.
- **`## Acceptance criteria`**, always: `- [ ]` items, what the work has to hold to be done.
- **`## Questions`**: the calls only the user can make, below.
- **`## Comments`**, always, last: notes, follow-up conversation, a worker's closing comment. A research finding lands in the ticket that asked for it, here or in the design sections, its detail in a research file (`/mx:research`).

Before you write a design section, User stories through Fog, read [`/mx:grilling`'s DESIGN.md](../grilling/DESIGN.md).

**A ticket states the work**: what it is for, what it must hold, what was decided.
How its build is shown, reviewed and landed comes from the skills when the build runs, so leave it out.
A ticket that makes sense only with the conversation behind it holds a decision nobody made: grill it (`/mx:grilling`) rather than lengthen the brief.

### Questions

One `- [Dn] **headline** detail` item each, the tag continued from the highest the file already carries:

```markdown
## Questions

- [D1] **Retry the upload, or fake the clock?** A retry hides a real slowdown; a fake clock makes the test say nothing about timing. My pick: the fake clock, since the slowdown has a benchmark of its own.
- [D2] **Keep the test in the fast suite?** It takes four seconds either way.
  - Ruled 2026-09-21: keep it in the fast suite.
```

The detail of a design or permission question ends with the asker's pick and one line of why, or says why there is none.

A question is open, and in the board's needs-me group, until `tracker rule` writes the user's answer under it.
A question with no ticket to hang on, or one a build's ruling leaves open, is filed as a proposed ticket, whose ruling is the answer.

## The tree

A ticket's **context** is its own body and every ancestor's, so a child ticket never repeats its parent.

Ticket files are written by the sessions working with the user and by the orchestrator of a build (`/mx:dispatch`).
A worker opens none: it commits a report at `agent/show/<slug>/report.md`, which the orchestrator imports.
A project worked from two machines keeps its two main checkouts in step by the sync hook (`tracker sync --help`).

**A parent ticket is ruled whole**, with its children, at its close-out (`/mx:dispatch`), and a parent that is itself a child at its own.
From its review page the user can still amend, redo or reject a single child.

## State

`tracker` decides which status may follow which. What they mean:

- **proposed**: an agent filed it on its own reading, and whether the work is wanted at all is the user's call (friction a worker hit, a taste call, a guard the spec does not name), which the turn that filed it names. It waits off the frontier for a **triage** (`/mx:triage`) or the user's own "build this". It may record a problem or a research question without offering a solution. Work an agent could do or dispatch now is filed `open` instead.
- **open**: ruled, and not yet built. A ticket the user asked for in conversation is ruled already, and so is an idea of theirs that they only mentioned, whose brief quotes their words, and a child of a ticket being cut; silence is not a ruling.
- **claimed**: a session holds it, a worker resumed to revise included. Where several run at once, one agent is the sole claim-writer.
- **review**: the work is finished and waits for the user's **ruling**.
- **done**: the user's accept, given or standing, and nothing less, with the work on the branch that accept merges into: for a child, the branch above its parent. A ticket with no code is done on the user's ruling once every child is; a `needs-user` ticket with no branch, at the ruling itself; both pass through `claimed` and `review` to get there.

The ruling has four outcomes, which `/mx:dispatch` runs: **accept** the build, **amend** it with the user's comments, **redo** it from the ticket, or **reject** the ticket with it.
A build that carries no call of the user's merges into its parent ticket's branch on their **standing yes**, with nothing put to them; a yes they gave at the start of a tree ("all your calls, just go") carries one with calls that far too.
Into the trunk the standing yes covers Ship and Show, and Ask waits for the user's word on that work (the git block of their standing instructions).
A reason for a rejection that the next build must know goes where rules live: an ADR, the project's AGENTS.md, the tool's config.

An approach an agent sketched is marked inline ("options sketched by agent <date>, frame unconfirmed"), and unmarked framing reads as agent-sketched.
Acceptance criteria that keep the option space open ("options outside this list count") hand the session working the ticket the problem, not the menu it arrived with.

### Landing without the user

A merge that is **Ship** or **Show** (the git block of the user's standing instructions) lands before the user has looked at it. Step 1 is for both, the rest for a Show.

1. **Does it change an ask path?** A repo marks each path whose changes wait for the user with `land=ask` in its `.gitattributes`. In every repo the merge lands in:

   ```
   git --attr-source=<trunk> diff --name-only <trunk>...<branch> -- ':(top,attr:land=ask)'
   ```

   A path printed, or a failure, makes the merge Ask. The list is read from the trunk so that a branch cannot take its own paths off it; what it holds is the user's call.
2. **Mark it before it lands**: `tracker set <slug> unseen=true`, on the ticket whose branch reaches the trunk. The board lists it as not seen, and `tracker retire` keeps its tree. A build that turns out not to land drops the field again (`unseen=`).
3. **Clear it once the user has looked**: on any word of theirs about what it built, its show or its review page, `tracker set <slug> unseen=`, then `tracker retire`.

A ruling that comes after the landing: an amend is a new ticket; a reject is a `git revert -m 1` of the merge in each repo, or a new ticket that fixes it forward where later work builds on it; a redo is that revert and a new ticket carrying the old brief and the user's reason.

## Supersede

Agents read whatever exists as current truth, so a superseded file is **tombstoned** with one line at the very top (`> Historical artifact as of <date>, superseded by <successor>. Not current; kept as the reasoning trail.`) or, with no reader value left, deleted.

A later decision that overturns a ticket's answer amends it in place while nothing is built on it, the changed claim marked inline (`(amended <date>, was <old>)`).
Once code reads the answer, leave it, file a ticket that supersedes it, and put a one-line forward pointer on the old one.
Either way **sweep** in the same session: grep the retired claim across `agent/tickets/`, `GLOSSARY.md` and `decisions/`. A sweep that cannot run now is a ticket with a blocking edge.

## Retire

A **finished tree** leaves the live tracker through `tracker retire` (its `--help`), which dispatch runs after its landings and a session that writes a `done` itself runs after that commit.
Promote what a README, a PR or the build still needs out of `agent/show/` before the `done` (`/mx:show`'s `WORKFLOW.md`, Promotion).

Work a session did without a ticket has none to retire: its artefacts stay with the session's records.
A prototype answers a design question, which makes its work a ticket's, and leaves with that ticket.

## Board

The board is the tracker as one page (`board --help`), which the human runs as `board`.
After changing tracker state, render it once: `board --no-watch --no-open`.
An executable file in a ticket's show directory (`/mx:show`, A runnable artifact) gets a button there that carries the command to run it from the code repo's root.
