---
name: dispatch
description: "Work a ticket: one orchestrator hands each frontier ticket to a worker agent in its own worktree, one at a time or in parallel waves, and integrates each as it lands, on the branch of the ticket they are children of. Use whenever a ticket's build starts, when the user says \"dispatch\", or when another skill routes ticketed work here."
---

# Dispatch

You are the **single orchestrator** of one ticket's child tickets: compute the frontier, fan a **wave** of workers out, integrate tickets as they **land**, and repeat until none is left open. You alone write ticket files here, hold the branches the workers merge into, and write `done`, on the user's accept. Every `tracker` and `dispatch` write commits the ticket file it wrote, a hand edit it finds there included; commit any edit of yours that no write follows. You merge a ticket's branch in the code repo and in each listed repo; the landing merges the agent repo's after them (`tracker land --help`).

Every ticket, at any size, is worked by a worker; a ticket with no child tickets is one worker's whole job. The session that dispatched it stays with the user rather than waiting on the build: the worker outlives it, and any later session integrates the result (After an orchestrator restart). The session that grilled a tree may build one of its children as that child's worker, in a worktree of its own and under [`worker-prompt.md`](worker-prompt.md), read as the worker would read it.

A wave of one runs the loop **serially**: the common case, and the right one for surface-heavy waves (the coherence test, below).

`dispatch --help` and `dispatch ctl --help` are the reference for every command here: run both before your first.

## Setup (once)

1. **The ticket you are working holds the branch its children merge into**, in its own worktree of the code repo, and stays claimed (`dispatch claim <slug>`) until its close-out puts it in `review`. Cut the branch and the worktree from the branch above (its parent ticket's, or the trunk) with `git worktree add ../<repo>-<slug> -b <slug>`, and a `<slug>` branch from the same base in each listed repo a child names. The worktree needs no `agent/`: ticket files are written in the agent repo's main checkout, and `dispatch` finds it from either. The branch above sees the whole tree as one `--no-ff` merge when the ticket ships. A ticket with no children has no branch or worktree to cut: dispatch it from the checkout you are in, on the branch its ticket branch cuts from and merges back into.
2. **One orchestrator per tree, and check the neighbours.** Before the first wave, read the tracker for other trees' open and claimed tickets. A `blocked-by` edge out of this tree serializes, and `tracker frontier` names it. Where another tree's design space or file surface overlaps this one's, let the user decide whether to serialize: a shared design space is one piece of work wearing two names, where small merge conflicts are fine.

## The tick

### 1. Integrate what landed

Open the tick with `dispatch ctl probe`, which decides who exited.

**The sort.** A build's calls are its assumptions, its questions, and what the diff settles that the ticket did not. Each goes to one of three: **already the user's**, settled under their call mark in the ticket or its ancestry and built as settled; **the user's to make**, a call [the session page's rules](../session-page/RULES.md) give the user (What the user decides), an agent-sketched call (`my call`) included, since the user never made it; **the agent's**, the rest. At a parent's close-out the sort runs over the whole tree.

**Putting the calls to the user**, at a trunk ticket's landing or a close-out. Each call the sort gives the user that is not yet a `## Questions` item becomes one on its ticket (`/mx:tracker`, Questions), or a proposed ticket where no ticket holds it: the call its headline; its detail the choice the build made, the alternative, and the assumption id or line it shaped. Announce only those on [the session page](../session-page/RULES.md), each as a question of the session's own written for what the user knows now, with a `Ticket:` sub-item naming its handle `<ticket> Dn`; its card carries the choice made and the smallest artefact that makes it visible (a figure, the output before and after, or the review page line it shaped), and links the review page. With nothing the user's to make, one line announces the build: the closing comment's first line, and that it merged, or that its merge is all it asks and what made it Ask. Then build or rebuild the landing's show (`/mx:show`'s `WORKFLOW.md`, A landing's show), around those calls where there are any, linked beside the review pages.

For each worker that has exited, `dispatch fetch <slug>`; the probe line's `report=` and `handoff=` say what its round committed:

