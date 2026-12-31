# 10. The lead moves by a command, and has a number

Date: 2026-12-30

One machine leads: it keeps the order of the worker queue, the hypervisor and the drain run there, and hub.mwolf.dev opens its hub.
`leader laptop` gives the lead to another machine, and a number that rises with each move tells an old leader from the new one.

## 1 Problem

pc held the order of the queue, and nothing else could take its place without a switch of every machine's config.
Its disk or its memory can die, and its next planned downtime is a move of flat.
max asked on 2026-12-30 to "resume from the latest state that we have on all synced machines and just kind of give the role of PC to another machine with the snap of a finger".

An old leader is the danger.
A pc that was off, or whose disk was put back from a backup, comes back sure that it leads, and two leaders start one worker twice and answer for one memory of the hypervisor.

## 2 Decision

That a user's command moves the lead, and nothing moves it by itself, max ruled on 2026-12-30.
Where a rule below does not name max, it is an agent's call, which max has not confirmed.

- **Each move raises the lead's number, and each machine keeps the highest it has heard of.**
  An order carries the number of whoever gives it, and a machine that knows a higher one refuses it and says who leads.
- **The machines tell each other**, at each look of the queue and at each run of `session-copies`.
  A machine that may not lead, as xmg19, keeps the number too, so two that cannot reach each other can hear of a move through it.
- **After a boot a machine that led waits to be told.**
  Until another machine answers, or the user says so, it starts the workers asked for on it and gives no orders, and no hypervisor starts.
  The boot is the moment to ask, since a machine that was off or put back has booted; one that only slept is not asked (Costs).
- **A hand-over and a dead machine go the same way**, through the copy that `session-copies` keeps of each machine.
  A leader that answers ends its hypervisor and what its drain runs, and is copied once more. A dead one is gone on from as it was last copied, once the user has said that it is off.
- **A machine leads from the moment it has taken the state over**, and not from when it was named.
  A move that breaks off leaves nobody leading, and the same command finishes it or gives the lead back.
- **Only the state of the machine that leads counts, and nobody is asked about the rest** (max, 2026-12-31).
  What an old leader held is never joined to the lead.
  It is moved once, out of every place a program or an agent reads as live, into `~/.local/state/mx/superseded` on its own machine, and deletes itself 30 days later.
  A note in it says by which lead it is superseded, from when to when it was written without that lead, and the day it goes.
  max on why: such leftovers "pile up and then some coding agents get confused and then they need to ask me, hey, do we keep this, do we delete this".
  That it is 30 days is the agent's call.
- **An old leader moves it once it holds a whole copy of what the new one took over**, so that no moment has the state in one place alone, or when it leads again itself.
  A clean hand-over leaves the same directory, whose note says that the lead lacks nothing of it.
- **Each takeover is recorded with the machines it went on from, and up to when it has their state.**
  The record moves with the lead, and by it an old leader knows that it is superseded and what the lead lacks.
- **A disk that was put back is known by the start numbers.**
  A target remembers the highest start each machine made (ADR 0006), so a machine that finds higher ones than its own has lost what it knew, and a worker it still lists starts only once each target has said that it does not run it.
  That it led is known by the record of takeovers: a machine that is in it, and by its own state did not take over by that lead, has lost what it led.
- **What `unfinished` keeps (ADR 0009) stays on its machine.**
  Of what is in it today, `start-numbers` is about the starts made on that machine, whoever leads: a new leader that took it over would refuse starts, or call some made, that it never had.
  The queue, the hypervisor and the drain keep nothing there yet.
- **What waits on a dead machine stays listed**, and starts there once it is back, since its checkout is there.
- **Before the first move nothing is different**: the first machine in the list with a `queue` leads, and the hypervisor and the drain run where they are set up, once another machine has answered since the boot.
  The first move finds the hypervisor by the memory that was written last.
  Naming the machine that leads by default is that first move.
  A machine that does not answer then is asked about as a silent leader is, since the hypervisor may run there.

## 3 Non-goals

- Taking over without the user.
- Moving what else a machine does: its sessions and running workers, Jarvis, the backups, file servers, timers.
- Protection from a machine of the user's own that lies about the number.

## 4 Alternatives

- **A record in a third place that says who leads**, or three voters: either can hand over by itself, and max ruled out a third place.
- **The name of the leader in `machines.json`:** already there, but it takes a switch of every machine, and one that is off keeps the old name.
- **A lease that runs out:** an old leader stops by itself, but on a wrong clock two lead, and a leader that is cut off stops for nothing.
- **The state streamed to the other machine at every change:** a dead pc would lose nothing, but every move of the queue would wait on the other machine or run ahead of it, and two minutes are what max's transcripts lose too.

## 5 Costs

- With a dead leader, up to two minutes of the queue's moves, the hypervisor's memory and the drain's log and what its jobs keep are missing, and stay on its disk until 30 days after it is back.
  So are the earlier versions of the hypervisor's memory, whose git repository no copy holds: one copied while it is written to may be broken.
- If the user says that a machine is off and it is only cut off, both lead until one of the others has reached it.
- An old leader that comes back hears of the new one within two minutes, or within 30 seconds while something waits in its queue.
  A leader that slept while another took over goes on for as long: its hypervisor with the turn it was in, its drain with the next item.
- A machine whose disk was put back and that reaches no other starts the workers its old state lists, as it cannot ask.
  Where only some answer and none of them has had a start it does not know of, it goes on too: a sleeping laptop would hold up every worker after each boot otherwise.
- A leader whose disk was put back to before it took over leads no more, and nobody does until the user names another machine, which goes on from the copy it has of what that leader led.
  Without such a copy, that is lost, and the command says so.
- A leader that boots with no other machine up starts no hypervisor until the user types `leader <it>`.
- The hypervisor's memory is copied every two minutes to each machine that pulls from the leader.
- Once the queue, the hypervisor or the drain keeps its state by `unfinished`, that state has to move with the lead and the rest of the same database has to stay, which copying a file cannot do.
  That program's move to it has to bring a way to hand over its part.
- Each move leaves a second copy of the hypervisor's whole memory on the old leader's disk for 30 days.
- What an old leader did beside the new one is gone for good after those 30 days, whether or not anybody looked.
- Each machine that may lead needs the queue's and the drain's service, and the hypervisor's sign-in, set up beforehand.
