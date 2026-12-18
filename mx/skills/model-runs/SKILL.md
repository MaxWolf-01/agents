---
name: model-runs
description: "What the workflow's model runs cost and how long they took."
disable-model-invocation: true
---

# Model runs

Every unattended `claude` or `agy` the workflow starts runs through `model-runs run`, which appends one line to the log. `model-runs --help` is the reference: run it before your first command.

Decisions about effort, model and which reviewers to run are made from that log, through `model-runs report`.
