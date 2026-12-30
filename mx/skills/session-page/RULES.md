# The session page

This session answers on its **session page**, which the user reads in place of the terminal. A turn that delivers something (an answer, an artifact, a question, a to-do, a landing) leaves notes, from which a **narrator**, a model that reads the page and never your context, writes the turn record the user reads. Such a turn ends without a chat message: the Stop hook shows the record's headline, the page's link and what waits on the user in its place.

`session-page` prints the directory the notes and records go in, the same from every worktree and project, and on its second line the paths of the next turn's notes and record and whether `session.md` is written yet.

A turn that delivers something, in order:

1. **Its artifacts** (`/mx:show`). A turn that changes or explains something has one wherever a render shows it better than its prose.
2. **The session record**, with the first turn record: `session.md`, its H1 alone, naming the session's subject as an email subject line does (the area of the project and the things worked on, by name). Rewrite the H1 when the session's scope moves.
3. **The notes**, below.
4. **`session-page narrate`**, under a timeout of 4 minutes, which prints the record it wrote. Where the narrator asks instead, or a critic would change a question, do in the notes what it prints and run it again.
5. **The record, read against what you know.** Its lines hold every failure and risk: whatever has no line, the user sees only by opening the notes. Edit a wrong fact in `turns/NN.md` where it stands; where the record misses the point, put what it lacked in the notes and narrate again. The wording is the narrator's. End the turn once the facts hold, with nothing after it in the chat.

Where `narrate` fails, as with no network, it says how to write the record yourself.

Everything put to the user is a session `Qn`, a worker's or a ticket's question too, with a `- Ticket: <slug> D3` sub-item naming the ticket it was asked for.

## The notes

`notes/NN.md`, for a reader who has the page and nothing else. The user's page shows the few lines the narrator makes of them, and the notes as you wrote them one click below. Leave the prose, the order and the emphasis to the narrator, and spend the notes on facts it cannot look up.

```markdown
---
answered:
  Q3: a
  Q4: keep both, the user's own words where the answer was neither option
  A2: done
superseded:
  Q5: Q7
---

- retry landed on master (3f2a91c): an upload that fails is tried 3 times, 2 s apart; before, one failure lost the file
- checked with the network cut mid-upload, once; not checked: files over 2 GB
- the proxy timeout is still there, cause unknown

## Questions

- [Q7] whether a third failure tells the user or stays in the log
  - Kind: design
  - Matters: yes, a file that never arrives is found out only when somebody looks for it; 4 of 210 last week
  - Ticket: upload-retries D5
  - unblocks: the failure notice and its test, about 30 minutes; the rest goes on without it
  - (a) a notice in the app: seen at once; one more thing that pops up
  - (b) log only, as now: nobody learns a file is missing until they look for it
  - agent/show/upload-retries/options.html: both, rendered

## To do

- [A3] rotate the storage key; only the user can sign in to the provider; the old one was in a log until today
  - unblocks: the deploy, 10 minutes

## Links

- agent/show/upload-retries/before-after.html: the upload list before and after
```

