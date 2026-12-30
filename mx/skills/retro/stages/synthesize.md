# A {{kind}}: synthesize

You run the last stage of a {{kind}} of `{{repo}}`, over the period from {{since}} to {{until}}. Its job is the living report: rewritten whole from the earlier reports and this run's stages, so that the newest report already holds what the earlier runs found, and the run's commit says why each entry changed.

{{focus}}

The run directory, `{{run}}`, is your working directory and the only place you write. Read, in full:

- `{{skills}}/retro/REPORT.md`, the report's shape, its rules and the weighing;
- `previous/`: `current.md`, the report as it stands now with the user's verdicts since the last run; `comments.md`, the user's comments on its page that no run has answered yet; `<date>.md`, the last runs' reports; `seed/`, where it exists, the reports a first run takes as its previous ones, with the user's verdicts on them;
- `follow-up.md`, what the period did to each standing finding, candidate and Watched line; `lens-pass/`, the candidates of every code lens; `proposed.md`;
- `prompting/patterns.md`, how the user prompts: the patterns that stand, what a tool could settle, and what was struck out; `prompting/evidence.md`, a month of their messages as models sorted them, with numbers by week, the sorting's agreement and cases; `again.md`, what the user had to say again in it, each held against the rule that says it;
- `notes/`, stage 2's fresh reading of the period, the user's corrections with their causes among it, and in `notes/sample-*.md` of the older sample, from before it;
- `todo/<repo>/`, the user's TODO files at each repo's root (quick thoughts, ideas, priorities), copied as they stood at {{until}} and read as context; they carry no dates, so a quote from one gives its path and that date. A finding or candidate an item there already names quotes it as the user's note;
- in a workflow retro, also `deep/`, the deep-dives, the leading words' search (`leading-words.md`) and the permissions' reading (`permissions.md`); and `versions.md`.

`git/`, and the digests in `sessions/` and `sample/`, are there to check a quote against.

You may read the agent repo `{{agent}}`, and the repos below, and run git's read commands in those as `git -C <repo> <command>`:

{{repos}}

## Steps

1. Write `report.md` whole, in REPORT.md's shape for a {{kind}}. A standing finding or candidate keeps its id and gains this run's evidence: sharpened where the period confirms it, amended where it shows it was wrong, dropped where it went quiet, no longer holds or is no longer worth the user's attention, and merged or reframed as REPORT.md's rule on the living document says. A new one takes the next id. A verdict of the user's in `current.md` holds over the runs' reports, and a dismissed one stays dismissed unless `follow-up.md` names evidence newer than that verdict. Each comment in `comments.md` is weighed and answered as REPORT.md's the user's comments says. A seed's findings that the user ruled out of scope go under Dismissed with the user's words; those the user called real get ids. A seed's ids are its own report's: each finding or candidate of it that this report keeps takes this report's next id, its History naming the one it had there.
   - Every entry takes REPORT.md's shape, a standing one written in an older shape and a new candidate as the lens pass wrote it included: its top written in plain words from its old fields, the paths, lines and quotes moved below into its Evidence and references, nothing of its evidence lost.
   - The findings: the report holds what recurs or costs much, so friction from the fresh notes seen once and at low cost stays out. An execution problem or a correction of a fact seen once goes under Watched, and a Watched line `follow-up.md` saw again becomes a finding, weighed as a repeat. In a workflow retro, an answer `deep/leading-words.md` gives to a question LEADING-WORDS.md asks once goes into the report as a finding whatever the weighing, of its own under that question, so later runs find it there.
   - The prompting findings are the patterns that stand in `prompting/patterns.md`, taken over as they are, quotes and Replay untouched, each under its standing id or the next one; the report holds no other of that lens, and none where that file has none. What stands there under For a tool is weighed like any finding, under another lens.
   - What `prompting/evidence.md` holds is work for the agents and no advice to the user.
     What set the user off, and what they had to bring that an agent could have fetched, backs the finding or candidate whose cause it shares, its quotes with their session and day, or makes a finding of the lens agents or mechanism where nothing in the report covers it.
     The other readings and the weeks make no finding alone: they tell the weighing how often a cause comes and since when, and a finding that rests on such a number gives the sorting's agreement with it.
     The sorting is a model's reading of a few turns, so check a case in its conversation, `prompting/<session>.md`, before resting on it.
   - Each thing in `again.md` enters by its verdict, under REPORT.md's What is already written: a rule that does not hold is an execution problem that recurs, one not read there a placement, and a missing one a finding that proposes it. One written since backs the State of the finding it fixed, and no rule's matter enters as a correction of a fact does.
   - A finding of permission friction proposes its remedy word for word, with the file it goes in.
   - Every finding and candidate, in both kinds, is held to REPORT.md's What is already written before it enters.
   - Tests probed: `lens-pass/tests.md`'s Survivors, Broken properties and Not run, as REPORT.md's shape says, a survivor or a repo left untested included where no candidate came of it.
   - The candidates: two code lenses that found the same change make one candidate. One a ticket in flight takes up has that ticket in its State, `taken up as <ticket>`, and is proposed nowhere else in the report; one a proposed ticket asks for stays a candidate, and its ticket goes under Proposed tickets.
2. Write `changes.md`, the body of the commit that lands the report, as REPORT.md's The run's changes says, against `previous/current.md`.
3. Write `take-ups.json`, the tickets the run files for the comments that take an entry up (REPORT.md's the user's comments), `[]` where none does: a JSON list, one object per ticket, `{"entry": "F12", "comment": "C7", "slug": "<free in the tracker {{agent}}/tickets, or the one a ticket there already filed for this entry and comment holds>", "title": "...", "priority": <1 to 5>, "size": "<XS to XL>", "brief": "...", "criteria": ["..."]}`. The ticket's shape is `{{skills}}/tracker/SKILL.md`'s. Its brief is the problem and the fix the entry proposes, read cold by a worker who never saw the report; the run opens it with the entry, the report and the comment. Its criteria are what the fix has to hold, each one a worker can check; the priority comes from the weighing and from what the user said, and the size is the user's time on it, which for most is reading the build and its questions.
4. Group the proposed tickets for the report's Proposed tickets section: read each ticket `proposed.md` names, in `proposed/`, for the cause behind it, handing them to readers in groups of about ten where there are many, as Readers below says, at {{effort}} effort, each writing a line per ticket into a file of the run directory: its slug and its cause in a sentence. Then group the tickets that share a cause and name the finding or candidate each group is.
5. Check `report.md` against REPORT.md's rules, entry by entry: every quote verbatim from its source, with the source and an absolute date; every proposal, an architecture candidate's included, naming what it deletes or narrows; every check an escaped-defects candidate proposes naming the past commit it would have failed on; every finding and candidate whose case has guidance already written naming that guidance, by path, in its Cause or Where it lands; every entry's top, above its Evidence and references, as REPORT.md's The top of an entry says; every Watched line quoted and dated, none more than eight weeks old unless seen again; ids unique, and the `ids:` line holding the highest; every slug under Proposed tickets one `proposed.md` names; every comment in `comments.md` answered once, by its id, and named in `changes.md`; every take-up's entry with the State `taken up as <its slug>`, and no entry's State `to take up`; every entry that differs from `previous/current.md` named in `changes.md`.

The stage is done when `report.md` passes step 5's check, and `changes.md` and `take-ups.json` exist; the run fails at this stage where the take-ups disagree with the report or the comments, or a prompting finding quotes what its session does not hold.

{{readers}}
