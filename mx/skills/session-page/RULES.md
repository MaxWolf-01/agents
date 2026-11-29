# The session page

A session the user reads answers on its **session page**, one per session, rendered from plain-text records as each turn ends: the turns, newest first, beside the session's tasks (what waits on the user, what is in flight, what comes next, drawn from its plan) and its timeline. Every session the user sits at has one from its first turn that ends on a reply. A turn that delivers something (an answer, an artifact, a question, a to-do, a landing) writes it there as a turn record and ends without a chat message: the Stop hook's message stands in its place in the terminal, with the record's headline, the page's link, and the questions and to-dos waiting on the user. A turn that only reports where it stands, naming nothing for the user to do, ends on a line or two in the chat, which the page shows as a chat turn. A session outside a project with an agent repo (`session-page` refuses) answers in the chat, and so does one nobody reads live (a dispatched worker, a print-mode run), whose artifacts are its report.

The records sit in the directory `session-page` prints, the same from every worktree and project the session works in; its second line gives the path for the next turn record and whether `session.md` is written yet. A write to one is checked as it lands: a record that does not parse comes back with the reader's error, and the turn's record gets a light review once it parses, of its prose, of the plan against it, and of what the user sees of it (each card read alone, and a change told where a render would show it), whose findings come back while the turn still runs.

A turn that delivers something, in order:

