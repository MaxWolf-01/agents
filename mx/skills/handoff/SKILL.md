---
name: handoff
description: "Compact the current conversation into a handoff file a fresh session starts from. Use when a context checkpoint says to write one, when the session is full or ending, or to fork a side-quest out of it."
argument-hint: "What will the next session be used for?"
---

A handoff is the conversation compacted into one file a fresh session starts from, written by the session that holds the context and read by the user before anything replaces it.

## Purpose

A handoff requires a **purpose**: what the next session should do. The purpose sets the scope:

- **Continuation**: this session is full or ending, and the next one inherits the thread. A context checkpoint, a message saying where the context stands sent once per mark, means this purpose; once a mark says to write, write the file without asking first, since the user's read before the next session starts is the check. Each mark asks for something else:
  - the first: write the handoff at the next phase boundary and tell the user it is there.
  - the second: write it now and tell the user to `/clear`.
- **Fork**: a side-quest surfaced (a bug, a refactor, an idea out of scope here). Carry only the slice that pertains to it, and note in this session that it is now out of scope. Before writing, tell the user in a few lines the purpose, the scope and what only this conversation knows that you would carry over: their reply is the mandate, and a purpose you inferred is a proposal until they confirm it.

## A home for each thread

A handoff is a pointer to the home of a thread, never the home: what stands only there is gone once the next one leaves it out.
Before writing, walk the conversation start to end (for a fork, its slice) and give each thread without a home its own (`/mx:tracker`):

- a decision, rejection or preference goes on the ticket it rules, in the user's words and with their reason.
- an idea they raised beside the work, a promise or a wait on something outside gets its own ticket, since a line in another leaves with that one.
- your edits are committed, and a file under `/tmp` that is still needed moves into a repo or beside your page.

Done when each thread is finished, has a home or is one of the four below.
A dispatched worker writes no ticket, so its handoff carries what would go on one.

## What it carries

What your page holds open and what still runs reaches a continuation through `pickup.py`; where the work stands is for the tracker, git and `dispatch ctl probe` to say.
The file carries what none of them shows, pointing at each thread's home by path:

1. **What comes first.** What the next context is for, its first step, and the skills and files it starts from, those that shaped your thinking marked MUST READ. A fork also names the open questions of its slice, and each of N successors which of the open items are its own.
2. **What you understood.** How the user wants the work done, which of your calls they have not confirmed, what you doubt.
3. **What was tried and dropped, and what went wrong**, with the reason, where no ticket holds it.
4. **Peers.** What each session you exchanged messages with expects of this one, by its name, and this session's own name. `/clear` keeps that name and a new process gets a new one, so a next session answering to a different name sends each peer that name as its first act.

## The file

A handoff file, with a descriptive slug, goes in the agent repo of the project the work is in, committed in its main checkout as a ticket file is. A dispatched worker's goes to `agent/show/<slug>/handoff.md` on its agent branch instead, beside its report, so the orchestrator's fetch brings it home with the branch; its contract says when it writes one, and nobody `/clear`s it, so the rest of this section is for a session. The frontmatter carries this session's id:

```markdown
---
session: <the id `session-page --id` prints>
purpose: continuation | fork
---
```

For a continuation from the current live session, the user only needs to `/clear`, then send any message: in a project whose agent repo holds the handoff, the plugin's `SessionStart` hook puts the line below in the fresh session's context, and the session acts on it at its first turn, which only the user's message starts. Give the user that line verbatim, with this skill's base directory and the handoff's path filled in, so they can also continue from a fresh session started any other way (N such lines if you split the handoff into N successors):
```
Continue from <absolute path>: first run `<base directory>/pickup.py <absolute path>`, which prints the handoff in full, retires it and links the session pages.
```
