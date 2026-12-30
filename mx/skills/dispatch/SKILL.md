---
name: dispatch
description: "Work a ticket: hand it, or each frontier ticket among its children, to a worker agent in a worktree of its own, and integrate each build as it lands. Use whenever a ticket's build starts, when the user says \"dispatch\", or when another skill routes ticketed work here."
---

# Dispatch

You are the **single orchestrator** of a ticket: hand it, or its child tickets in **waves**, to workers, integrate each build as it **lands**, and repeat until none is left open.
You alone write its ticket files, hold the branch its workers merge into, and write `done`, on the user's accept.
Every `tracker` and `dispatch` write commits the ticket file it wrote; commit any hand edit that no such write follows.

Every ticket, at any size, is worked by a worker, which outlives this session: stay with the user while it builds, and any later session integrates the result.
The session that grilled a tree may build one of its children itself, in a worktree of its own and under [`worker-prompt.md`](worker-prompt.md), read as the worker would read it.

`dispatch --help` and `dispatch ctl --help` are the reference for every command here: run both before your first.

**A ticket with child tickets**: read [`TREE.md`](TREE.md) before anything else. It holds the branch they merge into, how a child lands, and the close-out.
A ticket without them is dispatched from the checkout you are in, on the branch its ticket branch cuts from and merges back into.

## The tick

### 1. Integrate what landed

`dispatch ctl probe` decides who exited. For each worker that has, `dispatch fetch <slug>`, then by the probe line:

- **`handoff=yes`** → the worker's context passed its mark and it stopped unreviewed. Read `agent/show/<slug>/handoff.md` against the ticket: where little is left, resume the worker with "not much left: finish the work"; otherwise `dispatch prompt` the message that names the handoff (Worker contract) and spawn again. The ticket stays claimed.
- **`report=yes`** → proves nothing alone; read one whose first line names a blocker against that blocker.
  1. Read the ticket branches' diffs against the ticket and its ancestry: a detail the worker's prompt missed is yours to catch. What you find goes back as guidance on resume, or is disposed of as a punt is.
  2. Tick the acceptance criteria the build meets, in the ticket file.
  3. `dispatch review <slug>`, and the build waits in `review`. No merge runs while the user is in a review of this work with you.
  4. Land it (below), a child ticket as TREE.md says.
- **Neither, or `gone`** → `dispatch ctl log <slug>` shows how it ended, `dispatch peek <slug>` where that log is silent; where neither explains it, report the cause as unknown. `dispatch ctl resume … --because cut-off` it, or `--because unblocked` where something stopped it (a permission denial, a spent usage limit), once that is cleared.
- **Unrecoverable** (wedged, or the resume finds no session id or no conversation) → `dispatch fetch <slug>` while its host still holds the round, reset the ticket to `open` and `dispatch ctl cleanup <slug>`; the next spawn, `--because cut-off`, starts on the ticket branches as they stand here.
- **`locked`** → unlock the host as the line says, then probe again.

This step is done when every exited worker is landed, resumed, or reset.

**The sort** says what a landing asks of the user. A build's calls are its assumptions, its questions, and what the diff settles that the ticket did not. Each is one of three:

- **already the user's**: settled under their call mark in the ticket or its ancestry, and built as settled;
- **the user's to make**: what [the session page's rules](../session-page/RULES.md) give them (What the user decides), a call marked `my call` included;
- **the agent's**: the rest.

**Landing a ticket dispatched from the trunk:**

- **Calls the user's to make** → put them to the user; the build waits in `review` for the ruling.
- **None, and it is Ship, Show, or Ask with their word already given** (the git block of their standing instructions) → run the Accept (The ruling) without asking, a Show marked unseen first (`/mx:tracker`, Landing without the user). `dispatch accept` refuses an open question, so answer each before it: `tracker rule <slug> D<n> "accepted unasked: <what the build does>"`.
- **None, and it is Ask without their word** → it waits in `review`.

Either way it is announced and shown, by steps 2 and 3 below.

**Putting the calls to the user**, there or at a close-out:

1. Each that is not one yet becomes a `## Questions` item on its ticket (`/mx:tracker`, Questions), or a proposed ticket where none holds it: the call its headline; its detail the choice the build made, the alternative, and the assumption id or line it shaped.
2. Announce those, and only those, on [the session page](../session-page/RULES.md), each as a question of the session's own, written for what the user knows now, with its `Ticket:` sub-item. Its card shows the choice in the smallest artefact that makes it visible (a figure, the output before and after, the review page line it shaped) and links the review page.
   With none, one line announces the build: the closing comment's first line, and that it merged, or that its merge is all it asks and what made it Ask.
3. Build or rebuild the landing's show (`/mx:show`'s `WORKFLOW.md`, A landing's show), linked beside the review page.

**Punts get filed, never buried.** A punt is a line of a closing comment that passes a concern on, defers to a ticket that hasn't started, or names friction, or an assumption holding a taste call. Dispose of each:

- fixable now → fix it between waves, in a commit naming what it answers. A check that flaked or hung always is: make it wait on an event instead of a clock, or delete it (`/mx:testing`).
- work to do, a script that broke included → an `open` ticket with its blocking edges, dispatched at once.
- work the user may not want at all, friction included → a **proposed ticket** naming that call, for their triage (`/mx:triage`). Friction's says where the fix lives (the plugin, for the workflow's own).
- a question only the user can answer → step 1 of Putting the calls to the user.
- nothing statable → named as left when you announce the build.

### 2. Plan the wave

Read `tracker frontier` for this ticket and its descendants. A ticket carrying `needs-user` wants the user's own session: write the ask as a `## Questions` item on it, leave it unclaimed, and name it in your status line once. Everything else, research and prototypes included, goes to a worker.

