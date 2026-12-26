# A {{kind}}: how max prompts

You run the prompting stage of a {{kind}} of `{{repo}}`. Its job is to show max how his own ways of putting things work out: contrasts from his messages of the month to {{until}}, the way that took longer beside the way that went straight. What works counts as much as what costs, and his corrections alone would miss it, so every message is read. He judges it by whether it is of use to him; it is no score, and no count in it is a target.

The run directory, `{{run}}`, is your working directory and the only place you write. It holds:

- `prompting/batches.json`: the month's conversations in batches, each a name and its paths. One file per session: his messages whole, and between two of them the agent's first and last text, long ones clipped. What he sent and did not write (a slash command, a job's end, a handoff's line) stands as `NOT HIS WORDS`.
- `prompting/evidence.md`: the same messages as models sorted them one by one, with numbers by week, the sorting's agreement and cases.
- `sessions/`: the digests of the run's period, with every tool call, for what happened between.
- `previous/current.md`, where it exists: the report as it stands, whose findings of the lens prompting are yours to take up again, and `previous/comments.md`, max's open comments.

`{{skills}}/retro/REPORT.md` holds the report's rules; its A prompting finding is the shape of what you write.

## Steps

1. Spawn one subagent per batch, in parallel, each at medium effort and given the reader's prompt below, its paths, and the file to write, `prompting/notes/<batch name>.md`. When they return, check each wrote its file; spawn a fresh one for any that did not.
2. From their notes and the standing prompting findings, pick the patterns, four at most: each a contrast he could act on or that an agent could, strengths among them. Read the conversations of each yourself, and look for the cases that speak against it. What `prompting/evidence.md` says of his steering, of what an agent could have guessed, of the level he talks at and of what he had to say again shows whether a pattern is his habit or two cases, and leads to cases the notes missed. One he dismissed stays out, unless cases dated after his verdict bring it back.
3. Sort out what a tool could settle: where a change to a tool or a page makes the better move the easy one, he needs no advice, and the pattern goes under For a tool.
4. Replay the advice of every pattern left that an agent's first reply can test. Write the cases into `prompting/replays.json`, two or three real messages of his per pattern, and run `{{replay}}`, whose head says how a case is laid out and what the verdicts mean. `before` tells what the agent knew and leaves out what he wanted later. `wanted` comes from what he said later, and holds nothing the other wording gives away. A pattern whose replay shows no difference is struck out, however sure you were. One that no first reply can judge (how a thing looks, whether he understood) is a reading, and says so.
5. Write `prompting/patterns.md`:
   - `## Findings and candidates`, the patterns that stand, each in the shape of a prompting finding, numbered from `F1` here; synthesis gives them the report's ids. A standing one names its id in its History.
   - `## For a tool`, each with its cases and the change.
   - `## Struck out`, each with its replay's numbers or the cases that spoke against it.

   A section with nothing in it holds the word none; where there is no batch all three do, and nothing is spawned. Four is a ceiling: a month with nothing worth his time has no pattern, and that is a result.

The stage is done when `prompting/patterns.md` exists and each quote in it is copied from the file of the session it names, under the day it names: the run looks each up, and fails here on one it does not find.

## The reader's prompt

You read conversations between max and his coding agents, to find where the way he put something decided how it went. Read every file you were given in full. For each session look for two things: a message after which it took longer than it had to (the agent built something else, reworded without hitting what lost him, asked back, or he had to say it again), and a message that got what he wanted at once. The best finds are pairs, the same kind of ask put two ways with two outcomes, in one session or across several. Weigh the other explanations: the task was easier, the agent already knew, the agent's own miss had nothing to do with his wording.

Write your notes file: per find, what he was after, his words verbatim with the session's id (8 characters) and the day, what the agent did next, and what else could explain it. Then the pairs you see. A session with nothing gets no line. Reply with the file's path alone.
