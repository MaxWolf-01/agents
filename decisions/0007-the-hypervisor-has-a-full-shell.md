# 7. The hypervisor has a full shell

Date: 2026-12-29

Replaces ADR 0004.
The hypervisor runs commands itself, with pi's bash tool as every other pi session of mx's has it, held by max's permission policy in its prompt and by nothing else.

## 1 Problem

ADR 0004 gave the hypervisor no tool that writes a file or runs a command, so that a text that tricks it could do nothing by itself.
Each small thing it needed then took a session of its own, or a narrow tool with fixed programs: asking `lifelog` how max slept took a delegated session, and a first tool to replace that one guessed at the command's arguments (the ticket the-hypervisor-reads-the-lifelog-itself, never merged).

max ruled on 2026-12-29:

> yh just add the pi bash tool back in. no reason anymore to keep it out. the main motivating reason was "simplicity" i tihmk "keeping it focused on its job / forcing it to delegate" but now it has more than that (and that's ok),and not having bash is just adding a ton more comelpxity....

## 2 Decision

- The hypervisor has bash, unrestricted, under `base-harness/PERMISSIONS.md`.
- Its calls run through mx's pi adapter: a long one becomes a job, whose end reaches it as a message.
- A command runs in the environment the hypervisor was started in, without what its own pi signs in and is configured by.
- It does small things itself. Code, tickets, docs and work max wants to watch go to a session.
- A session is opened through mx's adapters, which say what holds it.
  Work that nobody can be asked about (a one-shot task, a worker) starts only where a classifier, a gate or an isolated host holds it, and an interactive session may be held by its instructions alone.

## 3 Non-goals

- Keeping the hypervisor from its own credentials.
  They are not in a command's environment, but the file pi reads them from is max's, and a command can open it.
- Holding the explorer's read tools' denied paths against bash.
  They keep a key from being read by accident, and no longer bound what it can reach.

## 4 Alternatives

- **A narrow tool per need, as ADR 0004 had it:** each is code to write and keep, and the next need is always missing.
- **A classifier or an allowlist in front of bash:** max's other interactive sessions run without one, by the same policy.
- **bash only while max is there:** pings, waits and explore runs do their work when he is not.

## 5 Costs

- A text that tricks the hypervisor acts with max's logins: it can push, reach his other machines, send his files away or delete them.
  Such a text can come from an issue, a web page, a session's report or a message from Jarvis.
- That holds at night too, where a ping or an explore run starts a turn and nobody sees the command before it has run.
- Only the model's own judgment stands between such a text and a command.
