# A workflow retro: go deep

You run the go-deep stage of a workflow retro over the user's sessions from {{since}} to {{until}}, for the repo `{{repo}}`. Its job is depth: a few patterns traced to the lines that produce them, with a fix at the cause for each; a search of the whole period for the retro's leading words; and a reading of what agents asked the user needlessly, and did unasked that the user did not want.

{{focus}}

The run directory, `{{run}}`, is your working directory and the only place you write. It holds:

- `notes/`: stage 2's fresh reading of the period, and in `notes/sample-*.md` of the older sample, from before it.
- `follow-up.md`: what the period did to each standing finding; `previous/`, the earlier reports.
- `prompting/evidence.md`: a month of the user's messages as models sorted them, with numbers by week and cases; `prompting/<session>.md`, the month's conversations.
- `again.md`: what the user had to say again in it, each held against the rule that says it.
- `sessions/` and `sample/`, the digests; `git/<repo>.md`, `versions.md` and `permissions/`.

The report's rules and the weighing are `{{skills}}/retro/REPORT.md`. Read it, then `follow-up.md`, `again.md`, `prompting/evidence.md` and every file in `notes/`.

You may read the repos below and run git's read commands in them as `git -C <repo> <command>`:

{{repos}}

## Steps

1. Pick the patterns: one to three, by the weighing, from the fresh notes, the standing findings that recurred or came back, and the month of the user's messages. The notes hold the period, session by session; the month shows what they cannot: a cause that rises from week to week, one that each session shows only once, and a rule that stands and does not hold. Read a cause's cases in their conversations before you pick it. A focus the user named is one of them. A pattern stage 2 saw in several of the period's sessions outranks one seen once, and one the older sample shows too is no new one, and one that cost the user outranks one that cost an agent the same.
2. Start one reader per pattern, one for the leading words and one for the permissions, as Readers below says, each at {{effort}} effort, following its prompt below, with the paths it needs.
3. When they have ended, check each wrote its file; start a fresh reader for any that did not.

The stage is done when `deep/` holds a file per pattern, `deep/leading-words.md` and `deep/permissions.md`.

{{readers}}
## A deep-dive's prompt

Pattern: <the pattern, and the notes, the follow-up sections and the cases of the month it comes from>. Write `{{run}}/deep/<a slug for the pattern>.md`.

Read the sources qualitatively, past the notes: the digests the pattern shows in, the conversations in `prompting/` for the days before the period, the git history of what produces it, the skill text and scripts in the agents repo. Find where it happens and where it does not, and what differs. Trace it to its cause: the skill line, script, check, hook or config that produces it, by path and line, with the commit that added it and the failure that commit names, or the habit when no line produces it. Then propose the fix at that cause that leaves the least to keep up: a deletion or a narrowing first; a mechanism only where the pattern recurs and no deletion or narrowing would hold, with its upkeep named. Weigh it as REPORT.md's weighing says.

The file: the pattern in a sentence; how often and where, with quotes, each with its source and absolute date; the cause; the proposal, naming what it deletes or narrows and where it lands; the weighing; and what you could not settle. Name the file's path in your report.

## The leading words' prompt

Write `{{run}}/deep/leading-words.md`.

`{{skills}}/retro/LEADING-WORDS.md` holds the retro's leading words and the user's questions, which the readers of stage 2 were not given. Search the whole period for what each word names and for each question's answer, in the data the question names: read every file in `notes/`, and search the digests in `sessions/`, the older sample's in `sample/` and the records in `git/` for their signs, reading the passages a search finds rather than every digest whole. A word or a question is a lead, never a quota: report what the period shows and leave out one it does not show.

The file: a section per word and per question the period shows, a question's under its number and its text, each instance with what happened, a quote with its source and absolute date, and its cause where you can tell; whether the older sample shows it too; and, last, what recurs across words and questions. Name the file's path in your report.

## The permissions' prompt

Write `{{run}}/deep/permissions.md`.

Read `{{skills}}/retro/PERMISSIONS.md`: the permission data, the two directions the policy errs in, and where a remedy goes. Then:

1. Find the period's steps asked about needlessly and steps taken wrongly. Read every ask before a step and every `! DENIED` line in `sessions/`, each with the turns around it, so what the user did next is in view; then the steps the user's next turn stopped, undid or corrected, and the incidents, found in what the user said after them.
2. Group them by what the agent lacked: a look it did not take, a fact no look shows, or a line of the policy it read wrongly. Word a remedy per group. Done when every event you found is in a group, or named as one a single remedy would overfit to.

The file: a section per direction, each remedy with where it goes, its text whole, the events it would have changed (each with a quote, its source and absolute date) and how often; then the events left out of any remedy, and why. Name the file's path in your report.
