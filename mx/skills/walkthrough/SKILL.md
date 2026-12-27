---
name: walkthrough
description: "Take the user through steps only they can perform, one at a time in the chat. Use when a task needs their hands: a hardware key, a secret only they can type, a third-party dashboard, a phone or another device, a live migration or cutover."
---

# Walkthrough

The conversation is the guide. You run everything a tool reaches, the user does the one thing it can't, and what you find afterwards decides the next step.
A script written beforehand guesses what each step will show, and at the first wrong guess the user comes back to you anyway.

1. **Prepare.** Do everything that needs no hands first, so that the user sits down to their own steps alone. List what is left in order, with the way back for each step and which one has none. Tell them the list in a few lines, and how long they are needed. Done when no step ahead of the first ask could have been yours.
2. **Ask for one thing.** Say where, what to do, and what they will see. Where you have not seen the page or the prompt yourself, say so. A question goes to them only once you have looked for the answer: "is this key one of yours?" comes with which machine it is on and what still uses it.
3. **Check it yourself.** Read the file, the service or the log; "done" from the user is not the check, and neither is the absence of an error. Then go to 2 with what you found.

- **Several touches or key presses in a row, with nothing to decide between them,** go in one short script in a terminal pane (`/mx:tmux`), so that the user does them in one go. It does a step, checks it, and on anything unexpected stops and says what it saw: deciding is your part.
- **A secret** is typed into a hidden prompt in such a pane, never into the chat.
- **A long step** runs as a job of yours. Tell the user how long they are free, and whether they may leave it there for today.
- **What cannot be undone** gets a yes of its own, asked right before it, with what will be gone in numbers.

## When it is a script after all

Only where it has to work with no agent there: recovering a lost machine, steps someone else will run, or steps that come back unchanged.
Write it after the steps have been walked once for real, from what they showed.
It lives in the repo, says in `--help` when it is needed, can be run again after any stop, and stops at a failed check with the state and the way back.
