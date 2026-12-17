# 1. Every merge into the trunk is `--no-ff`, single-commit branches included

Date: 2026-10-04

A ticket branch is never fast-forwarded into the trunk, however few commits it holds.

## 1 Problem

The tracker sees a ticket's work land only through the merge commit that brought it in: `tracker land` finds a merged ticket's range by the merge commit whose second parent is the ticket's tip.
A fast-forward leaves no merge commit, and git cannot tell a fast-forwarded branch from one that committed nothing.
So a fast-forwarded repo records no commit range for the ticket, and a ticket fast-forwarded in every one of its repos looks as if it built nothing and is never marked `done`.

## 2 Decision

- Every merge into the trunk is `--no-ff`.
- A branch holding one commit is no exception.

## 4 Alternatives

- **Fast-forward a single-commit branch and guess its range as `tip^..tip`.**
  That guess would hold only while every branch is one commit.
  A cleaner GitHub list is not worth a lost landing, and an "always" rule needs no exception.

## 5 Costs

- GitHub's commit list is flat, date-sorted and has no first-parent view, so it shows a single-commit branch's subject twice: the merge, then the commit.
- The git history itself loses nothing: the commits keep their `Workflow-stage:` trailers, and `git log --first-parent` still shows one line per ticket.