- **A handoff** → the worker's context passed its mark and it stopped, unreviewed, at `agent/show/<slug>/handoff.md`. Read it against the ticket. Where little is left, resume the worker with "not much left: finish the work"; otherwise `dispatch prompt` the ticket message with the handoff named (Worker contract) and `dispatch ctl spawn`, which starts a new conversation in the same worktree. The ticket stays claimed.
- **No report** → `dispatch ctl log <slug>` shows how it ended, in the worker's own words; `dispatch peek <slug>` where that log is silent; where neither explains it, report the cause as unknown. Resume every run that left no report: a permission denial or a spent usage limit resumes once its blocker is cleared.
- **A report** → proves nothing alone; read one whose first line names a blocker against that blocker. Read the ticket branches' diffs against the ticket and its ancestry: you hold the whole tree, so a detail the worker's prompt missed is yours to catch. What you find goes back as guidance on resume, or is disposed of as a punt is. Tick the acceptance criteria the build meets in the tracker's copy. Then `dispatch review <slug>` imports the closing comment, questions and assumptions, and the build waits in `review`. No merge runs while the user is in a review of this work with you (their standing instructions). A build the read passes takes one of two ways:
  - **A child ticket** is ruled with its parent: `dispatch review <slug> --merge` lands it on the parent's branch through `mq` on your read, and its ticket branches stay until the parent's accept, which reads them. A refusal names the resume and each repo already merged. Announce it in one line: merged into the parent's branch, its calls waiting for the close-out. A call of the user's that its dependents would build on (a shape they consume) holds the merge instead: it becomes a question on the ticket, and the child waits unmerged, holding its dependents, until the user rules.
  - **A ticket dispatched from the trunk** is ruled alone. The sort decides what that asks:
    - **Nothing the user's to make** → the build is **Ship**, **Show** or **Ask** (the git block of their standing instructions). Ship, Show, or Ask with their word already given: run the Accept (The ruling) without asking, a Show marked unseen first (`/mx:tracker`, Landing without the user); before `dispatch accept` writes `done` (it refuses while a question is open), answer each open question as that accept did (`tracker rule <slug> D<n> "accepted unasked: <what the build does>"`), and announce it merged and `done`. Ask without their word: it waits in `review`, announced the same way.
    - **Calls the user's to make** → put them to the user; the build waits in `review` for the ruling.
- **`gone` in the probe** → `dispatch ctl resume … --because cut-off` continues the conversation, as after no report.
- **Session unrecoverable** (wedged, or a `gone` whose resume finds no session id or no conversation) → `dispatch fetch <slug>` while its host still holds the round, reset the ticket to `open` and `dispatch ctl cleanup <slug>`; the next spawn, `--because cut-off`, starts on the ticket branches as they stand here. A run `locked` is held behind its host's lock: unlock the host as the line says, then probe again.

**Punts get filed, never buried.** A punt is a line of a closing comment that punts a cross-cutting concern, defers to a ticket that hasn't started, or names friction (a tooling gap, a missing feedback loop, a slow suite), or an `Assumptions` block holding a taste call. Dispose of each: fixable now → fix it between waves, in a commit naming what it answers; action-shaped → an `open` ticket with the blocking edges the frontier needs, dispatched at once; action-shaped where whether it is wanted at all is the user's call → a **proposed ticket** naming that call, off the frontier until the user's triage (`/mx:triage`); a question only the user can answer → a `## Questions` item on its ticket, or a proposed ticket where none holds it; nothing statable → named as left at the close-out. Friction (a skill that misled, a slow suite) is proposed, its body saying where the fix lives (the plugin, for the workflow's own); a script that broke is a bug, and goes `open`. A check that flaked or hung is always fixable now: make it wait on an event instead of a clock, or delete it (`/mx:testing`).

The ruling on a build is the user's, and `review` is where it waits: the board's needs-me group holds every build there and every ticket with an open question, and is what a restarted orchestrator reads. A breakdown's children are filed `open` and take the ordinary landing announcement.

The tick's first half is done when every exited worker is landed, resumed, or reset.

### 2. Re-evaluate the frontier

Read `tracker frontier` for this ticket's descendants. A ticket carrying `needs-user` wants the user's own session, and `spawn` refuses it: write the ask as a `## Questions` item on it, leave it unclaimed, and name it in your status line once. Everything else, research and prototypes included, goes to a worker.

### 3. Plan the wave

Judge parallel-safety against the code as it stands now. Spawn together only tickets whose edits stay disjoint, and serialize a doubtful pair. File overlap is the mechanical test; **coherence** is the deeper one: tickets that share one *surface* (one UI, one document, one API façade), built in isolation, produce locally-passing, globally-incoherent work even where their files barely overlap, so a shared surface goes to one serial worker. Repeated conflicts on one hub file are a structure signal, not a scheduling problem.

