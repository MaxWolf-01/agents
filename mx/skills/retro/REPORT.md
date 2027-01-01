# The living report

One report per tracker, `retro/report.md` in its agent repo, over every repo the tracker plans, rewritten whole by every run. The user reads its page, `retro/report.html`, which `report_page.py` builds from it at each run's commit, and comments on its entries there. Sessions write the user's verdicts into it between runs.

## Rules

- **Every finding quotes its evidence**: the session (its id's first 8 characters), the commit (its short sha) or the report it comes from, with an absolute date, `2026-10-07`. Never "last week", never a session's offset.
- **Every proposal names what it deletes or narrows.** One that adds a mechanism also names the recurrence behind it and what keeping it costs.
- **An id lives as long as its finding**: `F<n>` for a finding, `A<n>` for a candidate, of any code lens. A finding keeps the id it was raised with; a new one takes the next number after the highest the `ids:` line records, and an id is never given twice, a dropped one included.
- **Each run rewrites the report as a living document**: it deletes, merges, reframes and reprioritizes entries freely, and folds several into one where it sees a bigger problem behind them, so the report holds what is worth the user's attention now. Deleting needs no reason in the report. An entry the user commented on or ruled on stays until a committed report holds the run's answer to it. What the user took up, commented on or passed over across runs is a signal, a noisy one, in the sessions the run already reads.
- **Findings and candidates number at most fifty**, whatever their lens and State, prompting findings among them; every other section is outside the count. At the limit, an entry enters only in place of a weaker one, dropped or merged into another, so a report the user leaves alone converges on its strongest entries, each deepened by every run that rechecked it. The run fails a report over the limit.
- **An entry dropped is forgotten**: a run follows up the entries of the report as it stands, and the earlier reports it reads are their history. A dropped one comes back only as a new entry, on the evidence of the period, and competes for its place like any other.
- **The three surest entries come with a prepared diff**: of the entries whose suggestion changes files of a repo the run reads, those with the strongest evidence and the surest fix carry the change as a patch the user can apply, `retro/diffs/<id>.patch`, named in their Artefacts. Each run prepares its own and replaces the last run's.
- **A dismissal holds**: a finding or candidate the user dismissed stays under Dismissed, with their verdict and its date, and returns only on evidence dated after their verdict, which it names.
- **The report proposes; it changes no ticket, and files only what the user took up in a comment.** What the user rules on a finding in a session becomes tickets there.

## The user's verdicts

A session that hears the user rule on a finding or candidate writes the verdict into the report, quoting them with the date, and commits it in the agent repo's main checkout, where runs read it, with `git commit -- retro/report.md`, which commits that file alone and leaves whatever else is staged there. Leave the page; the next run rebuilds it.

Just before that commit, look for a run in flight, `pgrep -af '[r]etro_run'`: it read the report when it began, and leaves its own uncommitted when the report changes under it. While one runs, hold the verdicts until it ends, then write them into the report as it then stands.

- **Dismissed**: the finding or candidate leaves Findings and candidates for a line under Dismissed.
- **Amended**: the finding is rewritten as they said, and its History gains `amended by the user <date>: "<their words>"`.
- **Taken up**: its State becomes `taken up as <ticket>`, and its History gains `taken up as <ticket> <date>`, one entry per ticket filed.
- **A candidate the report lacks**, from a session's own architecture scan, enters it under the next id, with its verdict where the user ruled on it: `A<n+1>` for the `ids:` line's `A<n>`. The session raises the `ids:` line to that id.

A verdict's commit carries no `Retro-until:` trailer: that trailer marks a run's commit, and the next run's period starts where the last such commit's ended.

## The user's comments

The page saves each comment the user types on an entry beside it, in `retro/report.html.state.json`, each under an id `C<n>`; a run commits that file with the report. A run reads the comments it has not answered, deleted ones left out, in `previous/comments.md`.

- **A comment weighs as a message of the user's in a session**: context for its entry, unless it clearly rules ("dismiss this", "take this up"). Between a comment and the user's words in a session, the newer counts.
- **A ruling in a comment is a verdict**, written as the user's verdicts above say, quoting the comment with its id and date.
- **A comment that takes an entry up is filed by the run that read it**: "definitely fix this please" takes the entry up; "sounds in the right direction but not concrete enough" is context, and files nothing. The run writes the ticket into `take-ups.json`, its brief and acceptance criteria drawn from the entry, and gives the entry the State `taken up as <ticket>`; at its commit it files each ticket `open`, since the user's comment is the ruling, its brief opening on the entry, the report and that comment, then tells the hypervisor, which delegates it to an orchestrator. An entry an earlier report left `to take up, C<n>` is filed the same way.
- **Every comment a run read is answered** in its entry's History: `answered C<n> <date>: <what the run did with it>`, or, for an entry no longer in the report, in a line of the run's changes, which its commit's body carries. Once a committed version of the report holds that line, the comment is closed, whatever later versions keep of it. An entry carrying a comment not yet answered is not dropped.

## The weighing

It orders the findings and candidates, together in one list, and decides what a run reports, loosely, on four things together:

1. **What the friction costs**: time and energy, the user's first.
2. **What preventing it costs to keep**: code, prose and workflow machinery carry upkeep for as long as they live; a one-time cost amortizes.
3. **How often it happens**, and is expected to.
4. **How robust the available fix is**: whether it simplifies or adds, and whether mechanism can fix it at all, or a better model or the harness's makers will fix the quirk first.

Deletions and narrowings come first. A defect class that recurs gets the shape of the code that would make it impossible to write, where one would, and otherwise the check a tool could make, weighed like any other fix. A correction of a fact, an agent lacking what the user had to tell it, enters as a finding once its class recurs; seen once, it goes under Watched. A pattern rooted in the model's own habit, with no line to delete, is reported as that, with what was tried. A count backs a finding and is never a number a later run tries to move.

A candidate is weighed the same way. The user's cost includes the long-term cost of a codebase that is hard to change: an investment in architecture, infrastructure, CI speed, security or automation that keeps change cheap lowers it, weighed against its upfront cost in grilling, research, prototypes and iterations, and tweaking config, workflow or harness without return raises it. Commit counts and call sites are evidence of that cost, not its measure.

### What is already written

Before a finding or candidate enters the report, look in the repos and skills the run can read for guidance that already covers its case: a skill, an `AGENTS.md` or `CLAUDE.md`, a doc or a rule the agent reads. What is there decides:

- **Guidance that covers the case clearly, where the agent reads it as it acts**, makes it an execution problem. Seen once, it proposes nothing, and goes under Watched as one line. Once it recurs (a Watched line seen again, or the same miss in two sessions), or once it costs the user significant time, attention or tokens, it is a finding, and its proposal moves the guidance up a rung of the agents repo's `PRINCIPLES.md` #1, as high as will hold: the code shaped so the mistake cannot be written; then a lint, type, test or script that goes red on it; then a line of a reviewer's checklist. The written line is retired once the mechanism covers it.
- **Guidance that covers it where the agent does not read it as it acts** (buried in a long file, under a heading about something else, behind a pointer that does not fire) gets a placement fix: the proposal moves the guidance to where the agent acts, leaving one copy.
- **A skill the model invokes itself that held the guidance and did not fire** in the sessions gets a proposal to tune its description, the trigger that decides when it fires.

## Shape, in this order

A repo retro's report has no Versions.

```markdown
# <Workflow retro | Repo retro>: <the project>

Run <date of the period's end>, over <start> to <end>. ids: F<highest>, A<highest>

## Top recommendation

The one proposal to act on first, and why it wins the weighing.

## Findings and candidates

Every finding and candidate, in the order of the weighing, each its own `###` entry. A finding:

### F<n> <what goes wrong, in plain words, read in one glance>

**Problem**: what goes wrong, for whom, how often, and what it costs the user, in two to four sentences.

**Suggestion**: what to do about it, and what that deletes or narrows; numbered where it is several steps, in the order to take them.

**Non-goals**: what the suggestion deliberately leaves alone.

**Alternatives**: each other way to fix it worth naming, and why it lost.

**Costs**: what the suggestion costs to build and to keep, and what it gives up.

#### Evidence and references

- **Lens**: user | agents | mechanism | prompting
- **Area**: what it is about, a repo or the part of one, in a word or two (`dispatch`, `jarvis`, `hub`)
- **State**: live | taken up as <ticket> | fix landed <sha>, <date> | held | back since <date>
- **Evidence**: two or three quotes, each `"<verbatim>"` (<source>, <date>)
- **Cause**: what produces it, by path and line where it is a file (`mx/skills/dispatch/SKILL.md:42`), or the habit
- **Where it lands**: each step of the suggestion by path and line (a deletion, a check, a line of the reviewer's baseline, a skill line, a tool)
- **Weighing**: cost of the friction, how often, how robust the fix is
- **History**: first seen <date>; held in the runs of <dates>; taken up as <ticket> <date>; landed <sha> <date>; held or back; answered C<n> <date>: <what the run did with it>
- **Artefacts**, where one exists: each by its path from the agent repo's root (`show/<slug>/before-after.svg`); the page shows an image or a page in the entry's sheet and links anything else

A candidate, what the lens pass proposes for the code, of any code lens, is `### A<n> <the change it proposes>`, with the same five parts above its Evidence and references, which hold:

- **Code lens**: the section of `stages/lens-pass.md`'s The code lenses it came from
- **Area**, **State**, **Evidence**, **Where it lands**, **Weighing** and **History**, as a finding's
- **Files**: the code the problem is in, by path and line
- an architecture candidate's fields from `/mx:improve-codebase-architecture` beyond the five parts above (benefits, invariant, dependency category, strength, impact, ADR conflict, related candidates)
- **Pointed at by**: the commits, proposed tickets, friction or corrections of the user's that pointed the pass at it, each with its date

## Proposed tickets

The repo's proposed tickets, as `proposed.md` names them, grouped by the cause they share. Each group: its slugs, the cause in a sentence, and the finding or candidate it is (`F<n>`, `A<n>`), or "no finding". A ticket that shares its cause with no other stays out.

## Tests probed

What this run's mutations and property hunt found (`lens-pass/tests.md`), whole each run.
A line per module mutated: `- <path>: <n> of <m> mutations survived; <what they would let break, in a few words>` with the candidate that would pin them, or why none is worth pinning.
A line per property broken, with its candidate.
A line per repo, or test files of one, whose tests could not be run, with why.

## Watched

Each execution problem, and each correction of a fact, seen once, as one line: `- <what the agent missed>: <the guidance that covers it, by path, or the fact it lacked>. "<verbatim>" (<source>, <date>)`. A run that sees one again makes it a finding, weighed as a repeat, both sightings its evidence. A line no run has seen again in the eight weeks after its date leaves.

## Versions

A few lines on what changed with the mx releases, Claude Code versions and models in the period, stated as differences that came with them, never as their causes.

## Dismissed

Each finding or candidate the user dismissed: id, title, a candidate's code lens, their verdict quoted with its date.
```

A dropped finding leaves the report: the line in its run's changes that drops it is its last mention, and the `ids:` line keeps its number from being given again.

## A prompting finding

A finding of the lens prompting shows the user one of their own ways of putting things, a strength as much as a cost, and stands first among the findings, under the page's part on a month of their messages. A report holds four at most. It is a contrast from the user's own messages, in this shape:

```markdown
### F<n> <what makes the difference, in plain words>

**Took longer**

> <the user's words, verbatim>

What came of it, in a sentence or two.

**Went straight**

> <the user's words, verbatim>

What came of it.

**Suggestion**: what to do with it: how the agents change, or what the user can word another way.

**How sure**: sure | likely | a guess, and on how many cases; where no replay could judge it, that this is a reading of the sessions.

**Against it**: the strongest reason it may be wrong.

#### Evidence and references

- **Lens**: prompting
- **Area**: how you prompt
- **State**: as a finding's
- **Evidence**:
  - "<verbatim>" (<session, 8 characters>, <YYYY-MM-DD>)
- **Replay**: R<n>, <x of y as typed, x of y the other way> | a reading, <why no first reply can judge it>
- **History**: as a finding's
```

Every quote has a line of its own under Evidence, the session's own words on that day, and whatever stands in quotation marks or as a quote above it, the title included, is part of one of those lines. The run checks each against the month's conversations.
It leaves the report once its cases are older than that month, and is not followed over time: whether it was worth showing is the user's reaction to it, never how often the pattern shows.

## The top of an entry

The parts above an entry's Evidence and references are what the user reads to rule on it, and they may read no further, so they are written for a reader who was not there: the problem first, short sentences, plain words, a concrete case where an abstract rule would leave them guessing, the voice `../domain-modelling/ADR-FORMAT.md` sets for an ADR.
It names things by what they are: a path, a line, a session id, a sha or a ticket slug is a reference, and stands below.
Another entry is named by what it is, its id in brackets after (the merge queue, A139).
A part with nothing to say is left out, and the whole of the top, title included, fits in about 300 words.

## The run's changes

What changed since the report's previous committed version, entry by entry by id, the page derives from git history; its why is the run's to write, in the body of the commit that lands the report, written for the agents who explain it on demand. One line per finding or candidate added, sharpened, amended, dropped or whose state moved, its id first, then what changed and why; and one per comment the run read, its id first, saying whether it read it as a ruling or as context and why, the answer to one whose entry left the report among them.
