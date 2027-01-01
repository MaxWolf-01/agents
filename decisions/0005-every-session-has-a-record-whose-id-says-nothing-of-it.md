# 5. Every session has a record of mx's own, whose id says nothing of it

Date: 2026-12-26

## 1 Problem

A session outlasts its contexts, and each base harness gives an id to a context alone.
The user and other agents had nothing to call a session by that a handoff, a `/clear` or a rename did not take away.
Two processes could also go on with one session, neither knowing what was said in the other.

A first build gave each session a number from 1 to 999, out of a range per machine, and gave a number again after 90 days.
max refused it on 2026-12-26: a number then said which machine the session began on, and every new machine needed a range.

## 2 Decision

Four things are kept apart, so that changing one touches no other:

- **What names a session** is a random id, made where the session starts.
- **What the user calls it** is its code, and beside it the name that follows the work.
  The name it was started with stays one of its names.
  The code is the shortest start of the id, four signs or more, that has been no other session's code, on this machine or in its copies of others.
  It is settled as the session is made, kept in the record, and never changes.
- **Who holds it** is the process that last went on with it.
- **Which machine has it** is the one whose directory its record is in, with a count of its moves.

The rules that follow from it:

- Every session mx's hooks run in has a record, a worker's and a print-mode run's too.
  An id costs a small file and nothing else, while a rule for who deserves one would tie the id to a role.
- A record is one JSON file in the state directory of the machine the session runs on.
  Beside the records, a small file per context and per id given up at a pickup names the session it leads to, and one per code names the session it was given to, or both where two machines gave it.
- Only that machine's hooks and mx's commands write there, under one lock.
  Other machines read it from the copies that `session-copies` pulls every two minutes.
  Where no copy holds the session that `sessions` is given, it asks each of those machines over ssh.
- No record and no code's file is ever deleted, so a code once given is not given again, and one given up at a pickup still leads on.
  What a prompt waits for therefore reads only the records written since its process began, and a new session looks its code up file by file.
- One process at a time goes on with a session.
  Whether another has it open is worked out at each prompt from whether that process runs, so nothing has to be cleaned up after one that died.
- A session stays itself through every handoff, from one base harness to another and from one machine to another.
  A handoff written on another machine takes the session over from there as a move does, where the copy of that machine is less than five minutes old and the session has not gone on since.

## 3 Non-goals

- Resuming a session from another machine's copy as the same session: the copy can lack its last turns, so it goes on as a fork.
  A handoff needs none of them.
- Going on only once the other machine has heard that a session was taken over: it hears of it over the link of ADR 0008, or at its next pull where no link comes about, and until then would go on with the session.
- A session's turns: they stay in the base harness's own transcript.

## 4 What happens where something fails

Each check is in `mx/adapters/test_record.py` where the table names no other file, and those of a second process, of two at once and of a record that cannot be kept run in the real programs too (`test_record_full_path.py`).

