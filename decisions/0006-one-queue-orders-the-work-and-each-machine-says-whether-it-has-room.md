# 6. One queue orders the work, and each machine says whether it has room

Date: 2026-12-28

## 1 Problem

On 2026-12-26 pc stopped answering for 21 seconds: some work waited for the disk 97 % of the time and for memory up to 52 %.
The number of workers on a machine said nothing of that, since a worker is light while its model thinks and heavy for the minutes its test suite runs.
In a model of one night, letting only the workers' starts wait still filled xmg19's 24 GB, and the kernel ended 32 runs.
Each orchestrator also asked the machines again and again by itself, so nobody could say which of their workers mattered more.

## 2 Decision

max ruled the first, the second and the fourth on 2026-12-28.

- One queue, on pc, holds the workers of every machine that have not started, and the hypervisor changes their order there.
- The hypervisor can hold one orchestrator, by the checkout it works in: every worker asked for there, those asked for later included.
  So the queue remembers which checkout asked for each worker, for a month after the start, which outlasts the worker's rounds.
- A machine decides by itself, by a fixed rule and with no model, whether something starts on it now. Neither the queue nor the hypervisor overrules it.
- A test suite and a build ask for room too, and this is enforced: what did not ask is held to a small share of memory by the kernel.
- A run is heavy because its caller said so by asking. Nothing guesses it from a command.
- Room is free memory. Load holds back only a heavy run beside another one, for the deadlines of their checks: on xmg19 ssh answered in under two seconds at a load of 175.
- What a machine is told (an order, a hold) ends by itself unless it is told again, so a machine cut off from pc is held up by nothing.

## 3 Non-goals

- Stopping work that runs, so that something more urgent can start.
- Moving a heavy run that waits on one machine to another that is idle: it belongs to a worker, whose files are there.

## 4 Alternatives

- **A queue on each machine, with the hypervisor moving work between them:** nothing depends on pc, and work can wait on one machine while another has nothing to do.
- **Asking without enforcing, as `gpu-run` does:** simpler, and one forgotten build can fill a machine.
- **Slurm or Nomad:** both bring a queue and reservations, and want a server, an agent on each machine, and scores for an order that max gives in plain words.
- **Holding a whole project:** simpler to name, and it also holds the other orchestrators that work in that project.
- **systemd's own queue for a slice (`ConcurrencySoftMax`):** it counts units and nobody can reorder it.

## 5 Costs

- While pc is away, nothing that waits starts. A worker is then started on a machine by name.
- Another machine cannot tell pc that room came free, so the queue asks each of them every 30 seconds while something waits.
- A worker is started from the checkout it was asked for in, so a laptop has to be awake for its workers to start.
- A worker started past the queue, with `--host`, is held only by its own name, since the queue does not know who asked for it.
- Two orchestrators in one checkout are held together.
- What a run needs is a guess until it has run on that machine once.
