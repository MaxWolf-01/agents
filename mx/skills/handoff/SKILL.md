---
name: handoff
description: "Compact the current conversation into a handoff file a fresh context starts from. Use when a fresh context would serve the work better than this one, when a context checkpoint asks, or when the session is ending."
argument-hint: "What the next context does first"
---

A handoff is the conversation compacted into one file that a fresh context goes on from. `<base directory>` is this skill's directory.

## When

When this session hands off is yours to judge, at any time and without asking first. Each side has its cost:

- **A fresh context** reads itself in again: the handoff, and every file and skill the work needs. What you hold and wrote nowhere is gone.
- **Staying** has every call read the whole context, which only grows.

So hand off early where a piece of work is done, its state is in files, and what comes next needs little of what you hold. Stay where many ends have to be tied together and you hold them.
A context checkpoint says where the context stands and asks for this judgment again. The last one says the hand-off is due: it is made in that turn.
A dispatched worker hands off when its contract says.

End the turn with the handoff committed.
The next context knows only the file and what is brought beside it (below): what you learn or do after the commit goes into the file, committed again, before the turn ends.

## A home for each thread

A handoff points to a thread's home and never is one: what stands only there lasts one context.
First run `<base directory>/pickup.py --preview <this session's id>`, which prints what the next context is brought anyway: what is left open, and every message the user typed in this context with each turn record, whole. Of the contexts further back it is brought the user's newest messages only.
Correct your page where it is wrong, and leave all of this out of the file.
Then walk the conversation start to end, the handoff you picked up included, and give each thread without a home its own (`/mx:tracker`):

- a decision, rejection or preference: the ticket it rules, in the user's words, with their reason; where that is retired, the open ticket it still binds, else the ADR or file it rules.
- a call of yours they have not confirmed: its ticket, marked as yours.
- a side-quest, an idea they raised beside the work, a promise, a wait on something outside: its own ticket, open where it is theirs, since a line in another leaves with that one. What waits for the same moment is one ticket; what you noticed yourself is one only if you would do it unasked.
- commit your edits, and move a file still needed out of `/tmp` and `/var/tmp`, into a repo or beside your page.

Done when each thread that must outlast the next context is finished or has a home.
A dispatched worker writes no ticket and its successor is brought nothing, so its handoff carries what would go on a ticket and what it was told.

## What it carries

Write what the next context needs and neither the preview, the tracker, git nor `dispatch ctl probe` shows, with the path of each thread's home:

1. **What comes first.** The next context's first step, and the skills and files it starts from, those that shaped your thinking marked MUST READ.
2. **Every open thread.** What the user approved of it, and what holds it ("after this has landed", "let's postpone this"), or that nothing does: by the time of their message where the preview has it, else in their words. What nothing holds, the next context starts or dispatches at once, to brainstorm, prototype or build. What they have not approved it builds to be shown, and lands only on their yes. Each of N successors is told which threads are its own.
3. **What you understood** and no message or record says: how the user wants the work done, which calls are yours and unconfirmed, what you doubt.
4. **What was tried and dropped, and what went wrong**, with the reason, and each trap ahead, with the way around it.
5. **Peers**, if there were any. What each session it exchanged messages with, by its code, still expects of this one, and what this one still waits for from it. The session keeps its own code and mailbox, so no peer has to be told of the change.

## The file

A handoff, with a descriptive slug, goes in the agent repo of the project the work is in, committed in its main checkout as a ticket is. A dispatched worker's goes to `agent/show/<slug>/handoff.md` on its agent branch instead; the rest is for a session. Its frontmatter:

```markdown
---
session: <the id `session-page --id` prints>
goes-on: here
---
```

`goes-on: here` says that this session goes on from the file, whatever the size of its context. A container hub that shows the session in a tmux pane then clears the context once the turn has ended, and has the fresh one pick the handoff up, in the same pane and under the same name and address, with nobody asked.
Leave the line out of a handoff the user asked you to write, unless they want the session to go on by itself, and out of one for another session, which you write before your own.
Without the line, or where no hub runs, a handoff waits for the user, on a press in the hub or a `/clear`; tell them so.

A `/clear` in this session, the hub's or the user's, gives the fresh context the line below by itself. For a session started any other way (one for each of N successors), give the user that line, both paths filled in:
```
Continue from <absolute path>: first run `<base directory>/pickup.py <absolute path>`, which prints the handoff in full, retires it and links the session pages.
```
