---
name: code-review
description: "Review the changes since a fixed point (a commit, branch or tag). Use when the user asks to review a branch or work in progress, or to \"review since X\"."
---

Review of the diff between `HEAD` and a fixed point, by two reviewers: **read**, which asks in turn whether the change is correct, does what its spec asks, meets the standards, and should exist; and **tests**, which runs the tests the diff reaches, where the diff touches a test.
`review` (on `PATH`, and `review.py` beside this file) runs them: read its `--help` before your first review.

## Process

### 1. Pin the fixed point

The fixed point is whatever the user named, passed to `review`.
Where they named none, pass none; where `review` then refuses, name the commit the work started from.

### 2. Identify the spec source

What the work was ordered by, the first of these there is:

1. A path, URL, or text the user passed as an argument.
2. The ticket the branch builds, whose slug a branch named `ticket/<slug>` names: `tracker context <slug>`.
3. Issue/PR references in the commit messages (`#123`, `Closes #45`), fetched via `gh`.
4. A specification the repo keeps outside the tracker: `docs/`, `specs/` matching the branch name.
5. Failing those, ask the user, unless a session did the work without a ticket, so it never had one.

The spec reaches the reviewers as a file: write a fetched issue body or pasted text to one, together with anything else the reviewers must not reopen (linked issues, a PR's prior review discussion).

### 3. What binds the review

`review` gathers the standards by what the diff touches.
Two are this skill's own: the smell baseline ([`SMELLS.md`](SMELLS.md)), applied even where the repo documents nothing, and the test-smell baseline ([`TEST-SMELLS.md`](TEST-SMELLS.md)).

### 4. Run the reviewers

Run `review` as a `job`. How hard the reviewers work is your judgment, scaled to the work:

- **No `--effort`** for a change that needed judgment.
- **`--effort low`** for a simpler one: a few files, one idea, no contract another piece of work depends on.
- **No review** for a trivial change: one the user dictated, or one that needed no judgment (a rename, a version bump).

`--minutes` goes up for a large diff; `model-runs report --site review` shows what past rounds cost and took.
Give `--wrote` where a session of the other family than yours wrote the branch, and `--model` only where the user named one.
`/mx:codex` takes the same prompts.

### 5. Aggregate

The caller, the session or worker that owns the branch, aggregates once `review` has returned, and reports nothing about findings before then.

Read the reports, each pass of read's on its own, since one ranked list lets three clean passes bury the one that failed, and give every finding one of three dispositions:

- **Fixed**: a follow-up commit, never an amend, so its diff is the review's measurable effect. A bug is fixed once a run shows it: its failing test, which stays as its regression test, or the lightest run that can (a command and its output, a skill's step done as written). A fix corrects or removes.
- **Filed**: worth acting on and not this commit's, so it becomes a ticket (`/mx:tracker`): `open`, to be dispatched at once, where it is too large for this commit, or a bug no run shows, with the steps that would; `proposed`, naming the call it waits on, where whether it is wanted at all is the user's: a fix that would add a guard, an abstraction or a test for behaviour the spec does not name, or a module boundary.
- **Declined**: the finding's premise is wrong, or the fix costs more than the finding is worth, and the entry says which. It goes, anchored, in the `Assumptions` block of the caller's closing comment ([`worker-prompt.md`](../dispatch/worker-prompt.md) has the form and the ids), which puts it on its line of the review page.

Two callers hold no ticket.
A bare "review this branch" anchors its declines and its index on the review page as notes.
A review of a branch the caller does not own, an incoming PR, delivers every finding where the review is happening, in the PR's comments or the reply: nothing there is the caller's to fix, so every finding is one of the user's calls.

Where a ticket holds the work, its closing comment carries a **finding index** under the review range: one line per finding, cited by its id qualified with the range (`review 2339177..8424220 R3`): fixed → the commit, filed → the ticket, declined → the assumption id.

The reports are for the caller alone: whoever merges the branch reads the index, and the user gets, through the closing comment, only what the caller cannot dispose of (a declined finding worth a ruling, a question the review raised).

A clean diff gets one line: the range, and that the reviewers came back empty.