### 4. Claim and spawn

**The queue places the worker; you name what the ticket needs** (`hosts --help`). A spawn hands its worker to the queue and returns; it starts from this checkout once a machine has room, so keep this branch out here until then, and `queue` shows what it waits for. Read each ticket against the hosts' capability records (`hosts <user@host>`) and give the spawn a `--needs` per capability it needs, raising one no host has as a question before a worker meets it as a blocker; `--account` with the project's `DISPATCH_ACCOUNT` where its work is not the personal account's; `--cpu-weight` for a time-critical ticket; `--host`, which goes past the queue, only when you know something the records don't, or when the queue's machine is away. The machine you are on is `$(id -un)@$(uname -n)`, named like any other; a laptop that suspends kills every worker on it; on a host with no record, assume only what you have verified.

Tell the user each call the build rests on that they may want to set: an answer that arrives mid-build reaches the worker as guidance, and one that does not is ruled at the landing.

For each ticket in the wave:

1. `pick-model <kind> --runs worker` names the worker's model and effort, by the kind of work and what each subscription has left (its `--help` lists the kinds). Give it the spawn's `--account`, and as `--model` a model to use in the default's place: one the user named for this run, or one you have a reason for. Exit 3 is a wait: leave the ticket `open` and tell the user when the subscription resets. Where the model stands in for the default, or you left the default, your status line says so and why.
2. `dispatch claim <slug>`.
3. Write the ticket message (Worker contract): `dispatch prompt <slug> < <file>`.
4. `dispatch ctl [--account <name>] [--needs <capability>]... spawn <slug> <model> --effort <level> [--kind <kind>] [--because <why>] [--cpu-weight <n>]`, then `dispatch wait <slug> --deadline <secs>`, run as a `job`, the deadline the longest you will go without checking. The model and effort are the ones `pick-model` answered, or another effort you have a reason for, always given, never inherited; `--kind` is what the ticket is for where that is not `make` (`model-runs --help`): `understand` for research, `check` for a close-out review; `--because` is wanted wherever the ticket had a round before. `model-runs report --site worker` shows what past workers cost and took.

### 5. Stop or sleep

**Status is a render, not prose**: a line or two per tick in chat; the board (`/mx:tracker`) is the standing view. What waits on the user sits on the tickets as `## Questions` items, each written so they can act without a chat round-trip: the context and options in its detail, anything longer (the kickoff prompt of a session only they can start) in the ticket's body.

A ticket with no child tickets has no close-out: the loop ends when it lands, or when it waits in `review` for the ruling.

Frontier empty and every child ticket `done` or merged into your branch → close the ticket out, in order:

1. Run the full suite on your branch, and the full-path checks the tree's changes reach, on a host that has what they drive (`/mx:testing`).
2. **The review one level up**: a `/mx:code-review` of your branch against the branch it cut from, with the ticket's context as its spec, since incoherence between children shows only in the whole. It runs as one more child ticket, filed `open` with `--close-out` (which puts every other child's body in its context), its body naming the range, claimed and spawned like any other; its worker reviews, fixes and aggregates, and you integrate it as usual. What it proposes is disposed of as a punt is, and the close-out resumes at step 3 when the frontier empties again; steps 1 and 2 run once per close-out.
3. **Put the tree up for its ruling.** Put the ticket in `review` (`tracker set <slug> status=review`) and run the sort over the tree. Tell the user on [the session page](../session-page/RULES.md): the commits that fixed, the tickets filed, each proposed one with the call it waits on, and what was left, with its reason; and put the tree's calls to them. With none, the tree lands in the trunk as a ticket ruled alone does (tick step 1), and in a parent ticket's branch on their standing yes.
4. **The user's ruling on the parent**, whole; criticism of a single child runs on that child as The ruling says. File a question the ruling leaves open outside this tree, since `dispatch accept` refuses a tree holding a child neither `done` nor merged.
   - **Accept** → land the parent's branch on the branch above with `mq merge` (`mq --help`), its message recording the rulings and what was left, with a `Ticket: <slug>` trailer. Landed → `dispatch accept <slug>` from the branch above, then remove the parent's worktree and branch. Red, or a conflict → fix on the parent's branch, and sort again.
   - **Redo** → discard the parent's branch and worktree and each child's, revert each child's merge in the agent repo and empty its `diff:`, and reset the children to `open` (rewritten first where the miss needs grilling); build again from Setup.
   - **Reject** → the same discard and reverts, then `tracker drop` on each child and the parent, the reason in its `--message`.

   Then stop the loop.