Spawn together only tickets whose edits stay disjoint in the code as it stands now, and serialize a doubtful pair.
File overlap is the mechanical test; **coherence** is the deeper one: tickets that share one *surface* (one UI, one document, one API façade), built in isolation, pass locally and clash as a whole even where their files barely overlap, so a shared surface goes to one worker at a time.
Repeated conflicts on one hub file are a structure signal, not a scheduling problem.

### 3. Claim and spawn

Tell the user each call the build rests on that they may want to set: an answer that arrives mid-build reaches the worker as guidance.

For each ticket in the wave:

1. `pick-model <kind> --runs worker` names the worker's model and effort. Give it the spawn's `--account`, and `--model` only for one the user named or you have a reason for. Exit 3 is a wait: leave the ticket `open` and tell the user when the subscription resets. Where the run is not on the default, by your choice or `pick-model`'s, your status line says so and why.
   Where the spawn then says that the ticket is under a trial (`trials`), nothing you show the user of it names its model, effort or skill text until that trial is ended.
2. `dispatch claim <slug>`.
3. `dispatch prompt <slug> < <file>`, the message under Worker contract.
4. `dispatch ctl [--account <name>] [--needs <capability>]... spawn <slug> <model> --effort <level> [--kind <kind>] [--because <why>] [--cpu-weight <n>]`, model and effort always given. It hands the worker to the queue and returns; the worker starts from this checkout once a machine has room, so keep this branch out here until then (`queue` shows what it waits for).
   - `--needs`, one per capability the ticket needs, read against the hosts' records (`hosts <user@host>`). One no host has is a question to raise now, before a worker meets it as a blocker.
   - `--kind` where the ticket is not for making something: `understand` for research, `check` for a close-out review.
   - `--because` wherever the ticket had a round before, and at every resume (`model-runs --help` lists the reasons).
   - `--account`, the project's `DISPATCH_ACCOUNT`, where its work is not the personal account's.
   - `--cpu-weight` for a time-critical ticket.
   - `--host`, which goes past the queue, only when you know something the records don't. A laptop that suspends kills every worker on it; on a host with no record, assume only what you have verified.
5. `dispatch wait <slug> --deadline <secs>`, run as a `job`, the deadline the longest you will go without checking.

### 4. Stop or sleep

**Status is a render, not prose**: a line or two per tick in chat; the board (`/mx:tracker`) is the standing view, and what waits on the user sits on the tickets as `## Questions` items they can act on without a chat round-trip, anything too long for one (the kickoff prompt of a session only they can start) in the ticket's body.

- **The ticket landed, or waits in `review`** → the loop ends; a ticket with children ends at its close-out (TREE.md).
- **Nothing left but what waits on the user** → report which questions and rulings wait, and stop the loop; the answers reopen it.
- **Otherwise** the watchers are your wake signal. One back on its deadline hands you a decision, not a finished worker: read the pane, then resume, stop, or re-arm with a longer window.

## The ruling

**An answer the user gives you is yours to record**, with `tracker rule`.
A build that missed is amended where the user can say the miss in comments; otherwise a grilling round rewrites the ticket, and it is redone.

- **Accept** → a listed repo whose work goes through a pull request in the ticket's `gh:` is merged on GitHub first, by its team's method. Then `dispatch accept <slug>` merges the rest and writes `done` (`--verify` where the code repo's check is not its Makefile's). A refusal names the resume that fixes it; ticket branches are private, so the worker may rebase them.
- **Amend** → the user's comments go to the worker as guidance on resume; read the revision as any report. One that only applies the comments runs the Accept on that ruling; a new call it makes goes through the sort.
- **Redo** → the ticket stays and its build leaves no trace: no run on any host, no `ticket/<slug>` branch in its repos here, no landing's show presenting it. The ticket is `open` again with the user's reason under its Comments, for a fresh worker spawned `--because comments`.
- **Reject** → the build leaves no trace, as for a redo, and the ticket is dropped with the user's reason (`tracker drop --help`).

**QA** starts at the first drivable landing, alongside the rest of the frontier: the user drives what landed and dumps raw findings, and you rebuild the whole picture by driving the build yourself, with a background `/mx:improve-codebase-architecture` where the structure smells.
Work each finding now, fixed in the session or filed `open` and dispatched at once; propose it for a triage only where the user says it is for later, or where whether it is wanted is their call.
A thread too big for the session becomes a grilling handed to a fresh one (`/mx:handoff`); a reopened decision goes back to grilling, its old answer superseded (`/mx:tracker`, Supersede).

## Worker contract

The contract is [`worker-prompt.md`](worker-prompt.md), which every worker's system prompt carries. Your message names the ticket and nothing else:

```
Work the ticket <slug>, its branches cut from <base>.
```

A fresh worker taking over from a handoff gets one line more:

```
Continue from the handoff at agent/show/<slug>/handoff.md, which the worker before you wrote on these branches.
```

## Intervening and observing

- **Guidance**: when a worker needs to hear something now (the branch moved, the user changed a ruling), `dispatch ctl stop <slug>`, write the guidance with `dispatch prompt`, `dispatch ctl resume <slug> <model> --because <why>`, and arm a watcher. Guidance says what shifted ("the branch moved: rebase onto it"); when nothing did, `continue` is the whole message, since a resume restores the whole conversation and a recap overwrites better knowledge with worse. A change to the ticket itself needs no word: every spawn and resume stages its context as it stands.
- **Observe**: `dispatch peek <slug>`; the human `dispatch attach <slug>`.
- **After an orchestrator restart**, or when a watcher fails on an unreachable host: `dispatch ctl probe`, and arm a watcher per worker that is `running` or `waits` in the queue. Nothing else needs reconstructing.
