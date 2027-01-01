# 8. A job's end goes straight from its machine to the session's

Date: 2026-12-29

A job runs on one machine, the session that waits for it is on another, and each of them can be off, asleep or cut off when the job ends.
The job's machine keeps the message until the session's machine has it on its disk, over an ssh line that is there only while one of the two owes the other something.

## 1 Problem

`job` tells the session that started a job when it ends, by a file in that session's mailbox and a wake.
Both took the job and the session to be on one machine.
A job started with `--on` told nobody, and the hub refused to move a session to another host while a job of its own ran, since the end would have reached a mailbox nobody read.

The machines are not alike: the workers' hosts are always on, the laptop sleeps, changes networks, and nothing can connect into it.
max ruled on 2026-12-26 that a message goes straight between the two machines, with no server of ours in between.

## 2 Decision

- **A session's mailbox is on the one machine that has the session.**
  Which that is stands beside the session's record: a note that another machine has it, and as of which of its moves.
  A record here that has moved oftener overrules the note, so one write of one file brings a session here.
- **Whoever gives a session away lets go of it first.**
  The hub writes the note before the release that lets the other host take it.
  Between the two no machine has the mailbox, and mail waits where it is.
- **Mail for a session that is elsewhere is kept apart from every mailbox**, so no session can read it by mistake, and leaves only once the other machine says that it is on its disk.
- **Each side writes down what it owes before anything depends on it**: a message on its way in `unfinished` (ADR 0009), and in files a job whose end a session waits for and a session the other machine is still to hear of.
  What was said and not answered before a line broke is said again on the next, and hearing it twice changes nothing.
- **Which jobs may still have an end to tell is noted as each starts**, by an empty file beside the jobs that goes once the end is told.
  So a prompt reads those few, and none of the thousands that ended long ago.
  Every job is read once a boot, for those that an older mx started or whose note a power cut took.
- **A process per pair of machines holds the line, and only while something is owed.**
  Whatever writes down that something is owed starts it, and mx's hooks do after a restart.
  It ends by itself, so there is no service to install, watch or update.
- **Either side opens the line**, and what is owed both ways goes over it.
  The laptop can always open it, so nothing has to connect into it.
- **After ten minutes without the job's machine the session is told, once a job**, that it is out of reach.
  Only time the laptop was awake counts.
  The end, when it comes, replaces that message where it was not read yet.
- **A pickup waits for no other machine, and says which one did not answer.**
  The jobs with an end still to tell and the unread mail come with the copies that `session-copies` pulls, so what was open there is known from the copy.
  Behind a copy of more than five minutes the pickup prints it.
  Behind a newer one only the link finds out that nothing answers, and after ten seconds of that has the session told.
- **An end that `job` printed to the session is not told again**, and which ends those were goes with the session when it moves.
  That holds once the session's transcript has the output on the disk, which is looked up as a turn ends.
  Until then the message is kept, and where the session's process is gone and no transcript of the session holds the end, it is told after all.

## 3 Non-goals

- A session does not start by itself after a restart: mail that came meanwhile is read with its next word, as on one machine.
- Reminders of a call that `--on` left running. Its end is told, and nothing before it.
- Protection from a machine of the user's own that lies. One that knows a session's id can claim it, as one whose copies are pulled can under ADR 0005.
- Holding a session's mailbox on two machines, to read it where the other is away.
- Naming a machine that went off in the last five minutes at a pickup that starts a session of its own, because the old one went on there after the handoff.
  That session still has its jobs, and no link is held for one that was not taken over.
- A move of a session that mx has no record of while a job of its own runs.
  No id says where that end should go, so the hub refuses the move, as it did for every session before.
- Saying on the job's machine that an end which reached the session's was never read.
  `job log` says so of mail that expires after 30 days on the job's own machine alone.

## 4 What happens where something fails

Checks named without a file are in `mx/adapters/test_crossing.py`.
Beside them, `each_end_reaches_the_session_once_…` there runs three machines through random jobs, moves, reboots and cut lines and counts what the session reads, and `mx/job/machines.full.ts` runs two homes with the real `job`.

