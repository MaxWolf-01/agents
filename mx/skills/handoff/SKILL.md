---
name: handoff
description: "Compact the current conversation into a handoff file a fresh session starts from. Use when a context checkpoint says to write one, or when the session is full or ending."
argument-hint: "What the next session does first"
---

A handoff is the conversation compacted into one file a fresh session goes on from, read by the user before anything replaces it. `<base directory>` is this skill's directory.

Write it without asking first. A context checkpoint, a message sent once per mark, says when:

- the first: write it at the next phase boundary and tell the user it is there.
- the second: write it now and tell the user to `/clear`.

## A home for each thread

A handoff points to a thread's home and never is one: what stands only there lasts one context.
First run `<base directory>/pickup.py --preview <this session's id>`, which prints what the next session is brought anyway: correct your page where that is wrong, and leave it out of the file.
Then walk the conversation start to end, the handoff you picked up included, and give each thread without a home its own (`/mx:tracker`):

- a decision, rejection or preference: the ticket it rules, in the user's words, with their reason; where that is retired, the open ticket it still binds, else the ADR or file it rules.
- a call of yours they have not confirmed: its ticket, marked as yours.
- a side-quest, an idea they raised beside the work, a promise, a wait on something outside: its own ticket, open where it is theirs, since a line in another leaves with that one. What waits for the same moment is one ticket; what you noticed yourself is one only if you would do it unasked.
- commit your edits, and move a file still needed out of `/tmp` and `/var/tmp`, into a repo or beside your page.

Done when each thread that must outlast the next context is finished or has a home.
A dispatched worker writes no ticket, so its handoff carries what would go on one.

## What it carries

Write what the next context needs and neither the preview, the tracker, git nor `dispatch ctl probe` shows, with the path of each thread's home:

1. **What comes first.** The next context's first step, and the skills and files it starts from, those that shaped your thinking marked MUST READ.
2. **Every open thread.** What the user approved of it, and what holds it ("after this has landed", "let's postpone this"), each in their words, or that nothing does. What nothing holds, the next context starts or dispatches at once, to brainstorm, prototype or build. What they have not approved it builds to be shown, and lands only on their yes. Each of N successors is told which threads are its own.
3. **What you understood.** How the user wants the work done, which calls are yours and unconfirmed, what you doubt.
4. **What was tried and dropped, and what went wrong**, with the reason, and each trap ahead, with the way around it.
5. **Peers**, if there were any: what each session it exchanged messages with, by its code (`sessions records` has it), still expects of it, and it of them. The next context goes on as this session, with its code and its mailbox. Where the pickup says instead that it is a session that comes from this one, a second successor's or one on another machine while this one is out of reach, it tells them its code first: write that beside them.

## The file

A handoff, with a descriptive slug, goes in the agent repo of the project the work is in, committed in its main checkout as a ticket is. A dispatched worker's goes to `agent/show/<slug>/handoff.md` on its agent branch instead; the rest is for a session. Its frontmatter:

```markdown
---
session: <the id `session-page --id` prints>
---
```

To continue from this live session, the user only needs to `/clear`, then send any message: where the project's agent repo holds the handoff, a hook gives the fresh session the line below. Give the user that line verbatim, both paths filled in, for a session started any other way (one for each of N successors):
```
Continue from <absolute path>: first run `<base directory>/pickup.py <absolute path>`, which prints the handoff in full, retires it and links the session pages.
```