Frontier empty with only tickets that need the user, wait in `review`, or are blocked on those → report which questions and rulings wait, and stop the loop; the answers reopen it.

Otherwise the watchers are your wake signal. One back on its deadline hands you a decision, not a finished worker: read the pane, then resume, stop, or re-arm with a longer window.

## The ruling

**An answer the user gives you is yours to record**, with `tracker rule`. A build that missed is amended where the user can say the miss in comments; otherwise a grilling round rewrites the ticket, and it is redone. The four outcomes are `/mx:tracker`'s; here is what each runs on a ticket ruled alone. A merged child is accepted with its parent (close-out step 4), and criticism of it runs here as an amend, redo or reject of that child:

- **Accept** → a listed repo whose work goes through a pull request in the ticket's `gh:` is merged on GitHub first, by its team's method. Then `dispatch accept <slug>` merges the rest and writes `done` (`--verify` where the code repo's check is not its Makefile's; a listed repo's is its `check` in the repo list, run after its `setup` there): the ticket has **landed**, and its dependents are on the frontier. A refusal names the resume that fixes it and each repo already merged; ticket branches are private, so the worker may rebase them.
- **Amend** → the user's comments go to the worker as guidance on resume; read the revision as any report. One that only applies the comments runs the Accept on that ruling; a new call it makes goes through the sort. A merged child revises on top of the parent's branch and merges again on your read; re-verify, and resume each sibling built on it that goes red.
- **Redo** → the ticket stays and its build leaves no trace: no run on any host, no `ticket/<slug>` branch in its repos here, a child's merge reverted in each repo (a revert, so what merged after it stays) with its `diff:` emptied and its siblings re-verified, and no landing's show presenting it (each still presents the others). The ticket is `open` again with the user's reason under its Comments, for a fresh worker spawned `--because comments`.
- **Reject** → the build leaves no trace, as for a redo, and the ticket is dropped with the user's reason (`tracker drop --help`).

## QA

QA starts at the first drivable landing and runs alongside the rest of the frontier. The user drives what landed and dumps raw findings; you rebuild the whole picture: drive the build, read what a close-out filed, and fire a background `/mx:improve-codebase-architecture` where the structure smells. Work a finding now: fix it in the session, or file it `open` with its blocking edges and dispatch it at once, since a ticket is how work reaches a worker, never a place to park it. A thread too big for the session becomes a grilling handed to a fresh one (`/mx:handoff`); a reopened decision goes back to grilling, its old answer superseded (`/mx:tracker`, Supersede). Work waits for a triage only where the user says it is for later, or where whether it is wanted is the user's call: then it is proposed, as a punt is.

## Worker contract

The contract is [`worker-prompt.md`](worker-prompt.md), which the runner appends to every worker's system prompt. Your message names the ticket and nothing else, since a worker's obligations are the same whatever spawned it:

```
Work the ticket <slug>, its branches cut from <base>.
```

A fresh worker taking over from a handoff gets one line more:

```
Continue from the handoff at agent/show/<slug>/handoff.md, which the worker before you wrote on these branches.
```

## Intervening and observing

- **Guidance**: when a worker needs to hear something now (the branch moved, the user changed a ruling), `dispatch ctl stop <slug>`, write the guidance with `dispatch prompt`, `dispatch ctl resume <slug> <model> --because <why>` (`model-runs --help` lists the reasons), and arm a watcher. A resume restores the worker's whole conversation, which knows its own state far better than its scrollback tells you; what it lacks is a reason to look. Guidance says what shifted ("the branch moved: rebase onto it"); when nothing did, `continue` is the whole message, since a recap overwrites better knowledge with worse. A ticket amended or ruled on between rounds needs none: every spawn and resume stages its context as it stands.
- **Observe**: `dispatch peek <slug>`; the human `dispatch attach <slug>`.
- **After an orchestrator restart**: the watchers died with the old session and the workers ran on. Run `dispatch ctl probe` and arm a watcher per worker that is `running` or `waits` in the queue, as when a watcher fails on an unreachable host. Claims live in ticket frontmatter, work and reports on ticket branches, runs in the host's manifest, what has not started in the queue: nothing else needs reconstructing.
