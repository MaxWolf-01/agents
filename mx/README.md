# mx: Agent Workflow Plugin

mx is a plugin for Claude Code and Antigravity for working with many agents at once and keeping the overview. Its parts:

- **Skills**, one directory each under [`skills/`](skills/). A knowledge skill holds in any chat with any model (how to show a thing, how to write, how to test); a workflow skill runs this setup's machinery; a skill that is both keeps its workflow text in a `WORKFLOW.md` beside its `SKILL.md`.
- **The tracker**: file-based tickets in an agent repo at the project's `agent/`, and the board, which renders them as one page.
- **Dispatch**: one orchestrator hands each ticket to a fresh worker in a worktree of its own, on this machine or another, and lands what comes back.
- **The review page and the show**: a landing reaches you as a diff with the agent's reasoning on the lines it concerns, which [`diffview`](bin/diffview) renders, and, unless the diff makes the change plain, a page explaining what was built.
- **The session page**: one page per session you sit at, its turns beside two rails.
  The question rail holds what waits on you, what you asked to understand something, and your own answers.
  The right rail holds the agent's steps and what there is to look at.
- **Commands and hooks**: the scripts under [`bin/`](bin/) that skills call, and the hooks that keep the session page, each session's record, the context checkpoint and Antigravity's list of running sessions current, wired in [`hooks/hooks.json`](hooks/hooks.json) for Claude Code and in [`hooks.json`](hooks.json) for Antigravity.

Tests, the `tracker` and `dispatch` scripts, which refuse what the rules forbid, and a reviewer in a fresh context catch what a machine can check; what needs you is put in front of you as something to look at, at a few numbered stops.

