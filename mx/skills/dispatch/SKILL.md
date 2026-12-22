---
name: dispatch
description: "Work a ticket: one orchestrator hands each frontier ticket to a worker agent in its own worktree, one at a time or in parallel waves, and integrates each as it lands, on the branch of the ticket they are children of. Use whenever a ticket's build starts, when the user says \"dispatch\", or when another skill routes ticketed work here."
allowed-tools: Bash(${CLAUDE_SKILL_DIR}/dispatch.py --help), Bash(${CLAUDE_SKILL_DIR}/dispatch-ctl --help)
---

# Dispatch

You are the **single orchestrator** of one ticket's child tickets: compute the frontier, fan a **wave** of workers out, integrate tickets as they **land**, and repeat until none is left open. You alone write ticket files here, hold the branches the workers merge into, and write `done`, on the user's accept. Every `tracker` and `dispatch` write commits the ticket file it wrote, a hand edit it finds there included; commit any edit of yours that no write follows. A ticket's branch is cut in each of its repos (The scripts, below): you merge the code repo's and each listed repo's, and the landing merges the agent repo's after them (`tracker land --help`).

Every ticket, at any size, is worked through dispatch by a worker; a ticket with no child tickets is one worker's whole job. The session that dispatched it stays with the user rather than waiting on the build, and can be cleared: the worker outlives it, and any later session integrates the result (Intervening and observing, After an orchestrator restart). The session that grilled a tree may build one of its children as that child's worker, in a worktree of its own and under the worker contract ([`worker-prompt.md`](worker-prompt.md)), read as the worker would read it.

With a wave size of one the loop runs **serially**. That is the common case: a two-ticket tree gets the orchestrator role too, and serial is the right mode for surface-heavy waves (the coherence test, below).

The help of the two scripts beside this skill (The scripts, below) is the reference for every `dispatch` and `dispatch ctl` command here.

## Setup (once)

1. **The ticket you are working holds the branch its children merge into**, in its own worktree of the code repo; claim it (`dispatch claim <slug>`) until its close-out puts it in `review`. Cut the branch and the worktree from the branch above it, its parent ticket's or the trunk (`git worktree add ../<repo>-<slug> -b <slug>`), and a `<slug>` branch from the same base in each listed repo a child of it names; `dispatch` cuts those children from there. The worktree needs no `agent/`: the agent repo keeps the branch its main checkout has out, ticket files are written there, and `dispatch` finds it from either. Child ticket branches cut from the ticket's branch and merge back into it; the branch above sees the whole tree as one `--no-ff` merge when the ticket ships. A ticket with no children of its own has no branch or worktree to cut: dispatch it from the checkout you are in, on the branch its ticket branch cuts from and merges back into at the ruling (tick step 1).
2. **One orchestrator per tree, and check the neighbours.** Other trees may have orchestrators running. Before the first wave, read the tracker for other open and claimed tickets. A `blocked-by` edge reaching out of this tree forces serialization, and `tracker frontier` names it. Where another tree's design space or file surface overlaps this one's, warn the user and let them decide whether to serialize: small merge conflicts at integration are fine, but a shared design space is one piece of work wearing two names.

## The tick

### 1. Integrate what landed

Open the tick with `dispatch ctl probe`, which decides who exited.

**The sort.** A build's calls are its assumptions, its questions, and what the diff settles that the ticket did not. Each goes to one of three: **already the user's**, settled under their call mark in the ticket or its ancestry, in grilling or an earlier ruling, and built as settled; **the user's to make**, a call [the session page's rules](../session-page/RULES.md) give the user (What the user decides), an agent-sketched call (`my call`) included, since the user never made it; **the agent's**, the rest. At a parent's close-out the sort runs over the whole tree: the parent's calls and every child's in `review`.

