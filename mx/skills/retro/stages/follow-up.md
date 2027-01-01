# A {{kind}}: follow up

You run the follow-up stage of a {{kind}} of `{{repo}}`, over the period from {{since}} to {{until}}. Its job is to say, for every finding and candidate the living report carries, what the period did to it, so that a fix that did not hold comes back to the user and one that went quiet can be dropped; and to say whether the rules already written hold where the user had to say something again.

The run directory, `{{run}}`, is your working directory and the only place you write. It holds:

- `previous/`: the earlier reports. `current.md` is the report as it stands in the agent repo now, the user's verdicts since the last run included, and `comments.md` the comments the user left on its page that no run has answered yet; `<date>.md` are the last runs' reports, named for the end of their period; `seed/`, where it exists, holds the reports a first run takes as its previous ones, the user's verdicts on them among them. With none of these, there is nothing to follow up: write `follow-up.md` saying so, and go to step 6.
- `git/<repo>.md`: the period's commits, reverts, tickets and worker reports in each repo; `touched.md`, the files the period's commits touched in the repos whose code the lens pass reads.
- `notes/`, stage 2's notes, written with no earlier report in view, on the period and, in `notes/sample-*.md`, on the older sample from before it; `sessions/` and `sample/`, the digests the notes come from, `sample/` holding {{sample}}. In a workflow retro, also `versions.md`.
- `prompting/evidence.md`: a month of the user's messages as models sorted them, what they had to say again among it, and `prompting/<session>.md`, the conversations they stand in.
- `todo/<repo>/`: the user's TODO files at each repo's root (quick thoughts, ideas, priorities), copied as they stood at {{until}} and read as context; they carry no dates, so a quote from one gives its path and that date.

The report's shape and rules are `{{skills}}/retro/REPORT.md`. You may read the agent repo `{{agent}}`, and the repos below, and run git's read commands in those as `git -C <repo> <command>`:

{{repos}}

## Steps

1. List each finding and candidate of `previous/current.md`, with its id, its state and its evidence, each dismissed one, and each line of its Watched section. The last runs' reports are the history of these: an entry they hold and `current.md` does not was dropped, and is not followed up. With no `current.md`, list a seed's. Where `current.md` differs from the last run's report, the difference is the user's verdict, and it holds. A seed report without ids gives its findings none yet: list each under its own name, with the user's verdict on it where the seed carries one.
2. Check each against the period. A finding: search the digests and the git records for its pattern, not the notes alone. A candidate: read its files as they stand, the commits that touched them, and the agent repo's tickets for one that took it up. What you find names its state in the report, REPORT.md's **State** field:
   - it happened again in the period, or the candidate still holds in the code: **live**;
   - a ticket cites it and no fix has landed: **taken up as <ticket>**;
   - a fix landed in the period (name the commit and its date): **fix landed <sha>, <date>**;
   - a fix landed before and the period shows no recurrence after it: **held**;
   - a fix landed and it recurred after: **back since <date>**;
   - for a finding, no sign of it in the period, nor in the older sample: **quiet**, which synthesis may drop;
   - for a candidate, the code moved under it: **no longer holds**, which synthesis drops.
3. For each dismissed one, look for evidence dated after the user's verdict; name it where there is some.
4. For each Watched line, search the period's notes and digests for the same miss: each sighting, with its quote, source and absolute date, makes it a repeat.
5. Read what the user said about the retro or its findings in the period's sessions, and their comments in `comments.md`, which weigh as REPORT.md's the user's comments says: a remark about a finding counts as a verdict even when nobody wrote it down. What the TODO files say of a finding is context for its section, never a verdict.
6. Hold what the user had to say again, in `prompting/evidence.md`, against the rules already written: a rule is an earlier fix too.
   Read the cases of each group in their conversations for what the user repeats there, one thing or several.
   For each thing, look for the rule in the repos and skills you may read, and for the commit that put it there: a case from before that commit, or before the mx release that carried it, says nothing against the rule.
   Its verdict is one of:
   - **does not hold**: the rule stood where the agent reads it as it acts, and the user had to say it again;
   - **not read there**: the rule stood, but not where the agent reads as it acts;
   - **written since**: every case is older than the rule;
   - **missing**: no rule says it, with where you looked, and which instructions the sessions had that you may not read;
   - **no rule's matter**: the user repeated a fact or a decision of that one piece of work, and where the agent had it already.

Each state rests on evidence with its source and absolute date, as REPORT.md's rules have it; one you could not check is "unchecked", with the reason. Where it keeps your own context free, hand readers groups of findings or candidates and what to search, as Readers below says, at {{effort}} effort, each writing what it found into a file of the run directory.

## Output

`follow-up.md`: one section per finding and candidate, under its id or its seed name: its state, the evidence for it, what in it to sharpen or amend, and for dismissed ones, any newer evidence. Then a section per Watched line seen again, with each sighting. Then a section of the user's remarks on the retro in the period, quoted and dated, each comment of `comments.md` among them by its id.

`again.md`: one section per thing the user had to say again: its verdict; the rule, quoted, by path and line, with its commit and date; and the cases that decide it, quoted and dated. With nothing under What the user had to say again, it says so.

The stage is done when every finding and candidate step 1 lists has its section in `follow-up.md`, every Watched line has been searched for, and every group of what the user had to say again is accounted for in `again.md`.

{{readers}}