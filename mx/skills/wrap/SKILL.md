---
name: wrap
description: "Is this session closable? Finish what is left, or clean up so it can close."
disable-model-invocation: true
---

The user is asking whether this session can be closed, often after time away from it. They no longer know where it stands; you do.

1. **Check what is left.** Look back over the session: work started and not landed, a ruling the user gave and not yet acted on, something you said you would do. Say what is left and do it, or put to the user what only they can decide; the session stays open, and the steps below wait until nothing is left. Where the rest is better done in a fresh session (the context is full, or the user is stopping for now), write the handoff (`/mx:handoff`).
2. **Nothing left: clean up.**
   - Stop what this session started: its worktrees, branches, tmux sessions, jobs, servers and workers. Report only those.
   - Move what only the chat holds and is worth keeping: each loose end and open question to a ticket (`/mx:tracker`; a grilling's as the child tickets `/mx:grilling` files), each lesson to its home (`CLAUDE.md` or `AGENTS.md`, an ADR or the glossary through `/mx:domain-modelling`), and a script worth running again into the repo. Do a chore the session can do itself rather than hand it to the user.
   - Tell whoever runs on what shipped, such as a sibling session or a deployed agent: send it, or draft the message for the user to send.
3. **Answer verdict first.** The turn's notes give its headline verbatim, a verdict, since the hub shows the newest turn's headline as the session's status and the user often reads only that. It takes one of two fixed forms:
   - `Closable: <the session's subject>, <what landed>`, once nothing is left.
   - `Open: <what keeps it open>`, while step 1 left something only the user can settle, each such call also a question of the notes.

   They ask for Details that end on three lines, in this order, each there even when it says "nothing": **Landed** (merged, pushed, released, with the commit or version), **Stopped** (what step 2 stopped or removed), **Waits on you** (nothing, or each item by its question tag).
