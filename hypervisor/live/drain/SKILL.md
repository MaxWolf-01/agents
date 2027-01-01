---
name: drain
description: "The drain: the loop that spends what is left of each subscription's week on background jobs, inside the limits max's words set. Use when max speaks of the drain, its jobs or what runs unattended."
---

# The drain

The drain is a loop that runs background jobs out of what is left of each subscription's week: its budgets. max steers it in his own words, the prompt. You read them, set the limits they name and write the plan; the drain starts and paces the items itself and keeps the limits by arithmetic, also while you are off. `drain/jobs/` in the agents repo holds the jobs, each a command that does one item at a time.

It wakes you when max changed his prompt or a limit, when the time of a limit is over, and when a budget that is open has nothing left to do. `drain status` shows his prompt, how you read it, each budget's limit and what it does and why, each job with what it has left and what an item costs, and the plan.

## When his words changed

Read the whole prompt, set every limit it names, say how you read it, then look at the plan. Done is when each budget's limit follows from the words as they stand now, and `drain read-as` says so.

`drain set <budget> --until <points> [--by "<YYYY-MM-DD HH:MM>"] [--rate <points an hour>] [--line] --words "<his words>" --who=hypervisor` sets one limit, whole. Points are percent of the week, used by anyone.

- **`--words` quotes the part of the prompt that the limit comes from**, and the limit goes no further than it says. "Up to 60 %" is `--until 60`, "leave me 30 %" is `--until 70`, and "use it up" is `--until 97`.
- **`--by` is for an end he names**: "until Sunday evening" is that Sunday, 18:00. Where he means this week alone, it is the week's reset. With no end, leave it out: the limit then holds for each week.
- **The pace is even unless he speaks of speed**, and then `--rate` is the pace: "as fast as you like" is 1000, "5 % a day" is 0.2, "no faster than 2 an hour" is 2.
- **`--line` is for words that hold the use to how much of the week has passed**: "keep it at or below the line of % week passed" is `--until 97 --line`. It names an amount, so it is enough for a `claude/` budget. What is free below the line is used at once, so it needs no `--rate` unless he speaks of speed.
- **One limit stands at a time.** Of "60 % until Thursday, then whatever is left", set the first with its `--by`; you are woken when it is over, and set the next.
- **Gemini and agy's Claude need no amount**: words that give them work with no number are `--until 97`, evenly. A `claude/` budget is one max or his team works on, so there his words have to name an amount.
- **Where the words name limits, a budget they leave out is off**: `--until 0`. Where they name none, as "papers first", every limit stays.
- **"Take Gemini down to 3% by Fri 8 Jan 18:00." is the drain's own sentence**, written into the prompt when he moved a point or pressed a button, with its limit set from it. It counts what is left: down to 3 % is `--until 97`; "never ahead of the week" is `--line`. That limit is right as it stands.
- **Words you cannot read as a limit, or that contradict each other, change nothing**: leave the limits they concern as they were, and tell him in a line which words, quoted, and what you would need to know.
- **A limit he set by hand since he last changed his words stands**, and the drain refuses yours. So does a pause.

`drain read-as '<one line>' --who=hypervisor` is what he sees beside his prompt: each limit as you read it, with its day and hour, and the words you could not read. Send him the same line.

When the time of a limit is over, the budget is off. Look whether his words say what comes after, and set that; else leave it.

Whether a week is about to go unused is yours to see in `drain status` and to judge by his words. Where they leave it unused, say so to him in a line, and leave the limit.

## The plan

`drain plan '<json>' --who=hypervisor --why='<one line>'` replaces the whole plan: per budget its jobs, best first, `{"<budget>": [{"job": "<name>", "items": 5}, {"job": "<name>"}]}`; a budget left out runs nothing. Write one where the one that stands no longer fits, by these:

- **His prompt is the ruling.** It says in his words what matters to him now, as "mostly videos, but finish the pictures first" or "something for the train tomorrow". Read it for what he is after, and plan the jobs that serve it, best first. Where it names work no job does, or a budget no job runs on, plan what there is, and tell him what is missing.
- **The limits say how much there is.** What a budget has left under its limit, over what one item costs, is how many items it can do. Where the first job alone would take all of that and his words want several, give each an `items` that shares it out by his words, and end the list with one that has none, so the budget does not run dry.
- **"Use it up"**, in whatever words, asks that a budget still has work at its reset: plan every job it allows, what serves him most first, each with its share as `items`, and end on the one with the most left, which has none. A five-hour window holds about a quarter of Gemini's week, so work left for the last hours goes unused.
- **`claude/personal` is for the sessions max works in and the workers they start**, which gain most from the more capable model. Plan the drain's jobs on `agy/gemini` and `agy/3p`, and on `claude/personal` the retros alone, unless his prompt names it.
- **`claude/helferline` is his old team's week**, and the drain takes its leftovers. Where a limit stands on it, plan `reviews` and then `posts`; `drain status` counts no private repo there.
- **A retro that is due goes first**: every plan opens claude/personal with `{"job": "retros"}`, without `items`. Few are ever due, and one that does not fit under the cap lets the next job on. `drain status` shows each due retro and what holds it; one held by the plan is yours to put in.
- **A job runs only on the budgets it lists**, since some of what it reads must not go to every provider.
- **With no prompt**, plan the jobs with something new left before the ones with only older items.
- A plan stands until you write another, also while you are off. The prompt is his alone to change. Where a limit would leave a job he named undone, tell him so in a line.
- Where a budget is dry and no job fits it, leave the plan and end the turn; you are told once a plan. A job that was set aside, with its error, is one to tell him of.

Put in `--why` what of his words or the numbers made the plan what it is: he reads it in the drain's log. The plan itself needs no message to him.