| What fails | What happens | Check |
| --- | --- | --- |
| A process dies with the session open | It no longer runs, so the next one goes on | `a_session_keeps_its_id_through_…_a_crash_…` |
| A process dies between two writes of the record | The next prompt finishes what was begun | `a_process_that_dies_between_any_two_writes_…` |
| A second window opens a session that is open | It is told before anything is typed, with the command that goes to the window that has it | `a_second_window_is_told_as_it_opens_…`, `a_second_window_is_told_so_too_where_another_program_…` |
| A message is typed in the second window all the same, or in two windows at once | The first to prompt goes on; the other is refused before its model runs, told where the session is open, and has its message back, its images with it | `test_record_full_path.py`: `a_second_process_is_refused_…`, `a_refused_message_is_sent_again_with_its_image_…`, `of_two_processes_that_resume_…` |
| The hub is asked to resume or to move a session that a window has | It opens none: it puts the tmux client on that window, whichever base harness runs there, and shows its unit; one that went on on another machine is shown there, where that machine answers | `tests/container-hub/test_sessions.py`: `a_session_that_a_window_has_…`, `a_session_that_went_on_on_another_host_…` |
| A script resumes a session that is open | No model runs, and the script gets no answer, the reason on stderr and a status that is not 0: 5 from `model-runs`, 1 from pi | `a_scripts_run_on_a_session_that_is_open_…`, `a_run_whose_prompt_a_hook_refused_…` |
| The first closes, and the second, opened before its last turns, goes on | It is refused once and told that those turns are missing in it | `a_process_that_went_on_without_the_newest_turns_…` |
| Two contexts pick up one handoff | The first joins the session, the second is a session of its own that names it | `only_the_first_to_pick_a_handoff_up_…` |
| Two machines go on with a session while apart | The one it was moved to last has it; the other goes on as a fork once it hears of the move | `of_two_machines_that_went_on_apart_…` |
| A session is gone on with from the copy of a sleeping machine | It is a fork | `from_the_copy_of_another_machine_…` |
| A handoff is picked up of a machine that does not answer, or of a session that went on there since | It is a fork | `a_handoff_of_a_machine_that_does_not_answer_…` |
| Two machines pick up one handoff of a third at once | Both have the session until they hear of each other; then every machine calls the same one newer, by the name of the host, and the other goes on as a fork | `of_two_machines_that_took_a_session_over_at_once_…` |
| Two machines that had not heard of each other give one code to two sessions | Neither changes; the code names both, and one more sign of the id decides | `two_sessions_two_machines_gave_one_code_…` |
| A machine does not answer | A reader shows the last copy and names the machine | `a_reader_on_any_machine_…` |
| A session is named that began after the last copy | The machines are asked for it, and it is reached; where none has it, the refusal names those that did not answer | `a_message_reaches_a_session_that_began_elsewhere_…`, `a_name_found_nowhere_…` |
| A started session takes no first prompt, as with a trust dialog open | It has no record, so no code: `sessions start` says so after 15 s, and why | `test_sessions.py`: `a_start_that_no_first_prompt_follows_…` |
| A record, or what leads to it, is damaged, or holds what no record does | The session keeps its id and its code where either can still be read, and the record is begun anew | `a_damaged_record_…`, `a_session_whose_record_is_damaged_keeps_its_code_…`, `a_record_whose_content_is_wrong_…` |
| An older mx and a newer one share the directory | Each fills in the fields it misses and keeps those it does not know. A field keeps its shape for good, and what needs another is a new field | `an_older_and_a_newer_mx_…` |
| An older mx, which kept no record, has the session open | The base harness's own list of its processes says so, and the second is refused | `a_session_an_older_mx_has_open_…` |
| The record cannot be read or written, or a lock hangs | After 4 seconds at most the session goes on without it, and the user is told once | `where_the_record_fails_…` |

Two limits are Antigravity's (measured with 1.6.2):

- It tells no hook that a conversation is opened, at the start or by a `/resume`.
  A second window is therefore told by mx's status line, which it draws at both.
  So a window that began before another process's last turns, and opened the session by `/resume` after them, is refused once though it misses none.
- A refused message is not answered but stays in the conversation of that process.
  Its text comes back with the Up key, and its images reach the model with the next message, since they are in the conversation.
  No answer of a hook takes a step out; the process reads the conversation's file only as it opens it, so an edit there changes nothing until then; and `/rewind` in that window writes the file anew without the turns the other process has added since.

A refusal that is wrong is stepped past with `sessions free <code>`, which the refusal itself names.
A file `off` in `~/.local/state/mx/sessions/` stops the records altogether, and removing it starts them again.

## 5 Alternatives

- **The base harness's own id of the first context:** nothing new to make, but it is 36 signs long, differs in form between base harnesses, and a session that begins on a move or a pickup has two of them.
- **A number:** the shortest to say, but keeping it unique takes a range or a counter that every machine shares, or an authority to ask.
- **A service that holds every record:** one answer everywhere at once, and no session starts while it is away.
- **A code of a fixed length, or a new id drawn until its start is free:** a fixed length runs out or is longer than most sessions need, and a new draw makes the id depend on what is around it.
- **A code cut anew whenever two sessions share a start:** what the user remembers would then stop meaning the session.
- **A lease that the holding process renews:** needs a clock and a process that renews it, and a laptop that slept has lost its sessions.
- **Letting a second process go on, with a warning:** both have the session's id and neither has the whole of it.

## 6 Costs

- Each prompt waits for a small Python program, about a tenth of a second.
- A code can be the start of a longer one, so whatever looks a session up tries a whole code before a start.
- Only Claude Code and Antigravity have a session page, so the pages of a session that went through pi link past it.
- What each base harness says of a `/clear` or a fork is its own, and each new version can change it. The checks in the real programs are what notices.

## Changes

- 2026-12-29: the machine a session was taken from hears of it over the link of ADR 0008, before its next pull.
- 2027-01-01: a session that no copy holds is asked of the other machines, since one just started could not be written to for two minutes; and a session keeps the name `sessions start` gave it.
- 2027-01-01: `sessions start` answers once the session has its record, and with its code, since a caller that wrote to it at once was told there was none.
