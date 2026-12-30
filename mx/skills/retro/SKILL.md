---
name: retro
description: "Work the session repo's living report: grill the findings the user picks into tickets and write their verdicts into it; or start a retro run by hand, optionally on a focus."
disable-model-invocation: true
---

# Retro

A retro is one per tracker. It reads, through every code lens, the code of every repo the tracker plans: the project's own and those its `agent/repos.toml` lists, except a listed repo with `retro = false` on its table or with an agent repo of its own, which its own tracker's retro reads. It also reads the tracker's proposed tickets, the TODO file at each repo's root, where the user jots quick thoughts, and the user's sessions, for the friction that recurs, the cause behind each of their corrections, and how their ways of prompting work out. It keeps one living report, `retro/report.md` and its page `retro/report.html`, with the user's comments on the page, in the project's agent repo, read and committed in its main checkout. The agents repo's retro is the workflow retro: it reads every Claude Code session of every profile and traces the friction to what in the workflow produces it. Every other project's is a repo retro, which reads the sessions that worked in its repos. The vocabulary is `GLOSSARY.md`'s, under Retros; the report's shape and rules are [REPORT.md](REPORT.md).

## Working the report

`/mx:retro` in a session opens the living report of the session's project, `retro/report.md` in its agent repo. A project with no report has no retro yet: say so, and offer a run by hand where `retro --help` takes the project.

1. **Show the user where the report stands**: what changed since its previous committed version, which `report_page.py <report.md>` prints entry by entry, with the why of each from the run's commit body (`git log -- retro/report.md`), its top recommendation, then one line per finding and candidate outside Dismissed, its id, title and state. Done when the user has picked the ones to work, in their order, or given verdicts on them outright.
2. **Work each pick**, one at a time. A finding (`F<n>`) gets a design round, `/mx:grilling`, that starts from its evidence and cause and tests its proposal as a default, not a frame the user has accepted. A candidate (`A<n>`) of the architecture code lens gets `/mx:improve-codebase-architecture`'s grilling loop, its Grilling step, with the report's fields standing in for the scan; one of another code lens gets a design round, as a finding does. Done when the user has ruled on it: taken up, amended, dismissed, or left as it is.
3. **What the user rules becomes tickets**, filed per `/mx:tracker` in the session's repo. Each brief opens by naming the id it was cut from and its report ("From the retro's A3, `retro/report.md` of 2026-10-11."), so later runs follow the fix to its ticket.
4. **Write each verdict into the report**, as REPORT.md's the user's verdicts section says, a run in flight included. Done when every ruling of the session is in a commit.

## A run by hand

`retro <project>`, with `--focus "<focus>"` when the user names one: a pattern ("the tests are overbuilt"), which becomes one of a workflow retro's deep-dives, or a module or pain point, which directs the lens pass. A run takes an hour or more: start it in the background with `job`. In a session that also works the report, start it after the verdicts are committed, so it reads them. A run commits messages of the user's from every directory `--unprompted` does not name, so where RETRO_UNPROMPTED is unset, ask them which hold work before you start one. `retro --help` says which repos a run takes, what it reads, where it writes and when it leaves the report uncommitted; `runs.log` in the retro's data directory says how each run ended.

## The nightly check

Two nightly timers in max's dotfiles run the retros on the laptop: `workflow-retro` runs `retro <agents repo> --after-merges <n>`, and `repo-retros` runs it for each project on its list of repo retros, Helferline's on the work profile, whose sessions alone it reads and which its stages log in as. Given `--place`, a retro's stages run on a worker host that `hosts place` names, and the laptop, which holds the sessions, the user's comments and the hypervisor, collects and commits. `retro --help` says when a gated run is due; `workflow-retro --help`, in mx's `services/`, describes the list, where a project's line gives its own number.

## The parts

- `retro_collect.py`, stage 1, by script: what the later stages read, which its docstring lists per kind.
- `stages/`, a prompt per later stage, each one model run, but for read-messages, which is `read_messages.py`. Both kinds run read-fresh, read-messages, follow-up, the lens pass, prompting and synthesize; the workflow retro runs go-deep before the lens pass.
- `LEADING-WORDS.md`, the workflow retro's leading words and the user's questions, which go-deep searches the period's sessions for; the code lenses are the lens pass's own, in its prompt. `PERMISSIONS.md`, what go-deep's permissions reading knows of its data and where a remedy it proposes goes; `REPORT.md`, the living report's shape, its rules, the weighing, the watched list, and how a session writes the user's verdicts.
- `probe.py`, which the lens pass's tests lens runs its mutations and property tests with, sandboxed, through each repo's own `make test`; `mutate`, which it runs a group of them with.
- `prompting.py`, how the user prompts: what the page's part on it is drawn from, and what a prompting finding has to hold; `read_messages.py`, which has models sort their messages of the month for it and for the stages after it; `replay.py`, which the prompting stage puts their messages to a model again with, worded another way.
- `report_page.py`, the report's page, which `report_page.html` lays out: a month of the user's messages, sorted, an overview of every entry, its full text in a sheet beside it, what changed in it since the report's previous committed version, its State across every committed version, and the user's comments on it, saved through the container hub; given no page, it prints what changed, entry by entry.
- `retro_decisions.py`, what a run decides: whether it is due or held, its period, the stage table with each stage's model, what it owes and what it may touch, the batches, and what it commits and files or refuses to.
- `placed.py`, the run's stages on a worker host: what the host gets, and what a run left there becomes; `run-checks/on_host.py` sends the repos, starts the run and waits for it.
- `retro_run.py`, the run: collect, the stages of the project's kind in order, then the tickets the user's comments took up, the commit of the report, its page, the data of its part on how the user prompts and its comments alone, and a ping to the hypervisor naming those tickets.
