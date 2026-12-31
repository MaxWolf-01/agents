# 6. One queue orders the work, and each machine says whether it has room

Date: 2026-12-28

## 1 Problem

On 2026-12-26 pc stopped answering for 21 seconds: some work waited for the disk 97 % of the time and for memory up to 52 %.
The number of workers on a machine said nothing of that, since a worker is light while its model thinks and heavy for the minutes its test suite runs.
In a model of one night, letting only the workers' starts wait still filled xmg19's 24 GB, and the kernel ended 32 runs.
Each orchestrator also asked the machines again and again by itself, so nobody could say which of their workers mattered more.

## 2 Decision

max ruled the one queue, the hold of one orchestrator and the enforced asking for room on 2026-12-28, and that work starts without pc on 2026-12-29.

- One queue holds the order of the workers of every machine that have not started, and the hypervisor changes it there.
  It is on the machine that leads (ADR 0010), which is pc where this file says pc.
- Each machine keeps the workers asked for on it, and it alone starts them: pc says which starts now and where, and the machine does it unless it has already.
  So a worker starts once whatever is lost on the way, and nothing is handed over when pc goes or comes back.
- A machine that pc has not answered for three minutes, or that pc could not reach for as long, goes through its own workers in the order they came, on the machines it reaches.
  Of pc's 43 clean reboots since March 2026, 22 took up to 148 seconds, and the next shortest 392.
- A pc that answers with a failure is not away: the machine's own workers wait for it, however long it fails, and `queue` shows what it said.
- Machines run different versions of mx, so each takes what another sends without the fields it does not know, and its log names each once.
- A start whose line was lost is asked about on its target, and until that answers it is not made again.
  Each start has a number, which its target takes once, and a target that says it did not start refuses that number from then on, however late it arrives.
  The numbers of one machine only rise, so its target remembers the highest and, one by one, only those that machine may still ask about.
- The hypervisor can hold one orchestrator, by the checkout it works in: every worker asked for there, those asked for later included.
  So the queue remembers which checkout asked for each worker, for a month after the start, which outlasts the worker's rounds.
- A machine decides by itself, by a fixed rule and with no model, whether something starts on it now. Neither the queue nor the hypervisor overrules it.
- A test suite and a build ask for room too, and this is enforced: what did not ask is held to a small share of memory by the kernel.
- A run is heavy because its caller said so by asking. Nothing guesses it from a command.
- Room is free memory. Load holds back only a heavy run beside another one, for the deadlines of their checks: on xmg19 ssh answered in under two seconds at a load of 175.
- A machine that someone sits at takes agents' work by word: a worker or a heavy run starts there while they have opened it, until a time, or while no other machine answers.
  max ruled this for the laptop on 2026-12-30.
- Whether a machine is open stands on that machine, beside its list of heavy runs, so it holds without pc, and whatever else needs to know asks there.
  This is an agent's call of 2026-12-30, which max has not confirmed.
- A check carries its commit with it and changes nothing else, so it may run twice and on any machine. One that waits for room starts on another machine that has it first, and one whose machine has been silent for three minutes starts on the next as well. It asks a machine that takes work by word as any heavy run does, but for the tests that no other machine offers what they need for: those start there though it is closed (max, 2026-12-30).
- What a machine is told (an order, a hold) ends by itself unless it is told again, so a machine cut off from pc is held up by nothing.

## 3 Non-goals

- Keeping the hypervisor's moves on a machine that is cut off from pc.
- Stopping work that runs, so that something more urgent can start.
- Moving a heavy run that a worker started and that waits on one machine to another that is idle: the worker's files are there.
  A check that `run-checks` sends carries its commit, so it starts on whichever machine has room for it first.

## 4 Alternatives

- **A queue on each machine, with the hypervisor moving work between them:** nothing depends on pc, and work can wait on one machine while another has nothing to do.
- **The whole queue on pc, with the machines sending their asks there** (built first, on 2026-12-28): one place to look, and while pc is away nothing that waits starts.
- **A second queue on the laptop, opened while it is cut off:** what waited on pc has to be moved over and back, and a line lost in the middle of that leaves a worker in both queues or in neither.
- **A queue the machines agree on among themselves, such as Raft:** it takes a majority, which a laptop alone never is.
- **Asking without enforcing, as `gpu-run` does:** simpler, and one forgotten build can fill a machine.
- **Slurm or Nomad:** both bring a queue and reservations, and want a server, an agent on each machine, and scores for an order that max gives in plain words.
- **Holding a whole project:** simpler to name, and it also holds the other orchestrators that work in that project.
- **systemd's own queue for a slice (`ConcurrencySoftMax`):** it counts units and nobody can reorder it.
- **Whether the laptop is open written in the hypervisor's or the drain's prompt:** max changes it in plain words, and the queue and the laptop's shell cannot read it there.
- **The laptop as the machine that is taken once every other is full:** nothing to open, and a night's full queue then slows the machine max works at.

## 5 Costs

- While the laptop is closed, a session there asks every other machine over ssh before it is refused a heavy run, which takes seconds.
- Whether another machine answers is one look, 5 seconds each, so both others stalling at once reads as none answering, and a heavy run starts on the closed laptop.
- While the queue on pc is broken and pc still answers, no worker asked for on another machine starts until someone mends it or starts the worker with `--host`.
- While pc is away, a move holds nothing back: three minutes after the laptop lost pc, a worker of its own that was held starts, and one that was to go first waits its turn.
- An item handed to the queue by an mx from before the numbers starts without one, so a start of it that arrives after its target said no still runs beside its replacement.
- While pc is away, each machine knows only its own workers. Two machines can then be asked for the same ticket, and each starts it.
- A worker whose start was cut off waits until the machine it was to start on answers, though another has room, or until it is dropped on the machine it was asked for on.
- Another machine cannot tell pc that room came free, so the queue asks each of them every 30 seconds while something waits.
- A worker is started from the checkout it was asked for in, so a laptop has to be awake for its workers to start.
- A worker started past the queue, with `--host`, is held only by its own name, since the queue does not know who asked for it.
- Two orchestrators in one checkout are held together.
- What a run needs is a guess until it has run on that machine once.

## Changes

- 2026-12-29: a target that says a start was not made refuses it from then on.
  A model of every order of events (`agent/research/48-how-durable-agent-systems-keep-their-state.md`) found the second start that a late one makes.
- 2026-12-29: each machine keeps and starts its own workers, where pc's queue held them all, so that work starts without pc.
- 2026-12-30: a check that waits for room starts on another machine that has it, and one whose machine has been silent for three minutes starts on the next.
  The first version held every waiting heavy run to its machine, though a check needs nothing there but its commit.
- 2026-12-30: the laptop takes a worker only by word, where it took one once every other machine was full.
- 2026-12-30: a failure is told from silence.
  For 16 minutes that day pc's older queue died on a field the laptop's newer one sent, and the laptop took that for silence and started workers past the order.
- 2026-12-30: the queue is on the machine that leads, where it was always on pc (ADR 0010).