**Putting the calls to the user**, where a trunk ticket's landing or a close-out sends the build's calls to the user. Each call the sort gives the user that is not yet a `## Questions` item becomes one on its ticket (`/mx:tracker`, Questions), or a proposed ticket where no ticket holds it: the call its headline; its detail the choice the build made, the alternative, and the assumption id or the line it shaped. Announce only those, on [the session page](../session-page/RULES.md): each as a question of the session's own, written for what the user knows now, with a `Ticket:` sub-item naming its handle `<ticket> Dn`; its card carries the choice the build made and the smallest artefact that makes it visible (a figure, the output before and after, or, where it shaped code alone, the line on the review page it shaped), and links the review page as the drill-down. With nothing the user's to make, one line announces the build: what landed (the closing comment's first line), and that it merged, or that its merge is the one thing it asks of them. Either way, once every ticket put to the user in this tick is announced, build or rebuild the landing's show (`/mx:show`'s `WORKFLOW.md`, A landing's show), around those calls where there are any, and link it beside the review pages.

For each worker that has exited, `dispatch fetch <slug>`. The **report** at `agent/show/<slug>/report.md` on its agent branch is the worker's finished signal; the probe line's `report=` says whether this round committed one, and its `handoff=` whether the round committed a handoff instead:

- **A handoff** → the worker's context passed its mark: it wrote `agent/show/<slug>/handoff.md` and stopped, unreviewed and unreported, its work committed on its branches. Read the handoff against the ticket. Where little is left, resume the worker (`dispatch prompt`, then `dispatch ctl resume`) with "not much left: finish the work"; otherwise start a fresh worker on the same branches: `dispatch prompt` with the ticket message and the handoff named (Worker contract), then `dispatch ctl spawn`, which finds the worktree there and starts a new conversation in it. The ticket stays claimed either way.

- **No report** → the run left nothing to review, its in-pane retries already spent. `dispatch ctl log <slug>` shows how it ended and why, in the worker's own words: the chunk it was on, and the line it wrote on the way out. `dispatch peek <slug>` is the fallback when that log is silent; where neither explains it, report the cause as unknown. Resume every run that left no report; a permission denial or a spent usage limit is a first-class resumable event once its blocker is cleared (the allowlist entry it needed added, the reset waited out).
- **A report** → proves nothing alone; read one whose first line names a blocker against that blocker. First read the ticket branches' diffs against the ticket and its ancestry: you hold the whole tree where the worker held one ticket, so a detail its prompt missed is yours to catch. What you find goes back to the worker as guidance on resume, which imports this round's report before the worker can write over it, or is disposed of as a punt is (Punts get filed, never buried). As you read, tick the acceptance criteria the build meets in the tracker's copy: the report names the ones it claims, and the ticket file is yours to write. Then `dispatch review <slug>` brings the worker's closing comment, questions and assumptions into the tracker, and the build waits in `review` for the user's ruling. No merge runs while the user is in a review of this work with you (their global CLAUDE.md). A build the read passes takes one of two ways:
  - **A child ticket** is ruled with its parent and merges on your read into the parent ticket's branch you hold: `dispatch review <slug> --merge` lands its branches there through `mq`, under the ticket's H1 with a `Ticket: <slug>` trailer as `dispatch accept` writes it, and its agent branch with them. Its ticket branches stay until the parent's accept, since the frontier and that accept read them. Where it refuses on a conflict or a red check, its message names the resume and each repo already merged. Announce it in one line: merged into the parent's branch, its calls waiting for the parent's close-out. A call of the user's that its dependents would build on (a shape they consume) holds the merge instead: it becomes a question on the ticket, and the child waits unmerged in `review`, holding its dependents, until the user rules it.
  - **A ticket dispatched from the trunk** is ruled alone and merges nothing until the user rules: its ticket branch holds a build nobody has ruled on. The sort decides what that ruling asks of the user:
    - **Nothing the user's to make** → only the yes its merge needs is left (`/mx:tracker`, State, says whose). With it, run the Accept (The ruling) without asking; in its green branch, before `dispatch accept` writes `done` (it refuses while a question is open), write each open question the ticket carries as that yes answered it (`tracker rule <slug> D<n> "accepted unasked: <what the build does>"`), and announce it merged and `done` (Putting the calls to the user). Without that yes, the build waits in `review` for the user's word, announced the same way.
    - **Calls the user's to make** → put them to the user (Putting the calls to the user); the build waits in `review` for the ruling.
- **`gone` in the probe** → the runner died under its worker (a killed pane, a reboot): `dispatch ctl resume` continues the conversation, as after no report.
- **Session unrecoverable** (wedged, or a `gone` whose resume finds no session id or no conversation) → `dispatch fetch <slug>` while its host still holds the round (a `gone` whose host holds no trace of the run has nothing to give), reset the ticket to `open` and `dispatch ctl cleanup <slug>`; the ticket and its ancestry carry everything a fresh worker needs, and its next spawn starts on the ticket branches as they stand here. A run `locked` in the probe is held behind its host's lock, not lost: unlock the host as the line says, then probe again.

**Punts get filed, never buried.** A punt is a line of a worker's closing comment that punts a cross-cutting concern, defers to a ticket that hasn't started, or names friction it hit (a tooling gap, a missing feedback loop, a slow suite), or an `Assumptions` block holding a taste call. Dispose of each one as QA works a finding: fixable now → fix it between waves, in a commit naming what it answers; action-shaped → an `open` ticket (`/mx:tracker` says what it carries), with the blocking edges the frontier needs, dispatched at once; action-shaped where whether the work is wanted at all is the user's call → a **proposed ticket**, the turn that files it naming that call, and it waits off the frontier for the user's triage (`/mx:triage`); a question only the user can answer → a `## Questions` item on the ticket it belongs to, or a proposed ticket where no ticket holds it; nothing statable → left, and named as left at the close-out (step 3). The **ruling** on a build is the user's, and `review` is where it waits: the board's needs-me group holds every build in that state and every ticket carrying an open question, and is what a restarted orchestrator reads. A breakdown's children are filed `open` and take the ordinary landing announcement, since their ruling is the QA of the child. Friction (a skill that misled, a slow suite) is a proposed ticket, since whether it is worth a ticket is the triage's call, its body saying where the fix lives (the plugin, for the workflow's own); a script that broke is a bug, action-shaped, and goes `open`. A check that flaked or hung, in the project or the plugin, is always fixable now: between waves, make it wait on an event instead of a clock, or delete it (`/mx:testing`).

The tick's first half is complete when every exited worker is landed, resumed, or reset.

### 2. Re-evaluate the frontier

Run `tracker frontier` and read it for this ticket's descendants alone (`tracker frontier --help` says what holds one back). A ticket carrying `needs-user` wants the user's own session, and `spawn` refuses it: write the ask as a `## Questions` item on it and leave it unclaimed, which puts it in the board's needs-me group and off the frontier a worker could take; name it in your status line rather than every tick. Everything else, research and prototypes included, goes to a worker and is ruled as its landing shows it.

### 3. Plan the wave

Judge parallel-safety now, against the code as it stands: file overlap depends on the current tree, not the one the tickets were cut against. Spawn together only tickets whose edits stay disjoint, hold the rest for a later wave, and serialize a doubtful pair.

File overlap is the mechanical test; **coherence** is the deeper one. Tickets that share one *surface* (one UI, one document, one API façade), built in isolation, produce locally-passing, globally-incoherent work even where their files barely overlap: give a shared surface to one serial worker, and keep parallelism for tickets separated by real seams. Repeated conflicts on one hub file are this warning arriving as a merge statistic: treat them as a structure signal, not a scheduling problem.

### 4. Claim and spawn

**The spawn places the worker; you name what the ticket needs** (`hosts --help` says how it chooses). Read each ticket against the hosts' capability records (`hosts <user@host>`), and give the spawn a `--needs` for each capability the ticket needs, raising one no host has as a question on the ticket before a worker meets it as a blocker; the project's account (its `.envrc`'s `DISPATCH_ACCOUNT`) where its work does not run on the personal one; `--cpu-weight` for a time-critical ticket; and `--host` only when you know something the records don't. The machine you are on is `$(id -un)@$(uname -n)`, named like any other; a laptop that suspends kills every worker on it; on a host with no record, assume only the capabilities you have verified.

Tell the user each call the build rests on that they may want to set, with the choice it makes: an answer that arrives while the build runs is recorded on the ticket and reaches the worker as guidance (Intervening and observing), and one that does not is ruled where the landing shows it.

For each ticket in the wave:

1. `dispatch claim <slug>`.
2. Write the ticket message (Worker contract) and hand it over: `dispatch prompt <slug> < <file>`.
3. `dispatch ctl [--account <name>] [--needs <capability>]... spawn <slug> <model> --effort <level> [--cpu-weight <n>]`, then arm `dispatch wait <slug> --deadline <secs>` as a background task, the deadline being the longest you will go without checking on the worker; where every machine it may go to is full, run the two as one background task (`dispatch ctl spawn … && dispatch wait …`). Set the worker's model and effort explicitly, never inherited from your own: Opus, or Fable only where the user names it for this run, at the effort your global CLAUDE.md gives the work. `model-runs report --site worker` shows what past workers cost and took at each model and effort.

### 5. Stop or sleep

**Status is a render, not prose.** Keep chat output to a line or two per tick. The standing status view is the board (`/mx:tracker`), which the human's own `board` keeps current, so write no status prose that can go stale.

What waits on the user sits on the tickets, as `## Questions` items the board's needs-me group shows. Write each so the user can act without a chat round-trip: the decision's context and its options in the question's detail, and anything longer (the kickoff prompt of a session only they can start) in the ticket's body, which the row folds open.

A ticket with no child tickets has no close-out: the loop ends when it lands, or when it is in `review` and its branch waits for the ruling.

Frontier empty and every child ticket `done` or merged into the branch you hold → close the ticket out, in order:

1. Run the full suite once more on the branch you hold, and the full-path checks the tree's changes reach, on a host that has what they drive (`/mx:testing`).
2. **The review one level up**: a `/mx:code-review` of this ticket's branch against the branch it cut from, with the ticket's own context as its spec, since no child was reviewed against the whole and incoherence between children shows only there. It runs as one more child ticket, filed `open` (the flow's own step, not a proposal) with `--close-out`, which puts every other child's body in its context, its body naming the range; claim and spawn it like any other. Its worker reviews, fixes and aggregates under the same rule as any review, and you integrate its branch as usual. That ticket on disk is the record the pass ran. What it proposes is disposed of as a punt is, and the close-out resumes at step 3 when the frontier empties again; steps 1 and 2 run once per close-out.
3. **File what they found, and put the tree up for its ruling.** What steps 1 and 2 propose is filed as the punt rule disposes of it; the diff already carries their files. Put the ticket in `review` (`tracker set <slug> status=review`) and run the sort over the tree. Then tell the user on [the session page](../session-page/RULES.md), since they are at the end of the work with you: the commits that fixed, the tickets filed by slug, each proposed one with the call it waits on, and what was left, with its reason; and put the tree's calls to them (Putting the calls to the user). With calls the user's to make, the tree waits for the user's ruling on it whole. With none, step 4 runs on the yes the merge into the branch above needs (`/mx:tracker`, State, says whose); until that yes is given the tree waits for it.
4. **The user's ruling on the parent**, whole, given or standing; criticism of a single child runs on that child as The ruling says, and the ruling comes round again only where a revision makes a call the sort gives to the user. File a question the ruling leaves open outside this tree, under the ticket above it or under none, since `dispatch accept` refuses a tree that holds a child neither `done` nor merged into its branch.
   - **Accept** → land the parent's branch on the branch above with `mq merge` (`mq --help`), its message recording the rulings and what was left, with its `Ticket: <slug>` trailer. Landed → `dispatch accept <slug>` from the branch above; then remove the parent's worktree and branch. Red, or a conflict → fix on the parent's branch, and sort it again.
   - **Redo** → the parent's branch and worktree are discarded, each child's with them, each child's merge in the agent repo reverted and its `diff:` emptied, and the children reset to `open` (or rewritten first, where the miss needs a grilling round); the tree is built again from Setup.
   - **Reject** → the same discard and reverts, then `tracker drop` on each child and the parent, the reason in its `--message`.

   Then stop the loop.

Frontier empty with tickets left, each needing the user, a build in `review`, or blocked on one of those → the work waits on the human: report which questions and rulings, and stop the loop; the answers reopen it.

Otherwise the watchers are your wake signal. A watcher back on its deadline hands you a decision, not a finished worker: read the pane, then resume the worker, stop it, or re-arm with a longer window.

## The ruling

**An answer the user gives you is yours to record**, with `tracker rule` on the ticket. A build that missed is amended where the user can say the miss in comments; otherwise a grilling round in front of the build rewrites the ticket, and it is redone. The ruling's four outcomes are `/mx:tracker`'s; below is what each runs on a ticket ruled alone. A child merged into the parent's branch is accepted with the parent (the close-out's step 4); the user's criticism of it from the parent's review page runs here as an amend, a redo or a reject of that child:

- **Accept** → a listed repo whose work goes through a pull request in the ticket's `gh:` is merged on GitHub first, by whatever method its team uses. Then `dispatch accept <slug>` merges the rest, checks the merge, and writes `done` (`--verify` where the code repo's check is not its Makefile's; a listed repo's is its `check` in the repo list): the ticket has **landed**, and its dependents are on the frontier from here. Where it refuses on a conflict or a red check, its message names the resume that fixes it and each repo already merged; ticket branches are private, so the worker may rebase them.
- **Amend** → the user's comments on the page go to the worker as guidance on resume; it revises on the same branches and reports again, and you read the revision as any report. A revision that only applies the user's comments runs the Accept on that ruling, with no second round; a new call it makes goes through the sort, and the ruling comes round again where the sort gives one to the user. A child already merged into the parent's branch revises on top of it ("rebase onto the parent's branch") and merges again on your read; re-verify that branch, and resume each sibling that built on the child where it goes red.
- **Redo** → the ticket stays and its build leaves no trace: no run of it on any host, no `ticket/<slug>` branch in any of its repos here, a child's merge reverted in each repo (a revert, so what merged after it stays) with its `diff:` emptied and the siblings built on it re-verified as for an amend, and a landing's show that no longer presents it, while still presenting every other ticket it showed. The ticket is `open` again, the user's reason under its Comments, and a fresh worker takes it.
- **Reject** → the ticket and its build go together: the build leaves no trace, as for a redo, and the ticket is dropped with the user's reason (`tracker drop --help`).

## QA

QA starts at the first drivable landing, not when the frontier empties, and runs while the rest of the frontier does. The user drives what landed and dumps raw findings; you rebuild the whole picture yourself: drive the build, read what a close-out filed, and fire a background `/mx:improve-codebase-architecture` where the structure smells. A finding is worked now: fix it in the session, or write it as a ticket, `open` with the blocking edges the frontier needs, and dispatch it at once, since a ticket is how work reaches a worker and never a place to park it. A thread too big for the session becomes a grilling handed off to a fresh one (`/mx:handoff`); a decision the user reopens goes back to grilling, and its old answer is superseded (`/mx:tracker`, Supersede). Work you find worth doing that fits what the session is doing is worked now too. Work waits for a triage (`/mx:triage`) only where the user says it is for later, or where whether it is wanted at all is the user's call: then it is a proposed ticket, as a punt is (Punts get filed, never buried).

## Worker contract

The contract is [`worker-prompt.md`](worker-prompt.md), which the runner appends to every worker's system prompt. Your message names the ticket and nothing else about the dispatch, since a worker's obligations are the same whatever spawned it:

```
Work the ticket <slug>, its branches cut from <base>.
```

A fresh worker taking over from a handoff gets one line more:

```
Continue from the handoff at agent/show/<slug>/handoff.md, which the worker before you wrote on these branches.
```

## Intervening and observing

- **Guidance**: when a worker needs to hear something now (the branch moved under it, the user changed a ruling), `dispatch ctl stop <slug>`, write the guidance with `dispatch prompt`, `dispatch ctl resume <slug> <model>`, and arm a watcher on it. A resume restores the worker's whole conversation: it knows its own commits, edits and stopping point far better than its scrollback tells you, and it can read the repo for itself; what it lacks is a reason to look. Guidance is an instruction to act on what shifted while it was stopped ("the branch moved: rebase onto it"); when nothing did, `continue` is the entire message, since recapping the worker's own state to it overwrites better knowledge with worse. A ticket amended or ruled on between rounds needs no guidance of its own: every spawn and resume stages the ticket's context as the tracker holds it then, and a resume tells the worker when it changed.
- **Observe**: `dispatch peek <slug>`; the human `dispatch attach <slug>`.
- **After an orchestrator restart** (your session crashed, or a new one took over): the watchers died with the old session, while the workers kept running. Run `dispatch ctl probe`, then arm a watcher per `running` worker; do the same when a watcher fails on an unreachable host. Nothing else needs reconstructing: claims live in ticket frontmatter, work and reports on ticket branches, runs in the host's manifest.

## The scripts

`dispatch`, run here:

```text
!`${CLAUDE_SKILL_DIR}/dispatch.py --help`
```

`dispatch-ctl`, run on a worker host through `dispatch ctl`:

```text
!`${CLAUDE_SKILL_DIR}/dispatch-ctl --help`
```