**[The mx workflow, told in its figures](https://share.mwolf.dev/cd2d28458796da026853498ac22481f3/)**: one page that walks through the figures below in order, each growing a step at a time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/workflow-map.png">
  <img alt="The mx workflow as a transit map: one main line runs left to right from an intent in chat through the draft, which picks the route, to the ticket, dispatched at once, then dispatch with one orchestrator, workers, one per ticket, and the landing, where the calls are sorted, to your ruling and merged. Three branches leave at the draft: session work runs along the top, the session committing with no ticket and no worker, to the review page and on to merged; rival shapes go through a prototype or a figure per rival, judged side by side; fog dips below the line through grilling rounds; both rejoin at the ticket. Work bigger than one worker leaves the ticket as child tickets, cut and filed open by the agent, and returns through a shape question only when a slice raises one, the close-out's suite and review, and your ruling on the whole tree. After a landing a loop runs through QA, where your raw findings are sorted: they go back to dispatch filed open, and a reopened decision goes back to grilling. What agents file on their own reading, a worker's punt or a review's finding, runs dashed and proposed, off the frontier, to a triage you start, and rejoins at the ticket once promoted to open. A strip along the bottom holds what outlives every session: the tickets, the glossary, the decisions, and the board's needs-me group, where everything waiting on you sits. The nine numbered stops in moss are the only places the workflow asks for you" src="assets/workflow-map-light.png">
</picture>

## Where mx took its ideas from

- **Matt Pocock**, [skills](https://github.com/mattpocock/skills): many of mx's skills are adapted from his, grilling a plan before building it among them. His talks [Software Fundamentals Matter More Than Ever](https://youtu.be/v4F1gFy-hqg) and [Full Walkthrough: Workflow for AI Coding](https://youtu.be/-QFHIoCo-Ko) give the reasons.
- **Lauren Tan**, [pstack](https://github.com/cursor/plugins/tree/main/pstack): fix a recurring mistake in the codebase's own structure first, and in an instruction last. Two skills, `benchmark-checklist` and `attack-the-premise`, are adapted from it.
- **Rich Hickey**, [Simple Made Easy](https://mwolf.dev/library/simple-made-easy/simple-made-easy): the table of complex constructs and their simple counterparts that every session loads.
- **Stewart Brand**, [pace layers](https://en.wikipedia.org/wiki/Pace_layers): each check runs at the pace of what it judges.
- **Herbert Simon**, *The Architecture of Complexity* (1962): cut a system where interaction is sparse, the rule for where a module's seam goes.
- **Armin Ronacher and Earendil**, [their RFCs](https://rfc.earendil.com): the shape and voice of a decision record. Some of the first commands here were adapted from Ronacher's [agent-stuff](https://github.com/mitsuhiko/agent-stuff).
- **Ben Vinegar**, on [State of Agentic Coding](https://www.youtube.com/playlist?list=PLg3sejGUAdUZMKADp-KCcC6m5qKjD88bT) with Armin Ronacher: a goal stated alone is met by sacrificing whatever it does not name, so a step also names what it must keep.
- **Cathryn Lavery**, [diagram-design](https://github.com/cathrynlavery/diagram-design): how to draw an SVG figure by hand.

Four texts on how agents verify, coordinate and build, each credited for one idea:

- **Anthropic's Claude Code team**, [How the Claude Code team thinks about verification](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/): a change cannot edit the check that judges it.
- **Anthropic**, [Evidence from scaling agents](https://www.anthropic.com/institute/scaling-agents): agents that post what they need to a shared queue avoid doing the same work twice.
- **Cursor**, [Towards self-driving codebases](https://cursor.com/blog/self-driving-codebases): one owner per scope works where a shared file with locks failed.
- **Earendil**, [Engineering for Breathing Room](https://rfc.earendil.com/rfc/0020): a system is built so that its failures stay bounded and can be stopped.

The [reading list](../resources/README.md) has everything collected in December 2026, with copies of the articles worth keeping.

## On your machine

This is my own setup, public the way dotfiles are: look at what is in it, take what you like and change the rest.
Your coding agent can do that with you.

- **The plugin alone** brings the skills, the commands and the hooks.
  It does not bring the standing instructions, which say when to file a ticket, prototype or dispatch, and what may merge unasked; without them an agent uses a skill you name and does not work this way by itself.
- **The whole setup** is a clone at `~/repos/github/MaxWolf-01/agents`, the path its files name.
  Have your agent go through [`base-harness/`](../base-harness) and the directory of your base harness ([`claude/`](../claude), [`agy/`](../agy)) with you before anything is installed: they introduce me as the user, and `claude/settings.json` names paths of my machines and turns permission prompts off.
  Then [`mx/adapters/install`](adapters/install) `claude`, `agy` or `pi` puts the instructions, the settings and the plugin where that base harness loads them, and keeps each file it replaces.

It runs on Linux, on the tools `mx-check` lists, and installs none of them.
A worker is dispatched to the machine you are on, unless `~/.config/machines.json` lists others (`hosts --help`).
A project needs a setup command before its first worker (`dispatch --help`, `--setup-cmd`).

**The `agent/` directory** of a project holds its tickets, research and session records.
It is a git repo of its own that the project's repo ignores, so all of it is tracked and none of it is in the source's history.
To spare each project a second repo on GitHub, I push them all to one private repo, each to a branch of its own that is never merged:

```bash
git -C agent remote add origin git@github.com:<you>/agent-repos.git
git -C agent push -u origin HEAD:<project>
```

In such a project every session you sit at writes its session page, which other model calls narrate on your subscription, and commits the page's turns there.

Three parts fit me alone until you change them:

- **`pick-model`** says which model a piece of work goes to, and passes over a subscription whose week is used up.
  How much is used it asks [`clawd`](https://github.com/MaxWolf-01/dotfiles/blob/master/bin/clawd), a script for my own accounts; without that script it names the default model for the kind of work, whatever is left.
- **The retro**, which reads your sessions for the friction that recurs, labels each finding on its page with the part of the code it is about, and knows my projects by name there.
- **The house style**, which `/mx:show` gives every page, is the look I like and use for my tools and sites, in several colour schemes.

## Layout

- [`.claude-plugin/plugin.json`](.claude-plugin/plugin.json): the version every machine installs by; `make release-patch` in the repo root bumps it.
- [`.antigravity-plugin/plugin.json`](.antigravity-plugin/plugin.json): the same plugin to Antigravity, which reads the same `skills/`; the release writes its version too.
- [`CHANGELOG.md`](CHANGELOG.md): one section per release; a session moved to a newer mx reads the sections it skipped.
- [`bin/`](bin/): the commands skills call, on PATH in every Claude Code session with the plugin enabled (Antigravity puts no plugin's commands there, so its shell's own PATH has to), each answering `--help`: a script of its own, or the way to one in its skill.
- [`services/`](services/): the scripts a timer or a service runs by path, on no PATH: `session-copies` pulls other hosts' sessions to this one, `killed-sessions` writes down each session that closed unexpectedly.
- [`hooks/`](hooks/): `hooks.json`, which wires the session page, the context checkpoint and the update notice to Claude Code's session events, and the few hooks no skill holds.
- [`hooks.json`](hooks.json): the same for Antigravity, which reads a plugin's hooks from here alone.
- [`skills/`](skills/): one directory per skill, listed by kind under [Skills](#skills), plus `session-page/`, the scripts and rules behind the session page. [`skills/show/mermaid/`](skills/show/mermaid/) and [`skills/show/struktogramm/`](skills/show/struktogramm/) are skills inside a skill: `show` points to them for Mermaid diagrams, validated with Pele, and for Nassi-Shneiderman diagrams; Claude Code does not list them, and each folder imports into claude.ai as it stands.
- [`adapters/`](adapters/): one directory per base harness, holding what mx knows of it, behind the interface `base_harness.py` names.
- [`unfinished/`](unfinished/): the module that keeps unfinished work and state, behind `unfinished` and `mx-state`, for Python and TypeScript, and the checks that cut a run off at every change to the disk; the install runs `unfinished watch` as a service of your systemd user manager, `unfinished-work`.
- [`trials/`](trials/): one file per trial of a change to mx on your own work, which `trials` reads.
- [`assets/`](assets/): the images this README embeds, rendered from [`../docs/figures/`](../docs/figures/).
- [`docs/`](docs/): how the parts work in depth.
- `test_*.py`: checks over every skill and script, run by `make check` in the repo root.

<details>
<summary><b>The commands in <code>bin/</code></b></summary>

- `mx-check`: the tools this machine lacks for mx, and what each is for.
- `tracker`, `board`: the tickets and the page that shows them (`/mx:tracker`).
- `dispatch`: the orchestrator's side of dispatch (`/mx:dispatch`).
- `review`: the reviewers of one code review (`/mx:code-review`).
- `mq`: the merge queue, which lands a merge or a release on a branch, built and checked outside every checkout, one at a time per branch.
- `run-checks`: run a command on a commit on a machine that has what it needs, a GPU say, and get its status and output here.
- `session-page`: the session page of the session that runs it, and the narrator that writes a turn of it.
- `session-message`: give an agent's session a message from outside it, as `job` does when a job ends.
- `trials`: the changes to mx that a coin tries on your work, each with what it asks, how its sides stand and what it can still show; `trials end` ends one on every machine, and `trials check` refuses one that could show nothing.
- `shown`: every page, prototype and build you were shown, with what made and read it, your words on each round, and what became of it; `--by model` compares them.
- `render-lint`, `house-css`, `cold-read`, `browsers`, `blind-test`: lint a rendered page, put the house's fonts and tokens into one, have a model that did not make a page, a document or a source file name what a person would stop at in it, list or kill the browsers a run launched, and render a blind test (`/mx:show`, `/mx:grilling`).
- `glossary-lint`: check a `GLOSSARY.md` (`/mx:domain-modelling`).
- `change-summary`: a cold reader's summary of a diff, for a PR (`/mx:github`).
- `pick-model`: the model, effort and subscription a piece of work goes to, by its kind and what each subscription has left.
- `plan-use`: how much of each subscription a span of time took, from the readings made on this host.
- `model-runs`, `retro`: the log of model runs, and the retro that reads it.
- `job`: run a long command in tmux and be told how it ended.
- `container-hub`: the hub tab. `container-hub --port 8377` serves it at http://127.0.0.1:8377, `container-hub open` hands it a page, and `container-hub act` does on its list of what waits on you what you would press there: put a thing off, skip it, call it done.
- `diffview`: render a diff as one review page.
- `hosts`: the machines that run workers, what each has free, and where the next worker goes, from a list in `~/.config/machines.json`.
- `queue`: the workers that wait to start on any machine, in one order, and what each waits for; a spawn hands its worker to it.
- `unfinished`: the unfinished work of mx's programs, which no crash loses, finished once and only once, and `unfinished show`, which finds a piece of it by any part of its name.
- `mx-state`: what mx's programs have to know from one run to the next, and may not lose in a crash either, in the same database.
- `room`: start a test suite or a build once the machine has room for it, and show what runs heavy there and what comes next.
- `ratings`: rate a folder of files or texts one at a time in the browser.
- `notify`: a desktop notification that stays up while something waits on you, with a button to its tmux session; a card in the top bar where my GNOME extension [`ask-card`](https://github.com/MaxWolf-01/dotfiles/tree/master/desktop/ask-card) runs.
- `sessions`: what this machine's sessions are and do. `sessions id` prints the id mx gave the one it runs in, whose code, its first four signs or a few more, you call it by; `sessions records` finds one on any machine by its id, a name it has or had, or a context's id, and `sessions free` lets a second window go on with it.
- `idle-caches`: keep the prompt cache of a session alive for about four hours after its last turn, so that going on with it does not write its whole context anew, have a session with a large context hand off before its cache then ends, and show what that cost and saved; it needs a timer that runs `idle-caches renew` every five minutes.
- `session-index`: name, tag and search past Claude Code sessions.
- `ccx`, short for `extract-conversation.py`: a Claude Code session's conversation as text, without its tool calls.
- `gh-asset`: upload an image for a GitHub PR or issue.
- `tre`: print a directory tree without what git ignores.

</details>

## How a piece of work goes through

The workflow block of [`base-harness/AGENTS.md`](../base-harness/AGENTS.md), which every session loads and the worker prompt copies, routes each intent, and the skills carry each step; in short:

1. **You state an intent** in a session. It drafts a ticket, and the draft picks the first thing you judge.
2. **The draft picks the route.** An intent with one sensible shape is built and you judge the build. One with rival shapes gets a prototype, or a figure per rival (`/mx:prototype`). One too foggy to brief is grilled: each round delivers the design whole and writes it to the ticket, and glossary terms and ADRs land as it goes (`/mx:grilling`). The pick comes back whenever a build misses or a new question appears.
3. **The ticket is cut** into child tickets, vertical slices with blocking edges, where a child's worker needs little of the others' context (`/mx:tracker`). Work that is one slice stays one ticket.
4. **Dispatch works the tickets** (`/mx:dispatch`): a fresh worker per ticket, serial or in parallel, testing as it goes and closing with a code review in a fresh context.
5. **The landing** brings you the review page, a show of what was built, and only the calls that are yours to make. You accept, amend, redo or reject.
6. **QA is yours.** You drive what landed; your findings become tickets, and a decision you reopen goes back to grilling.

Planning that outgrows one session keeps its artefacts: the open questions leave as child tickets that need you, the next session claims one and grills it, and the ticket grows until its frontier is empty.

<details>
<summary><b>A ticket's life: each status, where it is written, and the command that writes it</b></summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/ticket-life.png">
  <img alt="A ticket's life as five statuses on one rail (proposed, open, claimed, review, done), each drawn with the mark the board gives it, with a key to those marks, threaded through rows of place: a session you sit at, the tracker in the agent repo, its git history, the orchestrator, and the worker hosts. An agent's own filing (tracker new) arrives proposed and waits off the frontier for your triage (/mx:triage), which groups the pile by shared cause and drops, merges or promotes each one (tracker set status=open). What you ask for, and each slice of a cut, is filed open at once (tracker new --status open). The orchestrator reads tracker frontier, claims with dispatch claim and spawns a worker per ticket on a host; dispatch review imports the worker's report and writes review, where the build waits for your ruling. Accept writes done through dispatch review or dispatch accept, which run tracker retire; reject drops the ticket (tracker drop). Dashed tracks lead back: redo and a lost session return the ticket to open, amend resumes the worker into claimed, and a stopped worker resumes with its status unchanged. Nothing moves back from done: a reopened decision is a new ticket that supersedes the old one" src="assets/ticket-life-light.png">
</picture>

</details>

<details>
<summary><b>Grilling across sessions: the ticket, child tickets that need you, and a handoff to a fresh session</b></summary>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/session-boundary.png">
  <img alt="A flow diagram. An idea too foggy to brief enters a grilling round, which delivers the design whole and the frontier's questions on the session page, and carries the hub's moss dot, needs you, until you answer. Each round rewrites the ticket, a file on disk listing its sections and the call marks that say who made each call. When a session ends with the frontier still open, the session shows the hub's two-ring mark, ready to hand off, its handoff committed, and the open questions leave as child tickets that need you, filed open with needs-user, carrying the options and pick as the last round put them. A fresh session picks up the handoff, reads the ticket top-down, claims one child ticket and grills it as a round like any other, and the answer lands on the parent marked (you, &lt;slug&gt;). Once the frontier is empty, the ticket is read whole, then cut into child tickets, the agent's cut with each slice filed open, or built as one slice. A key explains the two hub marks" src="assets/session-boundary-light.png">
</picture>

</details>

<details>
<summary><b>A landing: from the worker's report to your ruling, with the orchestrator's mark on the hub</b></summary>

The worker's last act is its report: its closing comment, the questions only you can answer, and its assumptions, each anchored to the line of code it shaped. The orchestrator reads the diff against the ticket, imports the report into the ticket, renders the review page, and sorts the build's calls into those you already made, those that are the agent's (how it is built), and those yours to make (anything that changes what you asked for). Only the last reach you, each with the smallest artefact that makes it visible. Every landing also comes with one show of what was built, made by a fork of the orchestrating session, unless the diff alone makes the change plain at a glance.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/landing.png">
  <img alt="A sequence diagram with three lifelines: worker, orchestrator, and you. While you are away the worker builds and tests, reviews its own branch, and commits its report; the orchestrator meanwhile shows a sand dot on the hub's rail, idle on a run. When the report arrives, the orchestrator's mark turns to a turning ring, working. It fetches the report, reads the diff against the ticket, files the punts (a punt not fixed now becomes a question on its ticket or a proposed ticket that waits for your triage), imports the report, and sorts the build's calls. In a fragment, the sort takes one of two regions. With nothing yours to make, it merges, marked unseen until you look, and sends you one line; a merge a revert would not undo, or one that changes an ask path, waits for your word first. With calls yours to make, it writes each as a question on its ticket, shows each on the session page with its artefact, and has a fork build the show; its mark becomes a moss dot, needs you. Your ruling turns it back to working, and a second fragment shows the four outcomes: accept, amend, redo, reject. A key explains the three marks" src="assets/landing-light.png">
</picture>

</details>

<details>
<summary><b>A ticket's review page: the diff, with the agent's reasoning on the lines it concerns</b></summary>

Every landed ticket gets one, rendered by `dispatch review` and linked from its row on the board: side-by-side diff, keyboard-driven, comments you leave export as markdown to paste back to the agent that wrote the code. The agent's own notes arrive on the page as `AGENT` blocks, anchored to the lines they explain, including on a file the diff left alone deliberately.

<img alt="A review page: the file tree with an untouched-but-noted file, a side-by-side diff of the importer turning a stub into the parse report, and an inline agent note explaining why rejected lines are reported per line rather than per file" src="assets/review-page.png">

</details>

## Where you come in

- **Grilling**, when an intent is too foggy to brief.
- **Your ruling** on a landing that carries calls you have not made.
- **A look at what landed without you**, in batches, from the board's "landed, not seen" group.
- **QA**, by hand, per landed slice.
- **A triage** of the tickets agents filed on their own reading, when you start one (`/mx:triage`).

Everything else runs while you are away. [`docs/why.md`](docs/why.md) says what is manual, what runs unattended, and why.

## What waits on you

The board and the session page are where you look.

<details>
<summary><b>The board: the tracker as one page</b></summary>

`board`, run from anywhere in the repo, renders every ticket as a row in the group of its state, and everything that waits on you in one group at the top, with its open questions under the row and a copy button on each. A row says what it asks of you, how much of your time it wants and how much it matters, every mark explaining itself on hover, and it opens to the ticket's brief, its questions and its acceptance criteria. A chip hides a whole tree of tickets, a filter narrows the rows, and the column beside them carries a briefing, where things stand and what to pick up next, written by a model that has read the repo, over a preview of the dependency graph that opens full size. An opened ticket also lists the sessions that committed on it, each with the command that resumes it, read off the `Session:` trailer a session's commits carry where a `prepare-commit-msg` hook writes one; a GitHub reference on a row says whether its pull request is open, merged or waiting on changes. It watches the tracker and the open tab re-renders itself, so it stays current while the work is in flight. Screenshots of a demo tracker, rebuilt by [`docs/figures/board-fixture/build.py`](../docs/figures/board-fixture/build.py).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/board-overview.png">
  <img alt="The board: the needs-me group at the top, holding two builds to rule on (a test fix, and a whole tree at its close-out with its four child tickets folded under it and a child's question carried up), a prototype and a ticket you work through together, and a slice stopped on a question, each open question under its row with a copy button beside it, and each row carrying what it asks of you, your time on it and its priority; the frontier and the claimed work below, a parent ticket with its merged child folded under it; beside the rows a briefing written on this tracker, saying where things stand and naming three picks with a reason each and that all three can run at once, over a preview of the whole tracker's dependency graph across two trees" src="assets/board-overview-light.png">
</picture>

One tree of tickets, the rest hidden by their chips; a ticket opened to its question, the sessions that worked on it, its artefacts and its criteria, and the tree's graph beside the rows:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/board-feature.png">
  <img alt="One tree on the board, the other tree and the standalone tickets hidden by their chips: a prototype in the needs-me group opened to its question with its detail, the two sessions that committed on it each with a button copying the command that resumes it, its show directory with a runnable script and a button copying the command that runs it, and its acceptance criteria as a checklist; below it a slice stopped on a question, the frontier, the claimed work, a blocked slice, and the proposed group, holding a ticket an agent filed that waits off the frontier for a triage, and the tree's dependency graph beside the rows with the opened ticket marked" src="assets/board-feature-light.png">
</picture>

</details>

<details>
<summary><b>The session page, in the hub tab</b></summary>

Every session you sit at answers on its session page, which [docs/why.md](docs/why.md) describes under "A session answers on its page". The [container hub](bin/container-hub), a local server, gathers every session's pages in one browser tab: a rail with one unit per session, its state and the headline of its newest turn, and the selected session's page in a sidebar, with the pages its turns opened in panes beside it, figures and shows on one side, review pages on the other. The box under the session page types into that session's terminal. A session that judges a fresh context worth it, or whose context has grown past the last mark, writes a handoff it goes on from, and the hub then puts a fresh context in its place, on the same page and under the same name; from any other handoff the box does that on a press, in another program, model or effort where you pick one. A screenshot of fictional sessions, rebuilt by [`docs/figures/hub-fixture/build.py`](../docs/figures/hub-fixture/build.py).

<img alt="The hub tab, dark. On the left, a rail of five orchestrator sessions on a small ledger app, each with its state mark, its newest turn as a status line and its context use: one blocked on a permission prompt (red), the selected one waiting on a question and ready to hand off (two rings), one with two new pages, one idle while its dispatched workers run, one at work. In the middle, the selected session's page: a bar naming its repo, session id and short name beside its context use; an open question at its top, whether a shared link carries the saved view or a snapshot of its rows, with two options and the agent's pick, and the turn that asked it below; at the turns' edge their scroll bar, with a mark on the turn the user asked something in and, at its foot, the control that goes on to the turns of the context before; beside them the two questions they asked, one answered and one not, and what the turns link; under the page, a box that answers the session, jumps to its terminal or hands it off from its committed handoff. On the right, two panes: the figure comparing the two answers, and the review page of the slice that landed, with the agent's notes on the diff" src="assets/hub.png">

</details>

## Where a project's artefacts live

| Object            | Location                             | Lifecycle                                                             | Content                                                                                                                                                             |
| ----------------- | ------------------------------------ | --------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Glossary          | `GLOSSARY.md` (repo root)             | durable, edited in place                                              | domain terminology, opinionated, with avoid-lists                                                                                                                   |
| ADR               | `decisions/NNNN-slug.md`             | durable, append-only                                                  | one hard-to-reverse decision and why                                                                                                                                |
| Ticket            | `agent/tickets/<slug>.md`            | `proposed` when an agent filed it, waiting off the frontier for your triage; retired once its tree is finished | one piece of work: its brief, blocking edges and acceptance criteria, plus whatever design it holds. `parent:` makes it the child of another, and a worker reads it with every ancestor |
| Board             | `agent/board.html`                   | gitignored, re-rendered on every tracker change                       | the whole tracker as one page: the needs-me group with its questions, the trees, dependency graphs, frontier, the briefing, review-page links       |
| Research          | `agent/research/NN-slug.md`          | committed; retired with the tickets citing it                         | detail too long for the ticket that asked, cited                                                                                                                    |
| Prototype         | `agent/prototypes/<slug>/`           | committed; retired with the work it served                            | code that answered a design question + `ANSWER.md`                                                                                                                  |
| Show              | `agent/show/<slug>/`, `show/` in the session's directory (`session-page`) | committed with the round or the landing that made it, a session's into `agent/sessions/<id>/show/` as it ends; a ticket's retired with it | an explanation carried by an artefact                                                                                                                               |
| Handoff           | `agent/handoffs/YYYY-MM-DD-slug.md`  | committed; retired by the session that picks it up                    | a session's context compacted for a fresh one to start from                                                                                                                                                                      |
| Retro             | `agent/retro/`                       | durable; rewritten whole by every retro run                           | the tracker's living report, over every repo it plans, and the page built from it |

`/mx:tracker` defines the file conventions (status, blocked-by, frontier, claiming, the board); the tracker lives in the agent repo, which is a git repo of its own at the project's `agent/`.

## Skills

### Knowledge

A `SKILL.md` that holds in any chat, with no tickets, session page or dispatch.

| Skill | What it is for |
| --- | --- |
| [`/mx:attack-the-premise`](skills/attack-the-premise/SKILL.md) | question the premise two failed attempts shared, before a third |
| [`/mx:benchmark-checklist`](skills/benchmark-checklist/SKILL.md) | vet a perf measurement before reporting or acting on it |
| [`/mx:bloat-audit`](skills/bloat-audit/SKILL.md) | whole-repo over-engineering audit: what to delete, simplify or replace |
| [`/mx:changelog`](skills/changelog/SKILL.md) | update CHANGELOG.md with what changed since the last release |
| [`/mx:cli`](skills/cli/SKILL.md) | command lines agents and programs drive, in any language |
| [`/mx:codebase-design`](skills/codebase-design/SKILL.md) | the deep-module vocabulary: interfaces, seams, depth |
| [`/mx:dependabot-triage`](skills/dependabot-triage/SKILL.md) | Dependabot alerts: real impact or noise |
| [`/mx:diagnosing-bugs`](skills/diagnosing-bugs/SKILL.md) | the diagnosis loop for hard bugs and regressions |
| [`/mx:domain-modelling`](skills/domain-modelling/SKILL.md) | the glossary and ADRs: a project's domain language and its hard-to-reverse decisions |
| [`/mx:gh-stack`](skills/gh-stack/SKILL.md) | stacked PRs with `gh stack` |
| [`/mx:github`](skills/github/SKILL.md) | issues and PRs written under your name |
| [`/mx:ml`](skills/ml/SKILL.md) | ML project conventions: experiments, tracking, tensor code |
| [`/mx:prototype`](skills/prototype/SKILL.md) | throwaway code when shapes are rivals or one has to be driven to be judged |
| [`/mx:recap`](skills/recap/SKILL.md) | where the work stands: findings, decisions, open questions |
| [`/mx:research`](skills/research/SKILL.md) | primary-source investigation of a question a decision waits on |
| [`/mx:session-name`](skills/session-name/SKILL.md) | a `/rename` for the session |
| [`/mx:sharpen`](skills/sharpen/SKILL.md) | aim the work at what the best expert would do |
| [`show/house-style`](skills/show/house-style/SKILL.md) | the house style: the look of your own pages, tools and figures, and how they behave, each rule shown broken beside kept in [`docs/how-a-ui-behaves.html`](../docs/how-a-ui-behaves.html); reached from `/mx:show`, not invoked by name |
| [`show/mermaid`](skills/show/mermaid/SKILL.md) | Mermaid diagrams, validated with Pele before they go anywhere; reached from `/mx:show`, not invoked by name |
| [`show/struktogramm`](skills/show/struktogramm/SKILL.md) | a procedure drawn as a Nassi-Shneiderman diagram; reached from `/mx:show`, not invoked by name |
| [`/mx:testing`](skills/testing/SKILL.md) | what makes a test worth keeping, and the fast suite against the full-path checks |
| [`/mx:to-questionnaire`](skills/to-questionnaire/SKILL.md) | turn a decision someone else must answer into a questionnaire |
| [`/mx:unslop`](skills/unslop/SKILL.md) | the writing-for-humans pass over a file, a diff or a message |
| [`/mx:verify`](skills/verify/SKILL.md) | make a change fully verifiable |
| [`/mx:wait-what`](skills/wait-what/SKILL.md) | that did not land; re-pitch it in plain language |
| [`/mx:walkthrough`](skills/walkthrough/SKILL.md) | take the user through steps only they can do, one at a time in the chat |
| [`/mx:writing-for-agents`](skills/writing-for-agents/SKILL.md) | writing documents agents read: skills, AGENTS.md, tickets |
| [`/mx:writing-for-humans`](skills/writing-for-humans/SKILL.md) | writing artifact text read cold: docs, comments, UI copy, commits |

### Both

Knowledge in `SKILL.md`, and in `WORKFLOW.md` beside it what is particular to that skill in the workflow, which the workflow block of `base-harness/AGENTS.md` tells every session to read with it.

| Skill | What it is for |
| --- | --- |
| [`/mx:grilling`](skills/grilling/SKILL.md) | sharpen a plan by interview, round by round; in the workflow the design lands in a ticket |
| [`/mx:improve-codebase-architecture`](skills/improve-codebase-architecture/SKILL.md) | scan for deepening opportunities; in the workflow they go into the living report |
| [`/mx:project-setup`](skills/project-setup/SKILL.md) | a project's foundations; in the workflow also its agent repo and the tracker's hooks |
| [`/mx:show`](skills/show/SKILL.md) | show, don't tell: a figure, a diagram, a demo, an explainer page, and the look of your own pages and tools; in the workflow, a landing's show |

### Workflow

The workflow's own machinery.

| Skill | What it is for |
| --- | --- |
| [`/mx:tracker`](skills/tracker/SKILL.md) | the ticket tree: filing, claiming, ruling, retiring, and the board |
| [`/mx:dispatch`](skills/dispatch/SKILL.md) | work a ticket and its children: one orchestrator, a fresh worker per ticket |
| [`/mx:code-review`](skills/code-review/SKILL.md) | a review of a branch by reviewers in fresh context |
| [`/mx:review-pr`](skills/review-pr/SKILL.md) | code-review driven against a GitHub PR |
| [`/mx:triage`](skills/triage/SKILL.md) | the proposed tickets grouped by cause, and only the design calls put to you |
| [`/mx:retro`](skills/retro/SKILL.md) | the repo's living report, kept by a retro that runs once its repos have taken enough merges |
| [`/mx:handoff`](skills/handoff/SKILL.md) | compact a session's context into a file a fresh one starts from |
| [`/mx:pickup`](skills/pickup/SKILL.md) | start a session from a handoff; what you raised in the one before and nobody took up becomes a ticket |
| [`/mx:wrap`](skills/wrap/SKILL.md) | close a session |
| [`/mx:codex`](skills/codex/SKILL.md) | a second opinion from a different model family |
| [`/mx:model-runs`](skills/model-runs/SKILL.md) | the log of every unattended model run the workflow starts |

`/mx:writing-for-agents`'s `SKILL-MECHANICS.md` holds the convention and its test.

---

**Local development:**

```bash
claude --plugin-dir /path/to/mx
```

The session loads that directory in place of the installed plugin.