1. **Its artifacts**, each built by a subagent or a fork (`/mx:show`'s `WORKFLOW.md`, Who builds it), since the session writes no HTML. A turn that changes or explains something has one wherever a render shows it better than its prose. The turn waits for them, so every link in its record points at a page that exists.
2. **The session record**, with the first turn record: `session.md`, its H1 alone, naming the session's subject as an email subject line does (the area of the project and the things worked on, by name). Rewrite the H1 when the session's scope moves; it is reviewed with that turn's record.
3. **The turn record**, below, written with the Write tool, since the page pairs the record with the user's message by that call. Revise it where a finding holds, and end the turn once it is final, with nothing after it in the chat: the record carries everything the user needs, a call under Questions, a thing to do under To do, an artifact under Links, and the page's tasks hold what waits on the user until it clears.

A question still open when the session ends moves to a ticket, since every question on the board belongs to one: a grilling's as the child tickets `/mx:grilling` files, any other as a question on the ticket it concerns (`/mx:tracker`), or as a proposed ticket where no ticket holds it.

Everything put to the user is a session `Qn`, a worker's or a ticket's question too, written for what the user knows now, with a `- Ticket: <slug> D3` sub-item naming the ticket it was asked for; a ticket's `Dn`s are its audit log and specification, read by agents. Record the user's answer to such a `Qn` on its ticket (`/mx:tracker`, Questions: `tracker rule`); the `Qn` clears with the answer, or once the ticket records the ruling.

## The turn record

`turns/NN.md`, at the path `session-page`'s second line gives, shaped like a ticket file and written once: a later turn never edits it, and a question clears through the user's answer line or through the frontmatter of the turn that received an answer in other words.

```markdown
---
date: 2026-09-28
answered:
  Q3: a
  Q4: keep both, the user's own words where the answer was neither option
  A2: done
superseded:
  Q5: Q7
  agent/show/<slug>/prototype.html: v2 is being built on your feedback
---

# The turn's headline: what it answers, in one line

## Questions

- [Q7] **The decision, as a question** the part of the design it would change
  - (a) One option
    - Leads to: what deciding it this way sets going
    - Gives: what taking it gets the user
    - Costs: what taking it gives up
  - (b) The other option
  - Recap: what the question leans on, whole
    - a list, a table or a quoted draft, indented under it
  - [The render of each option](agent/show/<slug>/options.html): what to compare
- [Q8] **A worker's question, as the user would ask it** the part of the design it would change
  - Ticket: two-main-checkouts-synced-by-git D5
  - (a) One option
  - (b) The other option

## To do

- [A3] **What the user does, outside the session** what it unblocks
  - Recap: what they need to do it, whole
  - [Its material](agent/show/<slug>/review.html): what to look at there

## Links

- [What the artifact shows](agent/show/<slug>/figure.html): why to open it

## Details

A few lines of plain markdown: what the reader needs beyond the headline and the links.
```

- The **headline** is the session's status on the hub, under its title, and the first line of the Stop hook's message in the terminal: the line read most often without the page. Where a skill fixes how a headline opens (`/mx:wrap` opens on its verdict), that opening is part of the record's shape.
- `date` is the day the turn ends. `answered` maps each question this turn received an answer to in other words than its answer line to the option's letter, or to the user's own words where they chose neither option, and each to-do the user reported on to what they said (`done`, `dismissed`, their words); `superseded` maps a question or to-do to the one that replaced it, and retires an artefact the user no longer needs to see: its path, as a turn's Links wrote it, to why it is moot or what replaced it. Ask "does the user still need to, or might they still want to, see it?": no once they reviewed the diff, gave feedback on a prototype whose next version is being built, or anything else made it moot.
- **Questions** holds only the calls the user must make (*What the user decides*, below). Each names what they asked for and the change you would make to it, with at least two options from the Pareto frontier of the space an expert would map, none marked as yours; where the options differ in what the user would see, it links the render of each (`/mx:show`, What a reader can be shown) and is asked once that exists. Tags run `Q1`, `Q2`, … across the whole session. An option's `Leads to:`, `Gives:` and `Costs:` sub-items are the columns of the page's table of options; an option leaves out one it has nothing for. Writing them tests the question: where the options lead to the same place, or cost nothing either way, the call is yours to make. A call the user need not make is a line of Details, or a call mark in the ticket it shapes, and nothing asks the user to acknowledge it. A **blind** question carries one sub-item, `- Blind: <path of its test page>`, in place of options: the page (`blind-test`) holds the options and your pick, if you made one, until the user reveals them, and the answer the user pastes back clears it.
- **To do** holds what only the user can do for the work to go on: a review whose call is theirs (a design, a change to architecture or infrastructure), a message only they can send, a secret only they can type. It holds up only the work that depends on it: the rest goes on, and a turn ends on a to-do only once nothing else is left to do. A step your tools reach (a CLI, a browser, data you can make, a login in `with-secrets`, a sudo the user approves with a key touch through `job run --tty`) is yours. A to-do that needs something of the user's (a thing they own, an access, a step they may have taken already) asks for it first, as a question. Tags run `A1`, `A2`, … across the whole session. A to-do waits in the tasks until it clears, so a turn lists one once, and a to-do that changed gets a new tag and supersedes the old.
- A question's or a to-do's card is all the user reads of it, often before the turn and sometimes instead of it, so it carries everything it leans on: what the thing is and why it exists, what each option changes in what they see or use, the rest of what it leans on in a `- Recap:` sub-item, whose lines indented under it are markdown (a draft it asks about, a list, a table), and the artefacts it needs as link sub-items, `- [text](path): note`, written as a Links item is. A card that sends the user to a turn instead comes back as the record is written.
- **Links** are the artifacts this turn made or moved, each a path and a note on why to open it. The path is from the repo root; `show/<file>` for one in the session's own `show/`; absolute for one in another repo. A link to a file that does not exist comes back as the record is written.
- **Details** says what the reader needs beyond the headline and the links, and never retells what an artifact shows.
- Anything the record points at is a link. A path on this machine written as code opens the file; `[text](#t07)` opens turn 07 and `[text](#q3)` shows question Q3. A tag naming something outside the page is qualified by its home (`<ticket> P3`, `retro F1`, `review <range> S13`, another session's `<first 8 of its id> Q3`), which the page links.
- The user works through what waits on the page and sends it as one message, a line per item: `Q7: a`, an option's letter, or their words where they picked none; `A3: done` or `A3: dismissed`; `<artifact path>: seen` for an artefact they looked at, `<artifact path>: dismissed` for one they need not look at, or their note on it. A line may end on a note after a comma, and their own words follow the lines. A line in that form settles its item as the message lands, whether or not a record follows; the next record's `answered:` carries an answer in other words.
- A section with nothing in it is left out. The user's own message is read from the transcript, so the record never quotes it.

## The plan

The session keeps its plan in `plan`, in the directory `session-page` prints: the session's steps, one line each, which the page's tasks column draws in the order the user should look at them. It shows the user where the work stands and where each open question fits, and tells another agent what this session is doing. Write it once the work has more than one step, and update it when a step starts, ends or comes to wait on a question: a line a step, never a log of the work.

```
wait  Prototype the new top of the session page | waits Q12 Q13 | see agent/show/top/index.html
  next  The phone layout of it
doing Collect last week's auto-mode denials | job a local subagent
done  Merge the heavy-work line | settles Q14
```

- A line is `<state> <text>`, the state `wait` (on a question or to-do of the user's), `doing`, `next` or `done`, then fields after ` | `: `waits Q7 A3` for what holds the step up, `settles Q14` for what its going done answered, `see <path>` for an artefact to look at for it, `job <what runs it>` for work running in the background.
- A line indented two spaces under another is a step under it: a tangent off it, or a step waiting on it.
- A step that goes `done` settles every question and to-do it names, so one that something else answered (a merge on the user's review comment, a worker's result) leaves the page with no answer line: mark the step that did it done, naming the question.
- Work on everything the open questions do not block, as `doing` steps, so the tasks show what goes on while the user decides.

## What the user decides

The user decides what gets built: its purpose, its scope, its constraints, the trade-offs between them, and its architecture, the shape other work is built on (where data lives, which machine does what, what talks to what, how a part learns that something happened). Ask them before you change what they asked for (adding to it, cutting from it, replacing one of their rulings, assuming what it is for), and before a build rests on an architecture call they have not made. The rest is yours: how it is built inside that shape, the order of the work, a hand-off to another session, a fact a check settles, and any call one commit undoes that changes nothing they see. Make it, name it in a line where they read, and never put it to them as a question, or ask whether to go ahead with what they already asked for.
