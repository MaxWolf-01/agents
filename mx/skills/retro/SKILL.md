---
name: retro
description: "Work the session repo's living report: grill the findings the user picks into tickets and write their verdicts into it; or start a retro run by hand, optionally on a focus."
disable-model-invocation: true
---

# Retro

A retro is one per tracker, and keeps one living report, `retro/report.md` and its page `retro/report.html`, with the user's comments on the page, in the project's agent repo, read and committed in its main checkout.
The agents repo's is the workflow retro, which traces the friction of every Claude Code session to what in the workflow produces it; every other project's is a repo retro.
What each kind reads is in `retro --help`; the vocabulary is `GLOSSARY.md`'s, under Retros; the report's shape and rules are [REPORT.md](REPORT.md).

## Working the report

`/mx:retro` in a session opens the living report of the session's project, `retro/report.md` in its agent repo. A project with no report has no retro yet: say so, and offer a run by hand where `retro --help` takes the project.

1. **Show the user where the report stands**: what changed since its previous committed version, which `report_page.py <report.md>` prints entry by entry, with the why of each from the run's commit body (`git log -- retro/report.md`), its top recommendation, then one line per finding and candidate outside Dismissed, its id, title and state. Done when the user has picked the ones to work, in their order, or given verdicts on them outright.
2. **Work each pick**, one at a time. A finding (`F<n>`) gets a design round, `/mx:grilling`, that starts from its evidence and cause and tests its proposal as a default, not a frame the user has accepted. A candidate (`A<n>`) of the architecture code lens gets `/mx:improve-codebase-architecture`'s grilling loop, its Grilling step, with the report's fields standing in for the scan; one of another code lens gets a design round, as a finding does. Done when the user has ruled on it, "leave it as it is" included.
3. **What the user rules becomes tickets**, filed per `/mx:tracker` in the session's repo. Each brief opens by naming the id it was cut from and its report ("From the retro's A3, `retro/report.md` of 2026-10-11."), so later runs follow the fix to its ticket.
4. **Write each verdict into the report**, as REPORT.md's the user's verdicts section says, a run in flight included. Done when every ruling of the session is in a commit.

## A run by hand

`retro <project>`, with `--focus "<focus>"` when the user names one: a pattern ("the tests are overbuilt"), which becomes one of a workflow retro's deep-dives, or a module or pain point, which directs the lens pass. A run takes an hour or more: start it in the background with `job`. In a session that also works the report, start it after the verdicts are committed, so it reads them. A run commits messages of the user's from every directory `--unprompted` does not name, so where RETRO_UNPROMPTED is unset, ask them which hold work before you start one. `runs.log` in the retro's data directory says how each run ended.

## The runs nobody starts by hand

max's drain starts each retro that is due, on the laptop, once its whole cost fits into what the drain may spend: the job `retros`, by `drain/retros` in the agents repo, whose `--help` describes the list of projects.
`drain status` shows which are due and what holds them.
`retro --help` says when a gated run is due, and `placed.py` how its stages run on a worker host.

## The parts

- `retro_run.py`, the run, and `retro_decisions.py`, what it decides; `retro_collect.py`, its first stage; `placed.py`, its stages on a worker host.
- `stages/`, a prompt per later stage, each one model run, but for read-messages, which is `read_messages.py`.
- `LEADING-WORDS.md` and `PERMISSIONS.md`, which the workflow retro's go-deep stage reads; the code lenses are in the lens pass's prompt.
- `probe.py` and `mutate`, the lens pass's probes of a repo's tests.
- `prompting.py` and `replay.py`, how the user prompts.
- `report_page.py` and `report_page.html`, the report's page.

Each script's docstring says what it reads, does and refuses.
