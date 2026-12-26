---
name: handoff
description: "Compact the current conversation into a handoff file a fresh session starts from. Use when a context checkpoint says to write one, when the session is full or ending, or to fork a side-quest out of it."
argument-hint: "What will the next session be used for?"
---

A handoff is the conversation compacted into one file a fresh session starts from, read by the user before anything replaces it. `<base directory>` is this skill's.

## Purpose

Its **purpose**, what the next session should do, sets the scope:

- **Continuation**: this session is full or ending. A context checkpoint, a message sent once per mark, means this purpose; write the file without asking first, since the user's read is the check. Each mark asks for something else:
  - the first: write the handoff at the next phase boundary and tell the user it is there.
  - the second: write it now and tell the user to `/clear`.
- **Fork**: a side-quest surfaced (a bug, a refactor, an idea out of scope here). Carry only its slice, and note in this session that it is now out of scope. Before writing, tell the user in a few lines its purpose, scope and what you would carry over: their reply is the mandate.

## A home for each thread

A handoff points to a thread's home and never is one: what stands only there lasts one context.
First run `<base directory>/pickup.py --preview <this session's id>`, which prints what a continuation is brought anyway: correct your page where that is wrong, and leave it out of the file.
Then walk the conversation start to end (for a fork, its slice), the handoff you picked up included, and give each thread without a home its own (`/mx:tracker`):

- a decision, rejection or preference: the ticket it rules, in the user's words, with their reason; where that is retired, the open ticket it still binds, else the ADR or file it rules.
- a call of yours they have not confirmed: its ticket, marked as yours.
- an idea they raised beside the work, a promise, a wait on something outside: its own ticket, since a line in another leaves with that one. What waits for the same moment is one ticket; what you noticed yourself is one only if you would do it unasked.
- your edits: a commit. A file under `/tmp` still needed: a repo, or beside your page.

Done when each thread that must outlast the next context is finished or has a home.
A dispatched worker writes no ticket, so its handoff carries what would go on one.

## What it carries

What the next context needs and neither the preview nor the tracker, git or `dispatch ctl probe` shows, with the path of each thread's home:

1. **What comes first.** The next context's purpose and first step, and the skills and files it starts from, those that shaped your thinking marked MUST READ. Beside each piece of work, the user's words that said yes to building it, or "no yes yet: ask before building". A fork names its open questions; each of N successors, which open items are its own.
2. **What you understood.** How the user wants the work done, which calls are yours and unconfirmed, what you doubt.
3. **What was tried and dropped, and what went wrong**, with the reason, and each trap ahead, with the way around it.
4. **Peers**, if there were any. This session's name (`<base directory>/../../adapters/sessions list`), and what each session it exchanged messages with, by name, expects of it. A new process, unlike `/clear`, gets a new name, which the next session then sends each peer first.

## The file

A handoff, with a descriptive slug, goes in the agent repo of the project the work is in, committed in its main checkout as a ticket is. A dispatched worker's goes to `agent/show/<slug>/handoff.md` on its agent branch instead; the rest is for a session. The frontmatter:

```markdown
---
session: <the id `session-page --id` prints>
purpose: continuation | fork
---
```

To continue from this live session, the user only needs to `/clear`, then send any message: where the project's agent repo holds the handoff, a hook gives the fresh session the line below. Give the user that line verbatim, both paths filled in, for a session started any other way (one for each of N successors):
```
Continue from <absolute path>: first run `<base directory>/pickup.py <absolute path>`, which prints the handoff in full, retires it and links the session pages.
```