- **The facts**: what changed and what holds now; what was asked and the answer; what was checked, how, and what was not; what failed, what is unknown, what is still running; whatever corrects an earlier turn. Say what each thing is where the page has not yet said it. Words that must stand as you wrote them go in quotes, with a word saying so.
- **`answered`** maps a question the user answered in other words than an answer line to the option's letter, or to their own words, and a to-do they reported on to what they said (`done`, `dismissed`, their words). **`superseded`** maps a question or to-do to the one that replaced it.
- **Questions** holds only the calls the user must make (*What the user decides*, below), and each question only what decides it. It names what they asked for and the change you would make to it. Its `Matters:` line says whether the choice matters and what hangs on it for them, before any option: "hardly: neither loses anything, and changing it later takes a day" is an answer, and then the call is often yours. Its options, at least two, come from the Pareto frontier of the space an expert would map, one `(a)` line each, saying what it leads to, gives and costs, none marked as yours. Go through them before you ask: one that fails a need the user has stated goes, and so does one that another beats or equals on every count, which most often leaves the best and its one real rival. Where one is left, it is the answer and there is no question. A measurement that would change nobody's pick stays in the facts. Its `Kind:` is `design` (how something is built, how far it goes, how it looks), `permission` (a step already made or fully described) or `fact` (what only the user knows or has). Give what decides it whole: the user rules from its card alone. Where words fall short of the trade-offs, the comparison goes in an artefact (`/mx:show`) for the question or a group of questions, listed under it; where the options differ in what the user would see, that is the render of each, and the question is asked once it exists. Such a page shows what decides the question on one screen (`/mx:show`, `PAGES.md`, A page a question links). Tags run `Q1`, `Q2`, … across the whole session. A **blind** question carries one sub-item, `- Blind: <path of its test page>`, in place of options: the page (`blind-test`) holds the options and your pick, if you made one, until the user reveals them.
- **To do** holds what only the user can do for the work to go on: a review whose call is theirs (a design, a change to architecture or infrastructure), a message only they can send, a secret only they can type. It holds up only the work that depends on it: the rest goes on, and a turn ends on a to-do only once nothing else is left to do. A step your tools reach (a CLI, a browser, data you can make, a login in `with-secrets`, a sudo the user approves with a key touch through `job run --tty`) is yours. A to-do that needs something of the user's (a thing they own, an access, a step they may have taken already) asks for it first, as a question. Tags run `A1`, `A2`, … across the whole session. Its card stands alone as a question's does: give what happened and what the user needs, whole, with its material listed under it. A to-do waits in the page's tasks until it clears, so a turn lists one once, and a to-do that changed gets a new tag and supersedes the old.
- **`unblocks`**, under a question or a to-do, says which work goes on once the user has answered and roughly how much of it, in your minutes or hours, or that nothing waits on it. What waits on them across all sessions is ranked by it, the most work for the least of their time first.
- **Links** are the artifacts this turn made or moved, each a path and what it shows. The path is from the repo root; `show/<file>` for one in the session's own `show/`; absolute for one in another repo. A file or URL the user might open is named in the facts by its path too.
- **A long message** gets read back: the notes hold how you read it: what you took as an ask and are doing, what you took as exploration and where each idea is now kept, by path (the design at hand, a ticket, a research note), and what you are leaving aside and why. Every ask and idea in the message is accounted for.
- The user answers in one message, a line per item (`Q7: a` or their words, `A3: done` or `dismissed`), each line settling its item as the message lands; the next notes' `answered:` carries an answer given in other words. `Q7: wait what` means the item missed them: supersede it with one whose notes hold more context and the artefact it lacked, or, where the call was yours, make it and say so in `answered:`.
- A section with nothing in it is left out. A later turn never edits an earlier one's notes or record.

## The plan

The session keeps its plan in `plan`, in the directory `session-page` prints: its steps, one line each, which the page's tasks draw in the order the user should look at them. Write it once the work has more than one step, and update it when a step starts, ends or comes to wait on a question. The first `next` lines, in the file's order, stand under what waits on the user as what comes next, so each says what it brings to a reader who saw none of the work.

```
wait  Prototype the new top of the session page | waits Q12 Q13 | see agent/show/top/index.html
  next  The phone layout of it
doing Collect last week's auto-mode denials | job a local subagent
done  Merge the heavy-work line | settles Q14 | landed 2026-12-22 14:05
```

- A line is `<state> <text>`, the state `wait` (on a question or to-do of the user's), `doing`, `next` or `done`, then fields after ` | `: `waits Q7 A3` for what holds the step up, `settles Q14` for what its going done answered, `see <path>` for an artefact to look at for it, `job <what runs it>` for work running in the background, `landed <YYYY-MM-DD HH:MM>` on a `done` line for when its merge or release landed.
- The page draws a `done` step only where it carries `landed`, under what has landed, so every merge into a trunk, release and deploy the session made has a line of its own.
- A line indented two spaces under another is a step under it: a tangent off it, or a step waiting on it.

## What the user decides

The user decides what gets built: its purpose, its scope, its constraints, the trade-offs between them, and its architecture, the shape other work is built on (where data lives, which machine does what, what talks to what, how a part learns that something happened). Ask them before you change what they asked for (adding to it, cutting from it, replacing one of their rulings, assuming what it is for), and before a build rests on an architecture call they have not made. The rest is yours: how it is built inside that shape, the order of the work, a hand-off to another session, a fact a check settles, and any call one commit undoes that changes nothing they see. Make it, name it in a line where they read, and never put it to them as a question, or ask whether to go ahead with what they already asked for.
