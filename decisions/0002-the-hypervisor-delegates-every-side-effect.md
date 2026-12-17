# 2. The hypervisor delegates every side effect to Claude Code sessions, and gets no sandbox of its own

Date: 2026-10-13

The hypervisor has no tool that writes a file or runs a command; every side effect it wants goes through a Claude Code session.

## 1 Problem

The hypervisor runs in pi, which has no sandbox and no permission classifier.
Claude Code in auto mode has a permission classifier, maintained by Anthropic, and building a sandbox to stand in for it here would only duplicate that work.
Delegating to orchestrators is the hypervisor's job anyway, so a rule that sends every side effect to a session takes nothing from it.

## 2 Decision

- The hypervisor gets no tool that writes a file or runs a command (`lifelong-hypervisor#P4`).
- Every side effect goes through a Claude Code session in auto mode, which the hypervisor starts or delegates to, and whose permission classifier judges each action.
- Each new capability the hypervisor needs arrives as a narrow tool with fixed programs and checked arguments, never as a general one.
  Examples are waiting on a job (`job wait`, run without a shell) and leaving Jarvis a message (an ssh key whose only command writes an inbox file).

## 4 Alternatives

- **A shell in a sandbox:** run the hypervisor in a Docker container, or behind a sandbox, and give it a shell.
  It lost because it adds a boundary to build and maintain for no gain, since the hypervisor has nothing it must do itself.
- **A shell with no sandbox:** anything the model runs would run with max's full rights, unreviewed.

## 5 Costs

The hypervisor is left with little machinery of its own: waiting and waking, its inbox, talking to sessions and to Jarvis, and reading files.
max: "that's more or less it".
The work lives with the orchestrators; the hypervisor starts them, introduces them to each other, and talks to max.
