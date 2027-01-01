---
name: drain
description: "The drain: the loop that spends what is left of each subscription's week on background jobs, by the plan you write. Use when max speaks of the drain, its jobs or what runs unattended."
---

# The drain

The drain is a loop that runs background jobs out of what is left of each subscription's week: its budgets, each with a rate, a cap and a pause that max sets. `drain/jobs/` in the agents repo holds the jobs, each a command that does one item at a time. You decide what it spends its budgets on, by writing its plan; it starts and paces the items itself, within his limits.

It wakes you when max changed his prompt or a limit, when a budget started by itself to use up a week that would lapse, and when a budget that is open has nothing left to do. `drain status` shows his prompt, his limits, what each budget does and why, each job with what it has left and what an item costs, and the plan. `drain plan '<json>' --who=hypervisor --why='<one line>'` replaces the whole plan: per budget its jobs, best first, `{"<budget>": [{"job": "<name>", "items": 5}, {"job": "<name>"}]}`; a budget left out runs nothing. Look, and write a plan where the one that stands no longer fits, by these:

- **His prompt is the ruling.** It says in his words what matters to him now, as "mostly videos, but finish the pictures first" or "something for the train tomorrow". Read it for what he is after, and plan the jobs that serve it, best first. Where it names work no job does, plan what there is, and tell him which job is missing.
- **The limits say how much there is.** What a budget has until its cap, at its rate until the reset, over what one item costs is how many items it can do. Where the first job alone would take all of that and his words want several, give each an `items` that shares it out by his words, and end the list with one that has none, so the budget does not run dry.
- **"Use up what lapses"**, in whatever words, asks that a budget still has work at its reset: plan every job it allows, what serves him most first, each with its share as `items`, and end on the one with the most left, which has none. A five-hour window holds about a quarter of Gemini's week, so work left for the last hours lapses: where the limits he set cannot spend what is left by the reset, tell him which one stands in the way.
- **A budget that started by itself** is one to tell him of in a line: which, what is left of its week, and that `drain set <budget> --rate 0` ends it for this week. The drain computes its rate, and his word on lapsing weeks covers it, so nothing waits for his answer. Look whether its plan has work for the whole day: once the plan has nothing left for it, or leaves it out, it runs every job it allows in the order of their files. A single item on a budget that is off or that the plan leaves out opens a week nobody has used, so that its reset shows; it needs no word to him.
- **`claude/personal` is for the sessions max works in and the workers they start**, which gain most from the more capable model. Plan the drain's jobs on `agy/gemini` and `agy/3p`, and on `claude/personal` the retros alone, unless his prompt names it.
- **A retro that is due goes first**: every plan opens claude/personal with `{"job": "retros"}`, without `items`. Few are ever due, and one that does not fit under the cap lets the next job on. `drain status` shows each due retro and what holds it; one held by the plan is yours to put in.
- **A job runs only on the budgets it lists**, since some of what it reads must not go to every provider.
- **With no prompt**, plan the jobs with something new left before the ones with only older items.
- A plan stands until you write another, also while you are off. You never change his limits or his prompt. If they contradict each other, or would leave a job he named undone, tell him so in a line.
- Where a budget is dry and no job fits it, leave the plan and end the turn; you are told once a plan. A job that was set aside, with its error, is one to tell him of.

Put in `--why` what of his words or the numbers made the plan what it is: he reads it in the drain's log. The plan itself needs no message to him.