| What fails | What happens | Check |
| --- | --- | --- |
| The job's machine loses power while the job runs | The session is told after ten minutes that it is out of reach, and once it is back that the job was cut off | `a_job_whose_machine_loses_power_…` |
| The same before the two machines have spoken of the job at all | The same first message, as the session's machine writes the job down as it starts it | `a_job_whose_machine_goes_away_before_the_first_link_stands_…` |
| The job's machine is cut off and the job goes on | The same first message, then the job's real end | `a_job_that_goes_on_out_of_reach_…` |
| The session's machine is off or asleep as the job ends | The end waits on the job's machine and is told once, when both are back | `an_end_waits_on_the_disk_of_its_machine_…` |
| The laptop sleeps in the middle of handing a message over | The message is handed over once more, and told once | `a_hand_over_cut_after_any_line_…` |
| The machine that waits was itself asleep | Its sleep counts as no silence of the other's | `test_link.py`: `a_suspended_machine_counts_no_silence` |
| The line is up but carries nothing | It is given up after 150 seconds and opened again | `test_link.py`: `a_line_that_says_nothing_is_lost_…` |
| The process that holds the line dies | The other side opens it, or the next job or prompt on this one does | `test_link.py`: `the_end_that_is_dialled_…`; `test_record.py`: `a_handoff_written_on_another_machine_…`; `machines.full.ts`: `a line cut while the job runs …` |
| It dies of a fault of its own | `job mail` names the fault for as long as something is owed there | `test_link.py`: `a_link_that_breaks_is_named_…` |
| The session is killed, or its machine loses power, before its transcript holds an end that `job` printed | The end is told after all, once the session is resumed | `an_end_printed_to_a_process_that_died_…` |
| The job's runner is killed | The end is told as cut off | `machines.full.ts`: `a line cut while the job runs …` |
| The release cannot be written, as on a full disk | The session stays where it is | `test_units.py`: `a_move_whose_release_cannot_be_written_…` |
| The hub dies before the release is written | No machine has the mailbox until the hub resumes the session where it was, which takes it back. Resumed in a terminal instead, it goes on as a fork | `a_move_broken_off_…`; `test_units.py`: `a_move_broken_off_before_its_release_…` |
| A move breaks off after that | The other host takes the session at its next pull or resume, with the mail, however far it had got | `a_job_the_session_moves_away_from_…`; `test_sessions.py`: `a_take_over_broken_off_…` |
| A session is taken over without a release, by a handoff picked up on another machine behind a copy of less than five minutes | Both machines have a mailbox of it until the first has heard of it, which it does at once where it can be reached. It then lets go, and hands over what came meanwhile | `a_session_taken_with_a_handoff_…`, `a_session_that_went_on_before_…` |
| The machine a session is taken over from with a handoff does not answer | The session is told after ten seconds, once: which machine, the time of its copy, and each job that had not ended there or whose end was unread | `test_out_of_reach.py`; `test_link.py`: `a_session_taken_from_a_machine_that_does_not_answer_…` |
| The same, and its copy is more than five minutes old | The pickup itself prints that, and goes on as a session of its own (ADR 0005) | `test_out_of_reach.py`: `a_pickup_behind_an_old_copy_…` |
| Two machines take it over at once | Every other machine gives the ends to the same one of them, and the other goes on as a fork (ADR 0005) | `of_two_machines_that_took_a_session_at_once_…` |
| Both machines open a line at once | That of the first by name stands | `test_link.py`: `of_two_machines_that_dial_at_once_…` |
| Two processes would hold a line to one machine | The second has the first try again at once, and ends | `test_link.py`: `a_second_keeper_…` |
| An older mx is on the other side | It knows no link, is asked again every five minutes, and `job run --on` says that no message will come | `test_link.py`: `a_machine_that_answers_without_a_link_…`; `machines.test.ts`: `a machine whose mx sends no message …` |
| Two versions with a link differ | Each passes over the lines it does not know | `a_line_that_is_none_changes_nothing` |

To steady it by hand, on either machine:

- `job mail` lists what waits, for whom and why, and each link with its state and the reason it does not stand.
- `job mail stop` holds everything back, on this machine and towards it, and loses nothing. `job mail start` goes on.
- `job mail again <name>` sends a job's end once more.

The way back is an older mx, once `job mail` lists nothing as `out` on any machine.
An end that still is counts as sent with an older mx, which does not know the place it waits in, and is never told; `job log <name>` has it.
What else is kept under `~/.local/state/mx/links/` is then read by nothing and does no harm, and a session given away is resumed on the machine that took it.

## 5 Alternatives

- **A server of ours that holds every mailbox:** one place to ask, but nothing works while it is down, one machine alone would need it too, and max ruled it out.
- **The hub's process:** it already links two machines, but the worker users run none, and a job's end would then depend on a page server being up.
- **A service of mx's on every machine:** it would be up after a restart without a hook, and costs an install on each machine and a process that waits all day for nothing.
- **The pull of `session-copies` every two minutes:** already there, but an end would come two minutes late, no machine would confirm it, and it only ever pulls one way.
- **The waiting side asks over and over whether the job has ended:** no state on the job's machine, but it costs a connection each time and tells nothing while the asker sleeps.
- **A lease on the mailbox that runs out:** a laptop that slept would have lost its sessions' mail to whoever asked.

## 6 Costs

- While a job runs elsewhere, two processes and an ssh connection stand on each side, which wake once a minute.
  A machine out of reach is dialled every minute for ten minutes and every five after that.
- A session that was shown an end and moved before that could be passed on may be told it once more.
- A job that never ends, as one of `--until-stopped`, holds its line until it is stopped or its session's machine goes.
- Each pull of `session-copies` also brings a few small files for each job whose end is still to be told, and the unread mail.
- What is owed to a machine that has not answered for 30 days is given up, as mail that nobody read for as long is.
- Every reader of a session's mail asks first which machine has the session.

## Changes

- 2027-01-01: a message on its way is kept in `unfinished` (ADR 0009), where it was a file, which a power cut could take.
