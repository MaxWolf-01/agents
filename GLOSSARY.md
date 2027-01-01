# mx workflow

The words the mx plugin uses for a piece of work on its way from idea to shipped code, across agent sessions. The skills own the process; this file owns the vocabulary they share.

## Language

### Agents

**Hypervisor**:
The tactical agent over max's coding work: it ranks the day-to-day, what waits on him included, and orchestrates the orchestrators that carry it out.
_Avoid_: laptop agent

**Jarvis**:
max's life assistant and strategic agent: it holds the context of his life and keeps its own view of what matters to him over the long run.
_Avoid_: life agent, assistant

**Ranking**:
A turn in which the hypervisor places what waits on max by how urgent and how important each thing is.
_Avoid_: judging (it places one thing), sorting, triage

**Talk**:
A conversation by voice between max and the hypervisor about what waits on him and all his sessions, held while his hands and eyes are elsewhere.
_Avoid_: call (a design decision), voice session

### Planning

**Round**:
One turn of grilling: the design as it stands with the frontier's questions, then the user's answers.
_Avoid_: iteration, pass

**Call**:
One design decision as the ticket states it, carrying a call mark that says who settled it.
_Avoid_: choice, assumption (an assumption is an implementer's unescalated call, recorded as such in a ticket)

**Intent-side call**:
A call on what gets built, which is the user's to make; a call on how it is built is an implementation call, the agent's.
_Avoid_: product decision, design call (bare; every call is a design decision)

**Call mark**:
The provenance tag on a call: who settled it, or that nobody has yet.
_Avoid_: spec mark, mark (bare; a row mark is one too), marker, annotation, tag, label

**Frontier**:
What can be worked now: in a grilling, the decisions nothing open still gates; on the tracker, the open tickets nothing gates, nobody holds, and the user is not in the loop for.
_Avoid_: backlog, todo, next steps

**Fog**:
In-scope work, or a whole intent, whose question cannot yet be stated.
_Avoid_: Further Notes, Not yet specified, unknowns, TBD

### Tracker

**Agent repo**:
The repo of everything that plans a project, its tickets first, held inside the repo it plans and ignored by it.
_In code_: `agent/`
_Avoid_: tracker repo (the tracker is one directory in it), meta repo, planning repo

**Ticket**:
The unit of work on the tracker: one file, or one issue.
_Avoid_: task, item, story

**Parent ticket**:
The ticket another ticket is part of. It holds the design its children are parts of, and is ruled whole, with them.
_Avoid_: parent (bare; a graph has parents too), epic, feature, spec

**Child ticket**:
A ticket that is part of another, built and reviewed on its own, and ruled with its parent ticket.
_Avoid_: subtask, sub-ticket, step, hinge

**Ticket context**:
A ticket's own body with every ancestor's, and for a parent ticket's close-out review every other child's: the whole of the ticket a worker or a reviewer is given.
_Avoid_: brief (the brief is one section of it), spec, background

**Proposed**:
The status of a ticket an agent filed that nobody has promoted yet: off the frontier until a triage or the user's word makes it open.
_Avoid_: backlog, suggested, draft ticket, idea

**Triage**:
A pass over the proposed tickets that groups them by shared cause and drops, merges or promotes each to open, leaving only the design calls to the user.
_Avoid_: grooming, backlog review

**Review**:
The status of a ticket whose work is finished and waits for the user's ruling.
_Avoid_: needs ruling, pending, awaiting approval, done

**Ruling**:
The user's answer on what a ticket built: accept, amend, redo or reject.
_Avoid_: approval, triage (a triage is over proposed tickets, before any build), verdict (a verdict settles a call in grilling)

**Standing yes**:
The user's accept, given in advance, of every build that carries no call of theirs they have not already made, unless its merge is an Ask.
_Avoid_: auto-accept, auto-merge, silent approval

**Ship / Show / Ask**:
What a merge into the trunk needs of the user: nothing, a look afterwards, or their word before it.
_Avoid_: show (bare and lower case; that is an artefact), auto-merge, gated merge

**Unseen build**:
A build that landed as a Show and that the user has not looked at yet.
_Avoid_: unseen (bare; a session's turn is unseen too), unreviewed (its review passed before it landed)
_In code_: `unseen`

**Ticket question**:
A decision only the user can make, asked as part of the ticket it concerns.
_Avoid_: ask, call (a call is a design decision), needs-human entry, queue item

**Needs-me group**:
The board's one group for every ticket whose next step is the user's own time.
_Avoid_: needs my review, needs human, inbox

**Brief**:
A ticket's opening section: the agent's account, in its own words and read cold, of the goal the ticket serves and the problem it solves.
_Avoid_: summary, description, tldr, brief for what an agent is handed to start work (that is its prompt)

**Board briefing**:
The board's own account of where the tracker stands and what to take up next, written by a model.
_Avoid_: brief (a ticket's), digest, status report

**Ticket priority**:
The agent's reading of how soon a ticket matters to the user, from now to someday.
_Avoid_: urgency, rank, importance

**Ticket size**:
How much of the user's time a ticket will take, never the agent's.
_Avoid_: effort, estimate, points

**Board**:
The rendered view of the whole tracker: every ticket, the dependency graphs, the frontier, the review pages.
_Avoid_: dashboard

**Landscape**:
The unfinished work of every tracker and session as one map, what is about the same thing lying together.
_Avoid_: graph, board (one tracker's view)

**Landscape thread**:
The tickets and sessions of the landscape that are about one subject, across repos.
_Avoid_: cluster, hill, thread (bare, outside the landscape: what the user raised)

**Row mark**:
One tag on a board row, carrying a single fact about the ticket for scanning.
_Avoid_: mark (bare; a call mark is one too), badge, pill, label

**Retire**:
Take a finished tree out of the live tracker: a top-level ticket and every ticket under it done, and no ticket that stays citing their properties; history keeps it.
_Avoid_: archive, clean up

**Tombstone**:
The one-line header that marks a file as historical and names its successor.
_Avoid_: deprecation notice, banner

### Harness

**Base harness**:
The program that runs a coding agent's model loop and its tools, such as Claude Code, Antigravity, pi or Codex.
_Avoid_: host (the machine an agent runs on), coding agent, runner

**Harness**:
Everything an agent runs inside: a base harness with mx on top.
_Avoid_: setup, environment

### Dispatch

**Orchestrator**:
The one agent that works a ticket's child tickets through workers: the sole claim-writer, and the one that marks a ticket done on the user's accept.
_Avoid_: dispatcher, coordinator, parent

**Worker**:
The agent that works one ticket in its own worktree, unattended.
_Avoid_: subagent, implementer

**Worker report**:
What a worker hands back for its ticket: its closing comment and the questions its build raised.
_Avoid_: closing comment (one part of a report), handoff, debrief

**Tick**:
One pass of the orchestrator's loop.
_Avoid_: iteration, cycle

**Wave**:
The tickets one tick hands to workers together.
_Avoid_: batch, round

**Land**:
A ticket's work is on the branch the user's accept merges it into, and verified there.
_Avoid_: merged, finished, complete

**Trunk**:
The branch work merges into: the default branch, or dev where that layer exists.
_In code_: `integration` (`agent/repos.toml`)
_Avoid_: integration branch, mainline

### Room

**Heavy run**:
A command that fills a machine for minutes, a test suite or a build, whose caller said so by asking for room.
Heavy now from its start to its end, heavy next while it waits.
_In code_: `room run`
_Avoid_: heavy job, check (which is any check)

**Landing**:
A merge, or the commits a command makes, whose turn in the merge queue has come and that is being built and checked.
_In code_: `ROOM_LANDING`, `landing`
_Avoid_: merge (the commit it makes), release (one kind of it)

**Room**:
Whether a machine can take one more heavy run or worker now, by its own word.
_Avoid_: slot, capacity

**By word**:
How a machine that someone sits at takes agents' work: only while the user has opened it, or while no other machine answers.
_In code_: `by-word`, `by_word`
_Avoid_: last resort, manual, opt-in

**Open machine**:
A machine that takes work by word and takes it now because the user said so; any other time it is a closed one.
_In code_: `open_until`
_Avoid_: open (bare; a ticket is open too), available, unlocked (a machine whose home is encrypted is unlocked)

**Worker queue**:
The workers of every machine that have not started yet, in the order they start.
_In code_: `queue`
_Avoid_: backlog, the queue where the merge queue (`mq`) could be meant

**Queue keeper**:
The one machine that holds the order of the worker queue, where queue moves are made.
_In code_: `keeper`
_Avoid_: server, master, the queue's machine

**Lead**:
Being the one machine that orders the others' work and holds the state that only one may have.
That machine is the leader.
_In code_: `leader`, `leading`
_Avoid_: role, primary, master, leader election (the user moves it)

**Lead number**:
The number a move of the lead gets, higher than any the new leader had heard of.
By it a machine tells the leader from one that led before.
_In code_: `lead-number`
_Avoid_: epoch, term, version

**Start number**:
What the target knows one start of a queued worker by: it takes each once, and refuses one it was asked about and had not begun.
_In code_: `start-numbers`

**Queue move**:
A change to the order of the worker queue: a worker goes first, is held, tied to one machine or let go, or a whole checkout is held.
A move ends once what it names or waits for is over.
_Avoid_: priority, override

### Drain

**Drain**:
The loop that runs background work out of what each budget has left, inside the limits the user sets.
_Avoid_: quota spender, usage drain (the tickets once filed for one account's last days before a reset)

**Budget**:
One subscription's week, counted in points, each a percent of it.
_Avoid_: account (one may hold several budgets), quota

**Budget limit**:
How many points of its week may be used, by anyone, and until when; read from the user's words or set by hand.
_Avoid_: limit (bare, where a subscription's own could be meant), threshold

**Week line**:
The most of a budget's week that may be used by now if its use is not to run ahead of the time that has passed; the drain's text says "the line".
_Avoid_: pace (how fast items start), cap (a limit's fixed amount)

**Drain job**:
A command the drain runs again and again, one item a call, on the budgets its file lists.
_Avoid_: task, kind

**Drain plan**:
The order in which each budget works through its drain jobs, written by the hypervisor from the user's prompt and limits.
_Avoid_: schedule, plan (bare, where a ticket's plan could be meant)

### Testing

**Oracle**:
What a test compares the code's behaviour against, chosen so that it is not the code itself: a property the ticket states, a worked example, a reference implementation, a round trip, a model.
_Avoid_: expected value, ground truth, reference (an oracle may be one)

**Fast suite**:
The tests that run on every change: nothing outside the checkout and a scratch directory, with no browser, desktop, network or sleeps.
_Avoid_: unit tests (a fast test may enter at any seam)
_In code_: `make test`, `make test-affected`

**Full-path check**:
A check that drives the real thing end to end (a browser on the page, tmux, a paid API), kept out of the fast suite.
_Avoid_: integration test, e2e test, slow test
_In code_: `make test-full-path`, `@pytest.mark.full_path`

**Need**:
What a ticket, a test or a command requires of the machine it runs on: hardware, a tool, a login, an amount of memory.
_Avoid_: requirement, dependency, capability (what a machine offers)
_In code_: `--needs`, `@pytest.mark.needs`

### Showing

**Show**:
An explanation carried by an artefact the reader looks at, built for their understanding of a thing rather than as proof of it.
_Avoid_: demo (the user's word for a show of the built thing's own output)

### Unfinished work

**Unfinished work**:
A piece of work a program must finish once and only once, whatever crashes meanwhile. It has a name, taken once.
_In code_: `unfinished`
_Avoid_: job (a command run in the background), task, queue item

**Work step**:
A part of unfinished work that is done once and whose result is remembered.
_In code_: `step`
_Avoid_: step (bare, where what comes next could be meant), stage, checkpoint

**Cut-off work**:
Unfinished work stopped in the middle by a kill, a crash or a power cut, so that nobody knows whether the work step it was in happened.
_Avoid_: failed work (whose end is known), lost work

**Work set aside**:
Unfinished work that does not go on until the user says so.
_In code_: `aside`
_Avoid_: dead letter, blocked, put off (which goes on by itself)

### Sessions

**Session**:
One persistent agent through time: what the user and other agents know by its name and write to. It goes on while its context is replaced; a "continual session" where that is the point.
_Avoid_: thread (reads as something branched off a larger one), conversation, persistent agent, project (for a session the user keeps coming back to)

**Context**:
What a session has in mind at one time, in one context window. A session has one after another, and what one knew reaches the next only as far as it was written down.
_Avoid_: session (for what ends at a `/clear`), context (bare, where a ticket context could be meant)

**Hand-off**:
The change of a session from one context to a fresh one, which goes on from what the one before wrote down.
_Avoid_: renewal (for the change: that is the prompt cache's), handoff (for the change: that is what is written), restart

**Session id**:
What names one session for good, on every machine and base harness, and says nothing of it. An id given up where two sessions turn out to be one leads to the other.
_Avoid_: session number, the base harness's session id (a context's)

**Session code**:
What the user and agents call a session by: the start of its session id, settled when the session is made.
_Avoid_: short form, short id, handle, number, code (bare, where source code could be meant)

**Session record**:
What mx keeps of a session on the machine it runs on: its id, its code, its names, every context it has had, and which process goes on with it.
_Avoid_: registry entry (a base harness's of a process), transcript

**Mailbox**:
The unread messages of one session, kept until it has read them.
_Avoid_: inbox, queue
_In code_: `mailbox`, `mail/<session id>`

**Mail notice**:
The file beside a waiting message that shows, to whoever only looks at a mailbox, that it waits and what it says.
_Avoid_: mail file, marker
_In code_: `notice`, `kept-<message id>.json`

**Letter**:
A message that starts no turn and waits in the mailbox until its session chooses to open it.
_Avoid_: quiet message, unwaked message
_In code_: `letter`

**Machine link**:
The connection two machines hold while a session on one waits for something from the other.
_Avoid_: tunnel, sync
_In code_: `link.py`, `crossing.py`

**Session closed unexpectedly**:
A session that ended without the user ending it, and has not gone on since: something killed it, or it failed.
_Avoid_: killed session, dead session, crashed session, ended session (which counts one the user closed), lost session
_In code_: `killed`

**Pause**:
The time from a session's last call of its model to the next, or to the end of its context.
_Avoid_: idle time, gap, break

**Renewal**:
A reading of an idle session's whole context that keeps its prompt cache alive and leaves nothing in the session.
_Avoid_: refresh, ping, keep-alive

**Smart zone**:
The stretch of a context window within which reasoning stays sharp; the limit is a fraction of the window, not a feeling.
_Avoid_: context budget, token budget

**Session page**:
The one page a session's answers live on, and where the user sees what waits on them and where the work stands.
_Avoid_: session artifact, transcript, notebook, log

**Turns**:
The part of the session page that holds what each turn of the session came to, the newest on top.
_Avoid_: feed, history, main column
_In code_: `.turns`

**Scroll bar**:
The bar beside the turns on the session page that shows at a glance where each turn stands and what happened in it, and leads there.
_Avoid_: strip, timeline, minimap, ruler
_In code_: `#scroll-bar`

**Question rail**:
The part of the session page for what passes between the user and the session: what waits on the user, what the user asked, and the user's answers.
_Avoid_: tasks, waiting list, middle column, sidebar
_In code_: `#open-questions`

**Right rail**:
The part of the session page for what the session has to show and how its own work goes: the steps, the threads found at a handoff, things to look at.
_Avoid_: artefact column, links, sidebar
_In code_: `#right-rail`

**Question of understanding**:
A question the user asks a session in order to understand something, as against one that asks for work or answers the session's own.
_Avoid_: user question, open question
_In code_: `Asked`, `asks`

**Turn notes**:
What a session hands over of one turn for its page: the facts, the user's calls with their options, the to-dos and the artefacts, in no reader's words yet.
_Avoid_: draft, summary, report

**Narrator**:
The one that writes a turn of the session page from its turn notes, having read the page as the user has and nothing of the session's own work.
_Avoid_: writer, summarizer, reviewer

**Critic**:
The one that reads a design question before the user does, knowing the question and its artefacts and nothing of the session's own work, and names the answers missing from it.
_Avoid_: reviewer (a diff's), judge

**Thread**:
Something the user raised in a context, a wish, a question or an idea, that is neither finished nor taken back. Its home is where it stands once that context is gone: a ticket, an ADR, a file.
_Avoid_: idea (one kind of thread), loose end, topic

**Thread reader**:
The one that reads a context as its handoff is picked up, and files a ticket for each of the user's threads that has no home.
_Avoid_: critic, narrator, sweeper

**Session plan**:
The steps a session keeps of its own work: where it stands, and what waits on what.
_Avoid_: todo list, backlog, plan (bare, where a ticket's plan could be meant)

**Session work**:
A change a session makes itself, with the user in front of it, rather than a ticket a worker builds.
_Avoid_: loose work

### Retros

**Retro**:
A recurring review of one tracker and the repos it plans that runs unattended and keeps a living report; a repo retro, or the workflow retro.
_Avoid_: retrospective, post-mortem, review (a diff's)

**Repo retro**:
The retro of any tracker but the agents repo's, which reads the sessions worked in its repos.
_Avoid_: architecture retro, architecture review

**Workflow retro**:
The agents repo's retro, which reads every session, of every repo and profile, for friction in the workflow.
_Avoid_: agents retro, meta-analysis

**Lens pass**:
The part of every retro that reads its repos' code through each code lens and proposes candidates for it.
_Avoid_: architecture pass

**Code lens**:
One angle a lens pass reads a repo's code from; architecture is one.
_Avoid_: lens (bare; a workflow retro's finding has a lens, whose friction it is)

**Prompting finding**:
A finding on how the user prompts: two of their own messages, the way that took longer beside the way that went straight.
_Avoid_: prompting score, prompting tip

**Replay**:
Messages of the user's put to a model again, as typed and worded another way, to see whether the first reply changes.
_Avoid_: simulation, trial (a coin on live work)

**Trial**:
A change to the workflow tried on the user's own work: a coin puts each question, page or build on the default or on an option, and what became of them is compared.
_Avoid_: A/B test, experiment
_In code_: `mx/trials/`, `trial.py`

**Trial side**:
What a trial gives a thing: its default or one of its options.
_Avoid_: arm, variant, bucket, group

**Living report**:
A retro's one report for its tracker, which each run rewrites whole from the one before it, within a limit on its findings and candidates, so the newest holds the strongest of what the runs so far found.
_Avoid_: weekly report, retro report

**Prepared diff**:
The change one of the living report's surest entries suggests, carried as a patch that is ready to apply.
_Avoid_: suggested fix, draft patch

**Execution problem**:
An agent's miss against guidance that covers the case clearly, where the agent reads it as it acts.
_Avoid_: lapse, slip

**Watched list**:
The living report's list of execution problems and corrections of a fact seen once, kept so that a later run seeing one again counts a repeat.
_Avoid_: backlog, watchlist
