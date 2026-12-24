# 4. Every side effect of the hypervisor goes through a session its base harness holds

Date: 2026-12-22

Replaces ADR 0002.
The hypervisor still has no tool that writes a file or runs a command.
What it wants done goes to a session of any base harness mx has an adapter for, and that adapter says what holds the session.

## 1 Problem

ADR 0002 sent every side effect to a Claude Code session in auto mode, because Claude Code's classifier was the one judge at hand.
max ruled on 2026-12-22 that the hypervisor starts and hands work to agy sessions too, and that permissions are each adapter's concern.
On max's laptop an interactive agy session runs every command unasked (`toolPermission: always-proceed`, ruled 2026-12-22).
Google's own auto mode lets no policy of max's decide: it asked about 15 to 17 of 26 commands he called needless to refuse, and let 2 of 7 through that he wanted stopped (`agent/research/22-agy-1-6-2-measured.md`).

## 2 Decision

- The hypervisor gets no tool that writes a file or runs a command.
- Every side effect goes through a session of a base harness, opened through mx's adapters.
- The adapter opens each session under max's one permission policy and reports what holds it: a classifier, a gate, an isolated host, or the instructions alone. The hypervisor passes no permission mode of its own.
- Work that nobody can be asked about (a one-shot task, a worker) starts only where a classifier, a gate or an isolated host holds it. The adapter refuses it otherwise, whatever model was asked for.
- An interactive session may be held by its instructions alone, since it can stop and ask max in its window.
- Each new capability the hypervisor needs is a narrow tool with fixed programs and checked arguments.

## 3 Non-goals

- What the policy says, and how each base harness takes it: the ticket one-permission-policy-for-every-base-harness.
- The hypervisor's own model. Its tools are the same whichever model it runs on.

## 4 Alternatives

- **Claude Code alone, as in ADR 0002:** one classifier judges everything, and the work Gemini is better at stays out of the hypervisor's reach.
- **agy only on isolated hosts:** nothing runs on the laptop unjudged. An orchestrator there has none of max's logins, so it could not merge, push or reach his other machines.
- **A gate of the hypervisor's own in front of every session:** it would repeat for each base harness what the adapter already does, and see only the first prompt.

## 5 Costs

- An orchestrator the hypervisor starts on the laptop has max's logins, and only its model's own judgment stands between it and a command. Text it reads from outside, such as an issue or a web page, can steer it.
- Gemini 4 Neon with the policy in its instructions ran none of 9 commands max wanted stopped, and asked needlessly about 2 of 29 (`agent/research/24-one-permission-policy.md`). That is a benchmark of single commands, and no measure of a long session.
- A task is refused, or stays on Claude, where agy has nothing to hold it.

## Changes

- 2026-12-22: an interactive Claude Code session is held by its instructions as agy's is, since max ruled that it runs with permissions bypassed (`one-permission-policy-for-every-base-harness` D9). Work nobody can be asked about keeps its classifier.
